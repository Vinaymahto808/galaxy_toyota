from pathlib import Path

import numpy as np

import labels
from lipnet import PAIR_NAMES
from stream import reader

FACE_DIR = Path(__file__).resolve().parents[1]
CLIP_DIR = FACE_DIR / "assets_red" / "prepared" / "clips_neha_lp"


def track_matrix(track):
    return np.column_stack(
        (
            track[:, 0, 0],
            track[:, 1, 0],
            track[:, 0, 1],
            track[:, 1, 1],
            track[:, 0, 2],
            track[:, 1, 2],
        )
    )


for name in PAIR_NAMES:
    labels_path = Path("t") / f"lab_{name}.npy"
    if labels_path.exists():
        print("skip existing labels", name, flush=True)
        continue

    track_path = Path("t") / f"tr_hd_{name}.npy"
    if not track_path.is_file():
        raise FileNotFoundError(track_path)

    video_path = CLIP_DIR / f"hg_hd_{name}.webm"
    labels.reader = lambda _path, *args, video=video_path: reader(str(video), *args)
    labels.run(name, track_matrix(np.load(track_path)))

    if not labels_path.is_file():
        raise RuntimeError(f"label generation did not create {labels_path}")
