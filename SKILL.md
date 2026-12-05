---
name: text-ai3dbuild
version: 1.1.1
display_name: 文本3D打印
display_name_en: Text to 3D Printing
description: 用自然语言生成可制造的三维 CAD 模型。封装 text-to-cad 开源项目（build123d + OpenCASCADE）的建模方法论，在本机把文字需求编译成参数化 Python 建模脚本，输出 STEP / STL / 3MF / GLB / DXF，并给出几何校验、隐线投影图、离线可旋转的浏览器 3D 查看页、带尺寸与标题栏的工程图纸 PDF，以及线性静力强度校核（应力/安全系数/位移）。当用户提出「画一个零件 / 建个模 / 出个支架、外壳、法兰、旋钮、治具 / 生成 STEP 文件 / 转成 STL 去 3D 打印 / 参数化改个尺寸 / 画 2D 切割图 DXF / 出张工程图纸或加工图 / 这个件能不能加工 / 这个件够不够结实、会不会断、能承受多大力」这类需求时使用。
description_zh: 把自然语言需求编译成可制造的三维 CAD 模型，输出 STEP/STL/3MF/GLB/DXF，并附带几何校验、工程图纸与线性静力强度校核。
description_en: Turn natural-language requests into manufacturable 3D CAD models, exporting STEP/STL/3MF/GLB/DXF with geometry checks, engineering drawings, and linear static strength analysis.
agent_created: true
---

# Text → CAD

把「做个 80×50 的支架，四个 M5 孔」变成 .step / .stl / .glb，以及一张能看的图。
内核是 OpenCASCADE，建模语言是 build123d，方法论来自开源项目 earthtojake/text-to-cad（MIT）。

## 能力边界

| 能做 | 不做 |
|---|---|
| 参数化实体零件、板金件、简单装配体（多零件 + 颜色 + 装配位置） | 自由曲面造型（人体、雕塑、有机曲面）——用 text-to-3d 出网格 |
| STEP（AP242）/ STL / 3MF / GLB / DXF 导出 | PCB、机器人 URDF/MJCF、Blender 照片级渲染 |
| 工程图纸 PDF：三视图 + 隐藏线 + 中心线 + 尺寸 + 孔标注 + 标题栏 | 局部放大、辅助视图（剖视用自带降级模板，见下） |
| 剖视页 PDF：A-A 剖视 + 剖面线 + 标题栏（自带模板 `references/section-view-template.py`） | 精确剖面线裁剪、局部放大、辅助视图 |
| 线性静力强度校核：应力、安全系数、位移、多零件粘接装配 | 振动、屈曲、疲劳、冲击、滑动接触、热 |
| 布尔、圆角、倒角、抽壳、阵列、旋转、扫掠、放样 | 装配运动仿真、动画 |
| 2D 轮廓（钣金展开、激光切割）出 DXF | 从照片/图片反推精确几何（需先人工给尺寸） |
| 几何自检：有效性、体积、包围盒、网格闭合、加工常识 | 保证「可制造」——只按通用工艺规则提示，不替代工厂 DFM |

单位一律 mm，Z 轴向上，坐标原点按需求放置。

## 执行流程

### 第 0 步：环境自检（每个新会话只做一次）

```bash
python3 ~/.workbuddy/skills/text-ai3dbuild/scripts/t2c.py doctor
```

- 返回 `{"ok": true, "build123d": ...}` → 直接进第 1 步。doctor 会报 `platform`（win32/posix）与 `venv` 实际路径。
- 报 缺少 build123d 运行环境 → 装一次（约 3–6 分钟，首次约 400 MB），**按平台选入口**：

```bash
# macOS / Linux
bash ~/.workbuddy/skills/text-ai3dbuild/scripts/setup.sh
```
```powershell
# Windows（PowerShell；Windows venv 解释器在 Scripts/python.exe，不是 bin/python）
powershell -File ~/.workbuddy/skills/text-ai3dbuild/scripts/setup.ps1
```

脚本幂等。网络慢时用镜像：`PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple bash .../setup.sh`（PowerShell 则先设 `$env:PIP_INDEX_URL`）。
`setup.sh` 在 Git-Bash/MSYS 下会自动识别 win32 并改用 `Scripts/python.exe`；`t2c.py` 也按平台解析 venv，不会因路径写死而空转。

### 第 1 步：把需求变成参数表

