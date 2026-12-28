"""Validate the public release package without network or model access."""
from __future__ import annotations

import compileall
import json
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REQUIRED = (
    "README.md",
    "AGENTS.md",
    "ZHIJIE_ASSISTANT.md",
    "config.example.json",
    "pyproject.toml",
    "source/demo_genesis_v4.py",
    "source/multimind/genesis/v4.py",
    "source/multimind/production/style.py",
    "verify.py",
)
FORBIDDEN_PARTS = ("storage", "_backups", "_deai_lab", ".dpapi", ".sqlite", ".pt")


def clear_bytecode() -> None:
    for path in list(ROOT.rglob("__pycache__")):
        if path.is_dir():
            shutil.rmtree(path, ignore_errors=True)
    for path in list(ROOT.rglob("*.pyc")):
        if path.is_file():
            path.unlink(missing_ok=True)


def main() -> int:
    clear_bytecode()
    missing = [p for p in REQUIRED if not (ROOT / p).is_file()]
    forbidden = []
    absolute = []
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(ROOT).as_posix()
        if any(part in rel.lower() for part in FORBIDDEN_PARTS):
            forbidden.append(rel)
        if rel == "scripts/verify_release.py":
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        if re.search(r"[A-Za-z]:\\\\|/Users/|/home/|D:\\\\|C:\\\\", text):
            absolute.append(rel)
    compile_ok = compileall.compile_dir(str(ROOT / "source"), quiet=1, maxlevels=20)
    clear_bytecode()
    report = {
        "ok": bool(compile_ok and not missing and not forbidden and not absolute),
        "required_files": len(REQUIRED),
        "forbidden_files": forbidden,
        "files_with_absolute_paths": absolute,
        "compileall": bool(compile_ok),
        "bytecode_cleaned": True,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
