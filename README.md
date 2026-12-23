# Sabay Studio — Chinese to Khmer movie translator

Sabay Studio is a Vue 3 and FastAPI starter for turning Chinese movies into spoken Khmer. It provides temporary local uploads, Mandarin transcription and Khmer translation, movie preview, subtitle editing, SRT export, Khmer speech generation, and dubbed MP4 rendering.

## Run locally

Requirements: Python 3.11+, Node.js 20.19+ or 22.12+, and local model runtime for free inference. The backend requirements include bundled FFmpeg and faster-whisper. A system FFmpeg on `PATH` is also supported.

Backend (PowerShell):

```powershell
cd backend
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
# AI_PROVIDER=local is the no-per-request-charge mode
.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

For local development, install LM Studio, download and load `tencent/Hy-MT3-1.8B-GGUF` with Q4_K_M quantization, then start the server from its Developer tab. LM Studio serves its OpenAI-compatible API at `http://127.0.0.1:1234/v1` by default. Set `AI_PROVIDER=local` and `LOCAL_TRANSLATION_URL=http://127.0.0.1:1234/v1` in `backend/.env`. The translation model download is about 1.35 GB. Local Whisper downloads its selected model on first transcription. LM Studio's app terms prohibit using it as an application service provider or SaaS, so use llama.cpp directly for the public SaaS inference server. Set `LOCAL_TRANSLATION_URL` to that server's private endpoint. Set `AI_PROVIDER=openai` only if you want the paid OpenAI provider instead.

After translation, Khmer speech generation and dubbed MP4 rendering start automatically. The local `kh-tts` package uses the Bopha female Khmer voice with tuned pacing, shorter breath pauses, sentence-ending punctuation, and softened audio cue edges. Voice Studio also offers a lower-pitched boy version of Bopha; it is pitch-processed from the same model voice. Its voice is CC BY-SA 4.0: attribute Google and distribute generated speech under the same license. The dubbed movie contains the Khmer voice and mutes all original audio. Rendering can take a while for long movies and needs CPU and disk space.

Frontend in a second terminal:

```powershell
cd frontend
npm install
npm run dev
```

Open the Vite URL, usually `http://localhost:5173`. API docs are at `http://127.0.0.1:8000/docs`.

## Current API

- `GET /api/health` — service status
- `POST /api/upload` — multipart field `file`; MP4/MKV/MOV up to configured limit
- `POST /api/translate/{job_id}` — starts audio extraction, timestamped Mandarin transcription, and Khmer translation in the background
- `GET /api/jobs` and `GET /api/jobs/{job_id}` — in-memory job metadata
- `GET /api/jobs/{job_id}/video` — stream a movie for in-browser preview
- `POST /api/dub/{job_id}` — synthesize Khmer dialogue and render a dubbed MP4 in the background (`voice` accepts `girl` or `boy`)
- `POST /api/voice-preview` — synthesize a short Khmer text sample for the Test Khmer voice page (`voice` accepts `girl` or `boy`; the boy preview is a lower-pitched Bopha voice)
- `GET /api/jobs/{job_id}/dubbed-video` — play or download the rendered Khmer dubbed movie
- `GET /api/subtitles/{job_id}` and `PUT /api/subtitles/{job_id}` — read and save manually edited subtitle cues
- `DELETE /api/jobs/{job_id}` — remove a project and its uploaded file
- `POST /api/cleanup` — clear expired projects using `TEMP_RETENTION_HOURS`

No database is used. Job metadata is held in process memory, so it resets when the API restarts. Movie files are stored under `backend/temp/uploads` and are not exposed as static files. Avoid exposing this unauthenticated development API to the public internet. `AI_PROVIDER=local` uses faster-whisper for Chinese transcription and a local llama.cpp server for Khmer translation; it does not call the OpenAI API. It removes provider API charges, but a hosted SaaS still pays for its server hardware and operations. The OpenAI option uses `OPENAI_API_KEY`, `TRANSCRIPTION_MODEL`, and `TRANSLATION_MODEL` and is billed by OpenAI.

## Next build steps

1. Evaluate local model translation quality on real Chinese-to-Khmer film dialogue.
2. Add authentication, persistent job storage, and isolated worker queues before public SaaS use.
