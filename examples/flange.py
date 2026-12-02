"""flange.py — 回转体：半剖轮廓 → revolve、螺栓孔阵列
法兰盘：Ø120 外径、Ø30 中心孔、厚 10，凸台 Ø60 高 8，6×Ø9 螺栓孔（M8）。

0.13 坑（详见 references/build123d-cookbook.md）：BuildSketch 里 BuildLine 的
pending 边首边可能被翻转方向，Wire.combine 判不开线，make_face 直接报
「Face can only be created with closed wires」。解法：在构建器**外**用自然
顺序的 Polyline 边构 Face，再 insert 进草图。"""
import build123d as bd

PARAMS = {"flange_d": 120.0, "hub_d": 60.0, "bore_d": 30.0,
          "flange_t": 10.0, "hub_h": 8.0, "bolt_d": 9.0, "bolt_n": 6}


def _profile_face(flange_r, bore_r, hub_r, flange_t, hub_h):
    """半剖轮廓（XZ 平面，世界坐标）：法兰板 + 凸台。"""
    pts = [(bore_r, 0), (flange_r, 0), (flange_r, flange_t),
           (hub_r, flange_t), (hub_r, flange_t + hub_h),
           (bore_r, flange_t + hub_h), (bore_r, 0)]
    line = bd.Polyline([(x, 0, z) for (x, z) in pts])   # 3D 点直接落在 XZ 平面
    return bd.Face(bd.Wire.combine(line.edges())[0])


def build(flange_d=120.0, hub_d=60.0, bore_d=30.0, flange_t=10.0,
          hub_h=8.0, bolt_d=9.0, bolt_n=6):
    face = _profile_face(flange_d / 2, bore_d / 2, hub_d / 2, flange_t, hub_h)
    with bd.BuildPart() as part:
        with bd.BuildSketch(bd.Plane.XZ):
            bd.insert(face)                              # 0.13：insert（add 已弃用）
        bd.revolve(axis=bd.Axis.Z)
        # 螺栓孔阵列（PolarLocations 直接作为 Location 上下文，不要嵌套）
        with bd.PolarLocations(flange_d / 2 * 0.7, bolt_n):
            bd.Hole(bolt_d / 2)
    body = part.part
    body.label = "flange"
    body.color = "#F59E0B"
    return body


if __name__ == "__main__":
    print(build().volume)
