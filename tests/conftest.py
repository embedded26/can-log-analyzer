import os
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

# CI sets TEST_DATABASE_URL to run the suite on PostgreSQL. The tests drop all tables, so
# they never use DATABASE_URL from the caller's environment.
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL", "sqlite:///./test.db")
os.environ["API_KEY"] = "test-key-123456"
os.environ["WORKER_HEARTBEAT_FILE"] = os.path.join(tempfile.mkdtemp(), "worker")

from can_analyzer.config import get_settings  # noqa: E402
from can_analyzer.db import models  # noqa: E402,F401
from can_analyzer.db.base import Base  # noqa: E402
from can_analyzer.db.session import get_engine, reset_engine, session_factory  # noqa: E402

API_KEY = "test-key-123456"
FIXTURES_DIR = Path(__file__).resolve().parent.parent / "scripts"
SAMPLE_DBC_PATH = FIXTURES_DIR / "sample_vehicle.dbc"


@pytest.fixture(autouse=True)
def fresh_db():
    get_settings.cache_clear()
    reset_engine()
    engine = get_engine()
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield
    Base.metadata.drop_all(engine)
    reset_engine()
    if os.path.exists("test.db"):
        os.remove("test.db")


@pytest.fixture
def db():
    with session_factory()() as session:
        yield session


@pytest.fixture
def client():
    from can_analyzer.main import create_app

    with TestClient(create_app()) as c:
        c.headers.update({"X-API-Key": API_KEY})
        yield c


@pytest.fixture
def worker():
    from can_analyzer.worker import Worker

    return Worker(get_settings())


@pytest.fixture
def sample_dbc_text() -> str:
    return SAMPLE_DBC_PATH.read_text()


@pytest.fixture
def sample_frames():
    from scripts.generate_synthetic_log import generate

    return generate(seed=7, duration_s=10.0)
