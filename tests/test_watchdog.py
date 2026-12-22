# Written for and verified on Trimble Business Center 2026.10 (build 44.0.9666.28609). For a newer release, ADD handling for it and keep the 2026.10 behaviour (see README > TBC versions).
"""
Tests the MCP server's TBC watchdog without TBC: a dummy process plays the role of TBC.
  1. stale info file (dead pid) -> tool call reports 'TBC is not running' and the file is removed
  2. server exits on its own shortly after the 'TBC' process is killed (bridge 0.2.0's info file)
  3. the same with bridge 0.3.x session files: two 'TBC' windows, the server stays until the last one is gone
Usage: python test_watchdog.py

Needs TBC
    No. Offline: a short-lived Python process plays TBC (only its pid matters). Windows only in practice:
    the server's pid_alive() reports every pid as alive on other systems.

How to run
    py -3.12 tests\\test_watchdog.py
    Takes about 25 seconds.

What it creates and cleans up
    A temporary folder (removed at the end) with a bridge info file, session files and empty knowledge folders; the
    server is pointed at it through environment variables, so a real bridge's files and the user's knowledge are never
    touched. Three server processes. The checks expect the server to delete the info file itself; the servers are
    killed at the end if still running.

What it writes
    Console only: one PASS/FAIL line per check and the server's last stderr line.

Pass / fail
    Exit code 0 when every check passed, 1 otherwise.
"""
import json, os, shutil, subprocess, sys, tempfile, time

here = os.path.dirname(os.path.abspath(__file__))
server = os.path.join(here, "..", "mcp_server", "tbc_mcp_server.py")
# test-only files, so the real %TEMP%\tbc_mcp_bridge.json, session files and shared folder are never read or changed
work = tempfile.mkdtemp(prefix="tbc_mcp_watchdog_")
info = os.path.join(work, "bridge.json")
sessions = os.path.join(work, "sessions")
os.makedirs(sessions)
env = dict(os.environ, TBC_MCP_INFO=info, TBC_MCP_SESSIONS_DIR=sessions, TBC_MCP_USER_DIR=os.path.join(work, "user"),
           TBC_MCP_KNOWLEDGE_DIR=os.path.join(work, "know"), PROJECT_KNOWLEDGE_DIR=os.path.join(work, "shared"),
           TBC_MCP_EXIT_WITH_TBC="1")
for name in ("TBC_MCP_PORT", "TBC_MCP_TOKEN"):
    env.pop(name, None)  # a manual connection has no watchdog
ok = True


def check(cond, label):
    """Print PASS/FAIL for one check and fold it into the overall result `ok`."""
    global ok
    ok = ok and cond
    print(("PASS " if cond else "FAIL ") + label)


def start_server():
    """Start the MCP server over stdio and complete the MCP initialize handshake (reads one reply line).

    Starting it also starts the server's watchdog thread (TBC_MCP_EXIT_WITH_TBC defaults to on), which
    polls the info file's pid every 2 seconds.
    """
    p = subprocess.Popen([sys.executable, server], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, env=env, text=True, encoding="utf-8")
    p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                              "params": {"protocolVersion": "2025-06-18", "capabilities": {}}}) + "\n")
    p.stdin.flush()
    p.stdout.readline()
    return p


# --- 1. stale info file --------------------------------------------------------
# An info file left by a TBC that has since died (a pid that has exited): the first tool call must report
# "not running" and delete the file, and the server must stay up (it never saw this TBC alive, so the
# watchdog has nothing to exit for).
dead = subprocess.Popen([sys.executable, "-c", "pass"])
dead.wait()
with open(info, "w") as f:
    json.dump({"port": 1, "token": "x", "pid": dead.pid}, f)
p = start_server()
p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                          "params": {"name": "bridge_status", "arguments": {}}}) + "\n")
p.stdin.flush()
r = json.loads(p.stdout.readline())["result"]
check(r["isError"] and "not running" in r["content"][0]["text"], "stale file -> 'TBC is not running': %r" % r["content"][0]["text"][:80])
check(not os.path.exists(info), "stale info file removed")
check(p.poll() is None, "server keeps running when TBC was never seen")
p.kill()

# --- 2. watchdog exit -------------------------------------------------------------
# A live "TBC" (a process sleeping 60 s): the server must keep running while it lives, then exit by itself
# within 10 s of it being killed, and remove the info file on the way out.
fake_tbc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
with open(info, "w") as f:
    json.dump({"port": 1, "token": "x", "pid": fake_tbc.pid}, f)
p = start_server()
# long enough for the watchdog (2 s poll) to see the fake TBC alive at least once
time.sleep(5)
check(p.poll() is None, "server running while 'TBC' is alive")
fake_tbc.kill()
t0 = time.time()
# wait up to 10 s for the server to exit on its own
while p.poll() is None and time.time() - t0 < 10:
    time.sleep(0.2)
check(p.poll() is not None, "server exited %.1fs after 'TBC' was killed" % (time.time() - t0))
check(not os.path.exists(info), "info file cleaned up after crash")
if p.poll() is None:
    p.kill()
print("stderr:", p.stderr.read().strip().splitlines()[-1:])

# --- 3. session files ---------------------------------------------------------------
# Two live "TBC" windows with session files as bridge 0.3.x writes them: closing one must not end the server, closing
# the last one must.
tbcs = [subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"]) for _ in range(2)]
for i, t in enumerate(tbcs):
    with open(os.path.join(sessions, "%d.json" % t.pid), "w") as f:
        json.dump({"protocol": 1, "sessionNumber": i + 1, "host": "127.0.0.1", "port": 47821 + i, "processId": t.pid,
                   "key": "ab" * 32, "bridgeVersion": "0.3.1"}, f)
p = start_server()
time.sleep(5)
tbcs[0].kill()
time.sleep(5)
check(p.poll() is None, "with session files: closing one of two TBC windows doesn't end the server")
tbcs[1].kill()
t0 = time.time()
while p.poll() is None and time.time() - t0 < 10:
    time.sleep(0.2)
check(p.poll() is not None, "...closing the last one does (%.1fs)" % (time.time() - t0))
if p.poll() is None:
    p.kill()
shutil.rmtree(work, ignore_errors=True)
sys.exit(0 if ok else 1)
