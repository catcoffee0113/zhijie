"""Small offline command surface for the public Zhijie assistant release."""
from __future__ import annotations

import argparse
import json
import re
import runpy
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "source"
for item in (ROOT, SRC):
    if str(item) not in sys.path:
        sys.path.insert(0, str(item))

from multimind.production.style import extract_style_profile, save_style_profile
from repro.style_loop import (
    StyleState,
    gate_check,
    load_text,
    make_bias_map,
    record_dpo,
    save_json,
    score_chapter,
    update_state,
)


def emit(value: dict[str, Any]) -> int:
    print(json.dumps(value, ensure_ascii=False, indent=2))
    return 0 if value.get("ok", False) else 1


def init_project(path: Path) -> int:
    path.mkdir(parents=True, exist_ok=True)
    for name in ("chapters", "runs", "checkpoints"):
        (path / name).mkdir(exist_ok=True)
    files = {
        "project.json": {"name": path.name, "version": "1", "model_enabled": False},
        "world.json": {"version": "0", "entities": [], "rules": [], "accepted_decisions": []},
        "outline.json": {"volumes": []},
    }
    changed = []
    for name, data in files.items():
        target = path / name
        if not target.exists():
            target.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            changed.append(str(target))
    return emit({"ok": True, "command": "init", "project": str(path), "changed_files": changed, "warnings": [], "next_action": "review project.json and world.json"})


def status(path: Path) -> int:
    if not path.is_dir():
        return emit({"ok": False, "command": "status", "project": str(path), "warnings": ["project_missing"]})
    files = sorted(p.relative_to(path).as_posix() for p in path.rglob("*") if p.is_file())
    return emit({"ok": True, "command": "status", "project": str(path), "files": files, "warnings": [], "next_action": "run validate before writing"})


def validate(path: Path) -> int:
    required = ["project.json", "world.json", "outline.json", "chapters", "runs", "checkpoints"]
    missing = [name for name in required if not (path / name).exists()]
    return emit({"ok": not missing, "command": "validate", "project": str(path), "missing": missing, "warnings": [], "next_action": "repair missing structure" if missing else "ready for author review"})


def review(path: Path) -> int:
    text = path.read_text(encoding="utf-8")
    patterns = {
        "malformed_quote": r"[“「『][^”」』\n]{1,500}[\"']",
        "vague_wrapper": r"一种近乎|某种|说不清道不明的",
        "transition_tic": r"紧接着|话音刚落|顿了顿",
        "em_dash": r"——",
        "simile": r"像是|仿佛|宛如|如同|似的",
        "not_but": r"(?:不是|不像|不似)[^。！？\n]{1,25}(?:而是|倒像|倒是|，是)",
    }
    counts = {name: len(re.findall(pattern, text)) for name, pattern in patterns.items()}
    return emit({"ok": True, "command": "humanize-review", "file": str(path), "chars": len(text), "metrics": counts, "changed": False, "warnings": ["internal_diagnostics_only", "no_third_party_detector_claim"], "next_action": "review flagged passages and preserve original"})


def state_init(path: Path) -> int:
    state = StyleState()
    save_json(path, state.to_dict())
    return emit({"ok": True, "command": "style-state-init", "output": str(path), "changed_files": [str(path)], "state": state.to_dict(), "warnings": [], "next_action": "run style-update with a reviewed chapter"})


def style_score(chapter: Path) -> int:
    return emit({"ok": True, "command": "style-score", "chapter": str(chapter), "metrics": score_chapter(load_text(chapter)), "warnings": ["internal_diagnostic_only"], "next_action": "compare with an ablation or author review"})


def style_update(chapter: Path, state_path: Path, output: Path | None) -> int:
    state = StyleState.from_dict(json.loads(state_path.read_text(encoding="utf-8"))) if state_path.exists() else StyleState()
    record = update_state(state, load_text(chapter))
    save_json(state_path, state.to_dict())
    result = {"ok": True, "command": "style-update", "chapter": str(chapter), "state": str(state_path), "record": record, "changed_files": [str(state_path)], "warnings": ["state_update_is_not_model_training"], "next_action": "review weights before next generation"}
    if output:
        save_json(output, result)
        result["changed_files"].append(str(output))
    return emit(result)


def style_bias(state_path: Path, token_map_path: Path) -> int:
    state = StyleState.from_dict(json.loads(state_path.read_text(encoding="utf-8")))
    token_map = json.loads(token_map_path.read_text(encoding="utf-8"))
    bias = make_bias_map(state, token_map=token_map, protected=("阿禾", "林栖"))
    return emit({"ok": True, "command": "style-bias", "state": str(state_path), "token_map": str(token_map_path), "bias": bias, "warnings": ["fake_token_ids", "bias_is_probabilistic_not_hard_ban"], "next_action": "verify a real /tokenize trace before production use"})