先出参数表，再写代码。 缺的尺寸不要自己编进去当既成事实——按常识取值，但必须在交付时点出来。

```
零件：L 型安装支架          材料：6061 铝（密度 2700 kg/m³）
底板 80 × 50 × 6            立板高 40，同厚
孔：4 × Ø5.0 通孔，角部内缩 12     外角圆角 R4
假设：孔径按 M5 螺栓的 clearance fits（Ø5.0 = 中等级间隙）
```

### 第 2 步：写模型脚本

放到项目的 `src/<名字>.py`（不要写进技能目录）。固定结构：PARAMS 字典 + build() 函数。

```python
import build123d as bd

PARAMS = {"length": 80.0, "width": 50.0, "thickness": 6.0}

def build(length=80.0, width=50.0, thickness=6.0):
    with bd.BuildPart() as part:
        with bd.BuildSketch(bd.Plane.XY):
            bd.Rectangle(length, width)
            with bd.Locations((length/2-12, width/2-12), (length/2-12, -width/2+12),
                              (-length/2+12, width/2-12), (-length/2+12, -width/2+12)):
                bd.Circle(2.5, mode=bd.Mode.SUBTRACT)   # 不写 SUBTRACT 就只是叠了个圆，不出孔
        bd.extrude(amount=thickness)
    body = part.part
    body.label = "bracket"
    body.color = "#4F46E5"
    return body
```

契约（技能的执行器认这几条）：
- build() 无参数或全部是显式默认参数；PARAMS 里的键会被 `--set k=v` 覆盖。
- 返回值可以是：单个 bd.Shape、bd.Compound、{名字: shape}、[(名字, shape)]。
- 装配体就返回字典或列表，每个 shape 设好 .label 与 .color；STEP 会保留零件名和颜色。
- 2D 切割图：build() 返回 bd.Sketch（位于 z=0 平面），导出时用 `--formats dxf`。

### 第 3 步：构建

```bash
python3 ~/.workbuddy/skills/text-ai3dbuild/scripts/t2c.py build src/bracket.py --out out
# 变型：改参数，不写第二份代码
python3 ~/.workbuddy/skills/text-ai3dbuild/scripts/t2c.py build src/bracket.py --set length=120 --set hole_d=6.6
```

返回一份 JSON 报告，逐项读，不要跳过：

```json
{
  "size_mm": [80.0, 50.0, 46.0],
  "volume_mm3": 41235.6, "mass_g": 111.3,
  "parts": [{"name": "bracket", "valid": true, "solids": 1}],
  "warnings": [],
  "files": {"step": ".../out/bracket.step", "stl": "...", "glb": "..."},
  "snapshot": ".../out/bracket.png", "viewer": ".../out/bracket.html"
}
```

- size_mm 与意图不符 → 先修几何，不要先看渲染。
- warnings 里有「体积为 0」＝布尔相减把实体切没了；「网格不闭合」＝有零厚度片体；「2D 图形」＝返回的是 Sketch，交付物是 DXF。
- parts[].cyl_faces（圆柱面数）是「孔到底切没切」的快速信号：该有 4 个孔却只有 4 个圆角面，就是没切。
- 校验通过 ≠ 尺寸正确，只说明拓扑合法。

### 第 4 步：看图确认

```bash
# 隐线投影图（默认已随 build 生成），要别的角度：
python3 .../t2c.py snapshot src/bracket.py -o out/bracket-top.png --view top
```

.png 是隐线消除（HLR）正投影线图：可见边实线、不可见边虚线，用来精确判断形状与孔位，不是渲染。要真实着色看 .html。
视图：iso / front / top / right / left / back / bottom；2D 图形默认俯视。
数字从几何来，不从图来：图只判断形状、位置、朝向；尺寸看 size_mm 或自己量。
装配体从内到外看：单件 → 一起动的子件 → 整体（正反两面）。

### 第 5 步（按需）：出工程图纸

需要给工厂、要一张带尺寸的图时：

```bash
python3 .../t2c.py draw src/part.py -o out/part.pdf --part-number BRK-001 --material "AL 6061-T6" --holes auto
```

默认 A3、1:1、第三角投影，三视图 + 等轴测 + 总尺寸，`--holes auto` 自动标竖向通孔/盲孔。
要标孔距、配合、基准就写图纸脚本（cad.eng_drawing 的 Sheet/View）——见 references/engineering-drawing.md。

