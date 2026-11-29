# -*- coding: UTF-8 -*-
"""
Element Links Module for Revit MCP
Backs the panel of clickable element ids shown beside a chat reply.

Two routes, neither edits the model and neither touches views (a select also
makes the Revit window visible):
  POST /linkify/panel/check/   which model is active, which ids are not in it, and
                          each element's value for the requested table columns
  POST /linkify/panel/select/  select ids in one named model, or select nothing

Element ids repeat between models, so every select names its model by a key
that only that model has. A model that is open but not active is switched to;
a model that is not open in this Revit is refused.
"""

from pyrevit import routes
import json
import logging
from .security import authorize_request
from .utils import element_id_value

logger = logging.getLogger(__name__)

MAX_IDS = 5000
MAX_COLUMNS = 8


def model_key(doc):
    """A string that only this model has: cloud GUIDs, else file path."""
    try:
        if doc.IsModelInCloud:
            path = doc.GetCloudModelPath()
            return u"cloud:%s/%s" % (path.GetProjectGUID(), path.GetModelGUID())
    except Exception:
        pass
    path = doc.PathName or u""
    if path:
        return u"file:" + path.lower()
    # Never saved: the title is unique only inside this Revit process.
    try:
        from System.Diagnostics import Process
        pid = Process.GetCurrentProcess().Id
    except Exception:
        pid = 0
    return u"unsaved:%s:%s" % (pid, doc.Title or u"")


def _element_id(DB, number):
    try:
        import System
        return DB.ElementId(System.Int64(number))
    except Exception:
        return DB.ElementId(int(number))


def _payload(request):
    data = json.loads(request.data) if isinstance(request.data, str) else request.data
    return data if isinstance(data, dict) else {}


def _ids(data):
    """The request's ids as a list of ints, or None when it is not one."""
    raw = data.get("ids")
    if not isinstance(raw, (list, tuple)) or not raw or len(raw) > MAX_IDS:
        return None
    ids = []
    for value in raw:
        if isinstance(value, bool) or not isinstance(value, (int, long)) or value < 0:
            return None
        ids.append(value)
    return ids


def _data(status, message, **extra):
    data = {"status": status, "message": message}
    data.update(extra)
    return data


def _answer(status, message, **extra):
    return routes.make_response(data=_data(status, message, **extra))


def model_code(doc):
    """A short stand-in for model_key, small enough to sit in a written link."""
    import hashlib
    return hashlib.md5(model_key(doc).encode("utf-8")).hexdigest()[:8]


def inline_base(doc):
    """Start of an inline link for this model: add ids, comma-separated.

    A click on <inline_base><ids> selects those elements in this model only.
    """
    return u"http://localhost:%d/revit_mcp/linkify/%s/" % (
        routes.get_active_server().port, model_code(doc))


MAX_LINK_IDS = 150

# pyRevit sends a text answer through json.dumps, so the page is one line with
# no double quotes or backslashes; the quote marks json adds are hidden by the
# zero font size on the body.
_PAGE = (
    u"<html><head><title>Revit</title></head><body style='font-size:0'>"
    u"<p style='font:15px Segoe UI,sans-serif;margin:24px'>%s</p>%s</body></html>"
)
_CLOSE = u"<script>setTimeout(function(){window.close()},900)</script>"


def _page(text, close):
    safe = u"".join(
        c if (c.isalnum() and ord(c) < 128) or c in u" .,:-()" else u"&#%d;" % ord(c)
        for c in text)
    return _PAGE % (safe, _CLOSE if close else u"")


def _activate(uiapp, DB, other):
    """Switch Revit to an open document. Returns a reason on failure."""
    try:
        if other.IsModelInCloud:
            uiapp.OpenAndActivateDocument(other.GetCloudModelPath(), DB.OpenOptions(), False)
        elif other.PathName:
            uiapp.OpenAndActivateDocument(other.PathName)
        else:
            return u"it was never saved, so Revit cannot be told to switch to it"
    except Exception as e:
        logger.error("Element links could not activate the model: %s", str(e))
        return u"Revit could not switch to it"
    return None


def _raise(uiapp):
    """Bring the Revit window to the front. Never changes anything inside Revit."""
    try:
        import ctypes
        u = ctypes.windll.user32
        k = ctypes.windll.kernel32
        revit = int(uiapp.MainWindowHandle.ToInt64())
        front = u.GetForegroundWindow()
        if front == revit:
            return
        if u.IsIconic(revit):
            u.ShowWindow(revit, 9)  # SW_RESTORE, keeps a maximized window maximized
        # Windows lets a background program take the foreground only while its
        # thread shares input with the foreground one.
        t_fg = u.GetWindowThreadProcessId(front, None)
        t_me = k.GetCurrentThreadId()
        if t_me != t_fg:
            u.AttachThreadInput(t_me, t_fg, True)
        u.BringWindowToTop(revit)
        u.SetForegroundWindow(revit)
        if t_me != t_fg:
            u.AttachThreadInput(t_me, t_fg, False)
    except Exception as e:
        logger.error("Element links could not raise the Revit window: %s", str(e))


