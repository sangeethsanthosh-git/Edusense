import os

from transcriber import transcribe_audio

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
AUDIO_PATH = os.path.join(BASE_DIR, "samble.webm")

print("Starting transcription...")
print("Audio file:", AUDIO_PATH)
result = transcribe_audio(AUDIO_PATH, selected_lang="en", voice_model="small")
print("Transcription finished.")
print(result)
