"""Submit the three chosen excerpts to the running API as local-file uploads.

Usage:
    python tools/submit_sessions.py <media_dir> [--kind full_video|clip] [--api http://localhost:8000]

Looks for <media_dir>/session-1.mp4, session-2.mp4, session-3.mp4 (any extension).
The API key is read from the API_KEY environment variable (default: ka, the example key).
`full_video` means the file is the whole YouTube video and the API cuts the excerpt;
`clip` means the file already is the excerpt.
"""
import argparse
import json
import os
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("media_dir")
    ap.add_argument("--kind", choices=["full_video", "clip"], default="full_video")
    ap.add_argument("--api", default="http://localhost:8000")
    args = ap.parse_args()

    sessions = json.loads((ROOT / "sessions.json").read_text(encoding="utf-8"))
    items, files = [], {}
    for s in sessions:
        found = sorted(Path(args.media_dir).glob(f"{s['id']}.*"))
        if not found:
            print(f"skipping {s['id']}: no file named {s['id']}.* in {args.media_dir}")
            continue
        index = len(items)
        items.append({"title": s["title"], "youtube_url": s["youtube_url"],
                      "excerpt_start": s["start_seconds"], "duration": s["duration_seconds"],
                      "source": "media", "media_kind": args.kind})
        files[f"file_{index}"] = (found[0].name, found[0].read_bytes())
    if not items:
        print("nothing to submit")
        return 1
    resp = httpx.post(f"{args.api}/sessions", headers={"X-API-Key": os.environ.get("API_KEY", "ka")},
                      data={"items": json.dumps(items)}, files=files, timeout=600)
    print(resp.status_code)
    print(json.dumps(resp.json(), indent=2))
    return 0 if resp.is_success else 1


if __name__ == "__main__":
    sys.exit(main())
