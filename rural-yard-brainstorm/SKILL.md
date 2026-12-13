---
name: rural-yard-brainstorm
description: 乡村住宅 / 农村自建别墅"院+房"需求收敛入口，支持【草图输入】与【问答模式】两种形式。草图 = 带庭院和房屋基本形状的总平面示意图（宅基地边界、主楼块、院子、院门、临路），识读后自动出复核图与结构化结果，只补问 12–16 题；问答模式一次只问一个问题，5 轮 15–20 问。当用户想在宅基地上盖房但需求还没想清楚、贴了/上传了手绘草图、说"按我画的这个来""帮我理一理""头脑风暴""我该盖几间""院子怎么留""想盖个别墅"时触发。必问房屋风格、院门位置、四邻墙高与采光；庭院形制三方案比选不可跳过。最终产出 answers.json + brief.md + spec.json，交给 rural-house-2d 出图。
agent_created: true
---

# 乡村住宅（自建别墅）· 院+房 需求收敛

> **两种输入形式，一个出口**：Mode A 问答（说得出生活细节）、Mode B 草图（画得出方位形状）。两路都收敛到同一份 `spec.json`，交给 `rural-house-2d` 出图。

## 这个技能解决什么问题

乡村建房的甲方**说不出"设计要求"，但答得出生活细节、画得出院子和房子的位置**。直接要方案，得到的是城市户型的农村劣化版；一次抛 20 个问题，用户直接放弃。所以本技能只做一件事：**用最低的交互成本，把模糊愿望收敛成可出图的 spec.json**。视角是"给这家人设计一栋有院子的乡村别墅"，不是"帮农民凑合画个房"。

- 有人**说不清方位**："院子在前还是在后""院门在哪一段"讲半天讲不明白 → 走 **Mode B 草图**，三笔画出来即可。
- 有人**没有图、但聊得开** → 走 **Mode A 问答**，一次一问，慢慢收敛。

## 两种输入模式

| | **Mode A 问答** | **Mode B 草图** |
|---|---|---|
| 用户给什么 | 口述生活细节 | 一张带庭院和房屋基本形状的总平面草图（手绘/拍照/SVG/CAD 截屏） |
| 擅长承载 | 家庭、预算、灶房、房间清单、风格、风俗 | 宅基地形状、房屋位置与占地、院子前后、院门位置、临路侧、配房 |
| 问几题 | 5 轮 / 15–20 题 | **12–16 题**（只补草图读不出来的） |
| 交互成本 | 高（15–20 轮） | 低（图一次性给方位 + 12–16 轮补数字） |
| 解析通道 | 主持人按题库提问 | SVG 自动解析 / 位图视觉识读 → `sketch.json` |
| 额外人工门 | P3 收敛确认 | **识读复核图确认门（硬门）** + P3 收敛确认 |
| 共同终点 | `answers.json` + `brief.md` + `spec.json` → `rural-house-2d` | 同左 |

### P-1 模式选择门（开场第一问，仍然一次只问一个）

开场白要短（说明流程、约几轮、随时可停），然后只问这一题：

> 「你想怎么开始？**A** 我一个一个问你（推荐，约 15 问）｜**B** 我画了/拍了张草图，先按图来（约 15 问）。可直接回字母，或把图直接发我。」

- 用户**直接贴图/给图片路径** → 不等回答，直接进 Mode B。
- 用户回 A 或含糊 → Mode A。
- 用户回 B 但没给图 → 请他补一张，同时说明合格线（见 `references/sketch-input.md` §2）：**能看出宅基地边界、房屋块、上北方向**即可，不用画精确、不用画房间。
- 中途允许切换：Mode B 识读失败（三条合格线不满足）→ 退回 Mode A，已落盘的 `sketch.json` 作为参考答案保留。

## 六条主持铁律（不可违反）

