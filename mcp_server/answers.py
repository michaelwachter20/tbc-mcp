# Written for and verified on Trimble Business Center 2026.10 (build 44.0.9666.28609). For a newer release, ADD handling for it and keep the 2026.10 behaviour (see README > TBC versions).
"""
What the AI gets back from a tool call: the outcome of a failed call, advice on failures, and big answers cut to fit.

Ported from Civil 3D MCP 3.x (civil3d-mcp-unified: src/utils/callOutcome.ts, src/tools/failureAdvice.ts,
src/tools/largeAnswer.ts, reportResourceStore.ts), so the suite's two MCP servers answer the same way.

OUTCOME (every failed tool call carries one)
  not_started  nothing reached TBC that could change the project: refused by the server's own checks (license,
               confirm, field order, a popup already open, the session, the AI permission level, a password) or
               by the bridge before running.
  failed       TBC answered with an error while doing the change. Work done through the API runs in one undo
               step that is rolled back on error; a command panel's Apply may have done part of its work.
  unknown      no answer came back (timeout, connection lost) after a change was sent, or the call stopped at a later
               step (a refusal, a check that failed) after an earlier one was carried out: check the project before
               anything else, never just resend.
  The server decides it per call: did TBC accept a request of this call that can change the project (track_write; one
  the bridge refused is taken off again with untrack_write), and what code the error carries.

FAILURE ADVICE (added to an error result as a second text block)
  - outcome unknown -> "may still have run" note
  - TBC not reachable -> ask the user to turn the AI connection on, don't keep retrying
  - TBC busy / timed out -> try again once TBC is free
  - an older bridge that doesn't know a request -> install the macro that came with this server
  - otherwise lessons whose topics appear in the error text (two or more, whole words), and from the second time
    the same call fails the same way, a note that resending it unchanged won't help.

BIG ANSWERS
  Claude Code refuses a tool answer over about 25,000 tokens, and a long list fills the AI's context. An answer over
  MAX_INLINE_BYTES (48 KB, TBC_MCP_MAX_INLINE_KB) is cut: long strings shortened, the biggest list (or key-value map)
  halved until it fits, `cut_lists` saying what each kept and had. The whole answer is kept in memory for an hour
  and tbc_report action=page reads the rest.
"""
import copy
import hashlib
import json
import os
import re
import threading
import time
import uuid

# ---------------------------------------------------------------------------
# Outcome
# ---------------------------------------------------------------------------
# Codes that mean nothing ran (the request was refused before work started)
NOT_STARTED_CODES = {
    "TBC.NOT_RUNNING", "TBC.UNAVAILABLE", "TBC.SESSION_REQUIRED", "TBC.AUTH_REQUIRED", "TBC.PASSWORD_REQUIRED",
    "TBC.PASSWORD_WRONG", "TBC.PASSWORD_LOCKED", "TBC.PERMISSION_DENIED", "TBC.PAUSED", "TBC.REFUSED",
    "TBC.NOT_LICENSED", "TBC.CONFIRM_NEEDED", "TBC.INVALID_INPUT", "TBC.METHOD_NOT_FOUND", "TBC.CONNECTION_FAILED",
    "TBC.OBJECT_NOT_FOUND", "TBC.KNOWLEDGE", "TBC.BUSY", "TBC.NEEDS_NEWER_BRIDGE", "TBC.INVALID_REQUEST",
}
NO_ADVICE_CODES = {"TBC.PERMISSION_DENIED", "TBC.PAUSED", "TBC.CONFIRM_NEEDED", "TBC.NOT_LICENSED"}
TRANSIENT_CODES = {"TBC.BUSY", "TBC.TIMEOUT"}

_state = threading.local()


def start_call():
    """Start a new per-call record at the start of a tool call (one call at a time runs on the worker thread)."""
    _state.call = {"request_id": uuid.uuid4().hex[:12], "writes": set()}
    return _state.call["request_id"]


def current_call():
    """This thread's per-call record (None outside a tool call), to hand to a helper thread with join_call."""
    return getattr(_state, "call", None)


def join_call(call):
    """Make this (helper) thread work on another thread's call: what it sends counts for that call's outcome."""
    _state.call = call


