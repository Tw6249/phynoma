"""Phynoma 参数化品牌 Logo 资产生成器（Golden Phi / Unfold）。

以 logo/brand.config.json 为唯一数据源（Single Source of Truth），纯 Python 标准库零依赖运行。
每次修改参数或配色后执行：
    python scripts/generate_logo.py

即可一键重新生成并同步：
- logo/out/：主品牌 SVG（彩色 / 单色 / App Icon / 深浅横版 Lockup）、1024px PNG、favicon.svg/ico
- desktop/：icon.svg、icon.png（512x512）、icon.ico（多分辨率）、icon.icns（128–1024）与 main.cjs 启动页图标
- vscode-extension/media/：icon.png（128x128）与 activity-bar.svg（24px 纯单色侧边栏图标）
- frontend/：src/brand/logoConfig.ts、index.html Favicon、src/index.css 品牌渐变变量
"""
from __future__ import annotations

import argparse
import json
import math
import re
import struct
import urllib.parse
import zlib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = ROOT / "logo" / "brand.config.json"
LOGO_OUT_DIR = ROOT / "logo" / "out"
DESKTOP_DIR = ROOT / "desktop"
DESKTOP_MAIN_PATH = DESKTOP_DIR / "main.cjs"
VSCODE_MEDIA_DIR = ROOT / "vscode-extension" / "media"
VSCODE_WEBVIEW_HOST_PATH = ROOT / "vscode-extension" / "src" / "webviewHost.ts"
FRONTEND_DIR = ROOT / "frontend"
FRONTEND_CONFIG_TS = FRONTEND_DIR / "src" / "brand" / "logoConfig.ts"
FRONTEND_INDEX_HTML = FRONTEND_DIR / "index.html"
FRONTEND_INDEX_CSS = FRONTEND_DIR / "src" / "index.css"

TWO_PI = 2.0 * math.pi


