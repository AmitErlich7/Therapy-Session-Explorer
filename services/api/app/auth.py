"""API-key authentication: each key maps to one owner (a test user)."""
from fastapi import HTTPException


def parse_api_keys(text: str) -> dict[str, str]:
    """Parse "alice:key1,bob:key2" into {key: owner}."""
    keys = {}
    for pair in filter(None, (p.strip() for p in text.split(","))):
        owner, _, key = pair.partition(":")
        if owner and key:
            keys[key] = owner
    return keys


def resolve_owner(keys: dict[str, str], api_key: str | None) -> str:
    owner = keys.get(api_key or "")
    if owner is None:
        raise HTTPException(status_code=401, detail="Missing or invalid X-API-Key")
    return owner
