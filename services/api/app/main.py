"""Session API: accepts sessions, reports job state, serves transcripts and results."""
import json
import logging
import time
import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import ValidationError

from therapy_common.cache import content_hash
from therapy_common.messaging import JobMessage
from therapy_common.timeutil import LinkBuilder
from therapy_common.tracing import inject_headers, start_span

from .auth import resolve_owner
from .db import Database
from .events import start_event_consumer
from .schemas import ItemIn, RolesIn, check_roles
from .timeline import build_timeline
from .topics import search_topics

log = logging.getLogger(__name__)


@dataclass
class Settings:
    api_keys: dict[str, str] = field(default_factory=dict)  # {key: owner}
    clip_link_seconds: int = 300
    rabbit_url: str | None = None  # None = do not start the events consumer (tests)


def add_links(node, url: str, excerpt_start: float):
    """Add a playback link to every quote (any dict holding turn_id and start)."""
    _add_links(node, LinkBuilder(url, excerpt_start))
    return node


def _add_links(node, links: LinkBuilder) -> None:
    if isinstance(node, dict):
        if "turn_id" in node and "start" in node:
            node["link"] = links.at(node["start"])
        for value in node.values():
            _add_links(value, links)
    elif isinstance(node, list):
        for value in node:
            _add_links(value, links)


def job_view(job: dict) -> dict:
    return {
        "job_id": job["job_id"], "title": job["title"], "stage": job["stage"],
        "status": job["status"], "reason": job["reason"], "source": job["source"],
        "analysis_queued_at": job["analysis_queued_at"],
        "analysis_started_at": job["analysis_started_at"],
        "cache": {"transcription": job["transcription_cache"], "analysis": job["analysis_cache"]},
        "calls": {"deepgram": job["deepgram_calls"], "llm": job["llm_calls"]},
    }


