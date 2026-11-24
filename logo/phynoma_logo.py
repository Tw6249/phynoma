"""Phynoma 标志生成器：一条规则，长出整个图形。

标志是希腊字母 Φ：Phynoma 与 Physis（Φύσις，自然）的首字母，也是黄金比例 φ。

规则（Nomos）只有一条，第 n 粒种子：
    θ_n = n · 2π/φ²          黄金角 ≈ 137.508°
    r_n = c · √n             每粒种子占据相同面积
    s_n = s_N · (n/N)^γ      越晚长出的种子越饱满
迭代 N 次后，圆盘上会自发出现 21 / 34 / 55 条螺旋。螺旋数恰好是斐波那契数，
但规则里并没有写“螺旋”，它是涌现出来的现象（Phenomena）。

竖轴代表法则本身：宽度等于最外圈种子的直径，长度 1 + 2/φ³。
与竖轴的间距小于 w/φ² 的种子不生长，于是圆盘自然分成左右两半。

尺寸分三档，每档按自己的像素尺寸直接渲染，不靠缩小大图：
    L ≥ 256px     233 粒（F13）   官网、印刷、动效
    M 48–256px    89 粒（F11）    App 图标、头像
    S ≤ 32px      实心 Φ           网站图标；此尺寸下单粒种子已无法分辨，合为整体

用法：python phynoma_logo.py [输出目录]，默认输出到本文件旁的 out/。依赖 numpy、Pillow。
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

PHI = (1 + 5 ** 0.5) / 2
GOLDEN_ANGLE = 2 * math.pi / PHI ** 2

DARK_BG, DARK_FG = (22, 22, 24), (242, 238, 230)       # #161618 / #F2EEE6
LIGHT_BG, LIGHT_FG = (247, 245, 240), (26, 26, 28)     # #F7F5F0 / #1A1A1C

TIERS = {
    "L": dict(N=233, gamma=0.35, fill=0.90, stem=1 + 2 / PHI ** 3),
    "M": dict(N=89, gamma=0.30, fill=0.92, stem=1 + 2 / PHI ** 3),
    "S": dict(stem_w=PHI ** -4, gap=PHI ** -5, stem=1 + 2 / PHI ** 4),
}


# ---------------------------------------------------------------- geometry (unit: disk diameter = 1)

def _neighbour_spacing(N: int) -> float:
    """Median nearest-neighbour distance of the outer half of the pattern, for c = 1."""
    n = np.arange(1, N + 1)
    p = np.c_[np.sqrt(n) * np.cos(n * GOLDEN_ANGLE), np.sqrt(n) * np.sin(n * GOLDEN_ANGLE)]
    d = np.sqrt(((p[:, None] - p[None]) ** 2).sum(-1))
    np.fill_diagonal(d, np.inf)
    return float(np.median(d.min(1)[N // 2:]))


def seeded(N: int, gamma: float, fill: float, stem: float):
    """Seeds [(n, x, y, radius)] and the stem (width, length) for the L / M tiers."""
    sp = _neighbour_spacing(N)
    c = 0.5 / (math.sqrt(N) + fill * sp / 2)          # outermost seed edge lands on r = 0.5
    s_N = fill * sp * c / 2
    w = 2 * s_N                                        # stem width = outermost seed diameter
    gap = w / PHI ** 2
    seeds = []
    for n in range(1, N + 1):
        r, th = c * math.sqrt(n), n * GOLDEN_ANGLE
        x, y, s = r * math.cos(th), r * math.sin(th), s_N * (n / N) ** gamma
        if abs(x) - s >= w / 2 + gap:                  # seeds crowding the axis do not grow
            seeds.append((n, x, y, s))
    return seeds, w, stem


# ---------------------------------------------------------------- SVG

def _f(v: float) -> str:
    return f"{v:.2f}".rstrip("0").rstrip(".") if abs(v) >= 0.005 else "0"


def _svg_open(height: float, pad: float, extra: str = "") -> tuple[str, float]:
    """viewBox in units ×1000, mark centred at the origin."""
    k = 1000
    half_h = height / 2 * k
    side = height * k / (1 - 2 * pad)
    vb = f"{_f(-side / 2)} {_f(-side / 2)} {_f(side)} {_f(side)}"
    head = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{vb}" fill="currentColor"'
            f' role="img" aria-label="Phynoma">{extra}')
    return head, k


def svg_seeded(tier: str, pad: float = 0.08) -> str:
    seeds, w, stem = seeded(**TIERS[tier])
    head, k = _svg_open(stem, pad)
    parts = [head]
    parts.append(f'<rect x="{_f(-w / 2 * k)}" y="{_f(-stem / 2 * k)}" width="{_f(w * k)}" '
                 f'height="{_f(stem * k)}" rx="{_f(w / 2 * k)}"/>')
    for _, x, y, s in seeds:
        parts.append(f'<circle cx="{_f(x * k)}" cy="{_f(-y * k)}" r="{_f(s * k)}"/>')
    parts.append("</svg>")
    return "".join(parts)


def svg_solid(pad: float = 0.04) -> str:
    t = TIERS["S"]
    w, gap, stem = t["stem_w"], t["gap"], t["stem"]
    head, k = _svg_open(stem, pad)
    a = (w / 2 + gap) * k
    R = 0.5 * k
    h = math.sqrt(R * R - a * a)
    left = f"M{_f(-a)} {_f(-h)}A{_f(R)} {_f(R)} 0 0 0 {_f(-a)} {_f(h)}Z"
    right = f"M{_f(a)} {_f(-h)}A{_f(R)} {_f(R)} 0 0 1 {_f(a)} {_f(h)}Z"
    return (head + f'<path d="{left}{right}"/>'
            f'<rect x="{_f(-w / 2 * k)}" y="{_f(-stem / 2 * k)}" width="{_f(w * k)}" height="{_f(stem * k)}" '
            f'rx="{_f(w / 2 * k)}"/></svg>')


def svg_grow(tier: str = "L", pad: float = 0.08, stem_ms: int = 700, grow_ms: int = 2600) -> str:
    """Emergence animation: the axis (the rule) appears first, then seeds grow in the order n = 1..N."""
    seeds, w, stem = seeded(**TIERS[tier])
    N = TIERS[tier]["N"]
    style = ("<style>"
             ".a{transform-box:fill-box;transform-origin:center;animation:a .7s cubic-bezier(.65,0,.35,1) both}"
             f".s{{transform-box:fill-box;transform-origin:center;animation:s .5s cubic-bezier(.2,.8,.2,1) both}}"
             "@keyframes a{from{transform:scaleY(0)}}"
             "@keyframes s{from{transform:scale(0);opacity:0}}"
             "@media (prefers-reduced-motion:reduce){.a,.s{animation:none}}"
             "</style>")
    head, k = _svg_open(stem, pad, style)
    parts = [head,
             f'<rect class="a" x="{_f(-w / 2 * k)}" y="{_f(-stem / 2 * k)}" width="{_f(w * k)}" '
             f'height="{_f(stem * k)}" rx="{_f(w / 2 * k)}"/>']
    for n, x, y, s in seeds:
        delay = stem_ms * 0.8 + grow_ms * (n / N) ** 0.8
        parts.append(f'<circle class="s" style="animation-delay:{delay:.0f}ms" '
                     f'cx="{_f(x * k)}" cy="{_f(-y * k)}" r="{_f(s * k)}"/>')
    parts.append("</svg>")
    return "".join(parts)


def svg_favicon() -> str:
    """S tier that follows the browser theme (SVG favicons cannot use currentColor)."""
    body = svg_solid().replace(' fill="currentColor"', "")
    dark = "#%02X%02X%02X" % DARK_FG
    light = "#%02X%02X%02X" % LIGHT_FG
    style = f"<style>path,rect{{fill:{light}}}@media (prefers-color-scheme:dark){{path,rect{{fill:{dark}}}}}</style>"
    return body.replace('aria-label="Phynoma">', 'aria-label="Phynoma">' + style, 1)


# ---------------------------------------------------------------- raster (drawn at the target size, supersampled)

def raster(tier: str, size: int, bg=DARK_BG, fg=DARK_FG, pad: float | None = None, ss: int = 8,
           transparent: bool = False) -> Image.Image:
    if pad is None:
        pad = 0.04 if tier == "S" else 0.08
    S = size * ss
    if transparent:
        im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        ink, hole = fg + (255,), (0, 0, 0, 0)
    else:
        im = Image.new("RGB", (S, S), bg)
        ink, hole = fg, bg
    d = ImageDraw.Draw(im)
    stem = TIERS[tier]["stem"]
    u = S * (1 - 2 * pad) / stem                       # px per unit
    cx = cy = S / 2
    if tier == "S":
        t = TIERS["S"]
        w = t["stem_w"]
        d.ellipse([cx - u / 2, cy - u / 2, cx + u / 2, cy + u / 2], fill=ink)
        a = (w / 2 + t["gap"]) * u
        d.rectangle([cx - a, cy - u / 2 - 1, cx + a, cy + u / 2 + 1], fill=hole)
    else:
        seeds, w, _ = seeded(**TIERS[tier])
        for _, x, y, s in seeds:
            d.ellipse([cx + (x - s) * u, cy - (y + s) * u, cx + (x + s) * u, cy - (y - s) * u], fill=ink)
    hw = w / 2 * u
    y0, y1 = cy - stem / 2 * u + hw, cy + stem / 2 * u - hw
    d.rectangle([cx - hw, y0, cx + hw, y1], fill=ink)
    for yy in (y0, y1):
        d.ellipse([cx - hw, yy - hw, cx + hw, yy + hw], fill=ink)
    return im.resize((size, size), Image.LANCZOS)


def tier_for(size: int) -> str:
    return "L" if size >= 256 else ("M" if size >= 48 else "S")


def tile(tier: str, size: int, mark_ratio: float) -> Image.Image:
    """Warm-white mark on a charcoal rounded square: readable on both light and dark surroundings."""
    ss = 8
    S = size * ss
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(im).rounded_rectangle([0, 0, S - 1, S - 1], radius=int(S * 0.2237), fill=DARK_BG + (255,))
    mark = raster(tier, int(S * mark_ratio), transparent=True, pad=0.0, ss=2)
    im.alpha_composite(mark, ((S - mark.width) // 2, (S - mark.height) // 2))
    return im.resize((size, size), Image.LANCZOS)


# ---------------------------------------------------------------- preview sheet

def preview(path: Path) -> None:
    sizes = [16, 24, 32, 48, 64, 128, 256]
    gap, label_h = 24, 28
    font = None
    for cand in ("C:/Windows/Fonts/msyh.ttc", "/System/Library/Fonts/PingFang.ttc",
                 "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"):
        try:
            font = ImageFont.truetype(cand, 16)
            break
        except OSError:
            pass
    font = font or ImageFont.load_default()
    rows = [("深色 · 按尺寸自动选档", DARK_BG, DARK_FG, None), ("浅色 · 按尺寸自动选档", LIGHT_BG, LIGHT_FG, None),
            ("L 档硬缩小（对照：小尺寸为何要分档）", DARK_BG, DARK_FG, "L")]
    col = lambda s: max(s, 64)
    W = gap + sum(col(s) + gap for s in sizes)
    H = gap + len(rows) * (label_h + max(sizes) + 22 + gap)
    sheet = Image.new("RGB", (W, H), (12, 12, 13))
    d = ImageDraw.Draw(sheet)
    y = gap
    for title, bg, fg, forced in rows:
        d.text((gap, y), title, fill=(200, 196, 188), font=font)
        y += label_h
        x = gap
        for s in sizes:
            t = forced or tier_for(s)
            sheet.paste(raster(t, s, bg, fg), (x, y + max(sizes) - s))
            d.text((x, y + max(sizes) + 4), f"{s}px · {t}", fill=(120, 118, 112), font=font)
            x += col(s) + gap
        y += max(sizes) + 22 + gap
    sheet.save(path)


# ---------------------------------------------------------------- main

def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    files = {
        "phynoma-L.svg": svg_seeded("L"),
        "phynoma-M.svg": svg_seeded("M"),
        "phynoma-S.svg": svg_solid(),
        "phynoma-grow.svg": svg_grow("L"),
        "favicon.svg": svg_favicon(),
    }
    for name, text in files.items():
        (out / name).write_text(text, encoding="utf-8")
    raster("L", 1024).save(out / "phynoma-L-dark.png")
    raster("L", 1024, LIGHT_BG, LIGHT_FG).save(out / "phynoma-L-light.png")
    raster("L", 1024, transparent=True).save(out / "phynoma-L-transparent.png")
    raster("M", 256).save(out / "phynoma-M-dark.png")
    raster("M", 256, LIGHT_BG, LIGHT_FG).save(out / "phynoma-M-light.png")
    tile("M", 1024, 0.62).save(out / "app-icon-1024.png")       # app icons are mostly seen at 48–180 px
    # favicon.ico (fallback for browsers without SVG favicons): each size drawn on its own
    icons = [tile("S", s, 0.80) for s in (16, 32, 48)]
    icons[-1].save(out / "favicon.ico", sizes=[(16, 16), (32, 32), (48, 48)], append_images=icons[:-1])
    preview(out / "preview.png")
    for p in sorted(out.iterdir()):
        print(f"  {p.name:28s} {p.stat().st_size / 1024:8.1f} KB")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_name("out"))
