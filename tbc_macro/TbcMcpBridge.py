# Written for and verified on Trimble Business Center 2026.10 (build 44.0.9666.28609). For a newer release, ADD handling for it and keep the 2026.10 behaviour (see README > TBC versions).
"""
TBC MCP Bridge macro (bridge 0.3.1).

Runs inside Trimble Business Center (IronPython 3.4) and exposes the open
project over a localhost TCP socket so an external MCP server
(mcp_server/tbc_mcp_server.py) can drive it. TBC has no general automation
API for outside programs, so this macro is the only way in: everything the MCP
server does to TBC ends up as a request handled here.

NOTE: keep this file IronPython 3.4 compatible (no f-strings, no annotations).

Since 0.3.0 it follows Civil 3D MCP 3.x (civil3d-mcp-unified: SessionAccess.cs,
AiPermissions.cs, SessionPassword.cs, McpRibbon.cs), so both MCPs of the suite
keep the user in control the same way.

Install and start
-----------------
- install_macro.ps1 (needs admin) copies this file to
  C:\\ProgramData\\Trimble\\MacroCommands3\\MCP and creates the MCP.dict macro
  cache there. After a TBC restart the macro appears as Macros > MCP >
  "MCP Bridge", and a "TBC MCP" ribbon tab is added once TBC is idle.
- TBC calls Setup() when it registers the macro (ribbon caption, tooltip,
  icon; schedules the tab) and Execute() each time the Macros button is
  clicked. The connection is OFF every time TBC starts.

The TBC MCP ribbon tab (built in code in TBC's Infragistics ribbon)
--------------------------------------------------------------------
  AI Connection        AI Connection: ON/OFF (green/red light), the line
                       "Session N - port P" (and "AI active HH:MM" after a
                       request), Details (what it is doing), About (version,
                       maintainer, MIT licence)
  AI Permissions       "AI may: <level>" / "AI: paused", Read only / Edit /
                       Edit + Python, Pause AI / Resume AI
  Password (optional)  a box (type, Enter), "Password: none/....", Show/Hide,
                       Clear
The tab is removed when TBC's main window starts closing, before TBC saves its
ribbon layout, and rebuilt at the next start.

Sessions, key, password, permissions
------------------------------------
- Turning the connection on binds the first free loopback port of 47821-47830
  (exclusively; session number = port - 47820, so up to 10 TBC windows), makes a
  random 64-hex key and writes %LOCALAPPDATA%\\TBC-MCP\\sessions\\<pid>.json
  {protocol, sessionNumber, host, port, processId, key, startedAtUtc,
  bridgeVersion, tbcBuild, keyRequired, passwordRequired}. Turning it off (or
  TBC exiting) deletes it; files of dead processes are removed at the next
  start. Only the Windows user can read their %LOCALAPPDATA%; a program running
  as that user still could, so these are guardrails, not a security boundary.
- AI Permissions (%LOCALAPPDATA%\\TBC-MCP\\ai-permissions.json; no file = Edit +
  Python, a damaged one = Read only): each request says what it does (_intent):
  read, query (Python that is always rolled back), edit (the dedicated write
  methods, run_command, and the panel engine's button presses) or code (Python
  that may change the project). Read only allows read and query; Edit adds edit;
  Edit + Python allows everything. Pause refuses everything but ping and
  unlock_session. Checked when the request arrives and again when its turn on
  the UI thread comes, together with the password and whether the connection is
  still on. The user's own clicks are never limited.
- Password (%LOCALAPPDATA%\\TBC-MCP\\connection-password.dat, DPAPI CurrentUser):
  with one set, requests need the grant unlock_session hands out; 5 wrong tries
  lock unlocking for a minute; any change, Clear or turning off revokes grants.
- Both belong to the Windows user, not to one TBC window: a change made in one
  window applies in the others at their next request, and shows on their ribbon
  within 2 s (Permissions.refresh, Password.refresh).

Wire protocol (one JSON object per line, UTF-8 without BOM, over 127.0.0.1)
---------------------------------------------------------------------------
  request : {"id": "...", "auth": "<session key>", "grant"?: "...",
             "method": "ping", "params": {}}       ("token" is accepted for "auth")
  response: {"id": ..., "ok": true, "result": ...}
            {"id": ..., "ok": false, "code": "TBC.<CODE>", "error": "...", "traceback"?: "..."}
- ONE request per connection: the line (at most 1 MiB, within 30 s, strict
  UTF-8, brackets nested at most 100 deep) is answered and the connection closed.
- Without the key: ping answers {pong, authorized: false, session_number, port,
  password_required, note}; anything else TBC.AUTH_REQUIRED.
- Codes: TBC.AUTH_REQUIRED, TBC.PASSWORD_REQUIRED, TBC.PASSWORD_WRONG,
  TBC.PASSWORD_LOCKED, TBC.PAUSED, TBC.PERMISSION_DENIED, TBC.METHOD_NOT_FOUND,
  TBC.INVALID_REQUEST (it couldn't be read: nothing ran), TBC.INVALID_INPUT,
  TBC.UNAVAILABLE (the connection was turned off before its turn came: nothing
  ran), TBC.ERROR (an exception inside TBC, with the IronPython traceback).
- A request that finished after its caller had gone is remembered:
  ping's finished_after_caller_left (the last 5).

Threading
---------
- Execute() and the ribbon run on TBC's UI thread; the UI dispatcher is captured
  for the server.
- One background accept thread takes connections; each connection gets its
  own background thread that reads the line and writes the reply.
- The TBC model must not be touched from those socket threads, so every
  handler call is marshalled onto the UI thread with Dispatcher.Invoke at
  DispatcherPriority.Background (runs when TBC's UI thread has nothing more
  important to do). Invoke is synchronous: the socket thread waits.
- Handlers marked @async_ui (only run_command) are queued with BeginInvoke and
  answered at once with {"queued": true}: TBC commands may open panels or
  modal dialogs that would otherwise block the reply.
- Without a dispatcher (test harness outside TBC, tests/dev/ipy_bridge_harness.py)
  handlers run directly on the socket thread.

Handlers (TbcHandlers.h_*; lengths/coordinates in display units unless
params "units" == "meters"; TBC stores everything in meters internally)
-------------------------------------------------------------------------
  ping              -> health: {pong, authorized, bridge_version, in_tbc,
                    import_errors, session_number, port, password_required,
                    ai_permissions, tbc_build, bridge_file_sha256, current,
                    finished_after_caller_left, last_activity, answered}
  unlock_session    password -> {unlocked, grant}
  project_info      -> name, path, description, dates, units factor, counts
  list_entities     type_contains, layer, name_contains, graphical_only,
                    limit (200), offset -> {total_matched, returned, offset,
                    counts_by_type, entities:[{serial,type,name,layer}]}
  get_entity        serial, property_filter, units -> summary + every readable
                    .NET property + "vertices" (up to 2000) for element lists
  list_points       name_contains, layer, limit (500), offset, units ->
                    {units, total_matched, returned, points:[{serial, name,
                    layer, feature_code, easting, northing, elevation}]}
  list_layers       with_counts (True) -> {layers:[{serial, name, visible,
                    locked, color, member_count}]}
  list_surfaces     units -> {units, surfaces:[{serial, name, layer,
                    vertices, triangles, min_elevation, max_elevation}]}
  surface_elevation surface (serial or name), points [{x, y}], units ->
                    {surface, units, results:[{x, y, z, on_surface}]}
  get_selection     limit (500) -> {count, entities}
  set_selection     serials -> {selected}   ([] clears the selection)
  list_commands     contains, limit (300) -> {count, commands:[{key, caption}]}
  create_points     points [{name, easting, northing, elevation?, layer?}],
                    units -> {created, points:[{serial, name}]}   (one undo step)
  create_linestring vertices [{x, y, z?}] (>= 2), closed, name, layer, units
                    -> {serial, name, vertices}                  (one undo step)
  create_layer      name, color ("#RRGGBB") -> {serial, name}    (one undo step)
  set_properties    serial or serials, properties {Name: value} ->
                    {updated, properties}                        (one undo step)
  delete_entities   refused with an explanation: raw removal from containers crashed
                    TBC; the MCP tool of that name uses TBC's Delete command instead
  save_project      -> {saved}
  run_command       key, args -> {queued: true}  (async, see Threading)
  execute_python    code, transaction (True), rollback (False), intent ->
                    {stdout, result[, rolled_back]}

execute_python
--------------
Runs IronPython on the UI thread with a fresh namespace (clr, project/prj, wv,
bridge = the TbcHandlers instance, jsonable, result, and the TBC types imported
below). The code reports back by assigning `result` (converted with jsonable,
depth 3) and by printing (last 20000 characters of stdout are returned).
- transaction=True (default) with a project open: inside transact(), one
  "MCP: python" undo step that rolls back if the code raises.
- rollback=True: a query, inside a transaction that is never committed, so
  nothing it changed in the project is kept and no undo step is added. What a
  transaction can't take back (saving, TBC commands, work queued for later) is
  refused: see QUERY_REFUSES. That catches mistakes; it is not a sandbox.
The server's run_ipy() uses this to send the helper modules in mcp_server/ipy/.

Ribbon light
------------
The Macros > MCP button and the tab's AI Connection button show a green (ON)
or red (OFF) dot drawn in code (_status_icon). TBC saves the ribbon appearance
when it exits and restores it at startup, after macros are set up, so a stale
"ON" could come back (for example after a crash). Three things keep it honest:
  - _schedule_startup_reset() re-applies OFF once the UI is idle at startup,
  - _install_close_reset() sets OFF (and removes the tab) when the main window
    starts closing, before TBC saves its ribbon layout (the status monitor puts
    them back when TBC stays open after all),
  - _start_status_monitor() checks every 2 s whether the bridge is really
    listening and redraws the button and the tab when anything changed.

Log: %LOCALAPPDATA%\\TBC-MCP\\bridge.log (never a key, grant or password).
"""
import clr
import sys
import json
import math
import traceback

clr.AddReference("System")
clr.AddReference("WindowsBase")       # WPF Dispatcher (System.Windows.Threading)
clr.AddReference("System.Drawing")    # Bitmap for the status light, ColorTranslator for "#RRGGBB" colors
from System import Func, Action, Object, Array, Guid, AppDomain, Environment, DateTime, UInt32, Byte, BitConverter, Convert, Char
from System.Collections.Generic import List
from System.Threading import Thread, ThreadStart, Monitor
from System.Net import IPAddress
from System.Net.Sockets import TcpListener, SelectMode
from System.IO import StreamReader, StreamWriter, Path, File, FileInfo, Directory
from System.Text import UTF8Encoding
from System.Text.RegularExpressions import Regex, RegexOptions
from System.Windows.Threading import Dispatcher, DispatcherPriority
from System.Drawing import Bitmap, ColorTranslator

# execute_python captures print() output in a StringIO; the fallback covers a Python 2 style stdlib.
try:
    from io import StringIO
except ImportError:
    from StringIO import StringIO

# ---------------------------------------------------------------------------
# TBC imports (guarded so the socket core can be tested outside TBC)
# ---------------------------------------------------------------------------
# IN_TBC is False when the core TBC types can't be imported (e.g. running under TBC's ipy.exe outside TBC, see
# tests/dev/ipy_bridge_harness.py). _IMPORT_ERRORS collects what failed; ping reports it and Execute shows it to the
# user, so a missing optional feature is visible instead of silently broken.
IN_TBC = True
_IMPORT_ERRORS = []
for _asm in ("Trimble.Sdk.Interfaces", "Trimble.Sdk.Core", "Trimble.Sdk.Geometry", "Trimble.Sdk.Coordinates",
             "Trimble.Sdk.Surface", "Trimble.Sdk.Alignment"):
    try:
        clr.AddReference(_asm)  # TBC preloads these; explicit refs also let tests import them
    except:
        pass
# Core types every handler relies on. Note the namespaces are Trimble.Vce.* even though the assemblies above are
# named Trimble.Sdk.*.
try:
    from Trimble.Vce.Core import TransactMethodCall, GlobalSelection
    from Trimble.Vce.Core.Components import WorldView, Project, Layer
    from Trimble.Vce.Interfaces import Client
    from Trimble.Vce.Interfaces.SnapIn import IMemberManagement, IRepresentGraphically
    from Trimble.Vce.Interfaces.Units import LinearType
    from Trimble.Vce.Geometry import Point3D
except Exception as ex:
    IN_TBC = False
    _IMPORT_ERRORS.append("core: " + str(ex))

def _opt_import(label, fn):
    """Run one optional import function; return its value, or None (recording the error under `label`).

    Optional types only disable the handlers that need them (those handlers raise "... unavailable"),
    instead of stopping the whole bridge from loading.
    """
    try:
        return fn()
    except Exception as ex:
        _IMPORT_ERRORS.append(label + ": " + str(ex))
        return None

def _imp_point():
    """Import TBC's survey point class (Trimble.Vce.Coordinates.Point), used as TbcPoint."""
    from Trimble.Vce.Coordinates import Point
    return Point

def _imp_model3d():
    """Import Model3D, the class TBC surfaces are (list_surfaces, surface_elevation)."""
    from Trimble.Vce.Gem import Model3D
    return Model3D

def _imp_linestring():
    """Import the linestring types create_linestring needs; returned as one tuple stored in _ls."""
    from Trimble.Vce.Alignment.Linestring import Linestring, ElementFactory, IStraightSegment, IXYZLocation
    return (Linestring, ElementFactory, IStraightSegment, IXYZLocation)

def _imp_office():
    """Import TrimbleOffice, TBC's application object (main window, ribbon, command processor, current project)."""
    clr.AddReference("Trimble.Vce.UI.UIManager")
    from Trimble.Vce.UI.UIManager import TrimbleOffice
    return TrimbleOffice

if IN_TBC:
    TbcPoint = _opt_import("Point", _imp_point)  # named TbcPoint so it doesn't clash with other Point types
    Model3D = _opt_import("Model3D", _imp_model3d)
    _ls = _opt_import("Linestring", _imp_linestring)
    TrimbleOffice = _opt_import("TrimbleOffice", _imp_office)
