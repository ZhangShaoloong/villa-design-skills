# sketch.json 数据结构与字段映射

> Mode B 的**唯一中间产物**：草图识读结果。它既不是 `answers.json`（那是问答答案），也不是 `spec.json`（那是出图契约）。
> 由 `scripts/sketch_parse.py` 生成/消费；位图草图由主持人按本 schema 手工填写后交给同一脚本做换算与自检。
> 单位：像素部分 = 草图原图坐标；`norm` = 0–1 归一化；`mm` = 换算后的毫米。**mm 字段一律带 `assumed: true`**。

---

## 1. 完整结构

```json
{
  "meta": {
    "mode": "sketch",
    "source": "yard-sketch.svg",
    "source_type": "svg_auto | svg_assisted | raster_visual",
    "date": "2026-11-12",
    "scale_mode": "A | B | C",
    "scale_mm_per_px": 12.5,
    "scale_note": "按草图标注 16m / 边界像素宽 1280px 标定",
    "north": "up",
    "north_confidence": "high | medium | low",
    "image_px": [1400, 1000]
  },
  "site_poly_px": [[100, 80], [1380, 80], [1380, 960], [100, 960]],
  "site_bbox_px": [100, 80, 1280, 880],
  "site_bbox_norm": [0, 0, 1, 1],
  "site_mm": { "width": 16000, "depth": 22000, "assumed": true },
  "shape": "rect | irregular",
  "road_side": "s",
  "road_confidence": "medium",
  "dimensions": [
    { "label": "16m", "mm": 16000, "ref": "w", "confidence": "high" }
  ],
  "building": {
    "bbox_px": [300, 420, 980, 480],
    "bbox_norm": [0.156, 0.386, 0.766, 0.545],
    "bbox_mm": { "x": 2500, "y": 9900, "w": 12250, "d": 12000, "assumed": true },
    "confidence": "high",
    "label": "主楼"
  },
  "annex": [
    {
      "bbox_px": [1080, 120, 260, 180],
      "bbox_mm": { "x": 12250, "y": 18250, "w": 3250, "d": 2250, "assumed": true },
      "uses": ["工具房", "设备房"],
      "confidence": "medium",
      "label": "配房"
    }
  ],
  "zones": [
    { "type": "thresh",  "name": "前院 · 院坝", "bbox_px": [120, 620, 1250, 300],
      "bbox_mm": { "x": 250, "y": 250, "w": 15600, "d": 7500, "assumed": true }, "confidence": "high" },
    { "type": "parking", "name": "停车位", "bbox_px": [160, 650, 200, 250],
      "bbox_mm": { "x": 750, "y": 250, "w": 2500, "d": 5000, "assumed": true }, "confidence": "medium" },
    { "type": "garden",  "name": "后院 · 菜地", "bbox_px": [700, 100, 600, 200],
      "bbox_mm": { "x": 7500, "y": 17500, "w": 7500, "d": 2500, "assumed": true }, "confidence": "medium" }
  ],
  "gate": {
    "side": "s",
    "center_px": [300, 1180],
    "center_mm": [4000, 0],
    "center_ratio": 0.25,
    "gate_pos": "left",
    "width_mm": 3000,
    "confidence": "high",
    "note": "缺口中心在临路侧偏左 25%"
  },
  "typology": { "code": "T1", "name": "前院式", "gaps_mm": { "s": 9900, "n": 0, "w": 2500, "e": 1500 },
                "confidence": "medium", "note": "仅作 P2 比选起点，不锁定" },
  "issues": [
    { "level": "WARN", "code": "SCALE_DISTORT", "msg": "房屋占地推得 147 ㎡，占宅基地 41.7%，与手绘观感接近；仍须实测复核" }
  ],
  "missing": ["neighbors", "budget", "family", "rooms"],
  "confirmed": false
}
```

---

