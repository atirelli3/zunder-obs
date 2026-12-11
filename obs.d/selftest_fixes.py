# obs selftest: regression tests for the 2026-11-05 reviews (security, silent failures, code) and the mutation survivors.
import contextlib, io, json, os, shlex, stat, time
from pathlib import Path

import actions as A
import core as C
import prefs as P
import router as Rt
import rows as W
import search as S
import textops as X
import system as Sys
import verbs as Vb
import vault as V
import views as Vw
from selftest_cmds import NOTES, World, titles, world
from selftest_system import fake
from selftest_util import Ctx, sandbox, write

DIALOG = 'echo "OK hi"\nwhile read line; do echo "$line" >> "$OBS_LOG.dlg"; case "$line" in CONFIRM) echo OK;; BYE) echo "OK closing"; break;; *) echo OK;; esac; done'


def eq(got, want): assert got == want, f"got {got!r}, want {want!r}"
def raises(fn, text):
    try: fn()
    except C.Err as e: assert text in str(e), f"{e!s} lacks {text!r}"
    else: raise AssertionError(f"no Err containing {text!r}")
def sent(w): return [c for c in w.calls() if c.startswith("notify-send")]
def opened(w): return [c for c in w.calls() if c.startswith("xdg-open")]


# ═══ text: previews keep their lines, hostile text cannot make the regexes quadratic
def t_preview_keeps_newlines_and_tabs_but_titles_do_not():
    row = W.R("a\nb", preview="x\ny\tz\x00<&>")
    eq(row["preview"], "x\ny\tz    ")
    eq(row["title"], "a b")


def t_placeholders_are_linear_and_keep_raycasts_matches():
    start = time.monotonic()
    X.apply_templates("{" * 40000, "", Ctx())
    X.apply_templates("{\n" * 20000 + "}", "", Ctx())
    assert time.monotonic() - start < 1.5, "placeholder scan is not linear"
    eq(X.placeholders("{a {b} {c}"), ["{a {b}", "{c}"])
    eq(X.placeholders("{a\n} {b}"), ["{b}"])
    eq(X.placeholders("} {x"), [])
    eq(X.placeholders("{}{x}"), ["{}", "{x}"])


def t_code_blocks_are_linear_and_parsed_by_lines():
    start = time.monotonic()
    Vw.code_blocks("```a" * 20000)
    Vw.code_blocks("```a\n" * 20000)
    assert time.monotonic() - start < 1.5, "code block scan is not linear"
    eq(Vw.code_blocks("x\n```py\nprint(1)\n```\ny\n```\nsecond\nthird\n```\n"), [("py", "print(1)\n"), ("", "second\nthird\n")])
    eq(Vw.code_blocks("```py\nnever closed\n"), [])
    eq(Vw.code_blocks("```\n```\n"), [("", "")])


def t_yaml_list_may_start_at_column_zero():
    eq(X.frontmatter_tags("---\ntags:\n- a\n- b\n---\n"), ["a", "b"])


# ═══ vault: symlinks, hidden folders, depth, hostile names, errors, cache
def t_symlinked_notes_are_never_used():
    with sandbox() as root:
        v = root / "v"
        write(v / ".obsidian/app.json", "{}")
        write(v / ".obsidian/hidden.md", "secret")
        write(v / "alpha.md", "real")
        os.symlink(v / ".obsidian/app.json", v / "Cfg.md")
        os.symlink(v / ".obsidian/hidden.md", v / "Hid.md")
        os.symlink(v / "alpha.md", v / "Dup.md")
        vault = {"name": "v", "path": str(v)}
        eq([n["rel"] for n in V.scan_notes(vault, P.defaults())], ["alpha.md"])
        raises(lambda: V.resolve_note(str(v), "Cfg.md"), "only notes")
        raises(lambda: V.resolve_note(str(v), "Hid.md"), "hidden")
        raises(lambda: V.resolve_note(str(v), "Dup.md"), "symbolic link")
        raises(lambda: A.append_to_note(vault, "Dup.md", "INJECT", Ctx()), "symbolic link")
        raises(lambda: A.append_to_note(vault, "Hid.md", "INJECT", Ctx()), "hidden")
        raises(lambda: A.create_note(vault, P.defaults(), {"name": "Dup", "path": "", "content": "x", "tags": []}, Ctx(), lambda n: True), "symbolic link")
        raises(lambda: A.create_note(vault, P.defaults(), {"name": "x", "path": ".obsidian", "content": "x", "tags": []}, Ctx(), lambda n: True), "hidden")
        eq((v / ".obsidian/app.json").read_text(), "{}")
        eq((v / "alpha.md").read_text(), "real")


