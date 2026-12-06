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
