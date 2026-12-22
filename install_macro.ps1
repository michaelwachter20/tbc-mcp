# Written for and verified on Trimble Business Center 2026.10 (build 44.0.9666.28609). For a newer release, ADD handling for it and keep the 2026.10 behaviour (see README > TBC versions).
# Copies the bridge macro into TBC's macro folder so it appears under the Macros tab.
# C:\ProgramData\Trimble\MacroCommands3 is read-only for normal users, so this asks for admin (UAC prompt).
# Install:   powershell -ExecutionPolicy Bypass -File install_macro.ps1
# Uninstall: powershell -ExecutionPolicy Bypass -File install_macro.ps1 -Uninstall
#
# Step 3 of README > How to install; shipped in the release zip. Run it from the unzipped folder (it finds the
# macro relative to its own location). Needs TBC installed; restart TBC afterwards so it picks up the macro.
# Re-run it only when a release changes the macro: the panel engine (mcp_server\ipy) is sent with every call
# and needs no reinstall.
#
# What it does:
#   install    creates C:\ProgramData\Trimble\MacroCommands3\MCP, copies tbc_macro\TbcMcpBridge.py into it and
#              creates an empty MCP.dict there. Only administrators can change the macro (it runs inside TBC, as
#              whoever starts TBC); the user who started this script may write MCP.dict, TBC's own cache, and
#              nothing else. An existing MCP folder is removed and made new (up to 0.6.1 every user could change it);
#              when it holds files that aren't this macro's, nothing is changed and they are named. Keeps a copy of this script in C:\ProgramData\TBC-MCP, which only administrators can change,
#              and adds "TBC MCP bridge macro" to Windows Settings > Apps (as Civil 3D MCP's installer does), so it
#              can be removed from there too
#   uninstall  deletes the whole MCP folder, C:\ProgramData\TBC-MCP and the Apps entry (nothing else under
#              MacroCommands3 is touched; the AI settings, session files and log in %LOCALAPPDATA%\TBC-MCP are kept)
# How: when not already elevated, the script starts a second copy of itself as administrator (UAC prompt),
# waits for it and reports the result; the elevated copy does the actual work. -UserSid tells that copy who started
# the script (the administrator who answers the UAC prompt can be someone else); it is not meant to be typed.
# Exit code: 0 on success, 1 when the UAC prompt was cancelled or the elevated copy failed (its exit code is
# passed on).
param([switch]$Uninstall, [string]$UserSid)
$ErrorActionPreference = 'Stop'
$dest = "C:\ProgramData\Trimble\MacroCommands3\MCP"
$src = Join-Path $PSScriptRoot "tbc_macro\TbcMcpBridge.py"
$appKey = "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\TbcMcpBridge"
# A copy of this script for uninstalling from Settings > Apps, OUTSIDE TBC's macro folder (TBC would look at
# anything put in there)
$keep = Join-Path $env:ProgramData "TBC-MCP"

