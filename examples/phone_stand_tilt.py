"""phone_stand_tilt.py — 可调角度手机支架（双夹板摩擦铰链 + M5 手拧螺杆）

零件：底座 base + 托臂 arm      材料：PLA / PETG
外形：86 × 76 × 108 mm，两件共 161 cm³ / PLA 199 g（底座 70 + 托臂 91）
适配：机身 ≤ 150 × 72 × 13（iPhone 17 带壳可放）
角度：50° ~ 74°（承托面与水平面夹角）连续可调 —— 松螺杆转动、拧紧即锁定

几何逻辑：
  托臂绕水平 X 轴俯仰。轴心 P=(22, 36) 落在托臂下部肉厚中间，两侧各一块跑道形
  夹板（厚 6）从底板升起夹住托臂，M5 螺杆贯穿三者 —— 一颗螺杆既是转轴又是锁紧。

五个要点：
1. 轴心必须靠近挡边。挡边底离轴心 22.9 mm，转 12° 只走 4.8 mm；若把轴放到托臂
   中段（半径 40+），同样转 12° 就把挡边扎进桌面 14 mm。
2. 挡边必须悬在底板前缘之外。托臂最低点 z=22、底板顶面 z=8，只留 14 mm 余量；
   托臂前倾时挡边向前甩，靠"板外"避开底板，不靠底板开槽。
3. 托臂窄 0.8：宽 73.2 塞进两块夹板的 74 净空，单边留 0.4 装配间隙。两者在 X 向
   完全不重叠，所以托臂转到任何角度都不碰底座 —— 这是"零干涉"的来源。
4. 座面内角 A 不能倒圆。R2 圆角正好在手机底角的位置，实测啃进手机 41 mm³；
   保持尖角后 50°/62°/74° 三轮手机干涉全为 0。
5. 摩擦面是托臂两侧面（各 13 cm²）。M5 拧 1 N·m 约 1 kN 正压力，抗扭矩 ~6 N·m，
   而 200 g 手机重心距轴 28 mm 只有 0.055 N·m，余量两个数量级；嫌滑可夹 1 mm 橡胶。

五金：M5 全螺纹螺杆切 95 mm + M5 六角螺母（藏左夹板沉孔）+ 平垫。
打印：底座正放（夹板竖直、圆头朝上，免支撑）；托臂侧躺（把 X 转成 Z，轴孔变竖直
      通孔，斜面最大悬垂 28°，免支撑）。

坐标：X = 宽，Y = 前后（+Y 前），Z = 高（Z=0 为桌面）。
"""

import inspect
import math

import build123d as bd

C = bd.Align.CENTER


# --------------------------------------------------------------------------- 托臂剖面
def _arm_pts(lean, slope, lip_t, lip_h, arm_t, a_y, a_z, z_bot):
    """托臂 YZ 剖面（逆时针）：座面内角 A → 顶端 B → 背顶 Bb → 背底 I → 挡边底 G → 挡边顶 F。"""
    c, s = math.cos(math.radians(lean)), math.sin(math.radians(lean))
    ux, uy = -c, s                       # 沿承托面向上
    vx, vy = s, c                        # 承托面法向，朝前上
    A = (a_y, a_z)
    F = (a_y + lip_t * vx, a_z + lip_t * vy)       # 座面外沿 = 挡边顶
    G = (F[0], z_bot)                              # 挡边底（前立面竖直向下）
    ab = (a_y - arm_t * vx, a_z - arm_t * vy)      # 背面上的 A 对应点
    t = (z_bot - ab[1]) / uy                       # 沿背面向下走到挡边底高度
    I = (ab[0] + t * ux, ab[1] + t * uy)           # 背底
    B = (a_y + slope * ux, a_z + slope * uy)       # 顶端
    Bb = (B[0] - arm_t * vx, B[1] - arm_t * vy)
    return [A, B, Bb, I, G, F]


def _xedges(part, z, tol=0.8):
    """取中心高度落在 z 附近的、平行于 X 的棱。"""
    return [e for e in part.edges().filter_by(bd.Axis.X)
            if abs(e.center().Z - z) < tol]


