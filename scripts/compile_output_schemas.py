"""Generate or verify the source/version-bound MCP output schema cache."""

import argparse
import json
from pathlib import Path

from droidasc_mcp.tool_registry import SCHEMA_PATH, compiled_schemas, schema_document


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--output", type=Path, default=SCHEMA_PATH)
    args = parser.parse_args()
    document = schema_document()
    if not args.check:
        # The runtime reads the bundled cache with a fixed byte bound.
        args.output.write_text(json.dumps(document, separators=(",", ":")) + "\n", encoding="utf-8")
    assert compiled_schemas(args.output) == document["schemas"], (
        "Regenerate the output schema cache"
    )
    print(
        json.dumps(
            {"path": str(args.output), "contracts": len(document["schemas"]), "checked": args.check}
        )
    )


if __name__ == "__main__":
    main()
