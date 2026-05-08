from collections import Counter
import re

from services.language_utils import detect_language

STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "because", "been", "by", "can",
    "for", "from", "had", "has", "have", "if", "in", "into", "is", "it", "its",
    "of", "on", "or", "that", "the", "their", "there", "these", "this", "to",
    "was", "were", "will", "with", "you", "your",
}

HEADINGS = {
    "en": {
        "title": "Lecture Notes",
        "overview": "Overview",
        "points": "Key Points",
        "terms": "Important Terms",
        "revision": "Revision Prompts",
        "answer": "Answer",
        "focus": "Focus",
        "note": "Offline note",
    },
    "hi": {
        "title": "व्याख्यान नोट्स",
        "overview": "सारांश",
        "points": "मुख्य बिंदु",
        "terms": "महत्वपूर्ण शब्द",
        "revision": "दोहराने के संकेत",
        "answer": "उत्तर",
        "focus": "मुख्य फोकस",
        "note": "ऑफलाइन नोट",
    },
    "ta": {
        "title": "விரிவுரை குறிப்புகள்",
        "overview": "சுருக்கம்",
        "points": "முக்கிய அம்சங்கள்",
        "terms": "முக்கிய சொற்கள்",
        "revision": "மறுபார்வை கேள்விகள்",
        "answer": "பதில்",
        "focus": "கவனம்",
        "note": "ஆஃப்லைன் குறிப்பு",
    },
    "ml": {
        "title": "ലക്ചർ നോട്ട്സ്",
        "overview": "സാരാംശം",
        "points": "പ്രധാന ആശയങ്ങൾ",
        "terms": "പ്രധാന പദങ്ങൾ",
        "revision": "പുനഃപരിശീലന സൂചനകൾ",
        "answer": "ഉത്തരം",
        "focus": "ശ്രദ്ധാകേന്ദ്രം",
        "note": "ഓഫ്‌ലൈൻ കുറിപ്പ്",
    },
}


def normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def get_labels(output_language: str) -> dict:
    return HEADINGS.get((output_language or "en").strip().lower(), HEADINGS["en"])


def split_sentences(text: str) -> list[str]:
    prepared = re.sub(r"[\r\n]+", " ", text or "")
    candidates = re.split(r"(?<=[.!?।])\s+|(?<=[;:])\s+", prepared)
    return [sentence.strip() for sentence in candidates if len(sentence.strip().split()) >= 5]


def tokenize(text: str) -> list[str]:
    words = re.findall(r"\b\w+\b", (text or "").lower(), flags=re.UNICODE)
    return [
        word for word in words
        if len(word) > 2 and not word.isdigit() and word not in STOPWORDS
    ]


def score_sentences(sentences: list[str], question: str | None = None) -> list[str]:
    if not sentences:
        return []

    frequencies = Counter(tokenize(" ".join(sentences)))
    question_terms = set(tokenize(question or ""))
    scored_sentences = []

    for index, sentence in enumerate(sentences):
        words = tokenize(sentence)
        if not words:
            continue

        score = sum(frequencies[word] for word in words) / len(words)
        if question_terms:
            score += sum(2 for word in words if word in question_terms)
        scored_sentences.append((score, index, sentence))

    scored_sentences.sort(key=lambda item: item[0], reverse=True)
    return [sentence for _, _, sentence in scored_sentences]


def select_sentences(sentences: list[str], limit: int, question: str | None = None) -> list[str]:
    ranked = score_sentences(sentences, question=question)[:limit]
    chosen = set(ranked)
    ordered = [sentence for sentence in sentences if sentence in chosen]
    return ordered[:limit]


def extract_keywords(text: str, limit: int = 8) -> list[str]:
    keywords = []

    for word, _ in Counter(tokenize(text)).most_common(limit * 2):
        if word not in keywords:
            keywords.append(word)
        if len(keywords) >= limit:
            break

    return keywords


def build_revision_prompts(keywords: list[str]) -> list[str]:
    if not keywords:
        return [
            "Revisit the main idea of the lecture and explain it in your own words.",
            "Review the examples or definitions mentioned in the lecture.",
            "Connect the topic to a real classroom or exam scenario.",
        ]

    prompts = []
    for keyword in keywords[:3]:
        prompts.append(f"Explain the role of {keyword} in this lecture.")
    prompts.append("Review the sequence of ideas covered in the lecture.")
    return prompts


