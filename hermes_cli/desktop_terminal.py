"""``hermes desktop`` on hosts where Electron cannot run.

The desktop app is Electron, and every Electron release needs macOS 11+ (Catalina
stopped being supported in Electron 23). On such a host ``hermes desktop`` used to fail
after building a renderer that could never be shown.

The desktop surface this replaces is a chat window. Hermes already has a native chat
surface that runs on macOS 10.15: the TUI. So instead of an Electron shell around the
agent, this module hands the TUI to the terminal emulator the operator already has,
pinned to the same profile and working directory the desktop app would use.

No Electron, no Node version floor, no new dependency: AppleScript opens the window and
the terminal emulator does the rendering.
"""

from __future__ import annotations

import os
import platform
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Sequence

_SUPPORTED_TERMINALS = (
    ("iTerm", "/Applications/iTerm.app", "iterm"),
    ("Terminal", "/System/Applications/Utilities/Terminal.app", "terminal"),
    ("Terminal", "/Applications/Utilities/Terminal.app", "terminal"),
)

_TITLE = "Hermes"


def electron_unsupported_reason(host_platform: str | None = None,
                                mac_version: str | None = None) -> str:
    """Why Electron cannot run here, or ``""`` when it can.

    Electron 23 dropped macOS 10.15; this is a property of the OS, not of the Hermes
    build, so no renderer rebuild can fix it. Both inputs are data so a test can walk
    the versions without pretending to be another host.
    """
    system = host_platform or sys.platform
    if system != "darwin":
        return ""
    version = mac_version if mac_version is not None else (platform.mac_ver()[0] or "")
    try:
        major = int(version.split(".")[0])
    except ValueError:
        return ""
    if major and major < 11:
        return (f"Electron requires macOS 11 or newer (this host runs macOS {version}). "
                "Using the TUI in a terminal window instead.")
    return ""


def _terminal_backend() -> tuple[str, str]:
    """``(application name, flavour)`` for the emulator to drive."""
    for application, bundle, flavour in _SUPPORTED_TERMINALS:
        if Path(bundle).exists():
            return application, flavour
    return "Terminal", "terminal"


def tui_command() -> list[str]:
    """The argv that starts the TUI, preferring the installed entry point."""
    executable = shutil.which("hermes")
    if executable:
        return [executable, "--tui"]
    return [sys.executable, "-m", "hermes_cli.main", "--tui"]


def shell_command(argv: Sequence[str], cwd: str | Path | None = None,
                  env: dict[str, str] | None = None) -> str:
    """One ``sh -c`` line: title the window, set env, cd, exec the TUI."""
    parts = [f"printf '\\033]0;{_TITLE}\\007'"]
    for key, value in sorted((env or {}).items()):
        parts.append(f"export {key}={shlex.quote(value)}")
    if cwd:
        parts.append(f"cd {shlex.quote(str(cwd))}")
    parts.append("exec " + " ".join(shlex.quote(part) for part in argv))
    return " && ".join(parts)


def applescript(command: str, flavour: str) -> str:
    """AppleScript that opens a new window running ``command``.

    ``do script`` / iTerm's ``command`` already hand the string to a login shell, so the
    command goes in as-is: wrapping it in ``sh -c '...'`` broke every command that
    carries a quote of its own (the window title printf does), because the inner quote
    closed the wrapper.
    """
    escaped = command.replace("\\", "\\\\").replace('"', '\\"')
    if flavour == "iterm":
        return (
            'tell application "iTerm"\n'
            f'  create window with default profile command "{escaped}"\n'
            "  activate\n"
            "end tell"
        )
    return (
        'tell application "Terminal"\n'
        f'  do script "{escaped}"\n'
        "  activate\n"
        "end tell"
    )


def launch(argv: Sequence[str] | None = None, cwd: str | Path | None = None,
           env: dict[str, str] | None = None, dry_run: bool = False) -> int:
    """Open the TUI in a terminal window. Returns a process exit code."""
    command = shell_command(argv or tui_command(), cwd=cwd or os.getcwd(), env=env)
    if dry_run:
        print(command)
        return 0
    application, flavour = _terminal_backend()
    script = applescript(command, flavour)
    result = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
    if result.returncode != 0:
        sys.stderr.write(
            "Could not open a terminal window automatically "
            f"({result.stderr.strip() or 'osascript failed'}).\n"
            "Run this in your terminal instead:\n"
            f"  {command}\n"
        )
        return 1
    print(f"Hermes is running in {application} (TUI). "
          "Electron is not used on this macOS version.")
    return 0


def run_from_desktop_command(args: object) -> int:
    """Entry point used by ``hermes desktop`` / ``hermes gui`` on unsupported hosts."""
    dry_run = bool(getattr(args, "print_command", False)) or \
        os.environ.get("HERMES_DESKTOP_DRY_RUN", "") not in ("", "0", "false")
    env: dict[str, str] = {}
    profile = getattr(args, "profile", None)
    if profile:
        env["HERMES_PROFILE"] = str(profile)
    return launch(argv=tui_command(), cwd=os.getcwd(), env=env or None, dry_run=dry_run)
