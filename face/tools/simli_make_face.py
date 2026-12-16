"""Make Neha's face on Simli from one photo (owner 2026-12-13). Key: SIMLI_API_KEY in GT's .env; never printed.

  python face\\tools\\simli_make_face.py --check     faces + generations on the account (free)
  python face\\tools\\simli_make_face.py --frame     Simli's own framing of the photo -> face/simli/framed.png (look at it first)
  python face\\tools\\simli_make_face.py --create    make the face from framed.png, save SIMLI_FACE_ID to .env (Trinity-2: about 4 hours)
  add --v1 for the older Trinity-1 model (accounts made before 2026-10-26 only)
"""
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ENV, OUT = ROOT / ".env", ROOT / "face" / "simli"
PHOTO = ROOT / "face" / "portrait" / "neha_toyota_red_source_1087x1447.jpeg"
BASE = "https://api.simli.ai"
KEY = next((x.split("=", 1)[1].strip() for x in ENV.read_text(encoding="utf-8-sig").splitlines() if x.startswith("SIMLI_API_KEY=")), "")


def call(method, path, image=None, headers=None):
    h, data = {"x-simli-api-key": KEY, "User-Agent": "human_bot/1.0", **(headers or {})}, None
    if image:
        b = uuid.uuid4().hex
        kind = "png" if image.suffix == ".png" else "jpeg"
        h["Content-Type"] = f"multipart/form-data; boundary={b}"
        data = f'--{b}\r\nContent-Disposition: form-data; name="image"; filename="neha.{kind}"\r\nContent-Type: image/{kind}\r\n\r\n'.encode() + image.read_bytes() + f"\r\n--{b}--\r\n".encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(BASE + path, data=data, headers=h, method=method), timeout=300) as r:
            return r.read(), r.headers
    except urllib.error.HTTPError as e:
        sys.exit(f"Simli said {e.code} on {path.split('?')[0]}: {e.read().decode('utf-8', 'replace')[:500].replace(KEY, '***')}")


if not KEY:
    sys.exit("SIMLI_API_KEY is not in .env")
if "--check" in sys.argv:
    print("faces:", call("GET", "/faces")[0].decode()[:1500])
    print("generations:", call("GET", "/faces/trinity/generation_status")[0].decode()[:1500])
if "--frame" in sys.argv:
    img, h = call("POST", "/faces/trinity/preprocess" + ("?gsVersion=GSA_1.0" if "--v1" in sys.argv else ""), PHOTO)
    (OUT / "framed.png").write_bytes(img)
    (OUT / "framed.json").write_text(json.dumps({"ratio": h.get("TARGET-RATIO"), "warnings": h.get("warnings")}))
    print("framed", len(img), "ratio", h.get("TARGET-RATIO"), "padding", h.get("required-padding"), "warnings", h.get("warnings"))
if "--create" in sys.argv:
    ratio = json.loads((OUT / "framed.json").read_text()).get("ratio")
    d = json.loads(call("POST", "/faces/trinity?" + urllib.parse.urlencode({"face_name": "neha_red_polo", **({"gsVersion": "GSA_1.0"} if "--v1" in sys.argv else {})}), OUT / "framed.png", {"target-ratio": ratio} if ratio else None)[0])
    print(d)
    keep = [x for x in ENV.read_text(encoding="utf-8-sig").splitlines() if not x.startswith("SIMLI_FACE_ID=")]
    ENV.write_text("\n".join(keep + ["SIMLI_FACE_ID=" + d["face_id"]]) + "\n", encoding="utf-8")
