# Modified for Droid ASC MCP; see bundled PROVENANCE.md.
import json
from pathlib import Path

# The generator verifies this bundled table against the ordered public.xml.
with Path(__file__).with_name("public.json").open(encoding="utf-8") as stream:
    _public_res = json.load(stream)

SYSTEM_RESOURCES = {
    "attributes": {
        "forward": {k: v for k, v in _public_res['attr'].items()},
        "inverse": {v: k for k, v in _public_res['attr'].items()},
    },
    "styles": {
        "forward": {k: v for k, v in _public_res['style'].items()},
        "inverse": {v: k for k, v in _public_res['style'].items()},
    },
}
