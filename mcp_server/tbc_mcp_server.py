# Written for and verified on Trimble Business Center 2026.10 (build 44.0.9666.28609). For a newer release, ADD handling for it and keep the 2026.10 behaviour (see README > TBC versions).
"""
Trimble Business Center MCP server (stdio; standard library plus zstandard, which reads the project database's text).

Forwards MCP tool calls to the TbcMcpBridge macro running inside TBC and
offers an offline search over the TBC SDK XML documentation.

WHAT THIS FILE IS
  The process an AI client (Claude Code, Claude Desktop, any MCP client) starts and talks to. It is the only part
  of TBC MCP the AI sees: it publishes the tool list (TOOLS), the server instructions (INSTRUCTIONS) and runs every
  tool call. Python 3.12, standard library plus the zstandard package (README: Python 3.15 failed inside its own
  html.parser). Without zstandard everything works except showing text stored in a project database.

ARCHITECTURE
  AI client
    -> MCP (JSON-RPC 2.0, one JSON object per line on stdin/stdout)                    -> this server
    -> TCP to 127.0.0.1:<port>, one JSON line per request carrying the session key     -> TbcMcpBridge macro
       (tbc_macro/TbcMcpBridge.py, IronPython 3.4 running inside TBC)
    -> TBC SDK calls, run on TBC's UI thread at Dispatcher "Background" priority       -> the open TBC project
  Socket request : {"id": "<request id>.<n>", "auth": "<key>", "token": "<key>", "grant"?: "...",
                    "method": "<bridge h_<method>>", "params": {...}}
  Socket answer  : {"id", "ok": true, "result": ...}  or  {"id", "ok": false, "code": "TBC.<CODE>", "error", "traceback"?}
  call_bridge() opens one short-lived TCP connection per request. The bridge's run_command is fire-and-forget
  (it answers {"queued": true} at once and runs the command later on the UI thread), every other method waits
  for its result.

  Most of the clever work runs INSIDE TBC as IronPython sent through the bridge's execute_python method:
    - run_ipy() sends a whole module from mcp_server/ipy/ (command_ui.py = the panel engine, view.py,
      license.py, import_export.py). They are read from disk on every call, so editing them needs no macro
      reinstall.
    - small inline snippets (the *_CODE constants in this file) for one-off lookups.
  Local knowledge lives in sibling modules, one per kind of knowledge (project-analyzer's docs/suite-knowledge.md):
    knowledge.py (K)   how to drive TBC: skills, lessons, scripts, recorded panel layouts and preferences; built-ins
                       in the repo's knowledge/ (read only), everything learned in TBC_MCP_KNOWLEDGE_DIR or <shared>/tbc
    projects.py (P)    one job: the suite's project database <shared>/projects/<slug>.db (SQLite), shared with
                       Civil 3D MCP and Project Analyzer
    practices.py (PR)  engineering practice true on every job: <shared>/practices.json, shared by the suite
    tbc_help.py (HELP) TBC's installed HTML help, read offline

HOW THE BRIDGE IS FOUND (sessions.py; as Civil 3D MCP 3.x)
  When the user turns the AI connection on (TBC MCP ribbon tab > AI Connection, or Macros > MCP > MCP Bridge), the
  bridge 0.3.0 macro binds the first free loopback port of 47821-47830 (session number = port - 47820), makes a
  random 64-hex key and writes %LOCALAPPDATA%\\TBC-MCP\\sessions\\<TBC pid>.json. bridge_endpoint() resolves the
  session on EVERY call: the one chosen with tbc_session action=use, else the only one running (several ->
  TBC.SESSION_REQUIRED, nothing sent), else bridge 0.2.0's %TEMP%\\tbc_mcp_bridge.json (TBC_MCP_INFO), so an old
  macro keeps working until it is reinstalled. A restarted bridge with a new port/key is picked up without
  restarting this server; dead pids are skipped. TBC_MCP_PORT + TBC_MCP_TOKEN bypass the files (and the watchdog)
  for a manually started bridge. The bridge enforces the AI permission level and an optional password the user set
  on the ribbon; every request says what it does (bridge_intent).

SECTIONS (in file order)
  1. configuration constants read from the environment, log()
  2. Bridge client: BridgeError, pid_alive, read_info, bridge_endpoint, call_bridge, run_ipy
  3. Command panel automation: the safety layer (license check, dialog classification, wait_idle, safe_dismiss,
     pace_command, danger confirms, native Windows dialogs, ui_after) and the handlers for run_command,
     list_commands, command_ui_*, tbc_view, ui_grid and tbc_dialogs
  4. Knowledge tools (tbc_skills, tbc_script), object handlers built on the bridge (delete_entities,
     get_entity, create_points) and TBC's installed help (tbc_help)
  5. Import / Export (Home tab): tbc_export, tbc_import
  6. License profile (tbc_license, license flags on knowledge), then running TBC release (tbc_version),
     bridge_status and tbc_preferences
  7. Project knowledge shared with Civil 3D MCP and Project Analyzer: active project path, project notes,
     project_info, execute_python, tbc_project_notes, tbc_practices, tbc_memory
  8. SDK documentation search (offline, Macros SDK XML files)
  9. Tool definitions: TOOLS, TOOL_MAP, INSTRUCTIONS
 10. MCP JSON-RPC over stdio: send, handle, RpcError, watch_tbc (the watchdog), respond, _work, main

LIFE CYCLE
  main() starts the watchdog thread (unless TBC_MCP_EXIT_WITH_TBC=0 or TBC_MCP_PORT is set), then reads stdin
  line by line until the client closes it:
    initialize -> protocol version, capabilities, INSTRUCTIONS plus how many preferences, practices and own skills
                  come with the working_safely_in_tbc skill (build_instructions)
    tools/list -> TOOLS as MCP tool objects (name, description, inputSchema, annotations)
    tools/call -> TOOL_MAP[name][3](arguments). BridgeError / K.KnowledgeError become isError results carrying the
                  message text (written for the AI to read); any other exception also becomes an isError result
                  ("<ExceptionType>: <message>").
    ping, resources/list, prompts/list -> trivial answers; notifications (no id) are ignored.
  Pings and notifications are answered by the reader thread at once; every other request is queued for one
  worker thread, so tool calls run one at a time, in order, while pings still get answered during a long call.
  Nothing talks to TBC at startup: a missing bridge is reported per tool call, so the server may start before TBC.
  watch_tbc() looks at the session files (or bridge 0.2.0's info file) every 2 s; once every TBC it has seen is gone,
  it ends the process (os._exit), so no orphaned server is left behind (tests/test_watchdog.py).

ADDING A TOOL
  1. Write a handler t_<name>(a) returning a JSON-able value (dict, list or str); `a` is the tool's arguments
     dict. Raise BridgeError (TBC side) or K.KnowledgeError (knowledge side) with a message meant for the AI.
     A dict result may carry "_image_path" (a PNG path) to attach an image (see t_view's screenshot).
  2. If the tool drives TBC's UI, reuse the safety helpers instead of raw calls: check_license,
     check_known_danger, wait_idle and pace_command before launching a command, ui_after after pressing a button,
     safe_dismiss for popups.
  3. Add a (name, description, obj({...}, required), handler, annotations) tuple to TOOLS. A plain bridge
     pass-through can be a lambda: call_bridge("<method>", a). A brand-new bridge method also needs an h_<method>
     in tbc_macro/TbcMcpBridge.py (installed into TBC by install_macro.ps1); new code in mcp_server/ipy/ does not.
  4. Add the tool to README > Tool catalog.

Environment variables (all optional):
  TBC_MCP_INFO      path of bridge 0.2.0's info file (default %TEMP%\\tbc_mcp_bridge.json); for tests with a
                    stand-in bridge: no macro reads this variable, and since 0.3.0 it writes session files instead
  TBC_MCP_PORT      override port      (with TBC_MCP_TOKEN)
  TBC_MCP_TOKEN     override token
  TBC_MCP_TIMEOUT   seconds to wait for TBC to answer (default 120)
  TBC_SDK_DOCS      folder with the SDK *.xml docs (default C:\\Program Files (x86)\\Trimble\\Macros SDK)
  TBC_MCP_ALLOW_PYTHON  set to 0 to hide the execute_python tool and refuse saving scripts (tbc_script action=save);
                    scripts that are already saved still run
  TBC_MCP_EXIT_WITH_TBC set to 0 to keep running after TBC closes (default: exit when TBC exits/crashes)
  PROJECT_KNOWLEDGE_DIR the suite's shared folder: project databases, practices.json and (by default) TBC's learned
                    know-how in its tbc\\ folder (default Documents\\Project Knowledge; CIVIL3D_KNOWLEDGE_DIR, the
                    earlier name, still works)
Also read further down in this file:
  TBC_MCP_IDLE_TIMEOUT  longest wait for Compute Project in wait_idle, seconds (default 900)
  TBC_MCP_COMMAND_GAP   minimum seconds between command launches in pace_command (default 2.5)
  TBC_MCP_USER_DIR      private per-user folder for license profiles (default %LOCALAPPDATA%\\TBC-MCP)
Read by the sibling modules: TBC_MCP_KNOWLEDGE_DIR (knowledge.py: the folder for learned know-how, default
<shared>\\tbc), TBC_HELP_DIR (tbc_help.py).
"""
import glob
import itertools
import json
import os
import queue
import re
import socket
import sys
import tempfile
import threading
import time
import xml.etree.ElementTree as ET

# The MCP client starts this file as a script (mcp_config_example.json: py -3.12 ...\tbc_mcp_server.py), not as a package, so
# put its own folder on sys.path to import the sibling modules knowledge.py, projects.py, practices.py, tbc_help.py.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import knowledge as K  # noqa: E402
import projects as P  # noqa: E402
import practices as PR  # noqa: E402
import tbc_help as HELP  # noqa: E402
import sessions as SESS  # noqa: E402
import answers as A  # noqa: E402

# ---------------------------------------------------------------------------
# Configuration (read once at startup; see the module docstring for the variables)
# ---------------------------------------------------------------------------
# IronPython helper modules sent into TBC by run_ipy() (command_ui.py, view.py, license.py, import_export.py)
IPY_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ipy")

# Reported to the client in the initialize answer (serverInfo)
SERVER_NAME = "tbc-mcp"
SERVER_VERSION = "0.6.3"
# The bridge macro this server was written with; an older one is told to be updated (bridge_status, advice)
BRIDGE_EXPECTED = "0.3.1"
# MCP protocol revisions this server answers with; the first is used when the client asks for one not listed
# (2025-11-25 is the newest, as in the MCP SDK Civil 3D MCP uses; nothing used here differs between them)
SUPPORTED_PROTOCOLS = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"]

# Bridge 0.2.0's single info file (bridge 0.3.0 writes per-window session files instead, see sessions.py); only
# read when no session file exists, so this server still works with an old macro until it is reinstalled
INFO_FILE = SESS.legacy_info_file()
# Default socket read timeout for a bridge answer, seconds. Long, because TBC can be slow or busy; a few
# callers pass shorter timeouts for quick checks.
TIMEOUT = float(os.environ.get("TBC_MCP_TIMEOUT", "120"))
# Macros SDK XML docs indexed by search_docs (README: they describe an older SDK than TBC 2026)
SDK_DOCS = os.environ.get("TBC_SDK_DOCS") or r"C:\Program Files (x86)\Trimble\Macros SDK"
# execute_python is only added to TOOLS when this is true (TBC_MCP_ALLOW_PYTHON=0 hides it)
ALLOW_PYTHON = os.environ.get("TBC_MCP_ALLOW_PYTHON", "1") != "0"
# Start the watch_tbc() watchdog thread in main() (TBC_MCP_EXIT_WITH_TBC=0 keeps the server alive after TBC exits)
EXIT_WITH_TBC = os.environ.get("TBC_MCP_EXIT_WITH_TBC", "1") != "0"


def log(*a):
    """Write a diagnostic line to stderr, prefixed with [tbc-mcp].

    stdout is reserved for MCP JSON-RPC messages (see send()), so anything human-readable must go to stderr,
    which MCP clients show in their server logs. flush=True so lines appear immediately.
    """
    print("[tbc-mcp]", *a, file=sys.stderr, flush=True)


# ---------------------------------------------------------------------------
# Bridge client
# ---------------------------------------------------------------------------
class BridgeError(Exception):
    """Any failure on the TBC side, with a message written for the AI (and user) to read.

    Raised for: bridge not running / not reachable / timed out, an error inside TBC (the bridge's error text plus
    its IronPython traceback), and every refusal of the safety layer (not licensed, CONFIRM NEEDED, popups already
    open, field-order guard, import-record delete, screenshot covered by another window ...). handle() turns it
    into an MCP result with isError=true and the message as text, so the AI can react instead of crashing.

    code: a TBC.* error code (TBC.PERMISSION_DENIED, TBC.SESSION_REQUIRED, TBC.TIMEOUT ...); None lets handle()
          infer one from the message (infer_code). outcome: not_started (this request) / failed / unknown (the whole
          call) when the raiser knows better than the per-call record (answers.outcome_of).
    """
    def __init__(self, message, code=None, outcome=None):
        Exception.__init__(self, message)
        self.code = code
        self.outcome = outcome


def infer_code(msg):
    """A TBC.* code for a BridgeError raised without one, from its message (the safety layer's refusals)."""
    m = (msg or "").lower()
    if m.startswith("timed out"):
        return "TBC.TIMEOUT"
    if "not licensed" in m:
        return "TBC.NOT_LICENSED"
    if "confirm needed" in m or "confirm=true" in m:
        return "TBC.CONFIRM_NEEDED"
    if "no tbc command" in m or "not found" in m or "no such" in m:
        return "TBC.OBJECT_NOT_FOUND"
    if "refus" in m or "first close" in m or "is open" in m or "popup" in m:
        return "TBC.REFUSED"
    return "TBC.ERROR"


# Request ids for the bridge protocol; the bridge echoes them back (each call uses its own connection, so they
# only help when reading logs)
_ids = itertools.count(1)


def pid_alive(pid):
    """True if a process with this pid is running (Windows; falls back to True elsewhere).

    pid: int (or numeric string) from the bridge info file; falsy -> False.
    Used by bridge_endpoint() to spot an info file left behind by a crashed TBC, and by watch_tbc() to notice
    TBC exiting. Queries kernel32 directly through ctypes (standard library only).
    """
    if not pid:
        return False
    if os.name != "nt":
        return True
    import ctypes
    k32 = ctypes.windll.kernel32
    h = k32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        # No handle: either there is no such process, or it exists but we may not open it (e.g. it runs elevated)
        return ctypes.GetLastError() == 5  # access denied => exists
    try:
        code = ctypes.c_ulong()
        # A handle can still be opened for a process that has exited but whose handle is held elsewhere, so also
        # require the exit code to be STILL_ACTIVE
        return bool(k32.GetExitCodeProcess(h, ctypes.byref(code))) and code.value == 259  # STILL_ACTIVE
    finally:
        k32.CloseHandle(h)


def read_info():
    """The session in use as {"pid", "port", "version", "sessionNumber"}, or None when there is none to use.

    Never raises: no session, several without a choice, or a crashed TBC are simply None. Used where an absent
    bridge is normal (native_dialogs and view_covered_by_other_app only need TBC's pid); call_bridge() resolves the
    session itself because it must report WHY it could not connect.
    """
    try:
        s = SESS.resolve(pid_alive)
    except SESS.SessionProblem:
        return None
    return {"pid": s.get("processId"), "port": s.get("port"), "version": s.get("bridgeVersion"),
            "sessionNumber": s.get("sessionNumber")}


def bridge_endpoint():
    """The session the next request goes to (sessions.resolve): {"port", "key", "grant", "sessionNumber",
    "bridgeVersion", "legacy"?}. Raises BridgeError with the session problem's code and its message for the AI.

    Order: TBC_MCP_PORT + TBC_MCP_TOKEN (manual), the session chosen with tbc_session action=use, the only running
    session, else bridge 0.2.0's %TEMP% info file (a stale one, from a crashed TBC, is removed). Called on every
    call_bridge(), so a bridge restarted with a new port and key is found without restarting this server.
    Side effect: the key is registered with P.add_private so it can never be written into a shared project note.
    """
    try:
        s = SESS.resolve(pid_alive)
    except SESS.SessionProblem as ex:
        raise BridgeError(str(ex), code=ex.code, outcome="not_started")
    if s.get("key"):
        P.add_private(s["key"], "the bridge's session key")  # never into shared facts or practices
    return s


def version_tuple(v):
    """'0.3.0' -> (0, 3, 0); anything unreadable -> (0,)."""
    try:
        return tuple(int(x) for x in str(v).split(".")[:3])
    except (TypeError, ValueError):
        return (0,)


# Bridge versions of manual connections (TBC_MCP_PORT + TBC_MCP_TOKEN), by key: no session file says them
_manual_versions = {}


def bridge_version(s):
    """The bridge version of session `s` (bridge_endpoint) as text. A manual connection has no session file to say
    it, so its bridge is asked once (ping). None when it can't be told."""
    if s.get("bridgeVersion") or not s.get("manual"):
        return s.get("bridgeVersion")
    if s["key"] not in _manual_versions:
        _manual_versions[s["key"]] = (call_bridge("ping", timeout=10) or {}).get("bridge_version")
    return _manual_versions[s["key"]]


# Bridge methods that change the project (or start a TBC command): the bridge checks them against the AI
# permission level set on the ribbon (Edit or higher); every other method only reads
WRITE_METHODS = {"create_points", "create_linestring", "create_layer", "set_properties", "save_project",
                 "run_command", "delete_entities"}


def bridge_intent(method, params):
    """What a request does, as the bridge's AI permission check sees it: read, query (code that is always rolled
    back), edit (a change through a dedicated tool or a TBC command) or code (Python that may change the project)."""
    if method == "execute_python":
        return (params or {}).get("intent") or "code"
    return "edit" if method in WRITE_METHODS else "read"


# Error replies of bridge 0.2.0 (no codes) -> the codes bridge 0.3.0 sends
_LEGACY_ERRORS = (("invalid token", "TBC.AUTH_REQUIRED"), ("unknown method", "TBC.METHOD_NOT_FOUND"))


def call_bridge(method, params=None, timeout=None, counts=True):
    """Send one request to the bridge macro inside TBC and return its "result".

    method:  name of a bridge handler (h_<method> in tbc_macro/TbcMcpBridge.py), e.g. "ping", "project_info",
             "list_entities", "set_selection", "run_command", "execute_python".
    params:  dict passed to the handler (default {}). execute_python's "intent" (read / query / edit / code) tells
             the bridge what the code does; without one it counts as code that may change the project.
    timeout: seconds to wait for the answer (default TIMEOUT = TBC_MCP_TIMEOUT, 120 s). The connect itself
             always gets a short 5 s (the bridge is on this machine's loopback address).
    counts:  False for a request that only asks whether an edit is allowed (native_gate): it changes nothing, so it
             doesn't count for the call's outcome.
    Returns the handler's JSON-converted result (execute_python returns {"stdout": ..., "result": ...};
    run_command returns {"queued": true} immediately because the bridge runs commands fire-and-forget).
    Raises BridgeError with a code: no session (TBC.NOT_RUNNING, TBC.SESSION_REQUIRED, TBC.UNAVAILABLE), connection
    refused (TBC.CONNECTION_FAILED), timeout (TBC.TIMEOUT: TBC busy or a modal dialog blocking its UI thread), a
    refusal by the bridge (TBC.AUTH_REQUIRED, TBC.PASSWORD_REQUIRED, TBC.PERMISSION_DENIED, TBC.PAUSED ...), or an
    error inside TBC (TBC.ERROR, with the IronPython traceback).
    Envelope (one JSON line): {"id", "auth": <session key>, "token": <the same key, for bridge 0.2.0>,
    "grant"?: <from tbc_session action=unlock>, "method", "params"}.
    Side effects: whatever the bridge method does in TBC. Inside TBC the work runs on the UI thread at
    Dispatcher Background priority, so this call waits until TBC's UI thread is free. A request that can change
    the project is recorded (answers.track_write) once it is sent, and taken off again when the bridge refused it,
    for the outcome of a failed tool call.
    """
    s = bridge_endpoint()
    params = dict(params or {})
    writes = counts and bridge_intent(method, params) in ("edit", "code")
    if params.get("rollback") and version_tuple(bridge_version(s)) < (0, 3, 0):
        # bridge 0.2.0 can't roll a query back: run it without a transaction, as read scripts always ran there
        params.pop("rollback")
        params["transaction"] = False
    rid = "%s.%d" % (A.request_id() or "tbc", next(_ids))
    req = {"id": rid, "auth": s["key"], "token": s["key"], "method": method, "params": params}
    if s.get("grant"):
        req["grant"] = s["grant"]
    port = s["port"]
    sent = False
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
            sock.settimeout(timeout or TIMEOUT)
            # Protocol: exactly one JSON object per line in each direction (the bridge reads with ReadLine)
            sock.sendall((json.dumps(req) + "\n").encode("utf-8"))
            sent = True
            if writes:
                A.track_write(rid)
            buf = b""
            # Answers can be large (panel states, entity lists): read until the terminating newline
            while not buf.endswith(b"\n"):
                chunk = sock.recv(65536)
                if not chunk:
                    break
                buf += chunk
    except ConnectionRefusedError:
        # A session file was found (and its pid is alive) but nothing listens on that port any more
        raise BridgeError("TBC bridge not reachable on port %d. Is TBC open and its AI connection on? (It stops "
                          "when TBC closes.)" % port, code="TBC.CONNECTION_FAILED", outcome="not_started")
    except socket.timeout:
        # NOTE: tbc_busy() recognises this message by its "Timed out" prefix and treats it as "TBC is busy"
        raise BridgeError("Timed out waiting for TBC (it may be busy or showing a dialog).", code="TBC.TIMEOUT",
                          outcome="unknown" if sent and writes else "not_started")
    except OSError as ex:
        raise BridgeError("Connection to TBC broke: %s" % ex, code="TBC.CONNECTION_LOST",
                          outcome="unknown" if sent and writes else "not_started")
    if not buf:
        raise BridgeError("Bridge closed the connection without answering.", code="TBC.CONNECTION_LOST",
                          outcome="unknown" if writes else "not_started")
    try:
        resp = json.loads(buf.decode("utf-8-sig"))
    except ValueError:
        # Cut off half-way (TBC closed while answering): the request itself may well have run
        raise BridgeError("The connection to TBC broke in the middle of its answer.", code="TBC.CONNECTION_LOST",
                          outcome="unknown" if writes else "not_started")
    if not resp.get("ok"):
        # Errors raised inside TBC come back with the IronPython traceback: pass it on, the AI needs it to fix
        # its execute_python code
        msg = resp.get("error", "unknown error")
        code = resp.get("code")
        if not code:
            code = next((c for t, c in _LEGACY_ERRORS if msg.startswith(t)), "TBC.ERROR")
        if code == "TBC.PASSWORD_REQUIRED":
            SESS.forget_grant(s["key"])
        if code == "TBC.AUTH_REQUIRED" and s.get("legacy"):
            msg += (" (the bridge's token changed: it was probably restarted. Try again; if it keeps happening, turn "
                    "the AI connection off and on in TBC.)")
        if resp.get("traceback"):
            msg += "\n\nTraceback (inside TBC):\n" + resp["traceback"]
        if code in A.NOT_STARTED_CODES:
            A.untrack_write(rid)  # refused before it ran
        raise BridgeError(msg, code=code,
                          outcome="not_started" if code in A.NOT_STARTED_CODES else None)
    return resp.get("result")


# What each inside-TBC module action does, for the bridge's AI permission check (bridge_intent). Anything not
# listed counts as "edit" (it presses buttons, fills fields or changes the project through a panel).
IPY_READ_ACTIONS = {
    "command_ui": {"license", "state", "grid_read", "grid_cell_point", "forms"},
    "view": {"info", "screen_rect", "screenshot", "set_extents"},
    "license": {"fingerprint", "profile"},
    "import_export": {"export_formats", "import_state"},
    "api": {"search", "type"},
}


def run_ipy(module, action, args, transaction=False, intent=None):
    """Run one of the IronPython helper modules in mcp_server/ipy inside TBC.
    Loaded fresh on every call, so editing them needs no macro reinstall.

    module:      file name without .py in mcp_server/ipy: "command_ui" (panel engine: state, fill, click, close,
                 license, close_dialog, grid_*), "view" (info, screenshot, set_extents, screen_rect), "license"
                 (fingerprint, profile), "import_export" (import_*, export_*) or "api" (live API lookup).
    action:      name of the function in that module's dispatch table (its last line maps ACTION -> function).
    args:        dict handed to that function as ARGS (JSON round-trip, so only JSON-able values).
    transaction: passed on to execute_python. False (default) runs the module outside an MCP undo transaction;
                 every caller in this file uses the default.
    intent:      read or edit for the bridge's AI permission check; default from IPY_READ_ACTIONS.
    Returns the module's `result` (the value of `result` inside execute_python's answer).
    Raises BridgeError like call_bridge (errors inside the module come back with their IronPython traceback).
    How it works: prepends `ACTION = '<action>'` and `ARGS = json.loads('<args>')` to the module's source and
    sends the whole text through the bridge's execute_python, which runs it with the bridge's globals (prj,
    TrimbleOffice, bridge, ...). ARGS travels as a JSON string inside a Python string literal (%r) and is parsed
    again inside TBC, so nested dicts and lists arrive intact. Every call re-reads the file from disk.
    """
    with open(os.path.join(IPY_DIR, module + ".py"), "r", encoding="utf-8-sig") as f:  # tolerate a BOM
        src = f.read()
    code = "ACTION = %r\nimport json as _j\nARGS = _j.loads(%r)\n" % (action, json.dumps(args or {})) + src
    if intent is None:
        intent = "read" if action in IPY_READ_ACTIONS.get(module, ()) else "edit"
    return call_bridge("execute_python", {"code": code, "transaction": transaction, "intent": intent}).get("result")


# ---------------------------------------------------------------------------
# Command panel automation
# ---------------------------------------------------------------------------
# This section is the safety layer between the AI and TBC's user interface (README > Built-in safety and the
# working_safely_in_tbc skill): license check before a command opens, refusal of commands recorded as dangerous,
# pacing between command launches, waiting while TBC computes, careful popup handling, and the handlers of the
# panel tools (run_command, command_ui_*, ui_grid, tbc_dialogs, tbc_view).
#
# Dialog dicts used throughout (built by dialogs_snapshot / native_dialogs):
#   TBC dialog (WinForms or WPF): {"index": n, "title", "type": .NET type name, "wpf"?: True, "message", "fields",
#                                  "buttons": [text or id, ...]}
#   standard Windows dialog:      {"native": True, "hwnd", "title", "message", "buttons"}

