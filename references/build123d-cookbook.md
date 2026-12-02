# build123d 建模配方 + 0.13 vs 0.9 版本差异表

本机版本：build123d 0.13.0 + OCP 8.0.1.1。网上教程多按 0.9 写，先查差异表再抄代码。

## 版本差异（0.13 vs 0.9，逐条实测）

| 0.9 写法 | 0.13 现实 | 处理 |
|---|---|---|
| `bd.shell(solid, amount=-2, openings=face)` | 无 `bd.shell` 函数 | 用 `bd.offset(solid, amount=-wall, openings=面)` 抽壳 |
| `with bd.Locations(bd.PolarLocations(...))` | 嵌套 Location 上下文会静默丢定位 | 先建 `PolarLocations` 变量，再把 `Locations` 与其并列或直接用 PolarLocations 上下文 |
| `bd.export_dxf(sketch, path)` | 无顶层 `export_dxf` | 用 ezdxf 自己写（t2c.py 内置），或 `ExportDXF` 类 |
| `shape.is_valid()` | `Shape` 上没有该方法 | 用 OCP：`BRepCheck_Analyzer(shape.wrapped).IsValid()` |
| `export_stl(part, f, tolerance=...)` 位置参数 | 关键字参数仍兼容；**没有 `ascii` 关键字** | `export_stl(shape, path, tolerance=t, angular_tolerance=a)` |
| `bd.loft(sk1, sk2, ...)` 多参数 | `loft(sections)` 只收一个可迭代 | `bd.loft(sk_list)` |
| `Shape.is_valid` 属性 | 也不是属性 | 同上，走 BRepCheck_Analyzer |
| `TopoDS.Edge_s(shape)` | OCP 8 里没有 `_s` 后缀 | `TopoDS.Edge(shape)`（Face/Solid/Wire 同理） |
| `BoundBox.from_min_max(...)` | 0.13 没有 | 用 `bb.add(other)` 合并包围盒 |
| `BuildPart.fillet(...)` 方法 | 构建器没有该方法 | 用操作函数 `bd.fillet(edges, radius=r)` |
| `bd.add(obj)` 往构建器加对象 | 已弃用 | 用 `bd.insert(obj)` |

## make_face 在 0.13.0 的坑（实测）

`BuildSketch` 里 `BuildLine` + `make_face()` 会报
`ValueError: Face can only be created with closed wires`——原因是 pending 边的
**首边被翻转了方向**，`Wire.combine`（内部 `ConnectEdgesToWires_s`，tol=1e-9）
拼不出闭合线。同样的点列在构建器**外**构造就完全正常。

解法（flange.py 用的就是这套）：

```python
# 在构建器外：自然顺序的 Polyline → Wire.combine → Face
pts = [(x, 0, z), ...]                       # 3D 点直接落在目标平面
line = bd.Polyline(pts)                      # 末点回到起点（手动闭合）
face = bd.Face(bd.Wire.combine(line.edges())[0])
with bd.BuildPart() as p:
    with bd.BuildSketch(bd.Plane.XZ):
        bd.insert(face)                      # 0.13 用 insert（add 已弃用）
    bd.revolve(axis=bd.Axis.Z)
```

注意：轮廮点要**手动闭合**（首尾重合），`Polyline(close=True)` 在构建器内也躲不开翻转问题。

## 抽壳与孔的顺序

先打孔再抽壳：孔壁与内腔面相切，`bd.offset(openings=...)` 直接抛
`RuntimeError: offset Error`。正确顺序：**Box → 抽壳 → 再打孔**（enclosure.py）。

## 常用配方

### 板件 + 孔阵列
```python
with bd.BuildPart() as p:
    with bd.BuildSketch(bd.Plane.XY):
        bd.Rectangle(L, W)
        with bd.GridLocations(pitch_x, pitch_y, nx, ny):
            bd.Circle(r, mode=bd.Mode.SUBTRACT)     # 必须 SUBTRACT
    bd.extrude(amount=t)
```

### 沉头孔 / 沉孔
```python
with bd.BuildPart() as p:
    bd.Box(...)  # 先有实体
    bd.CounterBoreHole(radius=2.5, counter_bore_radius=4.5, counter_bore_depth=3)
    # 或 bd.CounterSinkHole(radius=2.5, counter_sink_angle=90)
```

### 盒子 / 外壳（抽壳）
```python
with bd.BuildPart() as p:
    bd.Box(L, W, H)  # 0.13 中 Box 默认居中（align 默认 CENTER）
    top = p.faces().sort_by(bd.Axis.Z)[-1]
    bd.offset(amount=-wall, openings=top)   # 开口朝上
```

### 回转体（法兰 / 旋钮）
```python
with bd.BuildPart() as p:
    with bd.BuildSketch(bd.Plane.XZ):       # 半剖轮廓放 XZ 面，绕 Z 转
        with bd.BuildLine():
            bd.Polyline([(0,0),(R,0),(R,h),(r,h),(r,0)], close=True)
        bd.make_face()
    bd.revolve(axis=bd.Axis.Z)
```

### 管路 / 弯头（扫掠）
```python
with bd.BuildPart() as p:
    with bd.BuildLine() as path:
        bd.Line((0,0,0), (50,0,0))
        bd.RadiusArc((50,0,0), (50,30,0), 30)   # 弯半径 ≥ 2.5×管径
    with bd.BuildSketch(bd.Plane.XY):           # 截面在路径起点所在平面
        bd.Circle(pipe_r)
    bd.sweep(path=path.line?)
```
注意 0.13 的 `sweep` 接受路径对象；截面必须位于路径起点且法向与路径相切。

### 放样（loft）
截面必须**等距、等特征数**，平滑放样是一条贯穿所有截面的样条——中途加靠上的
截面会把下半部分曲面顶跑几十毫米（纪律 8），且 `is_valid` 依然为 True。

### 装配体
```python
def build():
    base = build_base(); cover = build_cover()
    return {"base": base, "cover": base.moved(bd.Pos(0,0,10)) * cover.moved(...)}
```
多件返回 dict，名字进 STEP/3MF/查看器；位置用 `Pos()` 显式摆位。

## 布尔与属性

- 布尔后 label/color 丢失：`a + b` 融合丢属性，`a - b` 保留左操作数。所有布尔做完再设 `.label`/`.color`（纪律 2）。
- 共面相减留非流形内壁：刀具先 `bd.offset(tool, 40)` 外扩再减（纪律 13）。

## 选择边的时机

圆角/倒角在**最后一步的实体**上选。切完孔再选竖直边会把孔壁圆弧一起选中——
`edges.filter_by(bd.GeomType.LINE)` 排掉圆弧（纪律 1）。
