# obs forms: Raycast's forms as query syntax with a live "will do" row: create note, append, daily, task, quick capture, custom actions.
import json, shlex, uuid

import actions as A
import core as C
import rows as W
import textops as X
import vault as V
from rows import R

ACTION_KEYS = ("path", "template", "vault", "type", "mode", "heading", "silent", "description", "id")
SILENT = {"true": True, "false": False, "yes": True, "no": False, "1": True, "0": False}


def need_plugins_row(names, what): return R("Required plugins not installed or enabled", f"{what} in: {', '.join(names) or 'any vault'} (see obsidian.toml / Obsidian settings)", {"fill": "obs "}, "setup", W.G_ERR)
def qualifying(env, core_plugin=None):
    ok, errors = {}, []
    for v in env.vaults:
        try: ok[v["name"]] = env.can(v, core_plugin)
        except C.Err as e:
            errors.append(W.err_row(str(e)))
            ok[v["name"]] = False
    return ok, errors


# ═══ daily note
def daily_view(env, q):
    text, cfg = q.strip(), env.prefs["daily"]
    ok, errors = qualifying(env, "daily-notes")
    kind, target = A.pick_vault(env.vaults, cfg["vaultName"] if text else env.prefs["dailynote"]["vaultName"], ok)
    if kind in ("none", "missing"): return errors + [need_plugins_row([v["name"] for v in env.vaults] if kind == "none" else [target["name"]], "Advanced URI (community) and Daily notes (core)")]
    rows = []
    for v in ([target] if kind == "auto" else target):
        if not text: rows.append(R("Open Daily Note", v["name"], W.run_action("--daily", v["path"]), "", W.G_DAILY))
        else:
            data = A.daily_data(text, cfg["appendTemplate"], env.preview_ctx)
            how = ("prepend" if cfg["prepend"] else "append") + (f" under {cfg['heading']}" if cfg["heading"] else "") + (", silent" if cfg["silent"] else "")
            rows.append(R(f"Append to Daily Note: {data}", f"{v['name']} · {how}", W.run_action("--daily-append", v["path"], text), "", W.G_DAILY))
    return errors + rows


# ═══ create note: new <name> [@folder] [#tag ...] [-- content]
def parse_new(q):
    head, _, content = (q + " ").partition(" -- ")
    name, path, tags = [], None, []
    for w in head.split():
        if w.startswith("@") and len(w) > 1: path = w[1:]
        elif w.startswith("#") and len(w) > 1: tags.append(w[1:])
        else: name.append(w)
    return {"name": " ".join(name), "path": path, "tags": tags, "content": content.rstrip() if content else ""}
def new_view(env, q):
    if not env.vaults: return [R("No Obsidian vault found", "set vaultPath in obsidian.toml", W.run_action("--settings"), "settings", W.G_VAULT)]
    cfg, p = env.prefs["create"], parse_new(q)
    head_q, _, content_q = (q + " ").partition(" -- ")
    head_q, content_q = head_q.strip(), content_q.strip()
    path = cfg["prefPath"] if p["path"] is None else p["path"]
    tags = p["tags"] or ([cfg["prefTag"]] if cfg["prefTag"] else [])
    name_shown = X.apply_templates(p["name"] or cfg["prefNoteName"], "", env.preview_ctx)
    rows = []
    for v in env.vaults:
        if cfg["blankNote"] and len(env.vaults) == 1:
            try: A.check_name(p["name"] or "Blank Note")
            except C.Err as e: return [W.err_row(str(e), "obs new ")]
            rows.append(R("Create Blank Note", v["name"], {"run": f"xdg-open {shlex.quote(A.new_note(v['name'], p['name'] or 'Blank Note', ''))}"}, "blank", W.G_NEW))
            break
        payload = lambda folder: json.dumps({"name": p["name"], "path": folder, "content": p["content"], "tags": tags, "open": cfg["openOnCreate"]}, ensure_ascii=False)
        where = "/".join(x for x in (v["name"] if env.many else "", path) if x)
        extra = f"tags {', '.join(tags)}" if tags else ""
        folder_actions = [W.verb(f"Create in {f}", "--create", v["path"], payload(f)) for f in cfg["folderActions"]]
        tag_actions = [{"title": f"Add tag {t}", "fill": "obs new " + (head_q + f" #{t}" + (" -- " + content_q if content_q else "")).strip() + " "} for t in cfg["tags"] if t not in tags]
        rows.append(R(f'Create "{name_shown}"', " · ".join(x for x in (where, extra, p["content"][:80]) if x), W.run_action("--create", v["path"], payload(path)), "new", W.G_NEW, folder_actions + tag_actions))
    return rows


