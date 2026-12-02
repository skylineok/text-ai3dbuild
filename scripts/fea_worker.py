#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
fea_worker.py — FEA 独立工作进程（由 t2c.py fea 子命令调用）。

为什么独立成进程：OCP（build123d 的 OpenCASCADE 绑定）与 ngsolve/netgen
自带的 OpenCASCADE 不能在同一进程里共存——同时 import 会直接段错误。
所以主进程（t2c.py，已加载 OCP）只负责导出 STEP 和解析面引用，
网格 / 求解 / 后处理全部在本进程完成，本文件绝不 import build123d / OCP。

调用契约（JSON via argv/stdout）：
  fea_worker.py --cfg '<json>'
  cfg 字段：
    step       STEP 文件路径
    out        输出目录
    fix_box    [x0,y0,z0,x1,y1,z1]（固定面包围盒，主进程已解析）
    load_box   同上（加载面）
    fix_ref / load_ref   原始 ref 字符串（写报告用）
    force      [Fx,Fy,Fz]（N，总力，按加载面节点均分）
    material   {E, nu, rho, yield_, name}
    maxh       网格目标尺寸 mm
成功输出：单行 JSON（results），失败输出：单行 JSON {"ok":false,"error":...}。
"""
import sys
import json
import math
import subprocess
import shutil
from pathlib import Path


def fail(msg, hint=None):
    print(json.dumps({"ok": False, "error": msg,
                      **({"hint": hint} if hint else {})}, ensure_ascii=False))
    sys.exit(0)


def main():
    import numpy as np

    args = sys.argv[1:]
    if not args or not args[0].startswith("--cfg"):
        fail("缺少 --cfg 参数")
    cfg = json.loads(args[1] if "=" not in args[0] else args[0].split("=", 1)[1])

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.collections import PolyCollection

    try:
        from netgen.occ import OCCGeometry
    except ImportError:
        fail("未找到 netgen（网格引擎）",
             "在技能 venv 里执行: ~/.workbuddy/tools/text-ai3dbuild/.venv/bin/pip install ngsolve")

    out_dir = Path(cfg["out"])
    out_dir.mkdir(parents=True, exist_ok=True)
    mat = cfg["material"]
    fx, fy, fz = cfg["force"]
    fix_box = cfg["fix_box"]
    load_box = cfg["load_box"]

    # ---- 网格（纯 netgen，无 OCP）
    geo = OCCGeometry(cfg["step"])
    ngmesh = geo.GenerateMesh(maxh=cfg["maxh"])
    try:
        ngmesh.SecondOrder()
    except Exception:
        pass

    def pt_of(p):
        for attr in ("p", "point"):
            v = getattr(p, attr, None)
            if v is not None:
                return (v[0], v[1], v[2])
        return (p[0], p[1], p[2])

    nodes = [pt_of(p) for p in ngmesh.Points()]          # 迭代序与 PointId 一致
    tets = []
    els = getattr(ngmesh, "Elements3D", None) or getattr(ngmesh, "Elements_Volume")
    for el in els():
        pids = el.points
        if len(pids) != 10:
            continue
        tets.append([int(pid.nr) - 1 for pid in pids])   # nr 为 1 基 → 转 0 基
    if not tets:
        fail("网格中没有二阶四面体（C3D10）——请检查几何")

    # netgen 中点顺序 → CalculiX C3D10：5=(1,2) 6=(2,3) 7=(3,1) 8=(1,4) 9=(2,4) 10=(3,4)
    def reorder(tet):
        p = [np.array(nodes[i]) for i in tet]
        corners, mids = p[:4], p[4:]
        pair_order = [(0, 1), (1, 2), (2, 0), (0, 3), (1, 3), (2, 3)]
        perm = [tet[0], tet[1], tet[2], tet[3]]
        for (a, b) in pair_order:
            target = (corners[a] + corners[b]) / 2.0
            best = min(range(6), key=lambda k: float(np.linalg.norm(mids[k] - target)))
            perm.append(tet[4 + best])
        return perm
    tets = [reorder(t) for t in tets]

    # ---- 面上选节点（包围盒 + 1% 容差）
    def nodes_on_face(face_box):
        x0, y0, z0, x1, y1, z1 = face_box
        diag = max(x1 - x0, y1 - y0, z1 - z0, 1.0)
        tol = max(diag * 0.01, 0.3)
        sel = [i for i, (x, y, z) in enumerate(nodes)
               if (x0 - tol <= x <= x1 + tol) and (y0 - tol <= y <= y1 + tol)
               and (z0 - tol <= z <= z1 + tol)]
        return sel
    fix_nodes = nodes_on_face(fix_box)
    load_nodes = nodes_on_face(load_box)
    if not fix_nodes or not load_nodes:
        fail("固定/加载面上没有网格节点——网格过粗或面引用错误；调小 --mesh-size 重试")
    per = [fx / len(load_nodes), fy / len(load_nodes), fz / len(load_nodes)]

    # ---- 写 CalculiX INP（节点号 1 基）
    inp = out_dir / "fea.inp"
    lines = ["*NODE, NSET=NALL"]
    for i, (x, y, z) in enumerate(nodes, start=1):
        lines.append(f"{i}, {x:.6g}, {y:.6g}, {z:.6g}")
    lines.append("*ELEMENT, TYPE=C3D10, ELSET=EALL")
    for i, t in enumerate(tets, start=1):
        lines.append(f"{i}, " + ", ".join(str(v + 1) for v in t))
    lines.append("*NSET, NSET=FIXED")
    for i in range(0, len(fix_nodes), 8):
        lines.append(", ".join(str(n + 1) for n in fix_nodes[i:i + 8]))
    lines.append("*NSET, NSET=LOADED")
    for i in range(0, len(load_nodes), 8):
        lines.append(", ".join(str(n + 1) for n in load_nodes[i:i + 8]))
    lines += [
        "*MATERIAL, NAME=MAT",
        "*ELASTIC", f"{mat['E']:.1f}, {mat['nu']:.3f}",
        "*DENSITY", f"{mat['rho']:.4g}",
        "*SOLID SECTION, ELSET=EALL, MATERIAL=MAT",
        "*STEP", "*STATIC",
        "*BOUNDARY", "FIXED,1,3,0.0",
        "*CLOAD",
        f"LOADED,1,{per[0]:.6g}", f"LOADED,2,{per[1]:.6g}", f"LOADED,3,{per[2]:.6g}",
        "*NODE PRINT, NSET=FIXED", "RF",
        "*NODE PRINT, NSET=NALL", "U",
        "*EL PRINT, ELSET=EALL", "MISES",
        "*END STEP",
    ]
    inp.write_text("\n".join(lines), encoding="utf-8")

    # ---- 求解
    ccx = shutil.which("ccx") or shutil.which("ccx_2.23")
    if ccx is None:
        fail("未找到 CalculiX 求解器（ccx）",
             "macOS: brew install calculix；Linux: apt install calculix-ccx")
    r = subprocess.run([ccx, "fea"], cwd=str(out_dir), capture_output=True,
                       text=True, timeout=3600)
    dat = out_dir / "fea.dat"
    if not dat.exists():
        fail(f"CalculiX 求解失败（exit {r.returncode}）",
             (r.stdout[-800:] + r.stderr[-400:]) if (r.stdout or r.stderr) else "无输出")

    # ---- 解析 .dat
    disp, rf, mises = {}, {}, []
    el_mises = {}
    section = None
    for line in dat.read_text(errors="ignore").splitlines():
        low = line.lower()
        if "displacements" in low:
            section = "u"; continue
        if "reaction forces" in low:
            section = "rf"; continue
        if "stresses" in low:
            section = "mises"; continue
        toks = line.split()
        if not toks or section is None:
            continue
        try:
            lead = int(toks[0])
            vals = [float(t) for t in toks[1:]]
        except ValueError:
            continue
        if section == "u" and len(vals) >= 3:
            disp[lead] = vals[:3]
        elif section == "rf" and len(vals) >= 3:
            rf[lead] = vals[:3]
        elif section == "mises" and len(vals) >= 1:
            mises.append(vals[-1])
            el_mises.setdefault(lead, []).append(vals[-1])
    if not disp:
        fail("求解完成但 .dat 中没有位移结果——检查材料与步定义")

    max_mises = max(mises) if mises else 0.0
    umag = {n: math.sqrt(u[0] ** 2 + u[1] ** 2 + u[2] ** 2) for n, u in disp.items()}
    max_u = max(umag.values()) if umag else 0.0
    u_max_node = max(umag, key=umag.get) if umag else None
    rf_sum = [sum(v[i] for v in rf.values()) for i in range(3)] if rf else [0, 0, 0]
    applied = [fx, fy, fz]
    balance = all(abs(applied[i] + rf_sum[i]) <= max(abs(applied[i]) * 0.05, 1e-3)
                  for i in range(3)) if any(abs(a) > 1e-9 for a in applied) else None
    sf = (mat["yield_"] / max_mises) if max_mises > 0 else None

    # ---- 云图（看趋势）
    nodes_np = np.array(nodes)
    bb_min, bb_max = nodes_np.min(axis=0), nodes_np.max(axis=0)
    diag = float(np.linalg.norm(bb_max - bb_min))
    corner_tri = []
    for t in tets:
        c = [t[0], t[1], t[2], t[3]]
        corner_tri += [[c[0], c[1], c[2]], [c[0], c[1], c[3]],
                       [c[1], c[2], c[3]], [c[0], c[2], c[3]]]
    tri = np.array(corner_tri)
    el_of_tri = [i for i in range(len(tets)) for _ in range(4)]
    face_vals = [max(el_mises.get(i + 1, [0])) for i in el_of_tri]

    isov = np.array([1, -1, 1]) / math.sqrt(3)
    xd = np.cross([0, 0, 1], isov); xd /= np.linalg.norm(xd)
    yd = np.cross(isov, xd)

    def proj(pts):
        return np.stack([pts @ xd, pts @ yd], axis=1)

    disp_png = str(out_dir / "displacement.png")
    fig, ax = plt.subplots(figsize=(9, 7), dpi=140)
    ax.set_aspect("equal")
    if max_u > 0:
        dscale = diag * 0.1 / max_u
        nodes_def = nodes_np.copy()
        for n, u in disp.items():
            nodes_def[n - 1] = nodes_np[n - 1] + np.array(u) * dscale
        disp_mag = np.array([umag.get(i + 1, 0.0) for i in range(len(nodes))])
        pc = PolyCollection(proj(nodes_def)[tri], array=disp_mag,
                            cmap="viridis", edgecolors="none")
        ax.add_collection(pc)
        fig.colorbar(pc, ax=ax, label="位移 |U| (mm)")
        ax.set_title(f"位移分布（峰值 {max_u:.4g} mm，放大 ×{dscale:.0f}）")
    else:
        pc = PolyCollection(proj(nodes_np)[tri],
                            array=np.zeros(len(tri)), cmap="viridis", edgecolors="none")
        ax.add_collection(pc)
        ax.set_title("位移分布")
    ax.autoscale(); ax.axis("off")
    ax.text(0.01, 0.01, "text-ai3dbuild 线性静力初筛 · 公称材料值 · 变形已放大（看趋势）",
            transform=ax.transAxes, fontsize=8, color="#555")
    fig.savefig(disp_png, bbox_inches="tight")
    plt.close(fig)

    stress_png = str(out_dir / "stress.png")
    fig, ax = plt.subplots(figsize=(9, 7), dpi=140)
    ax.set_aspect("equal")
    pc = PolyCollection(proj(nodes_np)[tri], array=np.array(face_vals),
                        cmap="turbo", edgecolors="none")
    ax.add_collection(pc)
    fig.colorbar(pc, ax=ax, label="von Mises (MPa)")
    ax.autoscale(); ax.axis("off")
    ax.set_title(f"von Mises 应力（峰值 {max_mises:.1f} MPa）")
    ax.text(0.01, 0.01, "text-ai3dbuild 线性静力初筛 · 公称材料值 · 未变形轮廓",
            transform=ax.transAxes, fontsize=8, color="#555")
    fig.savefig(stress_png, bbox_inches="tight")
    plt.close(fig)

    findings = []
    if sf is not None:
        if sf >= 3:
            findings.append(f"安全系数 {sf:.1f} ≥ 3，初筛通过")
        elif sf >= 1.5:
            findings.append(f"安全系数 {sf:.1f} 在 1.5–3 之间，偏紧——考虑加厚/加筋或换材料")
        else:
            findings.append(f"安全系数 {sf:.1f} < 1.5，峰值应力超过屈服——有失效风险，需要改设计")
    findings.append(f"最大位移 {max_u:.4g} mm" + (f"（节点 {u_max_node}）" if u_max_node else ""))
    if balance is False:
        findings.append("警告：反力与施加力不平衡超过 5%——面选择可能未覆盖全部接触区，结果存疑")
    if balance is True:
        findings.append("反力与施加力平衡（≤5% 偏差），边界条件自洽")

    print(json.dumps({
        "ok": True,
        "mesh": {"nodes": len(nodes), "elements": len(tets),
                 "maxh_mm": round(cfg["maxh"], 3)},
        "boundary": {"fix": cfg["fix_ref"], "fix_nodes": len(fix_nodes),
                     "load": f"{cfg['load_ref']}: [{fx},{fy},{fz}] N",
                     "load_nodes": len(load_nodes),
                     "load_per_node_N": [round(v, 4) for v in per]},
        "results": {
            "max_von_mises_mpa": round(max_mises, 2),
            "safety_factor": round(sf, 2) if sf else None,
            "max_displacement_mm": round(max_u, 5),
            "reaction_N": [round(v, 3) for v in rf_sum],
            "force_balance_ok": balance,
        },
        "findings": findings,
        "files": {"inp": str(inp), "dat": str(dat),
                  "stress_png": stress_png, "displacement_png": disp_png},
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
