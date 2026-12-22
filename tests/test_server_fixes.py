# Written for and verified on Trimble Business Center 2026.10 (build 44.0.9666.28609). For a newer release, ADD handling for it and keep the 2026.10 behaviour (see README > TBC versions).
"""
Offline tests for the fixes made after the documentation pass (docs/ARCHITECTURE.md, Known issues), without TBC.

Needs TBC
    No. The server's tool handlers are called in-process with the parts that would talk to TBC replaced by small
    stand-ins, and the protocol checks run the real server over stdio against a fake bridge (a local socket
    that answers like the macro, slowly on purpose). Knowledge folders are temporary copies.

How to run
    py -3.12 tests\\test_server_fixes.py

What it checks
    - a valid JSON message that isn't an object gets "Invalid Request" and the server keeps running
    - pings are answered while a slow tool call is still waiting for TBC; tool calls stay in order
    - guard_fill refuses a required field that comes after the field that needs it
    - safe_dismiss closes popups from the highest index down (closing one renumbers the ones after it)
    - ui_grid re-reads a clicked checkbox row by its index, also beyond row 500
    - create_points refuses numbers counted up from start_id that already exist
    - tbc_export checks the path before opening the Export pane, and an untouched file isn't "exported"
    - tbc_memory with command= stores the lesson under the command, so the confirm gate applies to it
    - the live suites' run() ignores --keep when choosing tests, and save_results() writes into tests\\
    - write_tab_skill.py works without a "tab" key; tools\\sdkdoc.py honors TBC_SDK_DOCS and never caches nothing
    - tbc_help no longer imports html.parser
    - a popup waiting for an answer isn't "computing" (tbc_busy); the known OK-only information popup is answered
      with OK by call_bridge_watched, ui_after and safe_dismiss; an unknown one is reported, never pressed
    - the live suites record a FAIL for a popup left open after a test, and run MANUAL tests only on request
    - sessions, error codes and outcomes (also of calls of several steps), failure advice, big answers, the briefing
    - popups: the safest button first, progress windows never pressed, the license guard on every way to press a button,
      standard Windows dialogs under the user's permission level
    - create_points stops at a TBC error; the macro and the server name the same write methods and bridge version

Pass / fail
    PASS/FAIL per check; exit code 0 when all pass, else 1. Nothing outside temporary folders is written.
"""
import ast, contextlib, io, json, os, shutil, socket, subprocess, sys, tempfile, threading, time

here = os.path.dirname(os.path.abspath(__file__))
repo = os.path.normpath(os.path.join(here, ".."))
server = os.path.join(repo, "mcp_server", "tbc_mcp_server.py")
work = tempfile.mkdtemp(prefix="tbc_mcp_fixes_")
general = os.path.join(work, "general")
os.makedirs(os.path.join(general, "commands"))
os.environ.update({"TBC_MCP_KNOWLEDGE_DIR": general, "PROJECT_KNOWLEDGE_DIR": os.path.join(work, "shared"),
                   "TBC_MCP_INFO": os.path.join(work, "no_bridge.json"), "TBC_MCP_EXIT_WITH_TBC": "0",
                   "TBC_MCP_USER_DIR": os.path.join(work, "user"), "TBC_MCP_SESSIONS_DIR": os.path.join(work, "no_sessions")})
sys.path.insert(0, os.path.join(repo, "mcp_server"))
sys.path.insert(0, here)
import tbc_mcp_server as S  # noqa: E402

ok = True


def check(cond, label):
    """Print PASS/FAIL for one check and remember a failure in `ok` (the exit code)."""
    global ok
    ok = ok and bool(cond)
    print(("PASS " if cond else "FAIL ") + label)


def raises(fn, text):
    """True when fn() raises an exception whose message contains `text` (case-insensitive)."""
    try:
        fn()
    except Exception as ex:
        return text.lower() in str(ex).lower()
    return False


class patched:
    """Temporarily replace attributes of a module (restored on exit)."""
    def __init__(self, mod, **values):
        """Remember the module and the attribute values to put in place."""
        self.mod, self.values, self.saved = mod, values, {}

    def __enter__(self):
        """Save the current attributes and set the stand-ins."""
        for k, v in self.values.items():
            self.saved[k] = getattr(self.mod, k)
            setattr(self.mod, k, v)

    def __exit__(self, *exc):
        """Put the saved attributes back (also after an exception, which is not swallowed)."""
        for k, v in self.saved.items():
            setattr(self.mod, k, v)


# --- 1. protocol: non-object JSON, pings during a slow call ---------------------------------------------------
class FakeBridge:
    """Answers bridge requests like the macro does; project_info takes `delay` seconds."""
    def __init__(self, delay):
        """Listen on a free loopback port and start the accept thread (daemon, dies with the test)."""
        self.delay, self.token = delay, "fake-token-123456"
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(5)
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        """Accept connections forever, one thread each, like the macro's accept thread."""
        while True:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self.one, args=(c,), daemon=True).start()

    def one(self, c):
        """Answer one request line (the server's call_bridge sends one request per connection).

        The token is not checked: this stand-in only has to look like the macro to the server.
        """
        with c:
            req = json.loads(c.makefile("r", encoding="utf-8").readline())
            if req["method"] == "project_info":
                time.sleep(self.delay)
                result = {"name": "Fake", "path": ""}
            else:
                result = {"result": "", "stdout": ""}
            c.sendall((json.dumps({"id": req["id"], "ok": True, "result": result}) + "\n").encode("utf-8"))


fake = FakeBridge(delay=3.0)
info = os.path.join(work, "bridge.json")
with open(info, "w") as f:
    json.dump({"port": fake.port, "token": fake.token, "pid": os.getpid()}, f)
p = subprocess.Popen([sys.executable, server], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                     env=dict(os.environ, TBC_MCP_INFO=info), text=True, encoding="utf-8")


def send(obj):
    """Write one JSON-RPC line to the server's stdin (a str is sent as it is, to test malformed input)."""
    p.stdin.write((obj if isinstance(obj, str) else json.dumps(obj)) + "\n")
    p.stdin.flush()


def read():
    """Read and parse the server's next stdout line (blocks until it comes)."""
    return json.loads(p.stdout.readline())


send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}}})
check(read().get("id") == 1, "server answers initialize")
send("[1, 2]")
r = read()
check(r.get("error", {}).get("code") == -32600, "a JSON array gets 'Invalid Request' (-32600): %s" % r.get("error"))
send({"jsonrpc": "2.0", "id": 2, "method": "ping"})
check(read().get("id") == 2 and p.poll() is None, "...and the server is still running")
t0 = time.time()
send({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "project_info", "arguments": {}}})
send({"jsonrpc": "2.0", "id": 4, "method": "ping"})
first = read()
t_first = time.time() - t0
second = read()
t_second = time.time() - t0
check(first.get("id") == 4 and t_first < 2.0, "a ping is answered while a tool call waits for TBC (%.1fs)" % t_first)
check(second.get("id") == 3 and not second["result"]["isError"] and t_second >= 2.5,
      "the slow tool call still completes (%.1fs)" % t_second)