# The only buttons ever pressed automatically: they back out of a popup (README: "Only Cancel, Close or No are
# ever pressed automatically"). Compared lower-cased against the button text. The one exception is the OK of the
# information popups listed in KNOWN_OK_POPUPS (below safe_dismiss). In order of preference: with several of them on one
# popup the first in this list is pressed ("Save changes?" Yes / No / Cancel: No would throw the changes away).
SAFE_BUTTONS = ("cancel", "close", "abort", "no")
# Substrings of a popup's title + message that mark it as a license/subscription popup ("licens" matches license,
# licensed, licensing). Licensing is the user's business: such popups are only ever closed with X.
LICENSE_WORDS = ("licens", "subscription", "entitlement", "not authorized", "unauthorized")


def is_license_dialog(d):
    """True if dialog dict d looks like a TBC license / subscription popup (LICENSE_WORDS in title or message).

    Callers never press a button other than X on such a popup (safe_dismiss, ui_after, t_command_ui_open), and
    guard_press refuses a non-backing-out button while one is open unless force=true.
    """
    t = ("%s %s" % (d.get("title") or "", d.get("message") or "")).lower()
    return any(w in t for w in LICENSE_WORDS)


def check_license(key):
    """Silent license check; raises BridgeError instead of letting TBC open its license popups.

    key: TBC command key (e.g. "addpoint", "delete"); the lookup inside TBC is case-insensitive.
    Asks command_ui.license inside TBC, which compares the command's LicenseCodes with Server.CanUseFeature
    without running the command, so TBC never gets the chance to show its license popup.
    Returns {"exists": True, "licensed": True/None, "needs_any_of": [feature codes]} (licensed None = TBC's
    check itself failed: allowed through). Raises BridgeError "No TBC command" for an unknown key and
    "NOT LICENSED" for a command this license lacks.
    Called before every command launch: t_run_command, t_command_ui_open, t_delete_entities.
    """
    r = run_ipy("command_ui", "license", {"keys": [key]}).get(key, {})
    if r.get("exists") is False:
        raise BridgeError("No TBC command with key '%s' (see list_commands)." % key)
    if r.get("licensed") is False:
        raise BridgeError("NOT LICENSED: '%s' needs one of %s, which this TBC license doesn't include. "
                          "Skipped without opening it." % (key, r.get("needs_any_of")))
    return r


# Substrings of a popup's title + message that mark a TBC progress window ("comput" matches Compute Project /
# Computing the project, "recalculat" matches recalculate / recalculating)
BUSY_WORDS = ("comput", "processing", "progress", "please wait", "loading", "calculating", "recalculat", "importing",
              "exporting", "saving", "opening", "creating", "reading", "writing")
# TBC's progress window classes (.NET type names without namespace and generic suffix), whatever text they show
BUSY_TYPES = ("ProgressForm", "ProgressFormAsync", "ProgressModalDialog", "ProgressDialog")
# TBC error popups are appended here (memory/tbc_errors.log in the learned know-how folder K.USER_ROOT, never in the
# repository) so they can be investigated later.
ERROR_LOG = os.path.join(K.USER_ROOT, "memory", "tbc_errors.log")


def is_busy_dialog(d):
    """TBC progress windows (e.g. 'Compute Project' / 'Computing the project' with only a Cancel button).
    These must never be dismissed - pressing Cancel aborts the computation.

    d: dialog dict. True when the window has no buttons or only Cancel and BUSY_WORDS appear in title + message (so an
    ordinary question that merely mentions "processing" next to Yes/No is not mistaken for one), or when it is one
    of TBC's progress window classes (BUSY_TYPES) and offers nothing that answers it (OK, Close, Yes, No).
    Used by tbc_busy (to wait), safe_dismiss, guard_press and t_import (to leave such windows alone).
    """
    t = ("%s %s" % (d.get("title") or "", d.get("message") or "")).lower()
    btns = [b.strip().lower() for b in d.get("buttons") or [] if b]
    if str(d.get("type") or "").split("[")[0].split("`")[0].rsplit(".", 1)[-1] in BUSY_TYPES:
        return not any(b in ("ok", "close", "yes", "no") for b in btns)
    return any(w in t for w in BUSY_WORDS) and (not btns or btns == ["cancel"])


def waiting_popups(dialogs):
    """The popups among `dialogs` that wait for an answer. While a progress window is up, a WPF window beside it doesn't
    count (it may be an ordinary tool window: TBC doesn't say which WPF windows are modal), but a modal WinForms popup
    or a standard Windows dialog does: TBC asks something in the middle of its work and goes on only once answered."""
    busy = any(is_busy_dialog(d) for d in dialogs)
    return [d for d in dialogs if not is_busy_dialog(d) and not (busy and d.get("wpf"))]


# The buttons a TBC error report can have besides its "<<" / ">>" details toggle (lower case). A dialog with any other
# button (Cancel, "<", X ...) is a working dialog, whatever arrows it has.
ERROR_REPORT_BUTTONS = frozenset(("<<", ">>", "ok", "close", "details", "copy", "continue", "quit"))


def is_error_dialog(d):
    """True if dialog dict d looks like a TBC error report / crash popup.

    Signs: a "<<" or ">>" button beside nothing but the buttons an error report has (TBC's error-report window is
    "<<" and OK; the working_safely_in_tbc skill: "TBC error-report popups (buttons << / OK)"), exception wording
    ("exception", "unexpected error", "has stopped", .NET's "object reference not set ..."), or a window titled
    exactly "Error". Such popups are logged with log_tbc_error; ui_after then tells the AI to stop and tell the user.

    A "<<" button alone is not enough: Line Style Manager and Symbol Manager are ordinary dialogs with Cancel, OK,
    "<<", "<" and X (copy a style from a source file), and were logged as TBC errors, which stopped the work.
    """
    t = ("%s %s" % (d.get("title") or "", d.get("message") or "")).lower()
    btns = [b.strip().lower() for b in d.get("buttons") or [] if b and b.strip()]
    arrows = ("<<" in btns or ">>" in btns) and all(b in ERROR_REPORT_BUTTONS for b in btns)
    return (arrows or "exception" in t or "unexpected error" in t or "has stopped" in t
            or "object reference not set" in t or (d.get("title") or "").strip().lower() == "error")


def log_tbc_error(d, context=""):
    """Append a TBC error popup (title + message) to ERROR_LOG with a timestamp.

    d: dialog dict; context: short tag saying where it was seen ("safe_dismiss", "after button press",
    "tbc_import"). Side effect: creates the memory folder if needed and writes to the local log file. TBC is not
    touched.
    """
    os.makedirs(os.path.dirname(ERROR_LOG), exist_ok=True)
    with open(ERROR_LOG, "a", encoding="utf-8") as f:
        f.write("%s  [%s] %s\n%s\n\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), context, d.get("title"), d.get("message")))


def tbc_busy():
    """True while TBC is computing (project calculate loop or a progress window is up).

    Checks, in this order: a popup that waits for an answer (waiting_popups) -> NOT busy; a progress window
    (is_busy_dialog) -> busy; then the project's InCalculateLoop flag ("calculating" in the UI state). A popup that
    waits for an answer can be shown from inside the calculate loop (e.g. "Projection Definition" after the first grid point
    in a new project): InCalculateLoop then stays True until someone answers it, so counting it as busy would
    make wait_idle wait out its whole timeout in front of a popup that only needs a click. Callers deal with
    popups themselves (ui_after reports them, command_ui_open refuses, safe_dismiss closes them).
    A bridge timeout also counts as busy, because the bridge can only answer when TBC's UI thread is free.
    Other BridgeErrors (e.g. bridge not running) propagate.
    Read-only: one small bridge call, plus one per open popup; nothing is changed in TBC.
    """
    try:
        st = ui_state(include_text=False)
        ds = dialogs_snapshot(st)
        if waiting_popups(ds):
            return False  # TBC is waiting for an answer, not computing (see above)
        if ds:
            return True
        if "calculating" in st:
            return bool(st["calculating"])
        # 60 s instead of the 120 s default: a slower answer is treated as "busy" and asked again by wait_idle
        return bool(call_bridge("execute_python", {"code": "result = bool(prj.InCalculateLoop) if prj is not None else False",
                                                   "transaction": False, "intent": "read"}, timeout=60).get("result"))
    except BridgeError as ex:
        if "Timed out" in str(ex):  # the message call_bridge raises on socket.timeout
            return True  # UI thread busy
        raise


def wait_idle(timeout=None, settle=1.5):
    """Block until TBC has finished computing (user preference: wait for Compute Project before anything else).

    timeout: longest total wait in seconds (default TBC_MCP_IDLE_TIMEOUT, 900 s = 15 min; 0/None = default).
    settle:  once TBC HAS been busy during this call, it must stay idle this long (1.5 s) before returning, so a
             computation that starts again right after a progress window closes is not missed. If TBC was idle
             from the first check, the call returns at once.
    Returns the seconds spent (rounded to 0.1); 0.0 means TBC was already idle, and callers use a truthy value
    to report "waited_for_compute_s".
    Raises BridgeError when TBC is still busy after `timeout` (the user decides whether to wait longer), or any
    BridgeError from tbc_busy (e.g. bridge not running).
    Never presses anything: progress windows are waited out, never cancelled (working_safely_in_tbc rule 4).
    Called before every command action and after every button press (via ui_after); also the tbc_wait_idle tool.
    """
    timeout = float(timeout or os.environ.get("TBC_MCP_IDLE_TIMEOUT", "900"))
    t0 = time.time()
    idle_since = None
    waited = False
    while time.time() - t0 < timeout:
        if tbc_busy():
            waited = True
            idle_since = None
            time.sleep(1.0)  # poll once a second while busy; each check is several bridge calls on TBC's UI thread
            continue
        if idle_since is None:
            idle_since = time.time()
        if time.time() - idle_since >= (settle if waited else 0):
            return round(time.time() - t0, 1)
        time.sleep(0.5)
    raise BridgeError("TBC is still computing after %d s; waiting longer is up to the user." % timeout, code="TBC.BUSY")


def refuse_open_popups():
    """Raise when a popup is open: a command started behind one doesn't do what it should, and the popup's question
    is still unanswered. Called right before a command is started (t_command_ui_open, t_run_command, t_delete_entities)."""
    ds = dialogs_snapshot()
    if ds:
        raise BridgeError("Popups are already open in TBC; deal with them first (tbc_dialogs): %s"
                          % [(x.get("title"), x.get("buttons")) for x in ds], code="TBC.REFUSED")


def guard_press(button, scope=None, native=False, force=False):
    """Refuse a press inside a popup that must not be made: any button of a progress window (its Cancel aborts what TBC
    is doing) and, unless force=true, a button other than Cancel/Close/Abort/No while a license popup is open.

    button: text as given by the AI; scope: "dialog:<i>" (presses in a panel or pane are not checked); native: the
    button is one of a standard Windows dialog. Used by command_ui_click, command_ui_fill, ui_grid and tbc_dialogs, so
    every way to press a button in a popup has the same guard. Read-only.
    """
    scope = str(scope or "")
    if not native and not scope.startswith("dialog"):
        return
    b = str(button or "").replace("&", "").strip().lower()
    ds = dialogs_snapshot()
    if native:
        target = [d for d in ds if d.get("native") and b in [x.strip().lower() for x in d.get("buttons") or []]]
    else:
        i = int(scope.split(":")[1]) if ":" in scope else 0
        target = [d for d in ds if not d.get("native") and d.get("index") == i]
    for d in target:
        if is_busy_dialog(d):
            raise BridgeError("Refusing to press '%s' on TBC's progress window (%s): it would abort what TBC is doing. "
                              "Wait with tbc_wait_idle; stopping it is up to the user." % (button, d.get("title")),
                              code="TBC.REFUSED")
    if force or b in SAFE_BUTTONS:
        return
    # Conservative: refused if ANY open popup is a license popup, not only the one being clicked
    lic = [x for x in ds if is_license_dialog(x)]
    if lic:
        raise BridgeError("Refusing to press '%s' on a license popup (%s). Use tbc_dialogs action=dismiss to back out; "
                          "only the user should change licensing." % (button or "", lic[0].get("title")), code="TBC.REFUSED")


def safe_dismiss(dialogs=None):
    """Dismiss popups WITHOUT ever pressing an unknown button: only Cancel, else Close, Abort or No (SAFE_BUTTONS, in
    that order), otherwise close the window like its X button. License popups are always closed with X. Progress windows are never touched
    (we wait for them instead). Error reports are logged before closing. Single pass, never loops.
    The one exception: information popups listed in KNOWN_OK_POPUPS (OK is their only button) get their OK.

    dialogs: list of dialog dicts to handle. None = wait_idle() first, then every popup currently open
             (dialogs_snapshot). Callers that already have a list (ui_after, t_command_ui_open, t_create_points)
             pass just the popups they want gone.
    Returns a list of action dicts, one per dialog ({"dialog": title, "action": "pressed Cancel" | "closed with X"
    | "left alone ..." | "failed: ...", "license": bool}), plus a final {"still_open": [...], "note": ...} entry
    when popups remain after one pass.
    Side effects: presses a safe button or closes windows in TBC (WinForms/WPF via command_ui, standard Windows
    dialogs via native_dialogs), writes error popups to ERROR_LOG, sleeps 1 s before re-checking.
    One pass only: whatever is still open afterwards is reported for the user to close, never retried.
    """
    if dialogs is None:
        wait_idle()
        dialogs = dialogs_snapshot()
    # Popups that only inform and offer nothing but OK (KNOWN_OK_POPUPS) are answered with their OK, as TBC means
    # them to be; closing them with X would leave TBC's own follow-up step undecided
    actions = answer_known_popups([d for d in dialogs if is_known_ok_popup(d)])
    dialogs = [d for d in dialogs if not is_known_ok_popup(d)]
    # Highest index first: closing a popup renumbers the ones after it, so working backwards keeps every index in
    # this snapshot pointing at the popup it was read from (native dialogs are addressed by hwnd and keep their place)
    for d in sorted(dialogs, key=lambda x: -x.get("index", -1) if not x.get("native") else 1):
        if is_busy_dialog(d):
            # Pressing Cancel on a progress window would abort TBC's computation
            actions.append({"dialog": d.get("title"), "action": "left alone (TBC is computing)"})
            continue
        if is_error_dialog(d):
            # Log first (the text is gone once the window closes); the dialog is then closed like any other below
            log_tbc_error(d, "safe_dismiss")
            actions.append({"dialog": d.get("title"), "action": "TBC ERROR logged to %s" % ERROR_LOG, "error": d.get("message")})
        lic = is_license_dialog(d)
        safe = sorted([b for b in d.get("buttons") or [] if b and b.strip().lower() in SAFE_BUTTONS],
                      key=lambda b: SAFE_BUTTONS.index(b.strip().lower()))
        try:
            if safe and not lic:
                if d.get("native"):
                    native_dialogs(click=safe[0], hwnd=d["hwnd"])
                else:
                    run_ipy("command_ui", "click", {"button": safe[0], "scope": "dialog:%d" % d["index"]})
                actions.append({"dialog": d.get("title"), "action": "pressed " + safe[0], "license": lic})
            else:
                # No backing-out button, or a license popup (always X, whatever buttons it has): close the window
                # as its title-bar X would (WM_CLOSE / Form.Close), pressing nothing
                if d.get("native"):
                    native_dialogs(close_hwnd=d["hwnd"])
                else:
                    run_ipy("command_ui", "close_dialog", {"index": d["index"]})
                actions.append({"dialog": d.get("title"), "action": "closed with X", "license": lic})
        except BridgeError as ex:
            actions.append({"dialog": d.get("title"), "action": "failed: %s" % ex})
    if actions:
        # Buttons are pressed and windows closed asynchronously inside TBC: give them a second, then look again
        time.sleep(1.0)
        left = [x for x in dialogs_snapshot() if not is_busy_dialog(x)]
        if left:
            actions.append({"still_open": [x.get("title") for x in left],
                            "note": "Stopped after one pass; ask the user to close these."})
    return actions


# Popups TBC shows only to inform, with OK as their only button, which the server answers with OK by itself:
# (exact title, lower-case substring of the message). Add one only after checking on a live TBC that OK merely
# accepts what the popup says and writes no file.
KNOWN_OK_POPUPS = [
    # Shown from inside the recalculation after the first grid coordinate goes into a project whose projection has
    # no false origin yet (e.g. a new, blank project). It sits inside the request that made the point (the bridge
    # never answers until it is closed) and keeps TBC in its calculate loop. OK accepts TBC's own update of the
    # projection's false origin from that point (a project setting in memory); nothing is saved. Checked on
    # TBC 2026.10 (WinForms ScaleOnlyForm, read-only False easting / False northing boxes, one OK button).
    ("Projection Definition", "will be automatically updated using grid point"),
]


def is_known_ok_popup(d):
    """True for a TBC popup listed in KNOWN_OK_POPUPS (same title, message contains the text) whose only button
    is OK. Standard Windows dialogs (native) never match."""
    if d.get("native"):
        return False
    btns = [b.strip().lower() for b in d.get("buttons") or [] if b]
    msg = (d.get("message") or "").lower()
    return btns == ["ok"] and any((d.get("title") or "").strip() == t and m in msg for t, m in KNOWN_OK_POPUPS)


def answer_known_popups(dialogs):
    """Press OK on each popup of `dialogs` that is_known_ok_popup, highest index first (pressing one renumbers the
    ones after it). Returns [{"dialog", "action", "message"}] for the AI to pass on; failures are listed, not raised.
    Changes TBC: whatever OK does on those popups (see KNOWN_OK_POPUPS: accepts, never saves)."""
    done = []
    for d in sorted([x for x in dialogs if is_known_ok_popup(x)], key=lambda x: -x.get("index", 0)):
        try:
            run_ipy("command_ui", "click", {"button": "OK", "scope": "dialog:%d" % d["index"]})
            done.append({"dialog": d.get("title"), "action": "pressed OK (an information popup; nothing was saved)",
                         "message": d.get("message")})
        except BridgeError as ex:
            done.append({"dialog": d.get("title"), "action": "failed: %s" % ex})
    return done


def call_bridge_watched(method, params=None, timeout=None, first_wait=2.0, poll=1.0):
    """call_bridge for requests that change the project (create points or lines, set properties, run code), which
    makes TBC recalculate - and a recalculation can open a popup that waits for an answer INSIDE this request, so
    the bridge would never answer and the call would only end with the 120 s timeout, leaving the popup open.

    The request runs on a helper thread; after `first_wait` seconds (most requests are done by then) the popups
    are checked every `poll` seconds while it is still waiting (the bridge serves those checks while TBC shows a
    modal popup; otherwise they simply queue behind the request). KNOWN_OK_POPUPS are answered with OK and the
    request then finishes normally; its result gets "popups_answered". Any other popup is not answered: a
    BridgeError names it, so the AI reads it with tbc_dialogs and answers it (or asks the user) - the change may
    already be made, which the message says (outcome unknown). Errors of the request itself are raised as call_bridge
    raises them.
    """
    box = {}
    call = A.current_call()

    def work():
        """The request itself, on the helper thread; its result or exception goes into `box`."""
        A.join_call(call)  # what is sent from here counts for this tool call's outcome
        try:
            box["result"] = call_bridge(method, params, timeout)
        except Exception as ex:  # handed to the caller's thread below
            box["error"] = ex
    th = threading.Thread(target=work, daemon=True)
    th.start()
    th.join(first_wait)
    answered = []
    while th.is_alive():
        try:
            ds = dialogs_snapshot()
        except BridgeError:
            ds = []  # e.g. this check itself timed out while TBC computes: keep waiting for the request
        if th.is_alive() and ds:
            known = [d for d in ds if is_known_ok_popup(d)]
            if known:
                answered += answer_known_popups(known)
            elif waiting_popups(ds):
                raise BridgeError("TBC opened a popup while doing '%s' and waits for an answer; the change may already "
                                  "be made (check with the read tools afterwards). Read the popup with tbc_dialogs and "
                                  "answer it, or ask the user: %s" % (method, [(d.get("title"), d.get("buttons")) for d in ds]),
                                  code="TBC.BUSY", outcome="unknown")
        th.join(poll)
    if "error" in box:
        raise box["error"]
    r = box.get("result")
    if answered and isinstance(r, dict):
        r["popups_answered"] = answered
    return r


# Minimum seconds between two command launches (README "Paced launches": at least 2.5 s). TBC_MCP_COMMAND_GAP.
COMMAND_GAP = float(os.environ.get("TBC_MCP_COMMAND_GAP", "2.5"))
# Time of the last command launch; a one-element list so pace_command can update it without `global`
_last_command = [0.0]


def pace_command():
    """TBC is slow to open commands: keep a minimum gap between command launches (user preference).

    Sleeps until COMMAND_GAP seconds have passed since the previous launch from this server, then records now.
    Call it right before call_bridge("run_command", ...). Only paces launches from this server process.
    """
    wait = _last_command[0] + COMMAND_GAP - time.time()
    if wait > 0:
        time.sleep(wait)
    _last_command[0] = time.time()


# Phrases in a lesson about a command that make opening that command need confirm=true. They match the wording
# used in recorded lessons (README "Ask before acting": commands that act immediately or open a web page).
# tbc_memory add warns when a new lesson contains one of these, because it changes how the command behaves.
DANGER_WORDS = ("acts immediately", "opens a trimble web page", "opens the gnss loop closure report", "crashed tbc")


def check_known_danger(key, confirm):
    """Refuse commands the knowledge base marks as acting immediately / opening the browser, unless confirmed.

    key: TBC command key; confirm: the tool's confirm argument (truthy = the user agreed).
    Looks at lessons whose topic is this command key (K.list_lessons(key.lower())) for DANGER_WORDS. Raises
    BridgeError "CONFIRM NEEDED: ..." quoting those lessons so the AI asks the user and calls again with
    confirm=true. Returns None when there is nothing to confirm. Local only: TBC is not touched.
    """
    hits = [l["text"] for l in K.list_lessons(key.lower()) if any(w in l["text"].lower() for w in DANGER_WORDS)]
    if hits and not confirm:
        raise BridgeError("CONFIRM NEEDED: '%s' is recorded as: %s  Ask the user, then call again with confirm=true."
                          % (key, " / ".join(hits)))


def t_run_command(a):
    """Tool run_command: launch a TBC command by key, as the user would from the ribbon.

    a: {"key": str, "args": list (passed to TBC's ExecuteCommand), "confirm": bool}.
    Safety order: license check (no license popup), danger confirm, wait until TBC is idle, no popup open, pace launches.
    Returns the bridge's {"queued": true}: the bridge starts the command asynchronously on TBC's UI thread
    (a command may open a modal dialog that would otherwise block the bridge), so this does NOT wait for the
    command to open or finish. Use command_ui_open when the panel is needed.
    """
    check_license(a["key"])
    check_known_danger(a["key"], a.get("confirm"))
    wait_idle()
    refuse_open_popups()
    pace_command()
    return call_bridge("run_command", {"key": a["key"], "args": a.get("args") or []})


def t_list_commands(a):
    """Tool list_commands: TBC's command list ({"count", "commands": [{"key", "caption", "licensed"}]}).

    a: {"contains": substring of key or caption, "limit": int (default 300)} - passed straight to the bridge.
    Each returned command gets "licensed" (True / False / None) from one live command_ui.license call for all
    returned keys, so the AI can avoid suggesting commands this license lacks. Read-only.
    """
    r = call_bridge("list_commands", a)
    lic = run_ipy("command_ui", "license", {"keys": [c["key"] for c in r.get("commands", [])]})
    for c in r.get("commands", []):
        l = lic.get(c["key"], {})
        c["licensed"] = l.get("licensed")
    return r


def native_gate():
    """Ask the bridge whether the AI may edit now, before the server itself presses something in a standard Windows
    dialog: those presses don't go through the bridge, so without this the AI permission level, Pause and the password
    would not apply to them. A request that does nothing, sent as an edit; the bridge's refusal is raised as it is."""
    call_bridge("execute_python", {"code": "result = True", "transaction": False, "intent": "edit"}, timeout=30, counts=False)


def native_dialogs(click=None, close_hwnd=None, set_file=None, hwnd=None):
    """Standard Windows dialogs (#32770, e.g. MessageBox / file pickers) owned by TBC. Optionally click a button
    or close one (WM_CLOSE, like its X).

    These are not WinForms/WPF windows, so command_ui (which runs inside TBC) does not see them; they are found
    from OUTSIDE TBC with the Win32 API: every visible top-level window of class "#32770" whose process is the
    TBC pid of the session. Listing them makes no bridge call; pressing or typing first asks the bridge whether edits
    are allowed (native_gate) and then counts as a change for the call's outcome.

    Exactly one mode per call (checked in this order):
      set_file=path   type the path into the first open Open/Save dialog's "File name" box and press Open/Save.
                      Returns {"file_set", "pressed", "dialog"}; BridgeError if no such dialog or button.
      close_hwnd=h    post WM_CLOSE to that window (like its X). Returns {"closed": h}.
      click=text      press the first button with that text (case-insensitive, "&" accelerators removed) in any
                      native dialog, or only in the dialog `hwnd` when given. Returns {"clicked", "dialog"};
                      BridgeError listing the open dialogs if none.
      (none)          list them: [{"native": True, "hwnd", "title", "message" (static texts, max 1500 chars),
                      "buttons": [texts]}].
    Returns [] when not on Windows or when the info file has no pid (no bridge).
    Messages are POSTED (PostMessageW), so the call returns before the dialog has reacted.
    """
    if os.name != "nt":
        return []
    info = read_info() or {}
    pid = info.get("pid")
    if not pid:
        return []
    if set_file or close_hwnd or click:
        native_gate()
    import ctypes
    import ctypes.wintypes as W
    u = ctypes.windll.user32

    def txt(h):
        """Window caption / control text of window handle h."""
        n = u.GetWindowTextLengthW(h)
        b = ctypes.create_unicode_buffer(n + 1)
        u.GetWindowTextW(h, b, n + 1)
        return b.value

    def cls(h):
        """Win32 window class name of h ("#32770" = standard dialog box, "Button", "Static", "Edit", ...)."""
        b = ctypes.create_unicode_buffer(256)
        u.GetClassNameW(h, b, 256)
        return b.value

    out = []
    # Signature of EnumWindows / EnumChildWindows callbacks: BOOL CALLBACK(HWND, LPARAM); returning True continues
    proto = ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)

    def top(h, _):
        """EnumWindows callback: collect h into `out` if it is a visible standard dialog of TBC's process."""
        p = W.DWORD()
        u.GetWindowThreadProcessId(h, ctypes.byref(p))
        # Only TBC's own visible standard dialogs; never another application's windows
        if p.value == pid and u.IsWindowVisible(h) and cls(h) == "#32770":
            statics, buttons = [], []

            def kid(k, _2):
                """EnumChildWindows callback: Buttons become the dialog's buttons; Static controls hold a
                MessageBox's text."""
                c = cls(k)
                t = txt(k)
                if c == "Button" and t:
                    buttons.append((k, t.replace("&", "")))  # "&Yes" -> "Yes" (& marks the keyboard accelerator)
                elif c == "Static" and t:
                    statics.append(t)
                return True
            u.EnumChildWindows(h, proto(kid), 0)
            # "_buttons" keeps the (hwnd, text) pairs for clicking; it is removed before the list is returned
            out.append({"native": True, "hwnd": int(h), "title": txt(h), "message": "\n".join(statics)[:1500],
                        "buttons": [b[1] for b in buttons], "_buttons": buttons})
        return True
    u.EnumWindows(proto(top), 0)
    if set_file:
        # standard Open/Save dialog: type the path into the 'File name' edit box (inside a ComboBoxEx32/ComboBox)
        # and press the Open/Save button, like the user
        for d in out:
            edits = []

            def kid2(k, _3):
                """EnumChildWindows callback collecting the File name box: a visible Edit whose parent is a
                ComboBox / ComboBoxEx32, or whose grandparent is a ComboBoxEx32."""
                if cls(k) == "Edit" and u.IsWindowVisible(k):
                    par = u.GetParent(k)
                    if cls(par) in ("ComboBox", "ComboBoxEx32") or cls(u.GetParent(par)) == "ComboBoxEx32":
                        edits.append(k)
                return True
            u.EnumChildWindows(d["hwnd"], proto(kid2), 0)
            if not edits:
                continue  # not a file dialog (e.g. a MessageBox): try the next native dialog
            # Declare the argument types so the path is passed as a wide-string pointer (lParam of WM_SETTEXT).
            # Note: this sets argtypes on the shared user32.SendMessageW for the rest of the process.
            A.track_write("native")
            u.SendMessageW.argtypes = [W.HWND, W.UINT, W.WPARAM, ctypes.c_wchar_p]
            # SendMessage (synchronous) so the text is in the box before the button is clicked
            u.SendMessageW(edits[0], 0x000C, 0, set_file)  # WM_SETTEXT
            for hb, t in d["_buttons"]:
                if t.lower() in ("open", "save", "&open", "&save"):
                    u.PostMessageW(hb, 0x00F5, 0, 0)  # BM_CLICK
                    return {"file_set": set_file, "pressed": t, "dialog": d["title"]}
            raise BridgeError("File dialog '%s' has no Open/Save button: %s" % (d["title"], d["buttons"]))
        raise BridgeError("No standard file dialog is open")
    if close_hwnd:
        # WM_CLOSE is what the title-bar X sends: the dialog closes without any of its buttons being pressed.
        # (close_hwnd is not checked against the list above; callers pass an hwnd taken from it.)
        A.track_write("native")
        u.PostMessageW(close_hwnd, 0x0010, 0, 0)  # WM_CLOSE
        return {"closed": close_hwnd}
    if click:
        # First matching button text in any of TBC's native dialogs (in EnumWindows order)
        for d in out:
            for hb, t in d["_buttons"]:
                if t.lower() == click.lower() and hwnd in (None, d["hwnd"]):
                    A.track_write("native")
                    u.PostMessageW(hb, 0x00F5, 0, 0)  # BM_CLICK
                    return {"clicked": t, "dialog": d["title"]}
        raise BridgeError("No native dialog button '%s'. Open: %s" % (click, [(d["title"], d["buttons"]) for d in out]))
    for d in out:
        d.pop("_buttons")  # window handles of the buttons are internal: not JSON-friendly, not useful to the AI
    return out


