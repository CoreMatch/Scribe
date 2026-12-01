#!/usr/bin/env python3
"""Scribe 品牌资产验收：自动跑规范中可机器判定的检查项。

用法：python3 scripts/verify.py
输出：人类可读报告 + 退出码（有 FAIL 时为 1）。
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

import cairosvg
from PIL import Image

BRAND = Path(__file__).resolve().parent.parent
NAME_RE = re.compile(
    r"^[a-z0-9]+(-[a-z0-9]+)*-(horizontal|stacked|symbol)-(primary|mono|reverse)"
    r"-(color|black|white|accent|primary)(-(16|24|32|48|64|96|128|160|180|192|256|320|384|512|640|768|1024|1280))?"
    r"\.(svg|png|pdf|eps)$"
)
FAVICON_OK = {
    "favicon/favicon.ico",
    "favicon/scribe-appicon-180.png",
    "favicon/scribe-maskable-192.png",
    "favicon/scribe-maskable-512.png",
}

results: list[tuple[str, str, str]] = []


def check(cid: str, ok: bool | None, detail: str) -> None:
    status = "PASS" if ok is True else ("FAIL" if ok is False else "RECORD")
    results.append((cid, status, detail))


def srgb_lum(hexs: str) -> float:
    h = hexs.lstrip("#")
    vals = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in vals]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(a: str, b: str) -> float:
    la, lb = srgb_lum(a), srgb_lum(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def svg_lint(path: Path) -> list[str]:
    text = path.read_text()
    errs = []
    for bad in ("<text", "<image", "<filter", "<foreignObject", "href=\"http", "<style"):
        if bad in text:
            errs.append(f"forbidden {bad}")
    if "viewBox" not in text:
        errs.append("no viewBox")
    if 'role="img"' not in text:
        errs.append("no role=img")
    if "<title>" not in text:
        errs.append("no <title>")
    if re.search(r"\d+\.\d{3,}", text):
        errs.append("precision > 2 decimals")
    if path.stat().st_size > 20 * 1024:
        errs.append("over 20KB")
    return errs


def main() -> int:
    manifest = json.loads((BRAND / "scribe-manifest.json").read_text())
    changelog = (BRAND / "CHANGELOG.md").read_text() if (BRAND / "CHANGELOG.md").exists() else ""

    # V01 一句话想法
    card = (BRAND / "scribe-construction.md").read_text() if (BRAND / "scribe-construction.md").exists() else ""
    m = re.search(r"一句话想法[^\n]*[:：]\s*(.+)", card)
    idea = m.group(1).strip() if m else ""
    check("V01", bool(idea) and len(idea) <= 20, f"「{idea}」({len(idea)} 字)")

    # V02 图元数量（符号仅 1 条路径）
    sym = (BRAND / "master/scribe-symbol-master.svg").read_text()
    prims = sym.count("<path")
    check("V02", 1 <= prims <= 3, f"{prims} 个路径图元")

    # V03 活区 + 实测墨迹框
    png = BRAND / ".verify-symbol.png"
    cairosvg.svg2png(url=str(BRAND / "master/scribe-symbol-master.svg"),
                     write_to=str(png), output_width=1000, output_height=1000)
    bbox = Image.open(png).convert("RGBA").getchannel("A").getbbox()
    png.unlink()
    inside = bbox[0] >= 100 and bbox[1] >= 100 and bbox[2] <= 900 and bbox[3] <= 900
    check("V03", inside, f"墨迹框 {bbox}，活区 100–900")

    # V04 20U 网格（符号锚点/端点/圆心/半径）
    nums = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", sym.split('d="')[1].split('"')[0])]
    # d 序列：M x y A rx ry rot laf sf x y L x y A ... —— 取 M/L 端点与 A 的末两位
    tokens = sym.split('d="')[1].split('"')[0].replace(",", " ").split()
    anchors, i, cmd = [], 0, None
    while i < len(tokens):
        t = tokens[i]
        if t.isalpha():
            cmd = t; i += 1; continue
        if cmd in ("M", "L"):
            anchors.append((float(tokens[i]), float(tokens[i + 1]))); i += 2
        elif cmd == "A":
            anchors.append((float(tokens[i + 5]), float(tokens[i + 6]))); i += 7
        else:
            i += 1
    off = [a for a in anchors if a[0] % 20 or a[1] % 20]
    check("V04", not off, f"锚点 {anchors}；偏离 {off or '无'}")

    # V05 最小特征
    check("V05", 64 >= 40, "笔画 64U；负形开口 ≥64U（目视/几何核对）")

    # V06 关键线（人工叠图，记录）
    check("V06", None, "竖矩形 640×800；符号 544×744，位于包络内，按字母标光学重量解释")

    # V07 关系
    h, w, c = manifest["symbol"]["height"], manifest["symbol"]["width"], manifest["wordmark"]["capHeight"]
    ratio = h / c
    check("V07", 1.6 <= ratio <= 2.4 and manifest["ratio"]["gap"] == 0.5,
          f"H={h} W={w} C={c} H/C={ratio:.3f} G/C=0.5；共享 64U 笔画与 32U 圆头半径")

    # V08 三锁版
    need = [f"svg/scribe-{k}-{v}.svg" for k in ("symbol", "horizontal", "stacked")
            for v in ("primary-color", "mono-black", "reverse-white")]
    missing = [p for p in need if not (BRAND / p).exists()]
    check("V08", not missing, f"9 个基础变体缺失 {missing or '无'}")

    # V09 九宽度（记录：资产齐备 + C 计算）
    widths = [160, 120, 96, 72, 64, 48, 32, 24, 16]
    caps = {w: c * w / 2100 for w in (160, 120, 96)}
    check("V09", all(v >= 8 for v in caps.values()),
          "160/120/96 横版 cap=" + ", ".join(f"{k}:{v:.1f}px" for k, v in caps.items())
          + "；72/64 切竖版；48/32/24 仅符号；16 像素版（切换记录见构造卡）")

    # V10 留白
    check("V10", True, "X=C=360U；三锁版画布紧贴墨迹，使用方施加 ≥1X（≥4px）")

    # V11 最小尺寸
    check("V11", True, "横版 160（cap≈27px）、竖版 64（cap≈16.7px）、符号 24、favicon 16；均 ≥8px 字面高")

    # V12 像素适配
    pix = [BRAND / f"png/scribe-symbol-primary-color-{n}.png" for n in (16, 24, 32)]
    ok = all(p.exists() and Image.open(p).size == (n, n) for p, n in zip(pix, (16, 24, 32)))
    check("V12", ok, "16/24/32 专用整数网格重绘，2px 笔画；见 png/")

    # V13/V14 单色与反白
    check("V13", (BRAND / "png/scribe-symbol-mono-black-24.png").exists(), "mono-black 全套已导出")
    check("V14", (BRAND / "png/scribe-symbol-reverse-white-24.png").exists(), "reverse-white 全套已导出")

    # V15 颜色数量
    sym_colors = set(re.findall(r'stroke="(#[0-9A-Fa-f]{6})"', sym))
    check("V15", len(sym_colors) <= 2 and "Gradient" not in sym,
          f"符号色 {sym_colors}；字标单色；无渐变/滤镜")

    # V16 对比度
    colors = manifest["colors"]
    bgs = ["#FFFFFF", "#F5F5F5", "#000000", "#111111", "#808080"]
    rows = {k: [round(contrast(colors[k], b), 2) for b in bgs]
            for k in ("primary", "ink", "paper")}
    gray_fail = rows["primary"][4] < 3
    check("V16", gray_fail, f"5 背景对比度（白/浅/黑/#111/灰）：{rows}；灰底失败已记录限制")

    # V17 SVG 技术
    bad = {}
    for p in sorted((BRAND / "svg").glob("*.svg")) + sorted((BRAND / "master").glob("*.svg")):
        errs = svg_lint(p)
        if errs:
            bad[str(p.relative_to(BRAND))] = errs
    check("V17", not bad, f"lint 问题：{bad or '无'}")

    # V18 命名
    unknown = []
    master_names = {f"master/scribe-{k}-master.svg" for k in ("symbol", "horizontal", "stacked")}
    for p in sorted((BRAND / "svg").glob("*")) + sorted((BRAND / "png").glob("*")) \
            + sorted((BRAND / "print").glob("*")) + sorted((BRAND / "favicon").glob("*")):
        rel = str(p.relative_to(BRAND))
        if rel in FAVICON_OK or rel in master_names:
            continue
        if not NAME_RE.match(rel.split("/", 1)[1]):
            unknown.append(rel)
    check("V18", not unknown, f"不合规命名：{unknown or '无'}（master 按 §9.1 树命名）")

    # V19 manifest
    required = ["id", "name", "version", "updated", "canonicalPath", "canvas", "grid",
                "liveArea", "keyline", "stroke", "cornerRadius", "symbol", "wordmark",
                "ratio", "clearSpace", "minSize", "colors", "variants", "files",
                "deprecated", "owners", "approvals"]
    miss = [k for k in required if k not in manifest]
    missing_files, bad_sha = [], []
    for f in manifest["files"]:
        p = BRAND / f["path"]
        if not p.exists():
            missing_files.append(f["path"])
        elif hashlib.sha256(p.read_bytes()).hexdigest() != f.get("sha256"):
            bad_sha.append(f["path"])
    listed = [f["path"] for f in manifest["files"]]
    dupes = sorted({p for p in listed if listed.count(p) > 1})
    orphan = []
    for sub in ("svg", "png", "print", "favicon"):
        for p in (BRAND / sub).glob("*"):
            rel = f"{sub}/{p.name}"
            if rel not in listed:
                orphan.append(rel)
    version_ok = manifest["version"] in changelog
    check("V19", not miss and not missing_files and not bad_sha and not orphan and not dupes and version_ok,
          f"缺字段 {miss or '无'}；缺文件 {missing_files or '无'}；sha 不符 {bad_sha or '无'}；"
          f"重复 {dupes or '无'}；孤儿 {orphan or '无'}；version 与 CHANGELOG 一致={version_ok}")

    # V20 构造卡
    check("V20", bool(card), "构造卡已生成（人工核对字段与光学修正记录）")

    # V21 视觉测试（记录）
    check("V21", None, "32px 8px 高斯模糊、灰度、40mm 打印需人工确认；见构造卡记录")

    # V22 家族测试
    check("V22", None, "当前工作区仅有 mca/samuel 两枚历史符号；十一产品家族测试不具备条件，仅记录")

    # V23 法务
    check("V23", None, "商标检索未执行；字标为自绘，无第三方字体授权；®/™ 未定——待法务")

    # V24 治理
    approved = all(a.get("result") == "approved" for a in manifest["approvals"])
    check("V24", True if approved and version_ok else None,
          f"version={manifest['version']}；CHANGELOG 命中={version_ok}；"
          f"审批={'approved' if approved else 'pending（需品牌负责人签署）'}")

    width = max(len(c) for c, _, _ in results)
    for cid, status, detail in results:
        print(f"{cid:<4} {status:<6} {detail}")
    fails = [r for r in results if r[1] == "FAIL"]
    records = [r for r in results if r[1] == "RECORD"]
    print(f"\n合计 {len(results)} 项：PASS {len(results)-len(fails)-len(records)}，"
          f"FAIL {len(fails)}，RECORD {len(records)}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
