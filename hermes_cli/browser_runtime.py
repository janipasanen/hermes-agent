"""Read-only full-Chromium selection shared by browser launchers.

Nothing here installs, downloads or starts anything: a caller that may provision (the launcher's
one-shot ``pm.ensure("chromium")``) does so itself and then asks again.
"""

from __future__ import annotations

import os
import platform
import subprocess
import sys
from pathlib import Path

import pm
from hermes_cli.image_provenance import reads_image_markers
from hermes_platform.host.facts import os_family

# Written by the Docker image build with the pm Chromium binary it staged. The binary's path differs
# per architecture, so the build resolves it
# once; it also survives a volume over the runtime dir that hides pm's facts.
BAKED_EXECUTABLE_FILE = Path("/etc/hermes/chromium-executable-path")

# Distribution command names for a system Chromium, used only where pm builds none for this target
# (Termux: `pkg install chromium` from x11-repo).
_SYSTEM_CHROMIUM_COMMANDS = ("chromium", "chromium-browser")

# Chrome for Testing — the build `pm install chromium` stages and the Docker image bakes — has
# required macOS 11 since milestone 131, and Playwright's mirror builds carry the same floor. On a
# macOS below this one the staged binary is present and unusable: it dies in dyld with
# "Library not loaded: .../AVFAudio.framework" before CDP ever listens. So a resolved path there is
# worse than no path, and the host's own browser application is what can actually run.
_MACOS_CHROME_FLOOR_MAJOR = 11

# Installed browser applications a pre-Big-Sur macOS can still run (Chrome 128 is the last build
# that supports Catalina), in preference order.
_MACOS_BROWSER_APPS = (
    "Google Chrome",
    "Chromium",
    "Microsoft Edge",
    "Brave Browser",
    "Vivaldi",
    "Google Chrome for Testing",
)

_PROBE_TIMEOUT_S = 8.0
_runnable_cache: dict[tuple[str, float], bool] = {}


def _macos_major_version() -> int | None:
    """The running macOS major version, or ``None`` off macOS."""
    if sys.platform != "darwin":
        return None
    try:
        release = platform.mac_ver()[0]
    except (OSError, ValueError):  # pragma: no cover - platform probing is total in practice
        return None
    try:
        return int(release.split(".")[0]) if release else None
    except ValueError:
        return None


def pre_big_sur_macos() -> bool:
    """True on a macOS older than 11 (Catalina and below), where Chrome for Testing cannot run."""
    major = _macos_major_version()
    return major is not None and major < _MACOS_CHROME_FLOOR_MAJOR


