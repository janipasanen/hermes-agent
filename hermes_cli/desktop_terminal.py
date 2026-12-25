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
import tempfile
from pathlib import Path
from typing import Sequence

_SUPPORTED_TERMINALS = (
    ("iTerm", "/Applications/iTerm.app", "iterm"),
    ("Terminal", "/System/Applications/Utilities/Terminal.app", "terminal"),
    ("Terminal", "/Applications/Utilities/Terminal.app", "terminal"),
)

_TITLE = "Hermes"

# Terminal's scripting dictionary returns ``size`` (font points) read-only, so font size is not
# something this module can set; the profile and the window's bounds are. Defaults: the dark
# "Pro" profile if Terminal has it, and a window wide enough for the TUI's panes.
_DEFAULT_PROFILE = "Pro"
_DEFAULT_BOUNDS = (100, 80, 1120, 800)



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


def appearance() -> tuple[str | None, tuple[int, int, int, int] | None]:
    """``(profile, bounds)`` for the Terminal window, from ``desktop.terminal`` if configured.

    The defaults only apply on macOS; a host without Terminal.app never reaches this. Both values
    are config, not constants, so an operator can pick another profile or a bigger window in
    config.yaml (`desktop.terminal.profile`, `desktop.terminal.bounds: [l, t, r, b]`).
    """
    profile: str | None = _DEFAULT_PROFILE
    bounds: tuple[int, int, int, int] | None = _DEFAULT_BOUNDS
    try:
        from hermes_cli.config import cfg_get, load_config_readonly

        config = load_config_readonly()
        configured = cfg_get(config, "desktop", "terminal", "profile", default=None)
        if isinstance(configured, str):
            profile = configured.strip() or None
        raw = cfg_get(config, "desktop", "terminal", "bounds", default=None)
        if isinstance(raw, (list, tuple)) and len(raw) == 4 and all(isinstance(v, int) for v in raw):
            bounds = (raw[0], raw[1], raw[2], raw[3])
        elif raw is False:
            bounds = None
    except Exception:  # an unreadable config must not cost the operator the window
        pass
    return profile, bounds


def applescript(command: str, flavour: str, profile: str | None = None,
                bounds: Sequence[int] | None = None) -> str:
    """AppleScript that opens a new window running ``command``.

    ``do script`` / iTerm's ``command`` already hand the string to a login shell, so the
    command goes in as-is: wrapping it in ``sh -c '...'`` broke every command that
    carries a quote of its own (the window title printf does), because the inner quote
    closed the wrapper.

    ``profile`` picks an existing Terminal settings set (``Pro`` by default); a name this
    Terminal does not have is skipped rather than failing the launch. Font size is not
    scriptable — Terminal reports ``size`` read-only — so the window's bounds carry the
    appearance instead.
    """
    escaped = command.replace("\\", "\\\\").replace('"', '\\"')
    if flavour == "iterm":
        script = (
            'tell application "iTerm"\n'
            f'  create window with default profile command "{escaped}"\n'
            "  activate\n"
            "end tell"
        )
        return script
    lines = ['tell application "Terminal"', f'  do script "{escaped}"']
    if profile:
        safe = profile.replace('"', '\\"')
        lines += [
            "  try",
            f'    set current settings of front window to settings set "{safe}"',
            "  end try",
        ]
    if bounds:
        left, top, right, bottom = bounds
        lines += ["  try",
                  f"    set bounds of front window to {{{left}, {top}, {right}, {bottom}}}",
                  "  end try"]
    lines += ["  activate", "end tell"]
    return "\n".join(lines)



def launch_script(argv: Sequence[str], cwd: str | Path | None = None,
                  env: dict[str, str] | None = None) -> str:
    """The ``.command`` file the bundle opens: one shell script that execs the TUI."""
    lines = ["#!/bin/sh"]
    if env:
        for key, value in sorted(env.items()):
            lines.append(f"export {key}={shlex.quote(value)}")
    if cwd:
        lines.append(f"cd {shlex.quote(str(cwd))} || exit 1")
    lines.append("exec " + " ".join(shlex.quote(part) for part in argv))
    return "\n".join(lines) + "\n"


def app_bundle_source(command_path: str | Path) -> str:
    """AppleScript-compiled application source that hands the launcher to Terminal.

    The applet opens ``command_path`` (a ``.command`` inside its own bundle) instead of
    driving Terminal with ``do script``: an applet launched by Finder has no Automation
    grant for Terminal, so ``do script`` fails silently and the window never appears. The
    ``open -a Terminal`` route needs no permission at all.
    """
    return (
        "on run\n"
        f'\tdo shell script "open -a Terminal " & quoted form of "{command_path}"\n'
        "end run\n"
    )


def install_app_bundle(destination: str | Path | None = None, cwd: str | Path | None = None,
                       env: dict[str, str] | None = None, dry_run: bool = False) -> Path:
    """Compile ``Hermes.app`` into ``~/Applications`` (or ``destination``). Returns its path.

    The bundle embeds the absolute TUI command and working directory, so re-running this is
    how you re-point it after moving a checkout.
    """
    target = Path(destination) if destination else Path.home() / "Applications" / "Hermes.app"
    command_path = target / "Contents" / "Resources" / "hermes-launch.command"
    script = launch_script(tui_command(), cwd=cwd or os.getcwd(), env=env)
    source = app_bundle_source(command_path)
    if dry_run:
        print(f"osacompile -o {target} <<'APPLESCRIPT'\n{source}APPLESCRIPT")
        print(f"--- {command_path}\n{script}", end="")
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as scratch:
        source_file = Path(scratch) / "hermes.applescript"
        source_file.write_text(source, encoding="utf-8")
        if target.exists():
            shutil.rmtree(target)
        result = subprocess.run(["osacompile", "-o", str(target), str(source_file)],
                                capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(f"osacompile failed: {result.stderr.strip() or 'unknown error'}")
    command_path.parent.mkdir(parents=True, exist_ok=True)
    command_path.write_text(script, encoding="utf-8")
    command_path.chmod(0o755)
    return target


def launch(argv: Sequence[str] | None = None, cwd: str | Path | None = None,
           env: dict[str, str] | None = None, dry_run: bool = False) -> int:
    """Open the TUI in a terminal window. Returns a process exit code."""
    command = shell_command(argv or tui_command(), cwd=cwd or os.getcwd(), env=env)
    profile, bounds = appearance()
    if dry_run:
        print(command)
        print("---")
        print(applescript(command, "terminal", profile=profile, bounds=bounds))
        return 0
    application, flavour = _terminal_backend()
    script = applescript(command, flavour, profile=profile if flavour == "terminal" else None,
                         bounds=bounds)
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
    if getattr(args, "install_app", False):
        try:
            path = install_app_bundle(cwd=os.getcwd(), env=env or None, dry_run=dry_run)
        except (RuntimeError, OSError) as exc:
            sys.stderr.write(f"Could not create the application bundle: {exc}\n"
                             "The terminal launcher still works: hermes desktop\n")
            return 1
        print(f"Created {path} — double-click it to open Hermes (no Electron).")
        return 0
    return launch(argv=tui_command(), cwd=os.getcwd(), env=env or None, dry_run=dry_run)
