# -*- coding: utf-8 -*-
"""One retry after a routing failure, without scanning before every call.

Only when a call fails to resolve a Revit instance:
- Revit not found at all: wait RETRY_DELAY once and scan again. If exactly one
  instance has come up (and, for an explicit selector, it holds the model that
  selector last had), the call goes there.
- Selector unavailable (the Revit behind "A" closed and the model is now open
  in another Revit): if exactly one instance holds the model that selector
  last served in this server process, the call goes there.
Otherwise the error lists the instances and their models, and says whether a
Revit process is running but not answering yet (still loading, or a dialog).

The call is retried only when it never reached Revit, so nothing runs twice.
"""

import asyncio
import os
import subprocess
from typing import Any, Dict, Optional, Tuple

from .instance_router import (
    InstanceRoutingError,
    ResolvedInstance,
    discover_snapshot,
    format_instance_mapping,
    normalize_selector,
)

RETRY_DELAY = 2.0
_last_document: Dict[str, str] = {}


def remember(resolved: ResolvedInstance) -> None:
    """Record which model a selector served, for a later recovery."""
    try:
        if resolved.document_title and resolved.document_title != "Unknown":
            _last_document[resolved.selector] = resolved.document_title
            _last_document[resolved.numeric_alias] = resolved.document_title
    except Exception:
        pass


def revit_process_running() -> Optional[bool]:
    """True/False on Windows; None when it can't be told."""
    if os.name != "nt":
        return None
    try:
        out = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq Revit.exe", "/FO", "CSV", "/NH"],
            capture_output=True, text=True, timeout=3,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout
    except Exception:
        return None
    return "revit.exe" in out.lower()


def _loading_note(snapshot) -> str:
    running = revit_process_running()
    if running and not (snapshot and snapshot.instances):
        return (" A Revit process is running but pyRevit Routes is not answering: "
                "Revit may still be loading, or a dialog is open in it.")
    if running is False:
        return " No Revit process is running; start one with launch_revit."
    return ""


def _same_model(snapshot, document: str):
    matches = [item for item in snapshot.instances if item.document_title == document]
    return matches[0] if len(matches) == 1 else None


async def recover(instance: Any, error: InstanceRoutingError,
                  delay: float = RETRY_DELAY) -> Tuple[Optional[ResolvedInstance], str]:
    """Return (instance to retry on, note) or (None, error message to show)."""
    snapshot = getattr(error, "snapshot", None)
    message = str(error)
    try:
        key = normalize_selector(instance)
    except ValueError:
        key = None
    remembered = _last_document.get(key) if key else None

    no_instances = "No healthy Revit instances" in message
    if no_instances:
        await asyncio.sleep(delay)
        snapshot = await discover_snapshot()
        if len(snapshot.instances) == 1:
            only = snapshot.instances[0]
            if key is None or (remembered and only.document_title == remembered):
                return only, ("Revit was not answering at first; it answered on a "
                              "second try as {} ('{}').".format(only.selector, only.document_title))
        if snapshot.instances:
            return None, ("Error: {} A second scan found: {}.".format(
                message, format_instance_mapping(snapshot.instances)))
        return None, "Error: {}{}".format(message, _loading_note(snapshot))

    if snapshot is not None and key is not None and remembered and "is unavailable" in message:
        target = _same_model(snapshot, remembered)
        if target is not None:
            return target, ("Revit {} is no longer running; the same model '{}' is "
                            "open in Revit {}, so the call ran there.".format(
                                key, remembered, target.selector))
    return None, "Error: {}".format(message)
