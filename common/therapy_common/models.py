"""Shared data models used by every service."""
from dataclasses import dataclass, field
from typing import Literal

Role = Literal["client", "therapist"]


@dataclass(frozen=True)
class Turn:
    """One speaker turn. Times are seconds from the start of the excerpt."""
    id: str
    speaker: str
    text: str
    start: float
    end: float


@dataclass
class Item:
    """A finding or follow-up question proposed by the LLM."""
    kind: Literal["finding", "question"]
    topic: str | None
    feeling: str  # e.g. "happy", "sad", "mixed", "unclear"
    reason: str
    turn_ids: list[str] = field(default_factory=list)
    text: str = ""  # the question wording, for kind == "question"


@dataclass
class ValidItem:
    """An item whose citations were checked; quotes are built from the transcript."""
    item: Item
    quotes: list[dict]


@dataclass
class Rejected:
    item: Item
    reason: str
