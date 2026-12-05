#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
t2c.py — text-ai3dbuild 执行层（无状态批量 CLI）

8 个子命令：doctor / build / snapshot / view / convert / draw / faces / fea
知识层（SKILL.md + references/）与执行层零耦合：本文件不认识任何建模配方，
只认「PARAMS 字典 + build() 函数」契约（见 DESIGN.md §4）。
"""
import os
import sys
import json
import math
import re
import base64
import struct
import zipfile
import shutil
import inspect
import importlib.util
import subprocess
import tempfile
import datetime
from pathlib import Path

# ---------------------------------------------------------------- 引导
SKILL_DIR = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
ASSETS_DIR = SKILL_DIR / "assets"

# 平台分支：POSIX venv 是 bin/python，Windows venv 是 Scripts/python.exe。
# 写死任何一边都会在另一边让 exists() 为假，导致不重执行、用系统 Python 跑而失败。
IS_WIN = os.name == "nt"
VENV_DIR = Path.home() / ".workbuddy/tools/text-ai3dbuild/.venv"
VENV_PY = VENV_DIR / ("Scripts/python.exe" if IS_WIN else "bin/python")
VENV_PIP_HINT = ("~/.workbuddy/tools/text-ai3dbuild/.venv/Scripts/python.exe -m pip"
                 if IS_WIN else
                 "~/.workbuddy/tools/text-ai3dbuild/.venv/bin/pip")

CMD = sys.argv[1] if len(sys.argv) > 1 else ""


def _same_python(a, b):
    """跨平台比较两个解释器路径：Windows 盘符不区分大小写。"""
    pa = os.path.normcase(os.path.realpath(str(a)))
    pb = os.path.normcase(os.path.realpath(str(b)))
    return pa == pb


def _fail(msg, hint=None):
    print(json.dumps({"ok": False, "error": msg, **({"hint": hint} if hint else {})},
                     ensure_ascii=False, indent=2))
    sys.exit(1)


def _reexec_in_venv():
    """doctor 之外的所有命令都要求 build123d；缺则切到 venv python 重跑自身。"""
    try:
        import build123d  # noqa: F401
        return
    except ImportError:
        pass
    if VENV_PY.exists() and not _same_python(sys.executable, VENV_PY):
        os.execv(str(VENV_PY), [str(VENV_PY), str(Path(__file__).resolve())] + sys.argv[1:])
    _fail("缺少 build123d 运行环境",
          ("Windows: powershell -File ~/.workbuddy/skills/text-ai3dbuild/scripts/setup.ps1；"
           "POSIX: bash ~/.workbuddy/skills/text-ai3dbuild/scripts/setup.sh（幂等，约 400 MB）"))


if CMD == "doctor":
    # doctor 检查的是技能 venv（若存在）：切进去再查，避免把系统 Python 的
    # 环境误报成技能环境
    if VENV_PY.exists() and not _same_python(sys.executable, VENV_PY):
        os.execv(str(VENV_PY), [str(VENV_PY), str(Path(__file__).resolve())] + sys.argv[1:])
else:
    _reexec_in_venv()
    # 重跑后 sys.argv[0] 已是本文件
    import matplotlib
    matplotlib.use("Agg")
    import build123d as bd
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.HLRBRep import HLRBRep_Algo, HLRBRep_HLRToShape
    from OCP.HLRAlgo import HLRAlgo_Projector
    from OCP.gp import gp_Ax2, gp_Pnt, gp_Dir
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.BRep import BRep_Tool

# ---------------------------------------------------------------- 通用工具


def out_json(obj):
    print(json.dumps(obj, ensure_ascii=False, indent=2, default=str))


def parse_scalar(v):
    s = str(v).strip()
    low = s.lower()
    if low in ("true", "yes"): return True
    if low in ("false", "no"): return False
    try: return int(s)
    except ValueError: pass
    try: return float(s)
    except ValueError: pass
    return v


def ensure_dir(p):
    p = Path(p)
    p.mkdir(parents=True, exist_ok=True)
    return p


def hex_to_rgb01(c):
    """'#4F46E5' → (r,g,b) 0..1"""
    if c is None:
        return (0.31, 0.27, 0.90)
    c = str(c).lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    try:
        return tuple(int(c[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    except Exception:
        return (0.31, 0.27, 0.90)


# ---------------------------------------------------------------- 模型加载


def load_model(path):
    path = Path(path).resolve()
    if not path.exists():
        _fail(f"模型脚本不存在: {path}")
    spec = importlib.util.spec_from_file_location(path.stem, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[path.stem] = mod
    try:
        spec.loader.exec_module(mod)
    except Exception as e:
        _fail(f"模型脚本执行失败: {type(e).__name__}: {e}")
    build_fn = getattr(mod, "build", None)
    if not callable(build_fn):
        _fail("模型脚本缺少 build() 函数",
              "契约：PARAMS 字典 + build() 函数，build() 返回 bd.Shape / dict / [(名, shape)] / bd.Sketch")
    params_mod = dict(getattr(mod, "PARAMS", {}) or {})
    return mod, build_fn, params_mod


def resolve_params(build_fn, params_mod, sets, warnings):
    """签名默认 → PARAMS 覆盖（仅限签名内的键）→ --set 覆盖。"""
    sig = inspect.signature(build_fn)
    effective = {}
    for k, p in sig.parameters.items():
        if p.default is not inspect.Parameter.empty:
            effective[k] = p.default
        elif p.kind in (p.POSITIONAL_OR_KEYWORD, p.KEYWORD_ONLY):
            effective[k] = None  # 无默认值的参数显式置 None，可被 PARAMS/--set 补
    for k, v in params_mod.items():
        if k in effective:
            effective[k] = v
        else:
            warnings.append(f"PARAMS 键 '{k}' 不在 build() 签名中，已丢弃（契约 4.1）")
    for kv in sets or []:
        if "=" not in kv:
            warnings.append(f"--set 参数格式错误（应为 k=v）：{kv}")
            continue
        k, v = kv.split("=", 1)
        v = parse_scalar(v)
        if k in effective:
            effective[k] = v
        else:
            warnings.append(f"--set 键 '{k}' 不在 build() 签名中，已丢弃")
    return effective


def normalize_result(result, warnings):
    """返回值归一 → (mode, parts)；mode in {"solid", "2d"}。
    parts: [(name, shape)]"""
    if isinstance(result, bd.Sketch):
        name = getattr(result, "label", None) or "profile"
        return "2d", [(str(name), result)]
    if isinstance(result, dict):
        return "solid", [(str(k), v) for k, v in result.items()]
    if isinstance(result, (list, tuple)) and result and isinstance(result[0], (list, tuple)) and len(result[0]) == 2:
        return "solid", [(str(k), v) for k, v in result]
    if isinstance(result, (bd.Shape,)):
        name = getattr(result, "label", None)
        if not name:
            name = "model"
        return "solid", [(str(name), result)]
    # BuildPart 产物等
    if hasattr(result, "part"):
        return normalize_result(result.part, warnings)
    return "solid", [("model", result)]


DEFAULT_PALETTE = ["#4F46E5", "#0EA5E9", "#F59E0B", "#10B981", "#EF4444", "#8B5CF6", "#64748B"]


def _color_rgb(c):
    """build123d Color → (r, g, b) 浮点三元组；取不到返回 None。

    0.13 的 bd.Color 只暴露 .wrapped，而它是 OCP 的 Quantity_ColorRGBA：
    GetRGB() 返回的是 Quantity_Color 对象（不是元组），颜色值还得再走 Red()/Green()/Blue()。
    这里逐条兜住 0.13 / 旧版 / 直接传 OCP 颜色 三种情况。"""
    w = getattr(c, "wrapped", None)
    rgb = None
    for obj in (w, c):
        if obj is None:
            continue
        try:
            rgb = obj.GetRGB()
            break
        except Exception:
            continue
    for obj in (rgb, w, c):
        if obj is None:
            continue
        for names in (("Red", "Green", "Blue"), ("red", "green", "blue")):
            try:
                vals = [getattr(obj, n) for n in names]
                vals = [v() if callable(v) else v for v in vals]
                return tuple(float(v) for v in vals)
            except Exception:
                continue
        try:                                # GetRGB 直接给 3 元组的情况
            return tuple(float(v) for v in obj)
        except Exception:
            continue
    return None


def _lin_to_srgb(v):
    """OCP 存的是线性 RGB，写回十六进制要转成 sRGB。"""
    v = 0.0 if v < 0 else (1.0 if v > 1 else v)
    return 12.92 * v if v <= 0.0031308 else 1.055 * (v ** (1 / 2.4)) - 0.055


def part_color(shape, idx):
    c = getattr(shape, "color", None)
    if c is not None:
        rgb = _color_rgb(c)
        if rgb:
            return "#{:02X}{:02X}{:02X}".format(
                *(int(round(_lin_to_srgb(v) * 255)) for v in rgb[:3]))
    return DEFAULT_PALETTE[idx % len(DEFAULT_PALETTE)]


def is_valid_shape(shape):
    try:
        return bool(BRepCheck_Analyzer(shape.wrapped).IsValid())
    except Exception:
        return False


def cyl_axis(face):
    """圆柱面的轴向与轴上一点（世界坐标）。失败返回 None。"""
    try:
        s = BRepAdaptor_Surface(face.wrapped)
        cyl = s.Cylinder()
        ax = cyl.Axis()
        d = ax.Direction()
        p = ax.Location()
        return (d.X(), d.Y(), d.Z()), (p.X(), p.Y(), p.Z())
    except Exception:
        return None


def cyl_concavity(face):
    """圆柱面凹凸性：+1 凸（圆角/凸台），-1 凹（孔），0 无法判定。
    判据：面上取样点的法向与径向（指向轴外）的点积符号。"""
    try:
        s = BRepAdaptor_Surface(face.wrapped)
        cyl = s.Cylinder()
        ax = cyl.Axis()
        loc, d = ax.Location(), ax.Direction()
        c = face.center()
        v = [c.X - loc.X(), c.Y - loc.Y(), c.Z - loc.Z()]
        dv = [d.X(), d.Y(), d.Z()]
        t = sum(a * b for a, b in zip(v, dv))
        radial = [a - t * b for a, b in zip(v, dv)]
        n = face.normal_at(c)
        dot = sum(a * b for a, b in zip(radial, [n.X, n.Y, n.Z]))
        if abs(dot) < 1e-9:
            return 0
        return 1 if dot > 0 else -1
    except Exception:
        return 0


def tessellate(shape, tol, angle=0.3):
    """→ (verts [(x,y,z)], tris [(i,j,k)])"""
    verts, tris = shape.tessellate(tol, angle)
    return [(v.X, v.Y, v.Z) for v in verts], list(tris)


def mesh_closure_check(verts, tris, q=1e-5):
    """返回 (open_edges, nonmanifold_edges)。三角网格边计数：1=开边界，>2=非流形。
    注意：OCCT 面级三角化不共享顶点（每个面自带一份），所以边必须按几何量化，
    不能按顶点索引——索引判边会把每条面边界都算成开边（假阳性）。"""
    def key(i):
        v = verts[i]
        return (round(v[0] / q), round(v[1] / q), round(v[2] / q))
    count = {}
    for (i, j, k) in tris:
        a, b, c = key(i), key(j), key(k)
        for u, v in ((a, b), (b, c), (c, a)):
            if u == v:
                continue                       # 退化三角形跳过
            kk = (u, v) if u < v else (v, u)
            count[kk] = count.get(kk, 0) + 1
    return sum(1 for v in count.values() if v == 1), sum(1 for v in count.values() if v > 2)


def bbox_of(shapes):
    bb = None
    for s in shapes:
        b = s.bounding_box()
        bb = b if bb is None else bb.add(b)
    return bb


# ---------------------------------------------------------------- HLR 投影

VIEWS = {
    # (投影主方向 N（指向观察者一侧）, 屏幕右方向 xdir)；屏幕上方向 = N × xdir
    # 第三角约定：top 在 front 上方（俯视图"前方"朝下）、right 在 front 右侧
    "front":  ((0, -1, 0), (1, 0, 0)),
    "back":   ((0, 1, 0),  (-1, 0, 0)),
    "top":    ((0, 0, 1),  (1, 0, 0)),
    "bottom": ((0, 0, -1), (1, 0, 0)),
    "right":  ((1, 0, 0),  (0, 1, 0)),
    "left":   ((-1, 0, 0), (0, -1, 0)),
    "iso":      ((1, -1, 1),  (1, 1, 0)),
    "iso_front": ((-1, -1, 1), (1, -1, 0)),
}


def _norm(v):
    n = math.sqrt(sum(c * c for c in v))
    return tuple(c / n for c in v)


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def hlr_edges(shape, view):
    """→ {"visible": [polyline], "hidden": [polyline]}，折线为投影平面内 (x,y) 列表。
    不可见边默认随可见边一起返回（D8：默认画隐藏线）。"""
    if view not in VIEWS:
        _fail(f"未知视图 '{view}'，可选: " + ", ".join(VIEWS))
    n, xdir = VIEWS[view]
    n = _norm(n)
    xdir = _norm(xdir)
    ydir = _cross(n, xdir)
    algo = HLRBRep_Algo()
    algo.Add(shape.wrapped)
    projector = HLRAlgo_Projector(gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(*n), gp_Dir(*xdir)))
    algo.Projector(projector)
    algo.Update()
    algo.Hide()
    hs = HLRBRep_HLRToShape(algo)

    from OCP.GCPnts import GCPnts_QuasiUniformDeflection
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.TopoDS import TopoDS

    def edge_polys(topo_comp, defl):
        polys = []
        if topo_comp is None or topo_comp.IsNull():
            return polys
        exp = TopExp_Explorer(topo_comp, TopAbs_EDGE)
        while exp.More():
            cur = exp.Current()
            if not cur.IsNull():
                try:
                    e = TopoDS.Edge(cur)            # 泛型 Shape → Edge 必须 downcast（OCP 8：Edge() 而非 Edge_s()）
                    curve = BRepAdaptor_Curve(e)
                    d = GCPnts_QuasiUniformDeflection(curve, defl)
                    pts = []
                    if d.IsDone():
                        for i in range(1, d.NbPoints() + 1):
                            p = curve.Value(d.Parameter(i))
                            pts.append((p.X(), p.Y()))
                    if len(pts) >= 2:
                        polys.append(pts)
                except Exception as ex:
                    errors.append(f"边离散失败: {type(ex).__name__}: {ex}")
            exp.Next()
        return polys

    defl = 0.15
    errors = []
    # 离散容差按模型尺度自适应：Ø5 的孔在 80mm 零件上要圆，80m 的建筑不必毫米级
    try:
        bb = shape.bounding_box()
        diag = math.sqrt((bb.max.X - bb.min.X) ** 2 + (bb.max.Y - bb.min.Y) ** 2
                         + (bb.max.Z - bb.min.Z) ** 2)
        defl = min(max(diag * 0.0002, 0.002), 5.0)
    except Exception:
        pass
    visible = edge_polys(hs.VCompound(), defl) + edge_polys(hs.OutLineVCompound(), defl)
    hidden = edge_polys(hs.HCompound(), defl) + edge_polys(hs.OutLineHCompound(), defl)
    return {"visible": visible, "hidden": hidden, "xdir": xdir, "ydir": ydir,
            "errors": errors}


# ---------------------------------------------------------------- 导出器


def export_step(shape, path):
    bd.export_step(shape, str(path))


def export_stl(shape, path, tol, angle):
    bd.export_stl(shape, str(path), tolerance=tol, angular_tolerance=angle)


def write_3mf(parts_mesh, path, out_name):
    """手工 3MF 写出（不依赖 build123d 的 3MF API）。parts_mesh: [(name,color,verts,tris)]"""
    model_ns = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
    verts_xml, tri_xml, objs = [], [], []
    oid = 2
    mats = []
    for idx, (name, color, verts, tris) in enumerate(parts_mesh):
        mat_id = idx + 1
        r, g, b = hex_to_rgb01(color)
        mats.append(f'<base name="{name}" displaycolor="#{int(r*255):02X}{int(g*255):02X}{int(b*255):02X}" />')
        v_lines = [f'<vertex x="{v[0]:.4f}" y="{v[1]:.4f}" z="{v[2]:.4f}" />' for v in verts]
        t_lines = [f'<triangle v1="{a}" v2="{b}" v3="{c}" />' for (a, b, c) in tris]
        objs.append(
            f'<object id="{oid}" type="model" name="{name}">'
            f'<mesh><vertices>{"".join(v_lines)}</vertices>'
            f'<triangles>{"".join(t_lines)}</triangles></mesh></object>')
        oid += 1
    comp = "".join(f'<component objectid="{2 + i}" />' for i in range(len(parts_mesh)))
    model_xml = (
        f'<model unit="millimeter" xml:lang="en-US" xmlns="{model_ns}">'
        f'<resources><basematerials id="1">{"".join(mats)}</basematerials>'
        f'{"".join(objs)}'
        f'<object id="{oid}" type="model" name="{out_name}"><components>{comp}</components></object>'
        f'</resources><build><item objectid="{oid}" /></build></model>')
    ct = ('<?xml version="1.0" encoding="UTF-8"?>'
          '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml" />'
          '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml" />'
          '</Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Target="/3D/3dmodel.model" Id="rel0" '
            'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel" /></Relationships>')
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", ct)
        z.writestr("_rels/.rels", rels)
        z.writestr("3D/3dmodel.model", model_xml)


def write_glb(parts_mesh, path):
    """手工 glTF 2.0 二进制写出。mm/Z-up → m/Y-up（-90° 绕 X 旋转）。"""
    ROT = lambda x, y, z: (x, z, -y)          # (x,y,z)mm → glTF (x,z,-y)
    SCALE = 0.001
    bin_data = bytearray()
    json_buffers, json_views, json_meshes, json_nodes, json_mats = [], [], [], [], []
    node_idx = 0
    json_accs = []
    for (name, color, verts, tris) in parts_mesh:
        pos = []
        for (x, y, z) in verts:
            px, py, pz = ROT(x, y, z)
            pos.extend((px * SCALE, py * SCALE, pz * SCALE))
        idxs = [int(i) for t in tris for i in t]
        pos_bin = struct.pack(f"<{len(pos)}f", *pos)
        idx_bin = struct.pack(f"<{len(idxs)}I", *idxs)
        pad = lambda b: b + b"\x00" * ((4 - len(b) % 4) % 4)
        v_off = len(bin_data); bin_data.extend(pad(pos_bin))
        i_off = len(bin_data); bin_data.extend(pad(idx_bin))
        json_views.append(
            {"buffer": 0, "byteOffset": v_off, "byteLength": len(pos_bin), "target": 34962})
        v_acc = len(json_accs)
        # POSITION accessor 必须带 min/max（glTF 规范要求）
        n_v = len(verts)
        xs = pos[0::3]; ys = pos[1::3]; zs = pos[2::3]
        json_accs.append({"bufferView": len(json_views) - 1, "componentType": 5126,
                          "count": n_v, "type": "VEC3",
                          "min": [min(xs), min(ys), min(zs)],
                          "max": [max(xs), max(ys), max(zs)]})
        json_views.append(
            {"buffer": 0, "byteOffset": i_off, "byteLength": len(idx_bin), "target": 34963})
        i_acc = len(json_accs)
        json_accs.append({"bufferView": len(json_views) - 1, "componentType": 5125,
                          "count": len(idxs), "type": "SCALAR"})
        mi = len(json_mats)
        r, g, b = hex_to_rgb01(color)
        json_mats.append({"name": name, "pbrMetallicRoughness":
                          {"baseColorFactor": [r, g, b, 1.0], "metallicFactor": 0.1,
                           "roughnessFactor": 0.55}})
        json_meshes.append({
            "name": name, "primitives": [{
                "attributes": {"POSITION": v_acc}, "indices": i_acc,
                "material": mi, "mode": 4}]})
        json_nodes.append({"name": name, "mesh": len(json_meshes) - 1})
        node_idx += 1
    total = len(bin_data)
    gltf = {
        "asset": {"version": "2.0", "generator": "text-ai3dbuild"},
        "scene": 0, "scenes": [{"nodes": list(range(node_idx))}],
        "buffers": [{"byteLength": total}],
        "bufferViews": json_views, "accessors": json_accs,
        "materials": json_mats,
        "meshes": json_meshes, "nodes": json_nodes,
    }
    js = json.dumps(gltf, separators=(",", ":")).encode()
    js_pad = js + b" " * ((4 - len(js) % 4) % 4)
    with open(path, "wb") as f:
        f.write(struct.pack("<4sII", b"glTF", 2, 12 + 8 + len(js_pad) + 8 + total))
        f.write(struct.pack("<I4s", len(js_pad), b"JSON")); f.write(js_pad)
        f.write(struct.pack("<I4s", total, b"BIN\x00")); f.write(bytes(bin_data))


def export_dxf(sketch, path):
    import ezdxf
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    doc.layers.add("CUT", color=1)
    for e in sketch.edges():
        gt = e.geom_type
        try:
            if gt == bd.GeomType.LINE:
                a, b = e.position_at(0), e.position_at(1)
                msp.add_lwpolyline([(a.X, a.Y), (b.X, b.Y)], dxfattribs={"layer": "CUT"})
            elif gt == bd.GeomType.CIRCLE:
                c = e.arc_center
                msp.add_circle((c.X, c.Y), e.radius, dxfattribs={"layer": "CUT"})
            elif gt == bd.GeomType.ARC:
                c = e.arc_center
                p0, p1 = e.position_at(0), e.position_at(1)
                r = e.radius
                a0 = math.degrees(math.atan2(p0.Y - c.Y, p0.X - c.X))
                a1 = math.degrees(math.atan2(p1.Y - c.Y, p1.X - c.X))
                # 判断方向：取中点角度，若从 a0 到 a1 逆时针不经过中点则反转
                mid = e.position_at(0.5)
                am = math.degrees(math.atan2(mid.Y - c.Y, mid.X - c.X))
                def norm(a): return a % 360
                sweep_ccw = norm(a1 - a0)
                mid_ccw = norm(am - a0)
                if mid_ccw <= sweep_ccw:
                    msp.add_arc((c.X, c.Y), r, a0, a1, dxfattribs={"layer": "CUT"})
                else:
                    msp.add_arc((c.X, c.Y), r, a1, a0, dxfattribs={"layer": "CUT"})
            else:
                pts = [(e.position_at(t / 48).X, e.position_at(t / 48).Y) for t in range(49)]
                msp.add_lwpolyline(pts, dxfattribs={"layer": "CUT"})
        except Exception:
            pts = [(e.position_at(t / 48).X, e.position_at(t / 48).Y) for t in range(49)]
            msp.add_lwpolyline(pts, dxfattribs={"layer": "CUT"})
    doc.saveas(str(path))


# ---------------------------------------------------------------- 查看器


VIEWER_HTML = r"""<!DOCTYPE html>
<html lang="zh"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>__TITLE__</title>
<style>
 html,body{margin:0;height:100%;background:#0d0d1a;color:#e5e7eb;overflow:hidden;
   font-family:-apple-system,'PingFang SC','Microsoft YaHei',sans-serif}
 canvas{display:block;touch-action:none}
 #hud{position:fixed;top:12px;left:16px;z-index:10;background:rgba(13,13,26,.78);
   border:1px solid #2a2a45;border-radius:8px;padding:10px 14px;font-size:13px;line-height:1.7;
   pointer-events:none}
 #hud b{color:#818cf8}
 #legend{position:fixed;bottom:12px;left:16px;z-index:10;font-size:12px;color:#9ca3af;
   background:rgba(13,13,26,.78);border:1px solid #2a2a45;border-radius:8px;padding:8px 12px;
   pointer-events:none;line-height:1.9}
 .sw{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:6px;vertical-align:-1px}
 #bar{position:fixed;top:12px;right:12px;z-index:12;display:flex;flex-direction:column;gap:6px;
   background:rgba(13,13,26,.86);border:1px solid #2a2a45;border-radius:10px;padding:9px 10px}
 #bar .lbl{font-size:10px;color:#6b7280;letter-spacing:.1em;margin-top:2px}
 #bar .grp{display:flex;flex-wrap:wrap;gap:4px;width:186px}
 #bar button{font:inherit;font-size:12px;line-height:1;color:#c7d2fe;background:#181833;
   border:1px solid #2f2f52;border-radius:6px;padding:6px 9px;cursor:pointer;transition:.12s}
 #bar button:hover{background:#22224a;border-color:#4b4b8a}
 #bar button.on{background:#4F46E5;border-color:#6366f1;color:#fff}
 #err{display:none;position:fixed;left:50%;top:50%;transform:translate(-50%,-50%);z-index:20;
   max-width:72vw;background:#2a1020;border:1px solid #7f1d1d;border-radius:8px;padding:16px 20px;
   color:#fca5a5;font-size:13px;line-height:1.6;white-space:pre-wrap}
