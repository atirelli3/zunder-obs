# obs selftest: the commands end to end: rows from router.build() and verbs.run() against a throwaway vault and fake programs.
import json, os, shlex, time
from pathlib import Path

import actions as A
import core as C
import prefs as P
import router as Rt
import rows as W
import verbs as Vb
import vault as V
from selftest_system import Fakes, fake
from selftest_util import sandbox, write

CONFIRM = '''while read line; do case "$line" in
  CONFIRM) if [ -e "$OBS_ANSWER" ]; then echo OK; else echo "ERR 83886179 cancelled"; fi ;;
  BYE) echo "OK closing"; break ;; *) echo OK ;; esac; done'''
NOTES = {"alpha.md": "# Alpha\nhello world\nsecond line has Needle here\n```py\nprint(1)\n```\n", "beta.md": "beta body #proj\n", "sub/gamma.md": "gamma"}


def eq(got, want): assert got == want, f"got {got!r}, want {want!r}"
def titles(rows): return [r["title"] for r in rows]
def acts(row): return {a["title"]: a for a in row["actions"]}


class World:
    def __init__(self, root, files=None, toml="", adv=False, core=("daily-notes",)):
        self.root, self.v = root, root / "v"
        (self.v / ".obsidian").mkdir(parents=True)
        for rel, text in (files if files is not None else NOTES).items(): write(self.v / rel, text)
        write(root / "cfg/zunder/obsidian.toml", f'vaultPath = "{self.v}"\n' + toml)
        write(self.v / ".obsidian/community-plugins.json", json.dumps(["obsidian-advanced-uri"] if adv else []))
        write(self.v / ".obsidian/core-plugins.json", json.dumps({c: True for c in core}))
        self.fk = Fakes(root)
        for name in ("xdg-open", "notify-send", "gio", "wl-copy", "ghostty", "nvim", "gdbus"): fake(root, name, "exit 0")
        fake(root, "pinentry-gnome3", 'echo "OK hi"\n' + CONFIRM)
        self.answer = root / "answer"
        os.environ["OBS_ANSWER"] = str(self.answer)

    def yes(self): self.answer.write_text("y")
    def no(self): self.answer.unlink(missing_ok=True)
    def calls(self): return self.fk.calls()
    def clear(self): self.fk.log.write_text("") if self.fk.log.exists() else None
    def close(self):
        os.environ.pop("OBS_ANSWER", None)
        self.fk.close()
    def vault(self): return {"name": "v", "path": str(self.v)}
    def read(self, rel): return (self.v / rel).read_text()


def world(**kw):
    def deco(fn):
        def run():
            with sandbox() as root:
                w = World(root, **kw)
                try: fn(w)
                finally: w.close()
        run.__name__ = fn.__name__
        return run
    return deco


# ═══ the keyword model
@world()
def t_empty_query_lists_commands_then_notes_newest_first(w):
    for rel, t in (("alpha.md", 300), ("beta.md", 100), ("sub/gamma.md", 200)): os.utime(w.v / rel, (t, t))
    rows = Rt.build("")
    eq(titles(rows)[:12], [k[1] for k in W.KEYWORDS])
    eq(titles(rows)[12:], ["alpha", "gamma", "beta"])
    eq([(r["subtitle"], r["hint"], r["glyph"], r["action"]) for r in rows[:12]], [("", k[0], k[2], {"fill": f"obs {k[0]} "}) for k in W.KEYWORDS])


@world()
def t_partial_word_shows_matching_commands_then_the_search(w):
    rows = Rt.build("dai")
    eq(titles(rows)[0], "Daily Note")
    eq(titles(rows)[1], 'Create Note "dai"')
    eq(titles(Rt.build("a"))[0], "Custom Actions")


@world()
def t_exact_keyword_shows_only_that_view(w):
    eq(len(Rt.build("sort")), 7)
    eq(titles(Rt.build("vault")), ["v"])
    eq(titles(Rt.build("starred")), ["No notes found"])