def track_write(rid="write"):
    """Note that this call has sent a request (its id `rid`) that can change the TBC project."""
    if current_call() is None:
        start_call()
    current_call()["writes"].add(rid)


def untrack_write(rid):
    """The bridge refused request `rid` before doing anything: it doesn't count as a change."""
    if current_call() is not None:
        current_call()["writes"].discard(rid)


def write_sent():
    return bool((current_call() or {}).get("writes"))


def request_id():
    return (current_call() or {}).get("request_id")


def outcome_of(code, explicit=None):
    """not_started / failed / unknown for a failed call with this error code (see the module docstring).

    explicit: what the raiser knows. "not_started" is only ever about the request that failed, so after an earlier
    request of the same call was carried out the call as a whole is unknown."""
    if explicit in ("failed", "unknown"):
        return explicit
    if not write_sent():
        return "not_started"
    if explicit == "not_started" or code in NOT_STARTED_CODES or code in ("TBC.TIMEOUT", "TBC.CONNECTION_LOST",
                                                                         "TBC.CANCELLED"):
        return "unknown"
    return "failed"


OUTCOME_TEXT = {
    "unknown": "Outcome unknown: the change may or may not be in the project, or only part of it. Before doing "
               "anything else, check with bridge_status and the read tools (list_points, get_entity, tbc_dialogs), "
               "and never simply resend this call.",
    "failed": "TBC reported this failure while making the change. Changes made through the API are one undo step "
              "that was rolled back; a command panel's Apply may have done part of its work, so look before retrying.",
}

# ---------------------------------------------------------------------------
# Failure advice
# ---------------------------------------------------------------------------
NOT_LISTENING_NOTE = ("TBC isn't listening: it is closed, or its AI connection is off. Ask the user to open TBC and "
                      "turn the AI connection on (TBC MCP ribbon tab > AI Connection, or Macros > MCP > MCP Bridge); "
                      "don't keep retrying until they have.")
REMEMBER_S = 30 * 60
_failures = {}
_failures_lock = threading.Lock()


def _stable(v):
    if isinstance(v, dict):
        return {k: _stable(v[k]) for k in sorted(v) if k not in ("confirm_token",)}
    if isinstance(v, list):
        return [_stable(x) for x in v]
    return v


def count_failure(tool, code, args):
    """How many times this exact call (tool, code, arguments) failed in the last 30 minutes, this one included."""
    fp = hashlib.sha256(json.dumps([tool, code, _stable(args or {})], sort_keys=True, default=str)
                        .encode("utf-8")).hexdigest()[:24]
    now = time.time()
    with _failures_lock:
        for k in [k for k, (t, _) in _failures.items() if now - t > REMEMBER_S]:
            del _failures[k]
        if len(_failures) > 500:
            for k in sorted(_failures, key=lambda k: _failures[k][0])[:100]:
                del _failures[k]
        n = _failures.get(fp, (0, 0))[1] + 1
        _failures[fp] = (now, n)
    return n


def advise(tool, args, code, message, outcome, lessons_fn=None, server_version=None):
    """Advice for a failed call as a dict ({note?, related_lessons?, repeat_count?}), or None. Never raises."""
    try:
        if code in NO_ADVICE_CODES:
            return None
        if outcome == "unknown":
            return {"note": "This call may still have run in TBC: check the project before sending it again."}
        if code in ("TBC.NOT_RUNNING", "TBC.CONNECTION_FAILED"):
            return {"note": NOT_LISTENING_NOTE}
        if code in TRANSIENT_CODES:
            return {"note": "This failure is about TBC's state, not the call: trying again once TBC is free can work "
                            "(tbc_wait_idle; tbc_dialogs for a popup)."}
        if code == "TBC.METHOD_NOT_FOUND":
            return {"note": "This MCP server is %s; the bridge macro in TBC is older and doesn't know this request. "
                            "Ask the user to install the macro that came with this server (install_macro.ps1, then "
                            "restart TBC); bridge_status shows both versions." % (server_version or "newer")}
        out = {}
        if lessons_fn:
            ls = lessons_fn(message)
            if ls:
                out["related_lessons"] = ls
        n = count_failure(tool, code, args)
        if n >= 2:
            out["repeat_count"] = n
            out["note"] = ("This exact call has now failed %d times with %s: sending it unchanged again won't help. "
                           "Change what the message points at, look the object up first, or ask the user."
                           % (n, code or "this error"))
        return out or None
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Big answers
# ---------------------------------------------------------------------------
def _env_kb():
    try:
        return max(16, int(os.environ.get("TBC_MCP_MAX_INLINE_KB", "48")))
    except ValueError:
        return 48


