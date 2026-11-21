# Samvaad LiveKit Voice Agent Worker

This is the LiveKit Voice Agent worker for **Samvaad**, a Hindi/Hinglish voice receptionist for a healthcare clinic.

## Architecture & Providers

- **Agent Framework**: `livekit-agents==1.8.9`
- **Speech-to-Text (STT)**: Sarvam AI (`livekit-plugins-sarvam==1.8.9`, model `saaras:v4`, language `hi-IN`)
- **Text-to-Speech (TTS)**: Sarvam AI Bulbul (`bulbul:v3`, speaker `shubh`, language `hi-IN`)
- **Large Language Model (LLM)**: Google Gemini (`livekit-plugins-google==1.8.9`, model `gemini-3.8-flash`)
- **Turn Detection**: STT-driven turn detection (`turn_handling={"turn_detection": "stt", "endpointing": {"min_delay": 0.07}}`) as recommended in Sarvam and LiveKit integration documentation.

---

## Setup Instructions (PowerShell on Windows)

### 1. Create and Activate Virtual Environment

From the project root:

```powershell
cd d:\antigravity\projects\samvaad\agent
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

*(Note: Never share this virtual environment with the Django backend).*

### 2. Install Pinned Dependencies

```powershell
pip install -r requirements.txt
```

### 3. Configure Environment Variables

Create your local `.env` file from `.env.example`:

```powershell
Copy-Item .env.example .env
```

Open `agent/.env` and fill in your credentials:

| Variable | Description | Where to Obtain |
|---|---|---|
| `LIVEKIT_URL` | LiveKit Cloud WebSocket URL (`wss://...`) | [LiveKit Cloud Console](https://cloud.livekit.io) -> Project Settings -> Keys |
| `LIVEKIT_API_KEY` | LiveKit API Key | [LiveKit Cloud Console](https://cloud.livekit.io) -> Project Settings -> Keys |
| `LIVEKIT_API_SECRET` | LiveKit API Secret | [LiveKit Cloud Console](https://cloud.livekit.io) -> Project Settings -> Keys |
| `BACKEND_BASE_URL` | URL of Django backend (`http://127.0.0.1:8000`) | Local Django dev server |
| `AGENT_API_KEY` | Shared secret header (`X-Agent-Key`) | Must match `backend/.env` |
| `SARVAM_API_KEY` | API Key for Sarvam AI (STT & TTS) | [Sarvam AI Dashboard](https://dashboard.sarvam.ai) |
| `GEMINI_API_KEY` | API Key for Google Gemini LLM | [Google AI Studio](https://aistudio.google.com/app/apikey) |

> **Security Note**: `agent/.env` is ignored by Git (`.gitignore`). Never commit real credentials.

---

## Running Tests

Verify configuration validation and fail-fast behavior using `pytest`:

```powershell
.\.venv\Scripts\pytest.exe tests/
```

---

## Running the Agent

### 1. Console Mode (Local Testing)

Console mode lets you test the agent locally using your computer's microphone and speakers without needing a LiveKit Cloud room:

```powershell
python main.py console
```

To test via keyboard/terminal text input (no microphone or audio hardware needed):

```powershell
python main.py console --text
```

### 2. Dev Mode (LiveKit Cloud Connected)

To connect the worker to your LiveKit Cloud project and dispatch to rooms:

```powershell
python main.py dev
```

> **Important**: Ensure `LIVEKIT_URL`, `LIVEKIT_API_KEY`, and `LIVEKIT_API_SECRET` are configured with valid credentials in `agent/.env` before launching dev mode.
