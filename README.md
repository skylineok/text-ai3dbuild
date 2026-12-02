# text-ai3dbuild — Text → CAD

把一句自然语言需求（「做个 80×50 的支架，四个 M5 孔」）编译成**可制造的三维 CAD 模型**，并输出一套能直接拿去加工、打印或查看的文件。

内核是 build123d 0.13 + OpenCASCADE（OCP 8.0.1.1），方法论来自开源项目 [earthtojake/text-to-cad](https://github.com/earthtojake/text-to-cad)（MIT）。单位一律 mm，Z 轴向上。

> 一句话讲清设计意图：**自动化几何生成不是难点，防止「静默出错」才是难点。** build123d 在孔没切进去、实体被切光、曲面被顶跑几十毫米时依然 `is_valid=True`，所以本仓库的重量不在建模 API，而在校验闭环与强制披露。

---

## 1. 它在哪里：两个目录

这套技能的文件分散在两个位置，职责不同，不要混放：

| 位置 | 作用 | 谁维护 |
|---|---|---|
| `~/.workbuddy/skills/text-ai3dbuild/` | **技能本体**：知识层（怎么写）、执行层（脚本）、资产层（示例）。可整体复制迁移。 | 技能 |
| `~/program/text-ai3dbuild/` | **项目工作区**：具体模型脚本 `src/` 和生成物 `out/`。模型是项目资产，不是技能资产。 | 使用者 |

约定：写模型脚本放项目 `src/`，**不要写进技能目录**。技能目录只放通用能力，换项目时整体拷走即可。

---

## 2. 快速开始

```bash
# 0. 环境自检（每个新会话一次）
python3 ~/.workbuddy/skills/text-ai3dbuild/scripts/t2c.py doctor
#   缺环境 → 装一次（幂等，首次约 400 MB / 3–6 分钟）
bash ~/.workbuddy/skills/text-ai3dbuild/scripts/setup.sh
#   网络慢：PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple bash .../setup.sh

# 1. 构建（模型脚本放在项目 src/）
python3 ~/.workbuddy/skills/text-ai3dbuild/scripts/t2c.py build src/bracket.py --out out

# 2. 参数化变型，不写第二份代码
python3 .../t2c.py build src/bracket.py --set length=120 --set hole_d=6.6

# 3. 打开可旋转的 3D 查看页（单文件离线）
python3 .../t2c.py view out/bracket.glb -o out/bracket.html
```

构建会返回一份 **JSON 报告**，逐字段读：`size_mm` 与意图不符先修几何；`parts[].solids` 该是 1 却是 2 说明零件没接上；`parts[].cyl_faces` 是「孔到底切没切」的快速信号；`warnings` 里的「体积为 0 / 网格不闭合」要单独处理。**校验通过只说明拓扑合法，不等于尺寸正确。**

---

## 3. 技能目录文件地图

```
~/.workbuddy/skills/text-ai3dbuild/
├── SKILL.md                  唯一入口：能力边界、7 步流程、13 条纪律、CLI 表（285 行）
├── DESIGN.md                 设计文档：为什么这样设计、决策记录、已知缺陷 K1–K13（215 行）
├── LICENSE                   MIT 原文，版权归 earthtojake/text-to-cad
├── README.md                 ← 本文件：总览与文件索引
├── icon.png                  技能图标（深蓝底 + 蓝紫线框 L 型支架，1024×1024）
├── assets/                   three.js 0.160 打包产物（GLTFLoader / three.module.min.js）
├── scripts/                  执行层
│   ├── t2c.py                 构建 / 导出 / 校验 / 投影 / 图纸 / FEA 编排（1813 行，8 个子命令）
│   ├── fea_worker.py          FEA 独立子进程：netgen 网格 → CalculiX → dat 解析 → 云图（295 行）
│   └── setup.sh               幂等装环境，认 PIP_INDEX_URL（68 行）
├── references/               知识层：建模配方与判读口径（5 份 / 296 行）
│   ├── build123d-cookbook.md  建模配方 + 0.13 vs 0.9 版本差异表（读网上教程前必看）
│   ├── manufacturing-checks.md 工艺规则（打印/CNC/钣金/注塑）与自检脚本写法
│   ├── engineering-drawing.md 图纸命令、孔标注判据、Sheet/View API、审图清单
│   ├── fea.md                 study 字段、材料表、结果判读、报告口径
│   └── troubleshooting.md     报错对照表
└── examples/                 可跑样例，每个都能直接执行（10 个 / 1296 行）
```

### 3.1 脚本 `scripts/`

| 文件 | 职责 |
|---|---|
| `t2c.py` | 全部执行逻辑：`doctor` / `build` / `snapshot` / `view` / `convert` / `draw` / `faces` / `fea`。不认识任何建模配方，只认 `PARAMS + build()` 契约。 |
| `fea_worker.py` | 因 **OCP 与 netgen 自带 OpenCASCADE 同进程 import 会段错误（exit 139）** 而拆出的独立进程；主进程只导 STEP 与解析面引用，两边用 JSON CLI 通信。 |
| `setup.sh` | 选 3.10–3.13 的 Python → 建 venv 于 `~/.workbuddy/tools/text-ai3dbuild/.venv` → 装 build123d / ezdxf / netgen 等依赖，并从 unpkg 下载 JS 资产到 `assets/`。 |

根目录的 `assets/` 放查看器内联用的 three.js 模块产物（`three.module.min.js` / `GLTFLoader.module.js`），由 `setup.sh` 下载、`t2c.py` 内联进 `.html`，使查看页单文件双击可用、运行时零依赖。放在根目录而非 `scripts/` 之下，是为了满足 Skill 包「根目录 / 二级目录 / 文件」两级结构约束。

### 3.2 参考资料 `references/`

| 文件 | 内容 |
|---|---|
| `build123d-cookbook.md` | 常用建模配方 + **版本差异表**（本机 0.13，网上教程多按 0.9 写，`bd.shell` 等写法会直接报错） |
| `manufacturing-checks.md` | 各工艺的规则与自检脚本 |
| `engineering-drawing.md` | 图纸命令、孔标注判据、Sheet/View API、审图清单 |
| `fea.md` | 材料数值表、结果判读、报告口径（必须声明「初筛 + 公称材料 + 未覆盖工况」） |
| `troubleshooting.md` | 常见报错对照 |

---

## 4. 示例库 `examples/`

每个示例都能直接 `build`，按难度从「最小板件」递增到「机构 + 造型」：

| 文件 | 行数 | 演示什么 |
|---|---|---|
| `cut_plate_2d.py` | 27 | 纯 2D 轮廓 → `--formats dxf` 激光切割图 |
| `bracket.py` | 30 | 最小板件：BuildPart 构建器、R 角、孔阵列（孔必须 `SUBTRACT`） |
| `enclosure.py` | 31 | 抽壳：`bd.offset(solid, amount=-wall, openings=面)` |
| `flange.py` | 40 | 回转体：半剖轮廓 → `revolve`、螺栓孔阵列 |
| `assembly.py` | 50 | 多零件：`build()` 返回命名 dict，用 `Pos()` 摆位 |
| `phone_case.py` | 119 | 薄壁护套：手挖内腔做前唇倒扣、六向开孔、打印姿态反推设计 |
| `phone_stand_tilt.py` | 138 | 可调结构：双夹板摩擦铰链 + M5 螺杆兼作转轴/锁紧，角度扫描验干涉与重心 |
| `palace_hall.py` | 149 | 建筑尺度：重檐庑殿顶 + 三层台基（12 件），举折凹曲面 loft、相切实体 Compound |
| `planetary_gearbox.py` | 214 | 传动件：真渐开线齿廓逐点生成、内齿圈偏半齿距、按运动学验啮合（7 件） |
| `gel_blaster.py` | 498 | 机构 + 造型：侧影拉伸抽壳做长条机身、弹簧活塞气动链、贴合曲面的甲片装饰层（15 件） |

三份「重头戏」各有不可替代的现场证据：`palace_hall.py` 覆盖曲面 loft + 多部件 + 相切装配；`planetary_gearbox.py` 的价值在于**相位算错完全看不出来**，必须靠布尔交集验共轭；`gel_blaster.py` 把「机构配合怎么验」（行程三位、55 对布尔交集）和「装饰做成可复用壳层切片法」放在一起。

---

## 5. 项目工作区 `~/program/text-ai3dbuild/`

### 5.1 `src/` — 模型脚本（7 个）

| 文件 | 模型 | 备注 |
|---|---|---|
| `phone_stand.py` | 固定倾角手机支架 | 86×88×96 |
| `iphone17_case.py` | iPhone 17 手机壳 | 已收进 `examples/phone_case.py` |
| `phone_stand_tilt.py` | 50°–74° 连续可调支架 | 已收进 `examples/`，X 向不重叠实现零干涉 |
| `planetary_gearbox.py` | 单级行星减速箱 | m=1.5、18-27-72、i=5.0，已收进 `examples/` |
| `palace_hall.py` | 重檐庑殿大殿 | 完整形制（比 example 多鸱吻/斗拱/栏杆等），149 行为精简版 |
| `gel_blaster.py` | XENO-7 水弹枪 | 15 件，与 example 同源 |
| `xeno_hand.py` | **XENO-H 仿生机械手** | 最新作品：9 件 / 14 个可动铰链 / 242 cm³ / PLA 300 g；MCP-45·PIP-60·DIP-70 抓握姿态零干涉 |

### 5.2 `out/` — 生成物（约 88 MB）

按模型分命名，每类产出固定几种格式：

- **交付格式**：`.step`（给工厂继续编辑）、`.stl` / `.3mf`（3D 打印）、`.glb`（网页预览）、`.pdf`（工程图纸）、`.html`（可旋转查看器）、`.png`（隐线投影图 / FEA 云图）
- **分件目录**：`gb_parts/`（XENO-7 的 15 件）、`hand_parts/`（XENO-H 的 9 件），每件都有 `.step` + `.stl`
- **验证截图**：`tilt_-12/0/12.png`、`gb_explode.png`、`hand_open.png` / `hand_grip.png` / `hand_explode.png` 等姿态与爆炸图

> GLB 是唯一例外：导出时换成米、Y 向上（glTF 标准），查看器再乘 1000 显示回 mm。

---

## 6. CLI 速查

所有命令都是 `python3 ~/.workbuddy/skills/text-ai3dbuild/scripts/t2c.py <cmd>`：

| 命令 | 作用 |
|---|---|
| `doctor` | 环境与版本自检 |
| `build model.py [--out DIR] [--name N] [--formats step,stl,glb,3mf,dxf] [--set k=v] [--density 2700] [--view iso] [--no-snapshot] [--no-viewer]` | 构建 + 导出 + 校验 + 出图 |
| `snapshot model.py -o a.png [--view top] [--size 1600x1200]` | 单张隐线投影图（HLR，可见边实线/不可见边虚线） |
| `view model.py\|part.glb -o a.html` | 可旋转查看页：7 视角 + 线框/边线/网格/自动旋转/复位 |
| `convert part.step part.stl` | STEP → STL/3MF/GLB |
| `draw model.py\|part.step -o a.pdf [--sheet A3] [--holes auto] [--part-number …]` | 工程图纸 PDF |
| `faces model.py\|part.step [--occurrence REF]` | 列每个面的 ref / 面积 / 中心（写 FEA study 用） |
| `fea model.py\|part.step --fix REF --load REF:Fx,Fy,Fz [--material KEY] [-o DIR]` | 线性静力校核 |

网格精度：`--tolerance` 是弦高（mm），`--angle` 是**弧度**（0.1 rad ≈ 5.7°，默认 0.3）。配合面取最小间隙的 1/10；大件显式给大 `--tolerance` 防止三角面数爆掉。

---

## 7. 模型脚本契约

执行器只认这几条，`examples/` 里每个文件都是范例：

- `PARAMS` 字典 + `build()` 函数；`build()` 无参数或全部显式默认参数。
- `PARAMS` 的键被 `--set k=v` 覆盖；从签名反推 PARAMS 是推荐写法（单一数据源，见 `palace_hall.py` 末行）。
- 返回值可以是：单个 `bd.Shape` / `bd.Compound` / `{名字: shape}` / `[(名字, shape)]`；装配体每件设好 `.label` 与 `.color`（STEP 保留零件名与颜色）。
- 纯 `bd.Sketch`（z=0）是 2D 切割件，导出配 `--formats dxf`。
- **布尔运算会丢 `.label` / `.color` → 所有布尔做完再设。**

关键纪律（完整 13 条见 SKILL.md §建模纪律）：草图里画孔必须 `mode=bd.Mode.SUBTRACT`；先选择后倒角；空结果不报错要用 `.solids()` 查；共面相减会留非流形内壁；**不要为了让 build 通过而删特征——那是换了设计，要说明。**

---

## 8. 上游对照与许可

本技能把 text-to-cad 的知识层与本机执行层重新组装：

- 上游用常驻服务（FIFO + 文档服务）管理模型状态、浏览器实时跟随；本技能改成无服务的批量 CLI，适合无人值守跑。
- 已接入工程图纸（cad.eng_drawing）与线性静力 FEA（cad._internal.fea + netgen + CalculiX 2.23），都在本进程/子进程内跑。
- 未接入（仍在 `~/.workbuddy/tools/text-ai3dbuild/skills/`）：pcb（KiCad）、render（Blender）、print3d（OrcaSlicer）、sendcutsend、robot-simulation。

许可证：MIT，原始版权归 earthtojake/text-to-cad 所有，见 `LICENSE`。