def gate_command(original: Path, candidate: Path) -> int:
    report = gate_check(load_text(original), load_text(candidate), names=("阿禾", "林栖"))
    return emit({"ok": True, "command": "gate-check", "original": str(original), "candidate": str(candidate), "report": report, "warnings": ["gate_is_structural_safety_not_semantic_quality"], "next_action": "keep original when report.ok is false"})


def dpo_command(path: Path, chapter: int, chosen: Path, rejected: Path) -> int:
    payload = record_dpo(path, chapter=chapter, chosen=load_text(chosen), rejected=load_text(rejected))
    return emit({"ok": True, "command": "dpo-record", "output": str(path), "record": payload, "changed_files": [str(path)], "warnings": ["jsonl_is_preference_data_only", "no_adapter_training_performed"], "next_action": "review the pair before any future training"})


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="zhijie")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("status", "validate", "resume"):
        p = sub.add_parser(name)
        p.add_argument("project", type=Path)
    sub.add_parser("genesis")
    p = sub.add_parser("init")
    p.add_argument("project", type=Path)
    p = sub.add_parser("style-profile")
    p.add_argument("source", type=Path)
    p.add_argument("output", type=Path)
    p = sub.add_parser("humanize-review")
    p.add_argument("chapter", type=Path)
    for name in ("outline", "chapter"):
        p = sub.add_parser(name)
        p.add_argument("project", type=Path)
        p.add_argument("input", type=Path)
    p = sub.add_parser("style-state-init")
    p.add_argument("output", type=Path)
    p = sub.add_parser("style-score")
    p.add_argument("chapter", type=Path)
    p = sub.add_parser("style-update")
    p.add_argument("chapter", type=Path)
    p.add_argument("state", type=Path)
    p.add_argument("--output", type=Path)
    p = sub.add_parser("style-bias")
    p.add_argument("state", type=Path)
    p.add_argument("token_map", type=Path)
    p = sub.add_parser("gate-check")
    p.add_argument("original", type=Path)
    p.add_argument("candidate", type=Path)
    p = sub.add_parser("dpo-record")
    p.add_argument("output", type=Path)
    p.add_argument("chapter", type=int)
    p.add_argument("chosen", type=Path)
    p.add_argument("rejected", type=Path)
    sub.add_parser("repro-run")
    sub.add_parser("ablation-run")
    args = parser.parse_args(argv)
    if args.command == "init":
        return init_project(args.project)
    if args.command == "status":
        return status(args.project)
    if args.command == "validate":
        return validate(args.project)
    if args.command == "resume":
        return emit({"ok": True, "command": "resume", "project": str(args.project), "warnings": ["resume_requires_author_review"], "next_action": "inspect checkpoints before continuing"})
    if args.command == "genesis":
        runpy.run_path(str(ROOT / "source" / "demo_genesis_v4.py"), run_name="__main__")
        return 0
    if args.command == "style-profile":
        profile = extract_style_profile(args.source.read_text(encoding="utf-8"), name=args.output.stem, source="author-provided")
        save_style_profile(profile, args.output)
        return emit({"ok": True, "command": "style-profile", "output": str(args.output), "warnings": ["sample_text_is_not_world_knowledge"], "next_action": "review profile before use"})
    if args.command == "humanize-review":
        return review(args.chapter)
    if args.command in ("outline", "chapter"):
        if not args.project.is_dir() or not args.input.is_file():
            return emit({"ok": False, "command": args.command, "project": str(args.project), "warnings": ["project_or_input_missing"]})
        return emit({"ok": True, "command": args.command, "project": str(args.project), "input": str(args.input), "changed_files": [], "warnings": ["author_confirmation_required", "offline_protocol_only"], "next_action": "review input and explicitly authorize write"})
    if args.command == "style-state-init":
        return state_init(args.output)
    if args.command == "style-score":
        return style_score(args.chapter)
    if args.command == "style-update":
        return style_update(args.chapter, args.state, args.output)
    if args.command == "style-bias":
        return style_bias(args.state, args.token_map)
    if args.command == "gate-check":
        return gate_command(args.original, args.candidate)
    if args.command == "dpo-record":
        return dpo_command(args.output, args.chapter, args.chosen, args.rejected)
    if args.command == "repro-run":
        from repro.run_offline_style_loop import main as run_main
        return run_main([])
    if args.command == "ablation-run":
        from repro.run_gate_ablation import main as run_main
        return run_main([])
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