def clamp(val: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return lo if val < lo else (hi if val > hi else val)


def smoothstep(edge0: float, edge1: float, val: float) -> float:
    t = clamp((val - edge0) / (edge1 - edge0))
    return t * t * (3.0 - 2.0 * t)


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def hex_to_rgb(hex_color: str) -> tuple[float, float, float]:
    cleaned = hex_color.strip().lstrip("#")
    if len(cleaned) == 3:
        cleaned = "".join(ch * 2 for ch in cleaned)
    return (
        float(int(cleaned[0:2], 16)),
        float(int(cleaned[2:4], 16)),
        float(int(cleaned[4:6], 16)),
    )


def parse_stops(stops: list[dict[str, Any]]) -> list[tuple[float, tuple[float, float, float]]]:
    parsed: list[tuple[float, tuple[float, float, float]]] = []
    for stop in stops:
        raw_off = str(stop["offset"]).strip()
        pos = float(raw_off[:-1]) / 100.0 if raw_off.endswith("%") else float(raw_off)
        parsed.append((clamp(pos), hex_to_rgb(stop["color"])))
    parsed.sort(key=lambda item: item[0])
    return parsed


def sample_gradient(stops: list[tuple[float, tuple[float, float, float]]], t: float) -> tuple[float, float, float]:
    t = clamp(t)
    if t <= stops[0][0]:
        return stops[0][1]
    if t >= stops[-1][0]:
        return stops[-1][1]
    for idx in range(len(stops) - 1):
        t0, c0 = stops[idx]
        t1, c1 = stops[idx + 1]
        if t <= t1:
            local = (t - t0) / max(1e-6, t1 - t0)
            return (
                lerp(c0[0], c1[0], local),
                lerp(c0[1], c1[1], local),
                lerp(c0[2], c1[2], local),
            )
    return stops[-1][1]


def blend(bg: tuple[float, float, float], fg: tuple[float, float, float], alpha: float) -> tuple[float, float, float]:
    alpha = clamp(alpha)
    return (
        bg[0] * (1.0 - alpha) + fg[0] * alpha,
        bg[1] * (1.0 - alpha) + fg[1] * alpha,
        bg[2] * (1.0 - alpha) + fg[2] * alpha,
    )


def polar_to_cartesian(cx: float, cy: float, radius: float, angle_deg: float) -> tuple[float, float]:
    rad = math.radians(angle_deg)
    return (cx + radius * math.cos(rad), cy + radius * math.sin(rad))


def describe_clockwise_arc(cx: float, cy: float, radius: float, start_deg: float, sweep_deg: float) -> str:
    sx, sy = polar_to_cartesian(cx, cy, radius, start_deg)
    ex, ey = polar_to_cartesian(cx, cy, radius, start_deg + sweep_deg)
    large_arc = 1 if sweep_deg > 180.0 else 0
    return f"M {sx:.2f} {sy:.2f} A {radius:g} {radius:g} 0 {large_arc} 1 {ex:.2f} {ey:.2f}"


def build_geometry(cfg: dict[str, Any], *, optical_center: bool = True) -> dict[str, Any]:
    geo = cfg["geometry"]
    ox = float(geo.get("opticalOffsetX", 0.0)) if optical_center else 0.0
    oy = float(geo.get("opticalOffsetY", 0.0)) if optical_center else 0.0
    cx = float(geo["centerX"]) + ox
    cy = float(geo["centerY"]) + oy
    stem_x = float(geo["stemX"]) + ox
    stem_bottom_y = float(geo["stemBottomY"]) + oy
    r1 = float(geo["innerRadius"])
    r2 = float(geo["outerRadius"])
    outer_start = float(geo["outerStartDeg"])
    unfold_sweep = float(geo["unfoldSweep"])
    echo_gap = float(geo["echoGapDeg"])
    echo_sweep = float(geo["echoSweepDeg"])
    echo_start = outer_start + unfold_sweep + echo_gap

    inner_path = f"M {stem_x:.2f} {stem_bottom_y:.2f} L {stem_x:.2f} {cy:.2f} A {r1:g} {r1:g} 0 1 1 {cx:.2f} {cy + r1:.2f}"
    outer_main_path = describe_clockwise_arc(cx, cy, r2, outer_start, unfold_sweep)
    outer_echo_path = describe_clockwise_arc(cx, cy, r2, echo_start, echo_sweep)
    return {
        "cx": cx,
        "cy": cy,
        "stem_x": stem_x,
        "stem_bottom_y": stem_bottom_y,
        "r1": r1,
        "r2": r2,
        "outer_start_deg": outer_start,
        "unfold_sweep_deg": unfold_sweep,
        "echo_start_deg": echo_start,
        "echo_sweep_deg": echo_sweep,
        "stroke_width": float(geo["strokeWidth"]),
        "core_radius": float(geo["coreRadius"]),
        "inner_path": inner_path,
        "outer_main_path": outer_main_path,
        "outer_echo_path": outer_echo_path,
    }


def build_gradient_defs(cfg: dict[str, Any], grad_id: str, stops_key: str = "darkStops", indent: str = "  ") -> str:
    grad = cfg["colors"]["gradient"]
    stops_xml = "\n".join(
        f'{indent}    <stop offset="{stop["offset"]}" stop-color="{stop["color"]}"/>'
        for stop in grad[stops_key]
    )
    return (
        f"{indent}<defs>\n"
        f'{indent}  <linearGradient id="{grad_id}" x1="{grad["x1"]}" y1="{grad["y1"]}" '
        f'x2="{grad["x2"]}" y2="{grad["y2"]}" gradientUnits="userSpaceOnUse">\n'
        f"{stops_xml}\n"
        f"{indent}  </linearGradient>\n"
        f"{indent}</defs>"
    )


def build_mark_primitives(
    geom: dict[str, Any],
    paint: str,
    *,
    stroke_width: float | None = None,
    core_radius: float | None = None,
    show_echo: bool = True,
    indent: str = "  ",
) -> str:
    sw = geom["stroke_width"] if stroke_width is None else stroke_width
    rc = geom["core_radius"] if core_radius is None else core_radius
    lines = [
        f'{indent}<circle cx="{geom["cx"]:.2f}" cy="{geom["cy"]:.2f}" r="{rc:g}" fill="{paint}"/>',
        f'{indent}<path d="{geom["inner_path"]}" stroke="{paint}" stroke-width="{sw:g}" stroke-linecap="round" stroke-linejoin="round"/>',
        f'{indent}<path d="{geom["outer_main_path"]}" stroke="{paint}" stroke-width="{sw:g}" stroke-linecap="round"/>',
    ]
    if show_echo and geom["echo_sweep_deg"] > 0.0:
        lines.append(
            f'{indent}<path d="{geom["outer_echo_path"]}" stroke="{paint}" stroke-width="{sw:g}" stroke-linecap="round"/>'
        )
    return "\n".join(lines)


def build_standalone_icon_svg(cfg: dict[str, Any], *, mode: str = "dark", size: int | None = None) -> str:
    geom = build_geometry(cfg, optical_center=True)
    size_attr = f' width="{size}" height="{size}"' if size else ""
    if mode == "mono":
        body = build_mark_primitives(geom, "currentColor")
        return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"{size_attr} fill="none">\n{body}\n</svg>\n'
    stops_key = "lightStops" if mode == "light" else "darkStops"
    defs = build_gradient_defs(cfg, "phynoma-grad", stops_key=stops_key)
    body = build_mark_primitives(geom, "url(#phynoma-grad)")
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"{size_attr} fill="none">\n{defs}\n{body}\n</svg>\n'


def build_app_icon_svg(
    cfg: dict[str, Any],
    *,
    size: int = 256,
    stroke_width: float | None = None,
    core_radius: float | None = None,
    show_echo: bool = True,
    compact: bool = False,
) -> str:
    geom = build_geometry(cfg, optical_center=True)
    app = cfg["colors"]["appIcon"]
    grad = cfg["colors"]["gradient"]
    opt = cfg["optical"]
    scale = float(app["markScale"])
    tx = 50.0 * (1.0 - scale)
    rx = round(94.0 * float(app["cornerRadiusRatio"]), 2)
    sw = float(opt.get("appIconStrokeWidth", geom["stroke_width"])) if stroke_width is None else stroke_width
    rc = float(opt.get("appIconCoreRadius", geom["core_radius"])) if core_radius is None else core_radius

    bg_stops = app.get("bgStops") or [
        {"offset": "0%", "color": app.get("bgTop", "#4F46E5")},
        {"offset": "100%", "color": app.get("bgBottom", "#10B981")},
    ]
    bg_grad = app.get("bgGradient") or {"x1": 50, "y1": 3, "x2": 50, "y2": 97}
    mark_color = str(app.get("markColor", "gradient"))
    use_grad_mark = mark_color in ("gradient", "light-gradient", "dark-gradient")
    mark_stops_key = "lightStops" if mark_color == "light-gradient" else "darkStops"
    highlight_color = app.get("highlightColor")
    highlight_opacity = float(app.get("highlightOpacity", 0.0))

    bg_stops_compact = "".join(
        f'<stop offset="{stop["offset"]}" stop-color="{stop["color"]}"/>'
        for stop in bg_stops
    )
    mark_stops_compact = "".join(
        f'<stop offset="{stop["offset"]}" stop-color="{stop["color"]}"/>'
        for stop in grad[mark_stops_key]
    )
    if compact:
        paint = "url(#g)" if use_grad_mark else mark_color
        primitives = build_mark_primitives(
            geom,
            paint,
            stroke_width=sw,
            core_radius=rc,
            show_echo=show_echo,
            indent="",
        ).replace("\n", "")
        mark_grad_def = (
            f'<linearGradient id="g" x1="{grad["x1"]}" y1="{grad["y1"]}" x2="{grad["x2"]}" y2="{grad["y2"]}" gradientUnits="userSpaceOnUse">'
            f'{mark_stops_compact}</linearGradient>'
            if use_grad_mark
            else ""
        )
        hl_def = (
            f'<radialGradient id="hl" cx="30" cy="20" r="65" gradientUnits="userSpaceOnUse">'
            f'<stop offset="0%" stop-color="{highlight_color}" stop-opacity="{highlight_opacity:g}"/>'
            f'<stop offset="100%" stop-color="{highlight_color}" stop-opacity="0"/>'
            f'</radialGradient>'
            if highlight_color and highlight_opacity > 0
            else ""
        )
        hl_rect = f'<rect x="3" y="3" width="94" height="94" rx="{rx:g}" fill="url(#hl)"/>' if hl_def else ""
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" fill="none">'
            f'<defs>'
            f'<linearGradient id="bg" x1="{bg_grad["x1"]}" y1="{bg_grad["y1"]}" x2="{bg_grad["x2"]}" y2="{bg_grad["y2"]}" gradientUnits="userSpaceOnUse">'
            f'{bg_stops_compact}'
            f'</linearGradient>'
            f'{hl_def}{mark_grad_def}'
            f'</defs>'
            f'<rect x="3" y="3" width="94" height="94" rx="{rx:g}" fill="url(#bg)" stroke="{app["borderColor"]}" stroke-opacity="{app["borderOpacity"]}" stroke-width="1"/>'
            f'{hl_rect}'
            f'<g transform="translate({tx:.2f},{tx:.2f}) scale({scale:g})">{primitives}</g>'
            f'</svg>'
        )

    bg_stops_indented = "\n".join(
        f'      <stop offset="{stop["offset"]}" stop-color="{stop["color"]}"/>'
        for stop in bg_stops
    )
    grad_stops_indented = "\n".join(
        f'      <stop offset="{stop["offset"]}" stop-color="{stop["color"]}"/>'
        for stop in grad[mark_stops_key]
    )
    paint = "url(#brand)" if use_grad_mark else mark_color
    primitives = build_mark_primitives(
        geom,
        paint,
        stroke_width=sw,
        core_radius=rc,
        show_echo=show_echo,
        indent="    ",
    )
    extra_defs = []
    extra_rects = []
    if highlight_color and highlight_opacity > 0:
        extra_defs.append(
            f'    <radialGradient id="highlight" cx="30" cy="20" r="65" gradientUnits="userSpaceOnUse">\n'
            f'      <stop offset="0%" stop-color="{highlight_color}" stop-opacity="{highlight_opacity:g}"/>\n'
            f'      <stop offset="100%" stop-color="{highlight_color}" stop-opacity="0"/>\n'
            f'    </radialGradient>'
        )
        extra_rects.append(f'  <rect x="3" y="3" width="94" height="94" rx="{rx:g}" fill="url(#highlight)"/>')
    if app.get("auraTeal"):
        extra_defs.append(
            f'    <radialGradient id="aura-teal" cx="56" cy="46" r="42" gradientUnits="userSpaceOnUse">\n'
            f'      <stop offset="0%" stop-color="{app["auraTeal"]}" stop-opacity="0.18"/>\n'
            f'      <stop offset="100%" stop-color="{app["auraTeal"]}" stop-opacity="0"/>\n'
            f'    </radialGradient>'
        )
        extra_rects.append(f'  <rect x="3" y="3" width="94" height="94" rx="{rx:g}" fill="url(#aura-teal)"/>')
    if app.get("auraIndigo"):
        extra_defs.append(
            f'    <radialGradient id="aura-indigo" cx="30" cy="76" r="38" gradientUnits="userSpaceOnUse">\n'
            f'      <stop offset="0%" stop-color="{app["auraIndigo"]}" stop-opacity="0.16"/>\n'
            f'      <stop offset="100%" stop-color="{app["auraIndigo"]}" stop-opacity="0"/>\n'
            f'    </radialGradient>'
        )
        extra_rects.append(f'  <rect x="3" y="3" width="94" height="94" rx="{rx:g}" fill="url(#aura-indigo)"/>')
    if use_grad_mark:
        extra_defs.append(
            f'    <linearGradient id="brand" x1="{grad["x1"]}" y1="{grad["y1"]}" x2="{grad["x2"]}" y2="{grad["y2"]}" gradientUnits="userSpaceOnUse">\n'
            f'{grad_stops_indented}\n'
            f'    </linearGradient>'
        )
    extra_defs_block = ("\n" + "\n".join(extra_defs)) if extra_defs else ""
    extra_rects_block = ("\n" + "\n".join(extra_rects)) if extra_rects else ""
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" width="{size}" height="{size}" fill="none">
  <defs>
    <linearGradient id="bg" x1="{bg_grad["x1"]}" y1="{bg_grad["y1"]}" x2="{bg_grad["x2"]}" y2="{bg_grad["y2"]}" gradientUnits="userSpaceOnUse">
{bg_stops_indented}
    </linearGradient>{extra_defs_block}
  </defs>
  <rect x="3" y="3" width="94" height="94" rx="{rx:g}" fill="url(#bg)" stroke="{app["borderColor"]}" stroke-opacity="{app["borderOpacity"]}" stroke-width="1"/>{extra_rects_block}
  <g transform="translate({tx:.2f}, {tx:.2f}) scale({scale:g})">
{primitives}
  </g>