MAX_INLINE_BYTES = _env_kb() * 1024
LONGEST_STRING = 2000
NESTED_ITEMS_WALKED = 20
MAP_KEYS = 8
SMALL_VALUE_BYTES = 2048
KEEP_BYTES = 32 * 1024          # answers at least this big are kept for tbc_report
REPORT_TTL_S = 3600
MAX_REPORTS = 64
MAX_REPORT_BYTES = 8 * 1024 * 1024
MAX_TOTAL_BYTES = 64 * 1024 * 1024


def size_of(v):
    return len(json.dumps(v, ensure_ascii=False, default=str).encode("utf-8"))


def _esc(k):
    return str(k).replace("~", "~0").replace("/", "~1")


def _shorten_strings(v):
    if isinstance(v, str):
        return v if len(v) <= LONGEST_STRING else v[:LONGEST_STRING] + "... (%d characters)" % len(v)
    if isinstance(v, list):
        return [_shorten_strings(x) for x in v]
    if isinstance(v, dict):
        return {k: _shorten_strings(x) for k, x in v.items()}
    return v


def _containers(v, path, root, out):
    """Every list (len > 1) and non-root map (>= MAP_KEYS keys) with its JSON-pointer path."""
    if isinstance(v, list):
        if len(v) > 1:
            out.append((path, v, "list"))
        for i, x in enumerate(v[:NESTED_ITEMS_WALKED]):
            _containers(x, path + "/" + str(i), False, out)
    elif isinstance(v, dict):
        if not root and len(v) >= MAP_KEYS:
            out.append((path, v, "map"))
        keys = list(v.keys())
        for k in keys[:NESTED_ITEMS_WALKED] if len(keys) >= MAP_KEYS and not root else keys:
            _containers(v[k], path + "/" + _esc(k), False, out)


def trim_to_budget(value, budget):
    """A copy of `value` cut to about `budget` bytes, and the cut lists [{path, kept, total, kind?}]."""
    v = _shorten_strings(copy.deepcopy(value))
    totals = {}
    for _ in range(200):
        if size_of(v) <= budget:
            break
        cands = []
        _containers(v, "", True, cands)
        if not cands:
            break
        path, c, kind = max(cands, key=lambda t: size_of(t[1]))
        totals.setdefault(path, (len(c), kind))
        keep = max(1, len(c) // 2)
        if kind == "list":
            del c[keep:]
        else:
            for k in list(c.keys())[keep:]:
                del c[k]
    cut = []
    for path, (total, kind) in sorted(totals.items()):
        node = _at(v, path)
        if node is None:
            continue
        if len(node) < total:
            e = {"path": path or "/", "kept": len(node), "total": total}
            if kind == "map":
                e["kind"] = "map"
            cut.append(e)
    if size_of(v) > budget:
        v = _keep_small(v, 0)
    return v, cut


def _keep_small(v, depth):
    if size_of(v) <= SMALL_VALUE_BYTES:
        return v
    if depth < 3 and isinstance(v, dict):
        return {k: _keep_small(x, depth + 1) for k, x in v.items()}
    return "(left out: too big to send)"


def _at(v, path):
    if not path or path == "/":
        return v
    for part in path.lstrip("/").split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        if isinstance(v, list):
            try:
                v = v[int(part)]
            except (ValueError, IndexError):
                return None
        elif isinstance(v, dict):
            if part not in v:
                return None
            v = v[part]
        else:
            return None
    return v


class ReportStore(object):
    """Big answers kept in memory for an hour (newest MAX_REPORTS, within the byte limits)."""
    def __init__(self):
        self._items = {}
        self._lock = threading.Lock()

    def _sweep(self):
        now = time.time()
        for k in [k for k, r in self._items.items() if r["expires"] < now]:
            del self._items[k]
        while len(self._items) > MAX_REPORTS or sum(r["bytes"] for r in self._items.values()) > MAX_TOTAL_BYTES:
            del self._items[next(iter(self._items))]

    def put(self, tool, value, nbytes):
        if nbytes > MAX_REPORT_BYTES:
            return None
        rid = uuid.uuid4().hex[:16]
        with self._lock:
            self._items[rid] = {"tool": tool, "value": value, "bytes": nbytes, "expires": time.time() + REPORT_TTL_S}
            self._sweep()
            return rid if rid in self._items else None

    def list(self):
        with self._lock:
            self._sweep()
            return [{"report": k, "tool": r["tool"], "bytes": r["bytes"],
                     "expires": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(r["expires"]))}
                    for k, r in self._items.items()]

    def get(self, rid):
        with self._lock:
            self._sweep()
            r = self._items.get(str(rid).replace("tbc://reports/", ""))
            return r["value"] if r else None


