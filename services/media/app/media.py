"""FFmpeg helpers. Failures raise MediaError with a message safe to show the user."""
import subprocess
from pathlib import Path


class MediaError(Exception):
    pass


def _run(cmd: list[str], what: str, timeout: int = 600) -> str:
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise MediaError(f"{what} timed out") from None
    except FileNotFoundError:
        raise MediaError(f"{cmd[0]} is not installed") from None
    if done.returncode != 0:
        raise MediaError(f"{what} failed: the file may not be a valid audio/video file")
    return done.stdout


def probe_duration(path: Path) -> float:
    out = _run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                "-of", "csv=p=0", str(path)], "Reading the media length")
    try:
        return float(out.strip())
    except ValueError:
        raise MediaError("Could not read the media length") from None


def has_audio(path: Path) -> bool:
    out = _run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries",
                "stream=index", "-of", "csv=p=0", str(path)], "Checking for an audio track")
    return bool(out.strip())


def cut_excerpt(src: Path, start: float, duration: float, out: Path) -> None:
    """Re-encode the excerpt so the cut is accurate to the frame."""
    _run(["ffmpeg", "-y", "-v", "error", "-ss", str(start), "-i", str(src), "-t", str(duration),
          "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-c:a", "aac", str(out)],
         "Cutting the excerpt")


def extract_audio(src: Path, out: Path) -> None:
    """16 kHz mono WAV, a format speech-to-text accepts everywhere."""
    if not has_audio(src):
        raise MediaError("The media has no audio track, so it cannot be transcribed")
    _run(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-vn", "-ac", "1", "-ar", "16000",
          "-c:a", "pcm_s16le", str(out)], "Extracting the audio")
