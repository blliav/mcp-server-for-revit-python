# -*- coding: utf-8 -*-
"""Pure parts of the helpers preloaded into execute_revit_code."""
import json

from revit_mcp import helpers


class FakeId(object):
    def __init__(self, value):
        self.Value = value

    def Compare(self, other):  # ElementId look-alike
        return 0


class FakeElement(object):
    def __init__(self, value, name=None):
        self.Id = FakeId(value)
        if name is not None:
            self.Name = name


def test_metric_conversion():
    assert helpers.m(10) == 3.048
    assert helpers.m2(1, 4) == 0.0929
    assert round(helpers.m3(1), 6) == 0.028317


def test_id_of():
    assert helpers.id_of(FakeElement(7)) == 7
    assert helpers.id_of(FakeId(2 ** 40)) == 2 ** 40
    assert helpers.id_of(5) == 5 and helpers.id_of(None) is None


def test_name_never_raises():
    assert helpers.name(FakeElement(1, "Wall 1")) == "Wall 1"
    assert helpers.name(FakeElement(1)) == ""
    assert helpers.name(None, "n/a") == "n/a"


def test_dumps_converts_ids():
    assert json.loads(helpers.dumps({"id": FakeId(3), "ids": {FakeId(4).Value}})) == {"id": 3, "ids": [4]}


def test_first():
    assert helpers.first([]) is None
    assert helpers.first(iter([1, 2])) == 1

    class Collector(object):
        def FirstElement(self):
            return None
    assert helpers.first(Collector(), "none") == "none"


def test_namespace_lists_helpers():
    names = set(helpers.namespace())
    assert {"eid", "id_of", "name", "dumps", "first", "m", "m2", "m3"} <= names
