from flask_sqlalchemy import SQLAlchemy
from datetime import datetime

db = SQLAlchemy()


class ChatSession(db.Model):
    __tablename__ = "chat_sessions"

    id = db.Column(db.Integer, primary_key=True)

    title = db.Column(db.String(200), nullable=False, default="New Session")

    # Full transcript (lecture text)
    transcript = db.Column(db.Text, nullable=False, default="")

    # Output language: en/ml/ta/hi
    output_language = db.Column(db.String(10), nullable=False, default="en")

    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)


class LectureRecording(db.Model):
    __tablename__ = "lecture_recordings"

    id = db.Column(db.Integer, primary_key=True)

    title = db.Column(db.String(200), nullable=False, default="Lecture Recording")
    filename = db.Column(db.String(255), nullable=False)
    file_path = db.Column(db.String(500), nullable=False)
    mime_type = db.Column(db.String(100), nullable=False, default="audio/webm")

    transcript = db.Column(db.Text, nullable=True)
    notes = db.Column(db.Text, nullable=True)
    provider = db.Column(db.String(50), nullable=True)
    output_language = db.Column(db.String(10), nullable=False, default="en")

    chat_session_id = db.Column(
        db.Integer,
        db.ForeignKey("chat_sessions.id"),
        nullable=True
    )

    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    chat_session = db.relationship(
        "ChatSession",
        backref=db.backref("linked_recordings", lazy=True)
    )


class ChatMessage(db.Model):
    __tablename__ = "chat_messages"

    id = db.Column(db.Integer, primary_key=True)

    session_id = db.Column(
        db.Integer,
        db.ForeignKey("chat_sessions.id"),
        nullable=False
    )

    role = db.Column(db.String(20), nullable=False)  # "user" or "assistant"
    content = db.Column(db.Text, nullable=False)

    # Provider used for assistant messages
    provider = db.Column(db.String(50), nullable=True)

    # Spoken version (for voice assistant mode)
    spoken_content = db.Column(db.Text, nullable=True)

    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    session = db.relationship(
        "ChatSession",
        backref=db.backref("messages", lazy=True)
    )