def ui_state(scope=None, include_hidden=False, include_text=True):
    """Snapshot of TBC's UI from the panel engine (command_ui.state inside TBC). Read-only.

    scope:          None/"command" = the open command panel, "dialog:<index>" = a TBC popup,
                    "pane:<title>" = a docked pane such as "pane:Layer Manager".
    include_hidden: also list fields in collapsed / hidden sections.
    include_text:   also return the panel's free texts (labels that are not field labels), max 80.
    Returns a dict that always has "modal_dialogs" ([{"index", "title", "type"}]), "open_command" (key or None)
    and "panes"; when the scope exists also "command" / "dialog" / "pane", "fields" (label, id, kind, value,
    options, status ...), "buttons", "tabs" and, for panes, "grids". With scope "command" and no command open,
    only the first three keys are present.
    """
    return run_ipy("command_ui", "state", {"scope": scope, "include_hidden": include_hidden, "include_text": include_text})


def dialogs_snapshot(st=None):
    """Every popup TBC is showing right now, as dialog dicts: TBC's own (WinForms modal forms and visible WPF
    windows, via command_ui) followed by standard Windows dialogs (native_dialogs).

    st: a ui_state() result to reuse (saves one bridge call); None = take a fresh one.
    For each TBC popup a second ui_state("dialog:<i>") call reads its content: "message" = the text fields'
    labels and values plus the free texts (max 1500 chars), "fields" (without the MessageRichTextBox that holds the
    message itself) and "buttons". If reading a popup fails, its bare {"index", "title", "type"} entry is used.
    Read-only; costs 1 + (number of TBC popups) bridge calls.
    """
    st = st or ui_state(include_text=False)
    out = []
    for d in st.get("modal_dialogs", []):
        try:
            ds = ui_state("dialog:%d" % d["index"])
            # a caption beside a text box is that field's label and not among "texts": without it part of what the
            # popup says would be missing
            msg = " ".join([" ".join(str(x) for x in (f.get("label"), f.get("value")) if x not in (None, ""))
                            for f in ds.get("fields", []) if f.get("kind") == "text"] + ds.get("texts", []))
            e = {"index": d["index"], "title": d["title"], "type": d.get("type"), "message": msg.strip()[:1500],
                 "fields": [f for f in ds.get("fields", []) if f.get("id") != "MessageRichTextBox"],
                 # icon-only buttons have no text: list them by id so they can still be named, never as None
                 "buttons": [b.get("text") or b.get("id") or "" for b in ds.get("buttons", [])
                             if b.get("text") or b.get("id")]}
            if d.get("wpf"):
                e["wpf"] = True
            out.append(e)
        except BridgeError:
            out.append(d)
    out.extend(native_dialogs())
    return out


def ui_after(wait):
    """What happened after pressing a button: open command, popups, field status messages.

    wait: seconds to sleep first, giving TBC time to react to the (asynchronous) press; the tools' wait_seconds.
    Then waits for any recomputation (wait_idle) and inspects the UI. Returns a dict:
      "open_command"          key of the command panel still open (or None)
      "waited_for_compute_s"  only when wait_idle actually had to wait
      "tbc_error" + "hint"    TBC error popups (logged to ERROR_LOG); returned at once, nothing else is done -
                              the hint tells the AI to stop and tell the user
      "popups_answered"       information popups of KNOWN_OK_POPUPS, answered with OK right away
      "license_problem" + "auto_dismissed"  license popups, closed right away with X via safe_dismiss
      "dialogs" + "hint"      any other popup, left open for the AI to read and answer with tbc_dialogs
      "field_status"          the StatusMessage of fields in the open panel that have one (TBC's field messages)
    Side effects: may close license popups and press OK on KNOWN_OK_POPUPS; writes error popups to ERROR_LOG.
    Used after every button press: command_ui_fill (with press), command_ui_click, ui_grid set/click,
    tbc_dialogs click/file.
    """
    time.sleep(wait)
    waited = wait_idle()  # TBC may now recompute the project: never act while it does
    st = ui_state(include_text=False)
    snap = {"open_command": st.get("open_command")}
    if waited:
        snap["waited_for_compute_s"] = waited
    d = dialogs_snapshot(st)
    errs = [x for x in d if is_error_dialog(x)]
    if errs:
        # An error report wins over everything else: log it and leave it on screen for the user (not dismissed)
        for x in errs:
            log_tbc_error(x, "after button press")
        snap["tbc_error"] = [{"title": x.get("title"), "message": x.get("message")} for x in errs]
        snap["hint"] = "TBC reported an error (logged). Stop and tell the user before doing anything else."
        return snap
    known = [x for x in d if is_known_ok_popup(x)]
    if known:
        # Information popups with only OK (KNOWN_OK_POPUPS): answered here, then TBC finishes its recalculation
        snap["popups_answered"] = answer_known_popups(known)
        d = [x for x in d if not is_known_ok_popup(x)]
        wait_idle()
    lic = [x for x in d if is_license_dialog(x)]
    if lic:
        # License popups are backed out of at once (closed with X by safe_dismiss), never answered
        snap["license_problem"] = [{"title": x.get("title"), "message": x.get("message")} for x in lic]
        snap["auto_dismissed"] = safe_dismiss(lic)
        d = [x for x in d if not is_license_dialog(x)]
    d = [x for x in d if not is_busy_dialog(x)]  # a progress window behind the question is not for the AI to answer
    if d:
        # Any other popup is left open for the AI to read and answer (tbc_dialogs), not auto-dismissed
        snap["dialogs"] = d
        snap["hint"] = "A popup is waiting. Read it and answer with tbc_dialogs action=click (or action=dismiss)."
    stat = [{"field": f.get("label") or f.get("id"), "status": f["status"]} for f in st.get("fields", []) if f.get("status")]
    if stat:
        snap["field_status"] = stat
    return snap


def t_command_ui_open(a):
    """Tool command_ui_open: start a TBC command and return its panel once it has finished building.

    a: {"key": command key, "wait_seconds": total wait for the panel (default 15), "settle_seconds": how long
        the field list must stay unchanged (default 1.2; not in the tool schema, used internally),
        "include_hidden": bool, "confirm": bool}.
    Steps: license check -> danger confirm -> wait_idle -> refuse if popups are already open (they must be
    dealt with first, via tbc_dialogs) -> pace_command -> run_command (asynchronous in TBC) ->
    poll once a second until a panel or popup appears -> wait until the fields stop changing -> full state.
    Returns the ui_state of the panel plus: "dialogs" (popups that appeared), "remembered" (notes and lessons
    recorded for this command), "project_notes" (first time per project), "note" when nothing appeared, or
    {"not_licensed": True, "license_problem", "auto_dismissed"} if TBC still showed a license popup.
    Side effects: opens a command in TBC (left open for command_ui_fill / _close); records the panel layout to
    commands/<key>.json of the learned know-how folder (K.record_command); on a license popup closes it and every
    open command.
    Also used internally by t_create_points, t_export and t_import.
    """
    key = a["key"]
    check_license(key)
    check_known_danger(key, a.get("confirm"))
    wait_idle()
    refuse_open_popups()
    # Remember which command was open before, to tell "the new panel is up" from "the old one is still there"
    before = ui_state(include_text=False).get("open_command")
    pace_command()
    call_bridge("run_command", {"key": key})  # returns at once ({"queued": true}); the panel opens later
    deadline = time.time() + float(a.get("wait_seconds", 15))
    st = None
    # Phase 1: wait for something to appear - a popup, or an open command that is this key or differs from before
    while time.time() < deadline:
        time.sleep(1.0)  # gentle polling: don't keep interrupting TBC while it builds the panel
        st = ui_state(include_text=False)
        oc = st.get("open_command")
        if st.get("modal_dialogs") or (oc and (oc.lower() == key.lower() or oc != before)):
            break
    # TBC builds panels gradually: wait until the field list stops changing before anyone fills it
    # Phase 2 (shares phase 1's deadline): the (id, value) list of all fields must stay the same for settle_seconds
    sig, stable_since = None, time.time()
    while time.time() < deadline:
        cur = ui_state(include_text=False)
        # Signature of the panel: every field's id and value. It changes while TBC is still adding fields or
        # filling in defaults.
        s = json.dumps([(f.get("id"), f.get("value")) for f in cur.get("fields", [])], default=str)
        if s != sig:
            sig, stable_since = s, time.time()
        elif time.time() - stable_since >= float(a.get("settle_seconds", 1.2)):
            break
        if cur.get("modal_dialogs"):
            break  # a popup appeared: stop waiting, it is reported below
        time.sleep(0.8)
    # Final, full read (with free texts and, if asked, hidden fields) of the panel the AI will work with
    st = ui_state(include_hidden=bool(a.get("include_hidden")))
    ds = dialogs_snapshot(st)
    lic = [x for x in ds if is_license_dialog(x)]
    if lic:
        # licensed by feature code but TBC still refused: back out, never click into the license manager
        st = {"not_licensed": True, "command": None, "license_problem": [{"title": x.get("title"), "message": x.get("message")} for x in lic],
              "auto_dismissed": safe_dismiss(lic)}
        try:
            run_ipy("command_ui", "close", {"all": True})  # close whatever got opened, so TBC is left tidy
        except BridgeError:
            pass
        return st
    if ds:
        st["dialogs"] = ds
    if st.get("command"):
        # Learn the panel layout (commands/<key>.json, learned folder) and hand back what earlier sessions noted
        K.record_command(st)
        mem = K.remembered_for_command(st["command"]["key"])
        if mem:
            st["remembered"] = mem
    elif not st.get("modal_dialogs"):
        st["note"] = ("No panel or dialog appeared. The command may act immediately (check with read tools), "
                      "may need a selection first, or may use a different key (see list_commands).")
    return with_project_notes(st)


def t_command_ui_inspect(a):
    """Tool command_ui_inspect: re-read the open command panel, a popup or a docked pane. Read-only in TBC.

    a: {"scope": None/"command" | "dialog:<index>" | "pane:<title>", "include_hidden": bool,
        "include_text": bool (default True)}.
    Returns ui_state(...) plus "dialogs" (full dialogs_snapshot) when popups are open. For the command panel
    (no scope given) it also records the layout (K.record_command, a local knowledge write) and adds
    "remembered" notes, like command_ui_open.
    """
    st = ui_state(a.get("scope"), bool(a.get("include_hidden")), a.get("include_text", True))
    if st.get("modal_dialogs"):
        st["dialogs"] = dialogs_snapshot(st)
    if st.get("command") and not a.get("scope"):
        K.record_command(st)
        mem = K.remembered_for_command(st["command"]["key"])
        if mem:
            st["remembered"] = mem
    return st


# Pause after every fill (and after choosing an exporter / import files): README "Settle time" - lets TBC finish
# drawing previews before the next step. Seconds.
FILL_SETTLE_S = 0.8

# Field orders TBC cannot handle: (command key, fields that need `required` to be filled first, required field)
# The trigger fields (lower case) and the required field are on-screen labels; what the caller gives (label, start of a
# label or id) is looked up in the panel first (panel_field). Add an entry here when another panel turns out to need a
# field before another.
FILL_ORDER_GUARDS = [
    ("DivideArea", ("origin", "end point"), "Area to Divide"),  # TBC crashed when Origin was typed with no area set
]


def panel_field(fields, key):
    """The field of a panel (ui_state's "fields") that `key` means - its id, its label or the start of one label - as
    the panel engine will match it (command_ui._match), or None."""
    k = str(key).strip().lower()
    for hits in ([f for f in fields if str(f.get("id") or "").lower() == k],
                 [f for f in fields if str(f.get("id") or "").lower().split("#")[0] == k],
                 [f for f in fields if str(f.get("label") or "").lower() == k]):
        if hits:
            return hits[0]
    hits = [f for f in fields if k and str(f.get("label") or "").lower().startswith(k)]
    return hits[0] if len(hits) == 1 else None


def guard_fill(pairs):
    """Refuse a fill that would type a guarded field before its prerequisite (FILL_ORDER_GUARDS).

    pairs: [[label_or_id, value], ...] about to be filled into the open command panel.
    Passes when the open command is not guarded, no trigger field is being filled, the required field already has
    a value in the panel, or it comes BEFORE the first trigger field in this same fill (fields are filled in list
    order, so a required field later in the list would still be empty when the trigger is typed). Otherwise raises
    BridgeError. Read-only: one ui_state call.
    """
    st = ui_state(include_text=False)
    key = (st.get("command") or {}).get("key")
    fields = st.get("fields", [])

    def label(name):
        """On-screen label (lower case) of the field `name` means; the name itself when the panel has no such field."""
        return str((panel_field(fields, name) or {}).get("label") or name).strip().lower()
    for cmd, needs, req in FILL_ORDER_GUARDS:
        if key != cmd:
            continue
        labels = [label(p[0]) for p in pairs]
        triggers = [i for i, x in enumerate(labels) if x in needs]
        if not triggers:
            continue
        cur = [f for f in fields if (f.get("label") or "") == req]
        if cur and str(cur[0].get("value") or "").strip():
            continue  # already set in the panel
        if req.lower() in labels[:triggers[0]]:
            continue  # set earlier in this fill, before the first trigger field
        raise BridgeError("%s: fill '%s' first (it is empty, or comes after %s in this fill). Typing %s before it "
                          "is set has crashed TBC." % (cmd, req, pairs[triggers[0]][0], "/".join(needs)))


def t_command_ui_fill(a):
    """Tool command_ui_fill (also used by tbc_dialogs fill, create_points and tbc_export): fill fields like a user.

    a: {"values": {label_or_id: value} or [[label_or_id, value], ...] (in order), "press": button to press
        afterwards, "scope": None | "dialog:<i>" | "pane:<title>", "stop_on_error": bool (default True),
        "wait_seconds": pause before inspecting after the press (default 1.0)}.
    Steps: wait_idle -> guard_press (popups) -> guard_fill -> command_ui.fill inside TBC (types each value and tabs out so TBC validates
    it; re-reads every field afterwards because a later entry can reset an earlier one) -> FILL_SETTLE_S pause ->
    if a button was pressed, ui_after.
    Returns {"set": [{"field", "label", "requested", "now", "status", "warning"?}], "errors": [...],
    "pressed"?: button text, "after"?: ui_after result}. The button is only pressed when no field failed; one that is
    disabled is reported in "errors".
    Changes TBC: fields are typed into and the pressed button acts (e.g. Add, Apply, OK).
    """
    wait_idle()
    guard_press(a.get("press"), a.get("scope"), force=a.get("force"))
    vals = a.get("values") or {}
    # Normalise to an ordered list of [label_or_id, value] pairs: order matters to TBC (see guard_fill), and the
    # skill tbc_api_basics notes that dicts parsed from JSON may not keep their order inside IronPython
    pairs = list(vals.items()) if isinstance(vals, dict) else [list(p) for p in vals]
    guard_fill(pairs)
    r = run_ipy("command_ui", "fill", {"values": pairs, "press": a.get("press"), "scope": a.get("scope"),
                                       "stop_on_error": a.get("stop_on_error", True)})
    # let TBC finish redrawing live previews (rubber bands, highlights) before the next scripted step;
    # three graphics-module crashes happened during previews under fast scripted input
    time.sleep(FILL_SETTLE_S)
    errs = r.get("errors") or []
    if a.get("press") and len(errs) == 1 and errs[0].get("field") == a["press"] and "is disabled" in str(errs[0].get("error")):
        # Every value went in, but the button was still off right after the last one: TBC enables some buttons only once
        # it has looked at the entries, which it had time for now. Still off: the error stays
        try:
            r["pressed"] = run_ipy("command_ui", "click", {"button": a["press"], "scope": a.get("scope")}).get("pressed")
            r["errors"] = []
        except BridgeError as ex:
            if "is disabled" not in str(ex):
                raise
    if r.get("pressed"):
        r["after"] = ui_after(float(a.get("wait_seconds", 1.0)))
    return r


def t_command_ui_click(a):
    """Tool command_ui_click: press a button (or select a tab by its name) in the open panel or a popup.

    a: {"button": text or id, "scope": None | "dialog:<i>" | "pane:<title>", "wait_seconds": default 1.0}.
    Waits for TBC to be idle, checks a press in a popup (guard_press), presses the button asynchronously inside TBC
    (so a popup it opens cannot block the bridge), then reports what happened (ui_after). Returns {"pressed": text} or {"selected_tab": name},
    plus "after". Changes TBC: whatever the button does.
    """
    wait_idle()
    guard_press(a["button"], a.get("scope"))
    r = run_ipy("command_ui", "click", {"button": a["button"], "scope": a.get("scope")})
    r["after"] = ui_after(float(a.get("wait_seconds", 1.0)))
    return r


def t_command_ui_close(a):
    """Tool command_ui_close: close the open command panel, or every open command with all=true, once TBC is idle."""
    wait_idle()
    return run_ipy("command_ui", "close", a)


def view_covered_by_other_app():
    """If another application's window lies over TBC's view, return a description of it, else None (privacy: never
    screenshot other applications).

    The screenshot copies pixels from the SCREEN (view.screenshot uses Graphics.CopyFromScreen), so anything
    lying on top of TBC's view would be captured. Two checks, both in the coordinates TBC itself uses (on a display
    scaled above 100 % this process would otherwise see other coordinates than TBC):
      - a 5 x 5 grid of points (5 %, 25 %, 50 %, 75 %, 95 % across and down the view): the window there must be TBC's;
      - every visible window above TBC's in the stacking order: none of another process may overlap the view (a
        small window between the grid points). Up to 8 pixels are allowed: Windows gives windows an invisible border.
        Windows that let clicks through (screen overlays) are skipped, as WindowFromPoint skips them, and so are
        fully transparent ones.
    Also None when not on Windows, or when TBC's pid is unknown (a manual connection). One bridge call
    (view.screen_rect); otherwise local Win32 calls only.
    """
    if os.name != "nt":
        return None
    import ctypes
    import ctypes.wintypes as W
    u = ctypes.windll.user32
    rc = run_ipy("view", "screen_rect", {})
    pid = (read_info() or {}).get("pid")
    if not pid:
        return None
    # Declare HWND return types so window handles are not truncated to a C int
    u.WindowFromPoint.restype = W.HWND
    u.GetAncestor.restype = W.HWND

    def owner(h):
        """Process id of window h."""
        p = W.DWORD()
        u.GetWindowThreadProcessId(h, ctypes.byref(p))
        return p.value

    windows = []  # every visible top-level window, topmost first (the order EnumWindows gives)
    proto = ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)

    def top(h, _):
        """EnumWindows callback."""
        if u.IsWindowVisible(h) and not u.IsIconic(h):
            windows.append(h)
        return True
    u.EnumWindows(proto(top), 0)
    mine = [h for h in windows if owner(h) == pid]
    if not mine:
        return "TBC's window is minimised or hidden"
    old = None
    try:
        # Work in the DPI context of TBC's own window, so its rectangle and the points below mean the same place
        u.GetWindowDpiAwarenessContext.restype = u.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
        u.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        old = u.SetThreadDpiAwarenessContext(u.GetWindowDpiAwarenessContext(mine[-1]))
    except AttributeError:
        pass  # Windows before 10 1607 has no per-window DPI
    try:
        roots = set()
        for fx in (0.05, 0.25, 0.5, 0.75, 0.95):
            for fy in (0.05, 0.25, 0.5, 0.75, 0.95):
                x = int(rc["left"] + rc["width"] * fx)
                y = int(rc["top"] + rc["height"] * fy)
                h = u.WindowFromPoint(W.POINT(x, y))
                if not h:
                    return "nothing visible at %d,%d" % (x, y)  # no window at all there: also refuse the screenshot
                # GetAncestor(h, 2) = GA_ROOT: the top-level window that contains the control under the point
                h = u.GetAncestor(h, 2) or h
                if owner(h) != pid:
                    return "another application's window at %d%%,%d%% of the view" % (fx * 100, fy * 100)
                roots.add(h)
        for h in windows:
            if not roots:
                break  # everything from here on lies below the windows that show the view
            if h in roots:
                roots.discard(h)
                continue
            if owner(h) == pid or u.GetWindowLongW(h, -20) & 0x80020 == 0x80020:  # WS_EX_LAYERED | WS_EX_TRANSPARENT
                continue
            cloaked = W.DWORD()  # DWMWA_CLOAKED: "visible" but not on screen (another desktop, a suspended store app)
            ctypes.windll.dwmapi.DwmGetWindowAttribute(h, 14, ctypes.byref(cloaked), 4)
            alpha, flags = W.BYTE(255), W.DWORD()
            u.GetLayeredWindowAttributes(h, None, ctypes.byref(alpha), ctypes.byref(flags))
            r = W.RECT()
            if cloaked.value or (flags.value & 2 and alpha.value == 0) or not u.GetWindowRect(h, ctypes.byref(r)):  # 2 = LWA_ALPHA
                continue
            w = min(r.right, rc["left"] + rc["width"]) - max(r.left, rc["left"])
            t = min(r.bottom, rc["top"] + rc["height"]) - max(r.top, rc["top"])
            if w > 8 and t > 8:
                return "another application's window over part of the view"
        return None
    finally:
        if old:
            u.SetThreadDpiAwarenessContext(old)


def t_view(a):
    """Tool tbc_view: what the user is looking at in TBC's active Plan View.

    a: {"action": "info" (default) | "screenshot" | "set_extents", "units": "display" | "meters",
        "max_width": screenshot width limit in pixels (default 1400), "min"/"max": {"x", "y"} or
        "zoom_extents": true for set_extents}.
    info:        visible area (min, max, center, width, height; x = easting, y = northing) and open views.
    screenshot:  refused (BridgeError) when another application covers the view (privacy, see
                 view_covered_by_other_app); otherwise view.screenshot saves a PNG in the temp folder and the
                 "_image_path" key makes handle() attach it to the MCP result as an image.
    set_extents: zooms the user's view (changes what the user sees, not the project); returns the new info.
    """
    act = a.get("action", "info")
    args = {"units": a.get("units", "display")}
    if act == "info":
        return run_ipy("view", "info", args)
    if act == "screenshot":
        covered = view_covered_by_other_app()
        if covered:
            raise BridgeError("TBC's view is covered by another window (%s), so no screenshot was taken - it would "
                              "capture that window's content instead. Ask the user to bring TBC to the front." % covered)
        r = run_ipy("view", "screenshot", dict(args, max_width=int(a.get("max_width", 1400))))
        r["_image_path"] = r["path"]  # handle() pops this key and attaches the PNG
        return r
    if act == "set_extents":
        if a.get("zoom_extents"):
            return run_ipy("view", "set_extents", dict(args, zoom_extents=True))
        return run_ipy("view", "set_extents", dict(args, min=a["min"], max=a["max"]))
    raise BridgeError("action must be info, screenshot or set_extents")


