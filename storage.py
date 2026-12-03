"""SQLAlchemy persistence with explicit owner scoping for all personal records."""
from __future__ import annotations
import json
import os
import time
from typing import Any
from sqlalchemy import JSON, Column, Float, Integer, String, Text, create_engine, inspect, text
from sqlalchemy.orm import declarative_base, sessionmaker

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///interview_trainer.db")
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql+psycopg://", 1)
elif DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+psycopg://", 1)
connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
if DATABASE_URL.startswith(("postgresql://", "postgresql+")):
    # Supabase hosted PostgreSQL connections should use TLS in production.
    connect_args["sslmode"] = os.getenv("DATABASE_SSLMODE", "require")
engine = create_engine(DATABASE_URL, pool_pre_ping=True, connect_args=connect_args)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
Base = declarative_base()
_initialized = False

class User(Base):
    __tablename__ = "users"
    id = Column(String(36), primary_key=True)
    email = Column(String(254), unique=True, index=True, nullable=False)
    password_hash = Column(String(256), nullable=False)
    created_at = Column(Float, nullable=False, default=time.time)

class AptitudeAttempt(Base):
    __tablename__ = "aptitude_attempts"
    id = Column(Integer, primary_key=True)
    owner_id = Column(String(36), index=True, nullable=False)
    session_id = Column(String(128), index=True, nullable=False)
    company = Column(String(80), nullable=False)
    category = Column(String(100), nullable=False)
    score = Column(Integer, nullable=False)
    weak_topics = Column(JSON, nullable=False, default=list)
    result_json = Column(Text, nullable=False)
    created_at = Column(Float, nullable=False, default=time.time)

class VideoInterview(Base):
    __tablename__ = "video_interviews"
    id = Column(Integer, primary_key=True)
    owner_id = Column(String(36), index=True, nullable=False)
    session_id = Column(String(128), index=True, nullable=False)
    setup_json = Column(Text, nullable=False)
    result_json = Column(Text, nullable=True)
    recording_path = Column(String(512), nullable=True)
    created_at = Column(Float, nullable=False, default=time.time)
    deleted_at = Column(Float, nullable=True)


def init_db() -> None:
    global _initialized
    if _initialized:
        return
    Base.metadata.create_all(engine)
    # create_all doesn't add columns to pre-existing deployments. Add the new
    # ownership columns conservatively; legacy unowned rows remain inaccessible.
    inspector = inspect(engine)
    for table in ("aptitude_attempts", "video_interviews"):
        if table in inspector.get_table_names() and "owner_id" not in {c["name"] for c in inspector.get_columns(table)}:
            with engine.begin() as conn:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN owner_id VARCHAR(36)"))
                conn.execute(text(f"CREATE INDEX IF NOT EXISTS ix_{table}_owner_id ON {table} (owner_id)"))
    _initialized = True


def check_database_connection(require_postgres: bool = False) -> None:
    if require_postgres and not DATABASE_URL.startswith(("postgresql://", "postgresql+")):
        raise RuntimeError("Production DATABASE_URL must point to PostgreSQL.")
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        init_db()
    except Exception as exc:
        raise RuntimeError("Database connection or schema initialization failed.") from exc


def create_user(user_id: str, email: str, password_hash: str) -> User:
    init_db()
    with SessionLocal() as db:
        row = User(id=user_id, email=email.strip().lower(), password_hash=password_hash)
        db.add(row)
        db.commit()
        db.refresh(row)
        return row


def get_user_by_email(email: str) -> User | None:
    init_db()
    with SessionLocal() as db:
        return db.query(User).filter_by(email=email.strip().lower()).first()


def get_user(user_id: str) -> User | None:
    init_db()
    with SessionLocal() as db:
        return db.get(User, user_id)


def save_aptitude_attempt(owner_id: str, session_id: str, state: dict[str, Any], result: dict[str, Any]) -> None:
    init_db()
    with SessionLocal() as db:
        db.add(AptitudeAttempt(owner_id=owner_id, session_id=session_id,
            company=state.get("company", "Practice simulation"), category=state.get("category", "All"),
            score=result.get("score", 0), weak_topics=result.get("weak_topics", []),
            result_json=json.dumps(result)))
        db.commit()


def list_aptitude_attempts(owner_id: str, limit: int = 20) -> list[dict[str, Any]]:
    init_db()
    with SessionLocal() as db:
        rows = db.query(AptitudeAttempt).filter_by(owner_id=owner_id).order_by(AptitudeAttempt.created_at.desc()).limit(limit).all()
        return [{"score": r.score, "company": r.company, "category": r.category,
                 "weak_topics": r.weak_topics or [], "created_at": r.created_at} for r in rows]


def create_video_interview(owner_id: str, session_id: str, setup: dict[str, Any], state: dict[str, Any]) -> int:
    init_db()
    with SessionLocal() as db:
        row = VideoInterview(owner_id=owner_id, session_id=session_id,
            setup_json=json.dumps(setup), result_json=json.dumps(state))
        db.add(row)
        db.commit()
        db.refresh(row)
        return row.id


def update_video_interview(owner_id: str, session_id: str, state: dict[str, Any] | None = None,
                           recording_path: str | None = None, clear_recording: bool = False) -> bool:
    init_db()
    with SessionLocal() as db:
        row = db.query(VideoInterview).filter_by(owner_id=owner_id, session_id=session_id, deleted_at=None).first()
        if not row:
            return False
        if state is not None:
            row.result_json = json.dumps(state)
        if recording_path is not None:
            row.recording_path = recording_path
        if clear_recording:
            row.recording_path = None
        db.commit()
        return True


def get_video_interview(owner_id: str, session_id: str) -> VideoInterview | None:
    init_db()
    with SessionLocal() as db:
        return db.query(VideoInterview).filter_by(owner_id=owner_id, session_id=session_id, deleted_at=None).first()


def list_video_interviews(owner_id: str, limit: int = 50) -> list[VideoInterview]:
    init_db()
    with SessionLocal() as db:
        rows = db.query(VideoInterview).filter_by(owner_id=owner_id, deleted_at=None).order_by(VideoInterview.created_at.desc()).limit(limit).all()
        # Return detached copies since the session is closed on return.
        for row in rows:
            db.expunge(row)
        return rows


def delete_video_recording(owner_id: str, session_id: str) -> str | None:
    init_db()
    with SessionLocal() as db:
        row = db.query(VideoInterview).filter_by(owner_id=owner_id, session_id=session_id, deleted_at=None).first()
        if not row or not row.recording_path:
            return None
        path = row.recording_path
        row.recording_path = None
        db.commit()
        return path


def delete_video_interview(owner_id: str, session_id: str) -> str | None:
    init_db()
    with SessionLocal() as db:
        row = db.query(VideoInterview).filter_by(owner_id=owner_id, session_id=session_id, deleted_at=None).first()
        if not row:
            return None
        path = row.recording_path
        row.recording_path = None
        row.deleted_at = time.time()
        db.commit()
        return path