else:
    TbcPoint = Model3D = _ls = TrimbleOffice = None

BRIDGE_VERSION = "0.3.1"            # reported by ping and written to the session file
DEFAULT_PORT = 47821                # session 1; BridgeServer.start() tries this and the next 9 (sessions 1-10)
MAX_SESSIONS = 10
INSTANCE_KEY = "TbcMcpBridge.Instance"  # AppDomain slot holding the running BridgeServer (see Execute)
MAX_REQUEST_CHARS = 1024 * 1024     # one request line at most 1 MiB (as Civil 3D MCP's plugin)
MAX_NESTING = 100                   # brackets inside brackets in a request (see _too_deep)
PYTHON_RECURSION_LIMIT = 60         # for the AI's own Python (see h_execute_python)
READ_TIMEOUT_MS = 30000             # a client must send its request line within 30 s
QUIET_SPELL_S = 15 * 60             # "AI active" is announced again after this long without a request

# The Windows user's own folder (as the MCP server's license profiles): session files, settings, password, log
USER_DIR = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "TBC-MCP")
SESSIONS_DIR = Path.Combine(USER_DIR, "sessions")
PERMISSIONS_FILE = Path.Combine(USER_DIR, "ai-permissions.json")
PASSWORD_FILE = Path.Combine(USER_DIR, "connection-password.dat")
LOG_FILE = Path.Combine(USER_DIR, "bridge.log")
# Bridge 0.2.0's info file: removed when this bridge starts, so a new MCP server never talks to a dead old bridge
LEGACY_INFO_FILE = Path.Combine(Path.GetTempPath(), "tbc_mcp_bridge.json")


# ---------------------------------------------------------------------------
# Small helpers: log, files, random keys, constant-time compare
# ---------------------------------------------------------------------------
def _log(text):
    """Append a timestamped line to %LOCALAPPDATA%\\TBC-MCP\\bridge.log. Never raises.

    The log is deleted and started over once it passes about 200 KB, so it can't grow without bound. It never holds
    a key, grant or password.
    """
    try:
        Directory.CreateDirectory(USER_DIR)
        if File.Exists(LOG_FILE) and FileInfo(LOG_FILE).Length > 200000:
            File.Delete(LOG_FILE)
        File.AppendAllText(LOG_FILE, DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss") + "  " + text + "\r\n")
    except:
        pass


def _write_atomic(path, text):
    """Write `text` (UTF-8, no BOM) to `path` through a hidden temp file in the same folder, then replace."""
    folder = Path.GetDirectoryName(path)
    Directory.CreateDirectory(folder)
    tmp = Path.Combine(folder, "." + Path.GetFileName(path) + "." + Guid.NewGuid().ToString("N") + ".tmp")
    File.WriteAllText(tmp, text, UTF8Encoding(False))
    try:
        if File.Exists(path):
            File.Replace(tmp, path, None)
        else:
            File.Move(tmp, path)
    finally:
        try:
            if File.Exists(tmp):
                File.Delete(tmp)
        except:
            pass


class SharedFile(object):
    """A settings file that every TBC window of the Windows user shares. news() reads it again when another window
    changed it; otherwise it costs one look at the file's write time, so it can be asked before every request."""
    def __init__(self, path):
        self.path = path
        self.stamp = None   # write time of `text` (ticks); None = read the file again at the next look
        self.text = None    # as last read or written; None = no file
        self.known = False  # was it read or written yet, and did the last read work

    def news(self):
        """None when nothing changed since the last look, else (text, None), text None when there is no file, or
        (None, error) when it can't be read (the next look tries again)."""
        try:
            stamp = File.GetLastWriteTimeUtc(self.path).Ticks  # a fixed value when there is no file
        except:
            stamp = None
        if stamp is not None and stamp == self.stamp:
            return None
        try:
            text = self._read()
        except Exception as ex:
            self.stamp, self.known = None, False
            return None, ex
        # Two writes close together can get the same write time, so a file written just now is read once more later
        self.stamp = stamp if stamp is not None and DateTime.UtcNow.Ticks - stamp > 20000000 else None  # 2 s
        if self.known and text == self.text:
            return None
        self.text, self.known = text, True
        return text, None

    def _read(self):
        """The file's text, or None when there is none. While another window replaces the file it can be locked or missing
        for a moment, so that is tried again for up to 0.1 s. Raises when it stays locked."""
        problem = None
        for i in range(5):
            if i:
                Thread.CurrentThread.Join(20)
            problem = None
            try:
                if File.Exists(self.path):
                    return File.ReadAllText(self.path)
                if self.text is None:
                    return None
            except Exception as ex:
                problem = ex
        if problem is not None:
            raise problem
        return None

    def write(self, text):
        """Write the file atomically; None deletes it. Tried for up to 0.1 s, as another window may be reading it; raises
        when it still fails."""
        for i in range(5):
            try:
                if text is not None:
                    _write_atomic(self.path, text)
                elif File.Exists(self.path):
                    File.Delete(self.path)
                break
            except Exception:
                if i == 4:
                    raise
                Thread.CurrentThread.Join(20)
        self.text, self.stamp, self.known = text, None, True


def _random_hex(nbytes):
    """`nbytes` cryptographically random bytes as lowercase hex (64 characters for 32 bytes)."""
    from System.Security.Cryptography import RandomNumberGenerator
    buf = Array.CreateInstance(Byte, nbytes)
    rng = RandomNumberGenerator.Create()
    try:
        rng.GetBytes(buf)
    finally:
        rng.Dispose()
    return BitConverter.ToString(buf).replace("-", "").lower()


def _same(a, b):
    """Compare two strings in constant time (so timing can't reveal how much of a key or grant was right)."""
    if not isinstance(a, str) or not isinstance(b, str) or len(a) != len(b):
        return False
    diff = 0
    for x, y in zip(a, b):
        diff |= ord(x) ^ ord(y)
    return diff == 0


def _sha256_hex(data_bytes):
    from System.Security.Cryptography import SHA256
    h = SHA256.Create()
    try:
        return BitConverter.ToString(h.ComputeHash(data_bytes)).replace("-", "").lower()
    finally:
        h.Dispose()


def _macro_file_hash():
    """SHA-256 of this macro file as installed (health shows it, so the build that is running can be checked)."""
    try:
        return _sha256_hex(File.ReadAllBytes(Path.Combine(_macro_folder(), "TbcMcpBridge.py")))
    except:
        return None


def _macro_folder():
    f = AppDomain.CurrentDomain.GetData("TbcMcpBridge.Folder")
    return str(f) if f else Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData),
                                         "Trimble", "MacroCommands3", "MCP")


# ---------------------------------------------------------------------------
# AI permissions (the ribbon's AI Permissions group), as Civil 3D MCP's AiPermissions.cs
# ---------------------------------------------------------------------------
LEVELS = ("read_only", "edit", "full")
LEVEL_NAMES = {"read_only": "Read only", "edit": "Edit", "full": "Edit + Python"}
LEVEL_ALLOWS = {"read_only": "reading only; nothing in the project may change",
                "edit": "reading, and changes through the dedicated tools and TBC's own commands (no Python that "
                        "changes the project)",
                "full": "everything, Python that changes the project included"}


class Permissions(object):
    """The level the user chose for the AI and whether it is paused. Saved per Windows user in
    %LOCALAPPDATA%\\TBC-MCP\\ai-permissions.json ({"level": "edit", "paused": false}). No file: Edit + Python (as
    before the setting existed). A damaged file falls back to Read only until the level is set on the ribbon. Every TBC
    window uses the same file: refresh() takes over what another window saved."""
    def __init__(self):
        self.level, self.paused, self.source = "full", False, "default (no settings file)"
        self.file = SharedFile(PERMISSIONS_FILE)
        self.refresh(True)

    def refresh(self, first=False):
        """Take over what another TBC window saved. Never raises. A file that disappeared leaves the setting as it was:
        only the ribbon raises the level."""
        Monitor.Enter(self.file)  # asked on the UI thread and on the socket threads
        try:
            news = self.file.news()
            if news is None:
                return
            text, problem = news
            before = (self.level, self.paused)
            if problem is not None:
                self.level = "read_only"
                self.source = "ai-permissions.json couldn't be opened (%s); Read only until it can" % problem
            elif text is not None:
                try:
                    d = json.loads(text)
                    if not isinstance(d, dict) or d.get("level") not in LEVELS:
                        raise Exception("unknown level")
                    self.level, self.paused, self.source = d["level"], bool(d.get("paused")), "saved setting"
                except Exception as ex:
                    self.level = "read_only"
                    self.source = ("ai-permissions.json couldn't be read (%s); Read only until the level is set on the "
                                   "ribbon" % ex)
            if not first and before != (self.level, self.paused):
                _log("AI permissions changed outside this window: %s%s"
                     % (LEVEL_NAMES[self.level], ", paused" if self.paused else ""))
        finally:
            Monitor.Exit(self.file)

    def save(self):
        try:
            self.file.write(json.dumps({"level": self.level, "paused": self.paused}))
        except Exception as ex:
            _log("could not save AI permissions: " + _err_text(ex))

    def set_level(self, level):
        self.refresh()  # keep the pause another window may have set
        self.level, self.source = level, "set on the ribbon"
        self.save()
        _log("AI permission level -> " + LEVEL_NAMES[level])

    def set_paused(self, paused):
        self.refresh()  # keep the level another window may have set
        self.paused, self.source = bool(paused), "set on the ribbon"
        self.save()
        _log("AI " + ("paused" if paused else "resumed"))

    def describe(self):
        return {"level": LEVEL_NAMES[self.level], "paused": self.paused,
                "allows": "nothing but bridge_status until the user resumes it" if self.paused else LEVEL_ALLOWS[self.level],
                "source": self.source}

    def refusal(self, method, intent):
        """(code, message) when the user's setting refuses this request, else None. Health and unlock always pass."""
        if method in ("ping", "unlock_session"):
            return None
        if self.paused:
            return ("TBC.PAUSED", "The user has paused the AI on the TBC MCP ribbon tab. Nothing ran. Ask the user to "
                                  "resume it when they want you to continue.")
        if intent in ("read", "query"):
            return None
        if self.level == "read_only":
            return ("TBC.PERMISSION_DENIED", "The user has set the AI to Read only on the TBC MCP ribbon tab, so the "
                    "project may not be changed. Nothing ran. Reading still works (and execute_python read_only=true); "
                    "ask the user to raise the level if the change is wanted.")
        if intent == "code" and self.level != "full":
            return ("TBC.PERMISSION_DENIED", "The user has set the AI to %s on the TBC MCP ribbon tab, which doesn't "
                    "allow Python that may change the project. Nothing ran. Use a dedicated tool or a TBC command panel "
                    "for the change, execute_python read_only=true to look things up, or ask the user to choose Edit + "
                    "Python." % LEVEL_NAMES[self.level])
        return None


# ---------------------------------------------------------------------------
# Optional password (the ribbon's Password group), as Civil 3D MCP's SessionPassword.cs
# ---------------------------------------------------------------------------
PASSWORD_ENTROPY = "TbcMcpBridge connection password v1"
MAX_FAILURES = 5
LOCKOUT_S = 60


class Password(object):
    """A password the user may set on the ribbon. Stored encrypted for the Windows user (DPAPI, CurrentUser, fixed
    entropy) in %LOCALAPPDATA%\\TBC-MCP\\connection-password.dat. With one set, an AI must unlock the session once
    (bridge method unlock_session, tbc_session action=unlock) and then sends the grant it got with every request.
    Five wrong tries block unlocking for a minute. Setting, changing or clearing it, or turning the connection off,
    revokes every grant. A file that can't be decrypted fails closed: no unlock can match until a new one is set.
    Every TBC window uses the same file: refresh() takes over a password another window set or cleared."""
    def __init__(self):
        self.value, self.unreadable = None, False
        self.grants = set()
        self.failures, self.locked_until = 0, None
        self.file = SharedFile(PASSWORD_FILE)
        self.refresh(True)

    def refresh(self, first=False):
        """Take over a password another TBC window set or cleared, which revokes every grant. Never raises."""
        Monitor.Enter(self.file)  # asked on the UI thread and on the socket threads
        try:
            news = self.file.news()
            if news is None:
                return
            text, problem = news
            value = None
            if problem is None and text is not None:
                try:
                    value = self._unprotect(text.strip())
                except Exception as ex:
                    problem = ex
            self.revoke_all()
            if problem is None:
                self.value, self.unreadable = value, False
                if not first:
                    _log("connection password %s in another TBC window" % ("set" if value is not None else "cleared"))
            else:
                if not self.unreadable:
                    _log("connection-password.dat couldn't be read (%s): no unlock can match until it can, or a new "
                         "password is set" % problem)
                self.value, self.unreadable = _random_hex(32), True
        finally:
            Monitor.Exit(self.file)

    @staticmethod
    def _dpapi():
        clr.AddReference("System.Security")
        from System.Security.Cryptography import ProtectedData, DataProtectionScope
        return ProtectedData, DataProtectionScope

    def _protect(self, text):
        PD, Scope = self._dpapi()
        from System.Text import Encoding
        return Convert.ToBase64String(PD.Protect(Encoding.UTF8.GetBytes(text), Encoding.UTF8.GetBytes(PASSWORD_ENTROPY),
                                                 Scope.CurrentUser))

    def _unprotect(self, b64):
        PD, Scope = self._dpapi()
        from System.Text import Encoding
        return Encoding.UTF8.GetString(PD.Unprotect(Convert.FromBase64String(b64), Encoding.UTF8.GetBytes(PASSWORD_ENTROPY),
                                                    Scope.CurrentUser))

    def required(self):
        return self.value is not None

    def set(self, text):
        """Set (4-128 characters) or clear (blank) the password. Returns a message for the user."""
        text = (text or "").strip()
        if not text:
            return self.clear()
        if len(text) < 4 or len(text) > 128:
            return "The password must be 4 to 128 characters. Nothing changed."
        Monitor.Enter(self.file)
        try:
            self.file.write(self._protect(text))
            self.value, self.unreadable = text, False
            self.revoke_all()
        finally:
            Monitor.Exit(self.file)
        _log("connection password set")
        return "Password set. An AI now needs it (you give it to the AI) before it can work in this TBC."

    def clear(self):
        """Remove the password in every TBC window. Raises (and the password stays) when its file can't be deleted."""
        Monitor.Enter(self.file)
        try:
            self.file.write(None)
            self.value, self.unreadable = None, False
            self.revoke_all()
        finally:
            Monitor.Exit(self.file)
        _log("connection password cleared")
        return "Password cleared. AI assistants connect as before."

    def revoke_all(self):
        self.grants = set()
        self.failures, self.locked_until = 0, None

    def granted(self, grant):
        return not self.required() or (isinstance(grant, str) and grant in self.grants)

    def unlock(self, presented):
        """{"unlocked": True, "grant"} or raises CodedError (TBC.INVALID_INPUT / PASSWORD_WRONG / PASSWORD_LOCKED)."""
        if not self.required():
            raise CodedError("TBC.INVALID_INPUT", "This TBC session has no password; nothing to unlock.")
        now = DateTime.UtcNow
        if self.locked_until is not None and now < self.locked_until:
            raise CodedError("TBC.PASSWORD_LOCKED", "Too many wrong passwords. Try again in %d s."
                             % int((self.locked_until - now).TotalSeconds + 1))
        from System.Text import Encoding
        ok = _same(_sha256_hex(Encoding.UTF8.GetBytes((presented or "").strip())),
                   _sha256_hex(Encoding.UTF8.GetBytes(self.value)))
        if not ok:
            self.failures += 1
            _log("a wrong password was tried for the AI connection (%d of %d)" % (self.failures, MAX_FAILURES))
            if self.failures >= MAX_FAILURES:
                self.failures = 0
                self.locked_until = now.AddSeconds(LOCKOUT_S)
                raise CodedError("TBC.PASSWORD_LOCKED", "Wrong password. Too many wrong passwords: unlocking is "
                                                        "blocked for a minute.")
            raise CodedError("TBC.PASSWORD_WRONG", "Wrong password (%d tries left). Ask the user for the password set "
                             "on the TBC MCP ribbon tab." % (MAX_FAILURES - self.failures))
        self.failures = 0
        grant = _random_hex(32)
        self.grants.add(grant)
        _log("an AI assistant unlocked this session with the password")
        return {"unlocked": True, "grant": grant}


