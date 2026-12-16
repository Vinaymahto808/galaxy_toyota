# galaxy_toyota

Galaxy Toyota AI assistant "Neha": voice/video chat bot for galaxytoyota.in (sales, test drive, service, insurance).

- `human_bot/server/app.py`: HTTP server (chat, TTS, STT, OpenAI Realtime speech-to-speech, local and Simli avatars)
- `human_bot/llm/`: Toyota data answers, knowledge base, LLM clients
- `human_bot/persona/`: Neha's persona and prompts
- `human_bot/web/`: the website card (embed.html, widget.js, s2s.js)
- `run_toyota.ps1`: start script

Secrets go in a local `.env` (not in this repo). Customer data, recordings, media and model weights are not in this repo.
