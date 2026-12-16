"""Half-body plate candidates for the Galaxy Toyota Neha card.

Input: the TOYOTA card portrait (face/portrait/neha_toyota_card_640x852.png == assets/path_b/mouths/base.png: charcoal
uniform shirt, white Toyota emblem + TOYOTA wordmark). It is placed at (OX, 0) on a taller, wider canvas (CW x CH);
OpenAI Images edit (same key source / endpoint / model list as face/tools/gen_candidates.py) outpaints only the new area
(mask = transparent outside the original rectangle). Every pixel of the original 640x852 region is pasted back bit for
bit afterwards (compose_halfbody.py). Budget: at most 4 candidates (a-d), one API image each.

    python -I gen_halfbody.py [k ...]        -> halfbody/raw_<k>.png (edit size), halfbody/prompts.json
"""
import base64
import io
import json
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

import cv2
import numpy as np

ACR = Path(r"c:\Users\Galaxy\Desktop\acr")          # read only: the .env with the OpenAI key (never printed)
F = Path(r"D:\galaxy_toyota_bot\face")
HB = F / "halfbody"
SRC = F / "portrait" / "neha_toyota_card_640x852.png"
CW, CH, OX, OY = 800, 1425, 80, 0                    # plate canvas; original portrait at (OX, OY)
SIZE = (1024, 1824)                                  # edit size = canvas x 1.28 (multiples of 16)
MODELS = ["gpt-image-2.6-sunburst", "gpt-image-2.5-sunburst", "gpt-image-2", "gpt-image-1.5", "gpt-image-1"]

COMMON = (
    "Outpaint this photo into a taller half-body portrait. The visible part of the photo must stay exactly as it is: "
    "the same woman, face, expression, long dark-brown wavy hair, pearl earrings, bindi, and her Galaxy Toyota staff "
    "uniform - a charcoal-black formal button-up shirt with a pointed collar open at the neck, a vertical button placket "
    "with small dark buttons, and the small white embroidered Toyota emblem with the word 'TOYOTA' on her left chest "
    "(right side of the image). Fill ONLY the empty transparent area at the bottom and at both sides so she is shown "
    "from the top of her head down to just below her waist: the SAME charcoal-black Toyota uniform shirt continues down "
    "her torso with the same fabric, the same button placket and buttons in one straight line, long sleeves, the shirt "
    "neatly tucked into dark charcoal formal trousers at the waist. Her long hair continues naturally over her shoulders "
    "and chest and ends at mid-chest. Natural proportions, slim build, shoulders level, facing the camera. Same plain "
    "light cream studio background with the same soft gradient and lighting, photorealistic, same camera and lens, "
    "sharp focus, no frame, no border. No other logo, no ACR logo, no red stripes or piping, no name badge, no extra "
    "text anywhere. ")
PROMPTS = {
    "a": COMMON + "Pose: arms relaxed, both hands loosely clasped together in front of her at waist level, natural "
                  "relaxed fingers, a welcoming professional showroom-advisor stance.",
    "b": COMMON + "Pose: arms relaxed and slightly bent, one hand resting lightly over the other in front of her lower "
                  "belly just below the waist, calm and friendly receptionist stance, a slim black belt visible at the "
                  "waist.",
    "c": COMMON + "Pose: arms hanging relaxed straight down along her sides, hands at hip level, natural and calm, "
                  "a slim black belt visible at the waist.",
    "d": COMMON + "Pose: arms relaxed, both hands loosely together at waist level holding a slim black tablet flat "
                  "against her, like a dealership sales advisor ready to help; the tablet screen faces her, no text on it.",
}


def key() -> str:
    for line in (ACR / ".env").read_text(encoding="utf-8").splitlines():
        k, _, v = line.partition("=")
        if k.strip().upper() == "OPENAI_API_KEY":
            return v.strip().strip('"').strip("'")
    raise SystemExit("no OPENAI_API_KEY in .env")


def canvas():
    """the plate canvas: the portrait at (OX, OY); the new area pre-filled with a blurred edge extension (a hint of
    colour only - the edit repaints it) + the inside mask"""
    src = cv2.imread(str(SRC))
    assert src.shape[:2] == (852, 640), src.shape
    pad = cv2.copyMakeBorder(src, OY, CH - 852 - OY, OX, CW - 640 - OX, cv2.BORDER_REPLICATE)
    # below the portrait: plain shirt colour (no hair streaks running to the bottom), blurred in from the edge
    shirt = np.median(src[790:852, 300:600].reshape(-1, 3), axis=0)
    yy = np.arange(CH)[:, None, None]
    t = np.clip((yy - (OY + 852)) / 60.0, 0, 1)
    pad = (pad * (1 - t) + shirt[None, None] * t).astype(np.uint8)
    blur = cv2.GaussianBlur(pad, (0, 0), 25)
    inside = np.zeros((CH, CW), bool)
    inside[OY:OY + 852, OX:OX + 640] = True
    can = np.where(inside[..., None], pad, blur)
    return can, inside


