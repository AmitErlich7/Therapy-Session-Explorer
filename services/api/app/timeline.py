"""Feeling timeline: every verified feeling of a session in time order, with the shifts marked.

Built only from the quotes that already passed the citation check, so it adds no model output."""
from therapy_common.timeutil import format_clock

from .topics import UNCLEAR, feeling_note

NOT_ENOUGH = "Too few feelings were identified to show a change over time."


def build_timeline(result: dict, excerpt_start: float) -> dict:
    moments = []
    for topic in result.get("topics", []):
        for mention in topic["mentions"]:
            at = min(q["start"] for q in mention["quotes"])
            feeling = mention["feeling"].strip().lower()
            moments.append({
                "at": at, "video_clock": format_clock(excerpt_start + at), "topic": topic["topic"],
                "feeling": feeling, "feeling_note": feeling_note(feeling), "reason": mention.get("reason", ""),
                "quotes": mention["quotes"], "shift": None,
            })
    moments.sort(key=lambda moment: (moment["at"], moment["topic"]))

    previous = None  # the last moment whose feeling was clear
    clear_feelings, shifts, same_topic_shifts = [], 0, 0
    for moment in moments:
        if moment["feeling"] in UNCLEAR:
            continue  # an unclear moment is neither a shift nor the baseline for the next one
        if previous is not None and previous["feeling"] != moment["feeling"]:
            moment["shift"] = {"from": previous["feeling"], "from_topic": previous["topic"],
                               "same_topic": previous["topic"] == moment["topic"],
                               "seconds_since": round(moment["at"] - previous["at"], 2)}
            shifts += 1
            same_topic_shifts += moment["shift"]["same_topic"]
        if not clear_feelings or clear_feelings[-1] != moment["feeling"]:
            clear_feelings.append(moment["feeling"])
        previous = moment

    clear_moments = sum(1 for moment in moments if moment["feeling"] not in UNCLEAR)
    return {"moments": moments, "summary": {
        "moments": len(moments), "shifts": shifts, "same_topic_shifts": same_topic_shifts,
        "feelings_in_order": clear_feelings,
        "opening_feeling": clear_feelings[0] if clear_feelings else None,
        "closing_feeling": clear_feelings[-1] if clear_feelings else None,
        "note": NOT_ENOUGH if clear_moments < 2 else None}}