# ═══ search rows and actions
@world()
def t_search_row_shape_preview_and_actions(w):
    row = Rt.build("alpha")[-1] if Rt.build("alpha")[0]["title"] != "alpha" else Rt.build("alpha")[0]
    eq(row["title"], "alpha")
    eq(row["action"], {"fill": f"obs open {w.v / 'alpha.md'}"})
    assert "hello world" in row["preview"], row["preview"]
    a = acts(row)
    eq(list(a)[:3], ["Quick Look", "Open in Obsidian", "Show in File Manager"])
    eq(a["Copy Wikilink"]["copy"], "[[alpha]]")
    eq(a["Copy Obsidian Link"]["copy"], A.open_path(str(w.v / "alpha.md")))
    eq(a["Copy Markdown Link"]["copy"], f"[alpha]({A.open_path(str(w.v / 'alpha.md'))})")
    eq(a["Copy Code"]["copy"], "print(1)\n")
    assert "Open in New Obsidian Tab" not in a and "Bookmark Note" in a and "Delete Note" in a and "Append to Note" in a
    assert not any(t.startswith("Paste") for t in a), list(a)


@world(toml="[search]\nprimaryAction = \"obsidian\"\n")
def t_primary_action_changes_enter_and_menu_order(w):
    row = Rt.build("alpha")[0]
    assert "--open" in row["action"]["run"] and "fill" not in row["action"], row["action"]
    eq(list(acts(row))[:2], ["Open in Obsidian", "Quick Look"])


@world(toml="[search]\nprimaryAction = \"newpane\"\n")
def t_new_tab_needs_advanced_uri(w):
    row = Rt.build("alpha")[0]
    assert "--open" in row["action"]["run"] and "--newtab" not in row["action"]["run"]
    write(w.v / ".obsidian/community-plugins.json", json.dumps(["obsidian-advanced-uri"]))
    row = Rt.build("alpha")[0]
    assert "--newtab" in row["action"]["run"], row["action"]
    assert "Open in New Obsidian Tab" in acts(row)


@world()
def t_bookmarks_show_a_star_and_starred_lists_them(w):
    write(w.v / ".obsidian/bookmarks.json", json.dumps({"items": [{"type": "file", "path": "sub/gamma.md", "title": "g"}]}))
    rows = Rt.build("gamma")
    eq(rows[0]["hint"], "★")
    eq(titles(Rt.build("starred")), ["gamma"])
    assert "Unbookmark Note" in acts(rows[0])


@world(toml="[search]\nsearchContent = true\n")
def t_content_matches_have_line_hint_preview_and_open_match(w):
    rows = Rt.build("needle")
    eq((rows[0]["title"], rows[0]["hint"]), ("alpha", "L3:17"))
    assert "Line 3, Column 17" in rows[0]["preview"] and "second line has Needle here" in rows[0]["preview"]
    eq(rows[0]["subtitle"], "second line has Needle here")
    assert "--open-match" in acts(rows[0])["Open Match in Obsidian"]["run"] and "3 17 3 23" in acts(rows[0])["Open Match in Obsidian"]["run"]


@world()
def t_no_results_offers_create_note(w):
    rows = Rt.build("zzzzqqq")
    eq(titles(rows), ['Create Note "zzzzqqq"'])
    assert "xdg-open" in rows[0]["action"]["run"] and "obsidian://new?vault=v&name=zzzzqqq" in rows[0]["action"]["run"].replace("'", "")


def t_no_vault_row():
    with sandbox() as root:
        write(root / "cfg/zunder/obsidian.toml", "")
        eq(titles(Rt.build("nothing"))[-1], "No Obsidian vault found")