# --------------------------------------------------------------------------- 底座
def _base(width, depth, cheek_t, ax_y, ax_z, bolt_d, cy=12.0, ch=26.0, cr=22.0):
    plate = bd.Pos(0, 0, 4.0) * bd.Box(width, depth, 8.0)
    base = plate
    for sx in (-1, 1):
        x = sx * (width / 2 - cheek_t / 2)
        rect = bd.Pos(x, cy, 4.0 + ch / 2) * bd.Box(cheek_t, 2 * cr, ch)
        cap = bd.Pos(x, cy, 4.0 + ch) * bd.Rot(0, 90, 0) * bd.Cylinder(cr, cheek_t)
        base = base + rect + cap

    # 螺栓通孔（贯穿两块夹板）
    base = base - bd.Pos(0, ax_y, ax_z) * bd.Rot(0, 90, 0) * \
        bd.Cylinder(bolt_d / 2, width + 6.0)

    # 左夹板外侧 M5 螺母沉孔（六角对边 8.1 → 外接圆 4.68）
    hr = 4.7
    hexpts = [(hr * math.cos(math.radians(30 + 60 * i)),
               hr * math.sin(math.radians(30 + 60 * i))) for i in range(6)]
    base = base - bd.Pos(-width / 2 - 1.0, ax_y, ax_z) * bd.Rot(0, 90, 0) * \
        bd.extrude(bd.Polygon(*hexpts, align=None), 5.5)

    # 底缘倒角
    low = base.edges().group_by(bd.Axis.Z)[0]
    base.label, base.color = "base", "#374151"
    return bd.chamfer(low, 1.0)


# --------------------------------------------------------------------------- 托臂
def _arm(lean, slope, lip_t, lip_h, arm_t, a_y, a_z, z_bot, arm_w, ax_y, ax_z,
         bolt_d, tilt):
    pts = _arm_pts(lean, slope, lip_t, lip_h, arm_t, a_y, a_z, z_bot)
    face = bd.Plane.YZ * bd.Polygon(*pts, align=None)
    arm = bd.Pos(-arm_w / 2, 0, 0) * bd.extrude(face, arm_w)

    c, s = math.cos(math.radians(lean)), math.sin(math.radians(lean))
    z_top = a_z + slope * s
    arm = bd.fillet(_xedges(arm, z_top, 1.2) + _xedges(arm, z_top - arm_t * c, 1.2), 4.0)
    # 座面内角 A 保持尖角：手机底边就坐在这条棱上，倒圆反而会顶到手机
    arm = bd.fillet(_xedges(arm, a_z + lip_t * c, 1.2), 2.0)  # 挡边顶
    arm = bd.fillet(_xedges(arm, z_bot, 1.2), 3.0)        # 挡边底

    arm = arm - bd.Pos(0, ax_y, ax_z) * bd.Rot(0, 90, 0) * bd.Cylinder(bolt_d / 2, arm_w + 6.0)

    if abs(tilt) > 1e-6:
        arm = bd.Pos(0, ax_y, ax_z) * bd.Rot(tilt, 0, 0) * \
            bd.Pos(0, -ax_y, -ax_z) * arm
    arm.label, arm.color = "arm", "#4B5563"
    return arm


# --------------------------------------------------------------------------- 总装
def build(tilt_deg=0.0, lean_deg=62.0, width=86.0, depth=72.0, slope=78.0,
          arm_t=11.0, lip_t=16.0, lip_h=26.0, cheek_t=6.0, bolt_d=5.4,
          z_bot=22.0):
    c, s = math.cos(math.radians(lean_deg)), math.sin(math.radians(lean_deg))
    a_y = 26.0
    a_z = z_bot - lip_t * c + lip_h          # 座面内角：挡边底 + 唇高 - 法向抬升
    ax_y, ax_z = 22.0, a_z - 4.5             # 铰链轴心，落在托臂下部肉厚中间

    base = _base(width, depth, cheek_t, ax_y, ax_z, bolt_d)
    arm = _arm(lean_deg, slope, lip_t, lip_h, arm_t, a_y, a_z, z_bot,
               width - 2 * (cheek_t + 0.4), ax_y, ax_z, bolt_d, tilt_deg)
    return bd.Compound(children=[base, arm])


PARAMS = {k: p.default for k, p in inspect.signature(build).parameters.items()}


if __name__ == "__main__":
    s = build()
    bb = s.bounding_box()
    print("bbox", [round(v, 1) for v in (bb.size.X, bb.size.Y, bb.size.Z)])
    print("volume", round(s.volume / 1000, 1), "cm3",
          "mass PLA", round(s.volume * 1.24 / 1000, 1), "g  solids", len(s.solids()))
    for name, p in (("base", s.children[0]), ("arm", s.children[1])):
        print(f"  {name}: {p.volume / 1000:.1f} cm3  valid={p.is_valid}")
    print("干涉", round((s.children[0] & s.children[1]).volume, 3), "mm3")