def t_ui_grid(a):
    """Tool ui_grid: read and edit tables inside TBC panels, popups and panes (e.g. Layer Manager).

    a: {"action": "read" (default) | "set" | "click", "scope": None | "dialog:<i>" | "pane:<title>",
        "grid": grid name if there are several, "where": {column: value} filter for read, "limit" (read, 200),
        "row": {column: value} matching exactly one row, or a row index (set/click), "column": name or header,
        "value": new value (set), "wait_seconds"}.
    read:  command_ui.grid_read -> {"grid", "columns", "row_count", "rows": [{column: value, "_row": index}]}.
    set:   checkbox columns are toggled with a real click (see below) and re-read to confirm ("now", "warning");
           other cells go through command_ui.grid_set (the grid's own edit path). Returns the result + "after".
    click: a genuine mouse click on one cell (icon cells such as Layer Manager's red-X Delete column).
    Changes TBC: set/click act like the user editing or clicking the grid; the tool description asks the AI to
    ask the user before deleting.
    """
    act = a.get("action", "read")
    base = {"scope": a.get("scope"), "grid": a.get("grid")}
    if act == "read":
        return run_ipy("command_ui", "grid_read", dict(base, where=a.get("where"), limit=a.get("limit", 200)))
    if act in ("set", "click"):
        wait_idle()
        guard_press(a["column"], a.get("scope"))
    if act == "set":
        # Read the target row(s) and find the column first: a dict row is used as grid_read's filter, an integer
        # row is picked out by its "_row" index (so read at least that many rows)
        cur = run_ipy("command_ui", "grid_read", dict(base, where=a["row"] if isinstance(a["row"], dict) else None,
                                                       limit=500 if isinstance(a["row"], dict) else max(500, int(a["row"]) + 1)))
        rows = cur["rows"] if isinstance(a["row"], dict) else [x for x in cur["rows"] if x["_row"] == a["row"]]
        col = next((c for c in cur["columns"] if a["column"].lower() in (c["name"].lower(), (c["header"] or "").lower())), None)
        if rows and col and col["type"] == "CheckBoxColumn":
            # TBC only commits checkbox changes from a real click: toggle by clicking if needed
            # (working_safely_in_tbc: setting them in code leaves TBC out of sync)
            want = a["value"] if isinstance(a["value"], bool) else str(a["value"]).lower() in ("1", "true", "yes", "on")
            if bool(rows[0].get(col["name"])) == want:
                return {"column": col["name"], "now": want, "changed": False}  # already as wanted: no click
            pt = run_ipy("command_ui", "grid_click", dict(base, row=a["row"], column=a["column"]))
            r = {"column": col["name"], "clicked": True}
            r["after"] = ui_after(float(a.get("wait_seconds", 0.8)))
            # Re-read the clicked row to report the value TBC actually holds now. pt["row"] is the grid row index:
            # read at least that many rows and find the row by its "_row" index, not by list position
            after = run_ipy("command_ui", "grid_read", dict(base, limit=max(500, int(pt["row"]) + 1)))["rows"]
            now = next((x for x in after if x.get("_row") == pt["row"]), {}).get(col["name"])
            r["now"] = now
            if now != want:
                r["warning"] = "value did not change; TBC may have refused (check 'after')"
            return r
        r = run_ipy("command_ui", "grid_set", dict(base, row=a["row"], column=a["column"], value=a["value"]))
        r["after"] = ui_after(float(a.get("wait_seconds", 0.8)))
        return r
    if act == "click":
        # scroll the cell into view first and let the grid redraw, THEN click (a click in the same instant as the
        # scroll only selected the cell; Layer Manager's red X then did nothing)
        run_ipy("command_ui", "grid_cell_point", dict(base, row=a["row"], column=a["column"]))
        time.sleep(0.8)
        pt = run_ipy("command_ui", "grid_click", dict(base, row=a["row"], column=a["column"]))
        r = {"clicked": {"row": pt["row_values"], "column": pt["column"]}}
        r["after"] = ui_after(float(a.get("wait_seconds", 1.0)))
        return r
    raise BridgeError("action must be read, set or click")


def t_tbc_dialogs(a):
    """Tool tbc_dialogs: list, answer, fill or back out of the popups TBC is showing.

    a: {"action": "list" (default) | "click" | "fill" | "dismiss" | "file", "index": TBC popup index (default 0),
        "button": button text, "native": bool (target a standard Windows dialog), "force": bool,
        "values"/"press" (fill), "path" (file), "wait_seconds"}.
    list:    dialogs_snapshot() - read-only.
    dismiss: safe_dismiss() - Cancel/Close/No/Abort only, otherwise X; license popups always X.
    click:   presses `button`. Any button other than Cancel/Close/No/Abort is refused while a license popup is
             open, unless force=true (only if the user asked; licensing is the user's business), and any button of a
             progress window (guard_press). Tries the TBC
             popup at `index` first and falls back to native dialogs when there is no such popup or button.
    fill:    command_ui_fill scoped to "dialog:<index>".
    file:    types `path` into a standard Open/Save dialog and presses Open/Save (native_dialogs set_file).
    click and file are followed by ui_after. Changes TBC: whatever the pressed button does.
    """
    act = a.get("action", "list")
    if act == "list":
        return {"dialogs": dialogs_snapshot()}
    if act == "dismiss":
        return {"actions": safe_dismiss()}
    if act == "click":
        btn = a["button"]
        scope = "dialog:%d" % int(a.get("index", 0))
        guard_press(btn, scope, native=bool(a.get("native")), force=a.get("force"))
        if a.get("native"):
            r = native_dialogs(click=btn)
        else:
            try:
                r = run_ipy("command_ui", "click", {"button": btn, "scope": scope})
            except BridgeError as ex:
                # Matches command_ui's messages "No modal dialog #i is open" (_root) and "No button '...'"
                # (_find_button): then try the standard Windows dialogs, which command_ui does not list
                if "No modal dialog" not in str(ex) and "No button" not in str(ex):
                    raise
                guard_press(btn, native=True, force=a.get("force"))
                r = native_dialogs(click=btn)
        r["after"] = ui_after(float(a.get("wait_seconds", 1.0)))
        return r
    if act == "fill":
        return t_command_ui_fill(dict(a, scope="dialog:%d" % int(a.get("index", 0))))
    if act == "file":
        r = native_dialogs(set_file=a["path"])
        r["after"] = ui_after(float(a.get("wait_seconds", 1.5)))
        return r
    raise BridgeError("action must be list, click, fill, file or dismiss")


# ---------------------------------------------------------------------------
# Knowledge tools
# ---------------------------------------------------------------------------
# The knowledge base itself is knowledge.py (K); these handlers add what needs TBC: license flags on skills that
# mention unlicensed commands, the running TBC release stamped on new knowledge, and compile checks / runs of
# saved scripts inside TBC. The object handlers (delete_entities, get_entity, create_points) and the offline
# help tool (tbc_help) follow in their own sub-sections. (tbc_memory and tbc_preferences are further down.)
def t_skills(a):
    """Tool tbc_skills: documented how-tos (skills/**/*.skill.md: built-ins in knowledge/, learned ones in K.USER_ROOT).

    a: {"action": "list" (default) | "search" | "read" | "save" | "append_version_section", plus per action:
        category (list/save), query + kinds + limit (search), name (read/save/append), description, body,
        requires_write, parameters, overwrite (save), release (append_version_section)}.
    list:   {"knowledge_dirs", "skills"} (local only; each skill says its layer: built-in or learned).
    search: K.search across skills, scripts, lessons and recorded panels, annotated with license flags.
    read:   the skill's markdown text; prefixed with a NOTE when it mentions commands (in `backticks`) that this
            user's license lacks.
    save / append_version_section: written by knowledge.py (a skill from another TBC release cannot be
            overwritten; append adds a '## TBC <release>' section). The running TBC release is looked up first
            (tbc_version) so the new text is stamped with it; without TBC, K.current_release() decides.
    Raises K.KnowledgeError for bad names / actions. Writes files in the learned folder (K.USER_ROOT) for save and
    append; the built-ins in knowledge/ are never written.
    """
    act = a.get("action", "list")
    if act == "list":
        return {"knowledge_dirs": {"built-in": K.BUILTIN_ROOT, "learned": K.USER_ROOT},
                "skills": K.list_skills(a.get("category"))}
    if act == "search":
        return {"results": annotate_license(K.search(a["query"], a.get("kinds"), int(a.get("limit", 15))))}
    if act == "read":
        text = K.read_skill(a["name"])
        lm = licensed_map()
        # lm is {} when TBC is not reachable: then no license note can be given
        bad = sorted(set(m for m in CMD_REF_RE.findall(text) if lm.get(m.lower()) is False)) if lm else []
        if bad:
            text = ("NOTE: this skill mentions commands that THIS user's TBC license does not include: %s. "
                    "Skills may have been written on a machine with a different license.\n\n" % ", ".join(bad)) + text
        if a["name"] == BRIEFING_SKILL:
            _briefing["read"] = True
            # The user's preferences, the suite's practices and the user's own skills (they no longer fit in the
            # server instructions: Claude Code keeps only their first 4,096 characters)
            brief = K.knowledge_briefing()
            if brief:
                text += "\n\n---\n\n## For this user (for_this_user)\n\n" + brief + "\n"
        return text
    if act in ("save", "append_version_section"):
        try:
            tbc_version()  # stamp new knowledge with the release actually running
        except BridgeError:
            pass  # TBC not reachable: K.current_release() gives the release seen earlier, else the baseline
    if act == "save":
        return K.save_skill(a["name"], a.get("category", "general"), a.get("description", ""), a["body"],
                            bool(a.get("requires_write")), a.get("parameters"), bool(a.get("overwrite")))
    if act == "append_version_section":
        return K.append_version_section(a["name"], a["body"], a.get("release"))
    raise K.KnowledgeError("action must be list, search, read, save or append_version_section")


def _compile_check(code):
    """Syntax-check a script body before it is saved; returns a one-line verdict string.

    Preferred: compile it inside TBC's IronPython 3.4 (the interpreter that will run it) via execute_python,
    without running it (compile() only) and without a transaction; 30 s timeout. The code travels as a JSON
    string so quotes and newlines survive. If TBC / the bridge is not running or not reachable, falls back to
    CPython's compile() locally (which does not catch IronPython-only differences). A SyntaxError in either
    case propagates (from TBC as a BridgeError), so a script that does not compile is not saved.
    """
    try:
        call_bridge("execute_python", {"code": "import json as _j\ncompile(_j.loads(%r), '<script>', 'exec')" % json.dumps(code),
                                       "transaction": False, "intent": "read"}, timeout=30)
        return "compiled OK in TBC's IronPython"
    except BridgeError as ex:
        if ex.code in ("TBC.NOT_RUNNING", "TBC.CONNECTION_FAILED"):
            compile(code, "<script>", "exec")
            return "TBC not running: syntax checked with CPython only (IronPython 3.4 may still differ)"
        raise


def t_script(a):
    """Tool tbc_script: saved, reusable IronPython scripts (scripts/<name>.py, built-in or learned) that run in TBC.

    a: {"action": "list" (default) | "read" | "save" | "run" | "delete", "name", "description",
        "mode": "read" | "write", "parameters": [{name, type, required, default, description}], "code",
        "args": {...} (run), "overwrite": bool (save)}.
    list/read:  local knowledge only.
    delete:     K.delete_script retires the script into scripts/_archive (not destroyed).
    save:       stamps the running TBC release (tbc_version), builds the script file with its JSON metadata
                header, compile-checks the body (_compile_check) and saves it; overwriting bumps
                script_version and archives the old file (knowledge.py). Returns the save result + "check". Refused
                with TBC_MCP_ALLOW_PYTHON=0: a saved script is code the AI wrote.
    run:        binds `args` to the declared parameters (K.bind_args), prepends them as the dict `args`, and runs
                the body through execute_python; mode "write" runs as one undo-able transaction that rolls back
                on error, "read" as a query (its transaction is always rolled back). Returns execute_python's {"stdout", "result"} plus
                "script", "script_version", "args" and a "version_note" when the script was verified on other
                TBC releases than the one running.
    Raises K.KnowledgeError (names, metadata, arguments) or BridgeError (TBC side).
    """
    act = a.get("action", "list")
    if act == "list":
        return {"knowledge_dirs": {"built-in": K.BUILTIN_ROOT, "learned": K.USER_ROOT}, "scripts": K.list_scripts()}
    if act == "read":
        return K.read_script(a["name"])
    if act == "delete":
        return K.delete_script(a["name"])
    if act == "save":
        if not ALLOW_PYTHON:
            raise BridgeError("Saving scripts is turned off on this computer together with execute_python "
                              "(TBC_MCP_ALLOW_PYTHON=0). Scripts that are already saved still run.", code="TBC.REFUSED")
        try:
            tbc_version()  # so build_script records the release actually running in tbc_versions
        except BridgeError:
            pass
        text = K.build_script(a["name"], a.get("description", ""), a.get("mode", "read"), a.get("parameters"), a["code"])
        meta, body = K.parse_script(text)
        check = _compile_check(body)  # raises (nothing saved) when the code does not compile
        r = K.save_script(a["name"], text, bool(a.get("overwrite")))
        r["check"] = check
        return r
    if act == "run":
        meta, body = K.parse_script(K.read_script(a["name"]))
        bound = K.bind_args(meta, a.get("args"))
        # The script sees its arguments as the dict `args`, next to execute_python's usual globals
        code = "import json as _j\nargs = _j.loads(%r)\n" % json.dumps(bound) + body
        if meta.get("mode") == "write":
            # A write script is code that changes the project: one undo step, needs the ribbon's "Edit + Python"
            r = call_bridge_watched("execute_python", {"code": code, "transaction": True, "intent": "code"})
        else:
            # A read script runs as a query: inside a transaction that is always rolled back (bridge 0.3.0), so it
            # can't keep a change even by mistake, and it runs at every AI permission level
            r = call_bridge("execute_python", {"code": code, "transaction": True, "rollback": True, "intent": "query"})
        r["script"] = meta["name"]
        r["script_version"] = meta.get("script_version", 1)
        r["args"] = bound
        try:
            # Scripts saved before versioning have no tbc_versions: they count as verified on the baseline release
            note = K.version_note(meta.get("tbc_versions") or [K.BASELINE_RELEASE]) if tbc_version() else None
        except BridgeError:
            note = None
        if note:
            r["version_note"] = note + " If it works, save it again (tbc_script save overwrite=true) to record this release."
        return r
    raise K.KnowledgeError("action must be list, read, save, run or delete")


# ---------------------------------------------------------------------------
# Object handlers built on the bridge: delete_entities, get_entity, create_points
# ---------------------------------------------------------------------------
# IronPython snippets run through execute_python (transaction=False, read-only). The caller prepends
# "args = [...]" (a list of serial numbers); each snippet sets `result`.
# EXISTS_CODE: which of the serials still exist in the project (used by delete_entities and tests/survey_cogo_tests.py)
EXISTS_CODE = r"""
from System import UInt32
result = [int(s) for s in args if prj.Concordance.Lookup(UInt32(int(s))) is not None]
"""
# IMPORT_RECORD_CODE: which of the serials are import records (FileProperties objects, one per imported file),
# with the imported file's name - delete_entities refuses to delete those (see there)
IMPORT_RECORD_CODE = r"""
from System import UInt32
out = []
for s in args:
    o = prj.Concordance.Lookup(UInt32(s))
    if o is not None and o.GetType().Name == 'FileProperties':
        out.append({'serial': s, 'file': str(getattr(o, 'Name', '') or '')})
result = out
"""


def t_delete_entities(a):
    """Delete through TBC's own Delete command (select + Delete, like the Delete key).
    Raw container removal (the old way) skipped TBC's cleanup and is the prime suspect for three HOOPS
    graphics-engine crashes on 2026-10-13, so it is no longer used.

    Tool delete_entities. a: {"serials": [int, ...], "allow_import_records": bool (only if the user asks)}.
    Steps: find which serials exist -> refuse import records (FileProperties) unless allowed -> wait_idle, no popup
    open -> select them -> license check of "delete" -> pace_command -> run TBC's "delete" command -> 1 s + wait_idle
    -> check none are left -> clear the selection.
    Returns {"deleted": [serials], "not_found": [serials that did not exist], "method": ...}.
    Raises BridgeError when import records are included, or when objects survive the Delete command (the
    message lists the survivors and any open popups, e.g. a confirmation TBC asked).
    Changes TBC: deletes objects (one TBC Delete, undoable with Ctrl+Z) and changes / clears the selection.
    The bridge's own delete_entities method refuses: this is the only way objects are deleted.
    """
    serials = [int(s) for s in a["serials"]]
    if not serials:
        return {"deleted": []}
    existing = call_bridge("execute_python", {"code": "args = %r\n" % serials + EXISTS_CODE, "transaction": False, "intent": "read"})["result"]
    missing = sorted(set(serials) - set(existing))
    # layers work too: selecting a layer and running TBC's Delete command removes it (verified 2026-10-13)
    if not existing:
        return {"deleted": [], "not_found": missing}
    if not a.get("allow_import_records"):
        types = call_bridge("execute_python", {"code": "args = %r\n" % existing + IMPORT_RECORD_CODE, "transaction": False, "intent": "read"})["result"]
        if types:
            # TBC 2026.10: deleting an import's FileProperties record left a broken imported-file entry and the next
            # import failed inside TBC (error report 2026-10-14: ImportCommandViewModel.UpdateFiles NullReference).
            raise BridgeError("Refusing to delete import record(s) %s: on TBC 2026.10 that broke the next import. Delete the "
                              "imported data instead, or pass allow_import_records=true if the user asks." % types)
    wait_idle()
    refuse_open_popups()
    # TBC's Delete command acts on the current selection, exactly as when the user presses the Delete key
    call_bridge("set_selection", {"serials": existing})
    check_license("delete")
    pace_command()
    call_bridge("run_command", {"key": "delete"})  # asynchronous in TBC: returns before the delete has run
    time.sleep(1.0)  # give the queued command a moment to start before checking whether TBC is computing
    wait_idle()
    # Verify instead of trusting the command: which of the objects are still there?
    left = call_bridge("execute_python", {"code": "args = %r\n" % existing + EXISTS_CODE, "transaction": False, "intent": "read"})["result"]
    try:
        call_bridge("set_selection", {"serials": []})  # leave TBC tidy: clear the selection this tool made
    except BridgeError:
        pass
    if left:
        ds = dialogs_snapshot()
        raise BridgeError("TBC's Delete command left %d of %d objects (serials %s). Popups: %s" % (
            len(left), len(existing), left[:20], [(d.get("title"), d.get("message")) for d in ds]),
            code="TBC.ERROR", outcome="failed")
    return {"deleted": existing, "not_found": missing, "method": "TBC Delete command (undo with Ctrl+Z)"}


# LINE_ELEV_CODE: effective elevation at each vertex of a linestring (first 2000 vertices, like the bridge's
# get_entity). For every vertex it accumulates the 2D distance along the line from the first vertex and asks the
# linestring itself for the elevation there (UpdateSnapElevation fills the ref Point3D's Z). NaN ("z != z")
# becomes None. Values are converted from meters to display units unless args["units"] == "meters".
LINE_ELEV_CODE = r"""
import math
l = bridge.lookup(prj, args["serial"])
f = 1.0 if args.get("units") == "meters" else bridge.factor(prj)
zs, dist, prev = [], 0.0, None
for i in range(min(int(l.ElementCount), 2000)):
    p = l.ElementAt(i).Position
    if prev is not None:
        dist += math.hypot(p.X - prev.X, p.Y - prev.Y)
    prev = p
    r = clr.Reference[Point3D](Point3D(p.X, p.Y, p.Z))
    l.UpdateSnapElevation(r, dist)
    zs.append(r.Value.Z * f if r.Value.Z == r.Value.Z else None)
result = zs
"""


def t_get_entity(a):
    """get_entity + effective linestring elevations: TBC stores e.g. Change Elevation results as a vertical
    element (vertex z stays undefined), so evaluate the elevation along the line at each vertex.

    Tool get_entity. a: {"serial": int, "property_filter": substring of property names, "units"}.
    Returns the bridge's get_entity result (summary, readable .NET properties, "vertices" for linestrings).
    Only for linestrings with vertices whose z is None (the bridge turns NaN into None): those vertices get the
    elevation from LINE_ELEV_CODE and "z_source": "vertical profile". If that extra lookup fails the plain
    result is returned. Read-only.
    """
    e = call_bridge("get_entity", a)
    vs = e.get("vertices")
    if vs and e.get("type", "").endswith("Linestring") and any(v.get("z") is None for v in vs):
        try:
            zs = call_bridge("execute_python", {"code": "args = %r\n" % {"serial": a["serial"], "units": a.get("units", "display")} + LINE_ELEV_CODE,
                                                "transaction": False, "intent": "read"})["result"]
            for v, z in zip(vs, zs):
                if v.get("z") is None and z is not None:
                    v["z"] = z
                    v["z_source"] = "vertical profile"
        except BridgeError:
            pass  # the elevations are a bonus: never fail get_entity because of them
    return e


# NEXT_ID_CODE: the highest all-digit point name in the project ("max_numeric", 0 if none) and which of the
# requested names (args) are already taken
NEXT_ID_CODE = r"""
mx = 0
names = set()
for pt in TbcPoint.GetAllPoints(prj):
    n = str(pt.Name)
    names.add(n)
    if n.isdigit():
        mx = max(mx, int(n))
result = {"max_numeric": mx, "taken": [n for n in args if n in names]}
"""


def t_create_points(a):
    """Numeric IDs by default (user preference); feature codes go through the verified Create Point panel.

    Tool create_points. a: {"points": [{"name"?, "easting", "northing", "elevation"?, "feature_code"?,
    "layer"?}], "start_id"?: int, "allow_duplicates": bool, "units": "display" | "meters"}.
    IDs: names given by the caller are checked against the project and against each other (BridgeError if taken or
    given twice, unless allow_duplicates); points without a name get consecutive numbers from start_id (also checked:
    BridgeError if any is taken), else the free numbers from the highest numeric point ID + 1 (the usual convention: plain numbers, descriptions in
    Feature code; the job's practices may say more).
    Two paths:
      no feature codes at all -> the bridge's create_points API call: fast, one undo step.
      any feature code        -> EVERY point is typed into TBC's Create Point panel ("addpoint") and Add is
                                 pressed, so TBC does its own feature-code processing (Point.FeatureCode is
                                 read-only through the API - tbc_api_basics). About 1 s per point. Layers are
                                 created first through the API; the panel is closed at the end.
    Returns the bridge result + "method", or for the panel path {"method", "created", "ids" (first 50),
    "problems" (first 20 points with errors, popups or field messages), "stopped"? (TBC showed an error report or a
    license popup: why no further point was entered)}.
    Changes TBC: creates points (and layers); the panel path also opens and closes a command and may dismiss popups.
    """
    pts = [dict(p) for p in a["points"]]
    units = a.get("units", "display")
    wanted = [str(p["name"]) for p in pts if p.get("name") not in (None, "")]
    info = call_bridge("execute_python", {"code": "args = %r\n" % wanted + NEXT_ID_CODE, "transaction": False, "intent": "read"})["result"]
    if info["taken"] and not a.get("allow_duplicates"):
        raise BridgeError("Point ID(s) already exist: %s. Omit 'name' to get the next free numbers, or pass "
                          "allow_duplicates=true." % info["taken"][:20])
    twice = sorted(set(n for n in wanted if wanted.count(n) > 1))
    if twice and not a.get("allow_duplicates"):
        raise BridgeError("Point ID(s) given more than once in this call: %s. Give each point its own ID, omit 'name' to "
                          "get the next free numbers, or pass allow_duplicates=true." % twice[:20], code="TBC.INVALID_INPUT")
    nxt = int(a.get("start_id") or info["max_numeric"] + 1)
    auto = []
    for p in pts:
        if p.get("name") in (None, ""):
            while not a.get("start_id") and str(nxt) in wanted:
                nxt += 1  # another point of this call has that number as its name
            p["name"] = str(nxt)
            auto.append(p["name"])
            nxt += 1
    if auto and a.get("start_id") and not a.get("allow_duplicates"):
        # Numbers counted up from an explicit start_id can run into existing points (from the highest ID + 1 they
        # can't): check them too, and refuse rather than silently skip, so the numbering stays what was asked for
        clash = call_bridge("execute_python", {"code": "args = %r\n" % auto + NEXT_ID_CODE, "transaction": False, "intent": "read"})["result"]["taken"]
        clash += [n for n in auto if n in wanted and n not in clash]
        if clash:
            raise BridgeError("Point ID(s) %s already exist (numbering from start_id %s). Pick another start_id, omit it "
                              "to continue after the highest numeric ID (%d), or pass allow_duplicates=true."
                              % (clash[:20], a["start_id"], info["max_numeric"]))
    if not any(p.get("feature_code") for p in pts):
        # watched: the first grid point in a new project can open a popup inside this request (KNOWN_OK_POPUPS)
        r = call_bridge_watched("create_points", {"points": [{k: v for k, v in p.items() if k != "feature_code"} for p in pts],
                                                  "units": units})
        r["method"] = "api (one undo step)"
        return r
    # feature codes -> Create Point panel (TBC's own code processing)
    # The panel takes values in display units: convert meters input with the project's factor
    f = 1.0
    if units == "meters":
        f = call_bridge("project_info")["meters_to_display_factor"]
    layers = set(p["layer"] for p in pts if p.get("layer"))
    for l in layers:
        call_bridge("create_layer", {"name": l})  # FindOrCreateLayer: existing layers are left as they are
    st = t_command_ui_open({"key": "addpoint"})
    if not st.get("command"):
        raise BridgeError("Create Point panel did not open: %s" % json.dumps(st)[:400])
    made, problems, stopped = [], [], None
    try:
        for p in pts:
            # Fields in the order a user would fill the Create Point panel; labels as shown on screen
            vals = [["Point ID", p["name"]], ["Feature code", p.get("feature_code") or ""]]
            if p.get("layer"):
                vals.append(["Layer", p["layer"]])
            vals += [["Northing", "%.4f" % (p["northing"] * f)], ["Easting", "%.4f" % (p["easting"] * f)]]
            if p.get("elevation") is not None:
                vals.append(["Elevation", "%.4f" % (p["elevation"] * f)])
            r = t_command_ui_fill({"values": vals, "press": "Add", "wait_seconds": 0.4})
            after = r.get("after", {})
            if after.get("tbc_error") or after.get("license_problem"):
                problems.append({"point": p["name"], "after": after})
                stopped = ("TBC reported an error at point %s, so no further point was entered. Tell the user, and check "
                           "with list_points whether that point was made." % p["name"] if after.get("tbc_error") else
                           "TBC showed a license popup at point %s, so no further point was entered." % p["name"])
                break
            if r.get("errors") or after.get("dialogs") or after.get("field_status"):
                problems.append({"point": p["name"], "errors": r.get("errors"), "after": after})
                if after.get("dialogs"):
                    safe_dismiss(after["dialogs"])  # e.g. duplicate-ID warning -> No
            else:
                made.append(p["name"])
    except BridgeError as ex:
        raise BridgeError("Stopped at point %s; %d of %d points were created before it%s. %s" % (
            p["name"], len(made), len(pts), " (%s)" % ", ".join(made[:50]) if made else "", ex), code=ex.code, outcome=ex.outcome)
    finally:
        # Leave TBC tidy even when a point failed half-way; with an error report up everything stays for the user to see
        if not (stopped and problems[-1]["after"].get("tbc_error")):
            _close_pane()
    r = {"method": "Create Point panel (feature codes)", "created": len(made), "ids": made[:50] + (["..."] if len(made) > 50 else []),
         "problems": problems[:20]}
    if stopped:
        r["stopped"] = stopped
    return r


