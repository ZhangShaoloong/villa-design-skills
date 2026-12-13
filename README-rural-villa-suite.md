# 乡村别墅方案设计 · Skill 族 README

> 适用对象：`rural-*` 八件套（含顺序编排入口与给排水校核旁支），以及作为方法学旁支的 `arch-2d-design`。
> 版本：2026-11-18 · 含**空间句法 JPG 诊断融合**（`rural-house-2d` v0.2）与**给排水校核 + 方案示意图**（`rural-house-plumbing`）。
> 配套文献清单：`文献清单-rural-villa-suite.md`。

---

## 1. 这套 Skill 是什么

一套**方案阶段**的农村自建别墅 2D/3D 设计与出图工具链。核心不是"画得好看"，而是：

1. **需求必须问清楚**（访谈 / 草图识读 / 成组比选 / 评分矩阵）；
2. **几何只有一个真源** `spec.json`，后面所有图（平面、立面、外观、3D、渲染、配筋）都从它推导，不允许美化挪动；
3. **人和脚本各管一段**——脚本只做顺序、交接、门控、哈希校验；设计判断与确认全部由人做；
4. **所有交付都是方案级示意**，不替代施工图、结构计算书、报建审批。

技术约定：**纯 Python 标准库，无第三方依赖**；单位 mm；坐标原点在宅基地左下角，x 向东、y 向北；图纸为 SVG（可 headless Chrome 转 PNG）；打印稿为 A3 横向 `sheet.html`。

---

## 2. 技能清单

| # | 技能 | 角色 | 主要产物 |
|---|---|---|---|
| ① | `rural-yard-brainstorm` | 需求收敛入口（问答 / 草图两模式） | `answers.json`、`brief.md`、`spec.json` 草稿 |
| ② | `rural-house-2d` | **核心枢纽**：总平 / 平面 / 立面 / 造价 / 自检 | `out/2d/*.svg`、`report.md`、`areas.csv`、`sheet.html`、`layout-confirm.json` |
| ③ | `rural-villa-exterior` | 外装六问 → 庭院外观技术图 | `facade.json`、`out/exterior/*.svg`、`materials.csv` |
| ④ | `rural-villa-3d` | 带材质 3D 模型、六视角、OBJ/MTL | `out/3d/model.json`、`viewer.html`、`model.obj` |
| ⑤ | `rural-villa-render` | 写实外观渲染 + 144 组合换装工作台 | `out/render/studio.html`、`facade-resolved.json` |
| ⑥ | `rural-villa-rebar` | 方案级配筋示意（七问 + 免责硬门） | `out/rebar/*.svg`、`bars.csv`、`structure.json` |
| — | `rural-villa-pipeline` | **顺序编排唯一入口**（不是第 8 个设计技能） | `pipeline-state.json` |
| 旁支 | `rural-house-plumbing` | **给排水底线校核 + 方案示意**（独立旁支，不进流水线、不碰票据） | `out/plumbing/*.md`、`out/plumbing-graph/*.svg`、`index.html` |
| 旁支 | `arch-2d-design` | 通用建筑 2D 生成设计，方法论同源但**不串在这条链上** | 概念意象 / 平面比选 |

---

## 3. 流程与数据流

```
[新项目] ──必须从此起步──> ① rural-yard-brainstorm
                              │ spec.json（site 层 + 约束草稿）
                              ▼
                          ② rural-house-2d   ← 几何与规范的唯一真源
                              │ 正式 spec.json / out/2d/*.svg
              ┌───────────────┼─────────────────┐
              ▼               ▼                 ▼
     ③ exterior        ④ 3d → ⑤ render    ⑥ rebar
       facade.json        facade/model        rebar.json
              └──── S3→S4→S5 左支线 ────┘   ↑
                                       只吃 S2 的 spec.json
                                       （与 ③~⑤ 无数据流关系）

全程由 rural-villa-pipeline 管：pipeline.py status → 加载当前 SKILL.md
→ 落盘契约 → gate 登记门 → run 当前阶段 → done 才进下一阶段
```

