from groq import Groq
from config import GROQ_API_KEYS
from services.prompt_builder import build_prompt
import time
import re


# You can change this model
GROQ_MODEL = "llama-3.1-8b-instant"


def parse_retry_delay_seconds(error_text: str) -> int:
    """
    Groq sometimes returns:
    - "Please try again in 2s"
    - "retry after 5"
    - "Retry-After"
    This tries to extract seconds from text.
    """
    if not error_text:
        return 0

    t = error_text.lower()

    # "try again in 2s"
    m = re.search(r"in\s+(\d+)\s*s", t)
    if m:
        return int(m.group(1))

    # "retry after 5"
    m = re.search(r"retry[- ]after\s+(\d+)", t)
    if m:
        return int(m.group(1))

    return 0


def is_rate_limited(error_text: str) -> bool:
    if not error_text:
        return False
    t = error_text.lower()

    # Most common
    if "429" in t:
        return True
    if "rate limit" in t:
        return True

    # sometimes 503 for overload
    if "503" in t or "overloaded" in t:
        return True

    return False


def is_invalid_key(error_text: str) -> bool:
    if not error_text:
        return False
    t = error_text.lower()

    if "401" in t or "403" in t:
        return True
    if "invalid api key" in t:
        return True

    return False


def call_groq_once(api_key: str, prompt: str) -> str:
    client = Groq(api_key=api_key)

    # Groq uses chat.completions
    res = client.chat.completions.create(
        model=GROQ_MODEL,
        messages=[
            {"role": "system", "content": "You are EduSense, an AI academic assistant."},
            {"role": "user", "content": prompt}
        ],
        temperature=0.4,
        max_tokens=900
    )

    if not res or not res.choices:
        return ""

    text = (res.choices[0].message.content or "").strip()
    return text


def try_groq(text, task, question=None, output_language="en"):
    last_error = None

    prompt = build_prompt(
        text=text,
        task=task,
        question=question,
        output_language=output_language
    )

    for i, key in enumerate(GROQ_API_KEYS, start=1):
        try:
            print(f"[GROQ] Trying key {i}/{len(GROQ_API_KEYS)} {key[:6]}...")

            output = call_groq_once(key, prompt)

            if output and output.strip():
                return output.strip()

            raise Exception("Empty Groq response")

        except Exception as e:
            err = str(e)
            last_error = err
            print(f"[GROQ KEY FAILED] Key {i}/{len(GROQ_API_KEYS)} {key[:6]}... -> {err}")

            # -----------------------------
            # Rate limit -> wait and retry SAME key
            # -----------------------------
            if is_rate_limited(err):
                retry_sec = parse_retry_delay_seconds(err)

                # if no delay, wait a small default
                if retry_sec <= 0:
                    retry_sec = 4

                wait_time = min(retry_sec + 1, 12)
                print(f"[GROQ] Rate limited. Waiting {wait_time}s and retrying SAME key {i}...")
                time.sleep(wait_time)

                # retry SAME key once
                try:
                    output2 = call_groq_once(key, prompt)

                    if output2 and output2.strip():
                        return output2.strip()

                    raise Exception("Empty Groq response after retry")

                except Exception as e2:
                    err2 = str(e2)
                    last_error = err2
                    print(f"[GROQ] Retry failed for key {i}. Switching key... -> {err2}")
                    continue

            # -----------------------------
            # Invalid key -> switch
            # -----------------------------
            if is_invalid_key(err):
                print(f"[GROQ] Key {i} invalid/blocked. Switching key...")
                continue

            # other errors -> switch
            continue

    raise Exception(f"All Groq API keys exhausted. Last error: {last_error}")
