"""OCR a scanned PDF page by page (English + Hindi) with Tesseract.

Resumable: each page is written to <out_dir>/page_0001.txt and skipped on re-run.

    python ocr_scanned.py <pdf> <out_dir> [--workers 6] [--pages 1-20] [--dpi 300] [--psm 4|3] [--skip 4-72]
"""
import argparse
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import pymupdf

HERE = Path(__file__).resolve().parent
TESSERACT = os.environ.get("TESSERACT_EXE", r"C:\Program Files\Tesseract-OCR\tesseract.exe")
TESSDATA = os.environ.get("TESSDATA_PREFIX", str(HERE / "tessdata"))


def ocr_page(pdf: str, pno: int, out_dir: str, dpi: int, psm: int) -> tuple[int, int]:
    out = Path(out_dir) / f"page_{pno + 1:04d}.txt"
    if out.exists():
        return pno, -1
    doc = pymupdf.open(pdf)
    pix = doc[pno].get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
    with tempfile.TemporaryDirectory() as td:
        img = Path(td) / "p.png"
        pix.save(img)
        # psm 4 (one column of variable-size text) keeps word | meaning | Hindi table rows
        # on one line; psm 3 (automatic layout) reads 2-3 column pages column by column.
        res = subprocess.run(
            [TESSERACT, str(img), "stdout", "-l", "eng+hin", "--psm", str(psm),
             "--tessdata-dir", TESSDATA],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
    if res.returncode != 0:
        raise RuntimeError(f"page {pno + 1}: {res.stderr[:300]}")
    tmp = out.with_suffix(".tmp")
    tmp.write_text(res.stdout, encoding="utf-8")
    tmp.replace(out)
    return pno, len(res.stdout)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf")
    ap.add_argument("out_dir")
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 4) - 2))
    ap.add_argument("--pages", help="1-based range like 1-20")
    ap.add_argument("--dpi", type=int, default=300)
    ap.add_argument("--psm", type=int, default=4, help="4 for table pages, 3 for multi-column pages")
    ap.add_argument("--skip", help="comma-separated 1-based ranges to leave out, e.g. 4-72,308-326")
    a = ap.parse_args()

    Path(a.out_dir).mkdir(parents=True, exist_ok=True)
    n = pymupdf.open(a.pdf).page_count
    if a.pages:
        s, e = (int(x) for x in a.pages.split("-"))
        pages = range(s - 1, min(e, n))
    else:
        pages = range(n)
    if a.skip:
        skip = set()
        for r in a.skip.split(","):
            s_, e_ = (int(x) for x in r.split("-"))
            skip.update(range(s_ - 1, e_))
        pages = [p for p in pages if p not in skip]

    done = 0
    with ProcessPoolExecutor(a.workers) as ex:
        futs = [ex.submit(ocr_page, a.pdf, p, a.out_dir, a.dpi, a.psm) for p in pages]
        for f in as_completed(futs):
            pno, nchars = f.result()
            done += 1
            if done % 10 == 0 or done == len(futs):
                print(f"{done}/{len(futs)} pages done", flush=True)


if __name__ == "__main__":
    sys.exit(main())
