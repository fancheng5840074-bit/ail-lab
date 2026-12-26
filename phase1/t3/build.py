"""Build the local Windows x64 CPU bridge against exactly llama.cpp b13712."""
import argparse
import hashlib
import subprocess
import urllib.request
import zipfile
from pathlib import Path

from .fetch import verify

REV = "0376b39f91ade6d482b3a863771cb18114c6fa9e"
ZIP = "llama-b13712-bin-win-cpu-x64.zip"
HEADERS = {
    "ggml-alloc.h": "d759012aa9a7ec0bc9b23a690d17bb42d56d839b2131d7ac3e65d45f764eac84",
    "ggml-backend.h": "9c6ae50c00c698b4433166dc2e938863c84245a57ab2db4c99601466d8b80482",
    "ggml-cpu.h": "316279e004cdeb8e6ef78599acb602bf79a8abdf897fed9fd1914808c1518c6e",
    "ggml-opt.h": "3586de1bc8a934b5c72339e2b6937b0641e8f149b512231e666f67de0736eea2",
    "ggml.h": "08e576b8622d7b44f1c790ff0b64caa986c557e977c350a9e9df999ecd1ac159",
    "gguf.h": "108cb431b4e2c04e1ff1f1f21a8588a019da7d1f24ceca610d0d1ff0e24769fa",
    "llama.h": "159cbe46419de02dfaafe02d65c22664a25dddfd3653148e7b9886b5ee70e457",
}


def build(root, download=False):
    inc, lib = root / "include", root / "lib"
    inc.mkdir(exist_ok=True)
    lib.mkdir(exist_ok=True)
    for name, expected in HEADERS.items():
        path = inc / name
        if download and not path.exists():
            folder = "include" if name == "llama.h" else "ggml/include"
            url = f"https://raw.githubusercontent.com/ggml-org/llama.cpp/{REV}/{folder}/{name}"
            with urllib.request.urlopen(url, timeout=45) as r:
                raw = r.read(500000)
            if hashlib.sha256(raw).hexdigest() != expected:
                raise ValueError(name)
            path.write_bytes(raw)
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError(name)
    if (root / ZIP).exists():
        with zipfile.ZipFile(verify(root / ZIP)) as archive:
            for name in archive.namelist():
                if name in {"ggml-base.dll", "ggml.dll", "llama.dll", "libomp.dll"} or (
                        name.startswith("ggml-cpu-") and name.endswith(".dll")):
                    archive.extract(name, lib)
    # Work in the dedicated scratch dir to avoid non-ASCII MinGW include paths.
    src = Path(__file__).with_name("bridge.c").read_bytes()
    subprocess.run(["gcc", "-O3", "-Wall", "-Werror", "-Iinclude", "-shared", "-x", "c", "-",
                    "-x", "none", "lib/llama.dll", "lib/ggml.dll", "-o", "lib/ail_t3.dll"],
                   cwd=root, input=src, check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--download-headers", action="store_true")
    args = parser.parse_args()
    build(args.root, args.download_headers)
