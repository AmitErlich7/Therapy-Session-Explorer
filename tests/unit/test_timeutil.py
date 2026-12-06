from therapy_common.timeutil import parse_clock, youtube_link


def test_link_adds_excerpt_start_to_turn_start():
    link = youtube_link("https://www.youtube.com/watch?v=abc123", 120, 15)
    assert link == "https://www.youtube.com/watch?v=abc123&t=135"


def test_link_replaces_existing_t_parameter():
    link = youtube_link("https://www.youtube.com/watch?v=abc123&t=5", 120, 15)
    assert link.count("t=") == 1 and link.endswith("t=135")


def test_link_truncates_fractional_seconds():
    assert youtube_link("https://www.youtube.com/watch?v=abc123", 132, 0.9).endswith("t=132")


def test_parse_clock():
    assert parse_clock("2:12") == 132.0
    assert parse_clock("1:02:03") == 3723.0


# ---- LinkBuilder: parses the URL once; must give exactly what the original per-call code gave ----
import pytest
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from therapy_common.timeutil import LinkBuilder


def reference_link(url, excerpt_start, turn_start):
    """The original implementation of youtube_link, kept here as the reference."""
    parts = urlparse(url)
    query = [(k, v) for k, v in parse_qsl(parts.query) if k != "t"]
    query.append(("t", str(int(excerpt_start + turn_start))))
    return urlunparse(parts._replace(query=urlencode(query)))


URLS = [
    "https://www.youtube.com/watch?v=abc123",
    "https://www.youtube.com/watch?v=abc123&t=5",
    "https://www.youtube.com/watch?v=abc123&t=5&list=PL x&q=a%26b",
    "https://youtu.be/abc123",
    "https://www.youtube.com/watch?v=abc123#comments",
    "https://www.youtube.com/watch?t=9&v=abc123&feature=share",
    "https://www.youtube.com/watch?v=caf%C3%A9&x=a+b",
]


@pytest.mark.parametrize("url", URLS)
@pytest.mark.parametrize("excerpt_start,turn_start", [(0, 0), (132.0, 0.9), (120, 15), (396.5, 3.7)])
def test_link_builder_matches_the_original_implementation(url, excerpt_start, turn_start):
    assert LinkBuilder(url, excerpt_start).at(turn_start) == reference_link(url, excerpt_start, turn_start)
    assert youtube_link(url, excerpt_start, turn_start) == reference_link(url, excerpt_start, turn_start)


from therapy_common.timeutil import format_clock


def test_format_clock_is_the_inverse_of_parse_clock():
    assert format_clock(135) == "2:15" and format_clock(5) == "0:05" and format_clock(3723) == "1:02:03"
    assert format_clock(59.9) == "0:59"  # whole seconds, like the playback links
    for text in ("2:12", "0:05", "1:02:03"):
        assert format_clock(parse_clock(text)) == text
