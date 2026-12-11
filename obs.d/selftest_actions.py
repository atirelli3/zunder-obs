# obs selftest: URI forms, create note, append, daily/task lines, quick capture, custom actions, vault picking.
import json, os, stat
from pathlib import Path

import actions as A
import core as C
import prefs as P
import vault as V
from selftest_util import Ctx, sandbox, write


def eq(got, want): assert got == want, f"got {got!r}, want {want!r}"
def raises(fn, text):
    try: fn()
    except C.Err as e: assert text in str(e), f"{e!s} lacks {text!r}"
    else: raise AssertionError(f"no Err containing {text!r}")
def mk(root, files=None):
    v = root / "v"
    (v / ".obsidian").mkdir(parents=True)
    for rel, text in (files or {}).items(): write(v / rel, text)
    return {"name": "v", "path": str(v)}


# ═══ URIs: the exact strings Raycast opens
def t_uri_forms():
    eq(A.open_path("/home/a b/x.md"), "obsidian://open?path=%2Fhome%2Fa%20b%2Fx.md")
    eq(A.open_vault("My Vault"), "obsidian://open?vault=My%20Vault")
    eq(A.new_note("V", "n", "c"), "obsidian://new?vault=V&name=n&content=c")
    eq(A.daily("V"), "obsidian://adv-uri?daily=true&vault=V")
    eq(A.daily_append("V", "a b", False, "", True), "obsidian://adv-uri?daily=true&&mode=append&data=a%20b&vault=V&openmode=silent")
    eq(A.daily_append("V", "x", True, "Log", False), "obsidian://adv-uri?daily=true&&mode=prepend&data=x&vault=V&heading=Log")
    eq(A.task_uri("V", "Tasks/T.md", "- [ ] x", "H", True), "obsidian://adv-uri?mode=append&filepath=Tasks%2FT.md&data=-%20%5B%20%5D%20x&vault=V&heading=H&openmode=silent")
    eq(A.custom_uri("V", "a.md", "d", "prepend", "", False), "obsidian://adv-uri?filepath=a.md&vault=V&data=d&mode=prepend")
    eq(A.workspace_uri("V", "W 1"), "obsidian://adv-uri?vault=V&workspace=W%201")
    eq(A.newtab_uri("V", "a\\b.md"), "obsidian://advanced-uri?vault=V&filepath=a%2Fb.md&newpane=true")


# ═══ lines written through Advanced URI
def t_task_line():
    c = Ctx()
    eq(A.task_line("Buy milk", "2026-12-01", "#task", True, c), "- [ ] #task Buy milk 📅 2026-12-01 ➕ 2026-11-05")
    eq(A.task_line("Call {date}", "", "", False, c), "- [ ] Call 2026-11-05")
    eq(A.task_line("x", "soon", "#t", False, c), "- [ ] #t x 📅 soon")


def t_daily_data_uses_the_append_template():
    eq(A.daily_data("buy", "- {content}", Ctx()), "- buy")
    eq(A.daily_data("buy", "", Ctx()), "buy")


def t_pick_vault_rules():
    a, b = {"name": "A", "path": "/a"}, {"name": "B", "path": "/b"}
    both = {"A": True, "B": True}
    eq(A.pick_vault([a, b], "B", both), ("auto", b))
    eq(A.pick_vault([a, b], "A", {"A": False, "B": True}), ("missing", a))
    eq(A.pick_vault([a, b], "", {"A": False, "B": True}), ("auto", b))
    eq(A.pick_vault([a, b], "", both), ("list", [a, b]))
    eq(A.pick_vault([a, b], "zzz", both), ("list", [a, b]))
    eq(A.pick_vault([a, b], "", {"A": False, "B": False}), ("none", None))
    eq(A.pick_vault([], "", {}), ("none", None))


# ═══ create note
def never(name): raise AssertionError("confirm must not be asked")


def t_create_note_basic_with_tags_and_templates():
    with sandbox() as root:
        v = mk(root)
        out = A.create_note(v, P.defaults(), {"name": "Hello {date}", "path": "Notes/Sub", "content": "Body {time}", "tags": ["a", "d-{date}", ""]}, Ctx(), never)
        eq(out, {"saved": True, "rel": "Notes/Sub/Hello 2026-11-05.md"})
        eq(Path(v["path"], out["rel"]).read_text(), '---\ntags: ["a","d-2026-11-05"]\n---\nBody 14:03:09')
        eq(stat.S_IMODE(Path(v["path"], out["rel"]).stat().st_mode) & 0o600, 0o600)


