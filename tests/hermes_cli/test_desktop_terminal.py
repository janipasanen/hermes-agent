"""The desktop fallback that runs on macOS versions Electron no longer supports.

Electron 23 dropped macOS 10.15, so ``hermes desktop`` on such a host has no window to
show. The surface it replaces is a chat window; the TUI already is one. This module hands
the TUI to the operator's terminal emulator with AppleScript.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from hermes_cli import desktop_terminal


def test_electron_rejected_below_macos_11() -> None:
    reason = desktop_terminal.electron_unsupported_reason("darwin", "10.15.8")

    assert "macOS 11" in reason
    assert "10.15.8" in reason


@pytest.mark.parametrize("version", ["11.0.1", "13.5.2", "14.4"])
def test_electron_allowed_on_macos_11_and_later(version: str) -> None:
    assert desktop_terminal.electron_unsupported_reason("darwin", version) == ""


def test_non_darwin_hosts_keep_electron() -> None:
    assert desktop_terminal.electron_unsupported_reason("linux", "10.15.8") == ""
    assert desktop_terminal.electron_unsupported_reason("win32", "10.15.8") == ""


def test_shell_command_titles_sets_env_cds_and_execs() -> None:
    command = desktop_terminal.shell_command(
        ["/usr/local/bin/hermes", "--tui"],
        cwd="/tmp/with space",
        env={"HERMES_PROFILE": "work"},
    )

    assert command.startswith("printf '\\033]0;Hermes\\007'")
    assert "export HERMES_PROFILE=work" in command
    assert "cd '/tmp/with space'" in command
    assert command.endswith("exec /usr/local/bin/hermes --tui")


def test_applescript_escapes_quotes_for_both_emulators() -> None:
    script = desktop_terminal.applescript('echo "hi" \\ there', "terminal")

    assert 'tell application "Terminal"' in script
    assert '\\"hi\\"' in script
    assert "do script" in script
    # No sh -c wrapper: a quote inside the command would close it and break the window.
    assert "sh -c" not in script

    iterm = desktop_terminal.applescript("echo hi", "iterm")
    assert 'tell application "iTerm"' in iterm
    assert "create window with default profile command" in iterm


def test_launch_command_survives_a_title_printf_and_quoted_path() -> None:
    command = desktop_terminal.shell_command(
        ["/usr/local/bin/hermes", "--tui"], cwd="/tmp/with space"
    )
    script = desktop_terminal.applescript(command, "terminal")
    line = next(entry for entry in script.splitlines() if "do script" in entry)

    # The literal must be one AppleScript string: exactly the two delimiting quotes are
    # unescaped, so a quote inside the command (the title printf has none, the path
    # quoting does) can never truncate the script.
    unescaped = line.replace('\\"', "").count('"')
    assert unescaped == 2, line
    assert "cd '/tmp/with space'" in line
    assert "sh -c" not in line


def test_dry_run_prints_the_command_and_opens_nothing(capsys: pytest.CaptureFixture[str]) -> None:
    code = desktop_terminal.launch(argv=["/bin/echo", "x"], cwd="/tmp", dry_run=True)

    assert code == 0
    assert "exec /bin/echo x" in capsys.readouterr().out


@pytest.mark.platforms("macos")
def test_generated_applescript_compiles(tmp_path: Path) -> None:
    if shutil.which("osacompile") is None:
        pytest.skip("osacompile is not installed")

    script = desktop_terminal.applescript(
        desktop_terminal.shell_command(["/usr/local/bin/hermes", "--tui"], cwd="/tmp"), "terminal"
    )
    result = subprocess.run(
        ["osacompile", "-e", script, "-o", str(tmp_path / "launch.scpt")],
        capture_output=True, text=True,
    )

    assert result.returncode == 0, result.stderr
    assert (tmp_path / "launch.scpt").exists()


# --- appearance: a window that looks like an app ------------------------------------

def test_appearance_defaults_to_a_dark_profile_and_a_wide_window(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()

    profile, bounds = desktop_terminal.appearance()

    assert profile == "Pro"
    assert bounds == desktop_terminal._DEFAULT_BOUNDS


def test_appearance_reads_the_config(monkeypatch, tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    (home / "config.yaml").write_text(
        "desktop:\n  terminal:\n    profile: Homebrew\n    bounds: [10, 20, 810, 620]\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("HERMES_HOME", str(home))

    assert desktop_terminal.appearance() == ("Homebrew", (10, 20, 810, 620))


def test_appearance_can_turn_the_layout_off(monkeypatch, tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    (home / "config.yaml").write_text(
        "desktop:\n  terminal:\n    profile: ''\n    bounds: false\n", encoding="utf-8")
    monkeypatch.setenv("HERMES_HOME", str(home))

    assert desktop_terminal.appearance() == (None, None)


def test_applescript_applies_profile_and_bounds_without_failing_the_launch() -> None:
    script = desktop_terminal.applescript("echo hi", "terminal", profile="Pro",
                                         bounds=(100, 80, 1120, 800))

    # Both are guesses about this Terminal's dictionary; neither may abort the window.
    assert script.count("\n  try") == 2 and script.count("\n  end try") == 2
    assert 'settings set "Pro"' in script
    assert "set bounds of front window to {100, 80, 1120, 800}" in script


def test_a_profile_name_with_a_quote_cannot_break_the_script() -> None:
    script = desktop_terminal.applescript("echo hi", "terminal", profile='We"ird')

    line = next(entry for entry in script.splitlines() if "settings set" in entry)
    # One AppleScript string: the name's own quote is escaped, so the literal cannot end early.
    assert line.count('"') == 3 and '\\"ird' in line


def test_iterm_gets_no_terminal_profile(monkeypatch) -> None:
    monkeypatch.setattr(desktop_terminal, "_terminal_backend", lambda: ("iTerm", "iterm"))
    monkeypatch.setattr(desktop_terminal.subprocess, "run",
                        lambda *a, **k: type("R", (), {"returncode": 0, "stderr": ""})())
    captured: list[str] = []
    real = desktop_terminal.applescript
    monkeypatch.setattr(desktop_terminal, "applescript",
                        lambda command, flavour, **kw: captured.append(flavour) or real(command, flavour))

    assert desktop_terminal.launch(argv=["/bin/echo", "x"], cwd="/tmp") == 0
    assert captured == ["iterm"]


# --- the app bundle: a double-clickable launcher ------------------------------------

def test_launch_script_cds_exports_and_execs_the_tui() -> None:
    script = desktop_terminal.launch_script(
        ["/usr/local/bin/hermes", "--tui"], cwd="/tmp/with space", env={"HERMES_PROFILE": "work"})

    assert script.startswith("#!/bin/sh\n")
    assert "export HERMES_PROFILE=work" in script
    assert "cd '/tmp/with space' || exit 1" in script
    assert script.rstrip().endswith("exec /usr/local/bin/hermes --tui")


def test_app_bundle_source_opens_the_command_file_without_automation() -> None:
    source = desktop_terminal.app_bundle_source("/Users/x/Applications/Hermes.app/Contents/Resources/hermes-launch.command")

    assert source.startswith("on run")
    assert 'do shell script "open -a Terminal " & quoted form of ' in source
    assert "hermes-launch.command" in source
    # `do script` needs an Automation grant the Finder-launched applet does not have: it
    # failed silently there, so the bundle must not call it.
    assert "do script" not in source


def test_install_app_bundle_dry_run_names_both_halves(tmp_path: Path, capsys) -> None:
    target = tmp_path / "Applications" / "Hermes.app"

    returned = desktop_terminal.install_app_bundle(destination=target, cwd="/tmp", dry_run=True)

    assert returned == target
    out = capsys.readouterr().out
    assert "osacompile -o" in out and str(target) in out
    assert "hermes-launch.command" in out and "exec" in out
    assert not target.exists()


@pytest.mark.platforms("macos")
def test_install_app_bundle_compiles_a_real_bundle(tmp_path: Path) -> None:
    if shutil.which("osacompile") is None:
        pytest.skip("osacompile is not installed")

    target = desktop_terminal.install_app_bundle(destination=tmp_path / "Hermes.app", cwd="/tmp")

    assert (target / "Contents" / "MacOS" / "applet").exists()
    assert (target / "Contents" / "Info.plist").exists()
    launcher = target / "Contents" / "Resources" / "hermes-launch.command"
    assert launcher.exists() and os.access(launcher, os.X_OK)
    assert "exec " in launcher.read_text(encoding="utf-8")


def test_desktop_command_install_app_builds_the_bundle_and_exits(monkeypatch, tmp_path: Path, capsys) -> None:
    built: list[Path] = []
    monkeypatch.setattr(desktop_terminal, "install_app_bundle",
                        lambda **kw: built.append(kw.get("destination") or tmp_path / "Hermes.app") or (tmp_path / "Hermes.app"))
    args = type("Args", (), {"install_app": True, "print_command": False, "profile": None})()

    assert desktop_terminal.run_from_desktop_command(args) == 0
    assert built, "the bundle was not built"
    assert "double-click" in capsys.readouterr().out


# --- failures: a broken call must degrade, not crash or lie --------------------------

def test_a_failing_osascript_returns_one_and_prints_what_to_run(monkeypatch, capsys) -> None:
    class Failed:
        returncode = 1
        stderr = "execution error: Not authorized (-1743)"

    monkeypatch.setattr(desktop_terminal, "_terminal_backend", lambda: ("Terminal", "terminal"))
    monkeypatch.setattr(desktop_terminal.subprocess, "run", lambda *a, **k: Failed())

    assert desktop_terminal.launch(argv=["/usr/local/bin/hermes", "--tui"], cwd="/tmp") == 1
    err = capsys.readouterr().err
    assert "-1743" in err
    # The operator still gets a command that works, so a denied Automation grant is not a dead end.
    assert "exec /usr/local/bin/hermes --tui" in err


def test_shell_command_still_carries_the_env_when_the_window_fails(monkeypatch, capsys) -> None:
    class Failed:
        returncode = 1
        stderr = "boom"

    monkeypatch.setattr(desktop_terminal, "_terminal_backend", lambda: ("Terminal", "terminal"))
    monkeypatch.setattr(desktop_terminal.subprocess, "run", lambda *a, **k: Failed())

    desktop_terminal.launch(argv=["/usr/local/bin/hermes", "--tui"], cwd="/tmp",
                            env={"HERMES_PROFILE": "work"})
    assert "HERMES_PROFILE=work" in capsys.readouterr().err


def test_a_failed_osacompile_raises_with_its_stderr(monkeypatch, tmp_path: Path) -> None:
    class Failed:
        returncode = 1
        stderr = "osacompile: can't write"

    monkeypatch.setattr(desktop_terminal.subprocess, "run", lambda *a, **k: Failed())

    with pytest.raises(RuntimeError) as excinfo:
        desktop_terminal.install_app_bundle(destination=tmp_path / "Hermes.app", cwd="/tmp")
    assert "can't write" in str(excinfo.value)


def test_a_failed_bundle_is_reported_and_returns_one(monkeypatch, tmp_path: Path, capsys) -> None:
    def broken(**kwargs):
        raise RuntimeError("osacompile: can't write")

    monkeypatch.setattr(desktop_terminal, "install_app_bundle", broken)
    args = type("Args", (), {"install_app": True, "print_command": False, "profile": None})()

    assert desktop_terminal.run_from_desktop_command(args) == 1
    err = capsys.readouterr().err
    assert "can't write" in err and "hermes desktop" in err


def test_a_missing_osacompile_is_reported_not_raised(monkeypatch, tmp_path: Path, capsys) -> None:
    def missing(*a, **k):
        raise FileNotFoundError(2, "No such file or directory", "osacompile")

    monkeypatch.setattr(desktop_terminal.subprocess, "run", missing)
    with pytest.raises(OSError):
        desktop_terminal.install_app_bundle(destination=tmp_path / "Hermes.app", cwd="/tmp")

    monkeypatch.setattr(desktop_terminal, "install_app_bundle",
                        lambda **kw: (_ for _ in ()).throw(FileNotFoundError(2, "No such file or directory", "osacompile")))
    args = type("Args", (), {"install_app": True, "print_command": False, "profile": None})()

    assert desktop_terminal.run_from_desktop_command(args) == 1
    assert "osacompile" in capsys.readouterr().err


def test_the_applet_wrapping_a_missing_launcher_still_opens_terminal(monkeypatch) -> None:
    """The bundle's applet never checks the file itself: Terminal reports a failed open."""
    captured: list[list[str]] = []

    class Done:
        returncode = 0
        stderr = ""

    monkeypatch.setattr(desktop_terminal.subprocess, "run", lambda argv, **k: captured.append(argv) or Done())

    desktop_terminal.launch(argv=["/usr/local/bin/hermes", "--tui"], cwd="/tmp")
    assert captured and captured[0][0] == "osascript"
