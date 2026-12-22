# Written for and verified on Trimble Business Center 2026.10 (build 44.0.9666.28609). For a newer release, ADD handling for it and keep the 2026.10 behaviour (see README > TBC versions).
"""
TBC MCP's software know-how: how to drive TBC (modelled on civil3d-mcp-unified's skills + saved scripts, plus a
memory of lessons learned and auto-recorded command panel layouts).

Two layers, with the same layout:
  BUILT-IN  <repo>\\knowledge\\           shipped with TBC MCP (and its release zip); READ ONLY at runtime
  LEARNED   TBC_MCP_KNOWLEDGE_DIR, else  everything written while working on this PC; never inside the repository
            <shared>\\tbc\\              (it reaches GitHub), so what one user learns stays on their PC
  skills/<category>/<name>.skill.md   documented how-tos with frontmatter
  scripts/<name>.py                   saved IronPython scripts with a JSON metadata header; old versions in _archive/
  memory/lessons.jsonl                one lesson per line: {id, ts, topic, tags, text, tbc_version}
  commands/<key>.json                 TBC command panel layouts seen by command_ui_*, plus notes
  preferences.json                    the user's standing rules
  memory/tbc_errors.log               TBC error popups (written by the server), crash notes
Reads merge both layers and the learned version wins: a skill or script of the same name, a command record of the
same key, a lesson or preference of the same id (a learned entry {"id": N, "retired": ...} hides built-in N). Learned
lessons and preferences get ids from USER_ID_BASE + 1 up, so they never collide with built-in ones.

<shared> is the suite's shared folder (shared_dir: PROJECT_KNOWLEDGE_DIR, else Documents\\Project Knowledge or an
earlier folder, the same rule as Civil 3D MCP and Project Analyzer; the suite contract is project-analyzer's docs/suite-knowledge.md).
Three kinds of knowledge, three places: how to drive TBC -> here; facts about one job -> the project database
(projects.py); engineering practice true on every job -> <shared>\\practices.json (practices.py).

Everything here is GENERAL TBC knowledge, useful on any job, so every writer runs check_general (the job-data guard).
Same rules as the other tools: add, never delete; small one-line entries with ids; duplicate check on add; atomic
writes; lessons surface by topic.

Two AI chats (two servers) may write the same files at once, so every read-modify-write and every append holds a lock
file <target>.lock (file_lock: created exclusively, holding the pid; a dead holder's or a minute-old lock is taken
over, once it is sure to be the one that was judged stale); a file is replaced with retries (an antivirus or the
indexer may hold it a moment); preferences.json, lessons.jsonl (and practices.json, practices.py) keep their last 3
versions before a rewrite, as Civil 3D MCP does:
<folder>\\<stem>.backups\\<stem> YYYY-MM-DD HHMMSS<ext> (until 0.6.0 they were <name>.bak1..3 next to the file; those
are left where they are); a skill is copied to skills\\_archive\\<name>.<stamp>.<reason>.skill.md before it is
replaced or a release section is added; temp files a crashed write left behind are swept after an hour; a
lessons.jsonl line that can't be read is skipped (and counted), never fatal.

TBC VERSIONS: everything here records the TBC release it was verified on (baseline: 2026.10, build 44.0.9666).
When a newer TBC behaves differently, knowledge is ADDED for that release and never deleted:
  - skills: frontmatter tbc_versions + a '## TBC <release>' section appended (append_version_section)
  - lessons: new lessons carry the current release; old ones stay
  - command layouts: a different release's layout goes under 'versions' -> {release: layout}; the original stays
  - scripts: script_version increments on every save; the previous file is archived in scripts/_archive/

Runs in the CPython MCP server only, never inside TBC: nothing here talks to the bridge. Callers: tbc_mcp_server.py
(tools tbc_memory, tbc_skills, tbc_script, tbc_preferences, the command_ui_* panel recorder, knowledge_briefing with
the skill working_safely_in_tbc, knowledge_counts for the INSTRUCTIONS); projects.py takes the shared folder and
KnowledgeError from here, and practices.py also the locks,
backups, atomic replace and job_data_problems. Saved scripts are IronPython run inside TBC by the server's
execute_python; this module only stores them.
"""
import contextlib
import datetime
import json
import os
import re
import shutil
import threading
import time

# ---------------------------------------------------------------------------
# where: the suite's shared folder, the built-in layer (repo) and the learned layer (this PC)
# ---------------------------------------------------------------------------
FOLDER_NAME = "Project Knowledge"
# Earlier defaults, still used as they are when they exist (newest first): Civil 3D MCP's folder before the suite had
# its own name, and its folder before 2.2.0
EARLIER_FOLDER_NAMES = ("Civil3DMcp-KnowledgeBase", "Civil3DMcp")


def _documents():
    """The user's Documents folder the way Civil 3D MCP finds it (<home>\\Documents, not a redirected shell folder),
    so every tool agrees on the default shared folder."""
    return os.path.join(os.path.expanduser("~"), "Documents")


def shared_dir(documents=None):
    """The suite's shared folder (contract "Where"): PROJECT_KNOWLEDGE_DIR, else CIVIL3D_KNOWLEDGE_DIR (its earlier
    name), else Documents\\Project Knowledge if it exists, else an earlier default that exists
    (Documents\\Civil3DMcp-KnowledgeBase, then Documents\\Civil3DMcp) as it is, else Documents\\Project Knowledge.
    Nothing is created, renamed or moved: a tool of an older version on the same PC would lose a moved folder.
    `documents` is for tests."""
    for variable in ("PROJECT_KNOWLEDGE_DIR", "CIVIL3D_KNOWLEDGE_DIR"):
        configured = os.environ.get(variable, "").strip()
        if configured:
            return configured
    documents = documents or _documents()
    for name in (FOLDER_NAME,) + EARLIER_FOLDER_NAMES:
        if os.path.isdir(os.path.join(documents, name)):
            return os.path.join(documents, name)
    return os.path.join(documents, FOLDER_NAME)


def shared_root():
    """The suite's shared folder (shared_dir); kept for callers."""
    return shared_dir()


# Built-in know-how, shipped in the repository: read only. A module variable, so tests can point it elsewhere.
BUILTIN_ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "knowledge"))
# Learned know-how: TBC_MCP_KNOWLEDGE_DIR, else <shared>\tbc. Everything written at runtime goes here.
USER_ROOT = os.path.normpath(os.environ.get("TBC_MCP_KNOWLEDGE_DIR") or os.path.join(shared_dir(), "tbc"))
ROOT = USER_ROOT                       # older name, kept for callers
SKILLS = os.path.join(USER_ROOT, "skills")
SCRIPTS = os.path.join(USER_ROOT, "scripts")
MEMORY = os.path.join(USER_ROOT, "memory", "lessons.jsonl")
COMMANDS = os.path.join(USER_ROOT, "commands")
USER_ID_BASE = 100000                  # learned lessons and preferences are numbered from 100001

NAME_RE = re.compile(r"^[A-Za-z0-9_\-]{1,80}$")
SCRIPT_HEADER = "tbc-script"
ARCHIVE = os.path.join(SCRIPTS, "_archive")


def _same(a, b):
    """True when two paths name the same place (absolute, Windows case rules)."""
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def _layers(*parts):
    """[learned path, built-in path] of a knowledge sub-path, the learned one first (just one when both layers are
    the same folder, e.g. TBC_MCP_KNOWLEDGE_DIR pointed at the repository's knowledge folder)."""
    out = [os.path.join(USER_ROOT, *parts)]
    builtin = os.path.join(BUILTIN_ROOT, *parts)
    if not _same(builtin, out[0]):
        out.append(builtin)
    return out


def _builtin(*parts):
    """A built-in path, or None when the learned layer is the same folder (then there is nothing separate)."""
    p = os.path.join(BUILTIN_ROOT, *parts)
    return None if _same(p, os.path.join(USER_ROOT, *parts)) else p


def is_learned(path):
    """True when a file is in the learned layer (this PC), False for a built-in one."""
    root = os.path.normcase(os.path.abspath(USER_ROOT))
    return os.path.normcase(os.path.abspath(path)).startswith(root + os.sep)


def _layer_name(path):
    """'learned' or 'built-in': which layer a knowledge file comes from (shown to the AI)."""
    return "learned" if is_learned(path) else "built-in"


# ---------------------------------------------------------------------------
# TBC version the knowledge applies to
# ---------------------------------------------------------------------------
BASELINE_RELEASE = "2026.10"            # everything written before versioning was verified on this release
BASELINE_BUILD = "44.0.9666.28609"
_tbc = {"release": None, "build": None}  # set by the server once it has asked TBC (set_tbc_version)

VERSION_RULE = ("Verified on TBC %s. If something here does not work on a newer TBC release, ADD a section "
                "'## TBC <release>' (tbc_skills action=append_version_section) with what changed - never delete or "
                "rewrite the %s information.")


def set_tbc_version(release, build=None):
    """Record the running TBC release and build (the server calls this from tbc_version() once it has asked TBC).
    New knowledge is stamped with it."""
    _tbc["release"], _tbc["build"] = release, build


