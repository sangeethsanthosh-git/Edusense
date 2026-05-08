from google import genai

from config import GEMINI_API_KEYS


if not GEMINI_API_KEYS:
    raise SystemExit("Set GEMINI_API_KEYS in .env before listing models.")


client = genai.Client(api_key=GEMINI_API_KEYS[0])

for model in client.models.list():
    print("MODEL NAME:", model.name)
    print("RAW MODEL OBJECT:", model)
    print("-" * 40)
