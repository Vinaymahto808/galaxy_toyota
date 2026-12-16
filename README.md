# galaxy_toyota

Galaxy Toyota AI assistant "Neha": voice/video chat bot for galaxytoyota.in (sales, test drive, service, insurance).

- `human_bot/server/app.py`: HTTP server (chat, TTS, STT, OpenAI Realtime speech-to-speech, local and Simli avatars)
- `human_bot/llm/`: Toyota data answers, knowledge base, LLM clients
- `human_bot/persona/`: Neha's persona and prompts
- `human_bot/web/`: the website card (embed.html, widget.js, s2s.js)
- `run_toyota.ps1`: start script

Secrets go in a local `.env` (not in this repo). Customer data, recordings, media and model weights are not in this repo.

## What is in this repository

| Folder | What it is |
|---|---|
| `human_bot/` | Neha: Python server, Toyota answers, speech-to-speech, website card, tests |
| `kb/` | Knowledge base server (Node.js, port 4160) |
| `crawl/tools/` | Scripts that read the dealership website into the knowledge base |
| `face/tools/`, `face/red_work/`, `face/halfbody/tools/`, `face/real_work/` | Scripts that build and test the avatar clips and lips |
| `face/real_work/lips/morph/` | New mouth, End button and opening greeting (not live yet) |
| `english_kb/` | Separate project: search over English grammar books |
| `run_toyota.ps1` | Starts the knowledge base and the bot |

Not in the repository, because it is public: `.env` (keys), databases (`kb/data`, `human_bot/data`), `data/`, crawled pages,
Neha's photos, videos and voice clips (`face/assets_red`), and `human_bot/web/vendor`. A new server needs these copied separately.
