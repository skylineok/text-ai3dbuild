"""gel_blaster.py — XENO-7 脉冲发射器（科幻玩具水弹枪）

整枪：79 × 670 × 229 mm（含甲片与棘刺），PLA，15 件打印件 + 标准件，共 894 cm³ / 1108 g
发射：弹簧活塞气动，Ø7.6 内管打 7.3~7.4 mm 泡发水弹

坐标：+Y = 枪口，Z = 上，X = 右；枪管轴线 Z = 0。
建模路线：机匣（含枪托）用精确 2D 侧影沿 X 拉伸再抽壳 —— 侧影直接决定像不像枪，
比变截面 loft 可控得多；两侧 R8 圆角负责"手能握住"的圆润感。

纵向布局：枪托 -290 ─ 机匣尾 -180 ├ 气缸 -170~-10 ├ 三通 -10~50 ├ 内管 40~355
          握把 -125 / 扳机 -75 / 弹匣 30 / 护罩 130~348

分件（结构件）：shell_upper / shell_lower / shroud / stock / magazine /
      cylinder / piston / nozzle / barrel / trigger
分件（外星装饰层）：carapace_r 右侧背甲（带骨脊四刺）/ carapace_l 左侧双段残甲 /
      vein 发光脉络 / maw 枪口口器
标准件：活塞簧 Ø18×130 线径 1.4、回位拉簧 Ø12×60、M3×16×6、
      Ø26×2.4 O 圈 ×2、Ø14×2 O 圈 ×1。

装饰层设计原则（"外星感"从哪来）：
  1. 不对称。右侧是一整片甲 + 四段棘突 + 四根刺，左侧只有两段错位残甲 —— 生物不是
     镜像的。人眼对"本该对称却不对称"极其敏感，这一条贡献了大部分异形感。
  2. 甲片必须贴合曲面。用"壳体外形外扩 0.35 / 外扩 3.15 相减"得到等壁厚壳层，
     再用侧影去切 —— 甲片自动长成曲的，不需要曲面建模；侧影超出壳体的部分
     自然没有材料，所以轮廓可以随意画。
  3. 边缘要"长坏的"。甲片下缘做成锯齿分节（每 26 mm 一个齿，齿深 16 mm），
     再加 6 道横向体节肋，读起来像节肢动物的背板而不是冲压件。
  4. 发光靠"脉络"不靠"灯"。一条主脉带三处上挑分叉嵌在甲片里，比均匀排布的
     灯孔更像活体组织；能量窗的 4 个孔开在甲片上，光从孔里透出来。

三个踩过的坑：
  · 骨脊不能做通长。最早是一根 264 mm 的连续骨脊，结果把整片甲压成一条、
    体节肋全被盖住，看起来像"加了个提手"。改成四段 46~60 mm 的短棘后才露形。
  · 3D fillet 会崩。对"R8 圆角 + 外扩 0.35"的实体调 `bd.fillet` 直接 SIGSEGV
    （exit 139），所以 `_outer()` 改走 2D：侧影内缩 8 再外扩 8+t。
  · 侧影绕向决定拉伸方向。顺时针给点时 Polygon 面法向朝 -X，`Pos(x0)` 会把
    拉伸体甩到负方向（实测落在 [-17, 11.5] 而不是 [11.5, 40]），必须反转点序。

用法（默认密度 2700 是铝，本件材料是 PLA，务必给 --density）：
  t2c.py build gel_blaster.py --out out/ --tolerance 0.25 --angle 0.2 --density 1240
  t2c.py build gel_blaster.py --out out/ --set part=shroud      # 只出一件
"""

import math

import build123d as bd

# ------------------------------------------------------------------ 主尺寸
WALL = 2.4
BW = 62.0                      # 机匣宽
Z_SPLIT = 18.0                 # 上下壳分界

# 侧影（YZ，逆时针）：下边从枪托后端到机匣前端，再沿上边回来
SIDE = [
    (-226.0, -44.0), (-176.0, -48.0), (-110.0, -50.0), (-40.0, -52.0),
    (100.0, -50.0), (130.0, -46.0),
    (130.0, 30.0), (98.0, 48.0), (-158.0, 48.0), (-186.0, 44.0), (-226.0, 30.0),
]