</svg>
'''


def build_activity_bar_svg(cfg: dict[str, Any]) -> str:
    """VS Code Activity Bar 专用 24px 纯单色矢量图标（自动跟随 VS Code 主题前景色）。"""
    geom = build_geometry(cfg, optical_center=True)
    opt = cfg["optical"]
    primitives = build_mark_primitives(
        geom,
        "currentColor",
        stroke_width=float(opt["activityBarStrokeWidth"]),
        core_radius=float(opt["activityBarCoreRadius"]),
        show_echo=bool(opt["activityBarShowEcho"]),
        indent="  ",
    )
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" width="24" height="24" fill="none">\n{primitives}\n</svg>\n'


def build_lockup_svg(cfg: dict[str, Any], *, theme: str = "dark") -> str:
    geom = build_geometry(cfg, optical_center=True)
    brand = cfg["brand"]
    is_dark = theme == "dark"
    text_primary = cfg["colors"]["monoDark"] if is_dark else cfg["colors"]["monoLight"]
    text_muted = "#8A8F98" if is_dark else "#5E646E"
    stops_key = "darkStops" if is_dark else "lightStops"
    defs = build_gradient_defs(cfg, f"phynoma-lockup-{theme}", stops_key=stops_key)
    primitives = build_mark_primitives(geom, f"url(#phynoma-lockup-{theme})", indent="    ")
    subtitle = f'{brand["tagline"].upper()} · {brand["taglineZh"]}'
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 430 100" width="430" height="100" fill="none">
{defs}
  <g transform="translate(8, 8) scale(0.84)">
{primitives}
  </g>
  <text x="112" y="54" fill="{text_primary}" font-family="'Space Grotesk', 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif" font-size="36" font-weight="700" letter-spacing="6.5">{brand["wordmark"]}</text>
  <text x="114" y="76" fill="{text_muted}" font-family="'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif" font-size="11" font-weight="500" letter-spacing="3.2">{subtitle}</text>
</svg>
'''


