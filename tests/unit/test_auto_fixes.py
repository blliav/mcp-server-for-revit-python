# -*- coding: utf-8 -*-
from tools import auto_fixes as af


def test_mask_blanks_strings_and_comments_keeps_length():
    code = 'x = "a.IntegerValue" # .IntegerValue\ny = e.IntegerValue\n'
    masked = af.mask(code)
    assert len(masked) == len(code)
    assert masked.count("IntegerValue") == 1
    assert "\n" in masked


def test_integer_value_rewritten_in_code_only():
    code = 's = "e.IntegerValue"  # old: .IntegerValue\nprint(e.Id.IntegerValue)\n'
    fixed, ids = af.apply(code)
    assert ids == [af.INTEGER_VALUE]
    assert 'print(e.Id.Value)' in fixed
    assert '"e.IntegerValue"' in fixed and "# old: .IntegerValue" in fixed


def test_integer_value_with_fallback_left_alone():
    code = "try:\n    v = i.Value\nexcept AttributeError:\n    v = i.IntegerValue\n"
    assert af.apply(code) == (code, [])


def test_triple_quoted_strings_are_skipped():
    code = 'doc_text = """\nuse e.IntegerValue\n"""\nprint(1)\n'
    assert af.apply(code) == (code, [])


def test_json_dumps_uses_helper():
    code = "import json\nprint(json.dumps({'id': e.Id}, indent=2))\n"
    fixed, ids = af.apply(code)
    assert ids == [af.JSON_DUMPS]
    assert "print(dumps({'id': e.Id}, indent=2))" in fixed


def test_json_dumps_left_when_script_defines_dumps():
    code = "from json import dumps\nprint(json.dumps(x))\n"
    assert af.apply(code) == (code, [])


def test_collector_listed_when_loop_deletes():
    code = ("walls = DB.FilteredElementCollector(doc).OfClass(DB.Wall)\n"
            "for w in walls:\n"
            "    # remove it\n"
            "\n"
            "    doc.Delete(w.Id)\n"
            "print('done')\n")
    fixed, ids = af.apply(code)
    assert ids == [af.LIST_COLLECTOR]
    assert "for w in list(walls):" in fixed


def test_loop_without_delete_or_already_listed_is_left():
    code = ("for w in walls:\n    print(w.Id)\n"
            "for w in list(walls):\n    doc.Delete(w.Id)\n")
    assert af.apply(code) == (code, [])


def test_delete_after_loop_does_not_count():
    code = "for w in walls:\n    print(w)\ndoc.Delete(x)\n"
    assert af.apply(code) == (code, [])


def test_disabled(monkeypatch):
    monkeypatch.setenv("REVIT_MCP_AUTOFIX", "0")
    code = "print(e.Id.IntegerValue)"
    assert af.apply(code) == (code, [])


def test_notes_say_fixed_for_you():
    notes = af.notes_for([af.INTEGER_VALUE, af.JSON_DUMPS, af.LIST_COLLECTOR])
    assert len(notes) == 3 and all(n.startswith("Fixed for you:") for n in notes)


def test_no_transaction_is_ever_added():
    code = "w.Location.Move(v)\n"
    assert af.apply(code) == (code, [])
