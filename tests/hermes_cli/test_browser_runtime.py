"""Browser resolution uses installed PM facts and config without provisioning a browser."""

import os
import subprocess

import pytest

import pm
from hermes_cli import browser_runtime
from pm import paths


def _fake_pm_chromium(store):
    lock = pm.Lockfile(paths.lockfile_path())
    target = pm.current_target()
    package = pm.get_package("chromium")
    version = lock.version("chromium")
    assert version is not None
    entry = store / package.store_entry(version, target)
    binary = entry / "browser" / ("chrome.exe" if target.startswith("win32") else "chrome")
    binary.parent.mkdir(parents=True)
    binary.write_bytes(b"browser-fixture")
    binary.chmod(0o755)
    facts = pm.Facts(store / "facts.json")
    facts.record(
        "chromium", version, entry.name, {"PLAYWRIGHT_BROWSERS_PATH": str(store)}, store,
        target=target, artifacts=[a["sha256"] for a in lock.artifacts("chromium", target)],
    )
    return binary, facts


@pytest.fixture
def homes(tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("HERMES_RUNTIME_DIR", str(tmp_path / "tools"))
    (tmp_path / "home").mkdir()
    monkeypatch.setattr(browser_runtime, "BAKED_EXECUTABLE_FILE", tmp_path / "etc" / "chromium-executable-path")
    return tmp_path


@pytest.fixture(autouse=True)
def modern_macos(monkeypatch):
    """Default the suite to a macOS whose staged Chrome runs.

    These tests run on the maintainer's Catalina box as well as on CI, so pin the platform
    question instead of inheriting it: the pre-Big-Sur policy has its own tests below.
    """
    monkeypatch.setattr(browser_runtime, "pre_big_sur_macos", lambda: False)
    browser_runtime._runnable_cache.clear()
    return None



def _write_config(home, text):
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.yaml").write_text(text, encoding="utf-8")


def test_chromium_resolves_installed_binary_without_mutation(homes):
    binary, facts = _fake_pm_chromium(homes / "tools")
    before = facts.path.read_bytes()
    environment = dict(os.environ)

    assert browser_runtime.chromium_executable() == str(binary)
    assert facts.path.read_bytes() == before
    assert dict(os.environ) == environment


def test_configured_executable_wins_without_installing(homes, monkeypatch):
    override = homes / "external browser"
    _write_config(homes / "home", f"browser:\n  executable_path: '{override}'\n")

    def forbidden(*args, **kwargs):
        pytest.fail("browser resolution must not provision or activate packages")

    monkeypatch.setattr(pm, "ensure", forbidden)
    monkeypatch.setattr(pm, "activate", forbidden)
    with monkeypatch.context() as scoped:
        scoped.setattr(pm, "installed_package", forbidden)
        assert browser_runtime.chromium_executable() == str(override)
    # allow_override=False asks for pm's own build only.
    assert browser_runtime.chromium_executable(allow_override=False) is None
    assert not (homes / "tools").exists()


def test_agent_browser_env_is_not_an_override(homes, monkeypatch):
    monkeypatch.setenv("AGENT_BROWSER_EXECUTABLE_PATH", str(homes / "legacy"))
    assert browser_runtime.chromium_executable() is None


def test_override_is_read_from_the_active_profile(homes):
    from hermes_constants import reset_hermes_home_override, set_hermes_home_override

    a, b = homes / "a", homes / "b"
    _write_config(a, "browser:\n  executable_path: /opt/a/chrome\n")
    _write_config(b, "browser:\n  executable_path: ''\n")
    for home, expected in ((a, "/opt/a/chrome"), (b, None), (a, "/opt/a/chrome")):
        token = set_hermes_home_override(home)
        try:
            assert browser_runtime.chromium_executable() == expected
        finally:
            reset_hermes_home_override(token)


@pytest.mark.platforms("posix")
def test_baked_docker_path_after_pm(homes):
    baked_binary = homes / "opt" / "chrome"
    baked_binary.parent.mkdir()
    baked_binary.write_bytes(b"x")
    browser_runtime.BAKED_EXECUTABLE_FILE.parent.mkdir()
    browser_runtime.BAKED_EXECUTABLE_FILE.write_text(f"{baked_binary}\n", encoding="utf-8")
    assert browser_runtime.chromium_executable() == str(baked_binary)

    binary, _ = _fake_pm_chromium(homes / "tools")
    assert browser_runtime.chromium_executable() == str(binary)


@pytest.mark.platforms("windows")
def test_windows_ignores_a_baked_path_file(homes):
    """No image bakes one on Windows, and any account may create ``<drive>:\\etc\\hermes``."""
    baked_binary = homes / "opt" / "chrome.exe"
    baked_binary.parent.mkdir()
    baked_binary.write_bytes(b"x")
    browser_runtime.BAKED_EXECUTABLE_FILE.parent.mkdir()
    browser_runtime.BAKED_EXECUTABLE_FILE.write_text(f"{baked_binary}\n", encoding="utf-8")
    assert browser_runtime.chromium_executable() is None
    assert browser_runtime.baked_marker_present() is False
    assert browser_runtime.chromium_missing_hint() == "Chromium is not installed: run `hermes pm install chromium`."


@pytest.mark.platforms("posix")
def test_baked_path_to_a_missing_binary_is_ignored_and_hinted(homes):
    browser_runtime.BAKED_EXECUTABLE_FILE.parent.mkdir()
    browser_runtime.BAKED_EXECUTABLE_FILE.write_text(str(homes / "gone"), encoding="utf-8")
    assert browser_runtime.chromium_executable() is None
    assert "pull the current Hermes image" in browser_runtime.chromium_missing_hint()


@pytest.mark.platforms("posix")
def test_system_chromium_only_where_pm_builds_none(homes, monkeypatch):
    bindir = homes / "bin"
    bindir.mkdir()
    exe = bindir / "chromium-browser"
    exe.write_text("#!/bin/sh\n", encoding="utf-8")
    exe.chmod(0o755)
    monkeypatch.setenv("PATH", str(bindir))
    # A target pm builds Chromium for: a system chromium on PATH is not picked up.
    monkeypatch.setattr(pm, "current_target", lambda: "linux-x64")
    assert browser_runtime.chromium_executable() is None
    assert browser_runtime.chromium_missing_hint() == "Chromium is not installed: run `hermes pm install chromium`."
    # Termux (linux-arm64-bionic): pm builds no Chromium, the system one is used.
    monkeypatch.setattr(pm, "current_target", lambda: "linux-arm64-bionic")
    assert browser_runtime.chromium_executable() == str(exe)


def test_termux_hint_never_mentions_npm(homes, monkeypatch):
    from hermes_platform.host import runtime

    monkeypatch.setattr(runtime, "is_termux", lambda: True)
    hint = browser_runtime.chromium_missing_hint()
    assert "pkg install" in hint and "npm" not in hint and "npx" not in hint


# --- macOS below Big Sur: the staged Chrome-for-Testing build cannot launch -------------

def _fake_app(tmp_path, name, executable):
    app = tmp_path / "Applications" / f"{name}.app"
    macos = app / "Contents" / "MacOS"
    macos.mkdir(parents=True)
    (app / "Contents" / "Info.plist").write_bytes(
        b'<?xml version="1.0" encoding="UTF-8"?>\n'
        b'<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
        b'<plist version="1.0"><dict><key>CFBundleExecutable</key><string>'
        + executable.encode() + b"</string></dict></plist>\n"
    )
    binary = macos / executable
    binary.write_text("#!/bin/sh\n", encoding="utf-8")
    binary.chmod(0o755)
    return binary


def test_app_bundle_executable_reads_cf_bundle_executable(tmp_path):
    binary = _fake_app(tmp_path, "Google Chrome", "Google Chrome")
    # A decoy file with a different name must not be mistaken for the bundle's executable.
    (binary.parent / "helper").write_text("", encoding="utf-8")

    assert browser_runtime._app_bundle_executable(binary.parents[2]) == binary


def test_macos_app_browsers_is_empty_above_the_floor(tmp_path, monkeypatch):
    monkeypatch.setattr(browser_runtime, "pre_big_sur_macos", lambda: False)
    assert browser_runtime.macos_app_browsers() == []


def test_old_macos_skips_a_staged_build_that_cannot_launch(homes, monkeypatch):
    binary, _ = _fake_pm_chromium(homes / "tools")
    app_browser = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    monkeypatch.setattr(browser_runtime, "pre_big_sur_macos", lambda: True)
    monkeypatch.setattr(browser_runtime, "_binary_runs", lambda path: path == app_browser)
    monkeypatch.setattr(browser_runtime, "macos_app_browsers", lambda: [app_browser])

    assert str(binary) != app_browser
    assert browser_runtime.chromium_executable() == app_browser


def test_old_macos_keeps_a_staged_build_that_does_launch(homes, monkeypatch):
    binary, _ = _fake_pm_chromium(homes / "tools")
    monkeypatch.setattr(browser_runtime, "pre_big_sur_macos", lambda: True)
    monkeypatch.setattr(browser_runtime, "_binary_runs", lambda path: True)
    monkeypatch.setattr(browser_runtime, "macos_app_browsers", lambda: ["/Applications/Brave Browser.app/Contents/MacOS/Brave Browser"])

    assert browser_runtime.chromium_executable() == str(binary)


def test_old_macos_falls_back_to_the_staged_path_when_nothing_runs(homes, monkeypatch):
    """A present-but-broken staged binary is still reported: the launcher's failure names a real path."""
    binary, _ = _fake_pm_chromium(homes / "tools")
    monkeypatch.setattr(browser_runtime, "pre_big_sur_macos", lambda: True)
    monkeypatch.setattr(browser_runtime, "_binary_runs", lambda path: False)
    monkeypatch.setattr(browser_runtime, "macos_app_browsers", lambda: [])

    assert browser_runtime.chromium_executable() == str(binary)


def test_old_macos_hint_names_the_floor_and_the_way_out(homes, monkeypatch):
    from hermes_platform.host import runtime

    monkeypatch.setattr(browser_runtime, "pre_big_sur_macos", lambda: True)
    monkeypatch.setattr(runtime, "is_termux", lambda: False)
    hint = browser_runtime.chromium_missing_hint()

    assert "macOS 11" in hint
    assert "Google Chrome" in hint and "browser.executable_path" in hint
    # The generic advice is exactly what cannot work here.
    assert "run `hermes pm install chromium`" not in hint


def test_binary_runs_probes_and_caches_by_mtime(tmp_path, monkeypatch):
    calls = []

    class Done:
        returncode = 0

    def fake_run(argv, **kwargs):
        calls.append(argv)
        return Done()

    binary = tmp_path / "chrome"
    binary.write_text("", encoding="utf-8")
    monkeypatch.setattr(browser_runtime.subprocess, "run", fake_run)

    assert browser_runtime._binary_runs(str(binary)) is True
    assert browser_runtime._binary_runs(str(binary)) is True
    assert calls == [[str(binary), "--version"]]

    binary.write_text("changed", encoding="utf-8")  # a new mtime invalidates the cached verdict
    os.utime(binary, (0, 0))
    assert browser_runtime._binary_runs(str(binary)) is True
    assert len(calls) == 2


def test_binary_runs_is_false_when_the_binary_is_gone(tmp_path):
    assert browser_runtime._binary_runs(str(tmp_path / "absent")) is False



def test_binary_runs_treats_a_hang_as_not_runnable(tmp_path, monkeypatch):
    """A binary that never answers --version must cost one timeout, not a hung launch."""
    binary = tmp_path / "chrome"
    binary.write_text("", encoding="utf-8")

    def hang(argv, **kwargs):
        assert kwargs.get("timeout"), "the probe must bound its own runtime"
        raise subprocess.TimeoutExpired(cmd=argv, timeout=kwargs["timeout"])

    monkeypatch.setattr(browser_runtime.subprocess, "run", hang)

    assert browser_runtime._binary_runs(str(binary)) is False
    assert browser_runtime._runnable_cache[(str(binary), os.stat(binary).st_mtime)] is False


def test_binary_runs_treats_a_non_executable_file_as_not_runnable(tmp_path, monkeypatch):
    binary = tmp_path / "chrome"
    binary.write_text("#!/bin/sh\n", encoding="utf-8")
    binary.chmod(0o644)

    def deny(argv, **kwargs):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(browser_runtime.subprocess, "run", deny)

    assert browser_runtime._binary_runs(str(binary)) is False
