"""Tiny dependency-free terminal toolkit: 256-colour, box drawing, bars, sparklines, heat cells.
Honors NO_COLOR (off) and FORCE_COLOR (on); otherwise colour only when stdout is a TTY.
Rule: colour is never the only signal; every coloured cell also carries a number or a label."""
import os, re, sys

ACCENT, BORDER, MUTED, GOOD, WARN, BAD, TEXT = 75, 240, 245, 78, 214, 203, 252
HEAT_FG = [71, 107, 143, 179, 215, 209, 203, 196]
HEAT_BG = [29, 35, 71, 107, 143, 179, 172, 166, 160]
HEAT_BG_TEXT = [231, 231, 231, 16, 16, 16, 16, 231, 231]
_ANSI = re.compile(r"\x1b\[[0-9;]*m")


def vis_len(s): return len(_ANSI.sub("", s))
def pad(s, w, align="<"):
    n = max(0, w - vis_len(s))
    return s + " " * n if align == "<" else " " * n + s if align == ">" else " " * (n // 2) + s + " " * (n - n // 2)


class Style:
    def __init__(self, color): self.on = color
    def fg(self, s, c, bold=False):
        if not self.on: return s
        return f"\x1b[{'1;' if bold else ''}38;5;{c}m{s}\x1b[0m"
    def bg(self, s, bg, fg=231, bold=False):
        if not self.on: return s
        return f"\x1b[{'1;' if bold else ''}48;5;{bg};38;5;{fg}m{s}\x1b[0m"
    def dim(self, s): return self.fg(s, MUTED)
    def bold(self, s): return f"\x1b[1m{s}\x1b[0m" if self.on else s


def auto_style():
    if os.environ.get("NO_COLOR"): return Style(False)
    if os.environ.get("FORCE_COLOR"): return Style(True)
    return Style(sys.stdout.isatty())


def level(v, thresholds):
    """index 0..len(thresholds): number of thresholds v reaches"""
    return sum(v >= t for t in thresholds)


def bar(frac, width, blocks=" ▏▎▍▌▋▊▉█"):
    frac = max(0.0, min(1.0, frac)); eighths = round(frac * width * 8)
    full, rem = divmod(eighths, 8)
    s = "█" * full + (blocks[rem] if rem and full < width else "")
    return s.ljust(width)


def spark(vals, lo=None, hi=None):
    ch = "▁▂▃▄▅▆▇█"; lo = min(vals) if lo is None else lo; hi = max(vals) if hi is None else hi
    if hi - lo < 1e-12: return ch[0] * len(vals)
    return "".join(ch[min(7, int((v - lo) / (hi - lo) * 8))] for v in vals)


def box(lines, width, st, title=None, color=BORDER, dashed=False):
    inner = width - 2
    tl, tr, bl, br, h, v = ("┌", "┐", "└", "┘", "┄", "┆") if dashed else ("╭", "╮", "╰", "╯", "─", "│")
    top = tl + (h + " " + title + " " + h * max(0, inner - len(title) - 3) if title else h * inner) + tr
    out = [st.fg(top, color)]
    for l in lines:
        out.append(st.fg(v, color) + pad(" " + l, inner) + st.fg(v, color))
    out.append(st.fg(bl + h * inner + br, color))
    return out


def rule(title, width, st):
    return st.fg("── ", BORDER) + st.fg(title, ACCENT, bold=True) + " " + st.fg("─" * max(0, width - len(title) - 4), BORDER)
