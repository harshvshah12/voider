from fastapi.testclient import TestClient
import pytest

from backend.config import PROTECTED_SYSTEM_PROCESSES
from backend.db import init_db, list_rollbacks
from backend.main import app
from backend.nlp import _try_fast_path
from backend.optimizer import execute_action, scan_cleanable_caches, set_process_efficiency_mode


@pytest.fixture(scope="module")
def client():
    init_db()
    with TestClient(app) as c:
        yield c


def test_health_endpoint(client):
    res = client.get("/api/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert body["service"] == "voider-core"


def test_live_telemetry_and_flight_recorder(client):
    res = client.get("/api/telemetry")
    assert res.status_code == 200
    snap = res.json()
    assert snap["cpu"]["cores_logical"] >= 1
    assert snap["memory"]["total_gb"] > 0
    assert snap["memory"]["commit_limit_gb"] >= snap["memory"]["commit_used_gb"] * 0.5
    assert len(snap["top_processes"]) >= 1

    ring_res = client.get("/api/flight-recorder?minutes=5")
    assert ring_res.status_code == 200
    pts = ring_res.json()
    assert len(pts) >= 1


def test_logs_and_settings_audit(client):
    logs_res = client.get("/api/logs?hours=24")
    assert logs_res.status_code == 200
    logs = logs_res.json()
    assert "entries" in logs

    settings_res = client.get("/api/settings")
    assert settings_res.status_code == 200
    settings = settings_res.json()
    assert settings["power_plan"]
    assert len(settings["settings"]) >= 4


def test_report_generation(client):
    res = client.post("/api/report/generate")
    assert res.status_code == 200
    rpt = res.json()
    assert 0 <= rpt["vitality_score"] <= 100
    assert len(rpt["pillars"]) == 6
    assert "Voider System Vitality Report" in rpt["markdown"]


def test_cache_scan_safety():
    scan = scan_cleanable_caches()
    assert scan.total_reclaimable_mb >= 0
    for target in scan.targets:
        if target.tier == 3:
            assert target.safe_auto_clean is False


def test_protected_system_processes_cannot_be_throttled():
    for critical in ("lsass.exe", "csrss.exe", "svchost.exe", "dwm.exe"):
        assert critical in PROTECTED_SYSTEM_PROCESSES
        res = set_process_efficiency_mode(critical, enable=True)
        assert res.ok is False
        assert "protected" in res.message.lower()


def test_fast_path_nlp_intents():
    ram_res = _try_fast_path("please clear my standby ram")
    assert ram_res is not None
    assert ram_res.source == "fast_path"
    assert ram_res.action_plan is not None
    ids = {i.action_id for i in ram_res.action_plan.items}
    assert "trim_working_sets" in ids
    assert "flush_standby_list" in ids

    cache_res = _try_fast_path("clean temp files and shader cache")
    assert cache_res is not None
    assert cache_res.intent == "clean_caches"
    assert cache_res.action_plan is not None
    assert cache_res.action_plan.auto_execute is False

    temp_only = _try_fast_path("clear temp files")
    assert temp_only is not None
    assert temp_only.action_plan.items[0].params.get("category") == "temp"
    assert temp_only.action_plan.auto_execute is False

    def_quick = _try_fast_path("run windows defender quick scan")
    assert def_quick is not None
    assert def_quick.intent == "defender_quick_scan"
    assert def_quick.action_plan.auto_execute is False

    def_full = _try_fast_path("run windows defender full scan")
    assert def_full is not None
    assert def_full.action_plan.auto_execute is False

    profile_res = _try_fast_path("switch to local ai max vram mode")
    assert profile_res is not None
    assert profile_res.intent == "activate_profile"
    assert profile_res.action_plan.items[0].params["profile_id"] == "max_vram"

    # Complex causal questions must bypass fast path so Gemini answers them
    why_res = _try_fast_path("why did my fan spin up and RAM spike?")
    assert why_res is None


def test_defender_status_and_close_guard(client):
    res = client.get("/api/defender/status")
    assert res.status_code == 200
    body = res.json()
    assert "realtime_protection" in body

    close_os = execute_action("close_app", {"process_name": "lsass.exe"})
    assert close_os.ok is False
    assert "protected" in close_os.message.lower()


def test_action_requires_confirmation_and_dns_flush(client):
    unconfirmed = client.post(
        "/api/optimize/action",
        json={"action_id": "flush_dns", "params": {}, "confirmed": False},
    )
    assert unconfirmed.status_code == 400

    dns_res = execute_action("flush_dns", {})
    assert dns_res.ok is True or dns_res.requires_elevation is True

    trim_res = execute_action("trim_working_sets", {"min_rss_mb": 200.0})
    assert trim_res.ok is True
    assert isinstance(list_rollbacks(limit=5), list)


def test_problem_diagnosis_and_plan_with_diff(client):
    res = client.post(
        "/api/nlp/query",
        json={"query": "my laptop is lagging and disk space is low", "history": []},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["answer"]
    assert len(body["findings"]) >= 2
    if body["action_plan"]:
        assert body["action_plan"]["auto_execute"] is False

    exec_res = client.post(
        "/api/optimize/plan-with-diff",
        json={
            "confirmed": True,
            "items": [
                {
                    "action_id": "trim_working_sets",
                    "label": "Trim Idle Background RAM",
                    "description": "Test trim",
                    "safety": "safe",
                    "estimated_impact": "Test",
                    "params": {"min_rss_mb": 250.0},
                }
            ],
        },
    )
    assert exec_res.status_code == 200
    diff_body = exec_res.json()
    assert len(diff_body["results"]) == 1
    assert len(diff_body["diffs"]) >= 1


def test_mangodisk_storage_privacy_optimizations_and_history(client, tmp_path):
    # Disk scan on temp folder
    sub = tmp_path / "folder_a"
    sub.mkdir()
    (sub / "a.bin").write_bytes(b"x" * 2048)
    (sub / "b.bin").write_bytes(b"x" * 2048)

    scan_start = client.post(f"/api/disk/scan/start?drive={tmp_path}&max_depth=2")
    assert scan_start.status_code == 200
    scan_id = scan_start.json()["scan_id"]

    import time
    for _ in range(20):
        st = client.get(f"/api/disk/scan/status?scan_id={scan_id}").json()
        if st["status"] == "completed":
            break
        time.sleep(0.1)
    assert st["status"] == "completed"
    assert st["files_checked"] == 2
    assert st["root"]["file_count"] == 2

    # Duplicates endpoint
    dups = client.get(f"/api/storage/duplicates?root_path={tmp_path}&min_size_mb=0.001")
    assert dups.status_code == 200
    assert len(dups.json()["groups"]) == 1

    # Large files endpoint
    large = client.get(f"/api/storage/large-files?root_path={tmp_path}&min_size_mb=0.001")
    assert large.status_code == 200
    assert len(large.json()["items"]) == 2

    # Privacy scan
    priv = client.get("/api/privacy/scan")
    assert priv.status_code == 200
    assert len(priv.json()["targets"]) >= 3

    # System optimization toggles
    opts = client.get("/api/optimizations")
    assert opts.status_code == 200
    assert len(opts.json()) >= 10

    # Installed apps
    apps = client.get("/api/apps")
    assert apps.status_code == 200
    assert isinstance(apps.json(), list)

    # Operation history
    hist = client.get("/api/history")
    assert hist.status_code == 200
    assert isinstance(hist.json(), list)
