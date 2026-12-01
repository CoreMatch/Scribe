#!/usr/bin/env python3
"""Scribe 品牌资产生成器（唯一可编辑源 -> 全部交付物）。

依赖：python3、cairosvg、Pillow；可选 ImageMagick（favicon 多尺寸 ICO）、
Ghostscript（CMYK PDF）、poppler pdftops（EPS）。

用法：
    python3 scripts/generate.py

设计事实（与 scribe-construction.md 一致）：
- 母版 1000x1000 U，20 U 网格，活区 800 U。
- 符号：直腰折角 S，中心线粗 64 U，圆头（r=32 U）。
- 字标：SCRIBE 定制几何单线字形，cap 360 U，粗 64 U，圆头。
- H=784 U，W_sym=544 U，C=360 U，G=180 U，Gs=144 U。
"""

from __future__ import annotations

import hashlib
import json
import math
import shutil
import subprocess
from pathlib import Path

import cairosvg
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
BRAND = ROOT

PRIMARY = "#2F6F68"
INK = "#10141A"
PAPER = "#E9EDF3"

STROKE = 64
GRID = 20
CANVAS = 1000

# 符号中心线（母版坐标），端点/圆心均落在 20 U 网格。
SYMBOL_D = "M 740 400 A 240 240 0 0 0 260 400 L 740 600 A 240 240 0 0 1 260 600"
SYMBOL_INK = (228, 128, 772, 872)  # x0,y0,x1,y1（含 64 U 描边）
H = SYMBOL_INK[3] - SYMBOL_INK[1]  # 784
W_SYM = SYMBOL_INK[2] - SYMBOL_INK[0]  # 544

# 字标：SCRIBE，cap=360，起点 x=40，字距按墨迹留白。
WM_CAP = 360
WM_TOP = -WM_CAP + STROKE // 2  # -328
WM_BOT = -STROKE // 2  # -32
LETTERS = [
    ("S", 246, "M 150 -253 A 75 75 0 0 0 0 -253 C 0 -190 150 -170 150 -107 A 75 75 0 0 1 0 -107"),
    ("C", 254, "M 160 -328 A 148 148 0 0 0 160 -32"),
    ("R", 282, "M 0 -32 L 0 -328 L 100 -328 C 168 -328 168 -180 100 -180 L 0 -180 M 96 -180 L 172 -32"),
    ("I", 124, "M 0 -32 L 0 -328"),
    ("B", 262, "M 0 -32 L 0 -328 L 92 -328 C 148 -328 148 -204 92 -204 L 0 -204 "
                "M 0 -204 L 92 -204 C 152 -204 152 -32 92 -32 L 0 -32"),
    ("E", 244, "M 140 -328 L 0 -328 L 0 -32 L 140 -32 M 0 -180 L 120 -180"),
]
WM_X0 = 40
GAP_RATIO = 0.5  # G/C
GS_RATIO = 0.4   # Gs/C
G = int(WM_CAP * GAP_RATIO)    # 180
GS = int(WM_CAP * GS_RATIO)    # 144

SYMBOL_SIZES = [16, 24, 32, 48, 64, 128, 256, 512, 1024]
HORIZONTAL_SIZES = [96, 160, 320, 640, 1280]
STACKED_SIZES = [64, 96, 192, 384, 768]

PI = 3.141592653589793


def fmt(v: float) -> str:
    s = f"{v:.2f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def shift_path(d: str, dx: float, dy: float) -> str:
    """仅支持 M/L/C/A/Z 的绝对坐标平移，用于交付前扁平化 transform。"""
    toks = d.replace(",", " ").split()
    out: list[str] = []
    i = 0
    cmd = None
    while i < len(toks):
        t = toks[i]
        if t.isalpha():
            cmd = t
            out.append(t)
            i += 1
            continue
        if cmd in ("M", "L"):
            x, y = float(toks[i]), float(toks[i + 1]); i += 2
            out += [fmt(x + dx), fmt(y + dy)]
        elif cmd == "C":
            for _ in range(3):
                x, y = float(toks[i]), float(toks[i + 1]); i += 2
                out += [fmt(x + dx), fmt(y + dy)]
        elif cmd == "A":
            rx, ry, rot, laf, sf = toks[i:i + 5]; i += 5
            x, y = float(toks[i]), float(toks[i + 1]); i += 2
            out += [rx, ry, rot, laf, sf, fmt(x + dx), fmt(y + dy)]
        else:
            raise ValueError(f"unsupported path command {cmd!r} in {d!r}")
    return " ".join(out)


