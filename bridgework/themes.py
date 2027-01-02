"""The colors of Bridgework's own pages, as themes picked in Settings > Colors.

A theme is a set of named colors (the tokens in CLASSIC) and, if it needs more than color, a little CSS of its own. The
pages (app_page.html and the Song editor in editor_page/) only ever name a color, var(--attn), and css() says what the
names are. So a new theme is one more entry in THEMES, and nothing in the pages changes; one loaded from a file would go
through the same door. A token a theme leaves out is Classic's.

What the names mean: accent = the thing to press, or picked; attn = needs a look; red = an error, or recording;
green = done; blue = information; violet = cues; n04 to n74 = the grays, darkest first; tint1 to tint4 = songs next to
each other on a timeline. -bg is a background, -line a border, -lt text on that background, -ink text on the solid color.

Not here, because they aren't the look of the pages: section colors (pro_build.py: ProPresenter's group colors) and
the Live sets' colors (song_import.py, from Live's palette).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

DEFAULT = "graphite"

# The look Bridgework had from the start: charcoal with orange.
CLASSIC = {
    "bg": "#16181C", "panel": "#1B1E23", "panel2": "#1F2228", "raise": "#262A32", "pop": "#1B1E23", "bar": "#191B20",
    "line": "#2C3038", "line2": "#343944",
    "text": "#E8EAED", "soft": "#C9CED6", "dim": "#9AA1AC", "faint": "#6E7581",
    "n04": "#0B0C0E", "n08": "#121417", "n10": "#16181C", "n11": "#1A1D22", "n12": "#1B1E23", "n14": "#1F2228",
    "n15": "#22262D", "n17": "#262A31", "n19": "#2A2E36", "n20": "#2D3138", "n22": "#30353B", "n25": "#3A3F49",
    "n32": "#4A505A", "n39": "#5A616D", "n46": "#6A7280", "n59": "#8B93A1", "n74": "#B8BCC2",
    "accent": "#F2A541", "accent2": "#FFC27A", "accent-lt": "#F5D59E", "accent-ink": "#1A1206", "accent-dim": "#B9822F",
    "accent-bg0": "#211D15", "accent-bg": "#2B2416", "accent-bg2": "#3A2C14",
    "accent-line": "#5C4518", "accent-line2": "#7A5A20",
    "attn": "#F2A541", "attn2": "#FFC56B", "attn-soft": "#E6C98A", "attn-lt": "#F5D59E",
    "attn-bg0": "#221E16", "attn-bg": "#2B2416", "attn-bg2": "#3A2C14", "attn-bg3": "#6A4A1A",
    "attn-line": "#5C4518", "attn-line2": "#7A5A20",
    "red": "#E07A6A", "red2": "#F0A397", "red-lt": "#F5C2C2", "red-strong": "#B8322E",
    "red-bg": "#2A1C1C", "red-bg2": "#3A1E1E", "red-bg3": "#6B1F1F", "red-line": "#4A3030", "red-line2": "#6B3A3A",
    "green": "#7FD18B", "green2": "#9BE3A8", "green-lt": "#E8F7EA", "green-ink": "#10200F", "green-strong": "#2F9E55",
    "green-bg0": "#1B2A1F", "green-bg": "#1E3324", "green-bg2": "#2C4A33", "green-bg3": "#2F6B3A",
    "green-line": "#2F5A3A", "green-line2": "#4F9A5C",
    "blue": "#5AA9F5", "blue2": "#7AA7E0", "blue3": "#9CC6F0", "blue-lt": "#CFE6FF", "blue-hi": "#EAF4FF",
    "blue-strong": "#2E5A8A", "blue-bg0": "#1A2230", "blue-bg": "#1F2A36", "blue-bg2": "#26364A",
    "blue-line": "#2E4560", "blue-line2": "#5B8FCB",
    "violet": "#B48ACF", "violet-lt": "#E6DDF5", "violet-strong": "#6E5BB5",
    "violet-bg0": "#2A2530", "violet-bg": "#3B3348", "violet-bg2": "#4A3D5C", "violet-line": "#5A4E70",
    "sel-bg": "#1F2A36", "sel-strong": "#2E5A8A",                                   # a picked button
    "sel-row": "#1F2A36", "sel-row2": "#252A34", "sel-row-line": "#4C7FB5",         # the picked row of a list
    "tint1": "#2D4A6B", "tint1-text": "#DCEBFF", "tint2": "#6B4A1E", "tint2-text": "#FFE6C2",
    "tint3": "#3F5A3A", "tint3-text": "#DDF5D6", "tint4": "#5A3A5E", "tint4-text": "#F6DDFA",
}

# The logo's translucent green on neutral graphite glass, with lilac for what needs a look and rose for errors.
GRAPHITE = {
    "bg": "#17181C", "panel": "rgba(44,46,54,.62)", "panel2": "rgba(235,238,250,.075)", "raise": "rgba(235,238,250,.12)",
    "pop": "#26282F", "bar": "rgba(12,12,18,.35)", "line": "rgba(226,230,245,.15)", "line2": "rgba(226,230,245,.24)",
    "text": "#EEEFF3", "soft": "#CDCFD8", "dim": "#A0A3B0", "faint": "#9093A1",
    "n04": "#0C0C0E", "n08": "#131417", "n10": "#17181C", "n11": "#1C1D21", "n12": "#1D1E22", "n14": "#212227",
    "n15": "#25262C", "n17": "#292A30", "n19": "#2D2F35", "n20": "#2F3138", "n22": "#32343B", "n25": "#3D4048",
    "n32": "#4D505A", "n39": "#5D616E", "n46": "#6E7281", "n59": "#91939B", "n74": "#BABBC0",
    "accent": "#74DCB0", "accent2": "#B2F1D3", "accent-lt": "#B2F1D3", "accent-ink": "#06201B", "accent-dim": "#55B48D",
    "accent-bg0": "rgba(116,220,176,.07)", "accent-bg": "rgba(116,220,176,.10)", "accent-bg2": "rgba(116,220,176,.18)",
    "accent-line": "rgba(116,220,176,.42)", "accent-line2": "rgba(116,220,176,.55)",
    "attn": "#BEB2F2", "attn2": "#CDC3F7", "attn-soft": "#CDC3F7", "attn-lt": "#DCD4FC",
    "attn-bg0": "rgba(190,178,242,.08)", "attn-bg": "rgba(190,178,242,.13)", "attn-bg2": "rgba(190,178,242,.19)",
    "attn-bg3": "#5A4F8C", "attn-line": "rgba(190,178,242,.42)", "attn-line2": "rgba(190,178,242,.55)",
    "red": "#F08A9E", "red2": "#F7AEBC", "red-lt": "#FFC9D3", "red-strong": "#B83F59",
    "red-bg": "rgba(240,138,158,.12)", "red-bg2": "rgba(240,138,158,.18)", "red-bg3": "#7A2E42",
    "red-line": "rgba(240,138,158,.36)", "red-line2": "rgba(240,138,158,.5)",
    "green": "#7ED6A6", "green2": "#9FE6C0", "green-lt": "#E2F8EC", "green-ink": "#08201A", "green-strong": "#2F8A63",
    "green-bg0": "rgba(126,214,166,.08)", "green-bg": "rgba(126,214,166,.13)", "green-bg2": "rgba(126,214,166,.2)",
    "green-bg3": "#2B6349", "green-line": "rgba(126,214,166,.36)", "green-line2": "rgba(126,214,166,.6)",
    "blue": "#7DB7EE", "blue2": "#8DBCE8", "blue3": "#A6CBEF", "blue-lt": "#D3E6FA", "blue-hi": "#EEF4FB",
    "blue-strong": "#33557C", "blue-bg0": "#1E2229", "blue-bg": "rgba(125,183,238,.12)", "blue-bg2": "rgba(125,183,238,.2)",
    "blue-line": "rgba(125,183,238,.32)", "blue-line2": "rgba(125,183,238,.65)",
    "violet": "#AE9BDD", "violet-lt": "#E9E2FF", "violet-strong": "#6B5BB0",
    "violet-bg0": "#292733", "violet-bg": "#38344A", "violet-bg2": "#48406A", "violet-line": "#5C5480",
    "sel-bg": "rgba(116,220,176,.13)", "sel-strong": "rgba(116,220,176,.24)",
    "sel-row": "rgba(235,238,250,.10)", "sel-row2": "rgba(235,238,250,.12)", "sel-row-line": "rgba(235,238,250,.34)",
    "tint1": "#2F5488", "tint1-text": "#DCEBFF", "tint2": "#57468F", "tint2-text": "#E9E2FF",
    "tint3": "#2F6B4F", "tint3-text": "#DDF7E6", "tint4": "#7A3D66", "tint4-text": "#FBE0F0",
}

_GLOW = ("radial-gradient(900px 520px at 88% -12%,rgba(116,220,176,.10),transparent 70%),"
         "radial-gradient(900px 640px at 20% 112%,rgba(150,134,225,.10),transparent 70%),"
         "linear-gradient(165deg,#1E1F25,#141519 70%) fixed")
_GLASS = ("background-image:linear-gradient(180deg,rgba(235,238,250,.075),rgba(235,238,250,.018) 42%,rgba(235,238,250,.03));"
          "box-shadow:inset 0 1px 0 rgba(235,238,250,.13),0 10px 28px rgba(4,4,10,.24)")
_BUTTON = ("background:linear-gradient(180deg,rgba(186,244,214,.97),rgba(120,222,178,.92) 48%,rgba(98,203,158,.94));"
           "border-color:rgba(206,250,228,.75);color:var(--accent-ink);"
           "box-shadow:inset 0 1px 0 rgba(255,255,255,.5),0 0 20px rgba(116,220,176,.2)")
_ROW = ("background:linear-gradient(180deg,rgba(235,238,250,.15),rgba(235,238,250,.07));"
        "box-shadow:inset 0 1px 0 rgba(235,238,250,.12)")

GRAPHITE_APP = f"""
body{{background:{_GLOW}}}iframe#ed{{background:transparent}}
.card,.edstats,.tablewrap,.aside .box{{{_GLASS}}}
.savebar{{background:rgba(28,29,34,.62)!important;backdrop-filter:blur(22px);-webkit-backdrop-filter:blur(22px)}}
.trows th,.gtip,.toast{{background:var(--pop)}}select,select.in,select.search,option{{background-color:var(--pop)}}
.btn.primary,.buildbar.ok .buildgo{{{_BUTTON}}}
.btn.primary:hover:not(:disabled){{background:linear-gradient(180deg,#CFF8E2,#8BE6BD)}}
.chip.on{{border-color:rgba(116,220,176,.75);background:linear-gradient(180deg,rgba(116,220,176,.24),rgba(116,220,176,.1));box-shadow:inset 0 1px 0 rgba(235,238,250,.18)}}
.buildbar{{background:var(--accent-bg0)}}.buildbar .readybtn,.buildbar.wide .bstat{{background:transparent;color:var(--text)}}
.pcsi.on,.swrow.on,.railrow.on{{{_ROW}}}
"""
GRAPHITE_EDITOR = f"""
html:not(.embed) body{{background:{_GLOW}}}html.embed,.embed body{{background:transparent}}
header,.band{{background:rgba(28,29,34,.62);backdrop-filter:blur(22px);-webkit-backdrop-filter:blur(22px)}}
.section,.card,.lyrpanel,.pcpanel,.tapbar{{{_GLASS}}}
button.primary{{{_BUTTON}}}
.rrow.rhead,.lyrpanel.recsticky{{background-color:var(--pop)}}select,select.aux,select.occ,option{{background-color:var(--pop)}}
"""

THEMES = {
    "graphite": {"name": "Graphite", "note": "Neutral glass with the logo's green, lilac for what needs a look",
                 "tokens": GRAPHITE, "app": GRAPHITE_APP, "editor": GRAPHITE_EDITOR},
    "classic": {"name": "Classic", "note": "The charcoal and orange Bridgework started with",
                "tokens": CLASSIC,
                # the Song editor's own shades, a touch darker than the app's
                "editor_tokens": {"bg": "#121417", "panel": "#1B1E22", "panel2": "#22262B", "pop": "#22262B", "line": "#2D3238",
                                  "text": "#ECEBE7", "dim": "#8B9097", "accent": "#E0A84F"}},
}


def clean(theme) -> str:
    """A theme's id, or the default's if this Bridgework doesn't have it."""
    return theme if isinstance(theme, str) and theme in THEMES else DEFAULT


def tokens(theme, page: str = "app") -> dict:
    t = THEMES[clean(theme)]
    return {**CLASSIC, **t["tokens"], **(t.get("editor_tokens") or {} if page == "editor" else {})}


def css(theme, page: str = "app") -> str:
    """The stylesheet that puts a theme on a page ("app" or "editor")."""
    named = tokens(theme, page)
    out = [f"--{k}:{v}" for k, v in named.items()]
    for k in ("accent", "attn", "red", "green", "blue"):            # rgb(var(--accent-rgb)/.2): a see-through shade
        if re.fullmatch(r"#[0-9A-Fa-f]{6}", named[k]):
            out.append(f"--{k}-rgb:" + " ".join(str(int(named[k][i:i + 2], 16)) for i in (1, 3, 5)))
    return ":root{" + ";".join(out) + "}" + THEMES[clean(theme)].get(page, "")


def dress(html: str, page: str, theme, section_colors: dict) -> str:
    """A page ("app" or "editor") with what both share (ui.css, ui.js and the mix window), the theme and the section colors put in."""
    here = Path(__file__).parent
    for mark, text in (("__UI_CSS__", (here / "ui.css").read_text(encoding="utf-8")),
                       ("__UI_JS__", "".join((here / f).read_text(encoding="utf-8") for f in ("ui.js", "mix-faders.js"))),
                       ("__GC__", json.dumps(section_colors)), ("__THEME__", css(theme, page))):
        html = html.replace(mark, text, 1)
    return html


def listing() -> list:
    """The themes for Settings, each with a few of its colors and what each page needs to put it on."""
    return [{"id": k, "name": t["name"], "note": t["note"], "app": css(k, "app"), "editor": css(k, "editor"),
             "sample": {x: tokens(k)[x] for x in ("bg", "pop", "line2", "text", "dim", "accent", "accent-ink", "attn", "red")}}
            for k, t in THEMES.items()]
