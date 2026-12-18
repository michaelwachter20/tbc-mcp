# Written for and verified on Trimble Business Center 2026.10 (build 44.0.9666.28609). For a newer release, ADD handling for it and keep the 2026.10 behaviour (see README > TBC versions).
"""
Which TBC window to talk to, and with which key: the server's side of the bridge's session files.

WHAT THIS IS
  Since bridge 0.3.0 every TBC window that turns the AI connection on is a numbered SESSION: the bridge binds the
  first free loopback port of 47821-47830 (session number = port - 47820), makes a random 64-hex key and writes a
  session file in the Windows user's own profile:

    %LOCALAPPDATA%\\TBC-MCP\\sessions\\<TBC process id>.json   (TBC_MCP_SESSIONS_DIR for tests)
    {"protocol": 1, "sessionNumber": 1, "host": "127.0.0.1", "port": 47821, "processId": 1234,
     "key": "<64 hex>", "startedAtUtc": "...", "bridgeVersion": "0.3.0", "tbcBuild": "45.0...",
     "keyRequired": true, "passwordRequired": false}

  Every request then carries the key ("auth"), and, once the AI unlocked a password-protected session, the grant
  the bridge handed out ("grant"). The bridge deletes its file when the connection is turned off or TBC exits; a
  file whose process is gone is ignored here (and removed by the next bridge that starts).

  This follows Civil 3D MCP's sessionRegistry.ts (civil3d-mcp-unified 3.x), so both programs of the suite behave
  the same: one session is used by itself; with several the AI must ask the user which (tbc_session action=use);
  a chosen session that went away is reported, never silently replaced.

LEGACY
  Bridge 0.2.0 wrote one file, %TEMP%\\tbc_mcp_bridge.json {"port", "token", "pid", "version", "started"}. With no
  session file at all, that file is still used (as session 0, no key check beyond its token), so this server keeps
  working with an old macro until the user reinstalls it; bridge_status then says to update the macro.

Nothing here talks to TBC; the server's call_bridge() uses resolve() on every request, so a bridge restarted with a
new port and key is found without restarting the MCP server.
"""
import json
import os
import re
import tempfile

PROTOCOL = 1                 # session file layout this server understands
BASE_PORT = 47821            # session 1; the bridge tries this and the next 9
MAX_SESSIONS = 10
KEY_RE = re.compile(r"^[0-9a-f]{64}$")
FILE_RE = re.compile(r"^\d+\.json$")


def user_dir():
    """The private per-user folder (TBC_MCP_USER_DIR, else %LOCALAPPDATA%\\TBC-MCP); the same one license profiles use."""
    return os.environ.get("TBC_MCP_USER_DIR") or os.path.join(
        os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "TBC-MCP")


def sessions_dir():
    """Where the bridge writes its session files (TBC_MCP_SESSIONS_DIR overrides, for tests)."""
    return os.environ.get("TBC_MCP_SESSIONS_DIR") or os.path.join(user_dir(), "sessions")


def legacy_info_file():
    """Bridge 0.2.0's single info file (TBC_MCP_INFO overrides where this server looks)."""
    return os.environ.get("TBC_MCP_INFO") or os.path.join(tempfile.gettempdir(), "tbc_mcp_bridge.json")


class SessionProblem(Exception):
    """No usable session: `code` is a TBC.* error code, the message tells the AI what to do. Nothing was sent."""
    def __init__(self, code, message):
        Exception.__init__(self, message)
        self.code = code


# The session the AI chose with tbc_session action=use (in memory only: a new chat chooses again)
_chosen = {"number": None}
# Grants from tbc_session action=unlock, by session key (in memory only; dropped on PASSWORD_REQUIRED)
_grants = {}


def _pid_alive(pid):
    """True when a process with this pid runs (Windows; True elsewhere). Same rule as the server's pid_alive."""
    if not pid:
        return False
    if os.name != "nt":
        return True
    import ctypes
    k32 = ctypes.windll.kernel32
    h = k32.OpenProcess(0x1000, False, int(pid))
    if not h:
        return ctypes.GetLastError() == 5
    try:
        code = ctypes.c_ulong()
        return bool(k32.GetExitCodeProcess(h, ctypes.byref(code))) and code.value == 259
    finally:
        k32.CloseHandle(h)


def _read_json(path):
    """A JSON file as a dict, or None (missing, half-written, not an object). Tolerates a BOM."""
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else None
    except Exception:
        return None


def list_sessions(alive=None):
    """Running sessions from the session files, sorted by session number.

    A file counts only when its name is <digits>.json, port and processId are integers, the key is 64 lowercase
    hex characters and the process still runs. Malformed or half-written files are skipped without a word.
    alive: the pid check (tests pass a stand-in).
    """
    alive = alive or _pid_alive
    d = sessions_dir()
    out = []
    try:
        names = os.listdir(d)
    except OSError:
        return out
    for n in names:
        if not FILE_RE.match(n):
            continue
        s = _read_json(os.path.join(d, n))
        if not s:
            continue
        try:
            port, pid = int(s.get("port")), int(s.get("processId"))
        except (TypeError, ValueError):
            continue
        key = str(s.get("key") or "")
        if port <= 0 or not KEY_RE.match(key) or not alive(pid):
            continue
        num = s.get("sessionNumber")
        if not isinstance(num, int):
            num = port - BASE_PORT + 1
        out.append({"sessionNumber": num, "port": port, "processId": pid, "key": key,
                    "host": s.get("host") or "127.0.0.1", "startedAtUtc": s.get("startedAtUtc"),
                    "bridgeVersion": s.get("bridgeVersion"), "tbcBuild": s.get("tbcBuild"),
                    "passwordRequired": bool(s.get("passwordRequired")), "protocol": s.get("protocol")})
    out.sort(key=lambda x: x["sessionNumber"])
    return out