**依赖真相**：S6 配筋只依赖 S2 的 `spec.json`，排在最后只是执行次序。改墙色只会作废 S5，不会作废配筋图。

**契约文件（人写，编排层不得自动生成或改写）**：`spec.json` / `facade.json` / `rebar.json`；
状态文件 `pipeline-state.json` 用 `sha8` 记录契约哈希，用来发现"拿旧图对新参数"。

---

## 4. 确认门与硬拦截（最容易出错的地方）

| 门 | 阶段 | 硬拦截 |
|---|---|---|
| 模式选择 / 草图复核 | ① | `sketch_parse.py export` 未确认 → 退出码 **3** |
| P3 收敛确认 | ① | brief 逐条复述 |
| 家庭访谈 / 评分 / 出图自检 | ② | `render.py` 有 FAIL → 退出码 **1** |
| **① 出图前布局参数二次确认** | ② S6.0 | `layout_confirm.py` 票据未签/失效 → `render.py` 退出码 **3**，一张图不出 |
| **② 出图后图纸二次确认** | ② S6.0 | `run S2` 出图后 **HOLD 退出码 6**，`finalize` 才置 done |
| 外装六问 / 3D 五问 / 渲染五问 | ③④⑤ | 问答流程 |
| 配筋七问（Q7 免责） | ⑥ | 未确认 → 退出码 **2**，拒绝出图 |

**票据机制**：`layout-confirm.json` 绑定 `spec.json` 的 SHA-256、确认单正文哈希、图纸清单哈希。
以下任一情况会让已签确认自动作废：spec 任一改动（哪怕只改项目名）、`layout-summary.md` 被改、图纸重生成或被改、`pipeline.py rewind`。
`DRAW_EXT = (.svg, .html, .csv)` —— **`.md` 文件不在图纸哈希范围内**。

> `run S2` 返回 6 **不是失败**，是"图纸已生成、等用户看图"；绝不允许自行 `gate layout_post` 跳过。

---

## 5. 目录速查

```
~/.workbuddy/skills/
├── README-rural-villa-suite.md        ← 本文件
├── 文献清单-rural-villa-suite.md      ← 配套文献总表
├── rural-yard-brainstorm/  SKILL.md · references/(question-ladder, courtyard-typologies, sketch-*) · scripts/sketch_parse.py · examples/
├── rural-house-2d/         SKILL.md · references/(9 份) · scripts/(render, layout_lib, layout_confirm, space_syntax) · examples/(3 套)
├── rural-house-plumbing/  SKILL.md · references/(plumbing-standards, questions-plumbing) · scripts/(plumbing_check, plumbing_render) · examples/(plumbing-demo.json, plumbing-graph-demo/)
├── rural-villa-exterior/   SKILL.md · references/exterior-library.md · scripts/exterior_render.py
├── rural-villa-3d/          SKILL.md · references/material-3d.md · scripts/(geometry3d, render3d)
├── rural-villa-render/      SKILL.md · references/photoreal-library.md · scripts/render_photoreal.py
├── rural-villa-rebar/       SKILL.md · references/rebar-library.md（规范条文最全）· scripts/(rebar_calc, rebar_render)
└── rural-villa-pipeline/   SKILL.md · scripts/pipeline.py
```

**关键脚本**：
- `render.py`：出图器，四层门禁（二次确认 / 几何 / 连通与路径 / 距离），改图顺序固定「几何 → 门位 → 连通 → 距离」
- `layout_confirm.py`：确认单、双票据、签名、校验
- `space_syntax.py`：**本次新增/重写的 JPG 空间句法诊断**（见 §6）
- `rural-house-plumbing/scripts/plumbing_check.py`：**给排水底线校核**（只读 spec + 可选 plumbing.json；输出 .md/.json）
- `rural-house-plumbing/scripts/plumbing_render.py`：**给排水方案示意图**（场地总平 + 各层点位 + 汇总 HTML；只写独立目录 `out/plumbing-graph/`，不进出图票据哈希）
- `pipeline.py`：`status / gate / contract / run / finalize / rewind`

