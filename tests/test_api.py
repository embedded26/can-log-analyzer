import pytest
from sqlalchemy import select, update

from can_analyzer.config import get_settings
from can_analyzer.db.models import (
    AnalysisRun,
    BusLoadWindow,
    Finding,
    Frame,
    SignalValue,
)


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


def test_full_run_pipeline(client, worker, sample_dbc_text, sample_frames):
    dbc = _upload_dbc(client, sample_dbc_text)
    log_text = _build_candump_text(sample_frames)

    resp = client.post(
        "/api/v1/runs",
        data={"dbc_id": str(dbc["id"]), "name": "demo run", "log_format": "candump"},
        files={"log_file": ("demo.candump.log", log_text.encode("utf-8"), "text/plain")},
    )
    assert resp.status_code == 202, resp.text
    assert resp.json()["status"] == "pending"
    assert worker.run_once()
    run = client.get(f"/api/v1/runs/{resp.json()['id']}").json()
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


def _finished_run(client, worker, dbc_id, log: str, **fields) -> dict:
    response = _start_run(client, dbc_id, log, **fields)
    assert response.status_code == 202, response.text
    assert worker.run_once()
    return client.get(f"/api/v1/runs/{response.json()['id']}").json()


def test_mixed_log_is_analysed_and_reports_what_was_skipped(
    client, worker, sample_dbc_text, sample_frames
):
    dbc_id = _upload_dbc(client, sample_dbc_text)["id"]
    log = "(0.1) can0 123##1112233\n(0.2) can0 123#R\n(0.3) ca" + "\n"
    log += _build_candump_text(sample_frames)

    run = _finished_run(client, worker, dbc_id, log)

    skipped = {"remote": 1, "malformed": 1}
    assert run["total_frames"] == len(sample_frames) + 1  # the CAN FD frame counts
    assert run["skipped_lines"] == skipped
    summary = client.get(f"/api/v1/runs/{run['id']}/summary").json()
    assert summary["skipped_lines"] == skipped


@pytest.mark.parametrize(
    "fields",
    [
        {"window_s": -1},
        {"window_s": 0},
        {"window_s": 1e-9},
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
        ("(0.0) can0 100#AA\n(9999.0) can0 100#AA\n", {"window_s": 0.001}),
    ],
)
def test_unusable_log_ends_as_a_failed_run(client, worker, sample_dbc_text, log, fields):
    dbc_id = _upload_dbc(client, sample_dbc_text)["id"]
    run = _finished_run(client, worker, dbc_id, log, **fields)
    assert run["status"] == "failed"
    assert run["error"]
    assert client.get(f"/api/v1/runs/{run['id']}/messages").json() == []


def test_can_fd_frame_is_stored_whole(client, worker, sample_dbc_text):
    dbc_id = _upload_dbc(client, sample_dbc_text)["id"]
    payload = "AB" * 64
    run = _finished_run(client, worker, dbc_id, f"(1.0) can1 00000123##1{payload}\n")
    message = client.get(f"/api/v1/runs/{run['id']}/messages").json()[0]
    assert (message["data_hex"], message["dlc"]) == (payload, 64)
    assert (message["is_fd"], message["is_extended"]) == (True, True)
    load = client.get(f"/api/v1/runs/{run['id']}/bus-load").json()
    assert [sample["interface"] for sample in load] == ["can1"]


FLOAT_DBC = """VERSION ""
BU_: ECU
BO_ 256 PRESSURE: 4 ECU
 SG_ Value : 0|32@1- (1,0) [0|10] "bar" ECU
SIG_VALTYPE_ 256 Value : 1;
"""


def test_not_a_number_in_a_signal_is_reported(client, worker):
    dbc_id = _upload_dbc(client, FLOAT_DBC)["id"]
    log = "(1.0) can0 100#0000C07F\n(2.0) can0 100#0000807F\n(3.0) can0 100#0000803F\n"
    run = _finished_run(client, worker, dbc_id, log)
    assert run["status"] == "completed", run["error"]
    findings = client.get(f"/api/v1/runs/{run['id']}/findings").json()
    assert [f["details"]["value"] for f in findings] == ["nan", "inf"]
    messages = client.get(f"/api/v1/runs/{run['id']}/messages").json()
    assert [m["signals"][0]["value"] for m in messages] == [None, None, 1.0]


def test_delete_run_removes_only_that_run(client, worker, db, sample_dbc_text, sample_frames):
    dbc_id = _upload_dbc(client, sample_dbc_text)["id"]
    log = _build_candump_text(sample_frames[:50]) + "\n(1.0) can0 7FF#00\n"
    first, second = (_finished_run(client, worker, dbc_id, log)["id"] for _ in range(2))

    assert client.delete(f"/api/v1/runs/{first}").status_code == 204

    assert client.get(f"/api/v1/runs/{first}").status_code == 404
    assert client.delete(f"/api/v1/runs/{first}").status_code == 404
    for model in (Frame, SignalValue, Finding, BusLoadWindow):
        assert set(db.scalars(select(model.run_id))) == {second}


def test_a_run_that_is_being_analysed_cannot_be_deleted(client, db, sample_dbc_text):
    dbc_id = _upload_dbc(client, sample_dbc_text)["id"]
    run_id = _start_run(client, dbc_id, "(1.0) can0 100#AA\n").json()["id"]
    db.execute(update(AnalysisRun).values(status="running"))
    db.commit()
    assert client.delete(f"/api/v1/runs/{run_id}").status_code == 409


def test_binary_upload_is_rejected(client, sample_dbc_text):
    dbc_id = _upload_dbc(client, sample_dbc_text)["id"]
    assert _start_run(client, dbc_id, "(1.0) can0 100#AA\0\n").status_code == 400


def test_upload_size_limit(client, sample_dbc_text, monkeypatch):
    dbc_id = _upload_dbc(client, sample_dbc_text)["id"]
    monkeypatch.setattr(get_settings(), "max_upload_mb", 1)
    assert _start_run(client, dbc_id, "x" * (1024 * 1024 + 1)).status_code == 413


def test_long_file_name_is_cut(client, sample_dbc_text):
    files = {"file": ("x" * 300 + ".dbc", sample_dbc_text.encode(), "text/plain")}
    response = client.post("/api/v1/dbc", files=files)
    assert response.status_code == 201
    assert len(response.json()["name"]) == 128


def test_long_names_and_units_in_the_dbc_do_not_stop_the_analysis(client, worker):
    dbc = f'''VERSION ""
BO_ 100 {"M" * 200}: 8 ECU
 SG_ {"S" * 200} : 0|8@1+ (1,0) [0|10] "{"u" * 60}" ECU
'''
    dbc_id = _upload_dbc(client, dbc)["id"]
    run = _finished_run(client, worker, dbc_id, "(1.0) can0 064#FF00000000000000\n")
    assert run["status"] == "completed"
    finding = client.get(f"/api/v1/runs/{run['id']}/findings").json()[0]
    assert finding["signal_name"] == "S" * 128
