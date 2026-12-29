import threading
import zlib

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError

from can_analyzer import worker as worker_module
from can_analyzer.config import get_settings
from can_analyzer.db.models import AnalysisRun, DbcFile, Finding, Frame, SignalValue
from can_analyzer.db.session import get_engine, session_factory
from can_analyzer.worker import Worker, heartbeat_is_fresh

LOG = "".join(f"({i / 10:.6f}) can0 100#0000000000000000\n" for i in range(3000))


@pytest.fixture
def add_run(db, sample_dbc_text):
    dbc = DbcFile(name="d", filename="d.dbc", content=sample_dbc_text)
    db.add(dbc)
    db.commit()

    def add(log: str = LOG, **fields) -> int:
        run = AnalysisRun(
            name="r",
            dbc_id=dbc.id,
            log_filename="x.log",
            log_data=zlib.compress(log.encode()),
            **fields,
        )
        db.add(run)
        db.commit()
        return run.id

    return add


def _run(run_id: int) -> AnalysisRun:
    with session_factory()() as db:
        run = db.get(AnalysisRun, run_id)
        assert run is not None
        return run


def _count(model) -> int:
    with session_factory()() as db:
        return db.scalar(select(func.count()).select_from(model)) or 0


def test_runs_are_processed_in_order_and_the_log_is_dropped(worker, add_run, db):
    first, second = add_run(), add_run()
    assert worker.run_once()
    assert (_run(first).status, _run(second).status) == ("completed", "pending")
    assert worker.run_once()
    assert not worker.run_once()
    assert set(db.scalars(select(AnalysisRun.log_data))) == {None}
    assert _count(Frame) == 6000


def test_signals_belong_to_their_own_frame(worker, add_run, db):
    add_run("".join(f"({i}.0) can0 100#{i:02X}00000000000000\n" for i in range(5)))
    worker.run_once()
    for frame in db.scalars(select(Frame).order_by(Frame.id)):
        assert frame.data_hex.startswith(f"{int(frame.timestamp_s):02X}")
        assert frame.signals
        assert {s.timestamp_s for s in frame.signals} == {frame.timestamp_s}


def test_run_left_behind_by_a_dead_worker_is_taken_again(worker, add_run):
    run_id = add_run(status="running", attempts=1)
    assert worker.run_once()
    assert (_run(run_id).status, _run(run_id).attempts) == ("completed", 2)


def test_a_log_that_keeps_killing_the_worker_is_given_up(worker, add_run):
    poison, healthy = add_run(status="running", attempts=worker_module.MAX_ATTEMPTS), add_run()
    worker.run_once()
    worker.run_once()
    assert _run(poison).status == "failed"
    assert "interrupted" in (_run(poison).error or "")
    assert _run(healthy).status == "completed"


def test_stopping_in_the_middle_returns_the_run_untouched(worker, add_run, monkeypatch):
    run_id = add_run()
    monkeypatch.setattr(worker, "beat", worker.stop)
    worker.run_once()
    run = _run(run_id)
    assert (run.status, run.attempts, _count(Frame)) == ("pending", 0, 0)

    assert Worker(get_settings()).run_once()
    assert _run(run_id).status == "completed"


def test_unexpected_error_fails_the_run_without_partial_results(worker, add_run, monkeypatch):
    run_id = add_run()

    def broken(*args, on_frame, **kwargs):
        raise RuntimeError("secret detail")

    monkeypatch.setattr(worker_module, "run_analysis", broken)
    assert worker.run_once()
    run = _run(run_id)
    assert run.status == "failed"
    assert "secret" not in (run.error or "")


def test_lost_database_connection_is_retried(worker, add_run, monkeypatch):
    run_id = add_run()
    analyse = worker._analyse
    calls = []

    def flaky(db, run):
        calls.append(run.id)
        if len(calls) == 1:
            raise OperationalError("insert", {}, Exception("connection lost"))
        analyse(db, run)

    monkeypatch.setattr(worker, "_analyse", flaky)
    with pytest.raises(OperationalError):
        worker.run_once()
    assert worker.run_once()
    assert _run(run_id).status == "completed"


def test_main_loop_survives_errors_and_stops(worker, monkeypatch):
    results = iter([RuntimeError("database down"), True])

    def run_once():
        result = next(results, None)
        if isinstance(result, Exception):
            raise result
        if result is None:
            worker.stop()
        return bool(result)

    monkeypatch.setattr(worker, "run_once", run_once)
    worker.settings = get_settings().model_copy(update={"worker_poll_interval_s": 0.01})
    worker.run()
    assert heartbeat_is_fresh(worker.settings)


def test_health_check_without_a_worker(tmp_path):
    settings = get_settings().model_copy(update={"worker_heartbeat_file": str(tmp_path / "none")})
    assert not heartbeat_is_fresh(settings)


def test_two_workers_share_the_queue(add_run):
    if get_engine().dialect.name != "postgresql":
        pytest.skip("SQLite has no row locks")
    runs = [add_run() for _ in range(6)]
    barrier = threading.Barrier(2)

    def drain():
        worker = Worker(get_settings())
        barrier.wait()
        while worker.run_once():
            pass

    threads = [threading.Thread(target=drain) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert {_run(run_id).status for run_id in runs} == {"completed"}
    assert {_run(run_id).attempts for run_id in runs} == {1}
    assert _count(Frame) == 6 * 3000
    assert _count(SignalValue) > 0


def test_findings_are_written_while_the_log_is_read(worker, add_run, monkeypatch):
    """With the wrong DBC file every frame is a finding. They must not pile up in memory."""
    most = 0
    add = worker_module.ResultWriter.add_finding

    def watched(self, finding):
        nonlocal most
        add(self, finding)
        most = max(most, len(self.findings))

    monkeypatch.setattr(worker_module.ResultWriter, "add_finding", watched)
    run_id = add_run("".join(f"({i / 10:.1f}) can0 7FF#00\n" for i in range(2500)))
    assert worker.run_once()
    assert _run(run_id).status == "completed"
    assert _count(Finding) >= 2500
    assert most < worker_module.ROW_BATCH
