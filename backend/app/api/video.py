import asyncio
from datetime import datetime, timezone
import mimetypes
from pathlib import Path
import shutil
from uuid import uuid4

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

from app.core.config import settings
from app.core.storage import add_job, cleanup_expired, get_job, list_jobs, public_job, remove_job, update_job, update_segments
from app.schemas.subtitles import SubtitleUpdate
from app.services.pipeline import extract_audio_chunks, make_provider, transcribe_chunk, translate_segments
from app.services.dubbing import render_dubbed_video, synthesize_dubbed_audio, synthesize_voice_preview, video_info

router = APIRouter(tags=["projects"])
ALLOWED_EXTENSIONS = {".mp4", ".mkv", ".mov"}
CHUNK_SIZE = 1024 * 1024
_processing_tasks: set[asyncio.Task] = set()


class VoicePreviewRequest(BaseModel):
    text: str = Field(min_length=1, max_length=1200)
    voice: str = Field(default="girl", pattern="^(girl|boy)$")


class DubRequest(BaseModel):
    voice: str = Field(default="girl", pattern="^(girl|boy)$")


async def process_dubbing(job_id: str) -> None:
    voice_path = settings.temp_dir / "dubbing" / job_id / "khmer-voice.wav"
    output_path = settings.temp_dir / "dubbing" / job_id / "dubbed.mp4"
    try:
        job = await get_job(job_id)
        if not job:
            return
        movie_path = Path(job["file_path"])
        await update_job(job_id, dub_status="processing", dub_progress=5, dub_error=None)
        duration, _has_original_audio = await asyncio.to_thread(video_info, movie_path)
        await update_job(job_id, dub_progress=15)
        _, generated = await asyncio.to_thread(
            synthesize_dubbed_audio,
            job.get("segments", []),
            duration,
            voice_path,
            job.get("dub_voice", "girl"),
        )
        if not generated:
            raise RuntimeError("No Khmer dialogue is available. Translate the movie or add Khmer lines first.")
        await update_job(job_id, dub_progress=40)
        await asyncio.to_thread(render_dubbed_video, movie_path, voice_path, output_path)
        voice_path.unlink(missing_ok=True)
        await update_job(job_id, dub_status="completed", dub_progress=100, dub_error=None, dubbed_video_path=str(output_path))
    except Exception as error:
        voice_path.unlink(missing_ok=True)
        await update_job(job_id, dub_status="failed", dub_error=str(error)[:500])


@router.get("/jobs")
async def jobs():
    return [public_job(job) for job in await list_jobs()]


@router.post("/voice-preview")
async def voice_preview(payload: VoicePreviewRequest):
    text = payload.text.strip()
    if not text:
        raise HTTPException(status_code=422, detail="Enter some Khmer text for the voice to speak.")
    preview_dir = settings.temp_dir / "voice-previews"
    preview_path = preview_dir / f"{uuid4().hex}.wav"
    try:
        await asyncio.to_thread(synthesize_voice_preview, text, preview_path, payload.voice)
    except Exception as error:
        preview_path.unlink(missing_ok=True)
        raise HTTPException(status_code=503, detail=str(error)[:500]) from error
    return FileResponse(
        preview_path,
        media_type="audio/wav",
        filename="khmer-voice-preview.wav",
        background=BackgroundTask(preview_path.unlink, missing_ok=True),
    )


@router.post("/upload", status_code=201)
async def upload(file: UploadFile = File(...)):
    original_name = (file.filename or "movie").replace("\\", "/").rsplit("/", 1)[-1]
    extension = Path(original_name).suffix.lower()
    if extension not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=415, detail="Upload an MP4, MKV, or MOV movie.")

    upload_dir = settings.temp_dir / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    job_id = uuid4().hex
    destination = upload_dir / f"{job_id}{extension}"
    size_bytes = 0
    try:
        with destination.open("wb") as output:
            while chunk := await file.read(CHUNK_SIZE):
                size_bytes += len(chunk)
                if size_bytes > settings.max_upload_bytes:
                    raise HTTPException(status_code=413, detail="This movie exceeds the 2 GB upload limit.")
                output.write(chunk)
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    finally:
        await file.close()

    job = {
        "id": job_id,
        "filename": original_name,
        "size_bytes": size_bytes,
        "status": "uploaded",
        "progress": 0,
        "segments": [],
        "created_at": datetime.now(timezone.utc).isoformat(),
        "file_path": str(destination),
    }
    await add_job(job)
    return public_job(job)


@router.get("/jobs/{job_id}/video")
async def preview_video(job_id: str):
    job = await get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Project not found.")
    path = Path(job["file_path"]).resolve()
    if not path.is_file():
        raise HTTPException(status_code=404, detail="The temporary movie file has expired.")
    media_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return FileResponse(path, media_type=media_type, filename=job["filename"], content_disposition_type="inline")


@router.get("/subtitles/{job_id}")
async def get_subtitles(job_id: str):
    job = await get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Project not found.")
    return {"job_id": job_id, "segments": job.get("segments", [])}


@router.put("/subtitles/{job_id}")
async def save_subtitles(job_id: str, payload: SubtitleUpdate):
    job = await update_segments(job_id, [segment.model_dump() for segment in payload.segments])
    if job is None:
        raise HTTPException(status_code=404, detail="Project not found.")
    return {"job_id": job_id, "segments": job["segments"], "saved": True}


