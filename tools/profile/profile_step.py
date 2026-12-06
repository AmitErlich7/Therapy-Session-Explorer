"""Profile the step that adds playback links to every quote in a result (api/app/main.py: add_links).

    python tools/profile/profile_step.py --label before     # profile and save results/before.txt
    python tools/profile/profile_step.py --label after
    python tools/profile/profile_step.py --save-baseline     # record the output hash of the ORIGINAL code
    python tools/profile/profile_step.py --check             # does the current output match the baseline?
"""
import argparse
import cProfile
import copy
import hashlib
import io
import json
import pstats
import sys
import time
from pathlib import Path

HERE = Path(__file__).parent
sys.path[:0] = [str(HERE.parents[1] / "common"), str(HERE.parents[1])]

from services.api.app.main import add_links  # noqa: E402

DATA = json.loads((HERE / "input.json").read_text())
URL, START = DATA["url"], DATA["excerpt_start"]
# A result in the shape the analysis worker stores: every turn appears as a client quote.
RESULT = {"topics": [{"topic": "work", "mentions": [
    {"feeling": "mixed", "quotes": [{"turn_id": t["id"], "start": t["start"], "text": t["text"]}]}
    for t in DATA["turns"]]}]}
RUNS = 20


def output_hash() -> str:
    out = add_links(copy.deepcopy(RESULT), URL, START)
    return hashlib.sha256(json.dumps(out, sort_keys=True).encode()).hexdigest()


def best_wall_ms() -> float:
    times = []
    for _ in range(RUNS):
        data = copy.deepcopy(RESULT)  # copying is outside the timed part
        t0 = time.perf_counter()
        add_links(data, URL, START)
        times.append(time.perf_counter() - t0)
    return min(times) * 1000


def profile_text() -> tuple[str, float]:
    profiler = cProfile.Profile()
    data = copy.deepcopy(RESULT)
    profiler.enable()
    add_links(data, URL, START)
    profiler.disable()
    buf = io.StringIO()
    stats = pstats.Stats(profiler, stream=buf).sort_stats("cumulative")
    stats.print_stats(8)
    return buf.getvalue(), stats.total_tt


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--label")
    ap.add_argument("--save-baseline", action="store_true")
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    baseline = HERE / "baseline_output.sha256"
    if args.save_baseline:
        baseline.write_text(output_hash() + "\n")
        print("baseline saved:", baseline.read_text().strip()[:16], "...")
    if args.check:
        same = baseline.read_text().strip() == output_hash()
        print("output identical to baseline:", same)
        sys.exit(0 if same else 1)
    if args.label:
        text, total = profile_text()
        wall = best_wall_ms()
        report = (f"label: {args.label}\nquotes processed: {len(DATA['turns'])}\n"
                  f"best wall time over {RUNS} runs: {wall:.2f} ms\ncProfile total time: {total * 1000:.2f} ms\n\n{text}")
        (HERE / "results").mkdir(exist_ok=True)
        (HERE / "results" / f"{args.label}.txt").write_text(report)
        print(report)


if __name__ == "__main__":
    main()