def current_release():
    """The TBC release new knowledge is stamped with: the running one once the server has asked TBC, else the
    baseline (2026.10)."""
    return _tbc["release"] or BASELINE_RELEASE


def version_note(versions):
    """Warning for knowledge verified on other releases than the running TBC, else None."""
    versions = versions or [BASELINE_RELEASE]
    cur = _tbc["release"]
    if cur and cur not in versions:
        return ("Verified on TBC %s; this TBC is %s. Check it still works; if not, ADD a '## TBC %s' section "
                "(do not delete the old one)." % (", ".join(versions), cur, cur))
    return None


class KnowledgeError(Exception):
    """A knowledge-base request that can't be done: bad input, not found, or refused by a rule. The server returns
    the message to the AI as a tool error, so messages say what to do instead."""
    pass


def _now():
    """Local time, ISO 8601 to the second: the timestamp of general knowledge (lessons, preferences, skills,
    scripts). Shared project notes use UTC in toISOString form instead (projects._now)."""
    return datetime.datetime.now().isoformat(timespec="seconds")


def _check_name(name, what="name"):
    """Raise KnowledgeError unless the value is 1-80 letters, digits, '_' or '-'. Used for skill and script names
    and categories, which become file and folder names."""
    if not name or not NAME_RE.match(name):
        raise KnowledgeError("%s must be 1-80 chars of letters, digits, '_' or '-': %r" % (what, name))


# ---------------------------------------------------------------------------
# writing safely: two servers at once, Windows holding files, crashed writes (module variables: tests shorten them)
# ---------------------------------------------------------------------------
LOCK_WAIT = 5.0          # seconds to wait for another server's lock before saying so
LOCK_STALE = 60          # a lock older than this is taken over (its holder hung or crashed)
REPLACE_TRIES = 6        # os.replace attempts while Windows (antivirus, indexer) holds the target
TMP_MAX_AGE = 3600       # seconds after which a temp file of a crashed write is swept away
BACKUPS_KEPT = 3         # newest copies kept in <stem>.backups\ before preferences, lessons or practices are rewritten
_TMP = re.compile(r"^\..+\.\d+\.\d+\.tmp$")   # the temp names _write and practices._save use
_held = threading.local()  # the locks this thread holds (file_lock is re-entrant within one thread)
_swept = [False]


def _pid_alive(pid):
    """True when a process with this id is running (Windows: OpenProcess + GetExitCodeProcess == STILL_ACTIVE). A
    process this user may not look at counts as alive."""
    if pid <= 0:
        return False
    if os.name != "nt":
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except OSError:
            return True
        return True
    import ctypes
    from ctypes import wintypes
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ctypes.get_last_error() == 5  # ERROR_ACCESS_DENIED: it exists, it isn't ours
    try:
        code = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return True
        return code.value == 259  # STILL_ACTIVE
    finally:
        kernel32.CloseHandle(handle)


def _lock_identity(lock):
    """(content, file id) of a lock file, which tells one lock from the next one of the same name; None when it is
    gone or can't be read."""
    try:
        with open(lock, "rb") as f:
            text = f.read(32)
        return text, os.stat(lock).st_ino
    except OSError:
        return None


def _stale(lock):
    """The identity (_lock_identity) of a lock file whose holder is gone (its pid isn't running) or that is older than
    LOCK_STALE seconds, else None. A lock just created, its pid not written yet, isn't stale."""
    seen = _lock_identity(lock)
    try:
        age = time.time() - os.path.getmtime(lock)
    except OSError:
        return None
    if seen is None:
        return None  # gone or being deleted meanwhile: just try again
    if age > LOCK_STALE:
        return seen
    try:
        pid = int(seen[0].decode("ascii", "replace").split()[0])
    except (ValueError, IndexError):
        return seen if age > 2 else None  # empty or garbled: stale once its writer has had time to fill it
    return None if _pid_alive(pid) else seen


def _take_over(lock, seen):
    """Remove the stale lock `seen`, and only that one: another server may have taken it over and made its own since
    it was judged stale. The file is renamed aside first (only one server can do that), checked again, and put back
    when it turns out to be a fresh one. True when the stale lock is gone."""
    if _lock_identity(lock) != seen:
        return False
    aside = os.path.join(os.path.dirname(lock), ".%s.%d.%d.tmp" % (os.path.basename(lock), os.getpid(), int(time.time() * 1000)))
    try:
        os.rename(lock, aside)
    except OSError:
        return False
    if _lock_identity(aside) != seen:
        try:
            os.rename(aside, lock)
        except OSError:
            _remove_lock(aside)
        return False
    return _remove_lock(aside)


def _remove_lock(lock):
    """Delete a lock file, retried for about a second: on Windows another server reading it (_stale) briefly
    stops the delete, and a lock left behind would hold everyone up until it is LOCK_STALE old."""
    for _ in range(50):
        try:
            os.remove(lock)
            return True
        except FileNotFoundError:
            return True
        except OSError:
            time.sleep(0.02)
    return False


@contextlib.contextmanager
def file_lock(target):
    """Hold <target>.lock while reading, changing and writing `target`, so two servers (two AI chats) never lose
    each other's change. The lock file is created exclusively (os.O_EXCL) and holds this process's id; one whose
    process is gone, or older than LOCK_STALE, is taken over (_take_over), and only this holder's own lock is removed at
    the end. Waits up to LOCK_WAIT seconds for a live one, then
    raises KnowledgeError. Re-entrant within one thread."""
    held = getattr(_held, "locks", None)
    if held is None:
        held = _held.locks = set()
    lock = os.path.abspath(target) + ".lock"
    if lock in held:
        yield
        return
    sweep_temp_files()
    os.makedirs(os.path.dirname(lock), exist_ok=True)
    deadline = time.time() + LOCK_WAIT
    while True:
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except (FileExistsError, PermissionError):  # PermissionError: Windows, a lock file being deleted
            if time.time() > deadline:
                raise KnowledgeError("%s is being changed by another TBC MCP (another AI chat) and stayed locked; try "
                                     "again in a moment. If no other chat is working, delete %s." % (target, lock))
            stale = _stale(lock)
            if stale and _take_over(lock, stale):
                continue  # taken over: create it again at once
            time.sleep(0.02)
    try:
        os.write(fd, str(os.getpid()).encode("ascii"))
    finally:
        os.close(fd)
    mine = _lock_identity(lock)
    held.add(lock)
    try:
        yield
    finally:
        held.discard(lock)
        if mine is None or _lock_identity(lock) in (mine, None):  # not one that took over from us after LOCK_STALE
            _remove_lock(lock)


def replace(tmp, path):
    """os.replace(tmp, path), tried again a few times while Windows holds the target (an antivirus or the search
    indexer reading it); the temp file is removed when it still fails."""
    for attempt in range(REPLACE_TRIES):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == REPLACE_TRIES - 1:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
                raise
            time.sleep(0.05 * (attempt + 1))


def backup_dir(path):
    """<folder>\\<stem>.backups for a file (preferences.json -> preferences.backups), as Civil 3D MCP names it."""
    stem = os.path.splitext(os.path.basename(path))[0]
    return os.path.join(os.path.dirname(path), stem + ".backups")


def keep_backup(path, keep=BACKUPS_KEPT):
    """Before a file is rewritten: copy its current version to <folder>\\<stem>.backups\\<stem> YYYY-MM-DD
    HHMMSS<ext> (Civil 3D MCP's atomicFiles.keepBackup naming, so the suite's two MCPs back up the shared
    practices.json the same way) and keep the newest `keep` (by name: the stamp sorts by time; a second rewrite in
    the same second gets "_02", "_03" ...). Nothing happens when the file doesn't exist; a backup that can't be made
    never stops the write. Returns the backup's path or None."""
    if not os.path.isfile(path):
        return None
    try:
        d = backup_dir(path)
        os.makedirs(d, exist_ok=True)
        stem, ext = os.path.splitext(os.path.basename(path))
        stamp = time.strftime("%Y-%m-%d %H%M%S")
        dst = os.path.join(d, "%s %s%s" % (stem, stamp, ext))
        n = 2
        while os.path.exists(dst):  # several rewrites in one second each keep their copy; "_02" sorts after "."
            dst = os.path.join(d, "%s %s_%02d%s" % (stem, stamp, n, ext))
            n += 1
        shutil.copy2(path, dst)
        mine = sorted(n for n in os.listdir(d) if n.startswith(stem + " ") and n.endswith(ext))
        for old in mine[:-keep] if keep > 0 else []:
            try:
                os.remove(os.path.join(d, old))
            except OSError:
                pass
        return dst
    except OSError:
        return None