# Column names that mean the same in every Revit language, as built-in
# parameters; any other name is looked up as a parameter name.
_BUILTIN_COLUMNS = {
    u"mark": "ALL_MODEL_MARK",
    u"comments": "ALL_MODEL_INSTANCE_COMMENTS",
    u"type mark": "ALL_MODEL_TYPE_MARK",
    u"type comments": "ALL_MODEL_TYPE_COMMENTS",
    u"family": "ELEM_FAMILY_PARAM",
    u"type": "ELEM_TYPE_PARAM",
    u"workset": "ELEM_PARTITION_PARAM",
    u"number": "ROOM_NUMBER",
}
_LEVEL_PARAMS = (
    "FAMILY_LEVEL_PARAM", "WALL_BASE_CONSTRAINT", "SCHEDULE_LEVEL_PARAM",
    "INSTANCE_REFERENCE_LEVEL_PARAM", "ROOM_LEVEL_ID", "STAIRS_BASE_LEVEL_PARAM",
    "LEVEL_PARAM",
)


def _text(param):
    """A parameter's value as the user reads it in Revit, or an empty string."""
    try:
        if param is None or not param.HasValue:
            return u""
        return param.AsValueString() or param.AsString() or u""
    except Exception:
        return u""


def _builtin(DB, element, name):
    key = getattr(DB.BuiltInParameter, name, None)
    if key is None or element is None:
        return u""
    try:
        return _text(element.get_Parameter(key))
    except Exception:
        return u""


def _column(DB, doc, element, etype, name):
    key = name.strip().lower()
    if key == u"category":
        return element.Category.Name if element.Category is not None else u""
    if key == u"name":
        try:
            return element.Name or u""
        except Exception:
            return u""
    if key == u"level":
        try:
            level = doc.GetElement(element.LevelId)
            if level is not None:
                return level.Name or u""
        except Exception:
            pass
        for candidate in _LEVEL_PARAMS:
            value = _builtin(DB, element, candidate)
            if value:
                return value
        return u""
    if key in _BUILTIN_COLUMNS:
        value = _builtin(DB, element, _BUILTIN_COLUMNS[key]) or \
            _builtin(DB, etype, _BUILTIN_COLUMNS[key])
        if value:
            return value
    try:
        value = _text(element.LookupParameter(name))
        if not value and etype is not None:
            value = _text(etype.LookupParameter(name))
        return value
    except Exception:
        return u""


def _row(DB, doc, element, columns):
    """One table row: the element's value for each requested column."""
    try:
        etype = doc.GetElement(element.GetTypeId())
    except Exception:
        etype = None
    row = []
    for name in columns:
        try:
            row.append(_column(DB, doc, element, etype, name) if isinstance(name, basestring) else u"")
        except Exception:
            row.append(u"")
    return row


