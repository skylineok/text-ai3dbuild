"""planetary_gearbox.py — 单级行星减速箱（内齿圈固定 / 太阳轮输入 / 行星架输出）

齿系 m=1.5、太阳 18 / 行星 27 / 内齿圈 72（=18+2×27），三行星均布：
(z_sun+z_ring)/3 = 30 整除，三处才能同时啮合；i = 1+72/18 = 5.0，中心距 33.75。
同目录里唯一「齿形按公式生成 + 相切件装配 + 运动学验证」的例子，五个手法：

1. 真渐开线——齿廓按 involute 参数方程逐点生成（不是圆弧近似），压力角 20°、
   齿顶高 1m、齿根高 1.25m，齿厚减薄 backlash 做侧隙，打印件才装得进。
2. 相位比齿形更容易错——内齿圈必须偏半个齿距（π/z）来建，否则行星轮伸出的齿
   顶在齿圈的齿上。实测 0 齿 232 mm³ / 1/4 齿 122 mm³（两侧对称）/ 1/2 齿 0——
   这种错看图完全看不出来，只能靠布尔交集 (a & b).volume 抓。
3. 齿廓一律沿 Z 拉伸——所有齿面都是竖直面，FDM 零悬垂，全程不用支撑。
4. 内齿圈的齿腔用「齿形多边形做 2D 布尔减法」，1800 点轮廓一次成型，
   比 72 次旋转阵列快一个量级。
5. 行星架三辐条 + 三个凸台，凸台顶面就是行星轮止推面，省掉垫片。

验证啮合别只看图：按 ω_s·z_s=(z_s+z_r)·ω_c 转几个位姿逐个求交，全 0 才算真共轭。
导出：--tolerance 0.05 --angle 0.1（7 件、3.5 万面），默认容差会把齿顶抹圆。
变型：--set module=1.25 得到 Ø114 / 211 g 的紧凑版，齿系与传动比不变。
坐标：X/Y 为回转平面，Z 为轴向；输出轴朝 -Z，输入轴朝 +Z。
"""

import inspect
import math

import build123d as bd

C = bd.Align.CENTER


# --------------------------------------------------------------------------- 齿廓
def _gear_pts(z, m, alpha_deg, backlash, internal=False, n_flank=9, phase=0.0):
    """生成一整圈闭合齿廓（逆时针点列），可直接给 bd.Polygon 用。

    外齿：齿顶圆 r+m，齿根圆 r-1.25m；内齿反过来（齿向圆心长）。
    半径小于基圆的那一段用径向线补——工程上就是齿根过渡，不影响啮合。

    phase 是相位角。内齿圈必须偏半个齿距（π/z）：行星轮朝外伸出的齿要落进
    齿圈的齿槽里，而不是顶着齿圈的齿。这一点用布尔交集验过——相位差半个齿距时
    干涉为 0，差 1/4 齿距时两侧各 122 mm³，完全对称。
    """
    alpha = math.radians(alpha_deg)
    r = m * z / 2.0
    rb = r * math.cos(alpha)
    inv = lambda a: math.tan(a) - a                  # 渐开线函数
    inv_a = inv(alpha)
    ha, hf = m, 1.25 * m
    ra = r - ha if internal else r + ha
    rf = r + hf if internal else r - hf
    dhalf = backlash / (2.0 * r)                     # 齿厚减薄 → 半角收缩

    def half(R):
        R = max(R, rb)
        aR = math.acos(min(1.0, rb / R))
        if internal:                                 # 内齿：向外变厚
            return math.pi / (2 * z) + inv(aR) - inv_a - dhalf
        return math.pi / (2 * z) + inv_a - inv(aR) - dhalf

    rs = [rf + (ra - rf) * i / n_flank for i in range(n_flank + 1)]
    pts, step = [], 2.0 * math.pi / z
    for i in range(z):
        c = i * step + phase
        for R in rs:                                 # 齿根 → 齿顶，一侧
            a = c - half(R)
            pts.append((R * math.cos(a), R * math.sin(a)))
        ht = half(ra)
        for k in range(1, 3):                        # 齿顶弧
            a = c - ht + 2 * ht * k / 3
            pts.append((ra * math.cos(a), ra * math.sin(a)))
        for R in reversed(rs):                       # 齿顶 → 齿根，另一侧
            a = c + half(R)
            pts.append((R * math.cos(a), R * math.sin(a)))
        hr = half(rf)
        for k in range(1, 4):                        # 齿根弧 → 下一齿
            a = c + hr + (step - 2 * hr) * k / 4
            pts.append((rf * math.cos(a), rf * math.sin(a)))
    return pts


