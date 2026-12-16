"""Move the built puppet / portrait files into face/assets in the tran_moment layout the Toyota server reads
(HUMAN_BOT_FACE_DIR = face/assets):  prepared/{face.jpg,face_black.jpg,face.png,face.json}, path_b/{mouths,reactions,
expressions}/..., path_b/{mouths,reactions,expressions}.json. Idempotent."""
import json
import shutil
from pathlib import Path

GT = Path(r"D:\galaxy_toyota_bot\face")
PUP, POR, A = GT / "puppet", GT / "portrait", GT / "assets"
PREP, PB = A / "prepared", A / "path_b"
for d in (PREP, PB / "mouths", PB / "reactions", PB / "expressions", PREP / "clips_neha_lp"):
    d.mkdir(parents=True, exist_ok=True)


def mv(src: Path, dst: Path):
    if src.exists():
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.exists():
            dst.unlink() if dst.is_file() else shutil.rmtree(dst)
        shutil.move(str(src), str(dst))


if PUP.exists():
    rx = json.loads((PUP / "reactions_lp.json").read_text(encoding="utf-8"))
    react_files = {L["file"] for L in rx["layers"].values()}
    react_files |= {f.replace(".png", ".webp") for f in react_files} | {f.replace(".webp", ".png") for f in react_files}
    for f in react_files:
        mv(PUP / f, PB / "reactions" / f)
    if (PUP / "expressions").exists():
        for sub in (PUP / "expressions").iterdir():
            mv(sub, PB / "expressions" / sub.name)
        shutil.rmtree(PUP / "expressions", ignore_errors=True)
    for j in ("mouths.json", "reactions.json", "expressions.json"):
        mv(PUP / j, PB / j)
    mv(PUP / "face.json", PREP / "face.json")
    for f in list(PUP.iterdir()):
        mv(f, PB / "mouths" / f.name)
    PUP.rmdir()
for f in ("face.png", "face.jpg", "face_black.jpg"):
    mv(POR / f, PREP / f)
if (POR / "face.json").exists():
    (POR / "face.json").unlink()
print(sorted(str(p.relative_to(A)) for p in A.rglob("*") if p.is_file())[:80])
