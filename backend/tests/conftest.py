import os
import tempfile

# Must be set before backend modules are imported (config is cached).
_TMP_DB = os.path.join(tempfile.gettempdir(), "protohaven_reservations_test.db")
try:
    os.remove(_TMP_DB)
except FileNotFoundError:
    pass

os.environ["SQLITE_PATH"] = _TMP_DB
os.environ["AUTH_DEV_MODE"] = "true"
os.environ["DB_MODE"] = "airtable"
os.environ["AIRTABLE_ENABLED"] = "false"
os.environ["EMAIL_BACKEND"] = "console"
os.environ["REMINDERS_ENABLED"] = "false"
os.environ["CANCELLATION_EMAIL_ENABLED"] = "false"

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.app import create_app
from backend.resource_cache import cache as resource_cache


@pytest.fixture(autouse=True)
def clear_resource_cache():
    resource_cache.clear()
    yield
    resource_cache.clear()


@pytest.fixture()
def client():
    try:
        os.remove(_TMP_DB)
    except FileNotFoundError:
        pass
    app = create_app()
    app.config["TESTING"] = True
    with app.test_client() as c:
        yield c