def sweep_temp_files(root=None, max_age=None):
    """Remove the temp files ('.<name>.<pid>.<ms>.tmp') crashed writes left in the learned folder (and practices.py's
    in the shared folder) once they are older than TMP_MAX_AGE; done once per server run unless `root` is given.
    Returns how many were removed."""
    if root is None:
        if _swept[0]:
            return 0
        _swept[0] = True
        roots = [(USER_ROOT, True), (shared_dir(), False)]
    else:
        roots = [(root, True)]
    cutoff, removed = time.time() - (TMP_MAX_AGE if max_age is None else max_age), 0
    for top, deep in roots:
        walk = os.walk(top) if deep else [(top, [], os.listdir(top) if os.path.isdir(top) else [])]
        for dp, _, fns in walk:
            for fn in fns:
                if _TMP.match(fn) and (deep or fn.startswith(".practices.json.")):
                    full = os.path.join(dp, fn)
                    try:
                        if os.path.getmtime(full) < cutoff:
                            os.remove(full)
                            removed += 1
                    except OSError:
                        pass
    return removed


def _write(path, text):
    """Write a knowledge file atomically: a uniquely named temp file in the same folder, then os.replace over the
    target (retried while Windows holds it), so a crash (or a second server writing at the same time) never leaves
    half a file. UTF-8, LF line endings. Callers that read, change and write a file hold file_lock around it."""
    sweep_temp_files()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    # unique temp name: two AI chats (two servers) can write the same knowledge folder at once
    tmp = os.path.join(os.path.dirname(path), ".%s.%d.%d.tmp" % (os.path.basename(path), os.getpid(), int(time.time() * 1000)))
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    replace(tmp, path)


def _read(path):
    """Read a knowledge file as text (tolerates a UTF-8 BOM)."""
    with open(path, "r", encoding="utf-8-sig") as f:
        return f.read()


def _tokens(s):
    """Lowercase search tokens: runs of letters/digits, 2 or more characters long."""
    return [t for t in re.split(r"[^a-z0-9]+", (s or "").lower()) if len(t) > 1]


# Words that say nothing about what is searched for (they occur in every long text)
_STOP_WORDS = frozenset("an and are as at be by can do does for from how in into is it my of on or that the this to "
                        "what when where which with".split())


def _score(query, head, body=""):
    """Search relevance for a query: 10 for each time a query word occurs in `head` (the name, description or topic;
    counted up to twice) and 1 for each time in `body` (up to 5), plus 10 per word when every word occurs, so a long
    text doesn't win on common words. Stop words don't count unless there is nothing else. 0 means no match."""
    words = list(dict.fromkeys(_tokens(query)))
    words = [w for w in words if w not in _STOP_WORDS] or words
    head, body = (head or "").lower(), (body or "").lower()
    score = sum(10 * min(head.count(w), 2) + min(body.count(w), 5) for w in words)
    if words and all(w in head or w in body for w in words):
        score += 10 * len(words)
    return score


# ---------------------------------------------------------------------------
# no job data in general knowledge (suite contract, rule 8: no job data in any tool's repository)
# ---------------------------------------------------------------------------
# Know-how is general: the built-in layer is committed with the repository, and learned know-how may be shared or
# promoted into it, so nothing written here may name a job, its folders or files, a project drive or the user's
# profile. Job facts belong in the project database (projects.py, outside the repo).
ALLOWED_PATH_PREFIXES = ("c:\\program files", "c:\\program files (x86)", "c:\\programdata", "c:\\windows")
# Folder names too generic to identify a job, even when a job's linked folder ends in one (compared in lower case
# without spaces, '-' and '_': _generic_name)
GENERIC_FOLDER_NAMES = {"survey", "surveys", "project", "projects", "jobs", "job", "drawings", "drawing", "documents",
                        "docs", "data", "field", "fielddata", "office", "design", "files", "export", "exports",
                        "import", "imports", "current", "archive", "working", "work", "civil", "civil3d", "trimble",
                        "plans", "sheets", "images", "photos", "control", "base", "final", "draft", "incoming",
                        "outgoing", "submittals", "correspondence", "email", "reports", "models", "points",
                        "surveydata", "projectdata", "projectfiles", "alignment", "alignments", "surfaces", "cad",
                        "tbc", "tbcprojects"}
_DRIVE_PATH = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:\\")
# "N:\t%.3f" or 'Z:\n' in code: a label and an escape sequence, not a drive
_LABEL_ESCAPE = re.compile(r"(?<![A-Za-z0-9])([A-Za-z]:)\\[ntr](?=[\s%{\"'`])")
# An XPath handed to an XML search: SelectNodes("//Point/Name") names no server
_XPATH = re.compile(r"\b((?:SelectNodes|SelectSingleNode|findall|iterfind|findtext|find|xpath)\s*\(\s*[\"'])//")
_UNC_PATH = re.compile(r"(?:^|[\s\"'(=\[,`])\\\\[A-Za-z0-9._-]+\\[A-Za-z0-9$._-]")
_JOB_FILE = re.compile(r"[^\s\\/:*?\"'<>|`]*[A-Za-z0-9_\-)]\.(?:vce|job|jxl)\b", re.I)
_JOB_ATTRIBUTE = re.compile(r"[a-z_]\w*(?:\.\w+)*\.Job")  # a .NET property in code: settings.Job


def _generic_name(name):
    """True for a folder or job name that doesn't identify a job: GENERIC_FOLDER_NAMES in any spelling ("Survey Data",
    "field-data") or just a year."""
    n = re.sub(r"[\s_\-]+", "", name.lower())
    return n in GENERIC_FOLDER_NAMES or bool(re.fullmatch(r"(?:19|20)\d\d", n))


def _folder_name(folder):
    """The name that identifies a job in its folder's path: the last folder, or when that one is generic ("...\\1234 Elm
    St\\Survey Data") the nearest one above it that isn't. A single ordinary word above ("...\\Engineering\\Survey")
    is more likely a department than a job, so it needs a space or a digit. '' when nothing identifies it."""
    parts = [p.strip() for p in re.split(r"[\\/]+", folder) if p.strip()]
    if parts and not _generic_name(parts[-1]):
        return "" if parts[-1].endswith(":") else parts[-1]
    for i in range(len(parts) - 2, 0, -1):
        if parts[i - 1].lower() == "users":
            break  # the user's own profile folder
        if not _generic_name(parts[i]):
            return parts[i] if re.search(r"[\s\d]", parts[i]) else ""
    return ""


def _job_names(root=None):
    """Names that identify a job in the shared projects folder (project databases and old JSON notes files): each
    job's name, its slug, and the identifying folder name (_folder_name) of its analysed folder and of each linked
    folder (4+ characters, generic names left out). Empty when the folder is missing or unreadable - never raises,
    never writes.
    root: a shared folder to read instead of the configured one (for the repo audit)."""
    try:
        import projects  # imported here: projects.py imports this module
        names = set()
        for job in projects.job_index(root):
            name = str(job.get("name") or "").strip()
            folders = [f for f in job.get("roots") or [] if isinstance(f, str)]
            for n in [name, projects.slug(name), job.get("slug") or ""] + [_folder_name(f) for f in folders]:
                n = n.strip()
                if len(n) >= 4 and not _generic_name(n):
                    names.add(n)
        return names
    except Exception:
        return set()


def job_data_problems(text, job_names=None):
    """Why this text would put job data into general knowledge; an empty list means it is general. job_names: the
    names to look for (default: the jobs in the shared projects folder)."""
    if not text:
        return []
    problems = []
    flat = _XPATH.sub(r"\1", _LABEL_ESCAPE.sub(r"\1 ", text)).replace("/", "\\")
    low = re.sub(r"\\{2,}", r"\\", flat).lower()  # escaped backslashes in code/JSON count as one
    for m in _DRIVE_PATH.finditer(low):
        rest = low[m.start():]
        if not any(rest.startswith(p) and not rest[len(p):len(p) + 1].isalnum() for p in ALLOWED_PATH_PREFIXES):
            problems.append("an absolute path (%s...)" % rest[:40].split("\n")[0])
            break
    if _UNC_PATH.search(flat):
        problems.append("a network path (\\\\server\\share)")
    try:
        import projects
        projects.check_private_text(text)
    except KnowledgeError as ex:
        problems.append("private data (%s)" % str(ex).split("must not contain ", 1)[-1].split(". ", 1)[0])
    except Exception:
        pass
    for name in sorted(_job_names() if job_names is None else job_names, key=len, reverse=True):
        if re.search(r"(?<![A-Za-z0-9])" + re.escape(name) + r"(?![A-Za-z0-9])", text, re.I):
            problems.append("the name of a job in the shared project notes (%s)" % name)
            break
    for m in _JOB_FILE.finditer(text):
        token = m.group(0).strip("()[]{}<>,;")
        # the TBC SDK's namespace (Trimble.Vce, Trimble.Vce.Core ...) isn't a project file
        if token.lower().endswith("trimble.vce") or re.match(r"\.[A-Za-z]", text[m.end():m.end() + 2]):
            continue
        if _JOB_ATTRIBUTE.fullmatch(token):
            continue
        problems.append("a TBC project or job file name (%s)" % token)
        break
    return problems


