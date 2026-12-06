"""Run the model, check every citation against the transcript, build the result."""
from therapy_common.citations import validate_items
from therapy_common.models import Item, Role, Turn

from .grouping import group_findings
from .llm import LLMError, parse_json
from .prompt import build_prompt

MAX_QUESTIONS = 3
RETRY_HINT = {"role": "user", "content": "Your last reply was not valid JSON. Reply with ONLY the JSON object."}


def call_model(chat, messages: list[dict], max_calls: int) -> tuple[dict, int, dict]:
    """Ask for JSON; retry once per bad reply, never exceeding `max_calls` model calls."""
    usage: dict = {"prompt_tokens": 0, "completion_tokens": 0}
    for call in range(1, max_calls + 1):
        text, used = chat(messages if call == 1 else messages + [RETRY_HINT])
        for key in ("prompt_tokens", "completion_tokens"):
            usage[key] += int(used.get(key) or 0)
        if used.get("cost") is not None:
            usage["cost"] = usage.get("cost", 0) + float(used["cost"])
        try:
            return parse_json(text), call, usage
        except LLMError:
            continue
    raise LLMError(f"The model did not return valid JSON after {max_calls} model calls (limit reached)")


def _to_items(raw: dict) -> tuple[list[Item], list[dict]]:
    items, rejected = [], []
    for kind, key in (("finding", "findings"), ("question", "questions")):
        for entry in raw.get(key) or []:
            try:
                ids = [str(i) for i in entry.get("turn_ids", [])]
                if kind == "finding":
                    item = Item("finding", str(entry["topic"]), str(entry["feeling"]), str(entry.get("reason", "")), ids)
                else:
                    item = Item("question", None, "", str(entry.get("reason", "")), ids, text=str(entry["question"]))
                items.append(item)
            except (KeyError, AttributeError, TypeError):
                rejected.append({"kind": kind, "label": "", "reason": "malformed item from the model"})
    return items, rejected


def analyse(turns: list[Turn], roles: dict[str, Role], prompt_text: str | None, chat, max_calls: int) -> dict:
    raw, calls, usage = call_model(chat, build_prompt(turns, roles, prompt_text), max_calls)
    items, rejected = _to_items(raw)
    valid, bad = validate_items(items, turns, roles)
    rejected += [{"kind": r.item.kind, "label": r.item.topic or r.item.text, "reason": r.reason} for r in bad]
    findings = [v for v in valid if v.item.kind == "finding"]
    questions = [
        {"text": v.item.text, "reason": v.item.reason, "quotes": v.quotes}
        for v in valid if v.item.kind == "question"
    ][:MAX_QUESTIONS]
    result = {"topics": group_findings(findings), "questions": questions, "rejected": rejected,
              "llm_calls": calls, "usage": usage, "note": None}
    if not result["topics"] and not questions:
        result["note"] = "The excerpt gave too little evidence for findings or questions."
    return result
