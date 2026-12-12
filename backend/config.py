from pathlib import Path
import os
import sys
from dotenv import load_dotenv

IS_FROZEN = getattr(sys, "frozen", False)
ROOT_DIR = Path(sys.executable).resolve().parent if IS_FROZEN else Path(__file__).resolve().parent.parent

APPDATA_DIR = Path(os.environ.get("VOIDER_DATA_DIR") or (Path(os.environ.get("APPDATA", str(Path.home()))) / "Voider"))
APPDATA_DIR.mkdir(parents=True, exist_ok=True)

# Load .env cleanly across packaged resources, AppData, executable folder, and workspace root.
_env_candidates = [
    os.environ.get("VOIDER_ENV_PATH", ""),
    str(APPDATA_DIR / ".env"),
    str(ROOT_DIR / ".env"),
    str(ROOT_DIR.parent / ".env"),
]
for _cand in _env_candidates:
    if _cand and Path(_cand).is_file():
        load_dotenv(_cand, override=False)

DB_PATH = (APPDATA_DIR / "voider.db") if IS_FROZEN else (ROOT_DIR / "voider.db")
API_HOST = "127.0.0.1"
API_PORT = int(os.getenv("VOIDER_API_PORT", "18420"))

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip().strip('"').strip("'")
_raw_model = os.getenv("GEMINI_MODEL", "gemini-3-flash-preview").strip() or "gemini-3-flash-preview"
GEMINI_MODEL = (
    "gemini-3-flash-preview"
    if _raw_model in {"gemini-3.8-flash", "gemini-2.5-flash", "gemini-flash-latest"}
    else _raw_model
)

# Critical Windows OS processes that Voider must NEVER trim, suspend, throttle, or terminate.
PROTECTED_SYSTEM_PROCESSES = frozenset(
    {
        "system",
        "system idle process",
        "registry",
        "smss.exe",
        "csrss.exe",
        "wininit.exe",
        "services.exe",
        "lsass.exe",
        "lsaiso.exe",
        "winlogon.exe",
        "fontdrvhost.exe",
        "dwm.exe",
        "svchost.exe",
        "memory compression",
        "audiodg.exe",
        "sihost.exe",
        "ctfmon.exe",
        "taskhostw.exe",
        "spoolsv.exe",
        "searchindexer.exe",
        "msmpeng.exe",
        "nissrv.exe",
        "securityhealthservice.exe",
        "conhost.exe",
        "wudfhost.exe",
        "dashost.exe",
        "explorer.exe",
        "voider.exe",
        "voider-core.exe",
        "electron.exe",
        "uvicorn.exe",
    }
)

# Default user productivity/developer apps protected from aggressive auto-trim unless explicitly chosen.
DEFAULT_USER_WHITELIST = [
    "code.exe",
    "cursor.exe",
    "antigravity.exe",
    "windowsterminal.exe",
    "wt.exe",
    "powershell.exe",
    "pwsh.exe",
    "cmd.exe",
]

MODE_PROFILES = {
    "work": {
        "id": "work",
        "name": "Work / Focus Mode",
        "description": "Balanced power plan, quiet thermals, EcoQoS on noisy updaters, and safe working set trim.",
        "power_plan": "balanced",
        "trim_ram": True,
        "flush_standby": False,
        "eco_qos_targets": ["onedrive.exe", "teams.exe", "ms-teams.exe", "slack.exe", "discord.exe", "adobeipcbroker.exe"],
        "vram_alert_only": True,
    },
    "gaming": {
        "id": "gaming",
        "name": "Gaming / Low-Latency Mode",
        "description": "High performance power plan, trims background RAM, requests standby purge, and throttles updaters.",
        "power_plan": "high_performance",
        "trim_ram": True,
        "flush_standby": True,
        "eco_qos_targets": ["onedrive.exe", "dropbox.exe", "chrome.exe", "msedge.exe", "discord.exe", "teams.exe", "slack.exe"],
        "vram_alert_only": False,
    },
    "max_vram": {
        "id": "max_vram",
        "name": "Local AI / Max-VRAM Mode",
        "description": "Protects Python/CUDA processes, throttles Electron & browser background trees, and maximizes free GPU/RAM.",
        "power_plan": "high_performance",
        "trim_ram": True,
        "flush_standby": True,
        "eco_qos_targets": ["chrome.exe", "msedge.exe", "firefox.exe", "discord.exe", "spotify.exe", "slack.exe", "teams.exe", "onedrive.exe"],
        "vram_alert_only": False,
    },
}
