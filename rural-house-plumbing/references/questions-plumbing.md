# 给排水校核 · 先问后跑（六问）

> 顺序固定。每题给选项 + 推荐默认 + 实话；用户说"随便/默认"按推荐走，但要复述并写入 decision-log。
> 问题答案落盘为 `<项目>/plumbing.json`。**没有这个文件也能跑**（全按未确认给 TIP），但结论会弱很多。

---

## 开场话术

> 我按方案级给排水底线核一下：化粪池、水源、雨污、水封、立管这些。不做管径水力计算，也不出施工图。
> 有 6 个参数需要你确认，答不上来的我可以按常见做法标"未确认"，报告里给提示不扣分。

---

## Q1 水源与排放体制

| 选项 | 内容 | 实话 |
|---|---|---|
| **A. 市政自来水 + 雨污分流（推荐）** | 接村/镇给水管网，污水进化粪池或纳管，雨水单排 | 最省事；但须核实管网是否真正雨污分流 |
| B. 自备井 + 化粪池 | 院内打井，污水全走化粪池 | 须重点核对井与化粪池 ≥10 m、防渗 |
| C. 自备井 + 纳管 | 井供水、污水接市政 | 严禁自备水源与市政给水管直连 |

**记录**：`water_source = municipal | well`；`rain_sewer_separate = true | false`

---

## Q2 化粪池

| 选项 | 内容 |
|---|---|
| **A. 三格式化粪池，容积按人数估算（推荐）** | 常见下限 1.5 m³，容积比 2:1:3 |
| B. 已有化粪池（尺寸已知） | 直接填 `volume_m3` |
| C. 纳管/沼气池/其他 | 跳过化粪池细节，只核对位置 |

追问（能答就答）：`volume_m3`、是否高出地面 ≥100 mm（`raised_mm`）、是否设通气管（`vent`）、清掏口是否可达（`access`）、厨房/洗涤废水是否接入（`greywater_into_septic`）。

**记录**：`septic: {volume_m3, raised_mm, vent, access, greywater_into_septic}`

---

## Q3 排水标高

室内首层地面标高是否低于室外排水检查井井盖？

- 否 / 不确定 → 默认，报告给 TIP
- 是 → **必须**压力排水 + 防倒灌；填 `indoor_floor_m` / `outdoor_manhole_cover_m`，缺措施判 FAIL

**记录**：`indoor_floor_m`、`outdoor_manhole_cover_m`、`pressure_drainage`

---

## Q4 立管与水封

| 问题 | 记录 |
|---|---|
| 厨房与卫生间立管是否分开？ | `risers_shared = true | false` |
| 排水管有无穿卧室/老人房？ | `drain_through_bedroom`（默认 false） |
| 淋浴/洗衣机地漏水封深度？ | `floor_drain_seal_mm`（≥50） |
| 是否用钟罩式地漏/机械活瓣？ | `bell_trap = true | false`（默认 false） |
| 卫生间是否贴卧室共墙？ | 脚本按房间几何自动提示，无需问 |

---

## Q5 热水与燃气

| 选项 | 内容 |
|---|---|
| **A. 预留户式热水器位置与管道（推荐）** | `hot_water = "reserved"` |
| B. 集中热水 | `hot_water = "central"`（触发 §5.1.3 循环、§5.2.4 水温提示，本技能不展开） |
| C. 暂不考虑 | `hot_water = "none"` → TIP |
| 燃气热水器位置 | `gas_heater_location = bathroom | kitchen | balcony`；**bathroom 直接 WARN** |

---

## Q6 水压与计量

| 问题 | 记录 |
|---|---|
| 入户/末端水压有无实测或供水公司数据？ | `outlet_pressure_mpa` |
| 是否设减压阀？ | `pressure_reducer` |
| 水表位置是否便于检修？ | `meter_accessible`（false → WARN） |
| 有无中水/雨水回用管与生活给水直连？ | `cross_connection`（true → WARN） |

---

## plumbing.json 模板

```json
{
  "water_source": "municipal",
  "rain_sewer_separate": true,
  "septic": {
    "volume_m3": 2.0,
    "raised_mm": 150,
    "vent": true,
    "access": true,
    "greywater_into_septic": false
  },
  "risers_shared": false,
  "drain_through_bedroom": false,
  "floor_drain_seal_mm": 50,
  "bell_trap": false,
  "hot_water": "reserved",
  "gas_heater_location": "balcony",
  "meter_accessible": true,
  "cross_connection": false
}
```

> 标高类字段（`indoor_floor_m` / `outdoor_manhole_cover_m` / `outlet_pressure_mpa`）只有实测或供水数据才填，否则留空，脚本按未确认给 TIP。

---

## 复述确认（跑之前）

把 plumbing.json 逐条念一遍，特别是：`rain_sewer_separate`、`gas_heater_location`、`greywater_into_septic`、`water_source`。
这四项一旦填错，结论会反向。用户点头后再落盘、再跑脚本。
