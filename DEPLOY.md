# Deployment Guide: Samvaad Backend on Render

This guide describes how to deploy the Samvaad backend on Render (Free Web Service + Free Render Postgres) and configure the voice agent.

---

## 1. Environment Variables Reference

> **Important**: Never commit secrets or actual credentials to version control. The lists below contain environment variable names only.

### A. Backend Web Service (`backend/`)

| Variable | Required | Description |
|---|---|---|
| `SECRET_KEY` | **Yes** | Django secret key (must be strong when `DEBUG=False`). |
| `DEBUG` | **Yes** | Set to `False` in production. |
| `ALLOWED_HOSTS` | **Yes** | Comma-separated allowed hostnames (e.g. `.onrender.com,localhost`). |
| `CSRF_TRUSTED_ORIGINS` | **Yes** | Comma-separated trusted origins (e.g. `https://*.onrender.com`). |
| `DATABASE_URL` | **Yes** | PostgreSQL connection string (auto-injected by Render Postgres). |
| `AGENT_API_KEY` | **Yes** | Shared authentication key for agent-facing API endpoints. |
| `LIVEKIT_URL` | **Yes** | LiveKit cloud WebSocket URL (`wss://...`). |
| `LIVEKIT_API_KEY` | **Yes** | LiveKit API Key for issuing room tokens. |
| `LIVEKIT_API_SECRET` | **Yes** | LiveKit API Secret for issuing room tokens. |
| `DJANGO_SUPERUSER_USERNAME` | Optional | Username for automated staff superuser creation. |
| `DJANGO_SUPERUSER_EMAIL` | Optional | Email for automated staff superuser creation. |
| `DJANGO_SUPERUSER_PASSWORD` | Optional | Password for automated staff superuser creation. |

### B. LiveKit Voice Agent (`agent/`)

| Variable | Required | Description |
|---|---|---|
| `LIVEKIT_URL` | **Yes** | LiveKit Cloud WebSocket URL (`wss://...`). |
| `LIVEKIT_API_KEY` | **Yes** | LiveKit project API key. |
| `LIVEKIT_API_SECRET` | **Yes** | LiveKit project API secret. |
| `BACKEND_BASE_URL` | **Yes** | URL of deployed backend (e.g. `https://<service-name>.onrender.com`). |
| `AGENT_API_KEY` | **Yes** | Must match `AGENT_API_KEY` set on the backend. |
| `SARVAM_API_KEY` | **Yes** | Sarvam AI API key (for STT and TTS). |
| `GEMINI_API_KEY` | **Yes** | Google Gemini API key (or alias `GOOGLE_API_KEY`). |
| `GEMINI_MODEL` | Optional | LLM model name (default: `gemini-3.5-flash-lite`). |
| `GEMINI_THINKING_LEVEL` | Optional | Thinking budget (`low` or `minimal`, default: `low`). |
| `GEMINI_MAX_OUTPUT_TOKENS`| Optional | Max output tokens (default: `800`). |
| `SARVAM_STT_LANGUAGE` | Optional | STT language code (default: `hi-IN`). |
| `SARVAM_STT_MODEL` | Optional | STT model name (default: `saaras:v4`). |
| `SARVAM_TTS_LANGUAGE` | Optional | TTS language code (default: `hi-IN`). |
| `SARVAM_TTS_MODEL` | Optional | TTS model name (default: `bulbul:v3`). |
| `SARVAM_TTS_SPEAKER` | Optional | TTS speaker voice (default: `shubh`). |
| `USER_AWAY_TIMEOUT_SECONDS` | Optional | Silence timeout before checking on caller (default: `10.0`). |
| `SILENCE_GOODBYE_DELAY_SECONDS` | Optional | Inactivity timeout before ending call (default: `15.0`). |
| `LLM_TIMEOUT_SECONDS` | Optional | LLM request timeout (default: `12.0`). |
| `TOOL_FILLER_ENABLED` | Optional | Spoken filler while running slow tools (default: `true`). |
| `LOG_LEVEL` | Optional | Agent log verbosity (`INFO`, `DEBUG`, etc.). |

