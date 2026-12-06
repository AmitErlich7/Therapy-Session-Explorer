"""Group validated findings by topic while keeping feeling changes visible."""
from therapy_common.models import ValidItem


def group_findings(valid: list[ValidItem]) -> list[dict]:
    by_topic: dict[str, list[dict]] = {}
    for v in valid:
        topic = (v.item.topic or "other").strip().lower()
        by_topic.setdefault(topic, []).append(
            {"feeling": v.item.feeling.strip().lower(), "reason": v.item.reason, "quotes": v.quotes})
    topics = []
    for topic, mentions in by_topic.items():
        mentions.sort(key=lambda m: m["quotes"][0]["start"])  # follow the conversation in time
        feelings = {m["feeling"] for m in mentions}
        topics.append({
            "topic": topic,
            "mentions": mentions,
            "changes_feeling": len(feelings) > 1,
            "feeling_summary": "mixed" if len(feelings) > 1 else mentions[0]["feeling"],
        })
    topics.sort(key=lambda t: t["mentions"][0]["quotes"][0]["start"])
    return topics
