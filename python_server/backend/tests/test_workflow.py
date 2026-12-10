import pytest
from conftest import create
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm.exc import StaleDataError

from app.db import SessionLocal
from app.main import app
from app.models import Task, TaskEvent
from app.schemas import Login, UserCreate


def test_guest_and_csrf(login, seed):
    guest = TestClient(app)
    assert guest.get("/api/tasks").status_code == 401
    senior = login("senior_a")
    senior.headers.pop("X-CSRF-Token")
    assert senior.post("/api/tasks", json={"title": "Test", "direction_id": seed["a"]}).status_code == 403
    assert guest.post("/api/auth/login", json={"username": "admin", "password": "wrong"}).status_code == 403


def test_global_senior_visibility_but_scoped_assignment(login, seed):
    a, b, engineer = login("senior_a"), login("senior_b"), login("engineer_b")
    task = create(a, seed["a"])
    assert b.get("/api/tasks").json()["total"] == 1
    assert engineer.get("/api/tasks").json()["total"] == 0
    assert engineer.get(f"/api/tasks/{task['id']}").status_code == 404
    assert (
        b.post(
            f"/api/tasks/{task['id']}/assign", json={"version": 1, "assignee_id": seed["engineer_a"]}
        ).status_code
        == 403
    )


def test_transfer_from_other_direction_and_history(login, seed):
    a, b = login("senior_a"), login("senior_b")
    task = create(a, seed["a"])
    path = f"/api/tasks/{task['id']}"
    result = a.post(path + "/assign", json={"version": 1, "assignee_id": seed["engineer_a"]})
    assert result.status_code == 200
    assert login("engineer_a").get("/api/tasks").json()["total"] == 1
    payload = {
        "version": result.json()["version"],
        "direction_id": seed["b"],
        "responsible_senior_id": seed["senior_b"],
        "reason": "Ошибка маршрутизации: проблема АСУ",
    }
    result = b.post(path + "/transfer", json=payload)
    assert result.status_code == 200, result.text
    assert result.json()["assignee_id"] is None and result.json()["status"] == "new"
    assert login("engineer_a").get(path).status_code == 404
    detail = b.get(path).json()
    assert detail["events"][-1]["details"]["reason"] == payload["reason"]
    assert detail["events"][-1]["actor_id"] == seed["senior_b"]
    assert a.post(path + "/transfer", json=payload).status_code == 409
    assert len(a.get(path).json()["events"]) == 3


@pytest.mark.parametrize(
    "change",
    [{"reason": " "}, {"responsible_senior_id": "engineer_b"}, {"responsible_senior_id": "senior_a"}],
)
def test_invalid_transfer_does_not_mutate(login, seed, change):
    senior = login("senior_a")
    task = create(senior, seed["a"])
    payload = {
        "version": 1,
        "direction_id": seed["b"],
        "responsible_senior_id": seed["senior_b"],
        "reason": "Проверка направления",
    }
    payload.update({k: seed.get(v, v) for k, v in change.items()})
    assert senior.post(f"/api/tasks/{task['id']}/transfer", json=payload).status_code == 422
    assert senior.get(f"/api/tasks/{task['id']}").json()["version"] == 1


def test_lab_review_rework_and_completion(login, seed):
    senior, lab, reviewer = login("senior_a"), login("lab"), login("engineer_a")
    task = create(senior, seed["a"])
    path = f"/api/tasks/{task['id']}"
    payload = {"version": 1, "assignee_id": seed["lab"]}
    assert senior.post(path + "/assign", json=payload).status_code == 422
    payload["reviewer_id"] = seed["engineer_a"]
    task = senior.post(path + "/assign", json=payload).json()
    task = lab.post(path + "/status", json={"version": task["version"], "status": "in_progress"}).json()
    assert (
        lab.post(
            path + "/status", json={"version": task["version"], "status": "completed", "note": "Самопроверка"}
        ).status_code
        == 403
    )
    task = lab.post(
        path + "/status",
        json={"version": task["version"], "status": "awaiting_review", "note": "Проверены соединения"},
    ).json()
    task = reviewer.post(
        path + "/status", json={"version": task["version"], "status": "rework", "note": "Повторить измерение"}
    ).json()
    assert task["status"] == "rework"
    task = lab.post(path + "/status", json={"version": task["version"], "status": "in_progress"}).json()
    task = lab.post(
        path + "/status",
        json={"version": task["version"], "status": "awaiting_review", "note": "Измерения повторены"},
    ).json()
    response = reviewer.post(
        path + "/status", json={"version": task["version"], "status": "completed", "note": "Принято"}
    )
    assert response.status_code == 200 and response.json()["status"] == "completed"
    assert (
        senior.post(
            path + "/transfer",
            json={
                "version": response.json()["version"],
                "direction_id": seed["b"],
                "responsible_senior_id": seed["senior_b"],
                "reason": "Передача закрытой",
            },
        ).status_code
        == 409
    )


def test_concurrent_database_updates(login, seed):
    task = create(login("senior_a"), seed["a"])
    with SessionLocal() as first, SessionLocal() as second:
        one = first.get(Task, task["id"])
        two = second.get(Task, task["id"])
        one.location = "Первое изменение"
        first.commit()
        two.location = "Устаревшая запись"
        with pytest.raises(StaleDataError):
            second.commit()
    with SessionLocal() as db:
        assert db.get(Task, task["id"]).location == "Первое изменение"


