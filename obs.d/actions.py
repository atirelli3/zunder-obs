# obs actions: the URIs Raycast opens, create note, append, daily/task lines, quick capture, custom actions, vault picking.
import json, os, re

import core as C
import textops as X
import vault as V

MODES, KINDS = ("append", "prepend", "overwrite"), ("capture", "template")
MAX_NAME_BYTES, MAX_ACTIONS = 200, 200
CAPTURE_TITLES = {"daily": "Daily Note", "todo": "To Do", "shopping": "Shopping"}
CAPTURE_KEYS = {"daily": "dailyNotePath", "todo": "todoNotePath", "shopping": "shoppingNotePath"}


# ═══ URIs (JS encodeURIComponent; `daily=true&&mode` and `advanced-uri` + `newpane` are Raycast's exact strings)
def e(s): return C.encode(s)
def open_path(path): return "obsidian://open?path=" + e(path)
def open_vault(name): return "obsidian://open?vault=" + e(name)
def new_note(vault, name, content): return f"obsidian://new?vault={e(vault)}&name={e(name)}&content={e(content)}"
def tail(heading, silent): return (f"&heading={e(heading)}" if heading else "") + ("&openmode=silent" if silent else "")
def daily(vault): return f"obsidian://adv-uri?daily=true&vault={e(vault)}"
def daily_append(vault, data, prepend, heading, silent):
    return f"obsidian://adv-uri?daily=true&&mode={'prepend' if prepend else 'append'}&data={e(data)}&vault={e(vault)}" + tail(heading, silent)
def task_uri(vault, filepath, data, heading, silent): return f"obsidian://adv-uri?mode=append&filepath={e(filepath)}&data={e(data)}&vault={e(vault)}" + tail(heading, silent)
def custom_uri(vault, filepath, data, mode, heading, silent): return f"obsidian://adv-uri?filepath={e(filepath)}&vault={e(vault)}&data={e(data)}&mode={mode}" + tail(heading, silent)
def workspace_uri(vault, workspace): return f"obsidian://adv-uri?vault={e(vault)}&workspace={e(workspace)}"
def newtab_uri(vault, rel): return f"obsidian://advanced-uri?vault={e(vault)}&filepath={e(rel.replace(chr(92), '/'))}&newpane=true"


# ═══ lines and vault picking for the Advanced URI commands
def today(ctx): return X.luxon_format(ctx.now, "yyyy") + "-" + X.luxon_format(ctx.now, "MM") + "-" + X.luxon_format(ctx.now, "dd")
def task_line(text, due, tag, creation, ctx):
    return "- [ ] " + (tag + " " if tag else "") + X.apply_templates(text, "", ctx) + (f" 📅 {due}" if due else "") + (f" ➕ {today(ctx)}" if creation else "")
def daily_data(text, template, ctx): return X.apply_templates(text, template, ctx)
def pick_vault(vaults, preferred, qualifies):
    named = next((v for v in vaults if preferred and v["name"] == preferred), None)
    if named: return ("auto", named) if qualifies.get(named["name"]) else ("missing", named)
    ok = [v for v in vaults if qualifies.get(v["name"])]
    if not ok: return "none", None
    return ("auto", ok[0]) if len(ok) == 1 else ("list", ok)


# ═══ create note (Raycast api/create-note.ts, order of steps kept; escapes and bad names refused)
def properties(tags):
    tags = [t for t in tags if t]
    return "---\ntags: [" + ",".join(json.dumps(t, ensure_ascii=False) for t in tags) + "]\n---\n" if tags else ""
def check_name(name):
    if not name.strip() or "/" in name or any(ord(c) < 32 or ord(c) == 127 for c in name) or name.startswith(".") or len(name.encode("utf-8")) > MAX_NAME_BYTES:
        raise C.Err(f"invalid note name {name[:40]!r}: it must be text without / or control characters, not start with a dot, at most {MAX_NAME_BYTES} bytes")
def create_note(vault, prefs, params, ctx, confirm):
    cfg = prefs["create"]
    content = params["content"]
    if not cfg["fillFormWithDefaults"] and not content: content = cfg["prefNoteContent"]
    tags = [X.apply_templates(t, "", ctx) for t in params["tags"]]
    content = properties(tags) + X.apply_templates(content, "", ctx)
    name = X.apply_templates(params["name"] or cfg["prefNoteName"], "", ctx)
    check_name(name)
    rel = "/".join(p for p in [params["path"].replace("\\", "/").strip("/"), name + ".md"] if p)
    target = V.resolve_inside(vault["path"], rel)
    V.check_note_target(vault["path"], rel, target)
    rel = V.rel_of(vault["path"], target)
    if target.exists() and not confirm(name): return {"saved": False, "rel": rel}
    target.parent.mkdir(parents=True, exist_ok=True)
    C.write_atomic(target, content, 0o644)
    return {"saved": True, "rel": rel}


# ═══ append to an existing note (Raycast: appendFileSync(path, "\n" + content)); quick capture
def append_line(path, text):
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_NOFOLLOW)
    try: os.write(fd, ("\n" + text).encode("utf-8"))
    finally: os.close(fd)
