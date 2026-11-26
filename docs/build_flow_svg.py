"""Render the README Sankey diagram (steps each role owns in one triad-dev feature).

Counts come from the workflow diagram in README.md: every box is one step, owned by the
lane it sits in. Run `python docs/build_flow_svg.py` to regenerate docs/flow*.{light,dark}.svg.

Each theme is its own static file. An SVG inside <img> follows the OS colour scheme rather
than GitHub's theme setting, so the README picks the file with <picture> instead of relying
on a CSS media query inside the SVG.
"""
from __future__ import annotations

from pathlib import Path
from xml.sax.saxutils import escape

ROLES = ["claude", "gemini", "codex", "you"]
# Steps per stage, split by the role that owns them.
STAGES = [
    ("plan", {"you": 2, "claude": 3, "gemini": 1}),
    ("design", {"claude": 2, "gemini": 1}),
    ("build", {"claude": 2, "codex": 1}),
    ("ship", {"claude": 5, "codex": 1}),
]

TEXT = {
    "en": {
        "subtitle": "Steps each role owns in one feature, counted from the workflow diagram",
        "center": "One feature · {n} steps",
        "roles": {"claude": "Claude", "gemini": "Gemini", "codex": "Codex", "you": "You"},
        "stages": {
            "plan": "Plan",
            "design": "Design & copy",
            "build": "Interfaces & backend",
            "ship": "PR to live",
        },
        "title": "triad-dev: who does what",
    },
    "zh": {
        "subtitle": "单位：步骤（一个功能，按流程图计）",
        "center": "一个功能 · {n} 步",
        "roles": {"claude": "Claude", "gemini": "Gemini", "codex": "Codex", "you": "你"},
        "stages": {
            "plan": "方案",
            "design": "设计与文案",
            "build": "接口与后端",
            "ship": "合并到上线",
        },
        "title": "triad-dev：谁做什么",
    },
}

# Categorical slots 1-4 of the reference palette, in fixed order. Validated with the dataviz
# validator: light on #ffffff (contrast WARN, relieved by the direct labels) and dark on
# GitHub's #0d1117 (all checks pass).
THEMES = {
    "light": {
        "text": "#191919", "secondary": "#666666", "center": "#191919", "stage": "#9c9c9c",
        "out": "#8a8a8a", "out_opacity": 0.22, "in_opacity": 0.28,
        "roles": {"claude": "#257de0", "gemini": "#f47230", "codex": "#00b894", "you": "#f2a600"},
    },
    "dark": {
        "text": "#efefef", "secondary": "#9c9c9c", "center": "#efefef", "stage": "#6e6e6e",
        "out": "#9c9c9c", "out_opacity": 0.2, "in_opacity": 0.38,
        "roles": {"claude": "#338ced", "gemini": "#e76624", "codex": "#00a888", "you": "#d28e05"},
    },
}
FONT = ('system-ui, -apple-system, "Segoe UI", "PingFang SC", "Microsoft YaHei", '
        '"Noto Sans CJK SC", sans-serif')

W, H = 880, 440
TOP, PLOT_H, GAP = 70, 340, 12
X_LEFT, X_CENTER, X_RIGHT = 150, 390, 620
BAR_W, CENTER_W = 8, 10


def style(theme):
    c = THEMES[theme]
    roles = "\n".join(f"  .{r} {{ fill: {v}; }}" for r, v in c["roles"].items())
    return (
        f"\n  text {{ font-family: {FONT}; fill: {c['text']}; }}\n"
        f"  .secondary {{ fill: {c['secondary']}; }}\n"
        f"  .center-bar {{ fill: {c['center']}; }}\n"
        f"  .stage-bar {{ fill: {c['stage']}; }}\n"
        f"  .out {{ fill: {c['out']}; fill-opacity: {c['out_opacity']}; }}\n"
        f"{roles}\n"
        f"  .in {{ fill-opacity: {c['in_opacity']}; }}\n"
    )