send({"jsonrpc": "2.0", "id": 5, "method": "tools/list"})
send({"jsonrpc": "2.0", "id": 6, "method": "tools/list"})
check([read().get("id"), read().get("id")] == [5, 6], "queued requests are answered in order")
p.stdin.close()
p.wait(timeout=15)

# --- 2. guard_fill: field order ---------------------------------------------------------------------------------
panel = {"command": {"key": "DivideArea"}, "fields": [{"label": "Area to Divide", "value": ""}]}
with patched(S, ui_state=lambda *a, **k: panel):
    check(raises(lambda: S.guard_fill([["Origin", "1"], ["Area to Divide", 5]]), "fill 'area to divide' first"),
          "guard_fill refuses the required field AFTER the trigger field")
    check(S.guard_fill([["Area to Divide", 5], ["Origin", "1"]]) is None, "...and passes it BEFORE")
    panel["fields"][0]["value"] = "Lot 1"
    check(S.guard_fill([["Origin", "1"]]) is None, "...and passes when the panel already has it")

# --- 3. safe_dismiss: highest index first -----------------------------------------------------------------------
used = []
dialogs = [{"index": i, "title": "Popup %d" % i, "buttons": ["Cancel"], "message": ""} for i in range(3)]
with patched(S, run_ipy=lambda m, a, args, **k: used.append(args.get("scope") or args.get("index")) or {},
             dialogs_snapshot=lambda *a, **k: [], native_dialogs=lambda **k: None):
    with patched(S.time, sleep=lambda s: None):
        S.safe_dismiss(dialogs)
check(used == ["dialog:2", "dialog:1", "dialog:0"], "safe_dismiss works from the highest index down: %s" % used)

# --- 3b. is_error_dialog: a "<<" button alone isn't an error report -------------------------------------------------
# Found live (TBC 2026.10): Line Style Manager, an ordinary dialog with Cancel / OK / << / < / X, was logged as a TBC
# error and stopped the work. The error report itself has only "<<" and OK.
check(S.is_error_dialog({"title": "Trimble Business Center", "message": "Something failed.", "buttons": ["<<", "OK"]})
      and S.is_error_dialog({"title": "", "message": "", "buttons": [">>", " ok "]}),
      "an error report (<< / OK) is an error dialog")
check(not S.is_error_dialog({"title": "Line Style Manager", "message": "", "buttons": ["Cancel", "OK", "<<", "<", "X"]})
      and not S.is_error_dialog({"title": "Symbol Manager", "message": "", "buttons": ["Cancel", "OK", "<<", "<", "X"]}),
      "Line Style Manager and Symbol Manager (Cancel / OK / << / < / X) are not")
check(S.is_error_dialog({"title": "Error", "message": "", "buttons": ["OK"]})
      and S.is_error_dialog({"title": "TBC", "message": "Unhandled exception in command", "buttons": ["Cancel", "<<"]})
      and not S.is_error_dialog({"title": "Save", "message": "Save changes?", "buttons": ["Yes", "No", "Cancel"]}),
      "the wording and the 'Error' title still count; an ordinary question doesn't")

# --- 4. ui_grid set: re-read the clicked row by its index -------------------------------------------------------
state = {"clicked": False}


def grid_ipy(module, action, args, **k):
    """Stand-in for run_ipy: a checkbox grid whose row 600 turns checked once grid_click has run."""
    if action == "grid_read":
        n = min(int(args.get("limit") or 200), 1000)
        return {"columns": [{"name": "Chk", "header": "Chk", "type": "CheckBoxColumn"}],
                "rows": [{"_row": i, "Chk": i == 600 and state["clicked"]} for i in range(n)]}
    if action == "grid_click":
        state["clicked"] = True
        return {"row": 600}
    if action == "state":
        return {"modal_dialogs": [], "calculating": False}  # the idle check before the edit
    raise AssertionError(action)


with patched(S, run_ipy=grid_ipy, ui_after=lambda *a, **k: {}, native_dialogs=lambda **k: []):
    r = S.t_ui_grid({"action": "set", "row": 600, "column": "Chk", "value": True})
check(r.get("clicked") and r.get("now") is True and "warning" not in r, "ui_grid set finds row 600 after the click: %s" % r)

# --- 5. create_points: start_id clashes -------------------------------------------------------------------------
existing, created = {"5", "6"}, []


def points_bridge(method, params=None, timeout=None):
    """Stand-in for call_bridge: the ID check reports `existing` as taken; create_points only records the names.

    The ID check's code (NEXT_ID_CODE) starts with a line `args = [...]`, so the names asked about are read back
    from it.
    """
    if method == "execute_python":
        names = ast.literal_eval(params["code"].split("\n", 1)[0].split("=", 1)[1].strip())
        return {"result": {"max_numeric": 6, "taken": [n for n in names if n in existing]}}
    if method == "create_points":
        created.append([q["name"] for q in params["points"]])
        return {"points": []}
    raise AssertionError(method)


pts = [{"easting": 1, "northing": 1}, {"easting": 2, "northing": 2}, {"easting": 3, "northing": 3}]
with patched(S, call_bridge=points_bridge):
    check(raises(lambda: S.t_create_points({"points": [dict(x) for x in pts], "start_id": 4}), "['5', '6'] already exist")
          and not created, "numbers counted from start_id that already exist are refused before anything is made")
    S.t_create_points({"points": [dict(x) for x in pts], "start_id": 4, "allow_duplicates": True})
    S.t_create_points({"points": [dict(x) for x in pts]})
check(created == [["4", "5", "6"], ["7", "8", "9"]], "allow_duplicates still works; no start_id continues after the highest: %s" % created)

# --- 6. tbc_export: path checked first; an untouched file isn't exported ----------------------------------------
opened = []
with patched(S, t_command_ui_open=lambda a: opened.append(a["key"])):
    check(raises(lambda: S.t_export({"category": "CAD", "format": "DXF", "path": "out.dxf"}), "full file path") and not opened,
          "a relative export path is refused before the Export pane opens")
target = os.path.join(work, "old.csv")
with open(target, "w") as f:
    f.write("old")
os.utime(target, (time.time() - 60, time.time() - 60))
write_it = {"on": False}


def fake_fill(a):
    """Stand-in for command_ui_fill: rewrites the target file only when write_it["on"] (a real export)."""
    if write_it["on"]:
        with open(target, "w") as f:
            f.write("new export")
    return {"set": []}


