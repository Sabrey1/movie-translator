import json
from functools import lru_cache
import shutil
import subprocess
from pathlib import Path
from typing import Any

from openai import OpenAI

from app.core.config import settings


def extract_audio_chunks(video_path: Path, output_dir: Path) -> list[Path]:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        try:
            import imageio_ffmpeg

            ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
        except (ImportError, RuntimeError) as error:
            raise RuntimeError("FFmpeg is unavailable. Install backend requirements or add FFmpeg to PATH.") from error
    output_dir.mkdir(parents=True, exist_ok=True)
    pattern = output_dir / "chunk_%04d.mp3"
    command = [
        ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(video_path),
        "-vn", "-ac", "1", "-ar", "16000", "-c:a", "libmp3lame", "-b:a", "48k",
        "-f", "segment", "-segment_time", str(settings.audio_chunk_seconds),
        "-reset_timestamps", "1", str(pattern),
    ]
    result = subprocess.run(command, capture_output=True, text=True, timeout=60 * 60)
    if result.returncode != 0:
        message = result.stderr.strip().splitlines()
        detail = message[-1] if message else "Could not read audio from this movie."
        raise RuntimeError(detail[:500])
    chunks = sorted(output_dir.glob("chunk_*.mp3"))
    if not chunks:
        raise RuntimeError("No audio track was found in this movie.")
    return chunks


@lru_cache(maxsize=1)
def local_whisper_model():
    try:
        from faster_whisper import WhisperModel
    except ImportError as error:
        raise RuntimeError("Install backend requirements to use the local Whisper model.") from error
    return WhisperModel(
        settings.local_whisper_model,
        device=settings.local_whisper_device,
        compute_type=settings.local_whisper_compute_type,
    )


def transcribe_chunk(client: OpenAI | None, path: Path, offset_seconds: float) -> list[dict[str, Any]]:
    if settings.ai_provider == "local":
        result, _ = local_whisper_model().transcribe(str(path), language="zh", beam_size=5, vad_filter=True)
        segments = result
    else:
        if client is None:
            raise RuntimeError("The OpenAI transcription client is not configured.")
        with path.open("rb") as audio_file:
            response = client.audio.transcriptions.create(
                model=settings.transcription_model,
                file=audio_file,
                language="zh",
                response_format="verbose_json",
                timestamp_granularities=["segment"],
            )
        segments = getattr(response, "segments", []) or []
    rows = []
    for index, segment in enumerate(segments):
        text = str(segment.text if settings.ai_provider == "local" else getattr(segment, "text", "")).strip()
        if not text:
            continue
        raw_start = segment.start if settings.ai_provider == "local" else getattr(segment, "start", 0)
        raw_end = segment.end if settings.ai_provider == "local" else getattr(segment, "end", (raw_start or 0) + 2)
        start = float(raw_start or 0) + offset_seconds
        end = float(raw_end or start + 2) + offset_seconds
        rows.append({"id": f"line-{round(offset_seconds)}-{index}", "start": round(start, 3), "end": round(max(end, start + 0.2), 3), "chinese": text, "khmer": ""})
    return rows


def translate_segments(client: OpenAI, model: str, segments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    batch_size = 35
    translated: list[dict[str, Any]] = []
    for offset in range(0, len(segments), batch_size):
        batch = segments[offset : offset + batch_size]
        source_lines = [segment["chinese"] for segment in batch]
        if settings.ai_provider == "local":
            response_format = {
                "type": "json_schema",
                "json_schema": {
                    "name": "subtitle_translations",
                    "strict": True,
                    "schema": {
                        "type": "object",
                        "properties": {
                            "translations": {
                                "type": "array",
                                "items": {"type": "string"},
                                "minItems": len(batch),
                                "maxItems": len(batch),
                            }
                        },
                        "required": ["translations"],
                        "additionalProperties": False,
                    },
                },
            }
        else:
            response_format = {"type": "json_object"}
        response = client.chat.completions.create(
            model=model,
            response_format=response_format,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are a professional Chinese-to-Khmer movie subtitle translator. "
                        "Translate each line into natural, concise, conversational Khmer, preserving meaning, "
                        "emotion, names, and order. Return only a JSON object with a 'translations' array "
                        "containing exactly one Khmer string for each input line. Do not add notes."
                    ),
                },
                {"role": "user", "content": json.dumps({"dialogue": source_lines}, ensure_ascii=False)},
            ],
        )
        content = response.choices[0].message.content or "{}"
        try:
            values = json.loads(content).get("translations", [])
        except (json.JSONDecodeError, AttributeError) as error:
            raise RuntimeError("The translation provider returned an invalid response. Please retry.") from error
        if not isinstance(values, list) or len(values) != len(batch):
            raise RuntimeError("The translation provider returned the wrong number of subtitle lines. Please retry.")
        for segment, value in zip(batch, values):
            translated.append({**segment, "khmer": str(value).strip()})
    return translated


def make_provider() -> tuple[OpenAI | None, str | None]:
    if settings.ai_provider == "openai":
        if not settings.openai_api_key:
            raise RuntimeError("Add OPENAI_API_KEY to backend/.env, then restart the API server.")
        return OpenAI(api_key=settings.openai_api_key, max_retries=2, timeout=180), settings.translation_model
    if settings.ai_provider == "local":
        try:
            client = OpenAI(base_url=settings.local_translation_url, api_key="local", max_retries=0, timeout=180)
            models = client.models.list().data
        except Exception as error:
            raise RuntimeError(
                "Could not reach the local translation model. Start the llama.cpp server at "
                f"{settings.local_translation_url} and retry."
            ) from error
        if not models:
            raise RuntimeError("The local translation server did not report a loaded model.")
        return client, models[0].id
    raise RuntimeError("AI_PROVIDER must be either 'openai' or 'local'.")
