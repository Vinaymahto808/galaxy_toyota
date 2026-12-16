"""Galaxy Toyota uniform candidates: OpenAI Images edit of Neha's card portrait (ACR base.png) with a mask over the
clothing only. Key from c:/Users/Galaxy/Desktop/acr/.env (never printed). Output: work/cand_<k>.png (1024x1360) +
work/cand_<k>.json (model, prompt).

    python -I gen_candidates.py [k ...]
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

ACR = Path(r"c:\Users\Galaxy\Desktop\acr")
W = Path(r"D:\galaxy_toyota_bot\face\work")
SIZE = (1024, 1360)
MODELS = ["gpt-image-2.6-sunburst", "gpt-image-2.5-sunburst", "gpt-image-2", "gpt-image-1.5", "gpt-image-1"]

COMMON = ("Edit ONLY the clothing of this woman. Keep her face, expression, eyes, skin, neck, hair (including the long "
          "hair that falls over her shoulder and chest), earrings, bindi, pose, shoulder outline, framing, lighting and "
          "the plain light cream background exactly as they are. Photorealistic studio portrait, same camera, same soft "
          "light. Remove every trace of the old 'ACR AUTO CAR REPAIR' logo and the red collar stripes. ")
PROMPTS = {
    "a": COMMON + ("Replace the black polo with a professional Toyota car dealership sales advisor uniform: a tailored "
                   "black blazer over a crisp white collared formal shirt with an open collar (no tie). On her left chest "
                   "(right side of the image) a small, neat white embroidered Toyota emblem (the three overlapping ovals) "
                   "above the word 'TOYOTA' in clean capital letters. No other text."),
    "b": COMMON + ("Replace the black polo with a professional Toyota dealership service advisor uniform shirt: a dark "
                   "charcoal-black formal button-up shirt with a pointed collar, open at the neck, neatly pressed. On her "
                   "left chest (right side of the image) a small embroidered white logo: the Toyota emblem (three "
                   "overlapping ovals) with the word 'TOYOTA' next to it. No other text, no stripes."),
    "c": COMMON + ("Replace the black polo with a smart corporate uniform: a dark navy-black blazer over a white formal "
                   "shirt, open collar. On her left chest (right side of the image) a small rectangular silver name badge "
                   "with the text 'Galaxy Toyota' in neat dark letters. No other text or logos."),
    "d": COMMON + ("Replace the black polo with a professional Toyota showroom staff uniform: a black formal shirt with a "
                   "neat collar and a thin red piping on the collar edge, open at the neck. On her left chest (right side "
                   "of the image) a small, crisp white embroidered word 'TOYOTA' in Toyota's own capital letter style, "
                   "with the red Toyota emblem (three overlapping ovals) just above it. No other text."),
}


def key() -> str:
    for line in (ACR / ".env").read_text(encoding="utf-8").splitlines():
        k, _, v = line.partition("=")
        if k.strip().upper() == "OPENAI_API_KEY":
            return v.strip().strip('"').strip("'")
    raise SystemExit("no OPENAI_API_KEY in .env")


def inputs():
    base = cv2.imread(str(ACR / "tran_moment" / "path_b" / "mouths" / "base.png"))
    img = cv2.resize(base, SIZE, interpolation=cv2.INTER_LANCZOS4)
    m = cv2.imread(str(W / "cloth_mask.png"), cv2.IMREAD_GRAYSCALE)
    m = cv2.dilate(m, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9)))
    m = cv2.resize(m, SIZE, interpolation=cv2.INTER_NEAREST)
    rgba = cv2.cvtColor(img, cv2.COLOR_BGR2BGRA)
    mask = rgba.copy()
    mask[..., 3] = np.where(m > 127, 0, 255).astype(np.uint8)   # transparent = edit here
    ok1, ib = cv2.imencode(".png", rgba)
    ok2, mb = cv2.imencode(".png", mask)
    cv2.imwrite(str(W / "edit_input.png"), rgba)
    cv2.imwrite(str(W / "edit_mask.png"), mask)
    return ib.tobytes(), mb.tobytes()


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
    with urllib.request.urlopen(req, timeout=600) as r:
        return json.loads(r.read())


def main():
    names = sys.argv[1:] or list(PROMPTS)
    k = key()
    ib, mb = inputs()
    model_ok = None
    for nm in names:
        if (W / f"cand_{nm}.png").exists():
            print(nm, "exists"); continue
        for model in ([model_ok] if model_ok else MODELS):
            t0 = time.time()
            try:
                res = edit(model, PROMPTS[nm], ib, mb, k)
            except urllib.error.HTTPError as e:
                msg = e.read().decode("utf-8", "replace")[:400]
                print(nm, model, "HTTP", e.code, msg.replace(k, "***"), flush=True)
                if e.code in (400, 403, 404) and ("model" in msg.lower() or "size" in msg.lower() or "invalid" in msg.lower()):
                    continue
                raise
            img = base64.b64decode(res["data"][0]["b64_json"])
            arr = cv2.imdecode(np.frombuffer(img, np.uint8), cv2.IMREAD_COLOR)
            if arr.shape[1] != SIZE[0] or arr.shape[0] != SIZE[1]:   # 1024x1536 fallback: back to the card aspect
                arr = cv2.resize(arr, SIZE, interpolation=cv2.INTER_AREA)
            cv2.imwrite(str(W / f"cand_{nm}.png"), arr)
            (W / f"cand_{nm}.json").write_text(json.dumps({"model": model, "prompt": PROMPTS[nm],
                                                           "secs": round(time.time() - t0, 1)}, indent=1))
            print(nm, model, f"{time.time() - t0:.0f}s", flush=True)
            model_ok = model
            break
    return 0


if __name__ == "__main__":
    sys.exit(main())