@world()
def t_sort_state_changes_the_empty_list(w):
    rows = Rt.build("sort")
    eq([r["hint"] for r in rows].count("✓"), 1)
    Vb.run(["--sort", "alphabetical-desc"])
    eq([r["hint"] for r in Rt.build("sort")][2], "✓")
    eq(titles(Rt.build(""))[12:], ["gamma", "beta", "alpha"])
    Vb.run(["--sort", "not-an-order"])
    eq(titles(Rt.build(""))[12:], ["gamma", "beta", "alpha"])


@world()
def t_quicklook_shows_the_whole_note(w):
    rows = Rt.build(f"open {w.v / 'alpha.md'}")
    eq(len(rows), 1)
    assert "hello world" in rows[0]["preview"] and "print(1)" in rows[0]["preview"]
    assert "--open" in rows[0]["action"]["run"] and "Quick Look" not in acts(rows[0])
    eq(titles(Rt.build("open /etc/passwd")), ["That note is not in a vault (any more)"])


@world()
def t_random_view(w):
    rows = Rt.build("random")
    eq(len(rows), 2)
    assert rows[0]["title"] in ("alpha", "beta", "gamma") and rows[1]["title"] == "Another random note"


# ═══ forms
@world(toml="[create]\ntags = \"x, y\"\nfolderActions = \"Inbox, Notes\"\n")
def t_new_view_parses_name_folder_tags_content(w):
    row = Rt.build("new My Note @Sub #a #b -- body text")[0]
    eq(row["title"], 'Create "My Note"')
    run = row["action"]["run"]
    assert "--create" in run and '"name": "My Note"' in run and '"path": "Sub"' in run and '"tags": ["a", "b"]' in run and '"content": "body text"' in run, run
    eq(list(acts(row)), ["Create in Inbox", "Create in Notes", "Add tag x", "Add tag y"])
    eq(Rt.build("new")[0]["title"], 'Create "Untitled"')


@world(toml="[create]\nblankNote = true\n")
def t_new_view_blank_note_is_one_uri_without_a_file(w):
    row = Rt.build("new Blank")[0]
    eq(row["title"], "Create Blank Note")
    assert "obsidian://new?vault=v&name=Blank&content=" in row["action"]["run"].replace("'", "")


@world()
def t_create_verb_writes_the_note_and_opens_it(w):
    payload = json.dumps({"name": "Fresh {date}", "path": "Notes", "content": "x", "tags": ["t"], "open": True})
    Vb.run(["--create", str(w.v), payload])
    files = [p.name for p in (w.v / "Notes").iterdir()]
    eq(len(files), 1)
    assert files[0].startswith("Fresh 20") and w.read("Notes/" + files[0]).startswith('---\ntags: ["t"]\n---\nx')
    assert any(c.startswith("xdg-open obsidian://open?path=") for c in w.calls()), w.calls()
    w.clear()
    w.no()
    Vb.run(["--create", str(w.v), json.dumps({"name": "dup", "path": "", "content": "1", "tags": [], "open": True})])
    Vb.run(["--create", str(w.v), json.dumps({"name": "dup", "path": "", "content": "2", "tags": [], "open": True})])
    eq(w.read("dup.md"), "1")
    w.yes()
    Vb.run(["--create", str(w.v), json.dumps({"name": "dup", "path": "", "content": "3", "tags": [], "open": False})])
    eq(w.read("dup.md"), "3")
    Vb.run(["--create", str(w.v), json.dumps({"name": "../esc", "path": "", "content": "1", "tags": [], "open": False})])
    assert not (w.root / "esc.md").exists()


@world(toml="[task]\nnotePath = \"Tasks/{year}.md\"\ncreationDate = true\n", adv=True)
def t_task_view_and_verb(w):
    row = Rt.build("task Buy milk -- 2026-12-01")[0]
    assert row["title"].startswith("Append Task: #task Buy milk 📅 2026-12-01 ➕ 20"), row["title"]
    Vb.run(["--task", str(w.v), json.dumps({"text": "Buy milk", "due": "2026-12-01"})])
    uri = [c for c in w.calls() if c.startswith("xdg-open obsidian://adv-uri?mode=append&filepath=Tasks%2F20")][0]
    assert "data=-%20%5B%20%5D%20%23task%20Buy%20milk" in uri and "openmode=silent" in uri, uri
    eq(titles(Rt.build("task")), ["Append Task"])