---

## 6. 本次改进：空间句法 JPG 诊断融合（2026-11-15）

依据 **Dawes, Ostwald & Lee (2021), FOAR 10(3):467–482**（Palladio 别墅平面的控制 / 中心性 / 灵活性）。
这套技能原本**已经有** `_door_graph()`（房间=节点、门=边）、BFS 深度、室内环路数，等于 JPG 的图已经建好，只是没算控制值。本次把图上的读数补齐：

### 6.1 改了什么

| 文件 | 改动 |
|---|---|
| `rural-house-2d/scripts/space_syntax.py` | **重写为 v0.2**：门图复用 `render._door_graph()`（不再自解析坐标，杜绝两张图打架）；按 `type` 定位主厅/走廊/楼梯（原来硬编码中文名"走道/楼梯间"，示例里叫"走廊"会静默取错）；修连通分量的 MD 与 `E−V+C`；新增 `iRRA`（D_k 标准化，可跨平面排序）；新增逐层「帕拉第奥 H1/H2 检验」与单点瓶颈判定；新增 `syntax_findings()` / `render_syntax_md()` 供出图器调用 |
| `rural-house-2d/scripts/render.py` | ① 顶层可选导入 `space_syntax`；② `check()` 末尾按需追加句法告警；③ 每次运行自动写 `space-syntax.md`（`.md`，不进票据哈希）；④ 修正洄游环路 PASS/WARN 文案，明确"院不建节点，前后院绕行不算室内洄游" |
| `rural-house-2d/SKILL.md` | 重写「空间句法动线诊断」节；输出目录与参考文件清单补 `space-syntax.md` |
| `rural-house-2d/references/villa-thinking.md` | 补文献条目 11、第 6 条「不能照搬」、§四落地说明、§六文献表 |
| `rural-house-2d/references/spec-schema.md` | 新增 `syntax` 字段说明与票据影响提示 |

### 6.2 默认零回归 + 可选告警

- **默认**：只自动产出 `space-syntax.md`，`check()` 的 findings 一条不变，`layout-summary.md` 哈希不变，**已签票据不作废**。
- **开启**：顶层写 `"syntax": {"warn": true}`，别墅档一层追加一条 WARN/PASS。告警用**绝对+排名双条件**（主厅 CV 跌出全宅前 3 且走廊/过厅 CV ≥ 2.5），避免主厅 CV≈0 时比值除零。只出 WARN/PASS，不出 FAIL。
- ⚠ **开启后需重新确认**：`layout_confirm.preview` 会把全部 findings（含 PASS）写进确认单并哈希，所以开启告警的在途项目必须重新 `preview → 用户逐条确认 → sign --phase pre`。
- ⚠ **一次性成本**：本次「洄游环路」PASS 说明文字改写也会改变确认单正文；若有在途项目，同样重签一次即可。

### 6.3 三条不照抄论文的口径边界

1. **外部 carrier 不建节点**：农房一层常有 4–5 个直通室外的门，压成单一外部节点会凭空造出 N−1 条假环（实测某示例 室内环 1 条 → 含外部 5 条）。室内环是唯一权威口径。
2. **深度仍以门厅为根**：院门起算会让所有房间 +1 层，等于把 `≥3` 门槛悄悄放宽一层。
3. **H / H\* 不计算**：论文未给完整算式，按通用 Shannon 熵复算得 H\*=3–5（论文样本 0.46–0.85），口径未对齐；不拿 0.70 阈值下任何结论。

