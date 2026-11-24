"""Phynoma 数学 Logo 资产生成器（Golden-Powers Phi-Genesis）。

完全由黄金比例 phi = (1 + sqrt(5)) / 2 的整数次幂序列定义：
- Phenomena 外视界圆：x^2 + y^2 = phi^0 = 1
- Nomos 双对称演化圆：(x -+ phi^-2)^2 + y^2 = (phi^-1)^2
  * 由 phi^-1 + phi^-2 = 1，两圆与外圆在 (+-1, 0) 精确内切
  * 由 phi^-1 - phi^-2 = phi^-3，交集自动涌现中央 Phi 纺锤，顶点在 (0, +-phi^-1.5)
- Physis 初始奇点核心：x^2 + y^2 <= (phi^-4)^2，与纺锤边界保持 phi^-5 黄金留白

运行后生成 desktop/icon.svg、desktop/icon.png（512x512）、多分辨率 desktop/icon.ico、
macOS 原生 desktop/icon.icns，以及 VS Code 插件图标（vscode-extension/media/）。
"""
from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path

PHI = (1.0 + math.sqrt(5.0)) / 2.0
INV1 = PHI ** -1
INV2 = PHI ** -2
INV3 = PHI ** -3
INV4 = PHI ** -4
INV5 = PHI ** -5
INV15 = PHI ** -1.5

ROOT = Path(__file__).resolve().parent.parent
DESKTOP_DIR = ROOT / "desktop"
VSCODE_MEDIA_DIR = ROOT / "vscode-extension" / "media"
PREBUILT_1024 = ROOT / "logo" / "out" / "app-icon-1024.png"


