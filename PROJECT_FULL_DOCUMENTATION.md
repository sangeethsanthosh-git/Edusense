# EduSense Project Documentation

Generated from the source snapshot available in this workspace on 2026-03-20.

Current workspace snapshot:

- Project-owned source/template/static files analyzed: 45
- Python version in the local virtual environment: 3.11.0
- Primary runtime stack detected: Flask 3.1.2, Flask-SQLAlchemy 3.1.1, SQLite, local Whisper transcription, Gemini, Groq
- Local database snapshot at analysis time: 6 chat sessions, 6 chat messages, 1 lecture recording

## 1. Executive Summary

EduSense is a local-first AI academic assistant focused on lecture understanding. It combines:

- Text and PDF ingestion
- Audio recording in the browser
- Offline speech-to-text using a bundled Whisper model
- AI-generated summaries, explanations, exam answers, and lecture notes
- Session-based chat over lecture content
- A voice assistant mode with speech input, speech output, and wake-mode support
- Export of answers and notes to TXT, PDF, DOCX, and Markdown

The project is mainly a monolithic Flask application with Jinja templates and inline JavaScript. It also includes a desktop packaging path using `pywebview` and PyInstaller, which means the same codebase supports both browser use and desktop-app distribution.

The strongest theme in the implementation is hybrid AI operation:

- Cloud-first for general academic generation
- Offline fallback for resilience
- Fully local transcription for recorded lectures
- File-based persistence for recordings, exports, logs, and SQLite data

## 2. Product Goals And Use Cases

The code suggests EduSense is meant for students, tutors, or classroom users who need to:

- Paste lecture text and quickly summarize it
- Upload lecture PDFs and extract readable text from them
- Convert recorded lectures into transcripts and structured notes
- Ask follow-up questions about lecture material
- Use voice interaction instead of typing
- Export notes or AI answers for later study
- Work even when cloud providers are unavailable by falling back to local note generation

## 3. Core Features

### 3.1 Text And PDF Study Workspace

Users can:

- Paste lecture or study content into a text area
- Upload a PDF instead of manually pasting text
- Choose an academic task:
  - Summarize
  - Explain
  - 5-mark answer
  - 10-mark answer
  - Key points
- Provide an optional focus question
- Choose output language:
  - English
  - Malayalam
  - Tamil
  - Hindi

If a PDF contains too little extractable text, the app falls back to OCR.

### 3.2 Create A Chat Session From Text

After text is available, the app can:

- Create a persistent chat session
- Store the transcript as session context
- Let the user ask follow-up questions using the lecture text as grounding material

### 3.3 Lecture Recording And Storage

From the home page, the user can:

- Record lecture audio in the browser using `MediaRecorder`
- Save the recording locally on the server filesystem
- Give the recording a title
- See a list of saved recordings
- Play back saved recordings
- Download saved recordings
- Delete saved recordings

### 3.4 Lecture To Notes Pipeline

For any saved recording, the user can click `Make Notes`, which triggers:

- Full audio transcription using the active Whisper pipeline
- Structured note generation using the AI router
- Session creation or session update for the generated notes
- Linking the recording to the note/chat session
- Export link generation for TXT, PDF, and Markdown note downloads

### 3.5 Chat Over Lecture Content

The chat page supports:

- Session transcript display
- Persistent message history
- User messages stored in SQLite
- Assistant replies stored in SQLite
- Provider metadata per assistant message
- Copy and speak controls on assistant replies
- Voice question recording and automatic transcription

### 3.6 Voice Assistant Page

The dedicated assistant page supports:

- Recording spoken questions
- Sending questions via JSON to an API endpoint
- Returning two answer forms:
  - Display answer
  - Spoken answer simplified for TTS
- Browser speech synthesis for reply playback
- Hands-free auto-speak
- A wake mode using browser speech recognition
- Conversation mode toggle synced to wake mode

### 3.7 Live Transcript Mode

There is a separate live transcript page that:

- Records 5-second audio chunks
- Uploads them continuously
- Appends transcription results into a server-side live transcript buffer
- Polls the server every 2.5 seconds to keep the transcript feed updated

### 3.8 Export Features

The project supports two export categories.

Current one-off answer export:

- TXT
- PDF
- DOCX

Session note export:

- TXT
- PDF
- Markdown

### 3.9 Session History

The history page provides:

