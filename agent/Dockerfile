# ==============================================================================
# Samvaad LiveKit Voice Agent Worker
# ==============================================================================
# Python version matching the local virtual environment (Python 3.13)
FROM python:3.13-slim

# Prevent Python from writing .pyc files and buffer stdout/stderr
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Install ca-certificates so outbound HTTPS / WSS connections to LiveKit,
# Sarvam AI, and Google Gemini APIs validate SSL certificates reliably.
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Create a non-root user and group with an explicit home directory
RUN groupadd -r appuser && useradd -m -r -g appuser -u 10001 appuser

# Install pinned Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy only what the worker needs at runtime (no tests, scenarios, or secrets)
COPY --chown=appuser:appuser call_logger.py clinic_client.py config.py main.py prompts.py tools.py ./

# Switch to non-root user
USER appuser

# Run the LiveKit agent worker in production mode.
# In production mode ("start"), LiveKit CLI executes the prewarm hook
# (AgentServer(setup_fnc=prewarm)) to initialize STT, LLM, TTS, and SSL contexts
# before handling incoming room dispatches.
CMD ["python", "main.py", "start"]
