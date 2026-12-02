"""phone_case.py — 手机护套（单件薄壁壳）：内腔 + 前唇倒扣 + 六向开孔

演示四件在别处不好凑齐的事：
1. 抽壳不靠 bd.offset，而是「外形实体 − 内腔（切到唇下沿）− 收窄的唇口」——
   这样才有向内包住屏幕边缘的前唇，且布尔顺序不会把唇切掉。
2. 开孔分布在六个方向（背面 2、左右 5 个键槽、底部接口 + 12 个音孔），
   每个方向都是一把独立刀具，坐标从「机身中心」推，不写死绝对位置。
3. 打印姿态反过来决定设计：凸起护镜圈会让整块背板悬空，平放必塌，所以
   bezel_h 默认 0；要更高防护时 --set bezel_h=0.9 并自行加支撑。
4. 默认参数是 iPhone 17（Apple 官方 149.6 × 71.5 × 7.95，四角 R12 为估值）。
   换机型只改 device_w / device_l / device_t，再按新机挪 cam_* 与键位。

坐标：X = 宽，Y = 长，Z = 厚；背面 z=0，正面开口朝 +Z。
"""
import build123d as bd

# 侧键开槽：(侧, 中心 Y, 沿 Y 槽长)。Y 以机身中心为 0，向上为正
BUTTONS = [
    ("left", 56.0, 9.0),     # 操作按钮 Action Button
    ("left", 38.0, 11.0),    # 音量 +
    ("left", 24.0, 11.0),    # 音量 -
    ("right", 38.0, 16.0),   # 电源键
    ("right", -22.0, 9.0),   # 相机控制键
]

PARAMS = {
    "device_w": 71.5, "device_l": 149.6, "device_t": 7.95, "device_r": 12.0,
    "clr": 0.35, "wall": 1.5, "back": 1.5,
    "inner_depth": 8.15, "lip_z": 0.65, "lip_ov": 0.7,
    "cam_w": 26.0, "cam_l": 38.0, "cam_cx": -15.0, "cam_cy": 50.0,
    "bezel_w": 0.9, "bezel_h": 0.0,   # 凸起护镜圈：>0 时背板悬空，需支撑，默认平背
    "flash_d": 10.0, "flash_cx": 8.0, "flash_cy": 57.0,
    "btn_slot_h": 3.2, "port_w": 9.6, "port_h": 3.4,
}


def build(device_w=71.5, device_l=149.6, device_t=7.95, device_r=12.0,
          clr=0.35, wall=1.5, back=1.5,
          inner_depth=8.15, lip_z=0.65, lip_ov=0.7,
          cam_w=26.0, cam_l=38.0, cam_cx=-15.0, cam_cy=50.0,
          bezel_w=0.9, bezel_h=0.0,
          flash_d=10.0, flash_cx=8.0, flash_cy=57.0,
          btn_slot_h=3.2, port_w=9.6, port_h=3.4):
    # —— 派生尺寸 ——
    inner_w = device_w + 2 * clr
    inner_l = device_l + 2 * clr
    outer_w = inner_w + 2 * wall
    outer_l = inner_l + 2 * wall
    inner_r = device_r + clr
    outer_r = inner_r + wall
    body_h = back + inner_depth + lip_z            # 背面 z=0 到壳口
    mid_z = back + device_t / 2                    # 侧键/接口的厚度中心

    # —— 外形：圆角矩形拉伸 ——
    body = bd.extrude(bd.RectangleRounded(outer_w, outer_l, outer_r), body_h)

    # —— 主腔：背板以上、到前唇下沿为止 ——
    body -= bd.extrude(
        bd.Pos(0, 0, back) * bd.RectangleRounded(inner_w, inner_l, inner_r),
        inner_depth)

    # —— 前唇：开口收窄 2×lip_ov，留下向内包住屏幕边缘的一圈台阶 ——
    lip_w = inner_w - 2 * lip_ov
    lip_l = inner_l - 2 * lip_ov
    lip_r = max(inner_r - lip_ov, 1.0)
    body -= bd.extrude(
        bd.Pos(0, 0, back + inner_depth) * bd.RectangleRounded(lip_w, lip_l, lip_r),
        lip_z + 1.0)

    # —— 相机凸台：背面外凸的一圈保护围边（镜片不着地） ——
    if bezel_h > 0 and bezel_w > 0:
        body += bd.extrude(
            bd.Pos(cam_cx, cam_cy, -bezel_h) *
            bd.RectangleRounded(cam_w + 2 * bezel_w, cam_l + 2 * bezel_w,
                                cam_w / 2 - 0.4 + bezel_w),
            bezel_h)

    # —— 相机窗 / 闪光灯孔：贯穿背板与凸台 ——
    cut_h = bezel_h + back + 2.0
    body -= bd.extrude(
        bd.Pos(cam_cx, cam_cy, -bezel_h - 1.0) *
        bd.RectangleRounded(cam_w, cam_l, cam_w / 2 - 0.4),
        cut_h)
    body -= bd.extrude(
        bd.Pos(flash_cx, flash_cy, -bezel_h - 1.0) * bd.Circle(flash_d / 2),
        cut_h)

    # —— 侧键槽：从外表面切穿侧壁 ——
    for side, y, length in BUTTONS:
        x = (outer_w / 2 if side == "right" else -outer_w / 2)
        body -= bd.Pos(x, y, mid_z) * bd.Box(4 * wall, length, btn_slot_h)

    # —— 底部：USB-C 口 + 两侧扬声器/麦克风孔 ——
    # Rot(90,0,0) 把 +Z 拉伸转成 -Y，所以刀口从 y0 往 -Y 长
    reach = wall + 1.5
    y0 = -outer_l / 2 + wall + 0.5
    body -= bd.Pos(0, y0, mid_z) * bd.Rot(90, 0, 0) * bd.extrude(
        bd.RectangleRounded(port_w, port_h, 1.2), reach)
    for i in range(6):
        x = 8.5 + 3.0 * i
        for s in (-1, 1):
            body -= bd.Pos(s * x, y0, mid_z) * bd.Rot(90, 0, 0) * \
                bd.Cylinder(0.65, reach, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))

    # —— 壳口外侧倒圆，握持不割手 ——
    top_edges = body.edges().filter_by_position(bd.Axis.Z, body_h - 0.02, body_h + 0.02)
    body = bd.fillet(top_edges, 0.5)

    # 整体上移，让相机凸台落在 z=0（打印时凸台贴床，背面朝下）
    body = bd.Pos(0, 0, bezel_h) * body
    body.label = "iPhone17_case"
    body.color = "#374151"
    return body


if __name__ == "__main__":
    p = build()
    bb = p.bounding_box()
    print("bbox", bb.size, "volume", round(p.volume, 1), "solids", len(p.solids()))