def check_general(what, *texts):
    """Refuses to save general knowledge that names a job, its folders or files, a project drive or the user's profile."""
    problems = job_data_problems("\n".join(t if isinstance(t, str) else json.dumps(t, ensure_ascii=False)
                                           for t in texts if t))
    if problems:
        raise KnowledgeError(
            "Not saved: this %s would put job data into TBC's general know-how, which holds on every job and may be "
            "shared with other users: %s. Lessons, skills, scripts, command notes and preferences must be GENERAL "
            "(useful on any job; write 'the project folder', '<project>.vce' or '<project folder>\\Survey' instead of "
            "real names and paths). Record facts about "
            "this job with tbc_project_notes action=add instead (ask the user first)." % (what, "; ".join(problems)))


# ---------------------------------------------------------------------------
# skills
# ---------------------------------------------------------------------------
def parse_frontmatter(text):
    """Split a .skill.md into (frontmatter dict, markdown body). Values are parsed as JSON when they can be (lists,
    booleans, quoted strings), else kept as plain strings. A doubled opening '---' is tolerated; text without
    frontmatter returns ({}, text)."""
    lines = text.splitlines()
    i = 0
    while i < len(lines) and lines[i].strip() == "---":
        i += 1  # tolerate a doubled opening '---'
    if i == 0:
        return {}, text
    meta = {}
    while i < len(lines) and lines[i].strip() != "---":
        line = lines[i]
        if ":" in line:
            k, v = line.split(":", 1)
            v = v.strip()
            try:
                meta[k.strip()] = json.loads(v)
            except ValueError:
                meta[k.strip()] = v.strip('"').strip("'")
        i += 1
    return meta, "\n".join(lines[i + 1:]).lstrip("\n")


def _skill_info(path):
    """(info, body) for one skill file. info: name, category (frontmatter, else the folder name), description,
    requires_write, verified, tbc_versions (default: the baseline release), layer (built-in or learned) and path,
    plus version_note when the running TBC isn't a release the skill was verified on."""
    meta, body = parse_frontmatter(_read(path))
    name = str(meta.get("name") or os.path.basename(path)[:-len(".skill.md")])
    versions = meta.get("tbc_versions") or [BASELINE_RELEASE]
    info = {"name": name, "category": str(meta.get("category") or os.path.basename(os.path.dirname(path))),
            "description": str(meta.get("description", "")), "requires_write": bool(meta.get("requires_write", False)),
            "verified": meta.get("verified"), "tbc_versions": versions, "layer": _layer_name(path), "path": path}
    note = version_note(versions)
    if note:
        info["version_note"] = note
    return info, body


def _skills(unreadable=None):
    """[(path, info, body)] of every skill: the learned ones, then the built-in ones whose name (or file name) no
    learned skill has (the learned version wins). A file that can't be read is left out (so it doesn't hide the
    built-in one) and, when a list is given as `unreadable`, added to it as (path, reason)."""
    out, names, files = [], set(), set()
    for root in _layers("skills"):
        found = []
        for dp, dns, fns in os.walk(root):
            dns[:] = [d for d in dns if d != "_archive"]  # earlier versions of skills, kept but never listed
            found.extend(os.path.join(dp, fn) for fn in fns if fn.endswith(".skill.md"))
        layer = []
        for p in sorted(found):
            try:
                info, body = _skill_info(p)
            except (OSError, ValueError, TypeError) as ex:  # not UTF-8, held by another program, odd frontmatter
                if unreadable is not None:
                    unreadable.append((p, str(ex)))
                continue
            if info["name"] in names or os.path.basename(p) in files:
                continue
            layer.append((p, info, body))
        for p, info, _ in layer:
            names.add(info["name"])
            files.add(os.path.basename(p))
        out.extend(layer)
    return out


def list_skills(category=None):
    """Summaries of every skill, or of one category, without file paths: what tbc_skills action=list returns. A file
    that can't be read is listed last, with its error."""
    out, unreadable = [], []
    for _, info, _ in sorted(_skills(unreadable), key=lambda s: (s[1]["category"], s[1]["name"])):
        if category and info["category"] != category:
            continue
        info.pop("path")
        out.append(info)
    for p, reason in unreadable:
        folder = os.path.basename(os.path.dirname(p))
        if not category or folder == category:
            out.append({"name": os.path.basename(p)[:-len(".skill.md")], "category": folder, "layer": _layer_name(p),
                        "error": "%s can't be read (%s)" % (p, reason)})
    return out


def _skill_path(name):
    """Path of the skill whose frontmatter name or file name is `name` (the learned one when both layers have it),
    or None."""
    for p, info, _ in _skills():
        if info["name"] == name or os.path.basename(p) == name + ".skill.md":
            return p
    return None


def read_skill(name):
    """Full text of a skill for tbc_skills action=read, with a VERSION NOTE line on top when it was verified on
    another TBC release. KnowledgeError when there's no such skill."""
    p = _skill_path(name)
    if not p:
        raise KnowledgeError("No skill named %r. Use tbc_skills action=list or search." % name)
    text = _read(p)
    info, _ = _skill_info(p)
    if info.get("version_note"):
        text = "> VERSION NOTE: " + info["version_note"] + "\n\n" + text
    return text


def save_skill(name, category, description, body, requires_write=False, parameters=None, overwrite=False):
    """Create or replace <learned>\\skills\\<category>\\<name>.skill.md, stamped with the running release
    (frontmatter tbc_versions plus a banner stating the add-never-delete rule). Replacing a built-in skill writes a
    learned one of the same name, which wins from then on; the built-in file is never touched. Refused: an existing
    skill (either layer) without overwrite=True, a skill that holds knowledge for another release, also next to this
    one's (use append_version_section instead), and text that names a job (check_general). Returns {saved, tbc_version}."""
    _check_name(name)
    _check_name(category, "category")
    if not body or not body.strip():
        raise KnowledgeError("body is required (markdown: when to use, steps/code, gotchas)")
    check_general("skill", name, category, description, body, parameters)
    with file_lock(os.path.join(SKILLS, category, name + ".skill.md")):
        return _save_skill(name, category, description, body, requires_write, parameters, overwrite)


def _save_skill(name, category, description, body, requires_write, parameters, overwrite):
    """save_skill() under the skill's file lock. Always writes into the learned layer: a learned skill in place, a
    new one (or one hiding a built-in) under SKILLS/<category>. Refuses to overwrite a skill that holds knowledge
    for another TBC release (append_version_section adds to it instead)."""
    existing = _skill_path(name)
    path = existing if existing and is_learned(existing) else os.path.join(SKILLS, category, name + ".skill.md")
    rel = current_release()
    if (existing or os.path.exists(path)) and not overwrite:  # path alone: a file there that can't be read
        raise KnowledgeError("Skill %r already exists; pass overwrite=true to replace it." % name)
    if existing:
        old = parse_frontmatter(_read(existing))[0].get("tbc_versions") or [BASELINE_RELEASE]
        if any(v != rel for v in old):
            raise KnowledgeError("Skill %r holds knowledge for TBC %s; this is TBC %s. Do not overwrite it: use "
                                 "action=append_version_section to ADD what is different on %s." % (name, ", ".join(old), rel, rel))
    fm = ["---", "name: " + name, "category: " + category, "description: " + json.dumps(description or ""),
          "requires_write: " + ("true" if requires_write else "false"),
          "parameters: " + json.dumps(parameters or []), "tbc_versions: " + json.dumps([rel]),
          "updated: " + _now(), "---", "", "> " + VERSION_RULE % (rel, rel), ""]
    archived = archive_skill(path, "replaced")
    _write(path, "\n".join(fm) + body.strip() + "\n")
    r = {"saved": path, "tbc_version": rel}
    if archived:
        r["previous_version_archived"] = archived
    return r


def archive_skill(path, reason):
    """Copy a learned skill to <learned>\\skills\\_archive\\<name>.<stamp>.<reason>.skill.md before it is replaced
    (add, never delete; Civil 3D MCP's skills\\_archive naming). Returns the copy's path, or None when there is
    nothing to keep or the copy fails (a failed copy never blocks the save)."""
    if not os.path.isfile(path) or not is_learned(path):
        return None
    try:
        os.makedirs(os.path.join(SKILLS, "_archive"), exist_ok=True)
        name = os.path.basename(path)[:-len(".skill.md")]
        dst = os.path.join(SKILLS, "_archive", "%s.%s.%s.skill.md" % (name, time.strftime("%Y%m%dT%H%M%S"),
                                                                       re.sub(r"[^A-Za-z0-9._-]", "_", reason)))
        shutil.copy2(path, dst)
        return dst
    except OSError:
        return None


def append_version_section(name, body, release=None):
    """ADD a '## TBC <release>' section to a skill (for a TBC release that behaves differently). Never removes the
    existing sections; records the release in the frontmatter tbc_versions. A built-in skill is copied into the
    learned layer (same category folder) with the section added; the built-in file stays as shipped."""
    p = _skill_path(name)
    if not p:
        raise KnowledgeError("No skill named %r" % name)
    target = p if is_learned(p) else os.path.join(SKILLS, os.path.relpath(p, os.path.join(BUILTIN_ROOT, "skills")))
    if not body or not body.strip():
        raise KnowledgeError("body is required: what is different on this release")
    check_general("skill section", body)
    with file_lock(target):
        return _append_section(name, p, target, body, release)


