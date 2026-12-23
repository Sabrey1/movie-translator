import shutil
import subprocess
import wave
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np


# kh-tts uses a larger ``speed`` value for slower speech. These settings keep
# dialogue conversational while shortening the model's default long pauses.
VOICE_SPEED = 1.0
VOICE_RHYTHM = 1.0
VOICE_BREATH_SECONDS = 0.12
VOICE_SENTENCE_PAUSE_SECONDS = 0.32
EDGE_FADE_SECONDS = 0.012
VOICE_PEAK = 0.92


def prepare_khmer_text(text: str) -> str:
    text = text.strip()
    if text and text[-1] not in "។.!?៕:៖;!?\"'”’)]}》」』":
        text += "។"
    return text


def lower_voice_pitch(output_path: Path, sample_rate: int) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        import imageio_ffmpeg

        ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    pitched_path = output_path.with_name(f"{output_path.stem}-boy.wav")
    pitch_ratio = 0.82
    result = subprocess.run(
        [
            ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(output_path),
            "-af", f"asetrate={int(sample_rate * pitch_ratio)},aresample={sample_rate},atempo={1 / pitch_ratio:.6f}",
            "-ar", str(sample_rate), str(pitched_path),
        ],
        capture_output=True,
        text=True,
        timeout=4 * 60 * 60,
    )
    if result.returncode != 0:
        pitched_path.unlink(missing_ok=True)
        raise RuntimeError("Could not adjust the audio to the lower boy voice.")
    pitched_path.replace(output_path)