- A list of saved sessions
- Search by title or transcript preview
- Reopen chat
- Jump to lecture assistant mode
- Delete session

## 4. End-To-End User Flows

### 4.1 Text Or PDF To AI Answer

1. User opens `/`
2. User pastes text or uploads a PDF
3. App extracts text directly or via OCR fallback
4. User chooses task and language
5. `process_request()` routes to Gemini, then Groq, then local fallback
6. Response is rendered on the home page
7. Result is cached in the Flask session for TXT/PDF/DOCX export

### 4.2 Text To Chat Session

1. User enters or generates lecture text
2. User clicks `Create Chat Session`
3. App creates a `ChatSession`
4. Transcript is stored in SQLite
5. User is redirected to `/chat/<session_id>`

### 4.3 Audio Recording To Notes

1. User records audio from the home page
2. Browser sends audio blob to `/api/recordings`
3. Server stores audio file in `recordings/`
4. User clicks `Make Notes`
5. Server transcribes the full lecture
6. Server generates structured notes, preferring offline local note generation
7. Notes are stored and tied to a `ChatSession`
8. UI shows note text and export links

### 4.4 Voice Question To Spoken Reply

1. User records a voice question from `/assistant/<session_id>`
2. Browser uploads audio to `/transcribe_audio`
3. Server transcribes locally
4. Browser sends question JSON to `/api/ask/<session_id>`
5. Server generates a normal answer and optionally a spoken-version answer
6. Reply is stored in `ChatMessage`
7. Browser speaks the result with the selected TTS voice

### 4.5 Live Transcript

1. User opens `/live_transcript_view`
2. Browser captures microphone audio in 5-second slices
3. Each slice is uploaded to `/upload_chunk`
4. Server transcribes chunk and appends it to a global in-memory buffer
5. Browser polls `/live_transcript`
6. Transcript box updates in near real time

## 5. Architecture Overview

```text
Browser / Desktop WebView
    |
    v
Jinja templates + inline JavaScript + browser speech APIs
    |
    v
Flask app (app.py)
    |
    +--> SQLAlchemy models -> SQLite database (instance/edusense.db)
    |
    +--> Audio pipeline -> FFmpeg -> Whisper -> transcript
    |
    +--> AI router
    |       |
    |       +--> Gemini handler
    |       +--> Groq handler
    |       +--> Local offline note/summary builder
    |
    +--> PDF pipeline -> PyPDF -> OCR fallback -> text
    |
    +--> Export pipeline -> TXT / PDF / DOCX / Markdown
    |
    +--> Filesystem storage -> recordings / exports / logs
```

This is a server-rendered, request-response architecture with selective use of JSON endpoints for richer frontend interactions.

## 6. Backend Architecture

### 6.1 Main Application Layer

The backend is centered around `app.py`, which handles:

- Flask app setup
- Template and static path resolution
- Database initialization
- Directory initialization
- Recording sync from disk
- Whisper warm-up
- All main route definitions
- Export creation
- Live transcript state

This makes `app.py` the orchestration hub and the largest architectural dependency in the project.

### 6.2 Module Responsibilities

| Path | Role | Status |
| --- | --- | --- |
| `app.py` | Main Flask app, routes, exports, live transcript, session logic | Active |
| `run_app.py` | Desktop wrapper using `pywebview` | Active |
| `models.py` | SQLAlchemy models | Active |
| `config.py` | API keys and AI config values | Active |
| `audio_processing.py` | Storage paths, FFmpeg setup, temp workspaces, recording migration | Active |
| `transcriber.py` | Active local Whisper transcription pipeline | Active |
| `routes/ai_routes.py` | Blueprint for `/api/ask` | Registered, but implementation has issues |
| `ai_router/router.py` | Provider routing and fallback selection | Active |
| `ai_router/gemini_handler.py` | Gemini request logic and API key rotation | Active |
| `ai_router/groq_handler.py` | Groq request logic and API key rotation | Active |
| `ai_router/local_handler.py` | Offline heuristic note/summary/explanation generation | Active |
| `services/language_utils.py` | Language detection | Active |
| `services/chunker.py` | Large-text chunking for QA | Active |
| `services/pdf_utils.py` | PDF extraction with OCR fallback | Active |
| `services/ocr_utils.py` | OCR support for scanned PDFs | Active |
| `services/prompt_builder.py` | Prompt construction for cloud models | Active |
| `utils/logger.py` | Simple log appender | Active |

