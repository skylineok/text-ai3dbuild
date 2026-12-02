# 报错对照表（troubleshooting）

| 症状 | 根因 | 处理 |
|---|---|---|
| `缺少 build123d 运行环境` | venv 不存在或损坏 | 重跑 `scripts/setup.sh`（幂等） |
| `缺少 build123d` 且 doctor 也失败 | 系统无 3.10–3.13 python | 装一个再跑 setup.sh；OCP 轮子尚未覆盖 3.14+ |
| 进程段错误（exit 139）且同时用了 netgen | **OCP 与 ngsolve/netgen 自带的 OpenCASCADE 不能同进程共存（K8）** | 已由架构规避：fea 在 fea_worker.py 子进程跑；不要在加载了 build123d 的进程里 import netgen |
| `Face can only be created with closed wires` | 0.13 构建器内 pending 边首边被翻转，Wire.combine 判不开 | 在构建器外构 Face 再 `insert()` 进草图，见 cookbook |
| `offset Error, an alternative kind may resolve` | 先打孔后抽壳，孔壁与内腔面相切 | 改成先抽壳后打孔（enclosure.py） |
| `loft() takes from 0 to 4 positional arguments` | 0.13 的 loft 收一个可迭代 | `bd.loft(sk_list)` |
| `export_stl() got an unexpected keyword 'ascii'` | 0.13 没有该关键字 | 去掉 ascii 参数 |
| `PARAMS 键 'x' 不在 build() 签名中` | PARAMS 与签名分叉（D4 的已知代价） | 把签名补上默认参数，或删掉 PARAMS 键 |
| 报告 `volume_mm3: 0` | 布尔相减把实体切光（纪律 3） | 检查刀具尺寸/位置；`.solids()` 计数 |
| 报告 `cyl_faces` 比孔数少 | 草图圆没写 `mode=bd.Mode.SUBTRACT`（纪律 6） | 补上，圆只是叠上去不出孔 |
| `网格不闭合（N 条开边界）` | 零厚度片体 / 共面相减非流形（纪律 13） | 刀具 offset 外扩再减；或外挑量写进 loft 剖面 |
| 尺寸对但形状朝下 | 顺时针 Polygon 朝 -Z 拉伸（纪律 7） | 逆时针给点，或 `extrude(amount=.., dir=(0,0,1))` |
| 旋转后位置丢了 | `.located()` 覆盖了旋转（纪律 5） | 用 `.moved()` 叠加 |
| Box 位置不是从角开始 | 0.13 默认居中（K1 修正） | 要角对齐用 `align=(bd.Align.MIN,)*3` |
| fillet 报相切链失败 | 倒角链跨相切边（纪律 9） | 改轮廓斜切或分段倒角 |
| 放样曲面鼓包几十毫米 | 截面不等距/不等特征数（纪律 8） | 删多余截面，等距重排 |
| 大模型导 GLB 卡十几分钟 | 默认容差对大件过细（K3） | `--tolerance 20` 起步 |
| HLR 图一片空白 | 光滑曲面无特征线（D5 代价） | 看 .html 着色视图确认曲面存在 |
| `fea`: `未找到 CalculiX` | ccx 不在 PATH | `brew install calculix` / `apt install calculix-ccx` |
| `fea`: 反力与施加力不平衡 | 面包围盒选到了多余节点 | 换更小的平面做 fix/load；或调 `--mesh-size` |
| 查看器显示 three.js 资产缺失 | assets 没下载成功 | 重跑 setup.sh 第 4 步 |
| 查看器只剩 HUD、3D 全黑 | 旧版用 `data:` URL 作模块源被宿主拦截（K12） | 重新 build 生成 .html；新版已内联为普通脚本 |
| 查看器一直显示「加载中」，无任何提示 | 内联脚本解析期报错，`onerror` 还没绑定（K13，变量撞名） | 重新 build；排查时用 `node --check` 校验整段脚本 |
| `2D 图形：交付物是 DXF` | build() 返回了 Sketch | 这是提示不是错误；要 3D 就 extrude |
| 多零件装配全是蓝紫色，自定义颜色无效 | `part_color` 读 `Color.red` 抛异常被吞（0.13 的 Color 只暴露 `.wrapped`，且值是线性 RGB） | 已在执行层修复（`_color_rgb` + 线性→sRGB）；旧产物重新 build 即可 |
| 圆角/圆孔变成几个大平面 | `--angle` 单位是弧度，写 5 等于 286° | 用 `--angle 0.1`（≈5.7°） |
| 多实体相加减，某个实体无声消失（不报错、valid 仍 True） | 两个实体只相切于一点/一线时，OCC 的 fuse 会把它当退化结果丢掉。实测：正脊 + 垂脊 `box + loft` 后包围盒只剩正脊 | 相切装配改用 `bd.Compound(children=[...])`，导出时仍是同一零件；真需要并集就先做出实体重叠再 fuse |
| 细节构件小到看不见、体积算出 0 | 毫米模型里按米写了细节常数（栏杆 0.24 当成 240 mm 用，实际是 0.24 mm），布尔不报错 | 检查包围盒：细节件 z 跨度应是 mm 量级；统一单位再重建 |
| 内啮合齿轮装不进：行星轮与内齿圈干涉，但齿形公式算出来是对的 | 齿形没错，**相位**错了。内齿圈必须以齿槽对着啮合线建，即整体偏半个齿距 π/z | 扫一遍相位再用布尔交集定：偏 0 齿 232 mm³、1/4 齿 122 mm³（两侧对称）、1/2 齿 0。偏半个齿距就对了 |
| 齿轮装配看不出对不对 | 只看渲染图判别不了共轭性 | 按运动学关系转几个位姿（ω_s·z_s=(z_s+z_r)·ω_c）逐个 `a & b` 求交，全为 0 才算真啮合；顺便验证了传动比 |
