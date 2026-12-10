"""Emergency calls: on-duty routing, escalation, idempotent acceptance, Telegram button."""

from datetime import timedelta

from sqlalchemy import select
from test_telegram import bot  # noqa: F401 -- fixture

from app import calls, outbox
from app.config import settings
from app.db import SessionLocal
from app.models import Direction, DutyCall, DutyShift, IntegrationCommand, Task, TaskEvent, TelegramLink, now


def duty(seed, user, kind="primary", direction="a"):
    with SessionLocal() as db:
        db.add(
            DutyShift(
                direction_id=seed[direction],
                user_id=seed[user],
                kind=kind,
                starts_at=now() - timedelta(hours=1),
                ends_at=now() + timedelta(hours=3),
                created_by=seed["senior_a"],
            )
        )
        db.commit()


def emergency(client, seed, direction="a", senior="senior_a", kind="emergency"):
    body = {"title": "Утечка в лаборатории", "kind": kind, "direction_id": seed[direction]}
    if senior:
        body["responsible_senior_id"] = seed[senior]
    result = client.post("/api/tasks", json=body)
    assert result.status_code == 201, result.text
    return result.json()["id"]


def chain(task_id):
    with SessionLocal() as db:
        return [
            (c.level, c.user_id, c.status)
            for c in db.scalars(select(DutyCall).where(DutyCall.task_id == task_id).order_by(DutyCall.id))
        ]


def actions(task_id):
    with SessionLocal() as db:
        return [
            e.action
            for e in db.scalars(select(TaskEvent).where(TaskEvent.task_id == task_id).order_by(TaskEvent.id))
        ]


def expire(task_id):
    with SessionLocal() as db:
        for call in db.scalars(
            select(DutyCall).where(DutyCall.task_id == task_id, DutyCall.status == "calling")
        ):
            call.deadline = now() - timedelta(seconds=1)
        db.commit()
    calls.escalate_due()


def test_emergency_calls_on_duty_and_acceptance_is_idempotent(login, seed):
    duty(seed, "engineer_a")
    senior, engineer = login("senior_a"), login("engineer_a")
    task_id = emergency(senior, seed)
    assert chain(task_id) == [(0, seed["engineer_a"], "calling")]
    [mine] = engineer.get("/api/duty/calls/mine").json()
    assert mine["task_id"] == task_id and mine["can_accept"] is True
    # The called employee sees the task before accepting, others do not.
    assert engineer.get(f"/api/tasks/{task_id}").status_code == 200
    assert login("engineer_b").get(f"/api/tasks/{task_id}").status_code == 404
    assert login("senior_b").post(f"/api/duty/calls/{mine['id']}/accept").status_code == 403
    accepted = engineer.post(f"/api/duty/calls/{mine['id']}/accept")
    assert accepted.status_code == 200 and accepted.json()["status"] == "accepted"
    again = engineer.post(f"/api/duty/calls/{mine['id']}/accept")
    assert again.status_code == 200
    with SessionLocal() as db:
        task = db.get(Task, task_id)
        assert (task.assignee_id, task.status) == (seed["engineer_a"], "assigned")
    assert actions(task_id).count("duty_call_accepted") == 1
    assert engineer.get("/api/duty/calls/mine").json() == []


def test_unanswered_calls_escalate_to_backup_then_senior(login, seed):
    duty(seed, "engineer_a")
    duty(seed, "senior_a", kind="backup")
    task_id = emergency(login("senior_a"), seed, senior=None)
    expire(task_id)
    assert chain(task_id)[-2:] == [(0, seed["engineer_a"], "expired"), (1, seed["senior_a"], "calling")]
    expire(task_id)
    assert chain(task_id)[-1] == (2, seed["senior_a"], "calling")
    expire(task_id)
    assert chain(task_id)[-1] == (2, seed["senior_a"], "expired")
    assert actions(task_id)[-1] == "duty_call_nobody"


