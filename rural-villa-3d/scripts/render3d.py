#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""render3d.py — 带材质 3D 图出图器（rural-villa-3d）

输入：spec.json（二维方案）+ facade.json（外装六问答案，可选）
输出（默认全套）：
    view-*.svg          6 张多视角 3D 渲染图
    viewer.html         单文件交互 3D 模型（可旋转 / 揭顶 / 换材质 / 点面查材质）
    model.obj/.mtl      带材质的 3D 模型文件（可导入 Blender / SketchUp）
    model.json          面片模型数据
    materials-3d.csv    按 3D 面片实测面积算的外装工程量与造价
    report.md           几何核对 + 材质清单 + 自检 + 边界
    prompt.txt          AI 写实效果图提示词（可选）
    sheet.html          打印稿

只用标准库。几何 100% 来自 spec，材质 100% 来自 facade.json。
"""

import argparse
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from geometry3d import (BUILTIN_PRESETS, preset, merge, material_table,
                        build_model, face_area, _rgb, _hex, shade, mix)

FONT = "'Microsoft YaHei','PingFang SC','Noto Sans CJK SC',sans-serif"

# ---------------------------------------------------------------- 相机

VIEWS = [
    ("axon", "鸟瞰外观", -32, 40, "all", 1.0),
    ("street", "街景人视", -14, 8, "all", 1.0),
    ("courtyard", "庭院内视", 4, 26, "courtyard_all", 0.92),
    ("front", "正立面", 0, 3, "facade", 1.02),
    ("back", "后院视角", 168, 38, "all", 1.0),
    ("cut", "揭顶剖视", -28, 58, "cut", 1.08),
]


def make_cam(az_deg, el_deg, cx, cy):
    az, el = math.radians(az_deg), math.radians(el_deg)
    return {"az": az, "el": el, "ca": math.cos(az), "sa": math.sin(az),
            "ce": math.cos(el), "se": math.sin(el), "cx": cx, "cy": cy,
            "s": 1.0, "ox": 0.0, "oy": 0.0}


def proj(c, p):
    dx, dy = p[0] - c["cx"], p[1] - c["cy"]
    X = dx * c["ca"] - dy * c["sa"]
    Y = dx * c["sa"] + dy * c["ca"]
    v = Y * c["se"] + p[2] * c["ce"]
    t = Y * c["ce"] - p[2] * c["se"]
    return (c["ox"] + X * c["s"], c["oy"] - v * c["s"], t)


def normal_rot(c, n):
    return (n[0] * c["ca"] - n[1] * c["sa"],
            n[0] * c["sa"] + n[1] * c["ca"], n[2])


def visible(c, n):
    nr = normal_rot(c, n)
    return (-nr[1] * c["ce"] + nr[2] * c["se"]) > -0.002


LIGHT = (-0.50, -0.60, 0.62)  # 太阳：西南上方


def lambert(n, k=1.0):
    d = n[0] * LIGHT[0] + n[1] * LIGHT[1] + n[2] * LIGHT[2]
    ln = math.sqrt(sum(v * v for v in n)) or 1.0
    return (0.46 + 0.54 * max(0.0, d / ln)) * k


def fit(c, pts, W, H, pad=76, pad_top=104, zoom=1.0):
    us, vs = [], []
    for p in pts:
        dx, dy = p[0] - c["cx"], p[1] - c["cy"]
        X = dx * c["ca"] - dy * c["sa"]
        Y = dx * c["sa"] + dy * c["ca"]
        us.append(X)
        vs.append(Y * c["se"] + p[2] * c["ce"])
    u0, u1, v0, v1 = min(us), max(us), min(vs), max(vs)
    s = min((W - 2 * pad) / max(1.0, u1 - u0),
            (H - pad_top - pad) / max(1.0, v1 - v0)) * zoom
    c["s"] = s
    c["ox"] = W / 2 - (u0 + u1) / 2 * s
    c["oy"] = H / 2 + (v0 + v1) / 2 * s
    return c


# ---------------------------------------------------------------- 视图过滤

HIDDEN_CUT_PARTS = ("玻璃", "窗框", "窗梃", "门扇", "门套", "阳台玻璃")


def view_faces(model, mode):
    out = []
    for f in model["faces"]:
        tag, lvl, part = f["tag"], f["lvl"], f["part"]
        if mode == "facade":
            # 正立面只表达主楼：隐藏前方院墙/门柱/院门与树，避免横切一层窗
            if tag == "shadow":
                continue
            if tag == "site" and any(s in part for s in
                                     ("院墙", "门柱", "院门", "门扇", "树干", "树冠")):
                continue
        if mode == "courtyard":
            # 相机视作站在院门内侧：南院墙与院门在身后，不参与遮挡
            if tag == "shadow":
                continue
            if tag == "site" and any(s in part for s in
                                     ("院墙 南段", "门柱", "院门", "门扇")):
                continue
        if mode == "cut":
            if tag in ("roof", "shadow"):
                continue
            if lvl >= 2 and tag in ("shell", "interior", "furniture"):
                continue
            if tag == "shell" and any(s in part for s in HIDDEN_CUT_PARTS):
                continue
            if tag == "shell" and lvl == 1:
                # 上部网格单元直接丢弃，跨 1.5m 的裁到 1.5m，避免多片重叠闪烁
                if min(p[2] for p in f["p"]) >= 1500.0:
                    continue
                f = dict(f)
                f["p"] = [(p[0], p[1], min(p[2], 1500.0)) for p in f["p"]]
        else:
            if tag in ("interior", "furniture"):
                continue
        out.append(f)
    return out


def focus_pts(model, which):
    if which == "facade":
        return [p for f in model["faces"] if f["tag"] not in ("shadow", "interior")
                for p in f["p"] if p[1] <= 9000]
    if which in ("front", "courtyard"):
        return [p for f in model["faces"] if f["tag"] != "shadow"
                for p in f["p"] if p[1] <= 12000]
    return [p for f in model["faces"]
            if f["tag"] not in ("shadow", "interior", "furniture")
            for p in f["p"]]


# ---------------------------------------------------------------- SVG 材质定义

def esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def svg_defs(M):
    glass = M["glass"]["color"]
    o = ['<defs>']
    o.append('<linearGradient id="sky" x1="0" y1="0" x2="0" y2="1">'
             '<stop offset="0" stop-color="#eef1f0"/><stop offset="1" stop-color="#f8f7f2"/>'
             '</linearGradient>')
    o.append('<linearGradient id="glassGrad" x1="0" y1="0" x2="0.35" y2="1">'
             '<stop offset="0" stop-color="%s"/><stop offset="0.52" stop-color="%s"/>'
             '<stop offset="1" stop-color="%s"/></linearGradient>'
             % (shade(glass, 1.28), glass, shade(glass, 0.66)))
    for mid, m in M.items():
        tex, c, j = m["tex"], m["color"], m["joint"]
        if tex == "flat":
            continue
        pid = "pat_" + mid
        if tex == "grit":
            o.append('<pattern id="%s" patternUnits="userSpaceOnUse" width="11" height="11">'
                     '<rect width="11" height="11" fill="%s"/>'
                     '<circle cx="2" cy="2.5" r="0.75" fill="%s" opacity="0.30"/>'
                     '<circle cx="7.5" cy="6" r="0.62" fill="%s" opacity="0.24"/>'
                     '<circle cx="4.5" cy="9" r="0.55" fill="%s" opacity="0.27"/>'
                     '</pattern>' % (pid, c, shade(c, 0.74), shade(c, 1.10), shade(c, 0.82)))
        elif tex == "stone":
            o.append('<pattern id="%s" patternUnits="userSpaceOnUse" width="34" height="20">'
                     '<rect width="34" height="20" fill="%s"/>'
                     '<path d="M0 0H34M0 20H34M0 0V20M17 0V20" stroke="%s" '
                     'stroke-width="0.8" opacity="0.55"/></pattern>' % (pid, c, j))
        elif tex == "wood":
            o.append('<pattern id="%s" patternUnits="userSpaceOnUse" width="10" height="10">'
                     '<rect width="10" height="10" fill="%s"/>'
                     '<path d="M0 2H10M0 6H10" stroke="%s" stroke-width="0.7" opacity="0.4"/>'
                     '<path d="M3 0V10" stroke="%s" stroke-width="0.4" opacity="0.25"/>'
                     '</pattern>' % (pid, c, shade(c, 0.72), shade(c, 1.12)))
        elif tex == "tile":
            o.append('<pattern id="%s" patternUnits="userSpaceOnUse" width="28" height="15">'
                     '<rect width="28" height="15" fill="%s"/>'
                     '<path d="M0 0H28M0 15H28" stroke="%s" stroke-width="1.1" opacity="0.5"/>'
                     '<path d="M14 0V15" stroke="%s" stroke-width="0.5" opacity="0.3"/>'
                     '</pattern>' % (pid, c, shade(c, 0.7), shade(c, 1.1)))
        elif tex == "brick":
            o.append('<pattern id="%s" patternUnits="userSpaceOnUse" width="30" height="18">'
                     '<rect width="30" height="18" fill="%s"/>'
                     '<path d="M0 9H30M15 0V9M0 9V18M0 18H30" stroke="%s" '
                     'stroke-width="0.9" opacity="0.5"/></pattern>' % (pid, c, j))
        elif tex == "metal":
            o.append('<pattern id="%s" patternUnits="userSpaceOnUse" width="12" height="12">'
                     '<rect width="12" height="12" fill="%s"/>'
                     '<path d="M2 0V12M9 0V12" stroke="%s" stroke-width="0.6" opacity="0.35"/>'
                     '</pattern>' % (pid, c, shade(c, 1.22)))
        elif tex == "grass":
            o.append('<pattern id="%s" patternUnits="userSpaceOnUse" width="11" height="11">'
                     '<rect width="11" height="11" fill="%s"/>'
                     '<path d="M2 8l1-3M6 9l0.5-3.5M9 8l-1-3" stroke="%s" '
                     'stroke-width="0.8" opacity="0.5"/></pattern>' % (pid, c, shade(c, 1.25)))
        elif tex == "soil":
            o.append('<pattern id="%s" patternUnits="userSpaceOnUse" width="13" height="13">'
                     '<rect width="13" height="13" fill="%s"/>'
                     '<circle cx="3" cy="4" r="0.9" fill="%s" opacity="0.45"/>'
                     '<circle cx="9" cy="9" r="0.8" fill="%s" opacity="0.4"/>'
                     '</pattern>' % (pid, c, shade(c, 0.8), shade(c, 1.15)))
        elif tex == "floor":
            o.append('<pattern id="%s" patternUnits="userSpaceOnUse" width="26" height="18">'
                     '<rect width="26" height="18" fill="%s"/>'
                     '<path d="M0 0H26M0 9H26M0 18H26M13 0V9M6 9V18M20 9V18" '
                     'stroke="%s" stroke-width="0.7" opacity="0.45"/></pattern>'
                     % (pid, c, shade(c, 0.75)))
    o.append('</defs>')
    return "".join(o)


def fill_of(M, mid, texture=True):
    m = M.get(mid, M["wall"])
    if m["tex"] == "glass":
        return "url(#glassGrad)"
    if m["tex"] == "flat" or not texture:
        return m["color"]
    return "url(#pat_%s)" % mid


# ---------------------------------------------------------------- SVG 渲染

def render_svg(model, spec, fac, M, key, label, az, el, focus, zoom,
               texture=True, W=1600, H=1120):
    mode = ("cut" if key == "cut" else "facade" if focus == "facade"
            else "courtyard" if focus.startswith("courtyard") else "all")
    faces = view_faces(model, mode)
    meta = model["meta"]
    cx, cy = meta["site"][0] / 2, meta["site"][1] / 2
    c = make_cam(az, el, cx, cy)
    fit(c, focus_pts(model, focus), W, H, zoom=zoom)

    drawn = []
    for f in faces:
        if not visible(c, f["n"]):
            continue
        q = [proj(c, p) for p in f["p"]]
        t = sum(v[2] for v in q) / len(q)
        if f["part"] in ("树干", "树冠"):
            t -= 2600  # 低模树按整体深度排序，避免球面片穿到窗前后
        drawn.append((t, f, q))
    # 地面先画 → 阴影 → 其余按深度降序（远的先画）
    order = sorted(drawn, key=lambda it: (0 if it[1]["m"] in ("ground", "paving", "soil", "lawn", "slab")
                                          and it[1]["tag"] == "site" else
                                          1 if it[1]["tag"] == "shadow" else 2,
                                          -it[0]))

    o = ['<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d">'
         % (W, H, W, H)]
    o.append(svg_defs(M))
    o.append('<rect width="%d" height="%d" fill="url(#sky)"/>' % (W, H))
    # 地平线淡带
    o.append('<rect x="0" y="%d" width="%d" height="%d" fill="#e9e7df" opacity="0.35"/>'
             % (H - 120, W, 120))

    for t, f, q in order:
        pts = " ".join("%.1f,%.1f" % (v[0], v[1]) for v in q)
        mid = f["m"]
        m = M.get(mid, M["wall"])
        alpha = f.get("a") if f.get("a") is not None else m["alpha"]
        if key == "street" and mid in ("fence", "fencecap"):
            alpha = min(alpha, 0.5)  # 街景：院墙半透明，露出被挡的一层窗
        fl = fill_of(M, mid, texture)
        if mid == "shadow":
            o.append('<polygon points="%s" fill="#20221f" opacity="%.3f"/>' % (pts, alpha))
            continue
        o.append('<polygon points="%s" fill="%s" opacity="%.3f"/>' % (pts, fl, alpha))
        # 玻璃斜高光
        if mid == "glass" and texture:
            xs = [v[0] for v in q]
            ys = [v[1] for v in q]
            if max(xs) - min(xs) > 8:
                o.append('<polygon points="%.1f,%.1f %.1f,%.1f %.1f,%.1f %.1f,%.1f" '
                         'fill="#ffffff" opacity="0.16"/>'
                         % (min(xs), max(ys), max(xs), min(ys) + (max(ys) - min(ys)) * 0.32,
                            max(xs), min(ys) + (max(ys) - min(ys)) * 0.55,
                            min(xs), max(ys)))
        # 明暗
        b = lambert(f["n"], f.get("k", 1.0))
        if b < 0.995:
            o.append('<polygon points="%s" fill="#101208" opacity="%.3f"/>'
                     % (pts, min(0.42, (1 - b) * 0.62)))
        # 边线：墙面被洞口切成网格，逐格描边会显出"贴砖缝"，故只描非涂料面
        if mid not in ("wall", "base", "wall_in", "floor_in", "shadow"):
            sw = 0.55 if mid not in ("frame", "gate") else 0.4
            o.append('<polygon points="%s" fill="none" stroke="#2e312c" stroke-width="%.2f" '
                     'opacity="0.30"/>' % (pts, sw))

    # 标题
    title = spec.get("project", {}).get("name", "自建别墅")
    o.append('<text x="66" y="58" font-family="%s" font-size="26" font-weight="700" '
             'fill="#23262a">%s · %s</text>' % (FONT, esc(title), esc(label)))
    note = (" · 院墙按 50% 透明显示" if key == "street"
            else " · 已隐藏前方院墙与乔木" if mode == "facade"
            else " · 视点设在院门内侧，南院墙在身后" if mode == "courtyard"
            else " · 外墙裁至 1.5m，家具仅作尺度参照" if mode == "cut" else "")
    o.append('<text x="66" y="86" font-family="%s" font-size="13" fill="#6d6d66">'
             '几何取自 spec.json · 材质取自 facade.json · %s · 方位 %d° / 俯角 %d°%s</text>'
             % (FONT, esc(fac.get("style", "")), int(az), int(el), note))
    o.append('<text x="%d" y="58" font-family="%s" font-size="12" fill="#8a8a83" '
             'text-anchor="end">RURAL VILLA · 3D MATERIAL VIEW</text>' % (W - 66, FONT))
    # 材质图例（加底衬，避免压在地面上看不清）
    legend_ids = ["wall", "base", "frame", "glass", "roof", "fence", "gate", "paving"]
    legend_ids = [i for i in legend_ids if i in M]
    bw = (W - 132) / len(legend_ids)
    ly = H - 78
    o.append('<rect x="0" y="%d" width="%d" height="%d" fill="#f8f7f2" opacity="0.93"/>'
             % (ly - 26, W, H - ly + 26))
    for i, mid in enumerate(legend_ids):
        m = M[mid]
        x = 66 + i * bw
        o.append('<rect x="%.1f" y="%d" width="17" height="17" rx="3" fill="%s" '
                 'stroke="#9a9a92" stroke-width="0.6"/>' % (x, ly, m["color"]))
        o.append('<text x="%.1f" y="%d" font-family="%s" font-size="11.5" fill="#4a4a44">'
                 '%s</text>' % (x + 23, ly + 14, FONT, esc(m["name"][:11])))
    o.append('<line x1="66" y1="%d" x2="%d" y2="%d" stroke="#c9c7bf" stroke-width="1"/>'
             % (ly - 14, W - 66, ly - 14))
    o.append('</svg>')
    return "".join(o)


# ---------------------------------------------------------------- OBJ / MTL

def export_obj(model, out_dir):
    faces = [f for f in model["faces"]
             if f["tag"] != "shadow" and f["m"] not in ("void",)]
    verts, vmap = [], {}

    def vid(p):
        k = (round(p[0], 1), round(p[1], 1), round(p[2], 1))
        if k not in vmap:
            vmap[k] = len(verts) + 1
            verts.append(k)
        return vmap[k]

    groups = {}
    for f in faces:
        groups.setdefault(f["m"], []).append(f)

    obj = ["# rural-villa-3d model", "# units: meter, Y-up, north = -Z",
           "# generated from spec.json + facade.json", ""]
    for v in verts:
        obj.append("v %.4f %.4f %.4f" % (v[0] / 1000.0, v[2] / 1000.0, -v[1] / 1000.0))
    obj.append("")
    for mid, fs in groups.items():
        obj.append("g %s" % mid)
        obj.append("usemtl %s" % mid)
        for f in fs:
            idx = [vid(p) for p in f["p"]]
            obj.append("f " + " ".join(str(i) for i in idx))
        obj.append("")
    with open(os.path.join(out_dir, "model.obj"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(obj))

    mtl = ["# rural-villa-3d materials", ""]
    for mid, m in model["mats"].items():
        r, g, b = [v / 255.0 for v in _rgb(m["color"])]
        ks = 0.06 + 0.55 * m["metal"]
        ns = 8 + 110 * (1 - m["rough"])
        d = 0.6 if mid == "glass" else m["alpha"]
        mtl += ["newmtl %s" % mid,
                "# %s | %s | 单价 %s 元" % (m["name"], m["color"], m["price"]),
                "Ka %.3f %.3f %.3f" % (r * 0.28, g * 0.28, b * 0.28),
                "Kd %.3f %.3f %.3f" % (r, g, b),
                "Ks %.3f %.3f %.3f" % (ks, ks, ks),
                "Ns %.1f" % ns, "d %.2f" % d, "illum 2", ""]
    with open(os.path.join(out_dir, "model.mtl"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(mtl))
    with open(os.path.join(out_dir, "model.obj"), "r", encoding="utf-8") as fh:
        txt = fh.read()
    if not txt.startswith("mtllib"):
        with open(os.path.join(out_dir, "model.obj"), "w", encoding="utf-8") as fh:
            fh.write("mtllib model.mtl\n" + txt)
    return len(verts), len(faces)


# ---------------------------------------------------------------- 造价

def fence_length(spec):
    """院墙总延米（扣院门洞）。院墙单价是元/延米，已含双面饰面，不能用 3D 双侧面积折算。"""
    site = spec["site"]
    W, D = site["width"], site["depth"]
    gate = (site.get("fence") or {}).get("gate") or {}
    gw = gate.get("w", 3000) if gate.get("side", "s") == "s" else 0
    return (2 * W + 2 * D - gw) / 1000.0


def cost_rows(model, spec):
    agg = {}
    for f in model["faces"]:
        m = f["m"]
        if m not in model["mats"]:
            continue
        agg[m] = agg.get(m, 0.0) + face_area(f["p"])
    fl = fence_length(spec)
    rows = []
    for mid, area in sorted(agg.items(), key=lambda kv: -kv[1]):
        m = model["mats"][mid]
        if m["scope"] == "other":
            continue
        unit, qty, price = "㎡", area, m["price"]
        if mid == "gate":
            unit, qty = "樘", 1.0
        elif mid in ("fence", "fencecap"):
            unit, qty = "延米", fl  # 单价已含双面，按延米计
        rows.append({"部位": mid, "材料": m["name"], "色号": m["color"],
                     "纹理": m["tex"], "数量": qty, "单位": unit,
                     "单价": price, "小计": qty * price})
    return rows


def write_csv(rows, path):
    with open(path, "w", encoding="utf-8-sig") as f:
        f.write("部位,材料,色号,纹理,数量,单位,单价,小计\n")
        for r in rows:
            f.write("%s,%s,%s,%s,%.2f,%s,%.0f,%.0f\n"
                    % (r["部位"], r["材料"], r["色号"], r["纹理"],
                       r["数量"], r["单位"], r["单价"], r["小计"]))
        f.write("合计,,,,,,,%.0f\n" % sum(r["小计"] for r in rows))


# ---------------------------------------------------------------- 报告

def spec_opening_count(spec):
    n = 0
    for f in spec["floors"]:
        n += len(f.get("doors") or []) + len(f.get("windows") or [])
    return n


def write_report(model, spec, fac, rows, path, objinfo):
    st = model["stats"]
    total = sum(r["小计"] for r in rows)
    ext_wall = sum(r["数量"] for r in rows if r["部位"] == "wall")
    o = []
    o.append("# 3D 外观自检 · %s\n" % fac.get("style", ""))
    o.append("> 由 `render3d.py` 生成。几何来自 `spec.json`，材质与色号来自 `facade.json`。\n")
    o.append("## 一、结论\n")
    o.append("- 面片总数 **%d**，材质 **%d** 种，房间 %d 间，乔木 %d 株，外立面洞口 %d 个（窗 %d / 门 %d）。"
             % (len(model["faces"]), len(model["mats"]), st["rooms"], st["trees"],
                st["openings"], st["windows"], st["doors"]))
    o.append("- spec 内门窗总数 %d 个；未落在外立面的为内墙门窗，属正常（3D 外壳只表达外墙洞口）。"
             % spec_opening_count(spec))
    o.append("- 主楼 %d 层，总高 %.2fm，宅基地 %.1f×%.1fm。"
             % (len(model["meta"]["boxes"]), model["meta"]["height"] / 1000.0,
                model["meta"]["site"][0] / 1000.0, model["meta"]["site"][1] / 1000.0))
    o.append("- 外装估算合计 **约 %.1f 万元**（3D 面片实测面积，需当地询价 ±15–30%%）。\n" % (total / 10000.0))

    o.append("## 二、材质与工程量\n")
    o.append("| 部位 | 材料 | 色号 | 纹理 | 数量 | 单价 | 小计(元) |")
    o.append("|---|---|---|---|---:|---:|---:|")
    for r in rows:
        o.append("| %s | %s | `%s` | %s | %.1f %s | %.0f | %s |"
                 % (r["部位"], r["材料"], r["色号"], r["纹理"], r["数量"], r["单位"],
                    r["单价"], format(int(r["小计"]), ",")))
    o.append("| **合计** | | | | | | **%s** |\n" % format(int(total), ","))
    o.append("- 主墙饰面实测 %.1f ㎡（已精确扣除窗洞，含洞口侧壁、女儿墙内侧与阳台门头）。" % ext_wall)
    o.append("- 院墙按 **延米** 计（单价已含双面饰面），院门按 1 樘；屋面/压顶/入户门/窗框暂未给单价，需另询。")
    o.append("- 与二维外观图相比，3D 实测面积通常略大：多了洞口侧壁、女儿墙内侧、阳台背景等，差额不是误差而是漏项补齐。\n")

    o.append("## 三、自检\n")
    o.append("| 级别 | 项 | 说明 |")
    o.append("|---|---|---|")
    checks = []
    all_named = all(model["mats"][f["m"]]["name"] for f in model["faces"])
    checks.append(("PASS" if all_named else "WARN", "材质完整",
                   "每个面片都有材质名与色号" if all_named else "存在无名材质"))
    checks.append(("PASS" if st["openings"] > 0 else "WARN", "洞口落地",
                   "%d 个外墙门窗洞已在墙面挖出，含进深侧壁与窗框" % st["openings"]))
    checks.append(("PASS" if st["rooms"] > 0 else "WARN", "室内揭顶",
                   "%d 间房间已铺室内地面/内墙/家具体块" % st["rooms"]))
    gate_w = ((spec["site"].get("fence") or {}).get("gate") or {}).get("w", 3000)
    checks.append(("PASS" if gate_w >= 3000 else "WARN", "院门宽度",
                   "%d mm，%s" % (gate_w, "可进车" if gate_w >= 3000 else "偏窄")))
    checks.append(("PASS", "模型导出",
                   "OBJ %d 顶点 / %d 面片，MTL %d 种材质" %
                   (objinfo[0], objinfo[1], len(model["mats"]))))
    checks.append(("WARN", "纹理失真",
                   "纹理为屏幕空间平铺，不随透视收缩；玻璃无环境反射（见知识库 §8）"))
    checks.append(("WARN", "示意内容",
                   "家具为尺度体块、树为低模、阴影为固定太阳角，均不作为施工依据"))
    for lv, item, desc in checks:
        o.append("| %s | %s | %s |" % (lv, item, desc))
    o.append("")
    o.append("## 四、输出清单\n")
    o.append("| 文件 | 内容 |")
    o.append("|---|---|")
    for k, lab, az, el, fo, z in VIEWS:
        o.append("| `view-%s.svg` | %s（方位 %d° / 俯角 %d°） |" % (k, lab, az, el))
    o.append("| `viewer.html` | 可旋转交互 3D 模型：6 视角、揭顶、换材质预设、点面查材质 |")
    o.append("| `model.obj` / `model.mtl` / `model.json` | 带材质模型文件（米、Y-up、北向 -Z） |")
    o.append("| `materials-3d.csv` | 按 3D 面片实测面积算的工程量与造价 |")
    o.append("| `facade-resolved.json` | 本次生效的配色快照，改色号后可用 `--facade` 回传 |")
    o.append("| `sheet.html` | 六图合一打印稿 |")
    o.append("| `prompt.txt` | AI 写实效果图提示词（备用） |\n")
    o.append("## 五、边界\n")
    o.append("1. 3D 图是方案阶段的**几何核对与材质表达**，不是施工图，也不含结构、防水、保温构造。")
    o.append("2. OBJ 是面片模型（surface）不是实体（solid），没有封闭体积，不能直接用于 3D 打印或结构计算。")
    o.append("3. 所有价格取自公开报价中值，必须当地询价；村容村貌、围墙高度、外立面颜色部分地区有统一要求，动工前问村委会/镇建办。")
    o.append("4. 若发现 spec 里没有的构件（雨棚、空调板、太阳能），应先补进 spec 再重出图，不在 3D 里悄悄添加。")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(o))


# ---------------------------------------------------------------- 提示词 / 打印稿

def write_prompt(model, spec, fac, path):
    meta = model["meta"]
    M = model["mats"]
    b = meta["boxes"][0]
    txt = """【AI 写实效果图提示词 · 由 3D 模型生成】

