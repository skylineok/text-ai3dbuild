"""assembly.py — 多零件：build() 返回命名 dict，用 Pos() 摆位
底座（铝）+ 立柱（钢）+ 盖板（铝），三件通过 Pos 摆成装配位，
STEP / 3MF / 查看器会保留零件名与颜色。"""
import build123d as bd

PARAMS = {"base_l": 100.0, "base_w": 60.0, "base_t": 8.0,
          "pillar_d": 12.0, "pillar_h": 40.0, "cover_t": 4.0}


def _base(l, w, t):
    with bd.BuildPart() as p:
        bd.Box(l, w, t, align=(bd.Align.CENTER,) * 2 + (bd.Align.MIN,))
        with bd.Locations((-l / 2 + 10, -w / 2 + 10, 0), (l / 2 - 10, w / 2 - 10, 0)):
            bd.Cylinder(3, t, align=(bd.Align.CENTER,) * 2 + (bd.Align.MIN,),
                        mode=bd.Mode.SUBTRACT)
    return p.part


def _pillar(d, h):
    with bd.BuildPart() as p:
        bd.Cylinder(d / 2, h, align=(bd.Align.CENTER,) * 3)
    return p.part


def _cover(l, w, t):
    with bd.BuildPart() as p:
        bd.Box(l, w, t, align=(bd.Align.CENTER,) * 2 + (bd.Align.MIN,))
    return p.part


def build(base_l=100.0, base_w=60.0, base_t=8.0, pillar_d=12.0,
          pillar_h=40.0, cover_t=4.0):
    base = _base(base_l, base_w, base_t)
    pillar = _pillar(pillar_d, pillar_h)
    cover = _cover(base_l, base_w, cover_t)

    base.label = "base";   base.color = "#4F46E5"
    pillar.label = "pillar"; pillar.color = "#94A3B8"
    cover.label = "cover"; cover.color = "#10B981"

    base_t_pos = bd.Pos(0, 0, 0) * base          # 底座落在 z=0
    pillar_pos = bd.Pos(0, 0, base_t + pillar_h / 2) * pillar
    cover_pos = bd.Pos(0, 0, base_t + pillar_h) * cover

    return {"base": base_t_pos, "pillar": pillar_pos, "cover": cover_pos}


if __name__ == "__main__":
    for name, s in build().items():
        print(name, s.volume)
