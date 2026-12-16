from fastapi.testclient import TestClient
import pytest

from backend.config import PROTECTED_SYSTEM_PROCESSES
from backend.db import init_db, list_rollbacks
from backend.main import app
from backend.nlp import _try_fast_path
from backend.optimizer import execute_action, scan_cleanable_caches, set_process_efficiency_mode


@pytest.fixture(scope="module")
def client():
    from backend import main as main_mod

    init_db()
    with TestClient(app) as c:
        c.headers.update({"X-Voider-Token": main_mod.SESSION_TOKEN})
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


def test_action_requires_confirmation_and_dns_flush(client, monkeypatch):
    unconfirmed = client.post(
        "/api/optimize/action",
        json={"action_id": "flush_dns", "params": {}, "confirmed": False},
    )
    assert unconfirmed.status_code == 400

    # Mock OS DNS flush in unit test so tests never mutate host DNS cache
    from backend import optimizer
    from backend.models import ExecutionResult

    monkeypatch.setattr(
        optimizer,
        "flush_dns_cache",
        lambda: ExecutionResult(ok=True, action_id="flush_dns", message="Mocked DNS flush"),
    )
    dns_res = optimizer.flush_dns_cache()
    assert dns_res.ok is True
    assert isinstance(list_rollbacks(limit=5), list)


def test_security_confirmation_path_guards_and_startup_locations(client, tmp_path):
    # All mutating endpoints must reject confirmed=False
    assert client.post("/api/caches/clean", json={"target_ids": ["user_temp"], "confirmed": False}).status_code == 400
    assert client.post("/api/privacy/clean", json={"target_ids": ["windows_recent"], "confirmed": False}).status_code == 400
    assert client.post("/api/storage/delete-files", json={"paths": [str(tmp_path / "x.txt")], "confirmed": False}).status_code == 400
    assert client.post("/api/optimizations/apply", json={"changes": {}, "confirmed": False}).status_code == 400
    assert client.post("/api/startup/toggle", json={"name": "Foo", "location": "HKCU Run", "enable": False, "confirmed": False}).status_code == 400
    assert client.post("/api/apps/uninstall", json={"app_id": "none", "confirmed": False}).status_code == 400

    # Arbitrary non-scanned path must be rejected by delete_files_safe
    secret_file = tmp_path / "unscanned.txt"
    secret_file.write_text("keep me", encoding="utf-8")
    del_res = client.post(
        "/api/storage/delete-files",
        json={"paths": [str(secret_file)], "use_recycle_bin": True, "confirmed": True},
    )
    assert del_res.status_code == 200
    assert del_res.json()["ok"] is False
    assert secret_file.exists()

    # Startup location normalization must agree across HKCU Run / HKCU\Run and HKLM Run / HKLM\Run
    from backend.startup_service import normalize_startup_location

    assert normalize_startup_location("HKCU Run") == r"HKCU\Run"
    assert normalize_startup_location("HKCU\\Run") == r"HKCU\Run"
    assert normalize_startup_location("HKLM Run") == r"HKLM\Run"
    assert normalize_startup_location("HKLM\\Run") == r"HKLM\Run"

    # Reversibility metadata must never falsely advertise 1-Click Undo on RAM trim or DNS flush
    ram_plan = _try_fast_path("please clear my standby ram")
    assert ram_plan is not None and ram_plan.action_plan is not None
    for item in ram_plan.action_plan.items:
        assert item.reversibility == "rebuildable"
        assert item.reversible is False

    # Session token enforcement must always fail closed
    from backend import main as main_mod

    orig_token = main_mod.SESSION_TOKEN
    main_mod.SESSION_TOKEN = "test-secret-token"
    try:
        with TestClient(app) as raw_client:
            assert raw_client.get("/api/telemetry").status_code == 401
            assert raw_client.get("/api/telemetry", headers={"X-Voider-Token": "wrong"}).status_code == 401
            assert raw_client.get("/api/telemetry", headers={"X-Voider-Token": "test-secret-token"}).status_code == 200

            main_mod.SESSION_TOKEN = ""
            assert raw_client.get("/api/telemetry").status_code == 401
            assert raw_client.get("/api/telemetry", headers={"X-Voider-Token": ""}).status_code == 401
    finally:
        main_mod.SESSION_TOKEN = orig_token


def test_hardware_health_intelligence_benchmark_and_dev_storage(client):
    hh = client.get("/api/hardware/health")
    assert hh.status_code == 200
    assert "cpu_thermal" in hh.json()

    intel = client.get("/api/intelligence?minutes=5")
    assert intel.status_code == 200
    assert len(intel.json()["insights"]) >= 1

    bench = client.post("/api/benchmark/run", json={"label": "Pytest Baseline", "confirmed": True})
    assert bench.status_code == 200
    assert bench.json()["composite_score"] > 0

    hist = client.get("/api/benchmark/history")
    assert hist.status_code == 200
    assert len(hist.json()) >= 1

    dev = client.get("/api/storage/dev")
    assert dev.status_code == 200
    assert "items" in dev.json()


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