CYL_Y0, CYL_Y1 = -170.0, -10.0
CYL_ID, CYL_OD = 22.0, 30.0
PST_LEN = 90.0
BAR_Y0, BAR_Y1 = 40.0, 355.0
BAR_ID, BAR_OD = 7.6, 9.6
MAG_Y = 30.0
GRIP_Y = -125.0

C_UP, C_LOW = "#2E1C4D", "#180F26"
C_SHROUD, C_MAG = "#3E2A63", "#5B21B6"
C_METAL, C_BARREL = "#9CA3AF", "#6B7280"
C_ACCENT = "#22D3EE"
C_CARA = "#55427E"
C_VEIN, C_MAW = "#5EEAD4", "#8A7C64"

CAR_T, CAR_GAP = 2.8, 0.35        # 甲片厚 / 与壳的装配间隙
X_CARA = 11.5                     # 甲片内侧边界（让开顶脊 ±9）


# ------------------------------------------------------------------ 机匣毛坯
def _side_face():
    return bd.Plane.YZ * bd.Polygon(*SIDE, align=None)


def _body():
    """侧影拉伸 + 双侧 R8 圆角，用 2D 内缩轮廓做等壁厚抽壳。

    不用 bd.offset(solid, -wall, openings=...)：在这种"多边形 + 大圆角"体上
    openings 模式只会偏置开口那一侧，返回的仍是实心块（实测 2280 vs 316 cm³）。
    """
    f = _side_face()
    s = bd.Pos(-BW / 2, 0, 0) * bd.extrude(f, BW)
    s = bd.fillet(s.edges().filter_by(bd.Axis.X), 8.0)

    f2 = bd.offset(f, -WALL)
    inner = bd.Pos(-(BW / 2 - WALL), 0, 0) * bd.extrude(f2, BW - 2 * WALL)
    inner = bd.fillet(inner.edges().filter_by(bd.Axis.X), 8.0 - WALL)
    s = s - inner
    # 前端通孔：护罩从 130 处插入
    return s - bd.Pos(0, 130, 0) * bd.Rot(90, 0, 0) * bd.Cylinder(28.0, 40)


def _half(z0, z1):
    return bd.Pos(0, 0, (z0 + z1) / 2) * bd.Box(400, 700, z1 - z0)


def _zsec(z, y, w, d, r=None):
    pl = bd.Plane(origin=(0, y, z), x_dir=(1, 0, 0), z_dir=(0, 0, 1))
    return pl * bd.RectangleRounded(w, d, r if r else min(w, d) * 0.22)


