"""
Standalone entry point for compiled voider-core.exe (PyInstaller).
Supports `--elevated-standby` for UAC Standby List flushing without running the HTTP server.
"""

import multiprocessing
import os
from pathlib import Path
import sys
import traceback


def _ensure_streams() -> Path:
    data_dir = Path(
        os.environ.get("VOIDER_DATA_DIR")
        or (Path(os.environ.get("APPDATA", str(Path.home()))) / "Voider")
    )
    data_dir.mkdir(parents=True, exist_ok=True)
    log_path = data_dir / "voider-core.log"
    if sys.stdout is None:
        sys.stdout = open(log_path, "a", encoding="utf-8", buffering=1)
    if sys.stderr is None:
        sys.stderr = open(log_path, "a", encoding="utf-8", buffering=1)
    return log_path


def main() -> None:
    log_path = _ensure_streams()
    try:
        if "--elevated-standby" in sys.argv or "--elevated-action" in sys.argv:
            from backend.elevated_runner import main_from_cli

            sys.exit(main_from_cli(sys.argv[1:]))

        import uvicorn
        from backend.config import API_HOST, API_PORT
        from backend.main import app

        uvicorn.run(app, host=API_HOST, port=API_PORT, log_config=None)
    except Exception:
        with open(log_path, "a", encoding="utf-8") as fh:
            fh.write(traceback.format_exc() + "\n")
        sys.exit(1)


if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
