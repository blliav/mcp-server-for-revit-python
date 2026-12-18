# -*- coding: utf-8 -*-
import pytest

from tools.error_hints import hints_for, precheck


@pytest.mark.parametrize("error_type,error,expected", [
    ("AttributeError", "'ElementId' object has no attribute 'IntegerValue'", "IntegerValue is gone"),
    ("TypeError", "Multiple targets could match: ElementId(Int32), ElementId(Int64)", "eid(i)"),
    ("TypeError", "<System.Int64 object> is not JSON serializable", "dumps(obj)"),
    ("AttributeError", "'NoneType' object has no attribute 'Id'", "first(collector)"),
    ("AttributeError", "Name", "name(e)"),
    ("Exception", "Modification of the document is forbidden.", "DB.Transaction"),
    ("InvalidOperationException", "Collection was modified; enumeration operation may not execute.", "list()"),
    ("TypeError", "619340L is not JSON serializable", "dumps(obj)"),
    ("InvalidOperationException", "The iterator cannot proceed due to changes made to the Element table in Revit's database (typically, This can be the result of an Element deletion).", "list()"),
    ("InvalidOperationException", "Can't edit a group member directly.", "revit-group-edit"),
    ("ArgumentException", "The element belongs to a group and cannot be modified.", "revit-group-edit"),
    ("AttributeError", "'Wall' object has no attribute 'Flipp'", "lookup_revit_api"),
])
def test_known_errors_get_a_hint(error_type, error, expected):
    hints = hints_for(error_type, error)
    assert hints and expected in hints[0]


def test_unknown_error_gets_none_and_shown_hints_are_skipped():
    assert hints_for("ValueError", "bad value") == []
    first = hints_for("AttributeError", "x has no attribute 'IntegerValue'")
    assert hints_for("AttributeError", "x has no attribute 'IntegerValue'", existing=first) != first


def test_precheck_blocks_bare_integer_value_only(monkeypatch):
    assert "IntegerValue" in precheck("print(e.Id.IntegerValue)")
    assert precheck("print(e.Id.Value)") is None
    guarded = "try:\n    v = e.Id.Value\nexcept AttributeError:\n    v = e.Id.IntegerValue"
    assert precheck(guarded) is None
    monkeypatch.setenv("REVIT_MCP_PRECHECK", "0")
    assert precheck("print(e.Id.IntegerValue)") is None