def ribbon(x1, y1a, y1b, x2, y2a, y2b, cls):
    mid = (x1 + x2) / 2
    d = (f"M{x1},{y1a:.1f} C{mid},{y1a:.1f} {mid},{y2a:.1f} {x2},{y2a:.1f} "
         f"L{x2},{y2b:.1f} C{mid},{y2b:.1f} {mid},{y1b:.1f} {x1},{y1b:.1f} Z")
    return f'<path class="{cls}" d="{d}"/>'


def build(lang, theme):
    raw = TEXT[lang]
    t = {k: escape(v) if isinstance(v, str) else {a: escape(b) for a, b in v.items()}
         for k, v in raw.items()}
    role_steps = {r: sum(s.get(r, 0) for _, s in STAGES) for r in ROLES}
    total = sum(role_steps.values())
    unit = (PLOT_H - GAP * (len(ROLES) - 1)) / total
    center_top = TOP + (PLOT_H - total * unit) / 2
    parts = []

    # Left nodes and their ribbons into the center bar (same top-to-bottom order).
    y, cy = TOP, center_top
    for role in ROLES:
        h = role_steps[role] * unit
        parts.append(ribbon(X_LEFT + BAR_W, y + 1, y + h - 1, X_CENTER, cy + 1, cy + h - 1, f"{role} in"))
        parts.append(f'<rect class="{role}" x="{X_LEFT}" y="{y:.1f}" width="{BAR_W}" height="{h:.1f}" rx="2"/>')
        parts.append(f'<text x="{X_LEFT - 10}" y="{y + h / 2 + 5:.1f}" text-anchor="end" font-size="15">'
                     f'{t["roles"][role]} {role_steps[role]}</text>')
        y += h + GAP
        cy += h

    # Center bar and label.
    parts.append(f'<rect class="center-bar" x="{X_CENTER}" y="{center_top:.1f}" width="{CENTER_W}" '
                 f'height="{total * unit:.1f}" rx="2"/>')
    parts.append(f'<text x="{X_CENTER + CENTER_W / 2}" y="{center_top - 12:.1f}" text-anchor="middle" '
                 f'font-size="16" font-weight="700">{t["center"].format(n=total)}</text>')

    # Right nodes: one per stage, fed from consecutive slices of the center bar.
    y, cy = TOP, center_top
    for stage, split in STAGES:
        n = sum(split.values())
        h = n * unit
        parts.append(ribbon(X_CENTER + CENTER_W, cy + 1, cy + h - 1, X_RIGHT, y + 1, y + h - 1, "out"))
        parts.append(f'<rect class="stage-bar" x="{X_RIGHT}" y="{y:.1f}" width="{BAR_W}" height="{h:.1f}" rx="2"/>')
        share = round(100 * n / total)
        mid = y + h / 2
        parts.append(f'<text x="{X_RIGHT + 18}" y="{mid - 2:.1f}" font-size="15">'
                     f'{t["stages"][stage]} {n} · {share}%</text>')
        detail = " · ".join(f'{t["roles"][r]} {split[r]}' for r in ROLES if r in split)
        parts.append(f'<text class="secondary" x="{X_RIGHT + 18}" y="{mid + 16:.1f}" font-size="12.5">'
                     f'{detail}</text>')
        y += h + GAP
        cy += h

    body = "\n  ".join(parts)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
            f'role="img" aria-labelledby="t d">\n'
            f'  <title id="t">{t["title"]}</title>\n'
            f'  <desc id="d">{t["subtitle"]}</desc>\n'
            f'  <style>{style(theme)}  </style>\n'
            f'  <text class="secondary" x="24" y="30" font-size="14">{t["subtitle"]}</text>\n'
            f'  {body}\n'
            f'</svg>\n')


if __name__ == "__main__":
    out = Path(__file__).resolve().parent
    for lang, stem in (("en", "flow"), ("zh", "flow.zh-CN")):
        for theme in THEMES:
            path = out / f"{stem}.{theme}.svg"
            path.write_text(build(lang, theme), encoding="utf-8", newline="\n")
            print(path)