def encode_png_rgba(width: int, height: int, rgba: bytes) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    raw = bytearray()
    stride = width * 4
    for row in range(height):
        raw.append(0)
        raw.extend(rgba[row * stride : (row + 1) * stride])
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b"")


def sd_arc(
    px: float,
    py: float,
    cx: float,
    cy: float,
    radius: float,
    start_rad: float,
    sweep_rad: float,
    sx: float,
    sy: float,
    ex: float,
    ey: float,
) -> float:
    dx = px - cx
    dy = py - cy
    rel = (math.atan2(dy, dx) - start_rad) % TWO_PI
    if rel <= sweep_rad:
        return abs(math.hypot(dx, dy) - radius)
    d_start = math.hypot(px - sx, py - sy)
    d_end = math.hypot(px - ex, py - ey)
    return d_start if d_start < d_end else d_end


def render_rgba(cfg: dict[str, Any], size: int) -> bytes:
    """基于精确解析 SDF 渲染任意分辨率的高质量抗锯齿 App Icon。"""
    geom = build_geometry(cfg, optical_center=True)
    app = cfg["colors"]["appIcon"]
    grad = cfg["colors"]["gradient"]
    opt = cfg["optical"]

    bg_stops = parse_stops(
        app.get("bgStops")
        or [
            {"offset": "0%", "color": app.get("bgTop", "#4F46E5")},
            {"offset": "100%", "color": app.get("bgBottom", "#10B981")},
        ]
    )
    bg_grad = app.get("bgGradient") or {"x1": 50, "y1": 3, "x2": 50, "y2": 97}
    bgx1, bgy1 = float(bg_grad["x1"]) * 0.01, float(bg_grad["y1"]) * 0.01
    bgdx = float(bg_grad["x2"]) * 0.01 - bgx1
    bgdy = float(bg_grad["y2"]) * 0.01 - bgy1
    bglen_sq = max(1e-6, bgdx * bgdx + bgdy * bgdy)

    mark_color_spec = str(app.get("markColor", "gradient"))
    use_grad_mark = mark_color_spec in ("gradient", "light-gradient", "dark-gradient")
    stops = parse_stops(grad["lightStops" if mark_color_spec == "light-gradient" else "darkStops"])
    solid_mark_rgb = None if use_grad_mark else hex_to_rgb(mark_color_spec)

    border_rgb = hex_to_rgb(app["borderColor"])
    border_opacity = float(app["borderOpacity"])
    highlight_rgb = hex_to_rgb(app["highlightColor"]) if app.get("highlightColor") else None
    highlight_opacity = float(app.get("highlightOpacity", 0.0))
    aura_teal = hex_to_rgb(app["auraTeal"]) if app.get("auraTeal") else None
    aura_indigo = hex_to_rgb(app["auraIndigo"]) if app.get("auraIndigo") else None
    mark_scale = float(app["markScale"])
    inv_mark_scale = 1.0 / mark_scale

    base_sw = float(opt.get("appIconStrokeWidth", geom["stroke_width"]))
    base_rc = float(opt.get("appIconCoreRadius", geom["core_radius"]))
    if size <= 24:
        stroke_width = float(opt["faviconStrokeWidth"])
        core_radius = float(opt["faviconCoreRadius"])
        show_echo = bool(opt["faviconShowEcho"])
    elif size <= 48:
        stroke_width = max(base_sw * 1.12, geom["stroke_width"] * float(opt["mediumStrokeBoost"]))
        core_radius = max(base_rc * 1.04, geom["core_radius"] * 1.05)
        show_echo = True
    else:
        stroke_width = base_sw
        core_radius = base_rc
        show_echo = True

    half_sw = stroke_width * 0.5
    cx = geom["cx"]
    cy = geom["cy"]
    stem_x = geom["stem_x"]
    stem_bot = geom["stem_bottom_y"]
    r1 = geom["r1"]
    r2 = geom["r2"]

    inner_start = math.pi
    inner_sweep = 1.5 * math.pi
    isx, isy = stem_x, cy
    iex, iey = cx, cy + r1

    outer_start = math.radians(geom["outer_start_deg"])
    outer_sweep = math.radians(geom["unfold_sweep_deg"])
    osx, osy = polar_to_cartesian(cx, cy, r2, geom["outer_start_deg"])
    oex, oey = polar_to_cartesian(cx, cy, r2, geom["outer_start_deg"] + geom["unfold_sweep_deg"])

    echo_start = math.radians(geom["echo_start_deg"])
    echo_sweep = math.radians(geom["echo_sweep_deg"])
    esx, esy = polar_to_cartesian(cx, cy, r2, geom["echo_start_deg"])
    eex, eey = polar_to_cartesian(cx, cy, r2, geom["echo_start_deg"] + geom["echo_sweep_deg"])
    has_echo = show_echo and geom["echo_sweep_deg"] > 0.0

    gx1, gy1 = float(grad["x1"]), float(grad["y1"])
    gdx = float(grad["x2"]) - gx1
    gdy = float(grad["y2"]) - gy1
    glen_sq = max(1e-6, gdx * gdx + gdy * gdy)

    aa_vb = (100.0 * inv_mark_scale) / size * 0.65
    pad = size * 0.03
    half_box = size * 0.5 - pad
    r_box = (size * 0.94) * float(app["cornerRadiusRatio"])
    samples = 2 if size <= 64 else 1
    offsets = [(idx + 0.5) / samples - 0.5 for idx in range(samples)]
    inv_samples = 1.0 / (samples * samples)

    bbox_min_x = min(stem_x, cx - r2) - half_sw - aa_vb * 2.0
    bbox_max_x = (cx + r2) + half_sw + aa_vb * 2.0
    bbox_min_y = (cy - r2) - half_sw - aa_vb * 2.0
    bbox_max_y = max(stem_bot, cy + r2) + half_sw + aa_vb * 2.0

    inv_size = 1.0 / size
    rgba = bytearray(size * size * 4)
    hypot = math.hypot
    exp = math.exp

    for py in range(size):
        uy = abs(py + 0.5 - size * 0.5) - (half_box - r_box)
        uy_pos = uy if uy > 0.0 else 0.0
        y_norm = (py + 0.5) * inv_size
        dy_hl = y_norm - 0.20
        dy_teal = y_norm - 0.46
        dy_indigo = y_norm - 0.76
        row_offset = py * size * 4
        for px in range(size):
            ux = abs(px + 0.5 - size * 0.5) - (half_box - r_box)
            ux_pos = ux if ux > 0.0 else 0.0
            max_u = ux if ux > uy else uy
            d_box = hypot(ux_pos, uy_pos) + (max_u if max_u < 0.0 else 0.0) - r_box
            a_box = 1.0 - smoothstep(-0.65, 0.65, d_box)
            if a_box <= 0.001:
                continue

            x_norm = (px + 0.5) * inv_size
            bgt = ((x_norm - bgx1) * bgdx + (y_norm - bgy1) * bgdy) / bglen_sq
            col = sample_gradient(bg_stops, bgt)
            if highlight_rgb is not None and highlight_opacity > 0.0:
                dx_hl = x_norm - 0.30
                r_hl = hypot(dx_hl, dy_hl) / 0.65
                if r_hl < 1.0:
                    col = blend(col, highlight_rgb, (1.0 - r_hl) * (1.0 - r_hl) * highlight_opacity)
            if aura_teal is not None:
                dx_teal = x_norm - 0.56
                col = blend(col, aura_teal, exp(-(dx_teal * dx_teal + dy_teal * dy_teal) * 6.0) * 0.16)
            if aura_indigo is not None:
                dx_indigo = x_norm - 0.30
                col = blend(col, aura_indigo, exp(-(dx_indigo * dx_indigo + dy_indigo * dy_indigo) * 7.2) * 0.15)
            border_a = (1.0 - smoothstep(-0.6, 0.6, abs(d_box + 0.6))) * border_opacity
            if border_a > 0.001:
                col = blend(col, border_rgb, border_a)

            mx_center = 50.0 + (x_norm * 100.0 - 50.0) * inv_mark_scale
            my_center = 50.0 + (y_norm * 100.0 - 50.0) * inv_mark_scale
            if bbox_min_x <= mx_center <= bbox_max_x and bbox_min_y <= my_center <= bbox_max_y:
                acc_r = acc_g = acc_b = 0.0
                for sy in offsets:
                    my = 50.0 + ((py + 0.5 + sy) * inv_size * 100.0 - 50.0) * inv_mark_scale
                    stem_clamped_y = cy if my < cy else (stem_bot if my > stem_bot else my)
                    for sx in offsets:
                        mx = 50.0 + ((px + 0.5 + sx) * inv_size * 100.0 - 50.0) * inv_mark_scale
                        d_core = hypot(mx - cx, my - cy) - core_radius
                        d_stem = hypot(mx - stem_x, my - stem_clamped_y) - half_sw
                        d_in = sd_arc(mx, my, cx, cy, r1, inner_start, inner_sweep, isx, isy, iex, iey) - half_sw
                        d_out = sd_arc(mx, my, cx, cy, r2, outer_start, outer_sweep, osx, osy, oex, oey) - half_sw
                        d_mark = d_core if d_core < d_stem else d_stem
                        if d_in < d_mark:
                            d_mark = d_in
                        if d_out < d_mark:
                            d_mark = d_out
                        if has_echo:
                            d_echo = sd_arc(mx, my, cx, cy, r2, echo_start, echo_sweep, esx, esy, eex, eey) - half_sw
                            if d_echo < d_mark:
                                d_mark = d_echo

                        if d_mark < aa_vb:
                            alpha = 1.0 - smoothstep(-aa_vb, aa_vb, d_mark)
                            if solid_mark_rgb is not None:
                                fg = solid_mark_rgb
                            else:
                                gt = ((mx - gx1) * gdx + (my - gy1) * gdy) / glen_sq
                                fg = sample_gradient(stops, gt)
                            sample_col = blend(col, fg, alpha)
                        else:
                            sample_col = col
                        acc_r += sample_col[0]
                        acc_g += sample_col[1]
                        acc_b += sample_col[2]
                out_r = acc_r * inv_samples
                out_g = acc_g * inv_samples
                out_b = acc_b * inv_samples
            else:
                out_r, out_g, out_b = col

            idx = row_offset + px * 4
            rgba[idx] = int(clamp(out_r, 0.0, 255.0) + 0.5)
            rgba[idx + 1] = int(clamp(out_g, 0.0, 255.0) + 0.5)
            rgba[idx + 2] = int(clamp(out_b, 0.0, 255.0) + 0.5)
            rgba[idx + 3] = int(clamp(a_box * 255.0, 0.0, 255.0) + 0.5)
    return bytes(rgba)


