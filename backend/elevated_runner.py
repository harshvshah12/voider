"""
Action-specific elevated runner invoked by Electron UAC elevation (`Start-Process -Verb RunAs`).
"""
import base64
import json
import sys

from .elevated_standby import purge_standby_list
from .optimizer import flush_dns_cache, set_power_plan
from .startup_service import toggle_startup_entry

ALLOWLISTED_ELEVATED = {
    "flush_standby_list",
    "flush_dns",
    "toggle_startup_item",
    "set_power_plan",
}


def run_elevated_action(action_id: str, params: dict) -> int:
    if action_id not in ALLOWLISTED_ELEVATED:
        return 2
    if action_id == "flush_standby_list":
        ok, _ = purge_standby_list()
        return 0 if ok else 1
    if action_id == "flush_dns":
        res = flush_dns_cache()
        return 0 if res.ok else 1
    if action_id == "toggle_startup_item":
        res = toggle_startup_entry(
            str(params.get("name", "")),
            params.get("location"),
            bool(params.get("enable", False)),
        )
        return 0 if res.ok else 1
    if action_id == "set_power_plan":
        res = set_power_plan(str(params.get("plan", "balanced")))
        return 0 if res.ok else 1
    return 2


def main_from_cli(argv: list[str]) -> int:
    if "--elevated-standby" in argv:
        return run_elevated_action("flush_standby_list", {})
    if "--elevated-action" in argv:
        idx = argv.index("--elevated-action")
        if idx + 1 >= len(argv):
            return 2
        action_id = argv[idx + 1]
        params = {}
        if idx + 2 < len(argv):
            try:
                raw = base64.b64decode(argv[idx + 2]).decode("utf-8")
                params = json.loads(raw)
            except Exception:
                params = {}
        return run_elevated_action(action_id, params)
    return 2


if __name__ == "__main__":
    sys.exit(main_from_cli(sys.argv[1:]))
