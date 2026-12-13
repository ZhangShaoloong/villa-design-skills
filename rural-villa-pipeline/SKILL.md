---
name: rural-villa-pipeline
description: 乡村别墅方案设计全流程顺序编排的唯一入口。固定从 ① rural-yard-brainstorm 起步，依次调用 ② rural-house-2d → ③ rural-villa-exterior → ④ rural-villa-3d → ⑤ rural-villa-render → ⑥ rural-villa-rebar，用 pipeline-state.json 交接状态、用确认门控制推进、用契约哈希控制回退。当用户说"从头设计一栋别墅""按顺序把整套图出一遍""走完整流程""从草图开始做全套""继续上次那一套"时触发。不替代任何子 skill，只负责顺序、交接、门控与回退；不做设计判断、不改写几何。
agent_created: true
---

# 乡村别墅方案 · 顺序编排入口

> **一句话**：这是流水线的"工头"，不是第 8 个设计技能。它只回答三件事——现在该加载哪个 skill、上一阶段的产物齐没齐、能不能往下走。

## 为什么不能用脚本一键跑完

WorkBuddy 的 Skill 不是函数，没有 `call_skill()` API。所谓"依次调用"，是主 Agent 用 Skill 工具把**当前阶段的 SKILL.md** 加载进上下文，按其中指令执行，再加载下一份。更重要的是，这条链上有 **8 组人机确认门**，其中四道是脚本级硬拦截：

| 门 | 位置 | 拦截方式 |
|---|---|---|
| 模式选择 / 草图识读复核 | ① | 草图未确认 `export` 退出码 **3** |
| P3 收敛确认 | ① | brief 逐条复述 |
| 家庭访谈 / 评分收敛 / 出图自检 | ② | `render.py` 有 FAIL 时退出码 **1** |
| **① 出图前 · 布局参数二次确认** | ② | `layout_confirm.py` 票据未签/失效 → `render.py` 退出码 **3**（一张图不出）；`run S2` 也拦 |
| **② 出图后 · 图纸二次确认** | ② | `run S2` 出图后 HOLD 退出码 **6**（S2 不置 done），`finalize` 才放行 |
| 外装六问 | ③ | 问答流程 |
| 3D 五问 / 渲染五问 | ④⑤ | 问答流程 |
| 配筋七问（Q7 免责） | ⑥ | 未确认拒绝出图，退出码 **2** |

> **二维布局二次确认**是 S2 专属的两道硬门（详见 `rural-house-2d/SKILL.md` S6.0）：
> 出图前把确认单逐条念给用户、出图后把图纸给用户看，两次都由用户本人确认。
> 票据绑定 `spec.json` 的 SHA-256，spec 一改两道确认全部自动作废。

所以封装物只能是 **编排文档（本文件）+ 状态文件（`pipeline-state.json`）+ 状态机脚本**，不是全自动程序。`examples/rural_project_v4/run_all.py` 是"答案已全部给定"时的回归复现器，与本入口互补，不互相替代。

## 五条铁律

1. **起点锁死 S1。** 任何新项目都必须从 `rural-yard-brainstorm` 开始；用户说"我已有 spec，直接出图"时，走 S1 的 `gate --gate mode --value skip` 并登记已有 spec，仍不得跳过状态登记。
2. **一次只加载一份 SKILL.md。** 严禁把 7 份文档和 25 篇知识库一次性读进上下文；当前阶段结束、状态写盘后才加载下一份。
3. **交接靠文件，不靠对话记忆。** 每阶段的问答结论必须落盘成契约文件，下一阶段只读文件。跨会话续做时先 `pipeline.py status`，不凭印象接着干。
4. **状态不 `done` 不许进下一阶段。** 门未过、契约缺失、自检 FAIL，一律停在原阶段。
5. **契约文件由问答结果结构化写入。** `spec.json` / `facade.json` / `rebar.json` 是本流水线的"人写契约"，编排层不得自动生成或改写；几何只能由 ② 的访谈与比选结果落盘。

## 阶段表