# ---------------------------------------------------------------------------
# TBC's installed help (offline, tbc_help.py)
# ---------------------------------------------------------------------------
# HELP_TOPIC_CODE: the HelpTopic id of a command (args = the command key; None if the key does not exist).
# A command's help page is <HelpTopic>.htm in TBC's installed help (tbc_help.py).
HELP_TOPIC_CODE = r"""
cl = TrimbleOffice.TheOffice.CommandProcessor.CommandList
k = args.lower()
result = str(getattr(cl[k], 'HelpTopic', '') or '') if cl.ContainsKey(k) else None
"""


def t_help(a):
    """Tool tbc_help: TBC's own installed help, read offline (tbc_help.py, TBC_HELP_DIR).

    a: {"action": "search" (default) | "read", "query", "limit" (15), "topic", "command", "max_chars" (6000)}.
    search: word search over the help topics -> {"results": [{"topic", "title"}]} (no TBC needed).
    read:   a topic's {"title", "keywords", "text", "topic"} by topic id, or by command key - then TBC is asked
            (one read-only execute_python call) for that command's HelpTopic. BridgeError when the command
            has no help topic or the topic file is missing.
    """
    act = a.get("action", "search")
    if act == "search":
        return {"results": HELP.search(a["query"], int(a.get("limit", 15)))}
    if act == "read":
        tid = a.get("topic")
        if not tid and a.get("command"):
            tid = call_bridge("execute_python", {"code": "args = %r\n" % a["command"] + HELP_TOPIC_CODE, "transaction": False, "intent": "read"})["result"]
            if not tid:
                raise BridgeError("Command '%s' has no help topic" % a["command"])
        d = HELP.topic(tid, int(a.get("max_chars", 6000)))
        if not d:
            raise BridgeError("No help topic %s in %s" % (tid, HELP.HELP_DIR))
        return d
    raise BridgeError("action must be search or read")


# ---------------------------------------------------------------------------
# Import / Export (Home tab)
# ---------------------------------------------------------------------------
def _close_pane():
    """Close the open command / pane (command_ui.close), ignoring bridge errors. Used in finally blocks so the
    Import / Export pane never stays open after a tool call (leave TBC tidy)."""
    try:
        run_ipy("command_ui", "close", {})
    except BridgeError:
        pass


def t_export(a):
    """Export through TBC's Export pane: category tab -> exporter -> data -> target file -> Export.

    Tool tbc_export. a: {"action": "export" (default) | "formats", "category": tab name (GIS, CAD, Custom ...),
    "format": exporter name exactly as listed, "serials": objects to export, "path": FULL target file path,
    "settings": [[field, value], ...] exporter options, "overwrite": bool, "wait_seconds" (default 3)}.
    formats: {"formats": {category: [exporter names]}} for one or all categories.
    export:  refuses a relative path (TBC's default target would be the project folder) and an existing file
             unless overwrite=true; chooses the exporter (import_export.export_choose), types the serials into
             the exporter's data box (the field whose value reads "Selected: N"), the path into TargetFileBox and
             any settings, presses Export, waits for TBC to be idle and reports the file on disk:
             {"exported": the file is new or was rewritten (and isn't empty), "path", "bytes", "exporter", "fill"}.
    The path is checked before the Export pane is opened, so a bad path leaves TBC untouched. With overwrite=true
    an existing file only counts as exported when TBC rewrote it (its modified time or size changed).
    Side effects: opens the Export pane (always closed again in `finally`), writes the target file.
    """
    act = a.get("action", "export")
    path = a.get("path") or ""
    before = None
    if act != "formats":
        if not os.path.isabs(path):
            raise BridgeError("path must be a full file path (the default would be the project folder)")
        if os.path.exists(path) and not a.get("overwrite"):
            raise BridgeError("%s already exists; pass overwrite=true to replace it" % path)
        if os.path.exists(path):
            st0 = os.stat(path)
            before = (st0.st_mtime, st0.st_size)
    t_command_ui_open({"key": "export"})  # license check, pacing, panel settle - like any command
    try:
        if act == "formats":
            return {"formats": run_ipy("import_export", "export_formats", {"category": a.get("category")})}
        chosen = run_ipy("import_export", "export_choose", {"category": a["category"], "format": a["format"]})
        time.sleep(FILL_SETTLE_S)  # settle pause after choosing the exporter, before its fields are read
        st = ui_state(include_text=False)
        # The object-selection box of an exporter shows "Selected: N"; that is how it is recognised
        data_box = [f["id"] for f in st.get("fields", []) if "Selected:" in str(f.get("value"))]
        values = []
        if a.get("serials"):
            if not data_box:
                raise BridgeError("This exporter has no data selection box; fields: %s" % [f["id"] for f in st.get("fields", [])])
            values.append([data_box[0], list(a["serials"])])  # multi-select boxes take a list of serials
        values.append(["TargetFileBox", path])
        values += [list(p) for p in (a.get("settings") or [])]
        r = t_command_ui_fill({"values": values, "press": "Export", "wait_seconds": float(a.get("wait_seconds", 3))})
        wait_idle()
        size = os.path.getsize(path) if os.path.exists(path) else 0
        rewritten = before is None or (os.path.exists(path) and (os.stat(path).st_mtime, size) != before)
        r_out = {"exported": size > 0 and rewritten, "path": path, "bytes": size, "exporter": chosen, "fill": r}
        if size and not rewritten:
            r_out["warning"] = "The file was already there and TBC didn't rewrite it: check 'fill' for what went wrong."
        return r_out
    finally:
        _close_pane()


def _with_saved_dates(st, folder):
    """The scan result with each file's saved date ("saved", YYYY-MM-DD HH:MM) and a reminder to check with the user
    that these are the current files: an import takes its data from the files, never from the job database."""
    for f in st.get("files") or []:
        try:
            full = os.path.join(f.get("folder") or folder, f["name"])
            f["saved"] = time.strftime("%Y-%m-%d %H:%M", time.localtime(os.path.getmtime(full)))
        except (OSError, KeyError, TypeError):
            pass
    st["source_check"] = ("Import only from the current source the user named. If they didn't name one, or a saved "
                          "date looks old, ask which file is current before importing.")
    return st


def t_import(a):
    """Import through TBC's Import pane: scan a folder (shows the importer TBC picked per file), then import.

    Tool tbc_import. a: {"action": "scan" (default) | "import", "folder": existing folder, "files": [file
    names from the scan], "confirm": bool, "wait_seconds" (default 3), "allow_cad" (ignored, kept for
    compatibility)}.
    scan:   points the Import pane at the folder and waits (up to 60 s) for TBC's importer detection; returns
            import_export.import_state: {"folder", "scanning", "files_left_to_scan", "files": [{"name",
            "importer", "folder", "already_imported", "saved"}], "selected", "source_check"}. The AI must check
            the detected importer (e.g. a P,N,E CSV detected as P,E,N) and that these are the current files
            before importing. A folder inside the suite's shared folder (P.in_shared) is refused.
    import: refused without confirm=true (importing changes the project and TBC copies each file into the
            project folder). Selects the files, presses Import, presses Import in TBC's Import Format Editor
            wizard if it appears (custom / CSV formats), waits for Compute Project, logs TBC error popups.
            Returns {"imported", "importers", "after", "format_editor", "waited_for_compute_s", "popups_left",
            "errors", "note"}.
    Side effects: opens the Import pane; closes it again unless a TBC error popup is still showing (then it is
    left as it is for the user to see). Import adds data to the project and copies files.
    """
    act = a.get("action", "scan")
    folder = a.get("folder") or ""
    if not os.path.isdir(folder):
        raise BridgeError("folder must be an existing folder: %r" % folder)
    if P.in_shared(folder):
        raise BridgeError("That folder is in the suite's shared knowledge folder (job databases, backups, User "
                          "Knowledge), which is for reference only and never a source for importing. Ask the user "
                          "for the current source file in the job folder.")
    files = a.get("files") or []
    if act != "scan":
        # Checked before the pane is opened, so a refusal leaves TBC untouched
        if not a.get("confirm"):
            raise BridgeError("Importing changes the project and TBC copies each file into the project folder. "
                              "Check the importer shown for each file (action=scan), ask the user, then call again with confirm=true.",
                              code="TBC.CONFIRM_NEEDED")
        if not files:
            raise BridgeError("files: list the file names to import (from action=scan)", code="TBC.INVALID_INPUT")
    t_command_ui_open({"key": "import"})
    done_ok = False
    try:
        st = run_ipy("import_export", "import_folder", {"folder": folder})
        t0 = time.time()
        # TBC picks an importer per file while its view model reports "scanning": poll until done (max 60 s)
        while (st["scanning"] or not st["files"]) and time.time() - t0 < 60:
            time.sleep(0.5)
            st = run_ipy("import_export", "import_state", {})
        if act == "scan":
            return _with_saved_dates(st, folder)
        # (DXF import was briefly on hold on 2026-10-14; the real cause was deleted import records - see
        # delete_entities - and a DXF import verified fine once that stopped.)
        st = run_ipy("import_export", "import_select", {"files": files})
        time.sleep(FILL_SETTLE_S)
        # Pressed through command_ui_click so the usual idle wait and popup report (ui_after) apply
        r = t_command_ui_click({"button": "Import", "wait_seconds": float(a.get("wait_seconds", 3))})
        steps = []
        # custom/CSV formats open the 'Import Format Editor' wizard; its Import button imports with that format
        for d in dialogs_snapshot():
            if (d.get("title") or "").startswith("Import Format Editor") and "Import" in (d.get("buttons") or []):
                steps.append(t_tbc_dialogs({"action": "click", "index": d["index"], "button": "Import"}))
        waited = wait_idle()  # the tool promises to wait for Compute Project before reporting
        left = [d for d in dialogs_snapshot() if not is_busy_dialog(d)]
        errors = [d for d in left if is_error_dialog(d)]
        for d in errors:
            log_tbc_error(d, "tbc_import")
        done_ok = not errors
        return {"imported": st["selected"],
                "importers": {f["name"]: f["importer"] for f in st["files"] if f["name"] in st["selected"]},
                "after": r.get("after"), "format_editor": steps, "waited_for_compute_s": waited,
                "popups_left": left, "errors": errors,
                "note": "TBC copied the imported file(s) into the project folder."}
    finally:
        # Close the pane, except while a TBC error popup is up: then everything stays as it is for the user
        if act == "scan" or done_ok or not [d for d in dialogs_snapshot() if is_error_dialog(d)]:
            _close_pane()


# ---------------------------------------------------------------------------
# License profile: which commands THIS user's license allows (users differ)
# ---------------------------------------------------------------------------
# License profiles are per-user, per-machine data: they live OUTSIDE the repo/knowledge base, in
# %LOCALAPPDATA%\TBC-MCP\license (override the base folder with TBC_MCP_USER_DIR), so they are never shared.
USER_DIR = os.environ.get("TBC_MCP_USER_DIR") or os.path.join(
    os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "TBC-MCP")
LICENSE_DIR = os.path.join(USER_DIR, "license")
# In-memory cache of this server run's profile and when it was last confirmed (time.time())
_lic = {"profile": None, "checked": 0.0}


