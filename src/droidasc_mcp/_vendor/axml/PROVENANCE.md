# Bundled AXML decoder

This private package derives from [androguard/axml](https://github.com/androguard/axml)
0.0.2 (upstream package authors: anthony, eighthave, erev0s), distributed
under the bundled Apache-2.0 `LICENSE`. Its source is the upstream
`axml-0.0.2-py3-none-any.whl` recorded in `uv.lock`, SHA-256
`fa2dbda0938425306b32d4601ff4a8b7d0935c62a1ede47e54099dbd2d79b9de`.

The adaptation changes imports to a private namespace and omits the upstream
CLI. It guards debug-only expressions and avoids initializing Rich when the
host already configured logging. The printer reuses unchanged namespace
projections and handles printable ASCII values without the cleanup regex.
The unchanged resource chunk header parser is shared by AXML and ARSC;
decoding XML alone no longer initializes the resource-table parser.
An optional attribute observer retains compiled intent data references
without treating the same-looking string literal as a reference.
The resource loader reads the bundled (not artifact-supplied) `public.json`;
the generator verifies identical entries and ordering against `public.xml`.
Resource data and license bytes are unmodified. Logger name, warnings and
tree construction preserve the upstream behavior. The archive worker still
performs its own input checks and bounded XML parse. The ASC engine continues
to use the separately installed, unmodified `axml` dependency.

Regenerate from the verified upstream wheel with `scripts/vendor_axml.py`;
pass `--check` to verify the generated files instead of replacing them.