def inputs():
    can, inside = canvas()
    img = cv2.resize(can, SIZE, interpolation=cv2.INTER_LANCZOS4)
    ins = cv2.resize(inside.astype(np.uint8), SIZE, interpolation=cv2.INTER_NEAREST)
    rgba = cv2.cvtColor(img, cv2.COLOR_BGR2BGRA)
    mask = rgba.copy()
    mask[..., 3] = np.where(ins > 0, 255, 0).astype(np.uint8)          # transparent = new area = edit here
    cv2.imwrite(str(HB / "work" / "edit_input.png"), rgba)
    cv2.imwrite(str(HB / "work" / "edit_mask.png"), mask)
    return cv2.imencode(".png", rgba)[1].tobytes(), cv2.imencode(".png", mask)[1].tobytes()


def multipart(fields, files):
    bnd = uuid.uuid4().hex
    out = io.BytesIO()
    for k, v in fields.items():
        out.write(f"--{bnd}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode())
    for k, (fn, data) in files.items():
        out.write(f"--{bnd}\r\nContent-Disposition: form-data; name=\"{k}\"; filename=\"{fn}\"\r\nContent-Type: image/png\r\n\r\n".encode())
        out.write(data); out.write(b"\r\n")
    out.write(f"--{bnd}--\r\n".encode())
    return out.getvalue(), f"multipart/form-data; boundary={bnd}"


def edit(model, prompt, ib, mb, k):
    fields = {"model": model, "prompt": prompt, "size": f"{SIZE[0]}x{SIZE[1]}", "n": "1", "quality": "high"}
    if model in ("gpt-image-1", "gpt-image-1.5"):
        fields["input_fidelity"] = "high"
        fields["size"] = "1024x1536"
    body, ct = multipart(fields, {"image": ("image.png", ib), "mask": ("mask.png", mb)})
    req = urllib.request.Request("https://api.openai.com/v1/images/edits", data=body, method="POST",
                                 headers={"Authorization": f"Bearer {k}", "Content-Type": ct})
    with urllib.request.urlopen(req, timeout=900) as r:
        return json.loads(r.read())


def main():
    (HB / "work").mkdir(parents=True, exist_ok=True)
    names = sys.argv[1:] or list(PROMPTS)
    pj = HB / "prompts.json"
    log = json.loads(pj.read_text(encoding="utf-8")) if pj.exists() else {}
    log["_canvas"] = {"w": CW, "h": CH, "orig_xy": [OX, OY], "orig_wh": [640, 852], "edit_size": list(SIZE),
                      "source": str(SRC)}
    k = key()
    ib, mb = inputs()
    model_ok = None
    for nm in names:
        if (HB / f"raw_{nm}.png").exists():
            print(nm, "exists"); continue
        for model in ([model_ok] if model_ok else MODELS):
            t0 = time.time()
            try:
                res = edit(model, PROMPTS[nm], ib, mb, k)
            except urllib.error.HTTPError as e:
                msg = e.read().decode("utf-8", "replace")[:400].replace(k, "***")
                print(nm, model, "HTTP", e.code, msg, flush=True)
                if e.code in (400, 403, 404) and ("model" in msg.lower() or "size" in msg.lower() or "invalid" in msg.lower()):
                    continue
                raise
            arr = cv2.imdecode(np.frombuffer(base64.b64decode(res["data"][0]["b64_json"]), np.uint8), cv2.IMREAD_COLOR)
            cv2.imwrite(str(HB / f"raw_{nm}.png"), arr)
            log[nm] = {"model": model, "prompt": PROMPTS[nm], "secs": round(time.time() - t0, 1),
                       "returned_wh": [int(arr.shape[1]), int(arr.shape[0])]}
            pj.write_text(json.dumps(log, indent=1), encoding="utf-8")
            print(nm, model, arr.shape, f"{time.time() - t0:.0f}s", flush=True)
            model_ok = model
            break
    return 0


if __name__ == "__main__":
    sys.exit(main())
