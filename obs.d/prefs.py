# obs preferences: ~/.config/zunder/obsidian.toml, Raycast's preference names and defaults, every mistake is an error row.
import copy, json, tomllib

import core as C

ACTIONS = ("quicklook", "obsidian", "newpane", "defaultapp")
APPEND = {"appendTemplate": ("str", ""), "appendSelectedTemplate": ("str", "")}
OPEN = {"primaryAction": ("enum", "quicklook", ACTIONS)}
LIST_VIEW = {"showDetail": ("bool", True), "showMetadata": ("bool", False), "searchContent": ("bool", False)}
GLOBAL = {"vaultPath": ("list", []), "configFileName": ("str", ".obsidian"), "excludedFolders": ("list", []),
          "removeYAML": ("bool", False), "removeLatex": ("bool", False), "removeLinks": ("bool", False)}
SECTIONS = {
    "search": {**APPEND, **LIST_VIEW, "fuzzySearch": ("bool", False), **OPEN},
    "starred": {**APPEND, **LIST_VIEW, **OPEN},
    "random": {**APPEND, **OPEN},
    "media": {"excludedFolders": ("list", []), "imageSize": ("enum", "medium", ("small", "medium", "large"))},
    "daily": {"appendTemplate": ("str", ""), "vaultName": ("str", ""), "heading": ("str", ""), "prepend": ("bool", False), "silent": ("bool", True)},
    "dailynote": {"vaultName": ("str", "")},
    "task": {"notePath": ("str", ""), "noteTag": ("str", "#task"), "creationDate": ("bool", False), "vaultName": ("str", ""), "heading": ("str", ""), "silent": ("bool", True)},
    "create": {"blankNote": ("bool", False), "focusContentArea": ("bool", False), "openOnCreate": ("bool", True), "prefPath": ("str", ""),
               "prefNoteName": ("str", "Untitled"), "prefNoteContent": ("str", ""), "fillFormWithDefaults": ("bool", False), "prefTag": ("str", ""),
               "tags": ("list", []), "folderActions": ("list", [])},
    "capture": {"vaultName": ("str", ""), "dailyNotePath": ("str", ""), "todoNotePath": ("str", ""), "shoppingNotePath": ("str", "")},
}
MAX_FILE = 1 << 20


def defaults():
    out = {"global": {k: copy.deepcopy(spec[1]) for k, spec in GLOBAL.items()}}
    for name, keys in SECTIONS.items(): out[name] = {k: copy.deepcopy(spec[1]) for k, spec in keys.items()}
    return out
def check_value(where, key, spec, value):
    kind = spec[0]
    if kind == "bool":
        if not isinstance(value, bool): raise C.Err(f"obsidian.toml: {where}{key} must be true or false")
        return value
    if kind == "str":
        if not isinstance(value, str): raise C.Err(f"obsidian.toml: {where}{key} must be text")
        return value
    if kind == "enum":
        if value not in spec[2]: raise C.Err(f"obsidian.toml: {where}{key} must be one of {', '.join(spec[2])}")
        return value
    items = value.split(",") if isinstance(value, str) else value
    if not isinstance(items, list) or not all(isinstance(i, str) for i in items): raise C.Err(f"obsidian.toml: {where}{key} must be text or a list of text")
    return [i.strip() for i in items if i.strip()]
def fill(target, table, schema, where):
    for key, value in table.items():
        if key not in schema: raise C.Err(f"obsidian.toml: unknown key {key}{' in ' + where.strip() if where else ''} (see `obs settings`)")
        target[key] = check_value(where, key, schema[key], value)
def load():
    out, path = defaults(), C.config_path()
    try:
        with open(path, "rb") as f: raw = f.read(MAX_FILE + 1)
    except FileNotFoundError: return out
    except OSError as e: raise C.Err(f"obsidian.toml unreadable: {e}") from None
    if len(raw) > MAX_FILE: raise C.Err(f"obsidian.toml is too large (fix {path})")
    try: data = tomllib.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as e: raise C.Err(f"obsidian.toml: {e} (fix {path})") from None
    fill(out["global"], {k: v for k, v in data.items() if not isinstance(v, dict)}, GLOBAL, "")
    for name, table in ((k, v) for k, v in data.items() if isinstance(v, dict)):
        if name not in SECTIONS: raise C.Err(f"obsidian.toml: unknown section {name} (see `obs settings`)")
        fill(out[name], table, SECTIONS[name], f"[{name}] ")
    return out
def template_text():
    lines = ["# obsidian.toml: the Raycast Obsidian preferences for the zunder `obs` plugin. Every key is optional; the lines below show the defaults.",
             "# Lists can be written as [\"a\", \"b\"] or \"a, b\". Edit, save, and the next `obs` query uses it.", ""]
    for key, spec in GLOBAL.items(): lines.append(f"# {key} = {json.dumps(spec[1])}")
    for name, keys in SECTIONS.items():
        lines += ["", f"[{name}]"] + [f"# {key} = {json.dumps(spec[1])}" for key, spec in keys.items()]
    return "\n".join(lines) + "\n"