def build_structured_notes(text: str, output_language: str = "en", question: str | None = None) -> str:
    normalized = normalize_text(text)
    labels = get_labels(output_language)
    transcript_language = detect_language(normalized)
    sentences = split_sentences(normalized)
    if not sentences and normalized:
        sentences = [normalized]
    overview = select_sentences(sentences, limit=3, question=question)
    key_points = select_sentences(sentences, limit=7, question=question)
    keywords = extract_keywords(normalized, limit=8)
    revision_prompts = build_revision_prompts(keywords)

    sections = [labels["title"], ""]

    if question:
        sections.extend([
            labels["focus"],
            f"- {question.strip()}",
            "",
        ])

    sections.extend([
        labels["overview"],
        *([f"- {item}" for item in overview] or ["- No clear overview could be extracted."]),
        "",
        labels["points"],
        *([f"- {item}" for item in key_points] or ["- No key points could be extracted."]),
        "",
        labels["terms"],
        *([f"- {item}" for item in keywords] or ["- No important terms detected."]),
        "",
        labels["revision"],
        *[f"- {item}" for item in revision_prompts],
    ])

    if output_language in {"hi", "ta", "ml"} and transcript_language not in {"hi", "ta", "ml"}:
        sections.extend([
            "",
            f"{labels['note']}: content stays close to the lecture language in offline mode.",
        ])

    return "\n".join(sections).strip()


def build_key_points(text: str, output_language: str = "en") -> str:
    labels = get_labels(output_language)
    normalized = normalize_text(text)
    sentences = split_sentences(normalized)
    if not sentences and normalized:
        sentences = [normalized]
    points = select_sentences(sentences, limit=8)
    lines = [labels["points"], ""]
    lines.extend([f"- {item}" for item in points] or ["- No key points available."])
    return "\n".join(lines).strip()


def build_summary(text: str, output_language: str = "en", question: str | None = None) -> str:
    labels = get_labels(output_language)
    normalized = normalize_text(text)
    sentences = split_sentences(normalized)
    if not sentences and normalized:
        sentences = [normalized]
    summary_sentences = select_sentences(sentences, limit=4, question=question)
    lines = [labels["overview"], ""]
    lines.extend([f"- {item}" for item in summary_sentences] or ["- No summary available."])
    return "\n".join(lines).strip()


def build_explanation(text: str, output_language: str = "en", question: str | None = None) -> str:
    labels = get_labels(output_language)
    normalized = normalize_text(text)
    sentences = split_sentences(normalized)
    if not sentences and normalized:
        sentences = [normalized]
    selected = select_sentences(sentences, limit=5, question=question)
    explanation = " ".join(selected).strip()

    if not explanation:
        explanation = normalized[:700] or "No explanation available."

    if question and question.strip():
        return f"{labels['focus']}: {question.strip()}\n\n{explanation}"

    return explanation


def build_exam_answer(text: str, output_language: str = "en", detail: str = "short") -> str:
    labels = get_labels(output_language)
    normalized = normalize_text(text)
    sentences = split_sentences(normalized)
    if not sentences and normalized:
        sentences = [normalized]
    limit = 5 if detail == "short" else 9
    selected = select_sentences(sentences, limit=limit)
    paragraph = " ".join(selected) if selected else normalized[:700]
    return "\n".join([
        labels["answer"],
        "",
        paragraph.strip() or "No answer could be generated offline.",
    ]).strip()


def answer_question(text: str, question: str | None, output_language: str = "en") -> str:
    labels = get_labels(output_language)
    if not question or not question.strip():
        return "Offline Q&A needs a question."

    normalized = normalize_text(text)
    sentences = split_sentences(normalized)
    if not sentences and normalized:
        sentences = [normalized]
    selected = select_sentences(sentences, limit=4, question=question)
    answer = " ".join(selected).strip()

    if not answer:
        answer = "The answer could not be located clearly in the provided lecture text."

    return "\n".join([
        labels["answer"],
        "",
        answer,
    ]).strip()


def try_local(text, task, question=None, output_language="en"):
    task_name = (task or "summarize").strip().lower()

    if task_name in {"lecture_notes", "notes"}:
        return build_structured_notes(text, output_language=output_language, question=question)

    if task_name == "summarize":
        return build_summary(text, output_language=output_language, question=question)

    if task_name == "key_points":
        return build_key_points(text, output_language=output_language)

    if task_name == "explain":
        return build_explanation(text, output_language=output_language, question=question)

    if task_name == "exam_5":
        return build_exam_answer(text, output_language=output_language, detail="short")

    if task_name == "exam_10":
        return build_exam_answer(text, output_language=output_language, detail="long")

    if task_name == "qa":
        return answer_question(text, question, output_language=output_language)

    return build_structured_notes(text, output_language=output_language, question=question)
