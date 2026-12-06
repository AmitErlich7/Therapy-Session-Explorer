"""Generate requestly/therapy-session-explorer.postman_collection.json (importable into Requestly)."""
import json
from pathlib import Path

HDR = [{"key": "X-API-Key", "value": "{{apiKey}}"}]
JSON_HDR = HDR + [{"key": "Content-Type", "value": "application/json"}]


def req(name, method, path, desc, headers=HDR, body=None, query=None):
    url = {"raw": "{{baseUrl}}" + path + ("?" + "&".join(f"{k}={v}" for k, v in query.items()) if query else ""),
           "host": ["{{baseUrl}}"], "path": [p for p in path.split("/") if p]}
    if query:
        url["query"] = [{"key": k, "value": v} for k, v in query.items()]
    r = {"method": method, "header": headers, "url": url, "description": desc}
    if body:
        r["body"] = body
    return {"name": name, "request": r}


def raw(obj):
    return {"mode": "raw", "raw": json.dumps(obj, indent=2), "options": {"raw": {"language": "json"}}}


media_item = {"title": "CBT first session (Dr Judith Johnson)", "youtube_url": "https://www.youtube.com/watch?v=7LD8iC4NqXM",
              "excerpt_start": "2:12", "duration": 206, "source": "media", "media_kind": "full_video"}
transcript_item = {"title": "Tiny example", "youtube_url": "https://www.youtube.com/watch?v=7LD8iC4NqXM",
                   "excerpt_start": 132, "duration": 20, "source": "transcript",
                   "turns": [{"id": "t1", "speaker": "A", "text": "How has work been?", "start": 0, "end": 3},
                             {"id": "t2", "speaker": "B", "text": "Stressful. I keep worrying I will get fired.", "start": 3, "end": 9}],
                   "roles": {"A": "therapist", "B": "client"}}

collection = {
    "info": {"name": "Therapy Session Explorer",
             "description": "Start the stack with `docker compose up --build -d`, then set the collection variables: "
                            "baseUrl (default http://localhost:8000), apiKey (a key from API_KEYS in .env), jobId (from the submit response).",
             "schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json"},
    "variable": [{"key": "baseUrl", "value": "http://localhost:8000"},
                 {"key": "apiKey", "value": "ka"},
                 {"key": "jobId", "value": "PASTE_JOB_ID_HERE"}],
    "item": [
        {"name": "1. Submit", "item": [
            req("Submit local media file (full video, API cuts the excerpt)", "POST", "/sessions",
                "Multipart: 'items' is a JSON list; attach the video as file_0 (file_N matches item N). "
                "Pick the file in the body tab: for a pre-cut excerpt use media_kind 'clip' instead.",
                body={"mode": "formdata", "formdata": [
                    {"key": "items", "type": "text", "value": json.dumps([media_item])},
                    {"key": "file_0", "type": "file", "src": "videos/session-1.mp4"}]}),
            req("Submit transcript only (no media, roles given up front)", "POST", "/sessions",
                "Skips media and transcription; analysis starts straight away because roles are included.",
                headers=JSON_HDR, body=raw({"items": [transcript_item]})),
        ]},
        {"name": "2. Follow the job", "item": [
            req("List my sessions", "GET", "/sessions", "Only the caller's own sessions."),
            req("Job status", "GET", "/jobs/{{jobId}}", "stage, status, cache hit/miss, number of Deepgram/LLM calls."),
            req("Transcript with speakers", "GET", "/sessions/{{jobId}}/transcript",
                "Available once transcription finished; each turn has a YouTube link."),
            req("Confirm roles (starts analysis)", "POST", "/sessions/{{jobId}}/roles",
                "Change speaker names to those in the transcript. Add a 'prompt' to change the analysis (reuses the transcript).",
                headers=JSON_HDR, body=raw({"roles": {"speaker_0": "therapist", "speaker_1": "client"}})),
        ]},
        {"name": "3. Results", "item": [
            req("Result: topics, feelings, questions", "GET", "/sessions/{{jobId}}/result",
                "Every finding has client quotes with timestamped links."),
            req("Feeling timeline", "GET", "/sessions/{{jobId}}/timeline", "Own feature: feelings in time order, shifts marked."),
            req("Search a topic across my sessions", "GET", "/topics", "Examples of a topic across the caller's sessions.",
                query={"q": "work"}),
            req("Private clip link (expires in 300 s)", "GET", "/sessions/{{jobId}}/clip-link",
                "Only for sessions submitted as media."),
        ]},
        {"name": "4. Errors to try", "item": [
            req("No API key (401)", "GET", "/sessions", "Expect 401.", headers=[]),
            req("Another user's session (403)", "GET", "/jobs/{{jobId}}",
                "Set apiKey to the other user's key (for example kb) to get 403.", headers=[{"key": "X-API-Key", "value": "kb"}]),
            req("Unknown job (404)", "GET", "/jobs/does-not-exist", "Expect 404."),
        ]},
        req("Health", "GET", "/health", "No key needed.", headers=[]),
    ],
}

out = Path(__file__).resolve().parent.parent / "requestly" / "therapy-session-explorer.postman_collection.json"
out.write_text(json.dumps(collection, indent=2), encoding="utf-8")
print("wrote", out)