def license_profile(refresh=False):
    """The current license profile. Built once per server run, saved to
    %LOCALAPPDATA%\\TBC-MCP\\license\\<fingerprint>.json (this machine only, never in the repo).
    Profiles are keyed by a hash of the license key + licensed features; no user names or emails are stored.

    More precisely: built on the FIRST call in each server run (bridge_status, tbc_license, or the license
    flags of tbc_skills search/read), not at process start.
    refresh: True = rebuild now (tbc_license action=refresh).
    Caching: within 600 s (10 min) of the last check the in-memory profile is returned without asking TBC.
    After that the fingerprint is asked again (ipy/license.py fingerprint: SHA-256 of TBC's license key id and
    the licensed feature names, first 16 hex digits); an unchanged license reloads its saved file, a changed
    license (new fingerprint) gets a new profile built and saved.
    Returns the profile dict from license.profile ("fingerprint", "key_type", "subscription_expires",
    "maintenance_expires", "features_licensed", "features_unlicensed", "commands": {key: {"licensed",
    "caption", "needs_any_of"}}) plus "created", "summary" (counts) and, when it was built in this call,
    "_new": True (in memory only).
    Side effects: one or two read-only bridge calls; writes the profile file under LICENSE_DIR; registers the
    fingerprint with P.add_private so it never appears in a shared project note.
    Raises BridgeError when TBC is not reachable.
    """
    now = time.time()
    if _lic["profile"] is None:
        refresh = True  # every new MCP server instance rebuilds the profile (takes ~0.5 s), so it is always current
    if _lic["profile"] is not None and not refresh and now - _lic["checked"] < 600:
        return _lic["profile"]
    fp = run_ipy("license", "fingerprint", {})["fingerprint"]
    P.add_private(fp, "a license detail")  # license data never goes into shared facts or practices
    path = os.path.join(LICENSE_DIR, fp + ".json")
    prof = None
    if os.path.exists(path) and not refresh:
        try:
            with open(path, "r", encoding="utf-8") as f:
                prof = json.load(f)
        except ValueError:
            prof = None  # damaged file: rebuild it below
    if prof is None:
        log("building license profile %s for this MCP instance" % fp)
        prof = run_ipy("license", "profile", {})  # every command's license status, about 0.5 s inside TBC
        prof["created"] = time.strftime("%Y-%m-%d %H:%M:%S")
        cmds = prof.get("commands", {})
        prof["summary"] = {"commands_total": len(cmds),
                           "commands_licensed": sum(1 for v in cmds.values() if v.get("licensed")),
                           "commands_not_licensed": sum(1 for v in cmds.values() if v.get("licensed") is False),
                           "features_licensed": len(prof.get("features_licensed", [])),
                           "features_not_licensed": len(prof.get("features_unlicensed", []))}
        os.makedirs(LICENSE_DIR, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(prof, f, indent=1, ensure_ascii=False)
        prof["_new"] = True  # set after saving, so the file never carries it
    _lic["profile"], _lic["checked"] = prof, now
    return prof


def licensed_map():
    """{command key (lower): True/False/None} from the cached profile, or {} if TBC isn't reachable.

    Used to flag knowledge that mentions unlicensed commands (annotate_license, t_skills read). An empty dict
    means "unknown", and callers then skip the license flags rather than fail.
    """
    try:
        return dict((k.lower(), v.get("licensed")) for k, v in license_profile().get("commands", {}).items())
    except BridgeError:
        return {}


def t_license(a):
    """Tool tbc_license: what THIS user's TBC license allows.

    a: {"action": "summary" (default) | "refresh" | "check" | "unlicensed", "keys": [command keys] (check),
        "contains": filter on key or caption (unlicensed), "limit": max rows (unlicensed, default 200)}.
    summary / refresh: fingerprint, dates, feature list with expiry and command counts (refresh rebuilds the
            profile first).
    check:  a LIVE check of the given keys (command_ui.license), not the cached profile.
    unlicensed: commands whose cached status is licensed=False, optionally filtered.
    Every action loads the profile first (license_profile), so all of them need TBC. Read-only in TBC;
    refresh rewrites the local profile file.
    """
    act = a.get("action", "summary")
    p = license_profile(refresh=(act == "refresh"))
    cmds = p.get("commands", {})
    if act in ("summary", "refresh"):
        return {"fingerprint": p.get("fingerprint"), "profile_created": p.get("created"), "new_profile": bool(p.get("_new")),
                "key_type": p.get("key_type"), "subscription_expires": p.get("subscription_expires"),
                "maintenance_expires": p.get("maintenance_expires"), "summary": p.get("summary"),
                "features_licensed": [(f.get("name"), f.get("expires")) for f in p.get("features_licensed", [])],
                "features_not_licensed": p.get("features_unlicensed", []),
                "note": "Command availability is also checked live before every command runs."}
    if act == "check":
        out = {}
        live = run_ipy("command_ui", "license", {"keys": a["keys"]})  # live, same check as before every command
        for k in a["keys"]:
            out[k] = live.get(k)
        return {"commands": out}
    if act == "unlicensed":
        f = (a.get("contains") or "").lower()
        rows = [{"key": k, "caption": v.get("caption"), "needs_any_of": v.get("needs_any_of")}
                for k, v in sorted(cmds.items()) if v.get("licensed") is False and (not f or f in k.lower() or f in (v.get("caption") or "").lower())]
        return {"count": len(rows), "commands": rows[:int(a.get("limit", 200))]}
    raise BridgeError("action must be summary, refresh, check or unlicensed")


# A command key written in a skill as inline code: a backticked word that starts with a letter and is 3-61
# letters, digits, '_' or '.' long, e.g. `addpoint`. Every match is looked up in licensed_map(); only words that
# ARE command keys there and are unlicensed get flagged, so other backticked words are harmless.
CMD_REF_RE = re.compile(r"`([A-Za-z][A-Za-z0-9_.]{2,60})`")


def annotate_license(results):
    """Flag knowledge hits that rely on commands this user's license doesn't include.

    results: K.search hits (dicts with "type": "command" | "lesson" | "skill" | "script"). Mutated in place
    and returned:
      command hits get "licensed" (True / False / None),
      lesson hits whose topic is a command key get "licensed",
      skill hits get "unlicensed_commands_mentioned" (backticked command keys the license lacks; reads the skill).
    Returns the results unchanged when the license is unknown (TBC not reachable).
    """
    lm = licensed_map()
    if not lm:
        return results
    for h in results:
        if h.get("type") == "command":
            h["licensed"] = lm.get(str(h.get("key", "")).lower())
        elif h.get("type") == "lesson":
            if h.get("topic", "").lower() in lm:
                h["licensed"] = lm.get(h["topic"].lower())
        elif h.get("type") == "skill":
            try:
                body = K.read_skill(h["name"])
            except K.KnowledgeError:
                continue
            bad = sorted(set(m for m in CMD_REF_RE.findall(body) if lm.get(m.lower()) is False))
            if bad:
                h["unlicensed_commands_mentioned"] = bad
    return results


# ---------------------------------------------------------------------------
# Running TBC release, bridge status, user preferences
# ---------------------------------------------------------------------------
# Cache of tbc_version() for this server run
_ver = {"value": None}
# VERSION_CODE: path of the running TBC executable and its ProductVersion (the build, e.g. 44.0.9666.28609)
VERSION_CODE = r"""
from System.Diagnostics import Process, FileVersionInfo
p = Process.GetCurrentProcess().MainModule.FileName
result = {'exe': p, 'build': str(FileVersionInfo.GetVersionInfo(p).ProductVersion)}
"""


def release_name(dv):
    """A TBC release from the DisplayVersion of its install record: "26.10" -> "2026.10", "26.20.1" -> "2026.20.1" (two
    digits, dot, digits, an optional service-pack number); any other format is kept as it is."""
    return ("20" + dv) if re.match(r"^\d\d\.\d+(\.\d+)?$", dv) else dv


def tbc_version(refresh=False):
    """{'release': '2026.10', 'build': '44.0.9666.28609'} of the running TBC. The build comes from the running exe;
    the release name (e.g. 26.10 -> 2026.10) from Windows' install record for that folder. Cached per server run.

    refresh: True = ask TBC again instead of using the cache.
    The install record is the Uninstall registry entry (HKLM, 64- and 32-bit views) whose DisplayName starts
    with "Trimble Business Center" (help packages excluded) and whose InstallLocation is the running exe's
    folder. Its DisplayVersion "NN.N" becomes "20NN.N"; without such an entry the release is "build <build>".
    Side effect: K.set_tbc_version(...) so everything knowledge.py writes from now on is stamped with this
    release (skills, lessons, scripts, panel layouts) and version notes compare against it.
    Raises BridgeError when TBC is not reachable (callers that only stamp knowledge ignore it).
    """
    if _ver["value"] and not refresh:
        return _ver["value"]
    info = call_bridge("execute_python", {"code": VERSION_CODE, "transaction": False, "intent": "read"}, timeout=30)["result"]
    release = None
    try:
        import winreg  # Windows-only module: elsewhere the release falls back to the build
        folder = os.path.dirname(info["exe"]).rstrip("\\").lower()
        for root in (r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
                     r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"):
            try:
                k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, root)
            except OSError:
                continue
            for i in range(winreg.QueryInfoKey(k)[0]):  # [0] = number of subkeys (one per installed product)
                try:
                    sk = winreg.OpenKey(k, winreg.EnumKey(k, i))
                    name = winreg.QueryValueEx(sk, "DisplayName")[0]
                    loc = str(winreg.QueryValueEx(sk, "InstallLocation")[0]).rstrip("\\").lower()
                    if name.startswith("Trimble Business Center") and "help" not in name.lower() and loc == folder:
                        release = release_name(str(winreg.QueryValueEx(sk, "DisplayVersion")[0]))
                except OSError:
                    continue  # entries without DisplayName / InstallLocation are skipped
    except ImportError:
        pass
    v = {"release": release or ("build " + info["build"]), "build": info["build"]}
    _ver["value"] = v
    K.set_tbc_version(v["release"], v["build"])
    return v


def t_bridge_status(a):
    """Tool bridge_status: is the bridge reachable, which TBC is running, and this user's license summary.

    Returns the bridge's ping answer ({"pong", "bridge_version", "in_tbc", "import_errors"}) plus
      "tbc":     {"release", "build", "knowledge_baseline", "note"} - note is set when the running release is
                 not the knowledge base's baseline (2026.10), telling the AI to ADD knowledge, never delete;
      "license": fingerprint, new_profile, summary, subscription_expires (builds the profile on first use).
    Each extra part reports {"error": ...} instead of failing the call. Raises BridgeError only when the ping
    itself fails (bridge not running: the message tells the user how to start it). Read-only in TBC.
    """
    r = call_bridge("ping", timeout=10)  # short timeout: a status check should answer quickly
    if isinstance(r, dict) and r.get("authorized") is False:
        # bridge 0.3.0 answers a request without the right key with a limited ping only
        raise BridgeError(r.get("note") or "This TBC session only accepts requests that carry its session key.",
                          code="TBC.AUTH_REQUIRED", outcome="not_started")
    r["server_version"] = SERVER_VERSION
    try:
        s = bridge_endpoint()
        r["session"] = SESS.public(s)
        others = [SESS.public(x) for x in SESS.list_sessions(pid_alive) if x["port"] != s["port"]]
        if others:
            r["other_sessions"] = others
    except BridgeError:
        pass
    bv = version_tuple(r.get("bridge_version"))
    if bv < version_tuple(BRIDGE_EXPECTED):
        r["version_warning"] = (
            "The bridge macro in TBC is %s and this MCP server is %s (made for bridge %s). Ask the user to install the "
            "macro that came with this server: close TBC, run install_macro.ps1 (it asks for admin rights), start TBC "
            "and turn the AI connection on. %s" % (
                r.get("bridge_version"), SERVER_VERSION, BRIDGE_EXPECTED,
                "Until then there is no session key, no AI permission level, no password, no TBC MCP ribbon tab and no "
                "read-only queries." if bv < (0, 3, 0) else
                "It has fixes that keep a bad request from closing TBC and make the user's controls stricter."))
    elif bv[:2] > version_tuple(BRIDGE_EXPECTED)[:2]:
        r["version_warning"] = ("The bridge macro in TBC (%s) is newer than this MCP server expects (%s): update the MCP "
                                "server to the same release and restart the AI app." % (r.get("bridge_version"), BRIDGE_EXPECTED))
    r["knowledge"] = {"learned": K.USER_ROOT, "shared": K.shared_dir()}
    try:
        v = tbc_version()
        r["tbc"] = dict(v, knowledge_baseline=K.BASELINE_RELEASE,
                        note=None if v["release"] == K.BASELINE_RELEASE else
                        "The knowledge base was verified on TBC %s. Check recipes still work on %s; ADD a section for %s "
                        "where they differ, never delete the %s information." % (K.BASELINE_RELEASE, v["release"], v["release"], K.BASELINE_RELEASE))
    except BridgeError as ex:
        r["tbc"] = {"error": str(ex)[:200]}
    try:
        p = license_profile()
        r["license"] = {"fingerprint": p.get("fingerprint"), "new_profile": bool(p.get("_new")), "summary": p.get("summary"),
                        "subscription_expires": p.get("subscription_expires"),
                        "hint": "tbc_license action=summary for features; unlicensed commands are refused automatically"}
    except BridgeError as ex:
        r["license"] = {"error": str(ex)[:200]}
    return r


def t_session(a):
    """Tool tbc_session: the TBC windows with the AI connection on (sessions.py), choosing one, unlocking one.

    a: {"action": "list" (default) | "use" | "unlock", "session_number", "password"}.
    list:   every running session (number, port, TBC pid, bridge version, password required / unlocked, chosen),
            never a key. use: work in that session from now on (this chat's server only). unlock: send the
            password the user gave to the session's bridge (method unlock_session); the grant it returns is kept in
            memory and sent with every later request. The password itself is never kept or logged.
    Raises BridgeError (TBC.OBJECT_NOT_FOUND, TBC.PASSWORD_WRONG, TBC.PASSWORD_LOCKED ...).
    """
    act = a.get("action", "list")
    if act == "list":
        ss = SESS.list_sessions(pid_alive)
        out = {"sessions": [SESS.public(s) for s in ss], "chosen_session": SESS.chosen(),
               "sessions_folder": SESS.sessions_dir()}
        if not ss:
            leg = SESS.legacy_session(pid_alive)
            if leg and not leg.get("stale"):
                out["legacy_bridge"] = SESS.public(leg)
                out["note"] = ("One TBC runs the older bridge macro %s (no sessions, key, permissions or password): it "
                               "is used as it is. Ask the user to install the new macro." % leg.get("bridgeVersion"))
            else:
                out["note"] = ("No TBC window has the AI connection on: ask the user to turn it on (TBC MCP ribbon tab "
                               "> AI Connection, or Macros > MCP > MCP Bridge).")
        elif len(ss) > 1 and SESS.chosen() is None:
            out["note"] = ("Several TBC windows have the AI connection on: ask the user which session number to work "
                           "in (it is on the TBC MCP ribbon tab), then action=use.")
        return out
    if act == "use":
        if a.get("session_number") is None:
            raise BridgeError("session_number is required for action=use", code="TBC.INVALID_INPUT")
        try:
            s = SESS.use(int(a["session_number"]), pid_alive)
        except SESS.SessionProblem as ex:
            raise BridgeError(str(ex), code=ex.code)
        return {"using": s, "note": "Every TBC call of this chat now goes to session %s." % s["sessionNumber"]}
    if act == "unlock":
        pw = a.get("password")
        if not pw:
            raise BridgeError("password is required: ask the user for the password set on the TBC MCP ribbon tab.",
                              code="TBC.INVALID_INPUT")
        if a.get("session_number") is not None:
            try:
                SESS.use(int(a["session_number"]), pid_alive)
            except SESS.SessionProblem as ex:
                raise BridgeError(str(ex), code=ex.code)
        s = bridge_endpoint()
        r = call_bridge("unlock_session", {"password": pw}, timeout=15)
        SESS.remember_grant(s["key"], (r or {}).get("grant"))
        return {"unlocked": True, "session_number": s.get("sessionNumber"),
                "note": "Unlocked for this chat's server until TBC turns the connection off or the password changes. "
                        "Don't write the password anywhere."}
    raise BridgeError("action must be list, use or unlock", code="TBC.INVALID_INPUT")


def t_report(a):
    """Tool tbc_report: big answers kept for an hour (answers.py). list -> the kept answers; page -> one page of
    one (report, path = JSON pointer such as /points, offset, limit up to 1000). Local only."""
    act = a.get("action", "list")
    if act == "list":
        return {"reports": A.REPORTS.list(),
                "note": "Answers of 32 KB or more are kept for an hour while this server runs."}
    if act == "page":
        if not a.get("report"):
            raise BridgeError("report is required (from the cut answer, or action=list)", code="TBC.INVALID_INPUT")
        try:
            return A.page(a["report"], a.get("path", ""), a.get("offset", 0), a.get("limit", 100))
        except KeyError as ex:
            raise BridgeError(str(ex).strip("'\""), code="TBC.OBJECT_NOT_FOUND")
        except ValueError as ex:
            raise BridgeError(str(ex), code="TBC.INVALID_INPUT")
    raise BridgeError("action must be list or page", code="TBC.INVALID_INPUT")


def t_preferences(a):
    """Tool tbc_preferences: the user's standing rules (built-in knowledge/preferences.json merged with the learned
    preferences.json, via knowledge.py).

    a: {"action": "list" (default) | "add" | "update" | "remove", "text", "topic", "id"}.
    Local only, TBC is not touched. The preferences reach every AI chat with the working_safely_in_tbc skill, or with
    the first tool result when the AI didn't read it (briefing_for). Raises K.KnowledgeError for bad input.
    """
    act = a.get("action", "list")
    if act == "list":
        r = {"preferences": K.list_prefs(), "file": K.PREFS,
             "note": "Built-in preferences ship with TBC MCP; the user's own are kept in 'file' and win over them."}
        if K.prefs_problem():
            r["problem"] = K.prefs_problem()
        return r
    if act == "add":
        return K.add_pref(a["text"], a.get("topic"))
    if act == "update":
        return K.update_pref(a["id"], a["text"])
    if act == "remove":
        return K.remove_pref(a["id"])
    raise K.KnowledgeError("action must be list, add, update or remove")


# ---------------------------------------------------------------------------
# Project knowledge shared with Civil 3D MCP and Project Analyzer (projects.py)
# ---------------------------------------------------------------------------
# A job is matched by folder: the open .vce belongs to the job whose linked folder contains it (projects.py).
# So the server needs the full path of the project open in TBC, cached here: {"path": str or None, "at": time}.
_active = {"path": None, "at": 0.0}
ACTIVE_PATH_CODE = "result = str(prj.ProjectName)"   # TBC 2026: ProjectName is the full .vce path


def active_project_path(refresh=False):
    """Full path of the project open in TBC, or None (no project, unsaved, or TBC unreachable). Cached for 30 s so
    attaching project notes costs at most one small bridge call per half minute.

    refresh: True = ask TBC now (t_project_notes does, so a project just opened is seen).
    Never raises: a bridge error counts as "no project". One read-only execute_python call (15 s timeout).
    """
    if not refresh and time.time() - _active["at"] < 30:
        return _active["path"]
    try:
        path = call_bridge("execute_python", {"code": ACTIVE_PATH_CODE, "transaction": False, "intent": "read"}, timeout=15).get("result")
    except BridgeError:
        path = None
    remember_active_path(path)
    return _active["path"]


def remember_active_path(path):
    """Store `path` as the open project's path (and restart the 30 s cache). Anything that is not an absolute
    path (None, "", a bare name of an unsaved project) is stored as None, so it can't match a job folder."""
    _active["path"] = path if path and os.path.isabs(str(path)) else None
    _active["at"] = time.time()


def with_project_notes(result, path=None):
    """Adds a short overview of the open project's job (project database) to a result, once per project per server run.

    result: a tool result; only dicts are touched (anything else is returned as is).
    path:   the .vce path if the caller already knows it, else active_project_path() is used.
    Adds "project_notes" (from P.notes_once: a short overview of the job's project database) the first
    time a job is seen in this server run; later calls add nothing. Called from project_info, command_ui_open
    and execute_python results, so the AI meets the job's facts early without asking.
    Never raises (notes are advice); may cost one bridge call (active_project_path).
    """
    if not isinstance(result, dict):
        return result
    try:
        notes = P.notes_once(path or active_project_path())
    except Exception:
        notes = None  # project notes are advice; never fail a call because of them
    if notes:
        result["project_notes"] = notes
    return result


def t_project_info(a):
    """Tool project_info: the bridge's project summary (name, path, units, counts, modified flag ...).

    Also refreshes the cached project path from the answer (no extra bridge call) and adds the job's shared
    "project_notes" the first time per project. Read-only in TBC.
    """
    info = call_bridge("project_info")
    if isinstance(info, dict):
        remember_active_path(info.get("path"))
        with_project_notes(info, _active["path"])
    return info


def t_execute_python(a):
    """Tool execute_python (only registered when ALLOW_PYTHON): run IronPython 3.4 code inside TBC.

    a: {"code": str, "transaction": bool (default True in the bridge: one undo step, rolled back on error)}.
    Passed to the bridge through call_bridge_watched (a popup TBC opens meanwhile is answered if it is a known
    information popup, else reported). Returns {"stdout": last 20000 chars of print output, "result": the code's
    `result` variable} plus "related_lessons" (lessons about TBC command keys named in the code,
    K.lessons_relevant_to) and, first time per project, "project_notes".
    Changes TBC: whatever the code does - the escape hatch, with full SDK access.
    read_only=true runs the code as a query instead: inside a transaction that is always rolled back (bridge
    0.3.0), allowed at every AI permission level; otherwise it is code that may change the project, which the
    ribbon allows only at "Edit + Python".
    """
    if a.get("read_only"):
        bv = bridge_version(bridge_endpoint())
        if version_tuple(bv) < (0, 3, 0):
            raise BridgeError("read_only needs bridge 0.3.0 or newer (this TBC runs %s, which can't roll the code back). "
                              "Run it without read_only, or ask the user to install the new macro (install_macro.ps1, "
                              "then restart TBC)." % (bv or "an older bridge"),
                              code="TBC.NEEDS_NEWER_BRIDGE")
        r = call_bridge("execute_python", {"code": a.get("code", ""), "transaction": True, "rollback": True,
                                           "intent": "query"})
    else:
        p = dict(a, intent="code")
        p.pop("read_only", None)
        r = call_bridge_watched("execute_python", p)  # code that changes the project can make TBC open a popup
    if isinstance(r, dict):
        lessons = K.lessons_relevant_to(a.get("code", ""))
        if lessons:
            r["related_lessons"] = lessons
        with_project_notes(r)
    return r


PROJECT_ACTIONS = ("list", "overview", "search", "file", "entity", "timeline", "locate", "latest", "checks",
                   "changes", "link", "unlink", "add", "update", "remove", "files", "read", "lessons", "lesson_read",
                   "lesson_write")


def t_project_notes(a):
    """Tool tbc_project_notes: one job in the suite's project database shared with Civil 3D MCP and Project
    Analyzer (projects.py; <shared>\\projects\\<slug>.db, <shared> from PROJECT_KNOWLEDGE_DIR).

    a: {"action": one of PROJECT_ACTIONS (default list), "project": job name (omit = the job the open .vce belongs
        to), plus per action: query + limit (search), file + max_chars (file, read; read also offset), name (entity), from / to
        (timeline), path (locate), name + near (latest), severity + kind + limit (checks), since + file + limit
        (changes), folder (link, unlink), note + topics + date + key + confidence + supersedes + source (add; update
        takes note and the same optional fields), id (update, remove), limit (list), file + offset + max_chars
        (lesson_read), file + content (lesson_write)}.
    Which job: a named project is used as is (no TBC call), except for link and add, where the open .vce gives the
    default folder and the fact's source; otherwise the open project's path is fetched fresh from TBC and matched by
    folder. Each action is one projects.py call (see there for the rules: TBC changes only its own facts and
    folders, private values such as the bridge token and license fingerprint are refused, reference formats).
    Writes the project database for link/unlink/add/update/remove, and one document in the job's Job Lessons
    folder for lesson_write; every other action opens the database read only. Raises
    K.KnowledgeError (also for a busy or damaged database, with what to do).
    """
    act = a.get("action", "list")
    name = a.get("project")
    if act not in PROJECT_ACTIONS:
        raise K.KnowledgeError("action must be one of: %s" % ", ".join(PROJECT_ACTIONS))
    if act == "unlink":
        return P.unlink(name, a.get("folder"))
    # a named project needs no TBC; otherwise the project open in TBC picks it (link: its folder is the default;
    # add: the open project is the fact's source)
    path = None if name and act not in ("link", "add") else active_project_path(refresh=True)
    if act == "list":
        return P.list_notes(name, path, int(a.get("limit", 100)))
    if act == "overview":
        return P.overview(name, path)
    if act == "search":
        return P.search(a.get("query"), name, path, int(a.get("limit", 20)))
    if act == "file":
        return P.file_info(a.get("file"), name, path, int(a.get("max_chars", P.FILE_TEXT_CHARS)))
    if act == "entity":
        return P.entity(a.get("name"), name, path, int(a.get("limit", 50)))
    if act == "timeline":
        return P.timeline(name, path, a.get("from"), a.get("to"), int(a.get("limit", 200)))
    if act == "locate":
        return P.locate(a.get("path"), name, path)
    if act == "latest":
        return P.latest(a.get("name"), name, path, a.get("near"))
    if act == "checks":
        return P.checks(name, path, a.get("severity"), a.get("kind"), int(a.get("limit", 50)))
    if act == "changes":
        return P.changes(name, path, a.get("since"), a.get("file"), int(a.get("limit", 50)))
    if act == "link":
        if not name:
            raise K.KnowledgeError("project (a name) is required to link a folder")
        return P.link(name, a.get("folder"), path)
    fields = {k: a.get(k) for k in ("topics", "date", "key", "confidence")}
    if act == "add":
        return P.add_note(a.get("note"), name, path, supersedes=a.get("supersedes"), source=a.get("source"), **fields)
    if act == "update":
        return P.update_note(a.get("id"), a.get("note"), name, path, **fields)
    if act == "remove":
        return P.remove_note(a.get("id"), name, path)
    if act == "files":
        return P.project_files(name, path)
    if act == "lessons":
        return P.lessons(name, path)
    if act == "lesson_read":
        return P.read_lesson(a.get("file"), name, path, int(a.get("max_chars", P.MAX_LESSON_READ)), int(a.get("offset", 0)))
    if act == "lesson_write":
        return P.write_lesson(a.get("file"), a.get("content"), name, path)
    return P.read_file(a.get("file"), name, path, int(a.get("max_chars", P.MAX_READ_CHARS)), int(a.get("offset", 0)))  # read


def t_practices(a):
    """Tool tbc_practices: good practices shared by the suite (<shared>\\practices.json, practices.py).

    a: {"action": "list" (default) | "search" | "add" | "update" | "remove", "query", "text", "topics", "id",
        "include_retired" (list), "limit" (search)}. Only practices with source "tbc" can be updated or removed
    (remove sets "retired"). Local file only, TBC is not touched. Raises K.KnowledgeError.
    """
    act = a.get("action", "list")
    if act == "list":
        return PR.list_practices(bool(a.get("include_retired")))
    if act == "search":
        return PR.search(a.get("query"), int(a.get("limit", 20)))
    if act == "add":
        return PR.add(a.get("text"), a.get("topics"))
    if act == "update":
        return PR.update(a.get("id"), a.get("text"), a.get("topics"))
    if act == "remove":
        return PR.remove(a.get("id"))
    raise K.KnowledgeError("action must be list, search, add, update or remove")


def t_memory(a):
    """Tool tbc_memory: general lessons learned about TBC (memory/lessons.jsonl, built-in and learned, via knowledge.py).

    a: {"action": "list" (default) | "add" | "search" | "delete", "text", "topic", "command", "tags",
        "query", "id", "limit" (search, 20)}.
    add:    K.add_lesson (duplicates are returned "unchanged"; knowledge.py refuses job-specific details). The
            lesson's topic is `command` when given (lessons reach a command by their topic: remembered_for_command,
            check_known_danger, lessons_relevant_to), and a separate `topic` is then kept as a tag; else `topic`.
            With `command` the text is also stored as a note on that command's recorded panel, so it shows next
            time the command is opened. A lesson containing
            DANGER_WORDS makes check_known_danger require confirm=true for its topic: the answer says so.
    search / list: lessons (and recorded commands for search); list also says how many lines of the learned
            lessons.jsonl couldn't be read (skipped_lines).
    delete: K.delete_lesson (knowledge.py only allows deleting lessons of the running release).
    add and delete first look up the running TBC release (tbc_version) for knowledge.py. Local files only.
    """
    act = a.get("action", "list")
    if act in ("add", "delete"):
        try:
            tbc_version()  # lessons are stamped with (and protected by) the running release
        except BridgeError:
            pass
    if act == "add":
        tags = list(a.get("tags") or [])
        if a.get("command") and a.get("topic") and a["topic"].strip().lower() != a["command"].strip().lower():
            tags.append(a["topic"])  # the command key becomes the topic; keep the given topic as a tag
        rec = K.add_lesson(a["text"], a.get("command") or a.get("topic"), tags)
        if rec.get("action") == "unchanged":
            return rec  # already recorded: don't add the command note a second time either
        if a.get("command"):
            try:
                K.add_command_note(a["command"], a["text"])
            except K.KnowledgeError as ex:  # the lesson itself is saved
                rec["command_note"] = "The lesson is saved, but not as a note on the command's panel: %s" % ex
        # Warn the AI when this lesson will turn on the confirm=true gate (check_known_danger)
        hit = [w for w in DANGER_WORDS if w in a["text"].lower()]
        if hit:
            rec["note"] = ("This lesson contains %s: opening command '%s' will now require confirm=true. If that is not "
                           "intended, delete it and reword." % (hit, rec["topic"]))
        return rec
    if act == "search":
        return {"results": K.search(a["query"], ["lesson", "command"], int(a.get("limit", 20)))}
    if act == "list":
        r = {"lessons": K.list_lessons(a.get("topic"))}
        if K.skipped_lines():
            r["skipped_lines"] = ("%d line(s) of the learned lessons.jsonl couldn't be read and were left out (the file "
                                  "is %s)." % (K.skipped_lines(), K.MEMORY))
        return r
    if act == "delete":
        return K.delete_lesson(a["id"])
    raise K.KnowledgeError("action must be add, search, list or delete")


# ---------------------------------------------------------------------------
# SDK documentation search (offline, from the Macros SDK XML files)
# ---------------------------------------------------------------------------
# Parsed SDK docs, built on the first search_sdk_docs call and kept for the server run (None = not loaded yet)
_doc_index = None


def load_docs():
    """Index every member of the Macros SDK XML docs in SDK_DOCS (*.xml, .NET XML documentation format).

    Returns a list of tuples (assembly name, member id such as "T:Trimble.Vce.Coordinates.Point" or
    "M:...CreatePoint(...)", summary text, ["param: text", ...], returns text), whitespace collapsed.
    Files that do not parse or have no <assembly><name> are skipped. Cached in _doc_index (an empty list when
    the folder has no docs, so a missing folder is not searched again). Local only; logs the member count.
    """
    global _doc_index
    if _doc_index is not None:
        return _doc_index
    rows = []
    for fn in glob.glob(os.path.join(SDK_DOCS, "*.xml")):
        try:
            root = ET.parse(fn).getroot()
        except Exception:
            continue
        asm = root.findtext("assembly/name")
        if not asm:
            continue  # not a .NET XML doc file
        for m in root.iter("member"):
            s = m.find("summary")
            # itertext() includes text inside nested tags such as <see cref=...>; split/join collapses whitespace
            summary = " ".join("".join(s.itertext()).split()) if s is not None else ""
            params = ["%s: %s" % (p.get("name"), " ".join("".join(p.itertext()).split())) for p in m.findall("param")]
            r = m.find("returns")
            rows.append((asm, m.get("name", ""), summary, params,
                         " ".join("".join(r.itertext()).split()) if r is not None else ""))
    _doc_index = rows
    log("indexed %d SDK doc members from %s" % (len(rows), SDK_DOCS))
    return rows


def search_docs(query, kind=None, limit=40, detail=False):
    """Tool search_sdk_docs: search the offline Macros SDK reference. Returns plain text (not JSON).

    query:  regular expression, case-insensitive, matched against member ids; an invalid regex is searched
            for literally instead.
    kind:   "type" | "method" | "property" | "field" | "event" -> only ids starting with T: / M: / P: / F: / E:.
    limit:  max members listed (default 40); the total count is still reported.
    detail: (search_summaries) also match the summary text, and show params / returns for each hit.
    The header line reminds the AI that these docs are for an older SDK (v41, TBC 2024) and to verify members
    in the live TBC with execute_python + dir(). TBC is not touched.
    """
    rows = load_docs()
    if not rows:
        # TBC 2026.20 setups no longer install the Macros SDK: search the running TBC's own API instead (ipy/api.py)
        try:
            r = run_ipy("api", "search", {"query": query, "kind": kind, "limit": limit}) or {}
        except BridgeError as ex:
            return ("No SDK XML docs found in %s (set TBC_SDK_DOCS), and the live lookup needs TBC with the AI "
                    "connection on: %s" % (SDK_DOCS, str(ex)[:200]))
        head = ("%d match(es)%s in the RUNNING TBC's Trimble.* assemblies (live reflection: the Macros SDK docs "
                "aren't installed at %s, so there are no summaries; %d ids indexed%s)."
                % (r.get("total", 0), "" if r.get("total", 0) <= limit else ", showing first %d" % limit, SDK_DOCS,
                   r.get("indexed", 0), ", index built now" if r.get("built") else ""))
        return head + "\n\n" + "\n".join(r.get("ids") or [])
    try:
        pat = re.compile(query, re.I)
    except re.error:
        pat = re.compile(re.escape(query), re.I)  # e.g. "Point(" is not a valid regex: search it as plain text
    # .NET XML doc id prefixes: T: type, M: method, P: property, F: field, E: event
    kinds = {"type": "T:", "method": "M:", "property": "P:", "field": "F:", "event": "E:"}
    prefix = kinds.get(kind) if kind else None
    out, total = [], 0
    for asm, name, summary, params, ret in rows:
        if prefix and not name.startswith(prefix):
            continue
        if not (pat.search(name) or (detail and pat.search(summary))):
            continue
        total += 1
        if len(out) < limit:
            line = "[%s] %s" % (asm, name)
            if summary:
                line += "\n    " + summary[:400]
            if detail:
                for p in params:
                    line += "\n    param " + p[:200]
                if ret:
                    line += "\n    returns " + ret[:200]
            out.append(line)
    head = "%d match(es)%s. Note: docs are for SDK v41 (TBC 2024); verify against the live TBC with execute_python + dir()." % (
        total, "" if total <= limit else ", showing first %d" % limit)
    return head + "\n\n" + "\n".join(out)


# ---------------------------------------------------------------------------
# Tool definitions
# ---------------------------------------------------------------------------
# Everything the AI can call. Each entry is a tuple:
#   (name, description, JSON Schema of the arguments, handler(args dict) -> JSON-able result, MCP annotations)
# handle() serves tools/list from it and dispatches tools/call through TOOL_MAP. The description strings are what
# the AI reads to decide how to use a tool (several tests check their wording), so change them with care.
# Annotations are hints for the client: readOnlyHint (does not change the TBC project), destructiveHint (may
# change or remove existing data), openWorldHint.
# Handlers named t_* are defined above; lambdas are direct pass-throughs to a bridge method (h_<name> in
# tbc_macro/TbcMcpBridge.py) or to a panel-engine action, with no extra safety layer.

# Shared schema for the "units" argument: inputs and outputs in the project's display units unless "meters"
# (TBC stores coordinates in meters internally; tbc_api_basics)
UNITS = {"type": "string", "enum": ["display", "meters"], "default": "display",
         "description": "'display' = the project's display units (default), 'meters' = TBC internal units."}


def obj(props, required=None):
    """JSON Schema for an object with exactly these properties (additionalProperties false, so a misspelt
    argument is rejected by schema-checking clients) and the given required names. Builds schemas only."""
    s = {"type": "object", "properties": props, "additionalProperties": False}
    if required:
        s["required"] = required
    return s


TOOLS = [
    # name, description, schema, handler(args) -> result, annotations
    # --- Project and data: read tools (all talk to TBC through the bridge) ---
    # bridge_status -> t_bridge_status: ping + TBC release/build + license profile (built on first use)
    ("bridge_status", "Check whether the TBC bridge macro is running and reachable: the session, the bridge and server "
     "versions (version_warning when the macro needs updating), the AI permission level the user set on the ribbon, "
     "the running TBC release and this user's license profile (built on first use).",
     obj({}), t_bridge_status, {"readOnlyHint": True}),
    # tbc_session -> t_session: the TBC windows with the AI connection on (sessions.py), choose one, unlock one
    ("tbc_session", "The TBC windows that have the AI connection on (numbered sessions, shown on the TBC MCP ribbon "
     "tab). action=list: the sessions (never their keys). action=use session_number=N: work in that one from now on - "
     "when a call says several are on, ASK THE USER which number, don't guess. action=unlock password=...: when a "
     "call says the session has a password, ask the user for it and unlock once; never write the password anywhere.",
     obj({"action": {"type": "string", "enum": ["list", "use", "unlock"], "default": "list"},
          "session_number": {"type": "integer", "minimum": 1, "maximum": 10},
          "password": {"type": "string", "maxLength": 128}}),
     t_session, {"readOnlyHint": True, "openWorldHint": False}),
    # tbc_report -> t_report: page through an answer that was too big to send at once (answers.py)
    ("tbc_report", "Big answers: an answer over about 48 KB comes back cut (truncated: true, cut_lists says what was "
     "cut) and is kept for an hour. action=list: the kept answers; action=page report=<id> path=<JSON pointer of a "
     "list, e.g. /points> offset limit: read the rest.",
     obj({"action": {"type": "string", "enum": ["list", "page"], "default": "list"},
          "report": {"type": "string"}, "path": {"type": "string"},
          "offset": {"type": "integer", "minimum": 0, "default": 0},
          "limit": {"type": "integer", "minimum": 1, "maximum": 1000, "default": 100}}),
     t_report, {"readOnlyHint": True, "openWorldHint": False}),
    # project_info -> t_project_info: bridge h_project_info; also caches the .vce path and adds project_notes once
    ("project_info", "Summary of the project open in TBC: name, file, display units, point/layer counts, modified flag. "
     "The first time per project it also returns a short overview of the job's shared project database (project_notes), if any.",
     obj({}), t_project_info, {"readOnlyHint": True}),
    # list_entities -> bridge h_list_entities directly (walks the WorldView container tree; paging via limit/offset)
    ("list_entities", "List graphical objects in the project (recursively through containers) with serial, type, name and layer. "
     "Also returns counts by type. Use filters and paging for big projects.",
     obj({"type_contains": {"type": "string", "description": "Case-insensitive substring of the type name, e.g. 'Linestring', 'Model3D', 'Point'."},
          "name_contains": {"type": "string"},
          "layer": {"type": "string", "description": "Exact layer name."},
          "graphical_only": {"type": "boolean", "default": True},
          "limit": {"type": "integer", "default": 200}, "offset": {"type": "integer", "default": 0}}),
     lambda a: call_bridge("list_entities", a), {"readOnlyHint": True}),
    # get_entity -> t_get_entity: bridge h_get_entity + effective linestring elevations (LINE_ELEV_CODE)
    ("get_entity", "Inspect one object by serial number: all readable .NET properties, plus vertices for linestrings. "
     "'units' applies to the vertices only; the raw .NET properties are TBC's own values, in METERS whatever the "
     "project's display units.",
     obj({"serial": {"type": "integer"}, "property_filter": {"type": "string", "description": "Only properties whose name contains this."},
          "units": UNITS}, ["serial"]),
     t_get_entity, {"readOnlyHint": True}),
    # list_points / list_layers / list_surfaces / surface_elevation / get_selection -> bridge methods of the same
    # name, passed straight through
    ("list_points", "List project points with name, easting/northing/elevation, layer and feature code.",
     obj({"name_contains": {"type": "string"}, "layer": {"type": "string"}, "units": UNITS,
          "limit": {"type": "integer", "default": 500}, "offset": {"type": "integer", "default": 0}}),
     lambda a: call_bridge("list_points", a), {"readOnlyHint": True}),
    ("list_layers", "List layers with visibility, lock state, color and member count.",
     obj({"with_counts": {"type": "boolean", "default": True}}), lambda a: call_bridge("list_layers", a), {"readOnlyHint": True}),
    ("list_surfaces", "List surfaces (TINs) with vertex/triangle counts and elevation range.",
     obj({"units": UNITS}), lambda a: call_bridge("list_surfaces", a), {"readOnlyHint": True}),
    ("surface_elevation", "Sample a surface's elevation at one or more X(easting)/Y(northing) locations.",
     obj({"surface": {"description": "Surface name or serial number.", "type": ["string", "integer"]},
          "points": {"type": "array", "items": obj({"x": {"type": "number"}, "y": {"type": "number"}}, ["x", "y"])},
          "units": UNITS}, ["surface", "points"]),
     lambda a: call_bridge("surface_elevation", a), {"readOnlyHint": True}),
    ("get_selection", "Objects currently selected in TBC.",
     obj({"limit": {"type": "integer", "default": 500}}), lambda a: call_bridge("get_selection", a), {"readOnlyHint": True}),
    # set_selection -> bridge h_set_selection: changes what is selected in TBC, not the project data
    ("set_selection", "Replace TBC's selection with the given serial numbers (empty list clears it).",
     obj({"serials": {"type": "array", "items": {"type": "integer"}}}, ["serials"]),
     lambda a: call_bridge("set_selection", a), {"readOnlyHint": False, "destructiveHint": False}),
    # --- Commands ---
    # list_commands -> t_list_commands: bridge h_list_commands + a live license flag per command
    ("list_commands", "Search TBC's command list (keys usable with run_command / command_ui_open). Each entry says "
     "whether the current TBC license allows it (licensed=false commands are skipped automatically).",
     obj({"contains": {"type": "string"}, "limit": {"type": "integer", "default": 300}}),
     t_list_commands, {"readOnlyHint": True}),
    # run_command -> t_run_command: license check, danger confirm, wait_idle, pacing, then fire-and-forget launch
    ("run_command", "Launch a TBC command by key (as the user would from the ribbon). Checks the license first and "
     "refuses unlicensed commands instead of triggering TBC's license popups. Runs asynchronously.",
     obj({"key": {"type": "string"}, "args": {"type": "array", "items": {}},
          "confirm": {"type": "boolean", "default": False, "description": "Required for commands the knowledge base marks as acting immediately; only after the user agreed."}}, ["key"]),
     t_run_command, {"readOnlyHint": False, "destructiveHint": True}),  # any TBC command, some act immediately
    # --- Create and change ---
    # create_points -> t_create_points: next free numeric IDs; API path without feature codes, Create Point panel
    # with them
    ("create_points", "Create points. Point IDs are numeric by default: omit 'name' and the next free numbers after "
     "the project's highest numeric ID are used (or start at start_id). Put descriptions in 'feature_code' (e.g. EP, "
     "TOE), not in the ID. Without codes: fast API path, one undo step. With codes: entered through TBC's Create Point "
     "panel so TBC processes the codes (slower, ~1 s per point). Existing IDs are refused unless allow_duplicates.",
     obj({"points": {"type": "array", "items": obj({
         "name": {"type": "string", "description": "Point ID; omit for the next free number."},
         "easting": {"type": "number"}, "northing": {"type": "number"},
         "elevation": {"type": "number", "description": "Omit for a 2D point."},
         "feature_code": {"type": "string", "description": "Description/feature code, e.g. 'EP' or 'GRID'."},
         "layer": {"type": "string", "description": "Layer name (created if missing)."}}, ["easting", "northing"])},
         "start_id": {"type": "integer"}, "allow_duplicates": {"type": "boolean", "default": False},
         "units": UNITS}, ["points"]),
     t_create_points, {"readOnlyHint": False, "destructiveHint": False}),
    # create_linestring / create_layer / set_properties -> bridge methods of the same name; each runs inside one
    # "MCP: ..." transaction in the bridge, so it is one undo step in TBC. Those that place or change geometry go
    # through call_bridge_watched (a recalculation popup inside the request is answered or reported)
    ("create_linestring", "Create a straight-segment linestring from vertices (x=easting, y=northing, z optional).",
     obj({"vertices": {"type": "array", "minItems": 2, "items": obj({"x": {"type": "number"}, "y": {"type": "number"}, "z": {"type": "number"}}, ["x", "y"])},
          "name": {"type": "string"}, "layer": {"type": "string"}, "closed": {"type": "boolean", "default": False}, "units": UNITS},
         ["vertices"]),
     lambda a: call_bridge_watched("create_linestring", a), {"readOnlyHint": False, "destructiveHint": False}),
    ("create_layer", "Create a layer (or return the existing one with that name).",
     obj({"name": {"type": "string"}, "color": {"type": "string", "description": "HTML color, e.g. '#FF0000' or 'Red'."}}, ["name"]),
     lambda a: call_bridge("create_layer", a), {"readOnlyHint": False, "destructiveHint": False}),
    ("set_properties", "Set .NET properties on one or more objects, e.g. {\"Name\": \"EP\", \"Layer\": \"Edges\"}. "
     "'Layer' accepts a layer name; '*Color' accepts HTML colors. Values go in as TBC stores them: lengths, heights and "
     "elevations in METERS, not in the project's display units (convert first). Single undo step.",
     obj({"serial": {"type": "integer"}, "serials": {"type": "array", "items": {"type": "integer"}},
          "properties": {"type": "object"}}, ["properties"]),
     lambda a: call_bridge_watched("set_properties", a), {"readOnlyHint": False, "destructiveHint": True}),
    # delete_entities -> t_delete_entities: select + TBC's own Delete command (the bridge's raw removal method
    # refuses), refuses import records, verifies the objects are gone
    ("delete_entities", "Delete objects by serial number through TBC's own Delete command (select + Delete), then confirm they are gone. Works for layers too (select the layer serial). Ctrl+Z in TBC restores them. Import records (FileProperties, "
     "one per imported file) are refused: deleting them broke the next import on TBC 2026.10 - delete the imported data instead.",
     obj({"serials": {"type": "array", "items": {"type": "integer"}},
          "allow_import_records": {"type": "boolean", "default": False, "description": "only if the user asks"}}, ["serials"]),
     t_delete_entities, {"readOnlyHint": False, "destructiveHint": True}),
    # save_project -> bridge h_save_project (TrimbleOffice.TheOffice.CurrentProject.Save(); writes the .vce)
    ("save_project", "Save the current TBC project to disk.",
     obj({}), lambda a: call_bridge("save_project"), {"readOnlyHint": False, "destructiveHint": True}),
    # search_sdk_docs -> search_docs: the Macros SDK's local XML files; without the SDK, ipy/api.py asks the running TBC
    ("search_sdk_docs", "Search the TBC SDK API docs (the Macros SDK on this PC; without it, the running TBC is asked). 'query' is a regex matched against member ids like "
     "'T:Trimble.Vce.Coordinates.Point' or 'M:...Point.CreatePoint(...)'. Use with execute_python to do things the other tools can't.",
     obj({"query": {"type": "string"}, "kind": {"type": "string", "enum": ["type", "method", "property", "field", "event"]},
          "search_summaries": {"type": "boolean", "default": False, "description": "Also match summary text and show params/returns."},
          "limit": {"type": "integer", "default": 40}}, ["query"]),
     lambda a: search_docs(a["query"], a.get("kind"), int(a.get("limit", 40)), bool(a.get("search_summaries"))),
     {"readOnlyHint": True}),
]

# Shared schema for the "values" argument of command_ui_fill and tbc_dialogs fill (see t_command_ui_fill:
# an object is turned into an ordered list of pairs before it goes to TBC)
FIELD_VALUES = {"description": "Fields to fill, IN ORDER. Either an object {label_or_id: value} or a list of "
                               "[label_or_id, value] pairs. Match by the on-screen label (e.g. 'Northing', 'Point ID') "
                               "or the field id from command_ui_inspect. Type values as a user would (display units). Object-picker fields "
                               "(kind entity): pass {\"serial\": n} or an integer serial to link an existing object; any "
                               "string (e.g. a point ID like \"10500\") is typed as text for TBC to interpret. "
                               "Checkboxes take true/false; dropdowns take the option text.",
                "type": ["object", "array"]}

TOOLS += [
    # --- TBC command panels (the panel engine mcp_server/ipy/command_ui.py, run inside TBC) ---
    # command_ui_open -> t_command_ui_open: license/danger checks, idle wait, pacing, waits for the panel to settle,
    # records the layout to commands/ in the learned folder (the only "write" is to local know-how and opening a panel)
    ("command_ui_open", "Start a TBC command (key from list_commands) and return its panel: every field with its "
     "on-screen label, current value, dropdown options, and the buttons. Also returns what was remembered about this "
     "command from earlier sessions, and records the panel layout to the knowledge base.",
     obj({"key": {"type": "string"}, "wait_seconds": {"type": "number", "default": 15},
          "confirm": {"type": "boolean", "default": False, "description": "Required for commands marked as acting immediately; only after the user agreed."},
          "include_hidden": {"type": "boolean", "default": False, "description": "Include fields in collapsed/hidden sections."}},
         ["key"]),
     t_command_ui_open, {"readOnlyHint": False, "destructiveHint": False}),
    # command_ui_inspect -> t_command_ui_inspect: command_ui.state (+ popups); read-only in TBC
    ("command_ui_inspect", "Read the currently open command panel, a popup (scope='dialog:0'), or a docked pane "
     "(scope='pane:Layer Manager', 'pane:Properties', 'pane:Project Explorer', ...): fields, values, options, status "
     "messages, buttons, grids, any open popups, and the list of panes.",
     obj({"scope": {"type": "string", "description": "'command' (default), 'dialog:<index>' or 'pane:<title>'."},
          "include_hidden": {"type": "boolean", "default": False}, "include_text": {"type": "boolean", "default": True}}),
     t_command_ui_inspect, {"readOnlyHint": True}),
    # command_ui_fill -> t_command_ui_fill: idle wait, field-order guard, command_ui.fill, settle pause, ui_after
    ("command_ui_fill", "Fill fields in the open command panel like a user (types the value, then tabs out so TBC "
     "validates it), optionally press a button (e.g. 'Add', 'Apply', 'OK') afterwards; a disabled button is reported in "
     "errors, not pressed. Number boxes take only numbers; text replaces what a box holds. Returns each field's value as "
     "TBC now shows it plus what happened after the press (popups, status messages). Verify results with read tools.",
     obj({"values": FIELD_VALUES, "press": {"type": "string", "description": "Button text or id to press after filling."},
          "scope": {"type": "string"}, "stop_on_error": {"type": "boolean", "default": True},
          "wait_seconds": {"type": "number", "default": 1.0}}, ["values"]),
     t_command_ui_fill, {"readOnlyHint": False, "destructiveHint": True}),
    # command_ui_click -> t_command_ui_click: idle wait, asynchronous press inside TBC, ui_after
    ("command_ui_click", "Press a button in the open command panel (or a popup with scope='dialog:0'), then report "
     "popups/status.",
     obj({"button": {"type": "string"}, "scope": {"type": "string"}, "wait_seconds": {"type": "number", "default": 1.0}},
         ["button"]),
     t_command_ui_click, {"readOnlyHint": False, "destructiveHint": True}),
    # tbc_view -> t_view: ipy/view.py; screenshot refused when another app covers the view (privacy); the PNG is
    # attached to the result by handle(). Not read-only because set_extents moves the user's view.
    ("tbc_view", "What the user is looking at in TBC. action=info: the active Plan View's visible area (min/max/"
     "center/width/height, x=easting, y=northing) - use the center when the user says 'here' or 'where I'm "
     "looking'. action=screenshot: same plus an image of the view as the user sees it. action=set_extents: zoom to "
     "min/max (or zoom_extents=true) - e.g. to show the user a result; mention that you moved their view.",
     obj({"action": {"type": "string", "enum": ["info", "screenshot", "set_extents"], "default": "info"},
          "min": obj({"x": {"type": "number"}, "y": {"type": "number"}}, ["x", "y"]),
          "max": obj({"x": {"type": "number"}, "y": {"type": "number"}}, ["x", "y"]),
          "zoom_extents": {"type": "boolean", "default": False}, "units": UNITS,
          "max_width": {"type": "integer", "default": 1400}}),
     t_view, {"readOnlyHint": False, "destructiveHint": False}),
    # ui_grid -> t_ui_grid: command_ui grid_read / grid_set / grid_click (checkboxes are toggled by a real click)
    ("ui_grid", "Work with tables (grids) inside TBC panels and panes, e.g. the Layer Manager "
     "(scope='pane:Layer Manager', opened with run_command layermanager). action=read lists columns and rows; "
     "set edits a cell (text, checkbox, dropdown) through the grid's normal editing (read-only cells are refused); click delivers a genuine mouse "
     "click to one cell (for icon cells such as Layer Manager's red-X Delete column). Rows are matched by column "
     "values, e.g. row={\"LayerName\": \"MY_LAYER\"}, and must match exactly one row. Ask the user before deleting.",
     obj({"action": {"type": "string", "enum": ["read", "set", "click"], "default": "read"},
          "scope": {"type": "string", "description": "'command' (default), 'pane:<title>' or 'dialog:<index>'."},
          "grid": {"type": "string", "description": "Grid name if the panel has several."},
          "where": {"type": "object", "description": "read: only rows whose columns equal these values."},
          "row": {"description": "set/click: {column: value} identifying exactly one row, or a row index.", "type": ["object", "integer"]},
          "column": {"type": "string", "description": "Column name or header."},
          "value": {"description": "set: new value."}, "limit": {"type": "integer", "default": 200},
          "wait_seconds": {"type": "number", "default": 1.0}}),
     t_ui_grid, {"readOnlyHint": False, "destructiveHint": True}),
    # command_ui_close -> t_command_ui_close: idle wait, then command_ui.close (CloseCommand / CloseAll on TBC's command host)
    ("command_ui_close", "Close the open command panel (all=true closes every open command).",
     obj({"all": {"type": "boolean", "default": False}}),
     t_command_ui_close, {"readOnlyHint": False, "destructiveHint": False}),
    # tbc_dialogs -> t_tbc_dialogs: TBC popups (command_ui) and standard Windows dialogs (native_dialogs, Win32
    # from this process); safe_dismiss for action=dismiss; non-cancel buttons refused while a license popup is open
    ("tbc_dialogs", "List popups/message boxes TBC is showing (message text + buttons), click a button in one "
     "(e.g. 'Yes', 'No', 'OK'), fill fields in a dialog, or action=dismiss to back out safely (only presses "
     "Cancel, else Close, Abort or No, otherwise closes with X; license popups are always closed with X). Never press buttons on "
     "license popups other than to back out - licensing is the user's business.",
     obj({"action": {"type": "string", "enum": ["list", "click", "fill", "dismiss", "file"], "default": "list",
                     "description": "file: type 'path' into a standard Open/Save dialog's File name box and press Open/Save."},
          "path": {"type": "string"},
          "force": {"type": "boolean", "default": False, "description": "Allow a non-cancel button on a license popup (only if the user asked)."},
          "index": {"type": "integer", "default": 0}, "button": {"type": "string"},
          "native": {"type": "boolean", "default": False, "description": "Target a standard Windows dialog (from list output)."},
          "values": FIELD_VALUES, "press": {"type": "string"}, "wait_seconds": {"type": "number", "default": 1.0}}),
     t_tbc_dialogs, {"readOnlyHint": False, "destructiveHint": True}),
    # --- Knowledge (local files; TBC only for the license flags, the release stamp and script runs) ---
    # tbc_skills -> t_skills: knowledge.py skills + license annotations
    ("tbc_skills", "Knowledge base of documented TBC how-tos (*.skill.md). action=search looks across skills, saved "
     "scripts, lessons and remembered command panels - do this before starting a task. action=read returns a skill; "
     "action=save records a proven procedure (markdown body: when to use, steps or code, gotchas). Skills carry the "
     "TBC release(s) they were verified on (tbc_versions); a skill from another release cannot be overwritten: use "
     "action=append_version_section (name, body, optional release) to ADD a '## TBC <release>' section with what "
     "is different - the older release's text stays.",
     obj({"action": {"type": "string", "enum": ["list", "search", "read", "save", "append_version_section"], "default": "list"},
          "release": {"type": "string", "description": "append_version_section: TBC release (default: the running one)"},
          "query": {"type": "string"}, "kinds": {"type": "array", "items": {"type": "string", "enum": ["skill", "script", "lesson", "command"]}},
          "name": {"type": "string"}, "category": {"type": "string"}, "description": {"type": "string"},
          "body": {"type": "string"}, "requires_write": {"type": "boolean"}, "parameters": {"type": "array"},
          "overwrite": {"type": "boolean", "default": False}, "limit": {"type": "integer", "default": 15}}),
     t_skills, {"readOnlyHint": False, "destructiveHint": False}),
    # tbc_script -> t_script: saved scripts; save compile-checks in TBC's IronPython, run executes in TBC
    # (mode=write as one undo step). destructiveHint because a run can change the project.
    ("tbc_script", "Saved, reusable IronPython scripts that run inside TBC with typed parameters (available to the "
     "script as the dict `args`; same globals as execute_python). mode='read' runs as a query (always rolled back), "
     "'write' runs as one undo step that rolls back on error. Save a script once something works and is likely to be needed "
     "again; scripts are compile-checked on save. Destructive scripts should take a dry_run boolean defaulting to true.",
     obj({"action": {"type": "string", "enum": ["list", "read", "save", "run", "delete"], "default": "list"},
          "name": {"type": "string"}, "description": {"type": "string"},
          "mode": {"type": "string", "enum": ["read", "write"]},
          "parameters": {"type": "array", "items": obj({"name": {"type": "string"},
                                                       "type": {"type": "string", "enum": ["string", "number", "integer", "boolean", "array", "object"]},
                                                       "required": {"type": "boolean"}, "default": {}, "description": {"type": "string"}},
                                                      ["name", "type"])},
          "code": {"type": "string"}, "args": {"type": "object"}, "overwrite": {"type": "boolean", "default": False}}),
     t_script, {"readOnlyHint": False, "destructiveHint": True}),
    # --- Import / export (Home tab panes, driven through ipy/import_export.py + command_ui) ---
    # tbc_export -> t_export: writes a file on disk; the Export pane is closed again in every case
    ("tbc_export", "Export data with TBC's own Export pane (Home > Export). action=formats lists the exporters per "
     "category (GIS, Construction, CAD, Custom, Points, Survey, Point Cloud, Mobile Mapping, Corridor). action=export: "
     "category + format (exporter name exactly as listed) + serials (objects to export) + path (FULL file path; never "
     "the project folder unless the user asks) [+ settings: [[field, value], ...] for exporter options]. Returns the "
     "file size. Never uses Remote Save (online). Examples: Custom 'P,N,E,elev,Code' (points CSV), CAD 'DXF exporter', "
     "Construction 'LandXML exporter'.",
     obj({"action": {"type": "string", "enum": ["formats", "export"], "default": "export"},
          "category": {"type": "string"}, "format": {"type": "string"},
          "serials": {"type": "array", "items": {"type": "integer"}}, "path": {"type": "string"},
          "settings": {"type": "array", "items": {"type": "array"}}, "overwrite": {"type": "boolean", "default": False},
          "wait_seconds": {"type": "number", "default": 3}}),
     t_export, {"readOnlyHint": False, "destructiveHint": False}),
    # tbc_import -> t_import: scan is harmless; import needs confirm=true. allow_cad is accepted but not used by
    # the handler (kept so older callers' arguments still validate).
    ("tbc_import", "Import files with TBC's own Import pane (Home > Import). action=scan: folder -> each file with the "
     "importer TBC detected (CHECK it, e.g. a P,N,E CSV can be detected as P,E,N). action=import: folder + files + "
     "confirm=true (ask the user first: importing changes the project and TBC COPIES each file into the project "
     "folder). Custom/CSV formats open TBC's Import Format Editor wizard; its Import button is pressed for you. Waits "
     "for Compute Project. Imported points go to the default Points layer. Import only from the current source "
     "file the user named (scan shows each file's saved date; if none was named or a date looks old, ask which is "
     "current); never from the suite's shared knowledge folder or data copied out of the job database.",
     obj({"action": {"type": "string", "enum": ["scan", "import"], "default": "scan"},
          "folder": {"type": "string"}, "files": {"type": "array", "items": {"type": "string"}},
          "confirm": {"type": "boolean", "default": False}, "wait_seconds": {"type": "number", "default": 3},
          "allow_cad": {"type": "boolean", "default": True, "description": "kept for compatibility; CAD import is allowed"}},
         ["folder"]),
     t_import, {"readOnlyHint": False, "destructiveHint": True}),
    # --- Timing ---
    # tbc_wait_idle -> wait_idle directly; returns {"idle_after_s": seconds waited}
    ("tbc_wait_idle", "Wait until TBC has finished computing (Compute Project / progress windows gone and the project "
     "is not recalculating). The command tools already do this; call it after other changes before reading results.",
     obj({"timeout": {"type": "number", "default": 900}}),
     lambda a: {"idle_after_s": wait_idle(a.get("timeout"))}, {"readOnlyHint": True}),
    # --- License and help ---
    # tbc_license -> t_license: profile in %LOCALAPPDATA%\TBC-MCP\license (private, never in the repo); check is live
    ("tbc_license", "What THIS user's TBC license allows (users have different licenses/subscriptions). "
     "action=summary: licensed features with expiry dates, subscription/maintenance dates, and how many commands are "
     "available - built automatically the first time a TBC session is seen and refreshed when the license changes. "
     "action=check keys=[...]: live check of specific commands. action=unlicensed (contains=...): commands not "
     "available. action=refresh: rebuild now. Commands are also checked live before every run.",
     obj({"action": {"type": "string", "enum": ["summary", "check", "unlicensed", "refresh"], "default": "summary"},
          "keys": {"type": "array", "items": {"type": "string"}}, "contains": {"type": "string"},
          "limit": {"type": "integer", "default": 200}}),
     t_license, {"readOnlyHint": True}),
    # tbc_help -> t_help: tbc_help.py over the installed HTML help; TBC is asked only to map a command key to its topic
    ("tbc_help", "TBC's own installed help (offline, ~3,500 topics). action=search finds topics by words; action=read "
     "returns a topic's text by topic number, or by command key (command='adjustprojectterranet') via the command's "
     "help topic. Read a command's help before using an unfamiliar command - it says what the command does, whether "
     "it acts immediately, and its options.",
     obj({"action": {"type": "string", "enum": ["search", "read"], "default": "search"},
          "query": {"type": "string"}, "topic": {"type": "string"}, "command": {"type": "string"},
          "limit": {"type": "integer", "default": 15}, "max_chars": {"type": "integer", "default": 6000}}),
     t_help, {"readOnlyHint": True}),
    # --- The user's rules and memory (local files only) ---
    # tbc_preferences -> t_preferences: built-in knowledge/preferences.json + the learned one, handed out with the
    # working_safely_in_tbc skill (K.knowledge_briefing)
    ("tbc_preferences", "The user's standing rules for working in TBC (how they want things done). They come with the "
     "skill working_safely_in_tbc and apply in every chat. action=add when the user states a lasting "
     "preference ('always...', 'from now on...', 'I want...'); update/remove when they change their mind; list to "
     "review. Three kinds of knowledge, three tools: how to drive TBC -> tbc_memory / tbc_skills / this tool; facts "
     "about this job -> tbc_project_notes; engineering practice true on every job (design or survey standards, "
     "naming) -> tbc_practices. The same preference is never stored twice. Ask before adding or changing.",
     obj({"action": {"type": "string", "enum": ["list", "add", "update", "remove"], "default": "list"},
          "text": {"type": "string"}, "topic": {"type": "string"}, "id": {"type": "integer"}}),
     t_preferences, {"readOnlyHint": False, "destructiveHint": False}),
    # tbc_memory -> t_memory: built-in knowledge/memory/lessons.jsonl + the learned one; a lesson with DANGER_WORDS
    # gates its command behind confirm=true (check_known_danger)
    ("tbc_memory", "Lessons learned about driving TBC that persist across sessions. action=add after you discover "
     "something non-obvious (a field quirk, which command does X, a unit gotcha); pass command=<key> to attach it to a "
     "TBC command so it is shown next time that command is opened and when execute_python code names that command. "
     "action=search/list to recall; delete to remove a wrong lesson from the running release. Lessons must be GENERAL "
     "(useful on any job): no project names, point IDs, coordinates, dates, layer/surface names or site features - "
     "facts about the current job go in tbc_project_notes, engineering practice in tbc_practices. Saved on this PC "
     "(never in the repository); built-in lessons ship with TBC MCP. The same lesson is never stored twice. Ask the "
     "user before adding.",
     obj({"action": {"type": "string", "enum": ["add", "search", "list", "delete"], "default": "list"},
          "text": {"type": "string"}, "topic": {"type": "string"}, "command": {"type": "string"},
          "tags": {"type": "array", "items": {"type": "string"}}, "query": {"type": "string"},
          "id": {"type": "integer"}, "limit": {"type": "integer", "default": 20}}),
     t_memory, {"readOnlyHint": False, "destructiveHint": False}),
    # tbc_project_notes -> t_project_notes: projects.py, the suite's project database <shared>\projects\<slug>.db
    # shared with Civil 3D MCP and Project Analyzer (PROJECT_KNOWLEDGE_DIR). The description embeds
    # P.REFERENCE_FORMATS; tests/test_project_knowledge.py checks its wording. TBC is only asked for the open
    # project's path.
    ("tbc_project_notes", "Everything about ONE job, from the project database SHARED with Civil 3D MCP and Project Analyzer "
     "(Project Analyzer reads every file of the job folder into it; every tool adds the facts it learns). The open .vce "
     "belongs to the job whose folder contains it. "
     "REFERENCE ONLY: a snapshot of the job's files for finding and understanding things. Never use its coordinates, "
     "elevations, points, stations, quantities or text as data to edit or import: take those from the current source "
     "file the user names, or ask which file is current. "
     "READ: overview (start here: key facts, open questions, rules, high checks, people, the user's documents, job "
     "lessons); search (query: words or codes such as MH-3, 12+50, C-104, RFI 12, in every document and fact); file (one "
     "document: details, summary, references, text); entity (name: a person, structure, sheet, RFI, change order or "
     "submittal, with its files, events and facts); timeline (from / to); latest (name: the newest version of a file and "
     "the older ones; confirm with the user it is current); checks (problems to check; look before relying on an amount, "
     "revision or sheet that may be in dispute); changes (what changed, the last 30 days unless since); list (folders "
     "and facts, each with 'by'); files / read (the USER'S OWN DOCUMENTS for this job in its User Knowledge folder: "
     "requirements, standards; follow one when it applies and name it, and say when it conflicts with a fact or the project). "
     "JOB LESSONS (Markdown in the job's Job Lessons folder: how this job does a deliverable, the user's method and "
     "decisions): lessons, lesson_read, lesson_write (the whole document; the old version is kept). Read the ones that "
     "apply before working on the job. A method the user wants kept for this job only goes here (one document per topic; "
     "ask first), not into facts, the User Knowledge folder or a general lesson. "
     "LOCATE: a job folder is usually a copy, so paths inside its files point at the original location. When TBC reports "
     "a missing file, or a path doesn't exist, run locate (path as shown) BEFORE telling the user it's missing: it gives "
     "the status, the place in the copy, or where a missing file should be. 'not known': ask the user where the original "
     "folder was, never guess. Offer to record a reference you fixed as a fact. "
     "PATHS: <job folder: NAME>\\ is another folder of the job, <outlook>\\ an email (no file on disk), <user knowledge>\\ "
     "the user's own documents. When the database is busy or damaged the answer says what to do: pass that on, don't "
     "retry in a loop. "
     "WRITE (ask the user first): link (project, optional folder, default the open .vce's; use the existing name when "
     "another tool knows the job); unlink; add (note); update / remove (only facts TBC wrote; remove retires them); correct "
     "another tool's fact by adding one with supersedes=<its id>. "
     "A FACT is one line about THIS job only (how TBC works -> tbc_memory; practice on every job -> tbc_practices), in the "
     "suite's reference formats: " + P.REFERENCE_FORMATS + ". topics name what it is about, e.g. ['structure:MH-3', "
     "'person:John Smith']; its source is recorded for you (source='user' when the user said it). Never put license "
     "details, licensee or company names from the license, user-profile paths or tokens in a fact (they are refused).",
     obj({"action": {"type": "string", "enum": list(PROJECT_ACTIONS), "default": "list"},
          "project": {"type": "string", "description": "Job name; omit to use the job the open TBC project belongs to."},
          "query": {"type": "string", "description": "search: words or codes (MH-3, 12+50, C-104, RFI 12)."},
          "file": {"type": "string", "description": "file, changes: a file id or its path in the job folder; read: a "
                                                    "path inside the job's User Knowledge folder, as listed by action=files; "
                                                    "lesson_read, lesson_write: a job lesson's file name."},
          "content": {"type": "string", "description": "lesson_write: the whole lesson document (Markdown)."},
          "offset": {"type": "integer", "description": "read, lesson_read: start at this character (next_offset of the last read)."},
          "name": {"type": "string", "description": "entity: a name or alias (John Smith, MH-3, C-104, RFI 12); "
                                                    "latest: a file name or path (C-104, Drawings\\C-104.dwg)."},
          "near": {"type": "string", "description": "latest: words about the file's folder (phase 2 area b)."},
          "severity": {"type": "string", "description": "checks: only this severity (high, medium, info)."},
          "kind": {"type": "string", "description": "checks: only this kind (e.g. missing file, no reply)."},
          "since": {"type": "string", "description": "changes: from this date, YYYY, YYYY-MM or YYYY-MM-DD "
                                                     "(default the last 30 days unless file is given)."},
          "from": {"type": "string", "description": "timeline: first date, YYYY, YYYY-MM or YYYY-MM-DD."},
          "to": {"type": "string", "description": "timeline: last date (included)."},
          "path": {"type": "string", "description": "locate: a file path as TBC or a file shows it (the original location)."},
          "folder": {"type": "string"},
          "note": {"type": "string", "description": "add / update: the fact, one line."},
          "topics": {"type": "array", "items": {"type": "string"}},
          "date": {"type": "string", "description": "add / update: the date the fact is about (YYYY-MM-DD)."},
          "key": {"type": "boolean", "description": "add / update: one of the facts that matter most on this job."},
          "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
          "supersedes": {"type": "string", "description": "add: id of the fact this one corrects (any tool's)."},
          "source": {"type": "string", "enum": ["tbc", "user"], "description": "add: 'tbc' = seen in the open TBC "
                     "project (default when one is open), 'user' = said by the user."},
          "id": {"type": "string", "description": "Fact id, e.g. 'fact-3'."},
          "limit": {"type": "integer"},
          "max_chars": {"type": "integer", "description": "file: text shown (default %d); read: (default %d)."
                        % (P.FILE_TEXT_CHARS, P.MAX_READ_CHARS)}}),
     t_project_notes, {"readOnlyHint": False, "destructiveHint": False}),
    # tbc_practices -> t_practices: practices.py, <shared>\practices.json shared by the whole suite
    ("tbc_practices", "Good practices shared by Project Analyzer, Civil 3D MCP and TBC MCP: engineering and company "
     "practice that doesn't depend on a program and holds on every job ('storm pipe minimum slope 0.5%', 'label "
     "structures MH-n', 'survey in NAD83 Illinois East'). They come with the skill working_safely_in_tbc. "
     "action=list / search (query) to look them up; add (text, optional topics) when the user states "
     "such a practice - ask the user first; update (id, text and/or topics) / remove (id) only practices TBC added "
     "(source 'tbc'; remove retires it). Not for how to drive TBC (tbc_memory, tbc_preferences) and not for one job's "
     "facts (tbc_project_notes): a practice naming a job, its folders or files is refused.",
     obj({"action": {"type": "string", "enum": ["list", "search", "add", "update", "remove"], "default": "list"},
          "text": {"type": "string"}, "topics": {"type": "array", "items": {"type": "string"}},
          "query": {"type": "string"}, "id": {"type": "string", "description": "e.g. 'practice-3'."},
          "include_retired": {"type": "boolean", "default": False}, "limit": {"type": "integer", "default": 20}}),
     t_practices, {"readOnlyHint": False, "destructiveHint": False}),
]

# --- Power tool ---
# execute_python -> t_execute_python: arbitrary IronPython inside TBC (bridge h_execute_python, which provides the
# predefined names listed in the description). Only registered when TBC_MCP_ALLOW_PYTHON is not "0"; note that the
# server itself still uses the bridge's execute_python internally (run_ipy, the *_CODE snippets) either way.
if ALLOW_PYTHON:
    TOOLS.append((
        "execute_python",
        "Run IronPython 3.4 code inside TBC (full SDK access) - the escape hatch for anything the other tools don't cover. "
        "Predefined: project/prj (Trimble.Vce.Core.Components.Project), wv (WorldView), clr, TbcPoint, Point3D, Layer, "
        "Project, Model3D, GlobalSelection, TrimbleOffice, TransactMethodCall, Client, LinearType, jsonable, "
        "bridge (helpers: bridge.walk(wv), bridge.summarize(prj,o), bridge.lookup(prj,serial), bridge.factor(prj)). "
        "Everything is in METERS here, not display units; Point3D X=easting, Y=northing. print() output is returned; "
        "assign `result` to return data. By default runs in one undo-able transaction that rolls back on error. "
        "read_only=true: a query - the transaction is always rolled back, so nothing is kept (use it to look things "
        "up; it runs at every AI permission level). What can't be rolled back is refused in a query: .Save, .SaveAs, "
        "TBC commands, .Commit, work queued for later. Without it the code may change the project, which the user "
        "allows only at 'Edit + Python' on the TBC MCP ribbon tab. "
        "IronPython 3.4: avoid f-strings; use clr.GetClrType(T) for typeof; recursion at most about 60 levels deep, and "
        "never an endless recursive generator (it would close TBC): use loops.",
        obj({"code": {"type": "string"}, "transaction": {"type": "boolean", "default": True},
             "read_only": {"type": "boolean", "default": False,
                           "description": "Run as a query: always rolled back, nothing is kept."}}, ["code"]),
        t_execute_python,
        {"readOnlyHint": False, "destructiveHint": True, "openWorldHint": False}))

# name -> tool tuple, for tools/call dispatch in handle()
TOOL_MAP = {t[0]: t for t in TOOLS}

# Server instructions sent to the client in the initialize answer. Claude Code keeps only the first 4,096
# characters of a server's instructions, and the old text (5.6 KB, 9.3 KB with the user's preferences and the
# suite's practices) was cut off: the preferences never reached the AI. So, as in Civil 3D MCP 3.x, this is the core
# rules only (at most MAX_INSTRUCTIONS_CHARS, checked by tests/test_server_fixes.py), and the user's preferences,
# the suite's practices and the user's own skills come with the working_safely_in_tbc skill (tbc_skills action=read,
# "for_this_user", K.knowledge_briefing), which the second line tells the AI to read. Keep it in step with README and
# working_safely_in_tbc.
MAX_INSTRUCTIONS_CHARS = 3900
BRIEFING_SKILL = "working_safely_in_tbc"
INSTRUCTIONS = "\n".join([
    "TBC MCP drives the project open in Trimble Business Center (TBC) through a bridge macro inside TBC.",
    "FIRST in every chat, read the skill '%s' (tbc_skills action=read): it has the full rules and, with it, the "
    "user's standing preferences, the suite's good practices and the user's own skills. Follow them. Then "
    "tbc_license action=summary: never suggest a command this license lacks." % BRIEFING_SKILL,
    "Each TBC window with the AI connection on is a numbered session; when a call says several are on, ask the user "
    "which session number to work in and call tbc_session action=use. When it says the session has a password, ask "
    "the user for it and call tbc_session action=unlock once; never write the password anywhere.",
    "The user sets what you may do on the TBC MCP ribbon tab (AI Permissions). A refusal coded TBC.PERMISSION_DENIED "
    "or TBC.PAUSED is their decision: don't work around it; say what you would do and ask them. A failed call says "
    "whether it ran (outcome): after 'unknown', check the project before anything else, never just resend.",
    "Coordinates are in the project's display units (project_info), but raw object properties (get_entity, "
    "set_properties) and execute_python are in METERS. Objects are identified by the integer 'serial'. A change through "
    "a dedicated tool is one undo step in TBC; each press in a command panel is its own (create_points with feature "
    "codes: one per point).",
    "Workflow: tbc_skills action=search first (skills, saved scripts, lessons, remembered panels); prefer a dedicated "
    "tool or a saved script; for what only a TBC command can do: command_ui_open, read the fields, command_ui_fill in "
    "the order a user would, check 'after' for popups (tbc_dialogs), verify with the read tools, command_ui_close. "
    "execute_python read_only=true looks things up without changing anything. Ask before pressing buttons that commit "
    "large or irreversible changes. Leave TBC tidy: close the panels and panes you opened.",
    "Knowledge comes in three kinds; ask the user before saving or changing any of it. (1) How to drive TBC: "
    "preferences, lessons (tbc_memory), skills, saved scripts. (2) This job: tbc_project_notes, the suite's project "
    "database (start with action=overview); the job's User Knowledge folder holds the user's own documents for it, and "
    "its Job Lessons folder the lessons for this job only. (3) Practice true on every job: tbc_practices.",
    "REFERENCE ONLY: the job database is a snapshot for finding and understanding things. Never use its coordinates, "
    "elevations, points, stations, dimensions, quantities or text as data to edit or import into a project; take them "
    "from the current source file the user names, and if they haven't named one, ask which file is current. Never "
    "import from the suite's shared knowledge folder. When TBC reports a missing file, run tbc_project_notes "
    "action=locate before saying it's missing.",
    "Keep lessons, skills, scripts and practices GENERAL: no job names, file names, folders, point IDs, coordinates, "
    "dates, layer names or site features; those belong in tbc_project_notes.",
    "Never press buttons on license popups except to back out. Knowledge carries the TBC release it was verified on: "
    "on another release ADD what differs (tbc_skills action=append_version_section, a new lesson), never delete.",
])


def build_instructions():
    """INSTRUCTIONS plus one line saying how many preferences, practices and own skills come with the briefing
    skill (the line is left out when there are none). Never raises: a broken knowledge file gives 0."""
    counts = K.knowledge_counts()
    text = INSTRUCTIONS
    if any(counts.values()):
        text += ("\nThis user's standing preferences (%d), shared practices (%d) and own skills (%d) come with '%s'."
                 % (counts.get("preferences", 0), counts.get("practices", 0), counts.get("skills", 0), BRIEFING_SKILL))
    return text


# ---------------------------------------------------------------------------
# MCP JSON-RPC over stdio
# ---------------------------------------------------------------------------
# MCP's stdio transport: newline-delimited JSON-RPC 2.0 messages, requests on stdin, responses on stdout.
# Nothing else may be printed to stdout (log() writes to stderr).
# Two threads write answers (the stdin reader answers pings, the tool-call worker everything else): one line at a time
_send_lock = threading.Lock()


def send(msg):
    """Write one JSON-RPC message to stdout as a single line and flush at once (the client waits for it).

    ensure_ascii=False keeps non-ASCII text readable; main() switches stdout to UTF-8 with "\\n" newlines so
    Windows does not turn the line end into CRLF or use a legacy code page. Thread-safe (_send_lock), so two
    answers never interleave on one line.
    """
    line = json.dumps(msg, ensure_ascii=False) + "\n"
    with _send_lock:
        sys.stdout.write(line)
        sys.stdout.flush()


def result_text(value):
    """Text for a tool result's content block: strings as they are (e.g. search_sdk_docs, a skill's markdown),
    everything else as indented JSON (indent=1: readable for the AI without wasting many characters)."""
    if isinstance(value, str):
        return value
    return json.dumps(value, indent=1, ensure_ascii=False)


# Whether this server run's AI read working_safely_in_tbc, and whether the briefing was already handed out
_briefing = {"read": False, "sent": False}


def briefing_for(name, value):
    """The user's preferences, practices and own skills ("for_this_user") to add to the first tool result of a chat
    whose AI hasn't read working_safely_in_tbc yet, else {}. The instructions tell it to read the skill first, but
    whether an AI does can't be relied on (Civil 3D MCP's experience: what reliably reached the AI was what came with
    tool results), so the user's rules come along once either way. Only dict results; never raises."""
    if _briefing["read"] or _briefing["sent"] or not isinstance(value, dict) or name == "tbc_skills":
        return {}
    try:
        brief = K.knowledge_briefing()
    except Exception:
        brief = ""
    _briefing["sent"] = True
    if not brief:
        return {}
    return {"for_this_user": brief,
            "read_first": ("You haven't read the skill '%s' in this chat: read it now (tbc_skills action=read) for "
                           "the full rules. The user's preferences and the suite's practices are in "
                           "for_this_user." % BRIEFING_SKILL)}


def error_result(name, tool, args, rid, code, message, outcome, t0):
    """The MCP result of a failed tool call (as Civil 3D MCP's buildToolErrorResult): the message headed by its code
    and outcome, the outcome's advice when the tool can change the project, then failure advice (answers.advise)
    as a second text block. _meta carries requestId, errorCode and outcome for clients that read them."""
    outcome = A.outcome_of(code, outcome)
    writes = not (tool[4] or {}).get("readOnlyHint")
    text = "[%s, outcome: %s] %s" % (code, outcome, message)
    if writes and outcome in A.OUTCOME_TEXT:
        text += "\n\n" + A.OUTCOME_TEXT[outcome]
    content = [{"type": "text", "text": text}]
    advice = A.advise(name, args, code, message, outcome,
                      lessons_fn=lambda m: K.lessons_relevant_to(m, limit=3, min_topics=2),
                      server_version=SERVER_VERSION)
    if advice:
        content.append({"type": "text", "text": json.dumps(advice, indent=1, ensure_ascii=False)})
    log("call %s %s failed %.1fs %s %s" % (rid, name, time.time() - t0, code, outcome))
    return {"content": content, "isError": True,
            "_meta": {"requestId": rid, "errorCode": code, "outcome": outcome}}


def handle(msg):
    """Answer one decoded JSON-RPC message; returns the "result" value (None for notifications).

    initialize -> protocol version (the client's if supported, else the newest in SUPPORTED_PROTOCOLS),
                  capabilities (tools only; the list never changes at runtime), serverInfo, and build_instructions().
    ping       -> {}.
    tools/list -> every TOOLS entry as {name, description, inputSchema, annotations}.
    tools/call -> runs the handler with the call's arguments. The result becomes one text content block
                  (result_text) plus, when the result dict has "_image_path", an image block with that PNG
                  base64-encoded. BridgeError / K.KnowledgeError -> isError result with the message; any other
                  exception -> isError result "<Type>: <message>". Tool failures are therefore results, not
                  JSON-RPC errors, so the AI sees and can react to them.
    resources/list, prompts/list -> empty lists (this server offers neither).
    Raises RpcError for an unknown tool (-32602, invalid params) or an unknown method (-32601).
    Messages without an id are notifications (e.g. notifications/initialized) and get no answer.
    """
    method = msg.get("method")
    mid = msg.get("id")
    params = msg.get("params") or {}
    if mid is None:  # notification
        return None
    if method == "initialize":
        pv = params.get("protocolVersion")
        # The instructions are the core rules only (under Claude Code's 4,096-character cut); the user's preferences,
        # practices and own skills come with the working_safely_in_tbc skill (build_instructions)
        return {"protocolVersion": pv if pv in SUPPORTED_PROTOCOLS else SUPPORTED_PROTOCOLS[0],
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
                "instructions": build_instructions()}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [{"name": n, "description": d, "inputSchema": s, "annotations": ann}
                          for n, d, s, _, ann in TOOLS]}
    if method == "tools/call":
        name = params.get("name")
        t = TOOL_MAP.get(name)
        if t is None:
            raise RpcError(-32602, "Unknown tool: %s" % name)
        args = params.get("arguments") or {}
        rid = A.start_call()
        t0 = time.time()
        try:
            # t[3] = the handler. Tool calls run one at a time on main()'s worker thread, so TBC never gets two
            # requests at once; pings are answered meanwhile by the stdin reader (see main()).
            value = t[3](args)
            # Internal key, not part of the text result: the PNG to attach (tbc_view screenshot)
            img = value.pop("_image_path", None) if isinstance(value, dict) else None
            # An answer too big to send at once is cut, and kept for tbc_report (answers.fit). The user's rules are
            # added after that, so they are never what gets cut
            extra = briefing_for(name, value)
            value = A.fit(name, value, reserve=A.size_of(extra))
            if extra:
                value.update(extra)
            content = [{"type": "text", "text": result_text(value)}]
            if img:
                import base64
                with open(img, "rb") as f:
                    content.append({"type": "image", "mimeType": "image/png", "data": base64.b64encode(f.read()).decode("ascii")})
            log("call %s %s ok %.1fs" % (rid, name, time.time() - t0))
            return {"content": content, "isError": False, "_meta": {"requestId": rid}}
        except (BridgeError, K.KnowledgeError) as ex:
            # Expected failures: the message was written for the AI (and often tells it what to do next)
            code = getattr(ex, "code", None) or ("TBC.KNOWLEDGE" if isinstance(ex, K.KnowledgeError) else infer_code(str(ex)))
            return error_result(name, t, args, rid, code, str(ex), getattr(ex, "outcome", None), t0)
        except Exception as ex:
            # Anything else (KeyError for a missing argument, ValueError, OSError ...): still a tool error, not a
            # protocol error, so the server keeps running and the AI sees what went wrong. After a change was already
            # carried out it says nothing about the arguments, and the change stays
            wrote = A.write_sent()
            code = "TBC.INVALID_INPUT" if isinstance(ex, (KeyError, TypeError, ValueError)) and not wrote else "TBC.ERROR"
            return error_result(name, t, args, rid, code, "%s: %s" % (type(ex).__name__, ex), "unknown" if wrote else None, t0)
    if method in ("resources/list", "prompts/list"):
        return {method.split("/")[0]: []}  # {"resources": []} / {"prompts": []}
    raise RpcError(-32601, "Method not found: %s" % method)


