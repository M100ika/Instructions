from fastapi import HTTPException
from sqlalchemy import or_, select

from .models import Direction, DutyCall, Task, TaskEvent, User


def directions(user):
    return {item.id for item in user.directions}


def visibility(user):
    if user.role in {"admin", "senior"}:
        return True
    # An employee called for an emergency must see the task to decide on the call.
    called = select(DutyCall.task_id).where(DutyCall.user_id == user.id)
    return or_(Task.assignee_id == user.id, Task.reviewer_id == user.id, Task.id.in_(called))


def manager(user, task):
    return user.role == "admin" or (user.role == "senior" and task.direction_id in directions(user))


def require_manager(user, task):
    if not manager(user, task):
        raise HTTPException(403, "Управление доступно старшему этого направления")


def get_task(db, user, task_id):
    task = db.scalar(select(Task).where(Task.id == task_id, visibility(user)))
    if not task:
        raise HTTPException(404, "Задача не найдена")
    return task


def check_version(task, version):
    if task.version != version:
        raise HTTPException(409, "Задачу уже изменили. Обновите карточку и повторите действие")


def check_open(task):
    if task.status in {"completed", "rejected"}:
        raise HTTPException(409, "Завершённую задачу нельзя переназначить")


def member(db, user_id, direction_id, roles):
    user = db.get(User, user_id)
    if not user or not user.active or user.role not in roles or direction_id not in directions(user):
        raise HTTPException(422, "Сотрудник должен быть активен и состоять в выбранном направлении")
    return user


def direction(db, direction_id):
    if not db.get(Direction, direction_id):
        raise HTTPException(422, "Направление не найдено")


def record(db, user, task, action, details):
    db.flush()
    db.add(TaskEvent(task_id=task.id, actor_id=user.id, action=action, details=details))


def assign(db, user, task, data):
    require_manager(user, task)
    check_version(task, data.version)
    check_open(task)
    if task.status not in {"new", "assigned"} and not data.reason:
        raise HTTPException(422, "Для переназначения начатой работы укажите причину")
    assignee = member(db, data.assignee_id, task.direction_id, {"senior", "engineer", "technician", "lab"})
    needs_review = task.requires_review or assignee.role == "lab"
    if needs_review and not data.reviewer_id:
        raise HTTPException(422, "Назначьте контролирующего инженера")
    if data.reviewer_id:
        member(db, data.reviewer_id, task.direction_id, {"senior", "engineer"})
        if data.reviewer_id == data.assignee_id:
            raise HTTPException(422, "Самопроверка запрещена")
    before = {"assignee_id": task.assignee_id, "reviewer_id": task.reviewer_id, "status": task.status}
    task.assignee_id = data.assignee_id
    task.reviewer_id = data.reviewer_id
    task.requires_review = needs_review or bool(data.reviewer_id)
    task.status = "assigned"
    # Touch version even if the same people were selected.
    task.version += 1
    record(
        db,
        user,
        task,
        "assigned",
        {
            "before": before,
            "assignee_id": task.assignee_id,
            "reviewer_id": task.reviewer_id,
            "reason": data.reason,
        },
    )


def transfer(db, user, task, data):
    if user.role not in {"admin", "senior"}:
        raise HTTPException(403, "Передача доступна старшему инженеру")
    check_version(task, data.version)
    check_open(task)
    direction(db, data.direction_id)
    member(db, data.responsible_senior_id, data.direction_id, {"senior"})
    if task.direction_id == data.direction_id and task.responsible_senior_id == data.responsible_senior_id:
        raise HTTPException(422, "Выберите другое направление или другого старшего")
    before = {
        "direction_id": task.direction_id,
        "responsible_senior_id": task.responsible_senior_id,
        "assignee_id": task.assignee_id,
        "reviewer_id": task.reviewer_id,
        "status": task.status,
    }
    task.direction_id = data.direction_id
    task.responsible_senior_id = data.responsible_senior_id
    task.assignee_id = None
    task.reviewer_id = None
    task.status = "new"
    record(
        db,
        user,
        task,
        "transferred",
        {
            "before": before,
            "direction_id": task.direction_id,
            "responsible_senior_id": task.responsible_senior_id,
            "reason": data.reason,
        },
    )


def actions(user, task):
    result = []
    if task.assignee_id == user.id:
        if task.status in {"assigned", "rework"}:
            result.append("in_progress")
        if task.status == "in_progress":
            result.append("awaiting_review" if task.requires_review else "completed")
    if task.reviewer_id == user.id and task.assignee_id != user.id and task.status == "awaiting_review":
        result.extend(["completed", "rework"])
    if manager(user, task) and task.status not in {"completed", "rejected"}:
        result.append("rejected")
    return result


def transition(db, user, task, data):
    check_version(task, data.version)
    if data.status not in actions(user, task):
        raise HTTPException(403, "Этот переход недоступен для вашей роли или текущего статуса")
    if data.status in {"completed", "awaiting_review", "rework", "rejected"} and not data.note:
        raise HTTPException(422, "Добавьте отчёт или обоснование решения")
    if data.status == "awaiting_review":
        member(db, task.reviewer_id, task.direction_id, {"senior", "engineer"})
    # Handing in the work (not a reviewer's acceptance) requires the checklist to be complete.
    if data.status in {"awaiting_review", "completed"} and task.status == "in_progress":
        from .maintenance import missing_required

        if missing := missing_required(db, task.id):
            raise HTTPException(422, f"Отметьте обязательные пункты чек-листа (осталось: {missing})")
    before = task.status
    if before == "in_progress" and data.status in {"completed", "awaiting_review"}:
        task.report = data.note
    task.status = data.status
    record(db, user, task, "status_changed", {"from": before, "to": task.status, "note": data.note})


def user_json(user):
    return {
        "id": user.id,
        "username": user.username,
        "full_name": user.full_name,
        "role": user.role,
        "active": user.active,
        "direction_ids": sorted(directions(user)),
    }


def task_json(task, user):
    fields = [
        "id",
        "title",
        "description",
        "location",
        "kind",
        "status",
        "direction_id",
        "responsible_senior_id",
        "assignee_id",
        "reviewer_id",
        "requires_review",
        "report",
        "created_at",
        "updated_at",
        "version",
        "external_ticket_id",
        "asset_id",
        "due_at",
    ]
    result = {key: getattr(task, key) for key in fields}
    result["capabilities"] = {
        "assign": manager(user, task) and task.status not in {"completed", "rejected"},
        "transfer": user.role in {"admin", "senior"} and task.status not in {"completed", "rejected"},
        "transitions": actions(user, task),
    }
    return result