# ------------------------------------------------------------------ 上壳
def shell_upper():
    s = _body() & _half(Z_SPLIT, 300)
    # 能量脊：贴着机匣顶面
    ridge = bd.loft([_sec_r(-176, 20.0, 9.0, 44.0, 3.0),
                     _sec_r(-110, 22.0, 14.0, 50.0, 3.0),
                     _sec_r(-30, 18.0, 15.0, 53.0, 3.0),
                     _sec_r(40, 14.0, 11.0, 50.0, 3.0),
                     _sec_r(96, 10.0, 8.0, 44.0, 2.5)])
    s = s + ridge
    # 三片脊刺（后掠）
    for y, h in ((-148.0, 13.0), (-106.0, 17.0), (-64.0, 11.0)):
        fin = bd.Box(4.0, 24.0, h, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
        fin = bd.fillet(fin.edges(), 1.8)
        s = s + bd.Pos(0, y, 48) * bd.Rot(-28, 0, 0) * fin

    # 侧面能量窗
    for sx in (-1, 1):
        for y in (-118.0, -86.0, -54.0, -22.0):
            s = s - bd.Pos(sx * 30, y, 30) * bd.Rot(0, 90, 0) * bd.Cylinder(5.0, 16)
    s.label, s.color = "shell_upper", C_UP
    return s


def _sec_r(y, w, h, cz, r):
    pl = bd.Plane(origin=(0, y, cz), x_dir=(1, 0, 0), z_dir=(0, -1, 0))
    return pl * bd.RectangleRounded(w, h, r)


# ------------------------------------------------------------------ 下壳
def shell_lower():
    s = _body() & _half(-300, Z_SPLIT)

    g_out = bd.loft([_zsec(-18, GRIP_Y, 34.0, 50.0),
                     _zsec(-60, GRIP_Y - 15, 32.0, 54.0),
                     _zsec(-100, GRIP_Y - 27, 29.0, 48.0),
                     _zsec(-128, GRIP_Y - 35, 25.0, 42.0)])
    g_in = bd.loft([_zsec(-30, GRIP_Y, 28.0, 44.0),
                    _zsec(-66, GRIP_Y - 15, 26.0, 48.0),
                    _zsec(-100, GRIP_Y - 27, 23.0, 42.0),
                    _zsec(-146, GRIP_Y - 35, 18.0, 34.0)])
    s = s + bd.Pos(0, 0, -4) * (g_out - g_in)

    # 扳机护圈
    u = [(-108, -20), (-46, -20), (-46, -84), (-58, -84),
         (-58, -38), (-96, -38), (-96, -84), (-108, -84)]
    ring = bd.Plane.YZ * bd.Polygon(*u, align=None)
    s = s + bd.Pos(-6.5, 0, 0) * bd.extrude(ring, 13)

    s = s - bd.Pos(0, MAG_Y, -16) * bd.Box(44, 54, 110)     # 弹匣井
    s = s - bd.Pos(0, -75, -24) * bd.Box(12, 28, 56)        # 扳机槽
    s.label, s.color = "shell_lower", C_LOW
    return s


# ------------------------------------------------------------------ 前护罩
def shroud():
    """一个回转体（剖面含接圈与三道散热凸环）+ 两个内管座 + 枪口切三缝。

    整段用 revolve 一次成型，避免多个环 union 时的相切退化面 —— 实测把
    collar/fin/hub 逐个 union 会让某个面三角化返回 None，导不出网格。
    """
    R, r = 27.0, 24.2
    prof = [(r, 118.0), (R, 118.0), (R, 130.0), (R + 4.5, 134.0),
            (R + 4.5, 148.0), (R, 152.0),
            (R, 172.0), (R + 3.5, 174.0), (R + 3.5, 182.0), (R, 184.0),
            (R, 214.0), (R + 3.5, 216.0), (R + 3.5, 224.0), (R, 226.0),
            (R, 254.0), (R + 3.5, 256.0), (R + 3.5, 264.0), (R, 266.0),
            (R, 344.0), (r, 344.0)]
    face = bd.Plane.XY * bd.Polygon(*prof, align=None)
    body = bd.revolve(face, bd.Axis.Y)

    for y in (172.0, 300.0):
        hub = bd.Pos(0, y, 0) * bd.Rot(90, 0, 0) * bd.Cylinder(r + 1.2, 7.0)
        hub = hub - bd.Pos(0, y, 0) * bd.Rot(90, 0, 0) * bd.Cylinder(4.9, 10)
        body = body + hub

    # 枪口三瓣：切三条径向缝
    for k in range(3):
        cut = bd.Pos(0, 275, 0) * bd.Box(7.0, 60.0, 90.0)
        body = body - bd.Rot(0, 120 * k, 0) * cut

    # 三片不对称侧鳍：把圆管从"管子"变成"生物附肢"
    for yy, ang, ln, wd, tk in ((172.0, 24.0, 24.0, 84.0, 7.0),
                                (236.0, 44.0, 17.0, 66.0, 6.0),
                                (298.0, -38.0, 14.0, 50.0, 5.0)):
        body = body + _wing(yy, ang, ln, wd, tk)
    body.label, body.color = "shroud", C_SHROUD
    return body


def _wing(yy, ang, ln, wd, tk, r0=27.0):
    """从半径 r0 处径向长出的薄鳍，根部扎进壁 2 mm，往尖端收窄。"""
    secs = []
    for u, s in ((0.0, 1.0), (0.62, 0.72), (1.0, 0.22)):
        pl = bd.Plane(origin=(r0 - 2.0 + ln * u, yy, 0),
                      x_dir=(0, 1, 0), z_dir=(1, 0, 0))
        secs.append(pl * bd.Rectangle(wd * s, tk * s))
    return bd.Rot(0, ang, 0) * bd.loft(secs)


# ------------------------------------------------------------------ 枪托
def stock():
    """独立框托：侧影拉伸成跑道框，前端插入机匣尾，后端加抵肩板。"""
    p = [(-226.0, 30.0), (-300.0, 26.0), (-304.0, 22.0), (-304.0, -26.0),
         (-300.0, -30.0), (-226.0, -40.0)]
    f = bd.Plane.YZ * bd.Polygon(*p, align=None)
    s = bd.Pos(-15.0, 0, 0) * bd.extrude(f, 30.0)
    s = bd.fillet(s.edges().filter_by(bd.Axis.X), 7.0)
    # 镂空
    hole = bd.Plane.YZ * bd.Polygon(*[(-238.0, 24.0), (-292.0, 18.0), (-292.0, -20.0),
                                      (-238.0, -32.0)], align=None)
    inner = bd.Pos(-16.0, 0, 0) * bd.extrude(hole, 32.0)
    inner = bd.fillet(inner.edges().filter_by(bd.Axis.X), 5.0)
    s = s - inner
    pad = bd.Box(36.5, 11, 62, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.CENTER))
    pad = bd.fillet(pad.edges(), 5.0)
    s = s + bd.Pos(0, -306, -2) * pad
    s.label, s.color = "stock", C_UP
    return s