def build_ico(frames: list[tuple[int, bytes]]) -> bytes:
    """构建包含多尺寸 PNG 帧的标准 Windows .ico 文件（Vista+ 全原生支持 PNG-in-ICO）。"""
    count = len(frames)
    header = struct.pack("<HHH", 0, 1, count)
    entries = bytearray()
    offset = 6 + 16 * count
    for size, png_data in frames:
        dim = 0 if size >= 256 else size
        entries.extend(struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(png_data), offset))
        offset += len(png_data)
    return header + bytes(entries) + b"".join(png_data for _, png_data in frames)


def build_icns(frames: list[tuple[int, bytes]]) -> bytes:
    """把 PNG 帧打包成标准 macOS .icns 容器（ic07=128, ic08=256, ic09=512, ic10=1024）。"""
    os_types = {128: b"ic07", 256: b"ic08", 512: b"ic09", 1024: b"ic10"}
    chunks = bytearray()
    for size, png_data in sorted(frames, key=lambda item: item[0]):
        tag = os_types.get(size)
        if not tag:
            continue
        chunks.extend(tag)
        chunks.extend(struct.pack(">I", 8 + len(png_data)))
        chunks.extend(png_data)
    total_len = 8 + len(chunks)
    return b"icns" + struct.pack(">I", total_len) + bytes(chunks)