REPORTS = ReportStore()


def fit(tool, value, reserve=0):
    """The answer to send for `value`: unchanged when it fits, else a cut copy wrapped with a note and the report id
    to page the rest from. Answers of KEEP_BYTES or more are kept either way (the AI may want to page them).
    reserve: bytes to leave free for what is added to the answer afterwards (the user's rules, with_briefing)."""
    if not isinstance(value, (dict, list)):
        return value
    n = size_of(value)
    rid = REPORTS.put(tool, value, n) if n >= KEEP_BYTES else None
    if n <= MAX_INLINE_BYTES - reserve:
        return value
    trimmed, cut = trim_to_budget(value, max(4096, int(MAX_INLINE_BYTES * 0.85) - reserve))
    where = ", ".join("%s (%d of %d)" % (c["path"], c["kept"], c["total"]) for c in cut) or "long values"
    note = ("This answer is %d KB, more than is sent at once (%d KB). These were cut to their first items: %s. "
            % (n // 1024, MAX_INLINE_BYTES // 1024, where))
    note += ("Read the rest with tbc_report action=page report=%s (path, offset, limit), or ask for less (a limit, "
             "a filter, one object)." % rid) if rid else "Ask for less: a limit, a filter, one object."
    out = {"truncated": True, "answer_bytes": n, "cut_lists": cut, "note": note, "answer": trimmed}
    if rid:
        out["report"] = rid
    return out


def page(rid, path="", offset=0, limit=100):
    """One page of a kept answer: a list's items, a map's entries, or what keys a value has."""
    v = REPORTS.get(rid)
    if v is None:
        raise KeyError("No kept answer %s: answers are kept for an hour, and only while this server runs. Run the "
                       "call again." % rid)
    node = _at(v, path or "")
    if node is None:
        raise ValueError("Nothing at path %r in that answer; give a JSON pointer such as /points." % path)
    offset, limit = max(0, int(offset or 0)), max(1, min(1000, int(limit or 100)))
    if isinstance(node, list):
        items = node[offset:offset + limit]
        nxt = offset + len(items)
        return {"report": rid, "path": path or "/", "total": len(node), "offset": offset, "returned": len(items),
                "next_offset": nxt if nxt < len(node) else None, "items": items}
    if isinstance(node, dict) and len(node) >= MAP_KEYS:
        keys = list(node.keys())[offset:offset + limit]
        nxt = offset + len(keys)
        return {"report": rid, "path": path or "/", "kind": "map", "total": len(node), "offset": offset,
                "returned": len(keys), "next_offset": nxt if nxt < len(node) else None,
                "entries": {k: node[k] for k in keys}}
    if isinstance(node, dict):
        return {"report": rid, "path": path or "/", "kind": "object",
                "keys": [{"key": k, "kind": type(x).__name__, "length": len(x) if isinstance(x, (list, dict)) else None}
                         for k, x in node.items()],
                "value": node if size_of(node) <= MAX_INLINE_BYTES // 2 else None,
                "note": "Not a list: give path as one of the lists above to page through it."}
    return {"report": rid, "path": path or "/", "kind": type(node).__name__, "value": node}


def lesson_words_match(topic, text):
    """True when `topic` (3+ characters) appears in `text` as a whole word (a plural 's' allowed), any case."""
    t = (topic or "").strip()
    if len(t) < 3:
        return False
    return re.search(r"(?<![A-Za-z0-9_])" + re.escape(t) + r"s?(?![A-Za-z0-9_])", text or "", re.I) is not None