### 6.3 Route Inventory

| Route | Method(s) | Purpose |
| --- | --- | --- |
| `/` | GET, POST | Home page, text/PDF submission, AI generation |
| `/create_session_from_text` | POST | Create a chat session from current text |
| `/history` | GET | View session history |
| `/delete_session/<session_id>` | POST | Delete chat session and messages |
| `/chat/<session_id>` | GET, POST | Chat UI and standard text-based chat exchange |
| `/assistant/<session_id>` | GET | Voice assistant UI |
| `/live_transcript_view` | GET | Live transcript page |
| `/api/ask/<session_id>` | POST | JSON voice/assistant API for display and spoken answers |
| `/transcribe_audio` | POST | Transcribe a short audio question |
| `/upload_chunk` | POST | Upload live transcript chunk |
| `/live_transcript` | GET | Read current live transcript state |
| `/process_full_lecture` | POST | Transcribe a full lecture audio file |
| `/api/recordings` | GET | List saved recordings |
| `/api/recordings` | POST | Save a newly recorded lecture |
| `/api/recordings/<recording_id>` | DELETE | Delete a recording |
| `/recordings/<recording_id>/audio` | GET | Serve recording audio file |
| `/api/recordings/<recording_id>/make_notes` | POST | Transcribe a saved recording and create notes |
| `/export_notes/<session_id>/<file_format>` | GET | Export session notes as TXT, PDF, or MD |
| `/export/txt` | GET | Export latest one-off answer as TXT |
| `/export/pdf` | GET | Export latest one-off answer as PDF |
| `/export/docx` | GET | Export latest one-off answer as DOCX |
| `/api/ask` | POST | Blueprint route in `routes/ai_routes.py`; currently mismatched with router signature |

## 7. Frontend Architecture

### 7.1 Frontend Strategy

The frontend is not a SPA and does not use React, Vue, or a JS bundler. The strategy is:

- Server-rendered Jinja templates
- Large page-specific inline CSS
- Large page-specific inline JavaScript
- Direct `fetch()` calls to JSON endpoints where richer interactions are needed
- Browser-native APIs for microphone capture, speech recognition, and speech synthesis
- `localStorage` for UI preferences

This makes the frontend simple to deploy but harder to modularize as the project grows.

### 7.2 Active UI Templates

| Path | Purpose | Status |
| --- | --- | --- |
| `templates/base.html` | Shared layout, sidebar, settings panel, global UI behavior | Active |
| `templates/index.html` | Home page, text/PDF workspace, recording list, note generation UI | Active |
| `templates/chat.html` | Session chat page with copy/speak tools and voice question input | Active |
| `templates/assistant.html` | Dedicated voice assistant page with wake mode | Active |
| `templates/history.html` | Session listing and search | Active |
| `templates/live_transcript.html` | Live transcript page | Active |
| `static/record.js` | Live transcript page JavaScript | Active |

### 7.3 Browser APIs Used

The frontend relies on:

- `navigator.mediaDevices.getUserMedia()`
- `MediaRecorder`
- `SpeechSynthesisUtterance`
- `window.speechSynthesis`
- `SpeechRecognition` or `webkitSpeechRecognition`
- `fetch`
- `localStorage`

### 7.4 Frontend State Strategy

State is split across:

- Server-rendered data from Flask
- Browser `localStorage` for settings such as voice, language, hands-free mode, wake mode, and model preference
- In-memory DOM state for current page interactions
- Flask session cookie for exporting the latest one-off answer

### 7.5 UI Behavior Details

Notable frontend choices:

- Home page recording is asynchronous and JSON-based
- Chat page uses standard form POST for text chat, causing a full-page refresh
- Assistant page uses JSON requests for a more app-like flow
- Live transcript page uses chunk uploads plus polling instead of websockets
- Settings in `base.html` attempt to apply globally across pages through shared element IDs and `localStorage`

## 8. Data Model And Persistence

### 8.1 Database Tables

#### `chat_sessions`

Fields:

- `id`
- `title`
- `transcript`
- `output_language`
- `created_at`
- `updated_at`

Purpose:

- Represents a single study/chat context grounded in lecture text

#### `chat_messages`

Fields:

