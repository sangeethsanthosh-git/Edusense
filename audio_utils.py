import os
import subprocess
import sys
from datetime import datetime
from functools import lru_cache

import numpy as np
import torch
from whisper.audio import load_audio
from whisper.model import ModelDimensions, Whisper as WhisperModel

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
APP_STORAGE_DIR = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else BASE_DIR
UPLOADS_DIR = os.path.join(APP_STORAGE_DIR, "uploads")
LEGACY_RECORDINGS_DIR = os.path.join(APP_STORAGE_DIR, "recordings")
LOGS_DIR = os.path.join(APP_STORAGE_DIR, "logs")
MIN_AUDIO_FILE_SIZE_BYTES = 5 * 1024
MIN_AUDIO_SAMPLES = 16000
ATTENTION_HEADS_BY_STATE = {
    384: 6,
    512: 8,
    768: 12,
    1024: 16,
    1280: 20,
}


def resource_path(relative_path: str) -> str:
    base_path = getattr(sys, "_MEIPASS", BASE_DIR)
    return os.path.join(base_path, relative_path)


def ensure_audio_directories():
    for path in (UPLOADS_DIR, LEGACY_RECORDINGS_DIR, LOGS_DIR):
        os.makedirs(path, exist_ok=True)


def log_audio_event(message: str):
    ensure_audio_directories()
    print(message)

    log_path = os.path.join(LOGS_DIR, "edusense.log")
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with open(log_path, "a", encoding="utf-8") as log_file:
        log_file.write(f"{timestamp} - {message}\n")


def get_ffmpeg_path() -> str:
    candidates = [
        os.path.join(os.getcwd(), "ffmpeg.exe"),
        os.path.join(os.getcwd(), "ffmpeg", "ffmpeg.exe"),
        resource_path("ffmpeg.exe"),
        resource_path(os.path.join("ffmpeg", "ffmpeg.exe")),
    ]

    for candidate in candidates:
        if os.path.exists(candidate):
            return candidate

    return "ffmpeg"


def get_local_whisper_model_path(model_name: str, required: bool = False):
    model_path = resource_path(os.path.join("whisper_models", f"{model_name}.pt"))
    if os.path.exists(model_path):
        return model_path

    if required:
        raise FileNotFoundError(
            f"Local Whisper model '{model_name}.pt' was not found at '{model_path}'. "
            "Place it in the 'whisper_models' folder before running EduSense."
        )

    return None


def infer_model_dimensions(state_dict: dict) -> ModelDimensions:
    n_audio_state = state_dict["model.encoder.conv1.weight"].shape[0]
    n_text_state = state_dict["model.decoder.embed_tokens.weight"].shape[1]
    n_audio_layer = len({
        key.split(".")[3]
        for key in state_dict
        if key.startswith("model.encoder.layers.")
    })
    n_text_layer = len({
        key.split(".")[3]
        for key in state_dict
        if key.startswith("model.decoder.layers.")
    })

    n_audio_head = ATTENTION_HEADS_BY_STATE.get(n_audio_state)
    n_text_head = ATTENTION_HEADS_BY_STATE.get(n_text_state)

    if n_audio_head is None or n_text_head is None:
        raise RuntimeError("Unsupported Whisper state dict format")

    return ModelDimensions(
        n_mels=state_dict["model.encoder.conv1.weight"].shape[1],
        n_audio_ctx=state_dict["model.encoder.embed_positions.weight"].shape[0],
        n_audio_state=n_audio_state,
        n_audio_head=n_audio_head,
        n_audio_layer=n_audio_layer,
        n_vocab=state_dict["model.decoder.embed_tokens.weight"].shape[0],
        n_text_ctx=state_dict["model.decoder.embed_positions.weight"].shape[0],
        n_text_state=n_text_state,
        n_text_head=n_text_head,
        n_text_layer=n_text_layer,
    )


def convert_hf_state_dict_to_whisper(state_dict: dict) -> dict:
    converted = {}

    for key, value in state_dict.items():
        if not key.startswith("model."):
            continue

        new_key = key.removeprefix("model.")
        new_key = new_key.replace(".embed_positions.weight", ".positional_embedding")
        new_key = new_key.replace(".embed_tokens.weight", ".token_embedding.weight")
        new_key = new_key.replace(".layer_norm.", ".ln.")
        new_key = new_key.replace(".layers.", ".blocks.")
        new_key = new_key.replace(".self_attn.q_proj.", ".attn.query.")
        new_key = new_key.replace(".self_attn.k_proj.", ".attn.key.")
        new_key = new_key.replace(".self_attn.v_proj.", ".attn.value.")
        new_key = new_key.replace(".self_attn.out_proj.", ".attn.out.")
        new_key = new_key.replace(".self_attn_layer_norm.", ".attn_ln.")
        new_key = new_key.replace(".encoder_attn.q_proj.", ".cross_attn.query.")
        new_key = new_key.replace(".encoder_attn.k_proj.", ".cross_attn.key.")
        new_key = new_key.replace(".encoder_attn.v_proj.", ".cross_attn.value.")
        new_key = new_key.replace(".encoder_attn.out_proj.", ".cross_attn.out.")
        new_key = new_key.replace(".encoder_attn_layer_norm.", ".cross_attn_ln.")
        new_key = new_key.replace(".fc1.", ".mlp.0.")
        new_key = new_key.replace(".fc2.", ".mlp.2.")
        new_key = new_key.replace(".final_layer_norm.", ".mlp_ln.")
        new_key = new_key.replace("encoder.ln.", "encoder.ln_post.")
        new_key = new_key.replace("decoder.ln.", "decoder.ln.")
        converted[new_key] = value

    return converted


