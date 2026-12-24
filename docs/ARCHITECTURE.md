# TBC MCP architecture

How TBC MCP works inside, for anyone (AI or human) reading or changing the code. What it does for its users is
in [README.md](../README.md); the rules for changing it are in [CLAUDE.md](../CLAUDE.md). Every code file also opens
with a docstring or comment block describing it in detail; this page ties them together.

Everything here was written for and verified on **Trimble Business Center 2026.10 (build 44.0.9666.28609)**.

## 1. The pieces

```mermaid
flowchart LR
    A["AI client<br/>(Claude Code, Claude Desktop, any MCP client)"] -- "MCP: JSON-RPC lines<br/>on stdin / stdout" --> B["mcp_server/tbc_mcp_server.py<br/>CPython 3.12, stdlib + zstandard"]
    B -- "one TCP request per call<br/>127.0.0.1:47821+, session token" --> C["tbc_macro/TbcMcpBridge.py<br/>IronPython 3.4 inside TBC"]
    C -- "Dispatcher.Invoke on TBC's UI thread" --> D[("TBC SDK<br/>open project")]
    B -- "run_ipy: sends code" --> E["mcp_server/ipy/*.py<br/>panel engine, view, license, import/export"]
    E -. "executed by the bridge's execute_python" .-> C
    B --> K[("knowledge\\ (in the repo, read only)<br/>built-in skills, scripts, lessons, panel layouts, preferences")]
    B <--> U[("Documents\\Project Knowledge\\tbc<br/>know-how learned on this PC")]
    B <--> S[("Documents\\Project Knowledge\\projects\\*.db<br/>one SQLite database per job, shared with<br/>Civil 3D MCP and Project Analyzer")]
    B <--> G[("...\\practices.json<br/>good practices of the suite")]
    B <--> L[("%LOCALAPPDATA%\\TBC-MCP\\license<br/>this user's license profile")]
    B --> H[("TBC's installed HTML help,<br/>Macros SDK XML docs")]
```

| Piece | Runs in | Role |
|---|---|---|
| **MCP server** (`mcp_server/tbc_mcp_server.py`, `sessions.py`, `answers.py`) | CPython 3.12, a process the AI client starts | Speaks MCP over stdio, holds the 41 tools, the safety layer and the AI's instructions; finds the TBC session and talks to its bridge; outcomes, failure advice, big answers |
| **Bridge macro** (`tbc_macro/TbcMcpBridge.py`) | IronPython 3.4 inside TBC | A TBC macro and its **TBC MCP** ribbon tab: AI Connection starts a key-protected socket server on 127.0.0.1 (one numbered session per TBC window), AI Permissions and an optional password limit what the AI may do; requests run on TBC's UI thread |
| **Inside-TBC modules** (`mcp_server/ipy/*.py`) | IronPython 3.4 inside TBC, sent per call | Larger pieces of TBC-side logic: the panel engine (`command_ui.py`), Plan View (`view.py`), license profile (`license.py`), Import/Export panes (`import_export.py`), live API lookup (`api.py`) |
| **TBC know-how** (`mcp_server/knowledge.py`, `knowledge/` + the learned folder) | CPython | How to drive TBC: skills, saved scripts, lessons, recorded panel layouts, the user's preferences. Built-ins committed with the repo (read only); what is learned goes to `<shared>\tbc` |
| **Project database** (`mcp_server/projects.py`, `project-db.sql`) | CPython | Everything about one job: one SQLite database per job, filled by Project Analyzer, read and added to by Civil 3D MCP and TBC MCP |
| **Good practices** (`mcp_server/practices.py`) | CPython | Engineering practice true on every job, `<shared>\practices.json`, shared by the suite |
| **Help reader** (`mcp_server/tbc_help.py`) | CPython | Offline search and reading of TBC's installed HTML help |

## 2. Repository map

