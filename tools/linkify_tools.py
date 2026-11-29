# -*- coding: utf-8 -*-
"""Clickable element ids: a panel beside the reply that selects in Revit.

linkify_panel draws the panel (an MCP App) and ties it to the model that was
active when it was called. A click in the panel calls linkify_select, which
selects only in that model: element ids repeat between models, so an id alone
is never enough.
"""

from pathlib import Path
from typing import Annotated, List, Optional

from mcp.server.fastmcp import Context
from mcp.types import CallToolResult, TextContent
from pydantic import BaseModel, Field

from .instance_router import InstanceRoutingError, discover_instances, resolve_instance

PANEL_URI = "ui://revit/linkify-panel.html"
PANEL_MIME = "text/html;profile=mcp-app"
PANEL_FILE = Path(__file__).with_name("linkify_panel.html")
MAX_COLUMNS = 8

# Outcomes of a select that are final: no other Revit instance can do better.
_FINAL = {"success", "cannot_switch", "no_elements_found", "invalid"}


class ElementGroup(BaseModel):
    label: str = Field(description="Short heading for this group, e.g. 'Unjoined walls', without a count (the panel adds it).")
    ids: List[int] = Field(description="Element ids in this group.")
    notes: Optional[List[str]] = Field(
        default=None,
        description="Optional short remark per id, in the same order as ids, for what "
                    "is not a Revit parameter (e.g. 'not joined').")


def _result(text, is_error=False, **structured):
    return CallToolResult(
        content=[TextContent(type="text", text=text)],
        structuredContent=structured or None,
        isError=is_error,
    )


def register_linkify_tools(mcp, revit_post):
    """Register the element link panel and its two tools."""

    @mcp.server.resource(PANEL_URI, mime_type=PANEL_MIME)
    def linkify_panel_page() -> str:
        """The panel of clickable element ids."""
        return PANEL_FILE.read_text(encoding="utf-8")

    @mcp.tool(meta={"ui": {"resourceUri": PANEL_URI}, "ui/resourceUri": PANEL_URI})
    async def linkify_panel(
        groups: List[ElementGroup],
        columns: Annotated[Optional[List[str]], Field(
            description="Give this to show a table: what identifies each element, read "
                        "from Revit by the connector, e.g. ['Type', 'Mark', 'Level']. "
                        "Category, Family, Type, Name, Level, Mark, Comments, Type Mark, "
                        "Workset and Number work in any Revit language; any other name is "
                        "looked up as a parameter name. Omit for plain ids.")] = None,
        ctx: Context = None,
        instance: Optional[str] = None,
    ) -> CallToolResult:
        """Show the elements of a reply as a clickable panel for the active model.

        The panel takes the place of an id list or element table in the reply:
        state the finding and the counts in the reply, do not repeat the ids.

        Args:
            groups: One entry per list or table: a short label, its ids, and
                optionally one short note per id.
            columns: Give this to show a table: names of what identifies each
                element, read from Revit by the connector, e.g. ["Type", "Mark",
                "Level"]. Category, Family, Type, Name, Level, Mark, Comments,
                Type Mark, Workset and Number work in any Revit language; any
                other name is looked up as a parameter name. Omit for plain ids.
            instance: Revit selector such as "A" when several Revits are running.
        """
        ids = sorted({n for group in groups for n in group.ids})
        if not ids:
            return _result("No element ids were given, so no panel was shown.", True)
        for group in groups:
            if group.notes is not None and len(group.notes) != len(group.ids):
                return _result(
                    "Group '{}' has {} ids but {} notes; give one note per id.".format(
                        group.label, len(group.ids), len(group.notes)), True)
        columns = [name for name in (columns or []) if name and name.strip()]
        if len(columns) > MAX_COLUMNS:
            return _result("At most {} columns fit the panel.".format(MAX_COLUMNS), True)
        try:
            target = await resolve_instance(instance)
        except InstanceRoutingError as exc:
            return _result("Error: {}".format(exc), True)
        response = await revit_post(
            "/linkify/panel/check/", {"ids": ids, "columns": columns}, ctx,
            timeout=60.0, instance=target.selector)
        if not isinstance(response, dict) or response.get("status") != "success":
            note = response.get("message") if isinstance(response, dict) else str(response)
            return _result("The panel cannot select anything: {}".format(note), True)

        model = response.get("model") or {}
        missing = response.get("missing") or []
        rows = response.get("rows") or {}
        empty = [name for index, name in enumerate(columns)
                 if rows and not any(row[index] for row in rows.values())]
        text = "Panel shown: {} element{} in {} group{}{}, tied to model '{}'.".format(
            len(ids), "" if len(ids) == 1 else "s",
            len(groups), "" if len(groups) == 1 else "s",
            " as a table ({})".format(", ".join(columns)) if columns else "",
            model.get("title", ""))
        if empty:
            text += " No element has a value for: {}.".format(", ".join(empty))
        if missing:
            text += " Not in that model: {}.".format(", ".join(str(n) for n in missing))
        # Read by Claude right before it writes the reply, where the rule counts most.
        text += (" The user now sees these elements in the panel: do not write them again "
                 "in the reply as a list or a table, only the finding and the counts. A "
                 "table belongs in the reply only for information the panel cannot show "
                 "(several computed values per element).")
        if model.get("inline"):
            text += (" Every element id you still name inside a sentence of the reply, write "
                     "as a link the user can click: [<id>]({}<id>).".format(model["inline"]))
        return _result(
            text, model=model, instance=target.selector, missing=missing,
            columns=columns, rows=rows, empty_columns=empty)

    @mcp.tool(meta={"ui": {"visibility": ["app"]}})
    async def linkify_select(
        ids: List[int],
        model_key: str,
        model_title: str = "",
        instance: Optional[str] = None,
        mode: str = "replace",
        ctx: Context = None,
    ) -> CallToolResult:
        """Select elements in the one model the panel was drawn for.

        mode: "replace" (plain click), "add" (Ctrl+click) or "remove" (Shift+click).
        """
        if mode not in ("replace", "add", "remove"):
            mode = "replace"
        data = {"ids": ids, "model_key": model_key, "model_title": model_title, "mode": mode}

        async def attempt(selector):
            response = await revit_post(
                "/linkify/panel/select/", data, ctx, timeout=60.0, instance=selector)
            return response if isinstance(response, dict) else None

        answer = await attempt(instance) if instance else None
        if answer is None or answer.get("status") not in _FINAL:
            # The model may be open in another running Revit.
            try:
                others = [item.selector for item in await discover_instances()
                          if item.selector != instance]
            except Exception:
                others = []
            if not others and answer is None:
                return _result(
                    "Revit is not running or did not answer. Nothing was selected.", ok=False)
            for selector in others:
                found = await attempt(selector)
                if found is not None and found.get("status") in _FINAL:
                    answer = found
                    break
                answer = answer or found
        if answer is None:
            return _result("Revit did not answer. Nothing was selected.", ok=False)
        return _result(
            answer.get("message") or "Revit did not answer. Nothing was selected.",
            ok=answer.get("status") == "success")