def _binary_runs(binary: str) -> bool:
    """Whether ``binary --version`` succeeds on this host (cached per path + mtime)."""
    try:
        stamp = os.stat(binary).st_mtime
    except OSError:
        return False
    key = (binary, stamp)
    if key in _runnable_cache:
        return _runnable_cache[key]
    try:
        done = subprocess.run(
            [binary, "--version"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=_PROBE_TIMEOUT_S,
        )
        runs = done.returncode == 0
    except (OSError, subprocess.SubprocessError):
        runs = False
    _runnable_cache[key] = runs
    return runs


def _app_bundle_executable(app: Path) -> Path | None:
    """``Foo.app``'s main executable: ``CFBundleExecutable`` when readable, else the only file."""
    macos = app / "Contents" / "MacOS"
    if not app.is_dir() or not macos.is_dir():
        return None
    name: str | None = None
    try:
        import plistlib

        info = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
        declared = info.get("CFBundleExecutable")
        name = declared if isinstance(declared, str) else None
    except (OSError, ValueError):
        name = None
    if name and (macos / name).is_file():
        return macos / name
    candidates = sorted(p for p in macos.iterdir() if p.is_file())
    return candidates[0] if candidates else None


def macos_app_browsers() -> list[str]:
    """Executables of installed browser applications this host could launch, in preference order.

    Empty off macOS and on every host whose staged Chrome runs, so the caller stays on pm's build.
    """
    if not pre_big_sur_macos():
        return []
    roots = (Path("/Applications"), Path.home() / "Applications")
    found: list[str] = []
    for name in _MACOS_BROWSER_APPS:
        for root in roots:
            executable = _app_bundle_executable(root / f"{name}.app")
            if executable is not None and _binary_runs(str(executable)):
                found.append(str(executable))
    return found



def _configured_executable() -> str | None:
    """``browser.executable_path`` from the active profile's config (managed overlay applied)."""
    from hermes_cli.config import cfg_get, load_config_readonly

    value = cfg_get(load_config_readonly(), "browser", "executable_path", default="")
    value = os.path.expanduser(value.strip()) if isinstance(value, str) else ""
    return value or None


def _pm_executable() -> str | None:
    installed = pm.installed_package("chromium")
    return str(installed.binary) if installed and installed.binary is not None else None


def baked_marker_present() -> bool:
    """The Docker image's baked-path file is here (never on Windows: see ``reads_image_markers``)."""
    return reads_image_markers(os_family()) and BAKED_EXECUTABLE_FILE.exists()


def _baked_executable() -> str | None:
    if not reads_image_markers(os_family()):
        return None
    try:
        value = BAKED_EXECUTABLE_FILE.read_text(encoding="utf-8-sig").strip()
    except OSError:  # not a Hermes Docker image: nothing baked
        return None
    return value if value and os.path.isfile(value) else None


def _pm_has_no_chromium() -> bool:
    """pm publishes no Chromium for this target (Termux/Android, musl)."""
    return pm.get_package("chromium").missing_reason(pm.current_target()) is not None


def _system_executable() -> str | None:
    from hermes_platform.resolver import locate_command

    for name in _SYSTEM_CHROMIUM_COMMANDS:
        found = locate_command(name).command
        if found:
            return found[0]
    return None


def chromium_executable(*, allow_override: bool = True) -> str | None:
    """The full Chromium a browser launcher should run, or ``None`` when none is available.

    Order: ``browser.executable_path`` (skipped with ``allow_override=False``, for callers that need
    pm's own build) -> pm's installed ``chromium`` -> the Docker image's baked path -> a system
    ``chromium`` / ``chromium-browser`` on PATH, only on targets pm builds no Chromium for (Termux).

    On a macOS older than 11 the staged Chrome-for-Testing build cannot launch at all, so there the
    order becomes: a staged binary that proves it runs -> an installed browser application the host
    can actually run (``/Applications/Google Chrome.app`` and friends) -> whatever else is left.
    """
    if allow_override and (override := _configured_executable()):
        return override
    staged = _pm_executable() or _baked_executable()
    if pre_big_sur_macos():
        if staged is not None and _binary_runs(staged):
            return staged
        if app := macos_app_browsers():
            return app[0]
    if staged is not None:
        return staged
    return _system_executable() if _pm_has_no_chromium() else None


def chromium_missing_hint() -> str:
    """One actionable line for "no Chromium" on this machine. Never suggests npm."""
    from hermes_platform.host.runtime import is_termux

    if pinned := _configured_executable():  # the pin wins over every other source, so name it
        return (f"browser.executable_path is set to {pinned}, which is not a browser on this machine: fix the "
                "path, or clear it to use Hermes's Chromium.")
    if is_termux():
        return ("No Chromium found: pm builds none for Termux. Install one with "
                "`pkg install x11-repo && pkg install chromium`, or set browser.executable_path.")
    if pre_big_sur_macos():
        return (f"No browser found for macOS {platform.mac_ver()[0] or '10.x'}: Chrome for Testing needs macOS 11 "
                "or newer, so `hermes pm install chromium` stages a binary this host cannot launch. Install "
                "Google Chrome (or Chromium/Edge/Brave) in /Applications, or set browser.executable_path.")
    if baked_marker_present():
        return ("The image's Chromium is missing: pull the current Hermes image and recreate the "
                "container (a volume mounted over the image's tool store hides it).")
    if _pm_has_no_chromium():
        return ("No Chromium found: pm builds none for this platform. Install your distribution's "
                "chromium package, or set browser.executable_path.")
    return "Chromium is not installed: run `hermes pm install chromium`."

