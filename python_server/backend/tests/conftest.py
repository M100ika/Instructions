import os
import tempfile

os.environ["DATABASE_URL"] = os.environ.get(
    "ETS_TEST_DATABASE_URL", "postgresql+psycopg://ets_test:isolated_test_only@127.0.0.1:55439/ets_test"
)
os.environ["REDIS_URL"] = "redis://127.0.0.1:56389/15"
os.environ["PUBLIC_ORIGIN"] = "http://testserver"
os.environ["COOKIE_SECURE"] = "false"
os.environ["APP_ENV"] = "test"
os.environ["TELEGRAM_ENABLED"] = "false"
os.environ["ZNUNY_ENABLED"] = "false"
os.environ["ZNUNY_AUTO_SYNC"] = "false"
os.environ["FILES_DIR"] = tempfile.mkdtemp(prefix="ets-test-files-")

import pytest
from fastapi.testclient import TestClient
from redis import Redis
from sqlalchemy import text

from app.db import SessionLocal, engine
from app.main import app
from app.models import Direction, User
from app.security import passwords

PASSWORD = "test-only-password-2026"


def reset():
    # Refuse destructive fixtures against any non-test database.
    assert engine.url.database == "ets_test"
    with engine.begin() as connection:
        connection.execute(
            text(
                "TRUNCATE checklist_instances, maintenance_runs, maintenance_plans, checklist_template_versions, checklist_templates, document_versions, documents, assets, duty_calls, duty_events, duty_handovers, duty_shifts, telegram_links, telegram_link_codes, telegram_state, integration_attempts, integration_commands, routing_rules, sync_runs, sync_states, external_tickets, audit_events, task_events, tasks, auth_sessions, memberships, users, directions RESTART IDENTITY CASCADE"
            )
        )


@pytest.fixture(scope="session", autouse=True)
def clean_after_session():
    # Leftover sync state/queued runs of test sources would block the browser import scenario.
    yield
    reset()


@pytest.fixture
def seed():
    reset()
    with Redis.from_url(os.environ["REDIS_URL"]) as redis:
        redis.flushdb()
    with SessionLocal() as db:
        a, b = Direction(name="Электрика"), Direction(name="АСУ")
        db.add_all([a, b])
        db.flush()
        records = {"a": a.id, "b": b.id}
        hashed = passwords.hash(PASSWORD)
        for name, role, group in [
            ("admin", "admin", a),
            ("senior_a", "senior", a),
            ("senior_b", "senior", b),
            ("engineer_a", "engineer", a),
            ("engineer_b", "engineer", b),
            ("lab", "lab", a),
        ]:
            user = User(username=name, full_name=name, role=role, password_hash=hashed, directions=[group])
            db.add(user)
            db.flush()
            records[name] = user.id
        db.commit()
    return records


@pytest.fixture
def login(seed):
    clients = []

    def make(name):
        client = TestClient(app)
        client.headers["Origin"] = "http://testserver"
        result = client.post("/api/auth/login", json={"username": name, "password": PASSWORD})
        assert result.status_code == 200, result.text
        client.headers["X-CSRF-Token"] = result.json()["csrf"]
        clients.append(client)
        return client

    yield make
    for client in clients:
        client.close()


def create(client, direction):
    response = client.post("/api/tasks", json={"title": "Проверить систему", "direction_id": direction})
    assert response.status_code == 201, response.text
    return response.json()
