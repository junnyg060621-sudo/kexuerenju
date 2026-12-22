"""Install pinned Windows wheels into the launcher's private CPython runtime."""
import hashlib
import json
import os
from pathlib import Path
import threading
import sys
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor

ROOT = Path(__file__).resolve().parent


def fetch(item, folder, report):
    url = item["url"]
    if not url.startswith("https://files.pythonhosted.org/") or not url.endswith(".whl"):
        raise ValueError("Invalid wheel URL")
    path = folder / url.rsplit("/", 1)[-1]
    def valid():
        if not path.is_file() or path.stat().st_size != item["size"]:
            return False
        with path.open("rb") as f:
            return hashlib.file_digest(f, "sha256").hexdigest() == item["sha256"]
    for retry in range(3):
        if valid():
            report(item,item["size"])
            return path
        report(item,0)
        print("正在下载", path.name, flush=True)
        try:
            step = 4194304
            with path.open("wb") as dest:
                for pos in range(0, item["size"], step):
                    last = min(pos+step, item["size"])-1
                    req = urllib.request.Request(url, headers={"Range": f"bytes={pos}-{last}"})
                    with urllib.request.urlopen(req,timeout=45) as src:
                        if src.status == 200 and pos == 0:
                            while chunk := src.read1(65536):
                                if dest.tell()+len(chunk)>item["size"]:
                                    raise OSError("文件过大")
                                dest.write(chunk)
                                report(item,dest.tell())
                            break
                        if src.headers.get("Content-Range") != f"bytes {pos}-{last}/{item['size']}":
                            raise OSError("服务器未正确响应分段请求")
                        while chunk := src.read1(65536):
                            if dest.tell()+len(chunk)>last+1:
                                raise OSError("分段过长")
                            dest.write(chunk)
                            report(item,dest.tell())
                        if dest.tell() != last+1:
                            raise OSError("下载不完整")

        except OSError:
            if retry == 2:
                raise
    if not valid():
        raise ValueError("SHA256 mismatch: " + path.name)
    return path


def install(folder, runtime):
    folder.mkdir(exist_ok=True)
    wheels = json.loads((ROOT / "wheels.json").read_bytes())
    installed = {}
    lock = threading.Lock()
    counts = {}
    total = sum(w["size"] for w in wheels)
    def report(item,n):
        with lock:
            counts[item["url"]] = n
            print("PROGRESS",sum(counts.values()),total,flush=True)
    report(wheels[0],0)
    with ThreadPoolExecutor(4) as pool:
        paths = list(pool.map(lambda w: fetch(w, folder, report), wheels))
    print("INSTALL",flush=True)
    if os.environ.get("NINJU_PROGRESS") and input() != "OK":
        raise SystemExit(1)
    for path in paths:
        print("正在安装", path.name, flush=True)
        with zipfile.ZipFile(path) as archive:
            site = runtime / "Lib/site-packages"
            archive.extractall(site)
            for member in archive.infolist():
                if not member.is_dir():
                    with (site/member.filename).open("rb") as inp:
                        installed[member.filename] = hashlib.file_digest(inp, "sha256").hexdigest()
        (runtime/"wheel-files.json").write_text(json.dumps(installed), encoding="utf8")
    (runtime/"python313._pth").write_text(
        "python313.zip\n.\nLib/site-packages\nLib/site-packages/win32\n"
        "Lib/site-packages/win32/lib\nLib/site-packages/Pythonwin\n"
        "Lib/site-packages/pywin32_system32\n..\n", encoding="ascii")


def cleanup(runtime):
    record = runtime / "wheel-files.json"
    if record.is_file():
        base = runtime / "Lib/site-packages"
        for name, digest in json.loads(record.read_bytes()).items():
            path = base / name
            if not path.resolve().is_relative_to(base.absolute()) or not path.is_file():
                continue
            with path.open("rb") as stream:
                same = hashlib.file_digest(stream, "sha256").hexdigest() == digest
            if same:
                path.unlink()
        for path in sorted(base.rglob("*"), reverse=True):
            if path.is_dir() and path.resolve() == path.absolute():
                try:
                    path.rmdir()
                except OSError:
                    pass
        for path in (base,base.parent):
            try:
                path.rmdir()
            except OSError:
                pass
        record.unlink()
    (runtime/"ready-5").unlink(missing_ok=True)
    (runtime/"ready-6").unlink(missing_ok=True)


if __name__ == "__main__":
    runtime = ROOT/"runtime"
    if Path(sys.executable).parent.resolve() != runtime.resolve():
        raise SystemExit("请用随包的 Python 启动")
    if "--clean" in sys.argv:
        cleanup(runtime)
    else:
        import subprocess
        folder = ROOT/".downloads"
        install(folder, runtime)
        subprocess.run([sys.executable,"-B","run.py","--probe"],cwd=ROOT,check=True)
        (runtime/"ready-6").write_text("6", encoding="ascii")
        for item in json.loads((ROOT/"wheels.json").read_bytes()):
            (folder/item["url"].rsplit("/",1)[-1]).unlink(missing_ok=True)
        try:
            folder.rmdir()
        except OSError:
            pass