- `id`
- `session_id`
- `role`
- `content`
- `provider`
- `spoken_content`
- `created_at`

Purpose:

- Stores chat conversation history
- Supports separate spoken text for voice assistant mode

#### `lecture_recordings`

Fields:

- `id`
- `title`
- `filename`
- `file_path`
- `mime_type`
- `transcript`
- `notes`
- `provider`
- `output_language`
- `chat_session_id`
- `created_at`
- `updated_at`

Purpose:

- Represents saved lecture audio and its derived outputs

### 8.2 Filesystem Persistence

| Path | Purpose |
| --- | --- |
| `instance/edusense.db` | SQLite database |
| `recordings/` | Saved lecture audio |
| `exports/` | Generated note exports |
| `logs/edusense.log` | Runtime logs |
| `whisper_models/` | Local Whisper model files |
| `ffmpeg/` | Bundled FFmpeg binary |

### 8.3 Storage Strategy

Storage is relative to `APP_STORAGE_DIR`:

- When running from source, storage lives in the repo root
- When frozen with PyInstaller, storage lives next to the executable

This is convenient for a packaged local app, but it also mixes app code and runtime data when running from source.

### 8.4 Startup Sync Behavior

On startup, the app:

- Ensures runtime directories exist
- Migrates legacy audio from `uploads/` into `recordings/`
- Scans `recordings/`
- Imports unknown audio files into the database
- Removes database entries whose files no longer exist

This makes recordings resilient to manual file copy/move operations inside the app's storage area.

## 9. AI Strategy

### 9.1 Provider Routing

The main AI router is `ai_router/router.py`.

Default provider order:

1. Gemini
2. Groq
3. Offline local heuristic generation

Special case:

- If `prefer_offline=True`, local generation is attempted first

This is used for lecture note generation from recordings, which gives the app a reliable offline path.

### 9.2 Gemini Strategy

Implemented in `ai_router/gemini_handler.py`.

Behavior:

- Uses multiple API keys from `config.py`
- Fixed model: `models/gemini-2.5-flash`
- Builds prompt with `services/prompt_builder.py`
- Detects temporary 429/resource exhaustion cases
- Parses retry delays from error messages
- Retries the same key once if the error suggests waiting
- Switches to the next key on quota exhaustion or invalid-key errors

### 9.3 Groq Strategy

Implemented in `ai_router/groq_handler.py`.

Behavior:

- Uses multiple API keys from `config.py`
- Fixed model: `llama-3.1-8b-instant`
- Uses chat completions with a fixed system prompt
- Retries the same key once when rate-limited
- Switches keys after failure

### 9.4 Offline Local Generation Strategy

Implemented in `ai_router/local_handler.py`.

This is not an LLM. It is a heuristic extractive system based on:

- Sentence splitting
- Token frequency scoring
- Question-term boosting
- Sentence ranking
- Keyword extraction
- Template assembly for notes, summaries, explanations, exam answers, and Q&A

Supported offline tasks:

- `lecture_notes`
- `notes`
- `summarize`
- `key_points`
- `explain`
- `exam_5`
- `exam_10`
- `qa`

Important design note:

- Offline note generation is deterministic and lightweight
- It is more robust than cloud calls, but much less semantically rich than a true local LLM

### 9.5 Long Text QA Strategy

If task is `qa` and text exceeds 1200 words:

- Text is chunked with overlap
- Gemini is asked chunk-by-chunk
- First answer not equal to "Not found in the provided material" is returned

This is a simple retrieval-like strategy built on chunked prompting instead of embeddings.

### 9.6 Prompt Strategy

`services/prompt_builder.py` provides task-specific prompt instructions for:

- Summarize
- Explain
- 5-mark answer
- 10-mark answer
- Key points
- QA

Prompt customization supports:

- The selected task
- An optional focus question
- Output language request

## 10. Transcription Strategy

### 10.1 Active Transcription Pipeline

The active transcription path is in `transcriber.py`.

Behavior:

- Loads a local Whisper model from `whisper_models/base.pt`
- Supports a fallback loader for Hugging Face style checkpoints
- Converts audio to mono 16 kHz WAV using bundled FFmpeg
- Runs Whisper locally with `fp16=False`
- Returns transcript, detected language, and model identifier

### 10.2 Transcription Design Characteristics

