---
name: rural-house-plumbing
description: 农村自建房 / 乡村别墅方案阶段的给排水底线校核与方案示意图技能。读取 rural-house-2d 的 spec.json，核对化粪池位置与容积、水井防护、雨污分流、排水防倒灌、厨卫立管分设、水封深度、燃气热水器位置、水压与计量，输出 PASS/WARN/TIP/FAIL 报告；可选生成场地给排水总平与各层点位走向示意图（SVG + 汇总 HTML）。当用户提到"给排水""给排水图""排水怎么走""化粪池放哪""污水雨水要不要分开""水封/地漏/立管/水压"时使用。方案级示意，不做管径水力计算、不出施工图、不做消防与市政管网。作为独立旁支技能，不修改 2D 出图、确认票据或流水线状态。
agent_created: true
---

# 给排水方案级校核（农村自建房）

把 `spec.json` 的几何与场地信息翻译成**给排水底线检查**：化粪池能不能落地、水井会不会被污染、雨污有没有分开、卫生间点位和构造有没有踩强条；需要沟通时再出一版**方案级给排水示意图**。

**核心原则**：

1. **几何只来自 `spec.json`**——院子、化粪池、水井、房间、门窗一律不挪动、不发明。
2. **判据只来自 `references/plumbing-standards.md`**——GB 55038-2025、GB 55020-2021、GB/T 38836-2020 与地方导则，条号可查。
3. **这是底线校核 + 方案示意，不是水力计算，不是施工图**。器具点位与立管位置按房间功能**推断**，不标管径、坡度、管材；图上直接印免责声明。

## 安全边界（第一遍就要记住）

- 产出 **L0 方案级给排水校核 + 走向示意**：用于方案沟通与强条底线自查，**图纸上印有免责声明**。
- **不得用于施工、报建、审图**；正式施工须按所在地现行规范与地方农房导则，由有资质单位复核。
- 不做：设计秒流量、当量法、管径与坡度水力计算、水头损失、消防给排水（GB 50974/50084）、市政管网接口（GB 55026/55027）、室内管路图（GB/T 50106）。示意线只表达"从哪到哪"，不表达"多粗、多陡、什么管"。
- 涉及 FAIL 的两项（雨污混接、排水倒灌）只在**人工明确声明**时才判，脚本不会凭空推断。

## 在技能族中的位置

| skill | 产物 | 角色 |
|---|---|---|
| `rural-house-2d` | `spec.json` + 2D 图纸 | **几何与场地的唯一真源** |
| **`rural-house-plumbing`**（本 skill） | `out/plumbing/` 报告 + `out/plumbing-graph/` 方案示意图 | **给排水底线校核 + 走向示意（与外观/结构/渲染无关）** |
| `rural-villa-rebar` | 配筋图/料表 | 结构构造表达 |

- 本 skill **只读** `spec.json`（+ 可选 `plumbing.json`），**不写回**任何契约文件。
- **不进流水线 S1–S6**：不是第 9 个阶段，不设 pipeline gate，不改 `pipeline-state.json`。
- **不碰确认票据**：`plumbing_check.py` 只写 `.md` / `.json`；`plumbing_render.py` 的 `.svg` / `.html` **必须写到独立目录**（约定 `<项目>/out/plumbing-graph/`，不是 `render.py` 的出图目录），因此不进 `layout-confirm.json` 的哈希与出图门禁。若把图写进出图目录，会触发票据失效（退码 3）。
- 与 `rural-house-2d` 已有的化粪池距墙/距井检查**口径一致**（0.6 m / 10 m），但本报告独立，不改那里的 findings 计数。

## 工作流

### 第 0 步：找输入（不用问）

- 必需 `<项目>/spec.json`。没有就回去跑 `rural-house-2d`，不要凭空造几何。
- 可选 `<项目>/plumbing.json`（六问答案快照）。没有也能跑，所有人工项按未确认给 TIP。
- 先读 `references/plumbing-standards.md` §一、§二，把强条与边界想清楚。

### 第 1 步：六问（读 references/questions-plumbing.md）

顺序固定：水源与排放体制 → 化粪池 → 排水标高 → 立管与水封 → 热水与燃气 → 水压与计量。

- 每题 3–4 个选项 + 推荐默认 + 实话；用户说"随便"按推荐走，**但要复述一遍**并写入 `decision-log.md`。
- **Q1（雨污分流）与 Q3（排水标高）是关键**：填错会让结论反向，必须念给用户确认。
- 答完落盘 `plumbing.json`，不要口头记。

### 第 2 步：跑校核

```bash
python scripts/plumbing_check.py \
  --spec <项目>/spec.json \
  --config <项目>/plumbing.json \
  --out <项目>/out/plumbing
```

先 `--check-only` 看一眼结论再正式写盘：

```bash
python scripts/plumbing_check.py --spec <项目>/spec.json --config <项目>/plumbing.json \
  --out <项目>/out/plumbing --check-only
```

退出码：`0` 无 FAIL；`1` 有 FAIL（雨污混接/倒灌等声明违规）；`2` 输入文件读不了。

### 第 3 步：读报告、给结论

打开 `out/plumbing/plumbing-report.md`：