with patched(S, t_command_ui_open=lambda a: opened.append(a["key"]), run_ipy=lambda *a, **k: {"chosen": True},
             ui_state=lambda *a, **k: {"fields": []}, t_command_ui_fill=fake_fill, wait_idle=lambda *a, **k: 0,
             _close_pane=lambda: None, FILL_SETTLE_S=0):
    r = S.t_export({"category": "Custom", "format": "P,N,E", "path": target, "overwrite": True})
    check(r["exported"] is False and "warning" in r, "with overwrite=true an untouched old file is not 'exported'")
    write_it["on"] = True
    r = S.t_export({"category": "Custom", "format": "P,N,E", "path": target, "overwrite": True})
    check(r["exported"] is True and "warning" not in r, "...and a rewritten one is")

# --- 7. tbc_memory: command= puts the lesson under the command --------------------------------------------------
with open(os.path.join(general, "commands", "fakecmd.json"), "w") as f:
    json.dump({"key": "fakecmd", "fields": [], "buttons": [], "notes": []}, f)
rec = S.t_memory({"action": "add", "text": "Fake Command acts immediately, no panel", "topic": "panels", "command": "fakecmd"})
check(rec["topic"] == "fakecmd" and "panels" in rec["tags"], "the lesson's topic is the command, the given topic a tag: %s" % rec)
check(raises(lambda: S.check_known_danger("fakecmd", False), "confirm needed"), "...so the confirm gate now applies to the command")
check("fakecmd" in rec.get("note", ""), "...and the warning names the command")
damaged = os.path.join(general, "commands", "brokencmd.json")
with open(damaged, "w") as f:
    f.write("{half")
rec = S.t_memory({"action": "add", "text": "Its second box takes a slope in percent", "command": "brokencmd"})
check(rec.get("id") and "is saved" in rec.get("command_note", "") and open(damaged).read() == "{half",
      "a lesson for a command whose record is damaged is still saved, and the answer says what wasn't: %s" % rec.get("command_note"))

# --- 8. live-suite helpers: --keep, results file ----------------------------------------------------------------
import tbc_testkit as T  # noqa: E402
ran = []


def t_one():
    """Dummy live-suite test: records that it ran (guards run()'s choice of tests)."""
    ran.append("one")


def t_two():
    """Dummy live-suite test: records that it ran (guards run()'s choice of tests)."""
    ran.append("two")


with patched(S, wait_idle=lambda *a, **k: 0, dialogs_snapshot=lambda *a, **k: []), patched(T, done=lambda: None), \
        patched(T.time, sleep=lambda s: None):
    T.run([t_one, t_two], ["--keep"])
    T.run([t_one, t_two], ["two", "--keep"])
check(ran == ["one", "two", "two"], "run() ignores --keep when choosing tests: %s" % ran)
res_name = "zz_selftest_results.json"
cwd = os.getcwd()
os.chdir(work)
try:
    T.save_results(res_name)
finally:
    os.chdir(cwd)
check(os.path.exists(os.path.join(here, res_name)) and not os.path.exists(os.path.join(work, res_name)),
      "save_results writes into tests\\ whatever the current folder is")
os.remove(os.path.join(here, res_name))

# --- 9. write_tab_skill.py without a "tab" key, sdkdoc.py, tbc_help ---------------------------------------------
fake_repo = os.path.join(work, "repo")
os.makedirs(os.path.join(fake_repo, "tests", "tab_data"))
os.makedirs(os.path.join(fake_repo, "tools"))
shutil.copy(os.path.join(here, "write_tab_skill.py"), os.path.join(fake_repo, "tests"))
shutil.copy(os.path.join(repo, "tools", "sdkdoc.py"), os.path.join(fake_repo, "tools"))
with open(os.path.join(fake_repo, "tests", "tab_data", "demo_tab_survey.json"), "w") as f:
    json.dump({"results": [{"group": "G", "key": "democmd", "caption": "Demo", "outcome": "panel", "fields": ["F"], "buttons": ["OK"]}]}, f)
out = subprocess.run([sys.executable, os.path.join(fake_repo, "tests", "write_tab_skill.py"), "demo", "democat"],
                     capture_output=True, text=True)
skill = os.path.join(fake_repo, "knowledge", "skills", "democat", "demo_tab_overview.skill.md")
check(out.returncode == 0 and os.path.exists(skill) and "DEMO ribbon tab" in open(skill, encoding="utf-8").read(),
      "write_tab_skill.py works on a survey without a 'tab' key")

sdk = os.path.join(work, "sdk")
os.makedirs(sdk)
sdkdoc = os.path.join(fake_repo, "tools", "sdkdoc.py")
cache = os.path.join(fake_repo, "tools", "sdkdoc.pkl")
out = subprocess.run([sys.executable, sdkdoc, "Foo"], capture_output=True, text=True, env=dict(os.environ, TBC_SDK_DOCS=sdk))
check(out.returncode != 0 and "No SDK XML docs" in (out.stderr + out.stdout) and not os.path.exists(cache),
      "sdkdoc.py with no docs says so and caches nothing")
with open(os.path.join(sdk, "Demo.xml"), "w") as f:
    f.write('<doc><assembly><name>DemoAsm</name></assembly><members><member name="T:Foo.Bar"><summary>Hello there</summary>'
            '</member></members></doc>')
out = subprocess.run([sys.executable, sdkdoc, "Foo"], capture_output=True, text=True, env=dict(os.environ, TBC_SDK_DOCS=sdk))
check(out.returncode == 0 and "[DemoAsm] T:Foo.Bar  -- Hello there" in out.stdout and os.path.exists(cache),
      "sdkdoc.py reads TBC_SDK_DOCS and caches what it found")

out = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, %r); import tbc_help; print('html.parser' in sys.modules)"
                      % os.path.join(repo, "mcp_server")], capture_output=True, text=True)
check(out.stdout.strip() == "False", "tbc_help no longer imports html.parser (it crashed CPython 3.15)")

# --- 10. popups that wait for an answer (found live: "Projection Definition" after the first point) -------------
proj_popup = {"index": 0, "title": "Projection Definition", "buttons": ["OK"],
              "message": "1000.000 ft 2000.000 ft The false origin values in the projection definition will be "
                         "automatically updated using grid point '1'."}
progress = {"index": 0, "title": "Compute Project", "buttons": ["Cancel"], "message": "Computing the project"}
in_loop = lambda m, p=None, timeout=None: {"result": True}  # InCalculateLoop stays True behind such a popup
with patched(S, ui_state=lambda *a, **k: {}, call_bridge=in_loop):
    with patched(S, dialogs_snapshot=lambda *a, **k: [proj_popup]):
        check(S.tbc_busy() is False, "tbc_busy: a popup waiting for an answer is not 'computing' (wait_idle won't sit out its timeout)")
    with patched(S, dialogs_snapshot=lambda *a, **k: [progress]):
        check(S.tbc_busy() is True, "...a progress window still is")
    with patched(S, dialogs_snapshot=lambda *a, **k: []):
        check(S.tbc_busy() is True, "...and so is the calculate loop without any popup")
