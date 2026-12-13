---
name: rural-villa-exterior
description: 农村自建别墅庭院外观图生成。读取 rural-house-2d 产出的 spec.json（二维平面方案），按「先询问再生成」的六问流程确定外装材质与配色，产出鸟瞰外观、街景人视、正立面标注、材质板四张 SVG 技术图 + 材料造价表 + AI 绘图提示词。当用户要"庭院外观图""外立面效果""别墅外观""外装配色方案"时使用。
---

# 庭院外观图 Skill

给已定平面的农村自建别墅出**庭院外观技术图**（非 AI 写实图）。所有几何（开间、窗洞、层高、院门位置）从二维方案的 `spec.json` 推导，不做美化挪动；外装材质与颜色由六问流程确定。

## 什么时候用

- 用户已有 rural-house-2d 的平面方案（`spec.json`），想要看外观/外立面/庭院样子
- 用户想改外装材质、颜色、院墙、大门样式

不适用：纯概念阶段没有平面（先去跑 rural-house-2d）；要 AI 写实效果图（本 skill 附带 prompt.txt 可喂给 ImageGen，但技术图是主交付）。

## 工作流（先询问 → 再生成）

### 第 1 步：拿到 spec.json

二维方案的项目目录下有 `spec.json`（含 site 宅基地、floors 逐层轮廓与门窗、style）。缺它就先跑 rural-house-2d。

### 第 2 步：六问（读 references/exterior-questions.md）

**顺序固定，不能跳**：外装类型 → 主墙材质 → 主墙颜色 → 门窗型材框色 → 院墙 → 大门。

- 每题给 3–5 个选项 + 推荐项 + 价位/寿命实话；用户说"随便"就按推荐走并记入 decision-log
- 问完先复述一遍结论（如"暖白水包水 + 深灰断桥铝 + 同色院墙 + 深灰铝艺门"）让用户确认
- 材质打架的组合不硬顶，按用户选，出图后在 report 里写代价

可选补问：院坝铺装（Q7）、要不要 AI 意象图（Q8）。

### 第 3 步：写 facade.json

六项回答落成 `facade.json`（格式见 references/exterior-library.md 的「facade.json 结构」节，预设可直接 copy 改色号）。关键字段：

```
facade.style / wall{material,color,unit_price} / base{material,color,h}
accent / roof / window{material,frame} / fence{material,color,h} / gate{material,color} / paving
```

### 第 4 步：出图

```bash
python scripts/exterior_render.py --spec <项目>/spec.json --facade <项目>/facade.json --out <项目>/exterior
```

（纯 Python 标准库，无第三方依赖。要 PNG 可用 Chrome/Edge headless 截图 SVG。）

输出 8 个文件到 `exterior/`：

| 文件 | 内容 |
|---|---|
| `view-axon.svg` | 鸟瞰外观：全院格局 + 六项材质编号标注 |
| `view-street.svg` | 街景人视：院门、院墙、主楼探出、路面 |
| `view-facade.svg` | 正立面：洞口与层高、材料引注、总宽总高尺寸 |
| `palette.svg` | 材质板：六项色号 + 单价，可直接拿去调色询价 |
| `materials.csv` | 分项工程量与造价表（面积×单价） |
| `report.md` | 自检结果 + 造价汇总 + 风格说明 |
| `prompt.txt` | AI 写实效果图提示词（按当前配色生成，可喂 ImageGen） |
| `sheet.html` | 打印稿：四图合一页 |

### 第 5 步：交付

用 present_files 给出 sheet.html（预览）+ 四张 PNG/SVG + materials.csv。报告里必报：造价合计与 ±15% 浮动、自检 WARN 项（如深色满墙、材质超 3 种）。

## 文件结构

```
rural-villa-exterior/
├── SKILL.md                     ← 本文件
├── references/
│   ├── exterior-library.md      ← 知识库：材质价位/寿命/配色比例/风格规则
│   └── exterior-questions.md    ← 六问题库（问法、选项、推荐项、收敛规则）
└── scripts/
    └── exterior_render.py       ← 出图器（spec+facade → 4 图 + 造价 + 自检）
```

## 自检项（render 内置）

- 主墙颜色明度过低满墙 → WARN（深色吸热且显小）
- 主墙+基座+点缀材质超 3 种 → WARN（立面碎）
- 窗框色与墙色明度差不足 → WARN（立面糊）
- 院墙色比主墙抢眼 → WARN（墙是背景）
- 大门色与窗框色无关 → WARN
- 各分项造价合计 → 与 house 面积交叉校验

## 设计依据（详见 references/exterior-library.md）

- 配色 60-30-10 法则：主墙 60%、门窗/院墙 30%、门头点缀 10%
- 材质价位与寿命：仿石漆（水包水）80–130 元/㎡ 15–20 年为主推；真石漆便宜但 10 年翻新；微水泥要抗裂网
- 风格预设：现代简约 / 新中式 / 宋式 / 侘寂，各有固定配色组合
- 院墙是背景不能抢、大门色跟窗框走、勒脚 450mm 压住房子