- **FAIL**：必须改。雨污混接、室内低于室外井盖且无压力排水——这两项是 GB 55038-2025 强制。
- **WARN**：L1 场地底线（化粪池太近/太小/没通气/落菜地/黑灰水混接）+ 已声明的强条违规。
- **TIP**：L2 点位提示，只提示不改分。本方案图不含管路，立管分设、水封、水压等须在施工阶段核对。
- **PASS**：已确认满足。

`plumbing-fix-list.md` 只列 WARN，可直接抄进 `decision-log.md`；`plumbing-check.json` 供程序读取。

默认 L2 只给 TIP。若用户明确要求"把点位提示也算 WARN"，加 `--warn-hint`（只影响本技能计数，不影响其他技能）。

### 第 4 步：出方案示意图（可选，用户要"给排水图"时做）

```bash
python scripts/plumbing_render.py \
  --spec <项目>/spec.json \
  --config <项目>/plumbing.json \
  --out <项目>/out/plumbing-graph
```

产出：`plumbing-site.svg`（场地总平：水表井 / 化粪池三格式 / 污废雨三路走向）、
每层 `plumbing-F<n>.svg`（器具点位 + 立管示意位 + 给排水/热水走向）、
`plumbing-points.json`（点位 mm 坐标清单）、`index.html`（汇总预览，可直接打开/打印）。

出图规则（**只能这样推断，不能改几何**）：

- 器具按房间 `type` 推断：`kitchen`→洗涤盆，`toilet`/`bathroom`→坐便器/洗脸盆/淋浴地漏，`utility`→洗衣机+地漏，`balcony`→洗衣机位。
- 立管取厨房/卫生间/门厅**靠建筑外墙的一角**；编号 JL-1 / PL-1 / PL-2…，仅供定位讨论。
- 暖通/热水预留点按 `plumbing.json` 的 `hot_water`、`gas_heater_location` 落到阳台/洗衣间/厨房，图上写清配置来源。
- 管线为**正交走向示意**：蓝=给水、红=热水、棕=排水、绿=雨水，不标管径/坡度/管材。
- 校核器的 FAIL/WARN 会印在每张图右侧；图面底部与 HTML 头部都有免责声明。

**验收要点**：`.svg` 能被浏览器正常打开、器具标签不压房间名、化粪池三格可见、
`plumbing-points.json` 的坐标落在对应房间范围内；`out/plumbing-graph/` 不得写进出图目录。

## 检查项一览

| 层 | 条目 | 默认级别 |
|---|---|---|
| L1 | 未明确化粪池 / 距外墙 <0.6 m / 距水井 <10 m / 落菜地 | WARN |
| L1 | 化粪池容积 <1.5 m³ / 未高出地面 ≥100 mm / 无通气 / 清掏口不可达 | WARN |
| L1 | 厨房洗涤废水接入化粪池（黑灰水混接） | WARN |
| L1 | 雨污混接 / 室内低于室外井盖无压力排水 | **FAIL** |
| L1 | 声明自备井但图上无水井 | WARN |
| L2 | 厨卫立管共用 / 排水穿卧室 / 水封 <50 mm / 钟罩式地漏 | WARN（声明时）或 TIP |
| L2 | 浴室装燃气热水器 / 水表不可检修 / 用水点 >0.2 MPa 未减压 | WARN（声明时）或 TIP |
| L2 | 生活饮用水与非饮用水直连 | WARN |
| L2 | 卫生间贴卧室共墙（排水噪声） | TIP（几何自动识别） |
| L2 | 生活热水未安排 / 水压未确认 / 雨污去向未确认 | TIP |

## 判据与出处

完整条文速查见 `references/plumbing-standards.md`。最关键四条：

- GB 55038-2025 §7.1.8（强）：生活污废水不应排入雨水系统。
- GB 55038-2025 §7.1.9（强）：室内地面低于室外检查井盖时，压力排水 + 防倒灌。
- GB 55020-2021 §4.2.2~4.2.3（强）：水封 ≥50 mm；禁钟罩式地漏与机械活瓣。
- GB 55020-2021 §5.3.2（强）：严禁浴室内安装燃气热水器。

**不引用"GB 50015 强条"**（已废止）；**不引用"GB 50015-2023"**（辽宁 2026 导则笔误，现行仍是 2019 版）。

## 明确不做

- 不出管径、不出**施工图**管路平面图/系统图、不做 GB/T 50106 标注。（方案级**走向示意**可出，见第 4 步。）
- 不做消防给排水、市政管网接口、施工图、报建。
- 不改 `spec.json`，不改 2D 图纸与确认票据，不改流水线状态。
- 不因为"图好看"挪动化粪池、水井或任何房间位置；缺信息只写进报告。
- 不把示意立管坐标当成施工定位，不把示意管线当成水力计算结果。

## 文件

```
rural-house-plumbing/
├── SKILL.md
├── references/
│   ├── plumbing-standards.md   规范体系、条文速查、压力口径、化粪池参数
│   └── questions-plumbing.md   六问 + plumbing.json 模板
├── scripts/
│   ├── plumbing_check.py       纯标准库校核器（报告 / findings / 待办）
│   └── plumbing_render.py      方案示意图生成器（场地总平 + 各层点位 + 汇总 HTML）
└── examples/
    └── plumbing-demo.json      villa 示例的确认快照（对照演示）
```
