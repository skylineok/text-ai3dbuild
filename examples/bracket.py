"""bracket.py — 最小板件：BuildPart 构建器模式、R 角、孔阵列（孔必须 SUBTRACT）
安装底板 80×50×6，四角 Ø5.0 通孔（M5 clearance，内缩 12），外角圆角 R4。"""
import build123d as bd

PARAMS = {"length": 80.0, "width": 50.0, "thickness": 6.0,
          "hole_d": 5.0, "hole_inset": 12.0, "corner_r": 4.0}


def build(length=80.0, width=50.0, thickness=6.0, hole_d=5.0,
          hole_inset=12.0, corner_r=4.0):
    with bd.BuildPart() as part:
        with bd.BuildSketch(bd.Plane.XY):
            bd.Rectangle(length, width)
            with bd.Locations((length / 2 - hole_inset, width / 2 - hole_inset),
                              (length / 2 - hole_inset, -width / 2 + hole_inset),
                              (-length / 2 + hole_inset, width / 2 - hole_inset),
                              (-length / 2 + hole_inset, -width / 2 + hole_inset)):
                bd.Circle(hole_d / 2, mode=bd.Mode.SUBTRACT)   # 不写 SUBTRACT 只是叠了个圆
        bd.extrude(amount=thickness)
        # R 角：只选 4 条竖直边（纪律 1：先选择、后倒角，孔壁是圆弧已被过滤）
        vertical = part.edges().filter_by(bd.Axis.Z)
        bd.fillet(vertical, radius=corner_r)
    body = part.part
    body.label = "bracket"
    body.color = "#4F46E5"
    return body


if __name__ == "__main__":
    print(build().volume)