# is this process running with administrator rights (the elevated token)?
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    "Requesting administrator rights to write to $dest ..."
    # same script, same switch, in a new elevated powershell.exe; the path is quoted for folders with spaces
    $argList = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$PSCommandPath`"")
    if ($Uninstall) { $argList += '-Uninstall' }
    else { $argList += @('-UserSid', [Security.Principal.WindowsIdentity]::GetCurrent().User.Value) }
    try {
        # -Verb RunAs shows the UAC prompt; -Wait -PassThru gives back the process to read its exit code
        $p = Start-Process powershell.exe -Verb RunAs -ArgumentList $argList -Wait -PassThru
    } catch {
        # Start-Process throws when the user answers No to the UAC prompt
        Write-Host "Cancelled - nothing was installed." -ForegroundColor Yellow
        exit 1
    }
    if ($p.ExitCode -ne 0) { Write-Host "Elevated install failed (exit $($p.ExitCode))." -ForegroundColor Red; exit $p.ExitCode }
    # success messages are printed here, in the user's own window (the elevated window closes when it is done)
    if ($Uninstall) { Write-Host "Removed $dest" -ForegroundColor Green }
    elseif (Test-Path (Join-Path $dest "TbcMcpBridge.py")) {
        Write-Host "Installed to $dest" -ForegroundColor Green
        if (Get-Process TrimbleBusinessCenter -ErrorAction SilentlyContinue) {
            Write-Host "TBC is running: close it and start it again to load the new macro." -ForegroundColor Yellow
        }
        "After TBC starts, a 'TBC MCP' ribbon tab appears (AI Connection, AI Permissions, Password); the macro is"
        "also under Macros > MCP > 'MCP Bridge'. The AI connection is off every time TBC starts."
        "Update the MCP server to the same release (a 0.3 bridge needs a 0.6 server) and restart your AI app."
    }
    exit 0
}

# --- elevated part: does the actual install / uninstall (prints nothing on success) ---
# icacls is a native program, so failure shows in $LASTEXITCODE rather than as an exception. Rights are given to
# well-known SIDs, which are the same on any Windows language: *S-1-5-32-544 Administrators, *S-1-5-18 SYSTEM,
# *S-1-5-32-545 Users.
function Set-Rights {
    & icacls @args /Q | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "icacls $args failed ($LASTEXITCODE)" }
}
# Removes a folder, or only the link when it is one. rd doesn't follow links inside it either; icacls /T does, so rights
# are only ever set on folders made new here, never on one that other users could put a link in.
function Remove-Folder($path) {
    if (Test-Path $path) { & cmd.exe /c rd /s /q $path }
    if (Test-Path $path) { throw "$path couldn't be removed. Close TBC and any window showing that folder, then run this again." }
}
try {
    if ($Uninstall) {
        Remove-Folder $dest
        if (Test-Path $appKey) { Remove-Item -Recurse -Force $appKey }
        Remove-Folder $keep
    } else {
        if (-not (Test-Path $src)) { throw "$src is missing: run this script from the unzipped tbc-mcp folder." }
        if (-not $UserSid) { $UserSid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value }
        if ($UserSid -notmatch '^S-1-[0-9-]+$') { throw "-UserSid is not a Windows user's SID: $UserSid" }
        # Every user could change this folder up to 0.6.1, so nothing in it is kept: a file that is only overwritten keeps
        # its old owner and rights, and TBC would load any other macro put there. Someone may have put their own files
        # there on purpose, though, so those are never deleted: the install stops and names them.
        if ((Test-Path $dest) -and -not ((Get-Item -Force $dest).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            $other = @(Get-ChildItem -Force $dest | Where-Object { @('TbcMcpBridge.py', 'MCP.dict') -notcontains $_.Name })
            if ($other) {
                throw "$dest holds files that aren't part of this macro: $($other.Name -join ', '). Nothing was changed. Move them somewhere else (or delete them), then run this again."
            }
        }
        Remove-Folder $dest
        $dict = Join-Path $dest "MCP.dict"
        New-Item -ItemType Directory $dest | Out-Null
        Copy-Item $src $dest
        # Administrators own it, with the rights MacroCommands3 hands down: administrators may change, users may read
        Set-Rights $dest /setowner "*S-1-5-32-544" /T
        Set-Rights $dest /reset /T
        # TBC keeps a per-folder macro cache (MCP.dict) that it writes as the user running it: that one file is writable,
        # for the user who started this script. (If a TBC release turns out to need more, this is the place.)
        New-Item -ItemType File $dict | Out-Null
        Set-Rights $dict /grant "*${UserSid}:(M)"
        # A copy of this script, so uninstalling from Settings > Apps works after the zip is gone. That runs it as
        # administrator, and any user can make folders in ProgramData: so the folder is always made new (New-Item fails
        # when it exists), closed to other users before the copy goes in, and must be empty then.
        Remove-Folder $keep
        New-Item -ItemType Directory $keep | Out-Null
        Set-Rights $keep /setowner "*S-1-5-32-544"
        Set-Rights $keep /inheritance:r /grant:r "*S-1-5-32-544:(OI)(CI)F" "*S-1-5-18:(OI)(CI)F" "*S-1-5-32-545:(OI)(CI)RX"
        if (Get-ChildItem -Force $keep) { throw "Another program put files in $keep during the install: run it again." }
        Copy-Item $PSCommandPath (Join-Path $keep "install_macro.ps1")
        $ver = (Select-String -Path $src -Pattern '^BRIDGE_VERSION = "([^"]+)"').Matches[0].Groups[1].Value
        New-Item -Path $appKey -Force | Out-Null
        $cmd = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$keep\install_macro.ps1`" -Uninstall"
        foreach ($kv in @(@('DisplayName', 'TBC MCP bridge macro'), @('DisplayVersion', $ver), @('Publisher', 'TBC MCP'),
                          @('InstallLocation', $dest), @('Comments', 'Lets an AI assistant (MCP) work in Trimble Business Center on this PC.'),
                          @('UninstallString', $cmd), @('QuietUninstallString', $cmd))) {
            New-ItemProperty -Path $appKey -Name $kv[0] -Value $kv[1] -PropertyType String -Force | Out-Null
        }
        New-ItemProperty -Path $appKey -Name NoModify -Value 1 -PropertyType DWord -Force | Out-Null
        New-ItemProperty -Path $appKey -Name NoRepair -Value 1 -PropertyType DWord -Force | Out-Null
    }
} catch {
    # keep the elevated window open so the error can be read before it closes
    Write-Host $_ -ForegroundColor Red
    Read-Host "Press Enter to close"
    exit 1
}