---

## 2. Celery & Redis Runtime Note

Celery and Redis are **not used** by any runtime request path in the backend:
- Appointment booking, doctor slot calculations, Hinglish clinic info lookups, ticket creation, and call syncing all run synchronously in Django REST Framework views and service layers.
- Do **not** deploy Celery workers or Redis instances on Render. This keeps the backend strictly within Render's free tier.

---

## 3. Render Deployment Steps

### Method 1: Using Render Blueprint (`render.yaml`)

1. Push this repository to GitHub / GitLab.
2. In the [Render Dashboard](https://dashboard.render.com/), click **New +** > **Blueprint**.
3. Select the repository. Render will detect `render.yaml` and configure:
   - A Free PostgreSQL Database (`samvaad-postgres`).
   - A Free Web Service (`samvaad-backend`) with root directory `backend`.
4. Enter the required LiveKit secrets (`LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`) prompted by the blueprint.
5. Click **Apply**. Render will provision the database, build the web service, run migrations, and start the app.

---

### Method 2: Manual Dashboard Setup

#### Step 1: Create PostgreSQL Database
1. Go to **New +** > **PostgreSQL**.
2. Name: `samvaad-postgres`
3. Database: `samvaad`
4. User: `samvaad_user`
5. Plan: **Free**
6. Click **Create Database**.
7. Once created, copy the **Internal Database URL**.

#### Step 2: Create Web Service
1. Go to **New +** > **Web Service**.
2. Connect your Git repository.
3. Configure settings:
   - **Name**: `samvaad-backend`
   - **Root Directory**: `backend`
   - **Language**: `Python 3`
   - **Build Command**: `./build.sh` (or `pip install -r requirements.txt && python manage.py collectstatic --noinput`)
   - **Start Command**: `python manage.py migrate && gunicorn config.wsgi:application`
   - **Plan**: **Free**
4. Under **Advanced**:
   - **Health Check Path**: `/api/health/`
5. Add Environment Variables:
   - `DEBUG`: `False`
   - `SECRET_KEY`: `<generate a random 50+ character string>`
   - `ALLOWED_HOSTS`: `.onrender.com`
   - `CSRF_TRUSTED_ORIGINS`: `https://*.onrender.com`
   - `DATABASE_URL`: `<paste Internal Database URL from Step 1>`
   - `AGENT_API_KEY`: `<generate a secure random API key>`
   - `LIVEKIT_URL`: `<your-livekit-url>`
   - `LIVEKIT_API_KEY`: `<your-livekit-api-key>`
   - `LIVEKIT_API_SECRET`: `<your-livekit-api-secret>`
6. Click **Create Web Service**.

---

## 4. Seeding Demo Data & Creating Staff Superuser

### A. Non-Interactive Staff Superuser Creation (Without Shell)
You can create a staff superuser without an interactive shell prompt:

1. In the Render Dashboard, add these three environment variables to the backend service:
   - `DJANGO_SUPERUSER_USERNAME`
   - `DJANGO_SUPERUSER_EMAIL`
   - `DJANGO_SUPERUSER_PASSWORD`
2. Run the non-interactive Django management command:
   ```bash
   python manage.py createsuperuser --noinput
   ```
   On Render, you can execute this via the **Shell** tab in the dashboard or as a one-off job.

### B. Seeding Demo Clinic Data (Doctors, Hours, FAQs, Fake Patients)
To seed idempotent demo data (active doctors with working hours, 12 Hinglish clinic info FAQs, fake demo patients, and the superuser):

```bash
python manage.py seed_demo
```

This command is safe to run repeatedly. If `DJANGO_SUPERUSER_USERNAME` and `DJANGO_SUPERUSER_PASSWORD` are set, it automatically creates the superuser as well.
