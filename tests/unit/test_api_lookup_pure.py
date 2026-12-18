# -*- coding: utf-8 -*-
from revit_mcp.api_lookup import close_matches, parse_query


def test_parse_query():
    assert parse_query("Wall") == [("Wall", None)]
    assert parse_query("DB.Wall.Flip()") == [("Wall.Flip", None), ("Wall", "Flip")]
    assert parse_query("Autodesk.Revit.DB.Architecture.Room.Area")[-1] == ("Architecture.Room", "Area")
    assert parse_query("") == []


def test_close_matches_keep_spelling():
    options = ["IntegerValue", "Value", "Compare", "InvalidElementId"]
    assert close_matches("integervalue", options)[0] == "IntegerValue"
    assert close_matches("Valu", options)[0] == "Value"
