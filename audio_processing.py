"""Runtime path, storage, and FFmpeg helpers for EduSense."""

import os
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
APP_STORAGE_DIR = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else BASE_DIR
INSTANCE_DIR = os.path.join(APP_STORAGE_DIR, "instance")
RECORDINGS_DIR = os.path.join(APP_STORAGE_DIR, "recordings")
LEGACY_UPLOADS_DIR = os.path.join(APP_STORAGE_DIR, "uploads")
EXPORTS_DIR = os.path.join(APP_STORAGE_DIR, "exports")
LOGS_DIR = os.path.join(APP_STORAGE_DIR, "logs")
DB_PATH = os.path.join(INSTANCE_DIR, "edusense.db")
MIN_AUDIO_FILE_SIZE_BYTES = 5 * 1024
SUPPORTED_AUDIO_EXTENSIONS = {".webm", ".weba", ".wav", ".mp3", ".m4a", ".ogg"}

# Backwards-compatible aliases for older imports.
UPLOADS_DIR = LEGACY_UPLOADS_DIR
LEGACY_RECORDINGS_DIR = RECORDINGS_DIR


def resource_path(relative_path: str) -> str:
    base_path = getattr(sys, "_MEIPASS", os.path.abspath("."))
    return os.path.join(base_path, relative_path)


def storage_path(relative_path: str) -> str:
    return os.path.join(APP_STORAGE_DIR, relative_path)


def ensure_audio_directories():
    for path in (INSTANCE_DIR, RECORDINGS_DIR, EXPORTS_DIR, LOGS_DIR):
        os.makedirs(path, exist_ok=True)


def configure_ffmpeg_environment():
    ensure_audio_directories()

    ffmpeg_path = resource_path("ffmpeg")
    current_path = os.environ.get("PATH", "")
    known_paths = {part for part in current_path.split(os.pathsep) if part}

    if os.path.isdir(ffmpeg_path) and ffmpeg_path not in known_paths:
        os.environ["PATH"] = (
            f"{current_path}{os.pathsep}{ffmpeg_path}"
            if current_path
            else ffmpeg_path
        )


def log_audio_event(message: str):
    ensure_audio_directories()
    print(message)

    log_path = os.path.join(LOGS_DIR, "edusense.log")
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with open(log_path, "a", encoding="utf-8") as log_file:
        log_file.write(f"{timestamp} - {message}\n")


def get_ffmpeg_path() -> str:
    ffmpeg_path = resource_path(os.path.join("ffmpeg", "ffmpeg.exe"))
    if not os.path.exists(ffmpeg_path):
        raise FileNotFoundError("FFmpeg not found")
    return ffmpeg_path


def timestamp_filename(prefix: str = "lecture", extension: str = ".webm") -> str:
    timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S_%f")
    return f"{prefix}_{timestamp}{extension}"


def safe_audio_extension(filename: str | None, default: str = ".webm") -> str:
    extension = os.path.splitext(filename or "")[1].lower()
    if extension in SUPPORTED_AUDIO_EXTENSIONS:
        return extension
    return default


def create_audio_workspace(prefix: str = "edusense_audio_") -> str:
    ensure_audio_directories()
    return tempfile.mkdtemp(prefix=prefix, dir=APP_STORAGE_DIR)


def cleanup_path(path: str | None):
    if not path:
        return

    if os.path.isdir(path):
        shutil.rmtree(path, ignore_errors=True)
    elif os.path.exists(path):
        os.remove(path)


def validate_audio_file(file_path: str):
    if not os.path.exists(file_path):
        raise FileNotFoundError("Recording file not found")

    if os.path.getsize(file_path) <= MIN_AUDIO_FILE_SIZE_BYTES:
        raise ValueError("Audio file too short or invalid")


def run_ffmpeg(command: list[str], error_message: str):
    try:
        subprocess.run(
            command,
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except FileNotFoundError as exc:
        raise FileNotFoundError("FFmpeg not found") from exc
    except subprocess.CalledProcessError as exc:
        raise RuntimeError(error_message) from exc


def next_recording_path(filename: str) -> str:
    ensure_audio_directories()
    safe_name = os.path.basename(filename or "").strip() or timestamp_filename()
    target_path = os.path.join(RECORDINGS_DIR, safe_name)

    if not os.path.exists(target_path):
        return target_path

    stem, extension = os.path.splitext(safe_name)
    extension = extension.lower() if extension.lower() in SUPPORTED_AUDIO_EXTENSIONS else ".webm"
    return os.path.join(RECORDINGS_DIR, timestamp_filename(prefix=stem or "lecture", extension=extension))


def migrate_legacy_recordings() -> list[str]:
    ensure_audio_directories()
    moved_paths: list[str] = []

    if not os.path.isdir(LEGACY_UPLOADS_DIR):
        return moved_paths

    for filename in os.listdir(LEGACY_UPLOADS_DIR):
        source_path = os.path.join(LEGACY_UPLOADS_DIR, filename)
        if not os.path.isfile(source_path):
            continue

        if os.path.splitext(filename)[1].lower() not in SUPPORTED_AUDIO_EXTENSIONS:
            continue

        target_path = next_recording_path(filename)
        if os.path.normcase(os.path.abspath(source_path)) == os.path.normcase(os.path.abspath(target_path)):
            continue

        shutil.move(source_path, target_path)
        moved_paths.append(target_path)

    return moved_paths
