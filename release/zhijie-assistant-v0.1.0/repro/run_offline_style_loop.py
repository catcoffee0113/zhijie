"""Run the public, model-free style loop on synthetic fixtures."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from repro.style_loop import StyleState, load_text, save_json, score_chapter, update_state


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--chapter", type=Path, default=Path(__file__).parent / "fixtures" / "chapter_cliche.txt")
    parser.add_argument("--state", type=Path)
    parser.add_argument("--chapters", type=int, default=4)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    state = StyleState.from_dict(json.loads(args.state.read_text(encoding="utf-8"))) if args.state and args.state.exists() else StyleState()
    text = load_text(args.chapter)
    records = [update_state(state, text, chapter=state.chapter + 1) for _ in range(max(1, args.chapters))]
    result = {
        "ok": True,
        "command": "repro-run",
        "protocol": "offline-style-loop-v1",
        "inputs": {"chapter": str(args.chapter), "chapters": args.chapters, "state": str(args.state) if args.state else None},
        "metrics": {"initial": score_chapter(text), "records": records, "final_weights": state.weights, "motif_window": state.motif_window},
        "state": state.to_dict(),
        "warnings": ["internal_diagnostic_only", "does_not_measure_third_party_ai_detectors", "synthetic_or_user_supplied_text_only"],
        "next_action": "inspect state transitions and compare an ablation",
    }
    if args.output:
        save_json(args.output, result)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
