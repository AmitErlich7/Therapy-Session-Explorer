"""Check LLM citations against the stored transcript."""
from .models import Item, Rejected, Role, Turn, ValidItem


def validate_items(
    items: list[Item], turns: list[Turn], roles: dict[str, Role]
) -> tuple[list[ValidItem], list[Rejected]]:
    """Keep items backed by client turns; reject the rest with a reason.

    Quotes, speakers and times come from `turns`, never from the item itself.
    """
    by_id = {t.id: t for t in turns}
    kept: list[ValidItem] = []
    rejected: list[Rejected] = []
    for item in items:
        if not item.turn_ids:
            rejected.append(Rejected(item, "no client turn cited"))
            continue
        missing = [i for i in item.turn_ids if i not in by_id]
        if missing:
            rejected.append(Rejected(item, f"unknown turn id: {', '.join(missing)}"))
            continue
        client_turns = [by_id[i] for i in item.turn_ids if roles.get(by_id[i].speaker) == "client"]
        if not client_turns:
            rejected.append(Rejected(item, "therapist turn used as client evidence"))
            continue
        quotes = [
            {"turn_id": t.id, "speaker": t.speaker, "text": t.text, "start": t.start, "end": t.end}
            for t in client_turns
        ]
        kept.append(ValidItem(item, quotes))
    return kept, rejected
