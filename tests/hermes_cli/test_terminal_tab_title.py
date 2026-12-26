"""The terminal tab title identifies the directory that launched Hermes."""

import os

from hermes_cli.stdio import set_launch_directory_tab_title


def test_tab_title_uses_current_directory(tmp_path, monkeypatch, capfd):
    monkeypatch.setattr(os, "isatty", lambda fd: True)

    for name in ("Home", "Example project"):
        folder = tmp_path / name
        folder.mkdir()
        monkeypatch.chdir(folder)
        set_launch_directory_tab_title()
        assert capfd.readouterr().out == f"\x1b]1;{name} - hermes\x07"


def test_tab_title_skips_redirected_output(monkeypatch, capfd):
    monkeypatch.setattr(os, "isatty", lambda fd: fd == 0)
    set_launch_directory_tab_title()
    assert capfd.readouterr().out == ""