class RpcError(Exception):
    """A JSON-RPC protocol error (unknown method or tool). main() sends it as {"error": {"code", "message"}};
    standard codes: -32601 method not found, -32602 invalid params, -32603 internal error, -32700 parse error.
    Tool failures are NOT RpcErrors: handle() returns them as isError results."""
    def __init__(self, code, message):
        """code: JSON-RPC error code (int); message: text sent to the client."""
        Exception.__init__(self, message)
        self.code = code


def tbc_pids():
    """Pids of the TBC processes that have the AI connection on: every session file's, plus bridge 0.2.0's info file
    (read as it is: a stale one is left for bridge_endpoint to report and remove)."""
    pids = set(s["processId"] for s in SESS.list_sessions(pid_alive))
    try:
        with open(INFO_FILE, "r", encoding="utf-8-sig") as f:
            pid = json.load(f).get("pid")
        if pid:
            pids.add(pid)
    except Exception:
        pass
    return pids


def watch_tbc(poll=2.0):
    """Exit this MCP server once every TBC process it has seen has gone away (closed or crashed).
    Waits patiently until TBC has been seen at least once, so starting the server before TBC is fine.

    poll: seconds between checks (2 s; tests/test_watchdog.py expects an exit within 10 s of TBC dying).
    Runs forever on the daemon thread started by main(). Each pass collects the pids of the TBC windows with the AI
    connection on (session files, or bridge 0.2.0's info file) and remembers the live ones as "seen". Once TBC was
    seen and none of the seen pids is alive any more, it deletes the legacy info file if it names one of them (a
    crashed TBC cannot delete it itself; bridge 0.3.0's session files are left for the next bridge to clean up) and
    ends the whole process with os._exit(0) (sys.exit in a thread would only end the thread, and the main thread is
    blocked reading stdin). A connection merely switched off while TBC keeps running does not end the server, and
    with two TBC windows on, closing one doesn't either.
    """
    seen = set()
    while True:
        time.sleep(poll)
        seen |= set(p for p in tbc_pids() if pid_alive(p))
        if seen and not any(pid_alive(p) for p in seen):
            log("TBC (pid %s) has exited; shutting down MCP server." % ", ".join(str(p) for p in sorted(seen)))
            info = None
            try:
                with open(INFO_FILE, "r", encoding="utf-8-sig") as f:
                    info = json.load(f)
            except Exception:
                pass
            if info and info.get("pid") in seen:
                try:
                    os.remove(INFO_FILE)
                except OSError:
                    pass
            os._exit(0)


