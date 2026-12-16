# Galaxy Toyota bot: Toyota KB on 4160 + Neha (galaxy-toyota persona) on 4060. Never touches ACR's 4020/4040/4100.
#   powershell -ExecutionPolicy Bypass -File D:\galaxy_toyota_bot\run_toyota.ps1            # both, in the background
#   powershell -ExecutionPolicy Bypass -File D:\galaxy_toyota_bot\run_toyota.ps1 -Stop      # stop both
#   ... run_toyota.ps1 -BotPort 4001 -Tunnel   # served to the internet through a Cloudflare tunnel (see below)
param([switch]$Stop, [switch]$Tunnel, [int]$BotPort = 4060, [int]$KbPort = 4160, [string]$LogName = "bot", [switch]$TalkingHead, [string]$M3Overlay = "", [string]$Avatar = "", [switch]$S2S, [string]$S2SModel = "gpt-realtime-2.1", [string]$FaceDir = "assets_red", [string]$Ui = "split")   # -LogName: a test instance's own logs\<name>.*.log (2026-12-07)
$ErrorActionPreference = "Stop"
$Root = $PSScriptRoot
$Py = "c:\Users\Galaxy\Desktop\acr\.venv\Scripts\python.exe"   # ACR's venv, used read-only (no venv of our own)
$Logs = Join-Path $Root "logs"; New-Item -ItemType Directory -Force $Logs | Out-Null

function Stop-Port([int]$p) {
  Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue |
    ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }
}
if ($Stop) { Stop-Port $BotPort; Stop-Port $KbPort; "stopped"; return }