class CodedError(Exception):
    """A refusal with a TBC.* code: the reply carries {"code"} next to "error", and no traceback."""
    def __init__(self, code, message):
        Exception.__init__(self, message)
        self.code = code


def _state():
    """The process-wide Permissions and Password (created once, kept in AppDomain slots so every click and request
    sees the same ones however TBC loads this module), with what other TBC windows changed taken over."""
    perms = AppDomain.CurrentDomain.GetData("TbcMcpBridge.Permissions")
    if perms is None:
        perms = Permissions()
        AppDomain.CurrentDomain.SetData("TbcMcpBridge.Permissions", perms)
    pw = AppDomain.CurrentDomain.GetData("TbcMcpBridge.Password")
    if pw is None:
        pw = Password()
        AppDomain.CurrentDomain.SetData("TbcMcpBridge.Password", pw)
    perms.refresh()
    pw.refresh()
    return perms, pw


# What a request does, for the permission check (the MCP server says it for execute_python as params.intent)
WRITE_METHODS = ("create_points", "create_linestring", "create_layer", "set_properties", "save_project",
                 "run_command", "delete_entities")
# Names a query (Python that is always rolled back) may not use: rolling back a transaction doesn't undo a save, a TBC
# command, work queued to run after it, or a change committed on its own. It stops code that does this by mistake or
# out of habit; it is not a sandbox (code that wants to can still get around it).
QUERY_REFUSES = ("Save", "SaveAs", "ExecuteCommand", "BeginInvoke", "InvokeAsync", "Commit")
_QUERY_REFUSES = Regex(r"\.\s*(" + "|".join(QUERY_REFUSES) + r")\b")


def _intent(method, params):
    if method == "execute_python":
        if params.get("rollback"):
            return "query"
        it = params.get("intent")
        if params.get("transaction", True):
            return "code"  # its changes are kept as an undo step, whatever the caller calls it
        return it if it in ("read", "edit") else "code"
    return "edit" if method in WRITE_METHODS else "read"


# ---------------------------------------------------------------------------
# Macro entry points
# ---------------------------------------------------------------------------
# State that must survive between clicks (the running server, the close hook, the status timer, the ribbon tab, the
# permissions and password) is kept in AppDomain.CurrentDomain data slots rather than module globals. The slots are
# process-wide, so a later Setup/Execute call finds them however TBC loads this module.
def Setup(cmdData, macroFileFolder):
    """TBC macro entry point: describe the Macros > MCP button when TBC registers the macro, and build the TBC MCP
    ribbon tab once the UI is idle.

    cmdData: TBC's command description object (Key, Caption, tab/group keys, tooltip, images).
    macroFileFolder: folder the macro was loaded from (remembered for the About window and the health hash).
    """
    try:
        AppDomain.CurrentDomain.SetData("TbcMcpBridge.Folder", str(macroFileFolder))
    except:
        pass
    # Key / CommandName are what _update_ribbon looks the tool up by (AppToolbar.Tools["TbcMcpBridge"]).
    cmdData.Key = "TbcMcpBridge"
    cmdData.CommandName = "TbcMcpBridge"
    cmdData.Caption = "_MCP Bridge (start/stop)"
    # Each optional property is set in a try: if a TBC release lacks one, the macro still registers.
    try:
        cmdData.DefaultTabKey = "Macros"       # Macros tab ...
        cmdData.DefaultTabGroupKey = "MCP"     # ... MCP group (matches the MacroCommands3\MCP install folder)
        cmdData.ShortCaption = "MCP Bridge OFF"
        cmdData.Version = 0.1
        cmdData.MacroAuthor = "TBC MCP"
        cmdData.ToolTipTitle = "MCP Bridge"
        cmdData.ToolTipTextFormatted = ("Turn the AI connection on or off (the same as AI Connection on the TBC MCP "
                                        "ribbon tab).")
    except:
        pass
    try:
        cmdData.EnableNoProject = True  # keep the button usable when no project is open
    except:
        pass
    running = AppDomain.CurrentDomain.GetData(INSTANCE_KEY) is not None
    try:
        cmdData.ImageSmall = _status_icon(16, running)
        cmdData.ImageLarge = _status_icon(32, running)
    except:
        pass
    _log("setup %s (bridge running=%s)" % (BRIDGE_VERSION, running))
    if not running:
        # TBC restores the ribbon layout it saved at last exit (which may say ON, e.g. after a crash) *after*
        # macros are set up, so re-apply OFF once the UI is idle; the TBC MCP tab is built at the same time.
        _schedule_startup_reset()


def Execute(cmd, currentProject, macroFileFolder, parameters):
    """TBC macro entry point: Macros > MCP > MCP Bridge was clicked. Toggles the AI connection (as the ribbon tab's
    AI Connection button does). Runs on TBC's UI thread."""
    AppDomain.CurrentDomain.SetData("TbcMcpBridge.FallbackProject", currentProject)
    _toggle_connection()


def _toggle_connection(want=None):
    """Turn the AI connection on or off (want=None: the other way round). Runs on the UI thread.
    - On and alive: stop it (deletes the session file, revokes every password grant), light OFF.
    - An instance that died on its own: cleaned up, and a new one started.
    - Off: start one (session file with a fresh key), light ON, hook window-close and the 2 s status monitor.
    """
    AppDomain.CurrentDomain.SetData("TbcMcpBridge.Closing", None)  # a click: TBC is not closing (any more)
    existing = AppDomain.CurrentDomain.GetData(INSTANCE_KEY)
    alive = _bridge_actually_running()
    if existing is not None and (want is None or want is False):
        try:
            existing.stop()
        except:
            pass
        AppDomain.CurrentDomain.SetData(INSTANCE_KEY, None)
        _state()[1].revoke_all()
        if alive:
            _update_ribbon(False)
            _log("AI connection turned off by the user")
            return
    if want is False:
        _update_ribbon(False)
        return
    if alive and want is True:
        return
    try:
        server = BridgeServer(TbcHandlers(AppDomain.CurrentDomain.GetData("TbcMcpBridge.FallbackProject")),
                              Dispatcher.CurrentDispatcher)
        port = server.start()
    except Exception as ex:
        _update_ribbon(False)
        _log("could not turn the AI connection on: " + _err_text(ex))
        _message("The AI connection couldn't be turned on:\n\n" + _err_text(ex) +
                 "\n\nUp to 10 TBC windows can have it on at once (ports %d-%d)." % (DEFAULT_PORT, DEFAULT_PORT + 9))
        return
    AppDomain.CurrentDomain.SetData(INSTANCE_KEY, server)
    _update_ribbon(True, port)
    _install_close_reset()
    _start_status_monitor()
    _log("AI connection on: session %d, port %d" % (server.session_number, port))
    if _IMPORT_ERRORS:
        _message("The AI connection is on (session %d, port %d), but some features are unavailable:\n\n%s"
                 % (server.session_number, port, "\n".join(_IMPORT_ERRORS)))


