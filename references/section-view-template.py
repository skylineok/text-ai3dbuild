#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
剖视图降级模板（skills/text-ai3dbuild 自带，可直接复制改）
draw 子命令不做剖视图（K6）；用户要 A-A 剖视 / 全套标题栏时，
复制本文件改 MODEL / SECTION / 标注，用技能 venv 的 python 跑，输出 PDF。

用法：
  ~/.workbuddy/tools/text-ai3dbuild/.venv/bin/python references/section-view-template.py \
      src/part.py -o out/part_section.pdf --part-number BRK-001 --material "AL 6061-T6"

原理：OCP BRepAlgoAPI_Section 求实体与剖切平面的交线 → 展成 2D →
matplotlib 画剖面线(45° hatch)、剖切符号 A-A、可见/不可见边、尺寸、标题栏。
本模板刻意只依赖 build123d / OCP / matplotlib（技能 venv 已全有）。
"""
import sys
import argparse
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.collections import LineCollection
from matplotlib.patches import Rectangle as MplRect, Polygon as MplPoly

import build123d as bd
from OCP.BRepAlgoAPI import BRepAlgoAPI_Section
from OCP.gp import gp_Pln, gp_Pnt, gp_Dir
from OCP.TopExp import TopExp_Explorer
from OCP.TopAbs import TopAbs_EDGE
from OCP.TopoDS import TopoDS
from OCP.BRepAdaptor import BRepAdaptor_Curve

# ---------- 只改这里 ----------
MODEL = None                 # 命令行传入，或写死 "src/part.py" / "part.step"
SECTION_AXIS = "X"           # 剖切平面法向：X=YZ 平面，Y=XZ 平面，Z=XY 平面
SECTION_AT = 0.0             # 剖切平面在该轴上的位置（mm）
SECTION_LABEL = "A-A"        # 剖视名称
SHEET = "A3"                 # A3 / A4
SCALE = 1.0                  # 1:1；放不下改 0.5 / 0.2
MM_SHEETS = {"A3": (420, 297), "A4": (297, 210)}
# -----------------------------


def setup_cjk():
    """标题栏中文：挑一个系统 CJK 字体，找不到就退回默认（不阻断出图）。"""
    prefer = ["PingFang SC", "Hiragino Sans GB", "Heiti SC", "STHeiti",
              "Songti SC", "Arial Unicode MS", "Noto Sans CJK SC",
              "Source Han Sans SC", "Microsoft YaHei"]
    have = {f.name for f in font_manager.fontManager.ttflist}
    picked = [p for p in prefer if p in have]
    if picked:
        plt.rcParams["font.sans-serif"] = picked + list(plt.rcParams["font.sans-serif"])
    plt.rcParams["axes.unicode_minus"] = False


def load_parts(path):
    """复用技能契约：PARAMS + build()；也吃 STEP。"""
    p = Path(path)
    if p.suffix.lower() == ".py":
        import importlib.util
        spec = importlib.util.spec_from_file_location("part_model", p)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        if not hasattr(mod, "build"):
            raise RuntimeError(f"{path} 没有 build()（技能契约：PARAMS + build()）")
        r = mod.build()
        items = list(r.items()) if isinstance(r, dict) else [("part", r)]
        return [(n, s) for n, s in items if hasattr(s, "wrapped")]
    shape = bd.import_step(str(p))
    return [(p.stem, shape)]


def section_edges(shape, axis="X", at=0.0):
    """求实体与剖切平面的交线，返回 [(x,y,z)...] 折线列表。"""
    normal = {"X": (1, 0, 0), "Y": (0, 1, 0), "Z": (0, 0, 1)}[axis]
    pln = gp_Pln(gp_Pnt(at, 0, 0) if axis == "X" else
                 gp_Pnt(0, at, 0) if axis == "Y" else gp_Pnt(0, 0, at),
                 gp_Dir(*normal))
    sec = BRepAlgoAPI_Section(shape.wrapped, pln)
    sec.Build()
    if not sec.IsDone():
        return []
    out = []
    ex = TopExp_Explorer(sec.Shape(), TopAbs_EDGE)
    while ex.More():
        edge = TopoDS.Edge(ex.Current())     # TopoDS_Shape → TopoDS_Edge
        ad = BRepAdaptor_Curve(edge)
        try:
            pts = [(p.X(), p.Y(), p.Z()) for p in
                   [ad.Value(ad.FirstParameter() + (ad.LastParameter() - ad.FirstParameter()) * i / 12.0)
                    for i in range(13)]]
            if len(pts) >= 2:
                out.append(pts)
        except Exception:
            pass
        ex.Next()
    return out


def proj2d(pt, axis):
    """把 3D 剖交线投到图纸 2D（沿剖切法向看）。"""
    x, y, z = pt
    if axis == "X":   return (y, z)   # YZ 平面
    if axis == "Y":   return (x, z)   # XZ 平面
    return (x, y)                     # XY 平面


def draw_section(ax, edge3d, axis, ox, oy, scale, label=SECTION_LABEL):
    segs = [[((proj2d(p, axis)[0]) * scale + ox, (proj2d(p, axis)[1]) * scale + oy)
             for p in line] for line in edge3d]
    ax.add_collection(LineCollection(segs, colors="#111", linewidths=1.0))

    # 剖面线：对每条闭合轮廓内部画 45° 细线（简化版：包围盒内等距斜线 + 裁剪到轮廓）
    # 严格做法用 shapely 多边形裁；这里给可跑的近似，工程图交付时按实际轮廓收紧。
    xs = [p[0] for s in segs for p in s]; ys = [p[1] for s in segs for p in s]
    if not xs:
        return
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    hatch = []
    d = 3.0
    k = x0 - (y1 - y0)
    while k < x1:
        hatch.append([(k, y0), (k + (y1 - y0), y1)])
        k += d
    ax.add_collection(LineCollection(hatch, colors="#999", linewidths=0.25,
                                     linestyles="solid", alpha=0.7))

    # 剖切符号 A-A（画在主视图上的箭头，此处简化放在剖视图上方）
    ax.text(ox, oy + (y1 - y0) + 6, f"{label}  剖视", fontsize=9, color="#C0392B")
    ax.annotate("", xy=(ox, oy + (y1 - y0) + 2), xytext=(ox, oy + (y1 - y0) + 6),
                arrowprops=dict(arrowstyle="->", color="#C0392B", lw=1.0))


def draw_titleblock(ax, sw, sh, part_number, material, scale, unit="mm"):
    """右下角标题栏：图号 / 材料 / 比例 / 单位 / 日期 全字段。"""
    bw, bh = 150, 36
    x0, y0 = sw - 14 - bw, 14
    ax.add_patch(MplRect((x0, y0), bw, bh, fill=False, ec="#111", lw=1.2))
    for fy in (12, 24):
        ax.plot([x0, x0 + bw], [y0 + fy, y0 + fy], color="#111", lw=0.6)
    for fx in (50, 100):
        ax.plot([x0 + fx, x0 + fx], [y0, y0 + bh], color="#111", lw=0.6)
    import datetime
    today = datetime.date.today().isoformat()
    rows = [
        (f"图号  {part_number}", f"材料  {material}", f"比例  {scale:g}:1"),
        (f"单位  {unit}", "投影  第三角", f"日期  {today}"),
        ("设计  AI", "工艺  3D打印/CNC", "页次  1/1"),
    ]
    for r, row in enumerate(rows):
        for c, txt in enumerate(row):
            ax.text(x0 + c * 50 + 3, y0 + bh - 9 - r * 12, txt,
                    fontsize=7, va="center", family="sans-serif")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("model")
    ap.add_argument("-o", "--out", default="out/part_section.pdf")
    ap.add_argument("--part-number", default="PART-000")
    ap.add_argument("--material", default="")
    ap.add_argument("--axis", default=SECTION_AXIS, choices=["X", "Y", "Z"])
    ap.add_argument("--at", type=float, default=SECTION_AT)
    args = ap.parse_args()
    setup_cjk()

    parts = load_parts(args.model)
    sw, sh = MM_SHEETS[SHEET]
    fig = plt.figure(figsize=(sw / 25.4, sh / 25.4))
    ax = fig.add_axes([0, 0, 1, 1]); ax.set_xlim(0, sw); ax.set_ylim(0, sh); ax.axis("off")
    ax.add_patch(MplRect((6, 6), sw - 12, sh - 12, fill=False, ec="#111", lw=1.2))

    # 剖视图居中偏左，标题栏占右下
    ox, oy = 70, 70
    compound = bd.Compound(children=[s for _, s in parts])
    segs = []
    for _, s in parts:
        segs.extend(section_edges(s, args.axis, args.at))
    draw_section(ax, segs, args.axis, ox, oy, SCALE)

    # 总尺寸：外接框宽高（按剖视投影）
    xs = [proj2d(p, args.axis)[0] for line in segs for p in line]
    ys = [proj2d(p, args.axis)[1] for line in segs for p in line]
    if xs and ys:
        w, h = (max(xs) - min(xs)) * SCALE, (max(ys) - min(ys)) * SCALE
        ax.annotate("", xy=(ox + w, oy - 8), xytext=(ox, oy - 8),
                    arrowprops=dict(arrowstyle="<->", color="#111", lw=0.6))
        ax.text(ox + w / 2, oy - 12, f"{w/SCALE:.1f}", fontsize=8, ha="center")

    draw_titleblock(ax, sw, sh, args.part_number, args.material, SCALE)
    ax.text(14, sh - 18, f"{Path(args.model).stem} · {SECTION_LABEL} 剖视图",
            fontsize=11, color="#111")
    with PdfPages(args.out) as pdf:
        pdf.savefig(fig)
    plt.close(fig)
    print(f"OK: {args.out}")


if __name__ == "__main__":
    main()
