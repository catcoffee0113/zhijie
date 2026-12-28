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
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from multimind.production.style import extract_style_profile, save_style_profile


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
        runpy.run_path(str(Path(__file__).parent / "source" / "demo_genesis_v4.py"), run_name="__main__")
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
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
