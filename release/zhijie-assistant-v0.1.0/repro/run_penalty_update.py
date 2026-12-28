"""Exercise tokenizer-aware bias construction with a deterministic fake tokenizer."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from repro.style_loop import StyleState, load_text, make_bias_map, save_json, update_state


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--chapter", type=Path, default=Path(__file__).parent / "fixtures" / "chapter_cliche.txt")
    parser.add_argument("--token-map", type=Path, default=Path(__file__).parent / "fixtures" / "token_map.json")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    token_map = json.loads(args.token_map.read_text(encoding="utf-8"))
    state = StyleState()
    update_state(state, load_text(args.chapter), chapter=1)
    bias = make_bias_map(state, token_map=token_map, protected=("阿禾", "林栖"), motifs=("仿佛",), retired=("喉结",))
    result = {
        "ok": True,
        "command": "style-bias",
        "protocol": "fake-tokenizer-bias-v1",
        "inputs": {"chapter": str(args.chapter), "token_map": str(args.token_map)},
        "metrics": {"state_weights": state.weights, "bias": bias},
        "warnings": ["fake_token_ids", "real_runtime_requires_llama_server_tokenize", "bias_is_probabilistic_not_hard_ban"],
        "next_action": "repeat with a real /tokenize endpoint only after reviewing protected terms",
    }
    if args.output:
        save_json(args.output, result)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
