# -*- coding: utf-8 -*-
"""Code execution tools for the MCP server."""

import time
from typing import Optional

from mcp.server.fastmcp import Context
from .utils import format_response, routing_kwargs
from . import failure_log
from .error_hints import hints_for, precheck
from . import auto_fixes


def _with_hints(response, text: str) -> str:
    """Append one-line hints for a failed script to the formatted result."""
    info = failure_log.classify(response)
    if info["status"] != "error":
        return text
    hints = hints_for(info.get("error_type"), info.get("error"),
                      info.get("traceback"), existing=[text])
    if not hints:
        return text
    return text + "\n\n" + "\n".join("Hint: " + hint for hint in hints)


def register_code_execution_tools(mcp, revit_get, revit_post, revit_image=None):
    """Register code execution tools with the MCP server."""
    # Note: revit_get and revit_image are unused but kept for interface consistency
    _ = revit_get, revit_image  # Acknowledge unused parameters

    @mcp.tool()
    async def execute_revit_code(
        code: str,
        description: str = "Code execution",
        ctx: Context = None,
        instance: Optional[str] = None,
    ) -> str:
        """
        Execute IronPython code directly in Revit context.

        The code has access to:
        - doc: The active Revit document
        - uidoc: The active UIDocument (use for UI operations like switching the active view)
        - DB: Revit API Database namespace
        - System: the .NET System namespace
        - revit: pyRevit module
        - print: Function to output text (returned in response)
        - helpers: eid, id_of, name, dumps, first, m, m2, m3

        No transaction is opened automatically. Wrap model-modifying code yourself:
            t = DB.Transaction(doc, "My change")
            t.Start()
            # ... modify model ...
            t.Commit()

        Pass instance="A" (from list_revit_instances) when multiple Revit
        instances are active.
        """
        started = time.monotonic()
        failure_log.current_target.set(None)
        failure_log.current_routing_note.set(None)

        code, fixes = auto_fixes.apply(code)
        fixed_note = "\n".join(auto_fixes.notes_for(fixes))

        refusal = precheck(code)
        if refusal:
            failure_log.record_call("execute_revit_code", code, started, refusal,
                                    status_override="blocked", error_override=refusal,
                                    autofixes=fixes)
            return refusal

        try:
            payload = {"code": code, "description": description}

            if ctx:
                await ctx.info("Executing code: {}".format(description))

            response = await revit_post(
                "/execute_code/",
                payload,
                ctx,
                timeout=60.0,
                **routing_kwargs(instance)
            )
            failure_log.record_call("execute_revit_code", code, started, response,
                                    autofixes=fixes)
            text = _with_hints(response, format_response(response))
            if fixed_note:
                text = "{}\n\n{}".format(fixed_note, text)
            note = failure_log.current_routing_note.get()
            if note:
                text = "Note: {}\n\n{}".format(note, text)
            return text

        except (ConnectionError, ValueError, RuntimeError) as e:
            error_msg = "Error during code execution: {}".format(str(e))
            failure_log.record_call("execute_revit_code", code, started, error_msg,
                                    status_override="connection", error_override=error_msg,
                                    autofixes=fixes)
            if ctx:
                await ctx.error(error_msg)
            return error_msg
