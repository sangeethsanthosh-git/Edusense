# EduSense

EduSense is a Flask-based lecture assistant for turning PDFs, transcripts, and recorded classes into notes, summaries, question answers, and reusable study chats.

## Features

- Upload lecture PDFs and pasted transcript text
- Record lectures directly in the browser
- Generate summaries, explanations, key points, and exam-style answers
- Create chat sessions from lecture content
- Use voice input, speech output, and live transcript mode
- Export notes and answers

## Setup

1. Create and activate a Python virtual environment.
2. Install dependencies:

```powershell
pip install -r requirements.txt
```

3. Copy `.env.example` to `.env`:

```powershell
Copy-Item .env.example .env
```

4. Add your own values for:

- `APP_SECRET_KEY`
- `GEMINI_API_KEYS`
- `GROQ_API_KEYS`

Multiple API keys should be comma-separated.

## Run

```powershell
python app.py
```

If you want the packaged desktop launcher flow:

```powershell
python run_app.py
```

## Build the Windows `.exe`

The compiled executable is intentionally not committed to GitHub.

Build it locally with:

```powershell
pyinstaller run_app.spec
```

After the build completes, the file will be created at:

```text
dist/run_app.exe
```

## Private files not included in Git

This repository is configured to keep these out of version control:

- API keys in `.env`
- packaged `.exe` files
- the current local SQLite database
- recordings, exports, logs, uploads, and caches
- generated build output and diagrams

## For new users

Anyone cloning this project should:

1. Install dependencies.
2. Create their own `.env`.
3. Add local runtime assets they need, such as FFmpeg and Whisper model files.
4. Run the app and generate their own database and sessions locally.