# ---------------------------------------------------------------------------
# Ribbon: the Macros > MCP button's light and the TBC MCP tab
# ---------------------------------------------------------------------------
def _status_icon(size, running):
    """Green (running) or red (stopped) dot used as a ribbon image.

    size: bitmap width/height in pixels (16 for the small image, 32 for the large one).
    Returns a new System.Drawing.Bitmap (drawn in code, so the macro needs no image files).
    """
    from System.Drawing import Graphics, Color, SolidBrush, Pen, Rectangle
    from System.Drawing.Drawing2D import SmoothingMode
    bmp = Bitmap(size, size)
    g = Graphics.FromImage(bmp)
    try:
        g.SmoothingMode = SmoothingMode.AntiAlias
        fill = Color.FromArgb(40, 200, 70) if running else Color.FromArgb(225, 45, 45)
        edge = Color.FromArgb(20, 110, 40) if running else Color.FromArgb(130, 20, 20)
        m = max(1, size // 8)      # margin around the dot
        d = size - 2 * m - 1       # dot diameter
        g.FillEllipse(SolidBrush(fill), Rectangle(m, m, d, d))
        g.DrawEllipse(Pen(edge, max(1.0, size / 16.0)), Rectangle(m, m, d, d))
        # small semi-transparent white ellipse in the upper left: a highlight so the dot reads as a light
        g.FillEllipse(SolidBrush(Color.FromArgb(150, 255, 255, 255)), Rectangle(m + d // 4, m + d // 6, d // 3, d // 4))
    finally:
        g.Dispose()
    return bmp


def _install_close_reset():
    """When TBC's main window starts closing (before TBC saves its ribbon layout): light OFF and the TBC MCP tab
    removed, so the saved layout holds neither a stale ON nor tools without their handlers. Hooked once per process.
    TBC can stay open after this (Cancel at "Save changes?"): the "TbcMcpBridge.Closing" slot, set here, makes the status
    monitor wait until that is certain and then put the light and the tab back."""
    if AppDomain.CurrentDomain.GetData("TbcMcpBridge.CloseHook") is not None:
        return
    try:
        def on_closing(sender, e):
            """FormClosing handler: show OFF and take the TBC MCP tab away before TBC saves its ribbon layout."""
            if e.Cancel:
                return  # already called off: TBC stays open
            AppDomain.CurrentDomain.SetData("TbcMcpBridge.Closing", 0)
            _update_ribbon(False)
            _remove_tab()
            _log("main window closing -> light OFF, tab removed")
        TrimbleOffice.TheOffice.MainForm.FormClosing += on_closing
        AppDomain.CurrentDomain.SetData("TbcMcpBridge.CloseHook", on_closing)
    except Exception as ex:
        _log("could not hook FormClosing: " + _err_text(ex))


def _bridge_actually_running():
    """True if the BridgeServer stored in the AppDomain slot exists and is really listening (see is_alive)."""
    srv = AppDomain.CurrentDomain.GetData(INSTANCE_KEY)
    if srv is None:
        return False
    try:
        return bool(srv.is_alive())
    except:
        return False


def _close_called_off():
    """Asked by the status monitor (every 2 s) after the main window started closing: True once TBC has stayed open. That
    is when its main window could be used (no question or progress window in front of it) five times in a row, so nothing
    is put back while TBC still asks or saves. Clears the "TbcMcpBridge.Closing" slot then."""
    try:
        usable = bool(TrimbleOffice.TheOffice.MainForm.CanFocus)  # visible, and not disabled by a modal window
    except:
        usable = False
    times = AppDomain.CurrentDomain.GetData("TbcMcpBridge.Closing") + 1 if usable else 0
    AppDomain.CurrentDomain.SetData("TbcMcpBridge.Closing", times if times < 5 else None)
    return times >= 5


def _start_status_monitor():
    """Every 2 s (on the UI thread) make the button light and the TBC MCP tab match the real state.

    A System.Windows.Forms.Timer, whose Tick runs on the UI thread, so the ribbon can be changed directly. Started
    once per process (kept in the "TbcMcpBridge.Monitor" slot). The ribbon is only touched when something changed.
    """
    if AppDomain.CurrentDomain.GetData("TbcMcpBridge.Monitor") is not None:
        return
    try:
        clr.AddReference("System.Windows.Forms")
        from System.Windows.Forms import Timer
        state = {"shown": None}
        def tick(sender, e):
            """Timer tick: recolor the button and refresh the tab if the real state differs from what it shows."""
            if AppDomain.CurrentDomain.GetData("TbcMcpBridge.Closing") is not None:
                if not _close_called_off():
                    return
                _log("TBC stayed open -> light and tab put back")
                state["shown"] = None
            alive = _bridge_actually_running()
            srv = AppDomain.CurrentDomain.GetData(INSTANCE_KEY)
            if not alive and srv is not None:
                # bridge died on its own: drop the dead instance (and its session file) so the next click starts fresh
                try:
                    srv.stop()
                except:
                    pass
                AppDomain.CurrentDomain.SetData(INSTANCE_KEY, None)
                _log("bridge no longer listening -> light OFF")
            if alive and srv.password_written != _state()[1].required():
                _refresh_session_file()  # the password was set or cleared in another TBC window
            sig = (alive, _tab_signature())
            if sig != state["shown"]:
                if _update_ribbon(alive, getattr(srv, "port", None)):
                    state["shown"] = sig
        t = Timer()
        t.Interval = 2000  # milliseconds
        t.Tick += tick
        t.Start()
        AppDomain.CurrentDomain.SetData("TbcMcpBridge.Monitor", t)
    except Exception as ex:
        _log("could not start status monitor: " + _err_text(ex))


def _schedule_startup_reset(tries=[0]):
    """At TBC startup, keep re-applying the OFF light until the ribbon tool exists, then build the TBC MCP tab and
    start the monitors. Queued at ApplicationIdle priority and retried up to 200 times; stops early if the user has
    started the bridge in the meantime. tries: the mutable default list is a deliberate attempt counter."""
    try:
        def attempt():
            """One try: set OFF; on success build the tab, hook window-close and the status monitor, else retry."""
            tries[0] += 1
            if AppDomain.CurrentDomain.GetData(INSTANCE_KEY) is not None:
                return
            if _update_ribbon(False):
                _log("startup reset -> light OFF (attempt %d)" % tries[0])
                _install_close_reset()
                _start_status_monitor()
            elif tries[0] < 200:
                Dispatcher.CurrentDispatcher.BeginInvoke(DispatcherPriority.ApplicationIdle, Action(attempt))
            else:
                _log("startup reset gave up: ribbon tool not found")
        Dispatcher.CurrentDispatcher.BeginInvoke(DispatcherPriority.ApplicationIdle, Action(attempt))
    except Exception as ex:
        _log("could not schedule startup reset: " + _err_text(ex))


def _update_ribbon(running, port=None):
    """Make the Macros > MCP button (light, caption, tooltip) and the TBC MCP tab show the current state. Returns
    True when the Macros button was found and updated (callers retry otherwise). Never raises."""
    ok = False
    try:
        tm = TrimbleOffice.TheOffice.MainForm.AppToolbar
        sp = tm.Tools["TbcMcpBridge"].SharedProps
        sp.AppearancesSmall.Appearance.Image = _status_icon(16, running)
        sp.AppearancesLarge.Appearance.Image = _status_icon(32, running)
        sp.Caption = "MCP Bridge ON" if running else "MCP Bridge OFF"
        try:
            sp.ToolTipText = ("Session %s on 127.0.0.1:%s. Click to turn the AI connection off." % (_session_number(port), port)
                              if running else "AI connection off. Click to turn it on.")
        except:
            pass
        ok = True
    except:
        pass
    try:
        _build_tab()
        _refresh_tab(running, port)
    except Exception as ex:
        _log("TBC MCP tab: " + _err_text(ex))
    return ok


def _session_number(port):
    try:
        return int(port) - DEFAULT_PORT + 1
    except:
        return None


# The TBC MCP ribbon tab. TBC handles every click on a ribbon TOOL itself, as one of its own commands (a ButtonTool
# keyed "TbcMcp.X" made TBC say "Command 'TbcMcp.X' is not available", seen on 2026.20.1), so each group is ONE
# Infragistics ControlContainerTool hosting a small WinForms panel: its buttons, toggles, labels and the password box
# are ordinary WinForms controls whose events come to this macro and never reach TBC's command lookup.
TAB_KEY = "TbcMcp.Tab"
GROUPS = (("TbcMcp.G.Conn", "AI Connection", "TbcMcp.C.Conn"),
          ("TbcMcp.G.Perm", "AI Permissions", "TbcMcp.C.Perm"),
          ("TbcMcp.G.Pw", "Password (optional)", "TbcMcp.C.Pw"))
ALL_TOOLS = [g[2] for g in GROUPS]
CONTROLS_SLOT = "TbcMcpBridge.TabControls"   # dict of the hosted WinForms controls, by name


def _toolbars():
    """TBC's ribbon (an Infragistics UltraToolbarsManager) and the Infragistics toolbar namespace, taken from the
    assembly the ribbon itself comes from (v22.2 on TBC 2026.10 and 2026.20), so a TBC that ships another Infragistics
    version still works."""
    tm = TrimbleOffice.TheOffice.MainForm.AppToolbar
    clr.AddReference(tm.GetType().Assembly)
    import Infragistics.Win.UltraWinToolbars as UT
    return tm, UT


def _remove_tab():
    """Take the TBC MCP tab and its tools off the ribbon (before TBC saves its layout). Never raises."""
    try:
        tm, UT = _toolbars()
        if TAB_KEY in [t.Key for t in tm.Ribbon.Tabs]:
            tm.Ribbon.Tabs.Remove(tm.Ribbon.Tabs[TAB_KEY])
        for k in ALL_TOOLS:
            if tm.Tools.Exists(k):
                tm.Tools.Remove(tm.Tools[k])
        AppDomain.CurrentDomain.SetData("TbcMcpBridge.TabBuilt", None)
        AppDomain.CurrentDomain.SetData(CONTROLS_SLOT, None)
    except Exception as ex:
        _log("could not remove the TBC MCP tab: " + _err_text(ex))


def _build_tab():
    """Add the TBC MCP ribbon tab once per process (Civil 3D MCP's ribbon tab, in TBC's Infragistics ribbon):
      AI Connection:       [light] AI Connection: ON/OFF, the session line, Details, About
      AI Permissions:      [light] "AI may: ..." line, Read only / Edit / Edit + Python, Pause AI / Resume AI
      Password (optional): a password box (type, Enter), "Password: ...", Show/Hide, Clear
    A tab TBC restored from its saved layout is removed first, so every control has its handler."""
    if AppDomain.CurrentDomain.GetData("TbcMcpBridge.TabBuilt") is not None:
        return
    clr.AddReference("System.Windows.Forms")
    from System.Windows.Forms import Panel, Button, Label, TextBox, RadioButton, CheckBox, Appearance, \
        TextImageRelation, Keys, Padding
    from System.Drawing import Size, Point, Font, ContentAlignment as WCA
    tm, UT = _toolbars()
    _remove_tab()
    font = Font("Segoe UI", 8.25)
    c = {}

    def panel(w):
        p = Panel()
        p.Size = Size(w, 70)
        p.Font = font
        return p

    def put(p, ctl, name, x, y, w, h=22, text=""):
        ctl.Location = Point(x, y)
        ctl.Size = Size(w, h)
        ctl.Text = text
        p.Controls.Add(ctl)
        c[name] = ctl
        return ctl

    # AI Connection
    p1 = panel(240)
    b = put(p1, Button(), "conn", 2, 1, 170, 24, "AI Connection: OFF")
    b.TextImageRelation = TextImageRelation.ImageBeforeText
    b.ImageAlign = WCA.MiddleLeft
    b.Click += lambda s, e: _guarded(lambda: _toggle_connection())
    put(p1, Label(), "status", 4, 28, 234, 18, "Off").AutoEllipsis = True
    put(p1, Button(), "details", 2, 46, 80, 22, "Details").Click += lambda s, e: _guarded(lambda: _message(_details_text()))
    put(p1, Button(), "about", 86, 46, 80, 22, "About").Click += lambda s, e: _guarded(_show_about)
    # AI Permissions
    p2 = panel(260)
    lab = put(p2, Label(), "perm", 2, 2, 256, 20, "AI may: Edit + Python")
    lab.ImageAlign = WCA.MiddleLeft
    lab.TextAlign = WCA.MiddleLeft  # its text starts with spaces: room for the light (a Label's padding doesn't move it)
    x = 2
    for lvl, w in (("read_only", 74), ("edit", 52), ("full", 94)):
        rb = put(p2, RadioButton(), "lvl_" + lvl, x, 23, w, 22, LEVEL_NAMES[lvl])
        rb.Appearance = Appearance.Button
        rb.TextAlign = WCA.MiddleCenter
        rb.AutoCheck = False  # the user's click sets the level; the radio state is redrawn from the real level
        rb.Click += (lambda l: (lambda s, e: _guarded(lambda: _state()[0].set_level(l))))(lvl)
        x += w + 2
    pz = put(p2, CheckBox(), "pause", 2, 46, 110, 22, "Pause AI")
    pz.Appearance = Appearance.Button
    pz.TextAlign = WCA.MiddleCenter
    pz.AutoCheck = False
    pz.Click += lambda s, e: _guarded(lambda: _state()[0].set_paused(not _state()[0].paused))
    # Password (optional)
    p3 = panel(230)
    box = put(p3, TextBox(), "pwbox", 2, 2, 160, 22)
    box.UseSystemPasswordChar = True

    def on_key(s, e):
        if e.KeyCode == Keys.Enter:
            e.SuppressKeyPress = True
            e.Handled = True

            def setit():
                text = box.Text
                box.Text = ""
                msg = _state()[1].set(text)
                _refresh_session_file()
                _message(msg)
            _guarded(setit)
    box.KeyDown += on_key
    put(p3, Label(), "pwlabel", 4, 27, 224, 18, "Password: none").AutoEllipsis = True
    put(p3, Button(), "pwshow", 2, 46, 70, 22, "Show").Click += lambda s, e: _guarded(lambda: AppDomain.CurrentDomain.SetData(
        "TbcMcpBridge.ShowPw", None if AppDomain.CurrentDomain.GetData("TbcMcpBridge.ShowPw") else True))

    def clear():
        _state()[1].clear()
        _refresh_session_file()
    put(p3, Button(), "pwclear", 76, 46, 70, 22, "Clear").Click += lambda s, e: _guarded(clear)

    tab = tm.Ribbon.Tabs.Add(TAB_KEY)
    tab.Caption = "TBC MCP"
    for (gkey, caption, tkey), p in zip(GROUPS, (p1, p2, p3)):
        tm.Tools.Add(UT.ControlContainerTool(tkey))
        tool = tm.Tools[tkey]
        tool.Control = p
        tool.SharedProps.Caption = ""
        g = tab.Groups.Add(gkey)
        g.Caption = caption
        g.Tools.AddTool(tkey)
    AppDomain.CurrentDomain.SetData(CONTROLS_SLOT, c)
    AppDomain.CurrentDomain.SetData("TbcMcpBridge.TabBuilt", True)
    _log("TBC MCP ribbon tab built")


def _tab_signature():
    """What the tab shows, so the monitor redraws it only when something changed."""
    perms, pw = _state()
    srv = AppDomain.CurrentDomain.GetData(INSTANCE_KEY)
    return (perms.level, perms.paused, pw.required(), pw.unreadable,
            bool(AppDomain.CurrentDomain.GetData("TbcMcpBridge.ShowPw")),
            getattr(srv, "active_label", None) if srv is not None else None)


def _refresh_tab(running, port):
    """Texts, lights and toggle states of the TBC MCP tab from the real state. Never raises."""
    c = AppDomain.CurrentDomain.GetData(CONTROLS_SLOT)
    if not c:
        return
    perms, pw = _state()
    srv = AppDomain.CurrentDomain.GetData(INSTANCE_KEY)
    c["conn"].Text = "AI Connection: ON" if running else "AI Connection: OFF"
    c["conn"].Image = _status_icon(16, running)
    status = ("Session %s - port %s" % (_session_number(port), port)) if running else "Off"
    if running and srv is not None and getattr(srv, "active_label", None):
        status += "  (" + srv.active_label + ")"
    c["status"].Text = status
    c["perm"].Text = "      " + ("AI: paused" if perms.paused else "AI may: " + LEVEL_NAMES[perms.level])
    c["perm"].Image = _status_icon(16, not perms.paused and perms.level != "read_only")
    for lvl in LEVELS:
        c["lvl_" + lvl].Checked = (perms.level == lvl)
    c["pause"].Checked = perms.paused
    c["pause"].Text = "Resume AI" if perms.paused else "Pause AI"
    show = bool(AppDomain.CurrentDomain.GetData("TbcMcpBridge.ShowPw"))
    if pw.unreadable:
        txt = "Password: (unreadable: set a new one)"
    elif not pw.required():
        txt = "Password: none"
    else:
        txt = "Password: " + (pw.value if show else u"\u2022" * min(len(pw.value), 12))
    c["pwlabel"].Text = txt
    c["pwshow"].Text = "Hide" if show else "Show"
    c["pwshow"].Enabled = pw.required() and not pw.unreadable
    c["pwclear"].Enabled = pw.required()


def _guarded(fn):
    """Run a ribbon action; on an error log it, tell the user, and redraw the tab from the real state."""
    try:
        fn()
    except Exception as ex:
        _log("ribbon action failed: " + _err_text(ex))
        _message("TBC MCP: that didn't work:\n\n" + _err_text(ex))
    finally:
        srv = AppDomain.CurrentDomain.GetData(INSTANCE_KEY)
        _update_ribbon(_bridge_actually_running(), getattr(srv, "port", None))


def _refresh_session_file():
    srv = AppDomain.CurrentDomain.GetData(INSTANCE_KEY)
    if srv is not None:
        try:
            srv.write_session()
        except Exception as ex:
            _log("could not rewrite the session file: " + _err_text(ex))


def _details_text():
    """What Details shows: the connection, permissions, password, what the AI is doing, versions, files."""
    perms, pw = _state()
    srv = AppDomain.CurrentDomain.GetData(INSTANCE_KEY)
    alive = _bridge_actually_running()
    lines = ["AI connection: " + ("ON - session %s, port %s" % (srv.session_number, srv.port) if alive else "OFF")]
    d = perms.describe()
    lines.append("AI may: " + ("paused" if perms.paused else d["level"]) + " (" + d["allows"] + ")")
    lines.append("Password: " + ("set" if pw.required() else "none") + ("; %d AI unlocked" % len(pw.grants) if pw.grants else ""))
    if alive:
        cur = srv.current
        lines.append("Working on: " + ("%s (%.0f s)" % (cur["method"], (DateTime.UtcNow - cur["since"]).TotalSeconds) if cur else "nothing"))
        lines.append("Last AI request: " + (srv.last_activity.ToLocalTime().ToString("HH:mm:ss") if srv.last_activity else "none yet"))
        lines.append("Requests answered: %d" % srv.answered)
        if srv.finished_after_caller_left:
            lines.append("Finished after the AI stopped waiting: " + ", ".join(x["method"] for x in srv.finished_after_caller_left))
        lines.append("Session file: " + srv.session_file)
    lines.append("Bridge version: " + BRIDGE_VERSION)
    lines.append("Log: " + LOG_FILE)
    return "\n".join(lines)


ABOUT_LICENSE = """MIT License

Copyright (c) 2026 Michael Wachter

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""


def _show_about():
    """About TBC MCP: version, what it is, maintainer, repository, the MIT licence (a WPF window built in code)."""
    clr.AddReference("PresentationFramework")
    clr.AddReference("PresentationCore")
    from System.Windows import Window, Thickness, FontWeights, SizeToContent, WindowStartupLocation, TextWrapping
    from System.Windows.Controls import StackPanel, TextBlock, TextBox, Button, ScrollBarVisibility
    from System.Windows.Media import FontFamily
    w = Window()
    w.Title = "About TBC MCP"
    w.Width = 560
    w.SizeToContent = SizeToContent.Height
    w.WindowStartupLocation = WindowStartupLocation.CenterScreen
    sp = StackPanel()
    sp.Margin = Thickness(16)

    def line(text, bold=False, top=0):
        t = TextBlock()
        t.Text = text
        t.TextWrapping = TextWrapping.Wrap
        t.Margin = Thickness(0, top, 0, 4)
        if bold:
            t.FontWeight = FontWeights.Bold
        sp.Children.Add(t)
    line("TBC MCP - bridge %s" % BRIDGE_VERSION, True)
    line("Lets an AI assistant (an MCP client such as Claude) work in the project open in Trimble Business Center, "
         "on this PC only, while you watch and decide what it may do.")
    line("Maintained by Michael Wachter.")
    line("https://github.com/michaelwachter20/tbc-mcp")
    line("Not a Trimble product. Trimble and Trimble Business Center are trademarks of Trimble Inc.", top=4)
    box = TextBox()
    box.Text = ABOUT_LICENSE
    box.IsReadOnly = True
    box.FontFamily = FontFamily("Consolas")
    box.FontSize = 11
    box.Height = 230
    box.VerticalScrollBarVisibility = ScrollBarVisibility.Auto
    box.Margin = Thickness(0, 8, 0, 8)
    sp.Children.Add(box)
    ok = Button()
    ok.Content = "OK"
    ok.Width = 80
    ok.Click += lambda s, e: w.Close()
    sp.Children.Add(ok)
    w.Content = sp
    w.ShowDialog()


def _message(text):
    """Show a modal WPF message box titled "TBC MCP" (only from a user's click). Never raises."""
    try:
        clr.AddReference("PresentationFramework")
        from System.Windows import MessageBox
        MessageBox.Show(text, "TBC MCP")
    except:
        pass


# ---------------------------------------------------------------------------
# Socket server
# ---------------------------------------------------------------------------
class BridgeServer(object):
    """The AI connection of one TBC window: a loopback JSON-line server whose requests must carry this session's key.

    handlers: object with h_<method>(params) functions (TbcHandlers).
    dispatcher: TBC's UI Dispatcher; requests are run through it. None runs handlers on the socket thread
        (only for the test harness outside TBC).
    Attributes: key (64 hex, fresh each start), port and session_number (port - 47820) after start(), session_file,
    current ({method, id, since} while a request runs), last_activity, answered, finished_after_caller_left (last 5).
    """
    def __init__(self, handlers, dispatcher=None, port=DEFAULT_PORT):
        self.handlers = handlers
        self.dispatcher = dispatcher
        self.port = port
        self.session_number = None
        self.key = _random_hex(32)
        self.listener = None
        self.running = False
        self.session_file = None
        self.password_written = None  # passwordRequired as the session file says it
        self.current = None
        self.last_activity = None
        self.active_label = None
        self.answered = 0
        self.finished_after_caller_left = []
        self.started = DateTime.UtcNow

    def start(self):
        """Bind the first free loopback port of 47821-47830 (exclusively), start the accept thread, write the session
        file. Returns the port. Raises when every port is taken or the session file can't be written (a session
        nobody can connect to is no use, so the listener is stopped again)."""
        last = None
        for p in range(self.port, self.port + MAX_SESSIONS):
            try:
                l = TcpListener(IPAddress.Loopback, p)
                l.ExclusiveAddressUse = True
                l.Start()
                self.listener = l
                self.port = p
                break
            except Exception as ex:
                last = ex
        if self.listener is None:
            raise Exception("No free port for the AI connection (%d-%d are all taken): %s"
                            % (DEFAULT_PORT, DEFAULT_PORT + MAX_SESSIONS - 1, last))
        self.session_number = self.port - DEFAULT_PORT + 1
        try:
            _remove_stale_sessions()
            self.write_session()
        except Exception as ex:
            try:
                self.listener.Stop()
            except:
                pass
            raise Exception("Could not write the session file in %s: %s" % (SESSIONS_DIR, _err_text(ex)))
        try:
            if File.Exists(LEGACY_INFO_FILE):
                File.Delete(LEGACY_INFO_FILE)  # bridge 0.2.0's file: a new MCP server would talk to it otherwise
        except:
            pass
        self.running = True
        t = Thread(ThreadStart(self._accept_loop))
        t.IsBackground = True  # never keeps the TBC process alive on exit
        t.Start()
        self.accept_thread = t
        try:
            AppDomain.CurrentDomain.ProcessExit += self._on_process_exit
        except:
            pass
        return self.port

    def write_session(self):
        """Write (or rewrite, keeping the key) %LOCALAPPDATA%\\TBC-MCP\\sessions\\<TBC pid>.json, atomically."""
        perms, pw = _state()
        build = None
        try:
            from System.Diagnostics import Process, FileVersionInfo
            build = str(FileVersionInfo.GetVersionInfo(Process.GetCurrentProcess().MainModule.FileName).ProductVersion)
        except:
            pass
        info = {"protocol": 1, "sessionNumber": self.session_number, "host": "127.0.0.1", "port": self.port,
                "processId": _pid(), "key": self.key, "startedAtUtc": self.started.ToString("o"),
                "bridgeVersion": BRIDGE_VERSION, "tbcBuild": build, "keyRequired": True,
                "passwordRequired": pw.required()}
        self.session_file = Path.Combine(SESSIONS_DIR, "%d.json" % _pid())
        _write_atomic(self.session_file, json.dumps(info, indent=1))
        self.password_written = info["passwordRequired"]

    def _on_process_exit(self, sender, args):
        """AppDomain.ProcessExit handler: stop the server (and so delete the session file) when TBC exits normally."""
        self.stop()

    def is_alive(self):
        """True only if the server is actually listening (accept thread alive, listener bound)."""
        try:
            return bool(self.running and self.accept_thread.IsAlive and self.listener.Server.IsBound)
        except:
            return False

    def stop(self):
        """Stop listening and delete the session file (the key dies with it). Safe to call more than once."""
        self.running = False
        try:
            self.listener.Stop()
        except:
            pass
        try:
            AppDomain.CurrentDomain.ProcessExit -= self._on_process_exit
        except:
            pass
        try:
            if self.session_file and File.Exists(self.session_file):
                File.Delete(self.session_file)
        except:
            pass
        self.key = None

    def _accept_loop(self):
        """Accept-thread body: accept connections until stopped, one background thread per connection."""
        while self.running:
            try:
                client = self.listener.AcceptTcpClient()
            except:
                break  # listener stopped (stop()) or broken: end the thread
            def make(c):
                """Return a thread body that serves connection `c`."""
                return lambda: self._serve_client(c)
            t = Thread(ThreadStart(make(client)))
            t.IsBackground = True
            t.Start()

    def _serve_client(self, client):
        """Connection-thread body: ONE request line (at most 1 MiB, within 30 s, strict UTF-8), one reply, close.

        A request that finished after its caller had gone is remembered (finished_after_caller_left), so the MCP server
        can tell after "outcome unknown" whether a change went in. The connection is asked first: the first write to a
        connection the caller closed still succeeds.
        """
        try:
            stream = client.GetStream()
            stream.ReadTimeout = READ_TIMEOUT_MS
            reader = StreamReader(stream, UTF8Encoding(False, True))
            writer = StreamWriter(stream, UTF8Encoding(False))
            writer.AutoFlush = True
            line = self._read_line(reader)
            if line is None or not self.running or not line.strip():
                return
            reply, meta = self._handle_line(line)
            if meta and self._caller_gone(client):
                self._caller_left(meta)
                return
            try:
                writer.WriteLine(reply)
            except Exception:
                if meta:
                    self._caller_left(meta)
        except Exception as ex:
            _log("request refused before it ran: " + _err_text(ex))
            try:
                msg = "Request is not valid UTF-8." if "DecoderFallback" in type(ex).__name__ else _err_text(ex)
                w = StreamWriter(client.GetStream(), UTF8Encoding(False))
                w.AutoFlush = True
                w.WriteLine(json.dumps({"id": None, "ok": False, "code": "TBC.INVALID_REQUEST", "error": msg}))
            except:
                pass
        finally:
            try:
                client.Close()
            except:
                pass

    def _read_line(self, reader):
        """One line of at most MAX_REQUEST_CHARS characters, or None at end of stream; longer raises. Read in
        blocks (a request carrying a panel-engine module is over 100 KB)."""
        from System.Text import StringBuilder
        buf = Array.CreateInstance(Char, 65536)
        sb = StringBuilder()
        while True:
            n = reader.Read(buf, 0, buf.Length)
            if n <= 0:
                return sb.ToString() if sb.Length else None
            start = sb.Length
            sb.Append(buf, 0, n)
            i = sb.ToString(start, n).find("\n")  # (System.String is Python's str in IronPython: no String(buf, 0, n))
            if i >= 0:
                return sb.ToString(0, start + i).rstrip("\r")
            if sb.Length > MAX_REQUEST_CHARS:
                raise Exception("Request larger than 1 MiB.")

    def _caller_gone(self, client):
        """True when the caller closed its end (readable, but nothing to read) or the connection broke."""
        try:
            return client.Client.Poll(0, SelectMode.SelectRead) and client.Client.Available == 0
        except:
            return True

    def _caller_left(self, meta):
        self.finished_after_caller_left = (self.finished_after_caller_left + [meta])[-5:]
        _log("%s (%s) finished after the caller stopped waiting: %s" % (meta["method"], meta["id"], meta["ended"]))

    def _note_activity(self):
        """A quiet spell ended: show it on the ribbon (TBC has no command line to print to) and in the log."""
        now = DateTime.UtcNow
        if self.last_activity is None or (now - self.last_activity).TotalSeconds > QUIET_SPELL_S:
            _log("an AI assistant is working in this TBC (session %s)" % self.session_number)
        self.last_activity = now
        self.active_label = "AI active " + now.ToLocalTime().ToString("HH:mm")

    def _refused(self, method, intent, grant):
        """(code, message) when a request that carried the key may not run now, else None: the connection was turned off,
        the password isn't unlocked, or the AI permissions refuse it. Asked when the request arrives and when its turn on
        the UI thread comes (the user may have clicked in between)."""
        if not self.running:
            return ("TBC.UNAVAILABLE", "The user turned this TBC window's AI connection off before the request's turn "
                                       "came. Nothing ran.")
        perms, pw = _state()
        if method not in ("ping", "unlock_session") and not pw.granted(grant):
            return ("TBC.PASSWORD_REQUIRED", "This TBC session has a password (set on its TBC MCP ribbon tab). Ask the "
                                             "user for it, then call tbc_session action=unlock with it. Nothing was run.")
        return perms.refusal(method, intent)

    def _handle_line(self, line):
        """Parse one request, check the key, the password grant and the AI permission level, run the handler.

        Returns (reply JSON line, meta) where meta {method, id, finished_at, duration_ms, ended, code} describes a
        request that ran (for finished_after_caller_left), else None. Never raises.
        Order (as Civil 3D MCP's HandleRawRequestAsync): JSON -> key (a ping without it gets a limited answer) ->
        activity note -> password grant -> pause / permission level -> handler, with everything after the key checked
        again (_refused) when the request's turn on the UI thread comes.
        TBC.INVALID_REQUEST means nothing ran: whatever goes wrong once the handler was called is TBC.ERROR.
        """
        rid = None
        try:
            if _too_deep(line):
                raise Exception("Request nested more than %d brackets deep." % MAX_NESTING)
            req = json.loads(line)
            if not isinstance(req, dict):
                raise Exception("a request is one JSON object")
            rid = req.get("id")
            method = req.get("method", "")
            params = req.get("params") or {}
            if not isinstance(params, dict):
                raise Exception("params must be an object")
            presented = req.get("auth") or req.get("token")
            if not (self.key and _same(presented, self.key)):
                perms, pw = _state()
                if method == "ping":
                    return json.dumps({"id": rid, "ok": True, "result": {
                        "pong": True, "authorized": False, "session_number": self.session_number, "port": self.port,
                        "bridge_version": BRIDGE_VERSION, "password_required": pw.required(),
                        "note": "This TBC session only accepts requests that carry its session key. The MCP server "
                                "reads it from %s; update and restart the MCP server if it doesn't, or turn the AI "
                                "connection off and on in TBC." % SESSIONS_DIR}}), None
                return json.dumps({"id": rid, "ok": False, "code": "TBC.AUTH_REQUIRED", "error":
                                   "This TBC session only accepts requests that carry its session key. The MCP server "
                                   "reads the key from the session file in %s; if this keeps happening, update and "
                                   "restart the MCP server, or turn the AI connection off and on in TBC." % SESSIONS_DIR}), None
            if method != "ping":
                self._note_activity()
            intent, grant = _intent(method, params), req.get("grant")
            refusal = self._refused(method, intent, grant)
            if refusal:
                return json.dumps({"id": rid, "ok": False, "code": refusal[0], "error": refusal[1]}), None
            # Only attributes named h_<method> are reachable, so helper methods on TbcHandlers can't be called.
            fn = getattr(self.handlers, "h_" + method, None)
            if fn is None:
                return json.dumps({"id": rid, "ok": False, "code": "TBC.METHOD_NOT_FOUND",
                                   "error": "unknown method: " + method}), None
            if getattr(fn, "async_ui", False) and self.dispatcher is not None:
                # fire-and-forget on the UI thread (e.g. commands that open dialogs); checked again there
                def later():
                    again = self._refused(method, intent, grant)
                    if again:
                        _log("%s (%s) not run: %s" % (method, rid, again[0]))
                    else:
                        _safe_call(fn, params)
                self.dispatcher.BeginInvoke(DispatcherPriority.Background, Action(later))
                return json.dumps({"id": rid, "ok": True, "result": {"queued": True}}), None
            box = {}
            started = DateTime.UtcNow
            def work():
                """Run the handler (on the UI thread) and store its result, or the error, in box. Nothing may escape into
                TBC, sys.exit() in the AI's code included (SystemExit is not an Exception)."""
                outer = self.current  # another request can be waiting on a popup while this one runs
                try:
                    again = self._refused(method, intent, grant)
                    if again:
                        box["refused"] = again
                        return None
                    if method != "ping":  # ping reports the request that is running, not itself
                        self.current = {"method": method, "id": rid, "since": DateTime.UtcNow}
                    box["result"] = fn(params)
                except CodedError as ex:
                    box["coded"] = (ex.code, str(ex))
                except BaseException as ex:
                    box["error"] = _err_text(ex)
                    if isinstance(ex, SystemExit):
                        box["error"] += " (sys.exit() doesn't end code inside TBC: let it run to its end, or raise an error)"
                    if isinstance(ex, RecursionError):
                        box["error"] += (" (code inside TBC can call itself at most about %d levels deep: use a loop)"
                                         % PYTHON_RECURSION_LIMIT)
                    box["traceback"] = traceback.format_exc()
                finally:
                    self.current = outer
                return None
            if self.dispatcher is not None:
                # Background priority: run only when TBC's UI thread has nothing more important to do. Invoke blocks
                # this connection thread until work() has finished on the UI thread.
                try:
                    self.dispatcher.Invoke(DispatcherPriority.Background, Func[Object](work))
                except Exception as ex:
                    if not box:
                        box["error"] = "TBC's UI thread didn't run the request: " + _err_text(ex)
            else:
                work()
            if not box:  # e.g. TBC is closing and its UI thread takes no more work
                box["error"] = "TBC ended the request without an answer. Check the project before doing it again."
            self.answered += 1
            meta = {"method": method, "id": rid, "finished_at": DateTime.UtcNow.ToString("o"),
                    "duration_ms": int((DateTime.UtcNow - started).TotalMilliseconds), "ended": "completed", "code": None}
            if "refused" in box:
                return json.dumps({"id": rid, "ok": False, "code": box["refused"][0], "error": box["refused"][1]}), None
            if "coded" in box:
                meta["ended"], meta["code"] = "error", box["coded"][0]
                return json.dumps({"id": rid, "ok": False, "code": box["coded"][0], "error": box["coded"][1]}), \
                    meta if box["coded"][0] == "TBC.ERROR" else None
            if "error" in box:
                meta["ended"], meta["code"] = "error", "TBC.ERROR"
                return json.dumps({"id": rid, "ok": False, "code": "TBC.ERROR", "error": box["error"],
                                   "traceback": box.get("traceback")}), meta
            # jsonable() turns .NET values (UInt32, Point3D, enums, collections ...) into JSON-safe Python values.
            try:
                return json.dumps({"id": rid, "ok": True, "result": jsonable(box.get("result"))}), meta
            except Exception as ex:
                meta["ended"], meta["code"] = "error", "TBC.ERROR"
                return json.dumps({"id": rid, "ok": False, "code": "TBC.ERROR", "error":
                                   "%s ran, but its answer couldn't be sent (%s). A change it made may be in the project: "
                                   "check before doing it again." % (method, _err_text(ex))}), meta
        except Exception as ex:
            return json.dumps({"id": rid, "ok": False, "code": "TBC.INVALID_REQUEST", "error": _err_text(ex),
                               "traceback": traceback.format_exc()}), None


# Everything in a JSON text but its brackets: strings (escaped quotes too; an unfinished one runs to the end), then the rest
_NOT_BRACKETS = Regex(r'"(?>[^"\\]+|\\.)*\\?(?:"|\z)|[^"\[\]{}]+', RegexOptions.Singleline | RegexOptions.Compiled)


def _too_deep(line):
    """True when `line` nests brackets more than MAX_NESTING deep. json.loads calls itself for every level, and .NET ends
    the whole program when that uses up the thread's stack, so this is checked first, before the key can be."""
    brackets = _NOT_BRACKETS.Replace(line, "")
    if brackets.count("[") + brackets.count("{") <= MAX_NESTING:
        return False
    depth = 0
    for ch in brackets:
        if ch in "[{":
            depth += 1
            if depth > MAX_NESTING:
                return True
        else:
            depth -= 1
    return False


def _remove_stale_sessions():
    """Delete session files whose process has gone, or whose pid is now some other program (a reused pid)."""
    if not Directory.Exists(SESSIONS_DIR):
        return
    from System.Diagnostics import Process
    for f in Directory.GetFiles(SESSIONS_DIR, "*.json"):
        name = Path.GetFileNameWithoutExtension(f)
        try:
            pid = int(name)
        except:
            continue
        stale = False
        try:
            stale = Process.GetProcessById(pid).ProcessName != "TrimbleBusinessCenter"
        except:
            stale = True
        if stale:
            try:
                File.Delete(f)
            except:
                pass


# ---------------------------------------------------------------------------
# Small helpers for the server
# ---------------------------------------------------------------------------
def _safe_call(fn, params):
    """Call fn(params) and only log an error. Used for @async_ui handlers, whose reply was already sent."""
    try:
        fn(params)
    except BaseException as ex:
        _log("%s (%s) failed after it was queued: %s" % (fn.__name__[2:], params.get("key"), _err_text(ex)))


def _pid():
    """TBC's process id (this macro runs inside TBC's process), or None if it can't be read. Goes into the info file."""
    try:
        from System.Diagnostics import Process
        return Process.GetCurrentProcess().Id
    except:
        return None


def _err_text(ex):
    """Format an exception as "TypeName: message" for error replies and the log."""
    try:
        return type(ex).__name__ + ": " + str(ex)
    except:
        return "error"


def async_ui(fn):
    """Decorator: mark a handler to be queued on the UI thread and answered at once with {"queued": true}.

    _handle_line checks for the attribute. Use it for handlers that may open modal dialogs or long-running TBC
    commands, which would otherwise hold the reply (and the server's socket timeout) hostage.
    """
    fn.async_ui = True
    return fn


# ---------------------------------------------------------------------------
# JSON conversion of .NET values
# ---------------------------------------------------------------------------
# .NET numeric types are matched by Type.Name: IronPython hands some of them over as .NET objects (UInt32 serials,
# for example) that json.dumps can't serialize.
_INT_TYPES = ("Byte", "SByte", "Int16", "UInt16", "Int32", "UInt32", "Int64", "UInt64")
_FLOAT_TYPES = ("Single", "Double", "Decimal")

def jsonable(v, depth=2):
    """Convert a Python or .NET value into something json.dumps accepts.

    v: any value a handler or execute_python code returns.
    depth: how many levels of .NET collections to expand (Python dicts/lists are always expanded, passing
        depth - 1 down); deeper .NET collections and unknown objects become str(v).
    Rules: NaN/infinity -> None (not valid JSON; e.g. the undefined Z of a 2D point); .NET ints/floats/bools ->
    Python ones; enums, Guid, DateTime, TimeSpan, String -> str; Point3D -> {"x","y","z"} (meters, unconverted);
    System.Drawing.Color -> "#RRGGBB"; other .NET enumerables -> list of at most 200 items plus "...".
    Raises when Python lists/dicts are nested more than about 60 deep (one that contains itself never ends).
    """
    if depth < -60:
        raise ValueError("lists or dicts nested more than 60 deep (or one that contains itself)")
    if v is None or isinstance(v, (bool, str)):
        return v
    if isinstance(v, float):
        return None if (math.isnan(v) or math.isinf(v)) else v
    if isinstance(v, int):
        return v
    if isinstance(v, dict):
        return dict((str(k), jsonable(x, depth - 1)) for k, x in v.items())
    if isinstance(v, (list, tuple)):
        return [jsonable(x, depth - 1) for x in v]
    try:
        t = v.GetType()
    except:
        return str(v)  # not a .NET object
    tn = t.Name
    if tn in _INT_TYPES:
        return int(v)
    if tn in _FLOAT_TYPES:
        return jsonable(float(v))
    if tn == "Boolean":
        return bool(v)
    if t.IsEnum or tn in ("Guid", "DateTime", "TimeSpan", "String"):
        return str(v)
    if tn == "Point3D":
        return {"x": jsonable(float(v.X)), "y": jsonable(float(v.Y)), "z": jsonable(float(v.Z))}
    if tn == "Color":
        return "#%02X%02X%02X" % (v.R, v.G, v.B)
    if depth > 0 and hasattr(v, "__iter__") and tn not in ("String",):
        out = []
        try:
            for i, x in enumerate(v):
                if i >= 200:  # cap so a huge collection can't flood the reply
                    out.append("...")
                    break
                out.append(jsonable(x, depth - 1))
            return out
        except:
            pass  # enumeration failed: fall back to str() below
    return str(v)


def _type_name(o):
    """Full .NET type name of `o` with the "Trimble.Vce." prefix removed (e.g. "Coordinates.Point")."""
    n = o.GetType().FullName
    return n[len("Trimble.Vce."):] if n.startswith("Trimble.Vce.") else n


def _safe(fn, default=None):
    """Return fn(), or `default` if it raises. Used for TBC properties that some object types lack or throw on."""
    try:
        return fn()
    except:
        return default


# ---------------------------------------------------------------------------
# Handlers. Each h_<method>(params) runs on the TBC UI thread.
# ---------------------------------------------------------------------------
class TbcHandlers(object):
    """The bridge's request handlers plus helpers shared with execute_python code (available there as `bridge`).

    Every public method h_<name>(p) answers the wire method <name>; p is the request's params dict and the return
    value becomes the reply's "result" (after jsonable). Raising an exception makes an ok=false reply.
    Units: TBC stores lengths and coordinates in meters. Handlers taking a "units" param accept "display" (default:
    the project's display linear unit, e.g. US survey feet) or "meters", and convert both ways with to_m/from_m.
    Coordinates are x/easting = Point3D.X, y/northing = Point3D.Y, z/elevation = Point3D.Z.
    Writes go through transact(), so each write request is one undo step in TBC (Ctrl+Z reverses it).
    """
    def __init__(self, fallback_project=None):
        """fallback_project: the project TBC passed to Execute; used only when TrimbleOffice can't give the current one."""
        self.fallback_project = fallback_project

    # ----- helpers ---------------------------------------------------------
    def project(self):
        """The core project (Trimble.Vce.Core.Components.Project) of the project open in TBC right now.

        Asked fresh each call (TrimbleOffice.TheOffice.CurrentProject.VceCoreProject) so the bridge follows the user
        when they open another project after starting it. Falls back to the project Execute received.
        Raises "No project is open in TBC" if there is neither.
        """
        if TrimbleOffice is not None:
            try:
                up = TrimbleOffice.TheOffice.CurrentProject
                if up is not None and up.VceCoreProject is not None:
                    return up.VceCoreProject
            except:
                pass
        if self.fallback_project is None:
            raise Exception("No project is open in TBC")
        return self.fallback_project

    def wv(self, prj):
        """The project's WorldView container, which holds the model (fixed serial; see tbc_api_basics)."""
        return prj[Project.FixedSerial.WorldView]

    def factor(self, prj):
        """meters -> display units

        Returns how many display units one meter is (e.g. 3.280833333 for US survey feet, 1.0 for meters), via the
        project's linear unit settings. Multiply meters by it for display values; divide display values by it.
        """
        return float(prj.Units.Linear.Convert(1.0, LinearType.Display))

    def unit_name(self, f):
        """Name the display unit from its meters->display factor `f` (for project_info); "unknown (...)" if no match.

        Matched with a relative tolerance of 1e-6 so the two kinds of foot (survey 3.280833333, international
        3.280839895) stay distinguishable.
        """
        for name, val in (("meter", 1.0), ("US survey foot", 3.280833333), ("international foot", 3.280839895),
                          ("millimeter", 1000.0), ("centimeter", 100.0), ("kilometer", 0.001)):
            if abs(f - val) < 1e-6 * max(1.0, val):
                return name
        return "unknown (factor " + str(f) + " per meter)"

    def to_m(self, prj, val, units):
        """Convert an incoming length/coordinate to meters. units: "meters" (unchanged) or anything else (display). None stays None."""
        if val is None:
            return None
        return float(val) if units == "meters" else float(val) / self.factor(prj)

    def from_m(self, prj, val, units):
        """Convert a value in meters for output. None, non-numbers and NaN/infinity (e.g. no elevation) become None."""
        if val is None:
            return None
        try:
            f = float(val)
        except:
            return None
        if math.isnan(f) or math.isinf(f):
            return None
        return f if units == "meters" else f * self.factor(prj)

    def transact(self, prj, caption, fn):
        """Run fn() as one TBC undo step named `caption` and return its result.

        TBC's pattern for changing the model (tbc_api_basics): AddBeginMark/AddEndMark with Command granularity
        bracket the change so Ctrl+Z undoes it as one step, and the TransactMethodCall guard collects the changes.
        guard.Commit() keeps them; if fn() raises, Commit is never reached and the changes roll back. The end mark
        is added in `finally` so the undo bracket is closed even on error. The exception propagates to the caller.
        """
        prj.TransactionManager.AddBeginMark(Client.CommandGranularity.Command, caption)
        try:
            with TransactMethodCall(prj.TransactionCollector) as guard:
                r = fn()
                guard.Commit()
            return r
        finally:
            prj.TransactionManager.AddEndMark(Client.CommandGranularity.Command)

    def lookup(self, prj, serial):
        """Object with this serial number, via the project's Concordance (serials are UInt32 in .NET). Raises if none."""
        o = prj.Concordance.Lookup(UInt32(int(serial)))
        if o is None:
            raise Exception("No entity with serial " + str(serial))
        return o

    def layer_name(self, prj, serial):
        """Name of the layer with this serial (objects store their layer as a serial), or None."""
        try:
            l = prj.Concordance.Lookup(serial)
            return l.Name if l is not None else None
        except:
            return None

    def layer_serial(self, prj, name_or_serial):
        """Layer serial (UInt32) for an int serial or a layer name.

        A name goes through Layer.FindOrCreateLayer, so a layer that doesn't exist yet is CREATED (callers run this
        inside a transaction). Note a numeric string is treated as a name, not a serial.
        """
        if isinstance(name_or_serial, int):
            return UInt32(name_or_serial)
        return Layer.FindOrCreateLayer(prj, str(name_or_serial)).SerialNumber

    def summarize(self, prj, o):
        """Short description of an object: {"serial", "type", "name"?, "layer"?} (name/layer only when the object has them)."""
        d = {"serial": int(o.SerialNumber), "type": _type_name(o)}
        n = _safe(lambda: o.Name)
        if n is not None:
            d["name"] = str(n)
        ls = _safe(lambda: o.Layer)
        if ls is not None:
            try:
                d["layer"] = self.layer_name(prj, ls)
            except:
                pass
        return d

    def walk(self, container, graphical_only=True, seen=None):
        """Generator over every object in `container` and, recursively, in nested containers.

        graphical_only: yield only objects implementing IRepresentGraphically (things drawn in the views); nested
            containers are still descended into either way.
        seen: set of serials already visited, so an object reachable from two containers is yielded once.
        Containers are recognised by IMemberManagement. clr.GetClrType turns the interface into a .NET Type for
        isinstance (the IronPython form of typeof). Objects without a SerialNumber are skipped.
        """
        if seen is None:
            seen = set()
        mm = clr.GetClrType(IMemberManagement)
        rg = clr.GetClrType(IRepresentGraphically)
        for o in container:
            try:
                s = int(o.SerialNumber)
            except:
                continue
            if s in seen:
                continue
            seen.add(s)
            if not graphical_only or isinstance(o, rg):
                yield o
            if isinstance(o, mm):
                for c in self.walk(o, graphical_only, seen):
                    yield c

    def find_surface(self, prj, ref):
        """Surface (Model3D) by serial (int) or exact name (first match in the WorldView). Raises if not found."""
        if Model3D is None:
            raise Exception("Model3D type unavailable")
        if isinstance(ref, int):
            return self.lookup(prj, ref)
        for o in self.walk(self.wv(prj), False):
            if isinstance(o, Model3D) and str(o.Name) == str(ref):
                return o
        raise Exception("Surface not found: " + str(ref))

    # ----- read ------------------------------------------------------------
    def h_ping(self, p):
        """Health check (works without a project; a request without the key gets a limited answer, see
        BridgeServer._handle_line). Returns {pong, authorized, bridge_version, in_tbc, import_errors, session_number,
        port, password_required, ai_permissions {level, paused, allows, source}, tbc_build, bridge_file_sha256,
        current (the request running now), finished_after_caller_left (last 5), last_activity, answered}."""
        perms, pw = _state()
        srv = AppDomain.CurrentDomain.GetData(INSTANCE_KEY)
        r = {"pong": True, "authorized": True, "bridge_version": BRIDGE_VERSION, "in_tbc": IN_TBC,
             "import_errors": _IMPORT_ERRORS, "password_required": pw.required(),
             "ai_permissions": perms.describe(), "bridge_file_sha256": _macro_file_hash()}
        try:
            from System.Diagnostics import Process, FileVersionInfo
            r["tbc_build"] = str(FileVersionInfo.GetVersionInfo(Process.GetCurrentProcess().MainModule.FileName).ProductVersion)
        except:
            pass
        if srv is not None:
            # getattr: the slot may still hold a bridge 0.2.0 instance (macro updated without restarting TBC)
            r["session_number"], r["port"] = getattr(srv, "session_number", None), getattr(srv, "port", None)
            r["answered"] = getattr(srv, "answered", None)
            last = getattr(srv, "last_activity", None)
            r["last_activity"] = last.ToString("o") if last else None
            cur = getattr(srv, "current", None)
            if cur:
                r["current"] = {"method": cur["method"], "id": cur["id"],
                                "seconds": round((DateTime.UtcNow - cur["since"]).TotalSeconds, 1)}
            r["finished_after_caller_left"] = list(getattr(srv, "finished_after_caller_left", []))
        return r

    def h_unlock_session(self, p):
        """Unlock this session with the password the user set on the ribbon. Params: password.
        Returns {unlocked, grant}; wrong / locked / none set -> a coded refusal (TBC.PASSWORD_WRONG ...)."""
        return _state()[1].unlock(p.get("password"))

    def h_project_info(self, p):
        """Facts about the open project. No params.

        Returns name, path, description, modified, created, last_saved, vertical_datum, display_linear_unit,
        meters_to_display_factor (see factor), point_count, layer_count, worldview_top_level_count. Each value is
        read with _safe, so one unreadable property gives None instead of failing the call.
        """
        prj = self.project()
        f = self.factor(prj)
        info = {
            # In TBC 2026 Project.FileName is the bare file name and ProjectName the full path
            "name": _safe(lambda: Path.GetFileNameWithoutExtension(str(prj.FileName))),
            "path": _safe(lambda: str(prj.ProjectName)),
            "description": _safe(lambda: str(prj.Description)),
            "modified": _safe(lambda: bool(prj.Modified)),
            "created": _safe(lambda: str(prj.Created)),
            "last_saved": _safe(lambda: str(prj.LastSaved)),
            "vertical_datum": _safe(lambda: str(prj.VerticalDatum)),
            "display_linear_unit": self.unit_name(f),
            "meters_to_display_factor": f,
            "point_count": _safe(lambda: len(TbcPoint.GetAllPoints(prj))) if TbcPoint else None,
            "layer_count": _safe(lambda: len(list(prj[Project.FixedSerial.LayerContainer]))),
            "worldview_top_level_count": _safe(lambda: int(self.wv(prj).Count)),  # direct members only, not nested
        }
        return info

    def h_list_entities(self, p):
        """List model objects with filters and paging.

        Params: type_contains (case-insensitive substring of the type name), layer (exact layer name), name_contains
        (case-insensitive), graphical_only (default True, see walk), limit (200), offset (0).
        Returns {total_matched, returned, offset, counts_by_type, entities:[summarize(...)]}; counts_by_type and
        total_matched cover every match, not just the returned page.
        """
        prj = self.project()
        tf = (p.get("type_contains") or "").lower()
        lf = p.get("layer")
        nf = (p.get("name_contains") or "").lower()
        limit = int(p.get("limit", 200))
        offset = int(p.get("offset", 0))
        out = []
        counts = {}
        matched = 0
        for o in self.walk(self.wv(prj), bool(p.get("graphical_only", True))):
            d = self.summarize(prj, o)
            if tf and tf not in d["type"].lower():
                continue
            if lf and d.get("layer") != lf:
                continue
            if nf and nf not in (d.get("name") or "").lower():
                continue
            counts[d["type"]] = counts.get(d["type"], 0) + 1
            if matched >= offset and len(out) < limit:
                out.append(d)
            matched += 1
        return {"total_matched": matched, "returned": len(out), "offset": offset, "counts_by_type": counts, "entities": out}

    def h_get_entity(self, p):
        """Everything readable about one object, found by reflection.

        Params: serial (required), property_filter (case-insensitive substring of property names), units.
        Returns summarize(...) plus "properties" {name: jsonable(value, depth 1)} for every readable, non-indexed
        .NET property (a property that throws shows "<error: ...>"), and for objects with elements (ElementCount,
        e.g. linestrings) "vertices": up to 2000 [{x, y, z}] in the requested units.
        Property values are raw: lengths in them are meters, not converted.
        """
        prj = self.project()
        o = self.lookup(prj, p["serial"])
        d = self.summarize(prj, o)
        props = {}
        # Skipped: IsProtected, Members, Coordinates, SyncRoot (the reason for this list isn't recorded; Members and
        # Coordinates are collections, SyncRoot is a lock object).
        skip = set(["IsProtected", "Members", "Coordinates", "SyncRoot"])
        flt = (p.get("property_filter") or "").lower()
        for pi in o.GetType().GetProperties():
            # Indexed properties (indexers) need arguments and can't be read with GetValue(o, None).
            if pi.GetIndexParameters().Length or not pi.CanRead or pi.Name in skip:
                continue
            if flt and flt not in pi.Name.lower():
                continue
            try:
                props[pi.Name] = jsonable(pi.GetValue(o, None), 1)
            except Exception as ex:
                props[pi.Name] = "<error: " + _err_text(ex) + ">"
        d["properties"] = props
        n = _safe(lambda: int(o.ElementCount))
        if n:
            units = p.get("units", "display")
            verts = []
            for i in range(min(n, 2000)):
                pos = _safe(lambda: o.ElementAt(i).Position)
                if pos is not None:
                    verts.append({"x": self.from_m(prj, pos.X, units), "y": self.from_m(prj, pos.Y, units), "z": self.from_m(prj, pos.Z, units)})
            d["vertices"] = verts
        return d

    def h_list_points(self, p):
        """List survey points (TbcPoint.GetAllPoints) with filters and paging.

        Params: name_contains (case-insensitive), layer (exact name), limit (500), offset (0), units.
        Returns {units, total_matched, returned, points:[{serial, name, layer, feature_code, easting, northing,
        elevation}]}; coordinates are omitted when the point has no position, elevation is None for a 2D point.
        """
        prj = self.project()
        if TbcPoint is None:
            raise Exception("Point type unavailable")
        units = p.get("units", "display")
        nf = (p.get("name_contains") or "").lower()
        lf = p.get("layer")
        limit = int(p.get("limit", 500))
        offset = int(p.get("offset", 0))
        out = []
        matched = 0
        for pt in TbcPoint.GetAllPoints(prj):
            name = _safe(lambda: str(pt.Name), "")
            if nf and nf not in name.lower():
                continue
            layer = self.layer_name(prj, _safe(lambda: pt.Layer))
            if lf and layer != lf:
                continue
            # Position and feature code are only read for points on the returned page.
            if matched >= offset and len(out) < limit:
                pos = _safe(lambda: pt.Position)
                d = {"serial": int(pt.SerialNumber), "name": name, "layer": layer,
                     "feature_code": _safe(lambda: str(pt.FeatureCode) if pt.FeatureCode else None)}
                if pos is not None:
                    d["easting"] = self.from_m(prj, pos.X, units)
                    d["northing"] = self.from_m(prj, pos.Y, units)
                    d["elevation"] = self.from_m(prj, pos.Z, units)
                out.append(d)
            matched += 1
        return {"units": units, "total_matched": matched, "returned": len(out), "points": out}

    def h_list_layers(self, p):
        """List the project's layers.

        Params: with_counts (default True; False skips counting each layer's members and returns None).
        Returns {layers:[{serial, name, visible, locked, color ("#RRGGBB"), member_count}]}. Members of the layer
        container without a Name are skipped.
        """
        prj = self.project()
        out = []
        for l in prj[Project.FixedSerial.LayerContainer]:
            if not hasattr(l, "Name"):
                continue
            out.append({"serial": int(l.SerialNumber), "name": str(l.Name),
                        "visible": _safe(lambda: bool(l.Visible)), "locked": _safe(lambda: bool(l.Locked)),
                        "color": jsonable(_safe(lambda: l.DefaultColor)),
                        "member_count": _safe(lambda: len(list(l.Members))) if p.get("with_counts", True) else None})
        return {"layers": out}

    def h_list_surfaces(self, p):
        """List every surface (Model3D) in the model.

        Params: units. Returns {units, surfaces:[{serial, name, layer, vertices, triangles, min_elevation,
        max_elevation}]}; elevations converted from meters.
        """
        prj = self.project()
        if Model3D is None:
            raise Exception("Model3D type unavailable")
        units = p.get("units", "display")
        out = []
        for o in self.walk(self.wv(prj), False):
            if isinstance(o, Model3D):
                out.append({"serial": int(o.SerialNumber), "name": _safe(lambda: str(o.Name)),
                            "layer": self.layer_name(prj, _safe(lambda: o.Layer)),
                            "vertices": _safe(lambda: int(o.NumberOfVertices)),
                            "triangles": _safe(lambda: int(o.NumberOfTrianglesWithMaterial)),
                            "min_elevation": self.from_m(prj, _safe(lambda: o.MinElevation), units),
                            "max_elevation": self.from_m(prj, _safe(lambda: o.MaxElevation), units)})
        return {"units": units, "surfaces": out}

    def h_surface_elevation(self, p):
        """Surface elevation at a list of x/y positions.

        Params: surface (serial or name, see find_surface), points [{x, y}], units (applies to both input x/y and
        output z). Returns {surface, units, results:[{x, y, z, on_surface}]}; x/y are echoed as given, z is None and
        on_surface False where PickSurface fails or returns no elevation.
        PickSurface has an out parameter: IronPython passes it as clr.Reference[Point3D]() and reads .Value.
        """
        prj = self.project()
        units = p.get("units", "display")
        s = self.find_surface(prj, p["surface"])
        out = []
        for q in p["points"]:
            ref = clr.Reference[Point3D]()
            # Point3D(x, y) is a 2D position (Z undefined); PickSurface fills ref with the point on the surface.
            ok = _safe(lambda: s.PickSurface(Point3D(self.to_m(prj, q["x"], units), self.to_m(prj, q["y"], units)), ref), False)
            z = self.from_m(prj, ref.Value.Z, units) if ok else None
            out.append({"x": q["x"], "y": q["y"], "z": z, "on_surface": bool(ok) and z is not None})
        return {"surface": str(s.Name), "units": units, "results": out}

    def h_get_selection(self, p):
        """What is selected in TBC now. Params: limit (500). Returns {count (all selected), entities (first `limit`)}."""
        prj = self.project()
        out = [self.summarize(prj, o) for o in GlobalSelection.SelectedMembers(prj)]
        return {"count": len(out), "entities": out[:int(p.get("limit", 500))]}

    def h_set_selection(self, p):
        """Replace TBC's selection with these serials. Params: serials ([] clears). Returns {selected: count}.

        GlobalSelection.Items(prj).Set takes a .NET List[UInt32]. Not wrapped in a transaction (selection is not a
        model change). The server's delete_entities tool selects this way and then runs TBC's Delete command.
        """
        prj = self.project()
        lst = List[UInt32]()
        for s in p.get("serials", []):
            lst.Add(UInt32(int(s)))
        GlobalSelection.Items(prj).Set(lst, True)
        return {"selected": lst.Count}

    def h_list_commands(self, p):
        """List TBC's command keys and captions (CommandProcessor.CommandList, about 1180 commands).

        Params: contains (case-insensitive substring of key or caption), limit (300). Returns {count (all matches),
        commands (first `limit`, sorted by key):[{key, caption}]}. "_" (the access-key marker) is removed from
        captions. Works without a project.
        """
        if TrimbleOffice is None:
            raise Exception("TrimbleOffice unavailable")
        f = (p.get("contains") or "").lower()
        out = []
        for kv in TrimbleOffice.TheOffice.CommandProcessor.CommandList:
            key = str(kv.Key)
            cap = _safe(lambda: str(kv.Value.Caption).replace("_", ""), "")
            if f and f not in key.lower() and f not in cap.lower():
                continue
            out.append({"key": key, "caption": cap})
        out.sort(key=lambda d: d["key"])
        return {"count": len(out), "commands": out[:int(p.get("limit", 300))]}

    # ----- write -----------------------------------------------------------
    # Every write below runs its changes inside transact(), so each request is a single undo step in TBC.
    def h_create_points(self, p):
        """Create survey points (one undo step "MCP: create points").

        Params: points [{name, easting, northing, elevation (optional; omitted = 2D point), layer (name or serial,
        optional; a missing layer name is created)}], units. Returns {created, points:[{serial, name}]}.
        The server's create_points tool picks the point names (next free number) and sends points with feature
        codes through TBC's Create Point panel instead; this handler uses the names it is given and sets no codes.
        """
        prj = self.project()
        if TbcPoint is None:
            raise Exception("Point type unavailable")
        units = p.get("units", "display")
        pts = p["points"]
        def work():
            """Inside the transaction: create each point, give it a position (meters) and a layer."""
            made = []
            for q in pts:
                pt = TbcPoint.CreatePoint(prj, str(q["name"]))
                x = self.to_m(prj, q["easting"], units)
                y = self.to_m(prj, q["northing"], units)
                z = q.get("elevation")
                # Point3D(x, y) without Z makes a 2D point (no elevation).
                pt.AddPosition(Point3D(x, y, self.to_m(prj, z, units)) if z is not None else Point3D(x, y))
                if q.get("layer") is not None:
                    pt.Layer = self.layer_serial(prj, q["layer"])
                made.append({"serial": int(pt.SerialNumber), "name": str(pt.Name)})
            return made
        made = self.transact(prj, "MCP: create points", work)
        return {"created": len(made), "points": made}

    def h_create_linestring(self, p):
        """Create a linestring of straight segments (one undo step "MCP: create linestring").

        Params: vertices [{x, y, z (optional)}] (at least 2), closed (bool), name, layer (name or serial), units.
        Returns {serial, name, vertices (element count)}, plus "closed" (and a "warning" if closing failed) when
        closed=true was asked.
        Built the SDK way: add an empty Linestring to the WorldView (wv.Add takes a .NET Type, hence
        clr.GetClrType), then append one element per vertex made by ElementFactory as a straight segment with an
        XYZ location.
        """
        prj = self.project()
        if _ls is None:
            raise Exception("Linestring types unavailable")
        Linestring, ElementFactory, IStraightSegment, IXYZLocation = _ls
        units = p.get("units", "display")
        verts = p["vertices"]
        if len(verts) < 2:
            raise Exception("need at least 2 vertices")
        def work():
            """Inside the transaction: create the linestring, its elements, then name/layer/closed."""
            l = self.wv(prj).Add(clr.GetClrType(Linestring))
            for v in verts:
                e = ElementFactory.Create(clr.GetClrType(IStraightSegment), clr.GetClrType(IXYZLocation))
                x = self.to_m(prj, v["x"], units)
                y = self.to_m(prj, v["y"], units)
                z = v.get("z")
                e.Position = Point3D(x, y, self.to_m(prj, z, units)) if z is not None else Point3D(x, y)
                l.AppendElement(e)
            closed = None
            if p.get("closed"):
                # Tries IsClosed, then Closed, and uses the first one that can be set; the reply says whether it
                # worked, so a linestring left open is reported instead of passing silently
                closed = False
                for attr in ("IsClosed", "Closed"):
                    try:
                        setattr(l, attr, True)
                        closed = True
                        break
                    except:
                        pass
            if p.get("name"):
                l.Name = str(p["name"])
            if p.get("layer") is not None:
                l.Layer = self.layer_serial(prj, p["layer"])
            out = {"serial": int(l.SerialNumber), "name": _safe(lambda: str(l.Name)), "vertices": int(l.ElementCount)}
            if closed is not None:
                out["closed"] = closed
                if not closed:
                    out["warning"] = "closed=true was asked but the linestring could not be closed; it is open"
            return out
        return self.transact(prj, "MCP: create linestring", work)

    def h_create_layer(self, p):
        """Find or create a layer by name, optionally setting its default color (one undo step "MCP: create layer").

        Params: name, color (HTML color, e.g. "#FF0000", parsed by ColorTranslator.FromHtml). An existing layer of
        that name is reused (and recolored if color is given). Returns {serial, name}.
        """
        prj = self.project()
        def work():
            """Inside the transaction: FindOrCreateLayer, then set DefaultColor if asked."""
            l = Layer.FindOrCreateLayer(prj, str(p["name"]))
            if p.get("color"):
                l.DefaultColor = ColorTranslator.FromHtml(str(p["color"]))
            return {"serial": int(l.SerialNumber), "name": str(l.Name)}
        return self.transact(prj, "MCP: create layer", work)

    def h_set_properties(self, p):
        """Set .NET properties on one or more objects (one undo step "MCP: set properties").

        Params: properties {PropertyName: value}, serials (list) or serial. Values are assigned with setattr as
        given, with two conversions: "Layer" accepts a layer name (found or created) or serial, and any property
        ending in "Color" accepts an HTML color string. Lengths are not converted (TBC properties are in meters).
        If any assignment fails the whole request raises and the transaction rolls back.
        Returns {updated: [serials], properties: [names]}.
        """
        prj = self.project()
        props = p["properties"]
        serials = p.get("serials") or [p["serial"]]
        def work():
            """Inside the transaction: apply every property to every object."""
            done = []
            for s in serials:
                o = self.lookup(prj, s)
                for k, v in props.items():
                    if k == "Layer":
                        v = self.layer_serial(prj, v)
                    elif k.endswith("Color") and isinstance(v, str):
                        v = ColorTranslator.FromHtml(v)
                    setattr(o, k, v)
                done.append(int(s))
            return done
        done = self.transact(prj, "MCP: set properties", work)
        return {"updated": done, "properties": list(props.keys())}

    def h_delete_entities(self, p):
        """Refuse: deleting objects by removing them from their containers in code is no longer allowed.

        Raw removal skipped TBC's own cleanup and is the prime suspect for three HOOPS graphics-engine crashes on
        2026-10-13; it also had no guard for import records (deleting an import's FileProperties record broke the
        next import, see home_import_export). Deletion goes through the MCP server's delete_entities tool, which
        selects the objects and runs TBC's own Delete command (undoable, import records refused). This handler
        only stays so that an old caller gets a clear message instead of "unknown method".
        """
        raise Exception("delete_entities is not available on the bridge: delete through the MCP delete_entities tool "
                        "(TBC's own Delete command). Raw removal from containers crashed TBC.")

    def h_save_project(self, p):
        """Save the current project through TBC's UI-level project object (CurrentProject.Save()). Returns {saved}."""
        if TrimbleOffice is None:
            raise Exception("TrimbleOffice unavailable")
        return {"saved": bool(TrimbleOffice.TheOffice.CurrentProject.Save())}

    @async_ui
    def h_run_command(self, p):
        """Run a TBC command by key, like clicking its ribbon button. Asynchronous (@async_ui).

        Params: key (from list_commands), args (list, passed as a .NET Object[]; usually empty).
        The reply {"queued": true} is sent before the command runs, because of panels or dialogs the command
        may open, which would hold up a synchronous UI-thread call. Errors only go to the log (_safe_call); the server's
        run_command tool checks the license, known-danger confirmation, idle state and pacing before calling this.
        """
        args = p.get("args") or []
        TrimbleOffice.TheOffice.CommandProcessor.ExecuteCommand(str(p["key"]), True, Array[Object](args))

    def h_execute_python(self, p):
        """Run IronPython code inside TBC on the UI thread and return what it printed and assigned to `result`.

        Params: code (source text), transaction (default True), rollback (default False: a query, never committed),
        intent (what the code does, for the permission check before this runs: see _intent).
        Namespace (fresh dict each call, nothing persists between calls): clr, project and prj (current project or
        None), wv (its WorldView or None), bridge (this TbcHandlers, for factor/lookup/walk/transact ...), jsonable,
        result (None), plus whichever of TbcPoint, Point3D, Layer, Project, Model3D, GlobalSelection, TrimbleOffice,
        TransactMethodCall, Client, LinearType were imported. The code is also the module's globals, so functions
        it defines see these names (the ipy helpers rely on that).
        With a project open and transaction True the code runs inside transact() as the undo step "MCP: python";
        an exception rolls it back. Errors propagate and become an ok=false reply with the traceback.
        With rollback True the code gets a `bridge` that refuses to change anything (QueryHandlers) and may not use the
        names in QUERY_REFUSES.
        The AI's own code and saved scripts (intent query or code) run with a recursion limit:
        IronPython has none, and .NET ends TBC when a function that never stops calling itself uses up the stack. Every
        level of an exception on its way out takes 15-45 KB of TBC's 4 MB (most when the call goes through map()), hence
        the low number: at 60 the worst mix tried needs under 3 MB, at 120 map() ended TBC; at 50 some standard imports
        fail. Generators aren't counted by IronPython, so one that calls itself without end still ends TBC. The limit
        counts for the whole IronPython engine, so it is put back right after; the server's own modules run without it.
        Returns {stdout: last 20000 characters printed, result: jsonable(result, depth 3)[, rolled_back]}.
        The MCP server can disable its execute_python tool (TBC_MCP_ALLOW_PYTHON=0), but run_ipy() and other
        server internals use this method too.
        """
        prj = None
        try:
            prj = self.project()
        except:
            pass  # no project open: still allow code that doesn't need one
        ns = {"clr": clr, "project": prj, "prj": prj, "wv": self.wv(prj) if prj is not None else None,
              "bridge": self, "jsonable": jsonable, "result": None}
        # Names whose import never ran (core TBC import failed) are left out; optional types that failed are None.
        for name in ("TbcPoint", "Point3D", "Layer", "Project", "Model3D", "GlobalSelection", "TrimbleOffice",
                     "TransactMethodCall", "Client", "LinearType"):
            if name in globals():
                ns[name] = globals()[name]
        code = p["code"]
        rollback = bool(p.get("rollback"))
        if rollback:
            m = _QUERY_REFUSES.Match(code)
            if m.Success:
                raise CodedError("TBC.INVALID_INPUT", "This code runs as a query, which must not change anything, but it "
                                 "uses .%s, which can't be rolled back. Nothing ran. Leave it out to look things up, or run "
                                 "the code without read_only when a change is wanted." % m.Groups[1].Value)
            ns["bridge"] = QueryHandlers(self.fallback_project)
        own_code = _intent("execute_python", p) in ("query", "code")
        limit = sys.getrecursionlimit()
        # print() output is captured by swapping sys.stdout; restored in `finally` even if the code raises.
        buf = StringIO()
        old = sys.stdout
        sys.stdout = buf
        if own_code:
            sys.setrecursionlimit(PYTHON_RECURSION_LIMIT)
        try:
            def run():
                """Compile and run the code in ns ("<mcp>" is the file name shown in tracebacks)."""
                exec(compile(code, "<mcp>", "exec"), ns)
            if prj is not None and rollback:
                # A query (execute_python read_only=true, a saved read script): run inside a transaction that is never
                # committed, so whatever the code changed in the project is rolled back and no undo step is added
                with TransactMethodCall(prj.TransactionCollector) as guard:
                    run()
            elif prj is not None and p.get("transaction", True):
                self.transact(prj, "MCP: python", run)
            else:
                run()
            try:
                result = jsonable(ns.get("result"), 3)
            except Exception as ex:
                raise CodedError("TBC.ERROR", "The code ran to its end, but its `result` couldn't be turned into an answer "
                                 "(%s). %s" % (_err_text(ex), "It was a query: nothing it did was kept." if rollback else
                                               "What it changed is in the project: check before running it again."))
        finally:
            sys.stdout = old
            if own_code:
                sys.setrecursionlimit(limit)
        out = {"stdout": buf.getvalue()[-20000:], "result": result}
        if rollback:
            out["rolled_back"] = prj is not None
        return out


class QueryHandlers(TbcHandlers):
    """The `bridge` a query gets: reads as usual, but every method that changes the project (WRITE_METHODS), transact and
    running more code are refused, so a change can't be committed on its own inside the query's transaction."""


def _refuse_in_query(name):
    def refuse(self, *args):
        raise CodedError("TBC.INVALID_INPUT", "bridge.%s changes the project, and this code runs as a query, which must "
                         "not change anything. Nothing was kept. Run the code without read_only when a change is wanted." % name)
    return refuse


for _name in ["h_" + m for m in WRITE_METHODS] + ["h_execute_python", "transact"]:
    setattr(QueryHandlers, _name, _refuse_in_query(_name))
