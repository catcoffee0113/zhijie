"""Local, evidence-based fiction workshop. No training or generation on import."""
from pathlib import Path
import hashlib
import json
import os

ROOT = Path(__file__).resolve().parents[1]
STORE = ROOT / "storage" / "multimind"
VERSION = "4.0"

def load(path):
    return Path(path).read_text(encoding="utf-8-sig")

def read(path):
    return json.loads(load(path))

def digest(obj):
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True,
                                     allow_nan=False).encode()).hexdigest()

def atomic(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
    tmp.write_text(text, encoding="utf8")
    tmp.replace(path)

def save(path, obj):
    atomic(path, json.dumps(obj, ensure_ascii=False, indent=1, allow_nan=False))

def require(condition, message):
    if not condition:
        raise ValueError(message)

