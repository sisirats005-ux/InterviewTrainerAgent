"""Per-account analytics persistence and aggregation."""
from __future__ import annotations
import json, logging, os, re, time
from typing import Any
from object_storage import (
    PersistentStorageError,
    configured as object_storage_configured,
    get as object_storage_get,
    production_environment,
    put as object_storage_put,
    uri_for_key,
)
logger = logging.getLogger("InterviewTrainer.Analytics")


def _owner_id(owner_id: str) -> str:
    owner = str(owner_id or "")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", owner):
        raise ValueError("A valid owner is required for analytics")
    return owner


def _object_key(owner_id: str) -> str:
    return f"users/{_owner_id(owner_id)}/analytics.json"


def _path(owner_id: str) -> str:
    safe = _owner_id(owner_id)
    root = os.path.abspath(os.getenv("UPLOAD_DIR", os.path.join(os.path.dirname(__file__), "uploads")))
    path = os.path.abspath(os.path.join(root, "users", safe, "analytics.json"))
    if os.path.commonpath((os.path.join(root, "users"), path)) != os.path.join(root, "users"):
        raise ValueError("Invalid analytics owner")
    return path


def _load(owner_id: str) -> dict[str, Any]:
    key = _object_key(owner_id)
    if object_storage_configured():
        try:
            data, _ = object_storage_get(uri_for_key(key))
            return json.loads(data.decode("utf-8"))
        except FileNotFoundError:
            return {"sessions": [], "summary": {}}
        except PersistentStorageError:
            logger.exception("Could not load persistent analytics data.")
            raise
        except Exception as exc:
            logger.exception("Could not parse persistent analytics data.")
            raise PersistentStorageError("Persistent analytics data could not be loaded.") from exc

    if production_environment():
        raise PersistentStorageError(
            "Private object storage is not configured; analytics will not use ephemeral disk."
        )

    path = _path(owner_id)
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {"sessions": [], "summary": {}}
    except Exception as exc:
        logger.exception("Failed to load local analytics data.")
        raise PersistentStorageError("Analytics data could not be loaded.") from exc


def _save(owner_id: str, store: dict[str, Any]) -> None:
    key = _object_key(owner_id)
    payload = json.dumps(store, indent=2, ensure_ascii=False).encode("utf-8")
    if object_storage_configured():
        try:
            object_storage_put(key, payload, "application/json")
            return
        except PersistentStorageError:
            logger.exception("Could not save persistent analytics data.")
            raise
        except Exception as exc:
            logger.exception("Could not save persistent analytics data.")
            raise PersistentStorageError("Persistent analytics data could not be saved.") from exc

    if production_environment():
        raise PersistentStorageError(
            "Private object storage is not configured; analytics will not use ephemeral disk."
        )

    path = _path(owner_id)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        temp = path + ".tmp"
        with open(temp, "w", encoding="utf-8") as f:
            f.write(payload.decode("utf-8"))
        os.replace(temp, path)
    except Exception as exc:
        logger.exception("Failed to save local analytics data.")
        raise PersistentStorageError("Analytics data could not be saved.") from exc


def record_session(session_id: str, candidate_name: str, job_role: str, company: str,
                   ats_score: int, readiness_score: int, mock_avg_score: int | None,
                   strong_skills: list[str], missing_skills: list[str],
                   category_scores: dict[str, int], owner_id: str = "") -> None:
    store = _load(owner_id)
    entry = {"session_id": session_id, "timestamp": time.time(), "candidate_name": candidate_name,
             "job_role": job_role, "company": company, "ats_score": ats_score,
             "readiness_score": readiness_score, "mock_avg_score": mock_avg_score,
             "strong_skills": strong_skills, "missing_skills": missing_skills,
             "category_scores": category_scores}
    store.setdefault("sessions", []).append(entry)
    store["summary"] = _compute_summary(store["sessions"])
    _save(owner_id, store)


def get_dashboard_data(owner_id: str) -> dict[str, Any]:
    sessions: list[dict[str, Any]] = _load(owner_id).get("sessions", [])
    if not sessions:
        return _empty_dashboard()
    recent = sorted(sessions, key=lambda s: s.get("timestamp", 0), reverse=True)[:5]
    trend = [s["readiness_score"] for s in sorted(sessions, key=lambda s: s.get("timestamp", 0))[-10:]]
    strong: dict[str, int] = {}; weak: dict[str, int] = {}; categories: dict[str, list[int]] = {}
    for item in sessions:
        for skill in item.get("strong_skills", []): strong[skill] = strong.get(skill, 0) + 1
        for skill in item.get("missing_skills", []): weak[skill] = weak.get(skill, 0) + 1
        for name, value in item.get("category_scores", {}).items(): categories.setdefault(name, []).append(value)
    ats = [s["ats_score"] for s in sessions if s.get("ats_score")]
    readiness = [s["readiness_score"] for s in sessions if s.get("readiness_score")]
    mock = [s["mock_avg_score"] for s in sessions if s.get("mock_avg_score") is not None]
    return {"total_sessions": len(sessions), "avg_ats_score": round(sum(ats)/len(ats), 1) if ats else 0,
            "avg_readiness_score": round(sum(readiness)/len(readiness), 1) if readiness else 0,
            "avg_mock_score": round(sum(mock)/len(mock), 1) if mock else 0,
            "top_strong_skills": sorted(strong, key=lambda x: -strong[x])[:6],
            "top_weak_skills": sorted(weak, key=lambda x: -weak[x])[:6],
            "recent_sessions": recent, "readiness_trend": trend,
            "category_averages": {k: int(sum(v)/len(v)) for k, v in categories.items()}}


def _empty_dashboard() -> dict[str, Any]:
    return {"total_sessions": 0, "avg_ats_score": 0, "avg_readiness_score": 0,
            "avg_mock_score": 0, "top_strong_skills": [], "top_weak_skills": [],
            "recent_sessions": [], "readiness_trend": [], "category_averages": {}}


def _compute_summary(sessions: list[dict[str, Any]]) -> dict[str, Any]:
    ats = [s["ats_score"] for s in sessions if s.get("ats_score")]
    readiness = [s["readiness_score"] for s in sessions if s.get("readiness_score")]
    return {"total": len(sessions), "avg_ats": round(sum(ats)/len(ats), 1) if ats else 0,
            "avg_readiness": round(sum(readiness)/len(readiness), 1) if readiness else 0}
