"""Local citation test. Fictional text only; no model calls."""
from therapy_common.citations import validate_items
from therapy_common.models import Item, Turn

TURNS = [
    Turn("t1", "speaker_0", "How was your week?", 0.0, 2.0),
    Turn("t2", "speaker_1", "I love the shifts when I train someone new.", 2.0, 6.0),
    Turn("t3", "speaker_0", "Were you sad?", 6.0, 7.5),
    Turn("t4", "speaker_1", "No, mostly frustrated.", 7.5, 9.0),
]
ROLES = {"speaker_0": "therapist", "speaker_1": "client"}


def item(ids, feeling="happy"):
    return Item("finding", "work", feeling, "reason", ids)


def test_valid_item_kept_and_bad_citation_rejected_in_same_response():
    kept, rejected = validate_items([item(["t2"]), item(["t99"])], TURNS, ROLES)
    assert len(kept) == 1 and len(rejected) == 1
    assert kept[0].quotes[0]["text"] == "I love the shifts when I train someone new."
    assert kept[0].quotes[0]["start"] == 2.0
    assert "unknown turn" in rejected[0].reason


def test_item_without_citation_rejected():
    kept, rejected = validate_items([item([])], TURNS, ROLES)
    assert kept == [] and "no client turn cited" in rejected[0].reason


def test_therapist_turn_is_not_client_evidence():
    kept, rejected = validate_items([item(["t3"])], TURNS, ROLES)
    assert kept == [] and "therapist turn used as client evidence" in rejected[0].reason


def test_mixed_citation_keeps_only_client_quotes():
    kept, _ = validate_items([item(["t3", "t4"], "frustrated")], TURNS, ROLES)
    assert [q["turn_id"] for q in kept[0].quotes] == ["t4"]
    assert kept[0].quotes[0]["speaker"] == "speaker_1"
