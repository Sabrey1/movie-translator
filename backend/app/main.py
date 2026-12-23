import asyncio
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.video import router as video_router
from app.core.config import settings
from app.core.storage import cleanup_expired


async def cleanup_worker() -> None:
    while True:
        await asyncio.sleep(3600)
        await cleanup_expired()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await cleanup_expired()
    task = asyncio.create_task(cleanup_worker())
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task

app = FastAPI(
    title="Sabay Studio API",
    description="Temporary-file API for Chinese to Khmer movie translation.",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type"],
)
app.include_router(video_router, prefix="/api")


@app.get("/")
async def root():
    return {"name": "Sabay Studio API", "status": "running", "docs": "/docs"}


@app.get("/api/health")
async def health():
    return {
        "status": "healthy",
        "storage": "temporary local files",
        "database": False,
        "ai_provider": settings.ai_provider,
    }