# ═══ append to a note: append <abs path> <text>
def append_view(env, rest):
    best = None
    for vault in env.vaults:
        for note in V.load_notes(vault, env.prefs):
            if (rest == note["path"] or rest.startswith(note["path"] + " ")) and (not best or len(note["path"]) > len(best[1]["path"])): best = (vault, note)
    if not best: return [W.err_row("That note is not in a vault (any more)")]
    vault, note = best
    text = rest[len(note["path"]) + 1:]
    if not text.strip(): return [R(f"Append to {note['title']}", "type the text to append (templates like {date} work)", {"fill": f"obs append {note['path']} "}, "append", W.G_NEW)]
    return [R(f"Append to {note['title']}: {X.apply_templates(text, '', env.preview_ctx)}", vault["name"], W.run_action("--append", vault["path"], note["rel"], text), "append", W.G_NEW)]


# ═══ task: task <text> [-- due]
def task_view(env, q):
    cfg = env.prefs["task"]
    text, _, due = (q + " ").partition(" -- ")
    if not cfg["notePath"].strip(): return [R("No path provided", "set notePath under [task] in obsidian.toml (Enter opens it)", W.run_action("--settings"), "setup", W.G_ERR)]
    if not text.strip(): return [R("Append Task", "type the task, then optionally -- <due date>", {"fill": "obs task "}, "", W.G_TASK)]
    ok, errors = qualifying(env)
    kind, target = A.pick_vault(env.vaults, cfg["vaultName"], ok)
    if kind in ("none", "missing"): return errors + [need_plugins_row([v["name"] for v in env.vaults], "Advanced URI (community)")]
    line = A.task_line(text.strip(), due.strip(), cfg["noteTag"], cfg["creationDate"], env.preview_ctx)
    return [R(f"Append Task: {line[6:]}", f"{v['name']} · {cfg['notePath']}", W.run_action("--task", v["path"], json.dumps({"text": text.strip(), "due": due.strip()}, ensure_ascii=False)), "", W.G_TASK)
            for v in ([target] if kind == "auto" else target)]


# ═══ quick capture: capture daily|todo|shopping <text>
def capture_view(env, q):
    cfg, words = env.prefs["capture"], q.split(None, 1)
    if not env.vaults: return [R("No Obsidian vault found", "set vaultPath in obsidian.toml", W.run_action("--settings"), "settings", W.G_VAULT)]
    vault = next((v for v in env.vaults if cfg["vaultName"] and v["name"] == cfg["vaultName"]), env.vaults[0])
    kind = words[0].lower() if words and words[0].lower() in A.CAPTURE_TITLES else None
    text = words[1] if kind and len(words) > 1 else ("" if kind else q.strip())
    rows = []
    for k, title in A.CAPTURE_TITLES.items():
        if kind and k != kind: continue
        key = A.CAPTURE_KEYS[k]
        if not cfg[key].strip(): rows.append(R(f"Configure the {title} path first", f"set {key} under [capture] in obsidian.toml (Enter opens it)", W.run_action("--settings"), "setup", W.G_ERR)); continue
        if not text: rows.append(R(f"Capture to {title}", f"{vault['name']} · {cfg[key]}", {"fill": f"obs capture {k} "}, k, W.G_CAPTURE)); continue
        rows.append(R(f"Capture to {title}: {X.apply_templates(text, '', env.preview_ctx)}", f"{vault['name']} · {cfg[key]}", W.run_action("--capture", vault["path"], k, text), k, W.G_CAPTURE))
    return rows