@world()
def t_delete_and_edit_refuse_a_symlinked_note(w):
    os.symlink(w.v / "alpha.md", w.v / "Dup.md")
    w.yes()
    Vb.run(["--delete", str(w.v), "Dup.md"])
    Vb.run(["--edit", str(w.v), "Dup.md"])
    eq([c for c in w.calls() if c.startswith(("gio", "ghostty"))], [])
    assert any("symbolic link" in c for c in sent(w)), sent(w)


def t_scan_depth_is_capped_and_reported():
    with sandbox() as root:
        d = root / "v"
        d.mkdir()
        for _ in range(V.MAX_DEPTH + 10):
            d = d / "d"
            d.mkdir()
        write(d / "deep.md", "x")
        errors = []
        eq(V.scan_notes({"name": "v", "path": str(root / "v")}, P.defaults(), errors), [])
        assert any("nested deeper" in e for e in errors), errors


def t_unreadable_folder_is_reported_and_not_cached():
    with sandbox() as root:
        v = root / "v"
        write(v / "a.md", "x")
        write(v / "priv/secret.md", "x")
        vault, errors = {"name": "v", "path": str(v)}, []
        os.chmod(v / "priv", 0)
        try: eq([n["rel"] for n in V.load_notes(vault, P.defaults(), now=1000.0, errors=errors)], ["a.md"])
        finally: os.chmod(v / "priv", 0o755)
        assert any("priv" in e for e in errors), errors
        eq([n["rel"] for n in V.load_notes(vault, P.defaults(), now=1001.0)], ["a.md", "priv/secret.md"])


def t_cache_with_bad_notes_is_a_miss_and_cache_dir_errors_are_not_fatal():
    with sandbox() as root:
        v = {"name": "v", "path": str(root / "v")}
        write(root / "v/a.md", "x")
        p = P.defaults()
        V.load_notes(v, p, now=1000.0)
        for f in (root / "cache/zunder-obsidian").iterdir():
            if f.name.startswith("notes-"): f.write_text(json.dumps({"lastCached": 1000, "notes": [{"title": "x"}]}))
        eq([n["rel"] for n in V.load_notes(v, p, now=1001.0)], ["a.md"])
        os.chmod(root / "cache/zunder-obsidian", 0o500)
        try: eq([n["rel"] for n in V.load_notes(v, p, now=9999.0)], ["a.md"])
        finally: os.chmod(root / "cache/zunder-obsidian", 0o700)


def t_non_utf8_names_are_skipped_and_reported():
    with sandbox() as root:
        v = root / "v"
        write(v / "ok.md", "x")
        try: (v / os.fsdecode(b"bad\xff.md")).write_text("x")
        except OSError: return
        errors = []
        eq([n["rel"] for n in V.scan_notes({"name": "v", "path": str(v)}, P.defaults(), errors)], ["ok.md"])
        assert any("UTF-8" in e for e in errors), errors


def t_show_survives_an_unencodable_row(entry):
    if entry is None: return
    old = entry.router.build
    entry.router.build = lambda q: [W.R("ok"), W.R("bad", action={"fill": "obs \udcff"}), W.R("also ok")]
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out): entry.show("x")
    finally: entry.router.build = old
    lines = out.getvalue().splitlines()
    eq(len(lines), 3)
    assert "unreadable name" in lines[1] and json.loads(lines[0])["title"] == "ok" and json.loads(lines[2])["title"] == "also ok"


def t_read_content_refuses_a_leaf_symlink_and_directories():
    with sandbox() as root:
        write(root / "secret.txt", "TOP SECRET")
        write(root / "v/real.md", "fine")
        os.symlink(root / "secret.txt", root / "v/link.md")
        (root / "v/dir.md").mkdir()
        eq(S.read_content(str(root / "v/link.md")), ("unavailable", None))
        eq(S.read_content(str(root / "v/dir.md")), ("unavailable", None))
        eq(S.read_content(str(root / "v/real.md")), ("available", "fine"))