def t_create_note_defaults_and_fill_flag():
    with sandbox() as root:
        v, p = mk(root), P.defaults()
        p["create"]["prefNoteContent"] = "tpl {date}"
        out = A.create_note(v, p, {"name": "", "path": "", "content": "", "tags": []}, Ctx(), never)
        eq((out["rel"], Path(v["path"], "Untitled.md").read_text()), ("Untitled.md", "tpl 2026-11-05"))
        p["create"]["fillFormWithDefaults"] = True
        out = A.create_note(v, p, {"name": "Second", "path": "", "content": "", "tags": []}, Ctx(), never)
        eq(Path(v["path"], "Second.md").read_text(), "")


def t_create_note_collision_asks_first():
    with sandbox() as root:
        v = mk(root)
        p, params = P.defaults(), {"name": "Same", "path": "", "content": "one", "tags": []}
        A.create_note(v, p, params, Ctx(), never)
        asked = []
        eq(A.create_note(v, p, {**params, "content": "two"}, Ctx(), lambda n: asked.append(n) or False)["saved"], False)
        eq((asked, Path(v["path"], "Same.md").read_text()), (["Same"], "one"))
        eq(A.create_note(v, p, {**params, "content": "two"}, Ctx(), lambda n: True)["saved"], True)
        eq(Path(v["path"], "Same.md").read_text(), "two")


def t_create_note_refuses_escapes_and_bad_names():
    with sandbox() as root:
        v, p = mk(root), P.defaults()
        (root / "outside").mkdir()
        os.symlink(root / "outside", Path(v["path"]) / "esc")
        base = {"name": "n", "path": "", "content": "c", "tags": []}
        raises(lambda: A.create_note(v, p, {**base, "path": "../x"}, Ctx(), never), "inside")
        raises(lambda: A.create_note(v, p, {**base, "path": "esc"}, Ctx(), never), "inside")
        for bad in ("a/b", ".hid", "a\x00b", "x" * 201, "a\nb"):
            raises(lambda bad=bad: A.create_note(v, p, {**base, "name": bad}, Ctx(), never), "name")
        eq(A.create_note(v, p, {**base, "path": "/Sub"}, Ctx(), never)["rel"], "Sub/n.md")
        eq(os.listdir(root / "outside"), [])


# ═══ append
def t_append_to_note():
    with sandbox() as root:
        v = mk(root, {"a.md": "x", "b.canvas": "{}"})
        A.append_to_note(v, "a.md", "y {date}", Ctx())
        eq(Path(v["path"], "a.md").read_text(), "x\ny 2026-11-05")
        raises(lambda: A.append_to_note(v, "b.canvas", "y", Ctx()), "Markdown")
        raises(lambda: A.append_to_note(v, "missing.md", "y", Ctx()), "missing.md")
        raises(lambda: A.append_to_note(v, "../a.md", "y", Ctx()), "inside")
        eq(Path(v["path"], "a.md").read_text(), "x\ny 2026-11-05")


def t_append_selected_text_template():
    with sandbox() as root:
        v = mk(root, {"a.md": "x"})
        A.append_selected(v, "a.md", "sel", "- {content}", Ctx())
        A.append_selected(v, "a.md", "two", "", Ctx())
        eq(Path(v["path"], "a.md").read_text(), "x\n- sel\ntwo")
        raises(lambda: A.append_selected(v, "a.md", "  \n", "", Ctx()), "No text selected")


# ═══ quick capture
def capture_prefs(**routes):
    p = P.defaults()
    p["capture"].update(routes)
    return p


def t_capture_appends_bullet_todo_and_indents_continuations():
    with sandbox() as root:
        v = mk(root, {"Daily/2026-11-05.md": "# d", "Tasks.md": "", "Shop.md": "milk"})
        p = capture_prefs(dailyNotePath="Daily/{date}.md", todoNotePath="Tasks.md", shoppingNotePath="Shop.md")
        A.quick_capture(v, p, "daily", "first\r\nsecond\nthird {date}", Ctx())
        A.quick_capture(v, p, "todo", "  buy bread  ", Ctx())
        A.quick_capture(v, p, "shopping", "eggs", Ctx())
        eq(Path(v["path"], "Daily/2026-11-05.md").read_text(), "# d\n- first\n  second\n  third 2026-11-05")
        eq(Path(v["path"], "Tasks.md").read_text(), "\n- [ ] buy bread")
        eq(Path(v["path"], "Shop.md").read_text(), "milk\n- eggs")


