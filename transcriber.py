"""Offline Whisper transcription helpers for EduSense."""

import os
import subprocess
import threading

import torch
import whisper
from whisper.model import ModelDimensions, Whisper as WhisperModel

from audio_processing import (
    cleanup_path,
    configure_ffmpeg_environment,
    create_audio_workspace,
    get_ffmpeg_path,
    log_audio_event,
    resource_path,
    validate_audio_file,
)

WHISPER_MODEL = None
WHISPER_MODEL_ERROR = None
WHISPER_MODEL_LOCK = threading.Lock()
WHISPER_MODEL_NAME = "base"
ATTENTION_HEADS_BY_STATE = {
    384: 6,
    512: 8,
    768: 12,
    1024: 16,
    1280: 20,
}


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
        raise RuntimeError("Unsupported Whisper model file")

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
        converted[new_key] = value

    return converted


def load_whisper_checkpoint_fallback(model_path: str):
    device = "cuda" if torch.cuda.is_available() else "cpu"

    try:
        checkpoint = torch.load(model_path, map_location=device, weights_only=True)
    except TypeError:
        checkpoint = torch.load(model_path, map_location=device)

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


def load_local_whisper_model():
    global WHISPER_MODEL, WHISPER_MODEL_ERROR

    with WHISPER_MODEL_LOCK:
        if WHISPER_MODEL is not None:
            return WHISPER_MODEL

        if WHISPER_MODEL_ERROR is not None:
            raise WHISPER_MODEL_ERROR

        model_path = resource_path(os.path.join("whisper_models", "base.pt"))
        if not os.path.exists(model_path):
            WHISPER_MODEL_ERROR = FileNotFoundError("Model missing")
            raise WHISPER_MODEL_ERROR

        try:
            log_audio_event(f"Loading Whisper model from {model_path}")
            try:
                WHISPER_MODEL = whisper.load_model(model_path)
            except Exception as load_error:
                log_audio_event(f"whisper.load_model fallback engaged: {load_error}")
                WHISPER_MODEL = load_whisper_checkpoint_fallback(model_path)
            return WHISPER_MODEL
        except FileNotFoundError:
            WHISPER_MODEL_ERROR = FileNotFoundError("Model missing")
            raise WHISPER_MODEL_ERROR
        except Exception as exc:
            WHISPER_MODEL_ERROR = RuntimeError("Model missing")
            raise WHISPER_MODEL_ERROR from exc


def warm_up_transcription_models():
    try:
        configure_ffmpeg_environment()
        return load_local_whisper_model()
    except Exception as exc:
        log_audio_event(f"Whisper warm-up failed: {exc}")
        return None


def convert_to_wav(input_file: str) -> str:
    if not os.path.exists(input_file):
        raise FileNotFoundError("Recording file not found")

    validate_audio_file(input_file)
    configure_ffmpeg_environment()

    workspace = create_audio_workspace(prefix="edusense_wav_")
    output_file = os.path.join(
        workspace,
        f"{os.path.splitext(os.path.basename(input_file))[0]}.wav",
    )

    ffmpeg_path = get_ffmpeg_path()
    log_audio_event(f"FFmpeg path: {ffmpeg_path}")
    log_audio_event(f"Input file: {input_file}")

    try:
        subprocess.run(
            [
                ffmpeg_path,
                "-y",
                "-i",
                input_file,
                "-ar",
                "16000",
                "-ac",
                "1",
                output_file,
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except FileNotFoundError as exc:
        cleanup_path(workspace)
        raise FileNotFoundError("FFmpeg not found") from exc
    except subprocess.CalledProcessError as exc:
        cleanup_path(workspace)
        raise RuntimeError("Transcription failed") from exc

    if not os.path.exists(output_file) or os.path.getsize(output_file) == 0:
        cleanup_path(workspace)
        raise RuntimeError("Transcription failed")

    return output_file


def transcribe_recording(file_path: str, selected_lang: str = "auto"):
    if not os.path.exists(file_path):
        raise FileNotFoundError("Recording file not found")

    validate_audio_file(file_path)
    configure_ffmpeg_environment()

    wav_path = None

    try:
        model = load_local_whisper_model()
        wav_path = convert_to_wav(file_path)

        transcribe_options = {"fp16": False}
        language = (selected_lang or "auto").strip().lower()
        if language and language != "auto":
            transcribe_options["language"] = language

        result = model.transcribe(wav_path, **transcribe_options)
        transcript = (result.get("text") or "").strip()
        detected_language = (result.get("language") or "").strip().lower()

        if not transcript:
            raise RuntimeError("Transcription failed")

        return transcript, detected_language, WHISPER_MODEL_NAME
    except FileNotFoundError:
        raise
    except RuntimeError as exc:
        if str(exc) in {"Model missing", "FFmpeg not found", "Transcription failed"}:
            raise
        raise RuntimeError("Transcription failed") from exc
    except ValueError:
        raise
    except Exception as exc:
        raise RuntimeError("Transcription failed") from exc
    finally:
        if wav_path:
            cleanup_path(os.path.dirname(wav_path))


def transcribe_audio_chunk(audio_path: str, selected_lang: str = "auto", voice_model: str = "auto"):
    del voice_model
    return transcribe_recording(audio_path, selected_lang=selected_lang)


def transcribe_full_lecture(audio_path: str, selected_lang: str = "auto", voice_model: str = "auto", chunk_seconds: int = 30):
    del voice_model, chunk_seconds
    transcript, detected_language, model_used = transcribe_recording(
        audio_path,
        selected_lang=selected_lang,
    )
    return transcript, detected_language, model_used, 1


def transcribe_audio(audio_path: str, selected_lang: str = "auto", voice_model: str = "auto") -> str:
    del voice_model
    transcript, _, _ = transcribe_recording(audio_path, selected_lang=selected_lang)
    return transcript
