import pytest

from can_analyzer.config import get_settings


def _upload_dbc(client, sample_dbc_text):
    resp = client.post(
        "/api/v1/dbc",
        files={"file": ("sample.dbc", sample_dbc_text.encode("utf-8"), "text/plain")},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _build_candump_text(sample_frames) -> str:
    return "\n".join(
        f"({f.timestamp_s:.6f}) can0 {f.can_id:X}#{f.data.hex().upper()}" for f in sample_frames
    )


def test_health_live_is_public(client):
    resp = client.get("/health/live")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_health_ready(client):
    resp = client.get("/health/ready")
    assert resp.status_code == 200
    assert resp.json()["database"] == "up"


def test_protected_route_requires_api_key(client):
    client.headers.pop("X-API-Key")
    resp = client.get("/api/v1/dbc")
    assert resp.status_code == 401


def test_upload_and_list_dbc(client, sample_dbc_text):
    created = _upload_dbc(client, sample_dbc_text)
    assert created["message_count"] == 8

    resp = client.get("/api/v1/dbc")
    assert resp.status_code == 200
    assert len(resp.json()) == 1

    detail = client.get(f"/api/v1/dbc/{created['id']}")
    assert detail.status_code == 200
    names = {m["name"] for m in detail.json()["messages"]}
    assert "ENGINE_DATA" in names


def test_upload_invalid_dbc_returns_400(client):
    resp = client.post(
        "/api/v1/dbc",
        files={"file": ("bad.dbc", b"not a dbc file {{{", "text/plain")},
    )
    assert resp.status_code == 400


def test_full_run_pipeline(client, sample_dbc_text, sample_frames):
    dbc = _upload_dbc(client, sample_dbc_text)
    log_text = _build_candump_text(sample_frames)

    resp = client.post(
        "/api/v1/runs",
        data={"dbc_id": str(dbc["id"]), "name": "demo run", "log_format": "candump"},
        files={"log_file": ("demo.candump.log", log_text.encode("utf-8"), "text/plain")},
    )
    assert resp.status_code == 201, resp.text
    run = resp.json()
    assert run["status"] == "completed"
    assert run["total_frames"] == len(sample_frames)

    run_id = run["id"]

    summary = client.get(f"/api/v1/runs/{run_id}/summary")
    assert summary.status_code == 200
    body = summary.json()
    assert body["finding_count"] > 0
    assert "out_of_range" in body["findings_by_category"]

    findings = client.get(f"/api/v1/runs/{run_id}/findings")
    assert findings.status_code == 200
    assert len(findings.json()) == body["finding_count"]

    critical_only = client.get(f"/api/v1/runs/{run_id}/findings", params={"severity": "critical"})
    assert critical_only.status_code == 200
    assert all(f["severity"] == "critical" for f in critical_only.json())

    messages = client.get(f"/api/v1/runs/{run_id}/messages", params={"limit": 10})
    assert messages.status_code == 200
    assert len(messages.json()) == 10
    assert messages.json()[0]["signals"]

    engine_only = client.get(
        f"/api/v1/runs/{run_id}/messages", params={"message_name": "ENGINE_DATA", "limit": 5}
    )
    assert all(m["message_name"] == "ENGINE_DATA" for m in engine_only.json())

    bus_load = client.get(f"/api/v1/runs/{run_id}/bus-load")
    assert bus_load.status_code == 200
    assert len(bus_load.json()) > 0
    assert all(0 <= s["load_pct"] < 100 for s in bus_load.json())


def test_run_with_unknown_dbc_returns_404(client):
    resp = client.post(
        "/api/v1/runs",
        data={"dbc_id": "999", "name": "x"},
        files={"log_file": ("log.candump", b"(1.0) can0 100#AA\n", "text/plain")},
    )
    assert resp.status_code == 404


def test_findings_for_unknown_run_returns_404(client):
    resp = client.get("/api/v1/runs/999/findings")
    assert resp.status_code == 404


def _start_run(client, dbc_id, log: str, **fields):
    return client.post(
        "/api/v1/runs",
        data={"dbc_id": dbc_id, **fields},
        files={"log_file": ("log.txt", log.encode(), "text/plain")},
    )


def test_mixed_log_is_analysed_and_reports_what_was_skipped(client, sample_dbc_text, sample_frames):
    dbc_id = _upload_dbc(client, sample_dbc_text)["id"]
    log = "(0.1) can0 123##1112233\n(0.2) can0 123#R\n(0.3) ca" + "\n"
    log += _build_candump_text(sample_frames)

    run = _start_run(client, dbc_id, log)

    assert run.status_code == 201, run.text
    skipped = {"can_fd": 1, "remote": 1, "malformed": 1}
    assert run.json()["total_frames"] == len(sample_frames)
    assert run.json()["skipped_lines"] == skipped
    summary = client.get(f"/api/v1/runs/{run.json()['id']}/summary").json()
    assert summary["skipped_lines"] == skipped


@pytest.mark.parametrize(
    "fields",
    [
        {"window_s": -1},
        {"window_s": 0},
        {"window_s": "nan"},
        {"bitrate_bps": 0},
        {"missing_timeout_factor": 0.5},
        {"log_format": "blf"},
    ],
)
def test_impossible_options_are_rejected(client, sample_dbc_text, fields):
    dbc_id = _upload_dbc(client, sample_dbc_text)["id"]
    assert _start_run(client, dbc_id, "(1.0) can0 100#AA\n", **fields).status_code == 422


@pytest.mark.parametrize(
    ("log", "fields"),
    [
        ("timestamp,id,dlc,data\n0.1,0x123,2,ZZZZ\n", {}),
        ("(1.0) can0 123#R\n", {}),
        ("(0.0) can0 100#AA\n(1700000000.0) can0 100#AA\n", {}),
        ("(0.0) can0 100#AA\n(9.0) can0 100#AA\n", {"window_s": 1e-9}),
    ],
)
def test_unusable_logs_are_a_client_error(client, sample_dbc_text, log, fields):
    dbc_id = _upload_dbc(client, sample_dbc_text)["id"]
    assert _start_run(client, dbc_id, log, **fields).status_code == 400


def test_upload_size_limit(client, sample_dbc_text, monkeypatch):
    dbc_id = _upload_dbc(client, sample_dbc_text)["id"]
    monkeypatch.setattr(get_settings(), "max_upload_mb", 1)
    assert _start_run(client, dbc_id, "x" * (1024 * 1024 + 1)).status_code == 413
