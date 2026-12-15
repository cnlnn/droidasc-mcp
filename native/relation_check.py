"""Exact static relations for the repository APK, independently decoded by SDK dexdump."""

import re
import subprocess
from collections import Counter, defaultdict


def oracle(opts):
    text = subprocess.check_output([opts.dexdump, "-d", str(opts.apk)], encoding="utf8")
    classes, methods, parents, sites = set(), set(), set(), defaultdict(list)
    for line in text.splitlines():
        if m := re.match(r"  Class descriptor\s+: '(.+)'", line):
            owner = m[1]
            assert owner not in classes
            classes.add(owner)
        elif m := re.match(r"  Superclass\s+: '(.+)'", line):
            parents.add((owner, "super", m[1]))
        elif m := re.match(r"    #\d+\s+: '(.+)'", line):
            parents.add((owner, "interface", m[1]))
        elif m := re.match(r"      name\s+: '(.+)'", line):
            name = m[1]
        elif m := re.match(r"      type\s+: '(\(.+)'", line):
            caller = owner + "->" + name + m[1]
            methods.add(caller)
        elif re.search(r" // (method|field|type)@", line):
            m = re.search(r"\|([0-9a-f]+): (\S+) .*?, (\S+) // (method|field|type)@", line)
            assert m, line
            off, opcode, target, kind = m.groups()
            target = target.replace(";.", ";->").replace(":(", "(")
            sites[kind].append((caller, int(off, 16) * 2, opcode, target))
    assert classes and methods and parents and set(sites) == {"method", "field", "type"}
    return classes, methods, parents, sites


def score(expected, observed, errors):
    gold, out = Counter(expected), Counter(observed)
    tp = (gold & out).total()
    return dict(
        expected=gold.total(),
        tp=tp,
        fp=(out - gold).total(),
        fn=(gold - out).total() if not errors else None,
        precision=tp / out.total() if out and not errors else None,
        recall=tp / gold.total() if not errors and gold else None,
        errors=errors,
        missing=list((gold - out).elements()),
        extra=list((out - gold).elements()),
    )


def split(desc):
    owner, rest = desc.split("->")
    name, params = rest.split("(", 1)
    return dict(class_name=owner, method_name=name, descriptor="(" + params)


def refs(rpc, aid, kind, target):
    if rpc.native:
        page = rpc.call("apk_find_references", analysis_id=aid, kind=kind, descriptor=target)
        assert page["next_offset"] is None and page["instruction_scan_complete"]
        return [
            (r["caller"], 2 * r["instruction_offset"], r["opcode"], target) for r in page["items"]
        ]
    if kind == "method":
        args = split(target)
        tool = "apk_find_method_references"
    elif kind == "field":
        owner, member = target.split("->")
        name, ty = member.split(":")
        args = dict(class_name=owner, field_name=name, field_type=ty)
        tool = "apk_find_field_references"
    else:
        args = dict(type_name=target)
        tool = "apk_find_type_instructions"
    page = rpc.call(tool, analysis_id=aid, **args)
    assert not page.get("next_cursor")
    return [
        (
            hit["method_class"]
            + "->"
            + hit["method_name"]
            + hit["method_descriptor"].replace(" ", ""),
            item["offset"],
            item["opcode"],
            target,
        )
        for hit in page["hits"]
        for item in hit["evidence"]
    ]


def edges(rpc, aid, method):
    if rpc.native:
        for direction in ["callers", "callees"]:
            g = rpc.call(
                "apk_get_call_graph",
                analysis_id=aid,
                method_descriptor=method,
                direction=direction,
                depth=1,
            )
            assert g["next_offset"] is None
            for e in g["items"]:
                yield method, e["caller"], e["callee"]
    else:
        g = rpc.call("apk_get_call_graph", analysis_id=aid, depth=1, **split(method))

        def node(r):
            return r["class_name"] + "->" + r["method_name"] + r["descriptor"].replace(" ", "")

        for e in g["edges"]:
            yield method, node(e["caller"]), node(e["callee"])


def evaluate(opts, client):
    classes, methods, parents, sites = oracle(opts)
    graph = {
        (root, caller, callee)
        for caller, _, _, callee in sites["method"]
        for root in (caller, callee)
        if root in methods
    }
    report = {}
    for native in [True, False]:
        rpc = client(native, opts)
        results = {}
        try:
            rpc.init()
            aid = rpc.call("load_artifact", path=str(opts.apk))["analysis_id"]
            actual = []
            for c in sorted(classes):
                h = rpc.call("apk_get_class_hierarchy", analysis_id=aid, class_name=c)
                if native:
                    actual.extend(
                        (c, "super" if r["relation"] == "superclass" else "interface", r["to"])
                        for r in h["items"]
                        if r["depth"] == 1
                    )
                else:
                    actual.extend((c, "super", p) for p in h["superclass_chain"][:1])
                    actual.extend((c, "interface", p) for p in h["interfaces"])
            results["parents"] = score(parents, actual, [])
            for kind, expected in sites.items():
                errors, actual = [], []
                for t in sorted({x[3] for x in expected}):
                    try:
                        actual.extend(refs(rpc, aid, kind, t))
                    except RuntimeError as e:
                        errors.append([t, str(e)])
                results[kind] = score(expected, actual, errors)
            errors, actual = [], set()
            for method in sorted(methods):
                try:
                    actual.update(edges(rpc, aid, method))
                except RuntimeError as e:
                    errors.append([method, str(e)])
            results["graph"] = score(graph, actual, errors)
            assert rpc.call("close_artifact", analysis_id=aid)["closed"]
        finally:
            rpc.stop()
        report["native" if native else "peer"] = results
    return dict(classes=len(classes), methods=len(methods), **report)
