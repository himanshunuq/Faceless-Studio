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
            ("hook_line", "TEXT NOT NULL DEFAULT ''"),
            ("seekh", "TEXT NOT NULL DEFAULT ''"),
            ("target_duration_seconds", "INTEGER NOT NULL DEFAULT 60"),
            ("audio_mode", "VARCHAR(30) NOT NULL DEFAULT 'narrator'"),
            ("input_mode", "VARCHAR(30) NOT NULL DEFAULT 'topic'"),
            ("content_type", "VARCHAR(40) NOT NULL DEFAULT 'moral_story'"),
            ("approved_script_version_id", "VARCHAR(64) NOT NULL DEFAULT ''"),
            ("script_draft_id", "INTEGER"),
            ("production_bible_json", "TEXT NOT NULL DEFAULT ''"),
            ("script_quality_report_json", "TEXT NOT NULL DEFAULT ''"),
            ("audio_plan_json", "TEXT NOT NULL DEFAULT ''"),
        ],
        "orchestration_jobs": [
            ("audio_mode", "VARCHAR(30) NOT NULL DEFAULT 'narrator'"),
            ("input_mode", "VARCHAR(30) NOT NULL DEFAULT 'topic'"),
            ("content_type", "VARCHAR(40) NOT NULL DEFAULT 'moral_story'"),
            ("approved_script_version_id", "VARCHAR(64) NOT NULL DEFAULT ''"),
            ("script_draft_id", "INTEGER"),
        ],
        "scenes": [
            ("dialogues_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("character_description", "TEXT NOT NULL DEFAULT ''"),
            ("character_actions", "TEXT NOT NULL DEFAULT ''"),
            ("camera_angle", "VARCHAR(120) NOT NULL DEFAULT ''"),
            ("lighting_environment", "VARCHAR(200) NOT NULL DEFAULT ''"),
            ("visual_style", "VARCHAR(200) NOT NULL DEFAULT ''"),
            ("phase", "VARCHAR(30) NOT NULL DEFAULT 'hook'"),
            ("dialogue_hindi", "TEXT NOT NULL DEFAULT ''"),
            ("speaker", "VARCHAR(120) NOT NULL DEFAULT 'narrator'"),
            ("emotion", "VARCHAR(80) NOT NULL DEFAULT 'curious'"),
            ("sound_effect", "VARCHAR(120) NOT NULL DEFAULT ''"),
            ("audio_path", "TEXT NOT NULL DEFAULT ''"),
            ("audio_status", "VARCHAR(30) NOT NULL DEFAULT 'pending'"),
        ],
        "export_jobs": [
            ("openshot_project_path", "VARCHAR(500) NOT NULL DEFAULT ''"),
            ("verified_duration_seconds", "REAL NOT NULL DEFAULT 0"),
            ("verified_resolution", "VARCHAR(30) NOT NULL DEFAULT ''"),
            ("has_audio_stream", "BOOLEAN NOT NULL DEFAULT 0"),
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