def sync_frontend_config_ts(cfg: dict[str, Any]) -> None:
    geom = build_geometry(cfg, optical_center=True)
    payload = {
        "brand": cfg["brand"],
        "scheme": cfg["scheme"],
        "geometry": cfg["geometry"],
        "optical": cfg["optical"],
        "colors": cfg["colors"],
        "paths": {
            "cx": round(geom["cx"], 2),
            "cy": round(geom["cy"], 2),
            "inner": geom["inner_path"],
            "outerMain": geom["outer_main_path"],
            "outerEcho": geom["outer_echo_path"],
        },
    }
    FRONTEND_CONFIG_TS.parent.mkdir(parents=True, exist_ok=True)
    content = (
        "// 自动生成自 logo/brand.config.json，请勿手工编辑；修改参数或配色后运行 python scripts/generate_logo.py\n"
        f"export const PHYNOMA_LOGO_CONFIG = {json.dumps(payload, ensure_ascii=False, indent=2)} as const;\n"
    )
    FRONTEND_CONFIG_TS.write_text(content, encoding="utf-8")


def sync_frontend_favicon(cfg: dict[str, Any]) -> None:
    if not FRONTEND_INDEX_HTML.is_file():
        return
    opt = cfg["optical"]
    compact_svg = build_app_icon_svg(
        cfg,
        stroke_width=float(opt["faviconStrokeWidth"]),
        core_radius=float(opt["faviconCoreRadius"]),
        show_echo=bool(opt["faviconShowEcho"]),
        compact=True,
    )
    data_uri = "data:image/svg+xml," + urllib.parse.quote(compact_svg, safe=":/;,'=()")
    html = FRONTEND_INDEX_HTML.read_text(encoding="utf-8")
    updated, count = re.subn(
        r'<link\s+rel="icon"\s+href="[^"]*"\s*/?>',
        f'<link rel="icon" href="{data_uri}" />',
        html,
        count=1,
    )
    if count:
        FRONTEND_INDEX_HTML.write_text(updated, encoding="utf-8")


