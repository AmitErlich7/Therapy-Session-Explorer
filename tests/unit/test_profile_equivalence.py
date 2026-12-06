"""The optimised link building must give byte-identical output to the original code.

tools/profile/baseline_output.sha256 was recorded from the ORIGINAL implementation, before the change,
on the saved input tools/profile/input.json (3000 fictional turns)."""
import importlib.util
from pathlib import Path

PROFILE_DIR = Path(__file__).resolve().parents[2] / "tools" / "profile"


def load_profile_module():
    spec = importlib.util.spec_from_file_location("profile_step", PROFILE_DIR / "profile_step.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_output_matches_hash_recorded_before_the_optimisation():
    module = load_profile_module()
    assert module.output_hash() == (PROFILE_DIR / "baseline_output.sha256").read_text().strip()
    assert len(module.DATA["turns"]) == 3000
