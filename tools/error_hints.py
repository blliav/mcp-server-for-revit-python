# -*- coding: utf-8 -*-
"""One-line hints for known execute_revit_code failures, and a pre-run check.

The table is matched against the error type, message and traceback of a failed
script. Add a row when the failure log shows a cause that repeats.
"""

import os
import re
from typing import Iterable, List, Optional, Tuple

# (pattern searched in "ErrorType: message\ntraceback", hint)
HINTS: Tuple[Tuple[re.Pattern, str], ...] = (
    (re.compile(r"IntegerValue"),
     "ElementId.IntegerValue is gone in Revit 2026 (deprecated since 2024). "
     "Read ids with .Value or id_of(x); build them with eid(i) or "
     "DB.ElementId(System.Int64(i))."),
    (re.compile(r"ElementId.*(?:overload|Multiple targets could match|expected Int64|expected int)"
                r"|(?:overload|Multiple targets could match).*ElementId", re.IGNORECASE),
     "Build ids with eid(i) or DB.ElementId(System.Int64(i)); a bare int "
     "matches more than one ElementId constructor."),
    (re.compile(r"(?:Int64|Int32|long|ElementId|XYZ).{0,40}not JSON serializable"
                r"|not JSON serializable.{0,40}(?:Int64|Int32|long)"
                r"|\b\d+L is not JSON serializable", re.IGNORECASE),
     "Convert .NET values before json.dumps: int() for ids and numbers, or use "
     "the dumps(obj) helper."),
    (re.compile(r"'NoneType' object has no attribute|NoneType.*has no attribute"),
     "A lookup returned None. Check it before use; first(collector) returns "
     "None safely."),
    (re.compile(r"AttributeError: Name\b|has no attribute 'Name'|attribute 'Name'"),
     "Read names with name(e) or DB.Element.Name.__get__(e)."),
    (re.compile(r"(?:global )?name 'System' is not defined"),
     "System is preloaded now, but in a nested scope add 'import System' at the top."),
    (re.compile(r"[Mm]odification of the document is forbidden|outside of (?:a )?transaction"
                r"|[Mm]odifying is forbidden"),
     "Model changes must run inside t = DB.Transaction(doc, 'name'); t.Start() ... "
     "t.Commit()."),
    (re.compile(r"[Cc]ollection was modified|enumeration operation may not execute"
                r"|iterator cannot proceed due to changes made to the Element table"),
     "Wrap the collector in list() before deleting or creating elements in the loop."),
    (re.compile(r"codec can't (?:en|de)code|UnicodeEncodeError|UnicodeDecodeError"),
     "Build Hebrew and other non-ASCII strings from code points (u''.join(unichr(c) "
     "for c in ...)) and print unicode, not str()."),
    (re.compile(r"group member|member of (?:a |the )?group|belongs to (?:a |the )?group"
                r"|edit(?:ing)? (?:a |the )?group", re.IGNORECASE),
     "Elements inside a group can't be edited directly. Use the revit-group-edit "
     "skill: save the group, edit the saved file, reload it with GroupType.LoadFrom."),
    # Generic wrong-member error last, so the specific rows above win.
    (re.compile(r"AttributeError|has no attribute|MissingMemberException"),
     "This member may not exist on this type in this Revit version. Check it "
     "with lookup_revit_api('Type.Member')."),
)

_INTEGER_VALUE = re.compile(r"\.IntegerValue\b")
_FALLBACK = re.compile(r"AttributeError|hasattr\([^)]*IntegerValue|getattr\([^)]*IntegerValue")


def hints_for(error_type: Optional[str], error: Optional[str],
              traceback_text: Optional[str] = None,
              existing: Iterable[str] = ()) -> List[str]:
    """Return the hints that match, at most two, skipping ones already shown."""
    haystack = "{}: {}\n{}".format(error_type or "", error or "", traceback_text or "")
    shown = " ".join(existing)
    found: List[str] = []
    for pattern, hint in HINTS:
        if pattern.search(haystack) and hint not in found and hint not in shown:
            found.append(hint)
        if len(found) == 2:
            break
    return found


def precheck_enabled() -> bool:
    return os.environ.get("REVIT_MCP_PRECHECK", "1").strip().lower() not in (
        "0", "false", "no", "off")


def precheck(code: str) -> Optional[str]:
    """Return a refusal message for a script that would hit a known trap.

    Only IntegerValue is checked. Code that guards it (an AttributeError
    fallback or a hasattr/getattr test) is let through, so scripts that also
    support Revit 2023 still run. With auto-fixes on (tools/auto_fixes.py)
    a bare .IntegerValue is rewritten first, so this only fires when they are off.
    """
    if not precheck_enabled() or not code:
        return None
    if _INTEGER_VALUE.search(code) and not _FALLBACK.search(code):
        return (
            "Not sent to Revit: the script uses .IntegerValue, which Revit 2026 "
            "removed. Use .Value or id_of(x) to read ids, and eid(i) or "
            "DB.ElementId(System.Int64(i)) to build them, then run it again."
        )
    return None
