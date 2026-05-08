from flask import (
    Flask, render_template, request, session,
    send_file, jsonify, redirect, url_for
)

from routes.ai_routes import ai_bp
from ai_router.router import process_request
from services.pdf_utils import extract_text_from_pdf
from services.language_utils import detect_language
from datetime import datetime
from threading import Lock

import io
import os
import re
import sys
from pathlib import Path

from config import APP_SECRET_KEY

# PDF / Word export libs
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet
from docx import Document
from xml.sax.saxutils import escape

from audio_processing import (
    DB_PATH,
    EXPORTS_DIR,
    RECORDINGS_DIR,
    cleanup_path,
    configure_ffmpeg_environment,
    create_audio_workspace,
    ensure_audio_directories,
    log_audio_event,
    migrate_legacy_recordings,
    safe_audio_extension,
    timestamp_filename,
)
from transcriber import (
    transcribe_audio_chunk,
    transcribe_full_lecture,
    warm_up_transcription_models,
)

# DB models
from models import db, ChatSession, ChatMessage, LectureRecording


def resource_path(relative_path):
    try:
        base_path = sys._MEIPASS
    except Exception:
        base_path = os.path.abspath(".")
    return os.path.join(base_path, relative_path)


TEMPLATE_DIR = resource_path("templates")
STATIC_DIR = resource_path("static")
SUPPORTED_RECORDING_EXTENSIONS = {".webm", ".weba", ".wav", ".mp3", ".m4a", ".ogg"}
LIVE_TRANSCRIPT_LOCK = Lock()
LIVE_TRANSCRIPT_STATE = {
    "text": "",
    "updated_at": None,
    "chunks_processed": 0,
}


def ensure_runtime_directories():
    ensure_audio_directories()
    configure_ffmpeg_environment()


def save_temp_audio_file(uploaded_file, default_extension: str = ".webm") -> str:
    ensure_runtime_directories()
    workspace = create_audio_workspace(prefix="edusense_upload_")
    extension = safe_audio_extension(uploaded_file.filename, default=default_extension)
    temp_path = os.path.join(workspace, f"input{extension}")
    uploaded_file.save(temp_path)
    return temp_path


def build_error_response(message: str, status_code: int):
    return jsonify({
        "success": False,
        "status": "error",
        "message": message,
        "error": message,
    }), status_code


def build_transcription_error_response(error: Exception):
    message = str(error) or "Transcription failed"
    status_code = 500

    if message in {"Recording file not found", "Model missing", "FFmpeg not found"}:
        status_code = 404
    elif message == "Audio file too short or invalid":
        status_code = 400

    return build_error_response(message, status_code)


def normalize_disk_path(file_path: str) -> str:
    return os.path.normcase(os.path.abspath(file_path))