**用户要剖视图（A-A）时**：`draw` 不做剖视，但技能自带可跑的降级模板——
复制 `references/section-view-template.py`，改 `SECTION_AXIS` / `SECTION_AT`，
用 venv python 直接跑出剖视页 PDF（含剖面线、A-A 符号、完整标题栏，本机已验证）。
三视图页用 `draw`、剖视页用模板，两页一起交付。见 references/engineering-drawing.md。

### 第 6 步（按需）：强度校核

用户问「够不够结实 / 会不会断 / 能扛多大」时：

```bash
python3 .../t2c.py faces src/part.py                     # 1. 列面，拿到 ref
python3 .../t2c.py fea src/part.py --material al6061 \
  --fix "bracket/face 13" --load "bracket/face 2:0,-400,0" -o out/fea   # 2. 求解
```

结果给的是峰值 von Mises、安全系数、最大位移、施加力 vs 反力、findings。必须说清是初筛、材料用的是公称值、以及没算什么工况。详见 references/fea.md；材料数值表写在那里，用内置材料就要声明是公称值。

### 第 7 步：交付

**先看用户限定了什么，再决定交付什么。用户限定优先于技能默认。**

- 用户明确列了格式（如「只要 STEP、STL 和一个浏览器查看页」）→ `build` 就传
  `--formats step,stl --no-snapshot`，只交付这三样；**不要多出 PNG/GLB/3MF/PDF**，
  也不要在清单里提用户没要的文件（说了「不用看孔位图」就别出 snapshot）。
- 用户没限定 → 按默认全给（step/stl/glb + 查看页 + snapshot），清单逐项说明用途。
- 用户要图纸/剖视 → 按第 5 步出 PDF；要强度 → 按第 6 步出云图。按需叠加，不主动扩。

呈现方式：用 present_files 打开用户要的文件（3D 查看页 / PDF / 云图）。
回应按这个顺序说清：
1. 做了什么、关键尺寸、体积/重量（按材料密度算）
2. **只列用户实际要的文件**、各自拿去干什么（STEP 给工厂 / STL 去打印 / PDF 是图纸）
3. 跑了哪些检查、结果如何；哪些检查没覆盖
4. 所有假设（材料、配合等级、没给的尺寸）与偏离需求之处

## CLI 速查

所有命令都是 `python3 ~/.workbuddy/skills/text-ai3dbuild/scripts/t2c.py <cmd>`。

| 命令 | 作用 |
|---|---|
| doctor | 环境与版本自检 |
| build model.py [--out DIR] [--name N] [--formats step,stl,glb,3mf,dxf] [--set k=v] [--density 2700] [--view iso] [--no-snapshot] [--no-viewer] | 构建 + 导出 + 校验 + 出图；默认 step,stl,glb + snapshot + 查看页，用户限定格式时按限定传参 |
| snapshot model.py -o a.png [--view top] [--size 1600x1200] | 单张隐线投影图 |
| view model.py\|part.glb -o a.html | 可旋转查看页（three.js 内联，单文件离线）：7 个视角按钮 + 线框 / 边线 / 网格 / 自动旋转 / 复位，快捷键 1-7、W/E/G、空格、R |
| convert part.step part.stl | STEP → STL/3MF/GLB |
| draw model.py\|part.step -o a.pdf [--sheet A3] [--holes auto] [--part-number …] | 工程图纸 PDF |
| faces model.py\|part.step [--occurrence REF] | 列每个面的 ref / 面积 / 中心 / 提示（写 study 用） |
| fea model.py\|part.step --fix REF --load REF:Fx,Fy,Fz [--material KEY] [-o DIR] | 线性静力校核 |

格式选择：

| 格式 | 用在 | 单位/朝向 |
|---|---|---|
| STEP (.step) | 给工厂、导入 SolidWorks/Fusion/FreeCAD 继续编辑 | mm，Z 向上，带零件名与颜色 |
| STL (.stl) | 3D 打印切片 | mm，二进制 |
| 3MF (.3mf) | 3D 打印（带颜色/多零件） | mm |
| GLB (.glb) | 网页/渲染预览，glTF 标准 | 米，Y 向上（脚本已自动换算） |
| DXF (.dxf) | 激光/水刀切割、钣金展开 | mm，2D |
| PDF (.pdf) | 工程图纸：三视图 + 尺寸 + 标题栏，给工厂/归档 | 图纸幅面，尺寸真实值 |
| PNG（stress/displacement） | FEA 云图，变形已放大（deformation_scale） | 看趋势，不看绝对值 |