def test_empty_levels_are_skipped_and_nobody_is_visible(login, seed):
    task_id = emergency(login("senior_a"), seed)
    assert chain(task_id) == [(2, seed["senior_a"], "calling")]
    assert actions(task_id).count("duty_call_skipped") == 2
    with SessionLocal() as db:
        empty = Direction(name="Без сотрудников")
        db.add(empty)
        db.commit()
        seed["empty"] = empty.id
    admin = login("admin")
    lonely = emergency(admin, seed, direction="empty", senior=None)
    assert chain(lonely) == [] and actions(lonely)[-1] == "duty_call_nobody"
    card = admin.get(f"/api/tasks/{lonely}").json()
    assert card["calls"] == [] and card["can_call"] is True


def test_manual_call_cancel_and_existing_assignee(login, seed):
    duty(seed, "senior_a")
    senior, engineer = login("senior_a"), login("engineer_a")
    task_id = emergency(senior, seed, kind="repair")
    assert chain(task_id) == [], "only emergencies call automatically"
    senior.post(f"/api/tasks/{task_id}/assign", json={"version": 1, "assignee_id": seed["engineer_a"]})
    call = senior.post(f"/api/tasks/{task_id}/call-duty")
    assert call.status_code == 201 and call.json()["user_id"] == seed["senior_a"]
    assert senior.post(f"/api/tasks/{task_id}/call-duty").status_code == 409
    assert engineer.post(f"/api/duty/calls/{call.json()['id']}/cancel").status_code == 403
    senior.post(f"/api/duty/calls/{call.json()['id']}/accept")
    with SessionLocal() as db:
        # Accepting never overrides someone already assigned.
        assert db.get(Task, task_id).assignee_id == seed["engineer_a"]
    second = senior.post(f"/api/tasks/{task_id}/call-duty").json()
    assert senior.post(f"/api/duty/calls/{second['id']}/cancel").json()["status"] == "cancelled"
    assert senior.post(f"/api/duty/calls/{second['id']}/accept").status_code == 409


def test_auto_call_can_be_switched_off(login, seed, monkeypatch):
    duty(seed, "engineer_a")
    monkeypatch.setattr(settings(), "duty_auto_call", False)
    task_id = emergency(login("senior_a"), seed)
    assert chain(task_id) == []


def test_telegram_button_accepts_the_call_once(login, seed, bot):  # noqa: F811
    duty(seed, "engineer_a")
    with SessionLocal() as db:
        db.add(TelegramLink(user_id=seed["engineer_a"], chat_id=555))
        db.commit()
    task_id = emergency(login("senior_a"), seed)
    outbox.process_outbox(budget=30, telegram=(bot.config, bot.factory))
    [message] = bot.sent
    button = message["reply_markup"]["inline_keyboard"][0][0]
    assert message["chat_id"] == 555 and button["text"] == "Принять вызов"
    with SessionLocal() as db:
        assert db.scalar(select(IntegrationCommand.status)) == "succeeded"

    def press(update_id, chat_id):
        bot.updates.append(
            {
                "update_id": update_id,
                "callback_query": {
                    "id": f"cb{update_id}",
                    "from": {"id": chat_id},
                    "message": {"chat": {"id": chat_id, "type": "private"}},
                    "data": button["callback_data"],
                },
            }
        )

    press(300, 555)
    press(301, 555)
    press(302, 777)
    bot.poller.poll_once()
    answers = [m["text"] for m in bot.sent if "callback_query_id" in m]
    assert answers == ["Вызов принят", "Вы уже приняли этот вызов", "Чат не подключён к кабинету"]
    with SessionLocal() as db:
        assert db.get(Task, task_id).assignee_id == seed["engineer_a"]
        accepted = db.scalar(select(TaskEvent).where(TaskEvent.action == "duty_call_accepted"))
        assert accepted.details["via"] == "telegram"
