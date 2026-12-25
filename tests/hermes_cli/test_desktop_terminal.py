"""The desktop fallback that runs on macOS versions Electron no longer supports.

Electron 23 dropped macOS 10.15, so ``hermes desktop`` on such a host has no window to
show. The surface it replaces is a chat window; the TUI already is one. This module hands
the TUI to the operator's terminal emulator with AppleScript.
"""

from __future__ import annotations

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