def create_app(settings: Settings, db: Database, storage, publisher) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app):
        storage.ensure_bucket()
        if settings.rabbit_url:
            start_event_consumer(settings.rabbit_url, db)
        yield

    app = FastAPI(title="Therapy Session Explorer", lifespan=lifespan)

    def current_owner(x_api_key: str | None = Header(default=None)) -> str:
        return resolve_owner(settings.api_keys, x_api_key)

    def owned_job(job_id: str, owner: str) -> dict:
        job = db.get_job(job_id)
        if job is None:
            raise HTTPException(404, "No such job")
        if job["owner"] != owner:
            raise HTTPException(403, "This session belongs to another user")
        return job

    def queue_analysis(job: dict, roles: dict, prompt: str | None) -> None:
        """Mark analysis as waiting, then queue it. The queue holds it if the worker is offline."""
        now = time.time()
        with start_span("api.queue_analysis", job["job_id"], **{"analysis.queued_at": now}):
            db.update_job(job["job_id"], roles=json.dumps(roles), prompt=prompt, stage="analysis",
                          status="waiting", reason=None, analysis_queued_at=now, analysis_started_at=None)
            msg = JobMessage(job["job_id"], "analysis", {"transcript_key": job["transcript_key"]},
                             {"owner": job["owner"], "roles": roles, "prompt": prompt, "queued_at": now},
                             inject_headers())
            try:
                publisher.publish("analysis.jobs", msg)
            except Exception as exc:  # noqa: BLE001
                log.error("could not queue analysis for %s: %s", job["job_id"], type(exc).__name__)
                db.update_job(job["job_id"], stage="role_confirmation", status="waiting")
                raise HTTPException(503, "Queue unavailable, try again shortly") from exc

    def create_one(owner: str, index: int, raw: dict, files: dict[str, bytes]) -> dict:
        title = raw.get("title") if isinstance(raw, dict) else None
        try:
            item = ItemIn.model_validate(raw)
        except ValidationError as exc:
            msg = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
            return {"index": index, "title": title, "error": msg}
        job_id = uuid.uuid4().hex
        with start_span("api.submit_session", job_id, source=item.source):
            return _create_validated(owner, index, item, job_id, files)

    def _create_validated(owner, index, item, job_id, files):
        trace = inject_headers()  # saved with the job so a later roles request joins this trace
        base = dict(job_id=job_id, owner=owner, title=item.title, youtube_url=item.youtube_url,
                    excerpt_start=item.excerpt_start, duration=item.duration, source=item.source,
                    media_kind=item.media_kind, trace_context=json.dumps(trace))
        if item.source == "media":
            field_name = f"file_{index}"
            if field_name not in files:
                what = "the full video" if item.media_kind == "full_video" else "the pre-cut clip"
                return {"index": index, "title": item.title,
                        "error": "attachment missing",
                        "attach": f"Attach {what} as form field '{field_name}'"}
            key = f"{owner}/{job_id}/upload"
            storage.put(key, files[field_name])
            db.create_job(**base, stage="media", status="waiting", media_key=key)
            msg = JobMessage(job_id, "media", {"media_key": key},
                             {"owner": owner, "media_kind": item.media_kind,
                              "excerpt_start": item.excerpt_start, "duration": item.duration,
                              "roles": item.roles, "prompt": item.prompt,
                              "content_hash": content_hash(files[field_name])}, trace)
            queue = "media.jobs"
        else:
            key = f"{owner}/{job_id}/transcript.json"
            storage.put(key, json.dumps([t.model_dump() for t in item.turns]).encode())
            db.create_job(**base, stage="role_confirmation", status="waiting", transcript_key=key)
            if item.roles:
                try:
                    queue_analysis(db.get_job(job_id), item.roles, item.prompt)
                except HTTPException as exc:
                    db.update_job(job_id, status="failed", reason=exc.detail)
                    return {"index": index, "title": item.title, "job_id": job_id, "error": exc.detail}
            return {"index": index, "title": item.title, "job_id": job_id}
        try:
            publisher.publish(queue, msg)
        except Exception as exc:  # noqa: BLE001
            log.error("could not queue job %s: %s", job_id, type(exc).__name__)
            db.update_job(job_id, status="failed", reason="Queue unavailable")
            return {"index": index, "title": item.title, "job_id": job_id, "error": "Queue unavailable"}
        return {"index": index, "title": item.title, "job_id": job_id}

    @app.get("/health")
    def health():
        return {"ok": True}

    @app.post("/sessions")
    async def submit_sessions(request: Request, owner: str = Depends(current_owner)):
        files: dict[str, bytes] = {}
        if "multipart/form-data" in request.headers.get("content-type", ""):
            form = await request.form()
            try:
                items = json.loads(form.get("items", "[]"))
            except json.JSONDecodeError:
                raise HTTPException(422, "'items' must be a JSON list") from None
            for name, value in form.multi_items():
                if hasattr(value, "read"):
                    files[name] = await value.read()
        else:
            try:
                items = (await request.json()).get("items", [])
            except Exception:  # noqa: BLE001
                raise HTTPException(422, "Body must be JSON with an 'items' list") from None
        if not isinstance(items, list) or not items:
            raise HTTPException(422, "'items' must be a non-empty list")
        results = await run_in_threadpool(
            lambda: [create_one(owner, i, raw, files) for i, raw in enumerate(items)])
        return {"results": results}

    @app.get("/sessions")
    def list_sessions(owner: str = Depends(current_owner)):
        return {"sessions": [job_view(j) for j in db.list_jobs(owner)]}

    @app.get("/jobs/{job_id}")
    def job_status(job_id: str, owner: str = Depends(current_owner)):
        return job_view(owned_job(job_id, owner))

    @app.get("/sessions/{job_id}/transcript")
    def get_transcript(job_id: str, owner: str = Depends(current_owner)):
        job = owned_job(job_id, owner)
        if not job["transcript_key"]:
            raise HTTPException(409, "Transcript not ready yet")
        turns = json.loads(storage.get(job["transcript_key"]))
        links = LinkBuilder(job["youtube_url"], job["excerpt_start"])
        for turn in turns:
            turn["link"] = links.at(turn["start"])
        return {"job_id": job_id, "title": job["title"], "turns": turns}

    @app.post("/sessions/{job_id}/roles")
    def confirm_roles(job_id: str, body: RolesIn, owner: str = Depends(current_owner)):
        job = owned_job(job_id, owner)
        if not job["transcript_key"]:
            raise HTTPException(409, "Transcript not ready yet; roles can be confirmed once it is")
        turns = json.loads(storage.get(job["transcript_key"]))
        try:
            check_roles(body.roles, {t["speaker"] for t in turns})
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        # This is a new request, so link its work to the trace the job started in.
        original_trace = json.loads(job["trace_context"] or "{}")
        with start_span("api.confirm_roles", job_id, original_trace):
            queue_analysis(job, body.roles, body.prompt)
        return job_view(db.get_job(job_id))

    @app.get("/sessions/{job_id}/result")
    def get_result(job_id: str, owner: str = Depends(current_owner)):
        job = owned_job(job_id, owner)
        if not job["result_key"]:
            raise HTTPException(409, "Result not ready yet")
        result = add_links(json.loads(storage.get(job["result_key"])), job["youtube_url"], job["excerpt_start"])
        result["session"] = {"title": job["title"], "youtube_url": job["youtube_url"],
                             "excerpt_start": job["excerpt_start"]}
        return result

    @app.get("/sessions/{job_id}/timeline")
    def feeling_timeline(job_id: str, owner: str = Depends(current_owner)):
        """How the client's feelings moved through the session, with each shift marked."""
        job = owned_job(job_id, owner)
        if not job["result_key"]:
            raise HTTPException(409, "Result not ready yet")
        result = add_links(json.loads(storage.get(job["result_key"])), job["youtube_url"], job["excerpt_start"])
        timeline = build_timeline(result, job["excerpt_start"])
        timeline["session"] = {"job_id": job_id, "title": job["title"], "youtube_url": job["youtube_url"],
                               "excerpt_start": job["excerpt_start"]}
        return timeline

    @app.get("/topics")
    def find_topic(q: str = Query(...), owner: str = Depends(current_owner)):
        """Examples of a topic across the caller's own sessions, each with its session title."""
        if not q.strip():
            raise HTTPException(422, "Give a topic or word to look for, e.g. ?q=work")
        entries, not_ready = [], 0
        for job in db.list_jobs(owner):
            if not job["result_key"]:
                not_ready += 1  # analysis not finished (or failed): nothing to search yet
                continue
            result = add_links(json.loads(storage.get(job["result_key"])), job["youtube_url"], job["excerpt_start"])
            entries.append((job, result))
        return {"query": q.strip(), "sessions_searched": len(entries), "not_ready": not_ready,
                "results": search_topics(q, entries)}

    @app.get("/sessions/{job_id}/clip-link")
    def clip_link(job_id: str, owner: str = Depends(current_owner)):
        job = owned_job(job_id, owner)
        if job["source"] != "media" or not job["media_key"]:
            raise HTTPException(404, "No stored clip for this session (transcript-only sessions use the YouTube link)")
        url = storage.presign(job["media_key"], settings.clip_link_seconds)
        return {"url": url, "expires_in": settings.clip_link_seconds}

    return app
