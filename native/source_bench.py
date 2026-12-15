"""Time source-only stdio batches on a controlled quality.mjs run, not application code."""

import argparse
import hashlib
import json
import math
import platform
from pathlib import Path
from time import perf_counter_ns

from platform_check import RPC, digest


def render(server, aid, name):
    offset, pieces = 0, []
    while True:
        args = dict(analysis_id=aid, class_name=f"Lquality/{name};")
        if offset:
            args["offset"] = offset
        page = server.call("apk_get_class_source", **args)
        pieces.append(page["source"])
        if page.get("next_offset") is None:
            return "".join(pieces)
        assert page["next_offset"] > offset
        offset = page["next_offset"]


def trial(opts, arm, names, expected):
    server = RPC(arm == "native", opts)
    try:
        server.init()
        opened = server.call("load_artifact", path=str(opts.apk))
        assert opened["sha256"] == opts.sha
        aid = opened["analysis_id"]
        times = []
        for _ in range(opts.cycles):
            start = perf_counter_ns()
            sources = [render(server, aid, name) for name in names]
            times.append((perf_counter_ns() - start) / 1e6)
            server.sample()
            for name, text in zip(names, sources):
                assert text and hashlib.sha256(text.encode()).hexdigest() == expected[name], (arm, name)
        assert server.call("close_artifact", analysis_id=aid)["closed"]
        return dict(batch_ms=times, rss_after_batch=server.mem)
    finally:
        server.stop()


def stats(runs):
    def percentile(values, p):
        return round(sorted(values)[math.ceil(len(values) * p) - 1], 3)

    first = [r["batch_ms"][0] for r in runs]
    repeated = [t for r in runs for t in r["batch_ms"][1:]]
    return dict(
        batches=len(first) + len(repeated),
        first_p50_ms=percentile(first, 0.5),
        repeat_p50_ms=percentile(repeated, 0.5),
        repeat_p95_ms=percentile(repeated, 0.95),
        max_sampled_rss_bytes=max(max(r["rss_after_batch"]) for r in runs),
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("binary", type=Path)
    parser.add_argument("quality_dir", type=Path)
    parser.add_argument("--pairs", type=int, default=5)
    parser.add_argument("--cycles", type=int, default=10)
    opts = parser.parse_args()
    if opts.cycles < 2 or opts.pairs < 1:
        parser.error("Need paired first and repeat observations")
    opts.binary = opts.binary.resolve()
    opts.apk = (opts.quality_dir / "dex" / "classes.dex").resolve()
    opts.sha = digest(opts.apk)
    data = {"native": [], "peer": []}
    expected = {}
    for arm in data:
        baseline = json.loads((opts.quality_dir / f"{arm}-stdio.json").read_bytes())
        assert baseline["dex_sha256"] == opts.sha and baseline["closed"]
        expected[arm] = {n: c["sha256"] for n, c in baseline["classes"].items() if c["identical"]}
        assert len(expected[arm]) == len(baseline["classes"]) > 0
    names = sorted(expected["native"])
    assert names == sorted(expected["peer"])
    for i in range(opts.pairs):
        for arm in (reversed(data) if i % 2 else data):
            data[arm].append(trial(opts, arm, names, expected[arm]))
    print(json.dumps(dict(
        platform=platform.platform(), exe=digest(opts.binary), dex_sha256=opts.sha,
        classes=names, hashes=expected, summary={k: stats(v) for k, v in data.items()}, runs=data,
    ), indent=2))


if __name__ == "__main__":
    main()
