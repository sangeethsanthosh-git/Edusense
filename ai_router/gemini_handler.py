from google import genai
from config import GEMINI_API_KEYS
from services.prompt_builder import build_prompt
import time
import re


def parse_retry_delay_seconds(error_text: str) -> int:
    """
    Extracts retry delay from Gemini error message.
    Works for:
    - retryDelay: '47s'
    - Please retry in 47.844s
    """
    if not error_text:
        return 0

    # retryDelay: '47s'
    m = re.search(r"retryDelay['\"]?\s*:\s*['\"](\d+)s['\"]", error_text)
    if m:
        return int(m.group(1))

    # Please retry in 47.844s
    m = re.search(r"retry in\s+(\d+(\.\d+)?)s", error_text.lower())
    if m:
        return int(float(m.group(1)))

    return 0


def is_daily_quota_exhausted(error_text: str) -> bool:
    """
    Detects daily quota exhaustion vs temporary throttling.
    """
    if not error_text:
        return False

    t = error_text.lower()

    # Gemini quota metric names
    if "generaterequestsperday" in t:
        return True

    # Common phrases
    if "requests per day" in t:
        return True

    if "per day" in t and "quota" in t:
        return True

    return False


def is_resource_exhausted_429(error_text: str) -> bool:
    if not error_text:
        return False
    t = error_text.lower()
    return ("429" in t) and ("resource_exhausted" in t)


def is_invalid_key(error_text: str) -> bool:
    if not error_text:
        return False
    t = error_text.lower()
    return ("401" in t) or ("403" in t) or ("api key not valid" in t)


def try_gemini(text, task, question=None, output_language="en"):
    last_error = None

    prompt = build_prompt(
        text=text,
        task=task,
        question=question,
        output_language=output_language
    )

    for i, key in enumerate(GEMINI_API_KEYS, start=1):
        try:
            client = genai.Client(api_key=key)

            response = client.models.generate_content(
                model="models/gemini-2.5-flash",
                contents=prompt
            )

            if response and response.text and response.text.strip():
                return response.text.strip()

            raise Exception("Empty Gemini response")

        except Exception as e:
            err = str(e)
            last_error = err

            print(f"[GEMINI KEY FAILED] Key {i}/{len(GEMINI_API_KEYS)} {key[:6]}... -> {err}")

            # -----------------------------
            # If temporary 429 -> WAIT SAME KEY
            # -----------------------------
            if is_resource_exhausted_429(err):
                retry_sec = parse_retry_delay_seconds(err)

                # If Gemini gave retry delay -> don't switch key
                if retry_sec > 0:
                    wait_time = retry_sec + 1
                    print(f"[GEMINI] Temporary limit. Waiting {wait_time}s and retrying SAME key {i}...")
                    time.sleep(wait_time)

                    # retry SAME key once
                    try:
                        response2 = client.models.generate_content(
                            model="models/gemini-2.5-flash",
                            contents=prompt
                        )

                        if response2 and response2.text and response2.text.strip():
                            return response2.text.strip()

                        raise Exception("Empty Gemini response after retry")

                    except Exception as e2:
                        err2 = str(e2)
                        last_error = err2

                        print(f"[GEMINI] Retry failed for key {i}. -> {err2}")

                        # If daily quota exhausted -> switch
                        if is_daily_quota_exhausted(err2):
                            print(f"[GEMINI] Key {i} DAILY quota exhausted. Switching key...")
                            continue

                        # Still failing -> switch key
                        print(f"[GEMINI] Key {i} still failing. Switching key...")
                        continue

                # If no retryDelay, assume quota might be daily -> switch
                if is_daily_quota_exhausted(err):
                    print(f"[GEMINI] Key {i} DAILY quota exhausted. Switching key...")
                    continue

                print(f"[GEMINI] 429 without retryDelay. Switching key...")
                continue

            # -----------------------------
            # Invalid key -> switch
            # -----------------------------
            if is_invalid_key(err):
                print(f"[GEMINI] Key {i} invalid/blocked. Switching key...")
                continue

            # Other errors -> switch
            continue

    # 🚨 All keys exhausted
    raise Exception(f"All Gemini API keys exhausted. Last error: {last_error}")
