"""Manifest declarations and conservative, provenance-bearing permission inheritance."""

from __future__ import annotations

import os
import stat
from collections import Counter

ANDROID = "{http://schemas.android.com/apk/res/android}"
COMPONENTS = {"activity", "activity-alias", "service", "receiver", "provider"}
_LAUNCHER_ACTION = "android.intent.action.MAIN"
_LAUNCHER_CATEGORIES = {
    "android.intent.category.LAUNCHER",
    "android.intent.category.LEANBACK_LAUNCHER",
}
MAX_MANIFEST_SNAPSHOT_BYTES = 4 * 1024**2
COMPLETE_COMPACT_PREFIX = b"DROIDASC-MANIFEST-COMPACT-1\n"
PRESERVE_AMBIGUOUS_ACTIVITIES = "preserve_ambiguous"
_COMPACT_EVIDENCE_FIELDS = (
    "source",
    "declaration_status",
    "declaration_count",
    "target_activity_status",
    "target_activity_declaration_count",
)
_DETAILED_FIELDS = {
    "declarations",
    "sdk",
    "application",
    "requested_permissions",
    "declared_permissions",
    "application_metadata",
    "items",
}


def read_snapshot_bytes(path, budget):
    def open_fd(filename, flags):
        return os.open(
            filename, flags | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        )

    try:
        if not stat.S_ISREG(path.lstat().st_mode):
            return None
        with open(path, "rb", opener=open_fd) as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= budget:
                return None
            blob = stream.read(budget + 1)
        if len(blob) == info.st_size:
            return blob
    except OSError:
        pass
    return None


def attributes(element):
    return dict(element.attrib) if element is not None else {}


def attr(element, name):
    return element.get(ANDROID + name) if element is not None else None


def boolean(value, default=None):
    if value is None:
        return default
    if value.lower() in {"true", "1", "0xffffffff"}:
        return True
    if value.lower() in {"false", "0", "0x0", "0x00000000"}:
        return False
    return None


def qualified(name, package):
    if not name or name.startswith(("@", "?")) or "${" in name:
        return None
    if name.startswith("."):
        return package + name if package else None
    if "." not in name:
        return package + "." + name if package else None
    return name


def permission(value, source):
    return {
        "value": value or None,
        "source": source,
        "resolved": value is None or (not value.startswith(("@", "?")) and "${" not in value),
    }


def inherited(element, name, fallback, source="component"):
    value = attr(element, name)
    return permission(value, source) if value is not None else fallback


def _header_elements(root):
    from .archive_errors import ArchiveError

    if root.tag != "manifest":
        raise ArchiveError("invalid_manifest", "Root element must be manifest")
    apps = root.findall("application")
    if len(apps) > 1 or len(root.findall("uses-sdk")) > 1:
        raise ArchiveError("invalid_manifest", "Manifest has ambiguous application or SDK elements")
    return apps[0] if apps else None, root.find("uses-sdk")


def header(root):
    app, sdk = _header_elements(root)
    return {
        "package_name": root.get("package"),
        "version_name": attr(root, "versionName"),
        "version_code": attr(root, "versionCode"),
        "min_sdk": attr(sdk, "minSdkVersion"),
        "target_sdk": attr(sdk, "targetSdkVersion"),
        "application_name": attr(app, "name"),
        "resource_values_resolved": False,
    }


def _activity_ambiguities(app, package, preserve):
    if not preserve or app is None:
        return {}
    # Count across the whole Manifest before resolving an alias or returning a page.
    counts = Counter(
        name
        for element in app.iterfind("activity")
        if (name := qualified(attr(element, "name"), package))
    )
    return {name: count for name, count in counts.items() if count > 1}


def _declared_components(app, package, preserve, activities):
    from .archive_errors import DuplicateActivityDeclarationError

    component_index = 0
    for element in app if app is not None else []:
        if element.tag not in COMPONENTS:
            continue
        name = qualified(attr(element, "name"), package)
        if element.tag == "activity" and name:
            if not preserve and name in activities:
                raise DuplicateActivityDeclarationError()
            activities[name] = component_index
        yield component_index, element, name
        component_index += 1


def _activity_evidence(kind, name, target, activities, ambiguous, *, include_alias):
    if kind == "activity" and name in ambiguous:
        return {"declaration_status": "ambiguous_duplicate", "declaration_count": ambiguous[name]}
    if kind != "activity-alias" or not include_alias:
        return {}
    if target in ambiguous:
        return {
            "target_activity_status": "ambiguous_duplicate",
            "target_activity_declaration_count": ambiguous[target],
        }
    return {
        "target_activity_status": (
            "declared_before_alias" if target in activities else "unresolved_or_missing"
        )
    }


def _activity_policy(ambiguous, preserve):
    if not preserve:
        return {}
    return {
        "activity_declaration_policy": PRESERVE_AMBIGUOUS_ACTIVITIES,
        "ambiguous_activity_names": len(ambiguous),
        "ambiguous_activity_declarations": sum(ambiguous.values()),
    }