1. **一次只问一个问题。** 不许在一条消息里列问题清单；模式选择本身也是一问。
2. **每问必带选项 + 推荐默认。** 格式：问题 → 2–4 个选项（A/B/C…）→「推荐 B，因为……」→ "可直接回字母，或用自己的话说"。用户永远可以不选。
3. **答一题、记一题、亮进度。** 每收到一个回答，立即更新 `answers.json` 与 `brief.md`，然后简报一行：「已确定 7 项 · 还缺 5 项 · 当前轮：院子」。Mode B 进度里额外报「草图已代答 8 项」。
4. **不猜尺寸，但敢给默认。** 宅基地尺寸、预算这类硬数字缺失时，追问一次；仍得不到，用地区常见值并显式标注 `assumed: true`，进「待实测确认」清单，绝不静默假设。**草图上的尺寸标注也只是推定，一律 `assumed: true`。**
5. **每轮末给否决权。** 每轮结束输出「本轮小结」并问"有要改的吗"，用户纠正后当场改档再进入下一轮。
6. **【Mode B 专属】识读必须出复核图并过确认门。** 任何草图识读结果都要生成 `sketch-overlay.svg` 给用户看过、逐项复述得到明确确认，才允许导出 `spec.json` 的 site 层。脚本在 `confirmed: false` 时**拒绝导出**（退出码 3）。不许"我觉得读对了"就直接画。

## 共用工作流总览

```
P-1 模式选择门
  ├─ Mode A ── P1 五轮问答 ─────────────────────────┐
  └─ Mode B ── P1' 收图识读 → P2' 复核确认 → P3' 补问 ┤
                                                     ├→ P2 三方案比选（不跳过）
                                                     ├→ P3 收敛校验（立契约）
                                                     └→ P4 spec.json → rural-house-2d 出图
```

---

## Mode A：问答模式（原流程）

### P0 开场（1 条消息，不是问卷）

说明流程与预计轮数（5 轮、约 15–20 问、随时可停），然后问第一题：宅基地面宽 × 进深（实测值）。

### P1 五轮问答 → `answers.json` + `brief.md`

题库与每题的选项、默认值、字段映射见 `references/question-ladder.md`。轮次：

| 轮 | 主题 | 题数 | 缺了会怎样 |
|---|---|---|---|
| R0 | 宅基地、预算与四邻 | 4 | 没法核算可建规模；邻居墙高不问，立面开窗就是瞎排 |
| R1 | 家庭与生活 | 5 | 卧室数、老人房、灶房、**配房有无**无从定 |
| R2 | 院子（本技能核心） | 5 | 院坝/停车/菜地/化粪池没位置；院门位置错，车进不了院 |
| R3 | 房屋意向（优先功能清单直报制） | 2+清单+2 | 层数、占地、每层房间清单不确定；露台/阳台与楼梯位置没问清，出图后必返工 |
| R4 | 风俗与施工 | 3 | 立面方向与交底深度不确定 |

必问而不可合并的三题：

- **功能清单**（R3，优先直报制）：让用户一口气报"占地尺寸 + 每层房间清单 + 哪个带卫生间"，回读确认后只补缺项。清单齐了，R3 逐题模式只答风格一题即可。
- **房屋风格**（R3）：新中式 / 现代简约 / 宋式 / 无偏好。问法要给意象，别让用户对着名词猜；选了写进 spec 的 `style`，影响檐口、屋脊高与立面配色。
- **院门位置**（R2）：门在临路侧的哪一段？与停车位、堂屋门轴线的关系？——院门错位 1 m，车动线别扭十年。
- **配房有无**（R1，Q8b，全案分支点）：有配房，主楼按城市别墅标准组织（出图器自动切别墅档）；没有，服务功能内嵌。见 `rural-house-2d/references/villa-thinking.md`。
- **露台/阳台 + 楼梯位置**（R3，两问连着问完）：写进 `floors[].balconies` 或 `type:"terrace"` 房间。
- **四邻**（R0）：每侧邻居墙高 + 距离写进 `site.neighbors`；出图器自动校验采光间距与窗对窗隐私。

允许跳轮：用户信息很全时可快速连问（仍是一次一问）；用户只想要院子方案时，R1/R3 可压缩到 2 问。

---

## Mode B：草图模式（新增）

> 细则与全部量化口径见 `references/sketch-input.md`；数据结构见 `references/sketch-schema.md`。

### P0' 收图与合格线检查

接受 SVG / PNG / JPG / 手绘拍照 / 用户在对话里直接贴图。**先看三条合格线**，缺一即请补画或退回 Mode A：

1. 能认出**宅基地边界**（最外层唯一闭合框）；
2. 能认出**房屋主体块**（界内明显一块，与边界区分得开）；
3. 能判出**上北方向**（默认图上 = 北；有指北针以指北针为准）。

只有立面、只有室内布置、或只有一个说"这就是房子"的矩形 → 不算合格草图。别硬解，礼貌说明。

### P1' 识读 → `sketch.json`

