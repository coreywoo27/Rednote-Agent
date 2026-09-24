"""Download an immutable official Qwen snapshot, without running model code."""
import argparse
import json
from pathlib import Path
from huggingface_hub import snapshot_download

MODEL = "Qwen/Qwen3-4B-Instruct-2507"
REVISION = "cdbee75f17c01a7cc42f958dc650907174af0554"

if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", default="models/Qwen3-4B-Instruct-2507")
    a = p.parse_args()
    snapshot_download(repo_id=MODEL, revision=REVISION, local_dir=a.out,
                      allow_patterns=["*.json", "*.safetensors", "*.jinja", "*.txt", "README.md", "LICENSE"])
    (Path(a.out) / "download_manifest.json").write_text(
        json.dumps({"repo_id": MODEL, "revision": REVISION}, indent=2), encoding="utf-8"
    )
    print("Downloaded:", Path(a.out).resolve())
