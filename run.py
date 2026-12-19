import os, sys
from pathlib import Path
if sys.platform == "win32":
    dlls = Path(sys.executable).parent / "Lib/site-packages/pywin32_system32"
    if dlls.exists():
        _win32 = os.add_dll_directory(str(dlls))

if __name__ == "__main__":
    if sys.argv[1:] == ["--probe"]:
        from src.main import main
        from src.beta_client import BetaWindow
        from src.ban_vision import Calibration
        Calibration.builtin()
        raise SystemExit(0)
    import argparse
    parser = argparse.ArgumentParser(description="科学忍具 Ban 客户端")
    parser.add_argument("--check-startup", metavar="JSON", help="启动工作线程自检后退出，不开启自动操作")
    parser.add_argument("--links",choices=["start","both","remove","purge"])
    args = parser.parse_args()
    if args.links:
        from src.maintenance import shortcut, inventory, clean
        install = args.links in ("start","both")
        shortcut(install)
        if args.links != "start":
            shortcut(install,desktop=True)
        if args.links == "purge":
            clean(inventory().keys())
        raise SystemExit(0)
    if args.check_startup:
        import tempfile, logging, json
        from pathlib import Path
        from src import config
        with tempfile.TemporaryDirectory() as tmp:
            config.CONFIG_PATH = Path(tmp) / "config.json"
            from src.main import main
            main(startup_check=args.check_startup)
            logging.shutdown()
            result = json.loads(Path(args.check_startup).read_bytes())
            raise SystemExit(int(not (result["web_ready"] and result["calibrated"] and result["catalog_count"] and not result["error"])))
    from src.main import main
    main()