def t_capture_validation_matrix():
    with sandbox() as root:
        v = mk(root, {"ok.md": "", "note.txt": "", "dir.md/inner.md": ""})
        (root / "outside.md").write_text("x")
        os.symlink(root / "outside.md", Path(v["path"]) / "link.md")
        cap = lambda path, text="t", kind="todo": A.quick_capture(v, capture_prefs(todoNotePath=path, dailyNotePath=path, shoppingNotePath=path), kind, text, Ctx())
        raises(lambda: cap(""), "Configure a To Do path first.")
        raises(lambda: cap("", kind="daily"), "Configure a Daily Note path first.")
        raises(lambda: cap("", kind="shopping"), "Configure a Shopping path first.")
        raises(lambda: cap("ok.md", "  "), "Enter text before saving.")
        raises(lambda: cap("/etc/x.md"), "relative to the selected vault")
        raises(lambda: cap("note.txt"), "Markdown (.md) file")
        raises(lambda: cap("nothing.md"), "does not exist")
        raises(lambda: cap("../outside.md"), "stay inside the selected vault")
        raises(lambda: cap("link.md"), "stay inside the selected vault")
        raises(lambda: cap("dir.md"), "regular Markdown")
        eq(sorted(os.listdir(v["path"])), [".obsidian", "dir.md", "link.md", "note.txt", "ok.md"])
        eq((root / "outside.md").read_text(), "x")


# ═══ custom actions
def action(**kw): return {"id": "id-1", "title": "Log", "vaultName": "v", "path": "Notes/{date}.md", "template": "- {content}", "type": "capture", "mode": "append", "heading": "", "silent": False, **kw}


def t_custom_action_normalize():
    eq(A.normalize_action({"id": "i", "title": "T", "path": "p"})["mode"], "append")
    eq(A.normalize_action({"id": "i", "title": "T", "path": "p"})["type"], "capture")
    eq(A.normalize_action({"id": "i", "title": "T", "path": "p", "mode": "overwrite", "type": "template", "silent": True})["mode"], "overwrite")
    for bad in ({"title": "T", "path": "p"}, {"id": "i", "path": "p"}, {"id": "i", "title": "T"}, {"id": "i", "title": "T", "path": "p", "mode": "x"},
                {"id": "i", "title": "T", "path": "p", "type": "x"}, {"id": "i", "title": "T", "path": "p", "silent": "yes"}, "str", {"id": "i" * 500, "title": "T", "path": "p"}):
        assert A.normalize_action(bad) is None, bad


def t_custom_action_storage_roundtrip_and_import_export():
    with sandbox() as root:
        eq(A.load_actions(), [])
        A.save_action(action())
        A.save_action(action(title="Log 2"))
        A.save_action(action(id="id-2", title="Other"))
        eq([a["title"] for a in A.load_actions()], ["Log 2", "Other"])
        f = root / "data/zunder-obsidian/custom-actions.json"
        eq(stat.S_IMODE(f.stat().st_mode), 0o600)
        A.delete_action("id-1")
        eq([a["id"] for a in A.load_actions()], ["id-2"])
        exported = A.export_actions()
        eq(json.loads(exported), A.load_actions())
        count = A.import_actions(json.dumps([action(id="id-9", title="New"), {"id": "bad"}, action(id="id-2", title="Replaced")]))
        eq(count, 2)
        eq([(a["id"], a["title"]) for a in A.load_actions()], [("id-2", "Replaced"), ("id-9", "New")])
        raises(lambda: A.import_actions("not json"), "Invalid JSON")
        raises(lambda: A.import_actions('{"a": 1}'), "Invalid JSON")
        f.write_text("{broken")
        raises(A.load_actions, "custom-actions.json")
        raises(lambda: A.save_action(action()), "custom-actions.json")
        eq(f.read_text(), "{broken")


def t_custom_action_uri():
    c = Ctx(clip="CLIP")
    eq(A.action_uri(action(), "Hi there", c), "obsidian://adv-uri?filepath=Notes%2F2026-11-05.md&vault=v&data=-%20Hi%20there&mode=append")
    eq(A.action_uri(action(path="Inbox/{content}", template="{content}"), "# My [[Note]]\nbody", c), "obsidian://adv-uri?filepath=Inbox%2FMy_Note.md&vault=v&data=%23%20My%20%5B%5BNote%5D%5D%0Abody&mode=append")
    eq(A.action_uri(action(path="plain", mode="prepend", heading="H", silent=True), "x", c), "obsidian://adv-uri?filepath=plain.md&vault=v&data=-%20x&mode=prepend&heading=H&openmode=silent")
    eq(A.action_uri(action(type="template", template="{clipboard}"), "edited {date}", c), "obsidian://adv-uri?filepath=Notes%2F2026-11-05.md&vault=v&data=edited%202026-11-05&mode=append")
    eq(A.prefill_text(action(type="template", template="## {date}\n- "), Ctx()), "## 2026-11-05\n- ")
    raises(lambda: A.action_uri(action(path="../x"), "t", c), "inside")
    raises(lambda: A.action_uri(action(path="/abs.md"), "t", c), "inside")
