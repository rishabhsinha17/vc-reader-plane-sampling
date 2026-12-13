"""Fetch pinned public inputs into a separate work directory."""
import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path

KIT = Path(__file__).resolve().parent
LOCK = json.loads((KIT / "inputs.json").read_text())
HEADER = "vc_reader/src/cpp/sample_point.hpp"
DATA = ("https://vesuvius-challenge-open-data.s3.us-east-1.amazonaws.com/"
        "PHercParis4/volumes/20260310173927-45.532um-11.0m-110keV-masked.zarr/")


def check(condition, why):
    if not condition:
        raise ValueError(why)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def workdir(path):
    root = path.resolve()
    check(root != KIT and KIT not in root.parents, "choose a work directory outside the kit")
    return root


def materialize(root, fetch=False, local_crop=None):
    """In offline mode neither create nor download missing inputs."""
    commit = LOCK["commit"]
    check(re.fullmatch("[0-9a-f]{40}", commit), "invalid commit")
    check(LOCK["volume"] == DATA, "unexpected scan")
    check(set(LOCK["crop"]) == {"0/.zarray", "0/8/11/10", "0/8/11/11"}, "unexpected keys")
    check(sha((KIT / "plane.patch").read_bytes()) == LOCK["patch"], "patch hash")
    for group, base in [("source", f"https://raw.githubusercontent.com/ScrollPrize/villa/{commit}/"),
                        ("crop", DATA)]:
        for key, item in LOCK[group].items():
            check(key == "LICENSE" or re.fullmatch(r"(vc_reader/|0/)[a-zA-Z0-9_./]+", key), key)
            check(".." not in key and "//" not in key, key)
            size = item["bytes"]
            check(0 < size <= (2**21 if group == "crop" else 128*1024), "file size limit")
            name = key.replace("/", "_") if group == "crop" else key
            dest = root / group / name
            check(dest.resolve() == dest, "symlink in work inputs")
            if dest.exists():
                check(dest.is_file() and dest.stat().st_size == size, "size mismatch: " + key)
                data = dest.read_bytes()
            elif not fetch:
                raise FileNotFoundError("missing input, run prepare.py first: " + key)
            elif group == "crop" and local_crop:
                data = (local_crop / name).read_bytes()
            else:
                data = subprocess.check_output([
                    "curl", "-q", "--proto", "=https", "--max-time", "30", "-fsS",
                    "--max-filesize", str(size), base + key,
                ])
            check(len(data) == size and sha(data) == item["sha256"], "digest mismatch: " + key)
            if not dest.exists():
                dest.parent.mkdir(parents=True, exist_ok=True)
                with dest.open("xb") as output:
                    output.write(data)
    check((root / "source/LICENSE").read_bytes() == (KIT / "LICENSE.upstream").read_bytes(),
          "upstream notice mismatch")
    meta = json.loads((root / "crop/0_.zarray").read_text())
    check(meta["chunks"] == [128]*3 and meta["shape"] == [4066, 2264, 2264]
          and meta["dtype"] == "|u1" and meta["order"] == "C" and meta["compressor"] is None
          and meta["dimension_separator"] == "/" and not meta["filters"], "unsupported scan layout")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--crop-dir", type=Path, help="use an existing verified crop instead of S3")
    args = parser.parse_args()
    materialize(workdir(args.work), fetch=True, local_crop=args.crop_dir)
    print("Verified the pinned reader files, patch and two scan chunks.")