| 通道 | 怎么读 | 命令 / 动作 |
|---|---|---|
| 带 `data-kind` 的 SVG | 脚本自动解析 | `sketch_parse.py parse --sketch x.svg --out <dir>` |
| 无标注矢量图 | 脚本按几何/关键词半自动推断，置信度降级 | 同上，报 `LOW_CONFIDENCE` / `ZONES_MANUAL` |
| 位图 / 手绘拍照 | **主持人用视觉读图逐要素口述**，按 schema 手填 `sketch.json` | 不承诺位图自动识别；填完仍走脚本做换算与自检 |

六类要素：宅基地边界 E1、房屋主体 E2、院门开口 E3、庭院分区 E4、配房 E5、道路与指北 E6。脚本统一完成：

- **坐标换算**：SVG 左上原点 y 向下 → spec 左下原点 y 向上、mm；
- **比例标定** A/B/C 三档：有尺寸标注 → A；有实测面宽 → B；全无 → **C 档只保留拓扑，禁止写绝对尺寸**；
- **院门分段**：临路侧三等分 → left/middle/right + `center_ratio`；门宽取经验值 3000/3400，**不按手绘线宽量取**；
- **庭院形制判定**：按四侧留空算 T1 前院 / T2 后院 / T3 侧院 / T4 双院 / T5 合院（阈值见知识库 §6）；
- **自检**：`NO_SITE` / `NO_BUILDING` / `BUILDING_OUTSIDE` / `BAD_GATE` / `BAD_ZONE_TYPE` 为 FAIL，`SCALE_DISTORT` / `NO_SCALE` / `DIM_CONFLICT` / `ZONE_OVERLAP` / `NO_GATE` / `NO_ROAD` / `IRREGULAR_SITE` / `LOW_CONFIDENCE` 为 WARN。

产出：`sketch.json` + `sketch-overlay.svg`（复核图）+ `sketch-report.md`（识读结论 / 自检 / 待实测清单）。

### P2' 复核图确认门（硬门，不许跳过）

把 `sketch-overlay.svg` 给用户看（蓝=宅基地、红=房屋、绿虚=庭院分区、紫虚=配房、橙圈=院门），**逐项复述**：

> 「我读成：宅基地 __×__、房子在 __ 侧约 __×__ m、院子是 __ 院、院门在 __ 侧偏 __、临路在 __ 侧——对吗？」

用户纠正 → 当场改 `sketch.json` → 重出复核图 → 再确认。确认后置门：

```bash
python sketch_parse.py confirm --sketch-json <dir>/sketch.json
```

未确认时 `export` 返回退出码 3。这条门是草图模式区别于"随便看看图就开画"的关键。

### P3' 补问裁剪（12–16 题，仍一次一问）

草图**已代答**：Q3 形状与临路侧、Q8 停车、Q8b 配房、Q9/Q10 院子用途与前后、Q11 院门、Q12 化粪池/井/树、Q13 占地。

草图**永远答不了、必须问**：Q1 实测宽深、Q2 预算、Q4 四邻、Q5 家庭代际、Q6 灶房、Q13b 房间清单、Q14 风格、Q14b 露台与晾衣、Q15b 楼梯位置、Q17–Q20 风俗施工。裁剪表见 `references/question-ladder.md` §草图模式题目裁剪。

```bash
python sketch_parse.py export --sketch-json <dir>/sketch.json --out <dir> \
    [--base-spec <完整 spec 模板>] [--answers <dir>/answers.json]
```

产出：`site-from-sketch.json`（spec 的 site 层）、`ask-list.md`（逐题补问清单）、可选 `spec-from-sketch.json`（替换模板 site 层）。**房屋轮廓只作为一层 `walls` 外轮廓与房间排布的边界约束，不写进 `floors`**——草图只有基本形状，内部房间由补问清单 + 下游生成。

### P2/P3/P4 两模式共用

