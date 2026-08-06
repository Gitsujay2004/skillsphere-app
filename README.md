# SkillSphere — Step 0: Project Setup & Data Models

This is the foundation scaffold for SkillSphere: backend (FastAPI + MongoDB) and frontend (React + Tailwind) are both set up and verified to run/build.

## What's included
- `backend/` — FastAPI app, MongoDB connection (via Motor + Beanie ODM), and the 4 core models: `User`, `MatchRequest`, `Session`, `Review`
- `frontend/` — React + Tailwind app shell with routing, verified to build successfully

## Run the backend
```bash
cd backend
pip install -r requirements.txt
cp .env.example .env      # then fill in MONGO_URI, JWT_SECRET, GEMINI_API_KEY
uvicorn app.main:app --reload --port 8000
```
Health check: `GET http://localhost:8000/api/health`
Interactive API docs: `http://localhost:8000/docs`

## Run the frontend
```bash
cd frontend
npm install
npm run dev
```
Opens at `https://localhost:5173` (proxies `/api` calls to the backend on port 5000).

### Accessing from other devices on the LAN

The dev server uses `vite-plugin-mkcert` to serve over HTTPS, which is required for camera/mic access. Other devices on your network can reach the app at:

```
https://<your-local-ip>:5173
```

**Certificate warning:** Browsers on devices other than the one running the dev server will show a certificate warning because the self-signed certificate is only trusted on the machine that generated it. This is expected — click **"Advanced" > "Proceed"** (or the equivalent) to continue.

## Data models (backend/app/models/)
- **User** — profile fields + `skills_teaching[]` (each with mandatory demo video, optional certificate, per-skill rating) + `skills_learning[]`. No credit/wallet field — barter model only.
- **MatchRequest** — a learning request from one user to another, scoped to a specific skill.
- **Session** — a scheduled/completed teaching session, including practice task + submission.
- **Review** — a rating + feedback, always scoped to a specific skill (never a global rating).

## Next steps
This matches **Prompt 1 (Onboarding)** onward from the SkillSphere build prompts. Continue with auth/login/register next.