@world(toml="[task]\nnotePath = \"T.md\"\n", adv=False)
def t_task_needs_advanced_uri_and_a_path(w):
    eq(titles(Rt.build("task x")), ["Required plugins not installed or enabled"])
    Vb.run(["--task", str(w.v), json.dumps({"text": "x", "due": ""})])
    eq([c for c in w.calls() if c.startswith("xdg-open")], [])
    write(w.root / "cfg/zunder/obsidian.toml", f'vaultPath = "{w.v}"\n')
    eq(titles(Rt.build("task x")), ["No path provided"])


@world(toml="[daily]\nappendTemplate = \"- {content}\"\nheading = \"Log\"\n", adv=True)
def t_daily_view_and_verbs(w):
    eq(titles(Rt.build("daily")), ["Open Daily Note"])
    row = Rt.build("daily call Anna")[0]
    eq(row["title"], "Append to Daily Note: - call Anna")
    Vb.run(["--daily", str(w.v)])
    Vb.run(["--daily-append", str(w.v), "call Anna"])
    eq([c for c in w.calls() if c.startswith("xdg-open")], ["xdg-open obsidian://adv-uri?daily=true&vault=v",
                                                              "xdg-open obsidian://adv-uri?daily=true&&mode=append&data=-%20call%20Anna&vault=v&heading=Log&openmode=silent"])


@world(adv=False)
def t_daily_without_plugins_says_so(w):
    eq(titles(Rt.build("daily")), ["Required plugins not installed or enabled"])
    Vb.run(["--daily", str(w.v)])
    eq([c for c in w.calls() if c.startswith("xdg-open")], [])


@world(toml="[capture]\ndailyNotePath = \"Daily.md\"\n", files={**NOTES, "Daily.md": "# d"})
def t_capture_view_and_verb(w):
    eq(titles(Rt.build("capture"))[0], "Capture to Daily Note")
    eq(titles(Rt.build("capture todo x")), ["Configure the To Do path first"])
    eq(titles(Rt.build("capture daily call Anna")), ["Capture to Daily Note: call Anna"])
    Vb.run(["--capture", str(w.v), "daily", "call Anna"])
    eq(w.read("Daily.md"), "# d\n- call Anna")
    Vb.run(["--capture", str(w.v), "bogus", "x"])
    eq(w.read("Daily.md"), "# d\n- call Anna")


@world()
def t_custom_actions_list_run_new_edit_delete(w):
    eq(titles(Rt.build("actions")), ["Create New Action", "Import Actions", "Export Actions", "No custom actions yet"])
    new = Rt.build('actions new Log path=Notes/{date}.md template="- {content}" mode=prepend heading=Top silent=true')[0]
    eq(new["title"], "Create action: Log")
    Vb.run(shlex.split(new["action"]["run"].split("; ", 1)[0])[2:4])
    rows = Rt.build("actions")
    eq(titles(rows)[-1], "Log")
    saved = A.load_actions()[0]
    eq((saved["mode"], saved["heading"], saved["silent"], saved["template"]), ("prepend", "Top", True, "- {content}"))
    eq(list(acts(rows[-1])), ["Edit Action", "Delete Action", "Copy Quicklink Command"])
    assert acts(rows[-1])["Edit Action"]["fill"].startswith("obs actions new Log id=")
    run = Rt.build("actions Log hello there")[0]
    eq(run["title"], "Run Log: hello there")
    Vb.run(["--run-action", saved["id"], "hello there"])
    eq([c for c in w.calls() if c.startswith("xdg-open")][-1].startswith("xdg-open obsidian://adv-uri?filepath=Notes%2F20"), True)
    w.no()
    Vb.run(["--delete-action", saved["id"]])
    eq(len(A.load_actions()), 1)
    w.yes()
    Vb.run(["--delete-action", saved["id"]])
    eq(A.load_actions(), [])
    eq(titles(Rt.build("actions new"))[0].startswith("invalid action") or "title and path" in titles(Rt.build("actions new"))[0], True)


