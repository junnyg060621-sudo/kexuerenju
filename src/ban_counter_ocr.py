"""Read an unseen counter digit once; subsequent frames use the learned glyph."""
from pathlib import Path
import csv
import io
import subprocess
import sys

import cv2
import numpy as np


def read_digit(glyph):
    roots = [Path(sys.executable).parent / "tesseract",
             Path(__file__).resolve().parents[1] / "tesseract",
             Path("C:/Program Files/Tesseract-OCR"),
             Path("C:/Program Files (x86)/Tesseract-OCR")]
    root = next((root for root in roots if (root / "tesseract.exe").is_file()
                 and (root / "tessdata/eng.traineddata").is_file()), None)
    if root is None:
        return None
    binary = np.where(glyph > 127, 0, 255).astype(np.uint8)
    binary = cv2.copyMakeBorder(cv2.resize(binary, (72, 120)), 24, 24, 24, 24,
                                cv2.BORDER_CONSTANT, value=255)
    try:
        result = subprocess.run([str(root / "tesseract.exe"), "stdin", "stdout", "--tessdata-dir",
            str(root / "tessdata"), "--psm", "13", "-l", "eng", "-c", "tessedit_char_whitelist=0123456789",
            "-c", "tessedit_create_tsv=1"], input=cv2.imencode(".png", binary)[1].tobytes(),
            capture_output=True, timeout=.8, creationflags=subprocess.CREATE_NO_WINDOW, check=True)
        rows = csv.DictReader(io.StringIO(result.stdout.decode("utf-8")), delimiter="\t")
        values = [(row["text"].strip(), float(row["conf"])) for row in rows if row["text"].strip()]
        if len(values) == 1 and values[0][0] in tuple("0123456789") and values[0][1] >= 85:
            return int(values[0][0])
    except (subprocess.SubprocessError, OSError, ValueError, KeyError):
        pass
    return None
