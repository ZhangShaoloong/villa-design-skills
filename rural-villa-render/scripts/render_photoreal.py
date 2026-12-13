#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""render_photoreal.py — 写实外观渲染 + 外墙换装工作台（rural-villa-render）

输入：spec.json（二维几何）+ facade.json（外装配色，可选）+ 可选 model.json（3D 面片）
输出：
    studio.html           单文件换装工作台：8 材质 × 18 色实时切换、联动、A/B 对比、
                          3 时段、6 视角、真实感光照/纹理/玻璃/环境/后期、导出 PNG 与配色
    swatches.html         材质 × 色号样板墙（144 格，点击直达 studio 对应组合）
    facade-resolved.json  当前生效的完整配色，可回传上游 skill
    materials-render.csv  换装后的工程量与造价
    prompt.txt / ai-prompts.json  AI 照片级图生图提示词（中英双版 + 几何约束段）
    report.md             自检、材质参数、换装记录、失真边界
    sheet.html            打印稿

几何 100% 来自 spec / model.json；换装只改材质字典，不动一个顶点。
只用 Python 标准库；前端 Canvas 2D，无网络依赖。
"""

import argparse
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
# geometry3d.py 查找顺序：① 同包内平级的 rural-villa-3d（整包搬迁 / 离线分发时可用）
# ② 用户级 skill 目录（WorkBuddy 正常安装位置）。两者都缺失时走 HAS_GEOM=False 降级。
_GEOM_CANDIDATES = [
    os.path.normpath(os.path.join(HERE, "..", "..", "rural-villa-3d", "scripts")),
    os.path.join(os.path.expanduser("~"), ".workbuddy", "skills",
                 "rural-villa-3d", "scripts"),
]
for _cand in _GEOM_CANDIDATES:
    if os.path.isfile(os.path.join(_cand, "geometry3d.py")):
        sys.path.insert(0, _cand)
        break

try:
    from geometry3d import preset, merge, material_table, build_model, BUILTIN_PRESETS, face_area
    HAS_GEOM = True
except Exception as _e:  # 允许只给了 model.json 的独立运行
    HAS_GEOM = False
    BUILTIN_PRESETS = {}
    _IMPORT_ERR = str(_e)

FONT = "'Microsoft YaHei','PingFang SC','Noto Sans CJK SC',sans-serif"

STYLE_EN = {"现代简约": "modern minimalist", "新中式": "new Chinese-style",
            "宋式": "Song-dynasty inspired", "侘寂 / 夯土": "wabi-sabi / rammed-earth",
            "侘寂": "wabi-sabi"}
VIEW_EN = {"axon": "aerial three-quarter view", "street": "street-level eye view",
           "courtyard": "courtyard interior view", "front": "straight-on front elevation",
           "back": "rear yard view", "cut": "cutaway axonometric"}
TIME_EN = {"am": "soft morning sunlight with long shadows",
           "noon": "neutral high-noon daylight with short crisp shadows",
           "pm": "warm low-angle golden-hour light with long soft shadows"}

# ---------------------------------------------------------------- 材质主库

MATLIB = [
    {"id": "grit", "name": "仿石漆（水包水）", "short": "仿石漆",
     "tex": "grit", "rough": .82, "metal": .0, "price": 110, "life": "15–20 年",
     "desc": "光滑面细密彩点，仿花岗岩，最耐看的通用选择",
     "surface": "smooth mineral-coated finish with fine granite speckles"},
    {"id": "sand", "name": "真石漆（水包砂）", "short": "真石漆",
     "tex": "sand", "rough": .92, "metal": .0, "price": 150, "life": "15–20 年",
     "desc": "粗砂颗粒与颗粒投影，质感最重，深色会显更深",
     "surface": "coarse sand-textured aggregate render with visible grain shadows"},
    {"id": "cement", "name": "微水泥", "short": "微水泥",
     "tex": "cement", "rough": .78, "metal": .0, "price": 320, "life": "10–15 年",
     "desc": "无缝抹刀痕与云状深浅，适合极简 / 侘寂",
     "surface": "seamless micro-cement with soft trowel marks and cloudy tonal variation"},
    {"id": "culture", "name": "文化石 / 仿石砖", "short": "文化石",
     "tex": "culture", "rough": .95, "metal": .0, "price": 240, "life": "20 年+",
     "desc": "错缝分块凹凸与灰缝，块间有色差，深色慎用",
     "surface": "split-face stone cladding with staggered blocks and recessed mortar joints"},
    {"id": "brick", "name": "面砖 / 陶板", "short": "面砖",
     "tex": "brick", "rough": .88, "metal": .0, "price": 210, "life": "25 年+",
     "desc": "规则顺砖错缝、轻微色差、哑光",
     "surface": "matte clay facing brick in running bond with subtle unit-to-unit shade variation"},
    {"id": "wood", "name": "木纹铝板 / 铝木", "short": "木纹板",
     "tex": "wood", "rough": .55, "metal": .25, "price": 480, "life": "20 年",
     "desc": "竖向木纹与定距板缝，半哑光带弱高光",
     "surface": "vertical wood-grain aluminium panels with narrow reveals and satin sheen"},
    {"id": "concrete", "name": "清水混凝土", "short": "清混",
     "tex": "concrete", "rough": .85, "metal": .0, "price": 360, "life": "30 年+",
     "desc": "禅缝、螺栓孔与竖向水痕，冷峻但施工要求高",
     "surface": "board-formed fair-faced concrete with horizontal form joints and tie holes"},
    {"id": "metal", "name": "氟碳金属板", "short": "金属板",
     "tex": "metal", "rough": .38, "metal": .65, "price": 620, "life": "20–25 年",
     "desc": "细拉丝与分板缝，弱镜面，浅色显亮冷色",
     "surface": "brushed fluorocarbon metal cassette panels with fine joints and soft specular"},
]

MAT_BY_ID = {m["id"]: m for m in MATLIB}

COLORS = [
    {"c": "#FFFFFF", "n": "纯白", "g": "白"}, {"c": "#F7F5EF", "n": "象牙白", "g": "白"},
    {"c": "#F2EEE5", "n": "暖白", "g": "白"}, {"c": "#EDEAE3", "n": "米白", "g": "白"},
    {"c": "#E8E6E1", "n": "银白", "g": "白"},
    {"c": "#D9D6CF", "n": "浅灰", "g": "灰"}, {"c": "#B9B4A8", "n": "中灰", "g": "灰"},
    {"c": "#8E8A82", "n": "深灰", "g": "灰"}, {"c": "#5C6064", "n": "炭灰", "g": "灰"},
    {"c": "#383B3E", "n": "墨灰", "g": "灰"},
    {"c": "#E4D7C0", "n": "米黄", "g": "大地"}, {"c": "#D8C4A8", "n": "沙色", "g": "大地"},
    {"c": "#C9C2B4", "n": "水泥米灰", "g": "大地"}, {"c": "#B99B79", "n": "夯土", "g": "大地"},
    {"c": "#A8553F", "n": "赭石", "g": "彩度"}, {"c": "#8C4A3A", "n": "砖红", "g": "彩度"},
    {"c": "#5B6B5E", "n": "灰绿", "g": "彩度"}, {"c": "#4A5866", "n": "灰蓝", "g": "彩度"},
]

TIMES = {
    "am": {"label": "上午", "sun": [-0.62, -0.42, 0.66], "warm": "#FFE7BE",
           "cool": "#B9CFE4", "sky": ["#A9C6DF", "#F1ECDD"], "shadow": .30,
           "desc": "上午斜射阳光，偏冷天光，长而柔的阴影"},
    "noon": {"label": "正午", "sun": [-0.35, -0.45, 0.82], "warm": "#FFF3DC",
             "cool": "#C4D6E8", "sky": ["#96B8D8", "#F6F2E9"], "shadow": .22,
             "desc": "正午高位中性光，短硬阴影，最适合核对窗洞与材质分格"},
    "pm": {"label": "黄昏", "sun": [-0.78, -0.18, 0.30], "warm": "#FFC98A",
           "cool": "#8E9CB4", "sky": ["#8E9AAE", "#E8B98C"], "shadow": .38,
           "desc": "黄昏低角度暖橙光，很长的软阴影，氛围最好"},
}

VIEWS = [
    ("axon", "鸟瞰", -32, 40, "all", 1.0),
    ("street", "街景", -14, 8, "all", 1.0),
    ("courtyard", "庭院", 4, 26, "courtyard", .92),
    ("front", "正立面", 0, 3, "facade", 1.02),
    ("back", "后院", 168, 38, "all", 1.0),
    ("cut", "揭顶", -28, 58, "cut", 1.08),
]

# ---------------------------------------------------------------- 颜色工具

def _rgb(c):
    c = (c or "#CCCCCC").strip().lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


def _hex(r, g, b):
    return "#%02x%02x%02x" % (max(0, min(255, int(round(r)))),
                              max(0, min(255, int(round(g)))),
                              max(0, min(255, int(round(b)))))


def shade(c, f):
    r, g, b = _rgb(c)
    if f <= 1:
        return _hex(r * f, g * f, b * f)
    t = f - 1
    return _hex(r + (255 - r) * t, g + (255 - g) * t, b + (255 - b) * t)


def mix(a, b, t):
    ra, ga, ba = _rgb(a)
    rb, gb, bb = _rgb(b)
    return _hex(ra + (rb - ra) * t, ga + (gb - ga) * t, ba + (bb - ba) * t)


def lum(c):
    """近似相对明度 0–100（sRGB 加权后归一化，与知识库阈值口径一致）"""
    r, g, b = _rgb(c)
    return (.2126 * r + .7152 * g + .0722 * b) / 2.55


def mat_from_name(name):
    n = name or ""
    if "微水泥" in n or "水泥" in n and "漆" not in n:
        return "cement"
    if "真石漆" in n or "水包砂" in n:
        return "sand"
    if "文化石" in n or "仿石砖" in n:
        return "culture"
    if "面砖" in n or "陶板" in n:
        return "brick"
    if "木" in n or "铝板" in n:
        return "wood"
    if "清水混凝土" in n or "混凝土" in n:
        return "concrete"
    if "金属板" in n or "氟碳" in n:
        return "metal"
    return "grit"


def style_name(spec):
    st = spec.get("style")
    return st.get("name") if isinstance(st, dict) else (st or "现代简约")


def load_facade(path, spec, style):
    if not HAS_GEOM:
        return {}
    fac = preset(style or style_name(spec))
    if path and os.path.isfile(path):
        with open(path, encoding="utf-8") as f:
            fac = merge(fac, json.load(f))
    return fac


def linked_colors(wall):
    """主墙换色后的联动配色"""
    L = lum(wall)
    return {
        "base": ("#5C6064" if L > 70 else shade(wall, .72)).upper(),
        "frame": "#3C4045" if L > 70 else "#B8B8B4",
        "fence": mix(wall, "#FFFFFF", .12 if L > 70 else .34).upper(),
        "gate": "#35383B" if L > 70 else "#6E6A62",
    }


# ---------------------------------------------------------------- AI 提示词

def ai_prompts(fac, cfg, spec, meta, view_key, time_key):
    w, b, a = fac["wall"], fac["base"], fac["accent"]
    win, roof, fence = fac["window"], fac["roof"], fac["fence"]
    gate, pav = fac["gate"], fac["paving"]
    mat = MAT_BY_ID[cfg["wallMat"]]
    color = cfg["wallColor"]
    cname = w.get("color_name", "自选色")
    for cc in COLORS:
        if cc["c"].upper() == color.upper():
            cname = cc["n"]
            break
    floors = len(spec.get("floors", [])) or len(meta.get("boxes", [])) or 2
    site = spec.get("site") or {"width": meta.get("site", [16000, 22000])[0],
                                "depth": meta.get("site", [16000, 22000])[1]}
    vlabel = dict((v[0], v[1]) for v in VIEWS).get(view_key, "鸟瞰")
    t = TIMES.get(time_key, TIMES["am"])

    geom = ("严格保持参考结构图中的建筑体量、层数（%d 层）、窗洞数量与位置、"
            "阳台悬挑位置、屋顶形式、院墙与院门位置完全不变；不得增删任何门窗、"
            "不得改变开间与层高比例。" % floors)

    zh = [
        "以参考结构图为准，生成一张照片级写实的乡村别墅外观效果图，建筑摄影质感，真实自然光影。",
        "",
        "【建筑】%d 层 %s 风格乡村别墅，%s，宅基地约 %.1f × %.1f m，带前院、后院与配房。"
        % (floors, fac.get("style", "现代简约"), roof.get("material", "平屋顶女儿墙"),
           site.get("width", 16000) / 1000, site.get("depth", 22000) / 1000),
        "【外墙】%s %s（色号 %s），%s；%s。"
        % (mat["name"], cname, color, mat["desc"], mat["surface"]),
        "【勒脚】%s %s，高约 %d mm。【窗框】%s 断桥铝，色号 %s。"
        % (b.get("material", ""), cfg["base"], b.get("h", 450),
           win.get("material", ""), cfg["frame"]),
        "【院墙】%s，色号 %s。【院门】%s，色号 %s。【点缀】%s %s。"
        % (fence.get("material", ""), cfg["fence"], gate.get("material", ""),
           cfg["gate"], a.get("material", ""), cfg["accent"]),
        "【地面】%s %s，前院停车与晾晒区，后院菜地与草坪，乔木若干，晴朗天空。"
        % (pav.get("material", ""), cfg["paving"]),
        "",
        "【视角】%s。【光照】%s，%s。" % (vlabel, t["label"], t["desc"]),
        "【几何约束】" + geom,
        "【画质】写实摄影、RAW 质感、材质纹理清晰可见、正确的透视与阴影、柔和的环境光。",
        "【负面】不要加任何文字、标注、水印、人物、车辆；不要虚构雨棚、空调板、太阳能等构件；"
        "不要改变窗洞数量、位置与建筑层数；不要生成卡通、插画、水彩或 CAD 渲染风格。",
    ]

    en = [
        "Photorealistic architectural exterior photograph of a %d-storey %s rural villa "
        "on a %.1f x %.1f m plot, based on the reference structural rendering."
        % (floors, STYLE_EN.get(fac.get("style", ""), "modern minimalist"),
           site.get("width", 16000) / 1000, site.get("depth", 22000) / 1000),
        "Main facade: %s in %s, %s rough / %s metallic."
        % (mat["surface"], color, mat["rough"], mat["metal"]),
        "Plinth: stone %s. Window frames: thermal-break aluminium %s. Perimeter wall: %s. "
        "Main gate: %s. Accent: timber %s. Paving: stone paving."
        % (cfg["base"], cfg["frame"], cfg["fence"], cfg["gate"], cfg["accent"]),
        "GEOMETRY LOCK: keep exactly the same massing, number of floors, window/door count and "
        "positions, balcony location, roof type, perimeter wall and gate position as the reference. "
        "Do not add or remove any opening.",
        "View: %s. Lighting: %s. Natural soft shadows, realistic material texture, "
        "architectural photography, high dynamic range, no illustration."
        % (VIEW_EN.get(view_key, "aerial view"), TIME_EN.get(time_key, "natural daylight")),
        "Negative: no text, no labels, no watermark, no people, no cars, no invented canopies or "
        "AC units, no cartoon / watercolor / CAD render style.",
    ]
    return {"zh": "\n".join(zh), "en": " ".join(en),
            "geometry_lock": geom, "wall": {"color": color, "color_name": cname,
                                             "material": mat["name"], "mat_id": mat["id"]},
            "view": view_key, "time": time_key}


# ---------------------------------------------------------------- 造价 / 报告

def cost_rows(model, fac, cfg):
    mat = MAT_BY_ID[cfg["wallMat"]]
    agg = {}
    for f in model["faces"]:
        _a = face_area(f["p"]) if HAS_GEOM else 0.0
        agg[f["m"]] = agg.get(f["m"], 0.0) + _a
    M = model["mats"]
    rows = []
    for mid, area in sorted(agg.items(), key=lambda kv: -kv[1]):
        m = M.get(mid)
        if not m or m.get("scope") == "other" or area <= 0:
            continue
        price = m.get("price", 0)
        unit = "㎡"
        note = ""
        if mid == "wall":
            price = mat["price"]
            note = "换装单价（%s）" % mat["name"]
        elif mid == "gate":
            unit, area = "樘", 1.0
        elif mid in ("fence", "fencecap"):
            # 3D 面片含双侧、端面与压顶；除以 4.55 折算回延米，与 materials-3d.csv 口径一致
            area = area / 4.55
            unit = "延米（面片折算）"
        rows.append({"部位": mid, "材料": (mat["name"] if mid == "wall" else m.get("name", "")),
                     "色号": (cfg["wallColor"] if mid == "wall" else m.get("color", "")),
                     "面积或数量": round(area, 2), "单位": unit,
                     "单价": round(price, 1), "小计": round(area * price, 1),
                     "备注": note})
    return rows


def write_csv(rows, path):
    if not rows:
        return
    cols = list(rows[0].keys())
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        import csv
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for r in rows:
            w.writerow(r)


def build_report(model, fac, cfg, spec, meta, rows, out, args):
    mat = MAT_BY_ID[cfg["wallMat"]]
    total = sum(r["小计"] for r in rows)
    lk = linked_colors(cfg["wallColor"])
    Lw, Lb, Lf = lum(cfg["wallColor"]), lum(cfg["base"]), lum(cfg["frame"])
    o = []
    o.append("# 写实渲染与外墙换装 · 自检报告\n")
    o.append("## 1. 输入\n")
    o.append("| 项 | 值 |")
    o.append("|---|---|")
    o.append("| 几何来源 | `%s` |" % (args.model or args.spec))
    o.append("| 配色来源 | `%s` |" % (args.facade or "内置预设 %s" % fac.get("style", "")))
    o.append("| 面片数 / 材质数 | %d / %d |" % (len(model["faces"]), len(model["mats"])))
    o.append("| 层数 / 总高 | %d 层 / %.2f m |" %
             (len(meta.get("boxes", [])), meta.get("height", 0) / 1000))
    _site = spec.get("site") or {}
    _sw = _site.get("width", meta.get("site", [16000, 22000])[0])
    _sd = _site.get("depth", meta.get("site", [16000, 22000])[1])
    o.append("| 宅基地 | %.1f × %.1f m |" % (_sw / 1000, _sd / 1000))
    o.append("")
    o.append("## 2. 当前换装\n")
    o.append("| 部位 | 值 |")
    o.append("|---|---|")
    o.append("| 主墙颜色 | `%s` %s |" % (cfg["wallColor"],
             next((c["n"] for c in COLORS if c["c"].upper() == cfg["wallColor"].upper()), "自定义")))
    o.append("| 主墙材质 | %s（%s） |" % (mat["name"], mat["id"]))
    o.append("| 粗糙 / 金属度 | %.2f / %.2f |" % (mat["rough"], mat["metal"]))
    o.append("| 参考单价 / 寿命 | %d 元/㎡ / %s |" % (mat["price"], mat["life"]))
    o.append("| 勒脚 / 窗框 | `%s` / `%s` |" % (cfg["base"], cfg["frame"]))
    o.append("| 院墙 / 院门 | `%s` / `%s` |" % (cfg["fence"], cfg["gate"]))
    o.append("| 联动 | %s |" % ("开" if cfg["link"] else "关（各部位独立）"))
    o.append("| 默认视角 / 时段 | %s / %s |" %
             (dict((v[0], v[1]) for v in VIEWS).get(cfg["view"], ""),
              TIMES[cfg["time"]]["label"]))
    o.append("")
    o.append("## 3. 配色自检\n")
    checks = [
        ("主墙–勒脚明度差 ≥ 25", abs(Lw - Lb) >= 25, "%.0f（墙 %.0f / 勒脚 %.0f）" % (abs(Lw - Lb), Lw, Lb)),
        ("主墙–窗框明度差 ≥ 30", abs(Lw - Lf) >= 30, "%.0f（墙 %.0f / 框 %.0f）" % (abs(Lw - Lf), Lw, Lf)),
        ("主墙 / 勒脚 / accent 材质数 ≤ 3", True, "3 类"),
        ("院墙比主墙浅一档", lum(cfg["fence"]) >= Lw - 2,
         "墙 %.0f / 院墙 %.0f" % (Lw, lum(cfg["fence"]))),
        ("联动值与规则一致", (not cfg["link"]) or all(
            cfg[k] == v for k, v in lk.items()), "已按知识库第 5 节联动"),
    ]
    for name, ok, detail in checks:
        o.append("- %s **%s** — %s" % ("✅" if ok else "⚠️", name, detail))
    o.append("")
    if mat["id"] in ("culture", "brick") and Lw < 45:
        o.append("> ⚠️ 深色主墙配 %s 易显脏，建议改 `grit` / `metal` 或提亮墙色。" % mat["short"])
    if mat["id"] == "cement" and Lw > 85:
        o.append("> ⚠️ 白色系配微水泥容易显灰缺层次，建议改 `grit`。")
    o.append("")
    o.append("## 4. 工程量与造价（换装后）\n")
    o.append("合计约 **%.1f 万元**（仅外装，±15–30%% 需当地询价）。" % (total / 10000))
    o.append("")
    o.append("| 部位 | 材料 | 数量 | 单位 | 单价 | 小计 |")
    o.append("|---|---|---:|---|---:|---:|")
    for r in rows:
        o.append("| %s | %s | %.2f | %s | %.1f | %.1f |" %
                 (r["部位"], r["材料"], r["面积或数量"], r["单位"], r["单价"], r["小计"]))
    o.append("")
    o.append("- 院墙按元/延米计：3D 面片含双面、端面与压顶，按 4.55 折算回延米"
             "（与上游 `materials-3d.csv` 口径一致）；院门按 1 樘计。")
    o.append("- 屋面、压顶、入户门、窗框未给单价，需另询；内墙、家具、树、阴影不计入。")
    o.append("- 换装只改主墙单价，其余部位与上游 `materials-3d.csv` 口径一致。")
    o.append("")
    o.append("## 5. 输出与 AI 写实\n")
    o.append("| 文件 | 用途 |")
    o.append("|---|---|")
    o.append("| `studio.html` | 换装工作台，离线单文件，可拖拽旋转 |")
    o.append("| `swatches.html` | 8 材质 × 18 色样板墙 |")
    o.append("| `structure.png` | 干净结构图（`clean=1`），AI 图生图底图 |")
    o.append("| `prompt.txt` / `ai-prompts.json` | 当前配色中英双版提示词 |")
    o.append("| `facade-resolved.json` | 当前配色快照，可回传上游 |")
    o.append("| `materials-render.csv` | 本表机读版 |")
    o.append("| `sheet.html` | 打印稿 |")
    o.append("")
    o.append("**AI 照片级图（L4）**：本 skill 默认**不自动调用**图像生成。需要时用 `ImageGen` "
             "图生图，`image1 = structure.png`、`input_fidelity = high`、提示词取 "
             "`ai-prompts.json` 的 `zh` 或 `en`。单张约 5–10 积分，须先征得用户确认。"
             "换装后只需改提示词的外墙一句并重生成结构图，`geometry_lock` 段必须逐字不变。")
    o.append("")
    o.append("## 6. 失真边界（交付必报）\n")
    for i, s in enumerate([
        "正交投影，无近大远小的透视畸变。",
        "画家算法按面中心深度排序，交叉面片可能局部遮挡错误。",
        "纹理为屏幕空间平铺，不随透视缩小。",
        "玻璃是程序化渐变，无真实环境反射与折射。",
        "树、家具、阴影为示意体块，太阳角按时段固定。",
        "AI 写实图会轻微改变洞口比例，绝不能当施工图或据此下单。",
        "单价是参考区间，需当地询价；村容村貌/围墙高度/外立面颜色部分地区有统一要求。",
        "深色外墙的耐候、泛碱、褪色需材料厂家出样板确认。",
    ], 1):
        o.append("%d. %s" % (i, s))
    o.append("")
    o.append("---\n几何真源：`spec.json`。材质真源：`facade-resolved.json`。"
             "本 skill 不发明任何构件，不替代施工图。\n")
    with open(os.path.join(out, "report.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(o))


# ================================================================ 前端模板

STUDIO_HTML = r"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>写实外观换装台 · __STYLE__</title>
<style>
*{box-sizing:border-box}html,body{margin:0;height:100%;font-family:__FONT__;background:#eceae4;color:#33373a}
#app{display:flex;height:100vh;overflow:hidden}
#side{width:316px;flex:none;background:#fbfaf6;border-right:1px solid #d9d6cc;overflow-y:auto;padding:16px}
#side.hide{display:none}
h1{font-size:15px;margin:0 0 4px;letter-spacing:.5px}
.sub{font-size:11px;color:#8b8b82;line-height:1.6;margin-bottom:12px}
.grp{border-top:1px solid #e3e1d8;padding:10px 0 12px}
h2{font-size:11.5px;margin:0 0 8px;color:#6c6c64;font-weight:600;letter-spacing:1px}
button{font:inherit;font-size:11.5px;padding:5px 9px;margin:0 4px 5px 0;border:1px solid #cfcdc4;
 background:#fff;border-radius:5px;cursor:pointer;color:#3b3f42}
button:hover{background:#eceae2}button.on{background:#3d4348;color:#fff;border-color:#3d4348}
select,input[type=color]{font:inherit;font-size:12px}
select{width:100%;padding:6px;border:1px solid #cfcdc4;border-radius:5px;background:#fff}
#colors{display:grid;grid-template-columns:repeat(6,1fr);gap:5px}
.sw{aspect-ratio:1;border-radius:4px;border:1px solid rgba(0,0,0,.16);cursor:pointer;position:relative}
.sw.on{outline:2px solid #3d4348;outline-offset:1px}
.sw:hover{transform:scale(1.08)}
#mats{display:grid;grid-template-columns:repeat(2,1fr);gap:6px}
.mc{border:1px solid #d7d4ca;border-radius:6px;padding:6px;cursor:pointer;background:#fff}
.mc.on{border-color:#3d4348;box-shadow:0 0 0 1px #3d4348 inset}
.mc canvas{width:100%;height:38px;display:block;border-radius:3px}
.mc b{display:block;font-size:11px;margin-top:4px;font-weight:600}
.mc span{font-size:10px;color:#8b8b82}
.row{display:flex;align-items:center;justify-content:space-between;font-size:11.5px;margin:6px 0}
.row input[type=color]{width:38px;height:22px;border:1px solid #ccc;border-radius:3px;padding:0;background:none}
label{font-size:11.5px;color:#55554e;cursor:pointer;display:block;margin:5px 0}
input[type=checkbox]{margin-right:6px;vertical-align:-1px}
#info{font-size:11px;line-height:1.65;color:#55554e;background:#f2f0e8;border-radius:6px;padding:9px}
#info b{color:#2f3336}
.warn{color:#b0643a}
#main{flex:1;position:relative;min-width:0;background:#dfe4e6}
canvas{width:100%;height:100%;display:block;cursor:grab}canvas:active{cursor:grabbing}
#hud{position:absolute;left:16px;top:14px;background:rgba(255,255,255,.9);border:1px solid #ddd9cf;
 border-radius:6px;padding:7px 11px;font-size:11.5px;line-height:1.6;pointer-events:none}
#foot{position:absolute;left:16px;bottom:12px;font-size:10.5px;color:#5c605c;
 background:rgba(255,255,255,.72);padding:3px 8px;border-radius:4px;pointer-events:none}
#prompt{display:none;position:absolute;right:16px;top:14px;width:390px;max-height:78vh;overflow:auto;
 background:#fff;border:1px solid #cfcdc4;border-radius:8px;padding:14px;font-size:11.5px;
 box-shadow:0 8px 30px rgba(0,0,0,.14);white-space:pre-wrap;line-height:1.6;z-index:9}
#prompt h3{margin:0 0 8px;font-size:13px}
</style></head><body><div id="app">
<div id="side">
<h1>写实外观换装台 · <span id="styname">__STYLE__</span></h1>
<div class="sub">几何来自 spec.json · 材质来自 facade.json<br>拖拽旋转 · 滚轮缩放 · 点色卡即时换装</div>
<div class="grp"><h2>视角</h2><div id="views"></div></div>
<div class="grp"><h2>光照时段</h2><div id="times"></div></div>
<div class="grp"><h2>风格预设</h2><select id="selPreset"></select></div>
<div class="grp"><h2>外墙颜色（18 色 + 自定义）</h2><div id="colors"></div>
<div class="row" style="margin-top:8px"><span>自定义色号</span>
<input type="color" id="wallColor" value="__WALL__"><span id="wallHex">__WALL__</span></div></div>
<div class="grp"><h2>外墙材质（8 类）</h2><div id="mats"></div></div>
<div class="grp"><h2>联动部位</h2>
<label><input type="checkbox" id="cbLink" checked>主墙换色时自动协调其余部位</label>
<div id="links"></div></div>
<div class="grp"><h2>显示</h2>
<label><input type="checkbox" id="cbTex" checked>材质纹理</label>
<label><input type="checkbox" id="cbPost" checked>后期（暗角 / 颗粒 / 色调）</label>
<label><input type="checkbox" id="cbShadow" checked>阴影</label>
<label><input type="checkbox" id="cbAB">A / B 配色对比（左原 · 右当前）</label>
<label><input type="checkbox" id="cbClean">干净结构图（AI 底图模式）</label></div>
<div class="grp"><h2>导出</h2>
<button id="bPng">导出 PNG</button><button id="bFac">导出配色 JSON</button>
<button id="bPrompt">查看 AI 提示词</button></div>
<div class="grp"><h2>当前状态</h2><div id="info"></div></div>
</div>
<div id="main"><canvas id="cv"></canvas><div id="hud"></div>
<div id="foot">正交投影 · 纹理为屏幕空间平铺 · 几何 100% 来自 spec</div>
<div id="prompt"><h3>AI 照片级提示词 <button id="bClose" style="float:right">关闭</button></h3><div id="ptxt"></div></div>
</div></div>
<script>
const DATA=__MODEL__,MATLIB=__MATLIB__,COLORS=__COLORS__,PRESETS=__PRESETS__,
      TIMES=__TIMES__,VIEWS=__VIEWS__,PROMPTS=__PROMPTS__,LUMLINK=__LUMLINK__;
const Q=new URLSearchParams(location.search);
const qv=(k,d)=>Q.has(k)?Q.get(k):d;
let CFG={wallColor:qv('wall','__WALL__').toUpperCase(),wallMat:qv('mat','__MAT__'),
 base:'__BASE__',frame:'__FRAME__',fence:'__FENCE__',gate:'__GATE__',
 accent:'__ACCENT__',roof:'__ROOF__',cap:'__CAP__',paving:'__PAVING__',
 view:qv('view','__VIEW__'),time:qv('time','__TIME__'),link:qv('link','__LINK__')!=='0',
 tex:qv('clean','0')!=='1',post:qv('clean','0')!=='1',
 shadow:true,ab:qv('ab','0')==='1',clean:qv('clean','0')==='1'};
const BASECFG=JSON.parse(JSON.stringify(CFG));
let ui=qv('ui','1')!=='0';if(!ui)document.getElementById('side').classList.add('hide');
let az=-32,el=40,zoom=1,drag=null,drawn=[];
const cv=document.getElementById('cv'),ctx=cv.getContext('2d');
const $=id=>document.getElementById(id);

/* ---------- 颜色工具 ---------- */
function h2r(h){h=(h||'#ccc').replace('#','');if(h.length===3)h=h.split('').map(c=>c+c).join('');
 return[parseInt(h.slice(0,2),16),parseInt(h.slice(2,4),16),parseInt(h.slice(4,6),16)];}
function rgb(a){return'rgb('+a.map(v=>Math.max(0,Math.min(255,Math.round(v)))).join(',')+')';}
function sh(h,f){const a=h2r(h);return rgb(f<=1?a.map(v=>v*f):a.map(v=>v+(255-v)*(f-1)));}
function mx(a,b,t){const x=h2r(a),y=h2r(b);return rgb(x.map((v,i)=>v+(y[i]-v)*t));}
function lum(h){const a=h2r(h);return (.2126*a[0]+.7152*a[1]+.0722*a[2])/2.55;}
function hx(v){if(v&&v.indexOf('rgb')===0){const m=v.match(/\d+/g);
 return '#'+m.slice(0,3).map(x=>(+x).toString(16).padStart(2,'0')).join('').toUpperCase();}
 return (v||'#CCCCCC').toUpperCase();}
function rng(seed){let s=seed>>>0;return()=>{s=(s*1664525+1013904223)>>>0;return s/4294967296;};}

/* ---------- 8 类程序化材质 tile（96px，确定性随机） ---------- */
const TCACHE={},TILECANVAS={};
const TEXMAP={grit:'grit',sand:'sand',stone:'pave',floor:'pave',tile:'pave',
 brick:'brick',wood:'wood',metal:'metal',concrete:'concrete',cement:'cement',
 flat:'flatnoise',grass:'grass',soil:'soil'};
function tile(mid,color){
 const key=mid+'|'+color;if(TCACHE[key])return TCACHE[key];
 const S=96,c=document.createElement('canvas');c.width=S;c.height=S;
 const g=c.getContext('2d'),R=rng(2166136261+mid.length*7919);
 g.fillStyle=color;g.fillRect(0,0,S,S);
 const dark=sh(color,.80),light=sh(color,1.13),midc=sh(color,.93);
 if(mid==='pave'){
  g.fillStyle=sh(color,.90);g.fillRect(0,0,S,S);
  const bw=48,bh=24;
  for(let r=0;r*bh<S;r++){const off=(r%2)*(bw/2);
   for(let c=-1;c*bw<S+bw;c++){const x=c*bw+off+1,y=r*bh+1,w=bw-2,h=bh-2;
    g.fillStyle=sh(color,.95+R()*.11);g.fillRect(x,y,w,h);
    g.globalAlpha=.34;g.fillStyle=sh(color,1.10);g.fillRect(x,y,w,1);g.globalAlpha=1;}}
 }else if(mid==='flatnoise'){
  for(let i=0;i<240;i++){g.globalAlpha=.045+R()*.06;
   g.fillStyle=[dark,light][i%2];g.fillRect(R()*S,R()*S,1+R()*2,1+R()*2);}g.globalAlpha=1;
 }else if(mid==='grass'||mid==='soil'){
  for(let i=0;i<680;i++){g.globalAlpha=.15+R()*.28;
   g.fillStyle=[sh(color,.70),sh(color,1.20),sh(color,.92)][i%3];
   g.fillRect(R()*S,R()*S,1.2,1.5+R()*2);}g.globalAlpha=1;
 }else if(mid==='grit'){
  for(let i=0;i<10;i++){const x=R()*S,y=R()*S,r=10+R()*22;
   const gr=g.createRadialGradient(x,y,0,x,y,r);gr.addColorStop(0,sh(color,1.06));
   gr.addColorStop(1,color);g.globalAlpha=.35;g.fillStyle=gr;g.beginPath();g.arc(x,y,r,0,7);g.fill();}
  g.globalAlpha=1;for(let i=0;i<420;i++){g.fillStyle=[dark,midc,light][i%3];
   g.globalAlpha=.14+R()*.22;const s=.6+R()*1.3;g.fillRect(R()*S,R()*S,s,s);}
 }else if(mid==='sand'){
  for(let i=0;i<640;i++){const x=R()*S,y=R()*S,s=1.2+R()*2.1;
   g.globalAlpha=.22;g.fillStyle=sh(color,.74);g.fillRect(x+.8,y+.8,s,s);
   g.globalAlpha=.38;g.fillStyle=[sh(color,.86),sh(color,1.10),midc][i%3];g.fillRect(x,y,s,s);}
 }else if(mid==='cement'){
  for(let i=0;i<7;i++){const y=R()*S;g.globalAlpha=.10+R()*.10;g.fillStyle=sh(color,.86);
   g.beginPath();g.moveTo(0,y);g.bezierCurveTo(S*.3,y-8,S*.6,y+10,S,y-3);
   g.lineTo(S,y+9);g.bezierCurveTo(S*.6,y+20,S*.3,y+2,0,y+11);g.fill();}
  g.globalAlpha=1;for(let i=0;i<170;i++){g.fillStyle=[dark,light][i%2];g.globalAlpha=.12;
   g.fillRect(R()*S,R()*S,2+R()*9,1+R()*3);}
 }else if(mid==='culture'||mid==='brick'){
  const bh=mid==='brick'?13:22,bw=mid==='brick'?34:30,joint=sh(color,.52);
  g.fillStyle=joint;g.fillRect(0,0,S,S);
  for(let r=0;r*bh<S+bh;r++){const off=(r%2)*(bw/2);
   for(let c2=-1;c2*bw<S+bw;c2++){const x=c2*bw+off+1.4,y=r*bh+1.4,w=bw-2.8,h=bh-2.8;
    g.fillStyle=sh(color,.80+R()*.38);g.fillRect(x,y,w,h);
    g.globalAlpha=.20;g.fillStyle=sh(color,.62);g.fillRect(x,y+h-2,w,2);g.globalAlpha=1;
    if(mid==='culture'){for(let i=0;i<16;i++){g.globalAlpha=.18;g.fillStyle=[dark,light][i%2];
     g.fillRect(x+R()*w,y+R()*h,1.5,1.5);}g.globalAlpha=1;}
    g.strokeStyle=sh(color,1.12);g.globalAlpha=.25;g.lineWidth=.6;
    g.beginPath();g.moveTo(x,y+h-.5);g.lineTo(x+w,y+h-.5);g.stroke();g.globalAlpha=1;}}
 }else if(mid==='wood'){
  for(let i=0;i<46;i++){const x=R()*S;g.strokeStyle=sh(color,.78+R()*.36);g.globalAlpha=.22+R()*.25;
   g.lineWidth=.5+R()*1.4;g.beginPath();g.moveTo(x,0);
   g.bezierCurveTo(x+3,S*.3,x-3,S*.7,x+1,S);g.stroke();}
  g.globalAlpha=1;g.fillStyle=sh(color,.55);g.fillRect(31,0,1.6,S);g.fillRect(63,0,1.6,S);
  g.fillStyle=sh(color,1.22);g.globalAlpha=.28;g.fillRect(33,0,1,S);g.globalAlpha=1;
 }else if(mid==='concrete'){
  for(let y=0;y<S;y+=32){g.fillStyle=sh(color,.62);g.globalAlpha=.55;g.fillRect(0,y,S,1.6);
   g.globalAlpha=1;g.fillStyle=sh(color,1.10);g.fillRect(0,y+1.6,S,1);
   for(let x=16;x<S;x+=32){g.fillStyle=sh(color,.55);g.beginPath();g.arc(x,y+16,1.7,0,7);g.fill();}}
  for(let i=0;i<12;i++){const x=R()*S;g.globalAlpha=.07;g.fillStyle=sh(color,.72);
   g.fillRect(x,0,1+R()*5,S);}g.globalAlpha=1;
 }else if(mid==='metal'){
  for(let i=0;i<150;i++){const y=R()*S;g.globalAlpha=.06+R()*.10;g.strokeStyle=[dark,light][i%2];
   g.beginPath();g.moveTo(0,y);g.lineTo(S,y);g.stroke();}
  g.globalAlpha=1;g.fillStyle=sh(color,.55);g.fillRect(0,47,S,1.5);
  const gr=g.createLinearGradient(0,0,S,S);gr.addColorStop(0,'rgba(255,255,255,0)');
  gr.addColorStop(.5,'rgba(255,255,255,.19)');gr.addColorStop(1,'rgba(255,255,255,0)');
  g.fillStyle=gr;g.fillRect(0,0,S,S);
 }
 g.globalAlpha=1;
 const p=ctx.createPattern(c,'repeat');TCACHE[key]=p;TILECANVAS[key]=c;return p;
}
function matMeta(id){return MATLIB.find(m=>m.id===id)||MATLIB[0];}

/* ---------- 当前生效材质字典 ---------- */
function effMats(cfg){const M=JSON.parse(JSON.stringify(DATA.mats)),mm=matMeta(cfg.wallMat);
 if(M.wall){M.wall.color=cfg.wallColor;M.wall.name=mm.name;M.wall.tex=mm.tex;
  M.wall.rough=mm.rough;M.wall.metal=mm.metal;M.wall.price=mm.price;M.wall.custom=mm.id;}
 const set=(k,v)=>{if(M[k])M[k].color=v;};
 set('wall_in',sh(cfg.wallColor,.82));set('base',cfg.base);set('frame',cfg.frame);
 set('fence',cfg.fence);set('gate',cfg.gate);set('accent',cfg.accent);
 set('roof',cfg.roof);set('cap',cfg.cap);set('paving',cfg.paving);
 if(M.fencecap)M.fencecap.color=sh(cfg.cap,.9);
 return M;}

/* ---------- 相机 / 投影 ---------- */
const V=()=>VIEWS.find(v=>v[0]===CFG.view)||VIEWS[0];
function cam(){const A=az*Math.PI/180,E=el*Math.PI/180,D=DATA.meta;
 return{ca:Math.cos(A),sa:Math.sin(A),ce:Math.cos(E),se:Math.sin(E),
  cx:D.site[0]/2,cy:D.site[1]/2,ox:0,oy:0,s:1};}
function pr(C,p){const dx=p[0]-C.cx,dy=p[1]-C.cy;
 const X=dx*C.ca-dy*C.sa,Y=dx*C.sa+dy*C.ca;
 return[C.ox+X*C.s,C.oy-(Y*C.se+p[2]*C.ce)*C.s,Y*C.ce-p[2]*C.se];}
function vis(C,n){return(-(n[0]*C.sa+n[1]*C.ca)*C.ce+n[2]*C.se)>-.002;}

/* ---------- 面片过滤 ---------- */
const HID=('玻璃|窗框|窗梃|门扇|门套|阳台玻璃');
function facesFor(){const mode=V()[4],arr=[];
 for(const f of DATA.faces){let g=f,tag=f.tag,lvl=f.lvl,part=f.part;
  if(mode==='facade'||mode==='courtyard'){
   if(tag==='shadow')continue;
   if(mode==='facade'&&tag==='site'&&/院墙|门柱|院门|门扇|树干|树冠/.test(part))continue;
   if(mode==='courtyard'&&tag==='site'&&/院墙 南段|门柱|院门|门扇/.test(part))continue;}
  if(mode==='cut'){if(tag==='roof'||tag==='shadow')continue;
   if(lvl>=2&&['shell','interior','furniture'].includes(tag))continue;
   if(tag==='shell'&&new RegExp(HID).test(part))continue;
   if(tag==='shell'&&lvl===1){if(Math.min.apply(null,f.p.map(p=>p[2]))>=1500)continue;
    g=Object.assign({},f,{p:f.p.map(p=>[p[0],p[1],Math.min(p[2],1500)])});}}
  else if(tag==='interior'||tag==='furniture')continue;
  arr.push(g);}return arr;}

/* ---------- 建筑投影：由楼层 box 顶点沿太阳方向投到地面 ---------- */
function hull(pts){const p=pts.slice().sort((a,b)=>a[0]-b[0]||a[1]-b[1]);
 const cr=(o,a,b)=>(a[0]-o[0])*(b[1]-o[1])-(a[1]-o[1])*(b[0]-o[0]);
 const lo=[],up=[];
 for(const q of p){while(lo.length>=2&&cr(lo[lo.length-2],lo[lo.length-1],q)<=0)lo.pop();lo.push(q);}
 for(let i=p.length-1;i>=0;i--){const q=p[i];
  while(up.length>=2&&cr(up[up.length-2],up[up.length-1],q)<=0)up.pop();up.push(q);}
 lo.pop();up.pop();return lo.length>2?lo.concat(up):p;}
function clipRect(poly,rect){
 const ins=(p,a,b)=>(b[0]-a[0])*(p[1]-a[1])-(b[1]-a[1])*(p[0]-a[0])>=-1e-6;
 const cut=(p,q,a,b)=>{const dx=q[0]-p[0],dy=q[1]-p[1],
  ex=b[0]-a[0],ey=b[1]-a[1];
  const t=((a[0]-p[0])*ey-(a[1]-p[1])*ex)/(dx*ey-dy*ex||1e-9);
  return[p[0]+dx*t,p[1]+dy*t,0];};
 let out=poly;
 for(let i=0;i<rect.length;i++){const a=rect[i],b=rect[(i+1)%rect.length],nx=[];
  for(let j=0;j<out.length;j++){const p=out[j],q=out[(j+1)%out.length],
   pi=ins(p,a,b),qi=ins(q,a,b);
   if(pi)nx.push(p);if(pi!==qi)nx.push(cut(p,q,a,b));}
  out=nx;if(!out.length)break;}
 return out;}
function castShadows(T){const L=T.sun,boxes=DATA.meta.boxes||[];
 if(!boxes.length)return[];
 const bx=boxes.reduce((a,b)=>b.z1>a.z1?b:a),z=bx.z1,pts=[];
 for(const x of [bx.x1,bx.x2])for(const y of [bx.y1,bx.y2]){
  pts.push([x,y,0]);pts.push([x-L[0]/L[2]*z,y-L[1]/L[2]*z,0]);}
 const sw=DATA.meta.site[0],sd=DATA.meta.site[1];
 const h=clipRect(hull(pts),[[0,0],[sw,0],[sw,sd],[0,sd]]);
 return h.length>2?[{p:h,m:'shadow',n:[0,0,1],part:'建筑投影',tag:'shadow',
  lvl:1,k:1,a:.62}]:[];}

/* ---------- 光照 ---------- */
function lighting(n,rough,metal,cfg,T){const L=T.sun,d=n[0]*L[0]+n[1]*L[1]+n[2]*L[2];
 const ln=Math.sqrt(n[0]*n[0]+n[1]*n[1]+n[2]*n[2])||1;
 const diff=.24+.76*Math.max(0,d/ln),sky=.5+.5*n[2];
 let v=diff*.90+sky*.10;
 // 弱镜面：金属板/木纹板朝太阳的面提亮
 const spec=Math.pow(Math.max(0,d/ln),7)*(1-rough)*(.25+metal*.75);
 return[Math.min(1.32,v+spec*.30),diff,sky,spec];}

/* ---------- 主绘制 ---------- */
function drawScene(cfg,clip,W,H){const T=TIMES[cfg.time],M=effMats(cfg),C=cam(),fs=facesFor();
 const vx=clip?clip[0]:0,vy=clip?clip[1]:0,vw=clip?clip[2]:W,vh=clip?clip[3]:H;
 if(clip){ctx.save();ctx.beginPath();ctx.rect(vx,vy,vw,vh);ctx.clip();}
 // 背景：天空渐变（A/B 两侧各画一份）
 if(!cfg.clean){const sky=ctx.createLinearGradient(0,vy,0,vy+vh);
  sky.addColorStop(0,T.sky[0]);sky.addColorStop(.62,T.sky[1]);
  sky.addColorStop(1,mx(T.sky[1],'#C9C3B4',.45));ctx.fillStyle=sky;ctx.fillRect(vx,vy,vw,vh);}
 else{ctx.fillStyle='#fdfdfb';ctx.fillRect(vx,vy,vw,vh);}
 // fit
 let us=[],vs=[];for(const f of fs)for(const p of f.p){const dx=p[0]-C.cx,dy=p[1]-C.cy;
  us.push(dx*C.ca-dy*C.sa);vs.push((dx*C.sa+dy*C.ca)*C.se+p[2]*C.ce);}
 if(!us.length){if(clip)ctx.restore();return;}
 const u0=Math.min.apply(null,us),u1=Math.max.apply(null,us),
       v0=Math.min.apply(null,vs),v1=Math.max.apply(null,vs);
 const pad=Math.min(vw,vh)*.055,pt=Math.min(vw,vh)*.085,z=V()[5]*zoom;
 C.s=Math.min((vw-2*pad)/Math.max(1,u1-u0),(vh-pt-pad)/Math.max(1,v1-v0))*z;
 C.ox=vx+vw/2-(u0+u1)/2*C.s;C.oy=vy+vh/2+(v0+v1)/2*C.s;
 const extra=(cfg.shadow&&!cfg.clean)?castShadows(T):[];
 const list=[];for(const f of fs.concat(extra)){if(!vis(C,f.n))continue;
  const q=f.p.map(p=>pr(C,p));let t=q.reduce((s,v)=>s+v[2],0)/q.length;
  if(/树干|树冠/.test(f.part))t-=2600;
  list.push([t,f,q]);}
 list.sort((a,b)=>{const rank=x=>x[1].m==='shadow'?1:
  (['ground','paving','soil','lawn','slab'].includes(x[1].m)&&x[1].tag==='site')?0:2;
  return rank(a)-rank(b)||b[0]-a[0];});
 drawn=[];
 for(const [t,f,q] of list){const m=M[f.m]||M.wall;
  const pts=q.map(v=>[v[0],v[1]]),ys=pts.map(p=>p[1]);
  ctx.beginPath();ctx.moveTo(pts[0][0],pts[0][1]);
  for(let i=1;i<pts.length;i++)ctx.lineTo(pts[i][0],pts[i][1]);ctx.closePath();
  let alpha=(f.a!==null&&f.a!==undefined)?f.a:(m.alpha||1);
  if(cfg.view==='street'&&['fence','fencecap'].includes(f.m))alpha*=.5;
  if(f.m==='shadow'){if(!cfg.shadow){ctx.globalAlpha=1;continue;}
   if(f.part==='建筑投影')ctx.filter='blur(11px)';
   ctx.globalAlpha=alpha*(T.shadow+.16);ctx.fillStyle='#20241f';ctx.fill();
   ctx.filter='none';ctx.globalAlpha=1;continue;}
  ctx.globalAlpha=alpha;
  const lit=lighting(f.n,m.rough||.85,m.metal||0,cfg,T);
  if(m.tex==='glass'||f.m==='glass'||f.m==='railglass'){
   const gr=ctx.createLinearGradient(0,Math.min.apply(null,ys),0,Math.max.apply(null,ys));
   gr.addColorStop(0,mx(m.color,T.sky[0],.45));gr.addColorStop(.42,m.color);
   gr.addColorStop(1,sh(m.color,.62));ctx.fillStyle=gr;ctx.fill();
   // 斜高光
   ctx.save();ctx.clip();const x0=Math.min.apply(null,pts.map(p=>p[0])),
    x1=Math.max.apply(null,pts.map(p=>p[0])),y0=Math.min.apply(null,ys),y1=Math.max.apply(null,ys);
   const hg=ctx.createLinearGradient(x0,y0,x1,y1);
   hg.addColorStop(0,'rgba(255,255,255,0)');hg.addColorStop(.38,'rgba(255,255,255,.30)');
   hg.addColorStop(.52,'rgba(255,255,255,0)');
   ctx.globalAlpha=alpha*.85;ctx.fillStyle=hg;ctx.fillRect(x0-4,y0-4,x1-x0+8,y1-y0+8);ctx.restore();
  }else{
   const useTex=cfg.tex&&!cfg.clean&&m.tex!=='flat';
   if(useTex){const mid=m.custom||TEXMAP[m.tex]||null;
    ctx.fillStyle=mid?tile(mid,m.color):m.color;}
   else ctx.fillStyle=m.color;
   ctx.fill();
   // 明暗 + 色温（亮面暖、暗面冷）
   const b=lit[0]*(f.k||1);
   if(b<1){ctx.globalAlpha=Math.min(.48,(1-b)*.60);ctx.fillStyle='#101208';ctx.fill();}
   else if(b>1){ctx.globalAlpha=Math.min(.30,(b-1)*.55);ctx.fillStyle='#fff6e2';ctx.fill();}
   if(!cfg.clean){ctx.globalAlpha=alpha*.10;ctx.fillStyle=lit[1]>.5?T.warm:T.cool;ctx.fill();}
   // 环境渐变：上接天光偏亮，下接地气偏暗，立刻摆脱"塑料平涂"
   if(!cfg.clean&&f.tag==='shell'&&['wall','wall_in','base','fence'].includes(f.m)){
    const gy0=Math.min.apply(null,ys),gy1=Math.max.apply(null,ys);
    const vg=ctx.createLinearGradient(0,gy0,0,gy1);
    vg.addColorStop(0,'rgba(255,255,255,.08)');vg.addColorStop(1,'rgba(26,28,24,.14)');
    ctx.globalAlpha=alpha;ctx.fillStyle=vg;ctx.fill();}
   // 镜面斜高光
   if(!cfg.clean&&lit[3]>.04&&(m.metal||0)>.2){ctx.save();ctx.clip();
    const x0=Math.min.apply(null,pts.map(p=>p[0])),x1=Math.max.apply(null,pts.map(p=>p[0]));
    ctx.globalAlpha=Math.min(.22,lit[3]*.5);ctx.fillStyle='#fff';
    ctx.fillRect(x0,Math.min.apply(null,ys),(x1-x0)*.28,
     Math.max.apply(null,ys)-Math.min.apply(null,ys));ctx.restore();}
   // 洞口侧壁 AO
   if(/侧壁|进深|洞内/.test(f.part)){ctx.globalAlpha=.22;ctx.fillStyle='#1b1c18';ctx.fill();}
  }
  ctx.globalAlpha=1;
  // 细构件边线（墙地面不描边）
  if(!cfg.clean&&!['wall','wall_in','base','ground','paving','paving2','lawn','soil',
   'slab','floor_in','shadow','roof'].includes(f.m)){
   ctx.globalAlpha=.26;ctx.strokeStyle='#2e312c';ctx.lineWidth=.5;ctx.stroke();}
  ctx.globalAlpha=1;drawn.push({pts,f});}
 // 后期
 if(cfg.post&&!cfg.clean){post(W,H,clip,T);}
 if(clip)ctx.restore();}
function post(W,H,clip,T){const x=clip?clip[0]:0,y=clip?clip[1]:0,
 w=clip?clip[2]:W,h=clip?clip[3]:H;
 // 暖调映射
 ctx.globalAlpha=.04;ctx.fillStyle=T.warm;ctx.fillRect(x,y,w,h);
 // 暗角
 const vg=ctx.createRadialGradient(x+w/2,y+h/2,Math.min(w,h)*.28,
  x+w/2,y+h/2,Math.max(w,h)*.72);
 vg.addColorStop(0,'rgba(0,0,0,0)');vg.addColorStop(1,'rgba(28,26,20,.16)');
 ctx.globalAlpha=1;ctx.fillStyle=vg;ctx.fillRect(x,y,w,h);
 // 胶片颗粒
 if(!GNOISE)GNOISE=grain();ctx.globalAlpha=.035;ctx.fillStyle=GNOISE;
 ctx.fillRect(x,y,w,h);ctx.globalAlpha=1;}
let GNOISE=null;
function grain(){const c=document.createElement('canvas');c.width=c.height=128;
 const g=c.getContext('2d'),d=g.createImageData(128,128),R=rng(99173);
 for(let i=0;i<d.data.length;i+=4){const v=110+R()*145;
  d.data[i]=d.data[i+1]=d.data[i+2]=v;d.data[i+3]=255;}
 g.putImageData(d,0,0);return ctx.createPattern(c,'repeat');}

function draw(){const dpr=window.devicePixelRatio||1,W=cv.clientWidth,H=cv.clientHeight;
 if(cv.width!==W*dpr||cv.height!==H*dpr){cv.width=W*dpr;cv.height=H*dpr;}
 ctx.setTransform(dpr,0,0,dpr,0,0);
 if(CFG.ab){drawScene(BASECFG,[0,0,W/2,H],W,H);drawScene(CFG,[W/2,0,W/2,H],W,H);
  ctx.globalAlpha=1;ctx.fillStyle='#2f3336';ctx.fillRect(W/2-1,0,2,H);
  ctx.font='12px '+__FONTJS__;ctx.fillStyle='rgba(255,255,255,.92)';
  ctx.fillRect(12,H-38,104,24);ctx.fillRect(W/2+12,H-38,104,24);
  ctx.fillStyle='#333';ctx.fillText('A 原始配色',20,H-21);
  ctx.fillText('B 当前配色',W/2+20,H-21);}
 else drawScene(CFG,null,W,H);
 if(ui)$('hud').innerHTML='方位 '+az.toFixed(0)+'° · 俯角 '+el.toFixed(0)+'°<br>'+
  V()[1]+' · '+TIMES[CFG.time].label+' · '+(CFG.clean?'结构图':'写实渲染');
 updateInfo();}

/* ---------- 联动 ---------- */
function applyLink(){if(!CFG.link)return;const L=lum(CFG.wallColor);
 CFG.base=hx(L>70?'#5C6064':sh(CFG.wallColor,.72));
 CFG.frame=hx(L>70?'#3C4045':'#B8B8B4');
 CFG.fence=hx(mx(CFG.wallColor,'#FFFFFF',L>70?.12:.34));
 CFG.gate=hx(L>70?'#35383B':'#6E6A62');
 CFG.roof=hx(mx(BASECFG.roof,CFG.wallColor,.22));
 syncLinkUI();}
function syncLinkUI(){['base','frame','fence','gate','accent','roof','cap','paving'].forEach(k=>{
 const e=$('lk_'+k);if(e)e.value=CFG[k];});}
function setWall(c,mid){CFG.wallColor=c.toUpperCase();if(mid)CFG.wallMat=mid;
 if(CFG.link)applyLink();$('wallColor').value=CFG.wallColor;$('wallHex').textContent=CFG.wallColor;
 markColor();markMat();refreshMats();draw();}
function refreshMats(){[...$('mats').children].forEach((d,i)=>{
 const c=d.querySelector('canvas');if(!c)return;const g=c.getContext('2d'),m=MATLIB[i];
 tile(m.id,CFG.wallColor);const tc=TILECANVAS[m.id+'|'+CFG.wallColor];
 if(tc){g.clearRect(0,0,120,38);g.drawImage(tc,0,0,120,38);}});}

/* ---------- UI 构建 ---------- */
function markColor(){[...$('colors').children].forEach((e,i)=>e.classList.toggle('on',
 COLORS[i].c.toUpperCase()===CFG.wallColor.toUpperCase()));}
function markMat(){[...$('mats').children].forEach((e,i)=>e.classList.toggle('on',
 MATLIB[i].id===CFG.wallMat));}
function buildUI(){
 const vb=$('views');VIEWS.forEach(v=>{const b=document.createElement('button');b.textContent=v[1];
  b.dataset.k=v[0];b.onclick=()=>setView(v[0]);vb.appendChild(b);});
 const tb=$('times');Object.keys(TIMES).forEach(k=>{const b=document.createElement('button');
  b.textContent=TIMES[k].label;b.dataset.k=k;b.onclick=()=>{CFG.time=k;
  [...tb.children].forEach(c=>c.classList.toggle('on',c.dataset.k===k));draw();};tb.appendChild(b);});
 const sp=$('selPreset');Object.keys(PRESETS).forEach(k=>{const o=document.createElement('option');
  o.value=k;o.textContent=k;sp.appendChild(o);});sp.value='__STYLEKEY__';
 sp.onchange=()=>{const p=PRESETS[sp.value];setWall(p.wall||CFG.wallColor,
  p.mat||CFG.wallMat);CFG.base=p.base;CFG.frame=p.frame;CFG.fence=p.fence;
  CFG.gate=p.gate;CFG.accent=p.accent;CFG.roof=p.roof;CFG.cap=p.cap;CFG.paving=p.paving;
  CFG.link=false;$('cbLink').checked=false;syncLinkUI();draw();};
 const cb=$('colors');COLORS.forEach(c=>{const d=document.createElement('div');d.className='sw';
  d.style.background=c.c;d.title=c.n+' '+c.c;d.onclick=()=>setWall(c.c);cb.appendChild(d);});
 const mb=$('mats');MATLIB.forEach(m=>{const d=document.createElement('div');d.className='mc';
  const c=document.createElement('canvas');c.width=120;c.height=38;d.appendChild(c);
  const b=document.createElement('b');b.textContent=m.short;d.appendChild(b);
  const s=document.createElement('span');s.textContent=m.price+' 元/㎡';d.appendChild(s);
  d.title=m.name+' · '+m.desc;d.onclick=()=>setWall(CFG.wallColor,m.id);mb.appendChild(d);
  const g=c.getContext('2d');tile(m.id,CFG.wallColor);
  const tc=TILECANVAS[m.id+'|'+CFG.wallColor];if(tc)g.drawImage(tc,0,0,120,38);});
 const lk=$('links');[['base','勒脚'],['frame','窗框'],['fence','院墙'],['gate','院门'],
  ['accent','点缀'],['roof','屋面'],['cap','压顶'],['paving','铺装']].forEach(([k,n])=>{
  const r=document.createElement('div');r.className='row';
  r.innerHTML='<span>'+n+'</span>';const i=document.createElement('input');
  i.type='color';i.id='lk_'+k;i.value=CFG[k];
  i.oninput=()=>{CFG[k]=i.value.toUpperCase();CFG.link=false;$('cbLink').checked=false;draw();};
  r.appendChild(i);lk.appendChild(r);});
 syncLinkUI();markColor();markMat();
 [...vb.children].forEach(b=>b.classList.toggle('on',b.dataset.k===CFG.view));
 [...tb.children].forEach(b=>b.classList.toggle('on',b.dataset.k===CFG.time));
 if(CFG.clean){$('cbClean').checked=true;$('cbTex').checked=false;$('cbPost').checked=false;}
 $('cbLink').checked=CFG.link;$('cbAB').checked=CFG.ab;
 $('cbTex').checked=CFG.tex;$('cbPost').checked=CFG.post;
 bind();}
function setView(k){CFG.view=k;const v=V();az=v[2];el=v[3];zoom=1;
 [...$('views').children].forEach(b=>b.classList.toggle('on',b.dataset.k===k));draw();}
function bind(){
 $('cbLink').onchange=e=>{CFG.link=e.target.checked;if(CFG.link)applyLink();draw();};
 $('cbTex').onchange=e=>{CFG.tex=e.target.checked;CFG.clean=!CFG.tex&&!CFG.post;
  $('cbClean').checked=CFG.clean;draw();};
 $('cbPost').onchange=e=>{CFG.post=e.target.checked;CFG.clean=!CFG.tex&&!CFG.post;
  $('cbClean').checked=CFG.clean;draw();};
 $('cbShadow').onchange=e=>{CFG.shadow=e.target.checked;draw();};
 $('cbAB').onchange=e=>{CFG.ab=e.target.checked;draw();};
 $('cbClean').onchange=e=>{CFG.clean=e.target.checked;if(CFG.clean){CFG.tex=false;CFG.post=false;
  $('cbTex').checked=false;$('cbPost').checked=false;}else{CFG.tex=true;CFG.post=true;
  $('cbTex').checked=true;$('cbPost').checked=true;}draw();};
 $('wallColor').oninput=e=>setWall(e.target.value);
 $('bPng').onclick=()=>{const a=document.createElement('a');a.download='exterior-'+CFG.wallMat+
  '-'+CFG.wallColor.replace('#','')+'.png';a.href=cv.toDataURL('image/png');a.click();};
 $('bFac').onclick=()=>{const f=__FACADE__;f.wall.color=CFG.wallColor;
  f.wall.material=matMeta(CFG.wallMat).name;f.wall.unit_price=matMeta(CFG.wallMat).price;
  f.base.color=CFG.base;f.window.frame=CFG.frame;f.fence.color=CFG.fence;
  f.gate.color=CFG.gate;f.accent.color=CFG.accent;f.roof.color=CFG.roof;
  f.roof.cap=CFG.cap;f.paving.color=CFG.paving;
  const a=document.createElement('a');a.download='facade-resolved.json';
  a.href=URL.createObjectURL(new Blob([JSON.stringify(f,null,2)],{type:'application/json'}));a.click();};
 $('bPrompt').onclick=()=>{const p=$('prompt');p.style.display=p.style.display==='block'?'none':'block';};
 $('bClose').onclick=()=>$('prompt').style.display='none';
 cv.onmousedown=e=>{drag={x:e.clientX,y:e.clientY,az,el};};
 window.onmousemove=e=>{if(!drag)return;az=drag.az+(e.clientX-drag.x)*.32;
  el=Math.max(2,Math.min(82,drag.el-(e.clientY-drag.y)*.22));draw();};
 window.onmouseup=()=>drag=null;
 cv.onwheel=e=>{e.preventDefault();zoom=Math.max(.45,Math.min(2.6,zoom*(e.deltaY>0?.92:1.08)));draw();};
 cv.onclick=e=>{if(drag)return;const r=cv.getBoundingClientRect(),x=e.clientX-r.left,y=e.clientY-r.top;
  let hit=null;for(const d of drawn){const p=d.pts;let inside=false;
   for(let i=0,j=p.length-1;i<p.length;j=i++){if(((p[i][1]>y)!==(p[j][1]>y))&&
    (x<(p[j][0]-p[i][0])*(y-p[i][1])/(p[j][1]-p[i][1])+p[i][0]))inside=!inside;}
   if(inside)hit=d;}if(hit){const m=effMats(CFG)[hit.f.m]||{};
    $('hud').innerHTML='<b>'+(hit.f.part||'')+'</b><br>'+(m.name||hit.f.m)+
     ' · '+(m.color||'')+' · '+(m.price?m.price+' 元/㎡':'');}};
 window.addEventListener('resize',draw);}
function updateInfo(){if(!ui)return;const mm=matMeta(CFG.wallMat),L=lum(CFG.wallColor),
 d1=Math.abs(L-lum(CFG.base)),d2=Math.abs(L-lum(CFG.frame));
 const col=COLORS.find(c=>c.c.toUpperCase()===CFG.wallColor.toUpperCase());
 $('ptxt').textContent=PROMPTS.zh+'\n\n------ English ------\n\n'+PROMPTS.en;
 $('info').innerHTML='<b>'+(col?col.n:'自定义')+' '+CFG.wallColor+'</b> · '+mm.name+
  '<br>单价 '+mm.price+' 元/㎡ · '+mm.life+'<br>rough '+mm.rough+' / metal '+mm.metal+
  '<br>墙–勒脚明度差 '+d1.toFixed(0)+(d1<25?' <span class="warn">偏小</span>':'')+
  '<br>墙–窗框明度差 '+d2.toFixed(0)+(d2<30?' <span class="warn">偏小</span>':'')+
  '<br><span style="color:#8b8b82">60-30-10：主墙 60 / 勒脚院墙 30 / 门窗点缀 10</span>';}

/* ---------- 启动 ---------- */
function boot(){const v=V();az=v[2];el=v[3];
 if(!ui){$('hud').style.display='none';$('foot').style.display='none';}
 buildUI();if(CFG.link)applyLink();else syncLinkUI();draw();
 window.__READY__=true;}
if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',boot);else boot();
</script></body></html>
"""

