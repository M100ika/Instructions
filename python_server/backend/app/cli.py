"""Local administrative commands; never print credentials."""

import argparse
import getpass

from sqlalchemy import delete, select

from .db import SessionLocal
from .models import AuditEvent, AuthSession, User
from .security import passwords


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["create-admin", "reset-password"])
    parser.add_argument("username")
    parser.add_argument("--name", default="Администратор ИТС")
    args = parser.parse_args()
    username = args.username.lower().strip()
    if not username or any(c not in "abcdefghijklmnopqrstuvwxyz0123456789_.@-" for c in username):
        parser.error("Недопустимый логин")
    password = getpass.getpass("Пароль (не менее 12 символов): ")
    if len(password) < 12 or password != getpass.getpass("Повторите пароль: "):
        parser.error("Пароли не совпадают или слишком короткие")
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == username))
        if args.command == "create-admin":
            if user:
                parser.error("Логин уже существует")
            user = User(
                username=username, full_name=args.name, role="admin", password_hash=passwords.hash(password)
            )
            db.add(user)
            db.flush()
        else:
            if not user:
                parser.error("Сотрудник не найден")
            user.password_hash = passwords.hash(password)
            db.execute(delete(AuthSession).where(AuthSession.user_id == user.id))
        db.add(
            AuditEvent(
                actor_id=user.id,
                action="local_" + args.command.replace("-", "_"),
                entity_id=user.id,
                details={"source": "server_cli"},
            )
        )
        db.commit()
    print("Готово")


if __name__ == "__main__":
    main()
