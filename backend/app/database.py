from collections.abc import Generator
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, declarative_base, sessionmaker

from app.config import settings

connect_args = {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}

engine = create_engine(
    settings.database_url,
    connect_args=connect_args,
    future=True,
)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, future=True)
Base = declarative_base()


def get_db() -> Generator[Session, None, None]:
    """Provide a transactional database session per request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def ensure_schema_migrations(target_engine: Engine) -> None:
    """Safely add Phase 2+ columns to existing SQLite tables if missing."""
    migrations = {
        "projects": [
            ("tags", "TEXT NOT NULL DEFAULT ''"),
            ("story_handoff_json", "TEXT NOT NULL DEFAULT ''"),
            ("qc_report_json", "TEXT NOT NULL DEFAULT ''"),
        ],
        "scenes": [
            ("dialogues_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("character_description", "TEXT NOT NULL DEFAULT ''"),
            ("character_actions", "TEXT NOT NULL DEFAULT ''"),
            ("camera_angle", "VARCHAR(120) NOT NULL DEFAULT ''"),
            ("lighting_environment", "VARCHAR(200) NOT NULL DEFAULT ''"),
            ("visual_style", "VARCHAR(200) NOT NULL DEFAULT ''"),
        ],
    }
    with target_engine.begin() as conn:
        for table, columns in migrations.items():
            existing_cols = {
                row[1] for row in conn.execute(text(f"PRAGMA table_info({table})")).fetchall()
            }
            for col_name, col_def in columns:
                if col_name not in existing_cols:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_def}"))
