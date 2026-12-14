# XRD Analysis

一个面向 Codex 的粉末 X 射线衍射（XRD）分析技能。它可以读取常见的
CSV、TXT、XY、DAT 和 XRDML 数据，完成背景扣除、衍射峰识别、峰参数计算，
并生成适合报告或论文使用的 SVG 叠图。

脚本只使用 Python 标准库，无需安装 NumPy、SciPy 或 Matplotlib。

## 功能

- 自动识别常见 2theta / intensity 数据列，也支持指定列名或列索引
- 多曲线自动归一化与垂直偏移，快速生成 XRD 叠图
- Savitzky-Golay 平滑
- SNIP 或线性背景扣除
- 峰位、相对强度、峰宽（FWHM）和 d 值计算
- 基于 Scherrer 方程的表观晶粒尺寸估算
- 参考峰标注，用于与标准卡片或已知物相进行对照
- 输出 SVG、处理后数据、完整峰表和 JSON 摘要

## 支持的数据格式

| 格式 | 支持情况 |
| --- | --- |
| CSV | 支持，自动识别分隔符和数值列 |
| TXT / XY / DAT | 支持空格、Tab、逗号或分号分隔的数值数据 |
| XRDML | 支持读取 `positions` 与 `counts` 数组 |
| 仪器二进制格式 | 不支持 `.raw`、`.brml` 等格式，需先导出为文本或 XRDML |

默认假设横轴为散射角 `2theta`（单位为度），射线为 Cu K-alpha
（`λ = 1.5406 Å`）。使用其他靶材或单位时，应通过命令行参数修改或先转换数据。

## 安装

将仓库克隆到 Codex 的技能目录，并确保文件夹名为 `xrd-analysis`。

PowerShell：

```powershell
git clone https://github.com/eeaecae/skill.git "$env:USERPROFILE\.codex\skills\xrd-analysis"
```

Bash：

```bash
git clone https://github.com/eeaecae/skill.git "${CODEX_HOME:-$HOME/.codex}/skills/xrd-analysis"
```

安装后重新打开一个 Codex 对话，即可通过 `$xrd-analysis` 调用。

## 在 Codex 中使用

直接把数据文件和需求告诉 Codex：

```text
使用 $xrd-analysis 分析 data/control.csv 和 data/annealed.csv，
样品标签为 Control、Annealed，生成叠图、峰表和摘要。
```

Codex 会先检查数据列和角度范围，再根据数据质量调整平滑、背景扣除和寻峰参数。

## 命令行使用

仓库根目录下直接运行：

```bash
python scripts/xrd_analyze.py \
  data/control.csv data/annealed.csv \
  --labels Control Annealed \
  --title "XRD patterns before and after annealing" \
  --out-dir results \
  --prefix annealing \
  --show-raw \
  --show-baseline \
  --annotate-peaks
```

常用选项：

| 参数 | 作用 | 默认值 |
| --- | --- | --- |
| `--x-column` / `--y-column` | 指定列索引或表头名称 | 自动识别 |
| `--wavelength` | X 射线波长，单位为 Å | `1.5406` |
| `--normalize` | 归一化方式：`max`、`minmax`、`none` | `max` |
| `--offset` | 多条曲线的垂直间距 | 多条时自动偏移 |
| `--smooth-window` | Savitzky-Golay 平滑窗口；`1` 表示关闭 | `5` |
| `--baseline` | 背景扣除方式：`snip`、`linear`、`none` | `snip` |
| `--snip-iterations` | SNIP 背景迭代宽度 | `25` |
| `--peak-prominence` | 最小峰突出度，相对于单条曲线最大值 | `0.08` |
| `--min-peak-height` | 最小峰高，相对于单条曲线最大值 | `0.02` |
| `--min-peak-distance` | 相邻峰的最小角度间隔 | `0.15°` |
| `--scherrer-k` | Scherrer 形状因子 `K` | `0.9` |
| `--reference-csv` | 参考峰 CSV 文件 | 无 |

完整选项可通过以下命令查看：

```bash
python scripts/xrd_analyze.py --help
```

## 参考峰文件

参考峰 CSV 至少需要一列位置，可选物相标签和相对强度：

```csv
position,label,intensity
28.54,Cu PDF 04-0836 (111),100
47.48,Cu PDF 04-0836 (220),55
56.41,Cu PDF 04-0836 (311),25
```

运行分析时通过 `--reference-csv reference.csv` 加载。参考峰位置应使用与实验
数据相同的 X 射线波长。

## 输出文件

指定 `--out-dir results --prefix annealing` 后会生成：

| 文件 | 内容 |
| --- | --- |
| `annealing.svg` | 出版物风格的矢量 XRD 叠图 |
| `annealing_processed.csv` | 原始数据、平滑曲线、背景线和扣除背景后的曲线 |
| `annealing_peaks.csv` | 峰位、相对强度、FWHM、d 值和表观晶粒尺寸 |
| `annealing_summary.json` | 分析参数、数据范围和峰分析摘要 |

## 峰参数

对于 Bragg 角 `θ = 2theta / 2`，脚本使用以下公式：

```text
d = λ / (2 sin θ)
B = K λ / (β cos θ)
```

其中 `d` 为晶面间距，`B` 为表观晶粒尺寸，`β` 为换算为弧度的 FWHM。
Scherrer 结果依赖形状因子、仪器展宽和应变模型，不能直接视为真实晶粒尺寸。

## 结果解释边界

- FWHM 来自扣除背景后曲线的半高宽插值，重叠峰或靠近边界的峰可能不可靠。
- Scherrer 尺寸默认未校正仪器展宽、微应变、择优取向和样品位移。
- 仅凭若干峰位不能完成可靠的物相鉴定。
- 物相鉴定应结合完整衍射峰组、相对强度、数据库卡片或真实参考峰。
- 堆叠图进行了逐谱归一化和垂直偏移，不应用图中的纵轴高度比较绝对计数。

更详细的解释流程和注意事项见
[references/interpretation.md](references/interpretation.md)。

## 仓库结构

```text
.
├── SKILL.md
├── agents/
│   └── openai.yaml
├── references/
│   └── interpretation.md
└── scripts/
    └── xrd_analyze.py
```

- `SKILL.md`：Codex 使用此技能时遵循的工作流程。
- `scripts/xrd_analyze.py`：数据解析、前处理、寻峰、计算和 SVG 绘图。
- `references/interpretation.md`：XRD 峰参数、物相鉴定和结果报告指导。
- `agents/openai.yaml`：技能显示名称、简介和默认调用提示。