def wordmark_paths() -> list[str]:
    x = WM_X0
    paths = []
    for _ch, adv, d in LETTERS:
        paths.append(shift_path(d, x, 0))
        x += adv
    return paths


def svg_doc(w: int | float, h: int | float, body: str, title: str = "Scribe") -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{fmt(w)}" height="{fmt(h)}" '
        f'viewBox="0 0 {fmt(w)} {fmt(h)}" role="img" aria-label="{title}">'
        f"<title>{title}</title>{body}</svg>\n"
    )


def paint(paths: list[str], color: str) -> str:
    body = "".join(f'<path d="{d}"/>' for d in paths)
    return (f'<g fill="none" stroke="{color}" stroke-width="{STROKE}" '
            f'stroke-linecap="round" stroke-linejoin="round">{body}</g>')


def measure_wordmark() -> tuple[float, float, float, float]:
    """渲染后取墨迹外包框（局部坐标，y 轴向上为负）。"""
    body = paint(wordmark_paths(), INK)
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="1600" height="440" '
           f'viewBox="0 -400 1600 440">{body}</svg>')
    tmp = ROOT / ".measure-wordmark.svg"
    png = ROOT / ".measure-wordmark.png"
    tmp.write_text(svg)
    cairosvg.svg2png(url=str(tmp), write_to=str(png), output_width=1600, output_height=440)
    im = Image.open(png).convert("RGBA")
    x0, y0, x1, y1 = im.getchannel("A").getbbox()
    tmp.unlink(); png.unlink()
    return (x0, y0 - 400, x1, y1 - 400)


def round_up(v: float, m: int = GRID) -> int:
    return int(math.ceil(v / m) * m)


