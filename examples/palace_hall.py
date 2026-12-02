"""palace_hall.py — 古建形制：重檐庑殿顶大殿（12 件，1:1 毫米）

三层台基 → 踏跺 → 柱廊殿身 → 额枋 → 腰檐 → 上层殿身 → 庑殿顶 → 正脊垂脊。
同目录里唯一同时用到「凹曲面 loft」和「相切装配」的例子，四个手法：
1. 举折——屋面不做直坡。z 等距切剖面（纪律 8），平面内收走 s=1-(1-u)^curve
   再 loft：「檐口平缓、近脊陡峻」就是中式屋顶与普通四坡顶的差别，curve 调小更陡。
2. 重檐——腰檐从下檐口收进到上层殿身，再起第二层屋顶；两层各用自己的
   rise 控制，层与层之间靠上层殿身挡出层次。
3. 垂脊——不另建路径 sweep，而是 loft 举折剖面的四个角点。曲面怎么弯，
   脊就怎么弯，不用手工拟合。
4. 相切装配——正脊与垂脊只浅浅搭接，`box + loft` 的 fuse 会静默丢件（实测
   包围盒只剩正脊而 valid 仍 True）；相切件一律用 bd.Compound，柱廊同理。

砍掉的鸱吻、栏杆、斗拱、连檐、围脊属于装饰层，会把骨架埋掉；
需要完整形制时，本仓库 src/palace_hall.py 另存了一份 16 件版。
导出：包围盒 80 m 量级，容差别用零件级默认值（--tolerance 20 --angle 0.15）。
变型：--set upper_rise=14000 更陡 / curve=0.45 折更硬 / col_h=14000 更挺拔
坐标：X = 面阔，Y = 进深（+Y 为后檐），Z = 高。
"""
import inspect
import build123d as bd


# ---------------------------------------------------------------- 基元


def _box(w, d, h, z, x=0.0, y=0.0):
    """底面对齐到 z 的盒子：台基、殿身、额枋、正脊都用它。"""
    return bd.Pos(x, y, z + h / 2) * bd.Box(w, d, h)


def _secs(w, d, w_top, d_top, z0, rise, n, curve):
    """举折剖面表：z 等距，平面尺寸按 s = 1-(1-u)^curve 收到顶面。"""
    us = [i / n for i in range(n + 1)]
    return [(z0 + rise * u, w + (w_top - w) * (1 - (1 - u) ** curve),
             d + (d_top - d) * (1 - (1 - u) ** curve)) for u in us]


def _roof(w, d, w_top, d_top, z0, rise, n_sec, curve):
    """举折屋面：剖面 loft，返回 (实体, 剖面表)；首层下移 900 做垂直檐口。"""
    secs = [(z0 - 900.0, w, d)] + _secs(w, d, w_top, d_top, z0, rise, n_sec, curve)
    faces = [bd.Plane.XY.offset(z) * bd.Rectangle(sw, sd) for z, sw, sd in secs]
    return bd.loft(faces), secs


def _hips(secs, t=760.0):
    """四条垂脊：loft 各层剖面的角点，方料自然贴着凹曲面走。"""
    return [bd.loft([bd.Plane.XY.offset(z) * bd.Pos(sx * (sw / 2 - t / 2),
                                                    sy * (sd / 2 - t / 2)) *
                     bd.Rectangle(t, t) for z, sw, sd in secs])
            for sx in (-1, 1) for sy in (-1, 1)]


def _stair(width, y0, run, rise, n):
    """踏跺：YZ 平面画阶梯剖面，沿 X 拉伸；y0 是台基前沿。"""
    r, t = rise / n, run / n
    pts = [(y0, 0.0), (y0 + run, 0.0), (y0 + run, rise)]
    for i in range(n - 1, -1, -1):
        pts += [(y0 + i * t, (i + 1) * r), (y0 + i * t, i * r)]
    if pts[-1] == pts[0]:
        pts.pop()
    s = bd.extrude(bd.Plane.YZ * bd.Polygon(*pts, align=None), width)
    return bd.Pos(-width / 2 - s.bounding_box().min.X, 0, 0) * s


def _cols(w, d, dia, h, z0, nx, ny):
    """檐柱：只做周边一圈（内部柱被墙挡住），互不相交的件用 Compound 打包。"""
    return bd.Compound(children=[
        bd.Pos(-w / 2 + w * i / (nx - 1), -d / 2 + d * j / (ny - 1),
               z0 + h / 2) * bd.Cylinder(dia / 2, h)
        for i in range(nx) for j in range(ny)
        if i in (0, nx - 1) or j in (0, ny - 1)])