| Path | What it is |
|---|---|
| `mcp_server/tbc_mcp_server.py` | The server. Sections in file order: config from env vars; bridge client (`bridge_endpoint`, `call_bridge`, `run_ipy`); safety layer and command-panel tools; knowledge and object tools; help; Import/Export; license profile and TBC release detection; shared project knowledge; SDK doc search; the `TOOLS` table and `INSTRUCTIONS`; JSON-RPC loop (`handle`, `main`, `watch_tbc`) |
| `mcp_server/sessions.py` | The server's side of the bridge's session files: list the running sessions, choose one (`tbc_session`), unlock grants; falls back to bridge 0.2.0's `%TEMP%` info file |
| `mcp_server/answers.py` | Outcome of a failed call (not_started / failed / unknown), failure advice, cutting answers over 48 KB and keeping them for `tbc_report` |
| `mcp_server/ipy/api.py` | Live API lookup inside TBC: the types and members of the loaded Trimble.* assemblies (search_sdk_docs when the Macros SDK isn't installed) |
| `mcp_server/ipy/command_ui.py` | Panel engine: reads and fills TBC command panels, popups and docked panes (WinForms and WPF), clicks buttons, reads and edits grids |
| `mcp_server/ipy/view.py` | Active Plan View: visible extents, screen rectangle, screenshot, zoom |
| `mcp_server/ipy/license.py` | License fingerprint and profile (features, dates, which commands are licensed) |
| `mcp_server/ipy/import_export.py` | Drives TBC's Import (WPF) and Export (WinForms) panes; never presses Import or Export itself |
| `mcp_server/knowledge.py` | TBC know-how in two layers (built-in, learned), the shared folder (`shared_root`) and the job-data guard (`check_general`) |
| `mcp_server/projects.py` | The project database: finding the job, read actions (overview, search, file, entity, timeline, locate), TBC's facts and folders, JSON notes import, privacy checks |
| `mcp_server/practices.py` | `practices.json`: list, search, add, update, remove (TBC's own entries only) |
| `mcp_server/office_text.py` | Text of `.docx`, `.xlsx` and `.pptx` with the standard library, for User Knowledge documents Project Analyzer hasn't read (used by `projects.py`) |
| `mcp_server/project-db.sql` | Copy of Project Analyzer's `schema/project-db.sql`, run when TBC creates a job's database |
| `mcp_server/tbc_help.py` | TBC help reader |
| `tbc_macro/TbcMcpBridge.py` | The bridge macro |
| `install_macro.ps1` | Copies the macro into `C:\ProgramData\Trimble\MacroCommands3\MCP` (asks for admin; `-Uninstall` removes it) |
| `knowledge/` | The built-in know-how (data, read only at runtime): `skills/`, `scripts/`, `memory/lessons.jsonl`, `commands/*.json`, `preferences.json`. Saved scripts start with their `tbc-script` JSON header (parsed by `knowledge.parse_script`), not the version comment line |
| `requirements.txt` | The one package the server needs besides the standard library: `zstandard` |
| `tests/` | Offline tests (`test_project_knowledge.py`, `test_knowledge_split.py`, `test_knowledge_audit.py`, `test_server_fixes.py`, `test_watchdog.py`), live suites per ribbon tab (`*_tests.py`), the tab surveyors (`tab_survey.py`, `cad_tab_survey.py`) and `write_tab_skill.py`, smoke tests (`test_mcp_stdio.py`, `test_v2_e2e.py`, live), shared helpers for the live suites (`tbc_testkit.py`) |
| `tests/fixtures/` | Copies of Project Analyzer's `schema/fixture.db` and `fixture-practices.json`: a made-up job for the offline tests |
| `tests/tab_data/` | Survey results per ribbon tab, used to write the tab overview skills |
| `tests/dev/` | One-off development probes, and `run_ipy.ps1` to run TBC's IronPython outside TBC |
| `tools/` | `make_release.ps1` (local release zip), `reflect.ps1` (type members from TBC's DLLs), `sdkdoc.py` (SDK doc search) |
| `.github/workflows/release.yml` | Builds and publishes the release when a `v*` tag is pushed |
| `release_files.txt` | What goes into the release zip |

## 3. Life of a tool call

Using `command_ui_fill` as the example:

1. The AI client writes one JSON-RPC line on the server's stdin. `main()` parses it and queues it for the single
   tool-call worker thread, which handles requests one at a time, in order, so TBC never gets two at once. (Pings
   and notifications are answered by the reader thread at once, so the client hears back even while a tool call
   waits for TBC.)
2. `handle()` looks the tool up in `TOOL_MAP` and calls its handler, here `t_command_ui_fill(args)`.
3. The handler applies the safety layer: `wait_idle()` (TBC must not be computing), then `guard_fill()` (field
   order rules).
4. It calls `run_ipy("command_ui", "fill", args)`. `run_ipy` reads `mcp_server/ipy/command_ui.py`, puts
   `ACTION = "fill"` and `ARGS = {...}` in front of it, and sends the whole text with `call_bridge("execute_python")`.
5. `call_bridge` finds the session (`bridge_endpoint` -> `sessions.resolve`): the session files the bridge writes in
   `%LOCALAPPDATA%\TBC-MCP\sessions` (one per TBC window with the AI connection on: port, key, TBC's pid), the one
   chosen with `tbc_session action=use` when several are on (otherwise `TBC.SESSION_REQUIRED`, nothing sent), else
   bridge 0.2.0's `%TEMP%\tbc_mcp_bridge.json`. A dead pid is skipped (a crashed TBC). It says what the request does
   for the bridge's permission check (`bridge_intent`: read, query, edit or code; `run_ipy` takes it from
   `IPY_READ_ACTIONS`), opens a TCP connection to 127.0.0.1, sends `{id, auth: <key>, token: <key>, grant?, method,
   params}` as one line and reads one line back. A request that can change the project is recorded once sent
   (`answers.track_write`), for the outcome of a failed call.
6. The bridge checks the key, the password grant and the AI permission level (`TBC.AUTH_REQUIRED`,
   `TBC.PASSWORD_REQUIRED`, `TBC.PERMISSION_DENIED`, `TBC.PAUSED`: nothing runs), then runs `h_execute_python` on
   TBC's UI thread through `Dispatcher.Invoke` at Background priority, so TBC's own work comes first; the pause and
   level are checked again when its turn comes. The code's `result` variable and its printed output go back as
   `{id, ok: true, result}`, or `{id, ok: false, code, error, traceback}`.
7. Back in the server: a short settle pause (`FILL_SETTLE_S`, 0.8 s), then, when a button was pressed, `ui_after()`
   reports what happened (popups, field messages, the open command).
8. `handle()` cuts an answer over 48 KB to fit (`answers.fit`: lists halved, `cut_lists`, the whole answer kept an
   hour for `tbc_report`) and wraps it as an MCP text block (plus an image block when the result carries
   `_image_path`, as screenshots do), with `_meta.requestId`. `BridgeError` and `KnowledgeError` become tool errors
   (`isError: true`, `error_result`): the message headed by its `TBC.*` code and outcome (not_started / failed /
   unknown), the outcome's advice for a tool that can change the project, and failure advice (TBC not listening, the
   same call failing again, lessons with two of their topics in the message); `_meta` carries `errorCode` and
   `outcome`. They don't become JSON-RPC errors. A request the client cancelled before its turn is skipped.

Simple tools skip step 4: `list_points`, `create_layer` and the like call a bridge handler directly
(`call_bridge("list_points", args)`).

## 4. The bridge (inside TBC)

- **Starting and stopping.** `install_macro.ps1` installs the macro (admin: `C:\ProgramData\Trimble\MacroCommands3`
  isn't writable for users). It always makes the MCP folder new: administrators own it, users may read, and only the
  user who started the script may write `MCP.dict`, TBC's cache. TBC shows it as Macros > MCP > MCP Bridge, and once TBC is idle the macro adds the
  **TBC MCP** ribbon tab (`_build_tab`). The tab's groups are Infragistics `ControlContainerTool`s hosting WinForms
  panels: TBC treats a click on an ordinary ribbon tool as one of its own commands ("Command 'X' is not available"),
  so the buttons, toggles, labels and password box are plain WinForms controls. **AI Connection** (or the Macros
  button) toggles the connection; a 2 s WinForms timer keeps the lights and texts matched to the real state. When
  TBC's main window starts closing, the light is set to OFF and the tab removed, before TBC saves its ribbon layout;
  when TBC stays open after all, the timer puts them back once the main window was usable for five checks.
- **Sessions and keys** (as Civil 3D MCP's `SessionAccess.cs`). Turning the connection on binds the first free port
  of 47821-47830 exclusively (session number = port - 47820), makes a 64-hex random key and writes
  `%LOCALAPPDATA%\TBC-MCP\sessions\<pid>.json` `{protocol, sessionNumber, host, port, processId, key, startedAtUtc,
  bridgeVersion, tbcBuild, keyRequired, passwordRequired}` atomically; files of dead processes (or of a pid now used
  by another program) are removed first, and bridge 0.2.0's `%TEMP%` file too. Turning it off or a normal TBC exit
  deletes the file. Log: `%LOCALAPPDATA%\TBC-MCP\bridge.log`.
- **AI Permissions** (`Permissions`, as `AiPermissions.cs`): Read only / Edit / Edit + Python and Pause, saved in
  `%LOCALAPPDATA%\TBC-MCP\ai-permissions.json` (no file = Edit + Python, a damaged one = Read only). Each request's
  intent (`_intent`): read and query pass at every level, edit (the write handlers, `run_command`, the panel
  engine's presses) needs Edit, code (Python that may change the project) needs Edit + Python; Pause lets only
  `ping` and `unlock_session` through. Python run with a transaction that is kept always counts as code. Checked when
  the request arrives and again on the UI thread, with the password and whether the connection is still on
  (`_refused`; turned off: `TBC.UNAVAILABLE`, nothing ran).
- **One setting for all windows** (`SharedFile`): the permissions and the password belong to the Windows user. Each
  window looks at the files' write time before a request and every 2 s, and takes over what another window changed.
- **Password** (`Password`, as `SessionPassword.cs`): DPAPI CurrentUser with fixed entropy in
  `%LOCALAPPDATA%\TBC-MCP\connection-password.dat`; an unreadable file fails closed; `unlock_session` hands out a
  grant (32 random bytes) sent with later requests; 5 wrong tries lock unlocking for a minute; setting, clearing or
  turning the connection off revokes every grant.
- **Protocol.** ONE request per connection: a line of at most 1 MiB, within 30 s, strict UTF-8, brackets nested at
  most 100 deep (`_too_deep`: deeper JSON would overflow the stack and end TBC); one reply line, then
  the connection is closed. Only methods with an `h_<name>` handler can be called. Errors carry a `TBC.*` code. A
  ping without the key gets `{pong, authorized: false, session_number, port, password_required, note}`. A request
  that finished after its caller had gone is remembered (`finished_after_caller_left`, the last 5, in ping).
- **Threading.** An accept thread plus one thread per connection read requests; each request is run on TBC's UI
  thread with `Dispatcher.Invoke` (synchronous: the connection thread waits). `run_command` is the exception: it is
  queued with `BeginInvoke` and answered at once with `{queued: true}`, because a command can open a modal panel.
- **Handlers.** `ping` (health: versions, session, AI permissions, password, the request running now, the macro
  file's SHA-256), `unlock_session`, `project_info`, `list_entities`, `get_entity`, `list_points`, `list_layers`,
  `list_surfaces`, `surface_elevation`, `get_selection`, `set_selection`, `list_commands`, `run_command`,
  `create_points`, `create_linestring`, `create_layer`, `set_properties`, `delete_entities` (refuses: raw removal
  from containers crashed TBC; the MCP tool deletes with TBC's Delete command), `save_project`, `execute_python`.
  Writing handlers run as one undo step
  (`transact()`); `execute_python` does too when `transaction=true`, and rolls back on an exception; with
  `rollback=true` (a query: `execute_python read_only=true`, saved read scripts) its transaction is never committed,
  so nothing it changed is kept and no undo step is added. What a transaction can't take back (`QUERY_REFUSES`: saving,
  TBC commands, own commits, queued work) and the writing handlers (`QueryHandlers`) are refused in a query; that
  catches mistakes, it is not a sandbox. The AI's own Python runs with a recursion limit (`PYTHON_RECURSION_LIMIT`),
  because endless recursion would end TBC; nothing it raises, `sys.exit()` included, reaches TBC.
- **Units.** TBC stores coordinates in meters; handlers convert to the project's display units unless asked for
  meters. Not converted: the raw .NET properties of `get_entity`, the values of `set_properties` and anything in
  `execute_python` are in meters.

## 5. Inside-TBC modules (`run_ipy`)

Code under `mcp_server/ipy/` is read from disk and sent on every call, so changing it needs no macro reinstall and
no TBC restart. Each module ends with a dispatch on `ACTION` and sets `result`.

- **Panel engine** (`command_ui.py`). Actions: `state` (popups, open command, panes, and the fields, buttons, tabs,
  texts and grids of one scope: `command`, `dialog:<i>` or `pane:<title>`), `fill`, `click`, `close`, `license`,
  `close_dialog`, `forms` / `close_forms`, `editor_button`, `grid_read` / `grid_set`, `grid_cell_point` /
  `grid_click`. A fill finds each field by id, exact label, then unique label prefix; enters values the way a user
  does (focus, set or type, tab out so TBC validates); re-reads the panel after choices that change it; and queues
  the button press with `BeginInvoke` so a popup can't block the bridge. The module docstring lists the quirks it
  handles (checkboxes, coordinate boxes, numeric boxes, object pickers, WPF Enter handling, Infragistics grids).
- **View** (`view.py`): `info`, `screen_rect`, `screenshot`, `set_extents`.
- **License** (`license.py`): `fingerprint` (first 16 hex characters of a SHA-256 over the key id and licensed
  features; the raw key never leaves TBC) and `profile`.
- **Import/Export** (`import_export.py`): reads and sets the panes' state; the server presses the buttons.
- **API lookup** (`api.py`): `search` and `type`, over the loaded Trimble.* assemblies (`search_sdk_docs` without the
  Macros SDK).

## 6. The safety layer

All in `tbc_mcp_server.py` unless noted. New code that runs commands should go through these helpers.

| Guardrail | Where |
|---|---|
| License check before launching a command, without TBC's license popup | `check_license`, `command_ui.py` action `license` |
| License popups only ever closed with X; any button but Cancel/Close/Abort/No refused whichever tool presses it (`tbc_dialogs` with `force` excepted) | `is_license_dialog`, `safe_dismiss`, `guard_press` (command_ui_click, command_ui_fill, ui_grid, tbc_dialogs) |
| At least 2.5 s between command launches | `pace_command` (`TBC_MCP_COMMAND_GAP`) |
| A panel must stop changing before it is filled | `t_command_ui_open` (field list stable for 1.2 s) |
| Nothing happens while TBC computes; progress windows (known by their text or their window class) are never touched, and no button of one can be pressed (a popup waiting for an answer is not "computing", even inside TBC's calculate loop) | `tbc_busy`, `wait_idle` (up to `TBC_MCP_IDLE_TIMEOUT`, 900 s), `is_busy_dialog`, `guard_press` |
| No command is started while a popup is open | `refuse_open_popups` (command_ui_open, run_command, delete_entities) |
| Popups backed out of safely: Cancel, else Close, Abort or No, else close with X; one pass | `safe_dismiss`, `SAFE_BUTTONS` |
| Presses and file names in standard Windows dialogs, which don't go through the bridge, obey the AI permission level, Pause and the password | `native_gate` |
| No popup left open by a change: information popups with only OK that TBC opens while recalculating (listed, checked live: e.g. "Projection Definition" after the first grid point in a new project) are answered with OK; any other popup that holds a request is reported at once instead of after the 120 s timeout | `KNOWN_OK_POPUPS`, `call_bridge_watched` (create_points, create_linestring, set_properties, execute_python), `ui_after`, `safe_dismiss` |
| TBC error reports logged and work stopped | `is_error_dialog`, `log_tbc_error` (`memory/tbc_errors.log` in the learned folder, outside the repo) |
| Commands known to act at once, or open a browser, need `confirm=true` | `check_known_danger` (lessons containing `DANGER_WORDS`) |
| Field-order rules | `guard_fill`, `FILL_ORDER_GUARDS` |
| Deletion through TBC's Delete command; import records refused | `t_delete_entities` |
| Imports need `confirm=true` | `t_import` |
| Screenshots of TBC only | `view_covered_by_other_app` (5x5 sample of the view, and every window above TBC's; in TBC's own coordinates, also on scaled displays) |
| Private data never shared | `projects.add_private` (bridge token, license fingerprint), `projects.check_private_text` (facts, practices, know-how) |
| Server exits when TBC dies (every TBC it has seen) | `watch_tbc`, `tbc_pids` |
| Only this user's MCP server can drive TBC: a random key per session, in the user's profile | bridge `BridgeServer`, `sessions.py` |
| The user decides what the AI may do (Read only / Edit / Edit + Python, Pause), checked inside TBC | bridge `Permissions`, `bridge_intent` |
| Optional password, 5 tries then a minute's lock | bridge `Password`, `t_session` |
| Every failed call says whether it ran (outcome; unknown also when it stopped after an earlier step's change was carried out) and gets advice | `error_result`, `answers.py` |
| Answers never flood the AI's context (48 KB, rest paged) | `answers.fit`, `t_report` |
| Instructions fit Claude Code's 4,096-character limit (at most 3,900) | `INSTRUCTIONS`, `build_instructions`, test |

## 7. TBC know-how (`knowledge.py`, `knowledge/`, the learned folder)

The suite keeps three kinds of knowledge apart (Project Analyzer's `docs/suite-knowledge.md`): how to drive one
program (here), facts about one job (section 8) and good practices for every job (`practices.py`, section 8).

Two layers with the same layout:

- **Built-in**: `knowledge/` in the repository (`K.BUILTIN_ROOT`), shipped in the release zip. Never written at runtime.
- **Learned**: `TBC_MCP_KNOWLEDGE_DIR`, else `<shared>\tbc` (`K.USER_ROOT`). Every writer writes here, so nothing
  learned on a PC reaches the repository. Nothing renames or moves the shared folder (`shared_dir()`).

| File | Holds | Tool |
|---|---|---|
| `preferences.json` | The user's standing rules, sent with the `working_safely_in_tbc` skill (`knowledge_briefing`, "for_this_user") | `tbc_preferences` |
| `skills/<category>/<name>.skill.md` | Verified procedures: frontmatter (`name`, `category`, `description`, `tbc_versions` ...) and markdown | `tbc_skills` |
| `scripts/<name>.py` | Saved IronPython scripts with a JSON `tbc-script` header; old versions in `scripts/_archive/` (learned folder) | `tbc_script` |
| `memory/lessons.jsonl` | One lesson per line `{id, ts, topic, tags, text, tbc_version}` | `tbc_memory` |
| `commands/<key>.json` | Recorded panel layouts and notes per command; options of project-data dropdowns are never recorded | automatic, `tbc_memory command=` |
| `memory/tbc_errors.log` | TBC error popups (learned folder only) | - |

Reads merge both layers and the learned version wins: a skill or script of the same name, a command record of the
same key, a lesson or preference of the same id. Learned lessons and preferences are numbered from
`USER_ID_BASE + 1` (100001), so they never collide with built-in ids; changing a built-in preference stores a
learned copy with the same id, and removing a built-in lesson or preference stores `{"id", "retired"}` in the
learned file. Saving over a built-in skill or script (`overwrite=true`) or appending a version section writes a
learned copy (the built-in script's text is archived as version 1 there). A built-in script can't be retired.

Rules: add, never delete; one release's knowledge is never overwritten by another's (`append_version_section`,
script versions, lessons stamped with `tbc_version`); duplicates are not stored; writes are atomic, under a lock file
(a stale one is renamed aside and checked again before it is removed); a learned file that can't be read is never saved
over (`prefs_problem`, `_command_problem`), the AI is told instead. Lessons whose
topic is a command key surface when that command opens (`remembered_for_command`) and when code names it
(`lessons_relevant_to`).

**No job data in know-how.** Every writer calls `check_general` (the panel recorder leaves project-data options out
instead), which refuses absolute paths outside the program
and system folders, network paths, user-profile paths and private values, the names of jobs in the shared projects
folder (from each database's `project_name`, `source_root` and `folders`, and old JSON notes files), and
`.vce`/`.job`/`.jxl` file names. `tests/test_knowledge_audit.py` applies the same rules to everything committed
under `knowledge/`, and `.gitignore` blocks job file types and `*.db`. `tests/test_knowledge_split.py` runs every
writer in a session and checks the repository is unchanged.

## 8. The project database (`projects.py`) and good practices (`practices.py`)

The suite's contract is Project Analyzer's `docs/suite-knowledge.md`; the table layout is its
`schema/project-db.sql`, copied byte for byte to `mcp_server/project-db.sql` (`tests/test_project_knowledge.py`
checks it and the fixtures against their recorded SHA-256, and against the analyzer's files when its repository is
on the PC). In short:

- **Where.** `<shared>` = `PROJECT_KNOWLEDGE_DIR`, else `Documents\Project Knowledge`, or an earlier folder used as it is (`Documents\Civil3DMcp-KnowledgeBase`); nothing renames or moves it. `projects\<slug>.db` is
  one SQLite database per job; `projects\<slug>\User Knowledge\` holds the user's own documents for the job and
  `projects\<slug>\Job Lessons\` its lessons (Markdown, `lesson_write`); `practices.json` the good practices.
  No tool keeps copies of a job's files.
- **Connections.** One per action (`opened`). Reads open the file read only (SQLite URI `mode=ro`): no schema, no
  journal switch, no JSON import. `link` and the note actions open it read-write: an existing database is switched
  to WAL if it isn't yet and gets the schema's `CREATE INDEX IF NOT EXISTS` lines (`ensure_indexes`). Autocommit with
  explicit `BEGIN IMMEDIATE ... COMMIT` for each write (`_write`), so TBC can add a fact while a long Project
  Analyzer run writes; a 10 s busy timeout (`BUSY_TIMEOUT`), then one retry (`_busy_retry`), then a KnowledgeError
  saying the database is busy. A database whose `meta.schema_version` is newer than 1 is read, never written. A
  damaged one (an unreadable `meta`, or `PRAGMA quick_check` not ok after an SQLite error) is neither read nor
  set up again: the error names `analyze.py restore` and the newest file in `projects\<slug>.backups\`.
- **Backups.** Before the first write of a day to a database whose `meta.source_root` is empty (no analyzer looks
  after it), `_backup_daily` copies it with SQLite's backup API to `projects\<slug>.backups\<slug> YYYY-MM-DD
  HHMMSS.db` (Project Analyzer's naming), checks it with `quick_check` and keeps the newest 3.
- **Finding the job.** `job_index` reads `meta.project_name`, `meta.source_root` and the `folders` rows of every
  `projects\*.db` (read-only connections), cached per file by size and modified time of the database and its WAL
  file, the whole list kept 60 s (`INDEX_TTL`; a write or a name not found looks again); old `<slug>.json` notes
  files without a database count too, and a database that can't be read is listed with `damaged`. The open `.vce` belongs to the job whose folder
  contains it, compared case-insensitively on normalized absolute paths; the deepest folder wins. A folder belongs to one
  job: `link` refuses one another job holds, naming that job.
- **Creating and importing.** `link` creates a new job's database (runs `project-db.sql`, sets `schema_version`,
  `project_id` (12 random hex), `created`, `project_name`). The first writable open while `<slug>.json` exists
  imports it once (until then a read builds the notes in memory, `_from_json`) (`import_json_notes`, the same as the analyzer's): name, folders (`tool` civil3d), each note as a fact owned
  by its `source` (none = civil3d) with its times, `sources` `[{"file": "user", "path": "project note"}]` and
  `origin` `{"note_id"}`; then the file is renamed `.json.imported` (`meta.json_notes_imported` stops a second import).
- **Reading.** `overview`, `search` (FTS5 `text_search` with `fts_query`: each word quoted, codes such as MH-3 or
  12+50 as phrases; snippets from the decompressed part; facts by `LIKE`), `file`, `entity`, `timeline`, `locate`,
  `latest` (`intel_series`), `checks` (`intel_checks`) and `changes` (events of kind `change`, `file_changes`), as
  the contract's "What to tell the AI" table says. Lookups are written `col = ? COLLATE NOCASE` so the schema's
  NOCASE indexes answer them, and filtering, ordering and limits happen in SQL. Text is decompressed in memory, block
  by block (`zstandard`, imported lazily; `zlib` and `none` codecs also read); without `zstandard`, search, read and
  file still answer, without the stored text. User Knowledge is read with `\\?\` paths when they are long; a file
  that can't be read is left out with a note. The first result of a session for a job
  carries a short overview (`notes_once`): key facts, TBC's own facts, `intel_checks` of severity high, the number
  of missing referenced files.
- **Writing.** Only TBC's own rows: facts with `tool = 'tbc'` (`add` checks for the same text among current facts
  and adds its source to TBC's own instead of a duplicate; `fact-N` is taken inside the write transaction; `update`;
  `remove` sets `retired`) and folders with `tool = 'tbc'` (`link`, `unlink`). Another tool's fact is corrected by
  adding one with `supersedes`. A fact's source is the open TBC project (`tbc:<path>`, the file name only when the
  project is inside the user profile) or the user.
- **Copied folders.** `locate` translates a path written in the job's files: `refs.normalized` (case-insensitive;
  its `target_path`, `status`, `expected_path`, `candidates`), then `meta.reference_roots` (original ->
  `source_root\in_copy\rest`). It never guesses.
- **Privacy and formats.** Facts and practices with private data are refused; facts in other reference formats are
  saved with hints.
- **Practices.** `practices.py` reads and writes `practices.json` by the contract's file rules: `practice-N` ids
  never reused, removing sets `retired`, duplicate check, only `source: "tbc"` entries changed, unknown fields kept,
  re-read before writing, atomic UTF-8 (no BOM, LF, 2-space indent) writes, a file that doesn't parse is never
  rewritten. The current practices come with `working_safely_in_tbc` next to the preferences (`knowledge_briefing`); the server
  instructions only say how many there are (they were cut off by Claude Code's 4,096-character limit).

## 9. Configuration, files written, logs

Environment variables are listed in the README's Configuration table and at the top of `tbc_mcp_server.py`.
Files written outside the repo: the bridge's session files, AI permissions, password and log in `%LOCALAPPDATA%\TBC-MCP`
(bridge 0.2.0 wrote its info file and log in `%TEMP%`), license profiles in
`%LOCALAPPDATA%\TBC-MCP\license`, screenshots in `%TEMP%\tbc_mcp_view.png`, learned know-how (including
`memory/tbc_errors.log`) in `<shared>\tbc`, and project databases and `practices.json` in the shared folder.
Inside the repo: only the live suites' `tests/*_results.json` (git-ignored).
The server logs to stderr; stdout carries only MCP messages.

## 10. Tests and release

- **Offline:** `tests/test_project_knowledge.py` (project database on a copy of `tests/fixtures/fixture.db`,
  practices, the server over stdio), `tests/test_knowledge_split.py` (built-in and learned know-how, the job-data
  guard, nothing written into the repo), `tests/test_knowledge_audit.py`, `tests/test_server_fixes.py`,
  `tests/test_watchdog.py`. Run them before every commit. `test_knowledge_audit.py` and `test_knowledge_split.py`
  call `git` (`ls-files`, `status`): the one on PATH, else GitHub Desktop's or Git for Windows'; without any they
  print a FAIL that says so.
  `test_server_fixes.py` and `test_project_knowledge.py` also start the real server over stdio against a fake
  bridge or none; nothing needs TBC.
- **Live** (TBC open, bridge green): `cad_edit_tests.py`, `survey_cogo_tests.py`, `linework_tests.py`,
  `drafting_tests.py`, `home_tests.py`, `selection_tests.py`, plus `test_mcp_stdio.py` and `test_v2_e2e.py`. They
  work on throwaway objects and clean up. `tab_survey.py` opens every tool on a ribbon tab without applying
  anything, and `write_tab_skill.py` turns its output into a tab overview skill.
- **Release:** pushing a `v*` tag runs `.github/workflows/release.yml`. It runs the five offline tests on Windows
  first, and stops when one fails, when the tag isn't `v` + `SERVER_VERSION`, or when the macro's `BRIDGE_VERSION`
  isn't the server's `BRIDGE_EXPECTED`. Then it copies the paths in `release_files.txt`,
  strips caches, logs and license files, zips them and creates (or updates) the GitHub release.
  `tools/make_release.ps1` builds the same zip locally, taking the version from `SERVER_VERSION`.

## 11. Known issues

The documentation pass found a list of problems; they were then fixed and are covered by
`tests/test_server_fixes.py` where that is possible without TBC. Changes to code that runs inside TBC
(`tbc_macro/`, `mcp_server/ipy/`) are syntax-checked only until they are run against a live TBC.

Fixed:

- **Server:** a valid JSON message that isn't an object no longer crashes the server (`-32600`); pings are
  answered while a tool call waits for TBC (tool calls still run one at a time, in order, on a worker thread);
  `guard_fill` also refuses a required field that comes after the field needing it; `safe_dismiss` closes popups
  from the highest index down, so closing one can't shift the next; `ui_grid` re-reads a clicked row by its index,
  beyond row 500 too; `create_points` refuses numbers counted from `start_id` that already exist; `tbc_export` checks
  the path before opening the pane and doesn't call an untouched old file "exported"; `tbc_memory` with `command=`
  stores the lesson under the command, so the confirm gate and the panel reminder apply to it; `run_command` is
  marked destructive; dead code (`post_click`, `LAYER_TYPE_CODE`) removed.
- **Bridge (needs reinstalling the macro to take effect):** the raw `delete_entities` handler now refuses (deletion
  goes through TBC's Delete command only); `create_linestring` reports when `closed=true` couldn't be applied; a
  connection no longer handles a request after the bridge stopped; the exit hook is removed on stop.
- **Inside TBC (`mcp_server/ipy/`):** `license.py` no longer counts GetFeatures' error entry as a feature;
  `command_ui.py` restores hidden grid columns when a click is aborted, measures empty grids correctly, shows plain
  list boxes' on-screen text, refuses to un-select a WPF radio option (as for WinForms) and explains an empty button
  name.
- **Tests and tools:** `cad_edit_tests.py` deletes through TBC's Delete command; the live suites write results into
  `tests/` from any folder and accept `--keep` on its own; `test_v2_e2e.py` works on a copy of the knowledge base,
  places its point relative to the Plan View and sets an exit code; `drafting_tests.py` restores the Labeling Scale
  Factor and the block folder setting and deletes its test image; superseded, never-run tests removed;
  `write_tab_skill.py` works without a `tab` key (and `cad_tab_survey.py` writes one); `sdkdoc.py` honors
  `TBC_SDK_DOCS`, refreshes its cache and never caches an empty result; `reflect.ps1` lost a dead line;
  `tbc_help.py` lost its unused `html.parser` class.
- **Docs:** `TBC_MCP_INFO` was described as moving the bridge's info file. It only tells the server where to look
  (for tests with a stand-in bridge); the macro never read it (bridge 0.2.0 always wrote to `%TEMP%`, 0.3.0 writes
  session files instead).

Added in 0.6.0, from Civil 3D MCP 3.x (checked live on TBC 2026.20.1 with the new bridge loaded beside the
installed one, on its own port and folders: key, permission levels, pause, password, rolled-back queries; the ribbon
tab's controls built and clicked in code):

- **Server:** sessions and keys (`sessions.py`, `tbc_session`), outcomes and failure advice (`answers.py`), big
  answers cut and paged (`tbc_report`), instructions under 3,900 characters with the briefing in
  `working_safely_in_tbc`, MCP protocol 2025-11-25, cancelled requests skipped, request ids in the log, the TBC
  release `26.20.1` named `2026.20.1`, `search_sdk_docs` falling back to live reflection (`ipy/api.py`), Python's own
  `import` lines no longer matching the Import command's lessons, backups in `<stem>.backups` and skills archived in
  `skills\_archive`.
- **Bridge 0.3.0:** session files and keys, AI Permissions and Pause, the optional password, one request per
  connection with size, time and UTF-8 limits, the TBC MCP ribbon tab, rolled-back queries, health in ping.

Fixed in 0.6.2 (bridge 0.3.1), after a full audit; no new features:

- **Server:** the outcome of a call that did several things (`answers.py`); which button backs out of a popup, progress
  windows in any wording, the license guard on every way to press a button; duplicate IDs and TBC errors in
  `create_points`; standard Windows dialogs under the user's permission level.
- **Bridge:** requests, code and answers that could end TBC; settings shared by all windows; requests still queued when the
  user turns the connection off; what a query may do; the rights on the macro folder.
- **Know-how and job databases:** damaged files are never saved over; stale locks; corrections of facts; one folder, one
  job; whole-name matches in `entity`.

Fixed in 0.6.3 (bridge 0.3.1, unchanged): six digits in a file name are a date only when they read as one
(`projects._SIX_DIGIT_DATE`, the same rule in all three programs); three more indexes in the schema.

Still open (left as they are, with the reason):

- `import_export.py` relies on a non-public field named `a`, which may change between TBC releases: needs a live
  TBC to find a stable replacement.
- `command_ui.py` counts every visible WPF window but TBC's data tip as a popup, and some Infragistics paths (`_u_set`'s
  `UltraGridAction` lookup, `editor_button`, `UltraTabStrip` tabs) are unverified: changing them without a live TBC
  could break popup handling that works today.
- The bridge's `cmdData.Version` (0.1) differs from `BRIDGE_VERSION`: it is TBC's macro metadata, and
  changing it may affect how TBC registers the macro.
- A generator that calls itself without end still ends TBC: IronPython's recursion limit doesn't count generators, and
  .NET can't recover from a full stack. Ordinary functions are stopped at `PYTHON_RECURSION_LIMIT`.
- Not bugs: `layer_serial` creates a layer for a name that doesn't exist (documented: "Layer name (created if
  missing)"), and `jsonable` always expands Python dicts and lists returned by your own `execute_python` code.

## 12. How this fits the suite

TBC MCP is one of four programs that live side by side in `Documents\GitHub\` and share one folder of knowledge on
the user's PC. The map of the whole suite is Project Analyzer's
[docs/SUITE-MAP.md](../../project-analyzer/docs/SUITE-MAP.md); the shared-data contract is its
[docs/suite-knowledge.md](../../project-analyzer/docs/suite-knowledge.md). What matters here:

- **Same pattern as Civil 3D MCP.** A CPython MCP server the AI talks to over stdio, and a plug-in inside the
  desktop program (here the IronPython 3.4 macro `tbc_macro/TbcMcpBridge.py`, there a C# plugin) that listens on
  127.0.0.1 only after the user switches it on, and runs every request inside the program, one at a time (here
  on TBC's UI thread). Neither MCP server touches the other's program.
- **Project Analyzer fills the job database; TBC MCP reads it.** `projects.py` finds the job of the open `.vce`
  among `<shared>\projects\*.db` (by `meta.source_root` and `folders` rows), reads it read-only for overview,
  search, file, entity, timeline, locate, latest, checks and changes, and adds only its own rows: facts and folders
  with `tool = 'tbc'`. Error messages point the user to Project Analyzer's `analyze.py restore` and
  `analyze.py knowledge` where only the analyzer can help. The job database is reference only: never data for an
  edit or an import in TBC.
- **The schema is a copy.** `mcp_server/project-db.sql`, `tests/fixtures/fixture.db` and
  `tests/fixtures/fixture-practices.json` are byte-for-byte copies of Project Analyzer's `schema/` files, refreshed
  with its `schema/sync_copies.py`; `tests/test_project_knowledge.py` checks their SHA-256.
- **Civil 3D MCP shares the same database and file rules.** It writes its own facts and folders
  (`tool = 'civil3d'`); TBC never changes those (it corrects one by adding a fact with `supersedes`). An old
  `<slug>.json` notes file from earlier versions of the suite is imported once on the first writable open, as the
  contract says, by whichever tool gets there first.
- **Good practices are shared by all.** `<shared>\practices.json` is read by Project Analyzer, Civil 3D MCP and
  TBC MCP, and each adds and changes only its own entries; TBC's are `source: "tbc"` (`practices.py`). All current
  practices come to the AI with `working_safely_in_tbc`.
- **One shared folder, found the same way.** `knowledge.shared_dir()` uses the same rule as Civil 3D MCP and
  Project Analyzer (`PROJECT_KNOWLEDGE_DIR`, else `Documents\Project Knowledge` or an earlier folder name). TBC's
  learned know-how lives in its `tbc\` subfolder; it is TBC-specific and not read by the other tools.
- **Email comes in through the analyzer.** Outlook Classic Reader is loaded by Project Analyzer as a plugin; its
  mail and attachments reach TBC MCP only as files and facts in the job database. TBC MCP has no direct link to it.
