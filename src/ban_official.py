"""从腾讯图鉴读取 S/A 忍者。只解析公开数据，不执行 JSONP。"""
from datetime import date
import json
from pathlib import Path
import re
import struct
import urllib.request

import cv2
import numpy as np

LIST_URL = "https://hyrz.qq.com/act/a20240723fashion/ninja-data/prod/ninja_list.json"
# 旧截图中已有但未绑定官方编号的两张卡。其他旧卡沿用截图目录。
EXISTING = {"90556": "S-051", "99058": "A-122"}
# 在本地 Ban 录像中核对过的相邻卡片。未知位置只按等级近似分组。
BEFORE = {"90557": "S-001", "90553": "A-064", "99104": "A-117"}


def fetch(url):
    with urllib.request.urlopen(url, timeout=10) as response:
        if response.url != url:
            raise ValueError("官网地址发生跳转")
        data = response.read(2_000_001)
    if len(data) > 2_000_000:
        raise ValueError("官网文件过大")
    return data


def candidates(raw, known, today):
    text = raw.decode("utf-8-sig").strip()
    match = re.fullmatch(r"getNinjaList\s*\((.*)\)\s*;?", text, re.S)
    records = json.loads(match[1] if match else text)["list"]
    if not isinstance(records, list) or not records:
        raise ValueError("官网图鉴为空")
    seen = set(known)
    for item in records:
        key = item["rzwyID"]
        if item["rzzxd"] not in ("S", "A") or key in seen:
            continue
        if not re.fullmatch("[0-9]{1,12}", key):
            raise ValueError("官网编号异常")
        released = date.fromisoformat(item["rzsxsj"][:10])
        if released > today or (released < date(2026, 10, 16) and key not in EXISTING):
            continue
        url = item["lbtx"]
        if url.startswith("//"):
            url = "https:" + url
        if not re.fullmatch(rf"https://ninja\.hyrz\.qq\.com/hyrz/prod/ninja/{key}/ap\.png(?:\?t=[0-9]+)?", url):
            raise ValueError(f"头像地址异常 {key}")
        name = item["rzzmc"].strip()
        if not name:
            raise ValueError("官网名称为空")
        seen.add(key)
        yield dict(key=key, character=name, rarity=item["rzzxd"], form=item["rzfmc"].strip() or "普通",
                   aliases=[a.strip() for a in re.split("[,，、]", item.get("rzbm", "")) if a.strip()],
                   url=url, released=str(released))


def check_icon(raw):
    try:
        _validate_icon(raw)
    except cv2.error as exc:
        raise ValueError("头像解码失败") from exc


def _validate_icon(raw):
    if (len(raw) < 24 or not raw.startswith(b"\x89PNG\r\n\x1a\n")
            or not all(32 <= v <= 512 for v in struct.unpack(">II", raw[16:24]))
            or cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR) is None):
        raise ValueError("官网头像无效")


def download(known, folder, missing, progress):
    """Only download absent references. Retain verified files after interruption."""
    from concurrent.futures import ThreadPoolExecutor, as_completed
    folder.mkdir(parents=True, exist_ok=True)

    def one(key):
        if not re.fullmatch(r"[0-9]{1,12}", key):
            raise ValueError("忍者编号无效")
        raw = fetch(f"https://ninja.hyrz.qq.com/hyrz/prod/ninja/{key}/ap.png")
        check_icon(raw)
        path = folder / (key+".png")
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(raw)
        tmp.replace(path)

    with ThreadPoolExecutor(4) as pool:
        jobs = [pool.submit(one, k) for k in sorted(missing)]
        failed = 0
        for i, job in enumerate(as_completed(jobs), 1):
            if job.exception():
                failed += 1
            progress(f"同步头像 {i}/{len(jobs)}")
        if failed:
            raise ValueError(f"{failed} 张未获取，请重试，会保留已下载的头像")
    progress("检查新增忍者")
    result = []
    for item in candidates(fetch(LIST_URL), known, date.today()):
        raw = fetch(item["url"])
        check_icon(raw)
        result.append((item, raw))
    return result