# ------------------------------------------------------------------ 弹匣
def magazine():
    m = bd.loft([_zsec(-14, MAG_Y, 38.0, 26.0, 5.0),
                 _zsec(-66, MAG_Y + 5, 36.0, 25.0, 5.0),
                 _zsec(-126, MAG_Y + 10, 33.0, 24.0, 5.0)])
    inner = bd.loft([_zsec(-18, MAG_Y, 30.0, 18.0, 4.0),
                     _zsec(-66, MAG_Y + 5, 28.0, 17.0, 4.0),
                     _zsec(-138, MAG_Y + 10, 25.0, 16.0, 4.0)])
    m = m - inner
    ch = bd.Box(8.4, 14.0, 140, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MAX))
    ch = bd.Pos(0, MAG_Y + 6, -16) * bd.Rot(-5, 0, 0) * ch
    m = m - ch
    for sx in (-1, 1):
        m = m - bd.Pos(sx * 18, MAG_Y + 6, -98) * bd.Box(10, 14, 56)
    base = bd.Box(40, 28, 10, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    base = bd.fillet(base.edges().group_by(bd.Axis.Z)[-1], 3.0)
    m = m + bd.Pos(0, MAG_Y + 10, -132) * bd.Rot(-5, 0, 0) * base
    for sx, dy in ((0.0, 0.0), (-13.0, 5.0), (13.0, 5.0)):   # 底端孢子瘤
        m = m + bd.Pos(sx, MAG_Y + 10 + dy, -134) * bd.Sphere(5.0)
    m.label, m.color = "magazine", C_MAG
    return m


# ------------------------------------------------------------------ 内构
def cylinder():
    mid = (CYL_Y0 + CYL_Y1) / 2
    L = CYL_Y1 - CYL_Y0
    c = bd.Pos(0, mid, 0) * bd.Rot(90, 0, 0) * bd.Cylinder(CYL_OD / 2, L)
    c = c - bd.Pos(0, mid, 0) * bd.Rot(90, 0, 0) * bd.Cylinder(CYL_ID / 2, L + 4)
    nose = bd.Pos(0, CYL_Y1 - 7, 0) * bd.Rot(90, 0, 0) * bd.Cylinder(CYL_OD / 2, 14)
    nose = nose - bd.Pos(0, CYL_Y1 - 7, 0) * bd.Rot(90, 0, 0) * bd.Cylinder(7.2, 18)
    c = c + nose
    # 拉机柄滑槽：只开在活塞后方，活塞前冲时被活塞本体堵住，不影响气密
    c = c - bd.Pos(0, -121, 18) * bd.Box(14, 98, 36)
    c.label, c.color = "cylinder", C_METAL
    return c


def piston():
    c0 = CYL_Y1 - PST_LEN - 1.0          # 活塞前位中心，前冲行程 70
    p = bd.Pos(0, c0, 0) * bd.Rot(90, 0, 0) * bd.Cylinder(CYL_ID / 2 - 0.5, PST_LEN)
    p = p - bd.Pos(0, c0 + 8, 0) * bd.Rot(90, 0, 0) * bd.Cylinder(CYL_ID / 2 - 3.0, PST_LEN - 14)
    p = p + bd.Pos(0, c0 - PST_LEN / 2 - 3, 0) * bd.Rot(90, 0, 0) * bd.Cylinder(9.0, 12)
    p = p - bd.Pos(0, c0 - PST_LEN / 2 + 1, 0) * bd.Rot(90, 0, 0) * bd.Cylinder(6.5, 16)
    handle = bd.Box(13, 22, 40, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
    handle = bd.fillet(handle.edges(), 4.0)
    p = p + bd.Pos(0, c0 - 26, 0) * handle
    p.label, p.color = "piston", C_METAL
    return p


def nozzle():
    n = bd.Pos(0, 20, 0) * bd.Rot(90, 0, 0) * bd.Cylinder(7.0, 32)
    n = n + bd.Pos(0, 42, 0) * bd.Rot(90, 0, 0) * bd.Cylinder(7.0, 16)
    n = n - bd.Pos(0, 22, 0) * bd.Rot(90, 0, 0) * bd.Cylinder(3.9, 60)
    n = n - bd.Pos(0, 44, 0) * bd.Rot(90, 0, 0) * bd.Cylinder(4.9, 26)
    n.label, n.color = "nozzle", C_ACCENT
    return n


def barrel():
    mid = (BAR_Y0 + BAR_Y1) / 2
    L = BAR_Y1 - BAR_Y0
    b = bd.Pos(0, mid, 0) * bd.Rot(90, 0, 0) * bd.Cylinder(BAR_OD / 2, L)
    b = b - bd.Pos(0, mid, 0) * bd.Rot(90, 0, 0) * bd.Cylinder(BAR_ID / 2, L + 4)
    b.label, b.color = "barrel", C_BARREL
    return b


def trigger():
    t = bd.Box(9, 15, 42, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MAX))
    t = bd.fillet(t.edges().group_by(bd.Axis.Z)[0], 4.0)
    t = bd.Pos(0, -75, -32) * bd.Rot(-10, 0, 0) * t
    t = t + bd.Pos(0, -78, -30) * bd.Box(9, 11, 22)
    t.label, t.color = "trigger", C_ACCENT
    return t


# ------------------------------------------------------------------ 外星装饰层
_CACHE = {}


def _outer(t):
    """壳体外形外扩 t 后的实体，用来做等壁厚甲片。

    不能在 3D 上 fillet：`bd.fillet` 对"R8 圆角 + 外扩 0.35"的实体直接段错误
    （SIGSEGV）。改走 2D：侧影先内缩 8 再外扩 8+t，凸角自然变成 R(8+t) 圆弧，
    与 `_body()` 里 3D fillet 8.0 的形状在平面处平行、在角处略大 —— 只大不小，
    间隙单调不减。
    """
    if t in _CACHE:
        return _CACHE[t]
    f = bd.offset(bd.offset(_side_face(), -8.0), 8.0 + t)
    s = bd.Pos(-(BW / 2 + t), 0, 0) * bd.extrude(f, BW + 2 * t)
    _CACHE[t] = s
    return s


# 右侧大背甲：上缘画到 z=56（超出壳体，自动被裁掉），下缘每 26 mm 一个齿
CAR_R = [(-214.0, 56.0), (108.0, 56.0), (108.0, 21.0), (82.0, 37.0),
         (56.0, 21.0), (30.0, 37.0), (4.0, 21.0), (-22.0, 37.0),
         (-48.0, 21.0), (-74.0, 37.0), (-100.0, 21.0), (-126.0, 37.0),
         (-152.0, 21.0), (-178.0, 37.0), (-214.0, 21.0)]

# 左侧残甲：两段，中间断 20 mm 露出裸壳，低点也不同 —— 故意"长坏的"
CAR_L1 = [(-206.0, 56.0), (-124.0, 56.0), (-124.0, 21.0), (-150.0, 34.0),
          (-178.0, 21.0), (-206.0, 32.0)]
CAR_L2 = [(-112.0, 56.0), (-28.0, 56.0), (-28.0, 25.0), (-56.0, 19.0),
          (-84.0, 27.0), (-112.0, 19.0)]


def _carapace(prof, x0, x1, holes=()):
    layer = _outer(CAR_GAP + CAR_T) - _outer(CAR_GAP)
    # 侧影按顺时针给点，Polygon 的面法向就朝 -X，extrude 会朝反方向长；
    # 这里统一反转成逆时针，让拉伸沿 +X、Pos(x0) 就落在 [x0, x1]。
    clip = bd.Plane.YZ * bd.Polygon(*prof[::-1], align=None)
    clip = bd.Pos(x0, 0, 0) * bd.extrude(clip, x1 - x0)
    c = layer & clip
    for sx, y in holes:                        # 让开能量窗，光从甲片孔里透出来
        c = c - bd.Pos(sx * 33.0, y, 30) * bd.Rot(0, 90, 0) * bd.Cylinder(5.6, 9)
    return c


def _tooth(ang, ln, wd, y0, r0):
    t = bd.Box(ln, 9.0, wd)
    t = bd.fillet(t.edges().filter_by(bd.Axis.Z), 0.9)
    t = bd.Pos(-(r0 + 1.0 - ln / 2), 0, 0) * t     # 齿根扎进壁 1 mm
    t = bd.Rot(0, ang, 0) * t
    return bd.Pos(0, y0, 0) * t


def _rib(yc, w=7.0, h=1.9):
    """甲片上的横向体节肋。X 从 11.8 起：低于 11 会撞进顶脊（脊宽 ±11）。

    同时只铺顶面不到侧面，让开那条发光脉络。
    """
    layer = _outer(CAR_GAP + CAR_T + h) - _outer(CAR_GAP + CAR_T - 0.5)
    clip = bd.Pos(20.9, yc, 40.0) * bd.Box(18.2, w, 80.0)
    return layer & clip


def carapace_r():
    c = _carapace(CAR_R, X_CARA, 40.0,
                  [(1, y) for y in (-118.0, -86.0, -54.0, -22.0)])
    c = c - _vein(5.6, 2.6, 33.95)                 # 脉络槽
    c = c + _ridge()                               # 骨脊与四刺长在同一片甲上
    for yc in (-180.0, -140.0, -100.0, -38.0, 10.0, 70.0):   # 体节肋
        c = c + _rib(yc)
    c.label, c.color = "carapace_r", C_CARA
    return c


def carapace_l():
    c = _carapace(CAR_L1, -40.0, -X_CARA)
    c = _carapace(CAR_L2, -40.0, -X_CARA,
                  [(-1, y) for y in (-118.0, -86.0, -54.0)]) + c
    c.label, c.color = "carapace_l", C_CARA
    return c


# 发光脉络：一条主脉 + 三处上挑分叉，折点用圆盘过渡
VEIN_SEGS = [((-186.0, 28.0), (-120.0, 31.0)), ((-120.0, 31.0), (-116.0, 38.0)),
             ((-120.0, 31.0), (-46.0, 27.0)), ((-46.0, 27.0), (-40.0, 38.0)),
             ((-46.0, 27.0), (24.0, 32.0)), ((24.0, 32.0), (32.0, 38.0)),
             ((24.0, 32.0), (74.0, 29.0))]


def _vein(w, d, xc):
    out, pts = None, set()
    for (y0, z0), (y1, z1) in VEIN_SEGS:
        dy, dz = y1 - y0, z1 - z0
        ang = math.degrees(math.atan2(dz, dy))
        s = bd.Plane.YZ * bd.SlotOverall(math.hypot(dy, dz), w)
        s = bd.Pos(xc - d / 2, (y0 + y1) / 2, (z0 + z1) / 2) * bd.Rot(ang, 0, 0) * bd.extrude(s, d)
        out = s if out is None else out + s
        pts |= {(y0, z0), (y1, z1)}
    for y, z in pts:
        out = out + bd.Pos(xc, y, z) * bd.Rot(0, 90, 0) * bd.Cylinder(w / 2, d)
    return out


def vein():
    v = _vein(4.6, 2.0, 33.85)                     # 印在甲片槽里，露出 0.9
    v.label, v.color = "vein", C_VEIN
    return v


def _fin(y, z0, h, lean, xc, w0, d0, sway=0.0):
    """一根后掠刺。sway 让刺尖向侧面偏，四根错开才不会像梳子。"""
    secs = []
    for u, s in ((0.0, 1.0), (0.52, 0.58), (1.0, 0.15)):
        pl = bd.Plane(origin=(xc + sway * h * u, y + lean * h * u, z0 + h * u),
                      x_dir=(1, 0, 0), z_dir=(0, 0, 1))
        secs.append(pl * bd.Rectangle(w0 * s, d0 * s))
    return bd.loft(secs)


def _ridge():
    """四个分节的棘突 + 四根后掠刺。

    早期做的是一根 264 mm 通长骨脊，结果把整片甲压成一条，甲片和体节肋全被盖住。
    改成四段短棘（各 46~60 mm）后，甲片的锯齿边和肋才露得出来。
    """
    spikes = ((-168.0, 31.0, -0.62, 0.20, 52.0), (-96.0, 22.0, -0.24, -0.16, 58.0),
              (-14.0, 36.0, -0.55, 0.26, 44.0), (62.0, 19.0, -0.30, -0.10, 50.0))
    s = None
    for y, h, lean, sway, ln in spikes:
        boss = bd.Pos(19.0, y, 52.4) * bd.Box(11.0, ln, 4.2)
        boss = bd.fillet(boss.edges().filter_by(bd.Axis.X), 2.0)
        s = boss if s is None else s + boss
        s = s + _fin(y, 54.0, h, lean, 19.0, 11.0, 8.5, sway)
    return s


def maw():
    """套在护罩前端的口器环：环口伸四根不等长内勾齿，看进去像咽喉。"""
    R0, r0, y0 = 31.0, 27.3, 342.0
    m = bd.Pos(0, y0, 0) * bd.Rot(90, 0, 0) * bd.Cylinder(R0, 34)
    m = m - bd.Pos(0, y0, 0) * bd.Rot(90, 0, 0) * bd.Cylinder(r0, 40)
    for ang, ln, wd in ((18.0, 15.0, 5.0), (104.0, 21.0, 6.0),
                        (198.0, 12.0, 4.5), (287.0, 18.0, 5.5)):
        m = m + _tooth(ang, ln, wd, 353.0, r0)     # 全在护罩前端之外
    m.label, m.color = "maw", C_MAW
    return m


# ------------------------------------------------------------------ 能量片
def energy_core():
    """八个发光片，嵌进上壳两侧的能量窗，从外面看是亮着的窗口。"""
    chips = None
    for sx in (-1, 1):
        for y in (-118.0, -86.0, -54.0, -22.0):
            c = bd.Pos(sx * 29.6, y, 30) * bd.Rot(0, 90, 0) * bd.Cylinder(4.9, 3.0)
            chips = c if chips is None else chips + c
    chips.label, chips.color = "energy_core", C_ACCENT
    return chips


# ------------------------------------------------------------------ 装配
PARTS = ("shell_upper", "shell_lower", "shroud", "stock", "magazine",
         "cylinder", "piston", "nozzle", "barrel", "trigger", "energy_core",
         "carapace_r", "carapace_l", "vein", "maw")
PARAMS = {"part": "all"}


def build(part="all"):
    makers = {"shell_upper": shell_upper, "shell_lower": shell_lower,
              "shroud": shroud, "stock": stock, "magazine": magazine,
              "cylinder": cylinder, "piston": piston, "nozzle": nozzle,
              "barrel": barrel, "trigger": trigger, "energy_core": energy_core,
              "carapace_r": carapace_r, "carapace_l": carapace_l,
              "vein": vein, "maw": maw}
    if part == "all":
        return {k: makers[k]() for k in PARTS}
    return makers[part]()


if __name__ == "__main__":
    tot = 0.0
    for k in PARTS:
        p = build(k)
        bb = p.bounding_box()
        tot += p.volume
        print(f"{k:12} {bb.size.X:6.1f} × {bb.size.Y:6.1f} × {bb.size.Z:6.1f}  "
              f"{p.volume / 1000:7.1f} cm³")
    print(f"{'合计':12} {tot / 1000:.1f} cm³  PLA {tot * 1.24 / 1000:.0f} g")