def _append_section(name, p, target, body, release):
    """append_version_section() under the target's file lock: add the release to tbc_versions in the frontmatter
    (inserted after 'name:' when missing) and append the '## TBC <release>' section; writes `target` (learned)."""
    if is_learned(target) and os.path.exists(target):
        p = target  # re-read under the lock: another server may have added a section meanwhile
    rel = release or current_release()
    text = _read(p)
    meta, _ = parse_frontmatter(text)
    versions = meta.get("tbc_versions") or [BASELINE_RELEASE]
    if rel not in versions:
        versions = versions + [rel]
        if re.search(r"^tbc_versions:.*$", text, re.M):
            text = re.sub(r"^tbc_versions:.*$", "tbc_versions: " + json.dumps(versions), text, count=1, flags=re.M)
        else:
            text = re.sub(r"^(name: .*)$", r"\1\ntbc_versions: " + json.dumps(versions).replace("\\", "\\\\"), text, count=1, flags=re.M)
    text = text.rstrip("\n") + "\n\n## TBC %s (added %s)\n\n%s\n" % (rel, _now()[:10], body.strip())
    archived = archive_skill(target, "before-" + rel)
    _write(target, text)
    r = {"appended": "TBC " + rel, "skill": name, "tbc_versions": versions, "saved": target}
    if archived:
        r["previous_version_archived"] = archived
    return r


# ---------------------------------------------------------------------------
# scripts
# ---------------------------------------------------------------------------
def parse_script(text):
    """Split a saved script into (metadata dict, code). The metadata is the JSON inside the leading docstring that
    starts with 'tbc-script'; KnowledgeError when that header is missing or isn't valid JSON."""
    m = re.match(r'\s*(?:"""|\'\'\')\s*' + SCRIPT_HEADER + r'\s*\n(.*?)(?:"""|\'\'\')', text, re.S)
    if not m:
        raise KnowledgeError("Script is missing its metadata header (docstring starting with '%s')" % SCRIPT_HEADER)
    try:
        meta = json.loads(m.group(1))
    except ValueError as ex:
        raise KnowledgeError("Bad JSON in script header: %s" % ex)
    return meta, text[m.end():].lstrip("\n")


def _script_path(name):
    """<learned>\\scripts\\<name>.py (where a script is saved), after checking the name is safe as a file name."""
    _check_name(name)
    return os.path.join(SCRIPTS, name + ".py")


def _script_file(name):
    """The file of a saved script: the learned one, else the built-in one, else None."""
    _check_name(name)
    return next((p for p in (os.path.join(d, name + ".py") for d in _layers("scripts")) if os.path.exists(p)), None)


def list_scripts():
    """Summary of every saved script (name, description, mode, script_version, tbc_versions, parameter names,
    layer, version_note); a learned script hides the built-in one of the same name. A script whose file or header
    can't be read is listed with its error instead of being hidden, and doesn't hide the built-in one."""
    out, seen = [], set()
    for d in _layers("scripts"):
        if not os.path.isdir(d):
            continue
        for fn in sorted(os.listdir(d)):
            if not fn.endswith(".py") or fn in seen:
                continue
            path = os.path.join(d, fn)
            try:
                meta, _ = parse_script(_read(path))
                rec = {"name": str(meta.get("name", fn[:-3])), "description": meta.get("description", ""),
                       "mode": meta.get("mode", "read"), "script_version": meta.get("script_version", 1),
                       "tbc_versions": meta.get("tbc_versions") or [BASELINE_RELEASE],
                       "parameters": [p.get("name") for p in meta.get("parameters", [])], "layer": _layer_name(path)}
                note = version_note(rec["tbc_versions"])
                if note:
                    rec["version_note"] = note
                out.append(rec)
                seen.add(fn)
            except (OSError, ValueError, TypeError, AttributeError, KnowledgeError) as ex:
                out.append({"name": fn[:-3], "error": str(ex), "layer": _layer_name(path)})
    return sorted(out, key=lambda s: s["name"])


def read_script(name):
    """Full text (header and code) of a saved script (the learned one when both layers have it, unless it can't be
    read); KnowledgeError when there's no such script."""
    p = _script_file(name)
    if not p:
        raise KnowledgeError("No script named %r" % name)
    builtin = _builtin("scripts", name + ".py")
    try:
        text = _read(p)
        if builtin and is_learned(p) and os.path.exists(builtin):
            parse_script(text)
        return text
    except (OSError, ValueError, KnowledgeError) as ex:
        if builtin and is_learned(p) and os.path.exists(builtin):
            return _read(builtin)
        raise KnowledgeError("Script %r can't be read (%s): %s" % (name, ex, p))


def build_script(name, description, mode, parameters, code):
    """Assemble a new script's text: the 'tbc-script' JSON header (name, description, mode read|write, typed
    parameters, script_version 1, the running TBC release and build, timestamp) followed by the code. Checks the
    mode and every parameter's type."""
    if mode not in ("read", "write"):
        raise KnowledgeError("mode must be 'read' or 'write'")
    for prm in parameters or []:
        if not prm.get("name") or prm.get("type") not in ("string", "number", "integer", "boolean", "array", "object"):
            raise KnowledgeError("each parameter needs a name and type (string|number|integer|boolean|array|object): %r" % prm)
    meta = {"name": name, "description": description or "", "mode": mode, "parameters": parameters or [],
            "script_version": 1, "tbc_versions": [current_release()], "tbc_build": _tbc["build"] or BASELINE_BUILD,
            "updated": _now()}
    header = '"""' + SCRIPT_HEADER + "\n" + json.dumps(meta, indent=1) + '\n"""\n'
    return header + code.strip("\n") + "\n"


def _with_meta(text, **changes):
    """The script text with some header fields replaced (save_script uses it to bump script_version and record
    releases)."""
    meta, code = parse_script(text)
    meta.update(changes)
    return '"""' + SCRIPT_HEADER + "\n" + json.dumps(meta, indent=1) + '\n"""\n' + code


def save_script(name, text, overwrite=False):
    """Save a script. Versioning: script_version starts at 1 and goes up by one on every overwrite; the previous
    file is kept as scripts/_archive/<name>.v<N>.py (never deleted; "_02" is added when that name is taken).
    tbc_versions lists the TBC releases the
    script was saved/tested on: saving on a new release adds that release, the old ones stay listed. Always saved
    in the learned layer; a new version of a built-in script archives the built-in text there and wins from then
    on (the built-in file is never touched)."""
    p = _script_path(name)
    meta, _ = parse_script(text)
    check_general("script", text)
    with file_lock(p):
        return _save_script(name, p, text, meta, overwrite)


def _archive_script(name, n, text, suffix=""):
    """Write a script's text to _archive/<name>.v<n><suffix>.py in the learned folder and return "_archive/<file>". A
    file already there is never replaced: a script retired and saved again starts over at version 1, so its versions
    repeat, and the copy then gets "_02", "_03" ... Call under the script's file lock."""
    fn, i = "%s.v%d%s.py" % (name, n, suffix), 2
    while os.path.exists(os.path.join(ARCHIVE, fn)):
        fn, i = "%s.v%d%s_%02d.py" % (name, n, suffix, i), i + 1
    _write(os.path.join(ARCHIVE, fn), text)
    return "_archive/" + fn


def _save_script(name, p, text, meta, overwrite):
    """save_script() under the script's file lock. Overwriting archives the current text (built-in or learned) as
    _archive/<name>.v<n>.py in the learned folder and saves version n+1 with the release added; a new script keeps
    the script_version its header gives (1 when none). Writes the learned path `p`."""
    existing = _script_file(name)
    if existing:
        if not overwrite:
            raise KnowledgeError("Script %r already exists; pass overwrite=true to save a new version of it." % name)
        old_text = _read(existing)
        old = parse_script(old_text)[0]
        n = int(old.get("script_version", 1))
        archived = _archive_script(name, n, old_text)
        versions = list(old.get("tbc_versions") or [BASELINE_RELEASE])
        if current_release() not in versions:
            versions.append(current_release())
        text = _with_meta(text, script_version=n + 1, tbc_versions=versions, previous_version_archived=archived)
    else:
        text = _with_meta(text, script_version=meta.get("script_version", 1),
                          tbc_versions=meta.get("tbc_versions") or [current_release()])
    _write(p, text)
    return {"saved": p, "script_version": parse_script(text)[0]["script_version"]}


def delete_script(name):
    """Retire a learned script: it is moved to scripts/_archive (kept for older TBC releases), not destroyed. A
    built-in script ships with TBC MCP and is refused (save a new version instead); when a learned script hid a
    built-in one, the built-in one is used again."""
    p = _script_path(name)
    with file_lock(p):
        return _delete_script(name, p)


