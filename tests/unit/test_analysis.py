"""Analysis tests use a fake LLM: no model calls, no cost. Fictional text only."""
import json

import pytest

from services.analysis.app.analysis import analyse
from services.analysis.app.grouping import group_findings
from services.analysis.app.llm import LLMError, parse_json
from services.analysis.app.prompt import build_prompt
from services.analysis.app.worker import make_error_handler, make_handler
from therapy_common.models import Item, Turn, ValidItem
from therapy_common.messaging import JobMessage

TURNS = [
    Turn("t1", "speaker_0", "How was your week?", 0, 2),
    Turn("t2", "speaker_1", "I love the shifts when I train someone new.", 2, 6),
    Turn("t3", "speaker_0", "And closing the shop?", 6, 8),
    Turn("t4", "speaker_1", "I feel sad when I close the shop alone.", 8, 12),
    Turn("t5", "speaker_0", "Were you sad?", 12, 13),
    Turn("t6", "speaker_1", "No, mostly frustrated.", 13, 15),
]
ROLES = {"speaker_0": "therapist", "speaker_1": "client"}


def fake_chat(*responses):
    """Returns a chat() that yields the given texts in order, recording each call."""
    calls = []
    queue = list(responses)

    def chat(messages):
        calls.append(messages)
        return queue.pop(0), {"prompt_tokens": 100, "completion_tokens": 50}

    chat.calls = calls
    return chat


def reply(findings=(), questions=()):
    return json.dumps({"findings": list(findings), "questions": list(questions)})


def finding(topic, feeling, ids, reason="r"):
    return {"topic": topic, "feeling": feeling, "reason": reason, "turn_ids": ids}


def question(text, ids):
    return {"question": text, "reason": "because", "turn_ids": ids}


def test_prompt_tells_the_model_not_to_guess_gender():
    system = build_prompt(TURNS, ROLES, None)[0]["content"]
    assert "Never guess anyone's gender" in system
    assert '"they"' in system


def test_prompt_labels_roles_and_turn_ids_and_includes_custom_instruction():
    msgs = build_prompt(TURNS, ROLES, "focus on work")
    text = json.dumps(msgs)
    assert "[t2] CLIENT: I love the shifts" in text and "[t1] THERAPIST: How was your week?" in text
    assert "focus on work" in text
    assert msgs[0]["role"] == "system" and "turn_ids" in msgs[0]["content"]


def test_valid_item_kept_bad_citations_rejected_with_reasons():
    chat = fake_chat(reply(
        findings=[finding("work", "happy", ["t2"]), finding("work", "sad", ["t99"]),
                  finding("therapy", "sad", ["t3"]), {"oops": "malformed"}],
        questions=[question("What feels different about training someone and closing alone?", ["t2", "t4"])]))
    result = analyse(TURNS, ROLES, None, chat, max_calls=3)
    assert [m["feeling"] for t in result["topics"] for m in t["mentions"]] == ["happy"]
    reasons = sorted(r["reason"] for r in result["rejected"])
    assert any("unknown turn id" in r for r in reasons)
    assert any("therapist turn used as client evidence" in r for r in reasons)
    assert any("malformed" in r for r in reasons)
    assert result["questions"][0]["quotes"][0]["turn_id"] == "t2"
    assert result["llm_calls"] == 1 and result["usage"]["completion_tokens"] == 50


def test_frustration_is_attributed_to_the_client_not_the_therapist():
    chat = fake_chat(reply(findings=[finding("shop", "frustrated", ["t6"]),
                                     finding("shop", "sad", ["t5"])]))
    result = analyse(TURNS, ROLES, None, chat, max_calls=3)
    mention = result["topics"][0]["mentions"][0]
    assert mention["feeling"] == "frustrated" and mention["quotes"][0]["speaker"] == "speaker_1"
    assert len(result["rejected"]) == 1  # the "Were you sad?" therapist turn cannot be evidence


def test_empty_model_answer_means_too_little_evidence_not_failure():
    result = analyse(TURNS, ROLES, None, fake_chat(reply()), max_calls=3)
    assert result["topics"] == [] and result["questions"] == []
    assert "too little evidence" in result["note"]


def test_at_most_three_questions():
    qs = [question(f"Q{i}?", ["t2"]) for i in range(5)]
    result = analyse(TURNS, ROLES, None, fake_chat(reply(questions=qs)), max_calls=3)
    assert len(result["questions"]) == 3


def test_invalid_json_is_retried_then_stops_at_the_call_limit():
    chat = fake_chat("not json", "still not json", reply())  # third reply is never used
    with pytest.raises(LLMError, match="2 model calls"):
        analyse(TURNS, ROLES, None, chat, max_calls=2)
    assert len(chat.calls) == 2


def test_json_in_code_fence_is_accepted():
    assert parse_json('```json\n{"findings": []}\n```') == {"findings": []}
    with pytest.raises(LLMError):
        parse_json("[1, 2]")  # must be an object