网格精度：默认按包围盒平均边长的 0.25% 弦高（上游规则）。有配合或大圆柱面时收紧：

```bash
python3 .../t2c.py build src/part.py --tolerance 0.02 --angle 0.1
```

`--tolerance` 是弦高（mm），`--angle` 是**弧度**（0.1 rad ≈ 5.7°，默认 0.3 ≈ 17°）。
写成 `--angle 5` 等于 286°，等于不细分，圆角会变成几个面。配合面取最小间隙的 1/10；
.01–.05 覆盖多数打印件。

## 建模纪律（上游规范 + 本机实测，逐条都要守）

本机是 build123d 0.13。网上的教程多按 0.9 写，bd.shell、with bd.Locations(bd.PolarLocations(...))、bd.export_dxf、shape.is_valid() 这些写法会直接报错——差异表见 references/build123d-cookbook.md#版本差异013-vs-09。

1. **先选择、后倒角。** 圆角/倒角的边必须从「做完最后一步的那个实体」上选。切完孔再选竖直边，孔壁边也会被选中——用 .filter_by(bd.GeomType.LINE) 排掉圆弧边。
2. **布尔运算不回滚。** a + b（融合）返回的实体丢失 label/color；a - b 保留第一个操作数的。所以所有布尔做完再设 .label / .color。
3. **空结果不报错。** 切光了会返回空 Compound，照样能被摆放、被导出。算完用 .solids() 检查。
4. **对齐默认是原始基准，不是几何中心。** bd.Box(w,d,h) 从一个角开始；要居中就 align=(bd.Align.CENTER,)*3，或用 Pos() 显式移动。
5. **.located() 覆盖位置，.moved() 叠加。** 旋转后用 .located() 会把旋转抹掉。
6. **草图里画孔必须 mode=bd.Mode.SUBTRACT。** 默认是合并，画个圆只是叠上去，模型不报错、尺寸也不报错，只有图能看出来。
7. **拉伸方向由面的法向决定。** 顺时针画的 Polygon（从 +Z 看）朝 -Z，会往下长；要么逆时针给点，要么显式 dir=(0,0,1)。
8. **放样要等距、等特征数。** 平滑放样是一条贯穿所有截面的样条，多加两个靠上的截面会把下半部分的曲面顶跑几十毫米，而且 is_valid 依然为真。
9. **面数不是越少越好。** 倒角链在相切处容易失败，改用轮廓斜切或单独构造过渡。
10. **不要为了让 build 通过而删特征。** 那是换了设计，要说明，不能默默降级。
11. **每改一次就重跑一次 build，读一遍报告。** 一个和意图矛盾的包围盒/零件数，是第一个要修的东西。
12. **网格容差按模型尺度给，别用零件默认值。** 默认规则是"包围盒平均边长 × 0.25%"，上限 25 mm。500 mm 的零件算出 0.2 mm 没问题；8 万 mm 的建筑如果沿用 1 mm，三角面数破千万，导一个 GLB 要十几分钟。大件显式加 --tolerance 20。
13. **共面的两个实体相减会留非流形内壁。** 刀具和工件有面贴面时（台阶顶面与平台顶面相切、压面环与台身共面），布尔结果是 valid=True 但网格不闭合。处理：刀具先 bd.offset(tool, 40) 外扩再减，或把外挑量写进 loft 剖面而不是另加一个环。
14. **交付范围由用户限定，不由默认输出决定。** 用户说了「只要 STEP、STL、查看页」「不用看孔位图」这类限定 → `--formats` 按限定传、加 `--no-snapshot`，交付清单也只列这几样。默认 `step,stl,glb` + snapshot 是「没限定时的兜底」，不是必须全交；多给文件会被判为擅自扩范围。

## 常见需求的做法

