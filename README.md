Faster integer-depth slices in vc_reader
=======================================

[plane.patch](plane.patch) speeds up the CPU sampler in [VC3D’s slice viewer](https://github.com/ScrollPrize/villa/blob/f182f60bde294c50583515b7a1e97e44386af848/volume-cartographer/apps/VC3D/volume_viewers/CChunkedVolumeViewer.cpp#L1591). Across 12 zoomed XY slices of PHercParis4, sampling and display conversion took 15.45 ms with the patch and 27.33 ms on upstream. That saves about 1 ms per 320 × 160 frame in this replay.

At integer depth, linear interpolation needs at most four voxels per pixel. Inside a resident chunk, the patch computes their byte offsets directly and keeps the original sum order. For eight-corner cells it checks the three axes directly. It keeps the existing cross-chunk reads and cache policy.

### Apply the patch

Set `VILLA` to a clean local [villa checkout](https://github.com/ScrollPrize/villa/tree/f182f60bde294c50583515b7a1e97e44386af848). From this kit, check the revision and apply the change to `vc_reader/src/cpp/sample_point.hpp`.

```sh
test "$(git -C "$VILLA" rev-parse HEAD)" = f182f60bde294c50583515b7a1e97e44386af848 &&
  git -C "$VILLA" apply "$PWD/plane.patch"
```

Rebuild the reader and its dependent application as usual. In an axis-aligned view, use the CPU backend with linear sampling and compositing off. Pan at 1.5× zoom over a chunk boundary at an integer slice index. Then move between slices. Expect little change at fractional depths.

### Replay without a checkout

Use Python 3.10+ and a C++20 compiler. Both curl and patch must be on your path. Testing used Apple Clang 21 on Arm macOS. Linux builds need OpenSSL development headers and libcrypto. Linux remains untested.

Review [inputs.json](inputs.json) and choose a new directory outside the kit. Preparation fetches 25 pinned files from GitHub, Zarr metadata and two 128³ scan chunks from public S3. It checks sizes and SHA-256 hashes. Replay works offline, builds both versions, checks the outputs and writes a JSON result in the work directory.

```sh
python3 -IBS prepare.py ../slice-work
python3 -IBS replay.py ../slice-work
```

Run `python3 -IBS replay.py --proof` to recalculate [these measurements](proof.json) without downloading or compiling anything. Timing pairs list upstream first.

### CPU results

[bench.cpp](bench.cpp) generates 12 view positions per case. Each run alternates process order across 12 pairs after warm-up. Numbers below give the median percentage of elapsed time saved per pair. Nearest-neighbour sampling slowed slightly.

```text
View                         Run 1     Run 2
XY, 1.5× zoom                43.51%    43.11%
XY with inside mask          39.34%    39.38%
XZ                           43.58%    42.79%
YZ                           43.92%    43.42%
XY, 2× zoom                  22.27%    22.02%
Some chunks absent           20.04%    20.54%
Aligned 1×                    0.67%     0.67%
Fractional depth              0.74%     0.88%
Nearest neighbour            -0.96%    -0.76%
```

Timing covers `grid::sampleCached` and `display::toUint8` with a [serial array adapter](adapter/array.hpp). Both versions use the upstream tile loop and a 4 MiB memory cache. Each recorded 216 cache hits and zero misses on the main XY trace. The timer excludes storage and decoding. This test skips the GUI and worker scheduling. CUDA also uses the header and needs separate testing.

Across nine cases, 35,302,272 bytes matched. Checks covered float planes and display pixels as well as masks and pending chunk keys. A direct comparison checked 259,584 aligned pixels against source rows. [Point tests](points.cpp) compared 589,824 records with floating-point contraction on and again with it off.

### Credits

[MIT](LICENSE) covers the original kit files. Keep the [upstream notice](LICENSE.upstream) for patch context from Vesuvius Challenge’s [vc_reader](https://github.com/ScrollPrize/villa/blob/f182f60bde294c50583515b7a1e97e44386af848/vc_reader/pyproject.toml).

Scan credit goes to Giorgio Angelotti et al., *Vesuvius Challenge - CT Scans of Herculaneum Papyri*, Vesuvius Challenge. The [data guide](https://scrollprize.org/data#licenses) lists [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/) as the default. This kit contains no scan data.

Codex wrote this patch and replay kit, documented the method and ran the comparisons. This experiment used generated view positions on the March 2026 PHercParis4 scan. It did not measure human use or adoption.
