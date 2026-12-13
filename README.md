# villa-design-skills
一个房屋设计的skill
 1. 这是什么

一套**方案阶段**的农村自建别墅 2D/3D 设计与出图工具链，纯 Python 标准库、无第三方依赖。
几何唯一真源是 `spec.json`；平面、立面、3D、外观渲染、配筋全部由它推导，不允许后期美化挪动。
人和脚本各管一段：脚本只做顺序、交接、门控、哈希校验，设计判断与确认全部由人做。

**所有交付都是方案级示意**，不替代施工图、结构计算书与报建审批。

## 2. 文档索引

| 文件                                                 | 内容                                                                                                     |
| ---------------------------------------------------- | -------------------------------------------------------------------------------------------------------- |
| **`README-rural-villa-suite.md`**                    | **完整说明书**：技能清单、S1→S6 流程与数据流、8 组确认门与退出码、目录速查、改进记录、快速上手、免责边界 |
| `文献清单-rural-villa-suite.md`                      | 去重分级文献总表：A 规范图集 / B 学术理论 / C 方法学背景 / D 行业与地方调研，附「文献→代码阈值」溯源     |
| `docs/01-帕拉第奥文献要点审核稿.md`                  | 本轮融合的原始文献要点提炼                                                                               |
| `docs/02-空间句法融合可行性分析.md`                  | 实测 5 张平面图后的技术可行性、回归风险与分阶段方案                                                      |
| `docs/03-空间句法报告样例.md`                        | 改进后自动生成的 `space-syntax.md` 样例                                                                  |
| `docs/syntax-probe.py`                               | 只读指标探针（可复跑 C / CV / iRRA / 环路 / 深度）                                                       |
| `docs/04-民用房屋给排水文档调研审阅稿.md`            | 给排水规范体系调研（GB 55038/55020 强条、四级文献清单、落地建议）                                        |
| `rural-house-plumbing/SKILL.md`                      | **新增**：给排水校核与出图技能的运行时说明（六问、检查项、绘图、边界）                                   |
| `rural-house-plumbing/examples/plumbing-graph-demo/` | villa 给排水示意图样例（场地总平 + F1 点位 + 汇总 HTML）                                                 |

各技能自身的 `SKILL.md` 是运行时唯一权威说明；`references/` 为阈值与规范出处。

## 3. 目录结构

```
skills V2/
├── README.md                      ← 本文件（仓库入口）
├── README-rural-villa-suite.md    ← 完整说明书
├── 文献清单-rural-villa-suite.md
├── docs/                          ← 改进过程文档（不参与技能运行）
├── rural-yard-brainstorm/         ① 需求收敛
├── rural-house-2d/                ② 核心枢纽：2D 出图 + 自检 + 句法诊断
├── rural-house-plumbing/          给排水底线校核 + 方案示意图（独立旁支，不进流水线、不碰票据）
├── rural-villa-exterior/          ③ 外装与庭院外观
├── rural-villa-3d/                ④ 3D 模型
├── rural-villa-render/            ⑤ 写实渲染工作台
├── rural-villa-rebar/            ⑥ 方案级配筋示意
├── rural-villa-pipeline/          顺序编排唯一入口（含 status/gate/run/rewind）
└── arch-2d-design/               方法学旁支，不串在流水线上
```

`examples/` 内的 `out/` 是**已签核的交付样例**（SVG / PNG / HTML / CSV），属于快照的一部分，不被忽略。

## 4. 安装 / 使用

把 9 个技能目录整体复制回 WorkBuddy 用户级技能目录即可（同名目录需自行确认是否覆盖）：

```bash
cp -r "skills V2"/rural-*  ~/.workbuddy/skills/
cp -r "skills V2/arch-2d-design"  ~/.workbuddy/skills/
```

从零设计请说「从头设计一栋别墅 / 走完整流程」，由 `rural-villa-pipeline` 从 ① 起步；
已有 `spec.json` 只出 2D 图，走 `rural-house-2d` 的 S6.0 两道确认门再执行 `render.py`。

```bash
# 出图自检（不出图，只回报检查结论）
python rural-house-2d/scripts/render.py --spec <项目>/spec.json --out <项目>/out/2d --check-only

# 空间句法诊断（每次 render.py 运行也会自动写 space-syntax.md）
python rural-house-2d/scripts/space_syntax.py --spec <项目>/spec.json --out <项目>/out/2d/space-syntax.md

# 流水线状态
python rural-villa-pipeline/scripts/pipeline.py status --project <项目目录>
```

**启用句法告警**（默认关闭、零回归）：在 `spec.json` 顶层加 `"syntax": {"warn": true}`。
注意：开启后所有已签核项目必须重新 `preview → 确认 → sign`。
