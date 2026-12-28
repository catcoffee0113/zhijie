"""Compare deterministic gate outcomes across small, reproducible ablations."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from repro.style_loop import gate_check, load_text, save_json, score_chapter


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--original", type=Path, default=Path(__file__).parent / "fixtures" / "chapter_clean.txt")
    parser.add_argument("--candidate", type=Path, default=Path(__file__).parent / "fixtures" / "gate_candidate.txt")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    original = load_text(args.original)
    candidate = load_text(args.candidate)
    unsafe = candidate + "\n作为模型，以下是改写结果。"
    rows = [
        {"name": "baseline_no_gate", "accepted": True, "report": {"skipped": True}},
        {"name": "gate_candidate", "accepted": gate_check(original, candidate, names=("阿禾", "林栖"))["ok"], "report": gate_check(original, candidate, names=("阿禾", "林栖"))},
        {"name": "gate_meta_leak", "accepted": gate_check(original, unsafe, names=("阿禾", "林栖"))["ok"], "report": gate_check(original, unsafe, names=("阿禾", "林栖"))},
    ]
    result = {
        "ok": True,
        "command": "ablation-run",
        "protocol": "deterministic-gate-ablation-v1",
        "inputs": {"original": str(args.original), "candidate": str(args.candidate)},
        "metrics": {"original": score_chapter(original), "candidate": score_chapter(candidate), "rows": rows},
        "warnings": ["gate_is_structural_safety_not_semantic_quality", "no_third_party_detector_claim"],
        "next_action": "inspect rejected candidates and keep the original text on failure",
    }
    if args.output:
        save_json(args.output, result)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
