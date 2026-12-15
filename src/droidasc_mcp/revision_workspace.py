"""Temporary storage for complete, ordered revision inventories."""

import sqlite3
import tempfile
from contextlib import closing, contextmanager
from pathlib import Path


@contextmanager
def revision_workspace(settings, workspace, prefix):
    with (
        tempfile.TemporaryDirectory(prefix=prefix, dir=workspace) as root,
        closing(sqlite3.connect(Path(root) / "revision.sqlite")) as db,
    ):
        db.execute("PRAGMA journal_mode=OFF")
        db.execute("PRAGMA cache_size=-2048")
        db.execute("PRAGMA temp_store=FILE")
        page_size = db.execute("PRAGMA page_size").fetchone()[0]
        db.execute(f"PRAGMA max_page_count={max(1, settings.max_xref_index_bytes // page_size)}")
        yield db


def workspace_error(diagnostic):
    return {"status": "error", "code": "inventory_or_scan_error", "diagnostic": diagnostic}