def _effective_enabled(app_enabled, declared_enabled, enabled):
    component_enabled = True if declared_enabled is None else enabled
    if False in (component_enabled, app_enabled):
        return False
    return True if component_enabled is True and app_enabled is True else None


def summarize_launchers(root, offset, limit, *, allow_ambiguous_activities=False, source_entry):
    from .archive_worker import page

    app, _ = _header_elements(root)
    package = root.get("package")
    declared_app_enabled = attr(app, "enabled")
    app_enabled = boolean(declared_app_enabled, True) if app is not None else None
    ambiguous = _activity_ambiguities(app, package, allow_ambiguous_activities)
    launchers, activities = [], {}
    for index, element, name in _declared_components(
        app, package, allow_ambiguous_activities, activities
    ):
        kind = element.tag
        if kind not in {"activity", "activity-alias"}:
            continue
        filters = []
        for filter_index, intent in enumerate(element.iterfind("intent-filter")):
            if not any(
                attr(node, "name") == _LAUNCHER_ACTION for node in intent.iterfind("action")
            ):
                continue
            categories = list(
                dict.fromkeys(
                    value
                    for node in intent.iterfind("category")
                    if (value := attr(node, "name")) in _LAUNCHER_CATEGORIES
                )
            )
            if categories:
                filters.append({"intent_filter_index": filter_index, "categories": categories})
        if not filters:
            continue
        declared_enabled = attr(element, "enabled")
        enabled = boolean(declared_enabled)
        row = {
            "kind": kind,
            "name": name,
            "declared_name": attr(element, "name"),
            "declared_enabled": declared_enabled,
            "enabled": enabled,
            "effective_enabled": _effective_enabled(app_enabled, declared_enabled, enabled),
            "exported": boolean(attr(element, "exported")),
            "source": {"entry": source_entry, "component_index": index},
            "launcher_filters": filters,
        }
        declared_target = attr(element, "targetActivity") if kind == "activity-alias" else None
        target = qualified(declared_target, package)
        row.update(
            _activity_evidence(kind, name, target, activities, ambiguous, include_alias=True)
        )
        if kind == "activity-alias":
            row.update(declared_target_activity=declared_target, target_activity=target)
        launchers.append(row)
    for row in launchers:
        status = row.get("target_activity_status")
        target = row.get("target_activity")
        if status in ("declared_before_alias", "unresolved_or_missing") and target in activities:
            if status != "declared_before_alias":
                row["target_activity_status"] = "declared_after_alias"
            row["target_activity_source"] = {
                "entry": source_entry,
                "component_index": activities[target],
            }
    return {
        "view": "launchers",
        "coverage": "declared_launcher_intent_filters",
        "runtime_resolution": "not_performed",
        "package_name": package,
        "declared_application_enabled": declared_app_enabled,
        "application_enabled": app_enabled,
        "resource_values_resolved": False,
        "exported_defaults_resolved": False,
        **_activity_policy(ambiguous, allow_ambiguous_activities),
        **page(launchers, offset, limit),
    }