另外：CV 第一与整合度第一在 3 个示例 5 张平面上 5/5 一致，故**整合度只作读数、不另设检查**；逐层建图、层间楼梯不连边，F1/F2 数值不可直接比较。

### 6.4 回归验证（全部只读复算，未改动示例）

| 用例 | 结果 |
|---|---|
| `py_compile` render / space_syntax / layout_confirm | PASS |
| `space_syntax.py --spec` × 3 示例 | 全部输出；villa 示例 `cycles=2 / hall_CV_rank=6` |
| `render.py --check-only`（默认）× 3 示例 | 退出码 0；FAIL/WARN = 0/4、0/1、0/3，**与改动前完全一致**；各产出 `space-syntax.md` |
| `syntax.warn=true` × 3 示例 | villa 示例 WARN 1→2（新增「动线核心虚化 / 单点瓶颈」），两个农房档示例不变；FAIL 全 0 |
| `layout_confirm.py preview` 冒烟 | 正常出确认单，`自检 FAIL=0 WARN=1` |

**最有价值的发现**：`examples/demo-villa-15x18/` 是文档里明写"全部别墅档指标 PASS"的样板，但走廊 CV=4.33、门厅 3.00、客厅仅 0.39（全宅第 6），iRRA 也是走廊 2.60 > 客厅 1.52——客厅不承担控制作用、全宅动线被走廊捏着。原有 8 项检查一项都发现不了。这个样板现在可作为「反面案例」或按 `syntax.warn` 修平面。

---

## 6.5 本次新增：给排水校核与方案示意图 `rural-house-plumbing`（2026-11-16 / 11-18 出图）

先做了文档调研（归档于 `docs/04-民用房屋给排水文档调研审阅稿.md`），再按审阅结论落地为独立旁支技能。

**为什么是独立旁支，不进流水线**：`pipeline.py` 的 S1–S6 是固定状态机，插入阶段要改契约哈希与门控，代价大；给排水校核只读 `spec.json`，与外观/3D/渲染/配筋无数据流关系。作为旁支可与任一阶段并行，且**不碰 `layout-confirm.json` 的哈希范围**（校核只输出 `.md` / `.json`；示意图的 `.svg` / `.html` 写到独立目录 `out/plumbing-graph/`，不是 `render.py` 的出图目录）。

**检查分两层**：L1 场地底线（化粪池位置/容积/通气/清掏、距墙 0.6 m、距井 10 m、雨污分流、防倒灌）自动判 WARN/PASS；L2 点位提示（厨卫立管分设、排水不穿卧室、水封 ≥50 mm、浴室燃气热水器、水压 >0.2 MPa 减压、卫生间贴卧室噪声）默认只给 **TIP，不改分**。只有用户明确声明雨污混接或室内低于室外井盖无压力排水才判 **FAIL**（退出码 1）。

| 用例 | 结果 |
|---|---|
| `py_compile` plumbing_check.py | PASS |
| 3 个 demo 无配置 | FAIL=0；农房 1 条 WARN（未标化粪池），villa 0 WARN，其余全 TIP |
| villa + `plumbing-demo.json` | FAIL=0 WARN=0 TIP=6 PASS=7 |
| 人为声明违规（雨污混接 + 倒灌 + 浴室燃气热水器 + 钟罩地漏） | FAIL=2 WARN=2，退出码 1 |
| `--warn-hint` 开关 | villa WARN 0→7，FAIL 仍 0（只影响本技能计数） |
| `plumbing_render.py` × 3 demo | 2–3 张图/项目；SVG 全部通过 XML 解析；点位 12–13 个 |
| villa 出图视觉验收 | 标签不压房间名、化粪池三格式可见、免责声明可读（浏览器渲染复查） |
| 现有 `render.py --check-only` × 3 demo | FAIL/WARN 仍 **0/4、0/1、0/3**，与改动前完全一致 |

