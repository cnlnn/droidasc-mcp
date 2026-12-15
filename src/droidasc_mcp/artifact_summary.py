"""Compact container triage from the inventory's checked archive handle."""

from .archive_errors import ArchiveError
from .archive_worker import (
    MAX_XML_BYTES,
    _native_library_parts,
    _read,
    aab_manifest_document,
    xml_document,
)
from .manifest import header

MAX_SUMMARY_ABIS = 100


def manifest_header(archive, entries, entry, remaining_bytes, *, module=None):
    manifest = {"entry": entry}
    if module is not None:
        manifest["module"] = module
    info = entries.get(entry)
    consumed = 0
    if info is None:
        manifest.update(status="not_applicable", code="manifest_not_found")
    else:
        try:
            if info.file_size > MAX_XML_BYTES:
                raise ArchiveError("xml_limit", "Manifest exceeds the 4 MiB XML byte budget")
            if info.file_size > remaining_bytes:
                raise ArchiveError("container_limit", "Manifest exceeds remaining expansion budget")
            consumed = info.file_size
            data, complete = _read(archive, info, min(MAX_XML_BYTES, remaining_bytes))
            if not complete:
                raise ArchiveError("invalid_archive", "Manifest entry is incomplete")
            decode = aab_manifest_document if module is not None else xml_document
            root, xml_format, warnings = decode(data)
            manifest.update(
                status="ok",
                xml_format=xml_format,
                decoding_warnings=warnings,
                **header(root),
            )
        except ArchiveError as exc:
            manifest.update(status="error", code=exc.code, message=str(exc))
    return manifest, consumed


def summarize(archive, entries, kind, modules, remaining_bytes):
    prefixes = [f"{module}/" for module in modules] if kind == "aab" else [""]
    selected = set(modules)
    scoped_entries = (
        (
            (name.partition("/")[2], info)
            for name, info in entries.items()
            if name.partition("/")[0] in selected
        )
        if kind == "aab"
        else entries.items()
    )
    library_count, library_abis = 0, set()
    for name, info in scoped_entries:
        if not info.is_dir() and (library := _native_library_parts(name, kind)) is not None:
            library_count += 1
            library_abis.add(library[0])
    abis = sorted(library_abis)
    manifests = []
    for prefix in prefixes:
        module = prefix[:-1] if kind == "aab" else None
        entry = prefix + "manifest/AndroidManifest.xml" if kind == "aab" else "AndroidManifest.xml"
        manifest, consumed = manifest_header(
            archive, entries, entry, remaining_bytes, module=module
        )
        remaining_bytes -= consumed
        manifests.append(manifest)
    result = {
        "entry_count": len(entries),
        "native_scope": ("selected_module" if len(modules) == 1 else "selected_modules")
        if kind == "aab"
        else "archive",
        "native_library_count": library_count,
        "native_abis": abis[:MAX_SUMMARY_ABIS],
        "native_abi_count": len(abis),
        "native_abis_truncated": len(abis) > MAX_SUMMARY_ABIS,
    }
    if kind != "aab" or len(modules) == 1:
        result["manifest"] = manifests[0]
    else:
        result["manifests"] = manifests
    return result
