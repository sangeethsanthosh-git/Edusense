from ai_router.gemini_handler import try_gemini
from ai_router.groq_handler import try_groq
from ai_router.local_handler import try_local
from services.language_utils import detect_language
from services.chunker import chunk_text
from utils.logger import log_event


def build_response(provider, lang, output_language, task, output, warning=None):
    return {
        "provider": provider,
        "input_language": lang,
        "output_language": output_language,
        "task": task,
        "response": output,
        "warning": warning,
    }


def process_request(text, task, question=None, output_language="en", prefer_offline=False):
    lang = detect_language(text)
    normalized_task = (task or "summarize").strip().lower()

    if prefer_offline:
        try:
            output = try_local(text, normalized_task, question, output_language)
            return build_response(
                "offline-local",
                lang,
                output_language,
                normalized_task,
                output,
                "Offline local note generation was used.",
            )
        except Exception as e:
            log_event(f"offline local failed: {e}")

    if normalized_task == "qa" and len(text.split()) > 1200:
        chunks = chunk_text(text)

        for chunk in chunks:
            try:
                answer = try_gemini(chunk, normalized_task, question, output_language)
                if "Not found in the provided material" not in answer:
                    return build_response(
                        "gemini",
                        lang,
                        output_language,
                        normalized_task,
                        answer,
                        "Answer derived using chunked context",
                    )
            except Exception as e:
                log_event(f"chunk failed: {e}")

        return build_response(
            "gemini",
            lang,
            output_language,
            normalized_task,
            "Not found in the provided material.",
            "Searched across document chunks",
        )

    for fn, name in [
        (try_gemini, "gemini"),
        (try_groq, "groq"),
    ]:
        try:
            output = fn(text, normalized_task, question, output_language)
            return build_response(name, lang, output_language, normalized_task, output)
        except Exception as e:
            log_event(f"{name} failed: {e}")

    try:
        output = try_local(text, normalized_task, question, output_language)
        return build_response(
            "offline-local",
            lang,
            output_language,
            normalized_task,
            output,
            "Offline local note generation was used.",
        )
    except Exception as e:
        log_event(f"offline local failed: {e}")
        raise Exception(
            "All AI providers are currently unavailable, and offline note generation failed."
        ) from e