def t_ignore_entries_need_every_component():
    with sandbox() as root:
        v = root / "v"
        for rel in ("x/2024/n.md", "Archive/2024/m.md", "keep.md"): write(v / rel, "x")
        p = P.defaults()
        p["global"]["excludedFolders"] = ["Archive/2024"]
        eq([n["rel"] for n in V.scan_notes({"name": "v", "path": str(v)}, p)], ["keep.md", "x/2024/n.md"])


def t_bookmark_types_duplicates_and_missing_config_dir():
    with sandbox() as root:
        v = {"name": "v", "path": str(root / "v")}
        (root / "v/.obsidian").mkdir(parents=True)
        write(root / "v/.obsidian/bookmarks.json", json.dumps({"items": [{"type": "folder", "path": "x.md"}, {"type": "file", "path": "a.md"},
                                                                       {"type": "group", "items": [{"type": "file", "path": "a.md"}]}]}))
        eq(V.read_bookmarks(v, ".obsidian"), {"a.md"})
        eq(V.remove_bookmark(v, ".obsidian", "a.md"), 2)
        eq(V.remove_bookmark(v, ".obsidian", "a.md"), 0)
        deep = {"items": []}
        node = deep
        for _ in range(60):
            node["items"].append({"type": "group", "items": []})
            node = node["items"][0]
        write(root / "v/.obsidian/bookmarks.json", json.dumps(deep))
        raises(lambda: V.read_bookmarks(v, ".obsidian"), "nested too deeply")
        raises(lambda: V.add_bookmark({"name": "w", "path": str(root / "w")}, ".obsidian", "a.md", "a"), "not an Obsidian vault")


def t_cache_clock_rules():
    with sandbox() as root:
        v = {"name": "v", "path": str(root / "v")}
        write(root / "v/a.md", "x")
        p = P.defaults()
        V.load_notes(v, p, now=5000.0)
        write(root / "v/b.md", "x")
        eq(len(V.load_notes(v, p, now=1000.0)), 2)
        V.invalidate(v)
        V.load_notes(v, p, now=1000.0)
        write(root / "v/c.md", "x")
        V.update_note(v, p, "a.md", now=5000.0)
        eq(len(V.load_notes(v, p, now=5000.0 + V.CACHE_TTL - 1)), 2)


# ═══ search: caps and notices, oversized rule
def t_skipped_notes_and_tag_caps_are_said():
    with sandbox() as root:
        v = root / "v"
        (v / ".obsidian").mkdir(parents=True)
        for i in range(60): write(v / f"t{i:02d}.md", "#proj body")
        vault = {"name": "v", "path": str(v)}
        notes = V.scan_notes(vault, P.defaults())
        hits, notices = S.run(vault, notes, "tag:proj", content=False)
        eq((len(hits), notices), (50, ["only the first 50 tagged notes are shown"]))
        write(v / "big.md", "x" * ((1 << 20) + 5))
        write(v / "gone.md", "x")
        notes = V.scan_notes(vault, P.defaults())
        os.chmod(v / "gone.md", 0)
        try: hits, notices = S.run(vault, notes, "nomatchword", content=True)
        finally: os.chmod(v / "gone.md", 0o644)
        eq(notices, ["2 notes skipped: too large (over 1 MiB) or unreadable"])


def t_oversized_note_with_a_fuzzy_title_is_kept_as_a_plain_row():
    with sandbox() as root:
        v = root / "v"
        (v / ".obsidian").mkdir(parents=True)
        write(v / "bigg.md", "x" * ((1 << 20) + 5))
        vault = {"name": "v", "path": str(v)}
        hits, _ = S.run(vault, V.scan_notes(vault, P.defaults()), "bigx", content=True)
        eq([(h["note"]["rel"], h["match"]) for h in hits], [("bigg.md", None)])


def t_fuzzy_is_fast_enough_for_a_big_vault():
    notes = [{"title": f"note number {i} about projects", "rel": f"folder{i % 50}/sub{i % 7}/note number {i}.md", "path": "", "mtime": 0.0, "ctime": 0.0, "size": 1} for i in range(5000)]
    start = time.monotonic()
    S.title_search(notes, "folder1x/sub3/alphq betaa projcts")
    S.title_search(notes, "x" * 80)
    assert time.monotonic() - start < 3.0, "fuzzy search is too slow"