主体：中国农村二层现代简约自建别墅，%.1f m 面宽 × %.1f m 进深，总高 %.2f m，平屋顶女儿墙。
庭院：%.1f × %.1f m 宅基地，南向 %.1f m 院门，前院停车与晾晒，后院菜地，西北角独立配房（工具/设备房）。

材质与色号（务必严格对应）：
- 主墙：%s，%s `%s`，细腻颗粒、无反光
- 基座勒脚：%s `%s`，高 %d mm
- 门窗：%s，框 `%s`，玻璃 `%s`，窄框深灰
- 屋面/压顶：%s `%s`
- 院墙：%s `%s`；院门：%s `%s`
- 院坝铺装：%s `%s`

视角：45° 东南鸟瞰，能看到南立面与东山墙；下午 4 点西南向暖光，阴影向东北拉长。
风格：建筑摄影，真实材质质感，浅景深，不加罗马柱/欧式线脚/多余装饰，不改动门窗数量与位置。
负面：不要凭空增加楼层，不要改变窗洞比例，不要加白色 PVC 雨水管，不要渲染成欧式别墅。

注意：AI 图仅用于看氛围，几何以 spec.json 与本次 3D 模型为准，不能据此下单材料。
""" % ((b["x2"] - b["x1"]) / 1000.0, (b["y2"] - b["y1"]) / 1000.0,
       meta["height"] / 1000.0, meta["site"][0] / 1000.0, meta["site"][1] / 1000.0,
       ((spec["site"].get("fence") or {}).get("gate") or {}).get("w", 3000) / 1000.0,
       M["wall"]["name"], fac["wall"].get("color_name", ""), M["wall"]["color"],
       M["base"]["name"], M["base"]["color"], fac["base"].get("h", 450),
       M["glass"]["name"], M["frame"]["color"], M["glass"]["color"],
       M["roof"]["name"], M["roof"]["color"],
       M["fence"]["name"], M["fence"]["color"],
       M["gate"]["name"], M["gate"]["color"],
       M["paving"]["name"], M["paving"]["color"])
    with open(path, "w", encoding="utf-8") as f:
        f.write(txt)


def write_sheet(path, spec, fac, rows):
    o = ['<!doctype html><html lang="zh"><meta charset="utf-8">',
         '<title>3D 外观图打印稿 · %s</title>' % esc(fac.get("style", "")),
         '<style>@page{size:A3 landscape;margin:10mm}body{font-family:%s;margin:0;color:#23262a}'
         'h1{font-size:20px;margin:0 0 4px}p.sub{font-size:12px;color:#666;margin:0 0 14px}'
         '.grid{display:grid;grid-template-columns:1fr 1fr;gap:10px}'
         '.card{border:1px solid #d9d7cf;border-radius:6px;overflow:hidden;background:#fff}'
         '.card img{width:100%%;display:block}.card div{font-size:12px;padding:6px 9px;color:#555}'
         'table{border-collapse:collapse;width:100%%;font-size:12px;margin-top:14px}'
         'th,td{border:1px solid #ddd;padding:5px 8px;text-align:left}th{background:#f3f1ea}'
         'td.n{text-align:right}</style>' % FONT,
         '<h1>%s · 3D 材质图打印稿</h1>' % esc(spec.get("project", {}).get("name", "自建别墅")),
         '<p class="sub">几何取自 spec.json · 材质取自 facade.json · %s · 面片实测工程量见 materials-3d.csv</p>'
         % esc(fac.get("style", "")), '<div class="grid">']
    for k, lab, az, el, fo, z in VIEWS:
        o.append('<div class="card"><img src="view-%s.svg" alt="%s"><div>%s · 方位 %d° / 俯角 %d°</div></div>'
                 % (k, esc(lab), esc(lab), az, el))
    o.append('</div><table><tr><th>部位</th><th>材料</th><th>色号</th><th>数量</th><th>单价</th><th>小计</th></tr>')
    for r in rows:
        o.append('<tr><td>%s</td><td>%s</td><td>%s</td><td class="n">%.1f %s</td>'
                 '<td class="n">%.0f</td><td class="n">%s</td></tr>'
                 % (r["部位"], esc(r["材料"]), r["色号"], r["数量"], r["单位"],
                    r["单价"], format(int(r["小计"]), ",")))
    o.append('<tr><th colspan="5">合计</th><th class="n">%s</th></tr></table>'
             % format(int(sum(r["小计"] for r in rows)), ","))
    o.append('</html>')
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(o))


# ---------------------------------------------------------------- 交互 viewer

VIEWER_TPL = r'''<!doctype html><html lang="zh"><head><meta charset="utf-8">
<title>3D 外观模型 · __STYLE__</title>
<style>
*{box-sizing:border-box}body{margin:0;font-family:'Microsoft YaHei','PingFang SC',sans-serif;
background:#f4f3ee;color:#23262a;overflow:hidden}
#app{display:flex;height:100vh}
#side{width:264px;background:#fbfaf6;border-right:1px solid #dcdad2;padding:16px;overflow:auto;flex:none}
#side h1{font-size:17px;margin:0 0 4px}#side .sub{font-size:11.5px;color:#78786f;line-height:1.6;margin-bottom:14px}
.grp{margin-bottom:14px}.grp h2{font-size:11px;letter-spacing:1px;color:#8b8b80;margin:0 0 7px;font-weight:600}
button{font:inherit;font-size:12px;padding:6px 9px;margin:0 5px 5px 0;border:1px solid #cfcdc4;
background:#fff;border-radius:5px;cursor:pointer;color:#33373a}
button:hover{background:#eceae2}button.on{background:#3d4348;color:#fff;border-color:#3d4348}
label{display:block;font-size:12px;margin:5px 0;cursor:pointer}input[type=checkbox]{margin-right:6px}
select{width:100%;font:inherit;font-size:12px;padding:6px;border:1px solid #cfcdc4;border-radius:5px;background:#fff}
#matlist{border-top:1px solid #e3e1d9;padding-top:10px}
.mi{display:flex;align-items:center;font-size:11.5px;margin:5px 0;color:#4c4c46}
.sw{width:15px;height:15px;border-radius:3px;border:1px solid #aaa;margin-right:8px;flex:none}
#main{flex:1;position:relative;min-width:0}
canvas{width:100%;height:100%;display:block;cursor:grab}canvas:active{cursor:grabbing}
#hud{position:absolute;left:18px;top:16px;background:rgba(255,255,255,.9);border:1px solid #ddd9cf;
border-radius:6px;padding:8px 12px;font-size:12px;line-height:1.6;pointer-events:none}
#tip{position:absolute;right:18px;top:16px;background:#fff;border:1px solid #d3d0c6;border-radius:6px;
padding:9px 12px;font-size:12px;max-width:230px;display:none;line-height:1.6}
#foot{position:absolute;left:18px;bottom:14px;font-size:11px;color:#85857c;pointer-events:none}
</style></head><body><div id="app">
<div id="side">
<h1>3D 外观模型 · __STYLE__</h1>
<div class="sub">几何来自 spec.json，材质来自 facade.json。<br>拖拽旋转 · 滚轮缩放 · 点面片查材质</div>
<div class="grp"><h2>视角</h2><div id="views"></div></div>
<div class="grp"><h2>显示</h2>
<label><input type="checkbox" id="cbCut">揭顶（看一层房间与家具）</label>
<label><input type="checkbox" id="cbFurn" checked>室内家具（仅揭顶时可见）</label>
<label><input type="checkbox" id="cbTex" checked>材质纹理</label>
<label><input type="checkbox" id="cbEdge" checked>构件边线</label>
</div>
<div class="grp"><h2>外装方案</h2><select id="selPreset"></select></div>
<div class="grp"><h2>模型</h2><div class="sub" id="stat"></div></div>
<div id="matlist"></div>
</div>
<div id="main"><canvas id="cv"></canvas>
<div id="hud"></div><div id="tip"></div>
<div id="foot">单位 mm → 显示已缩放 · 纹理为屏幕空间示意 · 阴影为固定太阳角</div></div>
</div>
<script>
const DATA = __MODEL__;
const VIEWS = __VIEWS__;
let mats = DATA.mats, curView = 0, curKey = 'axon', facadeMode = false, courtMode = false,
    az = -32, el = 40, zoom = 1, tex = true, edge = true,
    cut = false, furn = true, presetKey = "__STYLEKEY__", drag = null, drawn = [];
const cv = document.getElementById('cv'), ctx = cv.getContext('2d');
const $ = id => document.getElementById(id);

function hex2rgb(h){h=h.replace('#','');if(h.length===3)h=h.split('').map(c=>c+c).join('');
 return [parseInt(h.slice(0,2),16),parseInt(h.slice(2,4),16),parseInt(h.slice(4,6),16)];}
function rgb(a){return 'rgb('+a.map(v=>Math.max(0,Math.min(255,Math.round(v)))).join(',')+')';}
function sh(h,f){const a=hex2rgb(h);return rgb(f<=1?a.map(v=>v*f):a.map(v=>v+(255-v)*(f-1)));}
function mkPat(mid,m){const c=document.createElement('canvas');const s=16;c.width=s;c.height=s;
 const g=c.getContext('2d');g.fillStyle=m.color;g.fillRect(0,0,s,s);g.lineWidth=.8;
 const j=m.joint||'#888';
 if(m.tex==='grit'){g.fillStyle=sh(m.color,.75);for(let i=0;i<9;i++){g.beginPath();
  g.arc((i*7)%s,(i*11)%s,.7,0,7);g.fill();}}
 else if(m.tex==='stone'||m.tex==='floor'||m.tex==='tile'||m.tex==='brick'){
  g.strokeStyle=j;g.globalAlpha=.5;g.beginPath();g.moveTo(0,0);g.lineTo(s,0);
  g.moveTo(0,s/2);g.lineTo(s,s/2);g.moveTo(s/2,0);g.lineTo(s/2,s);g.stroke();g.globalAlpha=1;}
 else if(m.tex==='wood'||m.tex==='metal'){g.strokeStyle=sh(m.color,.7);g.globalAlpha=.45;
  g.beginPath();g.moveTo(0,4);g.lineTo(s,4);g.moveTo(0,11);g.lineTo(s,11);g.stroke();g.globalAlpha=1;}
 else if(m.tex==='grass'||m.tex==='soil'){g.fillStyle=sh(m.color,1.2);
  for(let i=0;i<7;i++)g.fillRect((i*5)%s,(i*9)%s,1,1);}
 return ctx.createPattern(c,'repeat');}
let PAT={};function buildPat(){PAT={};for(const k in mats){const m=mats[k];
 if(m.tex!=='flat'&&m.tex!=='glass')PAT[k]=mkPat(k,m);}}

function facesFor(){const arr=[];for(const f of DATA.faces){let g=f,tag=f.tag,lvl=f.lvl,part=f.part;
 if(facadeMode){if(tag==='shadow')continue;
  if(tag==='site'&&/院墙|门柱|院门|门扇|树干|树冠/.test(part))continue;}
 if(courtMode){if(tag==='shadow')continue;
  if(tag==='site'&&/院墙 南段|门柱|院门|门扇/.test(part))continue;}
 if(cut){if(tag==='roof'||tag==='shadow')continue;
  if(lvl>=2&&(tag==='shell'||tag==='interior'||tag==='furniture'))continue;
  if(tag==='shell'&&/玻璃|窗框|窗梃|门扇|门套|阳台玻璃/.test(part))continue;
  if(!furn&&tag==='furniture')continue;
  if(tag==='shell'&&lvl===1){if(Math.min.apply(null,f.p.map(p=>p[2]))>=1500)continue;
   g=Object.assign({},f,{p:f.p.map(p=>[p[0],p[1],Math.min(p[2],1500)])});}}
 else{if(tag==='interior'||tag==='furniture')continue;}
 arr.push(g);}return arr;}

function resize(){const dpr=window.devicePixelRatio||1;const w=cv.clientWidth,h=cv.clientHeight;
 cv.width=w*dpr;cv.height=h*dpr;ctx.setTransform(dpr,0,0,dpr,0,0);draw();}
function cam(){const A=az*Math.PI/180,E=el*Math.PI/180,D=DATA.meta;
 return{ca:Math.cos(A),sa:Math.sin(A),ce:Math.cos(E),se:Math.sin(E),
  cx:D.site[0]/2,cy:D.site[1]/2};}
function pr(C,p,W,H){const dx=p[0]-C.cx,dy=p[1]-C.cy;
 const X=dx*C.ca-dy*C.sa,Y=dx*C.sa+dy*C.ca;
 const v=Y*C.se+p[2]*C.ce,t=Y*C.ce-p[2]*C.se;
 return[C.ox+X*C.s,C.oy-v*C.s,t];}
function vis(C,n){const ny=n[0]*C.sa+n[1]*C.ca;
 return (-ny*C.ce+n[2]*C.se)>-0.002;}
function lam(n,k){const d=n[0]*-.5+n[1]*-.6+n[2]*.62;
 const l=Math.sqrt(n[0]*n[0]+n[1]*n[1]+n[2]*n[2])||1;
 return (.46+.54*Math.max(0,d/l))*(k||1);}

function draw(){const W=cv.clientWidth,H=cv.clientHeight;
 ctx.setTransform(window.devicePixelRatio||1,0,0,window.devicePixelRatio||1,0,0);
 ctx.fillStyle='#f7f7f3';ctx.fillRect(0,0,W,H);
 const C=cam(),fs=facesFor();
 // fit
 let us=[],vs=[];for(const f of fs)for(const p of f.p){const dx=p[0]-C.cx,dy=p[1]-C.cy;
  us.push(dx*C.ca-dy*C.sa);vs.push((dx*C.sa+dy*C.ca)*C.se+p[2]*C.ce);}
 if(!us.length)return;
 const u0=Math.min(...us),u1=Math.max(...us),v0=Math.min(...vs),v1=Math.max(...vs);
 const pad=60,pt=90;
 C.s=Math.min((W-2*pad)/Math.max(1,u1-u0),(H-pt-pad)/Math.max(1,v1-v0))*zoom;
 C.ox=W/2-(u0+u1)/2*C.s;C.oy=H/2+(v0+v1)/2*C.s;
 const list=[];for(const f of fs){if(!vis(C,f.n))continue;
  const q=f.p.map(p=>pr(C,p,W,H));let t=q.reduce((s,v)=>s+v[2],0)/q.length;
  if(f.part==='树干'||f.part==='树冠')t-=2600;
  list.push([t,f,q]);}
 list.sort((a,b)=>{const rank=x=>x[1].m==='shadow'?1:
  (['ground','paving','soil','lawn','slab'].includes(x[1].m)&&x[1].tag==='site')?0:2;
  return rank(a)-rank(b)||b[0]-a[0];});
 drawn=[];
 for(const [t,f,q] of list){const m=mats[f.m]||mats.wall;
  const pts=q.map(v=>[v[0],v[1]]);
  ctx.beginPath();ctx.moveTo(pts[0][0],pts[0][1]);
  for(let i=1;i<pts.length;i++)ctx.lineTo(pts[i][0],pts[i][1]);ctx.closePath();
  ctx.globalAlpha=f.a!==null&&f.a!==undefined?f.a:(m.alpha||1);
  if(curKey==='street'&&['fence','fencecap'].includes(f.m))ctx.globalAlpha*=.5;
  if(f.m==='shadow'){ctx.fillStyle='#20221f';}
  else if(m.tex==='glass'){const gr=ctx.createLinearGradient(0,Math.min(...pts.map(p=>p[1])),
    0,Math.max(...pts.map(p=>p[1])));gr.addColorStop(0,sh(m.color,1.25));
    gr.addColorStop(1,sh(m.color,.7));ctx.fillStyle=gr;}
  else ctx.fillStyle=(tex&&PAT[f.m])?PAT[f.m]:m.color;
  ctx.fill();
  const b=lam(f.n,f.k);if(b<.995&&f.m!=='shadow'){ctx.globalAlpha=Math.min(.42,(1-b)*.62);
   ctx.fillStyle='#101208';ctx.fill();}
  if(edge&&!['wall','base','wall_in','floor_in','shadow'].includes(f.m)){
   ctx.globalAlpha=.3;ctx.strokeStyle='#2e312c';ctx.lineWidth=.55;ctx.stroke();}
  ctx.globalAlpha=1;drawn.push({pts:pts,f:f});}
 $('hud').innerHTML='方位 '+az.toFixed(0)+'° · 俯角 '+el.toFixed(0)+'°<br>'+
  (cut?'揭顶剖视':'完整外观')+' · '+list.length+' 面片';}

function inside(px,py,poly){let c=false;for(let i=0,j=poly.length-1;i<poly.length;j=i++){
 const a=poly[i],b=poly[j];if(((a[1]>py)!=(b[1]>py))&&
 (px<(b[0]-a[0])*(py-a[1])/(b[1]-a[1])+a[0]))c=!c;}return c;}
cv.addEventListener('mousedown',e=>{drag={x:e.clientX,y:e.clientY,az:az,el:el};});
window.addEventListener('mouseup',()=>drag=null);
window.addEventListener('mousemove',e=>{if(drag){az=drag.az+(e.clientX-drag.x)*.35;
 el=Math.max(-5,Math.min(88,drag.el-(e.clientY-drag.y)*.28));draw();}});
cv.addEventListener('wheel',e=>{e.preventDefault();zoom=Math.max(.35,Math.min(3,
 zoom*(e.deltaY>0?.9:1.1)));draw();},{passive:false});
cv.addEventListener('click',e=>{const r=cv.getBoundingClientRect(),x=e.clientX-r.left,y=e.clientY-r.top;
 for(let i=drawn.length-1;i>=0;i--)if(inside(x,y,drawn[i].pts)){
  const f=drawn[i].f,m=mats[f.m]||mats.wall;
  $('tip').style.display='block';$('tip').innerHTML='<b>'+f.part+'</b><br>材质：'+m.name+
   '<br>色号：<code>'+m.color+'</code><br>纹理：'+m.tex+
   (m.price?'<br>单价：'+m.price+' 元':'');return;}
 $('tip').style.display='none';});

const vbox=$('views');VIEWS.forEach((v,i)=>{const b=document.createElement('button');
 b.textContent=v[1];b.onclick=()=>{curView=i;curKey=v[0];az=v[2];el=v[3];zoom=v[5];
 cut=(v[4]==='cut');facadeMode=(v[4]==='facade');courtMode=v[4].startsWith('courtyard');
 $('cbCut').checked=cut;[...vbox.children].forEach((c,j)=>c.classList.toggle('on',j===i));draw();};
 vbox.appendChild(b);});
vbox.children[0].classList.add('on');
['cbCut','cbFurn','cbTex','cbEdge'].forEach(id=>$(id).onchange=()=>{
 cut=$('cbCut').checked;furn=$('cbFurn').checked;tex=$('cbTex').checked;edge=$('cbEdge').checked;draw();});
const sel=$('selPreset');Object.keys(DATA.presets).forEach(k=>{const o=document.createElement('option');
 o.value=k;o.textContent=k;sel.appendChild(o);});sel.value=presetKey;
sel.onchange=()=>{mats=DATA.presets[sel.value];buildPat();matlist();draw();};
function matlist(){const ids=['wall','base','frame','glass','roof','fence','gate','paving'];
 $('matlist').innerHTML='<div class="grp"><h2>材质清单</h2></div>'+ids.filter(i=>mats[i]).map(i=>
  '<div class="mi"><span class="sw" style="background:'+mats[i].color+'"></span>'+
  mats[i].name+'</div>').join('');}
$('stat').innerHTML=DATA.faces.length+' 面片 · '+DATA.stats.rooms+' 间房 · '+
 DATA.stats.openings+' 个外墙洞口<br>OBJ/MTL 可导入 Blender / SketchUp';
buildPat();matlist();window.onresize=resize;resize();
</script></body></html>'''


def write_viewer(model, fac, path):
    presets = {}
    for k in BUILTIN_PRESETS:
        presets[k] = material_table(preset(k))
    data = {
        "faces": model["faces"], "mats": model["mats"], "presets": presets,
        "meta": model["meta"], "stats": model["stats"],
    }
    views = [[k, lab, az, el, fo, z] for k, lab, az, el, fo, z in VIEWS]
    html = (VIEWER_TPL.replace("__MODEL__", json.dumps(data, ensure_ascii=False, separators=(",", ":")))
            .replace("__VIEWS__", json.dumps(views, ensure_ascii=False))
            .replace("__STYLEKEY__", fac.get("style", "现代简约") if fac.get("style") in presets else "现代简约")
            .replace("__STYLE__", esc(fac.get("style", "现代简约"))))
    with open(path, "w", encoding="utf-8") as f:
        f.write(html)


# ---------------------------------------------------------------- facade 载入（软依赖）

def load_facade(path, spec, style_override=None):
    name = (spec.get("style") or {}).get("name") or "现代简约"
    base = preset(name)
    # 若装了 rural-villa-exterior，优先复用它的预设，保证两套图一致
    ext = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                       "rural-villa-exterior", "scripts", "exterior_render.py")
    if os.path.exists(ext):
        try:
            import importlib.util
            sp = importlib.util.spec_from_file_location("_ext_presets", ext)
            mod = importlib.util.module_from_spec(sp)
            sp.loader.exec_module(mod)
            if hasattr(mod, "PRESETS"):
                key = mod.ALIAS.get(name, name)
                if key in mod.PRESETS:
                    base = json.loads(json.dumps(mod.PRESETS[key]))
        except Exception:
            pass
    if path and os.path.exists(path):
        merge(base, json.load(open(path, encoding="utf-8")))
    if style_override:
        base["style"] = style_override
    return base


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser(description="带材质 3D 图出图器")
    ap.add_argument("--spec", required=True)
    ap.add_argument("--facade", help="facade.json（不给则按风格预设）")
    ap.add_argument("--out", required=True)
    ap.add_argument("--style", help="覆盖风格")
    ap.add_argument("--views", help="只出指定视角，逗号分隔，如 axon,street,cut")
    ap.add_argument("--no-interior", action="store_true", help="不生成揭顶室内")
    ap.add_argument("--no-obj", action="store_true", help="不导出 OBJ/MTL")
    ap.add_argument("--no-texture", action="store_true", help="纯色不上纹理")
    args = ap.parse_args()

    spec = json.load(open(args.spec, encoding="utf-8"))
    if "site" not in spec or not spec.get("floors"):
        print("spec 缺少 site/floors，无法出 3D 图", file=sys.stderr)
        return 2
    fac = load_facade(args.facade, spec, args.style)
    os.makedirs(args.out, exist_ok=True)
    model = build_model(spec, fac, {"interior": not args.no_interior})
    M = model["mats"]
    texture = not args.no_texture

    want = set(args.views.split(",")) if args.views else None
    made = []
    for key, label, az, el, focus, zoom in VIEWS:
        if want and key not in want:
            continue
        svg = render_svg(model, spec, fac, M, key, label, az, el, focus, zoom, texture)
        open(os.path.join(args.out, "view-%s.svg" % key), "w", encoding="utf-8").write(svg)
        made.append(key)

    rows = cost_rows(model, spec)
    write_csv(rows, os.path.join(args.out, "materials-3d.csv"))
    with open(os.path.join(args.out, "facade-resolved.json"), "w", encoding="utf-8") as f:
        json.dump(fac, f, ensure_ascii=False, indent=2)
    objinfo = (0, 0)
    if not args.no_obj:
        objinfo = export_obj(model, args.out)
        with open(os.path.join(args.out, "model.json"), "w", encoding="utf-8") as f:
            json.dump({"faces": model["faces"], "mats": M, "meta": model["meta"]},
                      f, ensure_ascii=False)
    write_report(model, spec, fac, rows, os.path.join(args.out, "report.md"), objinfo)
    write_prompt(model, spec, fac, os.path.join(args.out, "prompt.txt"))
    write_sheet(os.path.join(args.out, "sheet.html"), spec, fac, rows)
    write_viewer(model, fac, os.path.join(args.out, "viewer.html"))

    total = sum(r["小计"] for r in rows)
    print("OK  面片 %d | 材质 %d | 视角 %s | 外装 %.1f 万 | OBJ %d 顶点" %
          (len(model["faces"]), len(M), ",".join(made), total / 10000.0, objinfo[0]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
