# FEA（fea 子命令）：study 字段、材料表、结果判读、报告口径

## 命令

```bash
# 1. 列面，拿到 ref
python3 ~/.workbuddy/skills/text-ai3dbuild/scripts/t2c.py faces src/part.py
# 2. 求解
python3 ~/.workbuddy/skills/text-ai3dbuild/scripts/t2c.py fea src/part.py \
  --material al6061 --fix "bracket/face 13" --load "bracket/face 2:0,-400,0" -o out/fea
```

依赖：netgen（venv 内随 ngsolve 安装）+ CalculiX 二进制（ccx）。
任一缺失时 fea 会结构化报错并给安装指引，不会用假数据替代。

### 求解器安装（按平台）

| 平台 | 安装 | 备注 |
|---|---|---|
| macOS | `brew install calculix` | — |
| Linux | `sudo apt install calculix-ccx` | — |
| Windows | `conda install -c conda-forge calculix`，然后 `conda activate` 让 `ccx.exe` 进 PATH | 推荐 conda-forge 预编译包；或下载 CalculiX Windows 二进制，把 `bin/` 加入 PATH |

Windows 下 netgen 仍由技能 venv 的 ngsolve 提供，安装走 `setup.ps1`（venv 解释器是 `Scripts/python.exe`）。
`t2c.py` 的 `_find_ccx()` 会额外扫描 `~/calculix/bin`、`~/AppData/Local/calculix/bin`、
`%CONDA_PREFIX%/Library/bin` 兜底。找不到时 fea 直接结构化报错，**不要用假应力/假位移替代**。

## 前置链路

1. 模型（.py 或 .step）→ 临时 STEP → netgen 二阶四面体（C3D10，maxh ≈ 对角线/20）。
2. `--fix` / `--load` 的面引用格式 `name/face N`，与 `faces` 子命令输出一一对应。
   面选择按「面的包围盒 + 1% 容差」筛节点——**加载/固定面请选平面**，选曲面或
   与其他面共包围盒时会混入多余节点。
3. 载荷是总力（N），按加载面节点均分（集中力近似，不是真实压强分布）。
4. 固定面全约束 1–3 平动。

## 材料（公称值，mm-N-MPa 单位制）

| key | 材料 | E (MPa) | ν | ρ (t/mm³) | 屈服 (MPa) |
|---|---|---|---|---|---|
| al6061 | AL 6061-T6 | 68900 | 0.33 | 2.70e-9 | 276 |
| al7075 | AL 7075-T6 | 71700 | 0.33 | 2.81e-9 | 503 |
| steel | Q235 / A36 | 200000 | 0.30 | 7.85e-9 | 250 |
| steel304 | SUS304 | 193000 | 0.30 | 7.90e-9 | 205 |
| ti6al4v | Ti-6Al-4V | 113800 | 0.342 | 4.43e-9 | 880 |
| pla | PLA 打印件 | 3200 | 0.36 | 1.24e-9 | 60 |
| petg | PETG 打印件 | 2100 | 0.41 | 1.27e-9 | 50 |
| abs | ABS | 2200 | 0.35 | 1.05e-9 | 40 |
| pa12 | PA12 尼龙 | 1600 | 0.39 | 1.01e-9 | 45 |

## study 输出字段

| 字段 | 含义 |
|---|---|
| results.max_von_mises_mpa | 峰值 von Mises（全部积分点取最大） |
| results.safety_factor | 屈服 / 峰值应力；<1 即超屈服 |
| results.max_displacement_mm | 位移模长峰值 |
| results.reaction_N | 固定面反力合力 |
| results.force_balance_ok | 反力 vs 施加力（≤5% 偏差为 True）—— False 时结果存疑，先查面选择 |
| findings | 自动判读（≥3 通过 / 1.5–3 偏紧 / <1.5 失效风险） |
| files.stress_png / displacement.png | 云图，变形已放大（放大倍数写在图内），看趋势不看绝对值 |
| caveats | 固定四条免责口径，交付时必须复述 |

## 报告口径（对外说话的模板）

> 这是线性静力初筛：材料用公称值，载荷按节点均分；没算振动、屈曲、疲劳、
> 冲击、滑动接触、热与大变形。安全系数 ≥3 只说明这一种工况下安全余量足够，
> 不等于设计通过。

## 常见坑

- 应力集中在固定/加载约束点上，峰值虚高——看云图里的「远场」水平判断。
- 网格太粗（maxh 大）会漏峰值；`--mesh-size` 收一半重跑一次，结果变化 >15% 就还不收敛。
- 装配体按粘接处理（多零件一体传力）——真实螺栓连接刚度低于粘接，结果偏乐观。