| 阶段 | 加载的 Skill | 主要动作 | 契约产出（人写） | 脚本产物 | 必过门 |
|---|---|---|---|---|---|
| **S1** | `rural-yard-brainstorm` | P-1 选 Mode A/B → 问答或草图识读 → P3 收敛 → 写 spec 草稿 | `spec.json`（site 层 + 约束） | `answers.json`、`brief.md`、草图的 `sketch-overlay.svg` | `mode`、`converge`（Mode B 追加 `review`） |
| **S2** | `rural-house-2d` | S0 访谈 → S1 核算 → S2 三方案 → S4 评分收敛 → **① 出图前二次确认** → S6 出图 → **② 出图后二次确认** | **正式 `spec.json`**（覆盖完善 S1 草稿） | `out/2d/*.svg`、`report.md`、`sheet.html`、`layout-summary.md`、`layout-confirm.json`、`drawings-manifest.json` | `interview`、`shortlist`、`layout_pre`、`fail0`；出图后 `layout_post` + `finalize` |
| **S3** | `rural-villa-exterior` | 六问 → 写 `facade.json` → 出 4 图 | `facade.json` | `out/exterior/*.svg`、`materials.csv` | `exterior6` |
| **S4** | `rural-villa-3d` | 找输入（不重复问墙色）→ 五问 → 出 6 视角 | — | `out/3d/model.json`、OBJ/MTL、`viewer.html` | `3d5` |
| **S5** | `rural-villa-render` | 五问 → 换装工作台 / 144 组合 | 可选回写 `facade.json` | `out/render/studio.html`、`facade-resolved.json` | `render5` |
| **S6** | `rural-villa-rebar` | 七问（Q7 免责硬门）→ 计算 → 出图 | `rebar.json` | `out/rebar/*.svg`、`bars.csv`、`structure.json` | `rebar7_safety` |

**依赖真相**：S3→S4→S5 是左支线（依赖 `facade` / `model`）；**S6 只吃 S2 的 `spec.json`**，与 S3~S5 无数据流关系。它排在最后只是执行次序，不是依赖。因此改墙色只会作废 S5，不会作废配筋图。

**① 与 ② 的职责边界**：① 的 P4 写着"调 `render.py` 出图"，在本编排中该动作**归 S2 统一执行**——① 只交出 spec 草稿，避免同一份脚本被调两次、出图目录打架。

## 每阶段固定的五个动作

```
1  pipeline.py status --project <项目目录>
2  Skill(skill=<本阶段的 skill 名>)        # 只加载这一份
3  按该 SKILL.md 走完问答与确认门，把结论落盘成契约文件
4  pipeline.py gate / contract ...          # 逐级登记门与契约
5  pipeline.py run  --project <项目目录> --stage <Sx>   # 或 S1 用 advance
   → 成功自动写 done 并刷新契约哈希，current_stage 前进一格
```

`run` 会自己检查：前置阶段是否 `done`、门是否全过、契约是否存在且哈希未变。不满足就拒绝执行并给退出码，**不要绕过，改用 `rewind` 回退后重走**。

**S2 是唯一有两段式 `run` 的阶段**（二次确认，详见 `rural-house-2d/SKILL.md` S6.0）：

```
preview → 逐条复述确认单 → 用户确认 → sign pre → gate layout_pre
        → gate 其余门 → run S2（出图，退出码 6 = HOLD，S2 保持未完成）
        → 把图纸给用户看 → 用户确认定稿 → sign post → gate layout_post → finalize S2
```

`run S2` 返回 **6 不是失败**，是"图纸已生成、等用户看图"；此时绝不许自行 `gate layout_post`
或手工改状态跳过。`gate` 对 `layout_pre` / `layout_post` 会反查票据，票据无效时拒绝登记。

## 状态文件 `pipeline-state.json`

```json
{
  "project_id": "rural_project_v5",
  "created_at": "2026-11-12T06:40:00",
  "current_stage": "S3",
  "mode": "B",
  "contracts": {
    "spec":   {"path": "D:/.../spec.json",   "sha8": "a1b2c3d4"},
    "facade": {"path": "D:/.../facade.json", "sha8": null},
    "rebar":  {"path": "D:/.../rebar.json",  "sha8": null}
  },
  "stages": {
    "S1": {"status": "done", "gates": {"mode": "B", "review": "...", "converge": "..."}, "finished_at": "..."},
    "S2": {"status": "done", "gates": {...}, "finished_at": "..."},
    "S3": {"status": "pending", "gates": {}},
    "...": "..."
  },
  "assumptions": ["宅基地尺寸来自草图推定", "fa=160 kPa 为假设值"],
  "decision_log": "decision-log.md"
}
```

`status` 取值：`pending` → `done`；`stale` 表示因上游契约变化而作废。`sha8` 是文件内容 SHA-256 前 8 位，用于发现"拿旧图对新参数"。

## 命令速查（纯标准库，Python 3.10+）