</style>
</head><body>
<div id="hud"><b>__NAME__</b><br><span id="meta">加载中…</span></div>
<div id="bar">
  <div class="lbl">视角</div>
  <div class="grp" id="viewBtns">
    <button data-view="iso" class="on">等轴测</button><button data-view="front">前视</button><button data-view="back">后视</button><button data-view="left">左视</button><button data-view="right">右视</button><button data-view="top">俯视</button><button data-view="bottom">仰视</button>
  </div>
  <div class="lbl">显示</div>
  <div class="grp">
    <button id="btnEdge" class="on">边线</button><button id="btnWire">线框</button><button id="btnGrid" class="on">网格</button><button id="btnSpin">自动旋转</button><button id="btnReset">复位</button>
  </div>
</div>
<div id="legend"></div>
<div id="err"></div>
<script id="parts-src" type="application/json">__PARTS__</script>
<script id="meta-src" type="application/json">__META__</script>
<script>
/* ---- three.js r160（MIT，Copyright 2010-2023 Three.js Authors）内联为普通脚本：
   ESM 的 export{...} 已改写成 IIFE 返回的 var THREE={...}，内部变量全部隔离。
   不依赖 import map / data: URL / blob，单文件双击即可打开。 ---- */
__THREE_SRC__

/* ---- 查看器 ---- */
(function () {
var stage = 'init';
var errBox = document.getElementById('err');
function fail(e) {
  errBox.style.display = 'block';
  errBox.textContent = '查看器初始化失败（阶段：' + stage + '）\n' + ((e && e.stack) || e);
  if (window.console) console.error(e);
}
window.addEventListener('error', function (ev) { fail(ev.error || ev.message); });

try {
  stage = '读取模型';
  var PARTS = JSON.parse(document.getElementById('parts-src').textContent);
  var META = JSON.parse(document.getElementById('meta-src').textContent);
  if (!PARTS.length) throw new Error('PARTS 为空——没有可显示的网格');

  var massTxt = (META.mass_g === null || META.mass_g === undefined) ? '' : ' · ' + META.mass_g + ' g';
  document.getElementById('meta').textContent =
    META.size_mm.map(function (v) { return Number(v).toFixed(1); }).join(' x ') + ' mm' + massTxt;
  document.getElementById('legend').innerHTML =
    '拖拽旋转 · 滚轮缩放 · 右键平移 · 双击复位 · ' + PARTS.length + ' 个零件<br>' +
    PARTS.map(function (p) {
      return '<span><span class="sw" style="background:' + p.color + '"></span>' + p.name + '</span>';
    }).join(' &nbsp; ');

  stage = '初始化 WebGL';
  var renderer = new THREE.WebGLRenderer({antialias: true});
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.setSize(window.innerWidth, window.innerHeight);
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  document.body.appendChild(renderer.domElement);

  var scene = new THREE.Scene();
  scene.background = new THREE.Color(0x0d0d1a);
  var camera = new THREE.PerspectiveCamera(45, window.innerWidth / window.innerHeight, 0.001, 1000);

  scene.add(new THREE.HemisphereLight(0xc7d2fe, 0x1b1b30, 2.2));
  var key = new THREE.DirectionalLight(0xffffff, 2.4); key.position.set(3, 6, 4); scene.add(key);
  var fill = new THREE.DirectionalLight(0x8ea2ff, 1.0); fill.position.set(-4, 2, -3); scene.add(fill);
  var rim = new THREE.DirectionalLight(0xffffff, 0.9); rim.position.set(0, -5, 2); scene.add(rim);

  stage = '构建几何';
  var root = new THREE.Group();
  var meshes = [], edgeObjs = [], materials = [];
  var box3 = new THREE.Box3();
  for (var pi = 0; pi < PARTS.length; pi++) {
    var p = PARTS[pi];
    var pb = Uint8Array.from(atob(p.positions), function (c) { return c.charCodeAt(0); });
    var ib = Uint8Array.from(atob(p.indices), function (c) { return c.charCodeAt(0); });
    if (pb.byteLength % 12 !== 0) throw new Error('顶点数据长度异常: ' + pb.byteLength);
    var geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.BufferAttribute(
      new Float32Array(pb.buffer, pb.byteOffset, pb.byteLength / 4), 3));
    geo.setIndex(new THREE.BufferAttribute(
      new Uint32Array(ib.buffer, ib.byteOffset, ib.byteLength / 4), 1));
    geo.computeVertexNormals();
    geo.computeBoundingBox();
    box3.union(geo.boundingBox);
    var mat = new THREE.MeshStandardMaterial({
      color: p.color, metalness: 0.25, roughness: 0.45, side: THREE.DoubleSide});
    materials.push(mat);
    var mesh = new THREE.Mesh(geo, mat);
    root.add(mesh);
    meshes.push(mesh);
  }
  scene.add(root);

  stage = '生成边线';
  for (var mi = 0; mi < meshes.length; mi++) {
    /* 折线特征边：按二面角 24° 抽，三角化的细分边不会被画出来 */
    var eg = new THREE.EdgesGeometry(meshes[mi].geometry, 24);
    var line = new THREE.LineSegments(eg, new THREE.LineBasicMaterial({
      color: 0x05050f, transparent: true, opacity: 0.95}));
    meshes[mi].add(line);
    edgeObjs.push(line);
  }

  var size = new THREE.Vector3(); box3.getSize(size);
  var center = new THREE.Vector3(); box3.getCenter(center);
  var maxDim = Math.max(size.x, size.y, size.z) || 0.01;

  stage = '相机与辅助';
  var grid = new THREE.GridHelper(Math.max(size.x, size.z) * 2.2, 20, 0x35355f, 0x1d1d33);
  grid.position.set(center.x, box3.min.y - maxDim * 0.003, center.z);
  scene.add(grid);

  /* 模型已转成 Y-up：原 CAD 的 +Z 向上 → 这里是 +Y。
     相机位置 = target + r·(sinφ·sinθ, cosφ, sinφ·cosθ)，φ 从 +Y 轴量起。 */
  var VIEWS = {
    iso:    {theta: Math.PI * 0.28, phi: Math.PI * 0.33},
    front:  {theta: 0,              phi: Math.PI / 2},
    back:   {theta: Math.PI,        phi: Math.PI / 2},
    right:  {theta: Math.PI / 2,    phi: Math.PI / 2},
    left:   {theta: -Math.PI / 2,   phi: Math.PI / 2},
    top:    {theta: 0,              phi: 0.02},
    bottom: {theta: 0,              phi: Math.PI - 0.02}
  };
  var theta = VIEWS.iso.theta, phi = VIEWS.iso.phi;
  var homeR = maxDim * 2.0, radius = homeR;
  var target = center.clone();
  var HOME = {theta: theta, phi: phi, radius: radius, target: center.clone()};

  function applyCam() {
    phi = Math.max(0.001, Math.min(Math.PI - 0.001, phi));
    radius = Math.max(maxDim * 0.2, Math.min(maxDim * 20, radius));
    camera.position.set(
      target.x + radius * Math.sin(phi) * Math.sin(theta),
      target.y + radius * Math.cos(phi),
      target.z + radius * Math.sin(phi) * Math.cos(theta));
    camera.near = Math.max(radius * 0.005, 1e-4);
    camera.far = radius * 40;
    camera.updateProjectionMatrix();
    camera.lookAt(target);
    camera.updateMatrix();
  }

  stage = '工具栏';
  var viewBtns = document.querySelectorAll('#viewBtns button');
  function markView(name) {
    for (var i = 0; i < viewBtns.length; i++) {
      viewBtns[i].className = (viewBtns[i].getAttribute('data-view') === name) ? 'on' : '';
    }
  }
  function setView(name) {
    var v = VIEWS[name];
    if (!v) return;
    theta = v.theta; phi = v.phi;
    markView(name);
    applyCam();
  }
  for (var bi = 0; bi < viewBtns.length; bi++) {
    viewBtns[bi].addEventListener('click', function () { setView(this.getAttribute('data-view')); });
  }

  var btnEdge = document.getElementById('btnEdge');
  var btnWire = document.getElementById('btnWire');
  var btnGrid = document.getElementById('btnGrid');
  var btnSpin = document.getElementById('btnSpin');
  var btnReset = document.getElementById('btnReset');
  var spinning = false, dt = 0, last = 0;

  function syncLook() {
    var wire = btnWire.className === 'on';
    var edge = btnEdge.className === 'on';
    for (var i = 0; i < materials.length; i++) materials[i].wireframe = wire;
    for (var j = 0; j < edgeObjs.length; j++) edgeObjs[j].visible = edge && !wire;
    grid.visible = btnGrid.className === 'on';
    /* 线框下边线被三角形线淹掉，按钮压暗表示"暂不生效" */
    btnEdge.style.opacity = wire ? '0.4' : '1';
  }
  function toggle(btn) { btn.className = (btn.className === 'on') ? '' : 'on'; syncLook(); }
  btnEdge.addEventListener('click', function () { toggle(btnEdge); });
  btnWire.addEventListener('click', function () { toggle(btnWire); });
  btnGrid.addEventListener('click', function () { toggle(btnGrid); });
  btnSpin.addEventListener('click', function () {
    spinning = !spinning;
    btnSpin.className = spinning ? 'on' : '';
  });
  function reset() {
    theta = HOME.theta; phi = HOME.phi; radius = HOME.radius;
    target.copy(HOME.target);
    markView('iso');
    applyCam();
  }
  btnReset.addEventListener('click', reset);

  stage = '交互绑定';
  var el = renderer.domElement;
  var drag = null;
  el.addEventListener('contextmenu', function (e) { e.preventDefault(); });
  el.addEventListener('pointerdown', function (e) {
    drag = {x: e.clientX, y: e.clientY, pan: (e.button === 2 || e.shiftKey)};
    try { if (el.setPointerCapture) el.setPointerCapture(e.pointerId); } catch (_) {}
  });
  el.addEventListener('pointerup', function () { drag = null; });
  el.addEventListener('pointercancel', function () { drag = null; });
  el.addEventListener('pointermove', function (e) {
    if (!drag) return;
    var dx = e.clientX - drag.x, dy = e.clientY - drag.y;
    if (drag.pan) {
      var k = 2 * radius * Math.tan((camera.fov * Math.PI / 180) / 2) / window.innerHeight;
      var right = new THREE.Vector3().setFromMatrixColumn(camera.matrix, 0);
      var up = new THREE.Vector3().setFromMatrixColumn(camera.matrix, 1);
      target.addScaledVector(right, -dx * k).addScaledVector(up, dy * k);
    } else {
      theta -= dx * 0.0075;
      phi -= dy * 0.0075;
      markView('');
    }
    drag = {x: e.clientX, y: e.clientY, pan: drag.pan};
    applyCam();
  });
  el.addEventListener('wheel', function (e) {
    e.preventDefault();
    radius *= Math.pow(1.0015, e.deltaY);
    applyCam();
  }, {passive: false});
  el.addEventListener('dblclick', reset);
  window.addEventListener('keydown', function (e) {
    var k = e.key.toLowerCase();
    var order = ['iso', 'front', 'back', 'left', 'right', 'top', 'bottom'];
    if (k >= '1' && k <= '7') { setView(order[Number(k) - 1]); }
    else if (k === 'r') { reset(); }
    else if (k === 'w') { toggle(btnWire); }
    else if (k === 'e') { toggle(btnEdge); }
    else if (k === 'g') { toggle(btnGrid); }
    else if (k === ' ') { e.preventDefault(); btnSpin.click(); }
  });
  window.addEventListener('resize', function () {
    camera.aspect = window.innerWidth / window.innerHeight;
    camera.updateProjectionMatrix();
    renderer.setSize(window.innerWidth, window.innerHeight);
  });

  stage = '首帧渲染';
  syncLook();
  applyCam();
  renderer.render(scene, camera);
  last = performance.now();
  renderer.setAnimationLoop(function (now) {
    var t = (now || performance.now());
    dt = Math.min(0.05, (t - last) / 1000);
    last = t;
    if (spinning) { theta += dt * 0.45; applyCam(); }
    renderer.render(scene, camera);
  });
  window.__viewerReady = true;
  window.__viewer = {setView: setView, reset: reset, isSpinning: function () { return spinning; }};
} catch (e) { fail(e); }
})();
</script>
</body></html>
"""


def _three_inline_source():
    """把 three.module.min.js 的 `export{a as B,...}` 改写成 `const THREE={B:a,...}`。

    改写成普通脚本内联后，查看器不依赖 import map / data: URL / blob URL，
    在任何禁止模块解析或做 CSP 限制的宿主里都能跑（踩过：data: 模块被拦后只剩黑屏）。
    """
    p = ASSETS_DIR / "three.module.min.js"
    s = p.read_text(encoding="utf-8")
    i = s.rfind("export{")
    if i < 0:
        _fail("three.js 资产里找不到 ESM 导出语句，无法内联成普通脚本",
              "重跑 setup.sh 重新下载 assets/three.module.min.js")
    body = s[:i]
    tail = s[i + len("export{"):]
    tail = tail[:tail.rfind("}")]
    pairs = []
    for item in tail.split(","):
        item = item.strip()
        if not item:
            continue
        if " as " in item:
            local, exported = [x.strip() for x in item.split(" as ", 1)]
        else:
            local = exported = item
        pairs.append(f"{exported}:{local}")
    # 必须整体包进 IIFE：three.module.min.js 的压缩变量（t/e/pi…）是模块作用域的，
    # 直接摊到全局会和查看器代码撞名（实测撞在 `pi`，报 "Identifier already declared"）。
    return ('var THREE = (function () {\n"use strict";\n' + body
            + "\nreturn {" + ",".join(pairs) + "};\n})();\n")


def write_viewer(parts_mesh, out_html, out_name, meta):
    """单文件离线 HTML：three.js 源码内联为普通脚本 + 极简轨道控制。"""
    three_p = ASSETS_DIR / "three.module.min.js"
    if not three_p.exists():
        html = ("<!DOCTYPE html><html><head><meta charset='utf-8'><title>%s</title></head>"
                "<body style='font-family:sans-serif;background:#111;color:#ccc;padding:2em'>"
                "<h2>three.js 资产缺失</h2><p>运行 setup.sh 补齐 assets/ 后重新生成查看器。</p>"
                "<p>导出的 .glb / .step 文件本身是完整的，可用任何查看器打开。</p></body></html>"
                % out_name)
        Path(out_html).write_text(html, encoding="utf-8")
        return False
    parts = []
    for (name, color, verts, tris) in parts_mesh:
        pos = []
        for (x, y, z) in verts:
            px, py, pz = (x, z, -y)          # Z-up → Y-up（glTF 约定），这里保持米
            pos.extend((px * 0.001, py * 0.001, pz * 0.001))
        parts.append({
            "name": name, "color": color,
            "positions": base64.b64encode(struct.pack(f"<{len(pos)}f", *pos)).decode(),
            "indices": base64.b64encode(
                struct.pack(f"<{len(tris) * 3}I", *[int(i) for t in tris for i in t])).decode(),
        })
    esc = lambda o: json.dumps(o, ensure_ascii=False).replace("<", "\\u003c")
    three_src = _three_inline_source()
    html = (VIEWER_HTML
            .replace("__TITLE__", f"{out_name} — text-ai3dbuild 查看器")
            .replace("__NAME__", out_name)
            .replace("__THREE_SRC__", three_src)
            .replace("__PARTS__", esc(parts))
            .replace("__META__", esc(meta)))
    if "var THREE = (function" not in html:
        _fail("查看器生成异常：three.js 未成功内联", "重跑 setup.sh 补齐 assets/")
    Path(out_html).write_text(html, encoding="utf-8")
    return True


# ---------------------------------------------------------------- 校验与报告


def validate_and_report(parts, density, tol, angle, warnings, mode):
    """逐件校验。返回 (report_core, parts_mesh)"""
    report_parts = []
    parts_mesh = []
    total_vol = 0.0
    for idx, (name, shape) in enumerate(parts):
        if mode == "2d":
            bb = shape.bounding_box()
            w, d = bb.max.X - bb.min.X, bb.max.Y - bb.min.Y
            report_parts.append({"name": name, "valid": is_valid_shape(shape),
                                 "size_xy": [round(w, 3), round(d, 3)],
                                 "edges": len(shape.edges())})
            continue
        valid = is_valid_shape(shape)
        try:
            vol = shape.volume
        except Exception:
            vol = 0.0
        solids = shape.solids()
        n_solids = len(solids)
        faces = shape.faces()
        cyl = sum(1 for f in faces if f.geom_type == bd.GeomType.CYLINDER)
        total_vol += vol
        bb = shape.bounding_box()
        report_parts.append({
            "name": name, "valid": valid,
            "solids": n_solids, "volume_mm3": round(vol, 2),
            "faces": len(faces), "cyl_faces": cyl,
            "bbox_mm": [round(bb.max.X - bb.min.X, 3), round(bb.max.Y - bb.min.Y, 3),
                        round(bb.max.Z - bb.min.Z, 3)],
        })
        verts, tris = tessellate(shape, tol, angle)
        open_e, nonman_e = mesh_closure_check(verts, tris)
        if open_e:
            warnings.append(f"零件 '{name}' 网格不闭合（{open_e} 条开边界）——可能存在零厚度片体或非流形边（纪律 13）")
        if nonman_e:
            warnings.append(f"零件 '{name}' 网格含 {nonman_e} 条非流形边")
        if not tris:
            warnings.append(f"零件 '{name}' 三角化为空——可能是空 Compound（纪律 3：切光了不报错，用 .solids() 检查）")
        parts_mesh.append((name, part_color(shape, idx), verts, tris))
    core = {"parts": report_parts}
    if mode == "2d":
        return core, parts_mesh
    core["volume_mm3"] = round(total_vol, 2)
    core["mass_g"] = round(total_vol * density * 1e-6, 2)
    if total_vol <= 1e-9:
        warnings.append("总体积为 0——布尔相减把实体切没了（纪律 3）")
    return core, parts_mesh


# ---------------------------------------------------------------- 快照 PNG


def _setup_cjk_font():
    """图纸/线图里的中文：从系统里挑一个可用的 CJK 字体，找不到就退回默认。"""
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    prefer = ["PingFang SC", "Hiragino Sans GB", "Heiti SC", "STHeiti",
              "Songti SC", "Arial Unicode MS", "Noto Sans CJK SC",
              "Source Han Sans SC", "Microsoft YaHei"]
    have = {f.name for f in font_manager.fontManager.ttflist}
    picked = [p for p in prefer if p in have]
    if picked:
        plt.rcParams["font.sans-serif"] = picked + list(plt.rcParams["font.sans-serif"])
    plt.rcParams["axes.unicode_minus"] = False
    return picked[0] if picked else None


def render_snapshot(polys, out_png, size=(1600, 1200), title=None):
    import matplotlib.pyplot as plt
    from matplotlib.collections import LineCollection
    _setup_cjk_font()
    fig_w, fig_h = size[0] / 150.0, size[1] / 150.0
    fig, ax = plt.subplots(figsize=(fig_w, fig_h), dpi=150)
    ax.set_aspect("equal")
    all_pts = [p for pl in polys["visible"] + polys["hidden"] for p in pl]
    if not all_pts:
        errs = polys.get("errors") or []
        _fail("HLR 没有任何边——检查视图方向或几何是否为空",
              ("；".join(errs[:3]) if errs else "请用 view 子命令确认几何本身存在"))
    xs = [p[0] for p in all_pts]; ys = [p[1] for p in all_pts]
    ax.add_collection(LineCollection(polys["visible"], colors="#111111", linewidths=1.3))
    ax.add_collection(LineCollection(polys["hidden"], colors="#9aa0a6", linewidths=0.6,
                                     linestyles=(0, (4, 3))))
    pad = max(max(xs) - min(xs), max(ys) - min(ys)) * 0.06 + 1e-6
    ax.set_xlim(min(xs) - pad, max(xs) + pad)
    ax.set_ylim(min(ys) - pad, max(ys) + pad)
    ax.axis("off")
    if title:
        ax.set_title(title, fontsize=11, color="#333")
    fig.savefig(out_png, dpi=150, bbox_inches="tight", facecolor="white")
    plt.close(fig)


# ---------------------------------------------------------------- 工程图纸 draw


MM_SHEETS = {"A3": (420.0, 297.0), "A4": (297.0, 210.0)}
SCALES = [(1, 1), (1, 2), (1, 2.5), (1, 5), (1, 10), (1, 20), (2, 1), (5, 1)]


def _fmt_scale(sc):
    a, b = sc
    return f"{a}:{b}"


def draw_pdf(parts, out_pdf, sheet="A3", holes="auto", part_number="PART-000",
             material="", part_name=None, density=2700):
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages
    from matplotlib.collections import LineCollection
    from matplotlib.patches import Rectangle as MplRect
    _setup_cjk_font()

    sw, sh = MM_SHEETS.get(sheet.upper(), MM_SHEETS["A3"])
    if part_name is None:
        part_name = parts[0][0]
    # 合成一个整体用于 HLR 与包围盒
    compound = bd.Compound(children=[p[1] for p in parts])
    bb = compound.bounding_box()
    W = bb.max.X - bb.min.X; D = bb.max.Y - bb.min.Y; H = bb.max.Z - bb.min.Z

    margin = 14
    title_h = 36
    area_w, area_h = sw - 2 * margin, sh - 2 * margin - title_h

    view_names = ["front", "top", "right", "iso"]
    views = {}
    for v in view_names:
        views[v] = hlr_edges(compound, v)

    def view_extent(v):
        pts = [p for pl in views[v]["visible"] + views[v]["hidden"] for p in pl]
        xs = [p[0] for p in pts]; ys = [p[1] for p in pts]
        return (max(xs) - min(xs), max(ys) - min(ys), min(xs), min(ys))

    ext = {v: view_extent(v) for v in view_names}
    # 布局：第三角——top 在 front 上方，right 在 front 右侧，iso 占右上格
    # 网格：col1 = [top / front]，col2 = [iso / right]
    gap = 20
    col1_w = max(ext["top"][0], ext["front"][0])
    col2_w = max(ext["iso"][0], ext["right"][0])
    row1_h = max(ext["top"][1], ext["iso"][1])
    row2_h = max(ext["front"][1], ext["right"][1])
    group_w = col1_w + gap + col2_w
    group_h = row1_h + gap + row2_h
    scale = 1.0
    for a, b in SCALES:
        s = a / b
        # 尺寸标注还要占视图外 ~14mm
        if s * (group_w + 28) <= area_w and s * (group_h + 28) <= area_h:
            scale = s
            break

    fig = plt.figure(figsize=(sw / 25.4, sh / 25.4))
    pdf = PdfPages(out_pdf)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, sw); ax.set_ylim(0, sh)
    ax.axis("off")
    ax.add_patch(MplRect((6, 6), sw - 12, sh - 12, fill=False, ec="#111", lw=1.2))

    LWD = 1.1 if sheet.upper() == "A4" else 0.85

    def put_view(v, ox, oy, lw_vis=LWD):
        """把视图折线画在 (ox,oy) 为左下角的位置。"""
        ex0, ey0 = ext[v][2], ext[v][3]
        segs_v = [[((x - ex0) * scale + ox, (y - ey0) * scale + oy) for (x, y) in pl]
                  for pl in views[v]["visible"]]
        segs_h = [[((x - ex0) * scale + ox, (y - ey0) * scale + oy) for (x, y) in pl]
                  for pl in views[v]["hidden"]]
        ax.add_collection(LineCollection(segs_v, colors="#111", linewidths=lw_vis))
        ax.add_collection(LineCollection(segs_h, colors="#555", linewidths=lw_vis * 0.55,
                                         linestyles=(0, (3, 2))))
        return segs_v

    # 位置计算：视图组在绘图区内居中（纸面坐标，原点左下，标题栏占底部）
    gx = margin + (area_w - group_w * scale) / 2
    gy = margin + title_h + 10 + (area_h - title_h - 10 - group_h * scale) / 2
    fx, fy = gx, gy                                   # front 左下格
    top_x, top_y = gx, gy + row2_h * scale + gap      # top 左上格
    right_x, right_y = gx + col1_w * scale + gap, gy  # right 右下格
    iso_x, iso_y = right_x, top_y                     # iso 右上格

    put_view("front", fx, fy)
    put_view("top", top_x, top_y)
    put_view("right", right_x, right_y)
    put_view("iso", iso_x, iso_y, lw_vis=LWD * 0.85)

    # ---- 总体尺寸标注
    def dim_line(p1, p2, offset, text, vertical=False):
        x1, y1 = p1; x2, y2 = p2
        if vertical:
            ax.annotate("", xy=(x1 + offset, y2), xytext=(x1 + offset, y1),
                        arrowprops=dict(arrowstyle="<|-|>", color="#111", lw=0.7,
                                        shrinkA=0, shrinkB=0, mutation_scale=8))
            ax.text(x1 + offset - 3, (y1 + y2) / 2, text, ha="right", va="center",
                    fontsize=7.5, rotation=90, color="#111")
            for yy in (y1, y2):
                ax.plot([x1, x1 + offset], [yy, yy], color="#999", lw=0.4)
        else:
            ax.annotate("", xy=(x2, y1 + offset), xytext=(x1, y1 + offset),
                        arrowprops=dict(arrowstyle="<|-|>", color="#111", lw=0.7,
                                        shrinkA=0, shrinkB=0, mutation_scale=8))
            ax.text((x1 + x2) / 2, y1 + offset + 3, text, ha="center", va="bottom",
                    fontsize=7.5, color="#111")
            for xx in (x1, x2):
                ax.plot([xx, xx], [y1, y1 + offset], color="#999", lw=0.4)

    def scl(v):
        return v * scale

    W_f = ext["front"][0] * scale; H_f = ext["front"][1] * scale
    W_t = ext["top"][0] * scale; H_t = ext["top"][1] * scale
    W_r = ext["right"][0] * scale; H_r = ext["right"][1] * scale
    dim_line((fx, fy), (fx + W_f, fy), -9, f"{W:.0f}")                     # 宽：主视图下方
    dim_line((right_x + W_r, right_y), (right_x + W_r, right_y + H_r),
             9, f"{H:.0f}", vertical=True)                                  # 高：右视图外侧
    dim_line((top_x, top_y + H_t), (top_x + W_t, top_y + H_t), 9, f"{D:.0f}")  # 深：俯视图上方

    # ---- 孔标注（--holes auto：竖向圆柱面 → top 视图引线）
    hole_notes = []
    if holes == "auto":
        seen = set()
        for (pname, shape) in parts:
            tolz = max(W, D, H) * 5e-3 + 0.05
            for f in shape.faces():
                if f.geom_type != bd.GeomType.CYLINDER:
                    continue
                if cyl_concavity(f) != -1:      # 只标孔（凹），不标圆角/凸台（凸）
                    continue
                ax_info = cyl_axis(f)
                if ax_info is None:
                    continue
                axis, _ = ax_info
                if abs(abs(axis[2]) - 1) > 0.02:
                    continue
                r = None
                try:
                    r = BRepAdaptor_Surface(f.wrapped).Cylinder().Radius()
                except Exception:
                    continue
                fb = f.bounding_box()
                thru = (fb.min.Z <= bb.min.Z + tolz) and (fb.max.Z >= bb.max.Z - tolz)
                # 去重键用圆柱轴心的 (x,y)——通孔常被 OCCT 拆成两个半圆柱面，
                # 用面 bbox 中心会重复计数
                ax_pt = ax_info[1]
                key = (round(ax_pt[0], 1), round(ax_pt[1], 1), round(r, 2))
                if key in seen:
                    continue
                seen.add(key)
                depth = fb.max.Z - fb.min.Z
                label = f"Ø{2*r:g} THRU" if thru else f"Ø{2*r:g} ↧{depth:g}"
                hole_notes.append((ax_pt[0], ax_pt[1], label))
    def world_to_view(v, wx, wy, wz):
        """世界坐标 → 该视图 HLR 投影平面坐标（再经 put_view 同样的偏移到纸面）。"""
        xd, yd = views[v]["xdir"], views[v]["ydir"]
        hx = wx * xd[0] + wy * xd[1] + wz * xd[2]
        hy = wx * yd[0] + wy * yd[1] + wz * yd[2]
        return hx, hy

    for (cx, cy, label) in hole_notes:
        hx, hy = world_to_view("top", cx, cy, 0)
        tx = top_x + (hx - ext["top"][2]) * scale
        ty = top_y + (hy - ext["top"][3]) * scale
        ax.plot([tx], [ty], marker="+", color="#c2410c", ms=5, mew=0.8)
        ax.annotate(label, xy=(tx, ty), xytext=(tx + 9, ty + 9), fontsize=7,
                    color="#c2410c",
                    arrowprops=dict(arrowstyle="-", color="#c2410c", lw=0.5))
    # front 视图竖孔中心线
    for (cx, cy, _label) in hole_notes:
        hx, _hy = world_to_view("front", cx, cy, 0)
        cxp = fx + (hx - ext["front"][2]) * scale
        ax.plot([cxp, cxp], [fy - 4, fy + H_f + 4],
                color="#c2410c", lw=0.45, ls=(0, (6, 2, 1, 2)))

    # ---- 标题栏
    tb_h, tb_w = title_h, 170
    tb_x, tb_y = sw - margin - tb_w, margin
    ax.add_patch(MplRect((tb_x, tb_y), tb_w, tb_h, fill=False, ec="#111", lw=0.9))
    def fmt_scale(s):
        if s >= 1:
            return f"{int(round(s))}:1"
        return f"1:{int(round(1 / s))}"

    rows = [
        ("零件名称", part_name, "图号", part_number),
        ("材料", material or "—", "比例", fmt_scale(scale)),
        ("单位", "mm", "投影", "第三角"),
        ("日期", datetime.date.today().isoformat(), "工具", "text-ai3dbuild"),
    ]
    col_w = tb_w / 4
    for r, (k1, v1, k2, v2) in enumerate(rows):
        y = tb_y + tb_h - (r + 1) * tb_h / len(rows)
        if r:
            ax.plot([tb_x, tb_x + tb_w], [y + tb_h / len(rows), y + tb_h / len(rows)],
                    color="#111", lw=0.4)
        for c, (k, v) in enumerate(((k1, v1), (k2, v2))):
            x = tb_x + c * 2 * col_w
            if c:
                ax.plot([x, x], [y, y + tb_h / len(rows)], color="#111", lw=0.4)
            ax.text(x + 3, y + tb_h / len(rows) - 5, k, fontsize=5.5, color="#777")
            ax.text(x + 3, y + 3.2, str(v), fontsize=7.2, color="#111")

    ax.text(margin, sh - margin - 5, f"{part_name} · {sheet.upper()} · 比例 {fmt_scale(scale)}",
            fontsize=8, color="#333")
    pdf.savefig(fig)
    pdf.close()
    plt.close(fig)
    return {"scale": scale, "holes": len(hole_notes)}


# ---------------------------------------------------------------- faces


def list_faces(parts, occurrence=None):
    rows = []
    for (pname, shape) in parts:
        if occurrence and pname != occurrence:
            continue
        for i, f in enumerate(shape.faces(), start=1):
            gt = str(f.geom_type).split(".")[-1]
            hint = ""
            try:
                area = f.area
            except Exception:
                area = 0.0
            c = f.center()
            if gt == "PLANE":
                hint = "平面" + ("，面积大——适合做固定面（fix）" if area > 200 else "")
            elif gt == "CYLINDER":
                ax = cyl_axis(f)
                cv = cyl_concavity(f)
                kind = "孔（凹）" if cv == -1 else ("圆角/凸台（凸）" if cv == 1 else "圆柱面")
                hint = kind + ("，轴向 Z" if ax and abs(abs(ax[0][2]) - 1) < 0.02 else "")
            elif gt == "TORUS":
                hint = "环面（圆角）"
            rows.append({
                "ref": f"{pname}/face {i}", "part": pname, "index": i,
                "geom": gt, "area_mm2": round(area, 2),
                "center": [round(c.X, 2), round(c.Y, 2), round(c.Z, 2)],
                **({"hint": hint} if hint else {}),
            })
    return rows


# ---------------------------------------------------------------- FEA


FEA_MATERIALS = {
    "al6061":   dict(name="AL 6061-T6", E=68900.0, nu=0.33, rho=2.70e-9, yield_=276.0),
    "al7075":   dict(name="AL 7075-T6", E=71700.0, nu=0.33, rho=2.81e-9, yield_=503.0),
    "steel":    dict(name="Q235 / A36 结构钢", E=200000.0, nu=0.30, rho=7.85e-9, yield_=250.0),
    "steel304": dict(name="SUS304 不锈钢", E=193000.0, nu=0.30, rho=7.90e-9, yield_=205.0),
    "ti6al4v":  dict(name="Ti-6Al-4V", E=113800.0, nu=0.342, rho=4.43e-9, yield_=880.0),
    "pla":      dict(name="PLA（打印件）", E=3200.0, nu=0.36, rho=1.24e-9, yield_=60.0),
    "petg":     dict(name="PETG（打印件）", E=2100.0, nu=0.41, rho=1.27e-9, yield_=50.0),
    "abs":      dict(name="ABS", E=2200.0, nu=0.35, rho=1.05e-9, yield_=40.0),
    "pa12":     dict(name="PA12 尼龙", E=1600.0, nu=0.39, rho=1.01e-9, yield_=45.0),
}


def _find_ccx():
    # Windows 下 which('ccx') 会自动补 .exe；再显式加常见安装目录做兜底
    cands = ["ccx", "ccx_2.23", "ccx_2.22", "ccx_2.21"]
    if IS_WIN:
        cands += ["ccx.exe", "ccx_2.23.exe"]
        for base in (Path.home() / "calculix" / "bin",
                     Path.home() / "AppData" / "Local" / "calculix" / "bin",
                     Path(os.environ.get("CONDA_PREFIX", "")) / "Library" / "bin"):
            for name in cands[:4]:
                exe = base / (name + ".exe")
                if exe.exists():
                    return str(exe)
    for cand in cands:
        p = shutil.which(cand)
        if p:
            return p
    return None


def _fea_parse_ref(ref, parts):
    m = re.match(r"^\s*([^\s/]+)\s*/\s*face\s+(\d+)\s*$", ref)
    if not m:
        _fail(f"面引用格式错误：'{ref}'（应为 'name/face N'，见 t2c.py faces 的输出）")
    name, idx = m.group(1), int(m.group(2))
    for (pname, shape) in parts:
        if pname == name:
            faces = shape.faces()
            if idx < 1 or idx > len(faces):
                _fail(f"面序号超界：{ref} 共 {len(faces)} 个面")
            f = faces[idx - 1]
            fb = f.bounding_box()
            return (fb.min.X, fb.min.Y, fb.min.Z, fb.max.X, fb.max.Y, fb.max.Z), f
    _fail(f"找不到零件 '{name}'；现有零件: " + ", ".join(p[0] for p in parts))


def _fea_nodes_on_face(nodes, face_box):
    x0, y0, z0, x1, y1, z1 = face_box
    diag = max(x1 - x0, y1 - y0, z1 - z0, 1.0)
    tol = max(diag * 0.01, 0.3)
    sel = []
    for i, (x, y, z) in enumerate(nodes):
        if (x0 - tol <= x <= x1 + tol) and (y0 - tol <= y <= y1 + tol) and (z0 - tol <= z <= z1 + tol):
            sel.append(i)
    if not sel:
        _fail("固定/加载面上没有网格节点——网格过粗或面引用错误；调小 --mesh-size 重试")
    return sel


def run_fea(parts, out_dir, fix_ref, load_ref, material_key="al6061",
            mesh_size=None):
    """编排器（主进程持有 OCP）：导 STEP、解析面引用，其余交给独立 worker。

    OCP 与 netgen 各自捆绑 OpenCASCADE，同进程 import 会段错误（K8），
    所以网格/求解/后处理全部在 scripts/fea_worker.py 子进程完成。
    """
    import importlib.metadata
    out_dir = ensure_dir(out_dir)
    mat = FEA_MATERIALS.get(material_key)
    if mat is None:
        _fail(f"未知材料 '{material_key}'，可选: " + ", ".join(FEA_MATERIALS))
    try:
        importlib.metadata.version("ngsolve")
    except Exception:
        _fail("未找到 netgen（网格引擎）",
              f"在技能 venv 里执行: {VENV_PIP_HINT} install ngsolve")
    if _find_ccx() is None:
        _fail("未找到 CalculiX 求解器（ccx）",
              ("macOS: brew install calculix；Linux: apt install calculix-ccx；"
               "Windows: conda install -c conda-forge calculix（然后 conda activate 让 ccx.exe 进 PATH），"
               "或下载 CalculiX Windows 二进制把 bin/ 加入 PATH。"
               "没有求解器无法做线性静力校核——本技能不会用假数据替代。"))

    # 先剥载荷的力后缀 "ref:Fx,Fy,Fz"（N，作用在整面，按节点均分——初筛口径）
    m = re.match(r"^(.*):\s*([-\d.eE+,\s]+)$", load_ref)
    if m:
        bare_load_ref = m.group(1)
        fx, fy, fz = [float(v) for v in m.group(2).split(",")]
    else:
        bare_load_ref = load_ref
        fx, fy, fz = 0.0, -400.0, 0.0
    # 面引用解析（需要 OCP）
    fix_box, _ = _fea_parse_ref(fix_ref, parts)
    load_box, _ = _fea_parse_ref(bare_load_ref, parts)

    compound = bd.Compound(children=[p[1] for p in parts])
    bb = compound.bounding_box()
    diag = math.sqrt((bb.max.X - bb.min.X) ** 2 + (bb.max.Y - bb.min.Y) ** 2
                     + (bb.max.Z - bb.min.Z) ** 2)
    h = mesh_size or max(diag / 20.0, 0.8)
    step_path = out_dir / "model_for_fea.step"
    bd.export_step(compound, str(step_path))

    cfg = {
        "step": str(step_path), "out": str(out_dir),
        "fix_box": list(fix_box), "load_box": list(load_box),
        "fix_ref": fix_ref, "load_ref": bare_load_ref,
        "force": [fx, fy, fz],
        "material": {k: mat[k] for k in ("E", "nu", "rho", "yield_", "name")},
        "maxh": h,
    }
    worker = SCRIPTS_DIR / "fea_worker.py"
    r = subprocess.run([str(VENV_PY), str(worker), "--cfg", json.dumps(cfg)],
                       capture_output=True, text=True, timeout=7200)
    # worker 约定：stdout 最后一段是 JSON
    payload = None
    for chunk in reversed(r.stdout.split("\n{")):
        if chunk is not None:
            try:
                payload = json.loads("{" + chunk)
                break
            except Exception:
                continue
    if payload is None:
        _fail("fea_worker 未返回结果",
              (r.stderr[-600:] or r.stdout[-600:]) or "worker 无输出")
    if not payload.get("ok"):
        _fail(payload.get("error", "worker 失败"), payload.get("hint"))

    res = payload
    res["solver"] = "CalculiX 线性静力（C3D10，netgen 四面体，独立子进程）"
    res["material"] = {"key": material_key, **mat}
    res["caveats"] = [
        "这是线性静力初筛：只看一处最危险点的趋势",
        "材料为公称值（无热处理/批次差异）",
        "未覆盖：振动、屈曲、疲劳、冲击、滑动接触、热、大变形",
        "载荷按加载面节点均分（集中力近似），不是真实压强分布",
    ]
    return res


# ---------------------------------------------------------------- 子命令


def cmd_doctor(args):
    import importlib.metadata
    info = {"ok": True, "python": sys.version.split()[0], "venv": str(VENV_PY)}
    missing = []

    def ver(name):
        for pkg in (name, name.lower(), name.replace("OCP", "OCP").lower()):
            try:
                return importlib.metadata.version(pkg)
            except Exception:
                continue
        return None

    for name in ("build123d", "OCP", "ezdxf", "matplotlib", "numpy", "ngsolve"):
        v = ver(name)
        info[name.lower()] = v
        if name == "build123d" and v is None:
            missing.append(name)
    info["fea_ready"] = info["ngsolve"] is not None
    info["ccx"] = _find_ccx()
    if not info["ccx"]:
        info["fea_ready"] = False
        missing.append("calculix(ccx)——仅影响 fea 子命令")
    if info["ngsolve"] is None:
        missing.append("ngsolve(netgen)——仅影响 fea 子命令")
    assets_ok = (ASSETS_DIR / "three.module.min.js").exists()
    info["viewer_assets"] = assets_ok
    if not assets_ok:
        missing.append("three.js 资产（重跑 setup 脚本）")
    info["ok"] = info["build123d"] is not None
    info["platform"] = "win32" if IS_WIN else "posix"
    if missing:
        info["missing"] = missing
        info["hint"] = ("Windows: powershell -File ~/.workbuddy/skills/text-ai3dbuild/scripts/setup.ps1；"
                        "POSIX: bash ~/.workbuddy/skills/text-ai3dbuild/scripts/setup.sh")
    out_json(info)


def _load_and_build(model_path, sets):
    warnings = []
    mod, fn, params_mod = load_model(model_path)
    params = resolve_params(fn, params_mod, sets, warnings)
    result = fn(**params)
    mode, parts = normalize_result(result, warnings)
    for (name, s) in parts:
        if getattr(s, "label", None) in (None, ""):
            s.label = name
    return mode, parts, params, warnings


def _choose_tolerance(bb, override, warnings):
    if override:
        return override
    if bb is None:
        return 0.1
    size = (bb.max.X - bb.min.X + bb.max.Y - bb.min.Y + bb.max.Z - bb.min.Z) / 3.0
    t = min(size * 0.0025, 25.0)
    return max(t, 0.01)


def cmd_build(args):
    mode, parts, params, warnings = _load_and_build(args.model, args.set)
    out_dir = ensure_dir(args.out)
    name = args.name or Path(args.model).stem
    density = args.density
    fmts = [f.strip() for f in (args.formats or "").split(",") if f.strip()]

    if mode == "2d":
        bb = bbox_of([p[1] for p in parts])
        core, _ = validate_and_report(parts, density, 0, 0, warnings, "2d")
        files = {}
        p = out_dir / f"{name}.dxf"
        export_dxf(parts[0][1], p)
        files["dxf"] = str(p)
        for extra in fmts:
            if extra not in ("dxf",):
                warnings.append(f"2D 图形只支持 DXF（--formats dxf），忽略 '{extra}'")
        size_mm = [round(bb.max.X - bb.min.X, 3), round(bb.max.Y - bb.min.Y, 3)] if bb else None
        rep = {"ok": True, "command": "build", "mode": "2d", "name": name,
               "size_mm": size_mm, "params": params, "warnings": warnings,
               "files": files, "note": "2D 图形：交付物是 DXF（激光/水刀切割）"}
        out_json(rep)
        return

    bb = bbox_of([p[1] for p in parts])
    tol = _choose_tolerance(bb, args.tolerance, warnings)
    angle = args.angle
    core, parts_mesh = validate_and_report(parts, density, tol, angle, warnings, "solid")

    files = {}
    if not fmts:
        fmts = ["step", "stl", "glb"]
    compound = bd.Compound(children=[p[1] for p in parts])
    if "step" in fmts:
        p = out_dir / f"{name}.step"; export_step(compound, p); files["step"] = str(p)
    if "stl" in fmts:
        p = out_dir / f"{name}.stl"; export_stl(compound, p, tol, angle); files["stl"] = str(p)
    if "3mf" in fmts:
        p = out_dir / f"{name}.3mf"; write_3mf(parts_mesh, p, name); files["3mf"] = str(p)
    if "glb" in fmts:
        p = out_dir / f"{name}.glb"; write_glb(parts_mesh, p); files["glb"] = str(p)
    if "dxf" in fmts:
        warnings.append("实体模型没有 DXF 交付物——DXF 仅用于 2D 草图（build() 返回 bd.Sketch）")

    size_mm = None
    if bb is not None:
        size_mm = [round(bb.max.X - bb.min.X, 3), round(bb.max.Y - bb.min.Y, 3),
                   round(bb.max.Z - bb.min.Z, 3)]

    snapshot = viewer = None
    if not args.no_snapshot and size_mm:
        polys = hlr_edges(compound, args.view)
        sp = out_dir / f"{name}.png"
        render_snapshot(polys, sp, title=f"{name} · {args.view}")
        snapshot = str(sp)
    if not args.no_viewer and parts_mesh:
        vp = out_dir / f"{name}.html"
        meta = {"size_mm": size_mm, "mass_g": core.get("mass_g")}
        write_viewer(parts_mesh, vp, name, meta)
        viewer = str(vp)

    rep = {"ok": True, "command": "build", "mode": "solid", "name": name,
           "size_mm": size_mm,
           "volume_mm3": core.get("volume_mm3"), "mass_g": core.get("mass_g"),
           "parts": core["parts"], "params": params,
           "tolerance": round(tol, 4), "warnings": warnings, "files": files}
    if snapshot: rep["snapshot"] = snapshot
    if viewer: rep["viewer"] = viewer
    out_json(rep)


def cmd_snapshot(args):
    mode, parts, params, warnings = _load_and_build(args.model, args.set)
    compound = bd.Compound(children=[p[1] for p in parts])
    polys = hlr_edges(compound, args.view)
    size = tuple(int(x) for x in args.size.lower().split("x")) if args.size else (1600, 1200)
    render_snapshot(polys, args.out, size=size, title=f"{Path(args.model).stem} · {args.view}")
    out_json({"ok": True, "command": "snapshot", "view": args.view,
              "file": str(Path(args.out).resolve())})


def cmd_view(args):
    src = Path(args.model)
    if src.suffix.lower() == ".glb":
        parts_mesh = _read_glb(src)
        name = src.stem
        meta = {"size_mm": [0, 0, 0], "mass_g": None}
        for (n, c, v, t) in parts_mesh:
            if v:
                xs, ys, zs = zip(*v)
                meta["size_mm"] = [round(max(xs) - min(xs), 1), round(max(ys) - min(ys), 1),
                                   round(max(zs) - min(zs), 1)]
    else:
        mode, parts, params, warnings = _load_and_build(args.model, [])
        bb = bbox_of([p[1] for p in parts])
        size = [round(bb.max.X - bb.min.X, 1), round(bb.max.Y - bb.min.Y, 1),
                round(bb.max.Z - bb.min.Z, 1)] if bb else None
        _, parts_mesh = validate_and_report(parts, args.density, 0.0, 0.3, [], mode) \
            if mode == "solid" else ([], [])
        if mode == "2d":
            _fail("2D 草图没有 3D 查看器，请用 --formats dxf")
        meta = {"size_mm": size, "mass_g": None}
        name = src.stem
    ok = write_viewer(parts_mesh, args.out, name, meta)
    out_json({"ok": True, "command": "view", "file": str(Path(args.out).resolve()),
              "offline_threejs": ok, "parts": [p[0] for p in parts_mesh]})


def _read_glb(path):
    data = Path(path).read_bytes()
    magic, ver, total = struct.unpack("<4sII", data[:12])
    if magic != b"glTF":
        _fail("不是有效的 GLB 文件")
    off = 12
    js = None
    bin_data = b""
    while off < total:
        ln, typ = struct.unpack("<I4s", data[off:off + 8])
        chunk = data[off + 8:off + 8 + ln]
        if typ == b"JSON":
            js = json.loads(chunk.decode("utf-8", "ignore"))
        elif typ == b"BIN\x00":
            bin_data = chunk
        off += 8 + ln
    parts = []
    for mesh in js.get("meshes", []):
        for prim in mesh.get("primitives", []):
            acc = js["accessors"]
            bv = js["bufferViews"]
            pa = acc[prim["attributes"]["POSITION"]]
            pv = bv[pa["bufferView"]]
            pos_raw = bin_data[pv.get("byteOffset", 0) + pa.get("byteOffset", 0):
                               pv.get("byteOffset", 0) + pa.get("byteOffset", 0)
                               + pa["count"] * 12]
            pos = list(struct.unpack(f"<{pa['count']*3}f", pos_raw))
            # glTF：米、Y-up；工程约定：mm、Z-up。写 GLB 时做过 (x,y,z)→(x,z,-y)/1000，
            # 这里必须逆变换回来，否则查看器会再转一次（模型躺倒）。
            verts = [(pos[i] * 1000.0, -pos[i + 2] * 1000.0, pos[i + 1] * 1000.0)
                     for i in range(0, len(pos), 3)]
            tris = []
            if "indices" in prim:
                ia = acc[prim["indices"]]
                iv = bv[ia["bufferView"]]
                comp = {5121: "B", 5123: "H", 5125: "I"}.get(ia["componentType"], "I")
                w = struct.calcsize("<" + comp)
                raw = bin_data[iv.get("byteOffset", 0) + ia.get("byteOffset", 0):
                               iv.get("byteOffset", 0) + ia.get("byteOffset", 0)
                               + ia["count"] * w]
                idxs = list(struct.unpack(f"<{ia['count']}{comp}", raw))
                tris = [(idxs[i], idxs[i + 1], idxs[i + 2]) for i in range(0, len(idxs), 3)]
            mat = js.get("materials", [{}])[prim.get("material", 0)] if prim.get("material") is not None else {}
            color = "#4F46E5"
            bcf = mat.get("pbrMetallicRoughness", {}).get("baseColorFactor")
            if bcf:
                color = "#{:02X}{:02X}{:02X}".format(*(min(255, int(round(c * 255))) for c in bcf[:3]))
            parts.append((mesh.get("name", f"mesh_{len(parts)}"), color, verts, tris))
    if not parts:
        _fail("GLB 中没有可读的网格")
    return parts


def cmd_convert(args):
    import_step = bd.import_step
    shape = import_step(str(args.step))
    parts_mesh = None
    if shape is None or not shape.solids():
        _fail("STEP 导入失败或无实体")
    tol = args.tolerance or 0.1
    out = {}
    for fmt in [f.strip() for f in args.formats.split(",") if f.strip()]:
        dst = Path(args.step).with_suffix(f".{fmt}") if not args.out else Path(args.out) / f"{Path(args.step).stem}.{fmt}"
        if args.out:
            ensure_dir(args.out)
        if fmt == "stl":
            export_stl(shape, dst, tol, args.angle)
        elif fmt == "3mf":
            verts, tris = tessellate(shape, tol, args.angle)
            write_3mf([(Path(args.step).stem, "#4F46E5", verts, tris)], dst, Path(args.step).stem)
        elif fmt == "glb":
            verts, tris = tessellate(shape, tol, args.angle)
            write_glb([(Path(args.step).stem, "#4F46E5", verts, tris)], dst)
        else:
            _fail(f"convert 只支持 stl/3mf/glb，收到 '{fmt}'")
        out[fmt] = str(dst)
    bb = shape.bounding_box()
    out_json({"ok": True, "command": "convert", "source": str(args.step),
              "size_mm": [round(bb.max.X - bb.min.X, 3), round(bb.max.Y - bb.min.Y, 3),
                          round(bb.max.Z - bb.min.Z, 3)],
              "files": out})


def cmd_draw(args):
    mode, parts, params, warnings = _load_and_build(args.model, args.set) \
        if args.model.lower().endswith(".py") else (None, None, None, None)
    if parts is None:
        shape = bd.import_step(args.model)
        if not shape or not shape.solids():
            _fail("STEP 导入失败或无实体")
        name = Path(args.model).stem
        parts = [(name, shape)]
        warnings = []
    out = ensure_dir(args.out) if args.out else Path(".")
    pdf_path = Path(args.out_pdf)
    meta = draw_pdf(parts, pdf_path, sheet=args.sheet, holes=args.holes,
                    part_number=args.part_number, material=args.material,
                    part_name=args.part_name or Path(pdf_path).stem)
    out_json({"ok": True, "command": "draw", "file": str(pdf_path.resolve()),
              "sheet": args.sheet.upper(), "scale": meta["scale"],
              "hole_notes": meta["holes"], "warnings": warnings})


def cmd_faces(args):
    mode, parts, params, warnings = _load_and_build(args.model, args.set) \
        if args.model.lower().endswith(".py") else (None, None, None, None)
    if parts is None:
        shape = bd.import_step(args.model)
        if not shape or not shape.solids():
            _fail("STEP 导入失败或无实体")
        parts = [(Path(args.model).stem, shape)]
    rows = list_faces(parts, args.occurrence)
    out_json({"ok": True, "command": "faces", "count": len(rows), "faces": rows,
              "note": "ref 用于 fea 的 --fix / --load 参数（如 '%s）" % (rows[0]["ref"] + "'") if rows else ""})


def cmd_fea(args):
    mode, parts, params, warnings = _load_and_build(args.model, args.set) \
        if args.model.lower().endswith(".py") else (None, None, None, None)
    if parts is None:
        shape = bd.import_step(args.model)
        if not shape or not shape.solids():
            _fail("STEP 导入失败或无实体")
        parts = [(Path(args.model).stem, shape)]
    res = run_fea(parts, ensure_dir(args.out), args.fix, args.load,
                  material_key=args.material, mesh_size=args.mesh_size)
    res.update({"ok": True, "command": "fea"})
    out_json(res)


# ---------------------------------------------------------------- 参数解析

USAGE = """用法: t2c.py <command> [args]
  doctor                                   环境与版本自检
  build model.py [--out DIR] [--name N] [--formats step,stl,glb,3mf,dxf]
        [--set k=v]... [--density 2700] [--view iso] [--no-snapshot] [--no-viewer]
        [--tolerance 0.02] [--angle 0.1]   # angle 单位弧度
  snapshot model.py -o a.png [--view top] [--size 1600x1200]
  view model.py|part.glb -o a.html         可旋转查看页（离线 three.js）
  convert part.step part.stl               STEP → stl/3mf/glb
  draw model.py|part.step -o a.pdf [--sheet A3] [--holes auto]
        [--part-number X] [--material Y] [--name Z]
  faces model.py|part.step [--occurrence NAME]
  fea model.py|part.step --fix REF --load REF:Fx,Fy,Fz [--material KEY]
        [--mesh-size MM] [-o DIR]
