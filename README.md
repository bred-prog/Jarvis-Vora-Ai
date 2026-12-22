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

Conversations are stored separately in the gitignored
`jarvis/memory/conversations.json` file, bounded to 30 threads and 100 messages
per thread, with common credential formats redacted. The browser caches the
active thread in local storage. Use **New Chat** to start a thread and the
sidebar controls to revisit or delete saved conversations. The legacy
`GET /api/history` and `POST /api/history/clear` endpoints remain available.
Threads are available through `GET/POST /api/conversations` and
`GET/DELETE /api/conversations/<id>`.

The chat supports browser speech recognition and speech synthesis where the
device provides them. Attachments are limited to 5 MB and supported text/code
and image formats through `POST /api/upload`; temporary uploads live outside
the repository and expire after 24 hours.

## Optional account access

Set `JARVIS_AUTH_ENABLED=true` to require signed sessions. Bootstrap the owner
with `JARVIS_OWNER_PASSCODE` (at least 8 characters) and optionally set
`JARVIS_OWNER_VOICE_PHRASE`; if no phrase is set, a one-time phrase is generated
for voice re-verification. Keep `JARVIS_SESSION_SECRET` stable across deploys
to preserve sessions. Users, hashed passcodes, isolated conversations, and
upgrade proposals are stored in gitignored JSON. Owner invites create `trusted`
or daily-rate-limited `guest` accounts. Voice checks use speech-to-text phrase
matching plus the passcode, not biometric voice identification.

The owner-only Integrations Hub reads WordPress, Blogger, and GitHub settings
from environment variables only; Gmail remains planned. Upgrade proposals
record owner decisions but never modify live files or execute automatically.

## Deploy on Railway or Render

Create a web service from this repository and use the included `Procfile`.
Set `GROQ_API_KEY` and/or `OPENROUTER_API_KEY` in the platform's environment
settings; they are optional. Never commit a real `.env` file or API key. The
platform supplies `PORT` automatically.
