"""External QA driver, not a runtime dependency. Run with the peer environment."""

import argparse
import hashlib
import json
import math
import os
import platform
import subprocess
import sys
from pathlib import Path
from time import perf_counter


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class RPC:
    def __init__(self, native, options):
        self.native = native
        self.count = 0
        env = dict(os.environ, ASC_MCP_TRANSPORT="stdio")
        if native:
            env = {
                k: v for k, v in env.items() if k.upper() in ("SYSTEMROOT", "TEMP", "TMP", "WINDIR")
            }
            env.update(PATH="", DROIDASC_MCP_ALLOWED_ROOTS=str(options.apk.parent))
        command = [str(options.binary)] if native else [sys.executable, "-B", "-m", "asc_mcp"]
        self.proc = subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env
        )
        self.mem = []

    def sample(self):
        import psutil

        process = psutil.Process(self.proc.pid)
        rss = 0
        for p in [process, *process.children(recursive=True)]:
            try:
                rss += p.memory_info().rss
            except psutil.NoSuchProcess:
                continue
        self.mem.append(rss)

    def rpc(self, method, params):
        self.count += 1
        msg = dict(jsonrpc="2.0", method=method, params=params, id=self.count)
        self.proc.stdin.write(json.dumps(msg).encode() + b"\n")
        self.proc.stdin.flush()
        while True:
            line = self.proc.stdout.readline()
            if not line:
                raise RuntimeError("unexpected worker exit")
            res = json.loads(line)
            if res.get("id") == self.count:
                break
        if "error" in res:
            raise RuntimeError(str(res["error"])[:200])
        return res["result"]

    def call(self, name, **args):
        r = self.rpc("tools/call", {"name": name, "arguments": args})
        if r.get("isError"):
            raise RuntimeError(str(r["content"])[:200])
        return r["structuredContent"]

    def init(self):
        self.rpc(
            "initialize",
            dict(
                protocolVersion="2025-06-18",
                capabilities={},
                clientInfo=dict(name="qa", version="1"),
            ),
        )
        self.proc.stdin.write(b'{"jsonrpc":"2.0","method":"notifications/initialized"}\n')
        self.proc.stdin.flush()

    def stop(self):
        self.proc.stdin.close()
        if self.proc.wait(timeout=30):
            raise RuntimeError("nonzero exit")


def run(opts, native):
    start = perf_counter()
    server = RPC(native, opts)
    try:
        server.init()
        init = perf_counter() - start
        times, signatures = [], []
        for _ in range(opts.cycles):
            start = perf_counter()
            opened = server.call("load_artifact", path=str(opts.apk))
            aid = opened["analysis_id"]
            manifest = server.call("apk_get_manifest", analysis_id=aid)
            inv = server.call("apk_list_classes", analysis_id=aid, limit=1000)
            names = [i["class_name"] for i in inv["items"]] if native else inv["classes"]
            assert len(names) == inv["total"] > 0
            assert server.call("close_artifact", analysis_id=aid)["closed"]
            times.append(round(1000 * (perf_counter() - start), 3))
            signatures.append([opened["sha256"], manifest["package_name"], sorted(names)])
            server.sample()
        assert all(s == signatures[0] for s in signatures)
        assert signatures[0][0] == digest(opts.apk)
        return dict(
            init_ms=round(init * 1000, 3),
            cycle_ms=times,
            rss_after_close=server.mem,
            signature=signatures[0],
        )
    finally:
        server.stop()


def benchmark(opts):
    data = {"native": [], "peer": []}
    for pair in range(opts.pairs):
        for name in ["native", "peer"] if pair % 2 == 0 else ["peer", "native"]:
            data[name].append(run(opts, name == "native"))
    for trials in data.values():
        for t in trials:
            assert t["signature"] == data["native"][0]["signature"]

    def stats(ts):
        def q(values, p):
            return sorted(values)[math.ceil(len(values) * p) - 1]

        times = [v for t in ts for v in t["cycle_ms"]]
        return dict(
            success=len(times),
            init_ms_p50=q([t["init_ms"] for t in ts], 0.5),
            cycle_ms_p50=q(times, 0.5),
            cycle_ms_p95=q(times, 0.95),
            max_sampled_rss_bytes=max(max(t["rss_after_close"]) for t in ts),
            median_rss_delta_bytes=q(
                [t["rss_after_close"][-1] - t["rss_after_close"][0] for t in ts], 0.5
            ),
        )

    return dict(summary={k: stats(v) for k, v in data.items()}, runs=data)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("binary", type=Path)
    parser.add_argument("apk", type=Path)
    parser.add_argument("--cycles", type=int, default=10)
    parser.add_argument("--pairs", type=int, default=5)
    parser.add_argument("--dexdump")
    opts = parser.parse_args()
    opts.apk = opts.apk.resolve()
    opts.binary = opts.binary.resolve()
    assert opts.cycles > 0 and opts.pairs > 0
    report = dict(
        platform=platform.platform(),
        python=sys.version,
        exe=digest(opts.binary),
        apk=digest(opts.apk),
    )
    if opts.dexdump:
        from relation_check import evaluate

        report["relations"] = evaluate(opts, RPC)
    else:
        report.update(benchmark(opts))
    print(json.dumps(report, indent=2, ensure_ascii=True))
    if opts.dexdump:
        for result in report["relations"]["native"].values():
            assert not result["errors"] and result["fp"] == result["fn"] == 0


if __name__ == "__main__":
    main()
