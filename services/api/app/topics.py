"""Find a topic across one user's analysed sessions."""

UNCLEAR = {"", "unclear", "unknown"}


def feeling_note(feeling: str) -> str | None:
    """Say plainly when the model could not read the client's feeling."""
    if feeling in UNCLEAR:
        return "The model could not tell how the client felt here."
    if feeling == "mixed":
        return "The client expressed mixed feelings here."
    return None


def _topic_matches(needle: str, label: str) -> bool:
    return needle in label or (len(label) >= 3 and label in needle)


def _text_matches(needle: str, mention: dict) -> bool:
    texts = [mention.get("reason", "")] + [q.get("text", "") for q in mention.get("quotes", [])]
    return any(needle in t.lower() for t in texts)


def search_topics(query: str, entries: list[tuple[dict, dict]]) -> list[dict]:
    """`entries` are (job row, analysis result with links) pairs, oldest session first.

    A topic label match returns the whole topic; otherwise only the mentions whose quote or reason
    contains the words are returned, under their topic."""
    needle = query.strip().lower()
    found = []
    for job, result in entries:
        session = {"job_id": job["job_id"], "title": job["title"], "youtube_url": job["youtube_url"],
                   "excerpt_start": job["excerpt_start"]}
        for topic in result.get("topics", []):
            if _topic_matches(needle, topic["topic"]):
                matched_on, mentions = "topic", topic["mentions"]
            else:
                matched_on, mentions = "text", [m for m in topic["mentions"] if _text_matches(needle, m)]
            if not mentions:
                continue
            feelings = {m["feeling"] for m in mentions}
            found.append({
                "session": session, "topic": topic["topic"], "matched_on": matched_on,
                "feeling_summary": "mixed" if len(feelings) > 1 else next(iter(feelings)),
                "changes_feeling": len(feelings) > 1,
                "mentions": [{**m, "feeling_note": feeling_note(m["feeling"])} for m in mentions],
            })
    return found
