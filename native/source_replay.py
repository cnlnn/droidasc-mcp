"""Replay the compiler-checked sources on another host using only the QA Python environment."""

import argparse
import hashlib
import json
import platform
from pathlib import Path

from platform_check import RPC, digest


def load(path):
    return json.loads(path.read_bytes())


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def verify(client, aid, request, expected):
    text = ""
    links = []
    pages = 0
    while True:
        page = client.call(
            "apk_get_class_source", analysis_id=aid, offset=len(text), limit=73, **request
        )
        pages += 1
        assert page["offset"] == len(text)
        assert page["source_sha256"] == expected
        assert page["class_name"] == request["class_name"]
        text += page["source"]
        links.extend(page["member_references"])
        if page["next_offset"] is None:
            break
        assert page["next_offset"] == len(text) and page["source"]
    assert sha(text) == expected
    assert len(text) == page["total"]
    for link in links:
        assert 0 <= link["start"] < link["end"] <= len(text)
    if "source_language" in request:
        assert page["format"] == request["source_language"]
    return dict(
        source_sha256=expected,
        format=page["format"],
        pages=pages,
        layout=page.get("source_unit", {}).get("layout"),
        links=sha(json.dumps(links, ensure_ascii=False, separators=(",", ":"))),
    )


def compatibility(opts):
    server = RPC(True, opts)
    try:
        server.init()
        opened = server.call("load_artifact", path=str(opts.apk))
        assert opened["sha256"] == digest(opts.apk)
        aid = opened["analysis_id"]
        probe = "org.example.droidascfixture.Probe"
        name = "apk_list_classes"
        first = server.call(name, analysis_id=aid, limit=1)
        assert first["next_cursor"] and first["next_offset"] == 1
        second = server.call(name, analysis_id=aid, limit=1, cursor=first["next_cursor"])
        assert second == server.call(name, analysis_id=aid, limit=1, offset=1)
        assert first["items"] != second["items"]
        uses = server.call("apk_find_type_instructions", analysis_id=aid, type_name=probe)
        assert uses["total"] == 1 and "hint" not in uses
        assert server.call(
            "apk_find_type_instructions", analysis_id=aid, type_name="fixture.Missing"
        )["hint"]
        selector = dict(analysis_id=aid, class_name=probe, method_name="describe")
        graph = server.call("apk_get_call_graph", **selector)
        for direction in ("callers", "callees"):
            assert graph[direction] == server.call(
                "apk_get_call_graph", direction=direction, **selector
            )
        method = server.call("apk_disassemble_method", **selector)
        assert method == server.call(
            "apk_disassemble_method", analysis_id=aid, method_descriptor=graph["method_descriptor"]
        )
        assert server.call("close_artifact", analysis_id=aid)["closed"]
        return dict(apk=opened["sha256"], method=graph["method_descriptor"], requests=server.count)
    finally:
        server.stop()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("binary", type=Path)
    parser.add_argument("quality_dir", type=Path)
    parser.add_argument("modes_dir", type=Path)
    parser.add_argument("--fixture", type=Path)
    parser.add_argument("--flow", type=Path)
    opts = parser.parse_args()
    opts.binary = opts.binary.resolve()
    results = {}
    groups = ["quality", "inline", "kotlin"]
    if opts.flow:
        groups.append("flow")
    for key in groups:
        cases = []
        if key == "flow":
            opts.apk = (opts.flow / "dex" / "classes.dex").resolve()
            baseline = load(opts.flow / "summary.json")
            assert baseline["dex_sha256"] == digest(opts.apk)
            for cls, item in baseline["cases"].items():
                assert item["compiled"] and item["equal"]
                source = opts.flow / cls / f"{cls}.java"
                cases.append((dict(class_name=f"Lflow/{cls};"), digest(source), None))
        elif key == "quality":
            opts.apk = (opts.quality_dir / "dex" / "classes.dex").resolve()
            baseline = load(opts.quality_dir / "native-stdio.json")
            assert baseline["dex_sha256"] == digest(opts.apk) and baseline["closed"]
            for cls, item in baseline["classes"].items():
                assert item["identical"]
                name = f"Lquality/{cls};"
                cases.append((dict(class_name=name), item["sha256"], None))
                if "combined" in item:
                    cases.append(
                        (
                            dict(class_name=name, include_nested=True),
                            item["combined"]["sha256"],
                            "package_companions",
                        )
                    )
        else:
            opts.apk = (opts.modes_dir / f"{key}.dex").resolve()
            for item in load(opts.modes_dir / f"{key}.json"):
                request = {
                    k: item[k]
                    for k in ("class_name", "source_language", "inline_anonymous")
                    if k in item
                }
                cases.append((request, item["source_sha256"], item.get("layout")))
        assert cases
        server = RPC(True, opts)
        try:
            server.init()
            opened = server.call("load_artifact", path=str(opts.apk))
            assert opened["sha256"] == digest(opts.apk)
            aid = opened["analysis_id"]
            records = []
            for request, expected, layout in cases:
                info = verify(server, aid, request, expected)
                assert info["layout"] == layout
                records.append(dict(request=request, **info))
            assert server.call("close_artifact", analysis_id=aid)["closed"]
            results[key] = dict(dex_sha256=opened["sha256"], records=records, closed=True)
        finally:
            server.stop()
    report = dict(platform=platform.platform(), exe=digest(opts.binary), results=results)
    if opts.fixture:
        opts.apk = opts.fixture.resolve()
        report["compatibility"] = compatibility(opts)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