check(S.is_known_ok_popup(proj_popup) and not S.is_known_ok_popup(dict(proj_popup, buttons=["OK", "Cancel"]))
      and not S.is_known_ok_popup(dict(proj_popup, title="Other")), "only the listed OK-only information popup is known")

clicked = threading.Event()
popup_now = {"which": proj_popup}


def blocked_bridge(method, params=None, timeout=None):
    """Stand-in for call_bridge: the request hangs (like the macro behind a modal popup) until the popup is
    clicked, then answers."""
    clicked.wait(10)
    return {"points": [{"name": "1"}]} if clicked.is_set() else {"timed_out": True}


def click_ipy(module, action, args, **k):
    """Stand-in for run_ipy: pressing a popup's button closes it and lets the hanging request finish."""
    used.append((action, args.get("button"), args.get("scope")))
    clicked.set()
    return {"pressed": args.get("button")}


used = []
with patched(S, call_bridge=blocked_bridge, run_ipy=click_ipy,
             dialogs_snapshot=lambda *a, **k: [] if clicked.is_set() else [popup_now["which"]]):
    t0 = time.time()
    r = S.call_bridge_watched("create_points", {}, first_wait=0.1, poll=0.1)
    check(r.get("points") and r.get("popups_answered") and used == [("click", "OK", "dialog:0")] and time.time() - t0 < 5,
          "call_bridge_watched presses OK on the known popup and the request completes: %s" % used)
    clicked.clear()
    used[:] = []
    popup_now["which"] = dict(proj_popup, title="Something Else", buttons=["Yes", "No"])
    check(raises(lambda: S.call_bridge_watched("create_points", {}, first_wait=0.1, poll=0.1), "tbc_dialogs") and not used,
          "...an unknown popup is reported (nothing pressed) instead of waiting for the timeout")
    clicked.set()  # let the stand-in request end

used = []
with patched(S, ui_state=lambda *a, **k: {"open_command": None}, dialogs_snapshot=lambda *a, **k: [proj_popup],
             wait_idle=lambda *a, **k: 0, run_ipy=lambda m, a, args, **k: used.append((a, args.get("button"))) or {}):
    with patched(S.time, sleep=lambda s: None):
        snap = S.ui_after(0)
        acts = S.safe_dismiss([proj_popup])
check(snap.get("popups_answered") and "dialogs" not in snap, "ui_after answers the known popup instead of leaving it: %s" % snap)
check(used[-1] == ("click", "OK") and acts[0]["action"].startswith("pressed OK"), "safe_dismiss presses its OK, not X: %s" % acts)

# --- 11. live-suite helpers: popup guard, MANUAL tests opt-in -------------------------------------------------
before = len(T.results)
with patched(S, wait_idle=lambda *a, **k: 0, dialogs_snapshot=lambda *a, **k: [proj_popup]), patched(T, done=lambda: None), \
        patched(T.time, sleep=lambda s: None), contextlib.redirect_stdout(io.StringIO()):
    T.run([t_one], [])  # its expected "FAIL one popups" line is kept out of this test's own PASS/FAIL output
check([x for x in T.results[before:] if x["test"] == "one popups" and not x["ok"]],
      "run() records a FAIL when a popup is left open after a test")
ran[:] = []
with patched(S, wait_idle=lambda *a, **k: 0, dialogs_snapshot=lambda *a, **k: []), patched(T, done=lambda: None), \
        patched(T.time, sleep=lambda s: None):
    T.run([t_one], [], manual=[t_two])
    T.run([t_one], ["--manual"], manual=[t_two])
    T.run([t_one], ["two"], manual=[t_two])
check(ran == ["one", "one", "two", "two"], "MANUAL tests run only when named or with --manual: %s" % ran)

# --- 12. 0.6.0: sessions (sessions.py), as Civil 3D MCP 3.x -----------------------------------------------------
import re  # noqa: E402
import sessions as SE  # noqa: E402
import answers as AN  # noqa: E402
K = S.K
sdir = os.environ["TBC_MCP_SESSIONS_DIR"]
os.makedirs(sdir, exist_ok=True)


def write_session(pid, num, key="a" * 64, **extra):
    """A session file as bridge 0.3.0 writes it."""
    d = dict(protocol=1, sessionNumber=num, host="127.0.0.1", port=47820 + num, processId=pid, key=key,
             bridgeVersion="0.3.0", passwordRequired=False, **extra)
    with open(os.path.join(sdir, "%d.json" % pid), "w", encoding="utf-8") as f:
        json.dump(d, f)


alive = lambda pid: pid in (1001, 1002)  # noqa: E731  pids 1001 and 1002 "run"; anything else has exited
check(raises(lambda: SE.resolve(alive), "No TBC window has the AI connection on"), "no session -> TBC.NOT_RUNNING")
write_session(1001, 1)
write_session(9999, 3)            # a crashed TBC's file: ignored
with open(os.path.join(sdir, "notes.json"), "w") as f:
    f.write("{}")                 # not <digits>.json: ignored
with open(os.path.join(sdir, "1003.json"), "w") as f:
    f.write("{half")              # half-written: ignored
s1 = SE.resolve(alive)
check(s1["sessionNumber"] == 1 and s1["port"] == 47821 and s1["key"] == "a" * 64, "one running session is used by itself")
write_session(1002, 2, key="b" * 64)
try:
    SE.resolve(alive)
    check(False, "two sessions -> TBC.SESSION_REQUIRED")
except SE.SessionProblem as ex:
    check(ex.code == "TBC.SESSION_REQUIRED" and "sessions 1, 2" in str(ex) and "Nothing was sent" in str(ex),
          "two sessions -> TBC.SESSION_REQUIRED naming them: %s" % ex)
check(SE.use(2, alive)["sessionNumber"] == 2 and SE.resolve(alive)["key"] == "b" * 64, "use() picks session 2")
check("key" not in SE.public(SE.resolve(alive)), "public() never shows the key")
os.remove(os.path.join(sdir, "1002.json"))
try:
    SE.resolve(alive)
    check(False, "the chosen session went away and exactly one other runs -> TBC.UNAVAILABLE")
except SE.SessionProblem as ex:
    check(ex.code == "TBC.UNAVAILABLE" and SE.chosen() == 2,
          "the chosen session went away and exactly one other runs -> TBC.UNAVAILABLE, no switch by itself")
check(SE.use(1, alive)["sessionNumber"] == 1 and SE.resolve(alive)["sessionNumber"] == 1,
      "after the user picks again (use 1) requests go to session 1")