**出图边界**：示意图从房间 `type` 推断器具点位、从外墙角推断立管，正交线只表达"从哪到哪"；蓝=给水、红=热水、棕=排水、绿=雨水，不标管径/坡度/管材，图上印免责声明。`plumbing-points.json` 给出 mm 坐标清单供复核。

**明确不做**：管径水力计算、消防给排水（GB 50974/50084）、市政管网接口、室内管路图（GB/T 50106）、施工图/报建。规范口径见该技能 `references/plumbing-standards.md`；特别注明不引用已废止的"GB 50015 强条"与辽宁导则笔误"GB 50015-2023"。

---

## 7. 怎么用

**从零开始**：说"从头设计一栋别墅 / 走完整流程" → 自动加载 `rural-villa-pipeline`，从 ① 起步。
**需求没想清 / 有手绘草图**：先 `rural-yard-brainstorm`（Mode A 问答 / Mode B 草图）。
**已有 spec 只想出 2D 图**：走 `rural-house-2d` 的 S6.0 两道确认门，再 `render.py`。
**续做**：先 `pipeline.py status --project <目录>`，不凭印象接着干。
**只核给排水底线 / 要给排水图**：加载 `rural-house-plumbing`；出报告用 `plumbing_check.py`，要图再加 `plumbing_render.py`，均不进流水线。

```bash
# 出图前：生成确认单 → 逐条念给用户 → 用户确认 → 签收
python scripts/layout_confirm.py preview --spec <项目>/spec.json --out <项目>/out/2d
python scripts/layout_confirm.py sign --spec ... --out ... --phase pre --note "已逐条确认"
python scripts/render.py --spec <项目>/spec.json --out <项目>/out/2d
# 出图后：给用户看图 → 确认定稿 → sign post → finalize
```

改方案快速迭代用 `render.py --check-only`（不受二次确认限制，也不出图）。

给排水单独校核（不影响出图票据）：

```bash
python rural-house-plumbing/scripts/plumbing_check.py \
  --spec <项目>/spec.json --config <项目>/plumbing.json \
  --out <项目>/out/plumbing

# 给排水方案示意图（独立目录，不影响出图票据）
python rural-house-plumbing/scripts/plumbing_render.py \
  --spec <项目>/spec.json --config <项目>/plumbing.json \
  --out <项目>/out/plumbing-graph
# 打开 <项目>/out/plumbing-graph/index.html 查看/打印
```

---

## 8. 边界与免责

- 全部成果为**方案讨论稿**：施工前须由当地具备资格的人员出施工图、办审批；配筋为 **L0 示意，不得施工/报建/审图/下料**，须由注册结构工程师依实测地勘与结构计算书复核签章；给排水为 **L0 底线校核 + 走向示意，不做水力计算、不得施工/报建**，正式设计须按所在地现行规范与地方农房导则由有资质单位复核。
- 宅基地面积、层数、抗震设防、村容村貌要求**以当地现行规定为准**；尺寸经验值、造价区间、外装单价一律标"常见值，需按当地核实/询价"。
- 草图推定尺寸带 `assumed: true`，不替代实测；未清空「待实测确认清单」不交付正式平面。
- `arch-2d-design` 与本链方法论同源（平面三阶段、评分矩阵、确认门），但**不是流水线的阶段**，不要混用它的输出当本链的契约文件。

---

## 9. 文献

完整分级清单见 **`文献清单-rural-villa-suite.md`**（A 级规范图集 / B 级学术理论 / C 级方法学背景 / D 级行业与地方调研 / 内部资料库）。
最常在代码里被引用的是：`rural-house-2d/references/circulation-literature.md`（动线阈值出处）、
`rural-house-2d/references/villa-thinking.md`（别墅理论转译）、
`rural-house-plumbing/references/plumbing-standards.md`（给排水强条与压力口径）、
`rural-villa-rebar/references/rebar-library.md §17`（28 条规范与图集 URL）。