## 2. 字段说明

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `meta.scale_mode` | A/B/C | 是 | 见 `sketch-input.md` §5；C 档禁止写 mm 绝对尺寸 |
| `meta.scale_mm_per_px` | number\|null | 是 | C 档为 `null` |
| `meta.north` | up/down/left/right | 是 | 指北针方向；`up` 为默认 |
| `site_poly_px` | [[x,y]…] | 是 | 宅基地边界角点，按顺时针；异形地块靠它保留形状 |
| `site_bbox_px` | [x,y,w,d] | 是 | 边界外接矩形，比例标定基准 |
| `site_mm` | {width,depth,assumed} | C 档可省 | 换算后的绝对尺寸，**assumed 恒为 true** |
| `shape` | rect / irregular | 是 | `poly` 与 `bbox` 面积差 >5% 判 irregular，补问 Q3 四边长度 |
| `road_side` | s/n/e/w | 否 | 缺省 `s`（南侧临路），标 low 置信度并口头确认 |
| `dimensions[]` | 标注列表 | 否 | `ref` 取 `w`（对应 bbox 宽）或 `d`（对应 bbox 深） |
| `building.bbox_mm` | {x,y,w,d,assumed} | C 档可省 | 房屋轮廓，**不生成 rooms/walls** |
| `annex[].uses` | string[] | 是（有配房时） | 缺了下游会 WARN，见 spec-schema `site.annex` |
| `zones[].type` | 枚举 | 是 | 取值必须落在 spec 的 zones 类型表内 |
| `gate.center_px` | [x,y] | 是（有门时） | 缺口中点的草图像素坐标 |
| `gate.center_mm` | [x,y]\|null | 否 | 换算后的 spec 坐标（左下原点 / y 向上 / mm）；C 档为 `null` |
| `gate.center_ratio` | 0–1 | 是 | 沿所在边的归一化位置；s/n 按 x 从左到右，e/w 按 y 从上到下 |
| `gate.width_mm` | number | 是 | **不按草图线宽量取**，取经验值 3000 / 3400 |
| `typology.code` | T1–T5 / unknown | 是 | 由 `bbox_mm` 四侧 gap 判定 |
| `issues[]` | {level,code,msg} | 是 | 脚本自检结果；有 FAIL 不得进入确认门 |
| `missing[]` | string[] | 是 | 草图读不出、必须补问的答案域 |
| `confirmed` | bool | 是 | **用户看过复核图并确认后置 true**；false 时脚本拒绝导出 spec |
| `meta.confirmed_at` / `confirm_note` | string | 否 | 由 `confirm` 子命令写入，留审计痕迹 |

---

## 3. SVG 自动解析约定（`data-kind`）

`sketch_parse.py --sketch x.svg` 按以下属性识别。**没有 `data-kind` 时**退化为「按 `<text>` 关键词 + 几何大小猜」，并把所有要素 `confidence` 降为 `medium`。

| `data-kind` | 允许的 SVG 元素 | 附加属性 | 映射 |
|---|---|---|---|
| `site` | `rect` / `polygon` / `polyline` | — | `site_poly_px` |
| `building` | `rect` / `polygon` | `data-label` | `building` |
| `annex` | `rect` / `polygon` | `data-label`, `data-uses`（逗号分隔） | `annex[]` |
| `zone` | `rect` / `polygon` | `data-type`（必填）、`data-name` | `zones[]` |
| `gate` | `line` / `rect` | `data-side`（可选） | `gate`；按端点落在哪条边界定 side |
| `road` | `line` / `rect` | `data-side`（可选） | `road_side` |
| `north` | `text` / `line` | — | 读文字中的方向或用箭头端点判向 |
| `dim` | `text` | `data-mm`（数值）、`data-ref`（w/d） | `dimensions[]` |

- 坐标一律**绝对像素**，不接受 `transform`；示例草图生成器产出的就是这种干净 SVG。
- `<text>` 关键词兜底表：`主楼|正房|房` → building；`柴|工具|设备|棚|配房` → annex；`院坝|晒|场` → thresh；`菜|花|园` → garden；`停|车` → parking；`化粪|粪` → septic；`井` → well；`树` → tree；`门` → gate；`路|道` → road。
- 颜色不作为唯一判据（用户可能黑白打印）。