@world()
def t_custom_actions_export_import_use_the_clipboard(w):
    A.save_action({"id": "i1", "title": "T", "path": "p.md"})
    fake(w.root, "wl-copy", 'cat > "$OBS_LOG.clip"')
    Vb.run(["--export-actions"])
    exported = Path(str(w.fk.log) + ".clip").read_text()
    eq(json.loads(exported)[0]["id"], "i1")
    A.delete_action("i1")
    fake(w.root, "wl-paste", f"cat '{w.root / 'clip.txt'}'")
    (w.root / "clip.txt").write_text(exported)
    w.no()
    Vb.run(["--import-actions"])
    eq(A.load_actions(), [])
    w.yes()
    Vb.run(["--import-actions"])
    eq([a["id"] for a in A.load_actions()], ["i1"])
    (w.root / "clip.txt").write_text("nonsense")
    Vb.run(["--import-actions"])
    eq([a["id"] for a in A.load_actions()], ["i1"])


@world()
def t_append_view_and_verb(w):
    path = str(w.v / "sub/gamma.md")
    eq(titles(Rt.build(f"append {path}")), ["Append to gamma"])
    row = Rt.build(f"append {path} more {{date}}")[0]
    assert row["title"].startswith("Append to gamma: more 20"), row["title"]
    Vb.run(["--append", str(w.v), "sub/gamma.md", "more text"])
    eq(w.read("sub/gamma.md"), "gamma\nmore text")
    eq(titles(Rt.build("append /nowhere/x.md hi")), ["That note is not in a vault (any more)"])


# ═══ note verbs
@world()
def t_note_verbs_open_bookmark_append_delete(w):
    v = str(w.v)
    Vb.run(["--open", v, "alpha.md"])
    Vb.run(["--default-app", v, "beta.md"])
    Vb.run(["--newtab", v, "alpha.md"])
    opens = [c for c in w.calls() if c.startswith("xdg-open")]
    eq(opens[0], "xdg-open " + A.open_path(str(w.v / "alpha.md")))
    eq(opens[1], f"xdg-open {w.v / 'beta.md'}")
    eq(len(opens), 2)
    Vb.run(["--bookmark", v, "alpha.md"])
    eq(V.read_bookmarks(w.vault(), ".obsidian"), {"alpha.md"})
    Vb.run(["--unbookmark", v, "alpha.md"])
    eq(V.read_bookmarks(w.vault(), ".obsidian"), set())
    w.no()
    Vb.run(["--delete", v, "beta.md"])
    assert not any(c.startswith("gio trash") for c in w.calls())
    w.yes()
    Vb.run(["--delete", v, "beta.md"])
    assert any(c == f"gio trash -- {w.v / 'beta.md'}" for c in w.calls()), w.calls()
    Vb.run(["--reload", v])
    Vb.run(["--edit", v, "alpha.md"])
    Vb.run(["--reveal", v, "alpha.md"])