def test_disable_revokes_sessions_and_invalid_recipient(login, seed):
    admin, senior, engineer = login("admin"), login("senior_a"), login("engineer_b")
    assert admin.post(f"/api/users/{seed['engineer_b']}/active", json={"active": False}).status_code == 200
    assert engineer.get("/api/tasks").status_code == 401
    admin.post(f"/api/users/{seed['senior_b']}/active", json={"active": False})
    task = create(senior, seed["a"])
    assert (
        senior.post(
            f"/api/tasks/{task['id']}/transfer",
            json={
                "version": 1,
                "direction_id": seed["b"],
                "responsible_senior_id": seed["senior_b"],
                "reason": "Новый ответственный",
            },
        ).status_code
        == 422
    )


def test_persistent_assignment_new_sessions(login, seed):
    senior = login("senior_a")
    task = create(senior, seed["a"])
    senior.post(f"/api/tasks/{task['id']}/assign", json={"version": 1, "assignee_id": seed["engineer_a"]})
    senior.post("/api/auth/logout", json={})
    assert senior.get("/api/tasks").status_code == 401
    assert login("engineer_a").get("/api/tasks").json()["items"][0]["assignee_id"] == seed["engineer_a"]
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(TaskEvent)) == 2


def test_password_spaces_are_preserved():
    value = "  password-with-spaces  "
    assert Login(username="someone", password=value).password == value
    assert UserCreate(username="someone", full_name="Someone", password=value, role="admin").password == value


def test_login_throttle(seed):
    with TestClient(app) as client:
        client.headers["Origin"] = "http://testserver"
        for _ in range(10):
            assert (
                client.post("/api/auth/login", json={"username": "missing", "password": "bad"}).status_code
                == 401
            )
        assert (
            client.post("/api/auth/login", json={"username": "missing", "password": "bad"}).status_code == 429
        )


def test_assigned_engineer_cannot_transfer_or_manage_users(login, seed):
    senior, engineer = login("senior_a"), login("engineer_a")
    task = create(senior, seed["a"])
    path = f"/api/tasks/{task['id']}"
    task = senior.post(path + "/assign", json={"version": 1, "assignee_id": seed["engineer_a"]}).json()
    assert engineer.get(path).status_code == 200
    assert (
        engineer.post(
            path + "/transfer",
            json={
                "version": task["version"],
                "direction_id": seed["b"],
                "responsible_senior_id": seed["senior_b"],
                "reason": "Попытка перенаправить",
            },
        ).status_code
        == 403
    )
    assert engineer.post("/api/directions", json={"name": "Новое направление"}).status_code == 403


def test_transfer_preserves_report_and_review_requirement(login, seed):
    senior, lab = login("senior_a"), login("lab")
    task = create(senior, seed["a"])
    path = f"/api/tasks/{task['id']}"
    task = senior.post(
        path + "/assign", json={"version": 1, "assignee_id": seed["lab"], "reviewer_id": seed["engineer_a"]}
    ).json()
    task = lab.post(path + "/status", json={"version": task["version"], "status": "in_progress"}).json()
    task = lab.post(
        path + "/status",
        json={"version": task["version"], "status": "awaiting_review", "note": "Сохранить измерения"},
    ).json()
    result = senior.post(
        path + "/transfer",
        json={
            "version": task["version"],
            "direction_id": seed["b"],
            "responsible_senior_id": seed["senior_b"],
            "reason": "Требуется другой специалист",
        },
    )
    assert result.status_code == 200
    assert result.json()["report"] == "Сохранить измерения"
    assert result.json()["requires_review"] is True
    assert result.json()["reviewer_id"] is None
    assert senior.get(path).json()["events"][-2]["details"]["note"] == "Сохранить измерения"


def test_self_review_is_rejected(login, seed):
    senior = login("senior_a")
    task = create(senior, seed["a"])
    response = senior.post(
        f"/api/tasks/{task['id']}/assign",
        json={"version": 1, "assignee_id": seed["engineer_a"], "reviewer_id": seed["engineer_a"]},
    )
    assert response.status_code == 422


def test_task_search_filters_title_location_and_escapes_wildcards(login, seed):
    senior = login("senior_a")
    for title, location in [
        ("Тест импорта Znuny 6", ""),
        ("Тест импорта Znuny 64", "Лаб 5"),
        ("100% нагрузка", ""),
    ]:
        body = {"title": title, "location": location, "direction_id": seed["a"]}
        assert senior.post("/api/tasks", json=body).status_code == 201

    def titles(q):
        return sorted(t["title"] for t in senior.get("/api/tasks", params={"q": q}).json()["items"])

    assert titles("Тест импорта Znuny 64") == ["Тест импорта Znuny 64"]
    assert titles("znuny 6") == ["Тест импорта Znuny 6", "Тест импорта Znuny 64"]
    assert titles("лаб 5") == ["Тест импорта Znuny 64"]
    assert titles("100%") == ["100% нагрузка"]
    assert titles("%") == ["100% нагрузка"]
