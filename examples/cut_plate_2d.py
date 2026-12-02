"""cut_plate_2d.py — 纯 2D 轮廓 → --formats dxf 切割图
激光切割垫板：圆角矩形 120×80，四角 M5 孔，中央 Ø40 大孔，一条折弯辅助线。
运行：t2c.py build examples/cut_plate_2d.py --formats dxf --out out"""
import build123d as bd

PARAMS = {"length": 120.0, "width": 80.0, "corner_r": 6.0,
          "hole_d": 5.0, "hole_inset": 8.0, "center_d": 40.0}


def build(length=120.0, width=80.0, corner_r=6.0, hole_d=5.0,
          hole_inset=8.0, center_d=40.0):
    with bd.BuildSketch(bd.Plane.XY) as sk:
        bd.RectangleRounded(length, width, corner_r)
        with bd.Locations((length / 2 - hole_inset, width / 2 - hole_inset),
                          (length / 2 - hole_inset, -width / 2 + hole_inset),
                          (-length / 2 + hole_inset, width / 2 - hole_inset),
                          (-length / 2 + hole_inset, -width / 2 + hole_inset)):
            bd.Circle(hole_d / 2, mode=bd.Mode.SUBTRACT)
        bd.Circle(center_d / 2, mode=bd.Mode.SUBTRACT)
    sketch = sk.sketch
    sketch.label = "cut_plate"
    return sketch


if __name__ == "__main__":
    s = build()
    print("edges:", len(s.edges()))