def register_linkify_routes(api):
    """Register the element link routes with the API"""

    @api.route("/linkify/panel/check/", methods=["POST"])
    def check_elements(doc, request):
        denial = authorize_request(request, action=None)
        if denial is not None:
            return denial
        try:
            data = _payload(request)
            ids = _ids(data)
            if ids is None:
                return _answer("invalid", u"Expected 1 to %d element ids." % MAX_IDS)
            columns = data.get("columns") or []
            if not isinstance(columns, (list, tuple)) or len(columns) > MAX_COLUMNS:
                return _answer("invalid", u"Expected at most %d column names." % MAX_COLUMNS)
            if doc is None:
                return _answer("active_no_document", u"No model is open in Revit.")
            from Autodesk.Revit import DB
            missing = []
            rows = {}
            for n in ids:
                element = doc.GetElement(_element_id(DB, n))
                if element is None:
                    missing.append(n)
                elif columns:
                    rows[str(n)] = _row(DB, doc, element, columns)
            try:
                inline = inline_base(doc)
            except Exception:
                inline = u""
            return _answer(
                "success", u"ok",
                model={"title": doc.Title or u"", "key": model_key(doc), "inline": inline},
                missing=missing,
                rows=rows,
            )
        except Exception as e:
            logger.error("Element check failed: %s", str(e))
            return _answer("error", u"Revit could not check these elements.")

    def select_in_model(uiapp, uidoc, doc, ids, want_key, want_title, mode):
        """The one select path, shared by the panel and the inline link.

        Returns the answer as a dict: status, message and counts.
        """
        try:
            from Autodesk.Revit import DB
            from System.Collections.Generic import List

            switched = False
            if doc is None or uidoc is None or model_key(doc) != want_key:
                target = None
                for other in uiapp.Application.Documents:
                    if not other.IsLinked and model_key(other) == want_key:
                        target = other
                        break
                if target is None:
                    return _data(
                        "model_not_open",
                        u"%s is not open in Revit. Nothing was selected." % want_title)
                why = _activate(uiapp, DB, target)
                uidoc = uiapp.ActiveUIDocument
                doc = uidoc.Document if uidoc is not None else None
                if why or doc is None or model_key(doc) != want_key:
                    return _data(
                        "cannot_switch",
                        u"%s is open but not active, and %s. Nothing was selected."
                        % (want_title, why or u"Revit did not switch to it"))
                switched = True

            found = List[DB.ElementId]()
            missing = 0
            for number in ids:
                eid = _element_id(DB, number)
                if doc.GetElement(eid) is None:
                    missing += 1
                else:
                    found.Add(eid)
            title = doc.Title or want_title
            if found.Count == 0:
                return _data(
                    "no_elements_found",
                    u"%s in %s. Nothing was selected." % (
                        u"This element no longer exists" if len(ids) == 1
                        else u"These elements no longer exist", title))

            # As in Revit: plain click replaces, Ctrl adds, Shift removes.
            mode = mode or u"replace"
            plural = u"" if found.Count == 1 else u"s"
            if mode in (u"add", u"remove"):
                clicked = set(element_id_value(eid) for eid in found)
                result = List[DB.ElementId]()
                for eid in uidoc.Selection.GetElementIds():
                    if element_id_value(eid) not in clicked:
                        result.Add(eid)
                if mode == u"add":
                    for eid in found:
                        result.Add(eid)
                uidoc.Selection.SetElementIds(result)
                text = u"%s %d element%s %s the selection in %s (%d selected)." % (
                    u"Added" if mode == u"add" else u"Removed", found.Count, plural,
                    u"to" if mode == u"add" else u"from", title, result.Count)
                if switched:
                    text = u"Switched model. " + text
            else:
                uidoc.Selection.SetElementIds(found)
                text = u"%s %d element%s in %s." % (
                    u"Switched model and selected" if switched else u"Selected",
                    found.Count, plural, title)
            if missing:
                text += u" %d no longer exist%s." % (missing, u"s" if missing == 1 else u"")
            _raise(uiapp)
            return _data("success", text, selected=found.Count, missing=missing)
        except Exception as e:
            logger.error("Element select failed: %s", str(e))
            return _data("error", u"Revit could not select these elements.")

    @api.route("/linkify/panel/select/", methods=["POST"])
    def linkify_select(uiapp, uidoc, doc, request):
        denial = authorize_request(request, action=None)
        if denial is not None:
            return denial
        try:
            data = _payload(request)
            ids = _ids(data)
            want_key = data.get("model_key") or u""
            want_title = data.get("model_title") or u"that model"
            if ids is None or not want_key:
                return _answer("invalid", u"Expected element ids and the model they belong to.")
        except Exception as e:
            logger.error("Element select failed: %s", str(e))
            return _answer("error", u"Revit could not select these elements.")
        return routes.make_response(data=select_in_model(
            uiapp, uidoc, doc, ids, want_key, want_title, data.get("mode")))

    @api.route("/linkify/<code>/<ids>", methods=["GET"])
    def linkify_inline(uiapp, uidoc, doc, code, ids, request):
        """An inline link in a reply, opened by a browser: select only.

        Answers with a one-line page that closes itself when all went well.
        """
        denial = authorize_request(request, action=None)
        if denial is not None:
            return denial
        try:
            parts = [p for p in (ids or u"").split(",") if p]
            if not parts or len(parts) > MAX_LINK_IDS or \
                    not all(p.isdigit() and len(p) <= 18 for p in parts):
                return _page(u"This link does not hold a list of element ids.", False)
            want_key = None
            for other in uiapp.Application.Documents:
                if not other.IsLinked and model_code(other) == code:
                    want_key = model_key(other)
                    break
            if want_key is None:
                return _page(
                    u"The model this link belongs to is not open in Revit. "
                    u"Nothing was selected.", False)
        except Exception as e:
            logger.error("Inline link failed: %s", str(e))
            return _page(u"Revit could not select these elements.", False)
        result = select_in_model(
            uiapp, uidoc, doc, [int(p) for p in parts], want_key, u"That model", u"replace")
        done = result.get("status") == "success" and not result.get("missing")
        return _page(result.get("message") or u"Revit did not answer.", done)

    logger.info("Element link routes registered successfully")
