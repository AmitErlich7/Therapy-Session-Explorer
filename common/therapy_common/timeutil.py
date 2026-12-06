"""Time helpers: turn times are seconds from the start of the excerpt."""
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse


def parse_clock(text: str) -> float:
    """Convert "M:SS" or "H:MM:SS" to seconds."""
    seconds = 0.0
    for part in text.split(":"):
        seconds = seconds * 60 + float(part)
    return seconds


class LinkBuilder:
    """Playback links for one video. The URL is parsed and encoded once; each link then only
    appends the start time, so building thousands of links costs almost nothing."""

    _MARK = "\x00"

    def __init__(self, url: str, excerpt_start: float):
        parts = urlparse(url)
        query = [(k, v) for k, v in parse_qsl(parts.query) if k != "t"]
        query.append(("t", self._MARK))
        template = urlunparse(parts._replace(query=urlencode(query, safe=self._MARK)))
        self._prefix, self._suffix = template.split(self._MARK)
        self._excerpt_start = excerpt_start

    def at(self, turn_start: float) -> str:
        """Link to the original video at the moment a turn begins."""
        return f"{self._prefix}{int(self._excerpt_start + turn_start)}{self._suffix}"


def youtube_link(url: str, excerpt_start: float, turn_start: float) -> str:
    """Link to the original video at the moment a turn begins (one-off use)."""
    return LinkBuilder(url, excerpt_start).at(turn_start)


def format_clock(seconds: float) -> str:
    """Whole seconds as "M:SS", or "H:MM:SS" from one hour up (inverse of parse_clock)."""
    total = int(seconds)
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"
