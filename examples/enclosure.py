"""enclosure.py — 抽壳：bd.offset(solid, amount=-wall, openings=面)
外壳 90×60×30，壁厚 2，顶面开口，四角 Ø3.5 安装孔（M3 自攻）。
注意顺序：先抽壳后打孔——先打孔再抽壳时，孔壁与内腔面相切会让 OCC 直接失败。"""
import build123d as bd

PARAMS = {"length": 90.0, "width": 60.0, "height": 30.0,
          "wall": 2.0, "hole_d": 3.5, "hole_inset": 5.0}


def build(length=90.0, width=60.0, height=30.0, wall=2.0,
          hole_d=3.5, hole_inset=5.0):
    with bd.BuildPart() as part:
        bd.Box(length, width, height, align=(bd.Align.CENTER,) * 2
               + (bd.Align.MIN,))                      # 底面落 z=0
        top = part.faces().sort_by(bd.Axis.Z)[-1]
        bd.offset(amount=-wall, openings=top)          # 0.13 抽壳：offset 而非 shell
        # 底板打安装孔（抽壳之后打，穿过底板壁厚）
        with bd.Locations((length / 2 - hole_inset, width / 2 - hole_inset, 0),
                          (length / 2 - hole_inset, -width / 2 + hole_inset, 0),
                          (-length / 2 + hole_inset, width / 2 - hole_inset, 0),
                          (-length / 2 + hole_inset, -width / 2 + hole_inset, 0)):
            bd.Cylinder(hole_d / 2, wall, align=(bd.Align.CENTER,) * 2
                        + (bd.Align.MIN,), mode=bd.Mode.SUBTRACT)
    body = part.part
    body.label = "enclosure"
    body.color = "#0EA5E9"
    return body


if __name__ == "__main__":
    print(build().volume)