| 需求 | 做法 |
|---|---|
| 板件 + 孔阵列 | BuildSketch 画外轮廓 + bd.Locations/GridLocations/PolarLocations 布孔（孔必须 mode=bd.Mode.SUBTRACT）→ extrude |
| 沉头孔 / 沉孔 | bd.CounterBoreHole(radius, counter_bore_radius, counter_bore_depth) / bd.CounterSinkHole(...)，在 BuildPart 里对目标面调用 |
| 盒子 / 外壳 | 外形实体 → bd.offset(solid, amount=-wall, openings=开口面) 抽壳（0.13 没有 bd.shell 函数） |
| 手机壳 / 薄壁护套 | 外形圆角拉伸 − 内腔（切到唇下沿）− 收窄的唇口 = 前唇倒扣；开孔按面分六向各下一把刀；见 examples/phone_case.py |
| 旋钮 / 法兰 / 回转件 | BuildSketch 画半剖轮廓 → bd.revolve(axis=bd.Axis.Z) |
| 管路 / 弯头 | BuildLine 画路径（直线 + RadiusArc）→ 在路径起点建截面 → bd.sweep()；弯半径 ≥ 2.5×管径 |
| 螺纹孔 | 只画底孔（M5 → Ø4.2），孔口倒角 C0.5；真螺纹交给下游 CAD 的装饰螺纹 |
| 加强筋 | 薄壁 Polygon + extrude + fillet 根部；先融合后倒角 |
| 中式屋顶 / 大跨曲面 | 屋面不做直坡：按 z 等距切剖面、平面内收量走 1-(1-u)^curve 再 loft，得到「檐口平缓、近脊陡峻」的举折凹面；垂脊直接 loft 剖面角点，别另建路径 sweep。见 examples/palace_hall.py |
| 钣金展开件 | 画平板轮廓 + 折弯线（辅助线另建图层）→ --formats dxf；展开长度按 K 因子 0.44 / R≈t 估 |
| 齿轮 / 同步带轮 | 齿廓按渐开线参数方程逐点生成闭点多边形 → bd.Polygon → extrude（沿 Z 拉伸即零悬垂）；内齿圈相位偏半齿距 π/z；啮合用布尔交集验，不要看图。见 examples/planetary_gearbox.py |
| 长条形外壳（枪械 / 手柄 / 机身） | 别用变截面 loft 追"有机外形"，几轮都只会得到鱼雷。改用精确 2D 侧影沿 X 拉伸 + R8 圆角 + 2D 内缩相减抽壳；侧影直接决定"像不像"，纵向布局（弹匣在扳机前、握把在扳机后）比曲面细节更关键。见 examples/gel_blaster.py |
| 贴合曲面的甲片 / 装饰层 | 把外形分两次外扩（+0.35 与 +3.15）相减得等壁厚壳层，再用侧影切片 —— 甲片自动是曲的，与本体留固定间隙；侧影画到体外的部分自然没有材料，轮廓可随手画大。肋/凸起用同一层切窄条。见 examples/gel_blaster.py |
| 装配体 | 每件一个 build_*() 返回 shape，总装在 build() 里用 Pos() 摆位，Compound(children=[...]) 汇总 |
| 参数化改尺寸 | 只改 PARAMS 或 --set；不要改结构 |

示例（examples/，每个都能直接跑）：

| 文件 | 演示什么 | 零件数 |
|---|---|---|
| bracket.py | 最小板件：BuildPart 构建器模式、R 角、孔阵列（孔必须 SUBTRACT） | 1 |
| enclosure.py | 抽壳：bd.offset(solid, amount=-wall, openings=面) | 1 |
| phone_case.py | 薄壁护套：手挖内腔做前唇倒扣、六向开孔（键槽/接口/音孔）、打印姿态反推设计 | 1 |
| flange.py | 回转体：BuildSketch 半剖轮廓 → revolve、螺栓孔 | 1 |
| assembly.py | 多零件：build() 返回命名 dict，用 Pos() 摆位 | 多 |
| cut_plate_2d.py | 纯 2D 轮廓 → --formats dxf 切割图 | 1 |
| palace_hall.py | 建筑尺度：重檐庑殿顶 + 三层台基。举折凹曲面（幂函数内收）、垂脊跟曲面 loft、相切实体改用 Compound、柱廊用 Compound 打包 | 12 |
| planetary_gearbox.py | 传动件：真渐开线齿廓按参数方程逐点生成、内齿圈相位（偏半齿距）、齿腔用 2D 布尔减法、按运动学关系验啮合 | 7 |
| phone_stand_tilt.py | 可调结构：双夹板摩擦铰链 + 一颗 M5 螺杆兼作转轴与锁紧；两件在 X 向不重叠 → 转任何角度零干涉；角度扫描验手机干涉与重心 | 2 |
| gel_blaster.py | 机构 + 造型：侧影拉伸抽壳做长条机身、弹簧活塞气动链（缸 / 活塞 / 推弹嘴 / 内管）、贴合曲面的甲片装饰层（不对称、分节锯齿、发光脉络） | 15 |