---

## 4. zones.type 取值（与 `spec.json` 一致，不得自造）

`thresh` / `yard` / `parking` / `garden` / `septic` / `well` / `livestock` / `shed` / `tree` / `path`

点状要素（井、树、化粪池）在草图上常是一个点或圆：脚本补最小矩形（septic 1200×1200、well 800×800、tree 1200×1200，单位 mm），并标 `confidence: medium`。

---

## 5. 到 `answers.json` 的映射（草图可代答的题）

| 草图字段 | 代答题目 | 写入 `answers.json` |
|---|---|---|
| `shape` + `site_bbox_px` | Q3 | `site.shape`, `site.road_side` |
| `building.bbox_mm` | Q13 占地 | `house.footprint`（标 `source: sketch`） |
| `annex[]` | Q8b | `yard.annex` |
| `zones[type=parking]` | Q8 | `life.parking: "in_yard_car"` |
| `zones[type=thresh/garden]` | Q9、Q10 | `yard.purposes`, `yard.position` |
| `gate` | Q11 | `yard.gate_side`, `yard.gate_x`, `yard.gate_width` |
| `zones[type=septic/well/tree]` | Q12 | `yard.septic_zone`, `yard.well`, `yard.trees` |
| `road_side` | Q3 | `site.road_side` |

**禁止由草图代答**：Q1（实测宽深）、Q2（预算）、Q4（四邻）、Q5（家庭）、Q6（灶房）、Q13b（房间清单）、Q14（风格）、Q14b（露台）、Q15b（楼梯位置）、Q17–Q20。

---

## 6. 到 `spec.json` 的映射（site 层）

| `sketch.json` | `spec.json` |
|---|---|
| `site_mm.width/depth` | `site.width` / `site.depth` |
| `road_side` | `site.road.side` |
| `gate.side/center_ratio/width_mm` | `site.fence.gate.{side,x/y,w}`（s/n 侧：`x = center_ratio × width`；e/w 侧：`y = center_ratio × depth`） |
| `zones[].bbox_mm` | `site.zones[]`（`name/type/x/y/w/d`） |
| `annex[].bbox_mm` | `site.annex`（`x/y/w/d/uses`） |
| `building.bbox_mm` | **不直接写**；作为一层 `walls` 外轮廓与房间排布的边界约束传给下游 |

`floors[]`、`style`、`standards`、`customs` 一律由补问答案 + `rural-house-2d` 生成，草图不参与。

---

## 7. 自检规则（脚本 `issues[]`）

| 级别 | code | 触发 |
|---|---|---|
| FAIL | `NO_SITE` | 找不到唯一宅基地边界 |
| FAIL | `NO_BUILDING` | 找不到房屋主体块 |
| FAIL | `BUILDING_OUTSIDE` | 房屋块超出宅基地 bbox |
| FAIL | `BAD_GATE` | 院门不落在边界线上，或 side 与 road_side 矛盾 |
| FAIL | `BAD_ZONE_TYPE` | `zones[].type` 不在枚举内 |
| WARN | `SCALE_DISTORT` | 房屋占地率 >0.70 或 <0.15 |
| WARN | `NO_SCALE` | C 档，未写绝对尺寸 |
| WARN | `DIM_CONFLICT` | 多处尺寸标注互相矛盾 |
| WARN | `ZONE_OVERLAP` | 分区两两重叠面积 >20% |
| WARN | `NO_GATE` | 未识别院门，需补问 Q11 |
| WARN | `NO_ROAD` | 未识别临路侧，默认 s |
| WARN | `IRREGULAR_SITE` | 异形地块，需补问四边长度 |
| WARN | `LOW_CONFIDENCE` | 任一必需要素 confidence = low |
| PASS | `SKETCH_OK` | 六类要素齐全、比例一致、门位合法 |

**`confirmed: false` 时 `--to-spec` 拒绝导出**（退出码 3），强制先过人工确认门。