@router.post("/dub/{job_id}", status_code=202)
async def start_dubbing(job_id: str, payload: DubRequest | None = None):
    job = await get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Project not found.")
    if job.get("status") != "completed":
        raise HTTPException(status_code=409, detail="Translate the movie before generating Khmer speech.")
    if job.get("dub_status") == "processing":
        raise HTTPException(status_code=409, detail="Khmer voice generation is already running.")
    if not job.get("segments"):
        raise HTTPException(status_code=400, detail="There are no translated Khmer dialogue lines to speak.")
    if not Path(job["file_path"]).is_file():
        raise HTTPException(status_code=404, detail="The temporary movie file has expired.")
    await update_job(job_id, dub_status="processing", dub_progress=1, dub_error=None, dub_voice=payload.voice if payload else "girl")
    task = asyncio.create_task(process_dubbing(job_id))
    _processing_tasks.add(task)
    task.add_done_callback(_processing_tasks.discard)
    return public_job(await get_job(job_id))


@router.get("/jobs/{job_id}/dubbed-video")
async def download_dubbed_video(job_id: str):
    job = await get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Project not found.")
    path_value = job.get("dubbed_video_path")
    if job.get("dub_status") != "completed" or not path_value:
        raise HTTPException(status_code=404, detail="The Khmer dubbed video is not ready yet.")
    path = Path(path_value).resolve()
    if not path.is_file():
        raise HTTPException(status_code=404, detail="The dubbed video has expired.")
    filename = f"{Path(job['filename']).stem}-khmer-dubbed.mp4"
    return FileResponse(path, media_type="video/mp4", filename=filename, content_disposition_type="inline")


async def process_movie(job_id: str) -> None:
    try:
        job = await get_job(job_id)
        if job is None:
            return
        client, translation_model = make_provider()
        await update_job(job_id, stage="Extracting audio", progress=5, error_message=None)
        chunks = await asyncio.to_thread(
            extract_audio_chunks,
            Path(job["file_path"]),
            settings.temp_dir / "audio" / job_id,
        )
        transcript: list[dict] = []
        for index, chunk in enumerate(chunks):
            progress = 10 + int(55 * index / max(len(chunks), 1))
            await update_job(job_id, stage=f"Transcribing audio · {index + 1}/{len(chunks)}", progress=progress)
            rows = await asyncio.to_thread(transcribe_chunk, client, chunk, index * settings.audio_chunk_seconds)
            transcript.extend(rows)
        if not transcript:
            raise RuntimeError("No Chinese dialogue was detected in this movie.")

        await update_job(job_id, stage="Translating dialogue to Khmer", progress=68)
        if client is None or translation_model is None:
            raise RuntimeError("The translation provider is not configured.")
        translated = await asyncio.to_thread(translate_segments, client, translation_model, transcript)
        await update_job(job_id, stage="Saving subtitle lines", progress=96)
        await update_job(
            job_id,
            status="completed",
            stage="Translation complete",
            progress=100,
            segments=translated,
            error_message=None,
        )
        # Generate and render the Khmer voice as soon as translation is ready.
        await process_dubbing(job_id)
    except Exception as error:
        await update_job(
            job_id,
            status="failed",
            stage="Translation failed",
            error_message=str(error)[:500],
        )


@router.post("/translate/{job_id}", status_code=202)
async def start_translation(job_id: str):
    if settings.ai_provider == "openai" and not settings.openai_api_key:
        raise HTTPException(status_code=503, detail="Add OPENAI_API_KEY to backend/.env and restart the API server to enable AI translation.")
    job = await get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Project not found.")
    if job.get("status") == "processing":
        raise HTTPException(status_code=409, detail="This movie is already being translated.")
    if job.get("status") == "completed":
        return public_job(job)
    path = Path(job["file_path"])
    if not path.is_file():
        raise HTTPException(status_code=404, detail="The temporary movie file has expired.")
    await update_job(job_id, status="processing", stage="Queued for translation", progress=1, error_message=None)
    task = asyncio.create_task(process_movie(job_id))
    _processing_tasks.add(task)
    task.add_done_callback(_processing_tasks.discard)
    return public_job(await get_job(job_id))


@router.get("/jobs/{job_id}")
async def job_detail(job_id: str):
    job = await get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Project not found or its temporary files expired.")
    return public_job(job)


@router.delete("/jobs/{job_id}")
async def delete_job(job_id: str):
    job = await remove_job(job_id)
    if job is None:
        current = await get_job(job_id)
        if current and (current.get("status") == "processing" or current.get("dub_status") == "processing"):
            raise HTTPException(status_code=409, detail="This project is processing and cannot be removed yet.")
        raise HTTPException(status_code=404, detail="Project not found.")
    path = Path(job["file_path"])
    path.unlink(missing_ok=True)
    shutil.rmtree(settings.temp_dir / "audio" / job_id, ignore_errors=True)
    shutil.rmtree(settings.temp_dir / "dubbing" / job_id, ignore_errors=True)
    return {"deleted": True, "job_id": job_id}


@router.post("/cleanup")
async def cleanup():
    count = await cleanup_expired()
    return {"removed_jobs": count, "retention_hours": settings.retention_hours}
