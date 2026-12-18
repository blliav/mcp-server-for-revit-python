# -*- coding: utf-8 -*-
"""Failure log: classification, anonymising, fix pairing, retention."""
import datetime as dt
import json
import os
import time
from types import SimpleNamespace

import pytest

from tools import failure_log as fl


@pytest.fixture(autouse=True)
def log_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("REVIT_MCP_LOG_DIR", str(tmp_path))
    monkeypatch.setenv("REVIT_MCP_LOG", "1")
    monkeypatch.setenv("USERNAME", "betsalel")
    fl._state.update({"seq": 0, "last_failure": None, "pruned_for": None})
    fl.current_target.set(None)
    fl.current_routing_note.set(None)
    return tmp_path


def _lines(folder):
    lines = []
    for name in sorted(os.listdir(folder)):
        with open(os.path.join(folder, name), encoding="utf-8") as handle:
            lines += [json.loads(line) for line in handle]
    return lines


SCRIPT_ERROR = 'Error: 500 - ' + json.dumps({
    "status": "error", "error": "AttributeError: 'ElementId' object has no attribute 'IntegerValue'",
    "error_type": "AttributeError",
    "traceback": "Traceback (most recent call last):\n  File \"<string>\", line 3, in <module>\nAttributeError: 'ElementId' object has no attribute 'IntegerValue'",
}) + " (Revit A on port 48884)"


def test_classify_variants():
    assert fl.classify({"status": "success", "output": "x"})["status"] == "ok"
    info = fl.classify(SCRIPT_ERROR)
    assert info["status"] == "error" and info["error_type"] == "AttributeError"
    assert fl.classify("Error: Request timed out after 60.0 seconds.")["status"] == "timeout"
    assert fl.classify("Error: No healthy Revit instances found.")["status"] == "connection"
    assert fl.classify("Error: 403 - The user declined the request in Revit.")["status"] == "declined"


def test_anonymise_paths_users_mail_and_document():
    text = ('doc.PathName == r"C:\\Users\\Betsalel\\x.rvt" or "\\\\FEIGINFS\\PROJ\\a.rvt" '
            'mail bll@example.co.il JRMR-A-Main opened, Autodesk Docs://P/JRMR-A-Main.rvt')
    out = fl.anonymise(text, "JRMR-A-Main.rvt")
    for secret in ("Betsalel", "FEIGINFS", "bll@", "JRMR"):
        assert secret.lower() not in out.lower()
    assert "<path>" in out and "<unc-path>" in out and "<email>" in out and "<doc>" in out
    assert "doc.PathName" in out  # API calls are kept


def test_ok_call_writes_one_short_line(log_folder):
    target = SimpleNamespace(selector="A", revit_version="2026", document_title="JRMR-A-Main.rvt")
    fl.current_target.set(target)
    fl.record_call("execute_revit_code", "print(1)", time.monotonic(), {"status": "success"})
    (line,) = _lines(log_folder)
    assert line["status"] == "ok" and line["revit_version"] == "2026"
    assert line["transaction"] is False and "script" not in line


def test_failure_then_fix_is_paired(log_folder):
    code = "t = DB.Transaction(doc, 'x')\nx = e.Id.IntegerValue"
    fl.record_call("execute_revit_code", code, time.monotonic(), SCRIPT_ERROR)
    fl.record_call("execute_revit_code", "x = e.Id.Value", time.monotonic(), {"status": "success"})
    fail, fix = _lines(log_folder)
    assert fail["status"] == "error" and fail["transaction"] is True
    assert "IntegerValue" in fail["script"] and "IntegerValue" in fail["traceback_tail"]
    assert fix["fixes_seq"] == fail["seq"] and fix["script"] == "x = e.Id.Value"


def test_fix_window_expires(log_folder, monkeypatch):
    fl.record_call("execute_revit_code", "bad", time.monotonic(), SCRIPT_ERROR)
    seq, stamp = fl._state["last_failure"]
    fl._state["last_failure"] = (seq, stamp - fl.FIX_WINDOW - 1)
    fl.record_call("execute_revit_code", "good", time.monotonic(), {"status": "success"})
    assert "fixes_seq" not in _lines(log_folder)[1]


def test_disabled_writes_nothing(log_folder, monkeypatch):
    monkeypatch.setenv("REVIT_MCP_LOG", "0")
    assert fl.record_call("execute_revit_code", "x", time.monotonic(), SCRIPT_ERROR) is None
    assert os.listdir(log_folder) == []


def test_log_errors_never_raise(monkeypatch, tmp_path):
    blocker = tmp_path / "a_file"
    blocker.write_text("x")
    monkeypatch.setenv("REVIT_MCP_LOG_DIR", str(blocker / "sub"))
    assert fl.record_call("execute_revit_code", "x", time.monotonic(), SCRIPT_ERROR) is None


def test_prune_by_age_and_size(log_folder, monkeypatch):
    now = dt.datetime(2026, 12, 18)
    old = (now - dt.timedelta(days=fl.RETENTION_DAYS + 1)).strftime("%Y-%m-%d")
    for day in (old, "2026-12-01", "2026-12-17", "2026-12-18"):
        with open(os.path.join(log_folder, "runs-{}.jsonl".format(day)), "w") as handle:
            handle.write("x" * 100)
    monkeypatch.setattr(fl, "MAX_TOTAL_BYTES", 250)
    fl.prune(now)
    assert sorted(os.listdir(log_folder)) == ["runs-2026-12-17.jsonl", "runs-2026-12-18.jsonl"]


def test_guard_helper_counts_as_transaction():
    assert fl.opens_transaction("with G.tx('Move walls'):\n    w.Location.Move(v)")
    assert fl.opens_transaction("t = DB.Transaction(doc, 'x')")
    assert not fl.opens_transaction("print(len(walls))")