# ═══ rows and views
@world()
def t_vault_path_typo_and_duplicate_names_are_rows(w):
    write(w.root / "cfg/zunder/obsidian.toml", f'vaultPath = ["{w.v}", "{w.root}/typo"]\n')
    assert "typo does not exist" in Rt.build("")[0]["title"]
    for name in ("a", "b"): write(w.root / name / "Notes/.obsidian/x", "")
    write(w.root / "cfg/zunder/obsidian.toml", f'vaultPath = ["{w.root}/a/Notes", "{w.root}/b/Notes"]\n')
    assert "both called Notes" in Rt.build("")[0]["title"]


@world()
def t_corrupt_sort_state_still_lists_notes_and_the_picker_heals_it(w):
    write(w.root / "state/zunder-obsidian/sort", "garbage")
    rows = Rt.build("alpha")
    assert "sort order is invalid" in rows[0]["title"] and rows[1]["title"] == "alpha", titles(rows)
    eq(len(Rt.build("sort")), 8)
    Vb.run(["--sort", "modified-asc"])
    eq(len(Rt.build("sort")), 7)


@world()
def t_create_row_only_for_plain_searches_with_valid_names(w):
    eq(titles(Rt.build("starred zzzz")), ["No notes found"])
    eq(titles(Rt.build("tag:zzzz")), ["No notes found"])
    eq(titles(Rt.build("a/b")), ['No note matches "a/b"'])
    eq(titles(Rt.build("zzzz")), ['Create Note "zzzz"'])


@world(toml="[create]\ntags = \"x\"\n")
def t_add_tag_goes_before_the_content(w):
    row = Rt.build("new Name -- body")[0]
    eq(row["actions"][0]["fill"], "obs new Name #x -- body ")


@world()
def t_big_note_preview_says_so(w):
    write(w.v / "big.md", "x" * 70000)
    row = next(r for r in Rt.build("big") if r["title"] == "big")
    assert "too large" in row["preview"], row["preview"]


@world()
def t_task_with_a_dangling_separator_and_media_reveal(w):
    write(w.root / "cfg/zunder/obsidian.toml", f'vaultPath = "{w.v}"\n[task]\nnotePath = "T.md"\n')
    write(w.v / ".obsidian/community-plugins.json", json.dumps(["obsidian-advanced-uri"]))
    eq(Rt.build("task foo --")[0]["title"], "Append Task: #task foo")
    write(w.v / "pic.png", "x")
    row = Rt.build("media")[0]
    assert "--reveal-media" in row["actions"][1]["run"]
    Vb.run(["--reveal-media", str(w.v), "pic.png"])
    Vb.run(["--reveal-media", str(w.v), "../x.png"])
    eq(len([c for c in w.calls() if c.startswith("gdbus")]), 1)


@world(files={})
def t_empty_vault_and_no_vault_views(w):
    eq(titles(Rt.build("starred")), ["No notes found"])
    eq(titles(Rt.build("random")), ["No notes to pick from"])
    write(w.root / "cfg/zunder/obsidian.toml", "")
    eq(titles(Rt.build("random")), ["No Obsidian vault found"])
    eq(titles(Rt.build("media")), ["No Obsidian vault found"])


# ═══ verbs: namespace, bookkeeping, vault choice, dialogs
def t_a_query_that_equals_a_verb_name_is_only_a_query(entry):
    if entry is None: return
    with sandbox() as root:
        w = World(root)
        try:
            out = io.StringIO()
            with contextlib.redirect_stdout(out): entry.main(["--settings"])
            assert not (root / "cfg/zunder/obsidian.toml.bak").exists()
            eq([c for c in w.calls() if c.startswith("ghostty")], [])
            assert out.getvalue().strip(), "a verb-like query must still list rows"
            entry.main(["--verb", "--sort", "alphabetical-asc"])
            eq((root / "state/zunder-obsidian/sort").read_text().strip(), "alphabetical-asc")
            with contextlib.redirect_stdout(io.StringIO()): entry.main(["--verb"])
        finally: w.close()


@world()
def t_bad_verb_arguments_are_refused_by_check(w):
    v = str(w.v)
    assert not Vb.check("--open", [v, "a\x00.md"])
    assert not Vb.check("--append", [v, "a.md", "x" * ((1 << 20) + 1)])
    assert not Vb.check("--capture", [v, "evil", "x"]) and Vb.check("--capture", [v, "todo", "x"])
    assert not Vb.check("--sort", ["nope"]) and Vb.check("--sort", ["relevance"])


