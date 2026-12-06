"""Request models for the Session API."""
from typing import Literal

from pydantic import BaseModel, field_validator, model_validator

from therapy_common.timeutil import parse_clock

Role = Literal["client", "therapist"]


class TurnIn(BaseModel):
    id: str
    speaker: str
    text: str
    start: float
    end: float

    @model_validator(mode="after")
    def check_times(self):
        if self.start < 0 or self.end < self.start:
            raise ValueError(f"turn {self.id}: end must not be before start")
        return self


def check_roles(roles: dict[str, str], speakers: set[str]) -> None:
    """Every speaker needs a role and at least one must be the client."""
    bad = {r for r in roles.values() if r not in ("client", "therapist")}
    if bad:
        raise ValueError(f"unknown role(s): {sorted(bad)}")
    missing = speakers - set(roles)
    if missing:
        raise ValueError(f"no role given for: {sorted(missing)}")
    if "client" not in roles.values():
        raise ValueError("at least one speaker must be the client")


class ItemIn(BaseModel):
    title: str
    youtube_url: str
    excerpt_start: float  # seconds; "2:12" style text is accepted too
    duration: float
    source: Literal["media", "transcript"]
    media_kind: Literal["full_video", "clip"] | None = None
    turns: list[TurnIn] | None = None
    roles: dict[str, Role] | None = None
    prompt: str | None = None

    @field_validator("excerpt_start", mode="before")
    @classmethod
    def parse_start(cls, value):
        return parse_clock(value) if isinstance(value, str) else value

    @model_validator(mode="after")
    def check_source(self):
        if self.duration <= 0:
            raise ValueError("duration must be positive")
        if self.source == "media" and self.media_kind is None:
            raise ValueError("media items need media_kind: 'full_video' or 'clip'")
        if self.source == "media" and self.roles:
            raise ValueError("roles for media items are confirmed after transcription, "
                             "using POST /sessions/{id}/roles")
        if self.source == "transcript":
            if not self.turns:
                raise ValueError("transcript items need a non-empty 'turns' list")
            ids = [t.id for t in self.turns]
            if len(ids) != len(set(ids)):
                raise ValueError("turn ids must be unique")
            if self.roles:
                check_roles(self.roles, {t.speaker for t in self.turns})
        return self


class RolesIn(BaseModel):
    roles: dict[str, Role]
    prompt: str | None = None
