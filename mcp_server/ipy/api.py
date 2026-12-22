# Written for and verified on Trimble Business Center 2026.10 (build 44.0.9666.28609). For a newer release, ADD handling for it and keep the 2026.10 behaviour (see README > TBC versions).
"""
Live API lookup inside TBC: the types and members of TBC's own loaded Trimble.* assemblies, found by reflection.

Sent into TBC by the MCP server's run_ipy("api", ACTION, ARGS) (IronPython 3.4: no f-strings). Used by
search_sdk_docs when the Macros SDK's XML docs aren't installed (TBC 2026.20 setups no longer have
C:\\Program Files (x86)\\Trimble\\Macros SDK), and by anyone who wants the members of the RUNNING release: the XML
docs describe an older SDK, this is what the TBC in front of the user really has (the idea of Civil 3D MCP's
civil3d_script action=api).

Ids are written like the .NET XML doc ids the docs search uses:
  T:Trimble.Vce.Coordinates.Point
  M:Trimble.Vce.Coordinates.Point.CreatePoint(Trimble.Vce.Geometry.Point3D)
  P:Trimble.Vce.Core.Components.Project.Name
  F:..., E:...
The index (one string per type and public member) is built once per TBC process and kept in the AppDomain slot
"TbcMcp.ApiIndex"; building it takes a few seconds the first time.

Actions
  search  ARGS {query (regex, case-insensitive), kind (type|method|property|field|event), limit (40)}
          -> {total, ids: [...], built: bool (index built by this call), indexed: number of ids in the index}
  type    ARGS {name (full or short type name), limit (300)} -> {type, base, interfaces, members: [...]}
Read only: nothing in the project or the UI changes.
"""
import clr
import re
from System import AppDomain, Array, Type
from System.Collections.Generic import List
from System.Reflection import BindingFlags

SLOT = "TbcMcp.ApiIndex"
FLAGS = BindingFlags.Public | BindingFlags.Instance | BindingFlags.Static | BindingFlags.DeclaredOnly


def _types():
    """Public types of every loaded Trimble.* assembly (an assembly that can't list its types is skipped)."""
    for asm in AppDomain.CurrentDomain.GetAssemblies():
        try:
            name = asm.GetName().Name
        except Exception:
            continue
        if not name.startswith("Trimble."):
            continue
        try:
            for t in asm.GetExportedTypes():
                yield name, t
        except Exception:
            continue


def _pname(t):
    try:
        return (t.FullName or t.Name).replace("+", ".")
    except Exception:
        return "?"


def _ids_of(t):
    """The doc-style ids of one type and its public declared members."""
    tn = _pname(t)
    out = ["T:" + tn]
    try:
        members = t.GetMembers(FLAGS)
    except Exception:
        return out
    for m in members:
        try:
            mt = str(m.MemberType)
            if mt in ("Method", "Constructor"):
                if m.IsSpecialName and mt == "Method":
                    continue  # property getters/setters and event add/remove: the property or event is listed
                ps = ",".join(_pname(p.ParameterType) for p in m.GetParameters())
                nm = "#ctor" if mt == "Constructor" else m.Name
                out.append("M:%s.%s(%s)" % (tn, nm, ps) if ps else "M:%s.%s" % (tn, nm))
            elif mt == "Property":
                out.append("P:%s.%s" % (tn, m.Name))
            elif mt == "Field":
                out.append("F:%s.%s" % (tn, m.Name))
            elif mt == "Event":
                out.append("E:%s.%s" % (tn, m.Name))
        except Exception:
            continue
    return out


def _index():
    """The cached index (a .NET List[str]) and whether this call built it."""
    idx = AppDomain.CurrentDomain.GetData(SLOT)
    if idx is not None:
        return idx, False
    idx = List[str]()
    for _, t in _types():
        for i in _ids_of(t):
            idx.Add(i)
    AppDomain.CurrentDomain.SetData(SLOT, idx)
    return idx, True


def search(a):
    q = a.get("query") or ""
    try:
        pat = re.compile(q, re.I)
    except Exception:
        pat = re.compile(re.escape(q), re.I)
    prefix = {"type": "T:", "method": "M:", "property": "P:", "field": "F:", "event": "E:"}.get(a.get("kind") or "")
    limit = int(a.get("limit") or 40)
    idx, built = _index()
    out, total = [], 0
    for s in idx:
        if prefix and not s.startswith(prefix):
            continue
        if pat.search(s):
            total += 1
            if len(out) < limit:
                out.append(s)
    return {"total": total, "ids": out, "built": built, "indexed": idx.Count}


def type_info(a):
    name = a.get("name") or ""
    limit = int(a.get("limit") or 300)
    hit = None
    for _, t in _types():
        fn = _pname(t)
        if fn == name or fn.endswith("." + name):
            hit = t
            if fn == name:
                break
    if hit is None:
        return {"error": "No public Trimble.* type named %s is loaded in this TBC." % name}
    ids = _ids_of(hit)
    try:
        base = _pname(hit.BaseType) if hit.BaseType is not None else None
    except Exception:
        base = None
    try:
        ifaces = [_pname(i) for i in hit.GetInterfaces()][:40]
    except Exception:
        ifaces = []
    return {"type": ids[0][2:], "assembly": hit.Assembly.GetName().Name, "base": base, "interfaces": ifaces,
            "members": ids[1:limit + 1], "member_count": len(ids) - 1}


result = {"search": search, "type": type_info}[ACTION](ARGS)
