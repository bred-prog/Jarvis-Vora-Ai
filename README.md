# SimplyVora Jarvis AI

A Flask-based personal AI assistant with provider fallback, persistent memory,
web research, file intelligence, coding intelligence, and SimplyVora SEO routing.

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python -m jarvis.server
```

Add API keys to `.env`, then open `http://localhost:5000`.

## Deploy on Render

Create a **Web Service** from this repository and use the included `Procfile`.
Set `GROQ_API_KEY` and/or `OPENROUTER_API_KEY` in the Render environment
settings; never commit a real `.env` file or API key. Render supplies `PORT`
automatically.
