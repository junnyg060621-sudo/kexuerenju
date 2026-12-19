"""Per-install shortcuts and data. Never remove unknown files or follow junctions."""
import re
import sys
from pathlib import Path
from win32com.client import Dispatch

ROOT = Path(__file__).resolve().parents[1]
EXE = "科学忍具.exe"
VERSION = "1.0.0-beta.5"
REPOSITORY = ""  # Only set to a verified owner/repository at build time.
OPTIONS = "更新设置.json"


def link_for(root=ROOT, folder=None, desktop=False):
    shell = Dispatch("WScript.Shell")
    folder = Path(folder or shell.SpecialFolders("Desktop" if desktop else "Programs"))
    exe = (root / EXE).resolve()
    free = None
    for name in ("科学忍具", "科学忍具 (Beta5)", "科学忍具 (便携版)", "科学忍具 (Beta3)"):
        path = folder / (name + ".lnk")
        if not path.exists():
            if free is None:
                free = path
        elif Path(shell.CreateShortcut(str(path)).TargetPath).resolve() == exe:
            return path, True
    return free, False


def shortcut(enable, root=ROOT, folder=None, desktop=False):
    path, owned = link_for(root, folder, desktop)
    if enable and not owned:
        if path is None:
            raise ValueError("快捷方式已被其他版本占用")
        path.parent.mkdir(exist_ok=True, parents=True)
        link = Dispatch("WScript.Shell").CreateShortcut(str(path))
        link.TargetPath = str(root / EXE)
        link.WorkingDirectory = str(root)
        link.Description = "科学忍具"
        link.Save()
    elif not enable and owned:
        path.unlink()
    return path


def inventory(root=ROOT):
    rules = {
        "log": [("", r"运行日志\.log(?:\.[12])?")],
        "settings": [("", r"config\.json|更新设置\.json"),
                     ("ban_data", r"(client|plan|calibration_path)\.json")],
        "history": [("ban_data/reports", r"ban_\d{8}_\d{6}_\d{6}\.json")],
        "media": [("ban_data/captures", r"(ban_\d{8}_\d{6}_\d{6}\.(avi|json)|frame_\d{8}_\d{6}_\d{6}\.png)")],
        "catalog": [("ban_data",r"(official|names)\.json"), ("ban_data/official", r"\d+\.png")]}
    result = {key: [] for key in rules}
    for key, parts in rules.items():
        for sub, pattern in parts:
            folder = root / sub
            if not folder.is_dir() or folder.resolve() != folder.absolute():
                continue
            for f in folder.iterdir():
                if re.fullmatch(pattern, f.name) and not f.is_symlink() and f.is_file():
                    result[key].append(f)
    return result


def clean(keys, root=ROOT):
    files = inventory(root)
    for key in keys:
        for f in files[key]:
            f.unlink(missing_ok=True)
    for sub in ("captures","reports","official",""):
        folder = root / "ban_data" / sub
        if folder.resolve() == folder.absolute():
            try:
                folder.rmdir()
            except OSError:
                pass