def legacy_session(alive=None):
    """Bridge 0.2.0's info file as a session dict (sessionNumber 0, its token as the key), or None.

    A file whose pid is gone was left by a crashed TBC: it is removed (as bridge_endpoint always did) and None
    returned with `stale` noted by the caller through legacy_stale().
    """
    alive = alive or _pid_alive
    path = legacy_info_file()
    info = _read_json(path)
    if not info or not info.get("token") or not info.get("port"):
        return None
    if info.get("pid") and not alive(info["pid"]):
        try:
            os.remove(path)
        except OSError:
            pass
        return {"stale": True}
    return {"sessionNumber": 0, "port": int(info["port"]), "processId": info.get("pid"), "key": info["token"],
            "host": "127.0.0.1", "startedAtUtc": info.get("started"), "bridgeVersion": info.get("version"),
            "passwordRequired": False, "legacy": True}


def _numbers(sessions):
    return ", ".join(str(s["sessionNumber"]) for s in sessions)


def resolve(alive=None):
    """The session the next request goes to: a dict with port, key, grant, sessionNumber (and legacy for 0.2.0).

    Order (as Civil 3D MCP's resolveTarget):
      1. TBC_MCP_PORT + TBC_MCP_TOKEN in the environment: that port and key (manual connection, no file).
      2. A session chosen with use(): used while it runs; gone -> the only running session if there is exactly
         one (the choice is forgotten), else TBC.UNAVAILABLE (nothing sent).
      3. Exactly one running session: that one.
      4. Several: TBC.SESSION_REQUIRED, naming them (the AI asks the user which; nothing sent).
      5. None: bridge 0.2.0's info file if there is one, else TBC.NOT_RUNNING.
    Raises SessionProblem.
    """
    port, token = os.environ.get("TBC_MCP_PORT"), os.environ.get("TBC_MCP_TOKEN")
    if port and token:
        return {"sessionNumber": None, "port": int(port), "key": token, "grant": _grants.get(token),
                "host": "127.0.0.1", "manual": True}
    sessions = list_sessions(alive)
    chosen = _chosen["number"]
    if chosen is not None:
        for s in sessions:
            if s["sessionNumber"] == chosen:
                return dict(s, grant=_grants.get(s["key"]))
        if len(sessions) == 1:
            # The chosen window went away (TBC restarted) and exactly one runs now: use it instead of failing every
            # call until the AI chooses again (seen live with Civil 3D MCP's sessions).
            _chosen["number"] = None
            s = sessions[0]
            return dict(s, grant=_grants.get(s["key"]))
        raise SessionProblem("TBC.UNAVAILABLE",
                             "The chosen TBC session %s has closed or turned its AI connection off. Running sessions: "
                             "%s. Ask the user which one to use (tbc_session action=use). Nothing was sent."
                             % (chosen, _numbers(sessions) or "none"))
    if len(sessions) == 1:
        s = sessions[0]
        return dict(s, grant=_grants.get(s["key"]))
    if len(sessions) > 1:
        raise SessionProblem("TBC.SESSION_REQUIRED",
                             "%d TBC windows have the AI connection on (sessions %s). Ask the user which one to work "
                             "in - the number is on the TBC MCP ribbon tab - then call tbc_session action=use with "
                             "that session_number. Nothing was sent." % (len(sessions), _numbers(sessions)))
    leg = legacy_session(alive)
    if leg and not leg.get("stale"):
        return dict(leg, grant=None)
    if leg and leg.get("stale"):
        raise SessionProblem("TBC.NOT_RUNNING", "TBC is not running (it closed or crashed). Ask the user to start TBC, "
                             "open a project and turn the AI connection on (TBC MCP ribbon tab > AI Connection, or "
                             "Macros > MCP > MCP Bridge). Don't keep retrying until they have.")
    raise SessionProblem("TBC.NOT_RUNNING",
                         "No TBC window has the AI connection on. Ask the user to open TBC and turn it on (TBC MCP "
                         "ribbon tab > AI Connection, or Macros > MCP > MCP Bridge); don't keep retrying until they "
                         "have. (Looked in %s and %s.)" % (sessions_dir(), legacy_info_file()))


def use(number, alive=None):
    """Choose session `number` for this server (a chat). Raises SessionProblem TBC.OBJECT_NOT_FOUND when no
    running session has that number. Returns the session (without its key)."""
    sessions = list_sessions(alive)
    for s in sessions:
        if s["sessionNumber"] == int(number):
            _chosen["number"] = int(number)
            return public(s)
    raise SessionProblem("TBC.OBJECT_NOT_FOUND", "No running TBC session %s. Running sessions: %s."
                         % (number, _numbers(sessions) or "none"))


def chosen():
    """The session number chosen with use(), or None."""
    return _chosen["number"]


def remember_grant(key, grant):
    """Keep the grant tbc_session action=unlock got for the session with this key."""
    if key and grant:
        _grants[key] = grant


def forget_grant(key):
    """Drop a grant the bridge no longer accepts (it answered PASSWORD_REQUIRED)."""
    _grants.pop(key, None)


def has_grant(key):
    return key in _grants


def public(s):
    """A session dict without its key or grant, for answers the AI sees."""
    out = {k: v for k, v in s.items() if k not in ("key", "grant")}
    if s.get("passwordRequired"):
        out["unlocked"] = has_grant(s.get("key"))
    out["chosen"] = s.get("sessionNumber") is not None and s.get("sessionNumber") == _chosen["number"]
    return out