- Local-only transcription
- No cloud speech API dependency
- Temp workspace creation for conversions
- Cleanup after processing
- Warm-up on app startup

### 10.3 Full Lecture Strategy

The current `transcribe_full_lecture()` implementation returns a full transcript in one pass and reports `chunk_count = 1`.

Important observation:

- The function signature accepts `voice_model` and `chunk_seconds`
- The current implementation deletes those values and does not use them
- As a result, current voice model selection is effectively ignored by the active transcription pipeline

### 10.4 Legacy Alternate Transcription Pipeline

`audio_utils.py` contains an older or alternate transcription implementation that:

- Tries both `base` and optional `small`
- Chooses `small` when the `base` result looks poor
- Supports more meaningful `voice_model` selection

However:

- `app.py` imports `transcriber.py`, not `audio_utils.py`
- So this alternate logic is currently unused

## 11. PDF And OCR Strategy

### 11.1 PDF Extraction

`services/pdf_utils.py` uses:

- `pypdf.PdfReader`

Flow:

1. Extract text from each page
2. Join all extracted text
3. If total extracted text is shorter than 50 characters, trigger OCR fallback

### 11.2 OCR Fallback

`services/ocr_utils.py` uses:

- `pdf2image.convert_from_bytes`
- `PIL`
- `pytesseract`

Behavior:

- Converts scanned PDF pages to images
- Grayscales and threshold-binarizes images
- Runs Tesseract OCR
- Limits OCR to the first 5 pages for performance

### 11.3 OCR Dependencies

The code assumes:

- Tesseract is installed at `C:\Program Files\Tesseract-OCR\tesseract.exe`
- Poppler is available for `pdf2image` to work

These are important operational dependencies and are not fully managed by the repository itself.

## 12. Export Strategy

### 12.1 One-Off Answer Export

For results produced on the home page:

- Data is stored in Flask session under `session["last_result"]`
- Export is available in TXT, PDF, and DOCX

### 12.2 Session Note Export

For note sessions tied to recordings:

- Export data is built from the linked `ChatSession`, optional linked `LectureRecording`, and stored messages
- Output formats:
  - TXT
  - PDF
  - Markdown

### 12.3 Export Content Structure

Note exports can include:

- Title
- Session ID
- Date
- Language
- Provider
- Notes
- Full lecture transcript
- Conversation history when messages exist

## 13. Settings And UX Strategy

The global settings panel in `templates/base.html` stores preferences in `localStorage`:

- Reply voice
- Language
- Model preference
- Hands-free auto speak
- Wake mode

These settings are pushed into pages by shared DOM IDs when available.

Important detail:

- Some pages honor these settings directly
- Some workflows still hardcode values or ignore the stored model preference

## 14. Desktop Packaging Strategy

### 14.1 Desktop Entry Path

`run_app.py`:

- Starts Flask in a background thread
- Opens `http://127.0.0.1:5000` in a `pywebview` window

This creates a local desktop app experience without changing the main web architecture.

### 14.2 PyInstaller Spec

`run_app.spec` packages:

- `templates/`
- `static/`
- `ffmpeg/`
- `whisper_models/`
- Whisper internals
- Torch internals

This indicates the intended distribution model is a Windows desktop executable with bundled AI and audio assets.

## 15. Dependencies Detected In The Local Environment

Important installed packages and versions:

| Package | Version |
| --- | --- |
| Flask | 3.1.2 |
| Flask-SQLAlchemy | 3.1.1 |
| openai-whisper | 20250625 |
| torch | 2.2.2 |
| groq | 1.0.0 |
| google-genai | 1.60.0 |
| pypdf | 6.6.2 |
| pdf2image | 1.17.0 |
| pytesseract | 0.3.13 |
| Pillow | 12.1.0 |
| python-docx | 1.2.0 |
| reportlab | 4.4.9 |
| langdetect | 1.0.9 |
| pywebview | 6.1 |
| numpy | 1.26.4 |

Important repo-level observation:

- `requirements.txt` is empty, so dependency recreation currently depends on the local virtual environment rather than a maintained manifest

## 16. Project File Inventory

This section covers all project-owned files and directories that are relevant to the project. Third-party virtual-environment contents are summarized rather than exhaustively listed.

### 16.1 Active Backend Files