"""


def main():
    argv = sys.argv[1:]
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(USAGE)
        return
    cmd, rest = argv[0], argv[1:]

    def parse(rest, flags_bool=(), flags_val=()):
        a = {"set": []}
        i = 0
        while i < len(rest):
            t = rest[i]
            if t in flags_bool:
                a[flags_bool[t]] = True
            elif t in flags_val:
                key = flags_val[t]
                if key == "set":
                    a.setdefault("set", []).append(rest[i + 1])
                else:
                    a[key] = rest[i + 1]
                i += 1
            elif t.startswith("--") and "=" in t:
                k, v = t[2:].split("=", 1)
                if k == "set":
                    a.setdefault("set", []).append(v)
                else:
                    a[k.replace("-", "_")] = v
            else:
                a.setdefault("_pos", []).append(t)
            i += 1
        return a

    if cmd == "doctor":
        cmd_doctor({})
    elif cmd == "build":
        a = parse(rest, {"--no-snapshot": "no_snapshot", "--no-viewer": "no_viewer"},
                  {"--out": "out", "--name": "name", "--formats": "formats",
                   "--set": "set", "--density": "density", "--view": "view",
                   "--tolerance": "tolerance", "--angle": "angle"})
        pos = a.get("_pos", [])
        if not pos:
            _fail("build 需要模型脚本参数")
        cmd_build(type("A", (), {
            "model": pos[0], "out": a.get("out", "out"), "name": a.get("name"),
            "formats": a.get("formats", "step,stl,glb"), "set": a.get("set", []),
            "density": float(a.get("density", 2700)),
            "view": a.get("view", "iso"), "no_snapshot": a.get("no_snapshot", False),
            "no_viewer": a.get("no_viewer", False),
            "tolerance": float(a["tolerance"]) if "tolerance" in a else None,
            "angle": float(a.get("angle", 0.3)),
        })())
    elif cmd == "snapshot":
        a = parse(rest, {}, {"-o": "out", "--view": "view", "--size": "size", "--set": "set"})
        pos = a.get("_pos", [])
        if not pos or "out" not in a:
            _fail("snapshot 需要 model.py 与 -o 输出路径")
        cmd_snapshot(type("A", (), {
            "model": pos[0], "out": a["out"], "view": a.get("view", "iso"),
            "size": a.get("size"), "set": a.get("set", [])})())
    elif cmd == "view":
        a = parse(rest, {}, {"-o": "out", "--density": "density"})
        pos = a.get("_pos", [])
        if not pos or "out" not in a:
            _fail("view 需要 model.py|part.glb 与 -o 输出路径")
        cmd_view(type("A", (), {"model": pos[0], "out": a["out"],
                                "density": float(a.get("density", 2700))})())
    elif cmd == "convert":
        a = parse(rest, {}, {"--formats": "formats", "--out": "out",
                             "--tolerance": "tolerance", "--angle": "angle"})
        pos = a.get("_pos", [])
        if len(pos) < 2:
            _fail("convert 需要 part.step 与输出文件路径（如 part.stl）")
        cmd_convert(type("A", (), {
            "step": pos[0], "dst": pos[1], "formats": a.get("formats", "stl"),
            "out": a.get("out"),
            "tolerance": float(a["tolerance"]) if "tolerance" in a else None,
            "angle": float(a.get("angle", 0.3))})())
    elif cmd == "draw":
        a = parse(rest, {}, {"-o": "out_pdf", "--sheet": "sheet", "--holes": "holes",
                             "--part-number": "part_number", "--material": "material",
                             "--name": "part_name", "--out": "out", "--set": "set"})
        pos = a.get("_pos", [])
        if not pos or "out_pdf" not in a:
            _fail("draw 需要 model.py|part.step 与 -o 输出 PDF 路径")
        cmd_draw(type("A", (), {
            "model": pos[0], "out_pdf": a["out_pdf"], "sheet": a.get("sheet", "A3"),
            "holes": a.get("holes", "auto"), "part_number": a.get("part_number", "PART-000"),
            "material": a.get("material", ""), "part_name": a.get("part_name"),
            "out": a.get("out"), "set": a.get("set", [])})())
    elif cmd == "faces":
        a = parse(rest, {}, {"--occurrence": "occurrence", "--set": "set"})
        pos = a.get("_pos", [])
        if not pos:
            _fail("faces 需要模型参数")
        cmd_faces(type("A", (), {"model": pos[0], "occurrence": a.get("occurrence"),
                                 "set": a.get("set", [])})())
    elif cmd == "fea":
        a = parse(rest, {}, {"--fix": "fix", "--load": "load", "--material": "material",
                             "--mesh-size": "mesh_size", "-o": "out", "--set": "set"})
        pos = a.get("_pos", [])
        if not pos or "fix" not in a or "load" not in a:
            _fail("fea 需要 model.py|part.step、--fix REF 与 --load REF:Fx,Fy,Fz")
        cmd_fea(type("A", (), {
            "model": pos[0], "fix": a["fix"], "load": a["load"],
            "material": a.get("material", "al6061"),
            "mesh_size": float(a["mesh_size"]) if "mesh_size" in a else None,
            "out": a.get("out", "out/fea"), "set": a.get("set", [])})())
    else:
        _fail(f"未知命令 '{cmd}'\n{USAGE}")


if __name__ == "__main__":
    main()
