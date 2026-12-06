"""OpenRouter chat client and JSON handling. Error messages are safe to show to users."""
import json
import re

import httpx


class LLMError(Exception):
    pass


def parse_json(text: str) -> dict:
    """Parse the model's reply, tolerating a ```json fence around it."""
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError:
        raise LLMError("The model reply was not valid JSON") from None
    if not isinstance(data, dict):
        raise LLMError("The model reply was not a JSON object")
    return data


class OpenRouterClient:
    URL = "https://openrouter.ai/api/v1/chat/completions"

    def __init__(self, api_key: str, model: str, reasoning_effort: str = "minimal"):
        """`reasoning_effort`: some models make reasoning mandatory, so "minimal" keeps it cheap.
        Pass "" for models that do not accept the setting."""
        if not api_key:
            raise LLMError("OPENROUTER_API_KEY is not set")
        self._key, self.model, self._effort = api_key, model, reasoning_effort

    def __call__(self, messages: list[dict]) -> tuple[str, dict]:
        body = {"model": self.model, "messages": messages, "temperature": 0.2, "max_tokens": 2500,
                "response_format": {"type": "json_object"},
                "provider": {"require_parameters": True}}
        if self._effort:
            body["reasoning"] = {"effort": self._effort}
        try:
            res = httpx.post(self.URL, json=body, headers={"Authorization": f"Bearer {self._key}"}, timeout=120)
        except httpx.HTTPError:
            raise LLMError("Could not reach OpenRouter") from None
        if res.status_code in (401, 403):
            raise LLMError("OpenRouter rejected the API key")
        if res.status_code == 402:
            raise LLMError("The OpenRouter balance is too low")
        if res.status_code == 429:
            raise LLMError("OpenRouter rate limit reached, try again later")
        if res.status_code != 200:
            raise LLMError(f"OpenRouter returned HTTP {res.status_code}")
        data = res.json()
        try:
            return data["choices"][0]["message"]["content"] or "", data.get("usage", {})
        except (KeyError, IndexError, TypeError):
            raise LLMError("OpenRouter returned an unexpected response") from None