@world()
def t_cache_bookkeeping_cannot_turn_a_success_into_an_error(w):
    write(w.v / ".obsidian/app.json", "{bad")
    Vb.run(["--append", str(w.v), "alpha.md", "hello"])
    assert w.read("alpha.md").endswith("\nhello")
    assert any("Added text to note" in c for c in sent(w)) and not any("app.json" in c for c in sent(w)), sent(w)


@world()
def t_unbookmark_says_when_nothing_was_removed(w):
    Vb.run(["--unbookmark", str(w.v), "alpha.md"])
    assert any("There was no bookmark" in c for c in sent(w)), sent(w)


@world()
def t_daily_append_blank_and_declined_create_do_nothing(w):
    write(w.v / ".obsidian/community-plugins.json", json.dumps(["obsidian-advanced-uri"]))
    Vb.run(["--daily-append", str(w.v), "   "])
    eq(opened(w), [])
    w.no()
    write(w.v / "dup.md", "1")
    Vb.run(["--create", str(w.v), json.dumps({"name": "dup", "path": "", "content": "2", "tags": [], "open": True})])
    eq((opened(w), w.read("dup.md")), ([], "1"))


@world()
def t_custom_action_with_a_missing_vault_is_an_error_not_the_first_vault(w):
    A.save_action({"id": "g", "title": "T", "path": "p.md", "vaultName": "Gone", "mode": "overwrite"})
    Vb.run(["--run-action", "g", "hello"])
    eq(opened(w), [])
    assert any("Gone" in c for c in sent(w)), sent(w)
    assert "no vault is called" in Rt.build("actions new T path=p.md vault=Nope")[0]["title"]
    assert "silent must be" in Rt.build("actions new T path=p.md silent=maybe")[0]["title"]
    A.save_action({"id": "h", "title": "H", "path": "p.md", "vaultName": ""})
    Vb.run(["--run-action", "h", "hello"])
    eq(len(opened(w)), 1)


@world()
def t_quicklink_command_is_shell_safe(w):
    A.save_action({"id": "q", "title": "x'; touch /tmp/pwned #", "path": "p.md"})
    row = next(r for r in Rt.build("actions") if r["title"].startswith("x'"))
    copy = next(a["copy"] for a in row["actions"] if a["title"] == "Copy Quicklink Command")
    parts = shlex.split(copy)
    eq((parts[1], parts[2]), ("show", "obs actions x'; touch /tmp/pwned # "))


@world()
def t_import_dialog_lists_what_will_change_and_actions_are_capped(w):
    A.save_action({"id": "i1", "title": "T", "path": "old.md"})
    fake(w.root, "pinentry-gnome3", DIALOG)
    clip = w.root / "clip.txt"
    clip.write_text(json.dumps([{"id": "i1", "title": "T", "path": "new.md", "mode": "overwrite"}, {"id": "i2"}]))
    fake(w.root, "wl-paste", f"cat '{clip}'")
    Vb.run(["--import-actions"])
    dialog = Path(str(w.fk.log) + ".dlg").read_text()
    assert "overwrite new.md (replaces an existing action)" in dialog and "1 entries are not valid actions" in dialog, dialog
    eq([a["path"] for a in A.load_actions()], ["new.md"])
    for i in range(199): A.save_action({"id": f"x{i}", "title": "T", "path": "p.md"})
    raises(lambda: A.save_action({"id": "one-too-many", "title": "T", "path": "p.md"}), "too many")


@world()
def t_confirm_escapes_percent_signs(w):
    fake(w.root, "pinentry-gnome3", DIALOG)
    C.confirm("100% sure\nSETDESC injected")
    assert "SETDESC 100%25 sure SETDESC injected" in Path(str(w.fk.log) + ".dlg").read_text()


# ═══ templates: hostile selection and tag text cannot reach the clipboard or the frontmatter
@world()
def t_selected_text_is_not_template_expanded(w):
    A.append_selected(w.vault(), "alpha.md", "{clipboard} {date}", "- {content}", Ctx(clip="SECRET"))
    assert w.read("alpha.md").endswith("\n- {clipboard} {date}")


