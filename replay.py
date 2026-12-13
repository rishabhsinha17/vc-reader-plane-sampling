"""Run a clean offline comparison, or recalculate the supplied timings without compiling."""
import argparse
import hashlib
import json
from pathlib import Path
from statistics import median
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from prepare import KIT, LOCK, check, materialize, sha, workdir
from build import compile_pair

VARIANTS = ("base", "patched")
CASES = ("xy", "measure", "xz", "yz", "mixed2x", "aligned", "xyz", "nearest", "miss")
FRAMES = 12
POINTS = 3 * 3 * 8 * 4096 * 2


def point_tests(work, build):
    hashes = {}
    for mode in ("on", "off"):
        a, b = [subprocess.check_output([build / f"{v}-points-{mode}"], cwd=work) for v in VARIANTS]
        check(len(a) == POINTS * 8 and a == b, "different point result, " + mode)
        hashes[mode] = sha(a)
    return hashes


def parse(log):
    meta, times = {}, {}
    rss = None
    for row in log.decode().splitlines():
        case, *fields = row.split()
        if case == "memory":
            cache, rss = map(int, fields)
            check(cache == 4194304 and rss > 0, "cache/RSS")
            continue
        elapsed, grid, pixels, hits, misses, absent, requests = map(int, fields[:7])
        check(elapsed >= grid > 0 and (case == "miss") == (misses > 0), "timing/cache")
        times[case] = elapsed
        meta[case] = dict(pixels=pixels, hits=hits, misses=misses, absent=absent,
                          requests=requests, sha256=fields[7])
    check(tuple(meta) == CASES and rss is not None, "incomplete run")
    return meta, times, rss


def shot(work, build, variant):
    proc = subprocess.run([build / (variant + "-bench")], cwd=work, capture_output=True, check=True)
    check(not proc.stdout, "unexpected output")
    return parse(proc.stderr)


def compare_streams(work, build, reference):
    # Binary output stays in two local pipes. Never persist the frames.
    chunks = [(work / f"crop/0_8_11_{i}").read_bytes() for i in (10, 11)]
    procs = []
    total = 0
    try:
        for v in VARIANTS:
            procs.append(subprocess.Popen([build / (v + "-bench"), "--emit"], cwd=work,
                                          stdout=subprocess.PIPE, stderr=subprocess.PIPE))
        for case, row in reference.items():
            n = row["pixels"] // FRAMES
            # Float plane, levels, optional inside mask, values and coverage.
            # Misses include an extra mask plus two lists of int64 chunk keys.
            count = n * (7 + int(case in ("measure", "miss"))) + 16 * (row["requests"] // FRAMES)
            digest = hashlib.sha256()
            for frame in range(FRAMES):
                a, b = [p.stdout.read(count) for p in procs]
                check(len(a) == count and a == b, f"byte mismatch {case}/{frame}")
                if case == "aligned":
                    for j in range(104):
                        start = ((16 + frame) * 128 + 8 + j) * 128
                        x = 16 + frame
                        raw = chunks[0][start+x:start+128] + chunks[1][start:start+x+80]
                        pos = 5*n + j*208
                        check(a[pos:pos+208] == raw, "row differs from source")
                digest.update(a)
                total += count
            check(digest.hexdigest() == row["sha256"], "stream hash " + case)
        for p in procs:
            check(not p.stdout.read(1), "trailing data")
            meta, _, _ = parse(p.stderr.read())
            check(p.wait() == 0 and meta == reference, "counter or digest drift")
    finally:
        for p in procs:
            if p.poll() is None:
                p.kill()
                p.wait()
    check(total == 35302272, "unexpected validation size")
    return total


def run(work, build, pairs):
    point_hashes = point_tests(work, build)
    ref, _, _ = shot(work, build, "base")
    size = compare_streams(work, build, ref)
    print(f"Matched {size:,} bytes and {POINTS:,} point records per contraction setting.", file=sys.stderr)
    record = dict(commit=LOCK["commit"], patch=LOCK["patch"], inputs=sha((KIT / "inputs.json").read_bytes()),
                  points=point_hashes, checked_bytes=size, cache_bytes=4194304, cases=ref,
                  elapsed_ns={k: [] for k in CASES}, peak_rss_bytes=[])
    for i in range(pairs):
        results = {}
        for variant in VARIANTS if i % 2 == 0 else reversed(VARIANTS):
            meta, elapsed, peak = shot(work, build, variant)
            check(meta == ref, f"output drift {variant}, pair {i+1}")
            results[variant] = (elapsed, peak)
        for case in CASES:
            record["elapsed_ns"][case].append([results[v][0][case] for v in VARIANTS])
        record["peak_rss_bytes"].append([results[v][1] for v in VARIANTS])
    return record


def summarize(data):
    check(data["commit"] == LOCK["commit"] and data["patch"] == LOCK["patch"] ==
          sha((KIT / "plane.patch").read_bytes()), "source or patch mismatch")
    check(data["inputs"] == sha((KIT / "inputs.json").read_bytes()), "input manifest mismatch")
    check(data["cache_bytes"] == 4194304 and data["checked_bytes"] == 35302272, "evidence shape")
    check(set(data["elapsed_ns"]) == set(data["cases"]) == set(CASES), "case list")
    count = len(data["peak_rss_bytes"])
    print(f"{count} pairs. Median ms per 12 frames, median paired time saved, pairs saving >=20%.")
    for case in CASES:
        rows = data["elapsed_ns"][case]
        check(len(rows) == count and all(len(r) == 2 and min(r) > 0 for r in rows), case)
        base, patch = [median(values) / 1e6 for values in zip(*rows)]
        savings = median(100*(1-p/b) for b, p in rows)
        passed = sum(5*p <= 4*b for b, p in rows)
        print(f"{case:10} {base:8.3f} {patch:8.3f} {savings:7.2f}%  {passed}/{count}")
    rss = [median(values) / 2**20 for values in zip(*data["peak_rss_bytes"])]
    print("Median process peak RSS (MiB)", *(round(x, 3) for x in rss))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", nargs="?", type=Path)
    parser.add_argument("--pairs", type=int, default=12)
    parser.add_argument("--proof", action="store_true", help="summarize the supplied measurements")
    args = parser.parse_args()
    if args.proof:
        for data in json.loads((KIT / "proof.json").read_text()):
            summarize(data)
        return
    if not args.work or args.pairs < 2 or args.pairs % 2:
        parser.error("provide a prepared work directory and a positive even pair count")
    work = workdir(args.work)
    materialize(work)
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        build = Path(tmp)
        compile_pair(work, build)
        data = run(work, build, args.pairs)
    summarize(data)
    with tempfile.NamedTemporaryFile(mode="w", prefix="result-", suffix=".json",
                                     dir=work, delete=False) as output:
        json.dump(data, output, indent=2)
        print("Wrote", Path(output.name).name)


if __name__ == "__main__":
    main()