def _delete_script(name, p):
    """delete_script() under the file lock: archive the learned script as _archive/<name>.v<n>.retired.py, then
    remove it from scripts/. KnowledgeError for a built-in or unknown script."""
    if not os.path.exists(p):
        if _script_file(name):
            raise KnowledgeError("Script %r is built in (shipped with TBC MCP), so it can't be retired here. Save a new "
                                 "version of it instead (tbc_script save overwrite=true)." % name)
        raise KnowledgeError("No script named %r" % name)
    text = _read(p)
    n = int(parse_script(text)[0].get("script_version", 1))
    archived = _archive_script(name, n, text, ".retired")
    os.remove(p)
    r = {"retired": name, "archived_as": archived}
    if _script_file(name):
        r["note"] = "The built-in script of the same name is used again."
    return r


def bind_args(meta, given):
    """Validate/coerce run arguments against the script's declared parameters."""
    given = dict(given or {})
    out = {}
    conv = {"number": float, "integer": int, "string": str}
    for prm in meta.get("parameters", []):
        n = prm["name"]
        if n in given:
            v = given.pop(n)
            t = prm.get("type")
            try:
                if t in conv and v is not None:
                    v = conv[t](v)
                elif t == "boolean" and isinstance(v, str):
                    v = v.strip().lower() in ("1", "true", "yes", "on")
            except (TypeError, ValueError):
                raise KnowledgeError("parameter %r should be %s, got %r" % (n, t, v))
            out[n] = v
        elif "default" in prm:
            out[n] = prm["default"]
        elif prm.get("required"):
            raise KnowledgeError("missing required parameter %r (%s)" % (n, prm.get("description", "")))
    if given:
        raise KnowledgeError("unknown parameter(s) %s; declared: %s" % (sorted(given), [p["name"] for p in meta.get("parameters", [])]))
    return out


# ---------------------------------------------------------------------------
# memory (lessons learned)
# ---------------------------------------------------------------------------
_skipped = {}  # .jsonl path -> how many lines the last read of it skipped


def _read_jsonl(path):
    """The JSON objects of a .jsonl file, one per line ([] when it is missing). Blank lines are skipped; a line that
    isn't UTF-8 or JSON (a torn write, a bad edit) is skipped and counted (skipped_lines), never fatal."""
    if not path or not os.path.exists(path):
        return []
    out, bad = [], 0
    with open(path, "rb") as f:
        data = f.read()
    for n, raw in enumerate(data.split(b"\n")):
        if n == 0 and raw.startswith(b"\xef\xbb\xbf"):
            raw = raw[3:]
        raw = raw.strip()
        if not raw:
            continue
        try:
            rec = json.loads(raw.decode("utf-8"))
        except ValueError:  # UnicodeDecodeError is a ValueError too
            bad += 1
            continue
        if isinstance(rec, dict):
            out.append(rec)
        else:
            bad += 1
    _skipped[path] = bad
    return out


def skipped_lines():
    """How many lines of the learned lessons.jsonl its last read skipped (they can't be read; 0 when none)."""
    return _skipped.get(MEMORY, 0)


def _merge_by_id(builtin, learned):
    """Built-in entries, then learned ones: a learned entry with a built-in id replaces it (in place), and one with
    'retired' set hides it. Retired entries are left out."""
    merged, order = {}, []
    for rec in list(builtin) + list(learned):
        key = rec.get("id")
        if key not in merged:
            order.append(key)
        merged[key] = rec
    return [merged[k] for k in order if not merged[k].get("retired")]


def _lessons():
    """Every current lesson: the built-in memory\\lessons.jsonl merged with the learned one."""
    return _merge_by_id(_read_jsonl(_builtin("memory", "lessons.jsonl")), _read_jsonl(MEMORY))


def _next_user_id(entries):
    """The next id for a learned lesson or preference: above USER_ID_BASE and above every learned id."""
    return max([USER_ID_BASE] + [e.get("id") for e in entries if isinstance(e.get("id"), int)]) + 1


def add_lesson(text, topic=None, tags=None):
    """Append a lesson {id, ts, topic, tags, text, tbc_version} to memory\\lessons.jsonl. The topic is lowercased
    ('general' by default); when it is a command key the lesson is shown whenever that command's panel opens
    (remembered_for_command) and when code names the command (lessons_relevant_to). The same text, in any case,
    is never stored twice: the existing lesson comes back with action='unchanged'. Text that names a job is
    refused (check_general)."""
    if not text or not text.strip():
        raise KnowledgeError("text is required")
    check_general("lesson", text, topic, tags)
    with file_lock(MEMORY):
        return _add_lesson(text, topic, tags)


def _add_lesson(text, topic, tags):
    """add_lesson() under the lessons lock: skip a duplicate (same text, any case, among the current lessons of both
    layers), else append one JSON line to the learned lessons.jsonl with the next learned id and the running TBC
    release."""
    ls = _lessons()
    duplicate = next((l for l in ls if l.get("text", "").strip().lower() == text.strip().lower()), None)
    if duplicate:
        return dict(duplicate, action="unchanged", note="That lesson is already recorded.")
    lid = _next_user_id(_read_jsonl(MEMORY))
    rec = {"id": lid, "ts": _now(), "topic": (topic or "general").strip().lower(), "tags": tags or [], "text": text.strip(),
           "tbc_version": current_release()}
    os.makedirs(os.path.dirname(MEMORY), exist_ok=True)
    with open(MEMORY, "ab") as f:
        if f.tell() and not _ends_with_newline(MEMORY):
            f.write(b"\n")  # a torn last line stays its own (skipped) line
        f.write((json.dumps(rec, ensure_ascii=False) + "\n").encode("utf-8"))
    return rec


def _ends_with_newline(path):
    """True when a (non-empty) file's last byte is a newline; used before appending to a possibly torn JSONL file."""
    with open(path, "rb") as f:
        f.seek(-1, os.SEEK_END)
        return f.read(1) == b"\n"


def list_lessons(topic=None):
    """Every lesson, or only those with this topic."""
    ls = _lessons()
    if topic:
        ls = [l for l in ls if l.get("topic") == topic.strip().lower()]
    return ls


# Python's own import lines ("import clr", "from System import ...") name no TBC command: the word "import" in them
# used to bring every lesson about TBC's Import command back with each execute_python call
_PY_IMPORT_LINE = re.compile(r"^[ \t]*(?:from[ \t]+\S+[ \t]+)?import[ \t].*$", re.M)


def lessons_relevant_to(text, limit=6, min_topics=1):
    """Lessons about a TBC command named in the given text (e.g. code about to run in TBC), so known pitfalls
    surface where they matter (as civil3d-mcp-unified does with its lessons' topics). Only topics that are command
    keys count: broad topics and tags (import, all, survey ...) would match almost any code. Python import lines
    are left out first. Matches are whole words.

    min_topics: 1 for code; 2 for an error message (civil3d-mcp-unified's failure advice): then the lesson's
    command topic and at least one of its tags must both appear, so one common word doesn't pull in a lesson."""
    text = text or ""
    if min_topics <= 1:  # code: its import lines are Python's, not TBC's Import command (an error message is prose)
        text = _PY_IMPORT_LINE.sub(" ", text)
    words = set(re.findall(r"[a-z0-9_]+", text.lower()))
    out = []
    for l in _lessons():
        topic = (l.get("topic") or "").lower()
        if min_topics > 1 and topic in words and _cmd_file(topic):
            tags = set(str(t).lower() for t in (l.get("tags") or []) if len(str(t)) >= 3) - {topic}
            if 1 + len(tags & words) < min_topics:
                continue
        if topic in words and _cmd_file(topic):
            rec = {"id": l["id"], "topic": l.get("topic"), "text": l["text"], "tbc_version": l.get("tbc_version", BASELINE_RELEASE)}
            if rec["tbc_version"] != current_release():
                rec["version_note"] = "Learned on TBC %s; this TBC is %s. Check it still applies." % (rec["tbc_version"], current_release())
            out.append(rec)
            if len(out) >= limit:
                break
    return out


def delete_lesson(lid):
    """Delete a lesson that turned out to be WRONG on its own release. A lesson recorded on another TBC release is
    never deleted (it is still true there): add a new lesson for the current release instead. A learned lesson is
    removed from the learned file; a built-in one is hidden by a learned {"id", "retired"} entry (the repository's
    file is never changed). A note with the same text on its command's record goes too (tbc_memory action=add
    command=... stores both)."""
    lid = int(lid)
    with file_lock(MEMORY):
        return _delete_lesson(lid)


def _delete_lesson(lid):
    """delete_lesson() under the lessons lock. Only a lesson of the running TBC release can go. A learned one is
    dropped from the learned file; a built-in one is hidden by a {"id", "retired"} line there (the repository is
    never written). The rewrite keeps the old file in lessons.backups."""
    gone = next((l for l in _lessons() if l.get("id") == lid), None)
    if not gone:
        raise KnowledgeError("No lesson with id %s" % lid)
    if gone.get("tbc_version", BASELINE_RELEASE) != current_release():
        raise KnowledgeError("Lesson %s was recorded on TBC %s (this is %s). Keep it; add a lesson for %s with what "
                             "is different." % (lid, gone.get("tbc_version", BASELINE_RELEASE), current_release(), current_release()))
    _drop_command_note(gone)
    keep = [l for l in _read_jsonl(MEMORY) if l.get("id") != lid]
    if any(l.get("id") == lid for l in _read_jsonl(_builtin("memory", "lessons.jsonl"))):
        keep.append({"id": lid, "retired": _now()})
    keep_backup(MEMORY)  # the rewrite also drops lines that couldn't be read: the backup keeps them
    _write(MEMORY, "".join(json.dumps(l, ensure_ascii=False) + "\n" for l in keep))
    return {"deleted": lid}


