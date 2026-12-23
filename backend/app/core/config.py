import os
from pathlib import Path

from dotenv import load_dotenv


BACKEND_DIR = Path(__file__).resolve().parents[2]
load_dotenv(BACKEND_DIR / ".env")


class Settings:
    def __init__(self) -> None:
        self.temp_dir = Path(os.getenv("TEMP_DIR", BACKEND_DIR / "temp")).resolve()
        self.max_upload_bytes = int(os.getenv("MAX_UPLOAD_MB", "2048")) * 1024 * 1024
        self.retention_hours = int(os.getenv("TEMP_RETENTION_HOURS", "24"))
        self.openai_api_key = os.getenv("OPENAI_API_KEY", "").strip()
        self.ai_provider = os.getenv("AI_PROVIDER", "local").strip().lower()
        self.transcription_model = os.getenv("TRANSCRIPTION_MODEL", "whisper-1")
        self.translation_model = os.getenv("TRANSLATION_MODEL", "gpt-4o-mini")
        self.local_whisper_model = os.getenv("LOCAL_WHISPER_MODEL", "small")
        self.local_whisper_device = os.getenv("LOCAL_WHISPER_DEVICE", "cpu")
        self.local_whisper_compute_type = os.getenv("LOCAL_WHISPER_COMPUTE_TYPE", "int8")
        self.local_translation_url = os.getenv("LOCAL_TRANSLATION_URL", "http://127.0.0.1:1234/v1")
        self.audio_chunk_seconds = int(os.getenv("AUDIO_CHUNK_SECONDS", "600"))
        origins = os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
        self.cors_origins = [origin.strip() for origin in origins.split(",") if origin.strip()]


settings = Settings()