alive3 = lambda pid: pid in (1001, 1002, 1003)  # noqa: E731
write_session(1002, 2, key="b" * 64)
write_session(1003, 3, key="d" * 64)
SE.use(3, alive3)
os.remove(os.path.join(sdir, "1003.json"))
try:
    SE.resolve(alive3)
    check(False, "the chosen session went away with two others running -> TBC.UNAVAILABLE")
except SE.SessionProblem as ex:
    check(ex.code == "TBC.UNAVAILABLE", "the chosen session went away with two others running -> TBC.UNAVAILABLE, never a guess")
os.remove(os.path.join(sdir, "1002.json"))
SE._chosen["number"] = None
SE.remember_grant("a" * 64, "c" * 64)
check(SE.resolve(alive)["grant"] == "c" * 64, "an unlock grant is sent with the session's requests")
SE.forget_grant("a" * 64)
for n in os.listdir(sdir):
    os.remove(os.path.join(sdir, n))
legacy = os.environ["TBC_MCP_INFO"]
with open(legacy, "w") as f:
    json.dump({"port": 47821, "token": "t" * 32, "pid": 1001, "version": "0.2.0"}, f)
lg = SE.resolve(alive)
check(lg.get("legacy") and lg["key"] == "t" * 32 and lg["bridgeVersion"] == "0.2.0",
      "no session file: bridge 0.2.0's info file is still used")
with open(legacy, "w") as f:
    json.dump({"port": 47821, "token": "t" * 32, "pid": 4242}, f)
check(raises(lambda: SE.resolve(alive), "not running") and not os.path.exists(legacy),
      "a stale 0.2.0 info file (dead pid) is reported and removed")

# --- 13. 0.6.0: what the bridge is told a request does, and the envelope ------------------------------------------
check(S.bridge_intent("create_points", {}) == "edit" and S.bridge_intent("list_points", {}) == "read"
      and S.bridge_intent("execute_python", {}) == "code"
      and S.bridge_intent("execute_python", {"intent": "query"}) == "query",
      "bridge_intent: dedicated writes are edit, reads read, python without an intent is code")
sent = []


class FakeSock(object):
    """Stands in for socket.create_connection: records the request, answers like bridge 0.3.0."""
    def __init__(self, reply):
        self.reply = reply

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def settimeout(self, t):
        pass

    def sendall(self, b):
        sent.append(json.loads(b.decode("utf-8")))

    def recv(self, n):
        r, self.reply = self.reply, b""
        return r


write_session(1001, 1)
reply = (json.dumps({"id": 1, "ok": False, "code": "TBC.PERMISSION_DENIED", "error": "The user has set the AI to "
                     "Read only"}) + "\n").encode("utf-8")
with patched(S, pid_alive=alive), patched(S.socket, create_connection=lambda *a, **k: FakeSock(reply)):
    AN.start_call()
    try:
        S.call_bridge("create_layer", {"name": "X"})
        check(False, "a refusal by the bridge raises")
    except S.BridgeError as ex:
        check(ex.code == "TBC.PERMISSION_DENIED" and AN.outcome_of(ex.code, ex.outcome) == "not_started",
              "a permission refusal keeps its code and counts as not started")
check(sent[-1]["auth"] == "a" * 64 and sent[-1]["token"] == "a" * 64 and sent[-1]["method"] == "create_layer",
      "requests carry the session key as auth (and token, for bridge 0.2.0)")
for n in os.listdir(sdir):
    os.remove(os.path.join(sdir, n))

# --- 14. 0.6.0: outcomes, failure advice, big answers -----------------------------------------------------------
AN.start_call()
check(AN.outcome_of("TBC.ERROR") == "not_started", "nothing that changes the project was sent -> not_started")
AN.track_write()
check(AN.outcome_of("TBC.ERROR") == "failed" and AN.outcome_of("TBC.TIMEOUT") == "unknown",
      "after a change was sent: an error is failed, a timeout unknown")
check(AN.outcome_of("TBC.PAUSED") == "unknown" and AN.outcome_of("TBC.PAUSED", "not_started") == "unknown",
      "a pause refusal after an earlier change of the same call was carried out is unknown, not not_started")
AN.start_call()
AN.track_write("r1")
AN.untrack_write("r1")
check(AN.outcome_of("TBC.PAUSED") == "not_started", "...and not_started when the refused request was the only one")
AN.advise("create_layer", {"name": "X"}, "TBC.ERROR", "boom", "failed")
adv = AN.advise("create_layer", {"name": "X"}, "TBC.ERROR", "boom", "failed")
check(adv and adv.get("repeat_count") == 2 and "won't help" in adv["note"], "the same failure twice -> a repeat note")
check(AN.advise("x", {}, "TBC.PERMISSION_DENIED", "no", "not_started") is None, "no advice on a permission refusal")
check("isn't listening" in AN.advise("x", {}, "TBC.NOT_RUNNING", "no", "not_started")["note"],
      "TBC not reachable -> ask the user to turn the connection on, don't retry")
big = {"count": 4000, "points": [{"name": str(i), "easting": 10500.0 + i, "northing": 20500.0,
                                  "feature_code": "GRID" * 5} for i in range(4000)]}
cut = AN.fit("list_points", big)
check(cut.get("truncated") and AN.size_of(cut) < AN.MAX_INLINE_BYTES and cut["answer"]["count"] == 4000
      and cut["cut_lists"][0]["path"] == "/points" and cut["cut_lists"][0]["total"] == 4000,
      "a big answer is cut to fit, keeps its small facts and says what was cut")
pg = AN.page(cut["report"], "/points", 3990, 100)
check(pg["total"] == 4000 and pg["returned"] == 10 and pg["next_offset"] is None and pg["items"][0]["name"] == "3990",
      "tbc_report pages the rest of a cut answer")
check(AN.fit("x", {"a": 1}) == {"a": 1}, "a small answer is sent as it is")

# --- 15. 0.6.0: instructions, release names, lessons about Python's own import lines ----------------------------
init = S.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}})
check(len(init["instructions"]) <= S.MAX_INSTRUCTIONS_CHARS < 4096 and init["protocolVersion"] == "2025-11-25",
      "instructions under 3,900 characters (%d); protocol 2025-11-25 accepted" % len(init["instructions"]))
check(init["instructions"].split("\n")[1].startswith("FIRST in every chat, read the skill 'working_safely_in_tbc'"),
      "the instructions' second line sends the AI to the briefing skill")
check([S.release_name(x) for x in ("26.10", "26.20.1", "2027.10", "beta")] == ["2026.10", "2026.20.1", "2027.10", "beta"],
      "a TBC DisplayVersion with a service pack (26.20.1) is named 2026.20.1; unknown formats stay as they are")
os.makedirs(os.path.dirname(K.MEMORY), exist_ok=True)
with open(K.MEMORY, "a", encoding="utf-8") as f:
    f.write(json.dumps({"id": 5001, "topic": "import", "tags": ["import", "csv"], "text": "Import lesson"}) + "\n")
