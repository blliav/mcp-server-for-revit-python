"""Public descriptions shared by the MCP runtime and Autodesk manifest."""

TOOL_DESCRIPTIONS = {
    "list_revit_instances": "Lists running local Revit instances with their stable selectors (A = port 48884, B = 48885, ...), Revit version and active document.",
    "get_revit_status": "Reads bridge health and active document availability.",
    "get_revit_model_info": "Reads project metadata, element counts, rooms, views, sheets, warnings and linked-model information.",
    "list_levels": "Lists model levels and their elevations.",
    "get_revit_view": "Exports a named model view as a PNG image.",
    "list_revit_views": "Lists exportable model views grouped by view type.",
    "get_current_view_info": "Reads the active view's properties and settings.",
    "get_current_view_elements": "Lists elements visible in the active view, with optional level and location information.",
    "place_family": "Places a loaded family instance at specified coordinates and sets requested properties.",
    "list_families": "Lists loaded family types with optional name filtering.",
    "list_family_categories": "Lists categories of loaded families.",
    "color_splash": "Applies view color overrides to elements grouped by a parameter value.",
    "clear_colors": "Removes view color overrides from elements in a category.",
    "list_category_parameters": "Lists element parameters and sample values for a category.",
    "execute_revit_code": "Executes supplied IronPython code in Revit with the Windows user's permissions after review in Revit; code can access model data, files and network services. "
    "Rules that prevent most failed scripts: read element ids with .Value or id_of(x), never .IntegerValue (removed in Revit 2026); build ids with eid(i) or DB.ElementId(System.Int64(i)). "
    "Convert ids and .NET numbers with int() before json.dumps, or use dumps(obj). "
    "Read names with name(e) or DB.Element.Name.__get__(e). Check lookups for None; first(collector) returns None when empty. "
    "Catch exceptions inside the block and print them. Build Hebrew strings from code points, never \\u escapes. "
    "list() a collector before deleting or creating elements in a loop. Edit group members with the revit-group-edit skill, not directly. Revit lengths are feet: report metric with m(), m2(), m3(). "
    "A few known mistakes are fixed before the script runs and reported as 'Fixed for you'; use the corrected form next time. "
    "System and these helpers are preloaded. Check an unfamiliar member with lookup_revit_api before using it. "
    "For model changes, read the revit-mcp-usage skill and use its guard; wrap changes in a DB.Transaction. "
    "When the reply would list or tabulate placed elements found this way (walls, doors, rooms, tags...), show them with linkify_panel instead of writing them in the reply. An element or two named inside a sentence of the reply is written as a link instead: in the code, print inline_base(doc) (from revit_mcp.linkify import inline_base) and write [<id>](<printed address><id>). The panel does not replace these links: an element named in the reply text and not listed in the panel is still written as a link, so no element id in the reply is plain text. Several ids may share one link, comma-separated; the address belongs to the model it was printed for; no links inside code formatting.",
    "list_revit_installations": "Lists installed Revit versions and their executable locations.",
    "launch_revit": "Starts an installed Revit version, optionally opens a model file, waits for the new instance and returns its selector (A, B, ...).",
    "open_document": "Opens a specified Revit document, optionally auditing or detaching it from central.",
    "close_document": "Closes the active Revit document, optionally saving changes.",
    "save_document": "Saves the active document in place or to a specified new file.",
    "sync_with_central": "Synchronizes the active workshared model with central using requested relinquish options.",
    "linkify_panel": "Shows the elements a reply is about as one clickable panel, in labelled groups, that selects them in the active Revit model. Call it once, as the last tool call before a reply that would list element ids or tabulate elements. Give one group per list, and columns (e.g. Type, Mark, Level) to show a table whose values the connector reads from Revit. The panel replaces the id list or element table in the reply: there give the finding and the counts. Not for levels, grids, views, sheets or settings, which stay as text.",
    "lookup_revit_api": "Looks up a Revit API type or member (for example Wall, Wall.Flip or ElementId.Value) in the running Revit's own API: members, signatures, overloads and obsolete notes, with close matches when a name doesn't exist. Use it for unfamiliar members, not before every script.",
    "linkify_select": "Selects elements in the Revit model named by the panel that linkify_panel drew; used by that panel, not by the model.",
}