palace_hall.py 是唯一覆盖"曲面 loft + 多部件 + 相切装配"三件事的例子，149 行 / 12 件：
96 × 72 × 49.9 m 的重檐庑殿顶大殿。构件按"台基 → 踏跺 → 柱廊 → 额枋 → 腰檐 →
上层殿身 → 庑殿顶 → 正脊垂脊"的顺序装配，每一件对应一条做法，不是堆细节。

gel_blaster.py 是体量最大的一份（498 行 / 15 件），行数来自两套互不重叠的东西：10 件
结构件构成弹簧活塞气动链，5 件装饰层长在曲面壳体上。它不是"照着画一把枪"，而是
先解决布局与抽壳、再把装饰做成可复用的壳层切片法；要看机构配合怎么验（行程三位、
55 对布尔交集），直接翻它的末尾。

它把 16 件完整形制里的鸱吻、栏杆、斗拱、连檐、围脊、隔扇砍掉了——这些属于
"再加一万行也做不完"的装饰层，留着会把骨架埋掉。要看完整形制，项目 src 另存一份。

注意 1:1 毫米，包围盒 80 m 量级，网格容差不要沿用零件级的默认值：按
--tolerance 20 --angle 0.15 起步，否则三角面数会爆。改参数就能变型：
--set upper_rise=14000 屋顶更陡、--set curve=0.45 举折更硬、--set col_h=14000 殿身更挺拔。

planetary_gearbox.py 是最难的一个（214 行 / 7 件 / 3.5 万面），难点不在零件多，
而在**约束必须算对**：中心距要等于 m(z_s+z_p)/2、齿数要闭合 z_r=z_s+2z_p、
三行星均布要 (z_s+z_r) 能被 3 整除，任一条错了就装不进。齿廓是真渐开线
（参数方程逐点生成，不是圆弧近似），所以"看起来像齿轮"不等于"能转"——
验收方式是布尔交集而不是看图：内齿圈偏 0 齿干涉 232 mm³、偏 1/4 齿 122 mm³、
偏半齿距才是 0；再按 ω_s·z_s=(z_s+z_r)·ω_c 转几个位姿逐个求交，全 0 才算共轭。
齿形算错容易发现（齿顶会撞），**相位算错则完全看不出来**，这是本例最值钱的一条。

## 参考资料

| 文件 | 内容 |
|---|---|
| references/build123d-cookbook.md | 建模配方 + 0.13 版本差异表 |
| references/manufacturing-checks.md | 工艺规则（打印/CNC/钣金/注塑）与自检脚本写法 |
| references/engineering-drawing.md | 图纸命令、孔标注判据、Sheet/View API、审图清单 |
| references/fea.md | study 字段、材料表、结果判读、报告口径 |
| references/troubleshooting.md | 报错对照表 |

## 上游项目对照

本技能把 text-to-cad 的知识层（skills/cad 的建模规范、导出约定、加工检查口径）与本机执行层重新组装：

- 上游用 cad 常驻服务（FIFO + 文档服务）管理模型状态，浏览器里实时跟随；本技能改成无服务的批量构建——一条命令出全套文件，适合在 WorkBuddy 里无人值守跑，也不依赖常驻进程。
- 已接入：工程图纸（cad.eng_drawing，ezdxf 渲染 PDF）与线性静力 FEA（cad._internal.fea + netgen + CalculiX 2.23）。两者都不走引擎，直接在本进程跑。
- 仍留在源码里：pcb（KiCad）、render（Blender）、print3d（OrcaSlicer 切片）、sendcutsend（切割下单）、robot-simulation（URDF/SRDF/MJCF）。位置 ~/.workbuddy/tools/text-ai3dbuild/skills/，需要时读那里的 SKILL.md。
- 如需上游的实时查看器：在系统终端（不在沙箱里）执行 cad server start 后即可用 cad run/cad model snapshot。沙箱内该守护进程会被回收，所以默认不用。

许可证：MIT，原始版权归 earthtojake/text-to-cad 所有；本技能目录内的 LICENSE 为其原文。
