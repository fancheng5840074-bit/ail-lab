"""Download pinned public files into a dedicated scratch directory, no HF cache."""
import argparse
import concurrent.futures
import hashlib
import json
import threading
import time
import urllib.request
from pathlib import Path

ASSETS = json.loads(Path(__file__).with_name("assets.json").read_bytes())
CHUNK = 16 * 1024**2
LIMIT = 29_500_000_000  # leave headroom for runtime, metadata and logs


def verify(path):
    expected = ASSETS[path.name]
    with path.open("rb") as f:
        if (path.stat().st_size != expected["size"] or
                hashlib.file_digest(f, "sha256").hexdigest() != expected["sha256"]):
            raise ValueError(f"corrupt file: {path.name}")
    return path


class Meter:
    """For a single downloader process. Bound even failed reads by reserving first."""
    def __init__(self, root):
        self.ledger = root / "transfer.jsonl"
        self.used = 0
        if self.ledger.exists():
            self.used = sum(json.loads(x)["reserved"] for x in self.ledger.read_bytes().splitlines())
        self.lock = threading.Lock()

    def reserve(self, name, start, size, disk):
        with self.lock:
            if self.used + size + disk > LIMIT:
                raise RuntimeError("cumulative downloads + cache budget reached")
            self.used += size
            with self.ledger.open("a", encoding="ascii") as f:
                print(json.dumps(dict(name=name, offset=start, reserved=size, cache_bound=disk)), file=f)


def fetch(root, name, workers, meter):
    dest = root / name
    rec = ASSETS[name]
    if dest.exists():
        verify(dest)
        print(name, "verified locally", flush=True)
        return
    url = rec.get("url") or f"https://huggingface.co/{rec['repo']}/resolve/{rec['revision']}/{name}"
    size = rec["size"]
    partial = root / (name + ".part")
    journal = root / (name + ".parts")
    disk = size + sum(p.stat().st_size for p in root.rglob("*") if p.is_file() and p != partial)
    if disk + meter.used > LIMIT:
        raise RuntimeError("insufficient cache budget")
    if not partial.exists():
        with partial.open("xb") as f:
            f.truncate(size)
    elif partial.stat().st_size != size:
        raise ValueError("partial file size")
    done = {}
    if journal.exists():
        with partial.open("rb") as f:
            for item in journal.read_bytes().splitlines():
                off, n, sha = json.loads(item)
                f.seek(off)
                if n == min(CHUNK, size - off) and hashlib.sha256(f.read(n)).hexdigest() == sha:
                    done[off] = n
    started = time.perf_counter()
    lock = threading.Lock()
    initial = sum(done.values())
    print(name, size, "resuming at", initial, flush=True)

    def get(off):
        n = min(CHUNK, size - off)
        end = off + n - 1
        req = urllib.request.Request(url, headers={"Range": f"bytes={off}-{end}",
                                                 "Accept-Encoding": "identity"})
        for attempt in range(4):
            meter.reserve(name, off, n, disk)
            try:
                with urllib.request.urlopen(req, timeout=120) as response:
                    if (response.status != 206 or
                            response.headers.get("Content-Range") != f"bytes {off}-{end}/{size}"):
                        raise ValueError("unexpected byte range")
                    block = response.read(n)
                    if len(block) != n:
                        raise ValueError("incomplete chunk")
                break
            except (OSError, ValueError, EOFError) as exc:
                print("retry", off, type(exc).__name__, getattr(exc, "code", ""), flush=True)
                if attempt == 3:
                    raise
                time.sleep(2 ** attempt)
        digest = hashlib.sha256(block).hexdigest()
        with lock:
            with partial.open("r+b") as f:
                f.seek(off)
                f.write(block)
            with journal.open("a", encoding="ascii") as f:
                print(json.dumps([off, n, digest]), file=f)
            done[off] = n
            total = sum(done.values())
            if len(done) % 8 == 0 or total == size or len(done) == 1:
                elapsed = time.perf_counter() - started
                print(name, f"{total/size:.1%}", f"{(total-initial)/elapsed/1e6:.2f} MB/s",
                      f"{elapsed:.1f}s", flush=True)

    with concurrent.futures.ThreadPoolExecutor(workers) as pool:
        futures = [pool.submit(get, off) for off in range(0, size, CHUNK) if off not in done]
        try:
            for future in concurrent.futures.as_completed(futures):
                future.result()
        finally:
            for future in futures:
                future.cancel()
    with partial.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != rec["sha256"]:
            raise ValueError("SHA-256 mismatch: " + name)
    partial.rename(dest)
    journal.unlink()
    print(name, "SHA-256 OK, cumulative reserved bytes", meter.used, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("names", nargs="+", choices=list(ASSETS))
    parser.add_argument("--workers", type=int, choices=range(1, 13), default=8)
    args = parser.parse_args()
    args.root.mkdir(parents=True, exist_ok=True)
    meter = Meter(args.root)
    for asset in args.names:
        fetch(args.root, asset, args.workers, meter)
