# obs selftest: everything that starts another program, against fake binaries first in PATH.
import os, stat
from pathlib import Path

import actions as A
import core as C
import system as S
from selftest_util import sandbox, write


def eq(got, want): assert got == want, f"got {got!r}, want {want!r}"
def raises(fn, text):
    try: fn()
    except C.Err as e: assert text in str(e), f"{e!s} lacks {text!r}"
    else: raise AssertionError(f"no Err containing {text!r}")


def fake(root, name, body, where="bin"):
    f = write(root / where / name, f"#!/bin/sh\necho \"{name} $*\" >> \"$OBS_LOG\"\n{body}\n", 0o755)
    return f


class Fakes:
    def __init__(self, root):
        self.root, self.log = root, root / "calls.log"
        self.old = {k: os.environ.get(k) for k in ("PATH", "OBS_LOG")}
        os.environ.update(PATH=f"{root / 'bin'}:/usr/bin:/bin", OBS_LOG=str(self.log))
        (root / "bin").mkdir(exist_ok=True)

    def calls(self): return self.log.read_text().splitlines() if self.log.exists() else []

    def close(self):
        for k, v in self.old.items():
            if v is None: os.environ.pop(k, None)
            else: os.environ[k] = v


def with_fakes(fn):
    def run():
        with sandbox() as root:
            fk = Fakes(root)
            try: fn(root, fk)
            finally: fk.close()
    run.__name__ = fn.__name__
    return run


@with_fakes
def t_reveal_prefers_the_file_manager_dbus_call(root, fk):
    fake(root, "gdbus", "exit 0")
    fake(root, "xdg-open", "exit 0")
    S.reveal(root / "a b.md")
    eq(len(fk.calls()), 1)
    assert "org.freedesktop.FileManager1.ShowItems" in fk.calls()[0] and "file://" in fk.calls()[0] and "a%20b.md" in fk.calls()[0], fk.calls()


@with_fakes
def t_reveal_falls_back_to_opening_the_folder(root, fk):
    fake(root, "gdbus", "echo no >&2; exit 1")
    fake(root, "xdg-open", "exit 0")
    S.reveal(root / "sub/a.md")
    eq(fk.calls()[-1], f"xdg-open {root / 'sub'}")


@with_fakes
def t_trash_success_and_failure(root, fk):
    fake(root, "gio", "exit 0")
    S.trash(root / "a.md")
    eq(fk.calls(), [f"gio trash -- {root / 'a.md'}"])
    fake(root, "gio", "echo 'cannot trash' >&2; exit 1")
    raises(lambda: S.trash(root / "a.md"), "cannot trash")


@with_fakes
def t_default_app_name(root, fk):
    fake(root, "xdg-mime", "exit 0")
    eq(S.default_app_name(refresh=True), None)
    fake(root, "xdg-mime", "echo obsidian.desktop")
    write(root / "data/applications/obsidian.desktop", "[Desktop Entry]\nName=Obsidian\nName[it]=Obsidiano\nExec=obsidian\n")
    eq(S.default_app_name(refresh=True), "Obsidian")
    fake(root, "xdg-mime", "echo missing.desktop")
    eq(S.default_app_name(refresh=True), None)


@with_fakes
def t_edit_starts_nvim_in_ghostty_in_the_vault(root, fk):
    fake(root, "ghostty", "exit 0")
    real = S.shutil.which
    S.shutil.which = lambda tool: None if tool == "nvim" else real(tool)
    try: raises(lambda: S.edit("/vaults/v", "/vaults/v/a.md"), "nvim is not available")
    finally: S.shutil.which = real
    fake(root, "nvim", "exit 0")
    S.edit("/vaults/v", "/vaults/v/a.md")
    for _ in range(50):
        if fk.calls(): break
        import time; time.sleep(0.05)
    eq(fk.calls(), ["ghostty --working-directory=/vaults/v -e nvim -- /vaults/v/a.md"])


@with_fakes
def t_copy_text_feeds_wl_copy_on_stdin(root, fk):
    fake(root, "wl-copy", 'cat > "$OBS_LOG.in"')
    S.copy_text("héllo\nworld")
    eq(Path(str(fk.log) + ".in").read_text(), "héllo\nworld")


CLI = '''case "$*" in
  *layoutReady*) echo zunder-layout-ready ;;
  *setSelection*) echo zunder-selected ;;
esac'''


@with_fakes
def t_open_match_runs_the_cli_sequence(root, fk):
    S.RECHECK_DELAY = 0.0
    fake(root, "xdg-open", "exit 0")
    fake(root, "obsidian", CLI, where="home/.local/bin")
    vault = {"name": "My Vault", "path": "/vaults/v"}
    eq(S.open_match(vault, "Notes/a.md", 3, 17, 3, 23), ("ok", ""))
    calls = fk.calls()
    eq(calls[0], "xdg-open " + A.open_path("/vaults/v/Notes/a.md"))
    eq([c.split(" ")[:4] for c in calls[1:3]], [["obsidian", "vault=My", "Vault", "open"], ["obsidian", "vault=My", "Vault", "eval"]])
    assert "layoutReady" in calls[2] and "open path=Notes/a.md" in calls[3], calls
    sel = [c for c in calls if "setSelection" in c]
    assert sel and "{line:2,ch:16},{line:2,ch:22}" in sel[0] and '"Notes/a.md"' in sel[0], sel


@with_fakes
def t_open_match_without_the_cli_still_opens_the_note(root, fk):
    fake(root, "xdg-open", "exit 0")
    status, why = S.open_match({"name": "v", "path": "/vaults/v"}, "a.md", 1, 1, 1, 2)
    eq(status, "no-cli")
    assert "Command line interface" in why
    eq(len(fk.calls()), 1)


@with_fakes
def t_open_match_stops_on_a_permanent_cli_error(root, fk):
    fake(root, "xdg-open", "exit 0")
    fake(root, "obsidian", "echo 'Command line interface is not enabled' >&2; exit 1", where="home/.local/bin")
    status, why = S.open_match({"name": "v", "path": "/vaults/v"}, "a.md", 1, 1, 1, 2)
    eq(status, "failed")
    assert "not enabled" in why
    eq(len([c for c in fk.calls() if c.startswith("obsidian")]), 1)


@with_fakes
def t_open_match_gives_up_after_the_deadline(root, fk):
    S.RECHECK_DELAY, S.TOTAL_TIMEOUT = 0.0, 0.4
    fake(root, "xdg-open", "exit 0")
    fake(root, "obsidian", "echo waiting", where="home/.local/bin")
    status, why = S.open_match({"name": "v", "path": "/vaults/v"}, "a.md", 1, 1, 1, 2)
    eq(status, "failed")
    assert "did not become ready" in why, why