def sync_frontend_css_tokens(cfg: dict[str, Any]) -> None:
    if not FRONTEND_INDEX_CSS.is_file():
        return
    grad = cfg["colors"]["gradient"]
    light_stops = grad["lightStops"]
    dark_stops = grad["darkStops"]
    css = FRONTEND_INDEX_CSS.read_text(encoding="utf-8")
    light_block = (
        "/* @logo-tokens-light:start */\n"
        f'  --logo-grad-start: {light_stops[0]["color"]};\n'
        f'  --logo-grad-mid: {light_stops[min(1, len(light_stops) - 1)]["color"]};\n'
        f'  --logo-grad-end: {light_stops[-1]["color"]};\n'
        "  /* @logo-tokens-light:end */"
    )
    css = re.sub(
        r"/\*\s*@logo-tokens-light:start\s*\*/[\s\S]*?/\*\s*@logo-tokens-light:end\s*\*/",
        light_block,
        css,
        count=0,
    )

    def replace_dark(match: re.Match[str]) -> str:
        indent = match.group(1)
        return (
            f"{indent}/* @logo-tokens-dark:start */\n"
            f'{indent}--logo-grad-start: {dark_stops[0]["color"]};\n'
            f'{indent}--logo-grad-mid: {dark_stops[min(1, len(dark_stops) - 1)]["color"]};\n'
            f'{indent}--logo-grad-end: {dark_stops[-1]["color"]};\n'
            f"{indent}/* @logo-tokens-dark:end */"
        )

    css = re.sub(
        r"([ \t]*)/\*\s*@logo-tokens-dark:start\s*\*/[\s\S]*?/\*\s*@logo-tokens-dark:end\s*\*/",
        replace_dark,
        css,
        count=0,
    )
    FRONTEND_INDEX_CSS.write_text(css, encoding="utf-8")


