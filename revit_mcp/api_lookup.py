# -*- coding: UTF-8 -*-
"""Look up Revit API types and members in the running Revit's own assemblies.

POST /lookup_api/ {"name": "Wall", "member_filter": "", "limit": 60}
  "Wall"               -> the type: base type and its public members
  "Wall.Flip"          -> every overload of that member, with signatures
  "ElementId.Value"    -> property type, and whether it is obsolete
A name that doesn't exist returns close matches instead.

Read only: reflection over RevitAPI.dll and RevitAPIUI.dll, no document access.
The text-matching parts are plain Python so they can be unit tested.
"""
import difflib
import logging

logger = logging.getLogger(__name__)

PREFIXES = ("Autodesk.Revit.DB.", "Autodesk.Revit.UI.", "DB.", "UI.")
_type_index = {}


# ------------------------------------------------------------------ pure

def parse_query(text):
    """Split "DB.Wall.Flip" into ("Wall", "Flip"); "Wall" into ("Wall", None).

    A name with a namespace keeps it: "Architecture.Room.Area" ->
    ("Architecture.Room", "Area"). The caller tries the longest type first.
    """
    text = (text or "").strip().rstrip("()").strip()
    for prefix in PREFIXES:
        if text.startswith(prefix):
            text = text[len(prefix):]
            break
    parts = [p for p in text.split(".") if p]
    if not parts:
        return []
    candidates = [(".".join(parts), None)]
    if len(parts) > 1:
        candidates.append((".".join(parts[:-1]), parts[-1]))
    return candidates


def close_matches(word, options, limit=5):
    """Case-insensitive close matches, keeping the original spelling."""
    if not word:
        return []
    lower = {}
    for option in options:
        lower.setdefault(option.lower(), option)
    hits = difflib.get_close_matches(word.lower(), list(lower), n=limit, cutoff=0.6)
    starts = [v for k, v in sorted(lower.items()) if k.startswith(word.lower())]
    result = []
    for item in [lower[h] for h in hits] + starts:
        if item not in result:
            result.append(item)
    return result[:limit]


# ---------------------------------------------------------------- .NET side

def _assemblies():
    import clr  # noqa: F401
    from pyrevit import DB
    assemblies = [clr.GetClrType(DB.Element).Assembly]
    try:
        from Autodesk.Revit import UI
        assemblies.append(clr.GetClrType(UI.UIDocument).Assembly)
    except Exception:
        pass
    return assemblies


def _index():
    """Map short and namespace-relative names to .NET types, once per session."""
    if _type_index:
        return _type_index
    for assembly in _assemblies():
        for clr_type in assembly.GetExportedTypes():
            full = clr_type.FullName or ""
            keys = [clr_type.Name]
            for prefix in ("Autodesk.Revit.DB.", "Autodesk.Revit.UI.", "Autodesk.Revit."):
                if full.startswith(prefix):
                    keys.append(full[len(prefix):])
                    break
            keys.append(full)
            for key in keys:
                _type_index.setdefault(key, []).append(clr_type)
    return _type_index


def _type_name(clr_type):
    if clr_type is None:
        return "void"
    name = clr_type.Name
    if clr_type.IsGenericType:
        args = ", ".join(_type_name(a) for a in clr_type.GetGenericArguments())
        name = "{}[{}]".format(name.split("`")[0], args)
    return name


def _obsolete(member):
    try:
        import System
        attrs = member.GetCustomAttributes(System.ObsoleteAttribute, True)
        if attrs and len(attrs):
            return attrs[0].Message or "obsolete"
    except Exception:
        pass
    return None


