"""Create the saved, fictional profiling input. Deterministic: the same file every run."""
import json
import random
from pathlib import Path

OUT = Path(__file__).parent / "input.json"
rng = random.Random(7)
WORDS = "work shop quiet tired happy sad train closing alone family morning week manager shift customer".split()


def sentence(n):
    return " ".join(rng.choice(WORDS) for _ in range(n)).capitalize() + "."


def main(turns=3000):
    clock, rows = 0.0, []
    for i in range(1, turns + 1):
        speaker = i % 2
        text = sentence(rng.randint(4, 14))
        start, end = round(clock, 2), round(clock + 1 + len(text) * 0.05, 2)
        rows.append({"id": f"t{i}", "speaker": f"speaker_{speaker}", "text": text, "start": start, "end": end})
        clock = end + 0.4
    OUT.write_text(json.dumps({"turns": rows,
                               "url": "https://www.youtube.com/watch?v=abc123", "excerpt_start": 132.0}))
    print(f"wrote {OUT} ({len(rows)} turns, {OUT.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