@world()
def t_tags_are_expanded_before_they_are_quoted(w):
    out = A.create_note(w.vault(), P.defaults(), {"name": "T", "path": "", "content": "body", "tags": ["{clipboard}", 'a"b']}, Ctx(clip='x"]\nevil: 1\ntags: ["y'), lambda n: True)
    text = w.read(out["rel"])
    eq(len(text.splitlines()), 4)
    eq(text.splitlines()[1], 'tags: ["x\\"]\\nevil: 1\\ntags: [\\"y","a\\"b"]')


# ═══ core and rows
def t_private_dir_repairs_a_loose_mode_and_big_state_is_refused():
    with sandbox() as root:
        d = root / "data/loose"
        d.mkdir(parents=True, mode=0o755)
        C.private_dir(d)
        eq(stat.S_IMODE(d.stat().st_mode), 0o700)
        big = write(root / "data/big.json", "[" + "1," * (C.MAX_STATE // 2) + "1]")
        raises(lambda: C.read_json(big), "too large")


def t_zunder_path_is_looked_up_once():
    W.zunder_cmd.cache_clear()
    first = W.zunder_cmd()
    eq(W.zunder_cmd(), first)
    eq(W.zunder_cmd.cache_info().hits, 1)


@world()
def t_linux_birth_times_come_from_find_and_fall_back_to_stat(w):
    old = V.HAS_BIRTH
    V.HAS_BIRTH = False
    try:
        fake(w.root, "find", r'printf "1000.5\talpha.md\0nope\tbeta.md\0"')
        notes = {n["rel"]: n for n in V.scan_notes(w.vault(), P.defaults())}
        eq(notes["alpha.md"]["ctime"], 1000.5)
        assert notes["beta.md"]["ctime"] > 1e9, notes["beta.md"]
        fake(w.root, "find", "exit 1")
        assert V.scan_notes(w.vault(), P.defaults())[0]["ctime"] > 1e9
    finally: V.HAS_BIRTH = old


def t_directory_symlink_into_a_hidden_folder_is_not_followed():
    with sandbox() as root:
        v = root / "v"
        write(v / ".obsidian/inside.md", "x")
        write(v / "a.md", "x")
        os.symlink(v / ".obsidian", v / "link")
        eq([n["rel"] for n in V.scan_notes({"name": "v", "path": str(v)}, P.defaults())], ["a.md"])


@world()
def t_import_cannot_exceed_the_action_cap_and_the_cap_is_200(w):
    eq(A.MAX_ACTIONS, 200)
    fake(w.root, "pinentry-gnome3", DIALOG)
    w.yes()
    clip = w.root / "clip.txt"
    clip.write_text(json.dumps([{"id": f"i{n}", "title": "T", "path": "p.md"} for n in range(201)]))
    fake(w.root, "wl-paste", f"cat '{clip}'")
    Vb.run(["--import-actions"])
    eq(A.load_actions(), [])
    assert any("too many" in c for c in sent(w)), sent(w)


@world(toml="")
def t_settings_verb_works_even_when_the_preferences_are_broken(w):
    write(w.root / "cfg/zunder/obsidian.toml", "removeYAML = 3\n")
    Vb.run(["--settings"])
    for _ in range(60):
        if any(c.startswith("ghostty") for c in w.calls()): break
        time.sleep(0.05)
    assert any(c.startswith("ghostty --working-directory=") for c in w.calls()), w.calls()


@world()
def t_binary_clipboard_is_text_with_replacements_not_a_crash(w):
    fake(w.root, "wl-paste", r'printf "ok \377\376 end"')
    assert "ok" in Sys.paste_text() and "end" in Sys.paste_text()


def t_cache_note_missing_a_path_is_a_miss():
    with sandbox() as root:
        v = {"name": "v", "path": str(root / "v")}
        write(root / "v/a.md", "x")
        p = P.defaults()
        V.load_notes(v, p, now=1000.0)
        for f in (root / "cache/zunder-obsidian").iterdir():
            if f.name.startswith("notes-"): f.write_text(json.dumps({"lastCached": 1000, "notes": [{"title": "x", "mtime": 1, "ctime": 1, "size": 1}]}))
        eq([n["rel"] for n in V.load_notes(v, p, now=1001.0)], ["a.md"])
