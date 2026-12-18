# -*- coding: utf-8 -*-
"""Durable, anonymised log of execute_revit_code calls.

Every call writes one JSON line: time, tool, status, duration, Revit
version and whether the script opens a transaction. A failed call also keeps
the anonymised script and the end of its traceback. When the next call from
the same MCP server process succeeds within FIX_WINDOW seconds, that script is
kept beside the failure as its fix.

The log lives outside Temp so it survives cleanups:
    %LOCALAPPDATA%\\revit-mcp\\runs\\runs-YYYY-MM-DD.jsonl
REVIT_MCP_LOG_DIR moves it; REVIT_MCP_LOG=0 turns it off. Files older than
RETENTION_DAYS are removed, and the oldest files go first once the folder is
over MAX_TOTAL_BYTES.

Writing the log must never change a tool result, so every public function
here swallows its own errors.
"""

import contextvars
import datetime as _dt
import getpass
import json
import os
import re
import threading
import time
import uuid
from typing import Any, Dict, List, Optional

RETENTION_DAYS = 90
MAX_TOTAL_BYTES = 200 * 1024 * 1024
FIX_WINDOW = 10 * 60  # seconds
TRACEBACK_LINES = 8
MAX_SCRIPT_CHARS = 20000

# The Revit instance a call was routed to, set by the transport in main.py.
current_target: contextvars.ContextVar = contextvars.ContextVar(
    "revit_mcp_current_target", default=None
)
# A note when the transport recovered from a lost connection (see main.py).
current_routing_note: contextvars.ContextVar = contextvars.ContextVar(
    "revit_mcp_routing_note", default=None
)

_LOCK = threading.Lock()
_SESSION = uuid.uuid4().hex[:12]
_state: Dict[str, Any] = {"seq": 0, "last_failure": None, "pruned_for": None}


# ---------------------------------------------------------------- settings

def enabled() -> bool:
    return os.environ.get("REVIT_MCP_LOG", "1").strip().lower() not in (
        "0", "false", "no", "off")


def log_dir() -> str:
    explicit = os.environ.get("REVIT_MCP_LOG_DIR")
    if explicit:
        return explicit
    base = os.environ.get("LOCALAPPDATA")
    if base:
        return os.path.join(base, "revit-mcp", "runs")
    return os.path.join(os.path.expanduser("~"), ".local", "share", "revit-mcp", "runs")


# ------------------------------------------------------------- anonymising

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_CLOUD = re.compile(r"(?:Autodesk Docs|BIM 360|BIM360|cloud)://[^\s'\"<>]*", re.IGNORECASE)
_UNC = re.compile(r"\\\\(?:\\\\)?[^\s'\"<>\\]+(?:\\{1,2}[^\s'\"<>\\]+)*")
_DRIVE = re.compile(r"\b[A-Za-z]:(?:\\\\?|/)[^\s'\"<>]*")
_POSIX_HOME = re.compile(r"/(?:home|Users)/[^\s'\"<>]*")


def _user_names():
    names = set()
    for value in (os.environ.get("USERNAME"), os.environ.get("USER")):
        if value and len(value) >= 3:
            names.add(value)
    try:
        value = getpass.getuser()
        if value and len(value) >= 3:
            names.add(value)
    except Exception:
        pass
    return names


def anonymise(text: Any, document_title: Optional[str] = None) -> str:
    """Replace document titles, paths, user names and emails with placeholders.

    API calls, exception types and messages are kept, since those are what a
    weekly review needs.
    """
    if text is None:
        return ""
    text = str(text)
    text = _CLOUD.sub("<cloud-path>", text)
    text = _DRIVE.sub("<path>", text)
    text = _UNC.sub("<unc-path>", text)
    text = _POSIX_HOME.sub("<path>", text)
    if document_title and document_title not in ("Unknown", "") and len(document_title) >= 3:
        text = text.replace(document_title, "<doc>")
        stem = os.path.splitext(document_title)[0]
        if len(stem) >= 3:
            text = text.replace(stem, "<doc>")
    text = _EMAIL.sub("<email>", text)
    for name in _user_names():
        text = re.sub(re.escape(name), "<user>", text, flags=re.IGNORECASE)
    return text


# --------------------------------------------------------- classification

# Direct Transaction objects, or a guard helper such as G.tx(...).
_TRANSACTION = re.compile(r"\b(?:Sub)?Transaction(?:Group)?\s*\(|\b\w+\.tx\s*\(")
_CONNECTION_MARKERS = (
    "No healthy Revit instances", "is unavailable in the current discovery",
    "Multiple Revit instances are active", "All connection attempts failed",
    "ConnectError", "Connection refused", "pyRevit Routes was not found",
)


def opens_transaction(code: str) -> bool:
    return bool(_TRANSACTION.search(code or ""))


