# SkillSphere

## 1. Overview

SkillSphere is a full-stack peer-to-peer skill barter and live learning platform. Users teach skills they already know and learn skills they want without credits or payments. The app combines AI-ranked matching, 1:1 sessions, real-time chat, WebRTC classrooms, recordings, quizzes, resume analysis, and generated study notes.

The repository contains two applications:

- `backend/` — Python FastAPI service using MongoDB, REST, WebSockets, and background workers.
- `frontend/` — React single-page application built with Vite and Tailwind CSS.

## 2. Table of contents

1. [Overview](#1-overview)
2. [Table of contents](#2-table-of-contents)
3. [Product highlights](#3-product-highlights)
4. [Feature map](#4-feature-map)
5. [Architecture](#5-architecture)
6. [Technology stack](#6-technology-stack)
7. [Project structure](#7-project-structure)
8. [Prerequisites](#8-prerequisites)
9. [Quick start](#9-quick-start)
10. [Backend setup](#10-backend-setup)
11. [Frontend setup](#11-frontend-setup)
12. [Environment configuration](#12-environment-configuration)
13. [Running locally](#13-running-locally)
14. [LAN access and HTTPS](#14-lan-access-and-https)
15. [Authentication and authorization](#15-authentication-and-authorization)
16. [API overview](#16-api-overview)
17. [Frontend routes](#17-frontend-routes)
18. [Real-time communication](#18-real-time-communication)
19. [AI and notes pipeline](#19-ai-and-notes-pipeline)
20. [Data storage](#20-data-storage)
21. [Background jobs](#21-background-jobs)
22. [Testing](#22-testing)
23. [Scripts](#23-scripts)
24. [Build and deployment](#24-build-and-deployment)
25. [Security notes](#25-security-notes)
26. [Troubleshooting](#26-troubleshooting)
27. [Known limitations and roadmap](#27-known-limitations-and-roadmap)
28. [Contributing](#28-contributing)
29. [Additional notes](#29-additional-notes)

## 3. Product highlights

- Direct skill exchange with no wallet, credits, or payment flow.
- Teaching skills require a demo video; certificates are optional.
- AI-ranked teacher discovery with a local weighted fallback when Gemini is unavailable.
- 1:1 session scheduling, practice tasks, reviews, and per-skill rating recalculation.
- WebSocket chat with uploads, read receipts, and shared notes.
- WebRTC live classroom with video, audio, screen sharing, whiteboard, chat, raise-hand, attendance, recording, and snapshots.
- Recordings are stored in MongoDB GridFS and support HTTP range streaming.
- Resume analysis, cached skill quizzes, recommendations, and video scoring.
- Persistent notification center plus amber toast popups for API errors, WebSocket events, and uncaught browser errors.
- Local and hosted note-generation paths using Whisper, OCR, Gemini, Ollama, or a deterministic fallback.

## 4. Feature map

| Area | What is implemented |
| --- | --- |
| Onboarding | Email/password registration, SMS OTP phone verification, profile wizard, Google/Facebook OAuth, password reset |
| Skills | Teaching skills with demo videos and certificates, learning list, progress, cancellation, acquisition |
| Matching | Gemini ranking, local fallback, 24-hour cache, match requests, accept/reject/cancel |
| Sessions | Scheduling, status changes, practice tasks, reviews, statistics, recommendations |
| Chat | Conversations, paginated messages, file/image uploads, shared notes, read receipts, WebSocket updates |
| Classroom | WebRTC signaling, whiteboard, screen share, snapshots, recording, attendance, engagement data |
| Notes | Durable job queue, status polling, PDF output, audio transcription, OCR, Gemini/Ollama/deterministic summaries |
| AI | Match ranking, video quality scoring, resume analysis, quizzes, recommendations, video notes |
| Platform | Global search, activity feed, notifications, toast alerts, dark mode, LAN HTTPS support |

## 5. Architecture

```mermaid
flowchart LR
    Browser[Browser] --> SPA[React + Vite SPA]
    SPA -->|HTTP /api| API[FastAPI backend]
    SPA <-->|WebSocket| API
    API --> Mongo[(MongoDB)]
    API --> GridFS[(GridFS recordings and files)]
    API --> Gemini[Google Gemini]
    API --> Ollama[Ollama local LLM]
    API --> Whisper[Whisper transcription]
    API --> OCR[EasyOCR / Tesseract]
    API --> FFmpeg[FFmpeg / ffprobe]
```

In development, Vite listens on port `5173` and proxies `/api` HTTP and WebSocket traffic to FastAPI on port `8000`. In production, serve the built React bundle from a static host and reverse-proxy `/api`, including WebSocket upgrades, to the backend.

Authentication flow:

```mermaid
sequenceDiagram
    participant UI as Frontend
    participant API as FastAPI
    participant DB as MongoDB

    UI->>API: POST /api/auth/login
    API->>DB: Find user by email
    API->>API: Verify bcrypt password
    API-->>UI: JWT access token
    UI->>API: GET /api/auth/me with Bearer token
    API->>DB: Load current user
    API-->>UI: User profile
```

Notes pipeline flow:

```mermaid
flowchart TD
    Queue[Notes job queued] --> Worker[Background worker claims job]
    Worker --> Extract[Collect classroom chat, snapshots, and context]
    Worker --> Audio[Optional Whisper transcription]
    Worker --> OCR[Optional OCR of visual material]
    Worker --> LLM[Gemini, Ollama, or deterministic summary]
    Worker --> PDF[Render branded PDF notes]
    PDF --> Ready[Notes marked ready]
```

## 6. Technology stack

### Frontend

| Technology | Version | Purpose |
| --- | --- | --- |
| React + React DOM | `^18.3.1` | UI library |
| React Router DOM | `^6.24.0` | Client-side routing |
| Vite | `^5.3.1` | Dev server and production bundler |
| Tailwind CSS | `^3.4.4` | Utility-first styling and design tokens |
| lucide-react | `^0.468.0` | Icons |
| Node test runner | built in | Unit tests via `npm test` |
| mkcert CLI | external, optional | Local HTTPS certificate generation |

### Backend

| Technology | Version | Purpose |
| --- | --- | --- |
| Python | 3.10+ recommended | Runtime |
| FastAPI | `0.111.0` | HTTP and WebSocket API |
| Uvicorn | `0.30.1` | ASGI server |
| MongoDB | external | Primary database |
| Motor | `3.7.1` | Async MongoDB driver |
| Beanie | `1.29.0` | Async document ODM |
| GridFS | Motor | Recording and binary storage |
| python-jose | `3.3.0` | JWT signing and verification |
| bcrypt | `4.2.1` | Password hashing |
| Authlib | `1.7.2` | OAuth flows |
| google-generativeai | `0.8.3` | Gemini AI features |
| openai-whisper | `20250625` | Local speech-to-text |
| easyocr | `1.7.2` | Local OCR |
| Ollama | external | Local summarization server |
| FFmpeg / ffprobe | external | Recording processing and audio extraction |
| reportlab / fpdf2 | `4.4.4` / `2.7.9` | PDF generation |
| aiosmtplib | `5.1.2` | SMTP email delivery |
| Twilio REST via httpx | `httpx 0.28.1` | SMS OTP delivery |

## 7. Project structure

```text
skillsphere-app/
├── .vscode/
│   └── settings.json
├── .gitignore
├── README.md
├── backend/
│   ├── .env.example
│   ├── requirements.txt
│   ├── pytest.ini
│   ├── seed_users.py
│   ├── list_models.py
│   ├── app/
│   │   ├── main.py
│   │   ├── core/
│   │   │   ├── config.py
│   │   │   ├── database.py
│   │   │   ├── security.py
│   │   │   ├── email.py
│   │   │   ├── sms.py
│   │   │   └── gemini.py
│   │   ├── models/
│   │   │   ├── user.py
│   │   │   ├── session.py
│   │   │   ├── chat.py
│   │   │   ├── match_request.py
│   │   │   ├── review.py
│   │   │   ├── live_session.py
│   │   │   ├── notification.py
│   │   │   ├── quiz_result.py
│   │   │   ├── quiz_cache.py
│   │   │   ├── skill_progress.py
│   │   │   └── resume_analysis.py
│   │   ├── routes/
│   │   │   ├── auth.py
│   │   │   ├── skills.py
│   │   │   ├── match.py
│   │   │   ├── users.py
│   │   │   ├── chat.py
│   │   │   ├── sessions.py
│   │   │   ├── resume.py
│   │   │   ├── quiz.py
│   │   │   ├── live_sessions.py
│   │   │   ├── notifications.py
│   │   │   ├── activity.py
│   │   │   ├── search.py
│   │   │   └── oauth.py
│   │   └── services/
│   │       ├── matching.py
│   │       ├── rating.py
│   │       ├── progress.py
│   │       ├── skill_progress.py
│   │       ├── video_processing.py
│   │       ├── session_notes.py
│   │       ├── local_notes.py
│   │       ├── notes_pdf.py
│   │       ├── reportlab_notes_pdf.py
│   │       ├── presentation_content.py
│   │       └── resume_analysis.py
│   ├── scripts/
│   ├── tests/
│   └── uploads/
└── frontend/
    ├── .env.example
    ├── index.html
    ├── vite.config.js
    ├── tailwind.config.js
    ├── postcss.config.js
    ├── package.json
    ├── package-lock.json
    ├── scripts/
    │   └── generate-certs.bat
    ├── certs/
    └── src/
        ├── main.jsx
        ├── App.jsx
        ├── index.css
        ├── context/
        ├── components/
        ├── hooks/
        ├── lib/
        ├── pages/
        └── ui/
```

`backend/.env`, `frontend/.env`, `frontend/certs/`, `frontend/dist/`, and `backend/uploads/` are local/runtime paths and are not source-controlled.

## 8. Prerequisites

Required:

- Node.js 18 or newer and npm
- Python 3.10 or newer
- MongoDB running locally or a MongoDB Atlas connection string

Optional, depending on the features you use:

- FFmpeg and ffprobe on `PATH` for recording processing and audio extraction
- Ollama with a pulled model for local note summarization
- Google Gemini API key for AI ranking, scoring, resume analysis, quizzes, recommendations, and some notes paths
- Twilio credentials for real signup SMS OTPs; without them, OTPs are logged to the backend console
- SMTP credentials for password-reset emails; there is no console fallback
- Google and Facebook OAuth app credentials for social sign-in
- mkcert CLI for local HTTPS certificates used by camera and microphone features
- Tesseract binary only if `OCR_ENGINE=pytesseract`
- `faster-whisper` only if you want `WHISPER_BACKEND=faster`; the requirements file installs `openai-whisper`

## 9. Quick start

From the repository root, using Windows PowerShell:

```powershell
git clone <your-repo-url>
cd skillsphere-app
```

Terminal 1 — backend:

```powershell
cd backend
py -3 -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
python -m uvicorn app.main:app --reload --port 8000
```

Terminal 2 — frontend:

```powershell
cd frontend
npm install
Copy-Item .env.example .env
npm run dev
```

Open `http://localhost:5173`. The API health endpoint is `http://localhost:8000/api/health`.

If PowerShell blocks virtual-environment activation, run this once in the current shell:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
```

## 10. Backend setup

Install dependencies:

```powershell
cd backend
py -3 -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Create configuration:

```powershell
Copy-Item .env.example .env
```

At minimum, set a real JWT secret and confirm your MongoDB URI:

```powershell
MONGO_URI=mongodb://localhost:27017
MONGO_DB_NAME=skillsphere
JWT_SECRET=<generate-a-long-random-value>
```

Optional demo data:

```powershell
python seed_users.py
```

The seed script creates demo users with the shared demo password `Test@1234`. Do not use seeded accounts in production.

List available Gemini models for your key:

```powershell
python list_models.py
```

## 11. Frontend setup

Install dependencies:

```powershell
cd frontend
npm install
```

The frontend `.env` file is optional. Copy it if you need TURN, snapshot, or recording overrides:

```powershell
Copy-Item .env.example .env
```

Run the development server:

```powershell
npm run dev
```

Run unit tests and build:

```powershell
npm test
npm run build
npm run preview
```

## 12. Environment configuration

Backend configuration is read from `backend/.env` by `backend/app/core/config.py`. Frontend configuration is read from `frontend/.env` and must use `VITE_` prefixed variables.

Never commit `.env` files or real credentials.

### Backend core

| Variable | Purpose | Template or default value |
| --- | --- | --- |
| `MONGO_URI` | MongoDB connection string | `mongodb://localhost:27017` |
| `MONGO_DB_NAME` | Database name | `skillsphere` |
| `JWT_SECRET` | JWT and OAuth session signing secret | `replace_this_with_a_long_random_secret` |
| `JWT_ALGORITHM` | JWT algorithm | `HS256` |
| `JWT_EXPIRE_MINUTES` | Access token lifetime | `10080` |
| `PORT` | Backend port | `8000` |
| `FRONTEND_URL` | Origin used by OAuth redirects | `http://localhost:5173` |

### Gemini

| Variable | Purpose | Template or default value |
| --- | --- | --- |
| `GEMINI_API_KEY` | Gemini API key; empty disables hosted AI features | empty |
| `GEMINI_MODEL` | Preferred model; empty enables fallback resolution | empty |
| `GEMINI_CONCURRENCY` | Maximum concurrent Gemini calls in notes processing | `3` |

### Whisper, OCR, and local notes

| Variable | Purpose | Template or default value |
| --- | --- | --- |
| `WHISPER_MODEL` | Whisper model size | `small` |
| `WHISPER_BACKEND` | `faster` or `openai` | `faster`, with fallback when unavailable |
| `WHISPER_COMPUTE_TYPE` | Faster-Whisper compute type | `int8` |
| `WHISPER_BEAM_SIZE` | Transcription beam size | `1` |
| `WHISPER_VAD_FILTER` | Enable voice activity filtering | `true` |
| `WHISPER_CONDITION_ON_PREVIOUS_TEXT` | Condition transcription on previous text | `false` |
| `OLLAMA_BASE_URL` | Ollama server URL | `http://localhost:11434` |
| `OLLAMA_NOTES_MODEL` | Ollama model for notes | `llama3.2:3b` |
| `OLLAMA_TIMEOUT_SECONDS` | Ollama request timeout | `240` in template, `60` in code fallback |
| `OLLAMA_CONNECT_TIMEOUT_SECONDS` | Ollama connection timeout | `5.0` |
| `OLLAMA_NUM_CTX` | Ollama context size | `4096` |
| `OLLAMA_NUM_PREDICT` | Maximum predicted tokens | `512` |
| `OLLAMA_NUM_THREAD` | Ollama thread count | `0` |
| `OLLAMA_KEEP_ALIVE` | Ollama model keep-alive | `30m` |
| `OCR_ENGINE` | `auto`, `easyocr`, or `pytesseract` | `auto` |
| `OCR_LANGUAGES` | Comma-separated OCR languages | `en` |
| `NOTES_MAX_OCR_FRAMES` | Maximum OCR frames | `12` |
| `NOTES_OCR_MAX_PX` | Maximum OCR image width | `1280` |
| `NOTES_QUICK_FIRST` | Prefer quick extraction pass | `true` |

### Automatic notes pipeline

| Variable | Purpose | Template or default value |
| --- | --- | --- |
| `NOTES_LLM_PROVIDER` | `auto`, Gemini, Ollama, or deterministic fallback selection | `auto` |
| `NOTES_JOB_TIMEOUT_SECONDS` | Overall job timeout | `900` |
| `NOTES_JOB_DEADLINE_SECONDS` | Job soft deadline | `90` |
| `NOTES_WORKER_POLL_SECONDS` | Queue poll interval | `2.0` |
| `NOTES_JOB_HEARTBEAT_SECONDS` | Worker heartbeat interval | `15` |
| `NOTES_QUEUED_STALE_SECONDS` | Age before queued jobs are stale | `120` |
| `NOTES_GEMINI_MAX_RETRIES` | Gemini retry count | `2` |
| `NOTES_OCR_FALLBACK` | Allow OCR fallback | `true` |
| `NOTES_STUCK_MINUTES` | Age before running jobs are stuck | `30` |
| `NOTES_STALE_LIVE_MINUTES` | Age before live sessions are stale | `180` |
| `NOTES_MAX_TIMELINE_ITEMS` | Timeline item limit | `800` |
| `NOTES_MAX_TRANSCRIPT_CHARS` | Transcript character limit | `40000` |
| `NOTES_MAX_OCR_ITEMS` | OCR item limit | `120` |
| `NOTES_MAX_CHAT_ITEMS` | Chat item limit | `300` |
| `NOTES_MAP_CHUNK_CHARS` | Map-reduce chunk size | `6000` |
| `NOTES_OCR_MIN_CONFIDENCE` | Minimum OCR confidence | `0.35` |
| `NOTES_WHISPER_NO_SPEECH_THRESHOLD` | Whisper silence threshold | `0.6` |
| `NOTES_WHISPER_CHUNK_SECONDS` | Whisper audio chunk size | `600` |

### Notes stage limits and PDF output

| Variable | Purpose | Template or default value |
| --- | --- | --- |
| `NOTES_USE_AUDIO` | Include audio transcription in local notes | `false` |
| `NOTES_USE_LOCAL_LLM` | Prefer local LLM path | `false` |
| `NOTES_EXTRACT_PROVIDER` | `auto`, `gemini`, or `ocr` | `auto` |
| `NOTES_FRAMES_PER_CALL` | Frames sent per extraction call | `6` |
| `NOTES_GEMINI_CONCURRENCY` | Gemini concurrency for notes | `3` |
| `NOTES_MAX_FRAMES` | Maximum visual frames | `40` |
| `NOTES_INCLUDE_CHAT` | Include classroom chat | `true` |
| `NOTES_RELEVANCE_THRESHOLD` | Visual relevance cutoff | `0.25` |
| `NOTES_PDF_MIN_PAGES` | Minimum PDF pages | `3` |
| `NOTES_PDF_MAX_PAGES` | Maximum PDF pages | `8` |
| `NOTES_PDF_MAX_IMAGES` | Maximum embedded images | `0` |
| `NOTES_PDF_ENGINE` | `reportlab` or `fpdf` | `reportlab` |
| `NOTES_EXTRACT_TIMEOUT_SECONDS` | Extraction timeout | `120` |
| `NOTES_TRANSCRIBE_TIMEOUT_SECONDS` | Transcription timeout | `180` |
| `NOTES_OCR_TIMEOUT_SECONDS` | OCR timeout | `120` |
| `NOTES_LLM_TIMEOUT_SECONDS` | LLM timeout | `60` |
| `NOTES_PDF_TIMEOUT_SECONDS` | PDF timeout | `60` |
| `NOTES_BUDGET_FINALIZE` | Finalize stage budget | `5` |
| `NOTES_BUDGET_TRANSCRIBE` | Transcription stage budget | `25` |
| `NOTES_BUDGET_OCR` | OCR stage budget | `20` |
| `NOTES_BUDGET_LLM` | LLM stage budget | `25` |
| `NOTES_BUDGET_RENDER` | Render stage budget | `5` |
| `NOTES_OLLAMA_MIN_SECONDS` | Minimum Ollama allowance | `60` |
| `NOTES_STALE_DAYS` | Age for stale note records | `7` |
| `NOTES_UPGRADE_IN_BACKGROUND` | Allow background upgrades | `false` |

### OAuth, SMS, and email

| Variable | Purpose | Template or default value |
| --- | --- | --- |
| `GOOGLE_CLIENT_ID` | Google OAuth client ID | empty |
| `GOOGLE_CLIENT_SECRET` | Google OAuth client secret | empty |
| `FACEBOOK_CLIENT_ID` | Facebook OAuth app ID | empty |
| `FACEBOOK_CLIENT_SECRET` | Facebook OAuth app secret | empty |
| `TWILIO_ACCOUNT_SID` | Twilio account SID | empty |
| `TWILIO_AUTH_TOKEN` | Twilio auth token | empty |
| `TWILIO_PHONE_NUMBER` | Twilio sender number in E.164 format | empty |
| `TWILIO_MESSAGING_SERVICE_SID` | Alternative Twilio messaging service | empty |
| `SMTP_HOST` | SMTP server host | empty |
| `SMTP_PORT` | SMTP server port | `587` |
| `SMTP_USERNAME` | SMTP user; `SMTP_USER` is also accepted | empty |
| `SMTP_PASSWORD` | SMTP app password; whitespace is normalized | empty |
| `SMTP_FROM_EMAIL` | Sender address; `SMTP_FROM` is also accepted | empty |
| `SMTP_FROM_NAME` | Sender display name | `SkillSphere` |

### Classroom capture

| Variable | Purpose | Template or default value |
| --- | --- | --- |
| `TEACHER_DISCONNECT_GRACE_SECONDS` | Grace period before auto-ending a classroom | `60` |
| `SNAPSHOT_INTERVAL_SECONDS` | Backend snapshot interval | `10` |
| `SNAPSHOT_SKIP_UNCHANGED` | Skip identical snapshots | `true` |
| `MAX_SNAPSHOTS_PER_SESSION` | Snapshot count limit | `600` |
| `MAX_SNAPSHOT_FILE_BYTES` | Maximum snapshot size | `5242880` |
| `RECORDING_CHUNK_MAX_BYTES` | Maximum upload chunk | `20971520` |
| `RECORDING_MAX_BYTES` | Maximum recording size | `1073741824` |
| `RECORDING_RETENTION_DAYS` | Recording retention in days | `0` |
| `FFMPEG_TIMEOUT_SECONDS` | FFmpeg timeout | `120` |
| `FFPROBE_TIMEOUT_SECONDS` | ffprobe timeout | `20` |

### Frontend

| Variable | Purpose | Template or default value |
| --- | --- | --- |
| `VITE_STUN_URL` | STUN server URL | `stun:stun.l.google.com:19302` |
| `VITE_TURN_URL` | TURN URL or comma-separated URLs | empty |
| `VITE_TURN_USER` | TURN username | empty |
| `VITE_TURN_PASS` | TURN credential | empty |
| `VITE_SNAPSHOT_INTERVAL_SECONDS` | Client snapshot interval | `10` |
| `VITE_SNAPSHOT_SKIP_UNCHANGED` | Skip unchanged client snapshots | `true` |
| `VITE_RECORDING_WIDTH` | Recording width | `1280` |
| `VITE_RECORDING_HEIGHT` | Recording height | `720` |
| `VITE_RECORDING_FPS` | Recording frame rate | `15` |
| `VITE_RECORDING_VIDEO_BPS` | Recording video bitrate | `800000` |
| `VITE_RECORDING_PIP` | Enable picture-in-picture recording | `true` |

## 13. Running locally

Start MongoDB, then start the backend and frontend in separate terminals.

Backend:

```powershell
cd backend
.\venv\Scripts\Activate.ps1
python -m uvicorn app.main:app --reload --port 8000
```

Frontend:

```powershell
cd frontend
npm run dev
```

Useful local URLs:

| URL | Purpose |
| --- | --- |
| `http://localhost:5173` | Frontend |
| `http://localhost:8000/api/health` | Health check |
| `http://localhost:8000/docs` | Interactive API documentation |
| `http://localhost:8000/openapi.json` | OpenAPI schema |
| `http://localhost:8000/api/uploads/<file>` | Served uploaded files |

## 14. LAN access and HTTPS

The Vite dev server is bound to all interfaces. From another device on the same network, use:

```text
http://<your-local-ip>:5173
```

Camera and microphone features require a secure context. Generate local certificates before testing the classroom on LAN devices:

```powershell
cd frontend
npm run generate-certs
```

This script requires the `mkcert` CLI on `PATH`. It writes git-ignored certificates to `frontend/certs/`. When both `cert.pem` and `key.pem` exist, `vite.config.js` enables HTTPS automatically.

Restart the dev server and use:

```text
https://<your-local-ip>:5173
```

Devices other than the generating machine may show a certificate warning. Trust the generated CA on those devices or accept the warning for local development.

## 15. Authentication and authorization

- Most REST endpoints require `Authorization: Bearer <jwt>`.
- Passwords are hashed with bcrypt.
- JWTs are HS256 tokens signed with `JWT_SECRET`.
- Google and Facebook OAuth use Authlib; the OAuth `state` is kept in a signed session cookie.
- Signup phone verification uses SMS OTP. Without Twilio credentials, the OTP is printed in the backend console.
- Password reset uses email OTP. Without SMTP configuration, delivery fails and is logged; there is no console fallback.
- Public routes: health, OAuth entry/callback routes, and static uploads.
- Protected frontend routes use `ProtectedRoute` and `ProtectedLayout`.

## 16. API overview

All application routes are mounted under `/api`. WebSocket endpoints use the same origin through the Vite proxy in development.

### System

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/health` | Backend health check |

### Auth

| Method | Path | Purpose |
| --- | --- | --- |
| `POST` | `/api/auth/register` | Register with phone number; sends SMS OTP |
| `POST` | `/api/auth/login` | Login with email and password |
| `POST` | `/api/auth/verify-otp` | Verify signup SMS OTP |
| `POST` | `/api/auth/resend-otp` | Resend signup SMS OTP |
| `POST` | `/api/auth/forgot-password` | Send password-reset OTP by email |
| `POST` | `/api/auth/verify-reset-otp` | Verify reset OTP and receive reset token |
| `POST` | `/api/auth/resend-reset-otp` | Resend reset OTP |
| `POST` | `/api/auth/reset-password` | Reset password with verification token |
| `GET` | `/api/auth/me` | Get current profile |
| `PUT` | `/api/auth/me` | Update profile fields |
| `PUT` | `/api/auth/me/password` | Change password |
| `PUT` | `/api/auth/me/settings` | Update settings |
| `PUT` | `/api/auth/me/availability` | Update weekly availability |

### Skills

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/skills` | List teaching and learning skills with progress |
| `POST` | `/api/skills/teach` | Add a teaching skill with demo video and optional certificates |
| `PUT` | `/api/skills/teach/{skill_name}` | Update a teaching skill |
| `DELETE` | `/api/skills/teach/{skill_name}` | Remove a teaching skill and its files |
| `POST` | `/api/skills/learn` | Add a learning skill |
| `DELETE` | `/api/skills/learn` | Remove a learning skill |
| `POST` | `/api/skills/learn/cancel` | Cancel an in-progress learning skill |
| `POST` | `/api/skills/learn/{skill_name}/acquire` | Mark a learning skill as acquired |

### Matching

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/match` | Get ranked matches |
| `POST` | `/api/match/request` | Send a skill-specific match request |
| `GET` | `/api/match/requests` | List match requests |
| `PUT` | `/api/match/requests/{request_id}/accept` | Accept a request and create a session |
| `PUT` | `/api/match/requests/{request_id}/reject` | Reject a request |
| `DELETE` | `/api/match/requests/{request_id}` | Cancel an outgoing request |

### Users

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/users/browse` | Browse and filter users |
| `GET` | `/api/users/{user_id}` | Public profile with reviews and request state |

### Chat

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/chat` | List conversations |
| `GET` | `/api/chat/{chat_id}` | Get paginated messages |
| `POST` | `/api/chat` | Create or reuse a chat |
| `POST` | `/api/chat/{chat_id}/upload` | Upload a chat file or image |
| `GET` | `/api/chat/{chat_id}/notes` | Get shared notes |
| `PUT` | `/api/chat/{chat_id}/notes` | Update shared notes |
| `PUT` | `/api/chat/{chat_id}/read` | Mark chat as read |
| `WS` | `/api/chat/ws/{chat_id}` | Real-time messaging |

### Sessions

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/sessions` | List sessions |
| `GET` | `/api/sessions/stats` | Session statistics |
| `GET` | `/api/sessions/history` | Session history with reviews |
| `GET` | `/api/sessions/progress/recommendations` | Get learning recommendations |
| `POST` | `/api/sessions/progress/recommendations` | Refresh learning recommendations |
| `GET` | `/api/sessions/{session_id}` | Session detail |
| `PUT` | `/api/sessions/{session_id}/status` | Update session status |
| `PUT` | `/api/sessions/{session_id}/practice-task` | Assign practice task |
| `PUT` | `/api/sessions/{session_id}/practice-submit` | Submit practice work |
| `PUT` | `/api/sessions/{session_id}/practice-review` | Review practice work |
| `POST` | `/api/sessions/{session_id}/review` | Submit session review |
| `WS` | `/api/sessions/ws/{session_id}/signal` | 1:1 WebRTC signaling |

### Resume and quizzes

| Method | Path | Purpose |
| --- | --- | --- |
| `POST` | `/api/resume/upload` | Upload PDF or DOCX resume |
| `DELETE` | `/api/resume` | Delete uploaded resume |
| `POST` | `/api/resume/analyze` | Analyze resume with AI |
| `POST` | `/api/resume/quiz` | Generate skill quiz |
| `POST` | `/api/resume/quiz/submit` | Submit quiz answers |
| `GET` | `/api/resume/quiz/results` | List quiz results |

### Live sessions and classroom

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/live-sessions` | List live sessions |
| `GET` | `/api/live-sessions/upcoming` | List upcoming sessions |
| `GET` | `/api/live-sessions/{live_session_id}` | Session detail |
| `POST` | `/api/live-sessions` | Schedule a live session |
| `PUT` | `/api/live-sessions/{live_session_id}/status` | Start, end, or cancel a session |
| `POST` | `/api/live-sessions/{live_session_id}/review` | Submit a live-session review |
| `POST` | `/api/live-sessions/{live_session_id}/recording/upload` | Upload a full recording |
| `POST` | `/api/live-sessions/{live_session_id}/recording/chunk` | Upload a recording chunk |
| `POST` | `/api/live-sessions/{live_session_id}/recording/finalize` | Finalize chunked recording |
| `PUT` | `/api/live-sessions/{live_session_id}/recording/access` | Control student recording access |
| `GET` | `/api/live-sessions/{live_session_id}/recording` | Stream recording with range support |
| `GET` | `/api/live-sessions/{live_session_id}/recording/download` | Download recording |
| `POST` | `/api/live-sessions/{live_session_id}/presentation` | Upload presentation material |
| `GET` | `/api/live-sessions/{live_session_id}/presentation` | Get presentation material |
| `POST` | `/api/live-sessions/{live_session_id}/snapshots` | Upload classroom snapshots |
| `GET` | `/api/live-sessions/{live_session_id}/snapshots` | List snapshots |
| `GET` | `/api/live-sessions/{live_session_id}/snapshots/{snapshot_id}` | Get one snapshot |
| `DELETE` | `/api/live-sessions/{live_session_id}/snapshots/{snapshot_id}` | Delete one snapshot |
| `GET` | `/api/live-sessions/{live_session_id}/notes/status` | Get notes job status |
| `GET` | `/api/live-sessions/{live_session_id}/notes` | Get generated notes |
| `PUT` | `/api/live-sessions/{live_session_id}/notes` | Save notes content |
| `POST` | `/api/live-sessions/{live_session_id}/notes/generate` | Queue notes generation |
| `POST` | `/api/live-sessions/{live_session_id}/notes/cancel` | Cancel a notes job |
| `GET` | `/api/live-sessions/{live_session_id}/notes/pdf` | Download notes PDF |
| `GET` | `/api/live-sessions/{live_session_id}/video-notes/pdf` | Generate or get video notes PDF |
| `POST` | `/api/live-sessions/{live_session_id}/video-notes/pdf` | Generate video notes PDF |
| `WS` | `/api/live-sessions/ws/{live_session_id}/classroom` | Classroom signaling, chat, whiteboard, and events |

### Notifications, activity, search, and OAuth

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/notifications` | List notifications |
| `GET` | `/api/notifications/unread-count` | Get unread count |
| `PUT` | `/api/notifications/read` | Mark one notification as read |
| `PUT` | `/api/notifications/read-all` | Mark all notifications as read |
| `GET` | `/api/activity` | Recent merged activity feed |
| `GET` | `/api/search` | Global search across users and skills |
| `GET` | `/api/oauth/google/login` | Start Google OAuth |
| `GET` | `/api/oauth/google/callback` | Google OAuth callback |
| `GET` | `/api/oauth/facebook/login` | Start Facebook OAuth |
| `GET` | `/api/oauth/facebook/callback` | Facebook OAuth callback |
| `GET` | `/api/uploads/{path}` | Serve uploaded files |

## 17. Frontend routes

| Route | Page | Purpose |
| --- | --- | --- |
| `/` | `Home` | Public landing page |
| `/register` | `Register` | Registration |
| `/login` | `Login` | Login |
| `/verify-email` | `VerifyEmail` | Signup SMS OTP |
| `/complete-profile` | `CompleteProfile` | Profile onboarding |
| `/forgot-password` | `ForgotPassword` | Password-reset request and reset flow |
| `/oauth/callback` | `OAuthCallback` | OAuth JWT handoff |
| `/dashboard` | `Dashboard` | Stats, activity, progress, recommendations |
| `/skills` | `Skills` | Skill management |
| `/hub` | `Hub` | Session hub and demo videos |
| `/discover` | `Discover` | Matching and user browsing |
| `/profile/:id` | `Profile` | Public profile |
| `/requests` | `Requests` | Match requests |
| `/chat` | `ChatList` | Conversation list |
| `/chat/:chatId` | `Chat` | Messaging and shared notes |
| `/session/:sessionId` | `Session` | Session detail and 1:1 calling |
| `/resume-analyser` | `ResumeAnalyser` | Resume upload and analysis |
| `/quiz/:skill` | `Quiz` | Skill quiz |
| `/schedule-session` | `ScheduleSession` | Schedule live session |
| `/live-sessions` | `LiveSessions` | Live session list |
| `/classroom/:liveSessionId` | `LiveClassroom` | Live classroom |
| `/classroom/:liveSessionId/notes` | `SessionNotes` | Notes status, generation, and PDF download |
| `*` | redirect to `/` | Unknown route fallback |

## 18. Real-time communication

SkillSphere uses three WebSocket paths:

- `/api/chat/ws/{chat_id}` for messages, read receipts, and new-message notifications.
- `/api/sessions/ws/{session_id}/signal` for 1:1 WebRTC signaling.
- `/api/live-sessions/ws/{live_session_id}/classroom` for classroom signaling, chat, whiteboard events, presence, screen-share state, and recording-related events.

The live classroom stores recordings in GridFS and supports HTTP range streaming for playback. Teacher-controlled access determines whether the learner can view or download a recording.

For reliable WebRTC across mobile or cellular networks, configure a TURN server in `frontend/.env`. STUN alone is often insufficient.

Camera, microphone, and screen capture require HTTPS except on `localhost`.

## 19. AI and notes pipeline

Hosted AI features use Google Gemini when `GEMINI_API_KEY` is a real key. Placeholder values such as `your_gemini_api_key_here`, `CHANGE_ME`, and `REPLACE_ME` are treated as unset.

Available AI features:

- Match ranking with rating, experience, and demo-video quality signals.
- Demo-video quality scoring.
- Resume skill and gap analysis.
- Eight-question skill quizzes with cached generation.
- Learning recommendations.
- Video notes derived from recordings.

Notes generation is job-based:

1. `POST /api/live-sessions/{id}/notes/generate` queues a durable job.
2. `GET /api/live-sessions/{id}/notes/status` reports job state.
3. The worker collects chat, snapshots, presentation material, and session context.
4. Whisper may transcribe audio when enabled.
5. OCR may extract text from snapshots and whiteboard frames.
6. `NOTES_LLM_PROVIDER` selects Gemini, Ollama, or a deterministic summary path.
7. `GET /api/live-sessions/{id}/notes/pdf` downloads the generated PDF.

The app starts recovery, a notes worker, and a notes sweeper during backend startup. The worker claims queued jobs; the sweeper recovers stuck jobs and reconciles stale sessions.

## 20. Data storage

MongoDB is the primary database. Beanie models are defined in `backend/app/models/`:

| Model | Purpose |
| --- | --- |
| `User` | Accounts, profiles, skills, settings, availability, auth providers |
| `Session` | Scheduled/1:1 sessions, practice tasks, reviews |
| `Chat` | Conversations, messages, shared notes |
| `MatchRequest` | Match requests and status |
| `Review` | Per-skill and session reviews |
| `LiveSession` | Classroom lifecycle, recording references, snapshot metadata |
| `Notification` | Persistent in-app notifications |
| `QuizResult` | Quiz scores and history |
| `QuizCache` | Cached generated quizzes |
| `SkillProgress` | Learning progress tracking |
| `ResumeAnalysis` | Cached resume analysis results |

Binary data:

- Uploaded resumes, videos, certificates, and chat files are written under `backend/uploads/` and served from `/api/uploads`.
- Recordings are stored in GridFS and referenced by `LiveSession.recording_file_id`.

There are no SQL migrations in this project.

## 21. Background jobs

Backend startup in `backend/app/main.py` performs:

- MongoDB/Beanie initialization.
- Notes pipeline recovery for stuck jobs, stale live sessions, and old notes states.
- Optional model warmup when audio or local LLM notes are enabled.
- Notes queue worker startup.
- Notes sweeper startup.
- Gemini, SMTP, and Twilio configuration logging.

On shutdown, the worker and sweeper tasks are cancelled.

## 22. Testing

Frontend:

```powershell
cd frontend
npm test
```

Uses Node's built-in `node --test` runner.

Backend:

```powershell
cd backend
.\venv\Scripts\Activate.ps1
python -m pytest -q
```

`backend/pytest.ini` sets `testpaths = tests` and `asyncio_mode = auto`. Backend tests need MongoDB connectivity. To use a different local port, set the URI for the test process:

```powershell
$env:MONGO_URI = "mongodb://127.0.0.1:27018"
python -m pytest -q
```

No lint or typecheck scripts are configured in `package.json` or the repository root.

## 23. Scripts

### Frontend npm scripts

| Command | Purpose |
| --- | --- |
| `npm run dev` | Start Vite on port 5173 |
| `npm run build` | Build production bundle into `dist/` |
| `npm run preview` | Preview the production build |
| `npm test` | Run frontend unit tests |
| `npm run generate-certs` | Generate local HTTPS certificates with mkcert |

### Backend entry scripts

| Command from `backend/` | Purpose |
| --- | --- |
| `python -m uvicorn app.main:app --reload --port 8000` | Run API in development |
| `python seed_users.py` | Seed demo users |
| `python list_models.py` | List Gemini models available to the configured key |
| `python -m pytest -q` | Run backend tests |

### Maintenance scripts

`backend/scripts/` contains one-off diagnostic and data-repair scripts, including:

| Script | Purpose |
| --- | --- |
| `cleanup_corrupt_users.py` | Inspect or remove corrupt user documents |
| `cleanup_self_referencing_connections.py` | Remove self-referencing connections |
| `delete_legacy_users.py` | Delete legacy users |
| `delete_sessions_by_date.py` | Delete sessions in a date range |
| `diagnose_login.py` | Inspect a stored user for login diagnosis |
| `diagnose_schedule_connection.py` | Inspect raw match-request documents |
| `diagnose_env_load.py` | Inspect environment loading |
| `merge_duplicate_chats.py` | Merge duplicate chats |
| `attach_manual_recording.py` | Attach a recording file to a live session |
| `profile_notes_job.py` | Profile notes pipeline work |
| `test_smtp.py` | Send a test email through configured SMTP |

These scripts can modify or delete data. Review them fully before running against a real database.

## 24. Build and deployment

Build the frontend:

```powershell
cd frontend
npm run build
npm run preview
```

Run the backend for production-style use:

```powershell
cd backend
.\venv\Scripts\Activate.ps1
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Deployment requirements:

- Serve `frontend/dist/` from any static file host.
- Reverse-proxy `/api` to the backend, including WebSocket upgrade headers.
- Keep `backend/.env`, `frontend/.env`, certificates, and uploads outside version control.
- Use a MongoDB instance with enough free storage for recordings and GridFS data.
- Configure HTTPS at the edge for browser camera and microphone access.

This repository does not include Dockerfiles, Compose files, Makefile targets, CI workflows, or platform deployment manifests.

## 25. Security notes

- Set a unique, long `JWT_SECRET`; the template value is not safe.
- Use placeholder-free API keys only in local `.env` files; never commit them.
- OAuth redirect URIs are currently built from `http://localhost:{PORT}` in `backend/app/routes/oauth.py`. Update this for deployed domains.
- CORS currently allows all origins with credentials. Restrict `allow_origins` in `backend/app/main.py` before production.
- The global exception handler logs tracebacks server-side and returns a generic 500 response.
- Upload and GridFS access is enforced in application routes; review access rules before exposing recordings publicly.
- Maintenance scripts under `backend/scripts/` are powerful and should not be exposed as routine user operations.

## 26. Troubleshooting

| Symptom | Check |
| --- | --- |
| Frontend cannot reach API | Confirm backend is on port 8000 and Vite proxy in `vite.config.js` is unchanged |
| MongoDB connection failure | Check `MONGO_URI`, MongoDB service state, and free disk space |
| Signup OTP never arrives by SMS | Without Twilio config, read the OTP from backend console logs |
| Password-reset email never arrives | SMTP has no console fallback; verify `SMTP_*` and Gmail App Password setup |
| Camera/mic unavailable on LAN | Use HTTPS and trust the generated certificate on the client device |
| WebRTC fails on cellular networks | Configure `VITE_TURN_URL`, `VITE_TURN_USER`, and `VITE_TURN_PASS` |
| AI features disabled | Use a real `GEMINI_API_KEY`; placeholders are treated as unset |
| Whisper/OCR install is very large | `openai-whisper` and `easyocr` pull heavy dependencies; optional paths degrade gracefully |
| `pytesseract` mode fails | Install the Tesseract binary or use `OCR_ENGINE=easyocr`/`auto` |
| Notes stay queued | Confirm backend startup loaded the worker and MongoDB has connectivity |
| Build reports chunk-size warning | Vite still produces a valid build; split large pages if bundle size matters |
| PowerShell blocks venv activation | Run `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` |

## 27. Known limitations and roadmap

- Notifications are persisted and displayed as amber toast popups for current-page events, but there is no browser push or service-worker delivery when the app is closed.
- Unread notification counts are refreshed through polling; only currently connected WebSocket events trigger immediate toasts.
- Match-request and session events are covered by the activity feed and notification records where implemented; dedicated toasts for every event type are not guaranteed.
- OAuth redirect URIs are localhost-oriented and need deployment-specific configuration.
- CORS is intentionally open for local development and should be tightened.
- No container, CI/CD, or infrastructure-as-code setup is included.
- Some AI and transcription dependencies are large and may need model downloads on first use.
- Screenshots and a hosted demo are not included in this repository.

## 28. Contributing

1. Create a feature branch.
2. Make focused changes and follow the existing module layout.
3. Add or update tests where practical.
4. Run frontend tests and build.
5. Run backend tests with a reachable MongoDB.
6. Open a pull request describing the change, commands run, and results.

Do not commit `.env` files, credentials, certificates, uploads, or database data.

## 29. Additional notes

- `backend/.env.example` and `frontend/.env.example` are sanitized templates.
- Demo seed accounts all use the shared password `Test@1234`.
- `hints.txt` and one-off toast debug helpers were removed because they were temporary development artifacts.
- `vite-plugin-mkcert` was removed because local HTTPS is generated by the external `mkcert` CLI through `scripts/generate-certs.bat`.
- Maintenance scripts may target specific historical data states; read before running.