def load_whisper_model_from_path(model_path: str):
    device = "cuda" if torch.cuda.is_available() else "cpu"
    kwargs = {"weights_only": True} if torch.__version__ >= "1.13" else {}
    checkpoint = torch.load(model_path, map_location=device, **kwargs)

    if isinstance(checkpoint, dict) and "dims" in checkpoint and "model_state_dict" in checkpoint:
        dims = ModelDimensions(**checkpoint["dims"])
        state_dict = checkpoint["model_state_dict"]
    elif isinstance(checkpoint, dict):
        dims = infer_model_dimensions(checkpoint)
        state_dict = convert_hf_state_dict_to_whisper(checkpoint)
    else:
        raise RuntimeError("Unsupported Whisper model file")

    model = WhisperModel(dims)
    model.load_state_dict(state_dict, strict=True)
    return model.to(device)


@lru_cache(maxsize=1)
def load_whisper_models():
    log_audio_event("Loading Whisper model(s)...")

    base_model_path = get_local_whisper_model_path("base", required=True)
    base_model = load_whisper_model_from_path(base_model_path)

    small_model_path = get_local_whisper_model_path("small")
    if small_model_path:
        small_model = load_whisper_model_from_path(small_model_path)
        return base_model, small_model, "small"

    return base_model, base_model, "base"


def warm_up_transcription_models():
    return load_whisper_models()


def validate_audio_file(file_path: str):
    if not os.path.exists(file_path):
        raise ValueError("Audio file too short or invalid")

    if os.path.getsize(file_path) <= MIN_AUDIO_FILE_SIZE_BYTES:
        raise ValueError("Audio file too short or invalid")


def convert_audio(input_path: str) -> str:
    wav_path = os.path.splitext(input_path)[0] + "_clean.wav"
    ffmpeg_path = get_ffmpeg_path()

    log_audio_event("Converting audio...")
    command = [
        ffmpeg_path,
        "-y",
        "-i",
        input_path,
        "-ar",
        "16000",
        "-ac",
        "1",
        wav_path,
    ]

    try:
        subprocess.run(
            command,
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except FileNotFoundError as exc:
        raise RuntimeError("FFmpeg is not available in this build") from exc
    except subprocess.CalledProcessError as exc:
        raise RuntimeError("Audio conversion failed") from exc

    if not os.path.exists(wav_path) or os.path.getsize(wav_path) == 0:
        raise RuntimeError("Audio conversion failed")

    return wav_path


def load_audio_for_whisper(wav_path: str):
    audio = load_audio(wav_path)

    if audio is None or len(audio) == 0:
        raise ValueError("Audio file too short or invalid")

    if len(audio) < MIN_AUDIO_SAMPLES:
        padding = np.zeros(MIN_AUDIO_SAMPLES - len(audio), dtype=audio.dtype)
        audio = np.concatenate([audio, padding])

    return audio


def looks_bad_transcript(text: str) -> bool:
    if not text:
        return True

    stripped = text.strip()
    if len(stripped) < 10:
        return True

    bad_chars = sum(1 for char in stripped if char in "@#$%^&*_=+<>[]{}|~")
    return bad_chars >= 3


def transcribe_recording(file_path: str, selected_lang: str = "auto", voice_model: str = "auto"):
    validate_audio_file(file_path)
    wav_path = None

    try:
        wav_path = convert_audio(file_path)
        audio = load_audio_for_whisper(wav_path)
        base_model, small_model, small_model_name = load_whisper_models()

        log_audio_event("Transcribing...")

        def run_model(model, model_name: str):
            if selected_lang != "auto":
                result = model.transcribe(audio, fp16=False, language=selected_lang)
            else:
                result = model.transcribe(audio, fp16=False)

            transcript = (result.get("text") or "").strip()
            detected_language = (result.get("language") or "").strip().lower()
            return transcript, detected_language, model_name

        if voice_model == "base":
            transcript, detected_language, used_model = run_model(base_model, "base")
        elif voice_model == "small":
            transcript, detected_language, used_model = run_model(small_model, small_model_name)
        else:
            transcript, detected_language, used_model = run_model(base_model, "base")
            if small_model_name == "small" and looks_bad_transcript(transcript):
                alt_transcript, alt_detected, alt_model = run_model(small_model, "small")
                if len(alt_transcript) > len(transcript):
                    transcript, detected_language, used_model = alt_transcript, alt_detected, alt_model

        if not transcript.strip():
            raise ValueError("No speech detected in recording")

        log_audio_event("Transcription complete")
        return transcript, detected_language, used_model

    finally:
        if wav_path and os.path.exists(wav_path):
            os.remove(wav_path)


def transcribe_audio(audio_path: str, selected_lang: str = "auto", voice_model: str = "auto") -> str:
    transcript, _, _ = transcribe_recording(
        audio_path,
        selected_lang=selected_lang,
        voice_model=voice_model
    )
    return transcript
