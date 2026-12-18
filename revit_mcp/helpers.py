# -*- coding: UTF-8 -*-
"""Small helpers preloaded into execute_revit_code scripts.

They cover the code Claude most often rewrote and got wrong: element ids
(IntegerValue was removed in Revit 2026), element names, JSON output of .NET
numbers, empty lookups, and metric conversion from Revit's internal feet.

IronPython 2.7 compatible. DB and System are imported lazily so the pure
parts can be unit tested outside Revit.
"""
import json

try:
    from pyrevit import DB
except Exception:  # outside Revit (unit tests)
    DB = None

try:
    import System
except Exception:  # outside Revit (unit tests)
    System = None

FOOT = 0.3048
SQFT = FOOT * FOOT
CUFT = FOOT * FOOT * FOOT

try:
    _text_types = (str, unicode)  # noqa: F821  IronPython 2
    _int_types = (int, long)  # noqa: F821
except NameError:  # CPython 3
    _text_types = (str,)
    _int_types = (int,)

__all__ = ["eid", "id_of", "name", "dumps", "first", "m", "m2", "m3"]


def eid(value):
    """Build an ElementId from a number: DB.ElementId(System.Int64(value))."""
    if DB is not None and isinstance(value, DB.ElementId):
        return value
    number = int(value)
    if System is not None:
        try:
            return DB.ElementId(System.Int64(number))
        except Exception:
            pass  # Revit 2023 and older take Int32
    return DB.ElementId(number)


def id_of(item):
    """Return an element's or ElementId's id as a plain int, or None."""
    if item is None:
        return None
    if isinstance(item, _int_types):
        return int(item)
    element_id = getattr(item, "Id", None)
    if element_id is not None and not isinstance(element_id, _int_types):
        item = element_id
    value = getattr(item, "Value", None)
    if value is None:
        value = getattr(item, "IntegerValue", None)  # Revit 2023 and older
    return None if value is None else int(value)


def name(element, default=u""):
    """Return an element's or type's name as unicode, never raising."""
    if element is None:
        return default
    try:
        value = element.Name
    except Exception:
        value = None
        if DB is not None:
            try:
                value = DB.Element.Name.__get__(element)  # works in Revit 2026
            except Exception:
                try:
                    value = DB.Element.Name.GetValue(element)
                except Exception:
                    value = None
    if value is None:
        return default
    try:
        return unicode(value)  # noqa: F821
    except NameError:
        return str(value)


def _convert(obj):
    if DB is not None:
        if isinstance(obj, DB.ElementId):
            return id_of(obj)
        if isinstance(obj, DB.XYZ):
            return [obj.X, obj.Y, obj.Z]
        if isinstance(obj, DB.Element):
            return {"id": id_of(obj), "name": name(obj)}
    for attr in ("Value", "IntegerValue"):
        if hasattr(obj, attr) and hasattr(obj, "Compare"):  # ElementId look-alike
            return int(getattr(obj, attr))
    try:
        return int(obj) if float(obj) == int(obj) else float(obj)
    except Exception:
        pass
    if isinstance(obj, (set, frozenset, tuple)):
        return list(obj)
    try:
        return [x for x in obj]
    except Exception:
        pass
    try:
        return unicode(obj)  # noqa: F821
    except NameError:
        return str(obj)


def dumps(obj, **kwargs):
    """json.dumps that converts ElementIds, .NET numbers, XYZ and elements."""
    kwargs.setdefault("default", _convert)
    return json.dumps(obj, **kwargs)


def first(items, default=None):
    """First item of a collector or iterable, or default when empty."""
    if items is None:
        return default
    first_element = getattr(items, "FirstElement", None)
    if first_element is not None:
        try:
            value = first_element()
            return default if value is None else value
        except Exception:
            pass
    for item in items:
        return item
    return default


def _round(value, digits):
    return value if digits is None else round(value, digits)


def m(feet, digits=None):
    """Feet (Revit internal length) to metres."""
    return _round(float(feet) * FOOT, digits)


def m2(square_feet, digits=None):
    """Square feet (Revit internal area) to square metres."""
    return _round(float(square_feet) * SQFT, digits)


def m3(cubic_feet, digits=None):
    """Cubic feet (Revit internal volume) to cubic metres."""
    return _round(float(cubic_feet) * CUFT, digits)


def namespace():
    """Return the helpers to merge into a script's globals."""
    values = dict((key, globals()[key]) for key in __all__)
    if System is not None:
        values["System"] = System
    return values
