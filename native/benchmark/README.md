# MCP catalog comparison

From the repository root, use a reviewed checkout of
[`aimardcr/asc-mcp`](https://github.com/aimardcr/asc-mcp/tree/848c711f1d80a1c2577283f1fa5f475ff734aa40)
and a Python environment containing its dependencies. The runner checks the
public HEAD with Git, verifies the checkout and starts both servers over stdio.
It does not clone, install packages, send application files or invoke any tool.

```sh
node --test native/benchmark/catalog.test.mjs
node native/benchmark/catalog.mjs native/target/release/droidasc-native artifacts/aimard-asc-mcp .venv/bin/python
```

Use `ASC_PEER_DEPS` for a separate peer site-packages directory, if needed.
The JSON on stdout contains both fresh inventories, parameter differences,
the upstream commit and candidate SHA-256. Names identify tools and prompts;
URI and URI template identify resources. Strict declaration differences include
descriptions and metadata. A difference is not necessarily a behavioral break.

Exit 1 means discovery or provenance failed. Exit 2 means a peer entry or
parameter is missing or a shared operation gained a mandatory argument.
Exit 0 only means none of those conditions was observed. Behavioral equivalence
requires separate fixture runs; see `native/catalog.mjs`.

## Class listing latency

Build the repository Android fixture first. Use the same checkout and Python
environment as above. The last two arguments are rounds and classes per page.

```sh
node --test native/benchmark/list-classes.test.mjs
node native/benchmark/list-classes.mjs native/target/release/droidasc-native artifacts/aimard-asc-mcp .venv/bin/python 6 4
```

On Windows use `native/target/release/droidasc-native.exe` and
`.venv/Scripts/python.exe`. Each round runs both implementations in fresh
processes, alternating which goes first. Cold is the first complete listing
after load; warm repeats it on the same handle. Neither includes startup,
loading or closing. OS caches are not cleared. Each traversal includes all
stdio page requests, not just the first response.

Only `tests/fixtures/android/app/build/outputs/apk/debug/app-debug.apk` is used.
An independent reader checks every traversal against its DEX declarations.
Missing or extra rows, cursor loops, hash changes or RPC failures abort the
comparison. JSON includes raw times, page counts, medians and nearest-rank P95
for each arm. With fewer than 20 rounds P95 is the observed maximum. This is
not a general throughput, memory or large-application benchmark.