def sync_desktop_splash_svg(cfg: dict[str, Any]) -> None:
    compact_svg = build_app_icon_svg(cfg, compact=True)
    replacement = (
        "// @phynoma-splash-svg:start\n"
        f"const SPLASH_LOGO_SVG = {json.dumps(compact_svg, ensure_ascii=False)};\n"
        "// @phynoma-splash-svg:end"
    )
    for target in (DESKTOP_MAIN_PATH, VSCODE_WEBVIEW_HOST_PATH):
        if not target.is_file():
            continue
        src_text = target.read_text(encoding="utf-8")
        updated, count = re.subn(
            r"// @phynoma-splash-svg:start[\s\S]*?// @phynoma-splash-svg:end",
            replacement,
            src_text,
            count=1,
        )
        if count:
            target.write_text(updated, encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate and sync Phynoma brand logo assets.")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH, help="Path to brand.config.json")
    args = parser.parse_args()

    cfg = json.loads(args.config.read_text(encoding="utf-8"))
    LOGO_OUT_DIR.mkdir(parents=True, exist_ok=True)
    DESKTOP_DIR.mkdir(parents=True, exist_ok=True)
    VSCODE_MEDIA_DIR.mkdir(parents=True, exist_ok=True)

    opt = cfg["optical"]
    app_svg = build_app_icon_svg(cfg, size=256)
    favicon_svg = build_app_icon_svg(
        cfg,
        size=64,
        stroke_width=float(opt["faviconStrokeWidth"]),
        core_radius=float(opt["faviconCoreRadius"]),
        show_echo=bool(opt["faviconShowEcho"]),
    )
    activity_svg = build_activity_bar_svg(cfg)

    svg_path = DESKTOP_DIR / "icon.svg"
    png_path = DESKTOP_DIR / "icon.png"
    ico_path = DESKTOP_DIR / "icon.ico"
    icns_path = DESKTOP_DIR / "icon.icns"
    vscode_png_path = VSCODE_MEDIA_DIR / "icon.png"
    vscode_svg_path = VSCODE_MEDIA_DIR / "activity-bar.svg"

    svg_path.write_text(app_svg, encoding="utf-8")
    vscode_svg_path.write_text(activity_svg, encoding="utf-8")

    (LOGO_OUT_DIR / "phynoma-icon-color.svg").write_text(build_standalone_icon_svg(cfg, mode="dark"), encoding="utf-8")
    (LOGO_OUT_DIR / "phynoma-icon-light.svg").write_text(build_standalone_icon_svg(cfg, mode="light"), encoding="utf-8")
    (LOGO_OUT_DIR / "phynoma-icon-mono.svg").write_text(build_standalone_icon_svg(cfg, mode="mono"), encoding="utf-8")
    (LOGO_OUT_DIR / "phynoma-app-icon.svg").write_text(app_svg, encoding="utf-8")
    (LOGO_OUT_DIR / "phynoma-lockup-dark.svg").write_text(build_lockup_svg(cfg, theme="dark"), encoding="utf-8")
    (LOGO_OUT_DIR / "phynoma-lockup-light.svg").write_text(build_lockup_svg(cfg, theme="light"), encoding="utf-8")
    (LOGO_OUT_DIR / "favicon.svg").write_text(favicon_svg, encoding="utf-8")

    rendered: dict[int, bytes] = {}
    for size in (1024, 512, 256, 128, 64, 48, 32, 16):
        rendered[size] = encode_png_rgba(size, size, render_rgba(cfg, size))

    (LOGO_OUT_DIR / "app-icon-1024.png").write_bytes(rendered[1024])
    (LOGO_OUT_DIR / "favicon.ico").write_bytes(build_ico([(s, rendered[s]) for s in (48, 32, 16)]))
    png_path.write_bytes(rendered[512])
    vscode_png_path.write_bytes(rendered[128])
    ico_path.write_bytes(build_ico([(s, rendered[s]) for s in (256, 64, 48, 32, 16)]))
    icns_path.write_bytes(build_icns([(s, rendered[s]) for s in (128, 256, 512, 1024)]))

    sync_frontend_config_ts(cfg)
    sync_frontend_favicon(cfg)
    sync_frontend_css_tokens(cfg)
    sync_desktop_splash_svg(cfg)

    print(
        f"Generated {svg_path.name}, {png_path.name} ({png_path.stat().st_size} B), "
        f"{ico_path.name} ({ico_path.stat().st_size} B), {icns_path.name} ({icns_path.stat().st_size} B), "
        f"logo/out/*, vscode-extension/media/*, frontend/src/brand/logoConfig.ts & favicon"
    )


if __name__ == "__main__":
    main()
