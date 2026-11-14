# SkillSphere

**A full-stack skills barter & live learning platform** where users exchange skills directly with one another — no credits or payments. Teach what you know, learn what you don't, through 1:1 sessions, real-time video classrooms, AI-powered matching, and AI-generated learning tools.

## Overview

SkillSphere is a peer-to-peer learning marketplace. Instead of buying courses, users teach skills they already have (with a mandatory demo video and optional certificates) and learn skills they want, trading time 1:1. The platform pairs them through AI-ranked matching, connects them over real-time chat and WebRTC video classrooms, and supports the full learning loop — practice tasks, per-skill reviews, session recording, and AI-generated quizzes, recommendations, and session notes.

The app is split into two parts:

- **`backend/`** — a Python **FastAPI** service (REST + WebSocket) backed by **MongoDB**, and
- **`frontend/`** — a **React + Vite** single-page application (with Tailwind CSS and dark mode).

## Features

### Onboarding & Auth
- Email/password registration with **6-digit SMS OTP phone verification** (Twilio; falls back to logging the code in the backend console when Twilio is not configured)
- **Google & Facebook OAuth** sign-in (server-side redirect flow, CSRF `state` kept in a signed session cookie)
- **Forgot password** flow (email OTP via SMTP → verify OTP → reset using a short-lived, single-use verification token)
- Profile completion wizard after sign-up
- Change password, availability schedule, notification and privacy settings; theme (`light` / `dark` / `system`)

### Skills & Matching
- **Teaching skills** — add skills with a mandatory demo video, optional certificates, and AI-scored video quality (10-point Gemini vision score, cached per skill)
- **Learning skills** — track progress, cancel with a reason, or mark skills as fully acquired
- **AI-powered matching** — Google Gemini ranks potential teachers by rating (40%), experience (30%), and demo-video quality (30%), with a local weighted fallback when AI is unavailable. Results are cached for 24h and invalidated when the user's skills change.
- **Match requests** — send/accept/reject/cancel skill-specific learning requests (accepting creates a Session)

### 1:1 Sessions
- Schedule and manage teaching/learning sessions (completed, no-show, cancelled)
- **Practice tasks** — teachers assign, learners submit, teachers review
- **Per-skill reviews** (1–5 stars) that recalculate the teacher's rating for that specific skill only

### Real-time Communication
- **Chat** — WebSocket real-time messaging with file/image upload, read receipts, and shared session notes
- **Live Classroom** — WebRTC video calls with a collaborative whiteboard (draw/erase/clear/undo/text), screen sharing, raise-hand, in-classroom chat, attendance tracking, and engagement scoring
- **Session recording** — teacher records to MongoDB **GridFS** via `MediaRecorder`

### AI Features (Google Gemini)
- **Resume Analyzer** — upload a PDF/DOCX resume (max 5 MB) and get AI skills/gap analysis and feedback
- **Skill Quizzes** — AI-generated 8-question MCQs, cached per skill, with score tracking and results history
- **Session Notes** — generate downloadable, branded PDF notes **fully locally, with no API keys**: session audio is transcribed with `openai-whisper`, shared-screen and whiteboard snapshots are read with local OCR (`easyocr`), the in-classroom chat is folded in, and everything is summarized by a local **Ollama** map-reduce pass. If audio, OCR or Ollama is unavailable, the PDF still builds from whatever material exists.
- **Video Notes** — generate downloadable PDF notes **from a session recording**, using Gemini plus local `openai-whisper` transcription when available
- **Learning Recommendations** — personalized learning path, skill gaps, tips, and growth summary
- Gemini model auto-resolution with fallback candidates (`gemini-3.5-flash`, `gemini-flash-latest`) and placeholder-key detection at startup

