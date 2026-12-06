"""Deepgram speech-to-text with speaker labels, and conversion to our turn format."""
import httpx

from therapy_common.models import Turn


class TranscriptionError(Exception):
    """Message is safe to show to the user."""


class DeepgramClient:
    URL = "https://api.deepgram.com/v1/listen"

    def __init__(self, api_key: str, model: str = "nova-3"):
        if not api_key:
            raise TranscriptionError("DEEPGRAM_API_KEY is not set")
        self._key, self._model = api_key, model
        self.model = model

    def __call__(self, audio: bytes) -> dict:
        params = {"model": self._model, "diarize": "true", "utterances": "true",
                  "punctuate": "true", "smart_format": "true", "language": "en"}
        headers = {"Authorization": f"Token {self._key}", "Content-Type": "audio/wav"}
        try:
            res = httpx.post(self.URL, params=params, headers=headers, content=audio, timeout=300)
        except httpx.HTTPError:
            raise TranscriptionError("Could not reach Deepgram") from None
        if res.status_code in (401, 403):
            raise TranscriptionError("Deepgram rejected the API key")
        if res.status_code == 402:
            raise TranscriptionError("The Deepgram account has no credit left")
        if res.status_code == 429:
            raise TranscriptionError("Deepgram rate limit reached, try again later")
        if res.status_code != 200:
            raise TranscriptionError(f"Deepgram returned HTTP {res.status_code}")
        return res.json()


def turns_from_deepgram(payload: dict) -> list[Turn]:
    """Turn a Deepgram response into ordered turns with ids t1, t2, ..."""
    results = payload.get("results", {})
    utterances = results.get("utterances") or _utterances_from_words(results)
    turns = [
        Turn(f"t{i}", f"speaker_{u.get('speaker', 0)}", u["transcript"].strip(),
             round(float(u["start"]), 2), round(float(u["end"]), 2))
        for i, u in enumerate((u for u in utterances if u.get("transcript", "").strip()), start=1)
    ]
    if not turns:
        raise TranscriptionError("No speech was detected in the audio")
    return turns


def _utterances_from_words(results: dict) -> list[dict]:
    """Fallback: group consecutive words by speaker when Deepgram sent no utterances."""
    try:
        words = results["channels"][0]["alternatives"][0]["words"]
    except (KeyError, IndexError):
        return []
    groups: list[dict] = []
    for w in words:
        speaker = w.get("speaker", 0)
        text = w.get("punctuated_word", w["word"])
        if groups and groups[-1]["speaker"] == speaker:
            groups[-1]["transcript"] += " " + text
            groups[-1]["end"] = w["end"]
        else:
            groups.append({"speaker": speaker, "transcript": text, "start": w["start"], "end": w["end"]})
    return groups
