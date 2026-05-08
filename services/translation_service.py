from google import genai
from config import GEMINI_KEYS

def translate_text(text, source_lang, target_lang):
    prompt = f"""
Translate the following text from {source_lang} to {target_lang}.
Preserve academic meaning. No explanations.

TEXT:
{text}
"""

    for key in GEMINI_KEYS:
        try:
            client = genai.Client(api_key=key)
            response = client.models.generate_content(
                model="gemini-1.5-pro",
                contents=prompt
            )
            return response.text
        except Exception:
            continue

    raise Exception("Translation failed")