- **P2 三方案比选（发散，不许跳过）**：Mode B 的草图**不锁死形制**。给 3 个方案对照表：「按草图原样」/「按草图但优化院门与车位」/「换一种形制」，每行必须写 院落面积 / 停车 / 晒粮 / 化粪池位置 / 代价（格式见 `references/courtyard-typologies.md`）。形制判定只作比选起点。
- **P3 收敛校验**：输出 `brief.md` 完整版，逐条念给用户确认，特别复述**预算红线、老人房、院子的三个用途**；Mode B 额外复述草图识读结论与「草图尺寸 ≠ 实测」。
- **P4 产出 spec.json 并移交出图**：按 `rural-house-2d/references/spec-schema.md` 写 `spec.json`（含 `site.fence` / `site.zones` / `site.annex`）→ 调 `render.py` 出图 → FAIL 必须回到 P2/P3 修改，不带 FAIL 交付；WARN 逐条念给用户并写进 decision-log。**注：出图前须先走 `rural-house-2d/SKILL.md` S6.0 的「出图前布局参数二次确认」**（`layout_confirm.py preview → 用户确认 → sign --phase pre`），否则 `render.py` 会以退出码 3 拒绝出图；在 `rural-villa-pipeline` 编排中，出图动作统一归 S2 执行。

## 输出目录

```
rural_project/
├── answers.json            每题原始回答 + assumed 标记（两模式都有）
├── brief.md                设计契约（含待实测确认清单）
├── spec.json               机器可读设计规格
├── out/                    图纸（rural-house-2d 出图器生成）
│
├── [Mode B 专属]
├── yard-sketch.svg         用户原始草图 / 示例草图
├── sketch.json             识读结构化结果（含 confirmed 门）
├── sketch-overlay.svg      识读复核图（人工确认门用）
├── sketch-report.md        识读结论 + 自检 + 待实测清单
├── site-from-sketch.json   导出给下游的 site 层
└── ask-list.md            补问清单
```

## 命令速查（纯标准库，Python 3.10+）

```bash
S=<skill>/scripts

# 生成示例草图（带庭院和房屋基本形状）
python $S/make_sketch_example.py --out <dir>

# 草图 → 结构化 + 复核图 + 报告
python $S/sketch_parse.py parse --sketch <dir>/yard-sketch.svg --out <dir>
python $S/sketch_parse.py parse --sketch x.svg --out <dir> --width 16000   # B 档：实测面宽反推比例

# 人工确认复核图后置门
python $S/sketch_parse.py confirm --sketch-json <dir>/sketch.json --note "已核对"

# 导出 site 层 / 补问清单 /（可选）完整 spec
python $S/sketch_parse.py export --sketch-json <dir>/sketch.json --out <dir> \
    --base-spec <模板 spec.json> --answers <dir>/answers.json

# 下游出图
python <rural-house-2d>/scripts/render.py --spec <dir>/spec.json --out <dir>/out
```

退出码：`0` 正常；`2` 文件不存在或存在 FAIL 不得确认；`3` 未经复核图确认 / C 档无绝对尺寸却要导出。

## 反模式

- 一次列出 10 个问题的"问卷式访谈"（Mode B 补问也一样一次一问）
- **把草图当实测**：拿手绘比例直接写 `site.width/depth` 且不标 `assumed`
- **跳过复核图确认门**：自己觉得读对了就导出 spec
- **草图锁死形制**：图都画了就不做三方案比选
- **越界解析**：从只有外轮廓的草图里"看出"房间隔墙、门窗、楼梯
- **承诺位图自动识别**：没有 OCR/分割依赖却说"我自动读出来了"
- 问风格不问生活、用户说"你看着办"就跳过记录、把院子当剩余空地
- 用"风水好"当推荐理由；正确做法是给实际依据（采光、通风、排水、晒粮），习俗另列

## 参考文件

| 文件 | 内容 |
|---|---|
| `references/question-ladder.md` | 23 题题库（问题原话/选项/默认值/字段映射）+ **草图模式裁剪表** |
| `references/courtyard-typologies.md` | 五种庭院形制与选型规则、通用尺度经验值 |
| `references/brief-template.md` | brief.md 结构（含草图来源章节） |
| `references/sketch-input.md` | **Mode B 知识库**：合格线、坐标/比例口径、形制判定、置信度、失真与边界 |
| `references/sketch-schema.md` | `sketch.json` 结构、SVG `data-kind` 约定、字段映射、自检规则 |
| `examples/` | 示例草图 `yard-sketch.svg`（可自动解析）/ `yard-sketch-plain.svg`（兜底通道） |

## 边界

本技能只做访谈、草图识读、比选与规格收敛；出图由 `rural-house-2d` 完成，结构计算、施工图、报建审批不在范围内。位图草图走人工视觉识读，脚本只负责结构化、换算、复核图与自检。所有草图推定尺寸 `assumed: true`，未清空「待实测确认清单」前不交付正式平面。尺寸经验值与规范限值均为常见值，须按当地核实。