```bash
S=~/.workbuddy/skills/rural-villa-pipeline/scripts/pipeline.py

# 新项目，起点永远是 S1
python $S init --project D:/proj/v5 --name rural_project_v5

# 看现在该干哪一步（跨会话续做第一句就跑它）
python $S status --project D:/proj/v5

# 登记人工确认门；mode 门必须带 --value A|B|skip
python $S gate --project D:/proj/v5 --stage S1 --gate mode --value B --note "用户贴了草图"
python $S gate --project D:/proj/v5 --stage S1 --gate review --note "已核对 sketch-overlay.svg"
python $S gate --project D:/proj/v5 --stage S1 --gate converge --note "brief 逐条复述并确认"

# 登记契约文件（写入时自动记哈希）
python $S contract --project D:/proj/v5 --set spec=D:/proj/v5/spec.json
python $S contract --project D:/proj/v5 --set facade=D:/proj/v5/facade.json
python $S contract --project D:/proj/v5 --set rebar=D:/proj/v5/rebar.json

# S1 无出图命令，直接标记完成
python $S advance --project D:/proj/v5 --stage S1

# S2~S6：自动调对应 CLI，成功后自动 done（S2 例外：出图后 HOLD，需 finalize）
python $S run --project D:/proj/v5 --stage S2
python $S run --project D:/proj/v5 --stage S2 --dry-run   # 只打印命令

# ── S2 专属：二维布局二次确认（两道硬门，顺序不可换）────────────
LC=~/.workbuddy/skills/rural-house-2d/scripts/layout_confirm.py
OUT=D:/proj/v5/out/2d
python $LC preview --spec D:/proj/v5/spec.json --out $OUT
#   读 $OUT/layout-summary.md，逐条向用户复述并请其确认
python $LC sign --spec D:/proj/v5/spec.json --out $OUT --phase pre --note "用户已逐条确认"
python $S gate --project D:/proj/v5 --stage S2 --gate layout_pre --note "确认单已复述"
python $S run --project D:/proj/v5 --stage S2          # 出图 → 退出码 6 HOLD
#   把 out/2d 图纸交付用户看图、确认定稿
python $LC sign --spec D:/proj/v5/spec.json --out $OUT --phase post --note "看图后确认定稿"
python $S gate --project D:/proj/v5 --stage S2 --gate layout_post --note "图纸已复核"
python $S finalize --project D:/proj/v5 --stage S2     # 两道门齐备 → S2 done
python $LC status --out $OUT                          # 随时查两道确认状态

# 改了 spec → 从 S2 起全部作废，重过门（两道确认票据同时作废）
python $S rewind --project D:/proj/v5 --stage S2

# 全链体检
python $S verify --project D:/proj/v5
```

退出码：`0` 正常；`2` 前置阶段未完成；`3` 门未过（含二次确认票据无效）；`4` 契约缺失或哈希已变；`5` 子脚本执行失败；`6` 等待出图后人工确认（HOLD，非错误）。

## 回退规则

| 改动 | 从哪阶作废 | 需重过的门 |
|---|---|---|
| 只换主墙色/材质 | 仅 S5 | `render5` |
| 改 `facade.json` | S3、S4、S5 | `exterior6`、`3d5`、`render5` |
| 改 `rebar.json` 参数 | 仅 S6 | `rebar7_safety`（免责必须重签） |
| 改 `spec.json` 几何 | **S2~S6 全部** | 从 `interview` 起所有门，含两道二次确认 |

`run` 在发现契约哈希变化时会自动把受影响阶段置 `stale` 并报退出码 4；S2 与 S3 例外——② 完善 spec、③ 写 facade 属阶段内正常动作，完成后刷新哈希即可。

**二次确认票据的失效规则**（独立于阶段状态，由 `layout_confirm.py` 维护）：改 spec → 两道确认全废；改确认单 → pre 废；重出图或改图纸文件 → post 废；`rewind --stage S2`（或更早）→ 两道全废。任何一次作废都必须重新 `preview` → 用户确认 → `sign`，不能用旧票据续跑。

## 反模式

- 把 7 份 SKILL.md 拼成一个提示词一起加载。
- 让编排层代答六问/七问，或替用户确认 Q7 免责。
- **替用户签二维布局二次确认、先出图后补签，或在 `run S2` 返回 6 时手工改状态跳过 `finalize`**。
- `spec.json` 由模型自由生成正文，而不是问答结果结构化落盘。
- 绕过 `--no-watermark`、草图复核门或 FAIL 退出码 1。
- 用户说"继续"时不读状态文件，直接凭对话印象接着出图。

## 边界

本入口只做方案级编排。**配筋为 L0 示意，不得施工/报建/审图/下料**；`assumptions[]` 里的推定值与假设值必须在每次交付时回显，正式施工前由注册结构工程师依据实测地勘与计算书复核签章。L4 照片级渲染通道默认关闭，需用户显式确认才调用图像模型。
