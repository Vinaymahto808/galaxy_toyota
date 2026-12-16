"""Make tools/m3_clips_gt.py: ACR m3_clips.py with Galaxy Toyota paths (the ACR file is only read)."""
from pathlib import Path

src = Path(r"c:\Users\Galaxy\Desktop\acr\tran_moment\liveportrait\scripts\m3_clips.py").read_text(encoding="utf-8")
reps = [
    ('ACR = Path(__file__).resolve().parents[3]\nTM = ACR / "tran_moment"\nKEYS = TM / "liveportrait" / "cache" / "m3_keys"\n'
     'DEST = TM / "prepared" / "clips_neha_lp"\nMOUTHS = TM / "path_b" / "mouths"\n',
     '# ---- Galaxy Toyota copy (D:/galaxy_toyota_bot/face/tools): same renderer, Toyota portrait paths; ACR repo read-only\n'
     'TM = Path(r"c:\\Users\\Galaxy\\Desktop\\acr\\tran_moment")           # lp_core import only\n'
     'GT = Path(r"D:\\galaxy_toyota_bot\\face")\nKEYS = GT / "work" / "m3_keys"\nDEST = GT / "assets" / "prepared" / "clips_neha_lp"\nMOUTHS = GT / "assets" / "path_b" / "mouths"\n'
     'PREP = GT / "assets" / "prepared"\n'),
    ('FACE = json.loads((TM / "prepared" / "face.json")', 'FACE = json.loads((PREP / "face.json")'),
    ('BOX = face_crop_box(TM / "prepared" / "face.json")', 'BOX = face_crop_box(PREP / "face.json")'),
    ('cv2.imread(str(TM / "prepared" / "face.png"), cv2.IMREAD_UNCHANGED)', 'cv2.imread(str(PREP / "face.png"), cv2.IMREAD_UNCHANGED)'),
    ('    man_p = DEST / "motion3d.json"', '    DEST.mkdir(parents=True, exist_ok=True)\n    man_p = DEST / "motion3d.json"'),
    ('"note": "motion-3D clips (liveportrait/scripts/m3_clips.py)', '"note": "Galaxy Toyota Neha motion-3D clips (D:/galaxy_toyota_bot/face/tools/m3_clips_gt.py = ACR m3_clips.py)'),
]
src = src.replace("\r\n", "\n")
for a, b in reps:
    assert a in src, a[:60]
    src = src.replace(a, b)
Path(r"D:\galaxy_toyota_bot\face\tools\m3_clips_gt.py").write_text(src, encoding="utf-8")
print("ok")
