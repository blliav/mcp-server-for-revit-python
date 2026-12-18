# -*- coding: utf-8 -*-
"""Revit API lookup tool: members and signatures from the running Revit."""

from typing import Optional

from mcp.server.fastmcp import Context
from .utils import format_response, routing_kwargs


def register_api_lookup_tools(mcp, revit_post):
    """Register lookup_revit_api."""

    @mcp.tool()
    async def lookup_revit_api(
        name: str,
        member_filter: Optional[str] = None,
        limit: int = 60,
        ctx: Context = None,
        instance: Optional[str] = None,
    ) -> str:
        """Look up a Revit API type or member in the running Revit.

        name: "Wall", "Wall.Flip", "ElementId.Value" or
        "Architecture.Room.Area". A missing name returns close matches.
        member_filter narrows a type's member list by substring.
        """
        payload = {"name": name, "limit": limit}
        if member_filter:
            payload["member_filter"] = member_filter
        response = await revit_post(
            "/lookup_api/", payload, ctx, timeout=30.0, **routing_kwargs(instance)
        )
        return format_response(response)