def build() -> dict:
    (BRAND / "master").mkdir(parents=True, exist_ok=True)
    (BRAND / "svg").mkdir(exist_ok=True)
    (BRAND / "png").mkdir(exist_ok=True)
    (BRAND / "favicon").mkdir(exist_ok=True)
    (BRAND / "print").mkdir(exist_ok=True)

    wm = wordmark_paths()
    wx0, wy0, wx1, wy1 = measure_wordmark()
    w_word = wx1 - wx0
    wm_h = wy1 - wy0
    assert abs(wm_h - WM_CAP) <= 2, f"wordmark ink height {wm_h} != cap {WM_CAP}"

    # ---------- 横版 ----------
    h_w = round_up(W_SYM + G + w_word)
    h_h = round_up(H)
    h_pad_x = (h_w - (W_SYM + G + w_word)) / 2
    h_pad_y = (h_h - H) / 2
    sym_x = h_pad_x - SYMBOL_INK[0]
    sym_y = h_pad_y - SYMBOL_INK[1]
    baseline = h_pad_y + H
    wm_x = h_pad_x + W_SYM + G - wx0
    wm_y = baseline - wy1
    horiz_sym = shift_path(SYMBOL_D, sym_x, sym_y)
    horiz_wm = [shift_path(d, wm_x, wm_y) for d in wm]

    # ---------- 竖版 ----------
    s_w = round_up(max(W_SYM, w_word))
    s_h = round_up(H + GS + WM_CAP)
    s_pad_x = (s_w - max(W_SYM, w_word)) / 2
    s_pad_y = (s_h - (H + GS + WM_CAP)) / 2
    ssym_x = (s_w - W_SYM) / 2 - SYMBOL_INK[0]
    ssym_y = s_pad_y - SYMBOL_INK[1]
    swm_x = (s_w - w_word) / 2 - wx0
    swm_y = s_pad_y + H + GS + WM_CAP - wy1
    stacked_sym = shift_path(SYMBOL_D, ssym_x, ssym_y)
    stacked_wm = [shift_path(d, swm_x, swm_y) for d in wm]

    variants = {
        "primary-color": (PRIMARY, INK),
        "mono-black": (INK, INK),
        "reverse-white": (PAPER, PAPER),
    }

    generated: list[Path] = []

    # ---------- 母版（primary-color 几何，可重生成一切） ----------
    sym_master_body = paint([SYMBOL_D], PRIMARY)
    (BRAND / "master/scribe-symbol-master.svg").write_text(svg_doc(1000, 1000, sym_master_body))
    (BRAND / "master/scribe-horizontal-master.svg").write_text(
        svg_doc(h_w, h_h, paint([horiz_sym], PRIMARY) + paint(horiz_wm, INK)))
    (BRAND / "master/scribe-stacked-master.svg").write_text(
        svg_doc(s_w, s_h, paint([stacked_sym], PRIMARY) + paint(stacked_wm, INK)))

    # ---------- 三锁版 x 三变体 ----------
    for name, (sc, wc) in variants.items():
        (BRAND / f"svg/scribe-symbol-{name}.svg").write_text(
            svg_doc(1000, 1000, paint([SYMBOL_D], sc)))
        (BRAND / f"svg/scribe-horizontal-{name}.svg").write_text(
            svg_doc(h_w, h_h, paint([horiz_sym], sc) + paint(horiz_wm, wc)))
        (BRAND / f"svg/scribe-stacked-{name}.svg").write_text(
            svg_doc(s_w, s_h, paint([stacked_sym], sc) + paint(stacked_wm, wc)))

    # ---------- 像素适配（16/24/32 专用重绘，不对母版等比缩小） ----------
    pixel_defs = {
        16: dict(path="M 12 4 A 4 3 0 0 0 4 4 L 12 12 A 4 3 0 0 1 4 12", stroke=2),
        24: dict(path="M 18 8 A 6 6 0 0 0 6 8 L 18 16 A 6 6 0 0 1 6 16", stroke=2),
        32: dict(path="M 24 10 A 8 8 0 0 0 8 10 L 24 22 A 8 8 0 0 1 8 22", stroke=2),
    }

    def pixel_png(n: int, color: str, out: Path) -> None:
        spec = pixel_defs[n]
        body = (f'<g fill="none" stroke="{color}" stroke-width="{spec["stroke"]}" '
                f'stroke-linecap="round" stroke-linejoin="round"><path d="{spec["path"]}"/></g>')
        svg = svg_doc(n, n, body)
        tmp = ROOT / f".pixel-{n}-{color.strip('#')}.svg"
        tmp.write_text(svg)
        cairosvg.svg2png(url=str(tmp), write_to=str(out), output_width=n, output_height=n)
        tmp.unlink()

    # ---------- PNG ----------
    sym_svg = {v: BRAND / f"svg/scribe-symbol-{v}.svg" for v in variants}
    hor_svg = {v: BRAND / f"svg/scribe-horizontal-{v}.svg" for v in variants}
    sta_svg = {v: BRAND / f"svg/scribe-stacked-{v}.svg" for v in variants}
    files_meta = []

    for v, (sc, _wc) in variants.items():
        for n in SYMBOL_SIZES:
            out = BRAND / f"png/scribe-symbol-{v}-{n}.png"
            if n in pixel_defs:
                pixel_png(n, sc, out)
            else:
                cairosvg.svg2png(url=str(sym_svg[v]), write_to=str(out),
                                 output_width=n, output_height=n)
            generated.append(out)
        for n in HORIZONTAL_SIZES:
            out = BRAND / f"png/scribe-horizontal-{v}-{n}.png"
            cairosvg.svg2png(url=str(hor_svg[v]), write_to=str(out),
                             output_width=n, output_height=round(n * h_h / h_w))
            generated.append(out)
        for n in STACKED_SIZES:
            out = BRAND / f"png/scribe-stacked-{v}-{n}.png"
            cairosvg.svg2png(url=str(sta_svg[v]), write_to=str(out),
                             output_width=n, output_height=round(n * s_h / s_w))
            generated.append(out)

    # ---------- favicon / app icon / maskable ----------
    ico_sources = [BRAND / "png/scribe-symbol-primary-color-16.png",
                   BRAND / "png/scribe-symbol-primary-color-32.png",
                   BRAND / "png/scribe-symbol-primary-color-48.png"]
    ico = BRAND / "favicon/favicon.ico"
    if shutil.which("magick"):
        subprocess.run(["magick", *map(str, ico_sources), str(ico)], check=True)
    else:  # Pillow 回退
        base = Image.open(ico_sources[2]).convert("RGBA")
        base.save(ico, format="ICO", sizes=[(16, 16), (32, 32), (48, 48)])

    def centered_symbol(n: int, bg: str, fg: str, ratio: float, opaque: bool) -> None:
        s = ratio * n / H
        body = ""
        if opaque:
            body += f'<rect width="{n}" height="{n}" fill="{bg}"/>'
        body += (f'<g transform="translate({n/2},{n/2}) scale({s:.6f}) translate(-500,-500)">'
                 + paint([SYMBOL_D], fg) + "</g>")
        tmp = ROOT / f".icon-{n}.svg"
        tmp.write_text(svg_doc(n, n, body))
        out = BRAND / f"favicon/scribe-appicon-180.png" if opaque and n == 180 else \
              BRAND / f"favicon/scribe-maskable-{n}.png"
        cairosvg.svg2png(url=str(tmp), write_to=str(out), output_width=n, output_height=n)
        tmp.unlink()
        generated.append(out)

    centered_symbol(180, PAPER, PRIMARY, 0.62, opaque=True)
    centered_symbol(192, PRIMARY, PAPER, 0.55, opaque=True)
    centered_symbol(512, PRIMARY, PAPER, 0.55, opaque=True)
    generated.append(ico)

    # ---------- 印刷 ----------
    sym_pdf_raw = BRAND / ".symbol-primary-color.pdf"
    hor_pdf_raw = BRAND / ".horizontal-primary-color.pdf"
    cairosvg.svg2pdf(url=str(sym_svg["primary-color"]), write_to=str(sym_pdf_raw))
    cairosvg.svg2pdf(url=str(hor_svg["primary-color"]), write_to=str(hor_pdf_raw))
    pdf_hor = BRAND / "print/scribe-horizontal-primary-color.pdf"
    if shutil.which("gs"):
        subprocess.run([
            "gs", "-q", "-dNOPAUSE", "-dBATCH", "-sDEVICE=pdfwrite",
            "-sColorConversionStrategy=CMYK", "-dProcessColorModel=/DeviceCMYK",
            f"-sOutputFile={pdf_hor}", str(hor_pdf_raw),
        ], check=True)
    else:
        shutil.move(str(hor_pdf_raw), pdf_hor)
    eps = BRAND / "print/scribe-symbol-primary-color.eps"
    if shutil.which("gs"):
        subprocess.run([
            "gs", "-q", "-dNOPAUSE", "-dBATCH", "-sDEVICE=eps2write",
            "-sColorConversionStrategy=CMYK", "-dProcessColorModel=/DeviceCMYK",
            f"-sOutputFile={eps}", str(sym_pdf_raw),
        ], check=True)
    elif shutil.which("pdftops"):
        subprocess.run(["pdftops", "-eps", str(sym_pdf_raw), str(eps)], check=True)
    sym_pdf_raw.unlink(missing_ok=True)
    hor_pdf_raw.unlink(missing_ok=True)

    # ---------- manifest ----------
    def sha(p: Path) -> str:
        return hashlib.sha256(p.read_bytes()).hexdigest()

    def entry(rel: str, typ: str, lockup: str, variant: str, size: int | None = None) -> dict:
        p = BRAND / rel
        d = {"path": rel, "type": typ, "lockup": lockup, "variant": variant}
        if size is not None:
            d["size"] = size
        d["sha256"] = sha(p)
        return d

    files = [
        entry("master/scribe-symbol-master.svg", "svg", "symbol", "primary-color"),
        entry("master/scribe-horizontal-master.svg", "svg", "horizontal", "primary-color"),
        entry("master/scribe-stacked-master.svg", "svg", "stacked", "primary-color"),
    ]
    for v in variants:
        files.append(entry(f"svg/scribe-symbol-{v}.svg", "svg", "symbol", v))
        files.append(entry(f"svg/scribe-horizontal-{v}.svg", "svg", "horizontal", v))
        files.append(entry(f"svg/scribe-stacked-{v}.svg", "svg", "stacked", v))
        for n in SYMBOL_SIZES:
            files.append(entry(f"png/scribe-symbol-{v}-{n}.png", "png", "symbol", v, n))
        for n in HORIZONTAL_SIZES:
            files.append(entry(f"png/scribe-horizontal-{v}-{n}.png", "png", "horizontal", v, n))
        for n in STACKED_SIZES:
            files.append(entry(f"png/scribe-stacked-{v}-{n}.png", "png", "stacked", v, n))
    files += [
        entry("favicon/favicon.ico", "ico", "symbol", "primary-color"),
        entry("favicon/scribe-appicon-180.png", "png", "symbol", "primary-color", 180),
        entry("favicon/scribe-maskable-192.png", "png", "symbol", "reverse-white", 192),
        entry("favicon/scribe-maskable-512.png", "png", "symbol", "reverse-white", 512),
        entry("print/scribe-horizontal-primary-color.pdf", "pdf", "horizontal", "primary-color"),
        entry("print/scribe-symbol-primary-color.eps", "eps", "symbol", "primary-color"),
    ]

    manifest = {
        "id": "scribe",
        "name": "Scribe",
        "version": "1.0.0",
        "updated": "2026-12-02",
        "canonicalPath": str(BRAND),
        "canvas": CANVAS,
        "grid": GRID,
        "liveArea": 800,
        "keyline": "vertical-rect",
        "stroke": STROKE,
        "cornerRadius": STROKE // 2,
        "symbol": {"height": H, "width": W_SYM},
        "wordmark": {"capHeight": WM_CAP, "tracking": 0.0, "outlined": True},
        "ratio": {"symbolToCap": round(H / WM_CAP, 3), "gap": GAP_RATIO},
        "clearSpace": {"unit": "capHeight", "value": 1.0, "minPx": 4},
        "minSize": {"horizontal": 160, "horizontalSmall": 96, "stacked": 64,
                    "symbol": 24, "favicon": 16},
        "colors": {"primary": PRIMARY, "ink": INK, "paper": PAPER, "accent": None},
        "variants": list(variants.keys()),
        "files": files,
        "deprecated": False,
        "owners": {"product": "TBD", "design": "TBD", "brand": "TBD", "legal": "TBD"},
        "approvals": [{"date": "2026-12-02", "role": "design", "result": "pending"}],
        "restrictions": [
            "禁止 #808080 中间灰底直接使用 Primary（1.48:1）；灰底改用 mono-black 或加纯色底。",
            "16px 像素版在 50% 灰底不可辨，仅用于浅底/深底；灰底 favicon 使用 mono-black。",
            "Ink 不得用于纯黑/#111 底；Paper 不得用于白/#F5F5F5 底。",
            "Pantone 值为近似，量产前需打样确认。",
        ],
    }
    (BRAND / "scribe-manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")

    stats = {
        "wordmark_ink": [wx0, wy0, wx1, wy1],
        "w_word": w_word,
        "H": H, "W_sym": W_SYM, "C": WM_CAP,
        "H_over_C": round(H / WM_CAP, 3),
        "G": G, "Gs": GS,
        "horizontal": [h_w, h_h],
        "stacked": [s_w, s_h],
        "files": len(files),
    }
    return stats


if __name__ == "__main__":
    import pprint
    pprint.pprint(build())
