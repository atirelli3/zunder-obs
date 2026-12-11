# obs selftest: templates, luxon tokens, content filters, callouts, tags, URI encoding (pure text functions).
import textops as X
import core as C
from selftest_util import Ctx, JAN, NOW

X.use_locale("C")


def eq(got, want): assert got == want, f"got {got!r}, want {want!r}"


def t_luxon_tokens_thursday():
    want = {"S": "45", "u": "045", "SSS": "045", "uu": "04", "uuu": "0", "s": "9", "ss": "09", "m": "3", "mm": "03", "h": "2", "hh": "02",
            "H": "14", "HH": "14", "a": "PM", "d": "5", "dd": "05", "c": "4", "E": "4", "ccc": "Thu", "EEE": "Thu", "cccc": "Thursday",
            "EEEE": "Thursday", "ccccc": "T", "EEEEE": "T", "L": "11", "LL": "11", "M": "11", "MM": "11", "LLL": "Nov", "MMM": "Nov",
            "LLLL": "November", "MMMM": "November", "LLLLL": "N", "MMMMM": "N", "y": "2026", "yy": "26", "yyyy": "2026", "yyyyyy": "002026",
            "G": "AD", "GG": "Anno Domini", "GGGGG": "A", "kk": "26", "kkkk": "2026", "W": "45", "WW": "45", "n": "45", "nn": "45",
            "ii": "26", "iiii": "2026", "o": "309", "ooo": "309", "q": "4", "qq": "04", "X": "1793883789", "x": "1793883789045",
            "Z": "+1", "ZZ": "+01:00", "ZZZ": "+0100", "ZZZZ": "CET", "z": "Europe/Rome"}
    for tok, val in want.items(): eq(X.luxon_format(NOW, tok), val)


def t_luxon_tokens_january_padding():
    want = {"W": "2", "WW": "02", "h": "9", "hh": "09", "a": "AM", "d": "5", "o": "5", "ooo": "005", "q": "1", "qq": "01", "S": "5", "uu": "00"}
    for tok, val in want.items(): eq(X.luxon_format(JAN, tok), val)


def t_midnight_and_noon_are_twelve():
    import datetime
    from zoneinfo import ZoneInfo
    z = ZoneInfo("Europe/Rome")
    eq(X.luxon_format(datetime.datetime(2026, 1, 1, 0, 5, tzinfo=z), "h"), "12")
    eq(X.luxon_format(datetime.datetime(2026, 1, 1, 12, 5, tzinfo=z), "h"), "12")
    eq(X.luxon_format(datetime.datetime(2026, 1, 1, 12, 5, tzinfo=z), "a"), "PM")


def t_negative_offset_tokens():
    import datetime
    tz = datetime.timezone(datetime.timedelta(hours=-5, minutes=-30))
    dt = datetime.datetime(2026, 1, 1, 1, 0, tzinfo=tz)
    eq(X.luxon_format(dt, "Z"), "-5:30")
    eq(X.luxon_format(dt, "ZZ"), "-05:30")
    eq(X.luxon_format(dt, "ZZZ"), "-0530")


def t_every_documented_token_is_supported():
    assert len(X.TOKENS) == 61, len(X.TOKENS)
    for tok in X.TOKENS: assert isinstance(X.luxon_format(NOW, tok), str) and X.luxon_format(NOW, tok) != "", tok


def t_named_templates():
    c = Ctx()
    want = {"{date}": "2026-11-05", "{time}": "14:03:09", "{week}": "45", "{year}": "2026", "{month}": "November", "{day}": "Thursday",
            "{hour}": "14", "{minute}": "03", "{second}": "09", "{millisecond}": "045", "{timestamp}": "1793883789045",
            "{zettelkastenID}": "1793883789045", "{newline}": "\n", "{nl}": "\n", "{HH}": "14", "{yyyy}": "2026"}
    for tpl, val in want.items(): eq(X.apply_templates(tpl, "", c), val)


def t_template_content_placement():
    c = Ctx()
    eq(X.apply_templates("hello", "", c), "hello")
    eq(X.apply_templates("x", "- {content}", c), "- x")
    eq(X.apply_templates("x", "pre", c), "prex")
    eq(X.apply_templates("x", "{date} | {content} | {content}", c), "2026-11-05 | x | x")


def t_template_unknown_and_quirks_kept():
    c = Ctx()
    eq(X.apply_templates("a {foo} b", "", c), "a {foo} b")
    eq(X.apply_templates("{a {date}}", "", c), "{a {date}}")
    eq(X.apply_templates("{da\nte}", "", c), "{da\nte}")
    eq(X.apply_templates("{YYYY}", "", c), "{YYYY}")
    eq(X.apply_templates("a {content} b", "", c), "a a {content} b b")


def t_template_values_are_expanded_by_later_tokens():
    c = Ctx(clip="{date}")
    eq(X.apply_templates("{clipboard} {date}", "", c), "2026-11-05 2026-11-05")


def t_clipboard_and_selection_are_read_only_when_used():
    c = Ctx(clip="CLIP", sel="SEL")
    eq(X.apply_templates("plain {date}", "", c), "plain 2026-11-05")
    eq(c.calls, [])
    eq(X.apply_templates("{clip}/{clipboard}/{selected}/{selection}", "", c), "CLIP/CLIP/SEL/SEL")
    eq(c.calls, ["clipboard", "clipboard", "selection", "selection"])


