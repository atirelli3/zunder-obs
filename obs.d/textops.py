# obs text operations: the Raycast template engine (luxon tokens), content filters, callouts, YAML tags. Pure functions.
import bisect, datetime, locale, os, re
from zoneinfo import ZoneInfo

import core as C

TOKENS = ("S", "u", "SSS", "s", "ss", "uu", "uuu", "m", "mm", "h", "hh", "H", "HH", "Z", "ZZ", "ZZZ", "ZZZZ", "ZZZZZ", "z", "a", "d", "dd", "c", "ccc",
          "cccc", "ccccc", "E", "EEE", "EEEE", "EEEEE", "L", "LL", "LLL", "LLLL", "LLLLL", "M", "MM", "MMM", "MMMM", "MMMMM", "y", "yy", "yyyy",
          "yyyyyy", "G", "GG", "GGGGG", "kk", "kkkk", "W", "WW", "n", "nn", "ii", "iiii", "o", "ooo", "q", "qq", "X", "x")
JS_DOT = r"[^\n\r\u2028\u2029]"
YAML_RE = re.compile(rf"---(?:{JS_DOT}|\n)*?---")
LATEX_BLOCK_RE = re.compile(rf"\$\$(?:{JS_DOT}|\n)*?\$\$")
LATEX_INLINE_RE = re.compile(rf"\$(?:{JS_DOT}|\n)*?\$")
FRONTMATTER_RE = re.compile(r"^---\s*\n([\s\S]*?)\n---", re.M)
INLINE_TAG_RE = re.compile(r"#[a-zA-Z_0-9/-]+")
CALLOUT_RE = re.compile(r"^>\s*\[!([^\]]+)\]\s*(.*)$")
SYSTEM_TOKENS = ("{clipboard}", "{clip}", "{selection}", "{selected}")
EMOJI = {"note": "📝", "abstract": "📄", "summary": "📄", "tldr": "📄", "info": "ℹ️", "todo": "☑️", "tip": "💡", "hint": "💡", "important": "❗",
         "success": "✅", "check": "✅", "done": "✅", "question": "❓", "help": "❓", "faq": "❓", "warning": "⚠️", "caution": "⚠️", "attention": "⚠️",
         "failure": "❌", "fail": "❌", "missing": "❌", "danger": "⚡", "error": "❌", "bug": "🐛", "example": "📖", "quote": "💬", "cite": "💬"}


# ═══ luxon tokens
def use_locale(name):
    try: locale.setlocale(locale.LC_TIME, name)
    except locale.Error: pass
use_locale("")


def zone_name():
    tz = os.environ.get("TZ", "").lstrip(":")
    if tz:
        try: ZoneInfo(tz); return tz
        except Exception: pass
    target = os.path.realpath("/etc/localtime")
    return target.split("zoneinfo/", 1)[1] if "zoneinfo/" in target else None
def now():
    name = zone_name()
    try: return datetime.datetime.now(ZoneInfo(name)) if name else datetime.datetime.now().astimezone()
    except Exception: return datetime.datetime.now().astimezone()