def test_gemini_38_flash_thinking_config(monkeypatch):
    import asyncio
    import json
    from backend import nlp as nlp_mod

    captured: dict = {}

    class _FakeResp:
        status_code = 200

        def raise_for_status(self):
            return None

        def json(self):
            return {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": json.dumps(
                                        {
                                            "transcript": "pc is slow",
                                            "answer": "Memory pressure detected.",
                                            "intent": "diagnose_slow_pc",
                                            "auto_execute": False,
                                            "actions": [],
                                        }
                                    )
                                }
                            ]
                        }
                    }
                ]
            }

    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, headers=None, params=None, json=None):
            captured["url"] = url
            captured["headers"] = headers
            captured["params"] = params
            captured["json"] = json
            return _FakeResp()

    monkeypatch.setattr(nlp_mod, "get_gemini_model", lambda: "gemini-3.8-flash")
    monkeypatch.setattr(nlp_mod, "get_gemini_api_key", lambda: "test-key")
    monkeypatch.setattr(nlp_mod.httpx, "AsyncClient", _FakeAsyncClient)

    monkeypatch.setattr(nlp_mod, "_diagnose_from_digest", lambda q, d: ("", [], []))
    res = asyncio.run(nlp_mod._query_gemini(None, b"audio-bytes", "audio/webm", {"ram": 72}, None))
    assert res.source == "gemini"
    assert res.transcript == "pc is slow"
    assert "gemini-3.8-flash:generateContent" in captured["url"]
    assert captured["headers"] == {"x-goog-api-key": "test-key"}
    assert captured["params"] is None
    gen_cfg = captured["json"]["generationConfig"]
    assert gen_cfg["thinkingConfig"] == {"thinkingLevel": "LOW"}
    assert "temperature" not in gen_cfg


def test_gemini_503_fallback_and_key_redaction(monkeypatch):
    import asyncio
    import json as json_lib
    from backend import nlp as nlp_mod

    calls: list[tuple[str, dict]] = []

    class _FallbackResp:
        def __init__(self, status_code: int, payload_text: str):
            self.status_code = status_code
            self._payload_text = payload_text

        def raise_for_status(self):
            if self.status_code >= 400:
                raise nlp_mod.httpx.HTTPStatusError(
                    f"Server error '{self.status_code}'",
                    request=nlp_mod.httpx.Request("POST", "https://example.invalid/v1beta/models/test?key=should-never-leak"),
                    response=nlp_mod.httpx.Response(self.status_code),
                )

        def json(self):
            return {"candidates": [{"content": {"parts": [{"text": self._payload_text}]}}]}

    class _FallbackAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, headers=None, params=None, json=None):
            calls.append((url, json or {}))
            if "gemini-3.8-flash" in url:
                return _FallbackResp(503, "")
            return _FallbackResp(
                200,
                json_lib.dumps(
                    {
                        "transcript": "fallback ok",
                        "answer": "High RAM detected.",
                        "intent": "diagnose",
                        "auto_execute": False,
                        "actions": [],
                    }
                ),
            )

    monkeypatch.setattr(nlp_mod, "get_gemini_model", lambda: "gemini-3.8-flash")
    monkeypatch.setattr(nlp_mod, "get_gemini_api_key", lambda: "test-key")
    monkeypatch.setattr(nlp_mod.httpx, "AsyncClient", _FallbackAsyncClient)
    monkeypatch.setattr(nlp_mod, "_diagnose_from_digest", lambda q, d: ("Live diagnosis", [], []))

    res = asyncio.run(nlp_mod._query_gemini(None, b"audio-bytes", "audio/webm", {"ram": 72}, None))
    assert res.source == "gemini"
    assert res.transcript == "fallback ok"
    assert len(calls) == 2
    assert "gemini-3.8-flash:generateContent" in calls[0][0]
    assert "gemini-3-flash-preview:generateContent" in calls[1][0]
    assert "thinkingConfig" not in calls[1][1]["generationConfig"]
    assert calls[1][1]["generationConfig"]["temperature"] == 0.15

    async def _raise_with_key(*args, **kwargs):
        raise RuntimeError("Server error '503' for url 'https://generativelanguage.googleapis.com/v1?key=SECRET_ABC'")

    monkeypatch.setattr(nlp_mod, "_query_gemini", _raise_with_key)
    monkeypatch.setattr(nlp_mod, "_build_compact_digest", lambda: {"ram": 50})
    err_res = asyncio.run(nlp_mod.handle_voice_query(b"audio-bytes", "audio/webm"))
    assert err_res.source == "fallback"
    assert "SECRET_ABC" not in err_res.answer
    assert "key=[REDACTED]" in err_res.answer

    avail = _try_fast_path("available optimizations")
    assert avail is not None
    assert avail.intent == "available_optimizations"
    assert avail.action_plan is not None
    assert avail.action_plan.auto_execute is False
    assert len(avail.action_plan.items) >= 2

