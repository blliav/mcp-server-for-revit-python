# -*- coding: utf-8 -*-
"""Small, safe rewrites of a script before it is sent to Revit.

Each rewrite touches code only, never text inside strings or comments, and
each one that fires returns a short "Fixed for you" note so the caller learns
the right form. Set REVIT_MCP_AUTOFIX=0 to turn them all off.

1. .IntegerValue -> .Value (removed in Revit 2026). Scripts that guard it with
   an AttributeError fallback or hasattr/getattr are left alone.
2. json.dumps(...) -> dumps(...), the preloaded helper that converts
   ElementIds, .NET Int64 and XYZ.
3. for x in <collector>: -> for x in list(<collector>): when the loop body
   deletes elements, so the collector isn't changed while it is read.

A missing transaction is never added automatically: an edit that should have
failed would otherwise become a real change in the model.
"""

import os
import re
from typing import List, Tuple

INTEGER_VALUE = "integer_value"
JSON_DUMPS = "json_dumps"
LIST_COLLECTOR = "list_collector"

NOTES = {
    INTEGER_VALUE: ("Fixed for you: .IntegerValue was changed to .Value (removed in "
                    "Revit 2026). Use .Value or id_of(x) next time."),
    JSON_DUMPS: ("Fixed for you: json.dumps was changed to dumps(), which converts "
                 "ElementIds and .NET numbers. Use dumps() next time."),
    LIST_COLLECTOR: ("Fixed for you: a loop that deletes elements now runs over "
                     "list(...), so the collector isn't changed while it is read."),
}

_INTEGER_VALUE = re.compile(r"\.IntegerValue\b")
_FALLBACK = re.compile(r"AttributeError|hasattr\([^)]*IntegerValue|getattr\([^)]*IntegerValue")
_JSON_DUMPS = re.compile(r"(?<![A-Za-z0-9_.])json\.dumps(?=\s*\()")
_OWN_DUMPS = re.compile(r"(?m)\bdef\s+dumps\b|^\s*dumps\s*=|\bimport\b[^\n]*\bdumps\b")
_FOR_HEADER = re.compile(r"(?m)^([ \t]*)for[ \t]+(.+?)[ \t]+in[ \t]+(.+?)[ \t]*:[ \t]*$")
_DELETE = re.compile(r"\.Delete\s*\(")
_ALREADY_LIST = re.compile(r"^(?:list|tuple|sorted|set|range|xrange|reversed|enumerate)\s*\(|^\[|^\(")


def enabled() -> bool:
    return os.environ.get("REVIT_MCP_AUTOFIX", "1").strip().lower() not in (
        "0", "false", "no", "off")


def mask(code: str) -> str:
    """Return code with every string literal and comment blanked to spaces.

    Lengths and newlines are kept, so positions in the mask match the source.
    """
    out = list(code)
    i, n = 0, len(code)
    while i < n:
        ch = code[i]
        if ch == "#":
            while i < n and code[i] != "\n":
                out[i] = " "
                i += 1
            continue
        if ch in "'\"":
            quote = code[i:i + 3] if code[i:i + 3] in ("'''", '"""') else ch
            start = i
            j = i + len(quote)
            while j < n:
                if code[j] == "\\":
                    j += 2
                    continue
                if code.startswith(quote, j):
                    j += len(quote)
                    break
                if len(quote) == 1 and code[j] == "\n":
                    break
                j += 1
            for k in range(start, min(j, n)):
                if out[k] != "\n":
                    out[k] = " "
            i = j
            continue
        i += 1
    return "".join(out)


def _replace_spans(code: str, spans: List[Tuple[int, int, str]]) -> str:
    for start, end, text in sorted(spans, reverse=True):
        code = code[:start] + text + code[end:]
    return code


def _fix_integer_value(code: str) -> Tuple[str, bool]:
    masked = mask(code)
    if _FALLBACK.search(code):
        return code, False
    spans = [(m.start(), m.end(), ".Value") for m in _INTEGER_VALUE.finditer(masked)]
    if not spans:
        return code, False
    return _replace_spans(code, spans), True


def _fix_json_dumps(code: str) -> Tuple[str, bool]:
    masked = mask(code)
    if _OWN_DUMPS.search(masked):
        return code, False
    spans = [(m.start(), m.end(), "dumps") for m in _JSON_DUMPS.finditer(masked)]
    if not spans:
        return code, False
    return _replace_spans(code, spans), True


def _indent_width(line: str) -> int:
    return len(line.expandtabs(4)) - len(line.expandtabs(4).lstrip())


def _fix_list_collector(code: str) -> Tuple[str, bool]:
    masked = mask(code)
    lines = masked.split("\n")
    offsets, pos = [], 0
    for line in lines:
        offsets.append(pos)
        pos += len(line) + 1
    spans = []
    for header in _FOR_HEADER.finditer(masked):
        expr_start, expr_end = header.start(3), header.end(3)
        expr = code[expr_start:expr_end]
        if _ALREADY_LIST.match(expr.strip()):
            continue
        line_no = masked.count("\n", 0, header.start())
        base = _indent_width(lines[line_no])
        body = []
        for line in lines[line_no + 1:]:
            if not line.strip():
                continue
            if _indent_width(line) <= base:
                break
            body.append(line)
        if body and _DELETE.search("\n".join(body)):
            spans.append((expr_start, expr_end, "list({})".format(expr)))
    if not spans:
        return code, False
    return _replace_spans(code, spans), True


_FIXES = (
    (INTEGER_VALUE, _fix_integer_value),
    (JSON_DUMPS, _fix_json_dumps),
    (LIST_COLLECTOR, _fix_list_collector),
)


def apply(code: str) -> Tuple[str, List[str]]:
    """Return (possibly rewritten code, ids of the fixes that fired)."""
    if not code or not enabled():
        return code, []
    fired: List[str] = []
    for fix_id, fix in _FIXES:
        try:
            new_code, changed = fix(code)
        except Exception:
            continue
        if changed:
            code = new_code
            fired.append(fix_id)
    return code, fired


def notes_for(fix_ids: List[str]) -> List[str]:
    return [NOTES[fix_id] for fix_id in fix_ids if fix_id in NOTES]