| Path | Purpose |
| --- | --- |
| `app.py` | Main server, route layer, exports, recording APIs, live transcript state |
| `models.py` | SQLite ORM schema |
| `config.py` | API key lists and generation config |
| `run_app.py` | Desktop launcher |
| `audio_processing.py` | Storage, FFmpeg environment, temp workspaces, migration helpers |
| `transcriber.py` | Active transcription logic |
| `routes/ai_routes.py` | Extra AI API blueprint |
| `ai_router/router.py` | AI provider orchestration |
| `ai_router/gemini_handler.py` | Gemini integration |
| `ai_router/groq_handler.py` | Groq integration |
| `ai_router/local_handler.py` | Offline heuristic generator |
| `services/language_utils.py` | Language detection |
| `services/chunker.py` | Chunk splitting for long text |
| `services/pdf_utils.py` | PDF extraction |
| `services/ocr_utils.py` | OCR fallback |
| `services/prompt_builder.py` | Prompt construction |
| `utils/logger.py` | Logging helper |

### 16.2 Active Frontend Files

| Path | Purpose |
| --- | --- |
| `templates/base.html` | Shared layout and settings |
| `templates/index.html` | Main home page |
| `templates/chat.html` | Chat page |
| `templates/assistant.html` | Voice assistant page |
| `templates/history.html` | Session history page |
| `templates/live_transcript.html` | Live transcript page |
| `static/record.js` | Live transcript client script |

### 16.3 Support, Experimental, Or Legacy Files

| Path | Current Reading |
| --- | --- |
| `audio_utils.py` | Older alternate transcription module, currently not used by `app.py` |
| `services/translation_service.py` | Translation helper with broken config import (`GEMINI_KEYS`) and no active call path found |
| `services/response_formatter.py` | Empty file |
| `templates/chat/chat_layout.html` | Legacy alternate chat layout |
| `templates/chat/messages_list.html` | Legacy partial |
| `templates/chat/message_ai.html` | Legacy partial |
| `templates/chat/message_user.html` | Legacy partial |
| `templates/chat/normal_chat_view.html` | Legacy alternate chat layout |
| `templates/components/chat_input.html` | Legacy shared component |
| `templates/components/greeting.html` | Legacy shared component |
| `templates/components/loading_indicator.html` | Legacy shared component |
| `templates/components/recording_ui_snippet.html` | Legacy recording snippet |
| `templates/layout/header.html` | Legacy layout partial |
| `templates/layout/sidebar.html` | Legacy layout partial |
| `templates/pdf/pdf_split_view.html` | Legacy PDF split layout |
| `templates/states/manual_text_mode.html` | Legacy home-state template |
| `templates/states/pdf_split_view.html` | Legacy PDF split template referencing missing routes |
| `list_models.py` | Manual utility to list Gemini models |
| `test.py` | Minimal Whisper load smoke script |
| `test_whisper.py` | Manual transcription smoke test |
| `note.txt` | Plain-text storage of API keys; operationally risky |

### 16.4 Runtime, Build, And Asset Directories

| Path | Purpose |
| --- | --- |
| `ffmpeg/` | Bundled FFmpeg binary |
| `whisper_models/` | Local Whisper models |
| `recordings/` | Saved lecture audio |
| `exports/` | Generated note exports |
| `logs/` | Runtime logs |
| `instance/` | SQLite database and runtime files |
| `uploads/` | Legacy audio area kept for migration compatibility |
| `build/` | PyInstaller build artifacts |
| `dist/` | Packaged distribution output |
| `__pycache__/` | Python bytecode cache |
| `.github/` | Present but effectively empty in this snapshot |
| `venv/` | Local Python environment; third-party packages, not project source |

## 17. Design Strategies Used In This Project

### 17.1 Local-First Academic Processing

The project avoids cloud dependency for transcription by shipping local Whisper support and a bundled FFmpeg binary.

### 17.2 Hybrid AI Resilience

The AI strategy is intentionally layered:

- Gemini first
- Groq second
- Offline heuristic fallback last

This is a practical resilience pattern for student-facing tools.

### 17.3 Server-Rendered Simplicity

Using Flask + Jinja keeps deployment simple and makes desktop wrapping straightforward.

### 17.4 Progressive Enhancement On The Frontend

The project progressively adds richer UX through:

- `fetch`
- microphone APIs
- speech APIs
- localStorage

without requiring a frontend build system.

### 17.5 File-Based Operational Simplicity

