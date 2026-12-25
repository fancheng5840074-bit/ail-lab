"""Restore the pinned Mathlib JSONL or verify an existing local copy."""
import hashlib
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent


def verify(path, manifest):
    if path.stat().st_size != manifest["bytes"]:
        raise ValueError(f"Unexpected length for {path}")
    with path.open("rb") as stream:
        actual = hashlib.file_digest(stream, "sha256").hexdigest()
    if actual != manifest["sha256"]:
        raise ValueError(f"SHA-256 mismatch for {path}")


def restore(root=ROOT):
    manifest = json.loads((root / "sources.json").read_bytes())
    dest = root / "data" / "mathlib.jsonl"
    if dest.exists():
        verify(dest, manifest)
        return dest
    dest.parent.mkdir(exist_ok=True)
    with NamedTemporaryFile(dir=dest.parent, suffix=".part", delete=False) as tmp:
        temp = Path(tmp.name)
    try:
        with urlopen(manifest["corpus_url"], timeout=120) as source, temp.open("wb") as out:
            while chunk := source.read(1024 * 1024):
                out.write(chunk)
                if out.tell() > manifest["bytes"]:
                    raise ValueError("Download exceeds the expected size")
        verify(temp, manifest)
        temp.replace(dest)
    finally:
        temp.unlink(missing_ok=True)
    return dest


if __name__ == "__main__":
    print("Verified Mathlib corpus:", restore())