def clamp(val: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return lo if val < lo else (hi if val > hi else val)


def smoothstep(edge0: float, edge1: float, val: float) -> float:
    t = clamp((val - edge0) / (edge1 - edge0))
    return t * t * (3.0 - 2.0 * t)


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def lerp_rgb(c0: tuple[float, float, float], c1: tuple[float, float, float], t: float) -> tuple[float, float, float]:
    t = clamp(t)
    return (lerp(c0[0], c1[0], t), lerp(c0[1], c1[1], t), lerp(c0[2], c1[2], t))


def blend(bg: tuple[float, float, float], fg: tuple[float, float, float], alpha: float) -> tuple[float, float, float]:
    alpha = clamp(alpha)
    return (
        bg[0] * (1.0 - alpha) + fg[0] * alpha,
        bg[1] * (1.0 - alpha) + fg[1] * alpha,
        bg[2] * (1.0 - alpha) + fg[2] * alpha,
    )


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


def render_rgba(size: int) -> bytes:
    rgba = bytearray(size * size * 4)
    stroke_boost = 1.0 if size >= 64 else (1.16 if size >= 32 else 1.38)
    hw0 = (INV4 * 0.45) * stroke_boost
    hw1 = (INV5 * 0.56) * stroke_boost
    r_seed = INV4

    bg_top = (22.0, 27.0, 38.0)
    bg_bot = (11.0, 14.0, 21.0)
    ring_c0 = (234.0, 243.0, 255.0)
    ring_c1 = (94.0, 234.0, 212.0)
    inner_c0 = (186.0, 224.0, 255.0)
    inner_c1 = (45.0, 212.0, 191.0)
    seed_hi = (125.0, 249.0, 255.0)
    seed_lo = (14.0, 165.0, 233.0)

    aa = 2.0 / size
    pad = size * 0.03
    half_box = size * 0.5 - pad
    r_box = half_box * 0.46
    samples = 3 if size <= 64 else (2 if size <= 256 else 1)
    offsets = [(idx + 0.5) / samples - 0.5 for idx in range(samples)]
    inv_samples = 1.0 / (samples * samples)

    for py in range(size):
        fy = py / max(1, size - 1)
        base_card = lerp_rgb(bg_top, bg_bot, fy)
        border_col = lerp_rgb((255.0, 255.0, 255.0), (148.0, 163.0, 184.0), fy)
        for px in range(size):
            ux = abs(px + 0.5 - size * 0.5) - (half_box - r_box)
            uy = abs(py + 0.5 - size * 0.5) - (half_box - r_box)
            d_box = math.hypot(max(ux, 0.0), max(uy, 0.0)) + min(max(ux, uy), 0.0) - r_box
            a_box = 1.0 - smoothstep(-0.65, 0.65, d_box)
            if a_box <= 0.001:
                continue

            col = base_card
            rx = (px + 0.5) / size - 0.5
            ry = (py + 0.5) / size - 0.5
            rad_sq = rx * rx + ry * ry
            col = blend(col, (45.0, 212.0, 191.0), math.exp(-rad_sq * 13.0) * 0.14)
            col = blend(col, (56.0, 189.0, 248.0), math.exp(-rad_sq * 32.0) * 0.12)
            border_a = (1.0 - smoothstep(-0.6, 0.6, abs(d_box + 0.6))) * 0.14
            col = blend(col, border_col, border_a)

            acc_r = acc_g = acc_b = 0.0
            for sy in offsets:
                for sx in offsets:
                    nx = ((px + 0.5 + sx) / size - 0.5) * 2.74
                    ny = -((py + 0.5 + sy) / size - 0.5) * 2.74
                    sample_col = col

                    dl_in = math.hypot(nx + INV2, ny) - INV1
                    dr_in = math.hypot(nx - INV2, ny) - INV1
                    d_vesica = max(dl_in, dr_in)
                    a_vesica = (1.0 - smoothstep(-aa, aa, d_vesica)) * 0.12
                    if a_vesica > 0.001:
                        sample_col = blend(sample_col, (45.0, 212.0, 191.0), a_vesica)

                    gt = clamp(0.5 + (nx * 0.42 - ny * 0.48))

                    d_inner = min(abs(dl_in), abs(dr_in)) - hw1
                    a_inner = 1.0 - smoothstep(-aa, aa, d_inner)
                    if a_inner > 0.001:
                        sample_col = blend(sample_col, lerp_rgb(inner_c0, inner_c1, gt), a_inner * 0.86)

                    d_outer = abs(math.hypot(nx, ny) - 1.0) - hw0
                    a_outer = 1.0 - smoothstep(-aa, aa, d_outer)
                    if a_outer > 0.001:
                        sample_col = blend(sample_col, lerp_rgb(ring_c0, ring_c1, gt), a_outer)

                    d_seed = math.hypot(nx, ny) - r_seed
                    a_seed = 1.0 - smoothstep(-aa, aa, d_seed)
                    if a_seed > 0.001:
                        sg = clamp(0.5 + (nx * 1.6 - ny * 2.2))
                        sample_col = blend(sample_col, lerp_rgb(seed_hi, seed_lo, sg), a_seed)

                    acc_r += sample_col[0]
                    acc_g += sample_col[1]
                    acc_b += sample_col[2]

            idx = (py * size + px) * 4
            rgba[idx] = int(clamp(acc_r * inv_samples, 0.0, 255.0) + 0.5)
            rgba[idx + 1] = int(clamp(acc_g * inv_samples, 0.0, 255.0) + 0.5)
            rgba[idx + 2] = int(clamp(acc_b * inv_samples, 0.0, 255.0) + 0.5)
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


def build_svg() -> str:
    r0 = 36.5
    r1 = r0 * INV1
    d1 = r0 * INV2
    r_seed = r0 * INV4
    vy = r0 * INV15
    w0 = r0 * INV4 * 0.90
    w1 = r0 * INV5 * 1.12
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" width="256" height="256" fill="none">
  <defs>
    <linearGradient id="bg" x1="50" y1="3" x2="50" y2="97" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#161b26"/>
      <stop offset="100%" stop-color="#0b0e15"/>
    </linearGradient>
    <radialGradient id="aura" cx="50" cy="50" r="38" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#38bdf8" stop-opacity="0.22"/>
      <stop offset="55%" stop-color="#2dd4bf" stop-opacity="0.09"/>
      <stop offset="100%" stop-color="#2dd4bf" stop-opacity="0"/>
    </radialGradient>
    <linearGradient id="ring" x1="18" y1="18" x2="82" y2="82" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#eaf3ff"/>
      <stop offset="100%" stop-color="#5eead4"/>
    </linearGradient>
    <linearGradient id="inner" x1="18" y1="18" x2="82" y2="82" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#bae0ff"/>
      <stop offset="100%" stop-color="#2dd4bf"/>
    </linearGradient>
    <linearGradient id="seed" x1="45" y1="44" x2="55" y2="56" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#7df9ff"/>
      <stop offset="100%" stop-color="#0ea5e9"/>
    </linearGradient>
  </defs>
  <rect x="3" y="3" width="94" height="94" rx="21.6" fill="url(#bg)" stroke="#ffffff" stroke-opacity="0.12" stroke-width="1"/>
  <circle cx="50" cy="50" r="38" fill="url(#aura)"/>
  <path d="M 50 {50 - vy:.4f} A {r1:.4f} {r1:.4f} 0 0 1 50 {50 + vy:.4f} A {r1:.4f} {r1:.4f} 0 0 1 50 {50 - vy:.4f} Z" fill="#2dd4bf" fill-opacity="0.12"/>
  <circle cx="{50 - d1:.4f}" cy="50" r="{r1:.4f}" stroke="url(#inner)" stroke-opacity="0.88" stroke-width="{w1:.4f}"/>
  <circle cx="{50 + d1:.4f}" cy="50" r="{r1:.4f}" stroke="url(#inner)" stroke-opacity="0.88" stroke-width="{w1:.4f}"/>
  <circle cx="50" cy="50" r="{r0:.4f}" stroke="url(#ring)" stroke-width="{w0:.4f}"/>
  <circle cx="50" cy="50" r="{r_seed:.4f}" fill="url(#seed)"/>
</svg>
'''


def build_activity_bar_svg() -> str:
    """VS Code Activity Bar 专用单色矢量图标（自动跟随 VS Code 主题前景色）。"""
    r0 = 39.0
    r1 = r0 * INV1
    d1 = r0 * INV2
    r_seed = r0 * INV4 * 1.15
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" width="24" height="24" fill="none">
  <circle cx="{50 - d1:.2f}" cy="50" r="{r1:.2f}" stroke="currentColor" stroke-opacity="0.88" stroke-width="5.2"/>
  <circle cx="{50 + d1:.2f}" cy="50" r="{r1:.2f}" stroke="currentColor" stroke-opacity="0.88" stroke-width="5.2"/>
  <circle cx="50" cy="50" r="{r0:.2f}" stroke="currentColor" stroke-width="6.4"/>
  <circle cx="50" cy="50" r="{r_seed:.2f}" fill="currentColor"/>
</svg>
'''


def main() -> None:
    DESKTOP_DIR.mkdir(parents=True, exist_ok=True)
    VSCODE_MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    svg_path = DESKTOP_DIR / "icon.svg"
    png_path = DESKTOP_DIR / "icon.png"
    ico_path = DESKTOP_DIR / "icon.ico"
    icns_path = DESKTOP_DIR / "icon.icns"
    vscode_png_path = VSCODE_MEDIA_DIR / "icon.png"
    vscode_svg_path = VSCODE_MEDIA_DIR / "activity-bar.svg"

    svg_path.write_text(build_svg(), encoding="utf-8")
    vscode_svg_path.write_text(build_activity_bar_svg(), encoding="utf-8")

    rendered: dict[int, bytes] = {}
    for size in (512, 256, 128, 64, 48, 32, 16):
        rendered[size] = encode_png_rgba(size, size, render_rgba(size))

    png_path.write_bytes(rendered[512])
    vscode_png_path.write_bytes(rendered[128])

    ico_frames = [(s, rendered[s]) for s in (256, 64, 48, 32, 16)]
    ico_path.write_bytes(build_ico(ico_frames))

    icns_frames: list[tuple[int, bytes]] = [(s, rendered[s]) for s in (128, 256, 512)]
    if PREBUILT_1024.is_file():
        icns_frames.append((1024, PREBUILT_1024.read_bytes()))
    icns_path.write_bytes(build_icns(icns_frames))

    print(
        f"Generated {svg_path.name}, {png_path.name} ({png_path.stat().st_size} B), "
        f"{ico_path.name} ({ico_path.stat().st_size} B), {icns_path.name} ({icns_path.stat().st_size} B), "
        f"vscode-extension/media/icon.png & activity-bar.svg"
    )


if __name__ == "__main__":
    main()