def sanitize_filename(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", (value or "").strip())
    cleaned = re.sub(r"_+", "_", cleaned).strip("_")
    return cleaned or "edusense_notes"


def guess_recording_mime_type(filename: str) -> str:
    extension = os.path.splitext(filename)[1].lower()
    return {
        ".wav": "audio/wav",
        ".mp3": "audio/mpeg",
        ".m4a": "audio/mp4",
        ".ogg": "audio/ogg",
        ".weba": "audio/webm",
        ".webm": "audio/webm",
    }.get(extension, "audio/webm")


def derive_recording_title_from_filename(filename: str) -> str:
    stem = os.path.splitext(filename)[0]
    cleaned = re.sub(r"[_-]+", " ", stem).strip()
    return cleaned or "Lecture Recording"


def ensure_persistent_recording_filename() -> str:
    return timestamp_filename(prefix="lecture", extension=".webm")


def sync_recordings_from_disk():
    ensure_runtime_directories()
    migrate_legacy_recordings()

    recordings = LectureRecording.query.all()
    known_paths = {
        normalize_disk_path(recording.file_path): recording
        for recording in recordings
    }
    disk_paths = set()

    if os.path.isdir(RECORDINGS_DIR):
        for filename in os.listdir(RECORDINGS_DIR):
            file_path = os.path.join(RECORDINGS_DIR, filename)
            if not os.path.isfile(file_path):
                continue

            if os.path.splitext(filename)[1].lower() not in SUPPORTED_RECORDING_EXTENSIONS:
                continue

            normalized_path = normalize_disk_path(file_path)
            disk_paths.add(normalized_path)

            if normalized_path in known_paths:
                continue

            created_at = datetime.utcfromtimestamp(os.path.getmtime(file_path))
            db.session.add(LectureRecording(
                title=derive_recording_title_from_filename(filename),
                filename=filename,
                file_path=file_path,
                mime_type=guess_recording_mime_type(filename),
                created_at=created_at,
                updated_at=created_at,
            ))

    removed = False
    for normalized_path, recording in known_paths.items():
        if normalized_path not in disk_paths and not os.path.exists(recording.file_path):
            db.session.delete(recording)
            removed = True

    if db.session.new or removed:
        db.session.commit()


ensure_runtime_directories()


app = Flask(__name__, template_folder=TEMPLATE_DIR, static_folder=STATIC_DIR)
app.secret_key = APP_SECRET_KEY
app.register_blueprint(ai_bp)

# =========================
# DATABASE CONFIG
# =========================
app.config["SQLALCHEMY_DATABASE_URI"] = f"sqlite:///{Path(DB_PATH).as_posix()}"
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db.init_app(app)

with app.app_context():
    db.create_all()
    sync_recordings_from_disk()
    warm_up_transcription_models()


@app.context_processor
def inject_sidebar_sessions():
    try:
        sessions = ChatSession.query.order_by(ChatSession.updated_at.desc()).limit(20).all()
        return {"sidebar_sessions": sessions}
    except Exception:
        return {"sidebar_sessions": []}

# =========================
# WHISPER MODELS (LOAD ONCE, FROM LOCAL FILES)
# =========================


# =========================
# HELPERS
# =========================
def clean_voice_text(text: str) -> str:
    """Remove junk symbols so Whisper output + spoken text is clean."""
    if not text:
        return ""

    text = re.sub(r"[@#$%^&*_=+<>[\]{}|~]+", " ", text)
    text = re.sub(r"[\"'`]+", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def looks_bad_transcript(text: str) -> bool:
    """If transcript is too short or junky, treat as bad."""
    if not text:
        return True
    t = text.strip()
    if len(t) < 10:
        return True
    bad_chars = sum(1 for c in t if c in "@#$%^&*_=+<>[]{}|~")
    return bad_chars >= 3


def generate_title(text_value: str, question_value: str) -> str:
    if question_value and question_value.strip():
        q = question_value.strip()
        return q[:60] + ("..." if len(q) > 60 else "")

    if text_value and text_value.strip():
        words = text_value.strip().split()
        short = " ".join(words[:7])
        return short + ("..." if len(words) > 7 else "")

    return "New Session"


def reset_live_transcript():
    with LIVE_TRANSCRIPT_LOCK:
        LIVE_TRANSCRIPT_STATE["text"] = ""
        LIVE_TRANSCRIPT_STATE["updated_at"] = datetime.utcnow().isoformat()
        LIVE_TRANSCRIPT_STATE["chunks_processed"] = 0
        return dict(LIVE_TRANSCRIPT_STATE)


def append_live_transcript(chunk_text: str):
    cleaned_chunk = clean_voice_text(chunk_text)

    with LIVE_TRANSCRIPT_LOCK:
        if cleaned_chunk:
            LIVE_TRANSCRIPT_STATE["text"] = (
                f"{LIVE_TRANSCRIPT_STATE['text']} {cleaned_chunk}".strip()
            )
            LIVE_TRANSCRIPT_STATE["chunks_processed"] += 1

        LIVE_TRANSCRIPT_STATE["updated_at"] = datetime.utcnow().isoformat()
        return dict(LIVE_TRANSCRIPT_STATE)


def get_live_transcript_state():
    with LIVE_TRANSCRIPT_LOCK:
        return dict(LIVE_TRANSCRIPT_STATE)


def transcribe_full_lecture_file(file_path: str, selected_lang: str = "auto", voice_model: str = "auto"):
    transcript, detected_lang, used_model, chunk_count = transcribe_full_lecture(
        file_path,
        selected_lang=selected_lang,
        voice_model=voice_model,
        chunk_seconds=30,
    )
    return clean_voice_text(transcript), detected_lang, used_model, chunk_count


def get_or_create_notes_session(recording: LectureRecording, transcript: str, notes: str, provider: str, output_language: str):
    note_session = None

    if recording.chat_session_id:
        note_session = ChatSession.query.get(recording.chat_session_id)

    if note_session is None:
        note_session = ChatSession(
            title=recording.title or generate_title(transcript, ""),
            transcript=transcript,
            output_language=output_language,
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow()
        )
        db.session.add(note_session)
        db.session.flush()
    else:
        note_session.title = recording.title or note_session.title
        note_session.transcript = transcript
        note_session.output_language = output_language
        note_session.updated_at = datetime.utcnow()

    first_user_message = ChatMessage.query.filter_by(
        session_id=note_session.id,
        role="user"
    ).first()
    first_assistant_message = ChatMessage.query.filter_by(
        session_id=note_session.id,
        role="assistant"
    ).order_by(ChatMessage.created_at.asc()).first()

    if first_assistant_message and not first_user_message:
        first_assistant_message.content = notes
        first_assistant_message.provider = provider
        first_assistant_message.spoken_content = None
    elif first_assistant_message is None:
        db.session.add(ChatMessage(
            session_id=note_session.id,
            role="assistant",
            content=notes,
            spoken_content=None,
            provider=provider,
            created_at=datetime.utcnow()
        ))

    recording.transcript = transcript
    recording.notes = notes
    recording.provider = provider
    recording.output_language = output_language
    recording.chat_session_id = note_session.id
    recording.updated_at = datetime.utcnow()

    db.session.commit()
    return note_session


def get_recording_for_session(session_id: int):
    return LectureRecording.query.filter_by(chat_session_id=session_id).order_by(
        LectureRecording.updated_at.desc()
    ).first()


def recording_to_dict(recording: LectureRecording):
    payload = {
        "id": recording.id,
        "title": recording.title,
        "filename": recording.filename,
        "mime": recording.mime_type,
        "created_at": int(recording.created_at.timestamp() * 1000),
        "audio_url": url_for("serve_recording_audio", recording_id=recording.id),
        "notes_ready": bool((recording.notes or "").strip()),
        "session_id": recording.chat_session_id,
    }

    if recording.chat_session_id:
        payload["session_url"] = url_for("chat", session_id=recording.chat_session_id)
        payload["export_urls"] = {
            "txt": url_for("export_notes", session_id=recording.chat_session_id, file_format="txt"),
            "pdf": url_for("export_notes", session_id=recording.chat_session_id, file_format="pdf"),
            "md": url_for("export_notes", session_id=recording.chat_session_id, file_format="md"),
        }

    return payload


def build_notes_export_data(note_session: ChatSession, recording: LectureRecording | None = None):
    messages = ChatMessage.query.filter_by(session_id=note_session.id).order_by(
        ChatMessage.created_at.asc()
    ).all()

    notes_text = ((recording.notes if recording else None) or "").strip()
    if not notes_text:
        assistant_messages = [msg.content.strip() for msg in messages if msg.role == "assistant" and msg.content.strip()]
        notes_text = assistant_messages[0] if assistant_messages else note_session.transcript.strip()

    transcript_text = ((recording.transcript if recording else None) or note_session.transcript or "").strip()
    include_conversation = any(msg.role == "user" for msg in messages) or len(messages) > 1

    return {
        "title": note_session.title or "EduSense Lecture Notes",
        "session_id": note_session.id,
        "date_text": note_session.updated_at.strftime("%d-%m-%Y %H:%M"),
        "provider": (recording.provider if recording else None) or "unknown",
        "output_language": (recording.output_language if recording else None) or note_session.output_language,
        "notes_text": notes_text,
        "transcript_text": transcript_text,
        "messages": messages,
        "include_conversation": include_conversation,
    }


def write_notes_text_export(export_path: str, export_data: dict):
    lines = [
        "EduSense Lecture Notes",
        f"Title: {export_data['title']}",
        f"Session ID: {export_data['session_id']}",
        f"Date: {export_data['date_text']}",
        f"Language: {export_data['output_language']}",
        f"Provider: {export_data['provider']}",
        "",
        "Notes",
        "-----",
        export_data["notes_text"] or "No notes available.",
        "",
        "Lecture Transcript",
        "------------------",
        export_data["transcript_text"] or "No transcript available.",
    ]

    if export_data["include_conversation"]:
        lines.extend(["", "Conversation", "------------"])
        for message in export_data["messages"]:
            lines.append(f"{message.role.title()}: {message.content}")
            lines.append("")

    with open(export_path, "w", encoding="utf-8") as export_file:
        export_file.write("\n".join(lines).strip() + "\n")


def write_notes_markdown_export(export_path: str, export_data: dict):
    parts = [
        "# EduSense Lecture Notes",
        "",
        f"- Title: {export_data['title']}",
        f"- Session ID: {export_data['session_id']}",
        f"- Date: {export_data['date_text']}",
        f"- Language: {export_data['output_language']}",
        f"- Provider: {export_data['provider']}",
        "",
        "## Notes",
        "",
        export_data["notes_text"] or "No notes available.",
        "",
        "## Lecture Transcript",
        "",
        export_data["transcript_text"] or "No transcript available.",
    ]

    if export_data["include_conversation"]:
        parts.extend(["", "## Conversation", ""])
        for message in export_data["messages"]:
            parts.append(f"### {message.role.title()}")
            parts.append("")
            parts.append(message.content or "")
            parts.append("")

    with open(export_path, "w", encoding="utf-8") as export_file:
        export_file.write("\n".join(parts).strip() + "\n")


def add_pdf_paragraphs(story: list, text: str, style):
    for block in [part.strip() for part in (text or "").split("\n\n") if part.strip()]:
        story.append(Paragraph(escape(block).replace("\n", "<br/>"), style))
        story.append(Spacer(1, 8))


def write_notes_pdf_export(export_path: str, export_data: dict):
    doc = SimpleDocTemplate(export_path)
    styles = getSampleStyleSheet()
    story = [
        Paragraph("<b>EduSense Lecture Notes</b>", styles["Title"]),
        Spacer(1, 10),
        Paragraph(f"Title: {escape(export_data['title'])}", styles["Normal"]),
        Paragraph(f"Session ID: {export_data['session_id']}", styles["Normal"]),
        Paragraph(f"Date: {export_data['date_text']}", styles["Normal"]),
        Paragraph(f"Language: {escape(export_data['output_language'])}", styles["Normal"]),
        Paragraph(f"Provider: {escape(export_data['provider'])}", styles["Normal"]),
        Spacer(1, 12),
        Paragraph("<b>Notes</b>", styles["Heading2"]),
        Spacer(1, 6),
    ]

    add_pdf_paragraphs(story, export_data["notes_text"] or "No notes available.", styles["Normal"])
    story.append(Paragraph("<b>Lecture Transcript</b>", styles["Heading2"]))
    story.append(Spacer(1, 6))
    add_pdf_paragraphs(story, export_data["transcript_text"] or "No transcript available.", styles["Normal"])

    if export_data["include_conversation"]:
        story.append(Paragraph("<b>Conversation</b>", styles["Heading2"]))
        story.append(Spacer(1, 6))
        for message in export_data["messages"]:
            story.append(Paragraph(f"<b>{escape(message.role.title())}</b>", styles["Normal"]))
            add_pdf_paragraphs(story, message.content or "", styles["Normal"])

    doc.build(story)


# =========================
# HOME
# =========================
@app.route("/", methods=["GET", "POST"])
def home():
    result = None
    text_value = ""
    task_value = "summarize"
    output_language = "en"
    question_value = ""

    if request.method == "POST":
        task_value = request.form.get("task", "summarize")
        question_value = request.form.get("question", "").strip()
        output_language = request.form.get("output_language", "en")

        # PDF has priority
        if "pdf_file" in request.files and request.files["pdf_file"].filename:
            text_value = extract_text_from_pdf(request.files["pdf_file"])
        else:
            text_value = request.form.get("input_text", "")

        if text_value:
            try:
                result = process_request(
                    text=text_value,
                    task=task_value,
                    question=question_value,
                    output_language=output_language
                )
            except Exception as e:
                result = {
                    "provider": "none",
                    "input_language": detect_language(text_value),
                    "output_language": output_language,
                    "task": task_value,
                    "response": str(e),
                    "warning": "No AI provider available"
                }

    # Store latest result for export
    if result and "response" in result:
        session["last_result"] = {
            "time": datetime.now().strftime("%d-%m-%Y %H:%M"),
            "task": result["task"],
            "language": result["output_language"],
            "provider": result["provider"],
            "response": result["response"]
        }

    return render_template(
        "index.html",
        result=result,
        text_value=text_value,
        task_value=task_value,
        output_language=output_language,
        question_value=question_value
    )


# =========================
# CREATE SESSION FROM TEXT
# =========================
@app.route("/create_session_from_text", methods=["POST"])
def create_session_from_text():
    text_value = request.form.get("input_text", "").strip()
    output_language = request.form.get("output_language", "en").strip()

    if not text_value:
        return redirect(url_for("home"))

    title = generate_title(text_value, "")

    s = ChatSession(
        title=title,
        transcript=text_value,
        output_language=output_language,
        created_at=datetime.utcnow(),
        updated_at=datetime.utcnow()
    )

    db.session.add(s)
    db.session.commit()

    return redirect(url_for("chat", session_id=s.id))


# =========================
# HISTORY
# =========================
@app.route("/history")
def history():
    sessions = ChatSession.query.order_by(ChatSession.updated_at.desc()).all()
    return render_template("history.html", sessions=sessions)


# =========================
# DELETE SESSION
# =========================
@app.route("/delete_session/<int:session_id>", methods=["POST"])
def delete_session(session_id):
    s = ChatSession.query.get_or_404(session_id)

    ChatMessage.query.filter_by(session_id=s.id).delete()
    db.session.delete(s)
    db.session.commit()

    return redirect(url_for("history"))


# =========================
# CHAT VIEW
# =========================
@app.route("/chat/<int:session_id>", methods=["GET", "POST"])
def chat(session_id):
    s = ChatSession.query.get_or_404(session_id)

    if request.method == "POST":
        user_question = request.form.get("user_question", "").strip()

        if user_question:
            db.session.add(ChatMessage(
                session_id=s.id,
                role="user",
                content=user_question,
                provider=None,
                spoken_content=None,
                created_at=datetime.utcnow()
            ))
            db.session.commit()

            try:
                result = process_request(
                    text=s.transcript,
                    task="explain",
                    question=user_question,
                    output_language=s.output_language
                )

                ai_answer = (result.get("response") or "").strip()
                provider = result.get("provider", "unknown")

            except Exception as e:
                ai_answer = f"Error: {str(e)}"
                provider = "none"

            db.session.add(ChatMessage(
                session_id=s.id,
                role="assistant",
                content=ai_answer,
                spoken_content=None,
                provider=provider,
                created_at=datetime.utcnow()
            ))

            s.updated_at = datetime.utcnow()
            db.session.commit()

        return redirect(url_for("chat", session_id=s.id))

    messages = ChatMessage.query.filter_by(session_id=s.id).order_by(ChatMessage.created_at.asc()).all()
    return render_template("chat.html", session=s, messages=messages)


# =========================
# ASSISTANT VIEW (VOICE UI)
# =========================
@app.route("/assistant/<int:session_id>")
def assistant(session_id):
    s = ChatSession.query.get_or_404(session_id)
    return render_template("assistant.html", session=s)


@app.route("/live_transcript_view")
def live_transcript_view():
    return render_template("live_transcript.html")


# =========================
# PERFECT JSON ENDPOINT
# /api/ask/<session_id>
# =========================
@app.route("/api/ask/<int:session_id>", methods=["POST"])
def api_ask(session_id):
    s = ChatSession.query.get_or_404(session_id)

    data = request.get_json(silent=True) or {}
    question = (data.get("question") or "").strip()
    voice_mode = bool(data.get("voice_mode", False))

    if not question:
        return jsonify({"success": False, "error": "Question is required"}), 400

    # Save user message
    db.session.add(ChatMessage(
        session_id=s.id,
        role="user",
        content=question,
        provider=None,
        spoken_content=None,
        created_at=datetime.utcnow()
    ))
    db.session.commit()

    # -------------------------
    # DISPLAY ANSWER (NORMAL)
    # -------------------------
    try:
        result = process_request(
            text=s.transcript,
            task="explain",
            question=question,
            output_language=s.output_language
        )
        display_answer = (result.get("response") or "").strip()
        provider = result.get("provider", "unknown")
    except Exception as e:
        display_answer = f"Error: {str(e)}"
        provider = "none"

    # -------------------------
    # SPOKEN ANSWER (VOICE MODE)
    # -------------------------
    spoken_answer = None

    if voice_mode:
        try:
            spoken_prompt = (
                question
                + "\n\nCreate a SPOKEN explanation for a voice assistant. "
                + "Rules:\n"
                + "- Speak like a friendly tutor.\n"
                + "- Very simple words.\n"
                + "- Short sentences.\n"
                + "- No headings.\n"
                + "- No bullet points.\n"
                + "- No special symbols.\n"
                + "- 20 to 40 seconds length.\n"
                + "- Include one tiny example.\n"
                + "- End with: 'Do you want me to explain more?'\n"
            )

            spoken_result = process_request(
                text=s.transcript,
                task="explain",
                question=spoken_prompt,
                output_language=s.output_language
            )

            spoken_answer = clean_voice_text((spoken_result.get("response") or "").strip())

        except Exception:
            spoken_answer = clean_voice_text(display_answer)

    # Save assistant message
    db.session.add(ChatMessage(
        session_id=s.id,
        role="assistant",
        content=display_answer,
        spoken_content=spoken_answer,
        provider=provider,
        created_at=datetime.utcnow()
    ))

    s.updated_at = datetime.utcnow()
    db.session.commit()

    return jsonify({
        "success": True,
        "provider": provider,
        "display_answer": display_answer,
        "spoken_answer": spoken_answer
    })


# =========================
# TRANSCRIBE AUDIO (WHISPER)
# =========================
@app.route("/transcribe_audio", methods=["POST"])
def transcribe_audio():
    if "audio" not in request.files:
        return build_error_response("No audio file received", 400)

    audio_file = request.files["audio"]
    log_audio_event("Recording received")

    selected_lang = request.form.get("lang", "auto").strip().lower()
    voice_model = request.form.get("voice_model", "auto").strip().lower()
    tmp_path = save_temp_audio_file(audio_file, default_extension=".webm")

    try:
        transcript, detected_lang, used_model = transcribe_audio_chunk(
            tmp_path,
            selected_lang=selected_lang,
            voice_model=voice_model
        )

        return jsonify({
            "success": True,
            "status": "success",
            "transcript": transcript,
            "detected_language": detected_lang,
            "model_used": used_model
        })

    except Exception as e:
        return build_transcription_error_response(e)

    finally:
        cleanup_path(os.path.dirname(tmp_path))


# =========================
# REAL-TIME TRANSCRIPT API
# =========================
@app.route("/upload_chunk", methods=["POST"])
def upload_chunk():
    if "audio" not in request.files:
        return build_error_response("No audio chunk received", 400)

    audio_chunk = request.files["audio"]
    selected_lang = request.form.get("lang", "auto").strip().lower()
    voice_model = request.form.get("voice_model", "auto").strip().lower()
    reset_requested = str(request.form.get("reset", "0")).strip().lower() in {"1", "true", "yes"}

    if reset_requested:
        reset_live_transcript()

    log_audio_event("Recording received")
    tmp_path = save_temp_audio_file(audio_chunk, default_extension=".webm")

    try:
        transcript, detected_lang, used_model = transcribe_audio_chunk(
            tmp_path,
            selected_lang=selected_lang,
            voice_model=voice_model
        )
        state = append_live_transcript(transcript)

        return jsonify({
            "success": True,
            "status": "success",
            "transcript": transcript,
            "live_transcript": state["text"],
            "chunks_processed": state["chunks_processed"],
            "detected_language": detected_lang,
            "model_used": used_model
        })

    except Exception as e:
        return build_transcription_error_response(e)

    finally:
        cleanup_path(os.path.dirname(tmp_path))


@app.route("/live_transcript", methods=["GET"])
def live_transcript():
    state = get_live_transcript_state()
    return jsonify({
        "success": True,
        "status": "success",
        "transcript": state["text"],
        "chunks_processed": state["chunks_processed"],
        "updated_at": state["updated_at"]
    })


@app.route("/process_full_lecture", methods=["POST"])
def process_full_lecture():
    payload = request.get_json(silent=True) or {}
    selected_lang = (payload.get("lang") or request.form.get("lang") or "auto").strip().lower()
    voice_model = (payload.get("voice_model") or request.form.get("voice_model") or "auto").strip().lower()

    lecture_file_path = None
    cleanup_file_after_processing = False

    if "audio" in request.files:
        uploaded_audio = request.files["audio"]
        lecture_file_path = save_temp_audio_file(uploaded_audio, default_extension=".webm")
        cleanup_file_after_processing = True
        log_audio_event("Recording received")
        log_audio_event(
            f"temporary lecture saved: {os.path.basename(lecture_file_path)} "
            f"({os.path.getsize(lecture_file_path)} bytes)"
        )
    else:
        recording_id = payload.get("recording_id") or request.form.get("recording_id")
        if recording_id:
            try:
                recording = LectureRecording.query.get_or_404(int(recording_id))
            except ValueError:
                return build_error_response("Invalid recording id", 400)
            lecture_file_path = recording.file_path

    if not lecture_file_path:
        return build_error_response("No lecture audio provided", 400)

    try:
        transcript, detected_lang, used_model, chunk_count = transcribe_full_lecture_file(
            lecture_file_path,
            selected_lang=selected_lang,
            voice_model=voice_model
        )

        return jsonify({
            "success": True,
            "status": "success",
            "transcript": transcript,
            "detected_language": detected_lang,
            "model_used": used_model,
            "chunk_count": chunk_count
        })

    except Exception as e:
        return build_transcription_error_response(e)

    finally:
        if cleanup_file_after_processing and lecture_file_path:
            cleanup_path(os.path.dirname(lecture_file_path))


# =========================
# RECORDINGS API
# =========================
@app.route("/api/recordings", methods=["GET"])
def list_recordings():
    sync_recordings_from_disk()
    recordings = LectureRecording.query.order_by(LectureRecording.created_at.desc()).all()
    return jsonify({
        "success": True,
        "status": "success",
        "recordings": [recording_to_dict(recording) for recording in recordings]
    })


@app.route("/api/recordings", methods=["POST"])
def save_recording():
    if "audio" not in request.files:
        return build_error_response("No audio file received", 400)

    audio_file = request.files["audio"]
    title = (request.form.get("title") or "").strip() or "Lecture Recording"
    log_audio_event("Recording received")

    ensure_runtime_directories()

    filename = ensure_persistent_recording_filename()
    file_path = os.path.join(RECORDINGS_DIR, filename)
    audio_file.save(file_path)

    recording = LectureRecording(
        title=title,
        filename=filename,
        file_path=file_path,
        mime_type=audio_file.mimetype or "audio/webm",
        output_language=(request.form.get("output_language") or "en").strip() or "en",
        created_at=datetime.utcnow(),
        updated_at=datetime.utcnow(),
    )
    db.session.add(recording)
    db.session.commit()
    log_audio_event(f"recording saved: {filename} ({os.path.getsize(file_path)} bytes)")

    return jsonify({
        "success": True,
        "status": "success",
        "recording": recording_to_dict(recording)
    })


@app.route("/api/recordings/<int:recording_id>", methods=["DELETE"])
def delete_recording_api(recording_id):
    recording = LectureRecording.query.get_or_404(recording_id)

    if os.path.exists(recording.file_path):
        os.remove(recording.file_path)

    db.session.delete(recording)
    db.session.commit()

    return jsonify({"success": True, "status": "success"})


@app.route("/recordings/<int:recording_id>/audio")
def serve_recording_audio(recording_id):
    recording = LectureRecording.query.get_or_404(recording_id)

    if not os.path.exists(recording.file_path):
        return "Recording file not found", 404

    return send_file(
        recording.file_path,
        mimetype=recording.mime_type or guess_recording_mime_type(recording.filename)
    )


@app.route("/api/recordings/<int:recording_id>/make_notes", methods=["POST"])
def make_notes_from_recording(recording_id):
    recording = LectureRecording.query.get_or_404(recording_id)
    recording.file_path = os.path.abspath(recording.file_path)

    if not os.path.exists(recording.file_path):
        return build_error_response("Recording file not found", 404)

    payload = request.get_json(silent=True) or {}
    output_language = (payload.get("output_language") or request.form.get("output_language") or "en").strip() or "en"
    transcription_language = (payload.get("transcription_language") or request.form.get("transcription_language") or "auto").strip().lower()
    voice_model = (payload.get("voice_model") or request.form.get("voice_model") or "auto").strip().lower()

    try:
        transcript, detected_lang, used_model, chunk_count = transcribe_full_lecture_file(
            recording.file_path,
            selected_lang=transcription_language,
            voice_model=voice_model
        )

        if not transcript:
            return jsonify({
                "success": False,
                "status": "error",
                "message": "Transcription was empty",
                "error": "Transcription was empty"
            }), 500

        summary_result = process_request(
            text=transcript,
            task="lecture_notes",
            question="Create structured lecture notes with an overview, key points, important terms, and revision prompts.",
            output_language=output_language,
            prefer_offline=True,
        )

        notes = (summary_result.get("response") or "").strip()
        if not notes:
            return jsonify({
                "success": False,
                "status": "error",
                "message": "Summary generation returned empty notes",
                "error": "Summary generation returned empty notes"
            }), 500

        note_session = get_or_create_notes_session(
            recording,
            transcript,
            notes,
            summary_result.get("provider", "unknown"),
            output_language
        )

        return jsonify({
            "success": True,
            "status": "success",
            "recording": recording_to_dict(recording),
            "session_id": note_session.id,
            "session_url": url_for("chat", session_id=note_session.id),
            "transcript": transcript,
            "notes": notes,
            "provider": summary_result.get("provider", "unknown"),
            "detected_language": detected_lang,
            "model_used": used_model,
            "chunk_count": chunk_count,
            "export_urls": {
                "txt": url_for("export_notes", session_id=note_session.id, file_format="txt"),
                "pdf": url_for("export_notes", session_id=note_session.id, file_format="pdf"),
                "md": url_for("export_notes", session_id=note_session.id, file_format="md"),
            }
        })

    except Exception as e:
        return build_transcription_error_response(e)


# =========================
# EXPORT NOTES
# =========================
@app.route("/export_notes/<int:session_id>/<string:file_format>")
def export_notes(session_id, file_format):
    note_session = ChatSession.query.get_or_404(session_id)
    linked_recording = get_recording_for_session(session_id)

    if file_format not in {"pdf", "txt", "md"}:
        return "Unsupported export format", 400

    ensure_runtime_directories()

    export_data = build_notes_export_data(note_session, linked_recording)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_title = sanitize_filename(export_data["title"])
    export_name = f"{safe_title}_{session_id}_{timestamp}.{file_format}"
    export_path = os.path.join(EXPORTS_DIR, export_name)

    if file_format == "txt":
        write_notes_text_export(export_path, export_data)
    elif file_format == "md":
        write_notes_markdown_export(export_path, export_data)
    else:
        write_notes_pdf_export(export_path, export_data)

    return send_file(
        export_path,
        as_attachment=True,
        download_name=export_name
    )


# =========================
# EXPORT CURRENT ANSWER
# =========================
@app.route("/export/txt")
def export_txt():
    data = session.get("last_result")
    if not data:
        return "No result to export", 400

    content = f"""EduSense – AI Academic Assistant

Time: {data['time']}
Task: {data['task']}
Language: {data['language']}
Provider: {data['provider']}

--------------------------------
{data['response']}
"""

    buffer = io.BytesIO(content.encode("utf-8"))
    buffer.seek(0)

    return send_file(
        buffer,
        as_attachment=True,
        download_name="edusense_answer.txt",
        mimetype="text/plain"
    )


@app.route("/export/pdf")
def export_pdf():
    data = session.get("last_result")
    if not data:
        return "No result to export", 400

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer)
    styles = getSampleStyleSheet()
    story = []

    story.append(Paragraph("<b>EduSense – AI Academic Assistant</b>", styles["Title"]))
    story.append(Paragraph(f"Time: {data['time']}", styles["Normal"]))
    story.append(Paragraph(f"Task: {data['task']}", styles["Normal"]))
    story.append(Paragraph(f"Language: {data['language']}", styles["Normal"]))
    story.append(Paragraph(f"Provider: {data['provider']}", styles["Normal"]))
    story.append(Paragraph("<br/>", styles["Normal"]))
    story.append(Paragraph(data["response"].replace("\n", "<br/>"), styles["Normal"]))

    doc.build(story)
    buffer.seek(0)

    return send_file(
        buffer,
        as_attachment=True,
        download_name="edusense_answer.pdf",
        mimetype="application/pdf"
    )


@app.route("/export/docx")
def export_docx():
    data = session.get("last_result")
    if not data:
        return "No result to export", 400

    doc = Document()
    doc.add_heading("EduSense – AI Academic Assistant", level=1)
    doc.add_paragraph(f"Time: {data['time']}")
    doc.add_paragraph(f"Task: {data['task']}")
    doc.add_paragraph(f"Language: {data['language']}")
    doc.add_paragraph(f"Provider: {data['provider']}")
    doc.add_paragraph("")
    doc.add_paragraph(data["response"])

    buffer = io.BytesIO()
    doc.save(buffer)
    buffer.seek(0)

    return send_file(
        buffer,
        as_attachment=True,
        download_name="edusense_answer.docx",
        mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )


# =========================
# RUN
# =========================
if __name__ == "__main__":
    # use_reloader=False avoids Ctrl+C thread error spam
    app.run(host="0.0.0.0", port=5000, debug=True, use_reloader=False)