@world()
def t_verbs_refuse_bad_input(w):
    v = str(w.v)
    for argv in (["--nope"], ["--open", v], ["--open", v, "alpha.md", "x"], ["--open", v, "a\x00.md"], ["--open-match", v, "alpha.md", "x", "1", "1", "1"],
                 ["--capture", v, "evil", "x"], ["--sort", "nope"], ["--open", "/not/a/vault", "alpha.md"], ["--open", v, "../outside.md"],
                 ["--open", v, "/etc/passwd"], ["--delete", v, "alpha.txt"], ["--append", v, "missing.md", "x"], ["--workspace", v, "w"], ["--task", v, "not json"]):
        w.clear()
        Vb.run(argv)
        eq([c for c in w.calls() if c.startswith(("xdg-open", "gio", "ghostty"))], [])
    assert not Vb.check("--open-match", [v, "a.md", "1", "1", "1", "x"]) and Vb.check("--open-match", [v, "a.md", "1", "2", "3", "4"])


@world(core=("daily-notes", "workspaces"), adv=True)
def t_workspace_view_and_verb(w):
    write(w.v / ".obsidian/workspaces.json", json.dumps({"workspaces": {"Plan": {}, "Dev": {}}, "active": "Dev"}))
    rows = Rt.build("workspace")
    eq([(r["title"], r["hint"]) for r in rows], [("Plan", ""), ("Dev", "✓ active")])
    Vb.run(["--workspace", str(w.v), "Plan"])
    Vb.run(["--workspace", str(w.v), "Nope"])
    eq([c for c in w.calls() if c.startswith("xdg-open")], ["xdg-open obsidian://adv-uri?vault=v&workspace=Plan"])


@world(adv=True)
def t_workspace_without_the_core_plugin_says_so(w):
    eq(titles(Rt.build("workspace"))[-1:], ["Required plugins missing"])


@world(files={**NOTES, "img/pic.png": "x", "doc.pdf": "x", "song.mp3": "x", "clip.mp4": "x", ".hidden/x.png": "x", "n.txt": "x"})
def t_media_view_type_filter_and_image_preview(w):
    rows = Rt.build("media")
    eq(titles(rows), ["clip.mp4", "doc.pdf", "pic.png", "song.mp3"])
    eq(rows[2]["image"], str(w.v / "img/pic.png"))
    assert "image" not in rows[1]
    eq(titles(Rt.build("media .png")), ["pic.png"])
    eq(titles(Rt.build("media song")), ["song.mp3"])
    eq(rows[1]["action"], {"open": str(w.v / "doc.pdf")})


@world()
def t_vault_view_and_settings_verb(w):
    row = Rt.build("vault")[0]
    eq(row["title"], "v")
    Vb.run(["--open-vault", str(w.v)])
    eq([c for c in w.calls() if c.startswith("xdg-open")], ["xdg-open obsidian://open?vault=v"])
    (w.root / "cfg/zunder/obsidian.toml").rename(w.root / "cfg/zunder/saved.toml")
    write(w.root / "cfg/zunder/obsidian.toml", "")
    (w.root / "cfg/zunder/obsidian.toml").unlink()
    Vb.run(["--settings"])
    assert (w.root / "cfg/zunder/obsidian.toml").read_text().startswith("# obsidian.toml")
    for _ in range(60):
        if any(c.startswith("ghostty") for c in w.calls()): break
        time.sleep(0.05)
    assert any(c.startswith("ghostty --working-directory=") and c.endswith("obsidian.toml") for c in w.calls()), w.calls()


def t_broken_preferences_are_one_error_row_that_opens_the_file():
    with sandbox() as root:
        write(root / "cfg/zunder/obsidian.toml", "removeYAML = 3\n")
        for query in ("x", "settings", ""):
            rows = Rt.build(query)
            eq(len(rows), 1)
            assert "removeYAML" in rows[0]["title"] and "--settings" in rows[0]["action"]["run"], rows[0]


def t_every_command_has_help_lines_and_the_header_is_valid(entry):
    if entry is None: return
    head = [l for l in Path(entry.__file__).read_text().splitlines()[:30] if l.startswith("# @zunder.help")]
    for kw, *_ in W.KEYWORDS: assert any(f"obs {kw}" in l for l in head), kw
    assert any(l.startswith("# @zunder.help obs [text]") for l in head)
