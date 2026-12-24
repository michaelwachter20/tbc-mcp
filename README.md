<div align="center">

# TBC MCP

**Talk to Trimble Business Center. Let your AI do the clicking.**

An MCP server for Trimble Business Center 2026 that reads your live project, runs real TBC commands, fills in
their panels the way you would, and keeps getting smarter with every session.

[![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![IronPython](https://img.shields.io/badge/IronPython-3.4-1E5A99)](https://ironpython.net/)
[![Trimble Business Center](https://img.shields.io/badge/Trimble%20Business%20Center-2026.10%20%7C%202026.20.1-0063A3)](https://geospatial.trimble.com/)
[![MCP](https://img.shields.io/badge/Model%20Context%20Protocol-stdio-6E56CF)](https://modelcontextprotocol.io/)
[![Dependencies](https://img.shields.io/badge/dependencies-zstandard-2EA44F)](#what-you-need)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

[Highlights](#highlights) •
[How it works](#how-it-works) •
[Install](#how-to-install) •
[Use](#how-to-use) •
[Tools](#tool-catalog) •
[Safety](#built-in-safety) •
[Knowledge base](#a-knowledge-base-that-grows) •
[Versions](#tbc-versions) •
[Coverage](#tested-tab-by-tab) •
[Troubleshooting](#troubleshooting)

</div>

---

## Highlights

- **Your live project, not an export.** The AI reads points, linework, layers and surfaces from whatever is open in
  TBC right now, and its changes show up in the Plan View straight away.
- **Real TBC commands.** It opens the same command panels you use, types point IDs into coordinate boxes, picks
  objects, ticks grid checkboxes and presses Apply. No new geometry engine, just TBC doing what TBC does best.
- **It sees what you see.** "Put a grid where I'm looking" works: the AI can read the visible area of the Plan View
  and take a screenshot of TBC (and only TBC).
- **Remembers how you like to work.** Your preferences, and your company's practices (numeric point IDs, codes in
  the Feature code box), are handed to every AI that connects, in every new chat.
- **Learns as it goes.** Verified recipes, gotchas and panel layouts are saved on your PC, next to the built-in
  ones it ships with, so the next session starts where the last one finished.
- **One project database per job for the whole suite.** [Project Analyzer](https://github.com/michaelwachter20/project-analyzer)
  reads every document of a job into one database; TBC MCP and
  [Civil 3D MCP](https://github.com/michaelwachter20/civil3d-mcp-unified) search it, follow its facts and add what
  they learn, so facts found in Civil 3D or in the job's documents come back in TBC, and the
  other way round. TBC MCP doesn't need either of them: on its own it keeps the job's notes in the same database.
- **Your own documents for each job.** Put proposal guidelines, requirements for the building type, standards or
  code books in the job's **User Knowledge** folder; the AI follows them when they apply and says which one.
- **Knows your license.** Every user's subscription is different. The server builds a fresh license profile the first
  time it needs one after it starts, and quietly skips commands you aren't licensed for, without a single license popup.
- **Polite by design.** Paced command launches, waits for Compute Project, never cancels a progress bar, and backs out
  of popups instead of guessing.
- **Little install fuss.** Python's standard library plus one small package (`zstandard`) on the outside, one macro
  file on the inside.
- **You stay in control, on TBC's ribbon.** A **TBC MCP** tab turns the AI connection on and off (with a status
  light), sets what the AI may do (Read only, Edit, Edit + Python, or Pause) and can require a password. Each TBC
  window is its own numbered session with its own key, so only your MCP server can drive it.

---

## How it works

TBC doesn't ship a general automation API for outside programs, so TBC MCP runs a small **macro inside TBC** that
opens a private socket on your own machine, protected by a session key. The MCP server talks to that bridge and speaks the
Model Context Protocol to your AI client.

```mermaid
flowchart LR
    A["AI client<br/>Claude Code · Claude Desktop · any MCP client"] -- "MCP over stdio" --> B["tbc_mcp_server.py<br/>Python 3.12 + zstandard"]
    B -- "JSON + session key<br/>127.0.0.1:47821-47830" --> C["TbcMcpBridge macro + TBC MCP ribbon tab<br/>IronPython 3.4 inside TBC"]
    C -- "TBC SDK on the UI thread" --> D[("Open TBC project")]
    B --> K[("knowledge\ (built in, read only)<br/>preferences · skills · lessons<br/>panel layouts · scripts")]
    B <--> T[("Documents\Project Knowledge\tbc<br/>what it learned on this PC")]
    B <--> S[("Documents\Project Knowledge\projects\*.db<br/>one database per job, shared with<br/>Civil 3D MCP · Project Analyzer")]
    B <--> G[("...\practices.json<br/>good practices of the suite")]
    B <--> L[("%LOCALAPPDATA%\TBC-MCP<br/>license profile · session files<br/>AI permissions · password")]
    B <--> H[("Installed TBC help<br/>read offline")]
```

- Work runs on TBC's own UI thread at background priority, so the bridge stays out of TBC's way.
- **Ctrl+Z in TBC** reverses what the AI did: a change through a dedicated tool is one undo step, and each press of a
  button in a command panel is its own (points with feature codes: one per point).
- The panel engine (`mcp_server\ipy\*.py`) is sent to TBC with each call, so improvements apply instantly without
  reinstalling the macro.
- When TBC closes or crashes, the server notices and shuts itself down. No orphaned processes; your AI app has to
  start it again for the next TBC ([how](#after-tbc-closed-or-crashed)).

---

## How to install

About 10 minutes, once per computer.

### What you need

| What | Version |
|---|---|
| Windows | 10 or 11, with admin rights for one step |
| Trimble Business Center | **2026.10** (v44), also checked on **2026.20.1** (v45); other releases may need new knowledge, see [TBC versions](#tbc-versions) |
| Python | **3.12** ([python.org](https://www.python.org/downloads/), tick "Add python.exe to PATH" and keep the "py launcher") |
| Python package | `zstandard` (reads the text stored in the project databases; installed in Step 2) |
| An MCP client | [Claude Code](https://claude.com/claude-code), Claude Desktop, or any other MCP-capable AI app |

### Step 1 - Download

Go to this repository's **Releases** page (right-hand side on GitHub) and download the latest
`tbc-mcp-vX.Y.Z.zip`. The zip holds one folder, `tbc-mcp-vX.Y.Z`:

1. Unzip it somewhere permanent, for example into `C:\Tools`. (With Windows' **Extract All**, change the suggested
   folder to `C:\Tools`. Avoid the Downloads folder: the AI client will run the server from wherever you put it.)
2. Rename the folder `C:\Tools\tbc-mcp-vX.Y.Z` to `C:\Tools\tbc-mcp`, so its path can stay the same when you update.
   `install_macro.ps1` and `mcp_server` must be right inside it.

The steps below use `C:\Tools\tbc-mcp`. Prefer git? `git clone` the repository instead and use that folder; it also has
the docs, tests and tools, which the zip leaves out.

### Step 2 - Check Python

Open PowerShell and run:

```powershell
py -3.12 --version
```

It should print `Python 3.12.x`. If it doesn't, install Python 3.12 from python.org (newer versions such as 3.15
had problems). Then install the one package it needs:

```powershell
py -3.12 -m pip install zstandard
```

Without it everything works except showing the text of a job's documents from the project database.

### Step 3 - Install the bridge macro into TBC

In that folder (`C:\Tools\tbc-mcp`), right-click empty space > **Open in Terminal** (or open PowerShell there) and run:

```powershell
powershell -ExecutionPolicy Bypass -File install_macro.ps1
```

Windows asks for administrator permission: this copies one file to `C:\ProgramData\Trimble\MacroCommands3\MCP`,
which only administrators can change afterwards (TBC's own cache file in it stays writable for you), and adds **TBC MCP bridge macro** to Windows **Settings > Apps**. **Restart TBC**
afterwards. To remove it later, uninstall it from Settings > Apps, or run the same command with `-Uninstall` on the end.

Update the macro and the MCP server together: bridge 0.3 needs server 0.6 (its session key), and `bridge_status`
says when the two don't match.

### Step 4 - Connect your AI app

**Claude Code** (one command, use your own folder path; `--scope user` makes it available in every folder, not only
the one you run it in):

```bash
claude mcp add --scope user tbc -- py -3.12 "C:\Tools\tbc-mcp\mcp_server\tbc_mcp_server.py"
```

**Claude Desktop:** open Settings > Developer > Edit Config, and add the `tbc` entry from `mcp_config_example.json`
to `claude_desktop_config.json`, with the path changed to your folder. Every backslash is doubled in that file:
`C:\\Tools\\tbc-mcp\\mcp_server\\tbc_mcp_server.py`. Restart Claude Desktop.

**Other MCP apps:** register a stdio server whose command is `py` with arguments
`-3.12 <your folder>\mcp_server\tbc_mcp_server.py`.

### Step 5 - Switch on the bridge and check

1. Open TBC and a project (use a copy of a project the first time).
2. On the **TBC MCP** ribbon tab, click **AI Connection** (or **Macros > MCP > MCP Bridge**, which does the same).
   It turns green: **AI Connection: ON**, with **Session 1 - port 47821** under it.

| Light | Meaning |
|---|---|
| 🟢 **AI Connection: ON** | the AI can connect to this TBC window |
| 🔴 **AI Connection: OFF** | stopped (click to start); it is off every time TBC starts |

3. In your AI app, ask: *"Run bridge_status."* You should see the bridge and server versions, the session, what the
   AI may do, your TBC release and build (e.g. 2026.20.1 / 45.0.9803.16393) and a summary of your license.

That's it. The light is checked against the real bridge every 2 seconds, so green really means connected; it resets
itself when TBC restarts.

### The TBC MCP ribbon tab

| Group | What's in it |
|---|---|
| **AI Connection** | **AI Connection: ON / OFF** with its light; the session line (**Session 1 - port 47821**, and *AI active HH:MM* once an AI has worked); **Details** (what it is doing now); **About** (version, maintainer, MIT licence) |
| **AI Permissions** | the line **AI may: ...** with a light; **Read only**, **Edit**, **Edit + Python**; **Pause AI / Resume AI** |
| **Password (optional)** | type a password and press Enter; **Password: ••••** with **Show/Hide** and **Clear** |

Each TBC window that turns the connection on is a numbered session on its own port (Session 1 on 47821 up to
Session 10 on 47830). With one, the AI uses it by itself; with several, it asks you which number and switches with
`tbc_session`. If the chosen window closes while another is open, calls stop with `TBC.UNAVAILABLE` until you pick
a session again, even when only one is left: the AI never moves into another project by itself.

If the AI skipped reading `working_safely_in_tbc`, the first answer it gets in a chat brings your preferences and the
practices anyway (`for_this_user`), with a reminder to read the skill.

### Updating

Swap the old folder for the new one, under the same name, so your AI app's settings stay as they are:

1. Close your AI app (and TBC, when the release notes say the macro changed).
2. Download the new release and unzip it next to the old folder (into `C:\Tools`): you get `C:\Tools\tbc-mcp-vX.Y.Z`.
   Don't unzip it into or over the old folder: the zip has its own folder inside, so the AI app would go on running
   the old version.
3. Rename the old folder `tbc-mcp` to `tbc-mcp-old`, and the new one to `tbc-mcp`. (If your AI app's settings name
   another folder, give the new one that name: it is the folder that holds `mcp_server`.)
4. When the release notes say the macro changed, run `install_macro.ps1` from the new folder (admin).
5. Start your AI app (and TBC), and ask it to run `bridge_status`: it shows the server's version, and a
   `version_warning` when the macro and the server don't match. Then you can delete `tbc-mcp-old`.

What the AI learned on your PC isn't in that folder (it is in `Documents\Project Knowledge\tbc`), so nothing is lost.
With a git clone, `git pull` replaces steps 2 and 3.

**Coming from 0.6.2 (the macro didn't change):** skip step 4. 0.6.3 fixes one thing: six digits in a file name count as a
date only when they read as one, so "Parcel 100200" and "Parcel 100300" are no longer versions of one drawing when the
AI looks for the latest.

**Coming from 0.6.0 or 0.6.1 (the macro changed: bridge 0.3.1):** all five steps, with TBC closed until the macro is
installed. 0.6.2 fixes problems found in a full check of the program and adds no features. What you may notice:

- **AI Permissions, Pause and the password now apply in every open TBC window** as soon as you change them in one.
- **Turning the connection off, or setting a password, also stops requests that were still waiting.**
- If you cancel closing TBC, the light and the **TBC MCP** tab come back after about 10 seconds.
- A request that can't be handled, or AI code that calls itself without end, gives an error instead of closing TBC.
- A query (`execute_python read_only=true`) can't save the project or start TBC commands.
- With `TBC_MCP_ALLOW_PYTHON=0` the AI can't save new scripts either.
- The installer closes TBC MCP's macro folder to other users of the PC. If you keep files of your own in
  `MacroCommands3\MCP`, it stops and names them: move them out first.
- If your preferences file is damaged, it is left as it is and the AI tells you, instead of starting a new one over it.

**Coming from 0.5 (the macro changed):** all five steps, with TBC closed until the macro is installed. What's
different afterwards:

- The bridge is switched on from the new **TBC MCP** ribbon tab (**Macros > MCP > MCP Bridge** still works).
- The old `%TEMP%\tbc_mcp_bridge.json` file is gone: the bridge writes a session file with its key in
  `%LOCALAPPDATA%\TBC-MCP\sessions` instead. A 0.5 server can't read it, so update both together.
- **AI Permissions** start at **Edit + Python** (everything, as before) until you choose another level; the choice is
  kept from then on.
- If you run more than one TBC with the connection on, the AI asks which session to work in.

Coming from 0.3: lessons, skills, scripts, panel notes and preferences the AI saved into the old folder's
`knowledge\` are not moved automatically. To keep them, before you delete the old folder, copy what you
added (for example new skill files, or your own lines of `memory\lessons.jsonl`) into `Documents\Project Knowledge\tbc\` with the same layout. A job's
old notes file (`projects\<job>.json`) is moved into the job's database the first time any tool of the suite opens it.

---

## How to use

### The routine

1. Open TBC and your project, click **AI Connection** on the **TBC MCP** tab (green).
2. Talk to your AI in plain language. It reads the project, runs TBC commands, fills in panels and checks the result.
3. When you're done, click **AI Connection** again (red) or just close TBC - the AI server shuts itself down with TBC.
   Next time, start your AI app again too (before or after TBC, either works), so it starts a new server.

The first time in each chat the AI reads its operating rules (`working_safely_in_tbc`, which also brings your
preferences, the suite's practices and your own skills) and your license summary, so it knows what it may do and
which commands your license includes.

### Staying in control

Several layers decide what the AI may do. The first ones are yours, on the ribbon.

- **The connection** is off until you turn it on, per TBC window. Turning it on makes a random session key, kept in a
  session file in your Windows profile (`%LOCALAPPDATA%\TBC-MCP\sessions`); every request must carry it, so only an
  MCP server running as you can drive TBC. Turning it off deletes the key.
- **AI Permissions**, enforced inside TBC by the bridge (no setting on the AI side gets around them):
  - **Read only**: the AI may read (and run Python that is always rolled back); nothing in the project may change.
  - **Edit**: the dedicated tools and TBC's own commands may change the project; Python that changes it is refused.
  - **Edit + Python**: everything (the default).
  - **Pause**: everything stops except `bridge_status`, until you resume. Work already queued is stopped too.
  The setting is kept for your Windows user (`%LOCALAPPDATA%\TBC-MCP\ai-permissions.json`) and applies to all your TBC
  windows; a damaged file falls back to Read only. The level, Pause and the password also apply to what the AI does in standard Windows dialogs (a
  button, a file name). Your own clicks in TBC are never limited.
- **Optional password.** With a password set on the ribbon, an AI must unlock the session once (`tbc_session
  action=unlock`, with the password you give it). It applies to all your TBC windows. Five wrong tries block unlocking for a minute. It is stored
  encrypted for your Windows user (DPAPI). A password typed into a chat stays in that chat's history.
- **A failed call says whether it ran** (`outcome`): `not_started` (nothing changed), `failed` (TBC reported an error)
  or `unknown` (no answer came back, or the call stopped at a later step after part of it was already done: the AI
  checks the project before anything else, never just resends).
- **The safety layer** below (license check, pacing, popups, deletes the TBC way) works at every level.
- **These are guardrails, not a security boundary**: a program running under your own Windows account could still
  read the session key. Work on copies of important projects.

### Things to ask

**Look things up**
> "What's in this project? Count points, linestrings and surfaces by layer."
> "Zoom to the whole project and show me a screenshot."
> "What's the surface elevation at the point I'm looking at?"

**Make and change things**
> "Make a 20 by 20 grid of points at 25 ft spacing where I'm looking, code them GRID, and build a surface from them."
> "Offset the curb line 10 feet to the left on a new layer called OFFSET."
> "Split this lot into two equal halves parallel to its front line."
> "Move every point coded TOE onto a layer called TOE."

**Select**
> "Select all points coded TOE inside this boundary with elevations between 5 and 8."

**Check and report**
> "Find everywhere the breaklines cross at different elevations."
> "Which Linework commands can my license run?"

**Import and export**
> "Export the selected points as a P,N,E,elev,Code CSV to C:\Jobs\out.csv."
> "Import the CSV files in C:\Jobs\incoming." (it shows you what TBC will do with each file and asks first)

### Good habits

- **Save first, or work on a copy**, before big project-wide changes. A change through a dedicated tool is one undo
  step (Ctrl+Z in TBC); in a command panel each press of a button such as Apply is its own.
- **Tell it your preferences once** ("leave Layer Manager open", "don't use online tools") - they are saved and
  given to every AI in every future chat. Ask *"list my preferences"* to see them. Rules your company follows on
  every job, whatever the program ("point IDs are plain numbers, descriptions go in the feature code"), are
  **practices**: saved once, they're shared with Civil 3D MCP and Project Analyzer too. Ask *"list the practices"*.
- **Let it finish.** While TBC is computing, the AI waits; don't cancel progress windows.
- **Some steps need you.** A few commands only accept clicks in the Plan View (Fillet, Capture Outline, Angular
  Dimension, Insert Image ...). The AI will say so; do that click and it carries on.
- **Things it won't do on its own:** print, use online services (Connected Workspace, RTX, internet downloads),
  press buttons on license popups, or delete import records.
- **If TBC crashes**, start it and switch the bridge on again, start the AI server again
  ([how](#after-tbc-closed-or-crashed)), and tell the AI: it checks the project and carries on.

### When it learns something

After a task the AI offers to record what it learned, and saves it once you agree. Panel layouts are recorded
automatically. It keeps three kinds of knowledge apart, the same way as the rest of the suite:

- **How to drive TBC** (recipes, gotchas, the layout of panels it opened, your way of working) is TBC's own
  know-how. It's general, so it never names a job, point IDs, coordinates or layers. What ships with TBC MCP is in
  its `knowledge\` folder; what it learns on your PC is saved in `Documents\Project Knowledge\tbc`, never in
  this repository. The next chat starts from both.
- **Facts about one job** (what its layers and point ranges are for, the control, your decisions) go in the job's
  [project database](#shared-project-knowledge), which Civil 3D MCP and Project Analyzer read too.
- **Good practices** that hold on every job, whatever the program (*storm pipe minimum slope is 0.5%*, *label
  structures MH-n*) go in the suite's `practices.json`, which all three tools read.

---

## Tool catalog

Coordinates use the project's display units (x = easting, y = northing) unless you ask for meters. Two things are
always in meters, as TBC stores them: raw object properties (the property list of `get_entity`, the values of
`set_properties`) and code run with `execute_python`. Objects are identified by their integer `serial`.

<details open>
<summary><b>Connection, project and data</b> (12 tools)</summary>

| Tool | What it does |
|---|---|
| `bridge_status` | connection, session, bridge and server versions (and a warning when they don't match), what the AI may do, TBC release/build and license summary |
| `tbc_session` | the TBC windows with the AI connection on (`list`), choose one (`use`), unlock a password-protected one (`unlock`) |
| `tbc_report` | read the rest of an answer that was too big to send at once (kept for an hour) |
| `project_info` | project name, file, display units, point and layer counts, unsaved-changes flag |
| `list_entities` | objects in the project, filterable by layer and type |
| `get_entity` | full details of one object, including linestring vertices and effective elevations |
| `list_points` | points with ID, coordinates, code and layer |
| `list_layers` | layers, optionally with object counts |
| `list_surfaces` | surfaces with vertex/triangle counts and elevation range |
| `surface_elevation` | elevation of a surface at a location |
| `get_selection` / `set_selection` | read or set what's selected in TBC |

</details>

<details>
<summary><b>Create and change</b> (6 tools)</summary>

| Tool | What it does |
|---|---|
| `create_points` | new points; numeric IDs by default, feature codes go in the Feature code box; an ID that exists or is given twice is refused; stops at a TBC error report or license popup and says how far it got |
| `create_linestring` | a linestring from a list of vertices |
| `create_layer` | a new layer |
| `set_properties` | change name, layer and other properties (lengths and heights in meters) |
| `delete_entities` | delete through TBC's own Delete command (layers too) |
| `save_project` | save the open project |

</details>

<details>
<summary><b>TBC commands and panels</b> (9 tools)</summary>

| Tool | What it does |
|---|---|
| `list_commands` | every TBC command (~1,180) with its license status |
| `run_command` | launch a command by key |
| `command_ui_open` | open a command panel and describe its fields and buttons |
| `command_ui_inspect` | re-read the open panel |
| `command_ui_fill` | fill fields: text, numbers, choices, checkboxes, radio buttons, coordinate boxes (point IDs), object pickers (serials), multi-select boxes (lists of serials) |
| `command_ui_click` | press a button or select a tab |
| `command_ui_close` | close the panel |
| `ui_grid` | read and edit tables, including Layer Manager and Infragistics grids |
| `tbc_dialogs` | read, answer or dismiss popups, including WPF popups and Windows file dialogs |

</details>

<details>
<summary><b>View and timing</b> (2 tools)</summary>

| Tool | What it does |
|---|---|
| `tbc_view` | visible area ("where I'm looking"), zoom to extents, screenshot of the TBC view |
| `tbc_wait_idle` | wait for Compute Project and other background work to finish |

</details>

<details>
<summary><b>Knowledge and help</b> (9 tools)</summary>

| Tool | What it does |
|---|---|
| `tbc_license` | license profile: features, expiry, which commands you can run |
| `tbc_preferences` | your standing rules; add, update or remove them |
| `tbc_project_notes` | the job's project database, shared with Civil 3D MCP and Project Analyzer: overview, search every document, a file, a person or structure (entity), timeline, the latest version of a file, problems to check, what changed; link folders, add facts, find a file's place in a copied job folder |
| `tbc_practices` | the suite's good practices (`practices.json`): list, search, add, update, remove |
| `tbc_skills` | search and read verified how-tos (skills, lessons, scripts, panel layouts) |
| `tbc_memory` | record and read lessons |
| `tbc_script` | save and run parameterised IronPython scripts |
| `tbc_help` | search and read TBC's installed help (~3,500 topics), offline |
| `search_sdk_docs` | search the Trimble Macros SDK reference; where the SDK isn't installed (TBC 2026.20 setups), the types and members of the running TBC's own assemblies |

</details>

<details>
<summary><b>Import and export</b> (2 tools)</summary>

| Tool | What it does |
|---|---|
| `tbc_export` | list every exporter by category, or export chosen objects to a file path (CSV, DXF, LandXML and ~110 more); never Remote Save |
| `tbc_import` | scan a folder (shows the importer TBC picked for each file), then import with `confirm=true`; handles TBC's Import Format Editor |

</details>

<details>
<summary><b>Power tool</b> (1 tool)</summary>

| Tool | What it does |
|---|---|
| `execute_python` | run IronPython inside TBC with the SDK loaded; `read_only=true` runs it as a query that is always rolled back (allowed at every AI permission level); code that changes the project needs **Edit + Python** on the ribbon; turn the tool off with `TBC_MCP_ALLOW_PYTHON=0` (saving scripts is refused then too; scripts already saved still run) |

</details>

---

## Built-in safety

TBC is a big, busy application. These guardrails are built into the tools, so every AI gets them automatically:

| Guardrail | What it means for you |
|---|---|
| **License check first** | Unlicensed commands are declined up front, so TBC never throws a license popup at you. |
| **Ask before acting** | Commands that act immediately or open a web page need an explicit `confirm=true`, so the AI asks you first. |
| **Paced launches** | At least 2.5 s between commands, and a panel must finish loading before anything is typed into it. |
| **Waits for Compute Project** | Nothing happens while TBC is computing, and no button of a progress window can be pressed. |
| **Gentle with popups** | A popup is backed out of with Cancel, else Close, Abort or No; without those it is closed with X. No command is started while a popup is open, and on a license popup every other button is refused, whichever tool asks for it, unless you tell the AI to press it. The exception is a short list of information popups whose only button is OK and that save nothing (such as Projection Definition after the first grid point): those are answered with OK and listed in `popups_answered`. TBC error reports are logged and work stops. |
| **Field-order guards** | Panels that need one field before another (for example Divide Area's area before its baseline) are filled in a safe order. |
| **Settle time** | A short pause after each entry lets TBC finish drawing previews before the next step. |
| **Deletes the TBC way** | Deletion always goes through TBC's own Delete command, and never removes an import's record (that broke the next import). |
| **Version aware** | Knowledge carries the TBC release it was verified on; newer releases get added sections, nothing older is deleted. |
| **Privacy first** | Screenshots capture TBC only and are refused when another application's window covers any part of the view. |
| **Local only** | The bridge listens on 127.0.0.1 only, one request per connection (at most 1 MiB, within 30 s), and shuts down with TBC. |
| **Session key** | Every request carries the key of its TBC window's session (a fresh random key each time you turn it on, in your Windows profile); without it nothing runs. |
| **AI Permissions and Pause** | The level you set on the ribbon is checked inside TBC when a request arrives and again when its turn comes. |
| **Optional password** | Unlocked once per chat; five wrong tries lock it for a minute. |
| **Says whether it ran** | Every failed call carries an error code and an `outcome` (not_started / failed / unknown), and advice when the same call keeps failing. |
| **Big answers fit** | An answer over about 48 KB is cut (lists halved, `cut_lists` says what) and kept for `tbc_report`, so it can't flood the AI's context. |
| **Undo friendly** | A change through a dedicated tool is one undo step; each press in a command panel is its own (points with feature codes: one per point). |

---

## A knowledge base that grows

Everything the AI learns about driving TBC is written down, so the next session (or a different AI) starts out
experienced. It lives in two layers with the same layout:

- **Built in**: `knowledge\` in this repository, shipped with every release. Read only while TBC MCP runs.
- **Learned on this PC**: `Documents\Project Knowledge\tbc\` (or `TBC_MCP_KNOWLEDGE_DIR`). Everything the AI
  saves goes here, never into the repository, so nothing you or the AI learn reaches GitHub. Reads merge both, and
  the learned version wins: a skill or script of the same name, a command's panel record, or a lesson or preference
  you changed or removed. Saving over a built-in skill or script writes your own version here; the built-in file
  never changes.

| Where | What lives there | Tool |
|---|---|---|
| `preferences.json` | your standing rules, **given to every AI with `working_safely_in_tbc`**, which it reads first in every chat | `tbc_preferences` |
| `skills\**\*.skill.md` | step-by-step recipes verified against real projects; start with `basics\working_safely_in_tbc` | `tbc_skills` |
| `memory\lessons.jsonl` | gotchas and facts; the ones for a command pop up when it opens or when code uses it | `tbc_memory` |
| `commands\*.json` | the layout of every command panel opened so far | automatic |
| `scripts\*.py` | reusable, parameterised scripts; old versions in `scripts\_archive\` | `tbc_script` |
| `memory\tbc_errors.log` | TBC error popups the tools caught (learned folder only) | - |

**Built in today:** 6 preferences, 19 skills, 82 lessons, 117 recorded panel layouts and 2 scripts, all verified on
TBC 2026.10; 7 of the skills (safe working and the tab skills) are re-checked on 2026.20.1 as well. They're general TBC know-how only: nothing from one person's way of working or from a job.

The skills cover TBC basics and safe working, the CAD, Survey, Linework and Drafting tabs, Home's Import/Export and
Selection tools, command panel automation, Layer Manager, creating points, surfaces and reusable scripts.

It follows the same rules as Civil 3D MCP and Project Analyzer: **add, never delete**; small one-line entries with
ids; the same entry is never stored twice; files are written whole (temp file, then rename), so a crash never
leaves half a file; and the AI asks you before it saves anything. Two AI chats can save at the same time: each change
holds a lock file, so neither loses the other's. `preferences.json`, `lessons.jsonl` and the shared
`practices.json` keep their last 3 versions in a `<name>.backups` folder next to them (`preferences 2026-12-18
143005.json`, the same naming Civil 3D MCP uses) before they are rewritten; a skill is copied to `skills\_archive`
before it is replaced or a release section is added; and a damaged line in `lessons.jsonl` is skipped (and counted)
instead of breaking the lessons.

**Why preferences aren't in the server instructions any more:** Claude Code keeps only the first 4,096 characters of
a server's instructions, and with your preferences and the practices they were over 9,000, so the end was cut off.
The instructions are now the core rules only (about 3 KB, checked by a test), and `working_safely_in_tbc` brings
your preferences, the practices and your own skills (`for_this_user`), as in Civil 3D MCP.

### No job data in the repository

`knowledge\` is part of this repository and is shared with everyone who uses it, so it holds **general** TBC
know-how only, and so does the learned folder (it may be shared or built in later). Facts about a job go in the
[project database](#shared-project-knowledge), which lives outside every repository. This is checked, not just
asked for:

- **Before anything is saved** as a lesson, skill, skill section, script, command note or preference, the text is
  checked. It's refused, and the AI is told to use `tbc_project_notes action=add` instead, if it contains:
  - an absolute path outside the program and system folders (`C:\Program Files`, `C:\Program Files (x86)`,
    `C:\ProgramData` such as Trimble's GeoData folder, `C:\Windows`), or a network path;
  - a path in your user profile, the bridge's session token or a license detail;
  - the name of a job in the shared projects folder (its database or old notes file): its name, its slug, or the
    last folder name of its analysed folder or a linked folder. Matching is whole words, any case, and ignores names under 4 characters and generic folder names
    like Survey or Drawings;
  - a TBC project or job file name (`Elm.vce`, `CP.job`, `field.jxl`). An extension on its own (`.job`) and the
    SDK namespace `Trimble.Vce` are fine.
- **An audit test**, `tests\test_knowledge_audit.py`, scans every tracked file under `knowledge\` with the same
  rules, against the jobs this computer knows, and lists file and line for any hit.
- **`.gitignore` blocks job file types**: TBC and survey data, drawings, PDFs, Office files, email, archives, images,
  video and project databases (`*.db`, except the made-up test job in `tests\fixtures\`). A job file dropped into the repo by mistake is never committed. A file that really belongs can still
  be added with `git add -f`.

Panel layouts were already recorded without the entries of project-data dropdowns (layers, surfaces, styles ...).

### Shared project knowledge

TBC MCP, [Civil 3D MCP](https://github.com/michaelwachter20/civil3d-mcp-unified) and
[Project Analyzer](https://github.com/michaelwachter20/project-analyzer) work like a suite, with one contract: `docs\suite-knowledge.md` in the Project Analyzer repository (the exact table layout is its
`schema\project-db.sql`, shipped here as `mcp_server\project-db.sql`). TBC's side is `mcp_server\projects.py` and
`mcp_server\practices.py`. Project Analyzer is the project manager: it only reads a job folder and learns everything
in it. Civil 3D MCP and TBC MCP are the workers: they do the work using what it learned, and add what they find.

```
Documents\Project Knowledge\     (or PROJECT_KNOWLEDGE_DIR; an existing Civil3DMcp-KnowledgeBase keeps working)
  practices.json                        good practices, shared by all three tools
  projects\<job>.db                     one SQLite database per job
  projects\<job>\User Knowledge\        your own documents for the job (guidelines, requirements, standards)
  projects\<job>\Job Lessons\           lessons for this job only, one Markdown document per topic
  civil3d\                              what Civil 3D MCP learned on this PC
  tbc\                                  what TBC MCP learned on this PC (see above)
```

- **One database per job.** It holds every file of the job folder (details, references, and its text, compressed
  with zstd and indexed for search), what Project Analyzer worked out (people, places, structures, sheets, RFIs,
  events, stories, problems to check) and the **facts** every tool learned. No tool keeps copies of the job's files.
- **Matched by folder.** The open `.vce` belongs to the job whose folder contains it: the folder Project Analyzer
  read, or a folder a tool linked; the deepest one wins. A short overview (key facts, problems marked high, how many
  referenced files are missing) comes back with `project_info` and the first command or code result of a chat. If
  the job isn't known yet, the AI asks you which it is and links the TBC folder (`action=link`), creating the job's
  database when it's new.
- **What the AI can ask** (`tbc_project_notes`): `overview` (key and newest facts, open questions, rules, problems
  marked high, the people in most files, the practices), `search` (every word or code such as MH-3, 12+50, C-104 or
  RFI 12 in every document, plus the facts), `file` (one document: details, summary, references, facts citing it,
  its text), `entity` (a person, structure, sheet or RFI: its files, events and story), `timeline`, `latest` (the
  newest version of a file such as C-104, and the older ones, from Project Analyzer's version list; `near` picks a
  folder), `checks` (the problems Project Analyzer found to check, high first, filtered by severity or kind),
  `changes` (requirement changes the documents announce and files changed in the job folder, newest first, since a
  date or for one file), `list`, and `files` / `read` for the job's User Knowledge (below). *"What happened with RFI 12?"* and *"What do the
  documents say about MH-3?"* work from TBC.
- **User Knowledge, per job.** `Documents\Project Knowledge\projects\<job>\User Knowledge\` is for your own
  documents about how this job must be done: proposal guidelines, requirements for the building type, a client's
  standards, design manuals, code books (subfolders are fine). It's created the first time a tool opens the job, and
  no tool ever changes what's in it. The overview lists them, `read` opens one (`offset` continues a long one) and
  `search` covers them; the AI follows a document when it applies, names it, and tells you when it conflicts with
  a fact or the project. TBC MCP reads text files and Word, Excel and PowerPoint files itself. With Project
  Analyzer installed, every document there (PDFs and scans too) is read into the job's database, and TBC uses
  that text. Files that older versions kept directly in `projects\<job>\` are listed so you can move them in.
- **Job lessons, per job.** Lessons that hold for one job only (how its deliverable is built, the method you settled
  on, your corrections) go in `projects\<job>\Job Lessons\`, one Markdown document per topic that you can open and
  edit, shared with Civil 3D MCP. `lessons` lists them, `lesson_read` opens one and `lesson_write` (file, content)
  creates or replaces one, keeping the previous version in `<name>.backups\`. The overview, `list`, `search` and the
  first result of a chat list them, and the AI reads the ones that apply before working on the job. It asks before
  writing one, and doesn't also turn it into a general lesson or skill unless you ask.
- **More than one folder per job.** When Project Analyzer reads other folders for a job (`run ... --also`), a TBC
  project in any of them belongs to the job, and `file`, `locate` and `latest` give each file's place in its own
  folder (paths starting `<job folder: NAME>\`). Emails read from Outlook (`<outlook>\`) have no file on disk.
- **For reference only.** The job's database is a snapshot of the job's files, for finding and understanding
  things. The AI never takes coordinates, elevations, points, quantities or text from it to edit or import into a
  project: those come from the current file you name, and if you haven't named one it asks which file is current.
  Every answer from the database says so (`reference_only`, with the date of the last Project Analyzer run),
  `tbc_import` refuses folders inside the shared knowledge folder, and its scan shows each file's saved date.
- **Each tool changes only its own.** TBC adds facts marked `tbc` (ids `fact-N`, taken inside the write
  transaction), updates them, and removes them by marking them retired (they stay, hidden; ids are never reused).
  Another tool's fact is corrected by adding one that supersedes it. TBC unlinks only folders it linked.
- **Safe together.** The database is shared with a long Project Analyzer run: WAL journal, short write
  transactions, a 10-second busy timeout and one retry; if it is still busy the AI is told to try again in a moment.
  Every read opens the database read only, so reading never changes it; only `link` and the note actions write. A
  database written by a newer version of a tool is only read. A damaged one is neither read nor written: the AI
  says so and how to put a backup back (`python analyze.py restore --project NAME` with Project Analyzer, else the
  newest copy in `projects\<job>.backups\`), and the job list still shows it, with a note.
- **Backups.** Before the first change of the day to a job database no Project Analyzer run looks after (one TBC
  created), TBC copies it to `projects\<job>.backups\<job> YYYY-MM-DD HHMMSS.db`, the same place and names
  Project Analyzer uses, checks the copy and keeps the newest 3.
- **Same reference formats everywhere**, so Project Analyzer can connect a TBC fact to every document and drawing
  that mentions the same thing: `2026-10-03`, `12+50`, `MH-3`, `C-104`, `RFI 12`, `CO 4`, `$12,500.00`,
  `John Smith (J. Smith)`. A fact's source (the open TBC project, or you) is recorded with it. A fact written another
  way is still saved, with a reminder.
- **Copied project folders.** A job folder is usually a copy of a project from another drive or a server. Files in
  it still point at the original location, and that includes a TBC project's imported files and linked images and
  data. So a missing path isn't necessarily gone, and an existing one isn't necessarily the right file.
  `tbc_project_notes action=locate path=<path as TBC shows it>` says where a file is in the copy: from the
  references Project Analyzer found in the job's files, then from where the job's files originally lived. It
  returns the status (found, found by name, ambiguous, missing, translated, not known), the full path, the path
  relative to the job folder, and for a missing file where it should be. When neither covers the path it says so,
  and the AI asks you where the original folder was instead of guessing. When TBC reports a missing file the AI runs
  `locate` first; when you relink a file in TBC, it offers to save that as a fact.
- **Old notes files.** Before the database, a job's notes were in `projects\<job>.json`. TBC reads them as they
  are; the first time a tool writes to the job it moves them into its database once (each note keeps its author and times) and renames the file
  `<job>.json.imported`.
- **Good practices** (`tbc_practices`): engineering and company practice for every job, in `practices.json`. All
  three tools read them, and the AI gets them with `working_safely_in_tbc`, next to your preferences. TBC changes only
  the entries it added (`"source": "tbc"`), and asks you before adding one.
- **Private stays private.** License details, the bridge's session token and paths inside your user profile are
  refused in facts and practices, and per-user folders (AppData, temp) can't be linked.
- **Stays on this computer**, like your license profile. The databases must be on a local disk (SQLite can't be
  shared safely over a network folder); share a job with Project Analyzer's export and merge.

Ask *"what do we know about this job?"* for its overview, or *"link this project to Elm Street Drainage"* to join a
job Civil 3D or the analyzer already know.

**Works on its own, better together.** TBC MCP never needs Civil 3D MCP or Project Analyzer, and their versions don't
have to match: install any of them, in any order, and they share the folder above without any setup.

| Installed | What TBC MCP has |
|---|---|
| TBC MCP alone | TBC's tools and know-how; the job's notes, practices and User Knowledge (text, Word, Excel, PowerPoint) |
| + Project Analyzer | every document of the job folder and of User Knowledge (PDFs and scans too) searchable and readable, plus the people, timeline, problems to check and references it found |
| + Civil 3D MCP | the notes Civil 3D adds about the job, and shared practices |

### Every user, every license

The first time it's needed after the server starts, a fresh **license profile** is built in about half a second: your
licensed features with expiry dates, maintenance dates, and which of TBC's ~1,180 commands you can run. Commands are also checked
live before they run, and skill search flags recipes that rely on commands your license doesn't include, so a
knowledge base written on one machine is safe to share with another.

Your license details stay private. The profile is saved **only on your machine**, in
`%LOCALAPPDATA%\TBC-MCP\license\` (outside this repository). It is keyed by a one-way hash, never stores the raw
license key, names or emails, and is never written to the shared knowledge base.

---

## TBC versions

Everything in this repository (code, skills, lessons, recorded panel layouts, scripts, test results) was written
for and verified on **Trimble Business Center 2026.10 (build 44.0.9666.28609)**. Trimble changes panels between
releases, so the knowledge base is versioned, and the rule is simple: **add, never delete.**

| What | How it is versioned | When a newer release behaves differently |
|---|---|---|
| Running TBC | `bridge_status` reports `tbc.release` (from Windows' install record) and `tbc.build` (from the running program) | the AI is told the knowledge baseline differs |
| Skills | `tbc_versions` in the frontmatter + a banner under it | `tbc_skills action=append_version_section` adds a `## TBC <release>` section; overwriting a skill from another release is refused |
| Lessons | each lesson has `tbc_version` | add a new lesson; a lesson from another release cannot be deleted |
| Panel layouts | `tbc_version` per file | the new release's layout is stored under `versions` next to the original |
| Scripts | `script_version` (1, 2, 3 ...) + `tbc_versions` in the header | saving again bumps the version and archives the old file in `scripts\_archive\` of the learned folder; retiring a script archives it too |
| Code and tests | a header comment naming the release | add handling for the new release; keep the 2026.10 path |

Search results and skill reads carry a `version_note` whenever the running TBC isn't a release the item was verified on.

**TBC 2026.20.1 (build 45.0.9803.16393), checked 2026-12-18:** the bridge, reading, creating points (both ways),
command panels, TBC's Delete command, the Export pane, help and screenshots work as on 2026.10. Two things differ:
the setup no longer installs the Macros SDK (so `search_sdk_docs` searches the running TBC's own assemblies
instead), and the release shows as `2026.20.1`, so knowledge verified on 2026.10 carries a version note until it is
checked again.

---

## Tested tab by tab

Each ribbon tab is surveyed (every button opened, its panel recorded and its help read). The tools are then
**used for real** on throwaway objects, and the results are checked against the actual geometry.

| Tab | Surveyed | Verified in use | Notes |
|---|---|---|---|
| **CAD** | 44 / 44 | Move, Rotate, Scale, Mirror, Copy, Change Elevation, Relayer, Name, Explode, Create at Intervals, Drape, Create Surface | `cad_editing_tools` |
| **Survey** | 47 / 47 | most COGO, field data, optical and network tools | `survey_tools_usage`; a few need Plan View picks or project setup |
| **Linework** | 55 / 55 | **29 of 31 licensed tools** | `linework_tools_usage`; Capture Outline and Fillet/Chamfer need Plan View picks |
| **Drafting** | 47 / 47 | **22 tools**: text, dimensions, labels, label tables, leaders, blocks (create, insert, import, purge), hatch, quick profile, plotbox, plan/sheet sets, dynaview boundaries, scale bar, 3D PDF | `drafting_tools_usage`; style managers documented; Angular Dimension, Insert Image and sheet-view tools need the view; nothing is ever printed |
| **Home** | Import, Export, Selection | export to CSV, DXF, LandXML; import of CSV points and DXF linework; all 12 selection tools | `home_import_export`, `selection_tools`; never delete import records |

**Re-run on TBC 2026.20.1 (2026-12-18):** CAD 10/11, Survey 6/7, Linework 28/28, Drafting 23/23, Home 7/7,
Selection 12/12. The two misses (Explode, Explode Points) weren't failures: they need a block reference or
explodable points the empty test project didn't have.

Run the Linework suite yourself (it cleans up after itself, and writes its results to
`tests\linework_results.json`; the tests are in the git repository, not in the release zip):

```bash
py -3.12 tests\linework_tests.py
```

Tests that need you at the screen (MANUAL) are skipped unless you name them on the command line or add `--manual`.

---

## Configuration

All settings are optional environment variables.

| Variable | Default | Purpose |
|---|---|---|
| `TBC_MCP_ALLOW_PYTHON` | `1` | set to `0` to turn off `execute_python` and saving scripts (scripts already saved still run) |
| `TBC_MCP_EXIT_WITH_TBC` | `1` | shut the server down when TBC closes |
| `TBC_MCP_TIMEOUT` | `120` | seconds to wait for a bridge reply |
| `TBC_MCP_IDLE_TIMEOUT` | `900` | longest wait for Compute Project, in seconds |
| `TBC_MCP_COMMAND_GAP` | `2.5` | minimum seconds between command launches |
| `TBC_MCP_KNOWLEDGE_DIR` | `<shared folder>\tbc` | where what the AI learns about driving TBC is saved (the built-ins in `knowledge\` are always read too) |
| `PROJECT_KNOWLEDGE_DIR` | `Documents\Project Knowledge` | the suite's shared folder (`CIVIL3D_KNOWLEDGE_DIR`, its earlier name, still works; an existing `Documents\Civil3DMcp-KnowledgeBase` is used as it is until you rename it to `Project Knowledge`): project databases, `practices.json` and (by default) TBC's learned know-how; set it the same for all three tools, on a local disk |
| `TBC_MCP_USER_DIR` | `%LOCALAPPDATA%\TBC-MCP` | private per-user folder for the license profiles, and only those: the bridge's session files, AI permissions, password and log always stay in `%LOCALAPPDATA%\TBC-MCP` |
| `TBC_MCP_SESSIONS_DIR` | `%LOCALAPPDATA%\TBC-MCP\sessions` | where the server reads the session files; for tests only |
| `TBC_MCP_MAX_INLINE_KB` | `48` | answers larger than this are cut and kept for `tbc_report` |
| `TBC_MCP_INFO` | `%TEMP%\tbc_mcp_bridge.json` | bridge 0.2.0's info file, read only when no session file exists (an older macro keeps working until it is reinstalled); for tests with a stand-in bridge |
| `TBC_MCP_PORT` / `TBC_MCP_TOKEN` | from the session file | connect to a bridge manually (port and session key) |
| `TBC_HELP_DIR` | installed TBC help | location of TBC's HTML help |
| `TBC_SDK_DOCS` | `C:\Program Files (x86)\Trimble\Macros SDK` | location of the Macros SDK docs (not installed with TBC 2026.20; `search_sdk_docs` then looks in the running TBC) |

---

## Troubleshooting

**"No TBC window has the AI connection on" / "TBC bridge is not running"**
- Click **AI Connection** on the **TBC MCP** tab (or **Macros › MCP › MCP Bridge**) until the light is green. It is
  off every time TBC starts.

**The TBC MCP tab or the MCP Bridge button is missing**
- Run `install_macro.ps1` again (it needs admin), then restart TBC. The tab appears a moment after TBC has started.

**`TBC.PERMISSION_DENIED`**: the AI Permissions level on the ribbon doesn't allow that (Read only, or Edit for Python
that changes the project). Nothing ran. Raise the level if you want the change; the AI is told not to work around it.

**`TBC.PAUSED`**: you paused the AI on the ribbon. Nothing ran. Click **Resume AI**.

**`TBC.PASSWORD_REQUIRED`**: the session has a password. Give it to the AI (it calls `tbc_session action=unlock`), or
**Clear** it on the ribbon.

**`TBC.SESSION_REQUIRED`**: several TBC windows have the connection on. Tell the AI which session number (shown on
the TBC MCP tab) to work in.

**`TBC.AUTH_REQUIRED`** or **bridge_status shows a `version_warning`**: the macro in TBC and the MCP server are from
different releases. Install both from the same release (`install_macro.ps1`, restart TBC, restart your AI app).

**An answer says it was cut** (`truncated: true`): the rest is kept for an hour; the AI reads it with `tbc_report`.

**A command is refused as unlicensed**
- That's the license check doing its job. `tbc_license` shows which feature the command needs.

**The AI asks before running a command**
- The command is known to act immediately or open a web page. Say yes if you want it.

**Python errors right at startup**
- Use Python 3.12 (`py -3.12`). Python 3.15 failed inside its own HTML parser.

**"The zstandard package isn't installed"**
- Run `py -3.12 -m pip install zstandard` and restart your AI app. It's needed to show the text of a job's documents;
  without it `search` still lists the hits (without snippets) and `read` and `file` return everything but the stored
  text.

**"The job's database is busy"**
- Project Analyzer is writing to it (a long run commits every few seconds). Ask again in a moment.

**"The job's project database ... is damaged"**
- Close the tools using the job, then put a backup back: `python analyze.py restore --project "<job>"` with Project
  Analyzer installed, or copy the newest file from `Documents\Project Knowledge\projects\<job>.backups\` over
  `<job>.db` (keep the damaged file). TBC MCP never writes to a damaged database.

<a id="after-tbc-closed-or-crashed"></a>
**TBC crashed or was closed, and the AI's TBC tools stopped working**
- The MCP server shuts down with TBC, and the AI app has to start it again. Start TBC, open the project and switch the
  bridge back on; then restart your AI app. In Claude Code in a terminal, `/mcp` > `tbc` > **Reconnect** does it without
  a restart. Tell the AI to check the project before it carries on: what wasn't saved is gone. TBC can be
  temperamental; the AI doesn't record crashes.

**A tool says it needs a pick in the Plan View**
- A few commands (Capture Outline, Fillet/Chamfer, Angular Dimension, Insert Image, Legal Description) only accept
  clicks in the view. Do that step
  by hand and the AI picks up from there.

---

## Under the hood

The release zip has what TBC MCP needs to run. `docs\`, `CLAUDE.md`, `tests\` and `tools\` are only in the git
repository.

| Path | What it is |
|---|---|
| `tbc_macro\TbcMcpBridge.py` | the bridge macro that runs inside TBC |
| [`docs\ARCHITECTURE.md`](docs/ARCHITECTURE.md) | how it all works inside: the pieces, the life of a tool call, the bridge, the safety layer, both knowledge bases, tests, release and known issues |
| [`CLAUDE.md`](CLAUDE.md) | the guide for whoever changes the code (AI or person): layout, checks, rules, adding a tool |
| `mcp_server\tbc_mcp_server.py` | the MCP server (41 tools) |
| `mcp_server\sessions.py`, `answers.py` | which TBC window to talk to and with which key; outcomes, failure advice and cutting big answers |
| `mcp_server\ipy\` | code sent into TBC on each call: panel engine, view, license, import/export, live API lookup |
| `mcp_server\knowledge.py`, `projects.py`, `practices.py`, `tbc_help.py` | TBC know-how (built-in + learned), the suite's project database, its good practices, and the offline help reader |
| `mcp_server\project-db.sql` | the project database's table layout, a copy of Project Analyzer's `schema\project-db.sql` |
| `tests\` | live usage suites on throwaway objects (`cad_edit_tests.py`, `survey_cogo_tests.py`, `linework_tests.py`, `drafting_tests.py`, `home_tests.py`, `selection_tests.py`), the ribbon-tab surveyor (`tab_survey.py` + `write_tab_skill.py`), smoke tests (`test_watchdog.py`, `test_project_knowledge.py`, `test_knowledge_split.py`, `test_knowledge_audit.py` and `test_server_fixes.py` offline, on the made-up job in `tests\fixtures\`, `test_mcp_stdio.py`, `test_v2_e2e.py`) and shared helpers in `tbc_testkit.py` |
| `tests\tab_data\` | survey results per ribbon tab (every button, its panel and help), used to write the tab overview skills |
| `tests\dev\` | one-off development probes (`ui_dev.py`, `explore_command_ui.py`, IronPython checks, `run_ipy.ps1` to run TBC's IronPython outside TBC) |
| `tools\` | `make_release.ps1` (builds the release zip locally, as GitHub does for a version tag), `reflect.ps1` (type signatures from TBC's DLLs) and `sdkdoc.py` (search the SDK docs) |

The Macros SDK reference is from an older TBC release, and TBC 2026.20 no longer installs it. `tbc_help` reads the
help installed with TBC and is the more reliable guide.

---

## License

Released under the [MIT License](LICENSE). © 2026 Michael Wachter.

Trimble and Trimble Business Center are trademarks of Trimble Inc. This is an independent project and is not
affiliated with or endorsed by Trimble.