def respond(msg):
    """Handle one decoded request or notification and send its answer: {"result": ...}, or {"error": ...} for an
    RpcError (its code) or an unexpected failure inside handle() itself (-32603). Notifications get nothing."""
    try:
        res = handle(msg)
        if msg.get("id") is not None:  # notifications are never answered
            send({"jsonrpc": "2.0", "id": msg["id"], "result": res})
    except RpcError as ex:
        send({"jsonrpc": "2.0", "id": msg.get("id"), "error": {"code": ex.code, "message": str(ex)}})
    except Exception as ex:
        # Unexpected errors inside handle() itself become a JSON-RPC internal error (-32603)
        send({"jsonrpc": "2.0", "id": msg.get("id"), "error": {"code": -32603, "message": str(ex)}})


# Request ids the client cancelled (notifications/cancelled) before their turn came: they are skipped, unanswered,
# as the MCP spec says. A call already running in TBC can't be stopped (TBC works on its UI thread).
_cancelled = set()


def _work(q):
    """Worker-thread body: answer queued requests one at a time, in arrival order, until the None sentinel."""
    while True:
        msg = q.get()
        if msg is None:
            return
        if msg.get("id") in _cancelled:
            _cancelled.discard(msg.get("id"))
            log("request %s was cancelled before it started: skipped" % msg.get("id"))
            continue
        respond(msg)


def main():
    """Entry point: start the watchdog, then serve JSON-RPC messages from stdin until the client closes it.

    The watchdog is skipped when TBC_MCP_EXIT_WITH_TBC=0 or for a manual TBC_MCP_PORT connection (no info
    file / pid to watch). stdin/stdout are switched to UTF-8 with "\\n" line ends (instead of Windows' default
    code page and CRLF translation). Each non-empty input line is one message: invalid JSON -> parse error
    (-32700); valid JSON that isn't an object -> invalid request (-32600); requests get {"result": ...} or
    {"error": ...}; notifications get nothing.
    Threads: this (reader) thread answers pings and notifications at once; every other request goes to ONE worker
    thread that handles them strictly in order, so tool calls never overlap (TBC gets one request at a time) while
    a long one (wait_idle can take up to TBC_MCP_IDLE_TIMEOUT) no longer leaves the client's pings unanswered.
    When stdin closes, the requests already queued are finished before main() returns.
    """
    if EXIT_WITH_TBC and not os.environ.get("TBC_MCP_PORT"):
        # daemon=True: the thread never keeps the process alive after stdin closes and main() returns
        threading.Thread(target=watch_tbc, name="tbc-watchdog", daemon=True).start()
    calls = queue.Queue()
    worker = threading.Thread(target=_work, args=(calls,), name="tool-calls", daemon=True)
    worker.start()
    try:
        sys.stdin.reconfigure(encoding="utf-8")
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    except Exception:
        pass  # streams without reconfigure() are used as they are
    log("started %s; sessions: %s (legacy bridge file: %s)" % (SERVER_VERSION, SESS.sessions_dir(), INFO_FILE))
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            send({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}})
            continue
        if not isinstance(msg, dict):
            # Valid JSON but not a request object (e.g. a JSON-RPC batch array, which MCP doesn't use): answer
            # "Invalid Request" instead of failing in handle() and again in the error handler (that crashed the server)
            send({"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request: expected a JSON object"}})
            continue
        if msg.get("method") == "notifications/cancelled":
            rid = (msg.get("params") or {}).get("requestId")
            if rid is not None:
                _cancelled.add(rid)
            continue
        if msg.get("method") == "ping" or msg.get("id") is None:
            respond(msg)  # pings never touch TBC and notifications need no answer: no need to queue them
        else:
            calls.put(msg)
    calls.put(None)  # stdin closed: finish what is queued, then stop
    worker.join()


if __name__ == "__main__":
    main()