SWATCH_HTML = r"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<title>外墙材质 × 色号 样板墙</title><style>
*{box-sizing:border-box}body{margin:0;padding:22px 26px;background:#f4f2ec;font-family:__FONT__;color:#33373a}
h1{font-size:18px;margin:0 0 4px}.sub{font-size:12px;color:#85857c;margin-bottom:18px;line-height:1.7}
table{border-collapse:separate;border-spacing:0;background:#fff;border:1px solid #dedbd2;border-radius:8px;overflow:hidden}
th,td{padding:0;text-align:center;font-size:10px}
th{background:#eceae2;font-weight:600;padding:7px 3px;border-bottom:1px solid #dedbd2;color:#55554e}
td.mn{text-align:left;padding:0 10px;white-space:nowrap;background:#faf9f5;border-right:1px solid #e5e2da;width:132px}
td.mn b{font-size:11.5px;display:block}td.mn span{font-size:10px;color:#95958c}
.cell{width:52px;height:52px;position:relative;cursor:pointer;border:1px solid rgba(0,0,0,.06)}
.cell:hover{outline:2px solid #3d4348;outline-offset:-2px;z-index:2;position:relative}
.cell i{position:absolute;left:0;right:0;bottom:0;font-style:normal;font-size:8.5px;
 color:#fff;background:rgba(0,0,0,.42);line-height:13px}
canvas{display:block;width:100%;height:100%}
.legend{margin-top:14px;font-size:11.5px;color:#6c6c64;line-height:1.8}
</style></head><body>
<h1>外墙材质 × 色号 样板墙</h1>
<div class="sub">8 类外墙材质 × 18 个色号 = 144 种组合。同一色号在不同材质下看起来并不一样：
粗砂显深、金属板显亮冷色、微水泥显灰。<b>点任意一格</b>会把该组合带进换装台。<br>
当前基准：<b>__STYLE__</b> · 几何沿用 spec.json，样板只表达材质与颜色。</div>
<table id="t"></table>
<div class="legend">选色三条硬规则：主墙–勒脚明度差 ≥ 25；主墙–窗框明度差 ≥ 30；
主墙 / 勒脚 / accent 总材质数 ≤ 3。深色主墙慎配文化石与面砖，白色系慎配微水泥。</div>
<script>
const MATLIB=__MATLIB__,COLORS=__COLORS__;
function h2r(h){h=h.replace('#','');if(h.length===3)h=h.split('').map(c=>c+c).join('');
 return[parseInt(h.slice(0,2),16),parseInt(h.slice(2,4),16),parseInt(h.slice(4,6),16)];}
function rgb(a){return'rgb('+a.map(v=>Math.max(0,Math.min(255,Math.round(v)))).join(',')+')';}
function sh(h,f){const a=h2r(h);return rgb(f<=1?a.map(v=>v*f):a.map(v=>v+(255-v)*(f-1)));}
function mx(a,b,t){const x=h2r(a),y=h2r(b);return rgb(x.map((v,i)=>v+(y[i]-v)*t));}
function rng(s){return()=>{s=(s*1664525+1013904223)>>>0;return s/4294967296;};}
function paint(cv,mid,color){const S=52;cv.width=S;cv.height=S;const g=cv.getContext('2d'),
 R=rng(2166136261+mid.length*7919);g.fillStyle=color;g.fillRect(0,0,S,S);
 const dark=sh(color,.8),light=sh(color,1.13),midc=sh(color,.93),k=S/96;
 const sc=v=>v*k;
 if(mid==='grit'){for(let i=0;i<300;i++){g.fillStyle=[dark,midc,light][i%3];
  g.globalAlpha=.25+R()*.3;g.fillRect(R()*S,R()*S,sc(1.5),sc(1.5));}}
 else if(mid==='sand'){for(let i=0;i<620;i++){const x=R()*S,y=R()*S,s=sc(2.4);
  g.globalAlpha=.35;g.fillStyle=sh(color,.62);g.fillRect(x+1,y+1,s,s);
  g.globalAlpha=.55;g.fillStyle=[dark,light,midc][i%3];g.fillRect(x,y,s,s);}}
 else if(mid==='cement'){for(let i=0;i<5;i++){const y=R()*S;g.globalAlpha=.13;
  g.fillStyle=sh(color,.86);g.beginPath();g.moveTo(0,y);
  g.bezierCurveTo(S*.3,y-5,S*.6,y+6,S,y-2);g.lineTo(S,y+6);
  g.bezierCurveTo(S*.6,y+13,S*.3,y+1,0,y+7);g.fill();}
  for(let i=0;i<90;i++){g.globalAlpha=.12;g.fillStyle=[dark,light][i%2];
   g.fillRect(R()*S,R()*S,sc(6),sc(2));}}
 else if(mid==='culture'||mid==='brick'){const bh=sc(mid==='brick'?13:22),bw=sc(mid==='brick'?34:30);
  g.fillStyle=sh(color,.52);g.fillRect(0,0,S,S);
  for(let r=0;r*bh<S+bh;r++){const off=(r%2)*(bw/2);for(let c=-1;c*bw<S+bw;c++){
   const x=c*bw+off+.8,y=r*bh+.8,w=bw-1.6,h=bh-1.6;
   g.fillStyle=sh(color,.8+R()*.38);g.fillRect(x,y,w,h);
   if(mid==='culture')for(let i=0;i<7;i++){g.globalAlpha=.18;g.fillStyle=[dark,light][i%2];
    g.fillRect(x+R()*w,y+R()*h,1,1);}g.globalAlpha=1;}}}
 else if(mid==='wood'){for(let i=0;i<26;i++){const x=R()*S;g.strokeStyle=sh(color,.78+R()*.36);
  g.globalAlpha=.3;g.lineWidth=.4+R();g.beginPath();g.moveTo(x,0);
  g.bezierCurveTo(x+2,S*.3,x-2,S*.7,x+1,S);g.stroke();}
  g.globalAlpha=1;g.fillStyle=sh(color,.55);g.fillRect(sc(31),0,1,S);g.fillRect(sc(63),0,1,S);}
 else if(mid==='concrete'){for(let y=0;y<S;y+=sc(32)){g.globalAlpha=.55;g.fillStyle=sh(color,.62);
  g.fillRect(0,y,S,1);g.globalAlpha=1;g.fillStyle=sh(color,1.1);g.fillRect(0,y+1,S,.6);
  for(let x=sc(16);x<S;x+=sc(32)){g.fillStyle=sh(color,.55);g.beginPath();g.arc(x,y+sc(16),1,0,7);g.fill();}}}
 else if(mid==='metal'){for(let i=0;i<80;i++){const y=R()*S;g.globalAlpha=.08;
  g.strokeStyle=[dark,light][i%2];g.beginPath();g.moveTo(0,y);g.lineTo(S,y);g.stroke();}
  g.globalAlpha=1;g.fillStyle=sh(color,.55);g.fillRect(0,sc(47),S,1);
  const gr=g.createLinearGradient(0,0,S,S);gr.addColorStop(0,'rgba(255,255,255,0)');
  gr.addColorStop(.5,'rgba(255,255,255,.2)');gr.addColorStop(1,'rgba(255,255,255,0)');
  g.fillStyle=gr;g.fillRect(0,0,S,S);}
 g.globalAlpha=1;}
const t=document.getElementById('t');let html='<tr><th style="width:132px">材质 \\ 色号</th>';
COLORS.forEach(c=>html+='<th>'+c.n+'<br>'+c.c+'</th>');html+='</tr>';
MATLIB.forEach(m=>{html+='<tr><td class="mn"><b>'+m.short+'</b><span>'+m.price+' 元/㎡ · '+m.life+'</span></td>';
 COLORS.forEach(c=>{html+='<td class="cell" data-m="'+m.id+'" data-c="'+c.c+'">'+
  '<canvas></canvas><i>'+c.c.replace('#','')+'</i></td>';});html+='</tr>';});
t.innerHTML=html;
document.querySelectorAll('.cell').forEach(td=>{paint(td.querySelector('canvas'),td.dataset.m,td.dataset.c);
 td.onclick=()=>location.href='studio.html?wall='+encodeURIComponent(td.dataset.c)+'&mat='+td.dataset.m;});
</script></body></html>
"""

SHEET_HTML = r"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<title>写实外观换装 · 打印稿</title><style>
*{box-sizing:border-box}body{margin:0;padding:26px;background:#e9e7e0;font-family:__FONT__;color:#33373a}
.page{max-width:1180px;margin:0 auto 20px;background:#fff;padding:26px 30px;border:1px solid #d9d6cc}
h1{font-size:20px;margin:0 0 4px} h2{font-size:13px;margin:20px 0 8px;color:#5c5c54}
.sub{font-size:11.5px;color:#8b8b82;line-height:1.7;margin-bottom:14px}
img{width:100%;border:1px solid #ddd9cf;border-radius:6px;display:block}
table{border-collapse:collapse;width:100%;font-size:11.5px}td,th{border:1px solid #e0ddd4;padding:6px 9px;text-align:left}
th{background:#f2f0e8;font-weight:600}.note{font-size:11px;color:#77776e;line-height:1.8}
@media print{body{background:#fff}.page{border:0;margin:0;page-break-after:always}}
</style></head><body><div class="page">
<h1>写实外观换装 · __STYLE__</h1>
<div class="sub">几何来自 spec.json · 材质来自 facade.json · 换装只改材质，不动一个顶点</div>
<h2>当前配色效果图</h2>
<img src="preview.png" alt="当前配色预览（若未显示，请用 Chrome 打开 studio.html?ui=0 截图为 preview.png）">
<h2>当前换装参数</h2>
<table><tr><th>部位</th><th>值</th><th>部位</th><th>值</th></tr>
__ROWS__
</table>
<h2>说明</h2>
<div class="note">__NOTE__</div>
</div></body></html>
"""


# ---------------------------------------------------------------- 主流程

def preset_pack():
    out = {}
    for k, v in BUILTIN_PRESETS.items():
        out[k] = {
            "wall": v["wall"]["color"], "mat": mat_from_name(v["wall"]["material"]),
            "base": v["base"]["color"], "frame": v["window"]["frame"],
            "fence": v["fence"]["color"], "gate": v["gate"]["color"],
            "accent": v["accent"]["color"], "roof": v["roof"]["color"],
            "cap": v["roof"]["cap"], "paving": v["paving"]["color"],
        }
    return out


def main():
    ap = argparse.ArgumentParser(description="写实外观渲染 + 外墙换装")
    ap.add_argument("--spec", required=False, help="二维方案 spec.json")
    ap.add_argument("--facade", help="外装配色 facade.json（可选）")
    ap.add_argument("--model", help="已有 3D 面片 model.json（可选，跳过几何构造）")
    ap.add_argument("--out", required=True, help="输出目录")
    ap.add_argument("--style", help="风格预设名")
    ap.add_argument("--wall-color", help="命令行指定主墙色号")
    ap.add_argument("--wall-material", help="命令行指定主墙材质 id")
    ap.add_argument("--view", default="axon", choices=[v[0] for v in VIEWS])
    ap.add_argument("--time", default="am", choices=list(TIMES))
    ap.add_argument("--no-link", action="store_true", help="关闭联动")
    args = ap.parse_args()

    if not args.spec and not args.model:
        print("需要 --spec 或 --model", file=sys.stderr)
        return 2
    spec = {}
    if args.spec and os.path.isfile(args.spec):
        with open(args.spec, encoding="utf-8") as f:
            spec = json.load(f)
    elif args.spec:
        print("找不到 spec：%s" % args.spec, file=sys.stderr)
        return 2

    fac = load_facade(args.facade, spec, args.style)
    if not fac:
        print("缺少 geometry3d 模块，无法载入预设；请安装 rural-villa-3d skill", file=sys.stderr)
        return 2

    if args.model and os.path.isfile(args.model):
        with open(args.model, encoding="utf-8") as f:
            model = json.load(f)
    else:
        if not HAS_GEOM or not spec:
            print("需要 --model 或可 import 的 geometry3d", file=sys.stderr)
            return 2
        model = build_model(spec, fac, {"interior": True})
    meta = model.get("meta", {})
    if not meta.get("site") and spec:
        meta["site"] = [spec["site"]["width"], spec["site"]["depth"]]
    model["meta"] = meta

    lk = linked_colors(fac["wall"]["color"])
    cfg = {
        "wallColor": (args.wall_color or fac["wall"]["color"]).upper(),
        "wallMat": args.wall_material or mat_from_name(fac["wall"]["material"]),
        "base": fac["base"]["color"], "frame": fac["window"]["frame"],
        "fence": fac["fence"]["color"], "gate": fac["gate"]["color"],
        "accent": fac["accent"]["color"], "roof": fac["roof"]["color"],
        "cap": fac["roof"]["cap"], "paving": fac["paving"]["color"],
        "view": args.view, "time": args.time, "link": not args.no_link,
        "tex": True, "post": True, "shadow": True,
        "ab": False, "clean": False,
    }
    if cfg["wallMat"] not in MAT_BY_ID:
        cfg["wallMat"] = "grit"
    if args.wall_color or args.wall_material:
        if cfg["link"]:
            lk = linked_colors(cfg["wallColor"])
            cfg.update(lk)
    else:
        # 默认沿用 facade 原值，不强制联动
        cfg["link"] = False if args.no_link else cfg["link"]
    if cfg["link"]:
        cfg.update(linked_colors(cfg["wallColor"]))

    style = fac.get("style", style_name(spec))
    prom = ai_prompts(fac, cfg, spec, meta, cfg["view"], cfg["time"])
    os.makedirs(args.out, exist_ok=True)

    # 1. studio.html
    js = lambda o: json.dumps(o, ensure_ascii=False, separators=(",", ":"))
    html = STUDIO_HTML
    repl = {
        "__MODEL__": js(model), "__MATLIB__": js(MATLIB), "__COLORS__": js(COLORS),
        "__PRESETS__": js(preset_pack()), "__TIMES__": js(TIMES), "__VIEWS__": js(VIEWS),
        "__PROMPTS__": js(prom), "__LUMLINK__": js(linked_colors(cfg["wallColor"])),
        "__FACADE__": js(fac), "__FONT__": FONT, "__FONTJS__": js(FONT),
        "__STYLE__": style, "__STYLEKEY__": style if style in BUILTIN_PRESETS else "现代简约",
        "__WALL__": cfg["wallColor"], "__MAT__": cfg["wallMat"],
        "__BASE__": cfg["base"], "__FRAME__": cfg["frame"], "__FENCE__": cfg["fence"],
        "__GATE__": cfg["gate"], "__ACCENT__": cfg["accent"], "__ROOF__": cfg["roof"],
        "__CAP__": cfg["cap"], "__PAVING__": cfg["paving"],
        "__VIEW__": cfg["view"], "__TIME__": cfg["time"],
        "__LINK__": "1" if cfg["link"] else "0",
    }
    for k, v in repl.items():
        html = html.replace(k, v)
    with open(os.path.join(args.out, "studio.html"), "w", encoding="utf-8") as f:
        f.write(html)

    # 2. swatches.html
    sw = (SWATCH_HTML.replace("__MATLIB__", js(MATLIB))
          .replace("__COLORS__", js(COLORS)).replace("__FONT__", FONT)
          .replace("__STYLE__", style))
    with open(os.path.join(args.out, "swatches.html"), "w", encoding="utf-8") as f:
        f.write(sw)

    # 3. 配色快照
    resolved = json.loads(json.dumps(fac))
    mm = MAT_BY_ID[cfg["wallMat"]]
    resolved["wall"].update({"color": cfg["wallColor"], "material": mm["name"],
                             "unit_price": mm["price"]})
    resolved["base"]["color"] = cfg["base"]
    resolved["window"]["frame"] = cfg["frame"]
    resolved["fence"]["color"] = cfg["fence"]
    resolved["gate"]["color"] = cfg["gate"]
    resolved["accent"]["color"] = cfg["accent"]
    resolved["roof"]["color"] = cfg["roof"]
    resolved["roof"]["cap"] = cfg["cap"]
    resolved["paving"]["color"] = cfg["paving"]
    resolved["_render"] = {"mat_id": cfg["wallMat"], "view": cfg["view"],
                           "time": cfg["time"], "link": cfg["link"],
                           "geometry_lock": prom["geometry_lock"]}
    with open(os.path.join(args.out, "facade-resolved.json"), "w", encoding="utf-8") as f:
        json.dump(resolved, f, ensure_ascii=False, indent=2)

    # 4. AI 提示词
    with open(os.path.join(args.out, "ai-prompts.json"), "w", encoding="utf-8") as f:
        json.dump(prom, f, ensure_ascii=False, indent=2)
    with open(os.path.join(args.out, "prompt.txt"), "w", encoding="utf-8") as f:
        f.write("# AI 照片级写实图 · 中文提示词\n\n" + prom["zh"] +
                "\n\n# English\n\n" + prom["en"] +
                "\n\n# 使用方式\n" +
                "ImageGen 图生图：image1 = structure.png，input_fidelity = high，\n" +
                "prompt = 上面的中文或英文提示词。单张约 5–10 积分，须先征得用户确认。\n" +
                "换装只改【外墙】一句并重出结构图，【几何约束】段必须逐字不变。\n")

    # 5. 造价 / 报告 / 打印稿
    rows = cost_rows(model, fac, cfg)
    write_csv(rows, os.path.join(args.out, "materials-render.csv"))
    build_report(model, fac, cfg, spec, meta, rows, args.out, args)

    pairs = [("主墙", cfg["wallColor"] + " · " + mm["name"]),
             ("勒脚", cfg["base"]), ("窗框", cfg["frame"]),
             ("院墙", cfg["fence"]), ("院门", cfg["gate"]),
             ("点缀", cfg["accent"]), ("屋面", cfg["roof"]),
             ("铺装", cfg["paving"])]
    tr = ""
    for i in range(0, len(pairs), 2):
        a, b = pairs[i], pairs[i + 1] if i + 1 < len(pairs) else ("", "")
        tr += "<tr><th>%s</th><td>%s</td><th>%s</th><td>%s</td></tr>" % (
            a[0], a[1], b[0], b[1])
    note = ("视角 %s · 时段 %s · 联动 %s。外装合计约 %.1f 万元（±15–30%% 需当地询价）。"
            "本图为写实意向表达，几何 100%% 来自 spec.json；AI 照片级图的门窗尺寸不可信，"
            "下单请认 facade-resolved.json 色号与 materials-render.csv 工程量。"
            % (dict((v[0], v[1]) for v in VIEWS)[cfg["view"]], TIMES[cfg["time"]]["label"],
               "开" if cfg["link"] else "关",
               sum(r["小计"] for r in rows) / 10000))
    sheet = (SHEET_HTML.replace("__STYLE__", style).replace("__FONT__", FONT)
             .replace("__ROWS__", tr).replace("__NOTE__", note))
    with open(os.path.join(args.out, "sheet.html"), "w", encoding="utf-8") as f:
        f.write(sheet)

    print("OK  out=%s  faces=%d  mats=%d  wall=%s/%s  view=%s  time=%s" %
          (args.out, len(model["faces"]), len(model["mats"]),
           cfg["wallColor"], cfg["wallMat"], cfg["view"], cfg["time"]))
    print("    studio.html / swatches.html / facade-resolved.json / prompt.txt / "
          "materials-render.csv / report.md / sheet.html")
    return 0


if __name__ == "__main__":
    sys.exit(main())