def vi(topic, feeling, tid, start):
    quote = {"turn_id": tid, "speaker": "speaker_1", "text": "x", "start": start, "end": start + 1}
    return ValidItem(Item("finding", topic, feeling, "r", [tid]), [quote])


def test_grouping_merges_topic_spellings_orders_by_time_and_shows_feeling_change():
    topics = group_findings([vi("Work ", "sad", "t4", 8), vi("work", "happy", "t2", 2), vi("family", "unclear", "t9", 20)])
    work = next(t for t in topics if t["topic"] == "work")
    assert [m["feeling"] for m in work["mentions"]] == ["happy", "sad"]
    assert work["changes_feeling"] is True and work["feeling_summary"] == "mixed"
    family = next(t for t in topics if t["topic"] == "family")
    assert family["changes_feeling"] is False and family["feeling_summary"] == "unclear"


class FakeStorage:
    def __init__(self): self.files = {}
    def put(self, key, data): self.files[key] = data
    def get(self, key): return self.files[key]
    def exists(self, key): return key in self.files


class FakePublisher:
    def __init__(self): self.sent = []
    def publish(self, queue, msg): self.sent.append((queue, msg))


def test_handler_stores_result_and_reports_start_time_and_finish():
    storage, pub = FakeStorage(), FakePublisher()
    storage.put("alice/j1/transcript.json", json.dumps([t.__dict__ for t in TURNS]).encode())
    chat = fake_chat(reply(findings=[finding("work", "happy", ["t2"])]))
    msg = JobMessage("j1", "analysis", {"transcript_key": "alice/j1/transcript.json"},
                     {"owner": "alice", "roles": ROLES, "prompt": None, "queued_at": 50.0})
    make_handler(storage, pub, chat, max_calls=3, model="test-model", clock=lambda: 123.0)(msg)
    result = json.loads(storage.files["alice/j1/result.json"])
    assert result["topics"][0]["topic"] == "work" and result["model"] == "test-model"
    running, finished = (m for _, m in pub.sent)
    assert running.settings == {"status": "running", "started_at": 123.0, "queued_at": 50.0}
    assert finished.storage == {"result_key": "alice/j1/result.json"} and finished.settings["status"] == "finished"


def test_error_handler_reports_reason_without_internals():
    pub = FakePublisher()
    make_error_handler(pub)(JobMessage("j1", "analysis"), LLMError("OpenRouter rejected the API key"))
    make_error_handler(pub)(JobMessage("j1", "analysis"), KeyError("sk-secret"))
    first, second = (m.settings for _, m in pub.sent)
    assert first["reason"] == "OpenRouter rejected the API key" and "sk-secret" not in second["reason"]


def run_analysis(storage, pub, chat, job, owner="alice", roles=ROLES, prompt=None):
    key = f"{owner}/{job}/transcript.json"
    storage.put(key, json.dumps([t.__dict__ for t in TURNS]).encode())
    msg = JobMessage(job, "analysis", {"transcript_key": key}, {"owner": owner, "roles": roles, "prompt": prompt})
    make_handler(storage, pub, chat, max_calls=3, model="test-model")(msg)
    return pub.sent[-1][1], json.loads(storage.files[f"{owner}/{job}/result.json"])


def test_same_transcript_roles_and_prompt_reuse_the_analysis_with_no_model_call():
    storage, pub = FakeStorage(), FakePublisher()
    chat = fake_chat(reply(findings=[finding("work", "happy", ["t2"])]))
    first_event, first = run_analysis(storage, pub, chat, "j1")
    second_event, second = run_analysis(storage, pub, chat, "j2")
    assert len(chat.calls) == 1
    assert (first_event.settings["analysis_cache"], first_event.settings["llm_calls"]) == ("miss", 1)
    assert (second_event.settings["analysis_cache"], second_event.settings["llm_calls"]) == ("hit", 0)
    assert second["topics"] == first["topics"] and second["llm_calls"] == 0 and second["cache"] == "hit"


def test_changing_only_the_prompt_or_the_roles_runs_the_analysis_again():
    storage, pub = FakeStorage(), FakePublisher()
    chat = fake_chat(reply(), reply(), reply())
    run_analysis(storage, pub, chat, "j1")
    run_analysis(storage, pub, chat, "j2", prompt="focus on work")
    run_analysis(storage, pub, chat, "j3", roles={"speaker_0": "client", "speaker_1": "therapist"})
    assert len(chat.calls) == 3


def test_another_owner_with_identical_transcript_does_not_get_cached_analysis():
    storage, pub = FakeStorage(), FakePublisher()
    chat = fake_chat(reply(), reply())
    run_analysis(storage, pub, chat, "j1", owner="alice")
    run_analysis(storage, pub, chat, "j2", owner="bob")
    assert len(chat.calls) == 2