Recordings, exports, logs, and the DB are kept local and inspectable on disk, which makes the app easier to debug and use offline.

## 18. Strengths Of The Current Implementation

- Clear educational use case
- Works as both a local web app and desktop app
- Local Whisper transcription avoids cloud speech costs
- Has cloud-provider fallback logic
- Has offline fallback for note generation
- Covers text, PDF, audio, chat, and export flows in one product
- Stores sessions and recordings persistently
- Uses straightforward technologies that are easy to understand and extend

## 19. Known Risks, Gaps, And Technical Debt

### 19.1 Security And Secrets

- API keys are hardcoded in `config.py`
- The same keys are duplicated in `note.txt`
- `list_models.py` also contains a hardcoded API key
- Flask `secret_key` is hardcoded in `app.py`
- There is no authentication, user model, or access control

### 19.2 Environment And Deployment Risks

- `requirements.txt` is empty
- OCR depends on external Tesseract installation
- OCR likely also depends on Poppler availability for `pdf2image`
- The project is Windows-oriented in multiple places, especially FFmpeg and Tesseract paths

### 19.3 Functional Gaps

- The active transcription module ignores `voice_model`
- `/api/ask` in `routes/ai_routes.py` passes `preferred_language` to `process_request()`, but the router does not accept that parameter
- `services/translation_service.py` imports `GEMINI_KEYS`, but `config.py` defines `GEMINI_API_KEYS`
- `services/response_formatter.py` is empty
- Legacy templates reference missing routes such as `clear_home_pdf` and `create_session_from_pdf`

### 19.4 Architectural Risks

- `app.py` is large and centralizes too much behavior
- Live transcript state is global in memory, not per user or per session
- One-off export data is stored in Flask's cookie-backed session, which can become too large for big responses
- Startup warms Whisper immediately, which may slow launch
- Frontend logic is spread across very large inline scripts and inline CSS blocks

### 19.5 Data Integrity Risks

- Deleting a `ChatSession` does not explicitly clear `LectureRecording.chat_session_id`
- Session and recording linkage may become stale if records are deleted in certain orders
- Runtime data and source code live together in the repo when run from source

### 19.6 Voice UX Risks

- Wake-word detection is very permissive and may false-trigger because it accepts broad matches such as plain `hey`
- Spoken-answer specialization only exists in the JSON assistant flow, not in the normal chat POST flow

### 19.7 Testing Gaps

- No formal automated test suite is present
- Existing test files are manual smoke scripts, not repeatable integration tests

## 20. Recommended Next Steps

If this project is going to be maintained or presented seriously, the highest-value next steps are:

1. Move all secrets to environment variables or a `.env` file and rotate the exposed keys.
2. Create a real `requirements.txt` or `pyproject.toml`.
3. Split `app.py` into route blueprints and service modules.
4. Decide whether `transcriber.py` or `audio_utils.py` is the real long-term transcription implementation and remove the unused path.
5. Remove or repair broken legacy files and routes.
6. Add automated tests for recording, note generation, and session lifecycle.
7. Introduce per-session or per-user live transcript state if multi-user usage is expected.
8. Document external OCR prerequisites explicitly.

## 21. Practical Run Instructions Inferred From The Code

### Web App

Likely local run path:

1. Activate the virtual environment
2. Ensure `whisper_models/base.pt` exists
3. Ensure FFmpeg is available through the bundled `ffmpeg/ffmpeg.exe`
4. Optionally install Tesseract and Poppler for OCR support
5. Run `python app.py`

### Desktop App

Likely local run path:

1. Activate the virtual environment
2. Run `python run_app.py`

### Packaged Desktop Build

Likely packaging path:

1. Use PyInstaller with `run_app.spec`
2. Bundle templates, static assets, FFmpeg, Whisper model files, and Torch/Whisper dependencies

## 22. Final Assessment

EduSense is a solid proof-of-concept to early-product-stage academic assistant with meaningful breadth:

- lecture text understanding
- PDF extraction
- offline transcription
- structured note generation
- persistent chat
- browser voice interaction
- desktop packaging

Its biggest strengths are practical usefulness and fallback resilience. Its biggest weaknesses are operational security, large-monolith structure, missing dependency manifest, and partial drift between active code and legacy code.

If cleaned up, documented, and secured, this project can become a strong local AI study-assistant platform.
