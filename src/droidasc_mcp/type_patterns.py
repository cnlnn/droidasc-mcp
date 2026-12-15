"""Validate opt-in Dalvik type operand regexes before worker scans."""

import re

_MAX_PATTERN_LENGTH = 4096


def compile_type_pattern(pattern: str) -> re.Pattern[str]:
    if not isinstance(pattern, str) or not pattern or pattern.isspace():
        raise ValueError("Type operand regex requires a nonempty pattern")
    if len(pattern) > _MAX_PATTERN_LENGTH:
        raise ValueError(f"Type operand regex exceeds {_MAX_PATTERN_LENGTH} characters")
    try:
        return re.compile(pattern)
    except (re.error, RecursionError, OverflowError) as exc:
        raise ValueError(f"Invalid type operand regex: {exc}") from exc