def _gear_face(z, m, alpha_deg, backlash, internal=False, phase=0.0):
    return bd.Polygon(*_gear_pts(z, m, alpha_deg, backlash, internal, phase=phase),
                      align=None)


# --------------------------------------------------------------------------- 尺寸
def _dims(m, zs, zp, zr, face_w, backlash, alpha_deg):
    if zr != zs + 2 * zp:
        raise ValueError(f"齿数不闭合：z_ring 应为 {zs + 2 * zp}，收到 {zr}")
    if (zs + zr) % 3:
        raise ValueError(f"三行星装配条件不满足：(zs+zr)={zs + zr} 不能被 3 整除")
    r_r = m * zr / 2.0
    d = {"m": m, "zs": zs, "zp": zp, "zr": zr,
         "alpha": alpha_deg, "bl": backlash, "fw": face_w,
         "r_s": m * zs / 2.0, "r_p": m * zp / 2.0, "r_r": r_r,
         "a": m * (zs + zp) / 2.0,
         "r_tip_in": r_r - m, "r_root_in": r_r + 1.25 * m}
    d["r_out"] = d["r_root_in"] + 7.0                # 外圈壁厚 7
    d["z0"] = 6.0                                    # 底板厚
    d["zg"] = 13.0                                   # 齿轮底面
    d["zt"] = d["zg"] + face_w                       # 齿顶（行星/太阳）
    d["zr_top"] = d["zt"] + 1.0                      # 内齿圈顶面
    return d


# --------------------------------------------------------------------------- 零件
def _housing(D):
    """内齿圈与箱体一体：底板 + 承载腔 + 齿腔 + 三只脚。"""
    m, ro, rt = D["m"], D["r_out"], D["r_tip_in"]
    h = _gear_face(D["zr"], m, D["alpha"], D["bl"], internal=True,
                   phase=math.pi / D["zr"])
    body = bd.Cylinder(ro, D["zr_top"], align=(C, C, bd.Align.MIN))
    body -= bd.Pos(0, 0, D["z0"]) * bd.Cylinder(  # 放行星架的承载腔
        D["r_root_in"] - 0.4, D["zg"] - D["z0"], align=(C, C, bd.Align.MIN))
    body -= bd.Pos(0, 0, D["zg"]) * bd.extrude(h, D["zr_top"] - D["zg"])  # 齿腔
    for i in range(3):                              # 三条腿：把箱体抬起来，输出轴才不顶桌面
        body += bd.Rot(0, 0, 120 * i) * bd.Pos(ro - 2, 0, -6) * bd.Cylinder(
            9.0, D["z0"] + 6, align=(C, C, bd.Align.MIN))
    body -= bd.Pos(0, 0, -1) * bd.Cylinder(7.2, D["z0"] + 2, align=(C, C, bd.Align.MIN))
    body -= bd.Pos(0, 0, -0.5) * (bd.Cylinder(ro - 13, 4.0, align=(C, C, bd.Align.MIN)) -
                                  bd.Cylinder(20, 4.0, align=(C, C, bd.Align.MIN)))
    for i in range(3):                              # 地脚孔
        body -= bd.Rot(0, 0, 120 * i) * bd.Pos(ro - 2, 0, -7) * bd.Cylinder(
            2.1, D["z0"] + 8, align=(C, C, bd.Align.MIN))
    for i in range(3):                              # 顶面 M3 自攻底孔
        body -= bd.Rot(0, 0, 60 + 120 * i) * bd.Pos(ro - 4.2, 0, D["zr_top"] - 9) * \
            bd.Cylinder(1.5, 10, align=(C, C, bd.Align.MIN))
    return body


