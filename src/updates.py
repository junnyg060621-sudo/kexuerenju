import hashlib
import json
import re
import shutil
import stat
import tempfile
import urllib.request
import zipfile
from pathlib import Path
from .maintenance import VERSION, REPOSITORY, EXE

PACKAGE = "Kexuerenju-Portable-Beta5-x64.zip"
LIMIT = 1024**3


def version(tag):
    match = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)(?:-beta\.(\d+))?", tag)
    if not match:
        raise ValueError("无法识别版本号")
    *numbers, beta = match.groups()
    return (*map(int, numbers), beta is None, int(beta or 0))


def release(info, repo):
    if info.get("draft") or info.get("prerelease"):
        return
    tag = info['tag_name']
    if version(tag) <= version(VERSION):
        return
    asset = next((a for a in info['assets'] if a["name"] == PACKAGE), None)
    if not asset or not re.fullmatch(r"sha256:[0-9a-f]{64}", asset.get("digest") or ""):
        raise ValueError("新版缺少 Windows 便携包或 GitHub 文件校验值")
    url = f"https://github.com/{repo}/releases/download/{tag}/{PACKAGE}"
    if asset["browser_download_url"] != url or not 0 < asset["size"] <= LIMIT:
        raise ValueError("更新地址或大小异常")
    return dict(tag=tag, url=url, size=asset['size'], digest=asset['digest'][7:],
                notes=(info.get("body") or "")[:700])


def check():
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", REPOSITORY):
        raise ValueError("本地测试版暂未绑定 GitHub 发布仓库")
    with urllib.request.urlopen("https://api.github.com/repos/"+REPOSITORY+"/releases/latest",timeout=12) as response:
        return release(json.loads(response.read(1500000)), REPOSITORY)


def download(item, folder):
    dest = folder / ("Ninju-"+item["tag"]+".zip")
    if dest.exists():
        verify(dest, item)
        return dest
    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as f:
        temp = Path(f.name)
    try:
        with urllib.request.urlopen(item['url'],timeout=30) as src, temp.open('wb') as out:
            while chunk := src.read(1024*512):
                if out.tell()+len(chunk)>item['size']:
                    raise ValueError("文件过大")
                out.write(chunk)
        verify(temp,item)
        temp.rename(dest)
        return dest
    finally:
        temp.unlink(missing_ok=True)


def verify(path, item):
    with path.open('rb') as f:
        if path.stat().st_size!=item['size'] or hashlib.file_digest(f,'sha256').hexdigest()!=item['digest']:
            raise ValueError("更新包校验失败，保留当前版本")