def append_to_note(vault, rel, text, ctx, templated=True):
    target = V.resolve_inside(vault["path"], rel)
    if target.suffix != ".md": raise C.Err("only Markdown (.md) notes can be appended to")
    V.check_note_target(vault["path"], rel, target)
    if not target.is_file(): raise C.Err(f"{rel} does not exist")
    append_line(target, X.apply_templates(text, "", ctx) if templated else text)
    return target
def append_selected(vault, rel, selection, template, ctx):
    if not selection.strip(): raise C.Err("No text selected")
    marker = "\x00"
    line = X.apply_templates("", (template or "{content}").replace("{content}", marker), ctx).replace(marker, selection.replace("\x00", ""))
    return append_to_note(vault, rel, line, ctx, templated=False)
def quick_capture(vault, prefs, kind, text, ctx):
    route = prefs["capture"][CAPTURE_KEYS[kind]].strip()
    if not route: raise C.Err(f"Configure a {CAPTURE_TITLES[kind]} path first.")
    rel = X.apply_templates("", route, ctx)
    if os.path.isabs(rel): raise C.Err("The capture file path must be relative to the selected vault.")
    if not rel.lower().endswith(".md"): raise C.Err("The capture file must be a Markdown (.md) file.")
    root = os.path.realpath(vault["path"])
    target = os.path.realpath(os.path.join(root, rel))
    if not os.path.lexists(target): raise C.Err(f"The capture file does not exist: {rel} (Quick Capture never creates files)")
    if target != root and not target.startswith(root + os.sep): raise C.Err("The capture file must stay inside the selected vault.")
    if not os.path.isfile(target) or not target.lower().endswith(".md"): raise C.Err("The capture file must be an existing regular Markdown (.md) file.")
    body = X.apply_templates(text.strip(), "", ctx).strip()
    if not body: raise C.Err("Enter text before saving.")
    append_line(target, ("- [ ] " if kind == "todo" else "- ") + re.sub(r"\r?\n", "\n  ", body))
    return target


# ═══ custom append actions (Raycast: LocalStorage key obsidian_custom_actions, same array shape for import/export)
def actions_path(): return C.data_dir() / "custom-actions.json"
def normalize_action(d):
    if not isinstance(d, dict): return None
    def text(key, default="", limit=1000):
        v = d.get(key, default)
        return v if isinstance(v, str) and len(v) <= limit else None
    ident, title, path = text("id", "", 100), text("title", "", 200), text("path", "", 500)
    vault_name, heading, template = text("vaultName", "", 200), text("heading", "", 500), text("template", "{content}")
    mode, kind, silent = d.get("mode", "append"), d.get("type", "capture"), d.get("silent", False)
    if not ident or not title or not path or None in (vault_name, heading, template) or mode not in MODES or kind not in KINDS or not isinstance(silent, bool): return None
    out = {"id": ident, "title": title}
    if isinstance(d.get("description"), str) and len(d["description"]) <= 1000: out["description"] = d["description"]
    return {**out, "vaultName": vault_name, "path": path, "template": template, "type": kind, "mode": mode, "heading": heading, "silent": silent}
def load_actions():
    data = C.read_json(actions_path())
    if data is None: return []
    items = [normalize_action(x) for x in data] if isinstance(data, list) else None
    if items is None or None in items: raise C.Err(f"custom-actions.json has invalid content (fix or delete {actions_path()})")
    return items
def upsert(items, action):
    if any(a["id"] == action["id"] for a in items): return [action if a["id"] == action["id"] else a for a in items]
    return items + [action]
def cap(items):
    if len(items) > MAX_ACTIONS: raise C.Err(f"too many custom actions (at most {MAX_ACTIONS})")
    return items
def check_list(data):
    if not isinstance(data, list): raise C.Err(f"custom-actions.json has invalid content (fix or delete {actions_path()})")
    return data
def save_action(action):
    action = normalize_action(action)
    if action is None: raise C.Err("invalid custom action")
    C.locked_update(actions_path(), lambda items: cap(upsert(check_list(items), action)), [])
def delete_action(ident): C.locked_update(actions_path(), lambda items: [a for a in check_list(items) if a.get("id") != ident], [])
def export_actions(): return json.dumps(load_actions(), indent=2, ensure_ascii=False)
def import_actions(text):
    try: data = json.loads(text)
    except (ValueError, RecursionError): raise C.Err("Invalid JSON: the clipboard does not hold an exported action list") from None
    if not isinstance(data, list): raise C.Err("Invalid JSON: expected an array of actions")
    valid = [a for a in (normalize_action(x) for x in data) if a]
    def merge(items):
        for a in valid: items = upsert(check_list(items), a)
        return cap(items)
    if valid: C.locked_update(actions_path(), merge, [])
    return len(valid)
def check_rel(path):
    if not path or os.path.isabs(path) or "\x00" in path or ".." in path.replace("\\", "/").split("/"): raise C.Err(f"{path!r} is not a path inside the vault")
    return path
def prefill_text(action, ctx): return X.apply_templates("", action["template"], ctx)
def action_uri(action, text, ctx, vault_name=None):
    final = X.apply_templates("", text, ctx) if action["type"] == "template" else X.apply_templates(text, action["template"], ctx)
    path = X.apply_templates(X.action_slug(text) if "{content}" in action["path"] else "", action["path"], ctx)
    check_rel(path)
    if not path.lower().endswith(".md"): path += ".md"
    return custom_uri(vault_name or action["vaultName"], path, final, action["mode"], action["heading"], action["silent"])