# ---------------------------------------------------------------- 装配


def build(terrace_w=96000.0, terrace_d=66000.0, inset=6000.0,
          tier1_h=3000.0, tier2_h=2600.0, tier3_h=2400.0,
          hall_w=60000.0, hall_d=34000.0, col_h=12000.0, wall=1500.0,
          eave_over=4000.0, lower_rise=7500.0,
          upper_w=50000.0, upper_d=26000.0, upper_h=8000.0,
          upper_eave=58000.0, upper_eave_d=34000.0, upper_rise=12000.0,
          curve=0.75, n_sec=10):
    parts, z = {}, 0.0

    # —— 三层台基，逐层内收（三台：古建等级的最高一档）——
    for i, h in enumerate((tier1_h, tier2_h, tier3_h)):
        tw, td = terrace_w - 2 * inset * i, terrace_d - 2 * inset * i
        parts[f"terrace_{i + 1}"] = _box(tw, td, h, z)
        z += h

    # —— 踏跺：贴着首层台基前沿落地 ——
    parts["stairs"] = _stair(24000.0, -terrace_d / 2 - 6000.0, 6000.0, tier1_h, 20)

    # —— 殿身墙（盒子减内腔）+ 檐柱 ——
    bw, dh = hall_w - 5000, hall_d - 5000
    parts["body"] = _box(bw, dh, col_h, z) - _box(bw - 2 * wall, dh - 2 * wall,
                                                  col_h + 1, z - 0.5)
    parts["colonnade"] = _cols(hall_w, hall_d, 1400.0, col_h, z, 12, 6)

    # —— 额枋：柱头之上一圈（外框减一个比殿身还宽的内腔，剩下就是环带）——
    fy = z + col_h
    parts["architrave"] = _box(hall_w + 1800, hall_d + 1800, 1400.0, fy) - \
        _box(hall_w - 400, hall_d - 400, 1400.0, fy)

    # —— 腰檐：下檐口四坡收到上层殿身 ——
    z_eave = fy + 1400.0
    lw, ld = hall_w + 2 * eave_over, hall_d + 2 * eave_over
    parts["eave_lower"], _ = _roof(lw, ld, upper_w, upper_d, z_eave,
                                   lower_rise, n_sec, curve)

    # —— 上层殿身，坐在腰檐之上 ——
    z_up = z_eave + lower_rise - 1200.0
    parts["upper_body"] = _box(upper_w, upper_d, upper_h, z_up) - \
        _box(upper_w - 2 * wall, upper_d - 2 * wall, upper_h + 1, z_up - 0.5)

    # —— 上檐：先补一圈额枋（否则屋顶悬空），再起庑殿顶，顶面收成脊线 ——
    fy2 = z_up + upper_h
    parts["upper_architrave"] = _box(upper_w + 1600, upper_d + 1600, 1200.0, fy2)
    z_eave2 = fy2 + 1200.0
    ridge_len = upper_eave - upper_eave_d + 1200.0
    parts["eave_upper"], secs = _roof(upper_eave, upper_eave_d,
                                      ridge_len, 1200.0, z_eave2,
                                      upper_rise, n_sec, curve)

    # —— 正脊 + 四条垂脊：相切件用 Compound，fuse 会静默丢件 ——
    z_ridge = z_eave2 + upper_rise
    parts["ridges"] = bd.Compound(
        children=[_box(ridge_len, 1400.0, 1100.0, z_ridge - 150.0)] + _hips(secs))

    # —— 配色：汉白玉台基 / 朱红墙柱 / 青绿额枋 / 琉璃金屋顶（按名前缀查表）——
    tone = {"terrace": "#DCD6C6", "stairs": "#DCD6C6", "body": "#9E2B25",
            "colonnade": "#8A2118", "architrave": "#2F6B78",
            "eave": "#C9A227", "ridges": "#A67C1A"}
    for name, shape in parts.items():
        shape.label = name
        shape.color = tone.get(name.replace("upper_", "").split("_")[0], "#8B7355")
    return parts


PARAMS = {k: p.default for k, p in inspect.signature(build).parameters.items()}

if __name__ == "__main__":
    d = build()
    bb = bd.Compound(children=list(d.values())).bounding_box()
    print("bbox:", [round(v) for v in (bb.max.X - bb.min.X, bb.max.Y - bb.min.Y,
                                      bb.max.Z - bb.min.Z)])
    print("parts:", len(d), "V_m3:", round(sum(x.volume for x in d.values()) / 1e9, 1))