def _drop_command_note(lesson):
    """Remove the notes that repeat a deleted lesson (same text, same release) from the learned record of the command
    the lesson is about. Nothing happens without such a record, or when it can't be read."""
    path = _cmd_path(lesson.get("topic") or "general")
    if not os.path.exists(path):
        return
    text, release = lesson.get("text", "").strip(), lesson.get("tbc_version", BASELINE_RELEASE)
    with file_lock(path):
        rec = _read_command(path)
        notes = (rec or {}).get("notes") or []
        keep = [n for n in notes if n.get("text", "").strip() != text or n.get("tbc_version", BASELINE_RELEASE) != release]
        if len(keep) < len(notes):
            rec["notes"] = keep
            _write(path, json.dumps(rec, indent=1, ensure_ascii=False))


# ---------------------------------------------------------------------------
# remembered command panels
# ---------------------------------------------------------------------------
def _cmd_name(key):
    """<key>.json for a TBC command key (lowercased; characters unsafe in file names replaced by '_')."""
    return re.sub(r"[^A-Za-z0-9_\-.]", "_", key.lower()) + ".json"


def _cmd_path(key):
    """<learned>\\commands\\<key>.json: where a command's record is written."""
    return os.path.join(COMMANDS, _cmd_name(key))


def _cmd_file(key):
    """The file of a command's record: the learned one, else the built-in one, else None."""
    return next((p for p in (os.path.join(d, _cmd_name(key)) for d in _layers("commands")) if os.path.exists(p)), None)


def _read_command(path):
    """A command record (a JSON object), or None when the file is missing or can't be read."""
    try:
        rec = json.loads(_read(path))
    except (OSError, ValueError):
        return None
    return rec if isinstance(rec, dict) else None


def get_command(key):
    """The remembered panel layout and notes of a command (the learned record when both layers have one, unless it
    can't be read), or None when there are none."""
    for d in _layers("commands"):
        rec = _read_command(os.path.join(d, _cmd_name(key)))
        if rec is not None:
            return rec
    return None


def _command_problem(key):
    """What to say when a command's learned record exists but can't be read (it is never written over), else None."""
    path = _cmd_path(key)
    if os.path.exists(path) and _read_command(path) is None:
        return _damaged_text("the remembered panel and notes of this command", path)
    return None


def _damaged_text(what, path):
    """The message for a learned file that exists but can't be read: which file, and where its earlier versions are."""
    d = backup_dir(path)
    try:
        earlier = "Its earlier versions are in %s: put the newest good one back" % d if os.listdir(d) else None
    except OSError:
        earlier = None
    return ("%s can't be read (it is damaged), so %s are left out and nothing is saved over it. %s, or fix the file. Tell "
            "the user." % (path, what, earlier or "There are no earlier versions of it: rename it to start a new one"))


# Dropdowns whose entries come from the user's project (layer, surface, style, block names, folders ...): their
# options are NOT recorded - they are project data and must not end up in a shared knowledge base.
PROJECT_LIST_RE = re.compile(r"layer|surface|style|block|folder|plan ?set|sheet ?set|feature|template|corridor|"
                             r"alignment|boundary|library|font|recent|path|file|profile|point ?id|name|attr|code|"
                             r"selection|source|target|lyr|filter|cbo(?:Attr|Field)", re.I)


def _project_list(f):
    """True when a dropdown's entries are project data (layers, surfaces, styles, names ...) judging by its label
    and id, or when it has no label: such options are never recorded in the shared knowledge base."""
    if not (f.get("label") or "").strip():
        return True  # unlabelled dropdown: purpose unknown, so treat its entries as project data
    return bool(PROJECT_LIST_RE.search("%s %s" % (f.get("id") or "", f.get("label") or "")))


def record_command(state):
    """Store the field/button layout of a command panel (keeps existing notes). Options of project-data dropdowns
    (layers, surfaces, styles ...) are not stored, so no project or user data reaches the knowledge base. Nothing is
    stored (None) while the command's learned record can't be read: its notes could still be recovered."""
    c = state.get("command")
    if not c:
        return None
    with file_lock(_cmd_path(c["key"])):
        return _record_command(state, c)


def _record_command(state, c):
    """record_command() under the command file's lock: store the panel layout (field ids, labels, kinds, a sample of
    options, buttons) in the learned commands/<key>.json. Options of project-data dropdowns are never recorded (they
    are job data). A layout from another TBC release is kept and this release's is added under "versions"."""
    if _command_problem(c["key"]):
        return None
    old = get_command(c["key"]) or {}
    fields = []
    for f in state.get("fields", []):
        d = {"id": f.get("id"), "label": f.get("label"), "kind": f.get("kind")}
        if f.get("options"):
            if _project_list(f):
                d["options"] = "project data (not recorded)"
            else:
                d["options_sample"] = f["options"][:8]
                d["option_count"] = len(f["options"])
        fields.append(d)
    layout = {"caption": c.get("caption"), "last_seen": _now(), "fields": fields,
              "buttons": [b.get("text") for b in state.get("buttons", [])]}
    rel = current_release()
    if old and old.get("tbc_version", BASELINE_RELEASE) != rel:
        # a different TBC release: keep the original layout, add this release's next to it
        rec = old
        rec.setdefault("versions", {})[rel] = layout
    else:
        rec = dict(layout, key=c["key"], tbc_version=rel, notes=old.get("notes", []))
        if old.get("versions"):
            rec["versions"] = old["versions"]
    _write(_cmd_path(c["key"]), json.dumps(rec, indent=1, ensure_ascii=False))
    return rec


def add_command_note(key, text):
    """Attach a note to a command's record (created if needed), stamped with the running release; it is shown the
    next time that command is opened. Text that names a job is refused (check_general), and so is a note for a record
    that exists but can't be read."""
    check_general("command note", key, text)
    with file_lock(_cmd_path(key)):
        problem = _command_problem(key)
        if problem:
            raise KnowledgeError("Note not saved: " + problem)
        rec = get_command(key) or {"key": key, "fields": [], "buttons": [], "notes": []}
        rec.setdefault("notes", []).append({"ts": _now(), "text": text.strip(), "tbc_version": current_release()})
        _write(_cmd_path(key), json.dumps(rec, indent=1, ensure_ascii=False))
    return rec


def remembered_for_command(key):
    """What to show the AI when a command's panel opens: the command's notes and the lessons whose topic is the
    command key, each prefixed [TBC <release>] when it comes from another release; first, a warning when the
    command's learned record can't be read. None when there is nothing."""
    rec = get_command(key) or {}
    tag = lambda v: "" if (v or BASELINE_RELEASE) == current_release() else "[TBC %s] " % (v or BASELINE_RELEASE)
    lessons = [tag(l.get("tbc_version")) + l["text"] for l in list_lessons(key.lower())]
    notes = [tag(n.get("tbc_version")) + n["text"] for n in rec.get("notes", [])]
    problem = _command_problem(key)
    if problem:
        notes.insert(0, "WARNING: " + problem)
    return {"notes": notes + lessons} if (notes or lessons) else None


# ---------------------------------------------------------------------------
# user preferences (standing rules; every AI gets them with the skill working_safely_in_tbc: knowledge_briefing)
# ---------------------------------------------------------------------------
PREFS = os.path.join(USER_ROOT, "preferences.json")  # the learned preferences (written here)


def _read_prefs(path):
    """A preferences.json (a JSON list of {id, topic, text, added, updated?}); [] when it is missing or unreadable.
    For reading only: a change goes through _own_prefs, which refuses a file it can't read."""
    if not path or not os.path.exists(path):
        return []
    try:
        data = json.loads(_read(path))
    except (OSError, ValueError):
        return []
    return [p for p in data if isinstance(p, dict)] if isinstance(data, list) else []


def prefs_problem():
    """What to say when the learned preferences.json exists but can't be read or isn't a list (list_prefs then has
    only the built-in ones, and nothing is saved), else None."""
    if not os.path.exists(PREFS):
        return None
    try:
        if isinstance(json.loads(_read(PREFS)), list):
            return None
    except (OSError, ValueError):
        pass
    return _damaged_text("the user's own preferences", PREFS)


def _own_prefs():
    """The learned preferences, to change and save. KnowledgeError when the file exists but can't be read: saving
    would replace every preference in it. Call under file_lock(PREFS)."""
    problem = prefs_problem()
    if problem:
        raise KnowledgeError("Not saved: " + problem)
    return _read_prefs(PREFS)


def list_prefs():
    """The user's preferences: the built-in preferences.json merged with the learned one (a learned entry with a
    built-in id replaces it; one with 'retired' hides it)."""
    return _merge_by_id(_read_prefs(_builtin("preferences.json")), _read_prefs(PREFS))


