from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

from .config import settings
from .database import Base, engine
from .models import User
from .security import hash_password


def bootstrap_database() -> None:
    Base.metadata.create_all(bind=engine)
    _ensure_sqlite_columns()
    with Session(engine) as db:
        user = db.query(User).filter(User.username == settings.default_admin_username).first()
        if user:
            return
        db.add(
            User(
                username=settings.default_admin_username,
                password_hash=hash_password(settings.default_admin_password),
                role="admin",
                is_active=1,
            )
        )
        db.commit()


def _ensure_sqlite_columns() -> None:
    inspector = inspect(engine)
    if "users" in inspector.get_table_names():
        _add_column_if_missing("users", "role", "VARCHAR(40) DEFAULT 'admin'")
        _add_column_if_missing("users", "is_active", "INTEGER DEFAULT 1")
    if "projects" in inspector.get_table_names():
        _add_column_if_missing("projects", "owner_id", "INTEGER")
        _add_column_if_missing("projects", "crs", "VARCHAR(80) DEFAULT 'WGS84 UTM'")
        _add_column_if_missing("projects", "resolution", "VARCHAR(40) DEFAULT 'medium'")
        _add_column_if_missing("projects", "quality_preset", "VARCHAR(40) DEFAULT 'standard'")
    if "tasks" in inspector.get_table_names():
        _add_column_if_missing("tasks", "pipeline", "VARCHAR(60) DEFAULT ''")
        _add_column_if_missing("tasks", "config_json", "TEXT DEFAULT ''")


def _add_column_if_missing(table: str, column: str, ddl: str) -> None:
    inspector = inspect(engine)
    columns = {item["name"] for item in inspector.get_columns(table)}
    if column in columns:
        return
    with engine.begin() as conn:
        conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}"))