### Platform
- Global search across skills and users
- **In-app notification center** — persisted, DB-backed notifications for live-session events (scheduled/started), messages, and system events, with unread counts, mark-as-read, and mark-all-as-read. Unread counts are refreshed by the frontend via API polling every 30 s — there is no real-time popup/toast alert (see [Known Limitations / Roadmap](#known-limitations--roadmap)).
- Recent activity feed (merged across sessions, live sessions, match requests, messages, and resume analysis)
- User browse UI with skill/experience filters and pagination
- Full dark mode support

## Known Limitations / Roadmap

Features that are planned or partially implemented, and how they currently differ from a fully polished experience:

- **Real-time popup/toast notifications (WhatsApp-style)** — *planned.* Notifications are currently an in-app notification center: events are persisted to the database and the unread count/bell is refreshed by the frontend via a ~30s polling interval. There is no live push (WebSocket/browser push) or popup/toast that alerts the user instantly when a new message, match request, or session event occurs while they are on a different page.
- **Match-request notifications** — *planned.* Request/accept events rely on the activity feed and chat sessions rather than a dedicated in-app notification entry.

## Tech Stack

### Frontend
| Technology | Version | Purpose |
| --- | --- | --- |
| React + React DOM | ^18.3.1 | UI library |
| React Router DOM | ^6.24.0 | Client-side routing (`BrowserRouter`) |
| Vite | ^5.3.1 | Dev server & build tool |
| Tailwind CSS | ^3.4.4 | Styling (custom design system, `class`-based dark mode) |
| lucide-react | ^0.468.0 | Icons |
| vite-plugin-mkcert | ^2.1.0 | Dependency for optional local HTTPS (certs are generated by `npm run generate-certs`) |
| Node test runner (`node --test`) | — | Frontend unit tests via `npm run test` |
| Outfit + Inter | Google Fonts | Display / body fonts |

### Backend
| Technology | Version | Purpose |
| --- | --- | --- |
| Python | 3.10+ | Runtime |
| FastAPI | 0.111.0 | Web framework (ASGI) |
| Uvicorn | 0.30.1 | ASGI server |
| MongoDB | — | Database (local or Atlas) |
| Motor | 3.7.1 | Async MongoDB driver |
| Beanie | 1.29.0 | Async ODM (MongoDB documents) |
| GridFS (Motor) | — | Session recording storage |
| python-jose | 3.3.0 | JWT signing/verification (HS256) |
| bcrypt | 4.2.1 | Password hashing |
| Authlib | 1.7.2 | Google & Facebook OAuth |
| google-generativeai | 0.8.3 | Gemini AI features (matching, video scoring, resume, quizzes, notes, recommendations) |
| openai-whisper | 20250625 | Local speech-to-text for session & video notes (pulls in PyTorch — large, optional) |
| easyocr | 1.7.2 | Local OCR for shared-screen & whiteboard snapshots (pure `pip`, no system binary; downloads models on first use) |
| Ollama (external service) | — | Local LLM server used to summarize session notes (`http://localhost:11434`) |
| FFmpeg (external binary) | — | Recording processing & audio extraction (invoked via `subprocess`; must be on `PATH`) |
| Pillow | 12.3.0 | Image handling |
| pypdfium2 | 5.13.0 | PDF rendering support |
| Twilio (via `httpx`) | — | Optional signup SMS OTP delivery — REST API, no extra SDK package (console fallback in dev) |
| aiosmtplib | 5.1.2 | SMTP email delivery for password-reset OTPs (no console fallback) |
| websockets | 17.0.1 | WebSocket endpoints |
| pdfplumber + pdfminer.six | 0.11.4 / 20231228 | Resume PDF parsing |
| python-docx | 1.1.2 | Resume DOCX parsing |
| fpdf2 | 2.7.9 | PDF session-notes generation |
| python-multipart | 0.0.9 | File upload handling |
| Pydantic + Pydantic-Settings | 2.7.4 / 2.3.4 | Validation & `.env` configuration |

## Project Structure

```
skillsphere-app/
├── .vscode/
│   └── settings.json                   # Python interpreter + analysis paths
├── .gitignore                          # ignores env files, caches, deps, certs
├── README.md
├── hints.txt
├── backend/
│   ├── requirements.txt
│   ├── pytest.ini                      # pytest config (testpaths = tests, asyncio_mode = auto)
│   ├── .env                            # local config — git-ignored, never commit secrets
│   ├── .env.example                    # safe template for local configuration
│   ├── seed_users.py                   # seeds 10 demo users (password: Test@1234)
│   ├── list_models.py                  # dev utility: list available Gemini models
│   ├── uploads/                        # runtime uploads: videos, certificates, resumes, chat files
│   ├── tests/                          # pytest suite
│   │   ├── conftest.py
│   │   ├── test_matching_personalization.py
│   │   ├── test_match_candidate_retrieval.py
│   │   ├── test_match_top5.py
│   │   ├── test_demo_video_scoring.py
│   │   ├── test_gemini_model_config.py
│   │   ├── test_resume_quiz.py
│   │   ├── test_video_processing.py
│   │   ├── test_video_notes_api.py
│   │   └── test_smtp.py
│   ├── scripts/                        # one-off maintenance / diagnostic scripts
│   │   ├── cleanup_corrupt_users.py
│   │   ├── cleanup_self_referencing_connections.py
│   │   ├── delete_legacy_users.py
│   │   ├── diagnose_login.py
│   │   ├── diagnose_schedule_connection.py
│   │   ├── merge_duplicate_chats.py
│   │   ├── attach_manual_recording.py
│   │   ├── oneoff_delete_corrupt_users.py
│   │   └── test_smtp.py
│   └── app/
│       ├── main.py                     # FastAPI entry point (middleware, routers, lifespan)
│       ├── core/
│       │   ├── config.py               # env-driven Settings (pydantic-settings)
│       │   ├── database.py             # Motor client + Beanie ODM + GridFS init
│       │   ├── security.py             # bcrypt hashing, JWT create/verify, auth dependency
│       │   ├── email.py                # SMTP email via aiosmtplib + OTP templates (no console fallback)
│       │   ├── sms.py                  # Twilio REST (httpx) SMS OTP + console fallback
│       │   └── gemini.py               # Gemini client + model fallback resolution
│       ├── models/                     # Beanie documents
│       │   ├── user.py, session.py, chat.py, match_request.py, review.py
│       │   ├── live_session.py, notification.py
│       │   ├── quiz_result.py, quiz_cache.py, skill_progress.py
│       ├── routes/                     # API route modules (see API Endpoints)
│       │   ├── auth.py, skills.py, match.py, users.py, chat.py, sessions.py
│       │   ├── resume.py, quiz.py, live_sessions.py
│       │   ├── notifications.py, activity.py, search.py, oauth.py
│       └── services/                   # business logic
│           ├── matching.py             # AI ranking + local fallback + 24h cache
│           ├── rating.py               # per-skill rating recalculation
│           ├── progress.py             # learning progress / recommendations
│           ├── skill_progress.py
│           ├── video_processing.py     # recording validation, GridFS, FFmpeg, transcription
│           └── session_notes.py        # AI session-notes + PDF generation
└── frontend/
    ├── .env.example                    # optional WebRTC STUN/TURN overrides
    ├── index.html
    ├── vite.config.js                  # dev server (HTTPS if certs present) + /api proxy → :8000 (WS enabled)
    ├── tailwind.config.js              # design-system tokens (colors, fonts, shadows, animations)
    ├── postcss.config.js
    ├── package.json
    ├── scripts/
    │   └── generate-certs.bat          # generate cert.pem/key.pem with mkcert
    ├── certs/                          # local HTTPS certs (git-ignored, generated)
    └── src/
        ├── main.jsx                    # React entry (BrowserRouter + StrictMode)
        ├── App.jsx                     # all route definitions
        ├── index.css                   # Tailwind + custom design system / dark mode
        ├── context/AuthContext.jsx     # auth state, login/logout, profile loading
        ├── lib/
        │   ├── api.js                  # fetch wrapper for every endpoint + WS URLs
        │   ├── useRecording.js         # MediaRecorder → GridFS upload hook
        │   ├── dateUtils.js            # time formatting / session-window helpers
        │   ├── downloadFilename.mjs    # filename helper (unit-tested)
        │   ├── liveClassroomUtils.mjs  # classroom/recording helpers (unit-tested)
        │   ├── scheduleSessionUtils.mjs # scheduling helpers (unit-tested)
        │   └── __tests__/              # node --test unit tests
        ├── components/                 # Navbar, Sidebar, AppLayout, AuthHeader, AuthShell,
        │                               # ProtectedRoute, ProtectedLayout, TopHeader,
        │                               # OAuthCallback, GlobalSearch, RateSessionModal, ErrorBoundary
        ├── pages/                      # one component per route (see table below)
        └── ui/                         # reusable primitives: Button, Card, Badge, Input,
                                        # Avatar, Spinner, Tabs, EmptyState, PasswordInput
```

## Prerequisites

- **Node.js 18+** and **npm**
- **Python 3.10+**
- **MongoDB** running locally (`mongodb://localhost:27017`) or a MongoDB Atlas connection string
- Optional — required only for the corresponding features:
  - **FFmpeg** on your `PATH` (recording processing + audio extraction for session & video notes)
  - **Ollama** running locally with a pulled model (local session-notes summarization — **no API key needed**; see below)
  - **Google Gemini API key** (other AI features: matching ranking, video scoring, resume analysis, quizzes, recommendations, video notes)
  - **Twilio credentials** (real signup SMS OTPs; the code is logged to the console otherwise)
  - **SMTP credentials** (password-reset OTP emails — there is **no** console fallback, so reset emails simply fail to send if SMTP is unconfigured)
  - **Google / Facebook OAuth app credentials** (social sign-in buttons are gracefully disabled without them)
  - **mkcert** on your `PATH` (only to serve the frontend over HTTPS for camera/mic on LAN devices)

> Installing `openai-whisper` and `easyocr` (both in `requirements.txt`) pulls in **PyTorch**, a large download. If you don't need local transcription/OCR, you can install the rest of the requirements and skip them — the notes pipeline degrades gracefully and simply omits audio/screen content.

### Local session notes (Whisper + easyocr + Ollama)

The **Session Notes** pipeline runs entirely on your machine — no external API keys:

| Stage | Tool | Install |
| --- | --- | --- |
| Audio → text | `openai-whisper` | `pip install -r requirements.txt` (already included) |
| Screen/whiteboard → text | `easyocr` | `pip install -r requirements.txt` (already included; downloads OCR models on first use) |
| Summarize | **Ollama** | Install from [ollama.com](https://ollama.com), then pull a small model |

```bash
# 1. Start Ollama (it runs at http://localhost:11434 by default)
ollama serve

# 2. Pull a small, fast summarization model
ollama pull llama3.2:1b
```

The OCR models (~100 MB) are downloaded automatically the first time notes are generated. The default Ollama model is `llama3.2:1b`; override it with `OLLAMA_NOTES_MODEL`. If Ollama is not running, the pipeline falls back to a deterministic summary built only from the transcript/OCR/chat text.

## Installation / Setup

### 1. Clone the repository

```bash
git clone <your-repo-url>
cd skillsphere-app
```

### 2. Backend

```bash
cd backend
python -m venv venv
# Windows:
venv\Scripts\activate
# macOS/Linux:
source venv/bin/activate

pip install -r requirements.txt
```

Copy `backend/.env.example` to `backend/.env` and fill in your values (`.env` is git-ignored). The minimal set to get things running:

```bash
MONGO_URI=mongodb://localhost:27017
MONGO_DB_NAME=skillsphere
JWT_SECRET=some-long-random-string
```

### 3. Frontend

```bash
cd ../frontend
npm install
```

### 4. Optional: enable HTTPS for camera/mic on LAN devices

```bash
npm run generate-certs     # requires mkcert on PATH
```

Then restart `npm run dev`.

### 5. Seed demo data (optional)

```bash
cd backend            # (venv active)
python seed_users.py
```

Creates 10 demo users with various skills (all using password `Test@1234`) so you can explore matching, chat, and sessions.

## Environment Variables

The backend reads configuration from `backend/.env`. **Never commit this file** — it is git-ignored and can contain real passwords/keys. Leave secrets empty to use the app's graceful fallbacks (console-only **SMS** OTPs, AI features disabled, social buttons hidden).

| Variable | Description | Default |
| --- | --- | --- |
| `MONGO_URI` | MongoDB connection string | `mongodb://localhost:27017` |
| `MONGO_DB_NAME` | Database name | `skillsphere` |
| `JWT_SECRET` | Secret for JWT signing (HS256). **Set a real random value in production** | placeholder (`replace_this_with_a_long_random_secret`) |
| `JWT_ALGORITHM` | JWT algorithm | `HS256` |
| `JWT_EXPIRE_MINUTES` | Token expiry in minutes | `10080` (7 days) |
| `GEMINI_API_KEY` | Google Gemini API key (required for AI features) | — |
| `GEMINI_MODEL` | Preferred Gemini model (e.g. `gemini-2.5-flash`); falls back to built-in candidates when empty | `""` |
| `WHISPER_MODEL` | Local Whisper transcription model: `tiny` / `base` / `small` / `medium` / `large` | `base` |
| `OLLAMA_BASE_URL` | Base URL of the local Ollama server used to summarize session notes | `http://localhost:11434` |
| `OLLAMA_NOTES_MODEL` | Ollama model used for session-notes summarization | `llama3.2:1b` |
| `OLLAMA_TIMEOUT_SECONDS` | Per-request timeout (seconds) for Ollama summarization calls | `240` |
| `OCR_ENGINE` | OCR engine for screen/whiteboard snapshots: `auto` / `easyocr` / `pytesseract` | `auto` |
| `OCR_LANGUAGES` | Comma-separated OCR language codes | `en` |
| `GOOGLE_CLIENT_ID` | Google OAuth client ID | — (optional) |
| `GOOGLE_CLIENT_SECRET` | Google OAuth client secret | — (optional) |
| `FACEBOOK_CLIENT_ID` | Facebook OAuth app ID | — (optional) |
| `FACEBOOK_CLIENT_SECRET` | Facebook app secret | — (optional) |
| `FRONTEND_URL` | Origin OAuth callbacks redirect back to with the JWT | `http://localhost:5173` |
| `TWILIO_ACCOUNT_SID` | Twilio account SID (required for real signup SMS OTPs) | — (optional) |
| `TWILIO_AUTH_TOKEN` | Twilio auth token | — (optional) |
| `TWILIO_PHONE_NUMBER` | Twilio-owned sender in E.164 format (e.g. `+14155552671`) | — (optional) |
| `TWILIO_MESSAGING_SERVICE_SID` | Alternative to `TWILIO_PHONE_NUMBER` | — (optional) |
| `SMTP_HOST` | SMTP server host (used for password-reset OTP emails) | — (`.env` example uses `smtp.gmail.com`) |
| `SMTP_PORT` | SMTP port | `587` |
| `SMTP_USERNAME` | SMTP login user (alias: `SMTP_USER`) | — |
| `SMTP_PASSWORD` | SMTP app password (aliases accepted; all whitespace is stripped so Gmail App Passwords work) | — |
| `SMTP_FROM_EMAIL` | Sender email (alias: `SMTP_FROM`) | — |
| `SMTP_FROM_NAME` | Sender display name | `SkillSphere` |
| `PORT` | Backend server port | `8000` |

> **SMS OTP (signup):** when the Twilio credentials are missing, the signup verification code is **logged to the backend console** instead of being sent.
>
> **Email OTP (password reset):** there is **no console fallback** — if SMTP is unconfigured or the send fails, the reset email is simply not delivered, and the failure is logged loudly.
>
> **Note:** the AI layer also treats placeholder Gemini keys (`your_gemini_api_key_here`, `CHANGE_ME`, `REPLACE_ME`, empty) as "unset" and logs a warning at startup.

## Usage

### Run the backend (development)

```bash
cd backend
venv\Scripts\activate        # Windows
source venv/bin/activate     # macOS/Linux
uvicorn app.main:app --reload --port 8000
```

- Health check: `GET http://localhost:8000/api/health`
- Interactive API docs (Swagger): `http://localhost:8000/docs`
- When Twilio is not configured, **signup OTP codes are logged to this console**

### Run the frontend (development)

```bash
cd frontend
npm run dev
```

Opens at `http://localhost:5173`. The Vite dev server (bound to `host: true`) proxies `/api` calls — including WebSocket upgrades — to the backend on port `8000`.

### Build for production

```bash
cd frontend
npm run build        # outputs to dist/
npm run preview      # serve the production build locally
```

For production deployment, serve the `frontend/dist/` files from any static host and reverse-proxy `/api` (HTTP + WebSocket) to the backend on port `8000`. Run the backend with:

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

### Accessing from other devices on the LAN

`server.host: true` exposes the dev server on your local network at `http://<your-local-ip>:5173`. However, the **camera/mic features in the live classroom require a secure context (HTTPS)**.

`vite.config.js` already reads `frontend/certs/cert.pem` and `frontend/certs/key.pem` and turns on `server.https` automatically when both exist. Generate them once with mkcert:

```bash
cd frontend
npm run generate-certs     # wraps: mkcert -install && mkcert localhost 127.0.0.1 <ip> ::1
```

Then restart `npm run dev` and reach the app at:

```
https://<your-local-ip>:5173
```

**Certificate warning:** browsers on devices other than the one that generated the certificate will show a warning because the self-signed certificate is only trusted on the generating machine. This is expected — click **"Advanced" > "Proceed"** (or the equivalent) to continue.

## Scripts

### Frontend (npm)
| Command | Description |
| --- | --- |
| `npm run dev` | Start the Vite dev server (port 5173; HTTPS if certs exist) |
| `npm run build` | Build a production bundle into `dist/` |
| `npm run preview` | Preview the production build |
| `npm run test` | Run frontend unit tests with Node's built-in test runner (`node --test`) |
| `npm run generate-certs` | Generate local HTTPS certificates with mkcert |

### Backend (Python)
| Command (run from `backend/`) | Description |
| --- | --- |
| `uvicorn app.main:app --reload --port 8000` | Run the API server in dev mode |
| `pytest` | Run the backend test suite (configured by `pytest.ini`: `testpaths = tests`, `asyncio_mode = auto`) |
| `python seed_users.py` | Seed 10 demo users |
| `python list_models.py` | List Gemini models currently available on your key |
| `python scripts/cleanup_corrupt_users.py` | Inspect/remove corrupt user documents |
| `python scripts/cleanup_self_referencing_connections.py` | Remove self-referencing connection records |
| `python scripts/delete_legacy_users.py` | Delete legacy/outdated user documents |
| `python scripts/diagnose_login.py` | Inspect stored user docs for a given email |
| `python scripts/diagnose_schedule_connection.py` | Show the raw match-request docs between two users |
| `python scripts/merge_duplicate_chats.py` | Merge duplicate per-session chats |
| `python scripts/attach_manual_recording.py` | Attach a recording file to a LiveSession in GridFS |
| `python scripts/test_smtp.py` | Verify SMTP configuration by sending a test email |

The backend test suite lives in `backend/tests/` (pytest, async mode enabled). It covers AI matching personalization/top-5 ranking, candidate retrieval, demo-video scoring, Gemini model config, video processing/notes API, and SMTP.

## API Endpoints

All endpoints are prefixed with `/api` and REST routes require a `Authorization: Bearer <jwt>` header (except health + OAuth). Interactive docs at Swagger `/docs`.

### Health
| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/health` | Health check |

### Auth (`/api/auth`)
| Method | Path | Purpose |
| --- | --- | --- |
| `POST` | `/auth/register` | Register a new user (requires a phone number; sends a 6-digit OTP by SMS) |
| `POST` | `/auth/login` | Login with email + password |
| `POST` | `/auth/verify-otp` | Verify the signup SMS OTP |
| `POST` | `/auth/resend-otp` | Resend the signup SMS OTP |
| `POST` | `/auth/forgot-password` | Request a password-reset OTP (sent by email) |
| `POST` | `/auth/verify-reset-otp` | Verify password-reset OTP → returns a verification token |
| `POST` | `/auth/resend-reset-otp` | Resend password-reset OTP |
| `POST` | `/auth/reset-password` | Reset password with the verification token |
| `GET` | `/auth/me` | Get the current user's profile |
| `PUT` | `/auth/me` | Update profile (name, bio, education, links) |
| `PUT` | `/auth/me/password` | Change password (requires current password) |
| `PUT` | `/auth/me/settings` | Update settings (theme, notifications, privacy) |
| `PUT` | `/auth/me/availability` | Update the weekly availability schedule |

### Skills (`/api/skills`)
| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/skills` | Get all teaching + learning skills with progress |
| `POST` | `/skills/teach` | Add a teaching skill (multipart: demo video + certificates) |
| `PUT` | `/skills/teach/{skill_name}` | Update a teaching skill |
| `DELETE` | `/skills/teach/{skill_name}` | Remove a teaching skill + files |
| `POST` | `/skills/learn` | Add a skill to the learning list |
| `DELETE` | `/skills/learn?skill_name=` | Remove a learning skill |
| `POST` | `/skills/learn/cancel` | Cancel an in-progress learning skill (with reason) |
| `POST` | `/skills/learn/{skill_name}/acquire` | Mark a learning skill as fully acquired |

### Match (`/api/match`)
| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/match?limit=&force=` | Get AI-ranked matches (24h cache; `force` bypasses it) |
| `POST` | `/match/request` | Send a match request for a skill |
| `GET` | `/match/requests?status=` | Get match requests (incoming/outgoing/all) |
| `PUT` | `/match/requests/{request_id}/accept` | Accept a request (creates a Session) |
| `PUT` | `/match/requests/{request_id}/reject` | Reject a request |
| `DELETE` | `/match/requests/{request_id}` | Cancel an outgoing pending request |

### Users (`/api/users`)
| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/users/browse?learn=&teach=&experience=&page=&limit=` | Browse/filter users |
| `GET` | `/users/{user_id}` | Public profile + reviews + request status |

### Chat (`/api/chat`)
| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/chat` | List conversations |
| `GET` | `/chat/{chat_id}?limit=&before=` | Get chat messages (paginated) |
| `POST` | `/chat` | Create/reuse a chat for a session |
| `POST` | `/chat/{chat_id}/upload` | Upload a file/image to a chat |
| `GET` | `/chat/{chat_id}/notes` | Get shared session notes |
| `PUT` | `/chat/{chat_id}/notes` | Update shared session notes |
| `PUT` | `/chat/{chat_id}/read` | Mark a chat as read |
| `WS` | `/chat/ws/{chat_id}?token=` | WebSocket for real-time messaging |

### Sessions (`/api/sessions`)
| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/sessions` | List all sessions |
| `GET` | `/sessions/stats` | Session statistics (skills learned/taught) |
| `GET` | `/sessions/history?skill=&role=` | Session history with reviews |
| `GET` | `/sessions/progress/recommendations` | Get AI learning recommendations |
| `POST` | `/sessions/progress/recommendations` | Force-refresh AI recommendations |
| `GET` | `/sessions/{session_id}` | Get session detail |
| `PUT` | `/sessions/{session_id}/status` | Update status (complete/no-show/cancel) |
| `PUT` | `/sessions/{session_id}/practice-task` | Teacher assigns a practice task |
| `PUT` | `/sessions/{session_id}/practice-submit` | Learner submits practice |
| `PUT` | `/sessions/{session_id}/practice-review` | Teacher reviews a practice submission |
| `POST` | `/sessions/{session_id}/review` | Submit a session review (1–5) |
| `WS` | `/sessions/ws/{session_id}/signal?token=` | WebRTC signaling for 1:1 calls |

### Resume (`/api/resume`)
| Method | Path | Purpose |
| --- | --- | --- |
| `POST` | `/resume/upload` | Upload a resume (PDF/DOCX, max 5 MB) |
| `DELETE` | `/resume` | Remove the uploaded resume |
| `POST` | `/resume/analyze?force=` | AI-powered resume analysis (Gemini) |

### Quiz (`/api/resume/quiz`)
| Method | Path | Purpose |
| --- | --- | --- |
| `POST` | `/resume/quiz?regenerate=` | Generate an AI skill quiz (8 MCQs) |
| `POST` | `/resume/quiz/submit` | Submit quiz answers → get score |
| `GET` | `/resume/quiz/results` | Get all quiz results |

### Live Sessions (`/api/live-sessions`)
| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/live-sessions` | List all live sessions |
| `GET` | `/live-sessions/upcoming` | Get upcoming live sessions |
| `GET` | `/live-sessions/{id}` | Get live session detail |
| `POST` | `/live-sessions` | Schedule a live session |
| `PUT` | `/live-sessions/{id}/status` | Start/end/cancel a live session |
| `POST` | `/live-sessions/{id}/review` | Submit a live-session review (student only) |
| `POST` | `/live-sessions/{id}/recording/upload` | Upload a recording (GridFS) |
| `POST` | `/live-sessions/{id}/notes/generate` | Generate AI session notes |
| `GET` | `/live-sessions/{id}/notes` | Get generated session notes |
| `GET` | `/live-sessions/{id}/notes/pdf` | Download session notes as PDF |
| `POST` | `/live-sessions/{id}/video-notes/pdf` | Generate + download PDF notes from a recording (Whisper + Gemini) |
| `WS` | `/live-sessions/ws/{id}/classroom?token=` | Classroom WebSocket (WebRTC, whiteboard, chat, recording) |

### Notifications (`/api/notifications`)
| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/notifications` | List notifications (last 50) |
| `GET` | `/notifications/unread-count` | Get unread notification count |
| `PUT` | `/notifications/read` | Mark a single notification as read |
| `PUT` | `/notifications/read-all` | Mark all notifications as read |

### Activity (`/api/activity`)
| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/activity?limit=` | Recent activity feed |

### OAuth (`/api/oauth`)
| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/oauth/google/login` | Redirect to the Google consent screen |
| `GET` | `/oauth/google/callback` | Google OAuth callback → JWT → frontend redirect |
| `GET` | `/oauth/facebook/login` | Redirect to the Facebook consent screen |
| `GET` | `/oauth/facebook/callback` | Facebook OAuth callback → JWT → frontend redirect |

### Search (`/api/search`)
| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/search?q=` | Global search across skills and users |

### Static Files
| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/uploads/*` | Serve uploaded files (videos, certificates, resumes, chat files) |

## Frontend Routes

| Route | Page | Purpose |
| --- | --- | --- |
| `/` | Home | Public landing page |
| `/register`, `/login` | Register / Login | Authentication |
| `/verify-email` | VerifyEmail | Signup SMS OTP verification |
| `/complete-profile` | CompleteProfile | Onboarding wizard |
| `/forgot-password` | ForgotPassword | Password reset flow |
| `/oauth/callback` | OAuthCallback | Handles Google/Facebook post-redirect JWT |
| `/dashboard` | Dashboard | Stats, progress, recommendations, activity |
| `/skills` | Skills | Manage teaching & learning skills |
| `/hub` | Hub | Sessions hub, grouped by connection, plus demo videos |
| `/discover` | Discover | AI-ranked matches + user browsing/filtering |
| `/profile/:id` | Profile | Public user profile |
| `/requests` | Requests | Match requests management |
| `/chat`, `/chat/:chatId` | ChatList / Chat | Conversations and messaging |
| `/session/:sessionId` | Session | 1:1 session detail + WebRTC call |
| `/resume-analyser` | ResumeAnalyser | Upload + AI analyze a resume |
| `/quiz/:skill` | Quiz | AI skill quiz |
| `/schedule-session` | ScheduleSession | Schedule a live session |
| `/live-sessions` | LiveSessions | Upcoming live sessions |
| `/classroom/:liveSessionId` | LiveClassroom | WebRTC classroom (whiteboard, screen share, recording) |
| `/classroom/:liveSessionId/notes` | SessionNotes | AI session notes + PDF download |
| `/settings` | Settings | Profile, password, availability, notifications, privacy, theme |

## Important Modules

- **`backend/app/core/config.py`** — single source of truth for all environment configuration (pydantic-settings reads `backend/.env`). Accepts `SMTP_USER`/`SMTP_USERNAME` and `SMTP_FROM`/`SMTP_FROM_EMAIL` aliases, and normalizes Gmail App Passwords by stripping whitespace.
- **`backend/app/core/database.py`** — initializes the async Motor client, the Beanie document registry, and the GridFS bucket used for recordings.
- **`backend/app/core/security.py`** — bcrypt hashing and JWT creation/verification; provides the `get_current_user` dependency used across routes.
- **`backend/app/core/email.py`** — SMTP delivery with branded HTML OTP templates and email masking for logs. Used for **password-reset** OTPs. There is deliberately **no console fallback** — a failed/unconfigured send is logged and the email is not delivered.
- **`backend/app/core/sms.py`** — Twilio SMS delivery (via `httpx` against the REST API, no SDK) with phone masking and a **console fallback** for local dev. Used for **signup** OTPs.
- **`backend/app/core/gemini.py`** — Gemini client setup with model auto-resolution and fallback candidates; used by matching, video-quality scoring, and every AI route.
- **`backend/app/services/matching.py`** — the complete match pipeline: skill-driven DB prefilter, lazy video-quality scoring, Gemini ranking (with a local weighted fallback), and a 24 h per-user cache.
- **`backend/app/services/rating.py`** — recalculates a teacher's rating for one specific skill from its own reviews (never a global average).
- **`backend/app/services/video_processing.py`** — validates recordings, stores them in GridFS, runs FFmpeg, and drives Whisper transcription for video session notes.
- **`backend/app/services/session_notes.py`** — builds AI session summaries from attendance/chat/whiteboard data and renders the branded PDF.
- **`frontend/src/lib/api.js`** — the single API client: every endpoint + WebSocket URL builder, token handling, and file-upload helpers. Backend/frontend contracts are easiest to trace from here.
- **`frontend/src/context/AuthContext.jsx`** — global auth state (token, profile, loading, logout), powers route guards and theme management.
- **`frontend/src/ui/`** — the design-system primitives reused across all pages.

## Contributing

Contributions are welcome! To contribute:

1. Fork the repository.
2. Create a feature branch (`git checkout -b feature/your-feature`).
3. Make your changes and commit them (`git commit -am 'Add a new feature'`).
4. Push to the branch (`git push origin feature/your-feature`).
5. Open a pull request and describe your changes.

Please ensure your code follows the existing project conventions and that the app builds/runs before submitting a PR. Run the tests first:

```bash
# Backend
cd backend && pytest

# Frontend
cd frontend && npm run test
```

## License

No `LICENSE` file is currently included in this repository, so no formal license terms apply until one is added. If you intend to distribute this code, add a license file and update this section.

## Notes

Manual notes preserved from the original README:

- **Screenshots / Demo** — *Screenshots to be added.*
- **`.env.example`** — A sanitized `backend/.env.example` is committed as a template (with no real credentials). Copy it to `backend/.env` and fill in your values; `.env` stays git-ignored.
- **Original license claim** — the previous README stated "MIT License. See `LICENSE` for details," but no `LICENSE` file exists in the repository; the License section above reflects that.
- **HTTPS for camera/mic** — required for the live classroom; see [Accessing from other devices on the LAN](#accessing-from-other-devices-on-the-lan). `vite.config.js` already reads `certs/cert.pem` + `key.pem` and enables HTTPS when present — generate them with `npm run generate-certs`.

Additional notes from this revision:

- **OTP channels** — signup verification is by **SMS (Twilio)**; password reset is by **email (SMTP)**. The README previously described signup as email OTP and claimed a console fallback for email; both have been corrected to match `backend/app/core/sms.py` and `backend/app/core/email.py`.
- **Test suite** — the backend now has a configured `pytest` suite (`backend/tests/`); the older "no Python test framework configured" note was out of date. The frontend has `npm run test` (Node's built-in runner).
