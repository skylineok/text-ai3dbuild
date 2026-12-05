# 工程图纸（draw 子命令）

## 命令

```bash
python3 ~/.workbuddy/skills/text-ai3dbuild/scripts/t2c.py draw src/part.py \
  -o out/part.pdf --part-number BRK-001 --material "AL 6061-T6" --holes auto
```

- 输入：model.py（先 build）或 part.step。
- `--sheet A3|A4`（默认 A3），横向。
- `--holes auto`：扫全部圆柱面，轴向近似 Z 的判为竖向孔；
  孔贯通整个 Z 包围盒 → `Ød THRU`，否则 `Ød ↧depth`，标注在俯视图上。
- 同直径同位置的孔自动去重。

## 布局约定

- 第三角投影：俯视图在主视图**上方**，右视图在主视图**右侧**，等轴测放右上。
- 主视图 = 从 -Y 看向 +Y；顶视图从 +Z 向下；右视图从 +X。
- 视图坐标由 OCP HLRBRep 输出，可见边实线、不可见边虚线、竖孔中心线橙红。
- 总体尺寸：主视图下边标 W，右视图外侧标 H，顶视图上边标 D；标注值为真实 mm。

## 比例

从 1:1 开始逐档缩小（1:2 / 1:2.5 / 1:5 / 1:10 / 1:20），取第一个能放下全部视图的档；
标题栏「比例」与页脚一致。放大比例（2:1 / 5:1）支持但极少用到。

## 需要剖视图（A-A）时 —— 直接用自带模板

`draw` 不做剖视（K6）。用户明确要剖视、剖面线、剖切符号时，**不要从零写数百行**，
直接复制 `references/section-view-template.py` 改 `MODEL` / `SECTION_AXIS` / `SECTION_AT` 即可：

```bash
~/.workbuddy/tools/text-ai3dbuild/.venv/bin/python \
  ~/.workbuddy/skills/text-ai3dbuild/references/section-view-template.py \
  src/part.py -o out/part_section.pdf \
  --part-number BRK-001 --material "AL 6061-T6" --axis X --at 0
```

模板已实现：OCP `BRepAlgoAPI_Section` 求剖交线 → 45° 剖面线 → A-A 剖切符号与箭头 →
总体尺寸 → 右下角标题栏（图号/材料/比例/单位/投影/日期/工艺/页次）→ CJK 字体探测。
本机已跑通（用 `examples/phone_case.py` 验证），PDF 正常生成。

- `--axis X|Y|Z` 是剖切平面的**法向**：X=YZ 平面、Y=XZ 平面、Z=XY 平面；`--at` 是该轴上的位置 mm。
- 剖面线目前是包围盒内的等距斜线近似，非严格多边形裁剪；正式出图前按实际轮廓收紧，
  或先 `faces` 拿剖面边界再裁。交付时说明这是初版近似。
- 模板只依赖 build123d / OCP / matplotlib（技能 venv 全有），与 t2c.py 零耦合。

## 需要标孔距 / 配合 / 基准时

当前 draw 只标总体尺寸与竖向孔，不标孔距、形位公差、基准。需要时：

```python
# 思路：t2c.py faces 拿到每个面的 ref/面积/中心 →
# 在 matplotlib 里对 HLR 投影坐标手工加尺寸线。
# 或者：对工厂直接说明「孔距见模型，公差 ±0.1」并附 STEP。
```
三条视图（主/俯/右）+ 标题栏仍由 `draw` 出；剖视页用上面的模板单独出，
两页 PDF 一起交付，不要试图在一个 draw 命令里拼全。

## 审图清单（交付前逐条过）

1. 三视图之间是否「长对正、高平齐、宽相等」（第三角关系）。
2. 隐藏线是否把内部孔表达出来；竖孔中心线有没有画。
3. 尺寸值与 build 报告 `size_mm` 一致。
4. 孔标注的 Ø 值 = 直径（不是半径）。
5. 标题栏：图号、材料、比例、单位、日期。
6. 已知限制（不隐瞒）：`draw` 无剖视图/局部放大/辅助视图（K6，未排期）；剖视走上面的自带模板，出图后要说明剖面线是近似。