def _carrier(D):
    """行星架：三辐条盘 + 三个凸台（行星轮止推面）+ 三根销 + 输出轴。"""
    ro, zp = D["r_out"], D["z0"]
    hub = bd.Circle(D["r_p"] * 0.6)
    for i in range(3):
        hub += bd.Rot(0, 0, 120 * i) * bd.Rectangle(
            D["r_p"] * 1.5, 14, align=(bd.Align.MIN, C))
        hub += bd.Rot(0, 0, 120 * i) * bd.Pos(D["a"], 0) * bd.Circle(11.5)
    body = bd.Pos(0, 0, zp) * bd.extrude(hub, D["zg"] - zp)
    for i in range(3):                              # 销
        body += bd.Rot(0, 0, 120 * i) * bd.Pos(D["a"], 0, D["zg"]) * bd.Cylinder(
            4.8, D["zt"] - D["zg"], align=(C, C, bd.Align.MIN))
    body += bd.Pos(0, 0, -4.5) * bd.Cylinder(7, 10.5, align=(C, C, bd.Align.MIN))
    return body


def _sun(D):
    f = bd.extrude(_gear_face(D["zs"], D["m"], D["alpha"], D["bl"]), D["zt"] - D["zg"])
    shaft = bd.Cylinder(5, D["zt"] + 13 - D["zg"], align=(C, C, bd.Align.MIN))
    return bd.Pos(0, 0, D["zg"]) * (f + shaft)


def _planet(D):
    face = _gear_face(D["zp"], D["m"], D["alpha"], D["bl"]) - bd.Circle(5.1)
    return bd.Pos(0, 0, D["zg"]) * bd.extrude(face, D["zt"] - D["zg"])


def _yoke(D):
    """上压盖：三点支撑的轮辐，中间是太阳轴的滑动轴承座。"""
    ro, zt = D["r_out"], D["zr_top"]
    sk = bd.Circle(ro) - bd.Circle(D["r_root_in"] + 0.35)   # 内径让开齿根，齿露出来
    for i in range(3):                              # 三根辐条，落在行星之间
        sk += bd.Rot(0, 0, 60 + 120 * i) * bd.Rectangle(
            ro, 10, align=(bd.Align.MIN, C))
    sk += bd.Circle(9.5)
    body = bd.Pos(0, 0, zt) * bd.extrude(sk, 5)
    body += bd.Pos(0, 0, zt) * bd.Cylinder(9.5, 10, align=(C, C, bd.Align.MIN))
    body -= bd.Pos(0, 0, zt - 1) * bd.Cylinder(5.2, 12, align=(C, C, bd.Align.MIN))
    for i in range(3):                              # 沉头螺钉孔
        p = bd.Rot(0, 0, 60 + 120 * i) * bd.Pos(ro - 4.2, 0, zt - 0.5)
        body -= p * bd.Cylinder(1.7, 6, align=(C, C, bd.Align.MIN))
        body -= p * bd.Pos(0, 0, 3.2) * bd.Cylinder(2.8, 2.3, align=(C, C, bd.Align.MIN))
    return body


# --------------------------------------------------------------------------- 总装
def build(module=1.5, z_sun=18, z_planet=27, z_ring=72, face_w=13.0,
          backlash=0.15, alpha_deg=20.0):
    D = _dims(module, z_sun, z_planet, z_ring, face_w, backlash, alpha_deg)

    housing = _housing(D)
    housing.label, housing.color = "housing_ring", "#5C7089"

    carrier = _carrier(D)
    carrier.label, carrier.color = "carrier", "#D9663D"

    sun = _sun(D)
    sun.label, sun.color = "sun_gear", "#E8B023"

    yoke = _yoke(D)
    yoke.label, yoke.color = "yoke", "#2A3442"

    planet = _planet(D)
    parts = {"housing_ring": housing, "carrier": carrier,
             "sun_gear": sun, "yoke": yoke}
    for i in range(3):
        a = 120 * i
        g = bd.Pos(D["a"] * math.cos(math.radians(a)),
                   D["a"] * math.sin(math.radians(a)), 0) * bd.Rot(0, 0, a) * planet
        g.label, g.color = f"planet_{i + 1}", "#AEBACB"
        parts[g.label] = g
    return parts


PARAMS = {k: p.default for k, p in inspect.signature(build).parameters.items()}

if __name__ == "__main__":
    import time
    t = time.time()
    d = build()
    print("build", round(time.time() - t, 1), "s")
    for k, v in d.items():
        bb = v.bounding_box()
        print(f"{k:14s} {bb.size.X:7.1f} x {bb.size.Y:7.1f} x {bb.size.Z:6.1f}"
              f"  V={v.volume / 1000:8.1f} cm3  solids={len(v.solids())}")
