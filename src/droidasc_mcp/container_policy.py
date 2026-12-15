"""Input policies shared by artifact handles and container analysis."""

import re

from .archive_errors import ArchiveError


def is_dex_member(name):
    return name.lower().endswith(".dex")


def validate_budget(value, settings):
    if type(value) is not int or not 1 <= value <= settings.max_apk_bytes:
        raise ValueError("max_uncompressed_bytes must be positive and within the input byte limit")
    return value


def validate_embedded_dex_scope(kind, value):
    if type(value) is not bool or (value and kind != "aab"):
        raise ArchiveError("invalid_query", "include_embedded_dex requires an AAB handle")


def module_selection(kind, module):
    if module is None:
        return None
    if kind == "aab":
        if module == "*":
            return module
        names = module if isinstance(module, list) else [module]
        if (
            1 <= len(names) <= 100
            and all(
                isinstance(name, str)
                and name not in {".", ".."}
                and re.fullmatch(r"[A-Za-z0-9_.-]+", name)
                for name in names
            )
            and len(set(names)) == len(names)
        ):
            return sorted(names) if isinstance(module, list) else module
    raise ArchiveError("invalid_query", "module requires an AAB name, 1-100 distinct names, or *")
