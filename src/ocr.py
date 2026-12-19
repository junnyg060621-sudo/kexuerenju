import re
import os
from pathlib import Path

import cv2
import numpy as np

from src.capture import Frame

# Tesseract 配置
_tesseract_available = False
try:
    import pytesseract

    # 查找 tesseract 安装路径
    _candidates = [
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
    ]
    # 便携版：exe 同目录下的 tesseract/
    _local = Path(os.path.abspath(__file__)).parent.parent / "tesseract" / "tesseract.exe"
    _candidates.insert(0, str(_local))

    for _path in _candidates:
        if os.path.exists(_path):
            pytesseract.pytesseract.tesseract_cmd = _path
            _tesseract_available = True
            break

    # 如果项目内有 tessdata，设为数据目录
    _tessdata = Path(os.path.abspath(__file__)).parent.parent / "tessdata"
    if _tessdata.exists():
        os.environ.setdefault("TESSDATA_PREFIX", str(_tessdata))
except ImportError:
    pass


def ocr_available() -> bool:
    return _tesseract_available


def read_name(frame: Frame, region: dict) -> str:
    """从帧的指定区域读取角色名字，返回纯文本（去除符号）"""
    if not _tesseract_available:
        return ""

    h, w = frame.image.shape[:2]
    x = int(w * region["x_ratio"])
    y = int(h * region["y_ratio"])
    rw = int(w * region["width_ratio"])
    rh = int(h * region["height_ratio"])

    if rw <= 0 or rh <= 0:
        return ""

    x = max(0, min(x, w - 1))
    y = max(0, min(y, h - 1))
    rw = min(rw, w - x)
    rh = min(rh, h - y)

    if rw <= 0 or rh <= 0:
        return ""

    crop = frame.image[y : y + rh, x : x + rw]
    gray = cv2.cvtColor(crop, cv2.COLOR_BGRA2GRAY)
    _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)

    try:
        text = pytesseract.image_to_string(binary, lang="chi_sim+eng", config="--psm 7", timeout=1.0)
    except Exception:
        return ""

    return _clean_text(text)


def _clean_text(text: str) -> str:
    """去除符号和空白，只保留中日韩文字和英文字母"""
    cleaned = re.sub(r"[^一-鿿぀-ゟ゠-ヿa-zA-Z]", "", text)
    return cleaned.strip()


def match_energy_bar_char(name: str, energy_bar_names: list[str]) -> bool:
    """检查角色名是否匹配能量条角色库（连续子串匹配）"""
    if not name:
        return False
    name_lower = name.lower()
    for eb_name in energy_bar_names:
        eb_clean = _clean_text(eb_name).lower()
        if eb_clean and eb_clean in name_lower:
            return True
    return False
