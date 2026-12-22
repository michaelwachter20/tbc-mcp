# Written for and verified on Trimble Business Center 2026.10 (build 44.0.9666.28609). For a newer release, ADD handling for it and keep the 2026.10 behaviour (see README > TBC versions).
"""
Text of Word, Excel and PowerPoint files (.docx, .xlsx, .pptx) with nothing but the standard library.

Used for the job's user knowledge (projects.py) when Project Analyzer hasn't read a document into the project
database (it isn't installed, or hasn't run since the document was added). These files are zip archives of XML; the
text is taken from the XML as Markdown-ish plain text:

    .docx   word/document.xml: one line per paragraph, table cells joined with " | ", tabs and breaks kept
    .pptx   ppt/slides/slideN.xml in slide order: "## Slide N", then one line per paragraph
    .xlsx   every sheet in workbook order: "## <sheet name>", then one line per row, cells joined with " | "
            (shared strings and inline strings resolved; formulas show their last computed value)

No formatting, images or embedded objects. Members bigger than MAX_MEMBER_BYTES (uncompressed) are skipped, so a
damaged or hostile file can't fill the memory. Raises OfficeTextError for a file that isn't a readable zip.

Runs in the CPython MCP server only (never inside TBC). Its one caller is projects.py (tbc_project_notes actions
files, read and search over a job's User Knowledge folder); it only reads the file it is given and writes nothing.
Project Analyzer, when it has run, has the same documents' text in the job database already, and projects.py
prefers that.
"""
import posixpath
import re
import zipfile
import zlib
import xml.etree.ElementTree as ET

EXTENSIONS = (".docx", ".xlsx", ".pptx")
MAX_MEMBER_BYTES = 64 * 1024 * 1024

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"
_FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"


class OfficeTextError(Exception):
    """The file can't be read as an Office document (not a zip, damaged, broken XML, missing main part, unreadable)."""
    pass


def _xml(z, name):
    """The parsed XML member `name`, or None when it is missing or too big."""
    try:
        info = z.getinfo(name)
    except KeyError:
        return None
    if info.file_size > MAX_MEMBER_BYTES:
        return None
    return ET.fromstring(z.read(info))


def _paragraphs(root, ns):
    """Text of each paragraph (<w:p> or <a:p>) under root (root itself included), in order. A paragraph inside
    another one (a text box) comes once, after the one that holds it; mc:Fallback, the copy of a drawing for older
    programs, is skipped."""
    out = []

    def walk(el, parts):
        if el.tag == _FALLBACK:
            return
        if el.tag == ns + "p":
            parts = []
            out.append(parts)
        elif el.tag == ns + "t" and el.text:
            parts.append(el.text)
        elif el.tag == ns + "tab":
            parts.append("\t")
        elif el.tag in (ns + "br", ns + "cr"):
            parts.append("\n")
        for child in el:
            walk(child, parts)

    walk(root, [])
    return ["".join(parts) for parts in out]


def _children(el):
    """The children of a Word element, with those of a content control (<w:sdt>, e.g. a form field or a table of
    contents) in its place."""
    for child in el:
        if child.tag == _W + "sdt":
            content = child.find(_W + "sdtContent")
            if content is not None:
                yield from _children(content)
        else:
            yield child