def offset_minutes(dt): return int((dt.utcoffset() or datetime.timedelta(0)).total_seconds() // 60)
def offset_text(dt, mode):
    m = offset_minutes(dt)
    sign, h, mm = "-" if m < 0 else "+", abs(m) // 60, abs(m) % 60
    if mode == "narrow": return f"{sign}{h}" + (f":{mm:02d}" if mm else "")
    return f"{sign}{h:02d}{':' if mode == 'ZZ' else ''}{mm:02d}"
def hour12(dt): return dt.hour % 12 or 12
def iso(dt): return dt.isocalendar()
def formats(dt):
    ms, y = dt.microsecond // 1000, dt.year
    return {"S": lambda: str(ms), "u": lambda: f"{ms:03d}", "SSS": lambda: f"{ms:03d}", "uu": lambda: f"{ms // 10:02d}", "uuu": lambda: str(ms // 100),
            "s": lambda: str(dt.second), "ss": lambda: f"{dt.second:02d}", "m": lambda: str(dt.minute), "mm": lambda: f"{dt.minute:02d}",
            "h": lambda: str(hour12(dt)), "hh": lambda: f"{hour12(dt):02d}", "H": lambda: str(dt.hour), "HH": lambda: f"{dt.hour:02d}",
            "Z": lambda: offset_text(dt, "narrow"), "ZZ": lambda: offset_text(dt, "ZZ"), "ZZZ": lambda: offset_text(dt, "ZZZ"),
            "ZZZZ": lambda: dt.tzname() or "", "ZZZZZ": lambda: dt.tzname() or "", "z": lambda: getattr(dt.tzinfo, "key", None) or dt.tzname() or "UTC",
            "a": lambda: "AM" if dt.hour < 12 else "PM", "d": lambda: str(dt.day), "dd": lambda: f"{dt.day:02d}",
            "c": lambda: str(iso(dt)[2]), "E": lambda: str(iso(dt)[2]), "ccc": lambda: dt.strftime("%a"), "EEE": lambda: dt.strftime("%a"),
            "cccc": lambda: dt.strftime("%A"), "EEEE": lambda: dt.strftime("%A"), "ccccc": lambda: dt.strftime("%A")[:1], "EEEEE": lambda: dt.strftime("%A")[:1],
            "L": lambda: str(dt.month), "M": lambda: str(dt.month), "LL": lambda: f"{dt.month:02d}", "MM": lambda: f"{dt.month:02d}",
            "LLL": lambda: dt.strftime("%b"), "MMM": lambda: dt.strftime("%b"), "LLLL": lambda: dt.strftime("%B"), "MMMM": lambda: dt.strftime("%B"),
            "LLLLL": lambda: dt.strftime("%B")[:1], "MMMMM": lambda: dt.strftime("%B")[:1],
            "y": lambda: str(y), "yy": lambda: f"{y % 100:02d}", "yyyy": lambda: f"{y:04d}", "yyyyyy": lambda: f"{y:06d}",
            "G": lambda: "AD", "GG": lambda: "Anno Domini", "GGGGG": lambda: "A",
            "kk": lambda: f"{iso(dt)[0] % 100:02d}", "kkkk": lambda: f"{iso(dt)[0]:04d}", "ii": lambda: f"{iso(dt)[0] % 100:02d}", "iiii": lambda: f"{iso(dt)[0]:04d}",
            "W": lambda: str(iso(dt)[1]), "WW": lambda: f"{iso(dt)[1]:02d}", "n": lambda: str(iso(dt)[1]), "nn": lambda: f"{iso(dt)[1]:02d}",
            "o": lambda: str(dt.timetuple().tm_yday), "ooo": lambda: f"{dt.timetuple().tm_yday:03d}",
            "q": lambda: str((dt.month - 1) // 3 + 1), "qq": lambda: f"{(dt.month - 1) // 3 + 1:02d}",
            "X": lambda: str(int(dt.timestamp())), "x": lambda: str(int(dt.timestamp()) * 1000 + ms)}
def luxon_format(dt, token): return formats(dt)[token]()


# ═══ templates: Raycast's applyTemplates(content, template), quirks included
class SystemCtx:
    preview = False
    def __init__(self): self.now = now()
    def clipboard(self): return self._read(["wl-paste", "--no-newline"])
    def selection(self): return self._read(["wl-paste", "--primary", "--no-newline"])
    def _read(self, argv):
        out = C.run(argv)
        if out.returncode == 0: return out.stdout
        if "nothing is copied" in out.stderr.lower() or "no selection" in out.stderr.lower(): return ""
        raise C.Err(f"{argv[0]} failed: {out.stderr.strip()[:120] or out.returncode}")
class PreviewCtx:
    preview = True
    def __init__(self, at=None): self.now = at or now()
    def clipboard(self): return ""
    def selection(self): return ""


def template_map(ctx):
    dt, f = ctx.now, formats(ctx.now)
    named = {"{time}": lambda: f"{f['HH']()}:{f['mm']()}:{f['ss']()}", "{date}": lambda: f"{f['yyyy']()}-{f['MM']()}-{f['dd']()}", "{week}": f["WW"],
             "{year}": f["yyyy"], "{month}": f["MMMM"], "{day}": f["cccc"], "{hour}": f["HH"], "{minute}": f["mm"], "{second}": f["ss"],
             "{millisecond}": f["SSS"], "{timestamp}": f["x"], "{zettelkastenID}": f["x"], "{clipboard}": ctx.clipboard, "{clip}": ctx.clipboard,
             "{selection}": ctx.selection, "{selected}": ctx.selection, "{newline}": lambda: "\n", "{nl}": lambda: "\n"}
    return {**{"{" + t + "}": f[t] for t in TOKENS}, **named}
def placeholders(s):
    """Raycast's `{.*?}` matches, found in linear time (the regex backtracks quadratically on hostile text)."""
    closers, newlines, found, pos, k = [m.start() for m in re.finditer("}", s)], [m.start() for m in re.finditer("\n", s)], [], 0, 0
    while (i := s.find("{", pos)) >= 0:
        while k < len(closers) and closers[k] <= i: k += 1
        if k == len(closers): break
        j, n = closers[k], bisect.bisect_right(newlines, i)
        if n < len(newlines) and newlines[n] < j: pos = i + 1
        else:
            found.append(s[i:j + 1])
            pos = j + 1
    return found
def apply_templates(content, template="", ctx=None):
    ctx = ctx or SystemCtx()
    result = (template if "{content}" in template else template + content).replace("{content}", content)
    table = template_map(ctx)
    for ph in placeholders(result):
        if ph in table and not (ctx.preview and ph in SYSTEM_TOKENS): result = result.replace(ph, table[ph]())
    return result


# ═══ content filters and callouts
def filter_content(content, remove_yaml, remove_latex, remove_links):
    if remove_yaml:
        m = YAML_RE.search(content)
        if m: content = content[:m.start()] + content[m.end():]
    if remove_latex: content = LATEX_INLINE_RE.sub("", LATEX_BLOCK_RE.sub("", content))
    if remove_links: content = content.replace("![[", "").replace("[[", "").replace("]]", "")
    return content
def parse_blocks(lines):
    blocks, i = [], 0
    while i < len(lines):
        m = CALLOUT_RE.match(lines[i])
        if not m:
            blocks.append(("text", lines[i]))
            i += 1
            continue
        kind, body = m.group(1).lower().strip(), []
        i += 1
        while i < len(lines) and lines[i].startswith(">") and not CALLOUT_RE.match(lines[i]):
            body.append(re.sub(r"^>\s?", "", lines[i]))
            i += 1
        blocks.append(("callout", EMOJI.get(kind, EMOJI["note"]), m.group(2).strip(), body))
    return blocks
def render_callouts(content):
    blocks, out = parse_blocks(content.split("\n")), []
    for i, block in enumerate(blocks):
        before, after = blocks[i - 1] if i else None, blocks[i + 1] if i + 1 < len(blocks) else None
        if block[0] == "text":
            out.append(block[1])
            continue
        if not before or before[0] != "callout": out.append("")
        out.append(f"> {block[1]}" + (f" **{block[2]}**" if block[2] else ""))
        out.append(">")
        out += [f"> {line}" if line else ">" for line in block[3]]
        if not after or after[0] != "callout": out.append("")
    return "\n".join(out)


# ═══ YAML frontmatter (only what tags and url need) and tags
def unquote(s):
    s = s.strip()
    return s[1:-1] if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'" else s
def split_flow(s):
    items, cur, quote = [], "", ""
    for ch in s:
        if quote:
            quote = "" if ch == quote else quote
            cur += ch
        elif ch in "\"'":
            quote = ch
            cur += ch
        elif ch == ",":
            items.append(cur)
            cur = ""
        else: cur += ch
    return items + [cur]
def parse_scalar(raw):
    raw = raw.split(" #", 1)[0].strip()
    if raw.startswith("[") and raw.endswith("]"): return [unquote(x) for x in split_flow(raw[1:-1]) if x.strip()]
    return None if raw in ("", "~", "null") else unquote(raw)
def frontmatter(content):
    m = FRONTMATTER_RE.search(content)
    if not m: return None
    data, key = {}, None
    for line in m.group(0).replace("---", "").split("\n"):
        head = re.match(r"^([A-Za-z0-9_-][^:\s]*)\s*:(?:\s+(.*)|)$", line)
        item = re.match(r"^\s*-\s+(.*)$", line)
        if head:
            key = head.group(1)
            data[key] = parse_scalar(head.group(2) or "")
        elif item and key is not None:
            if not isinstance(data.get(key), list): data[key] = []
            data[key].append(unquote(item.group(1)))
        elif line.strip() and not line.startswith(" "): key = None
    return data
def fm_property(content, name):
    value = (frontmatter(content) or {}).get(name)
    return value if value not in (None, "") else None
def frontmatter_tags(content):
    data = frontmatter(content) or {}
    value = data.get("tag") or data.get("tags")
    items = value if isinstance(value, list) else [x.strip() for x in value.split(",")] if isinstance(value, str) else []
    return [str(x) for x in items if str(x)]
def inline_tags(content):
    seen = []
    for t in INLINE_TAG_RE.findall(content):
        if t[1:] not in seen: seen.append(t[1:])
    return seen
def all_tags(content): return sorted(set(inline_tags(content)) | set(frontmatter_tags(content)))


def action_slug(content):
    s = re.sub(r"^#+\s+", "", content.split("\n", 1)[0])
    s = re.sub(r"\[\[([^\]]+)\]\]", r"\1", s)
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)
    return re.sub(r"\s+", "_", re.sub(r"[*_`]", "", s).strip()[:100])
