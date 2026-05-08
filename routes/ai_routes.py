from flask import Blueprint, request, jsonify
from ai_router.router import process_request

ai_bp = Blueprint("ai", __name__, url_prefix="/api")

@ai_bp.route("/ask", methods=["POST"])
def ask():
    data = request.json

    user_input = data.get("input")
    task = data.get("task", "summarize")
    preferred_language = data.get("preferred_language")

    if not user_input or len(user_input.strip()) < 20:
        return jsonify({"error": "Lecture content too short"}), 400

    response = process_request(
        text=user_input,
        task=task,
        preferred_language=preferred_language
    )

    return jsonify(response)