def add_pref(text, topic=None):
    """Add a standing rule from the user (to the learned preferences). The same text, in any case, returns the
    existing preference (action='unchanged'); text that names a job is refused (check_general)."""
    if not text or not text.strip():
        raise KnowledgeError("text is required")
    check_general("preference", text, topic)
    with file_lock(PREFS):
        learned = _own_prefs()
        duplicate = next((p for p in list_prefs() if p.get("text", "").strip().lower() == text.strip().lower()), None)
        if duplicate:
            return dict(duplicate, action="unchanged", note="That preference already exists.")
        rec = {"id": _next_user_id(learned), "topic": (topic or "general").strip().lower(), "text": text.strip(), "added": _now()}
        learned.append(rec)
        _save_prefs(learned)
    return rec


def _save_prefs(learned):
    """Rewrite the learned preferences.json (its last versions kept in preferences.backups). Call under file_lock(PREFS)."""
    keep_backup(PREFS)
    _write(PREFS, json.dumps(learned, indent=1, ensure_ascii=False))


def update_pref(pid, text):
    """Replace a preference's text and stamp 'updated'. A built-in preference gets a learned copy with the new text
    (same id), which wins. Text that names a job is refused; KnowledgeError for an unknown id."""
    check_general("preference", text)
    pid = int(pid)
    with file_lock(PREFS):
        return _update_pref(pid, text)


def _update_pref(pid, text):
    """update_pref() under the preferences lock: change the text in the learned file; a built-in preference gets a
    learned copy with the same id, which then wins over the built-in one."""
    learned = _own_prefs()
    current = next((p for p in list_prefs() if p.get("id") == pid), None)
    if not current:
        raise KnowledgeError("No preference with id %s" % pid)
    entry = next((p for p in learned if p.get("id") == pid), None)
    if entry is None:
        entry = dict(current)
        learned.append(entry)
    entry["text"] = text.strip()
    entry["updated"] = _now()
    _save_prefs(learned)
    return entry


def remove_pref(pid):
    """Remove a preference the user has retracted: a learned one is deleted, a built-in one is hidden by a learned
    {"id", "retired"} entry. KnowledgeError for an unknown id."""
    pid = int(pid)
    with file_lock(PREFS):
        learned = _own_prefs()
        if not any(p.get("id") == pid for p in list_prefs()):
            raise KnowledgeError("No preference with id %s" % pid)
        keep = [p for p in learned if p.get("id") != pid]
        if any(p.get("id") == pid for p in _read_prefs(_builtin("preferences.json"))):
            keep.append({"id": pid, "retired": _now()})
        _save_prefs(keep)
    return {"removed": pid}


def prefs_text():
    """The preferences as one block of text; '' when there are none."""
    ps = list_prefs()
    if not ps:
        return ""
    return "USER PREFERENCES (standing rules from the user - always follow them):\n" + "\n".join(
        "- [%s] %s" % (p.get("topic", "general"), p.get("text", "")) for p in ps)


# Caps for the briefing (as civil3d-mcp-unified's knowledgeBriefing.ts): a long list says where the rest is
MAX_PREFERENCES_CHARS = 8000
MAX_PRACTICES_CHARS = 6000


def own_skills():
    """The user's own skills (learned layer): [{name, description, overrides_built_in}]."""
    # A learned skill hides the built-in one of the same name in _skills(), so the flag comes from the built-in folder
    names = set()
    for _, _, files in os.walk(os.path.join(BUILTIN_ROOT, "skills")):
        names.update(f[:-len(".skill.md")] for f in files if f.endswith(".skill.md"))
    return [{"name": info["name"], "description": info.get("description") or "",
             "overrides_built_in": info["name"] in names}
            for p, info, _ in _skills() if is_learned(p)]


def knowledge_counts():
    """{preferences, practices, skills (own)}: counts for the server instructions' one line. Never raises."""
    out = {"preferences": 0, "practices": 0, "skills": 0}
    try:
        out["preferences"] = len(list_prefs())
    except Exception:
        pass
    try:
        import practices as _PR  # lazy: practices.py imports this module
        out["practices"] = len(_PR.current())
    except Exception:
        pass
    try:
        out["skills"] = len(own_skills())
    except Exception:
        pass
    return out


def knowledge_briefing():
    """What comes with working_safely_in_tbc as "for_this_user": the user's standing preferences, the suite's
    good practices and the user's own skills, then where TBC's know-how lives. Blocks joined by blank lines, each
    left out when empty; every read is guarded, so a broken file never fails the skill read. These used to be
    appended to the server instructions, which Claude Code cuts at 4,096 characters."""
    blocks = []
    try:
        problem = prefs_problem()
        if problem:
            blocks.append("WARNING: " + problem)
    except Exception:
        pass
    try:
        ps = list_prefs()
        if ps:
            lines, used = [], 0
            for p in ps:
                line = "- [%s] %s" % (p.get("topic", "general"), p.get("text", ""))
                if used + len(line) > MAX_PREFERENCES_CHARS:
                    lines.append("[...more: tbc_preferences action=list]")
                    break
                lines.append(line)
                used += len(line) + 1
            blocks.append("The user's standing preferences (follow them):\n" + "\n".join(lines))
    except Exception:
        pass
    try:
        import practices as _PR
        items = _PR.current()
        if items:
            lines, used = [], 0
            for e in items:
                line = "- [%s] %s" % (e.get("id"), e.get("practice", ""))
                if used + len(line) > MAX_PRACTICES_CHARS:
                    lines.append("[...more: tbc_practices action=list]")
                    break
                lines.append(line)
                used += len(line) + 1
            blocks.append("Good practices shared by the suite (apply them on every job unless the job's facts say "
                          "otherwise):\n" + "\n".join(lines))
    except Exception:
        pass
    try:
        sk = own_skills()
        if sk:
            blocks.append("The user's own skills (check these first): " + "; ".join(
                "%s%s: %s" % (s["name"], " (improved built-in)" if s["overrides_built_in"] else "", s["description"])
                for s in sk))
    except Exception:
        pass
    try:
        n = len(_lessons())
        blocks.append("TBC know-how: %s (learned on this PC) and the built-ins shipped with TBC MCP (%d lessons; the "
                      "ones about a command come with its panel and with code that names it)." % (USER_ROOT, n))
    except Exception:
        pass
    return "\n\n".join(blocks)


# ---------------------------------------------------------------------------
# unified search
# ---------------------------------------------------------------------------
def search(query, kinds=None, limit=15):
    """One ranked search across skills, saved scripts, lessons and remembered command panels (`kinds` picks which),
    used by tbc_skills action=search and tbc_memory action=search. Each hit says its type and the TBC release(s)
    it was verified on; at most `limit` hits."""
    kinds = kinds or ["skill", "script", "lesson", "command"]
    hits = []
    if "skill" in kinds:
        for p, info, body in _skills():
            s = _score(query, "%s %s %s" % (info["name"], info["description"], info["category"]), body)
            if s:
                h = {"type": "skill", "name": info["name"], "category": info["category"],
                     "description": info["description"], "tbc_versions": info["tbc_versions"]}
                if info.get("version_note"):
                    h["version_note"] = info["version_note"]
                hits.append((s, h))
    if "script" in kinds:
        for sc in list_scripts():
            s = _score(query, "%s %s" % (sc["name"], sc.get("description", "")))
            if s:
                hits.append((s, dict(sc, type="script")))
    if "lesson" in kinds:
        for l in _lessons():
            s = _score(query, " ".join([l.get("topic") or ""] + l.get("tags", [])), l.get("text"))
            if s:
                hits.append((s, {"type": "lesson", "id": l["id"], "topic": l["topic"], "text": l["text"],
                                 "tbc_version": l.get("tbc_version", BASELINE_RELEASE)}))
    if "command" in kinds:
        seen = set()
        records = []
        for d in _layers("commands"):
            for fn in (sorted(os.listdir(d)) if os.path.isdir(d) else []):
                rec = _read_command(os.path.join(d, fn)) if fn.endswith(".json") and fn not in seen else None
                if rec and rec.get("key"):  # the learned record of a command wins
                    seen.add(fn)
                    records.append(rec)
        for rec in records:
            labels = " ".join((f.get("label") or "") for f in rec.get("fields", []))
            notes = " ".join(n["text"] for n in rec.get("notes", []))
            s = _score(query, "%s %s" % (rec.get("key"), rec.get("caption") or ""), labels + " " + notes)
            if s:
                hits.append((s, {"type": "command", "key": rec["key"], "caption": rec.get("caption"),
                                 "tbc_version": rec.get("tbc_version", BASELINE_RELEASE),
                                 "other_versions": sorted(rec.get("versions", {})),
                                 "fields": [f.get("label") or f.get("id") for f in rec.get("fields", [])][:15],
                                 "notes": [n["text"] for n in rec.get("notes", [])][-5:]}))
    hits.sort(key=lambda h: -h[0])
    return [h[1] for h in hits[:limit]]
