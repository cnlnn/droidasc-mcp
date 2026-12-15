import re

import pytest

from droidasc_mcp.service import _DEX_SIMPLE_NAME, _normalize_dex_query


def test_exact_dex_name_covers_the_same_unicode_code_points():
    allowed = re.compile(
        r"[A-Za-z0-9 $_\-\u00a0-\u1fff\u2000-\u200a\u2010-\u2027"
        r"\u202f\u2030-\ud7ff\ue000-\uffef\U00010000-\U0010ffff]+"
    ).fullmatch
    actual = re.compile(_DEX_SIMPLE_NAME).fullmatch
    for code_point in range(0x110000):
        char = chr(code_point)
        assert bool(actual(char)) == bool(allowed(char)), f"U+{code_point:04X}"


@pytest.mark.parametrize(
    ("operation", "kind", "suffix"),
    [
        ("find_method_refs", "method", "-><init>([[Lpkg/\U00010000;)V"),
        ("find_field_refs", "field", "->the field:[Lpkg/\U0010ffff;"),
    ],
)
def test_exact_descriptor_validation_preserves_the_captured_owner(operation, kind, suffix):
    owner = "Lpkg/\u00a0\u202f\U0001f600;"
    descriptor_key = f"{kind}_descriptor"
    normalized = _normalize_dex_query({"operation": operation, descriptor_key: owner + suffix})
    assert normalized["class_name"] == owner
    with pytest.raises(ValueError, match=descriptor_key):
        _normalize_dex_query({"operation": operation, descriptor_key: "Lpkg/\u200b;" + suffix})