with open(os.path.join(general, "commands", "import.json"), "w") as f:
    json.dump({"key": "import"}, f)
code = "import clr\nfrom System import Array\nresult = 1"
check(not [l for l in K.lessons_relevant_to(code) if l["topic"] == "import"],
      "Python's own 'import' lines don't bring the Import command's lessons")
check([l for l in K.lessons_relevant_to("run_command('import')") if l["topic"] == "import"],
      "code that names the import command still does")
check(not K.lessons_relevant_to("import failed", min_topics=2)
      and K.lessons_relevant_to("import of the csv failed", min_topics=2),
      "an error message needs two of a lesson's topics")
res = S.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "tbc_report", "arguments": {"action": "page", "report": "nope"}}})
check(res["isError"] and res["_meta"]["errorCode"] == "TBC.OBJECT_NOT_FOUND" and res["_meta"]["outcome"] == "not_started"
      and res["content"][0]["text"].startswith("[TBC.OBJECT_NOT_FOUND, outcome: not_started]"),
      "an error result carries its code and outcome")

# --- 16. 0.6.0: the user's rules come with the first result when the briefing skill wasn't read ------------------
K.add_pref("Close the panels you opened when done")
S._briefing.update(read=False, sent=False)
first, second = S.briefing_for("list_layers", {"a": 1}), S.briefing_for("list_layers", {"b": 2})
check("Close the panels you opened" in first.get("for_this_user", "") and "read_first" in first
      and not second, "the first result of a chat that skipped working_safely_in_tbc brings the rules, once")
S._briefing.update(read=True, sent=False)
check(not S.briefing_for("list_layers", {"c": 3}), "...and none once the skill was read")
S._briefing.update(read=False, sent=False)
for i in range(40):
    K.add_pref("Rule number %d: %s" % (i, " ".join("word%d%d" % (i, j) for j in range(12))))
whole = K.knowledge_briefing()