def summarize(
    root,
    offset,
    limit,
    *,
    compact=False,
    allow_ambiguous_activities=False,
    source_entry="AndroidManifest.xml",
):
    from .archive_worker import page

    app, sdk = _header_elements(root)
    package = root.get("package")
    declared_app_permission = attr(app, "permission")
    app_permission = permission(
        declared_app_permission, "none" if declared_app_permission is None else "application"
    )
    app_enabled = boolean(attr(app, "enabled"), True)
    ambiguous = _activity_ambiguities(app, package, allow_ambiguous_activities)
    components, activities = [], {}
    for index, element, name in _declared_components(
        app, package, allow_ambiguous_activities, activities
    ):
        kind = element.tag
        declared_permission = attr(element, "permission")
        if declared_permission is not None:
            effective_permission = permission(declared_permission, "component")
        elif kind == "activity-alias":
            # Android aliases do not inherit the target or application's permission.
            effective_permission = permission(None, "alias_default")
        else:
            effective_permission = app_permission
        exported = boolean(attr(element, "exported"))
        declared_enabled = attr(element, "enabled")
        enabled = boolean(declared_enabled)
        source = (
            {"entry": source_entry, "component_index": index}
            if allow_ambiguous_activities or not compact
            else None
        )
        target = None
        if not compact or (allow_ambiguous_activities and kind == "activity-alias"):
            target = qualified(attr(element, "targetActivity"), package)
        evidence = _activity_evidence(
            kind,
            name,
            target,
            activities,
            ambiguous,
            include_alias=allow_ambiguous_activities or not compact,
        )
        if compact:
            provider = kind == "provider"
            components.append(
                {
                    "kind": kind,
                    "name": name,
                    "exported": exported,
                    "enabled": enabled,
                    "permission": declared_permission,
                    "effective_permission": effective_permission["value"],
                    "read_permission": attr(element, "readPermission") if provider else None,
                    "write_permission": attr(element, "writePermission") if provider else None,
                    "effective_read_permission": inherited(
                        element, "readPermission", effective_permission
                    )["value"]
                    if provider
                    else None,
                    "effective_write_permission": inherited(
                        element, "writePermission", effective_permission
                    )["value"]
                    if provider
                    else None,
                    "intent_actions": [
                        action_name
                        for intent in element.iterfind("intent-filter")
                        for action in intent.iterfind("action")
                        if (action_name := attr(action, "name"))
                    ],
                    **({"source": source} if source is not None else {}),
                    **({"target_activity": target} if "target_activity_status" in evidence else {}),
                    **evidence,
                }
            )
            continue
        row = {
            "kind": kind,
            "name": name,
            "target_activity": target,
            "declarations": attributes(element),
            "exported": exported,
            "exported_status": "declared" if exported is not None else "unspecified_or_unresolved",
            "enabled": enabled,
            "effective_enabled": _effective_enabled(app_enabled, declared_enabled, enabled),
            "effective_permission": effective_permission,
            "intent_filters": [
                {
                    "declarations": attributes(intent),
                    "actions": [attributes(e) for e in intent.findall("action")],
                    "categories": [attributes(e) for e in intent.findall("category")],
                    "data": [attributes(e) for e in intent.findall("data")],
                }
                for intent in element.findall("intent-filter")
            ],
            "metadata": [attributes(e) for e in element.findall("meta-data")],
            "source": source,
            **evidence,
        }
        if kind == "provider":
            row.update(
                effective_read_permission=inherited(
                    element, "readPermission", effective_permission
                ),
                effective_write_permission=inherited(
                    element, "writePermission", effective_permission
                ),
                path_permissions=[attributes(e) for e in element.findall("path-permission")],
                grant_uri_permissions=[
                    attributes(e) for e in element.findall("grant-uri-permission")
                ],
            )
        components.append(row)
    summary = {
        "package_name": package,
        "declarations": attributes(root),
        "sdk": attributes(sdk),
        "application": attributes(app),
        "requested_permissions": [
            {"tag": e.tag, "declarations": attributes(e)}
            for e in root
            if e.tag in {"uses-permission", "uses-permission-sdk-23", "uses-permission-sdk-m"}
        ],
        **(
            {}
            if compact
            else {
                "declared_permissions": [attributes(e) for e in root.findall("permission")],
                "application_metadata": [attributes(e) for e in app.findall("meta-data")]
                if app is not None
                else [],
            }
        ),
        "coverage": "manifest_declarations_and_permission_inheritance",
        "resource_values_resolved": False,
        "exported_defaults_resolved": False,
        **_activity_policy(ambiguous, allow_ambiguous_activities),
        **page(components, offset, limit),
    }
    return compact_summary(summary, items_are_compact=True) if compact else summary


def _compact_component(row, *, include_evidence=False):
    declarations = row["declarations"]
    provider = row["kind"] == "provider"
    return {
        "kind": row["kind"],
        "name": row["name"],
        "exported": row["exported"],
        "enabled": row["enabled"],
        "permission": declarations.get(ANDROID + "permission"),
        "effective_permission": row["effective_permission"]["value"],
        "read_permission": declarations.get(ANDROID + "readPermission") if provider else None,
        "write_permission": declarations.get(ANDROID + "writePermission") if provider else None,
        "effective_read_permission": row.get("effective_read_permission", {}).get("value"),
        "effective_write_permission": row.get("effective_write_permission", {}).get("value"),
        "intent_actions": [
            name
            for intent in row["intent_filters"]
            for action in intent["actions"]
            if (name := action.get(ANDROID + "name"))
        ],
        **(
            {
                **{key: row[key] for key in _COMPACT_EVIDENCE_FIELDS if key in row},
                **(
                    {"target_activity": row["target_activity"]}
                    if row["kind"] == "activity-alias"
                    else {}
                ),
            }
            if include_evidence
            else {}
        ),
    }


def compact_summary(summary, *, items_are_compact=False):
    declarations, sdk, app = (summary[key] for key in ("declarations", "sdk", "application"))
    include_evidence = summary.get("activity_declaration_policy") == PRESERVE_AMBIGUOUS_ACTIVITIES
    return {
        **{key: value for key, value in summary.items() if key not in _DETAILED_FIELDS},
        "view": "compact",
        "version_name": declarations.get(ANDROID + "versionName"),
        "version_code": declarations.get(ANDROID + "versionCode"),
        "min_sdk": sdk.get(ANDROID + "minSdkVersion"),
        "target_sdk": sdk.get(ANDROID + "targetSdkVersion"),
        "application_name": app.get(ANDROID + "name"),
        "application_permission": app.get(ANDROID + "permission"),
        "debuggable": boolean(app.get(ANDROID + "debuggable")),
        "permissions": sorted(
            name
            for row in summary["requested_permissions"]
            if (name := row["declarations"].get(ANDROID + "name"))
        ),
        "items": summary["items"]
        if items_are_compact
        else [
            _compact_component(row, include_evidence=include_evidence) for row in summary["items"]
        ],
    }
