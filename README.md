# SimplyVora Jarvis AI

A Flask-based personal AI assistant with provider fallback, persistent memory,
web research, file intelligence, coding intelligence, and SimplyVora SEO routing.
It works in **Local Autonomous Mode** without API keys and upgrades to Hybrid
LLM mode when Groq or OpenRouter credentials are configured.

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python -m jarvis.server
```

Open `http://localhost:5000`. API keys are optional; add them to `.env` to
enable deeper LLM reasoning.

Chat history is stored separately in `jarvis/memory/chat_history.json` (up to
100 messages), mirrored in browser storage, and redacted for common credential
formats. `GET /api/history` loads the server copy; `POST /api/history/clear`
clears it.

## Deploy on Railway or Render

Create a web service from this repository and use the included `Procfile`.
Set `GROQ_API_KEY` and/or `OPENROUTER_API_KEY` in the platform's environment
settings; they are optional. Never commit a real `.env` file or API key. The
platform supplies `PORT` automatically.