def call_tool(name, args=None):
    """One tools/call through handle(): the result, and its first text block parsed as JSON (None for an error)."""
    r = S.handle({"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {"name": name, "arguments": args or {}}})
    return r, (None if r["isError"] else json.loads(r["content"][0]["text"]))


with patched(S, call_bridge=lambda *a, **k: big):
    r, v = call_tool("list_points")
check(len(whole) > 2000 and v["for_this_user"] == whole and v["truncated"] and AN.size_of(v) <= AN.MAX_INLINE_BYTES,
      "the rules come whole with a first answer that is too big to send, and the answer still fits (%d bytes)" % AN.size_of(v))
S._briefing.update(read=True, sent=True)

# --- 17. outcomes of whole tool calls ------------------------------------------------------------------------------
write_session(1001, 1)
replies = []          # what the stand-in bridge answers, in order: a dict, or "cut" for half an answer


def fake_connection(*a, **k):
    """socket.create_connection stand-in: the next prepared reply."""
    rep = replies.pop(0)
    return FakeSock(b'{"id": "x", "ok": tr' if rep == "cut" else (json.dumps(rep) + "\n").encode("utf-8"))


OK_ = {"id": 1, "ok": True, "result": {"result": None}}
ERR = {"id": 1, "ok": False, "code": "TBC.ERROR", "error": "boom"}
PAUSED = {"id": 1, "ok": False, "code": "TBC.PAUSED", "error": "The user has paused the AI."}


def outcome(name, args, *reps):
    """Outcome of a tool call whose bridge requests get these replies."""
    replies[:] = list(reps)
    with patched(S, pid_alive=alive), patched(S.socket, create_connection=fake_connection):
        r, _ = call_tool(name, args)
    return r["_meta"].get("outcome"), r["_meta"].get("errorCode")


check(outcome("create_linestring", {"vertices": []}, ERR) == ("failed", "TBC.ERROR"),
      "an error of a change sent from the helper thread is failed, not not_started")
check(outcome("create_linestring", {"vertices": []}, "cut") == ("unknown", "TBC.CONNECTION_LOST"),
      "half an answer to a change: connection lost, outcome unknown")
check(outcome("create_linestring", {"vertices": []}, PAUSED) == ("not_started", "TBC.PAUSED"),
      "a change the bridge refused is not_started")
check(outcome("list_layers", {}, ERR) == ("not_started", "TBC.ERROR"), "a failed read changed nothing")


def two_steps(a):
    """A made-up tool of several steps: a change that works, then the given second step."""
    S.call_bridge("create_layer", {"name": "X"})
    a["second"]()


def fail_key():
    """A mistake in our own code after the change."""
    return {}["missing"]


S.TOOL_MAP["zz_two_steps"] = ("zz_two_steps", "", {}, two_steps, {"readOnlyHint": False})
check(outcome("zz_two_steps", {"second": lambda: S.call_bridge("create_layer", {"name": "Y"})}, OK_, PAUSED)[0] == "unknown",
      "refused at the second step, after the first was carried out: unknown")
check(outcome("zz_two_steps", {"second": fail_key}, OK_) == ("unknown", "TBC.ERROR"),
      "a KeyError after a change isn't 'invalid input, nothing ran'")
check(outcome("zz_two_steps", {"second": lambda: S.check_known_danger("fakecmd", False)}, OK_)[0] == "unknown",
      "a refusal by the server itself after a change is unknown too")
del S.TOOL_MAP["zz_two_steps"]
check(outcome("run_command", {}) == ("not_started", "TBC.INVALID_INPUT"), "a missing argument before anything was sent is not_started")
for n in os.listdir(sdir):
    os.remove(os.path.join(sdir, n))
clicked.clear()
with patched(S, call_bridge=blocked_bridge, dialogs_snapshot=lambda *a, **k: [dict(proj_popup, title="Something Else", buttons=["Yes", "No"])]):
    try:
        S.call_bridge_watched("create_points", {}, first_wait=0.1, poll=0.1)
        check(False, "a popup inside a change raises")
    except S.BridgeError as ex:
        check(ex.outcome == "unknown", "a popup inside a change: the change may be made, outcome unknown")
clicked.set()


def delete_bridge(method, params=None, timeout=None):
    """Stand-in for call_bridge: both objects exist before and one of them after the Delete command."""
    if method == "execute_python" and "FileProperties" in params["code"]:
        return {"result": []}
    if method == "execute_python":
        delete_bridge.n += 1
        return {"result": [11, 12] if delete_bridge.n == 1 else [12]}
    return {}


delete_bridge.n = 0
quiet = dict(wait_idle=lambda *a, **k: 0, dialogs_snapshot=lambda *a, **k: [], pace_command=lambda: None)
with patched(S, call_bridge=delete_bridge, check_license=lambda k: None, **quiet), patched(S.time, sleep=lambda s: None):
    try:
        S.t_delete_entities({"serials": [11, 12]})
        check(False, "a partial delete raises")
    except S.BridgeError as ex:
        check(ex.outcome == "failed" and "left 1 of 2" in str(ex), "a partial delete says failed and what is left: %s" % ex)

# --- 18. popups: which button, progress windows, license guard, native dialogs --------------------------------------
save_q = {"index": 0, "title": "TBC", "message": "Save changes?", "buttons": ["Yes", "No", "Cancel"]}
used = []
with patched(S, run_ipy=lambda m, a, args, **k: used.append(args.get("button")) or {}, dialogs_snapshot=lambda *a, **k: []), \
        patched(S.time, sleep=lambda s: None):
    S.safe_dismiss([save_q])
    S.safe_dismiss([dict(save_q, buttons=["Yes", "No"])])
check(used == ["Cancel", "No"], "dismissing 'Save changes?' presses Cancel, and No only when there is nothing better: %s" % used)
check(all(S.is_busy_dialog(d) for d in (
    {"title": "Importing File", "message": "", "buttons": ["Cancel"]},
    {"title": "", "message": "", "type": "Trimble.Vce.UI.ProgressForm", "buttons": ["Cancel"]},
    {"title": "", "message": "", "type": "Trimble.Vce.UI.ProgressDialog`1[[System.Int32, mscorlib]]", "buttons": ["Hide", "Cancel"]})),
      "progress windows are recognised by their words and by TBC's own window classes")
check(not any(S.is_busy_dialog(d) for d in (save_q, dict(proj_popup),
      {"title": "Importing File", "message": "Overwrite?", "buttons": ["Yes", "No"]},
      {"title": "", "message": "Done", "type": "Trimble.Vce.UI.ProgressForm", "buttons": ["OK"]})),
      "...and questions, or a progress window that is done and waits for OK, are not")
importing = {"index": 0, "title": "Importing File", "message": "", "buttons": ["Cancel"]}
with patched(S, ui_state=lambda *a, **k: {"calculating": False}):
    with patched(S, dialogs_snapshot=lambda *a, **k: [importing, dict(save_q, index=1)]):
        check(S.tbc_busy() is False, "a question in front of a progress window needs an answer: not 'computing'")
    with patched(S, dialogs_snapshot=lambda *a, **k: [importing, {"index": 1, "title": "Tool", "wpf": True, "buttons": ["OK"]}]):
        check(S.tbc_busy() is True, "...but a WPF tool window beside a progress window doesn't end the wait")
lic = {"index": 0, "title": "License Manager", "message": "", "buttons": ["Activate", "Cancel"]}
pressed = []
with patched(S, run_ipy=lambda m, a, args, **k: pressed.append(args.get("button") or args.get("press")) or {},
             ui_after=lambda *a, **k: {}, ui_state=lambda *a, **k: {}, native_dialogs=lambda **k: [],
             **dict(quiet, dialogs_snapshot=lambda *a, **k: [lic])), patched(S.time, sleep=lambda s: None):
    for what, fn in (("command_ui_click", lambda: S.t_command_ui_click({"button": "Activate", "scope": "dialog:0"})),
                     ("command_ui_fill press", lambda: S.t_command_ui_fill({"values": [], "press": "Activate", "scope": "dialog:0"})),
                     ("tbc_dialogs fill", lambda: S.t_tbc_dialogs({"action": "fill", "values": [["Key", "1"]]})),
                     ("tbc_dialogs click", lambda: S.t_tbc_dialogs({"action": "click", "button": "Activate"}))):
        check(raises(fn, "license popup") and not pressed, "%s can't press Activate on a license popup" % what)
    S.t_command_ui_click({"button": "&Cancel", "scope": "dialog:0"})
    S.t_tbc_dialogs({"action": "click", "button": "Activate", "force": True})
check(pressed == ["&Cancel", "Activate"], "...backing out, and force=true when the user asked, still work: %s" % pressed)
with patched(S, dialogs_snapshot=lambda *a, **k: [importing], run_ipy=lambda *a, **k: pressed.append("x")):
    check(raises(lambda: S.t_tbc_dialogs({"action": "click", "button": "Cancel"}), "progress window") and "x" not in pressed,
          "Cancel on a progress window is refused")
if os.name == "nt":
    asked = []

    def refusing(method, params=None, timeout=None, counts=True):
        """Stand-in for call_bridge: the user has paused the AI."""
        asked.append((params.get("intent"), counts))
        raise S.BridgeError("The user has paused the AI", code="TBC.PAUSED", outcome="not_started")

    with patched(S, read_info=lambda: {"pid": 4}, call_bridge=refusing):
        n = sum(raises(f, "paused") for f in (lambda: S.native_dialogs(click="OK"), lambda: S.native_dialogs(close_hwnd=1),
                                              lambda: S.native_dialogs(set_file="C:\\x.txt")))
        check(n == 3 and asked == [("edit", False)] * 3 and S.native_dialogs() == [],
              "presses in standard Windows dialogs obey Pause and the permission level; listing them doesn't ask")
with patched(S, dialogs_snapshot=lambda *a, **k: [save_q], wait_idle=lambda *a, **k: 0, check_license=lambda k: None,
             call_bridge=lambda *a, **k: pressed.append("ran")):
    check(raises(lambda: S.t_run_command({"key": "zz"}), "already open") and "ran" not in pressed,
          "run_command doesn't start a command behind an open popup")
waits = []
with patched(S, wait_idle=lambda *a, **k: waits.append(1), run_ipy=lambda *a, **k: {"row_values": {}, "column": "C"},
             ui_after=lambda *a, **k: {}), patched(S.time, sleep=lambda s: None):
    S.t_command_ui_close({})
    S.t_ui_grid({"action": "click", "row": 0, "column": "C"})
check(len(waits) == 2, "command_ui_close and ui_grid wait until TBC is idle")
with patched(S, ui_state=lambda scope=None, *a, **k: {"modal_dialogs": [{"index": 0, "title": "T", "type": "X.Y"}]} if scope is None
             else {"fields": [{"id": "a", "kind": "text", "label": "This needs another license", "value": "abc"}], "texts": ["More"]},
             native_dialogs=lambda **k: []):
    d = S.dialogs_snapshot()[0]
check(d["message"] == "This needs another license abc More" and d["type"] == "X.Y" and S.is_license_dialog(d),
      "a popup's message includes captions that belong to a text box: %s" % d["message"])
tries = []


def late_button(module, action, args, **k):
    """Stand-in: the button is still disabled right after the fill and enabled when asked again."""
    tries.append(action)
    if action == "fill":
        return {"set": [], "errors": [{"field": "Add", "error": "Button 'Add' is disabled, so nothing was pressed."}]}
    return {"pressed": "Add"}


with patched(S, run_ipy=late_button, guard_fill=lambda p: None, ui_after=lambda *a, **k: {"seen": 1}, **quiet), \
        patched(S.time, sleep=lambda s: None):
    r = S.t_command_ui_fill({"values": [["A", 1]], "press": "Add"})
check(r["pressed"] == "Add" and not r["errors"] and r["after"] == {"seen": 1} and tries == ["fill", "click"],
      "a button TBC enables a moment after the last entry is pressed on the second try")

# --- 19. guard_fill by id and shortened label ------------------------------------------------------------------------
panel = {"command": {"key": "DivideArea"}, "fields": [{"id": "originEdit", "label": "Origin", "value": ""},
                                                     {"id": "areaBox", "label": "Area to Divide", "value": ""}]}
with patched(S, ui_state=lambda *a, **k: panel):
    check(raises(lambda: S.guard_fill([["originEdit", "1"]]), "first") and raises(lambda: S.guard_fill([["Orig", "1"]]), "first"),
          "guard_fill also sees the trigger field by its id and by the start of its label")
    check(S.guard_fill([["areaBox", 5], ["Orig", "1"]]) is None, "...and the required field by its id")

# --- 20. create_points: duplicates inside a call, TBC errors on the way ------------------------------------------------
created[:] = []
xy = {"easting": 10500, "northing": 20500}
with patched(S, call_bridge=points_bridge):
    check(raises(lambda: S.t_create_points({"points": [dict(xy, name="A1"), dict(xy, name="A1")]}), "more than once") and not created,
          "the same ID twice in one call is refused")
    S.t_create_points({"points": [dict(xy), dict(xy, name="7"), dict(xy)]})
    check(created == [["8", "7", "9"]], "free numbers skip an ID given to another point of the call: %s" % created)
    check(raises(lambda: S.t_create_points({"points": [dict(xy, name="21"), dict(xy)], "start_id": 21}), "already exist"),
          "...and counting from start_id into one is refused")
entered, closed = [], []


def panel_fill(a):
    """Stand-in for command_ui_fill: TBC shows an error report at the second point."""
    entered.append(a["values"][0][1])
    return {"pressed": "Add", "after": {"tbc_error": [{"title": "Error"}]} if len(entered) == 2 else {}}


coded = [dict(xy, feature_code="EP") for _ in range(4)]
with patched(S, call_bridge=points_bridge, t_command_ui_open=lambda a: {"command": {"key": "addpoint"}},
             t_command_ui_fill=panel_fill, _close_pane=lambda: closed.append(1)):
    r = S.t_create_points({"points": [dict(x) for x in coded]})
    check(entered == ["7", "8"] and r["created"] == 1 and r["ids"] == ["7"] and "stopped" in r and not closed,
          "create_points stops at a TBC error report, doesn't count that point and leaves the report on screen: %s" % r.get("stopped"))
    entered[:] = []
    with patched(S, t_command_ui_fill=lambda a: (entered.append(1), {"after": {}})[1] if len(entered) < 2 else fail_key_bridge()):
        fail_key_bridge = lambda: (_ for _ in ()).throw(S.BridgeError("Timed out waiting for TBC", code="TBC.TIMEOUT"))  # noqa: E731
        check(raises(lambda: S.t_create_points({"points": [dict(x) for x in coded]}), "2 of 4 points were created before it (7, 8)")
              and closed, "...and an exception half-way says how many points were made")

# --- 21. import refusals, scripts, manual connection, session folder ----------------------------------------------------
opened[:] = []
with patched(S, t_command_ui_open=lambda a: opened.append(a["key"])):
    check(raises(lambda: S.t_import({"action": "import", "folder": work, "files": ["a.csv"]}), "confirm=true")
          and raises(lambda: S.t_import({"action": "import", "folder": work, "confirm": True}), "list the file names") and not opened,
          "tbc_import refuses before the Import pane is opened")
with patched(S, tbc_version=lambda: (_ for _ in ()).throw(S.BridgeError("x"))):
    r = S.t_script({"action": "save", "name": "zz_script", "description": "d", "mode": "read", "code": "result = 1"})
    check("CPython only" in r["check"], "a script can be saved while TBC is closed: %s" % r["check"])
    with patched(S, ALLOW_PYTHON=False):
        check(raises(lambda: S.t_script({"action": "save", "name": "zz2", "description": "d", "mode": "write", "code": "result = 1"}),
                     "turned off"), "with TBC_MCP_ALLOW_PYTHON=0 no new script can be saved")
os.environ.update(TBC_MCP_PORT="47899", TBC_MCP_TOKEN="m" * 32)
replies[:] = [{"id": 1, "ok": True, "result": {"bridge_version": "0.3.0"}}, OK_, OK_]
sent[:] = []
with patched(S.socket, create_connection=fake_connection):
    S.t_execute_python({"code": "result = 1", "read_only": True})
del os.environ["TBC_MCP_PORT"], os.environ["TBC_MCP_TOKEN"]
q = [x for x in sent if x["params"].get("intent") == "query"]
check(sent[0]["method"] == "ping" and q and q[0]["params"].get("rollback") is True,
      "a manual connection asks the bridge's version, so a read-only query is still rolled back")
sd = os.environ.pop("TBC_MCP_SESSIONS_DIR")
check(not SE.sessions_dir().startswith(os.environ["TBC_MCP_USER_DIR"]) and SE.sessions_dir().endswith("TBC-MCP\\sessions"),
      "TBC_MCP_USER_DIR doesn't move the session folder (the bridge doesn't know it)")
os.environ["TBC_MCP_SESSIONS_DIR"] = sd

# --- 22. the macro and the server agree ------------------------------------------------------------------------------
macro = ast.parse(open(os.path.join(repo, "tbc_macro", "TbcMcpBridge.py"), encoding="utf-8-sig").read())
consts = {t.id: n.value for n in ast.walk(macro) if isinstance(n, ast.Assign) for t in n.targets if isinstance(t, ast.Name)}


def strings(node):
    """Every string constant in a syntax tree node."""
    return set(x.value for x in ast.walk(node) if isinstance(x, ast.Constant) and isinstance(x.value, str))


check(strings(consts["WRITE_METHODS"]) == S.WRITE_METHODS, "WRITE_METHODS is the same in the macro and the server")
check(strings(consts["BRIDGE_VERSION"]) == {S.BRIDGE_EXPECTED}, "the server expects the bridge version it is released with")
refused = strings(consts["QUERY_REFUSES"])
check({"Save", "SaveAs", "ExecuteCommand", "Commit"} <= refused
      and all("." + n in S.TOOL_MAP["execute_python"][1] for n in ("Save", "SaveAs", "Commit")),
      "execute_python's description says what the bridge refuses in a query")
check(all(len(t[1]) < 4096 for t in S.TOOLS), "every tool description fits in Claude Code's 4,096 characters")

shutil.rmtree(work, ignore_errors=True)
sys.exit(0 if ok else 1)
