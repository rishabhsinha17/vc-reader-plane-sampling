"""Build the pinned CPU sampler twice, with identical adapter and compiler flags."""
import os
import shutil
import subprocess
import sys

from prepare import HEADER, KIT, LOCK, check, sha


def compile_pair(work, build):
    cxx = os.environ.get("CXX", "clang++")
    flags = [cxx, "-std=c++20", "-O3", "-DNDEBUG", "-pthread"]
    libs = [] if sys.platform == "darwin" else ["-lcrypto"]
    env = dict(os.environ, TMPDIR=str(build))

    def command(*args, cwd=build):
        subprocess.run(args, cwd=cwd, env=env, check=True)

    for variant in ("base", "patched"):
        tree = build / variant
        for name in LOCK["source"]:
            target = tree / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(work / "source" / name, target)
            check(sha(target.read_bytes()) == LOCK["source"][name]["sha256"], name)
        cpp = tree / "vc_reader/src/cpp"
        for adapter in ("array.hpp", "thread_pool.hpp"):
            shutil.copyfile(KIT / "adapter" / adapter, cpp / adapter)
        native = tree / "vc_reader/native"
        native.mkdir()
        (native / "element_type.hpp").symlink_to("../src/cpp/element_type.hpp")

        if variant == "patched":
            command("patch", "-s", "-p1", "-i", KIT / "plane.patch", cwd=tree)
            check(sha((tree / HEADER).read_bytes()) == LOCK["patched_header"], "patched source hash")

        paths = ["-I", tree / "vc_reader/include", "-I", tree, "-I", cpp]
        if variant == "base":
            for path in [cpp / "grid/view.cpp", cpp / "display/display.cpp",
                         cpp / "composite/reduce.cpp", KIT / "bench.cpp"]:
                command(*flags, *paths, "-c", path, "-o", path.stem + ".o")
        command(*flags, *paths, "-c", cpp / "grid/grid.cpp", "-o", variant + ".o")
        command(*flags, "view.o", "display.o", "reduce.o", "bench.o", variant + ".o",
                *libs, "-o", variant + "-bench")
        for mode in ("on", "off"):
            command(*flags, *paths, "-ffp-contract=" + mode, KIT / "points.cpp",
                    "-o", variant + "-points-" + mode)