def _json_in(text: str) -> Optional[Dict[str, Any]]:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        value = json.loads(text[start:end + 1])
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def classify(response: Any) -> Dict[str, Any]:
    """Return status and error details for a raw revit_post result.

    Script errors come back from the transport as the string
    "Error: 500 - {json} (Revit A on port 48884)", so the JSON body is parsed
    out of it.
    """
    if isinstance(response, dict):
        status = str(response.get("status", "")).lower()
        if status == "success":
            return {"status": "ok"}
        return {
            "status": "error",
            "error_type": response.get("error_type"),
            "error": response.get("error") or response.get("message"),
            "traceback": response.get("traceback"),
        }
    text = str(response or "")
    if text.startswith("Error: Request timed out") or "timed out" in text[:80]:
        return {"status": "timeout", "error": text}
    if "declined the request" in text:
        return {"status": "declined", "error": text}
    if any(marker in text for marker in _CONNECTION_MARKERS):
        return {"status": "connection", "error": text}
    body = _json_in(text)
    if body and (body.get("error") or body.get("error_type")):
        return {
            "status": "error",
            "error_type": body.get("error_type"),
            "error": body.get("error"),
            "traceback": body.get("traceback"),
        }
    if text.startswith("Error"):
        return {"status": "error", "error": text}
    return {"status": "ok"}


def _tail(traceback_text: Any) -> Optional[str]:
    if not traceback_text:
        return None
    lines = [line for line in str(traceback_text).splitlines() if line.strip()]
    return "\n".join(lines[-TRACEBACK_LINES:])


# ---------------------------------------------------------------- writing

def _today_file(now: _dt.datetime) -> str:
    return os.path.join(log_dir(), "runs-{}.jsonl".format(now.strftime("%Y-%m-%d")))


def prune(now: Optional[_dt.datetime] = None) -> None:
    """Remove files past RETENTION_DAYS, then the oldest past the size cap."""
    now = now or _dt.datetime.now()
    folder = log_dir()
    try:
        names = sorted(n for n in os.listdir(folder)
                       if n.startswith("runs-") and n.endswith(".jsonl"))
    except OSError:
        return
    cutoff = (now - _dt.timedelta(days=RETENTION_DAYS)).strftime("%Y-%m-%d")
    kept = []
    for name in names:
        if name[5:15] < cutoff:
            try:
                os.remove(os.path.join(folder, name))
            except OSError:
                pass
        else:
            kept.append(name)
    sizes = []
    for name in kept:
        try:
            sizes.append((name, os.path.getsize(os.path.join(folder, name))))
        except OSError:
            pass
    total = sum(size for _, size in sizes)
    for name, size in sizes[:-1]:  # never delete today's file
        if total <= MAX_TOTAL_BYTES:
            break
        try:
            os.remove(os.path.join(folder, name))
            total -= size
        except OSError:
            pass


def _write(record: Dict[str, Any]) -> None:
    now = _dt.datetime.now()
    folder = log_dir()
    os.makedirs(folder, exist_ok=True)
    day = now.strftime("%Y-%m-%d")
    if _state["pruned_for"] != day:
        _state["pruned_for"] = day
        prune(now)
    line = json.dumps(record, ensure_ascii=False, default=str) + "\n"
    with open(_today_file(now), "a", encoding="utf-8") as handle:
        handle.write(line)


def _target_fields() -> Dict[str, Any]:
    target = current_target.get()
    if target is None:
        return {}
    return {
        "instance": getattr(target, "selector", None),
        "revit_version": getattr(target, "revit_version", None),
    }


def record_call(tool: str, code: str, started: float, response: Any,
                status_override: Optional[str] = None,
                error_override: Optional[str] = None,
                autofixes: Optional[List[str]] = None) -> Optional[Dict[str, Any]]:
    """Write one line for a finished call. Returns the record, or None."""
    if not enabled():
        return None
    try:
        with _LOCK:
            _state["seq"] += 1
            seq = _state["seq"]
            duration_ms = int(round((time.monotonic() - started) * 1000))
            info = classify(response)
            if status_override:
                info = {"status": status_override, "error": error_override}
            target = current_target.get()
            title = getattr(target, "document_title", None)
            record: Dict[str, Any] = {
                "ts": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
                "session": _SESSION,
                "seq": seq,
                "tool": tool,
                "status": info["status"],
                "duration_ms": duration_ms,
                "transaction": opens_transaction(code),
                "code_chars": len(code or ""),
            }
            record.update(_target_fields())
            if autofixes:
                record["autofixes"] = list(autofixes)
            note = current_routing_note.get()
            if note:
                record["routing_note"] = anonymise(note, title)

            if info["status"] != "ok":
                record["error_type"] = info.get("error_type")
                record["error"] = anonymise(str(info.get("error") or "")[:2000], title)
                tail = _tail(info.get("traceback"))
                if tail:
                    record["traceback_tail"] = anonymise(tail, title)
                record["script"] = anonymise((code or "")[:MAX_SCRIPT_CHARS], title)
                if info["status"] in ("error", "blocked"):
                    _state["last_failure"] = (seq, time.monotonic())
                else:
                    _state["last_failure"] = None
            else:
                last = _state["last_failure"]
                if last and time.monotonic() - last[1] <= FIX_WINDOW:
                    record["fixes_seq"] = last[0]
                    record["script"] = anonymise((code or "")[:MAX_SCRIPT_CHARS], title)
                _state["last_failure"] = None
            _write(record)
            return record
    except Exception:
        return None
