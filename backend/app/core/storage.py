import asyncio
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.core.config import settings

_jobs: dict[str, dict[str, Any]] = {}
_lock = asyncio.Lock()


def public_job(job: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in job.items() if key not in {"file_path", "dubbed_video_path"}}


async def add_job(job: dict[str, Any]) -> None:
    async with _lock:
        _jobs[job["id"]] = job


async def get_job(job_id: str) -> dict[str, Any] | None:
    async with _lock:
        return _jobs.get(job_id)


async def list_jobs() -> list[dict[str, Any]]:
    async with _lock:
        return sorted(_jobs.values(), key=lambda job: job["created_at"], reverse=True)


async def remove_job(job_id: str) -> dict[str, Any] | None:
    async with _lock:
        job = _jobs.get(job_id)
        if job is None or job.get("status") == "processing" or job.get("dub_status") == "processing":
            return None
        return _jobs.pop(job_id)


async def update_segments(job_id: str, segments: list[dict[str, Any]]) -> dict[str, Any] | None:
    async with _lock:
        job = _jobs.get(job_id)
        if job is None:
            return None
        job["segments"] = segments
        if job.get("dub_status") == "completed":
            job["dub_status"] = "stale"
        return job


async def update_job(job_id: str, **changes: Any) -> dict[str, Any] | None:
    async with _lock:
        job = _jobs.get(job_id)
        if job is None:
            return None
        job.update(changes)
        return job


async def cleanup_expired() -> int:
    cutoff = datetime.now(timezone.utc).timestamp() - settings.retention_hours * 3600
    removed: list[dict[str, Any]] = []
    async with _lock:
        for job_id, job in list(_jobs.items()):
            created = datetime.fromisoformat(job["created_at"]).timestamp()
            if job.get("status") != "processing" and job.get("dub_status") != "processing" and created < cutoff:
                removed.append(_jobs.pop(job_id))
        protected_paths = {Path(job["file_path"]).resolve() for job in _jobs.values() if job.get("status") == "processing" or job.get("dub_status") == "processing"}
        protected_ids = {job["id"] for job in _jobs.values() if job.get("status") == "processing" or job.get("dub_status") == "processing"}
    for job in removed:
        path = Path(job["file_path"])
        path.unlink(missing_ok=True)
        shutil.rmtree(settings.temp_dir / "dubbing" / job["id"], ignore_errors=True)

    # Remove abandoned uploads left behind by a server restart, when in-memory
    # metadata is gone. Active processing files are protected above.
    upload_dir = settings.temp_dir / "uploads"
    orphan_count = 0
    if upload_dir.exists():
        for path in upload_dir.iterdir():
            if path.is_file() and path.resolve() not in protected_paths:
                try:
                    if path.stat().st_mtime < cutoff:
                        path.unlink(missing_ok=True)
                        orphan_count += 1
                except FileNotFoundError:
                    pass
    audio_dir = settings.temp_dir / "audio"
    if audio_dir.exists():
        for path in audio_dir.iterdir():
            if path.is_dir() and path.name not in protected_ids:
                try:
                    if path.stat().st_mtime < cutoff:
                        shutil.rmtree(path, ignore_errors=True)
                        orphan_count += 1
                except FileNotFoundError:
                    pass
    dubbing_dir = settings.temp_dir / "dubbing"
    if dubbing_dir.exists():
        for path in dubbing_dir.iterdir():
            if path.is_dir() and path.name not in protected_ids:
                try:
                    if path.stat().st_mtime < cutoff:
                        shutil.rmtree(path, ignore_errors=True)
                        orphan_count += 1
                except FileNotFoundError:
                    pass
    return len(removed) + orphan_count
