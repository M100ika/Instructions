"""Explicit test-only bootstrap. Refuses all databases except ets_test."""

from sqlalchemy import select

from app.db import SessionLocal, engine
from app.models import User
from app.security import passwords

assert engine.url.database == "ets_test", "Only an isolated ets_test database is allowed"
with SessionLocal() as db:
    user = db.scalar(select(User).where(User.username == "e2e_admin"))
    if not user:
        db.add(
            User(
                username="e2e_admin",
                full_name="Тестовый администратор",
                role="admin",
                password_hash=passwords.hash("browser-tests-only-2026"),
            )
        )
        db.commit()
print("Browser test administrator ready")