def _docx(z):
    """Text of a Word file: body paragraphs and tables in document order (a table row as "| a | b |").

    Only the main document part is read (no headers, footers, footnotes or comments).
    """
    root = _xml(z, "word/document.xml")
    if root is None:
        raise OfficeTextError("no word/document.xml")
    body = root.find(_W + "body")
    lines = []
    for block in (_children(body) if body is not None else []):
        if block.tag == _W + "p":
            lines.extend(_paragraphs(block, _W))
        elif block.tag == _W + "tbl":
            for row in _children(block):  # a table inside a cell is part of that cell's text
                if row.tag == _W + "tr":
                    cells = [" ".join(t for t in _paragraphs(c, _W) if t) for c in _children(row) if c.tag == _W + "tc"]
                    lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def _pptx(z):
    """Text of a PowerPoint file: each slide as "## Slide N" and its non-empty paragraphs (no speaker notes).

    Slides are taken in the order of their file numbers (slide1.xml, slide2.xml, ...), sorted numerically so slide10
    comes after slide9; N counts the slides read, which is the shown order unless slides were reordered in PowerPoint.
    """
    names = [n for n in z.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)]
    names.sort(key=lambda n: int(re.search(r"(\d+)\.xml$", n).group(1)))
    out = []
    for i, name in enumerate(names, 1):
        root = _xml(z, name)
        if root is None:
            continue
        text = [t for t in _paragraphs(root, _A) if t.strip()]
        out.append("## Slide %d\n\n%s" % (i, "\n".join(text)))
    return "\n\n".join(out)


def _cell_text(c, shared):
    """The shown text of one spreadsheet cell <c>: shared string (t="s") looked up in `shared`, inline string,
    boolean as TRUE/FALSE, anything else (numbers, formula results) as stored. '' when empty or unresolvable."""
    kind = c.get("t")
    if kind == "inlineStr":
        return "".join(t.text or "" for t in c.iter(_S + "t"))
    v = c.find(_S + "v")
    if v is None or v.text is None:
        return ""
    if kind == "s":
        try:
            return shared[int(v.text)]
        except (ValueError, IndexError):
            return ""
    if kind == "b":
        return "TRUE" if v.text == "1" else "FALSE"
    return v.text


def _xlsx(z):
    """Text of an Excel workbook: each sheet as "## <name>" and its non-empty rows, cells joined with " | ".

    Sheets come in workbook order, found through the workbook's relationships file (targets are relative to xl/,
    or absolute from the package root when they start with "/"). Without a usable workbook.xml, every
    xl/worksheets/sheetN.xml is read under its file name. Empty cells are not padded, so columns can shift.
    """
    shared = []
    sst = _xml(z, "xl/sharedStrings.xml")
    if sst is not None:
        shared = ["".join(t.text or "" for t in si.iter(_S + "t")) for si in sst.findall(_S + "si")]
    book = _xml(z, "xl/workbook.xml")
    rels = _xml(z, "xl/_rels/workbook.xml.rels")
    targets = {}
    if rels is not None:
        for r in rels.findall(_REL + "Relationship"):
            target = r.get("Target", "")
            targets[r.get("Id")] = target.lstrip("/") if target.startswith("/") else posixpath.normpath(
                posixpath.join("xl", target))
    sheets = []
    if book is not None:
        for s in book.iter(_S + "sheet"):
            path = targets.get(s.get(_R + "id"))
            if path:
                sheets.append((s.get("name") or path, path))
    if not sheets:
        sheets = [(n, n) for n in sorted(z.namelist()) if re.match(r"xl/worksheets/sheet\d+\.xml$", n)]
    out = []
    for name, path in sheets:
        root = _xml(z, path)
        if root is None:
            continue
        rows = []
        for row in root.iter(_S + "row"):
            cells = [_cell_text(c, shared) for c in row.findall(_S + "c")]
            if any(cells):
                rows.append(" | ".join(cells))
        out.append("## %s\n\n%s" % (name, "\n".join(rows)))
    return "\n\n".join(out)


def read(path):
    """The text of a .docx, .xlsx or .pptx file (by extension). OfficeTextError when it can't be read."""
    ext = posixpath.splitext(path.replace("\\", "/"))[1].lower()
    reader = {".docx": _docx, ".xlsx": _xlsx, ".pptx": _pptx}.get(ext)
    if not reader:
        raise OfficeTextError("not a .docx, .xlsx or .pptx file")
    try:
        with zipfile.ZipFile(path) as z:
            return reader(z)
    except (zipfile.BadZipFile, zlib.error, EOFError, ET.ParseError, OSError, RuntimeError) as ex:
        raise OfficeTextError(str(ex) or type(ex).__name__)