def t_failing_selection_is_an_error_not_an_empty_string():
    class Boom(Ctx):
        def selection(self): raise C.Err("wl-paste failed")
    try: X.apply_templates("[{selection}]", "", Boom())
    except C.Err as e: assert "wl-paste" in str(e)
    else: raise AssertionError("a failing selection must not become empty text")
    eq(X.apply_templates("[{date}]", "", Boom()), "[2026-11-05]")


def t_preview_context_never_reads_the_system():
    ctx = X.PreviewCtx(NOW)
    eq(X.apply_templates("{clipboard} {selection} {date}", "", ctx), "{clipboard} {selection} 2026-11-05")


def t_filter_yaml_removes_first_span_anywhere():
    eq(X.filter_content("---\ntitle: x\n---\nbody", True, False, False), "\nbody")
    eq(X.filter_content("intro\n---\nx\n---\nend\n---\nmore", True, False, False), "intro\n\nend\n---\nmore")
    eq(X.filter_content("---\r\na\r\n---\r\nbody", True, False, False), "---\r\na\r\n---\r\nbody")
    eq(X.filter_content("---\ntitle: x\n---\nbody", False, False, False), "---\ntitle: x\n---\nbody")


def t_filter_latex_block_then_inline():
    eq(X.filter_content("a $$x\ny$$ b $z$ c", False, True, False), "a  b  c")
    eq(X.filter_content("cost $5 and $6", False, True, False), "cost 6")


def t_filter_links():
    eq(X.filter_content("![[img.png]] and [[Note]]", False, False, True), "img.png and Note")


def t_callout_rendering_and_spacing():
    eq(X.render_callouts("> [!warning] Careful\n> line one\n>\n> line two\nplain"), "\n> ⚠️ **Careful**\n>\n> line one\n>\n> line two\n\nplain")
    eq(X.render_callouts("> [!NOTE]\n> a\n> [!tip] T\n> b"), "\n> 📝\n>\n> a\n> 💡 **T**\n>\n> b\n")
    eq(X.render_callouts("> [!zzz] Z\n> x"), "\n> 📝 **Z**\n>\n> x\n")
    eq(X.render_callouts("no callouts\n> plain quote"), "no callouts\n> plain quote")


def t_callout_emoji_table():
    want = {"abstract": "📄", "summary": "📄", "tldr": "📄", "info": "ℹ️", "todo": "☑️", "hint": "💡", "important": "❗", "success": "✅",
            "check": "✅", "done": "✅", "question": "❓", "help": "❓", "faq": "❓", "caution": "⚠️", "attention": "⚠️", "failure": "❌",
            "fail": "❌", "missing": "❌", "danger": "⚡", "error": "❌", "bug": "🐛", "example": "📖", "quote": "💬", "cite": "💬"}
    for kind, emoji in want.items(): assert X.render_callouts(f"> [!{kind}]").split("\n")[1] == f"> {emoji}", kind


def t_inline_tags():
    eq(X.inline_tags("a #one b #two/sub #one #a-b_c"), ["one", "two/sub", "a-b_c"])
    eq(X.inline_tags("no tags # here"), [])


def t_frontmatter_tags_shapes():
    eq(X.frontmatter_tags("---\ntags: [a, b]\n---\n"), ["a", "b"])
    eq(X.frontmatter_tags("---\ntags: a, b\n---\n"), ["a", "b"])
    eq(X.frontmatter_tags("---\ntags:\n  - a\n  - b\n---\n"), ["a", "b"])
    eq(X.frontmatter_tags("---\ntag: solo\ntags: [x]\n---\n"), ["solo"])
    eq(X.frontmatter_tags("---\ntags: []\n---\n"), [])
    eq(X.frontmatter_tags("---\ntags: \"q\"\n---\n"), ["q"])
    eq(X.frontmatter_tags("---\ntags: ['r', \"s\"]\n---\n"), ["r", "s"])
    eq(X.frontmatter_tags("no frontmatter"), [])
    eq(X.frontmatter_tags("---\n: : bad: [\n---\n"), [])


def t_all_tags_merge_dedupe_sorted():
    eq(X.all_tags("---\ntags: [b, a]\n---\ntext #c #a"), ["a", "b", "c"])


def t_frontmatter_property_truthy_only():
    eq(X.fm_property("---\nurl: https://x.org\n---\n", "url"), "https://x.org")
    eq(X.fm_property("---\nurl:\n---\n", "url"), None)
    eq(X.fm_property("body only", "url"), None)


def t_action_slug():
    eq(X.action_slug("# My [[Note]] with [link](http://x) *bold* `code`"), "My_Note_with_link_bold_code")
    eq(X.action_slug("first line\nsecond"), "first_line")
    eq(len(X.action_slug("x" * 300)), 100)


def t_uri_encoding_matches_encodeURIComponent():
    eq(C.encode("a b/c?d&e=é!'()*~-_."), "a%20b%2Fc%3Fd%26e%3D%C3%A9!'()*~-_.")
    eq(C.encode("📅"), "%F0%9F%93%85")


def t_mark_strips_markup_and_controls():
    eq(C.mark("a<b>&c\x00\x1bd e"), "a b  c  d e")
    eq(C.clean_text("x" * 50, 10), "xxxxxxxxx…")