$env:OPENBLAS_NUM_THREADS = "1"
# ---- KB (node, own data dir kb\data) ----
$env:KB_PORT = "$KbPort"; $env:KB_HOST = "127.0.0.1"
# retrieval eval 2026-12-04 (docs/KB_EVAL.md): local e5-small + FTS5 hybrid matches the Gemini path's quality at ~40 ms
# with no network and no quota; costs ~600 MB RSS. Gemini stays as the fallback while the local model loads.
$env:KB_LOCAL_MODEL = "Xenova/multilingual-e5-small"; $env:KB_QUERY_PROVIDER = "local"; $env:KB_CHUNKER = "fixed"
if (-not (Get-NetTCPConnection -LocalPort $KbPort -State Listen -ErrorAction SilentlyContinue)) {
  Start-Process -FilePath node -ArgumentList "src/server.js" -WorkingDirectory (Join-Path $Root "kb") -WindowStyle Hidden `
    -RedirectStandardOutput (Join-Path $Logs "kb.out.log") -RedirectStandardError (Join-Path $Logs "kb.err.log")
}
# ---- bot ----
$env:KB_URL = "http://127.0.0.1:$KbPort"
# 2026-12-13: the KB key from .env must win over an inherited shell variable (human_bot\llm\client.py uses
# os.environ.setdefault when it loads .env, so a stale KB_ADMIN_KEY exported by the calling shell made every
# /api/knowledge/faq call a 401 and the bot fell back to the snapshot index). Same key the KB on $KbPort expects.
$envFile = Join-Path $Root ".env"
if (Test-Path $envFile) {
  $kbLine = Get-Content $envFile | Where-Object { $_ -match '^KB_ADMIN_KEY=' } | Select-Object -First 1
  if ($kbLine) { $env:KB_ADMIN_KEY = ($kbLine -split '=', 2)[1].Trim() }
}
# 2026-12-05 owner: Groq + Cerebras back as the FIRST backup after OpenAI (was: Groq disabled). A provider with no key in
# .env (GROQ_API_KEY / CEREBRAS_API_KEY) is simply skipped. Groq models on this key: gpt-oss-120b, then gpt-oss-20b.
# 2026-12-07 owner "thinking me time le rhi h, speed kro": Groq FIRST (qwen first token ~0.5 s vs gpt-4o-mini ~1.3 s
# live); when Groq's free per-minute quota can't fit a turn it is skipped at once and OpenAI answers (hedge: 0.6 s with no headers, 1.1 s once headers arrive, OpenAI 1.7 s).
# 2026-12-07 speed pass (bench: scratch speed/ttft_*.jsonl): this box is ~350 ms from Groq / OpenAI right now; with the
# lean Toyota prompt (~1.6 k tokens, was ~4.1 k) first token p50: Groq gpt-oss-20b 1.60 s, gpt-4.1-mini 1.93 s, gpt-4o-mini
# 2.08 s, gpt-5.4-nano 2.02 s (qwen in 429 rest all evening). gpt-4.1-mini: faster than 4o-mini and the most natural exact
# Hinglish. Gemini (2.5 models 404, 3.x 400 / time-outs on this key) is off as a reply model. Rollback: .bak_20261207_speed
$env:HUMAN_BOT_LLM_ORDER = "groq,openai-compatible,cerebras,gemini"
$env:HUMAN_BOT_LLM_DISABLE = "gemini"
$env:HUMAN_BOT_MODEL = "gpt-4.1-mini"            # OpenAI reply model (was the client default gpt-4o-mini)
$env:HUMAN_BOT_LLM_TURN_BUDGET_S = "3.8"        # was 4.5: past it the data-backed offline answer (ToyotaOfflineBrain) speaks
$env:HUMAN_BOT_THINK_BRIDGE_MS = "1200"         # "Ek second..." only when no answer is coming within 1.2 s (was 300 ms: every model turn)
$env:HUMAN_BOT_GROQ_MODEL = "qwen/qwen3.8-27b"   # bench 2026-12-05: fastest (p50 0.48 s), best spoken Hinglish; gpt-oss-120b gave 5/16 empty replies at max_tokens 160
$env:HUMAN_BOT_GROQ_FALLBACK_MODELS = "openai/gpt-oss-20b"   # never empty, most accurate figures
$env:HUMAN_BOT_CEREBRAS_MODELS = "gpt-oss-120b,llama-3.3-70b"
$env:HUMAN_BOT_STT_PROVIDER = "openai"
$env:HUMAN_BOT_TTS_PROVIDER = "openai,edge"        # edge only if OpenAI speech fails; one voice per conversation
$env:HUMAN_BOT_OPENAI_VOICE = "marin"
$env:HUMAN_BOT_UI = $Ui                          # card look: split = light card, video on top, chat below (owner 2026-12-12); -Ui classic = the old one
$env:HUMAN_BOT_BODY = "half"                    # half-body card by default (owner 2026-12-04; ?body=full opts out)
$env:HUMAN_BOT_STT_PROMPT = "Haan ji, mujhe Fortuner ki test drive leni hai, Innova Hycross ki price kya hai, Hyryder ki EMI, Glanza, Taisor, Rumion, Camry, Galaxy Toyota Moti Nagar showroom, service book karni hai."
$env:HUMAN_BOT_SITE_MIRROR = "1"
$env:HUMAN_BOT_SITE_SNAPSHOT = (Join-Path $Root "data\site_snapshot\galaxytoyota_pages.jsonl.gz")
$env:HUMAN_BOT_SITE_CRAWL = (Join-Path $Root "crawl\pages.jsonl")   # text for pages the snapshot lacks (fallback page)
# the site's own /assets (css, logo, car images) saved by a real browser, same paths as on the site; until it exists
# the mirror links the live CDN, which a cross-site visitor may get blocked from (unstyled pages)
$env:HUMAN_BOT_SITE_ASSETS = (Join-Path $Root "crawl\site_assets")
# -FaceDir (2026-12-12): folder under face\ with the portrait set: assets = black shirt, assets_red = red Toyota polo.
# the Toyota-uniform face: the face agent's assets once face\READY exists (layout per face\README), else a still of
# the Toyota-uniform portrait (face_placeholder\prepared\face.jpg). Never the ACR clips (ACR logo).
if ((Test-Path (Join-Path $Root "face\READY")) -and (Test-Path (Join-Path $Root "face\$FaceDir"))) {
  $env:HUMAN_BOT_FACE_DIR = (Join-Path $Root "face\$FaceDir")
} else {
  $env:HUMAN_BOT_FACE_DIR = (Join-Path $Root "face_placeholder")
}
# 2026-12-05 talk-clip cut points (face\halfbody\PROGRESS.md): the 38 talk / idle / listen takes re-rendered with neutral
# cut points (face\tools\m3_cuts_gt.py) laid over the lp set (human_bot\llm\reaction_clips.py). Rollback: delete this
# line (or the folder's ACTIVE file) and restart the bot; the lp set itself is unchanged.
$env:HUMAN_BOT_M3_OVERLAY = (Join-Path $Root "face\$FaceDir\prepared\clips_neha_lp_cuts")
# 2026-12-07 rx2d pass (face\tools\m3_rx2d_gt.py, bench\rx2d): the same cut takes (hard links) + 21 listening / ack /
# thinking / smile / concern / talk-variety takes. Rollback: delete this line (back to clips_neha_lp_cuts) and restart,
# or open the card with ?rx2d=0.
$env:HUMAN_BOT_M3_OVERLAY = (Join-Path $Root "face\$FaceDir\prepared\clips_neha_rx2d")
# -M3Overlay <folder> (2026-12-07 rx2d pass): a test instance can serve another overlay folder, e.g.
# face\assets\prepared\clips_neha_rx2d (the cut takes + the rx2d listening / reaction / talk-variety takes)
if ($M3Overlay) { $env:HUMAN_BOT_M3_OVERLAY = $M3Overlay }
$env:HUMAN_BOT_WIDGET_SIDE = "left"
$env:ACR_LEADS_MODE = "dry"; $env:ACR_LEADS_URL = "disabled: Toyota leads go to human_bot/data/toyota_leads.jsonl"
$env:PYTHONIOENCODING = "utf-8"
# -TalkingHead (2026-12-07): the site bubble opens the free in-browser 3D TEST avatar (?avatar=th) instead of the 2D card
# -Avatar <face> (2026-12-07): the bubble's default face by name, e.g. -Avatar lam (LAM Gaussian head TEST, non-commercial weights) or -Avatar th (same as -TalkingHead). -Avatar wins over -TalkingHead.
if ($Avatar) { $env:HUMAN_BOT_AVATAR_DEFAULT = $Avatar.Trim().ToLower() }
elseif ($TalkingHead) { $env:HUMAN_BOT_AVATAR_DEFAULT = "th" } else { Remove-Item Env:HUMAN_BOT_AVATAR_DEFAULT -ErrorAction SilentlyContinue }
# -Tunnel (2026-12-07, owner "tunnel pe bubble nhi aa rha"): behind cloudflared every request arrives from 127.0.0.1 over
# http. Proxy mode makes the page load widget.js over https (X-Forwarded-Proto; plain http was blocked as mixed content,
# so no bubble), reads the visitor's real IP from Cf-Connecting-IP (rate limits), and never treats a visitor as the
# local owner (admin / conversation logs). The site mirror stays on explicitly.
if ($Tunnel) { $env:HUMAN_BOT_BEHIND_PROXY = "1"; $env:HUMAN_BOT_IP_HEADER = "Cf-Connecting-IP"; $env:HUMAN_BOT_SITE_MIRROR = "1" }
else { Remove-Item Env:HUMAN_BOT_BEHIND_PROXY -ErrorAction SilentlyContinue; Remove-Item Env:HUMAN_BOT_IP_HEADER -ErrorAction SilentlyContinue }
# -S2S (2026-12-08 owner "speech to speech open ai model, apply on 4001"): the card talks over the OpenAI Realtime API
# (web/s2s.js, llm/rt_voice.py; facts still from llm/toyota.py through /rt/tool) unless a page says ?s2s=0; any failure
# falls back to the chained STT -> /chat -> TTS card. -S2SModel <id> overrides the realtime model (HUMAN_BOT_S2S_MODEL). 2026-12-16 owner: the full model is the default (3.2x audio price); -S2SModel gpt-realtime-2.1-mini = the cheap one.
# 2026-12-15: without -S2S the switch is an explicit 0 (app.py turns speech-to-speech ON when the variable is missing)
if ($S2S) { $env:HUMAN_BOT_S2S = "1" } else { $env:HUMAN_BOT_S2S = "0" }
if ($S2SModel) { $env:HUMAN_BOT_S2S_MODEL = $S2SModel.Trim() }
if (-not (Get-NetTCPConnection -LocalPort $BotPort -State Listen -ErrorAction SilentlyContinue)) {
  $bot = Start-Process -FilePath $Py -ArgumentList "human_bot\server\app.py --port $BotPort --persona galaxy-toyota" -WorkingDirectory $Root `
    -WindowStyle Hidden -RedirectStandardOutput (Join-Path $Logs "$LogName.out.log") -RedirectStandardError (Join-Path $Logs "$LogName.err.log") -PassThru
  # LATENCY 2026-12-04 (docs/SYSTEM_DESIGN.md): this laptop also renders avatar clips / runs voice batches at 100% CPU;
  # the live bot gets the CPU first (first sentence p50 320 -> 174 ms in bench/latency). Heavy jobs: BelowNormal.
  # (the venv python.exe is a launcher: the server is its child, so the priority goes on whoever listens on the port)
  try { $bot.PriorityClass = "AboveNormal" } catch {}
  for ($i = 0; $i -lt 40; $i++) {
    $l = Get-NetTCPConnection -LocalPort $BotPort -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($l) { try { (Get-Process -Id $l.OwningProcess).PriorityClass = "AboveNormal" } catch {}; break }
    Start-Sleep -Milliseconds 500
  }
}
"Galaxy Toyota: bot http://127.0.0.1:$BotPort/  (embed: /embed?persona=galaxy-toyota)  kb http://127.0.0.1:$KbPort/  logs: $Logs"