def synthesize_voice_preview(text: str, output_path: Path, voice_style: str = "girl") -> None:
    voice = khmer_voice()
    audio = np.asarray(
        voice.synthesize(
            prepare_khmer_text(text),
            speed=VOICE_SPEED,
            rhythm=VOICE_RHYTHM,
            breath=VOICE_BREATH_SECONDS,
            pause=VOICE_SENTENCE_PAUSE_SECONDS,
            use_breath=True,
        ),
        dtype=np.float32,
    ).reshape(-1)
    if audio.size == 0:
        raise ValueError("Enter some Khmer text for the voice to speak.")
    peak = float(np.max(np.abs(audio)))
    if peak > 1.5:
        audio = audio / 32768.0
    fade_length = min(int(int(voice.sample_rate) * EDGE_FADE_SECONDS), audio.size // 2)
    if fade_length:
        fade = np.linspace(0.0, 1.0, fade_length, dtype=np.float32)
        audio[:fade_length] *= fade
        audio[-fade_length:] *= fade[::-1]
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(output_path), "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(int(voice.sample_rate))
        output.writeframes((np.clip(audio, -1.0, 1.0) * 32767.0).astype(np.int16).tobytes())
    if voice_style == "boy":
        lower_voice_pitch(output_path, int(voice.sample_rate))


@lru_cache(maxsize=1)
def khmer_voice():
    try:
        from kh_tts import KhmerTTS
    except ImportError as error:
        raise RuntimeError("Install backend requirements to enable Khmer dubbing.") from error
    return KhmerTTS()


def video_info(video_path: Path) -> tuple[float, bool]:
    try:
        import av

        with av.open(str(video_path)) as container:
            if container.duration is None:
                raise RuntimeError("Could not read the movie duration.")
            return container.duration / av.time_base, any(stream.type == "audio" for stream in container.streams)
    except ImportError as error:
        raise RuntimeError("Install backend requirements to inspect this movie's audio and duration.") from error


def synthesize_dubbed_audio(segments: list[dict[str, Any]], duration: float, output_path: Path, voice_style: str = "girl") -> tuple[int, int]:
    voice = khmer_voice()
    sample_rate = int(voice.sample_rate)
    timeline = np.zeros(max(1, int((duration + 0.1) * sample_rate)), dtype=np.float32)
    generated = 0

    usable = [segment for segment in segments if str(segment.get("khmer", "")).strip()]
    for index, segment in enumerate(usable):
        start = max(0.0, float(segment.get("start", 0)))
        if start >= duration:
            continue
        text = str(segment["khmer"]).strip()
        # The TTS model uses punctuation for sentence intonation. Subtitle
        # translations often omit final punctuation, which can make the voice
        # sound as if it stopped mid-thought.
        text = prepare_khmer_text(text)
        next_start = float(usable[index + 1].get("start", duration)) if index + 1 < len(usable) else duration
        end = min(duration, max(start + 0.15, float(segment.get("end", start + 3))), next_start if next_start > start else duration)
        available = max(1, int((end - start) * sample_rate))
        audio = np.asarray(
            voice.synthesize(
                text,
                speed=VOICE_SPEED,
                rhythm=VOICE_RHYTHM,
                breath=VOICE_BREATH_SECONDS,
                pause=VOICE_SENTENCE_PAUSE_SECONDS,
                use_breath=True,
            ),
            dtype=np.float32,
        ).reshape(-1)
        if audio.size == 0:
            continue
        peak = float(np.max(np.abs(audio)))
        if peak > 1.5:
            audio = audio / 32768.0

        # When a long line cannot fit its cue, ask the voice model for a
        # faster take first. This keeps the voice pitch intact and avoids
        # abruptly cutting off the end of the sentence.
        if audio.size > available * 1.5:
            fitted_speed = max(0.72, VOICE_SPEED * available / audio.size)
            if fitted_speed < VOICE_SPEED:
                audio = np.asarray(
                    voice.synthesize(
                        text,
                        speed=fitted_speed,
                        rhythm=VOICE_RHYTHM,
                        breath=VOICE_BREATH_SECONDS,
                        pause=VOICE_SENTENCE_PAUSE_SECONDS,
                        use_breath=True,
                    ),
                    dtype=np.float32,
                ).reshape(-1)
        if audio.size > available and audio.size / available <= 1.5:
            source_positions = np.linspace(0, audio.size - 1, available, dtype=np.float32)
            audio = np.interp(source_positions, np.arange(audio.size, dtype=np.float32), audio).astype(np.float32)

        # Avoid clicks at subtitle boundaries when dialogue cues are placed on
        # the movie timeline.
        fade_length = min(int(sample_rate * EDGE_FADE_SECONDS), audio.size // 2)
        if fade_length:
            fade = np.linspace(0.0, 1.0, fade_length, dtype=np.float32)
            audio[:fade_length] *= fade
            audio[-fade_length:] *= fade[::-1]

        offset = int(start * sample_rate)
        length = min(audio.size, timeline.size - offset)
        if length <= 0:
            continue
        timeline[offset : offset + length] += audio[:length] * 0.85
        generated += 1

    # Overlapping dialogue cues can exceed full scale. Apply one clean gain
    # reduction to the mix instead of clipping their peaks.
    peak = float(np.max(np.abs(timeline)))
    if peak > VOICE_PEAK:
        timeline *= VOICE_PEAK / peak
    timeline = np.clip(timeline, -1.0, 1.0)
    pcm = (timeline * 32767.0).astype(np.int16)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(output_path), "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(sample_rate)
        output.writeframes(pcm.tobytes())
    if voice_style == "boy":
        lower_voice_pitch(output_path, sample_rate)
    return sample_rate, generated


def render_dubbed_video(video_path: Path, voice_path: Path, output_path: Path) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        import imageio_ffmpeg

        ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    # Keep the video and generated Khmer voice only; omit original audio tracks.
    base = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(video_path), "-i", str(voice_path),
            "-map", "0:v:0", "-map", "1:a:0"]
    common = ["-c:a", "aac", "-b:a", "160k", "-shortest", "-movflags", "+faststart", str(output_path)]
    # Stream copy avoids re-encoding every frame for compatible MP4 video.
    result = subprocess.run(base + ["-c:v", "copy"] + common, capture_output=True, text=True, timeout=4 * 60 * 60)
    if result.returncode != 0:
        # Fall back for codecs/container combinations MP4 cannot carry directly.
        result = subprocess.run(
            base + ["-c:v", "libx264", "-preset", "fast", "-crf", "21"] + common,
            capture_output=True, text=True, timeout=4 * 60 * 60,
        )
    if result.returncode != 0:
        lines = result.stderr.strip().splitlines()
        raise RuntimeError((lines[-1] if lines else "FFmpeg could not render the dubbed video.")[:500])

