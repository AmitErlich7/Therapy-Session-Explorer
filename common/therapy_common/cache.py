"""Cache keys for transcripts and analysis results. Every key starts with the owner."""
import hashlib
import json


def content_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _digest(*parts) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:32]


def transcript_cache_key(owner: str, media_hash: str, media_kind: str, excerpt_start: float,
                         duration: float, stt_model: str) -> str:
    """Same media (and, for a full video, the same cut) and speech model -> same transcript."""
    cut = [float(excerpt_start), float(duration)] if media_kind == "full_video" else None
    return f"cache/{owner}/transcripts/{_digest(media_hash, media_kind, cut, stt_model)}.json"


def analysis_cache_key(owner: str, transcript_hash: str, roles: dict, prompt: str | None,
                       llm_model: str, prompt_version: str) -> str:
    """Same transcript, roles, instruction, model and built-in prompt -> same analysis."""
    return f"cache/{owner}/analysis/{_digest(transcript_hash, roles, (prompt or '').strip(), llm_model, prompt_version)}.json"


def cache_get(storage, key: str) -> bytes | None:
    return storage.get(key) if storage.exists(key) else None