# ═══ custom actions: actions [title [text]] | new <title> key=value ... | import | export
def parse_action(rest, env, existing=None):
    try: tokens = shlex.split(rest)
    except ValueError as e: raise C.Err(f"cannot read the action: {e}") from None
    title, data = [], {}
    for t in tokens:
        key, eq, value = t.partition("=")
        if eq and key in ACTION_KEYS: data[key] = SILENT.get(value.lower()) if key == "silent" else value
        else: title.append(t)
    if "silent" in data and data["silent"] is None: raise C.Err("silent must be true or false")
    action = A.normalize_action({"id": data.pop("id", None) or str(uuid.uuid4()), "title": " ".join(title), "vaultName": data.pop("vault", env.vaults[0]["name"] if env.vaults else ""),
                                 **data})
    if not action: raise C.Err("invalid action: a title and path=<file in the vault> are required; type is capture|template, mode is append|prepend|overwrite")
    if action["vaultName"] and env.vaults and action["vaultName"] not in [v["name"] for v in env.vaults]: raise C.Err(f"no vault is called {action['vaultName']!r}")
    return action
def edit_text(a):
    parts = [shlex.quote(a["title"]), f"id={shlex.quote(a['id'])}", f"vault={shlex.quote(a['vaultName'])}", f"path={shlex.quote(a['path'])}", f"template={shlex.quote(a['template'])}",
             f"type={a['type']}", f"mode={a['mode']}", f"heading={shlex.quote(a['heading'])}", f"silent={'true' if a['silent'] else 'false'}"]
    return "obs actions new " + " ".join(parts)
def action_row(a, env):
    fill = f"obs actions {a['title']} " + (A.prefill_text(a, env.preview_ctx) if a["type"] == "template" else "")
    return R(a["title"], f"{a['vaultName']} · {a['path']} · {a['mode']}" + (f" · {a['description']}" if a.get("description") else ""), {"fill": fill}, a["type"], W.G_ACTION,
             [{"title": "Edit Action", "fill": edit_text(a)}, W.verb("Delete Action", "--delete-action", a["id"], then="obs actions "),
              {"title": "Copy Quicklink Command", "copy": f"{shlex.quote(W.zunder_cmd())} show {shlex.quote('obs actions ' + a['title'] + ' ')}"}])
def actions_view(env, q):
    word, _, rest = q.strip().partition(" ")
    if word == "import": return [R("Import actions from the clipboard", "merges by id; asks first", W.run_action("--import-actions", then="obs actions "), "import", W.G_ACTION)]
    if word == "export": return [R("Copy all actions as JSON", "the same format Raycast uses", W.run_action("--export-actions"), "export", W.G_ACTION)]
    if word == "new":
        try: a = parse_action(rest, env)
        except C.Err as e: return [W.err_row(str(e), "obs actions new ")]
        known = any(x["id"] == a["id"] for x in A.load_actions())
        return [R(f"{'Update' if known else 'Create'} action: {a['title']}", f"{a['vaultName']} · {a['path']} · {a['mode']} · {a['type']}", W.run_action("--save-action", json.dumps(a, ensure_ascii=False), then="obs actions "), "save", W.G_ACTION)]
    actions, text = A.load_actions(), q.strip()
    match = max((a for a in actions if text.casefold() == a["title"].casefold() or text.casefold().startswith(a["title"].casefold() + " ")), key=lambda a: len(a["title"]), default=None)
    if match:
        body = text[len(match["title"]):].strip()
        if not body: return [action_row(match, env)]
        return [R(f"Run {match['title']}: {body[:80]}", f"{match['vaultName']} · {match['path']} · {match['mode']}", W.run_action("--run-action", match["id"], body), match["type"], W.G_ACTION)]
    head = [R("Create New Action", "actions new <title> path=<file> template=\"- {content}\" ...", {"fill": "obs actions new "}, "new", W.G_NEW),
            R("Import Actions", "from the clipboard", {"fill": "obs actions import "}, "import", W.G_ACTION), R("Export Actions", "to the clipboard", {"fill": "obs actions export "}, "export", W.G_ACTION)] if not text else []
    shown = [a for a in actions if all(w.lower() in (a["title"] + " " + a["path"]).lower() for w in text.split())]
    empty = R(f'No custom action matches "{text}"' if text else "No custom actions yet", "create one with: actions new <title> path=<file in the vault>", {"fill": "obs actions new "}, "", W.G_ACTION)
    return head + ([action_row(a, env) for a in shown] or [empty])
