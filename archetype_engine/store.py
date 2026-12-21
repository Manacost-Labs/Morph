"""Where knowledge lives on disk.

`data` ships with the code: cards, rules, names, known decks. `state` is what a running installation
learns: learned.json. They are the same folder unless MORPH_STATE points elsewhere (a volume in Docker).
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
from pathlib import Path

try:
    import fcntl
except ImportError:  # Windows: a single editor is assumed
    fcntl = None

DATA = Path(__file__).resolve().parent.parent / "data"


class Store:
    def __init__(self, data: Path | None = None, state: Path | None = None):
        self.data = Path(data) if data else DATA
        configured = os.environ.get("MORPH_STATE") if data is None else None
        self.state = Path(state or configured or self.data)

    @property
    def learned_path(self) -> Path:
        return self.state / "learned.json"

    def read(self, *parts: str):
        return json.loads(self.data.joinpath(*parts).read_text(encoding="utf-8"))

    def learned(self) -> dict:
        """Archetypes confirmed through the learning loop, oldest first."""
        path = self.learned_path
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    def files(self) -> list[Path]:
        """Everything that affects answers."""
        found = [self.data / "cards.json", self.data / "formats.json", self.learned_path]
        for pattern in ("rules/*/*.json", "names/*.json", "decks/*.jsonl"):
            found += sorted(self.data.glob(pattern))
        return [path for path in found if path.exists()]

    def version(self) -> str:
        """Short fingerprint of the knowledge."""
        digest = hashlib.sha256()
        for path in self.files():
            digest.update(path.name.encode() + b"\0" + path.read_bytes())
        return digest.hexdigest()[:10]

    @contextlib.contextmanager
    def editing(self):
        """One editor at a time: reading, checking and saving learned.json is a single step."""
        self.state.mkdir(parents=True, exist_ok=True)
        with (self.state / ".lock").open("w") as lock:
            if fcntl:
                fcntl.flock(lock, fcntl.LOCK_EX)
            yield


def write_text(path: Path, text: str) -> None:
    """Replace the file in one step, so a running service never reads half of it."""
    temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        temporary.write_text(text, encoding="utf-8")
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def write_json(path: Path, value) -> None:
    write_text(path, json.dumps(value, ensure_ascii=False, indent=2) + "\n")