def _describe(member):
    kind = str(member.MemberType)
    info = {"name": member.Name, "kind": kind}
    try:
        if kind == "Method":
            params = ", ".join("{} {}".format(_type_name(p.ParameterType), p.Name)
                               for p in member.GetParameters())
            info["signature"] = "{}({}) -> {}".format(member.Name, params,
                                                     _type_name(member.ReturnType))
            info["static"] = bool(member.IsStatic)
        elif kind == "Constructor":
            params = ", ".join("{} {}".format(_type_name(p.ParameterType), p.Name)
                               for p in member.GetParameters())
            info["signature"] = "{}({})".format(member.DeclaringType.Name, params)
        elif kind == "Property":
            getter = member.GetGetMethod()
            info["signature"] = "{} {} {{{}{}}}".format(
                _type_name(member.PropertyType), member.Name,
                "get;" if member.CanRead else "", " set;" if member.CanWrite else "")
            info["static"] = bool(getter.IsStatic) if getter is not None else False
        elif kind == "Field":
            info["signature"] = "{} {}".format(_type_name(member.FieldType), member.Name)
            info["static"] = bool(member.IsStatic)
        elif kind == "Event":
            info["signature"] = "event {}".format(member.Name)
        info["declared_in"] = member.DeclaringType.Name
    except Exception as exc:
        info["signature_error"] = str(exc)
    note = _obsolete(member)
    if note:
        info["obsolete"] = note
    return info


def _public_members(clr_type):
    import System
    flags = (System.Reflection.BindingFlags.Public | System.Reflection.BindingFlags.Instance
             | System.Reflection.BindingFlags.Static | System.Reflection.BindingFlags.FlattenHierarchy)
    members = []
    for member in clr_type.GetMembers(flags):
        if str(member.MemberType) == "Method" and member.IsSpecialName:
            continue  # property getters and setters
        members.append(member)
    return members


def lookup(query, member_filter=None, limit=60):
    """Return a JSON-ready dict describing a type or member."""
    index = _index()
    for type_name, member_name in parse_query(query):
        types = index.get(type_name)
        if not types:
            continue
        clr_type = types[0]
        result = {
            "status": "success",
            "type": clr_type.FullName,
            "base_type": clr_type.BaseType.FullName if clr_type.BaseType is not None else None,
        }
        if len(types) > 1:
            result["also_named"] = [t.FullName for t in types[1:6]]
        if clr_type.IsEnum:
            import System
            result["enum_values"] = list(System.Enum.GetNames(clr_type))[:limit]
            return result
        members = _public_members(clr_type)
        if member_name is None:
            described = [_describe(m) for m in members
                         if not member_filter or member_filter.lower() in m.Name.lower()]
            seen, unique = set(), []
            for item in described:
                key = item.get("signature", item["name"])
                if key not in seen:
                    seen.add(key)
                    unique.append(item)
            unique.sort(key=lambda item: (item["kind"], item["name"]))
            result["member_count"] = len(unique)
            result["members"] = unique[:limit]
            if len(unique) > limit:
                result["note"] = "Showing {} of {}; pass member_filter to narrow.".format(
                    limit, len(unique))
            return result
        matching = [m for m in members if m.Name == member_name]
        if not matching:
            matching = [m for m in members if m.Name.lower() == member_name.lower()]
        if matching:
            result["member"] = member_name
            result["overloads"] = [_describe(m) for m in matching][:limit]
            return result
        result["status"] = "member_not_found"
        result["message"] = "{} has no public member '{}'.".format(clr_type.Name, member_name)
        result["did_you_mean"] = close_matches(member_name, set(m.Name for m in members))
        return result

    candidates = parse_query(query)
    wanted = candidates[-1][0] if candidates else query
    return {
        "status": "type_not_found",
        "message": "No Revit API type named '{}'.".format(wanted),
        "did_you_mean": close_matches(wanted.split(".")[-1],
                                      [k for k in index if "." not in k]),
    }


def register_api_lookup_routes(api):
    from pyrevit import routes
    import json
    from .security import authorize_request

    @api.route("/lookup_api/", methods=["POST"])
    def lookup_api(request):
        denial = authorize_request(request, action=None)
        if denial is not None:
            return denial
        try:
            data = json.loads(request.data) if isinstance(request.data, str) else request.data
            query = (data or {}).get("name", "")
            if not query:
                return routes.make_response(data={"error": "No name provided"}, status=400)
            result = lookup(query, data.get("member_filter"), int(data.get("limit") or 60))
            return routes.make_response(data=result)
        except Exception as exc:
            logger.error("API lookup failed: %s", exc)
            return routes.make_response(data={"error": str(exc)}, status=500)

    logger.info("API lookup routes registered successfully.")
