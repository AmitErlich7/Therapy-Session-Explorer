"""Time helpers: turn times are seconds from the start of the excerpt."""
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse


def parse_clock(text: str) -> float:
    """Convert "M:SS" or "H:MM:SS" to seconds."""
    seconds = 0.0
    for part in text.split(":"):
        seconds = seconds * 60 + float(part)
    return seconds


def youtube_link(url: str, excerpt_start: float, turn_start: float) -> str:
    """Link to the original video at the moment a turn begins."""
    parts = urlparse(url)
    query = [(k, v) for k, v in parse_qsl(parts.query) if k != "t"]
    query.append(("t", str(int(excerpt_start + turn_start))))
    return urlunparse(parts._replace(query=urlencode(query)))
