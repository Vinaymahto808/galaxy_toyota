"""Make Neha's live avatar on HeyGen LiveAvatar from one photo, and save its id (2026-12-12).

  python face\\tools\\heygen_make_avatar.py --check     key + credits + avatars on the account (free)
  python face\\tools\\heygen_make_avatar.py --create    upload the red-polo photo, wait until it is ready, save the id

An account gets 2 creations per billing cycle (a failed one is given back), so --create refuses when an id is already
saved, unless --again. The key is LIVEAVATAR_API_KEY (GT's .env, else Desktop\\acr\\.env); it is never printed.
The id goes to D:\\galaxy_toyota_bot\\.env as LIVEAVATAR_AVATAR_ID. The bot reads it at the next chat, no restart.
"""
import json
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "human_bot"))
from llm.heygen_avatar import _env  # noqa: E402

PHOTO = ROOT / "face" / "portrait" / "neha_red_heygen_1080x1920.jpg"
BASE = "https://api.liveavatar.com"


def call(path, data=None, ctype="application/json"):
    req = urllib.request.Request(BASE + path, data=data, headers={"X-API-KEY": KEY, "Content-Type": ctype, "User-Agent": "human_bot/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read()).get("data")
    except urllib.error.HTTPError as e:
        sys.exit(f"HeyGen said {e.code}: {e.read().decode('utf-8', 'replace')[:400].replace(KEY, '***')}")


def save(avatar_id):
    f = ROOT / ".env"
    s = f.read_text(encoding="utf-8") if f.exists() else ""
    keep = [x for x in s.splitlines() if not x.startswith("LIVEAVATAR_AVATAR_ID=")]
    f.write_text("\n".join(keep + [f"LIVEAVATAR_AVATAR_ID={avatar_id}"]) + "\n", encoding="utf-8")


KEY = _env("LIVEAVATAR_API_KEY")
if not KEY:
    sys.exit("LIVEAVATAR_API_KEY is not in .env yet (get it at app.liveavatar.com/developers)")
print("credits:", json.dumps(call("/v1/users/credits")))
mine = call("/v1/avatars") or {}
mine = mine.get("results", []) if isinstance(mine, dict) else mine
print("your avatars:", [(a.get("name"), a.get("status"), a.get("id")) for a in mine] or "none")
if "--create" in sys.argv:
    if _env("LIVEAVATAR_AVATAR_ID") and "--again" not in sys.argv:
        sys.exit("An avatar id is already saved. Use --create --again to make another (2 per billing cycle).")
    b = uuid.uuid4().hex
    body = b"".join([f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in (("resolution", "720"), ("emotion", "friendly"))]
                    + [f'--{b}\r\nContent-Disposition: form-data; name="file"; filename="neha.jpg"\r\nContent-Type: image/jpeg\r\n\r\n'.encode(),
                       PHOTO.read_bytes(), f"\r\n--{b}--\r\n".encode()])
    a = call("/v1-alpha/avatars/image", body, f"multipart/form-data; boundary={b}")
    print("created", a["id"], a.get("status"), flush=True)
    while a.get("status") not in ("ACTIVE", "FAILED", "REJECTED", "ERROR"):
        time.sleep(20)
        a = call(f"/v1/avatars/{a['id']}")
        print(time.strftime("%H:%M:%S"), a.get("status"), flush=True)
    if a["status"] != "ACTIVE":
        sys.exit("HeyGen could not make the avatar: " + json.dumps(a)[:400])
    save(a["id"])
    print("ready; id saved to", ROOT / ".env")
