from config import MAX_WORDS

def build_prompt(text, task, question=None, output_language="en"):
    """
    Builds a prompt where:
    - task defines HOW to answer
    - question (optional) defines WHAT to focus on
    - output_language defines response language
    """

    if task == "summarize":
        instruction = "Summarize the following content."
    elif task == "explain":
        instruction = "Explain the following content clearly for a student."
    elif task == "exam_5":
        instruction = "Write a concise 5-mark exam answer based on the following content."
    elif task == "exam_10":
        instruction = "Write a detailed 10-mark exam answer based on the following content."
    elif task == "key_points":
        instruction = "Extract important key points from the following content."
    elif task == "qa":
        instruction = "Answer the question using ONLY the information from the content."
    else:
        instruction = "Process the following content."

    # 🔑 Question works for ALL modes
    if question:
        instruction += (
            "\n\nFocus specifically on answering the following question:\n"
            f"{question}"
        )

    # 🌍 Language control
    if output_language and output_language != "en":
        instruction += f"\n\nRespond in {output_language}."

    prompt = f"""
{instruction}

CONTENT:
{text}
"""

    return prompt.strip()
