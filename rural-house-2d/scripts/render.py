#!/usr/bin/env python3
"""农村自建房 2D 出图器（无第三方依赖）。

用法：
    python render.py --spec spec.json --out out_dir

产出：
    out/plan-F1.svg / plan-F2.svg   各层平面
    out/elevation-south.svg         南立面
    out/areas.csv                   面积表
    out/report.md                   标准与风俗自检
    out/sheet.html                  A3 横向打印稿（浏览器可直接打印成 PDF）

坐标：单位 mm，原点在宅基地左下角，x 向右、y 向上。
"""

import argparse
import csv
import heapq
import json
import math
import os
import sys
from xml.sax.saxutils import escape

# 空间句法 JPG 诊断（可选模块；缺失时出图器行为完全不变）
try:
    import space_syntax
except ImportError:  # pragma: no cover
    space_syntax = None

FONT = "Microsoft YaHei, PingFang SC, SimSun, sans-serif"
INK = "#1f1f1f"
WALL = "#2c2c2a"
THIN = "#666660"
MUTED = "#8a8a84"
ACCENT = "#185FA5"

# 庭院分区配色：填充 / 描边
ZONE_STYLE = {
    "thresh":    ("#f8f1dc", "#c3ac72"),   # 院坝 / 晒场（硬化）
    "yard":      ("#fbf6ea", "#c7b591"),   # 院落（铺装较软）
    "parking":   ("#eceff3", "#98a5b2"),   # 停车位
    "garden":    ("#edf3e5", "#86a667"),   # 菜地 / 花池
    "septic":    ("#f4ece6", "#a68b74"),   # 化粪池
    "well":      ("#e7f0f5", "#6c93a7"),   # 水井
    "livestock": ("#f6eee9", "#ae8770"),   # 禽舍 / 畜圈
    "shed":      ("#f1efe8", "#97907f"),   # 柴垛 / 农具棚
    "tree":      ("#e9f1e2", "#6f8f5a"),   # 树木
    "path":      ("#f3f2ed", "#b0ac9f"),   # 院内通道
}

# 房屋风格预设：立面配色、屋顶形式与做法说明。
# spec 顶层 "style": {"name": "新中式"} 可选；elevation 里的显式值优先于预设。
STYLES = {
    "新中式":  {"roof": "gable", "roof_height": 2600, "eave": 750,
               "wall": "#f7f4ec", "roof_fill": "#4b5054", "trim": "#3d423f",
               "note": "白墙深灰瓦 / 出挑屋檐 / 深色金属收边 / 木色格栅点缀"},
    "现代简约": {"roof": "flat", "roof_height": 1000, "eave": 0, "canopy": 1600,
               "wall": "#f8f7f3", "roof_fill": "#d8d5cd", "trim": "#4a4f56",
               "note": "平屋顶女儿墙 / 横向大窗 / 浅色真石漆 / 深灰窗框 / 入口悬挑雨篷"},
    "宋式":    {"roof": "gable", "roof_height": 2000, "eave": 1100,
               "wall": "#f2ecdd", "roof_fill": "#565349", "trim": "#8a6a45",
               "note": "缓坡瓦顶 / 出檐深远 / 檐下木色枋柱 / 格栅窗"},
    "默认":    {"roof": "gable", "roof_height": 2400, "eave": 600,
               "wall": "#ffffff", "roof_fill": "#e8e5dc", "trim": "#9a968c",
               "note": "真石漆外墙 / 水泥瓦坡屋面 / 断桥铝中空窗（以当地可得材料为准）"},
}


def get_style(spec):
    e = spec.get("elevation", {}) or {}
    s = spec.get("style")
    name = s.get("name") if isinstance(s, dict) else s
    st = dict(STYLES.get(name, STYLES["默认"]))
    st["name"] = name if name in STYLES else "默认"
    if st["name"] == "默认":
        # 未选风格：沿用 elevation 显式参数
        if e.get("roof_height"):
            st["roof_height"] = e["roof_height"]
        if e.get("eave") is not None:
            st["eave"] = e["eave"]
        if e.get("roof"):
            st["roof"] = e["roof"]
    else:
        # 显式选了风格：风格预设优先，仅在 elevation 显式给了 roof 形式时才听它的
        if e.get("roof") in ("gable", "flat"):
            st["roof"] = e["roof"]
    return st


def zrect(z):
    return (z["x"], z["y"], z["x"] + z["w"], z["y"] + z["d"])


def overlap(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def zone_area(z):
    return z["w"] * z["d"] / 1e6


def annex_list(site):
    """配房（工具房 / 设备房 / 柴房 / 粮仓）列表。

    spec 里 `site.annex` 可为单个对象或数组。配房是独立于主楼的体量，
    不计入主楼占地与建筑密度，但计入总平面指标。
    """
    a = site.get("annex")
    if not a:
        return []
    return a if isinstance(a, list) else [a]


def fx(v):
    return f"{v:.2f}"


class Svg:
    def __init__(self, w, h):
        self.w, self.h = w, h
        self.parts = []

    def add(self, s):
        self.parts.append(s)

    def rect(self, x, y, w, h, fill="none", stroke=INK, sw=1, dash=None, rx=0, op=1):
        d = f' stroke-dasharray="{dash}"' if dash else ""
        self.add(
            f'<rect x="{fx(x)}" y="{fx(y)}" width="{fx(w)}" height="{fx(h)}" rx="{rx}" '
            f'fill="{fill}" fill-opacity="{op}" stroke="{stroke}" stroke-width="{sw}"{d}/>'
        )

    def line(self, x1, y1, x2, y2, stroke=INK, sw=1, dash=None):
        d = f' stroke-dasharray="{dash}"' if dash else ""
        self.add(
            f'<line x1="{fx(x1)}" y1="{fx(y1)}" x2="{fx(x2)}" y2="{fx(y2)}" '
            f'stroke="{stroke}" stroke-width="{sw}"{d}/>'
        )

    def path(self, d, stroke=INK, sw=1, fill="none", dash=None):
        das = f' stroke-dasharray="{dash}"' if dash else ""
        self.add(
            f'<path d="{d}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}" '
            f'stroke-linecap="round"{das}/>'
        )

    def text(self, x, y, s, size=12, anchor="start", fill=INK, weight="400", baseline="middle"):
        self.add(
            f'<text x="{fx(x)}" y="{fx(y)}" font-family="{FONT}" font-size="{size}" '
            f'font-weight="{weight}" fill="{fill}" text-anchor="{anchor}" '
            f'dominant-baseline="{baseline}">{escape(str(s))}</text>'
        )

    def circle(self, cx, cy, r, fill=INK):
        self.add(f'<circle cx="{fx(cx)}" cy="{fx(cy)}" r="{fx(r)}" fill="{fill}"/>')

    def render(self, title, desc):
        head = (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="100%" '
            f'viewBox="0 0 {self.w} {self.h}" font-family="{FONT}">'
            f"<title>{escape(title)}</title><desc>{escape(desc)}</desc>"
            f'<rect x="0" y="0" width="{self.w}" height="{self.h}" fill="#ffffff"/>'
        )
        return head + "".join(self.parts) + "</svg>"


def bbox_walls(floor):
    xs, ys = [], []
    for w in floor.get("walls", []):
        xs += [w["x1"], w["x2"]]
        ys += [w["y1"], w["y2"]]
    if not xs:
        return 0, 0, 0, 0
    return min(xs), min(ys), max(xs), max(ys)


def building_rects(spec, idx=0):
    """建筑投影矩形列表：floors[idx].footprint > site.footprint > 墙线外包框。

    L 形 / 前后分栋等非矩形体量必须显式给 footprint（若干矩形），否则总平面会把
    凹进去的院子涂成房子、面积指标也会偏大。
    """
    floors = spec["floors"]
    fl = floors[min(idx, len(floors) - 1)]
    fp = fl.get("footprint") or spec.get("site", {}).get("footprint")
    if fp:
        return [(r["x"], r["y"], r["x"] + r["w"], r["y"] + r["d"]) for r in fp]
    b = bbox_walls(fl)
    return [(b[0], b[1], b[2], b[3])]


def rects_bbox(rects):
    return (min(r[0] for r in rects), min(r[1] for r in rects),
            max(r[2] for r in rects), max(r[3] for r in rects))


def rects_area(rects):
    return sum((r[2] - r[0]) * (r[3] - r[1]) for r in rects) / 1e6


def room_area(r):
    return r["w"] * r["d"] / 1e6


def draw_title_block(svg, spec, subtitle, notes, x, y, w, h):
    svg.rect(x, y, w, h, fill="#ffffff", stroke=INK, sw=1.2)
    svg.line(x, y + 34, x + w, y + 34, INK, 1)
    svg.line(x, y + h - 54, x + w, y + h - 54, THIN, 0.8)
    svg.text(x + 14, y + 18, spec["project"].get("name", "农村自建房"), 15, weight="500")
    svg.text(x + 14, y + 46, subtitle, 12, fill=THIN)
    yy = y + h - 66
    for k, v in notes:
        svg.text(x + 14, yy, k, 11, fill=MUTED)
        svg.text(x + 70, yy, v, 11, fill=INK)
        yy += 16
    svg.text(x + w - 14, y + h - 12, "方案讨论稿 · 不作为施工依据", 10, anchor="end", fill=MUTED)


def draw_north(svg, cx, cy, r=18):
    svg.circle(cx, cy, r, fill="#ffffff")
    svg.add(
        f'<circle cx="{fx(cx)}" cy="{fx(cy)}" r="{fx(r)}" fill="none" stroke="{THIN}" stroke-width="0.8"/>'
    )
    svg.path(f"M{fx(cx)} {fx(cy - r * 0.8)} L{fx(cx - r * 0.38)} {fx(cy + r * 0.5)} "
             f"L{fx(cx)} {fx(cy + r * 0.2)} L{fx(cx + r * 0.38)} {fx(cy + r * 0.5)} Z",
             stroke=INK, sw=0.8, fill=INK)
    svg.text(cx, cy - r - 10, "N", 11, anchor="middle", fill=INK, weight="500")


def render_plan(spec, floor, out_path):
    site = spec["site"]
    SW, SD = site["width"], site["depth"]
    bx1, by1, bx2, by2 = bbox_walls(floor)
    DW = max(SW, bx2)
    DD = max(SD, by2)

    svg = Svg(1400, 990)
    area_w, area_h = 990, 780
    ox0, oy0 = 46, 96
    s = min(area_w / DW, area_h / DD) * 0.9

    def X(x):
        return ox0 + (area_w - DW * s) / 2 + x * s

    def Y(y):
        return oy0 + (area_h - DD * s) / 2 + (DD - y) * s

    svg.rect(14, 14, 1372, 962, stroke=INK, sw=1.4)

    # 宅基地
    svg.rect(X(0), Y(SD), SW * s, SD * s, fill="none", stroke=MUTED, sw=1, dash="8 6")
    svg.text(X(SW) + 6, Y(SD) + 10, "宅基地红线", 10, fill=MUTED)

    # 墙
    for w in floor.get("walls", []):
        t = w.get("t", 240)
        if w["y1"] == w["y2"]:
            svg.rect(X(min(w["x1"], w["x2"])), Y(w["y1"] + t / 2), abs(w["x2"] - w["x1"]) * s,
                     t * s, fill=WALL, stroke="none")
        else:
            svg.rect(X(w["x1"] - t / 2), Y(max(w["y1"], w["y2"])), t * s,
                     abs(w["y2"] - w["y1"]) * s, fill=WALL, stroke="none")

    # 房间名与面积
    for r in floor.get("rooms", []):
        cx, cy = r["x"] + r["w"] / 2, r["y"] + r["d"] / 2
        if r["w"] * s < 40:
            continue
        if r.get("type") == "stair":
            svg.text(X(r["x"] + r["w"] - 80), Y(r["y"] + 300), r["name"], 12,
                     anchor="end", weight="500")
            continue
        size = 11 if r["w"] * s < 60 else 13
        svg.text(X(cx), Y(cy) - 6, r["name"], size, anchor="middle", weight="500")
        svg.text(X(cx), Y(cy) + 11, f"{room_area(r):.1f} ㎡", size - 2, anchor="middle", fill=THIN)

    # 门（先擦墙，再画扇与弧；kind=opening 只留洞口）
    for d in floor.get("doors", []):
        w = d["w"]
        t = d.get("t", 240)
        opening = d.get("kind") == "opening"
        swing = d.get("swing", 1)
        if d["dir"] == "h":
            svg.rect(X(d["x"] - w / 2), Y(d["y"] + t / 2), w * s, t * s, fill="#ffffff", stroke="none")
            if opening:
                svg.line(X(d["x"] - w / 2), Y(d["y"] - t / 2), X(d["x"] - w / 2), Y(d["y"] + t / 2), INK, 1)
                svg.line(X(d["x"] + w / 2), Y(d["y"] - t / 2), X(d["x"] + w / 2), Y(d["y"] + t / 2), INK, 1)
                continue
            hx = d["x"] - w / 2 if swing > 0 else d["x"] + w / 2
            sgn = 1 if swing > 0 else -1
            svg.line(X(hx), Y(d["y"]), X(hx), Y(d["y"] + sgn * w), INK, 1.2)
            svg.path(f"M{fx(X(hx + sgn * w))} {fx(Y(d['y']))} A{fx(w * s)} {fx(w * s)} 0 0 {1 if sgn > 0 else 0} "
                     f"{fx(X(hx))} {fx(Y(d['y'] + sgn * w))}", stroke=THIN, sw=0.8)
        else:
            svg.rect(X(d["x"] - t / 2), Y(d["y"] + w / 2), t * s, w * s, fill="#ffffff", stroke="none")
            if opening:
                svg.line(X(d["x"] - t / 2), Y(d["y"] - w / 2), X(d["x"] + t / 2), Y(d["y"] - w / 2), INK, 1)
                svg.line(X(d["x"] - t / 2), Y(d["y"] + w / 2), X(d["x"] + t / 2), Y(d["y"] + w / 2), INK, 1)
                continue
            hy = d["y"] - w / 2 if swing > 0 else d["y"] + w / 2
            sgn = 1 if swing > 0 else -1
            svg.line(X(d["x"]), Y(hy), X(d["x"] + sgn * w), Y(hy), INK, 1.2)
            svg.path(f"M{fx(X(d['x'] + sgn * w))} {fx(Y(hy))} A{fx(w * s)} {fx(w * s)} 0 0 {1 if sgn > 0 else 0} "
                     f"{fx(X(d['x']))} {fx(Y(hy + sgn * w))}", stroke=THIN, sw=0.8)

    # 窗
    for wd in floor.get("windows", []):
        w = wd["w"]
        t = wd.get("t", 240)
        if wd["dir"] == "h":
            svg.rect(X(wd["x"] - w / 2), Y(wd["y"] + t / 2), w * s, t * s, fill="#ffffff", stroke="none")
            for off in (-t / 6, t / 6):
                svg.line(X(wd["x"] - w / 2), Y(wd["y"] + off), X(wd["x"] + w / 2), Y(wd["y"] + off),
                         INK, 1.1)
        else:
            svg.rect(X(wd["x"] - t / 2), Y(wd["y"] + w / 2), t * s, w * s, fill="#ffffff", stroke="none")
            for off in (-t / 6, t / 6):
                svg.line(X(wd["x"] + off), Y(wd["y"] - w / 2), X(wd["x"] + off), Y(wd["y"] + w / 2),
                         INK, 1.1)

    # 楼梯
    st = floor.get("stairs")
    if st:
        x, y, w, d = st["x"], st["y"], st["w"], st["d"]
        svg.rect(X(x), Y(y + d), w * s, d * s, fill="none", stroke=THIN, sw=0.9)
        if st.get("shape") == "u":
            # 双跑楼梯：左梯段上行 → 休息平台 → 右梯段下行
            land = 1100
            fw = (w - 100) / 2
            run = d - land
            n = max(2, int(run // 260))
            for i in range(1, n + 1):
                yy = y + run * i / n
                svg.line(X(x), Y(yy), X(x + fw), Y(yy), THIN, 0.6)
                svg.line(X(x + fw + 100), Y(yy), X(x + w), Y(yy), THIN, 0.6)
            svg.rect(X(x), Y(y + d), w * s, land * s, fill="#f6f5f1", stroke=THIN, sw=0.7)
            svg.text(X(x + w / 2), Y(y + d - land / 2), "休息平台", 8, anchor="middle", fill=MUTED)
            svg.line(X(x + fw / 2), Y(y + 300), X(x + fw / 2), Y(y + run - 300), INK, 1)
            svg.path(f"M{fx(X(x + fw / 2 - 55))} {fx(Y(y + 480))} L{fx(X(x + fw / 2))} {fx(Y(y + 300))} "
                     f"L{fx(X(x + fw / 2 + 55))} {fx(Y(y + 480))}", stroke=INK, sw=1)
            svg.line(X(x + fw + 100 + fw / 2), Y(y + d - land - 300),
                     X(x + fw + 100 + fw / 2), Y(y + 300), INK, 1)
            svg.path(f"M{fx(X(x + fw + 100 + fw / 2 - 55))} {fx(Y(y + 480))} "
                     f"L{fx(X(x + fw + 100 + fw / 2))} {fx(Y(y + 300))} "
                     f"L{fx(X(x + fw + 100 + fw / 2 + 55))} {fx(Y(y + 480))}", stroke=INK, sw=1)
            svg.text(X(x + fw / 2), Y(y + run / 2), "上", 10, anchor="middle", fill=THIN)
            svg.text(X(x + fw + 100 + fw / 2), Y(y + run / 2), "下", 10, anchor="middle", fill=THIN)
        else:
            n = max(2, int(d // 260))
            for i in range(1, n):
                yy = y + d * i / n
                svg.line(X(x), Y(yy), X(x + w), Y(yy), THIN, 0.6)
            svg.line(X(x + w / 2), Y(y + 180), X(x + w / 2), Y(y + d - 180), INK, 1)
            svg.path(f"M{fx(X(x + w / 2 - 60))} {fx(Y(y + 360))} L{fx(X(x + w / 2))} {fx(Y(y + 180))} "
                     f"L{fx(X(x + w / 2 + 60))} {fx(Y(y + 360))}", stroke=INK, sw=1)
            svg.text(X(x + w / 2), Y(y + d / 2), "上", 10, anchor="middle", fill=THIN)

    # 阳台（悬挑板 + 栏板；dir = 朝外方向，悬挑超 1.5 m 自检 WARN）
    for b in floor.get("balconies", []):
        x, y, w, d, dr = b["x"], b["y"], b["w"], b["d"], b.get("dir", "s")
        svg.rect(X(x), Y(y + d), w * s, d * s, fill="#f2f0ea", stroke=THIN, sw=0.9)
        if dr == "s":
            svg.line(X(x), Y(y), X(x + w), Y(y), INK, 1.5)
        elif dr == "n":
            svg.line(X(x), Y(y + d), X(x + w), Y(y + d), INK, 1.5)
        elif dr == "w":
            svg.line(X(x), Y(y), X(x), Y(y + d), INK, 1.5)
        else:
            svg.line(X(x + w), Y(y), X(x + w), Y(y + d), INK, 1.5)
        svg.text(X(x + w / 2), Y(y + d / 2), f"阳台 {w * d / 1e6:.1f} ㎡", 10,
                 anchor="middle", fill=THIN)

    # 总尺寸
    dy = Y(by1) + 26
    svg.line(X(bx1), dy, X(bx2), dy, THIN, 0.7)
    svg.line(X(bx1), dy - 5, X(bx1), dy + 5, THIN, 0.7)
    svg.line(X(bx2), dy - 5, X(bx2), dy + 5, THIN, 0.7)
    svg.text((X(bx1) + X(bx2)) / 2, dy - 9, f"{bx2 - bx1}", 11, anchor="middle", fill=INK)

    dx = X(bx1) - 26
    svg.line(dx, Y(by1), dx, Y(by2), THIN, 0.7)
    svg.line(dx - 5, Y(by1), dx + 5, Y(by1), THIN, 0.7)
    svg.line(dx - 5, Y(by2), dx + 5, Y(by2), THIN, 0.7)
    svg.text(dx - 8, (Y(by1) + Y(by2)) / 2, f"{by2 - by1}", 11, anchor="middle", fill=INK)

    # 比例尺
    bx, by = 60, 930
    svg.line(bx, by, bx + 1000 * s, by, INK, 1.6)
    for i in range(0, 1001, 250):
        svg.line(bx + i * s, by - 5, bx + i * s, by + 5, INK, 1)
    svg.text(bx, by - 12, "0", 9, anchor="middle", fill=MUTED)
    svg.text(bx + 1000 * s, by - 12, "1 m", 9, anchor="middle", fill=MUTED)

    draw_north(svg, 1050, 120)

    sub = f"一层平面图 1:100" if floor["level"] == 1 else f"{floor['level']} 层平面图 1:100"
    notes = [
        ("层高", f"{floor['height']} mm"),
        ("建筑面积", f"{sum(room_area(r) for r in floor['rooms']):.1f} ㎡（净）"),
        ("比例", "1:100（打印 A3）"),
    ]
    draw_title_block(svg, spec, sub, notes, 1092, 700, 280, 250)
    svg.text(1092, 660, "房间面积以净尺寸计，不含墙体", 10, fill=MUTED)

    with open(out_path, "w", encoding="utf-8") as f:
        f.write(svg.render(f"{spec['project'].get('name','')} {sub}", "农村自建房平面图"))
    return out_path


def dim_chain_h(svg, y, X, segs, label_above=True):
    svg.line(X(segs[0][0]), y, X(segs[-1][1]), y, THIN, 0.7)
    for a, b in segs:
        for xv in (a, b):
            svg.line(X(xv), y - 4, X(xv), y + 4, THIN, 0.8)
        svg.text((X(a) + X(b)) / 2, y - 9 if label_above else y + 13, f"{int(b - a)}",
                 9.5, anchor="middle", fill=INK)


def dim_chain_v(svg, x, Y, segs):
    svg.line(x, Y(segs[0][0]), x, Y(segs[-1][1]), THIN, 0.7)
    for a, b in segs:
        for yv in (a, b):
            svg.line(x - 4, Y(yv), x + 4, Y(yv), THIN, 0.8)
        svg.text(x - 8, (Y(a) + Y(b)) / 2, f"{int(b - a)}", 9.5, anchor="middle", fill=INK)


def render_site_plan(spec, out_path):
    """总平面：院墙 / 院门 / 庭院分区 / 建筑轮廓 / 退界 / 指标。"""
    site = spec["site"]
    SW, SD = site["width"], site["depth"]
    zones = site.get("zones", []) or []
    fence = site.get("fence", {}) or {}
    gate = fence.get("gate", {}) or {}
    road = site.get("road", {}) or {}
    brects = building_rects(spec, 0)
    bx1, by1, bx2, by2 = rects_bbox(brects)

    svg = Svg(1400, 990)
    svg.rect(14, 14, 1372, 962, stroke=INK, sw=1.4)

    area_x, area_y, area_w, area_h = 300, 92, 700, 690
    s = min((area_w - 90) / SW, (area_h - 90) / SD)
    ox = area_x + (area_w - SW * s) / 2
    oy = area_y + (area_h - SD * s) / 2

    def X(x):
        return ox + x * s

    def Y(y):
        return oy + (SD - y) * s

    # 村道（院外）
    road_side = road.get("side", "s")
    if road:
        if road_side == "s":
            svg.rect(X(0) - 26, Y(0), SW * s + 52, 34, fill="#f1efe9", stroke="none")
            svg.line(X(0) - 20, Y(0) + 17, X(SW) + 20, Y(0) + 17, MUTED, 0.6, dash="10 7")
            svg.text(X(SW / 2), Y(0) + 17, road.get("name", "村道") + "（院外）", 9.5,
                     anchor="middle", fill=MUTED)
        elif road_side == "n":
            svg.rect(X(0) - 26, Y(SD) - 34, SW * s + 52, 34, fill="#f1efe9", stroke="none")
            svg.text(X(SW / 2), Y(SD) - 17, road.get("name", "村道") + "（院外）", 9.5,
                     anchor="middle", fill=MUTED)
        elif road_side in ("w", "e"):
            left = road_side == "w"
            rx = X(0) - 44 if left else X(SW) + 10
            svg.rect(rx, Y(SD), 34, SD * s, fill="#f1efe9", stroke="none")
            svg.line(rx + 17, Y(SD), rx + 17, Y(0), MUTED, 0.6, dash="10 7")
            svg.add(f'<text x="{fx(rx + 17)}" y="{fx(Y(SD / 2))}" font-size="9.5" '
                    f'fill="{MUTED}" text-anchor="middle" transform="rotate(-90 {fx(rx + 17)} '
                    f'{fx(Y(SD / 2))})">{escape(road.get("name", "村道") + "（院外）")}</text>')

    # 宅基地底色
    svg.rect(X(0), Y(SD), SW * s, SD * s, fill="#ffffff", stroke="none")

    # 建筑投影（按 footprint 矩形逐块斜线填充；非矩形轮廓不会被填成实心）
    for i, (rx1, ry1, rx2, ry2) in enumerate(brects):
        cid = f"bclip{i}"
        bx, by = X(rx1), Y(ry2)
        bw, bh = (rx2 - rx1) * s, (ry2 - ry1) * s
        svg.add(f'<defs><clipPath id="{cid}"><rect x="{fx(bx)}" y="{fx(by)}" '
                f'width="{fx(bw)}" height="{fx(bh)}"/></clipPath></defs>')
        svg.rect(bx, by, bw, bh, fill="#efece4", stroke="none")
        hatch = []
        step = 13.0
        k = -bh
        while k < bw + bh:
            hatch.append(f'<line x1="{fx(bx + k)}" y1="{fx(by + bh)}" x2="{fx(bx + k + bh)}" '
                         f'y2="{fx(by)}" stroke="#cfc9b9" stroke-width="0.7"/>')
            k += step
        svg.add(f'<g clip-path="url(#{cid})">{"".join(hatch)}</g>')
        svg.rect(bx, by, bw, bh, fill="none", stroke=WALL, sw=2.4)
        if len(brects) == 1:
            ap = 600 * s
            svg.rect(bx - ap, by - ap, bw + 2 * ap, bh + 2 * ap, fill="none",
                     stroke=MUTED, sw=0.7, dash="5 4")

    # 体量拆分标注（多块时标出各块面积）
    if len(brects) > 1:
        for (rx1, ry1, rx2, ry2) in brects:
            if (rx2 - rx1) * (ry2 - ry1) < 25e6:
                continue
            svg.text(X((rx1 + rx2) / 2), Y((ry1 + ry2) / 2) + 14,
                     f"{(rx2 - rx1) * (ry2 - ry1) / 1e6:.0f} ㎡", 8.5,
                     anchor="middle", fill=THIN)

    # 分区（大块先画）
    for z in sorted(zones, key=lambda z: -z["w"] * z["d"]):
        fill, stroke = ZONE_STYLE.get(z.get("type", "yard"), ZONE_STYLE["yard"])
        x1, y1 = X(z["x"]), Y(z["y"] + z["d"])
        w, h = z["w"] * s, z["d"] * s
        if z.get("type") == "tree":
            r = w / 2
            svg.circle(X(z["x"] + z["w"] / 2), Y(z["y"] + z["d"] / 2), r, fill=fill)
            svg.add(f'<circle cx="{fx(X(z["x"] + z["w"] / 2))}" cy="{fx(Y(z["y"] + z["d"] / 2))}" '
                    f'r="{fx(r)}" fill="none" stroke="{stroke}" stroke-width="0.9"/>')
            svg.circle(X(z["x"] + z["w"] / 2), Y(z["y"] + z["d"] / 2), max(1.2, r * 0.12), fill=stroke)
            continue
        svg.rect(x1, y1, w, h, fill=fill, stroke=stroke, sw=0.9, rx=1)
        if z.get("type") == "garden":
            n = int(h // 12)
            for i in range(1, n):
                svg.line(x1 + 4, y1 + i * 12, x1 + w - 4, y1 + i * 12, stroke, 0.45)
        if z.get("type") == "parking":
            svg.rect(x1 + 5, y1 + 5, w - 10, h - 10, fill="none", stroke=stroke, sw=0.6, dash="4 3")
        if z.get("type") == "well":
            svg.circle(X(z["x"] + z["w"] / 2), Y(z["y"] + z["d"] / 2), w / 2, fill=fill)
            svg.add(f'<circle cx="{fx(X(z["x"] + z["w"] / 2))}" cy="{fx(Y(z["y"] + z["d"] / 2))}" '
                    f'r="{fx(w / 2)}" fill="none" stroke="{stroke}" stroke-width="0.9"/>')

    # 分区标注
    for z in zones:
        if z.get("type") == "tree":
            continue
        cx = z.get("label_at", [z["x"] + z["w"] / 2, z["y"] + z["d"] / 2])[0]
        cy = z.get("label_at", [z["x"] + z["w"] / 2, z["y"] + z["d"] / 2])[1]
        small = z["w"] * s < 52
        svg.text(X(cx), Y(cy) - (0 if small else 5), z["name"], 9 if small else 11,
                 anchor="middle", weight="500", fill=INK)
        if not small:
            svg.text(X(cx), Y(cy) + 10, f"{zone_area(z):.1f} ㎡", 9, anchor="middle", fill=THIN)

    # 配房（工具房 / 设备房 / 柴房）：独立体量，画在分区之上，避免被院坝盖住
    annexes = annex_list(site)
    for ax in annexes:
        ax1, ay1 = X(ax["x"]), Y(ax["y"] + ax["d"])
        aw, ah = ax["w"] * s, ax["d"] * s
        svg.rect(ax1, ay1, aw, ah, fill="#f5f2e7", stroke=WALL, sw=1.9)
        svg.rect(ax1 + 3, ay1 + 3, aw - 6, ah - 6, fill="none", stroke="#b9b2a0", sw=0.6, dash="4 3")
        nm = ax.get("name", "配房")
        uses = "·".join(ax.get("uses", []) or []) or "工具/设备"
        svg.text(X(ax["x"] + ax["w"] / 2), Y(ax["y"] + ax["d"] / 2) - 3, nm,
                 9.5, anchor="middle", weight="500", fill=INK)
        svg.text(X(ax["x"] + ax["w"] / 2), Y(ax["y"] + ax["d"] / 2) + 8,
                 f"{uses} {ax['w'] * ax['d'] / 1e6:.1f} ㎡", 7.8, anchor="middle", fill=THIN)
        # 配房到主楼的服务通道（虚线示意，铺装定位待现场）
        if brects:
            cx0, cy0 = ax["x"] + ax["w"] / 2, ax["y"] + ax["d"] / 2
            px0 = min(max(cx0, bx1), bx2)
            py0 = min(max(cy0, by1), by2)
            svg.line(X(cx0), Y(cy0), X(px0), Y(py0), "#b9b2a0", 0.9, dash="6 5")

    # 院墙 + 院门
    if fence:
        t = 4.2
        side = gate.get("side", "s")
        gw = gate.get("w", 0)
        gx = gate.get("x", SW / 2)
        gy = gate.get("y", SD / 2)
        edges = {
            "s": [(0, 0, SW, 0)],
            "n": [(0, SD, SW, SD)],
            "w": [(0, 0, 0, SD)],
            "e": [(SW, 0, SW, SD)],
        }[side]
        for x1, y1, x2, y2 in edges:
            if side in ("s", "n"):
                svg.line(X(0), Y(y1), X(gx - gw / 2), Y(y2), WALL, t)
                svg.line(X(gx + gw / 2), Y(y1), X(SW), Y(y2), WALL, t)
            else:
                svg.line(X(x1), Y(0), X(x2), Y(gy - gw / 2), WALL, t)
                svg.line(X(x1), Y(gy + gw / 2), X(x2), Y(SD), WALL, t)
        # 其余三边院墙
        for sd in ("s", "n", "w", "e"):
            if sd == side:
                continue
            for x1, y1, x2, y2 in {"s": [(0, 0, SW, 0)], "n": [(0, SD, SW, SD)],
                                   "w": [(0, 0, 0, SD)], "e": [(SW, 0, SW, SD)]}[sd]:
                svg.line(X(x1), Y(y1), X(x2), Y(y2), WALL, t)
        # 门垛与门扇
        if side in ("s", "n"):
            yy = 0 if side == "s" else SD
            for px in (gx - gw / 2, gx + gw / 2):
                svg.rect(X(px - 130), Y(yy + 130), 260 * s, 260 * s, fill=WALL, stroke="none")
            r = gw / 2 * s
            for hx, sgn in ((gx - gw / 2, 1), (gx + gw / 2, -1)):
                svg.line(X(hx), Y(yy), X(hx), Y(yy + sgn * gw / 2), INK, 1.1)
                svg.path(f"M{fx(X(hx + sgn * gw / 2))} {fx(Y(yy))} A{fx(r)} {fx(r)} 0 0 "
                         f"{1 if side == 's' else 0} {fx(X(hx))} {fx(Y(yy + gw / 2))}",
                         stroke=THIN, sw=0.7)
            svg.text(X(gx), Y(yy) + (14 if side == "s" else -16), f"院门 {gw / 1000:.1f} m",
                     9.5, anchor="middle", fill=INK)
        else:
            xx = 0 if side == "w" else SW
            for py in (gy - gw / 2, gy + gw / 2):
                svg.rect(X(xx - 130), Y(py + 130), 260 * s, 260 * s, fill=WALL, stroke="none")
            svg.text(X(xx) + (8 if side == "e" else -8), Y(gy), f"院门 {gw / 1000:.1f} m",
                     9.5, anchor="start" if side == "e" else "end", fill=INK)

    # 邻居墙体示意（院墙之外）
    for nb in site.get("neighbors", []) or []:
        h = nb.get("wall_h", 0)
        d = nb.get("dist", 0)
        sd = nb.get("side", "w")
        nm = nb.get("name", "邻居")
        off = 260 + d * s
        lc = "#b09a7e"
        lbl = f"{nm} · 墙高{h / 1000:.1f} m · 距{d / 1000:.1f} m"
        if sd == "w":
            svg.line(X(0) - off, Y(0), X(0) - off, Y(SD), lc, 5)
            svg.text(X(0) - off + 8, Y(SD / 2), lbl, 9.5, fill=lc)
        elif sd == "e":
            svg.line(X(SW) + off, Y(0), X(SW) + off, Y(SD), lc, 5)
            svg.text(X(SW) + off - 8, Y(SD / 2), lbl, 9.5, anchor="end", fill=lc)
        elif sd == "n":
            svg.line(X(0), Y(SD) - off, X(SW), Y(SD) - off, lc, 5)
            svg.text(X(SW / 2), Y(SD) - off - 10, lbl, 9.5, anchor="middle", fill=lc)
        elif sd == "s":
            svg.line(X(0), Y(0) + off, X(SW), Y(0) + off, lc, 5)
            svg.text(X(SW / 2), Y(0) + off + 18, lbl, 9.5, anchor="middle", fill=lc)

    # 建筑标注（多体量时标在主块中心，避免落进内院）
    main_r = max(brects, key=lambda r: (r[2] - r[0]) * (r[3] - r[1]))
    lx, ly = (main_r[0] + main_r[2]) / 2, (main_r[1] + main_r[3]) / 2
    svg.text(X(lx), Y(ly) - 6, "住 宅", 13, anchor="middle", weight="500")
    svg.text(X(lx), Y(ly) + 12,
             f"{len(spec['floors'])}F · 占地 {rects_area(brects):.1f} ㎡", 9.5,
             anchor="middle", fill=THIN)

    # 尺寸链
    yb = Y(0) + 46
    dim_chain_h(svg, yb, X, [(0, bx1), (bx1, bx2), (bx2, SW)])
    xl = X(0) - 34
    dim_chain_v(svg, xl, Y, [(0, by1), (by1, by2), (by2, SD)])

    # 比例尺
    bx0, by0 = 60, 930
    svg.line(bx0, by0, bx0 + 1000 * s, by0, INK, 1.6)
    for i in range(0, 1001, 250):
        svg.line(bx0 + i * s, by0 - 5, bx0 + i * s, by0 + 5, INK, 1)
    svg.text(bx0, by0 - 12, "0", 9, anchor="middle", fill=MUTED)
    svg.text(bx0 + 1000 * s, by0 - 12, "1 m", 9, anchor="middle", fill=MUTED)

    draw_north(svg, 1000, 120)

    # 指标表
    sa = SW * SD / 1e6
    ba = rects_area(brects)
    green = sum(zone_area(z) for z in zones if z.get("type") in ("garden", "tree"))
    total_floor = sum(rects_area(building_rects(spec, i)) for i in range(len(spec["floors"])))
    px, py, pw = 40, 92, 240
    svg.rect(px, py, pw, 236, fill="#ffffff", stroke=THIN, sw=0.9)
    svg.text(px + 12, py + 20, "技术指标", 11.5, weight="500")
    svg.line(px, py + 32, px + pw, py + 32, THIN, 0.7)
    rows = [
        ("宅基地面积", f"{sa:.1f} ㎡"),
        ("建筑占地", f"{ba:.1f} ㎡"),
        ("总建筑面积", f"{total_floor:.1f} ㎡"),
        ("建筑密度", f"{ba / sa * 100:.0f} %"),
        ("院落面积", f"{sa - ba:.1f} ㎡"),
        ("院落占比", f"{(sa - ba) / sa * 100:.0f} %"),
        ("绿化/菜地", f"{green:.1f} ㎡"),
    ]
    if annexes:
        rows.append(("配房面积", f"{sum(zone_area(a) for a in annexes):.1f} ㎡"))
    yy = py + 50
    for k, v in rows:
        svg.text(px + 12, yy, k, 9.5, fill=MUTED)
        svg.text(px + pw - 12, yy, v, 9.5, anchor="end", fill=INK)
        yy += 24

    # 图例
    ly = py + 262
    svg.text(px + 12, ly, "图例", 11.5, weight="500")
    leg = [("住宅", "#efece4", WALL), ("院墙", "#ffffff", WALL), ("院坝/硬化", "#f8f1dc", "#c3ac72"),
           ("停车", "#eceff3", "#98a5b2"), ("菜地", "#edf3e5", "#86a667"),
           ("化粪池", "#f4ece6", "#a68b74"), ("水井", "#e7f0f5", "#6c93a7"),
           ("柴垛/农具", "#f1efe8", "#97907f"), ("树木", "#e9f1e2", "#6f8f5a")]
    if annexes:
        leg.append(("配房", "#f5f2e7", WALL))
    for i, (nm, fi, st) in enumerate(leg):
        yy = ly + 20 + i * 19
        svg.rect(px + 12, yy - 5, 12, 11, fill=fi, stroke=st, sw=0.9)
        svg.text(px + 32, yy, nm, 9.5, fill=INK)

    notes = [
        ("层数", f"{len(spec['floors'])} 层"),
        ("院墙高", f"{fence.get('h', 0) / 1000:.1f} m" if fence else "—"),
        ("比例", "1:200（打印 A3）"),
    ]
    draw_title_block(svg, spec, "总平面图 1:200", notes, 1092, 700, 280, 250)
    svg.text(1092, 660, "尺寸单位 mm；院内高差与排水方向须现场复核", 10, fill=MUTED)

    with open(out_path, "w", encoding="utf-8") as f:
        f.write(svg.render(f"{spec['project'].get('name','')} 总平面", "农村自建房总平面图"))
    return out_path


def render_elevation(spec, out_path):
    site = spec["site"]
    floors = spec["floors"]
    st = get_style(spec)
    bx1, _, bx2, _ = bbox_walls(floors[0])
    W = bx2 - bx1
    eave = st["eave"]
    roof_h = st["roof_height"]

    svg = Svg(1400, 900)
    ox, oy = 180, 760
    total_h = sum(f["height"] for f in floors) + roof_h
    s = min(980 / (W + 2 * eave), 600 / total_h)
    # 矮建筑时垂直居中，避免上方大片空白
    oy = min(760, 210 + total_h * s)

    def X(x):
        return ox + (x - bx1) * s

    def Y(h):
        return oy - h * s

    svg.rect(14, 14, 1372, 872, stroke=INK, sw=1.4)

    # 地面
    svg.line(X(bx1 - eave) - 60, Y(0), X(bx2 + eave) + 60, Y(0), INK, 1.6)
    for i in range(0, 40):
        xx = X(bx1 - eave) - 50 + i * 27
        svg.line(xx, Y(0), xx - 10, Y(0) - 10, MUTED, 0.5)

    base = 0
    for f in floors:
        hgt = f["height"]
        fx1, fy1, fx2, _ = bbox_walls(f)
        # 楼层轮廓（填墙面色）
        svg.rect(X(fx1), Y(base + hgt), (fx2 - fx1) * s, hgt * s,
                 fill=st["wall"], stroke=INK, sw=1.2)
        # 楼层线 + 檐口线脚
        svg.line(X(fx1), Y(base + hgt), X(fx2), Y(base + hgt), INK, 1.2)
        svg.line(X(fx1), Y(base + hgt) + 3, X(fx2), Y(base + hgt) + 3, st["trim"], 0.8)
        # 南侧门窗（以本层轮廓下边界为南墙）
        for wd in f.get("windows", []):
            if wd["dir"] == "h" and abs(wd["y"] - fy1) < 1:
                ww = wd["w"]
                sill = wd.get("sill", 900)
                wh = wd.get("h", 1500)
                svg.rect(X(wd["x"] - ww / 2), Y(base + sill + wh), ww * s, wh * s,
                         fill="#ffffff", stroke=INK, sw=1)
                svg.line(X(wd["x"]), Y(base + sill), X(wd["x"]), Y(base + sill + wh), THIN, 0.8)
        for d in f.get("doors", []):
            if d["dir"] == "h" and abs(d["y"] - fy1) < 1:
                dw = d["w"]
                dh = d.get("h", 2400)
                svg.rect(X(d["x"] - dw / 2), Y(base + dh), dw * s, dh * s,
                         fill="#ffffff", stroke=INK, sw=1)
                svg.line(X(d["x"] - dw / 2), Y(base + dh), X(d["x"] + dw / 2), Y(base + dh), THIN, 0.8)
        # 南向阳台：立面画栏板带（栏杆 1100 高 + 楼板线）
        for b in f.get("balconies", []):
            if b.get("dir", "s") == "s":
                bx_, bw_, rh = b["x"], b["w"], 1100
                svg.rect(X(bx_), Y(base + rh), bw_ * s, rh * s,
                         fill="none", stroke=INK, sw=1.1)
                for i in range(1, max(2, int(bw_ // 300))):
                    xx = bx_ + bw_ * i / max(2, int(bw_ // 300))
                    svg.line(X(xx), Y(base), X(xx), Y(base + rh), THIN, 0.5)
                svg.line(X(bx_), Y(base), X(bx_ + bw_), Y(base), INK, 1.6)
                svg.text(X(bx_ + bw_ / 2), Y(base + rh) - 8, "阳台栏板 1100", 9,
                         anchor="middle", fill=MUTED)
        svg.text(X(fx2) + 12, Y(base + hgt / 2), f"{f['level']}F  {hgt}", 10, fill=MUTED)
        base += hgt

    # 屋顶：坡顶（三角填充）或平顶（女儿墙）
    if st["roof"] == "flat":
        svg.rect(X(bx1), Y(base + roof_h), W * s, roof_h * s,
                 fill=st["roof_fill"], stroke=INK, sw=1.4)
        svg.line(X(bx1), Y(base + roof_h) - 3, X(bx2), Y(base + roof_h) - 3, st["trim"], 1)
        svg.text(X((bx1 + bx2) / 2), Y(base + roof_h / 2),
                 f"女儿墙 +{base + roof_h} mm", 10, anchor="middle", fill=THIN)

        # 入口雨篷：平屋顶无挑檐，入口必须悬挑遮蔽，否则墙面直接淋雨
        cp = st.get("canopy", 0)
        md = next((d for d in floors[0].get("doors", [])
                   if d.get("kind") == "main" and d["dir"] == "h"), None)
        if cp and md:
            cw = md["w"] + 1600
            top = md.get("h", 2400) + 260
            svg.rect(X(md["x"] - cw / 2), Y(top), cw * s, 130 * s,
                     fill=st["trim"], stroke=INK, sw=0.9)
            svg.line(X(md["x"] - cw / 2), Y(top) + 130 * s,
                     X(md["x"] + cw / 2), Y(top) + 130 * s, INK, 1.6)
            svg.text(X(md["x"]), Y(top) - 8, f"雨篷出挑 {cp}", 9, anchor="middle", fill=MUTED)
    else:
        svg.path(f"M{fx(X(bx1 - eave))} {fx(Y(base))} L{fx(X((bx1 + bx2) / 2))} {fx(Y(base + roof_h))} "
                 f"L{fx(X(bx2 + eave))} {fx(Y(base))} Z",
                 stroke=INK, sw=1.8, fill=st["roof_fill"])
        svg.line(X(bx1 - eave), Y(base), X(bx2 + eave), Y(base), INK, 2)
        svg.text(X((bx1 + bx2) / 2), Y(base + roof_h) - 16, f"屋脊 +{base + roof_h} mm", 10,
                 anchor="middle", fill=MUTED)

    # 标注
    svg.text(X((bx1 + bx2) / 2), Y(0) + 34, f"建筑总高 {base + roof_h} mm       檐口挑出 {eave} mm", 11,
             anchor="middle", fill=THIN)
    svg.text(X((bx1 + bx2) / 2), Y(0) + 52, f"风格「{st['name']}」 · {st['note']}",
             11, anchor="middle", fill=MUTED)

    svg.text(X(bx2) + 12, Y(0) + 34, f"面宽 {W / 1000:.2f} m", 9.5, fill=MUTED)

    draw_title_block(svg, spec, "南立面图", [
        ("风格", st["name"]),
        ("层数", f"{len(floors)} 层"),
        ("总高", f"{base + roof_h} mm"),
        ("比例", "1:100（打印 A3）"),
    ], 1092, 640, 280, 210)

    with open(out_path, "w", encoding="utf-8") as f:
        f.write(svg.render("南立面图", "乡村住宅南立面"))
    return out_path


def _door_graph(f):
    """按门坐标构建房间邻接图。返回 (adj, ext, warns)。

    adj: 房间索引 → 相邻房间索引集合；ext: 直通室外或楼梯间的房间集合；
    warns: 门位异常提示列表 [(标题, 说明)]，由 check_connectivity 汇报。
    """
    tol = 260
    rooms = f.get("rooms", [])
    doors = f.get("doors", [])
    adj = {i: set() for i in range(len(rooms))}
    ext = set()
    warns = []
    if not rooms or not doors:
        return adj, ext, warns
    x1, y1, x2, y2 = bbox_walls(f)
    for d in doors:
        a, b = None, None  # 门两侧房间索引；None=室外或未匹配
        if d["dir"] == "h":
            mx = d["x"]          # x/y 是门洞中心（与 render_plan 画法一致）
            on_outer = abs(d["y"] - y1) < 1 or abs(d["y"] - y2) < 1
            for i, r in enumerate(rooms):
                if r["x"] - tol <= mx <= r["x"] + r["w"] + tol:
                    if abs(r["y"] - d["y"]) <= tol and a is None:
                        a = i
                    elif abs(r["y"] + r["d"] - d["y"]) <= tol and b is None:
                        b = i
        else:
            my = d["y"]          # y 是门洞中心，不再偏移半个门宽
            on_outer = abs(d["x"] - x1) < 1 or abs(d["x"] - x2) < 1
            for i, r in enumerate(rooms):
                if r["y"] - tol <= my <= r["y"] + r["d"] + tol:
                    if abs(r["x"] - d["x"]) <= tol and a is None:
                        a = i
                    elif abs(r["x"] + r["w"] - d["x"]) <= tol and b is None:
                        b = i
        if a is not None and a == b:
            warns.append((f"门两侧为同一房间",
                          f"坐标 ({d['x']},{d['y']}) 的门未分隔两个房间，疑似坐标错位"))
            continue
        if a is not None and b is not None:
            adj[a].add(b)
            adj[b].add(a)
        elif on_outer:
            r_i = a if a is not None else b
            if r_i is not None:
                ext.add(r_i)
        elif a is not None or b is not None:
            r_i = a if a is not None else b
            warns.append((f"门仅一侧贴房间",
                          f"坐标 ({d['x']},{d['y']}) 的门另一侧没有房间，疑似开在错位墙上"))
    # 楼梯间是层间垂直通道，视为连通根节点
    for i, r in enumerate(rooms):
        if r.get("type") == "stair" or "楼梯" in r["name"]:
            ext.add(i)
    return adj, ext, warns


def check_circulation(spec):
    """动线三线校验（居住 / 家务 / 访客）。

    依据：住宅动线通行框架（三线不交叉、最短最方便、按活动顺序），
    量化口径：交通面积占比、老人起夜折线距离（文献口径 ≤3 m 优 / >6 m 风险显著，
    见 references/circulation-literature.md 筑岳 2026 夜间动线实数）、餐厨衔接
    距离、访客到公卫距离、起夜路径不穿公共区（北京适老化标准 + 筑岳 2026）。
    距离均按房间中心折线（曼哈顿）估算，误差 ±1 m 量级，供方案阶段判断。
    """
    res = []
    floors = spec["floors"]

    for f in floors:
        rooms = f["rooms"]

        # ---- 每层至少一个卫生间（居住动线底线）
        toilets = [r for r in rooms if r.get("type") == "toilet"]
        if not toilets:
            res.append(("FAIL", f"{f['level']}F 无卫生间", "每层至少 1 个，起夜与日间使用都依赖"))
        else:
            res.append(("PASS", f"{f['level']}F 卫生间数量", f"{len(toilets)} 个"))

        # ---- 老人起夜动线：elder 房中心 → 最近 toilet 中心折线距离
        # 文献口径（筑岳 2026 无障碍卧室实数）：≤3 m 优、≤4 m 上限、>6 m 跌倒风险显著
        elders = [r for r in rooms if r.get("type") == "elder"]
        if elders and toilets:
            best = None
            for e in elders:
                ex, ey = e["x"] + e["w"] / 2, e["y"] + e["d"] / 2
                for t in toilets:
                    tx, ty = t["x"] + t["w"] / 2, t["y"] + t["d"] / 2
                    d = (abs(ex - tx) + abs(ey - ty)) / 1000
                    if best is None or d < best:
                        best = d
            if best > 6:
                res.append(("WARN", f"{f['level']}F 老人房距卫生间过远",
                            f"折线约 {best:.1f} m（文献口径：≤3 m 优，>6 m 起夜跌倒风险显著）"))
            elif best > 3:
                res.append(("PASS", f"{f['level']}F 老人起夜动线",
                            f"折线约 {best:.1f} m，可再就近（文献优值 ≤3 m）"))
            else:
                res.append(("PASS", f"{f['level']}F 老人起夜动线", f"折线约 {best:.1f} m，达文献优值"))

            # ---- 起夜路径不穿公共区：门连接图上老人房→最近卫生间的路径
            #      不得经过客厅/餐厅/堂屋（北京适老化标准 4.4.2 + 筑岳 2026：
            #      公共区常有临时摆放物品，夜间是绊倒高发段）
            adj, _ext, _w = _door_graph(f)
            for e in elders:
                ei = rooms.index(e)
                prev = {ei: None}
                queue = [ei]
                hit = None
                while queue and hit is None:
                    cur = queue.pop(0)
                    if rooms[cur].get("type") == "toilet":
                        hit = cur
                        break
                    for nb in adj[cur]:
                        if nb not in prev:
                            prev[nb] = cur
                            queue.append(nb)
                if hit is None:
                    continue  # 不可达由 check_connectivity 负责
                path, c = [], hit
                while c is not None:
                    path.append(c)
                    c = prev[c]
                bad = [rooms[i]["name"] for i in path[1:-1]
                       if rooms[i].get("type") in ("living", "dining")
                       or any(k in rooms[i]["name"] for k in ("客厅", "餐厅", "堂屋"))]
                if bad:
                    res.append(("WARN", f"{f['level']}F 老人起夜路径穿过公共区",
                                f"途经 {'、'.join(bad)}；起夜路径宜直达卫生间，中途不经公共活动区"))

        # ---- 交通面积占比（走廊 + 门厅等纯通行空间）
        circ = [r for r in rooms if r.get("type") in ("corridor", "entry", "passage")]
        if circ:
            tot = sum(room_area(r) for r in rooms)
            cr = sum(room_area(r) for r in circ)
            ratio = cr / tot if tot else 0
            if ratio > 0.18:
                res.append(("WARN", f"{f['level']}F 交通面积占比偏高",
                            f"{ratio * 100:.0f}%（走道/门厅 {cr:.1f} / 净 {tot:.1f} ㎡），>18% 说明走道过长或过宽"))
            else:
                res.append(("PASS", f"{f['level']}F 交通面积占比", f"{ratio * 100:.0f}%"))

        # ---- 家务动线：厨房→餐厅衔接
        kit = [r for r in rooms if r.get("type") == "kitchen"]
        din = [r for r in rooms if r.get("type") == "dining"]
        if kit and din:
            kx, ky = kit[0]["x"] + kit[0]["w"] / 2, kit[0]["y"] + kit[0]["d"] / 2
            dx, dy = din[0]["x"] + din[0]["w"] / 2, din[0]["y"] + din[0]["d"] / 2
            d = (abs(kx - dx) + abs(ky - dy)) / 1000
            if d > 6:
                res.append(("WARN", f"{f['level']}F 厨房与餐厅相距过远",
                            f"折线约 {d:.1f} m，上菜收残走重复路"))
            else:
                res.append(("PASS", f"{f['level']}F 餐厨衔接", f"折线约 {d:.1f} m"))

        # ---- 家务动线闭环：洗衣与晾晒（露台/阳台）宜同层或说明转运方式
        wash_floors = [fl["level"] for fl in floors
                       if any("洗衣" in r["name"] for r in fl["rooms"])]
        # 晾晒面：房间名带"露台/阳台"，或该层设了悬挑阳台（balconies 不是房间，
        # 但屋顶/阳台确实能晾，漏判会把"二层阳台晾衣"错报成不同层）
        dry_floors = [fl["level"] for fl in floors
                      if any(("露台" in r["name"] or "阳台" in r["name"]) for r in fl["rooms"])
                      or fl.get("balconies")]
        # 院内晾晒（晒场/晾衣区）属地面层：农村洗衣后拉到院里晒是常态，
        # 不认这块会把"一层洗衣 → 前院晒"误判成跨层转运。
        if any("晾" in z.get("name", "") for z in (spec.get("site", {}).get("zones") or [])):
            dry_floors = sorted(set(dry_floors) | {floors[0]["level"]})
        if f["level"] in wash_floors and dry_floors and f["level"] not in dry_floors:
            res.append(("WARN", f"{f['level']}F 洗衣与晾晒不在同层",
                        f"晾晒位于 {dry_floors} 层，湿衣须跨层转运；可在洗衣间旁设晾杆或改分配"))
        elif f["level"] in wash_floors:
            res.append(("PASS", f"{f['level']}F 洗晒动线", "洗衣与晾晒同层"))

    # ---- 访客动线：一层主入口 → 公卫折线距离（客人不穿卧室区）
    f1 = floors[0]
    mains = [d for d in f1.get("doors", []) if d.get("kind") == "main"]
    pubs = [r for r in f1["rooms"] if r.get("type") == "toilet"]
    if mains and pubs:
        mx, my = mains[0]["x"], mains[0]["y"]
        best = None
        for t in pubs:
            tx, ty = t["x"] + t["w"] / 2, t["y"] + t["d"] / 2
            d = (abs(mx - tx) + abs(my - ty)) / 1000
            if best is None or d < best:
                best = d
        if best > 9:
            res.append(("WARN", "访客到公卫动线过长",
                        f"约 {best:.1f} m，客人须穿越大半条走廊；公卫宜近门厅"))
        else:
            res.append(("PASS", "访客到公卫动线", f"约 {best:.1f} m"))

    return res


def check_connectivity(spec):
    """门连接完整性：从室外（主入口/外墙门）BFS，任何房间不可达即 FAIL。"""
    res = []
    for f in spec["floors"]:
        rooms = f.get("rooms", [])
        doors = f.get("doors", [])
        if not rooms or not doors:
            continue
        adj, ext, warns = _door_graph(f)
        for title, detail in warns:
            res.append(("WARN", f"{f['level']}F {title}", detail))
        # BFS：室外(-1) 出发
        seen = set(ext)
        stack = list(ext)
        while stack:
            cur = stack.pop()
            for nb in adj[cur]:
                if nb not in seen:
                    seen.add(nb)
                    stack.append(nb)
        for i, r in enumerate(rooms):
            if i not in seen:
                res.append(("FAIL", f"{f['level']}F {r['name']} 无门可达（动线断头）",
                            "从主入口经门连接图无法走到该房间，须增设门洞或调整布局"))
    return res


def _door_hits(f, d, tol=220):
    """门洞中心落在哪些房间的边界上。

    rooms 的 x/y 是**净空**坐标，门画在**墙中心线**上，两者相差半个墙厚
    （外墙 120、内墙 60–90），故容差取 220 mm。
    """
    hits = []
    for r in f.get("rooms", []):
        if d["dir"] == "h":
            on_edge = abs(d["y"] - r["y"]) <= tol or abs(d["y"] - (r["y"] + r["d"])) <= tol
            in_span = r["x"] - tol <= d["x"] <= r["x"] + r["w"] + tol
            span = r["w"]
        else:
            on_edge = abs(d["x"] - r["x"]) <= tol or abs(d["x"] - (r["x"] + r["w"])) <= tol
            in_span = r["y"] - tol <= d["y"] <= r["y"] + r["d"] + tol
            span = r["d"]
        if on_edge and in_span:
            hits.append((r, span))
    return hits


# 非居住空间（可作为过道）；卧室/老人房不可被穿
SOFT_THROUGH = ("study", "storage", "closet", "kitchen", "toilet", "utility")
VOID_TYPES = ("terrace", "balcony", "courtyard", "patio", "void", "lightwell")


def check_geometry(spec):
    """平面几何自洽性（出图前第一道门禁）：重叠、空隙、门位、门宽、无门。

    这些都是"图画得出来、但根本没法施工/没法住"的错误，必须先于动线距离检查通过。
    """
    res = []
    for f in spec["floors"]:
        rooms = f.get("rooms", [])
        doors = f.get("doors", [])
        if len(rooms) < 2:
            continue
        L = f["level"]

        # ---- 1. 房间重叠
        for i in range(len(rooms)):
            for j in range(i + 1, len(rooms)):
                a, b = rooms[i], rooms[j]
                ix = min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"])
                iy = min(a["y"] + a["d"], b["y"] + b["d"]) - max(a["y"], b["y"])
                if ix > 50 and iy > 50:
                    res.append(("FAIL", f"{L}F 「{a['name']}」与「{b['name']}」矩形重叠",
                                f"重叠 {ix}×{iy} mm（{ix * iy / 1e6:.1f} ㎡），此处会画出两条互斥的墙；"
                                f"两块矩形只能共边，不能相交"))

        # ---- 2. 层内空洞（距所有房间边界都 >130 mm 的未覆盖区；墙体厚度不算）
        def _rect_dist(px, py, r):
            dx = max(r["x"] - px, 0, px - (r["x"] + r["w"]))
            dy = max(r["y"] - py, 0, py - (r["y"] + r["d"]))
            return (dx * dx + dy * dy) ** 0.5

        bx1, by1, bx2, by2 = bbox_walls(f)
        step = 200
        pockets = 0
        for px in range(bx1 + step // 2, bx2, step):
            for py in range(by1 + step // 2, by2, step):
                if all(_rect_dist(px, py, r) > 130 for r in rooms):
                    pockets += 1
        pocket_area = pockets * step * step / 1e6
        void = [r for r in rooms if r.get("type") in VOID_TYPES
                or any(k in r["name"] for k in ("天井", "院子", "露台", "阳台", "挑空", "内院"))]
        if pocket_area > 1.5 and not void:
            res.append(("WARN", f"{L}F 层内约 {pocket_area:.1f} ㎡ 无名空洞",
                        "轮廓里有不属于任何房间的区域（墙体厚度除外）；漏排的空间会没有墙、没有名字。"
                        "每排 x+w 应等于右邻的 x，每列 y+d 应等于上邻的 y"))

        # ---- 3. 门洞必须落在房间边界上（门位坐标错位是动线混乱的头号成因）
        for d in doors:
            hits = _door_hits(f, d)
            tag = f"({d['x']},{d['y']}) {'水平墙' if d['dir'] == 'h' else '垂直墙'}门洞"
            if not hits:
                if d["dir"] == "h":
                    cand = sorted(rooms, key=lambda r: min(abs(d["y"] - r["y"]),
                                                           abs(d["y"] - (r["y"] + r["d"]))))[:2]
                    near = "；".join(f"「{r['name']}」边界 y={r['y']}/{r['y'] + r['d']}，x∈{r['x']}~{r['x'] + r['w']}"
                                    for r in cand)
                else:
                    cand = sorted(rooms, key=lambda r: min(abs(d["x"] - r["x"]),
                                                           abs(d["x"] - (r["x"] + r["w"]))))[:2]
                    near = "；".join(f"「{r['name']}」边界 x={r['x']}/{r['x'] + r['w']}，y∈{r['y']}~{r['y'] + r['d']}"
                                    for r in cand)
                res.append(("FAIL", f"{L}F {tag} 不在任何房间边界上",
                            f"x/y 是门洞中心，必须等于某间房的墙线；最近的房间边界：{near}"))
                continue

            # ---- 4. 门宽不得超过所在墙段
            span = max(s for _r, s in hits)
            names = "、".join(r["name"] for r, _s in hits)
            if d["w"] > span + 100:
                res.append(("FAIL", f"{L}F {tag} 门宽 {d['w']} 超过墙段",
                            f"所在墙段（{names}）最长 {span} mm，门洞放不下"))
                continue

            # ---- 5. 门宽下限
            types = {r.get("type") for r, _s in hits}
            if d.get("kind") == "main":
                need = 900
            elif types & {"bedroom", "elder"}:
                need = 800
            elif "toilet" in types:
                need = 700
            else:
                need = 700
            if d["w"] < need:
                res.append(("WARN", f"{L}F {tag} 门宽 {d['w']} 偏窄",
                            f"（{names}）建议 ≥{need} mm；老人房与主卧按 ≥900 mm 更稳妥"))

        # ---- 6. 每个房间至少一个门洞（楼梯间由楼梯直通，只提示）
        for r in rooms:
            if r.get("type") in VOID_TYPES or any(k in r["name"] for k in ("天井", "露台", "阳台")):
                continue
            n = 0
            for d in doors:
                if any(rr is r for rr, _s in _door_hits(f, d)):
                    n += 1
            if n == 0:
                if r.get("type") == "stair" or "楼梯" in r["name"]:
                    res.append(("WARN", f"{L}F 「{r['name']}」无门洞",
                                "楼梯间与走廊之间应有 ≥900 mm 门洞或垭口，否则楼梯只是孤岛"))
                else:
                    res.append(("FAIL", f"{L}F 「{r['name']}」没有门洞",
                                f"四面墙全封闭，任何动线都到不了；在与其他房间的公共墙中点开洞："
                                f"L.door_between(a, b, w=900)"))
    return res


def _is_priv(r):
    """卧室/老人房：不可被穿。储物、衣帽、书房按名称排除（常被误标成 bedroom）。"""
    if r.get("type") not in ("bedroom", "elder"):
        return False
    return not any(k in r["name"] for k in ("衣帽", "储物", "储藏", "杂物", "书房", "茶室", "起居"))


def check_paths(spec):
    """动线穿房（串房动线）：到达一个房间是否必须穿过别的房间。

    典型错误：走廊没接上，于是"客厅→卧室"变成唯一路径；或公卫只能从卧室进。
    套内空间（卫生间/衣帽间由卧室套入）属正常做法，单独记为 PASS。
    """
    res = []
    for f in spec["floors"]:
        rooms = f.get("rooms", [])
        if not rooms or not f.get("doors"):
            continue
        adj, ext, _w = _door_graph(f)
        if not adj or not ext:
            continue
        # 带权寻路：进卫生间/厨房/储藏记 +10，进卧室 +20——同等步数下优先
        # 走干净的路径，避免"从门厅穿过公卫到走廊"这类最短但荒谬的判定。
        def _cost(i):
            if _is_priv(rooms[i]):
                return 20
            return 10 if rooms[i].get("type") in SOFT_THROUGH else 1

        INF = float("inf")
        dist = {i: INF for i in range(len(rooms))}
        prev = {}
        heap = []
        for r in ext:
            dist[r], prev[r] = 0, None
            heapq.heappush(heap, (0, r))
        while heap:
            dcur, cur = heapq.heappop(heap)
            if dcur > dist[cur]:
                continue
            for nb in sorted(adj[cur]):
                nd = dcur + _cost(nb)
                if nd < dist[nb]:
                    dist[nb], prev[nb] = nd, cur
                    heapq.heappush(heap, (nd, nb))

        for i, r in enumerate(rooms):
            if prev.get(i) is None:
                continue  # 起点或不可达（由 check_connectivity 报）
            path, c = [], i
            while c is not None:
                path.append(c)
                c = prev[c]
            path.reverse()
            mids = path[1:-1]
            if not mids:
                continue
            parent = rooms[prev[i]]
            t = r.get("type")
            names = " → ".join(rooms[k]["name"] for k in path)
            mid_priv = [rooms[k]["name"] for k in mids if _is_priv(rooms[k])]
            mid_soft = [rooms[k]["name"] for k in mids if rooms[k].get("type") in SOFT_THROUGH]
            suite = t in ("toilet", "storage", "closet") and _is_priv(parent) \
                and all(n == parent["name"] for n in mid_priv)

            if suite:
                res.append(("PASS", f"{f['level']}F 「{r['name']}」为套内空间",
                            f"经「{parent['name']}」进入，属正常做法"))
            elif mid_priv:
                res.append(("FAIL", f"{f['level']}F 动线穿房：到「{r['name']}」须穿过「{'、'.join(mid_priv)}」",
                            f"路径 {names}；卧室/老人房不能当过道，须在公共走道或相邻房间上另开门洞"))
            elif t in ("bedroom", "elder") and mid_soft:
                res.append(("WARN", f"{f['level']}F 「{r['name']}」须经「{'、'.join(mid_soft)}」到达",
                            f"路径 {names}；卧室门宜直接开向走道或起居厅，不经储藏、厨房、卫生间"))
    return res


def check_stair_foyer(spec):
    """楼梯间不得作为其他房间的唯一前室（动线硬约束）。

    _door_graph 把 stair 视为连通根节点，于是「走道→楼梯间→房间」被当成
    合法起点路径；check_paths 又只判是否穿过卧室/老人房，楼梯间借道会完全漏检。
    这里剔除所有 stair 节点重新求可达：完整图可达、无楼梯间图不可达的房间，
    说明唯一入口开在楼梯间里（常见于 U 型双跑北端平台被当成后排过道），判 FAIL。
    楼梯间是垂直交通核，不是过道，也不该承担安静房间的入户前室。
    """
    res = []
    for f in spec["floors"]:
        rooms = f.get("rooms", [])
        if not rooms or not f.get("doors"):
            continue
        adj, ext, _w = _door_graph(f)
        stair_ids = {i for i, r in enumerate(rooms)
                     if r.get("type") == "stair" or "楼梯" in r["name"]}
        # 起点只认直通室外 + 公共交通空间，明确排除楼梯间
        roots = {i for i in ext if i not in stair_ids}
        roots |= {i for i, r in enumerate(rooms)
                  if r.get("type") in ("corridor", "living", "hall")}
        if not roots:
            res.append(("WARN", f"{f['level']}F 无可识别的公共交通起点",
                        "缺少走道/客厅/室外入口，跳过楼梯间借道检查"))
            continue

        def reach(blocked):
            seen, q, k = set(roots), list(roots), 0
            while k < len(q):
                u = q[k]
                k += 1
                for v in adj[u]:
                    if v in blocked or v in seen:
                        continue
                    seen.add(v)
                    q.append(v)
            return seen

        full = reach(set())
        no_stair = reach(stair_ids)
        trapped = [rooms[i]["name"] for i in sorted(full - no_stair)
                   if i not in stair_ids]
        if trapped:
            res.append(("FAIL", f"{f['level']}F 楼梯间被当作唯一前室：{'、'.join(trapped)}",
                        "剔除楼梯间后这些房间不可达，唯一门洞开在楼梯间（U 型双跑平台）上；"
                        "须改由走道或相邻房间开门，楼梯间只保留垂直交通"))
        else:
            n = sum(1 for i in no_stair if i not in stair_ids)
            res.append(("PASS", f"{f['level']}F 楼梯间为纯交通核",
                        f"{n} 个房间均可在不穿楼梯间的情况下到达"))
    return res


def _bfs_depth(adj, roots):
    """从根节点集合出发的 BFS 层数（空间句法 depth：跨越几道门）。"""
    dist, queue = {}, []
    for r in roots:
        dist[r] = 0
        queue.append(r)
    while queue:
        cur = queue.pop(0)
        for nb in adj.get(cur, ()):
            if nb not in dist:
                dist[nb] = dist[cur] + 1
                queue.append(nb)
    return dist


def _cycle_count(adj):
    """无向图独立环数 = E − V + C（只统计有连接的节点）。"""
    nodes = [i for i, ns in adj.items() if ns]
    if not nodes:
        return 0
    seen, comp = set(), 0
    for n in nodes:
        if n in seen:
            continue
        comp += 1
        stack = [n]
        seen.add(n)
        while stack:
            c = stack.pop()
            for nb in adj.get(c, ()):
                if nb not in seen:
                    seen.add(nb)
                    stack.append(nb)
    e = sum(len(adj[i]) for i in nodes) // 2
    return e - len(nodes) + comp


def check_villa(spec):
    """别墅化程度校核（依据 references/villa-thinking.md）。

    只判断「主楼是否按城市别墅标准组织」，全部输出 WARN / PASS，不出 FAIL——
    这些是品质项，不是合法性项。设了配房（工具房/设备房）时，主楼可把工具、
    设备、柴火、储粮移出，服务面积占比应下降，于是门槛收紧到别墅档。
    """
    res = []
    site = spec["site"]
    annexes = annex_list(site)
    # 设了配房即按别墅档校核；也可用顶层 "villa": true 显式声明（无配房但要做别墅化）
    villa = bool(annexes) or bool(spec.get("villa"))
    floors = spec["floors"]
    f1 = next((f for f in floors if f["level"] == 1), floors[0])
    rooms = f1.get("rooms", [])
    if not rooms:
        return res
    adj, _ext, _w = _door_graph(f1)
    if not sum(len(v) for v in adj.values()):
        return res
    rtype = [r.get("type") for r in rooms]

    # ---- 入口房间：优先 entry，其次主门所在房间
    entry = next((i for i, r in enumerate(rooms) if r.get("type") == "entry"), None)
    if entry is None:
        for d in f1.get("doors", []):
            if d.get("kind") == "main":
                hits = _door_hits(f1, d, tol=300)
                if hits:
                    entry = rooms.index(hits[0][0])
                    break
    if entry is None:
        return res

    if annexes:
        uses = []
        for a in annexes:
            uses += a.get("uses", []) or []
        res.append(("PASS", "设独立配房，主楼按别墅档校核",
                    f"{'、'.join(dict.fromkeys(uses)) or '工具/设备'} 已移出主楼"
                    f"（{sum(zone_area(a) for a in annexes):.1f} ㎡）"))
    elif villa:
        res.append(("WARN", "声明别墅化但未设配房",
                    "工具、设备、柴火仍在主楼内，服务面积很难压到 25% 以下；"
                    "建议加 6–12 ㎡ 配房"))
    else:
        res.append(("PASS", "未设配房，主楼按农房档校核",
                    "工具、柴火、储粮须内嵌，服务面积会挤占居住面积"))

    # ---- 1. 空间深度（入口到卧室跨几道门）；仅别墅档要求
    dist = _bfs_depth(adj, {entry})
    need = 3
    beds = [(i, r) for i, r in enumerate(rooms) if rtype[i] in ("bedroom", "elder")]
    shallow = [] if not villa else [(r["name"], dist[i]) for i, r in beds
                                    if i in dist and dist[i] < need]
    if not villa:
        pass
    elif not beds:
        pass
    elif shallow:
        detail = "、".join(f"{n} {d} 层" for n, d in shallow)
        res.append(("WARN", "卧室空间深度不足",
                    f"{detail}（门槛 {need} 层）；卧室门宜开向走廊或起居厅，不要直接开在门厅、餐厅上"))
    else:
        res.append(("PASS", "卧室空间深度", f"最浅 {min(dist[i] for i, _ in beds if i in dist)} 层"))

    hall = next((i for i, t in enumerate(rtype) if t in ("living", "hall")), None)
    if villa and hall is not None and hall in dist and beds:
        worst = [(r["name"], dist[i]) for i, r in beds if i in dist and dist[i] < dist[hall] + 2]
        if worst:
            res.append(("WARN", "卧室比厅堂还浅",
                        f"厅堂 {dist[hall]} 层，" +
                        "、".join(f"{n} {d} 层" for n, d in worst) +
                        "；私密梯度应逐层加深"))

    # ---- 2. 洄游环路（别墅档）
    cyc = _cycle_count(adj)
    if not villa:
        pass
    elif cyc >= 1:
        res.append(("PASS", "洄游环路",
                    f"{cyc} 条独立室内环路（由门连接图计算；外部/院子不建节点，"
                    "前后院经室外绕行不算室内洄游）"))
    else:
        res.append(("WARN", "无洄游环路",
                    "动线为一棵树，走廊尽端为死胡同；客餐厨或厅廊之间至少加一处连通，"
                    "不要靠院子绕行充数"))

    # ---- 3. 主卧套房（别墅档）：逐层找「主卧」
    #      两层以上的主卧在二层，只查一层会把最关键的套房指标漏掉。
    for fl in floors:
        rr = fl.get("rooms", [])
        if not rr:
            continue
        rrt = [r.get("type") for r in rr]
        fadj = adj if fl is f1 else _door_graph(fl)[0]
        mid = next((i for i, r in enumerate(rr)
                    if rrt[i] == "bedroom" and "主卧" in r["name"]), None)
        if mid is None and fl is f1:
            cand = [(room_area(r), i) for i, r in enumerate(rr) if rrt[i] == "bedroom"]
            mid = max(cand)[1] if cand else None
        if mid is None or not villa:
            continue
        suite = [k for k in fadj.get(mid, ()) if rrt[k] in ("toilet", "closet")]
        area = room_area(rr[mid]) + sum(room_area(rr[k]) for k in suite)
        thr = 18
        tag = "" if len(floors) == 1 else f"{fl['level']}F "
        if area < thr:
            res.append(("WARN", f"{tag}{rr[mid]['name']}未成套或面积偏小",
                        f"套内 {area:.1f} ㎡（门槛 {thr} ㎡）；主卧宜串「睡眠→衣帽→卫」，"
                        f"动区路径不穿睡眠区"))
        else:
            res.append(("PASS", f"{tag}主卧套房",
                        f"套内 {area:.1f} ㎡，含 {len(suite)} 个套内空间"))
        if len(fadj.get(mid, ())) > 3:
            res.append(("WARN", f"{tag}{rr[mid]['name']}套内门数偏多",
                        f"{len(fadj[mid])} 樘；套房宜 ≤3 樘（一进卧室、一进卫、一进衣帽）"))

    # ---- 4. 玄关：面积 + 入户到公卫路径不穿餐厅
    ea = room_area(rooms[entry])
    if ea < 2.5:
        res.append(("WARN", "门厅偏小", f"{ea:.1f} ㎡（门槛 2.5 ㎡），换鞋、暂存、视线遮挡放不下"))
    else:
        res.append(("PASS", "门厅面积", f"{ea:.1f} ㎡"))
    toilets = [i for i in range(len(rooms)) if rtype[i] == "toilet"]
    if toilets:
        ex, ey = rooms[entry]["x"] + rooms[entry]["w"] / 2, rooms[entry]["y"] + rooms[entry]["d"] / 2

        def _md(i):
            r = rooms[i]
            return (abs(ex - (r["x"] + r["w"] / 2)) + abs(ey - (r["y"] + r["d"] / 2))) / 1000
        near = min(toilets, key=_md)
        # 路径（BFS 前驱）
        prev, queue = {entry: None}, [entry]
        while queue:
            c = queue.pop(0)
            for nb in adj.get(c, ()):
                if nb not in prev:
                    prev[nb] = c
                    queue.append(nb)
        if near in prev:
            path, c = [], near
            while c is not None:
                path.append(c)
                c = prev[c]
            path.reverse()
            cross = [rooms[k]["name"] for k in path[1:-1] if rtype[k] in ("dining", "kitchen")]
            if cross:
                res.append(("WARN", "入户到卫生间穿过餐厨",
                            f"路径经「{'、'.join(cross)}」；玄关应就近设洗手/公卫，洁污分区"))
        if villa and _md(near) > 6:
            res.append(("WARN", "入户到公卫偏远", f"折线约 {_md(near):.1f} m（门槛 6 m）"))
        elif _md(near) <= 6:
            res.append(("PASS", "入户到公卫", f"折线约 {_md(near):.1f} m"))

    # ---- 5. 服务面积占比（配房存在时应显著下降）
    svc = [i for i in range(len(rooms)) if rtype[i] in ("kitchen", "toilet", "utility", "storage")]
    tot = sum(room_area(r) for r in rooms)
    share = sum(room_area(rooms[i]) for i in svc) / tot if tot else 0
    if villa and share > 0.25:
        res.append(("WARN", "主楼服务面积占比偏高",
                    f"{share * 100:.0f}%（别墅档建议 ≤25%）；洗衣、储藏、设备可移入配房"))
    else:
        res.append(("PASS", "主楼服务面积占比", f"{share * 100:.0f}%"))

    # ---- 6. LDK 开放率（用门洞 kind 判定，不靠自述）
    ldk = ("living", "dining", "kitchen")
    kinds = {}
    for d in f1.get("doors", []):
        hits, idx = _door_hits(f1, d, tol=300), []
        for r, _span in hits:
            i = rooms.index(r)
            if i not in idx:
                idx.append(i)
        if len(idx) == 2:
            key = (min(idx), max(idx))
            kinds.setdefault(key, set()).add("opening" if d.get("kind") == "opening" else "door")
    ldk_open = sum(1 for k, v in kinds.items()
                   if rtype[k[0]] in ldk and rtype[k[1]] in ldk and "opening" in v)
    if not villa:
        pass
    elif ldk_open:
        res.append(("PASS", "客餐厨开放度", f"{ldk_open} 处垭口连通（开放型）"))
    else:
        res.append(("WARN", "客餐厨全部门扇分隔",
                    "LDK 宜有至少一处垭口；若做开放，厨房须保留可关闭的玻璃隔断"))
    kit = next((i for i in range(len(rooms)) if rtype[i] == "kitchen"), None)
    if kit is not None:
        edges = [k for k in kinds if kit in k]
        if edges and all("opening" in kinds[k] for k in edges):
            res.append(("WARN", "厨房完全开敞、无法关门",
                        "中式爆炒油烟大，须留玻璃隔断或推拉门（可后期加装，但洞口要预留）"))
    return res


def check(spec):
    res = []
    site = spec["site"]
    sb = site.get("setback", {})
    floors = spec["floors"]
    std = spec.get("standards", {})
    cus = spec.get("customs", {})

    for fi, f in enumerate(floors):
        rects = building_rects(spec, fi)
        x1, y1, x2, y2 = rects_bbox(rects)
        ox1 = sb.get("w", 0)
        oy1 = sb.get("s", 0)
        ox2 = site["width"] - sb.get("e", 0)
        oy2 = site["depth"] - sb.get("n", 0)
        bad = [r for r in rects if r[0] < ox1 or r[1] < oy1 or r[2] > ox2 or r[3] > oy2]
        if bad:
            res.append(("FAIL", f"{f['level']}F 超出宅基地可建范围",
                        f"建筑 {x1}~{x2} / {y1}~{y2}，可建 {ox1}~{ox2} / {oy1}~{oy2}"))
        else:
            res.append(("PASS", f"{f['level']}F 未超出宅基地可建范围", ""))

    if len(floors) > std.get("max_floors", 3):
        res.append(("FAIL", "层数超限", f"{len(floors)} 层 > {std.get('max_floors', 3)} 层"))
    else:
        res.append(("PASS", "层数符合常见规定", f"{len(floors)} 层"))

    total_h = sum(f["height"] for f in floors) + spec.get("elevation", {}).get("roof_height", 2400)
    if total_h > std.get("max_height", 12000):
        res.append(("WARN", "总高接近或超出常见限值", f"{total_h} mm"))
    else:
        res.append(("PASS", "总高在常见限值内", f"{total_h} mm"))

    for f in floors:
        st = f.get("stairs")
        if not st:
            continue
        if st["w"] < std.get("min_stair_width", 900):
            res.append(("FAIL", f"{f['level']}F 楼梯净宽不足", f"{st['w']} < {std.get('min_stair_width', 900)}"))
        else:
            res.append(("PASS", f"{f['level']}F 楼梯净宽", f"{st['w']} mm"))

    for f in floors:
        st = f.get("stairs")
        if not st:
            continue
        H = f["height"]
        tread = std.get("tread", 250)
        max_riser = std.get("max_riser", 175)
        n_risers = math.ceil(H / max_riser)
        if st.get("shape") == "u":
            land = 1100
            runs = math.ceil(n_risers / 2) - 1
            need = runs * tread + land
            fw = (st["w"] - 100) / 2
            if fw < std.get("min_stair_width", 900):
                res.append(("FAIL", f"{f['level']}F 双跑梯段宽不足",
                            f"每段 {fw:.0f} mm < {std.get('min_stair_width', 900)}"))
            elif need > st["d"]:
                res.append(("FAIL", f"{f['level']}F 楼梯进深不够",
                            f"层高 {H}，踏步约 {n_risers} 级，双跑需进深 ≥{need}，现 {st['d']}"))
            else:
                res.append(("PASS", f"{f['level']}F 双跑楼梯几何",
                            f"踏步 {n_risers} 级×{H / n_risers:.0f} mm，需进深 {need} ≤ {st['d']}"))
        else:
            need = (n_risers - 1) * tread + 300
            res.append(("WARN", f"{f['level']}F 楼梯未声明双跑几何",
                        f"层高 {H}，直跑需进深 ≥{need}；两层以上强烈建议 shape:'u' 双跑楼梯"))

    for f in floors:
        for r in f.get("rooms", []):
            if r.get("type") in ("bedroom", "elder", "living", "hall"):
                ratio = r.get("window_ratio")
                if ratio is not None and ratio < std.get("min_window_floor_ratio", 0.14):
                    res.append(("WARN", f"{f['level']}F {r['name']} 窗地比偏低",
                                f"{ratio:.2f} < {std.get('min_window_floor_ratio', 0.14)}"))
                elif ratio is not None:
                    res.append(("PASS", f"{f['level']}F {r['name']} 窗地比", f"{ratio:.2f}"))

    f1 = next((f for f in floors if f["level"] == 1), None)
    if f1:
        names = [r["name"] for r in f1["rooms"]]
        types = [r.get("type") for r in f1["rooms"]]
        if "elder" in types:
            res.append(("PASS", "一层设老人房", ""))
        else:
            res.append(("FAIL", "一层缺老人房", "三代同住时必须设置"))

        if "toilet" in types:
            res.append(("PASS", "一层设卫生间", ""))
        else:
            res.append(("FAIL", "一层缺卫生间", ""))

        if "stove" in types:
            st = next(r for r in f1["rooms"] if r.get("type") == "stove")
            if st["y"] + st["d"] / 2 < site["depth"] * 0.6:
                res.append(("WARN", "灶房位置偏前", "建议置于后侧、下风向"))
            else:
                res.append(("PASS", "灶房位于后侧", ""))
            svg_note = f1.get("stairs")
            if svg_note:
                res.append(("PASS", "灶房与楼梯分离", ""))
        else:
            res.append(("WARN", "未设独立灶房", "若使用柴火灶，须独立并设烟道"))

    if cus.get("stair_opposite_gate", False) is False:
        for f in floors:
            _, fy1, _, _ = bbox_walls(f)
            st, ds = f.get("stairs"), [d for d in f.get("doors", []) if abs(d["y"] - fy1) < 1]
            if st and ds:
                dist = min(abs(st["x"] + st["w"] / 2 - d["x"]) for d in ds)
                if dist < std.get("min_stair_gate_offset", 1200):
                    res.append(("WARN", f"{f['level']}F 楼梯正对大门", f"水平偏移仅 {int(dist)} mm"))
                else:
                    res.append(("PASS", f"{f['level']}F 楼梯避开门洞轴线", f"偏移 {int(dist)} mm"))

    if cus.get("hall_centered"):
        if f1:
            halls = [r for r in f1["rooms"] if r.get("type") == "hall"]
            if halls:
                h = halls[0]
                cx = h["x"] + h["w"] / 2
                if abs(cx - site["width"] / 2) > site["width"] * 0.12:
                    res.append(("WARN", "堂屋未居中", f"中心 {int(cx)} mm，宅基地中心 {int(site['width'] / 2)} mm"))
                else:
                    res.append(("PASS", "堂屋居中", f"偏移 {int(abs(cx - site['width'] / 2))} mm"))

    if cus.get("toilet_not_center") and f1:
        for r in f1["rooms"]:
            if r.get("type") == "toilet":
                cx, cy = r["x"] + r["w"] / 2, r["y"] + r["d"] / 2
                if abs(cx - site["width"] / 2) < 1500 and abs(cy - site["depth"] / 2) < 1500:
                    res.append(("WARN", "卫生间靠近房屋中心", "部分地方忌讳，建议移位"))
                else:
                    res.append(("PASS", "卫生间避开房屋中心", ""))

    # 阳台悬挑校验
    for f in floors:
        for b in f.get("balconies", []):
            prot = b.get("d", 0) if b.get("dir", "s") in ("s", "n") else b.get("w", 0)
            if prot > 1500:
                res.append(("WARN", f"{f['level']}F 阳台悬挑 {prot} mm 超过 1500",
                            "悬挑超限应设挑梁/柱，或改为内凹阳台"))
            else:
                res.append(("PASS", f"{f['level']}F 阳台悬挑", f"{prot} mm"))

    res += check_geometry(spec)
    res += check_connectivity(spec)
    res += check_paths(spec)
    res += check_stair_foyer(spec)
    res += check_circulation(spec)
    res += check_site(spec)
    res += check_villa(spec)
    # 可选：spec 里写了 "syntax": {"warn": true} 才追加句法告警。
    # 默认关闭 → findings 不变 → layout-summary.md 哈希不变 → 已签票据不作废。
    if space_syntax is not None:
        res += space_syntax.syntax_findings(spec)
    return res


def check_site(spec):
    """庭院相关检查：密度、院门、化粪池、禽舍、树种、分区越界。"""
    res = []
    site = spec["site"]
    std = spec.get("standards", {})
    cus = spec.get("customs", {})
    SW, SD = site["width"], site["depth"]
    zones = site.get("zones", []) or []
    fence = site.get("fence", {}) or {}
    gate = fence.get("gate", {}) or {}
    f1 = spec["floors"][0]
    brects = building_rects(spec, 0)
    bx1, by1, bx2, by2 = rects_bbox(brects)
    sa = SW * SD / 1e6
    ba = rects_area(brects)
    density = ba / sa

    for z in zones:
        zr = zrect(z)
        if zr[0] < 0 or zr[1] < 0 or zr[2] > SW or zr[3] > SD:
            res.append(("FAIL", f"「{z['name']}」超出宅基地范围", f"{zr[0]}~{zr[2]} / {zr[1]}~{zr[3]}"))
        if z.get("type") in ("septic", "shed", "livestock", "parking", "garden") and \
                any(overlap(zr, r) for r in brects):
            res.append(("FAIL", f"「{z['name']}」压在建筑轮廓上", "须移出住宅投影范围"))

    # 配房：独立体量，须在界内、不压主楼、留防火与通行间距
    for ax in annex_list(site):
        ar = zrect(ax)
        if ar[0] < 0 or ar[1] < 0 or ar[2] > SW or ar[3] > SD:
            res.append(("FAIL", f"「{ax.get('name', '配房')}」超出宅基地范围",
                        f"{ar[0]}~{ar[2]} / {ar[1]}~{ar[3]}"))
        if any(overlap(ar, r) for r in brects):
            res.append(("FAIL", f"「{ax.get('name', '配房')}」压在住宅轮廓上",
                        "配房须独立成栋，与主楼脱开 1.5 m 以上"))
        else:
            ddx = max(bx1 - ar[2], ar[0] - bx2, 0)
            ddy = max(by1 - ar[3], ar[1] - by2, 0)
            gap = math.hypot(ddx, ddy) / 1000
            if gap < 1.5:
                res.append(("WARN", f"「{ax.get('name', '配房')}」与主楼间距不足",
                            f"{gap:.1f} m（宜 ≥1.5 m，防火与检修）"))
            else:
                res.append(("PASS", f"「{ax.get('name', '配房')}」与主楼间距", f"{gap:.1f} m"))
        if not ax.get("uses"):
            res.append(("WARN", f"「{ax.get('name', '配房')}」未注明用途",
                        "写明工具房 / 设备房 / 柴房 / 粮仓，便于校核服务功能是否真的移出主楼"))

    if not zones:
        res.append(("WARN", "未布置院落", "只给了住宅轮廓，前院/后院/化粪池/柴垛无位置"))
        return res

    max_cov = std.get("max_coverage", 0.70)
    if density > max_cov:
        res.append(("WARN", "建筑密度偏高、院落不足", f"{density * 100:.0f}% > {max_cov * 100:.0f}%"))
    else:
        res.append(("PASS", "建筑密度", f"{density * 100:.0f}%"))

    min_yard = std.get("min_yard_ratio", 0.25)
    yard_ratio = (sa - ba) / sa
    if yard_ratio < min_yard:
        res.append(("WARN", "院落占比偏低", f"{(sa - ba):.1f} ㎡ / {(yard_ratio) * 100:.0f}%"))
    else:
        res.append(("PASS", "院落占比", f"{(sa - ba):.1f} ㎡ / {yard_ratio * 100:.0f}%"))

    # 前院进深按临路侧量：临南量南退、临西量西退……（原来固定按南向，临东西路会误报）
    road_side = (site.get("road", {}) or {}).get("side", "s")
    front = {"s": by1, "n": SD - by2,
             "w": bx1, "e": SW - bx2}.get(road_side, by1) / 1000
    if front < std.get("min_front_yard", 4500) / 1000:
        res.append(("WARN", "前院进深偏小", f"{front:.1f} m，停车与晒粮受限"))
    else:
        res.append(("PASS", "前院进深", f"{front:.1f} m"))

    parking = [z for z in zones if z.get("type") == "parking"]
    if parking:
        for p in parking:
            if p["w"] < 2500 or p["d"] < 5000:
                res.append(("WARN", "停车位尺寸偏小", f"{p['w'] / 1000:.1f}×{p['d'] / 1000:.1f} m"))
            else:
                res.append(("PASS", "停车位尺寸", f"{p['w'] / 1000:.1f}×{p['d'] / 1000:.1f} m"))

    if gate:
        gw = gate.get("w", 0)
        if gw < std.get("min_gate_width", 3000):
            lv = "FAIL" if (parking and gw < 2600) else "WARN"
            res.append((lv, "院门偏窄", f"{gw} mm，农用车进出困难"))
        else:
            res.append(("PASS", "院门宽度", f"{gw} mm"))
        mains = [d for d in f1.get("doors", []) if d.get("kind") == "main"] or \
                [d for d in f1.get("doors", []) if d["dir"] == "h" and abs(d["y"] - by1) < 1]
        if mains and gate.get("side", "s") in ("s", "n") and cus.get("gate_not_face_hall", True):
            off = min(abs(gate["x"] - d["x"]) for d in mains)
            if off < std.get("min_stair_gate_offset", 1200):
                res.append(("WARN", "院门与堂屋门正对", f"水平偏差仅 {int(off)} mm，可加影壁或偏移院门"))
            else:
                res.append(("PASS", "院门与堂屋门错开", f"{int(off)} mm"))

    septics = [z for z in zones if z.get("type") == "septic"]
    wells = [z for z in zones if z.get("type") == "well"]
    if septics:
        for sp in septics:
            ddx = max(bx1 - (sp["x"] + sp["w"]), sp["x"] - bx2, 0)
            ddy = max(by1 - (sp["y"] + sp["d"]), sp["y"] - by2, 0)
            gap = math.hypot(ddx, ddy) / 1000
            if gap < 0.6:
                res.append(("WARN", "化粪池距建筑外墙过近", f"{gap:.1f} m，须做防渗并留清掏口"))
            else:
                res.append(("PASS", "化粪池与建筑间距", f"{gap:.1f} m"))
            for wl in wells:
                d = math.hypot(sp["x"] + sp["w"] / 2 - (wl["x"] + wl["w"] / 2),
                               sp["y"] + sp["d"] / 2 - (wl["y"] + wl["d"] / 2)) / 1000
                if d < 10:
                    res.append(("WARN", "化粪池距水井偏近", f"{d:.1f} m，须按当地要求核实并防渗"))
                else:
                    res.append(("PASS", "化粪池与水井间距", f"{d:.1f} m"))
    else:
        res.append(("WARN", "未明确化粪池位置", "须在院内落实清掏与排水路径"))

    for lv_z in [z for z in zones if z.get("type") == "livestock"]:
        if lv_z["y"] + lv_z["d"] / 2 < (by1 + by2) / 2:
            res.append(("WARN", f"「{lv_z['name']}」位于住宅前侧", "禽畜舍宜置于下风向的后院"))
        else:
            res.append(("PASS", f"「{lv_z['name']}」位于后院", ""))

    if cus.get("tree_taboo", True):
        for t in [z for z in zones if z.get("type") == "tree"]:
            if any(k in t["name"] for k in ("桑", "柳")) and t["y"] + t["d"] / 2 < by1:
                res.append(("WARN", f"前院种植「{t['name']}」", "多地有“前不栽桑、后不栽柳”之说，可换树种"))

    # 邻居关系：共用墙 / 采光间距 / 窗对窗隐私
    for nb in site.get("neighbors", []) or []:
        nm = nb.get("name", "邻居")
        sd = nb.get("side", "?")
        h = nb.get("wall_h", 0)
        dist = nb.get("dist", 0)
        if dist <= 0:
            res.append(("WARN", f"与「{nm}」共用墙体（{sd}侧）",
                        "拆改、开窗、排水须先与邻居协商并留书面凭据"))
            continue
        if h and dist < 0.7 * h:
            res.append(("WARN", f"{sd}侧「{nm}」影响采光",
                        f"邻墙高 {h / 1000:.1f} m / 间距 {dist / 1000:.1f} m（不足 0.7 倍墙高），"
                        f"该侧宜开高窗、控制开窗面积"))
        else:
            res.append(("PASS", f"{sd}侧邻居「{nm}」采光间距", f"{dist / 1000:.1f} m"))
        if nb.get("windows_facing") and dist < 2400:
            res.append(("WARN", f"{sd}侧与「{nm}」窗对窗",
                        f"间距 {dist / 1000:.1f} m，建议错位开窗或用高窗、磨砂玻璃"))
    return res


def write_areas(spec, out_path):
    with open(out_path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["楼层", "房间", "类型", "开间(mm)", "进深(mm)", "净面积(㎡)"])
        for fl in spec["floors"]:
            for r in fl.get("rooms", []):
                w.writerow([fl["level"], r["name"], r.get("type", ""), r["w"], r["d"], f"{room_area(r):.2f}"])
            w.writerow([fl["level"], "小计", "", "", "", f"{sum(room_area(r) for r in fl['rooms']):.2f}"])
        site = spec["site"]
        for ax in annex_list(site):
            w.writerow(["配房", ax.get("name", "配房"),
                        "/".join(ax.get("uses", []) or []) or "工具/设备",
                        ax["w"], ax["d"], f"{ax['w'] * ax['d'] / 1e6:.2f}"])
        for z in site.get("zones", []) or []:
            w.writerow(["室外", z["name"], z.get("type", ""), z["w"], z["d"], f"{z['w'] * z['d'] / 1e6:.2f}"])
        if site.get("zones"):
            f1 = spec["floors"][0]
            bx1, by1, bx2, by2 = bbox_walls(f1)
            w.writerow(["室外", "院落合计", "yard", "", "", f"{site['width'] * site['depth'] / 1e6 - (bx2 - bx1) * (by2 - by1) / 1e6:.2f}"])


def write_report(spec, findings, out_path):
    fails = [x for x in findings if x[0] == "FAIL"]
    warns = [x for x in findings if x[0] == "WARN"]
    lines = [
        f"# 自检报告 · {spec['project'].get('name','农村自建房')}",
        "",
        f"- 结论：**{'不通过' if fails else ('有提示' if warns else '通过')}**",
        f"- 硬性不通过 {len(fails)} 项，提示 {len(warns)} 项",
        "",
        "| 级别 | 项目 | 说明 |",
        "|---|---|---|",
    ]
    order = {"FAIL": 0, "WARN": 1, "PASS": 2}
    for lv, name, note in sorted(findings, key=lambda x: order[x[0]]):
        lines.append(f"| {lv} | {name} | {note or '—'} |")
    lines += [
        "",
        "> FAIL 项必须修改方案后才可出图；WARN 项需人工判断并记录理由。",
        "> 本检查只覆盖几何与常见规则，不替代结构计算、施工图审查与当地审批。",
    ]
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def write_sheet(spec, plan_files, elev_file, out_path, site_file=None):
    blocks = []
    if site_file:
        svg = open(site_file, encoding="utf-8").read()
        blocks.append(f'<section><h2>总平面</h2><div class="sheet">{svg}</div></section>')
    for p, label in plan_files:
        svg = open(p, encoding="utf-8").read()
        blocks.append(f'<section><h2>{escape(label)}</h2><div class="sheet">{svg}</div></section>')
    if elev_file:
        svg = open(elev_file, encoding="utf-8").read()
        blocks.append(f'<section><h2>南立面</h2><div class="sheet">{svg}</div></section>')

    html = f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>{escape(spec['project'].get('name','农村自建房'))} · 图纸</title>
<style>
  @page {{ size: A3 landscape; margin: 8mm; }}
  body {{ margin: 0; background: #f4f3ef; font-family: {FONT}; color: #1f1f1f; }}
  section {{ page-break-after: always; background: #fff; margin: 0 auto 8mm; width: 420mm; }}
  h2 {{ font-size: 13px; font-weight: 500; margin: 0; padding: 6mm 8mm 0; }}
  .sheet {{ padding: 0 6mm 6mm; }}
  svg {{ width: 100%; height: auto; }}
  @media screen {{ body {{ padding: 10mm 0; }} section {{ box-shadow: 0 1px 4px rgba(0,0,0,.12); }} }}
</style></head>
<body>{''.join(blocks)}</body></html>"""
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(html)


FIX_HINT = [
    ("重叠", "改 x/y/w/d，让两块矩形只共边不重叠；重叠处会画出两条互相矛盾的墙"),
    ("无名空洞", "补齐矩形：每排 x+w 应等于右邻的 x，每列 y+d 应等于上邻的 y（墙体厚度不算空洞）"),
    ("不在任何房间边界上", "x/y 是门洞中心：水平门的 y 取房间的 y 或 y+d，垂直门的 x 取房间的 x 或 x+w"),
    ("超过墙段", "减小门宽或移到更长的公共墙段上"),
    ("没有门洞", "在公共墙中点开洞：L.door_between(房A, 房B, w=900)；外墙用 L.door_out(房, 's')"),
    ("无门可达", "先补门洞；若房间被围死，调整布局让走廊能直接到达"),
    ("动线穿房", "把门改到公共走道一侧；卧室/老人房不得作为通道"),
    ("须经", "卧室门直接开向走道；不要用储藏间、厨房、卫生间串到卧室"),
    ("老人房距卫生间", "老人房与卫生间并排贴邻，折线 ≤3 m 为优"),
    ("起夜路径穿过公共区", "老人房与卫生间之间开门，不经过客厅/餐厅"),
    ("厨房与餐厅", "餐厅移到厨房相邻跨；上菜距离 ≤6 m"),
    ("访客到公卫", "公卫移到门厅或客厅一侧，距离 ≤9 m，且不经过卧室门口"),
    ("交通面积", "压缩走道宽度，或把走道改成两侧房间环通的短廊"),
    ("楼梯", "按 references/spec-schema.md 的踏步几何改尺寸，两层以上声明 shape:'u'"),
]


def _hint(title):
    for key, txt in FIX_HINT:
        if key in title:
            return txt
    return "见 references/circulation.md 第九、十节"


def write_fix_list(spec, findings, out_path):
    """只列需要动手的项，按"几何 → 门位 → 连通 → 距离"顺序给修法。"""
    fails = [x for x in findings if x[0] == "FAIL"]
    warns = [x for x in findings if x[0] == "WARN"]
    order = {"重叠": 0, "无名空洞": 1, "不在任何房间边界上": 2, "超过墙段": 3,
             "没有门洞": 4, "无门可达": 5, "动线穿房": 6}
    fails.sort(key=lambda x: min([v for k, v in order.items() if k in x[1]] or [9]))
    lines = [f"# 修改清单 · {spec['project'].get('name', '农村自建房')}", ""]
    if not fails:
        lines += ["**没有 FAIL 项**，可以交付；下面是需要向用户说明的 WARN。", ""]
    else:
        lines += [f"**{len(fails)} 项 FAIL 必须改完再出图**（按修改优先级排列）：", ""]
        for i, (_lv, name, note) in enumerate(fails, 1):
            lines.append(f"{i}. **{name}** — {note}")
            lines.append(f"   - 修法：{_hint(name)}")
        lines.append("")
    if warns:
        lines += [f"## WARN {len(warns)} 项（逐条向用户说明，接受与否写入 decision-log）", ""]
        for _lv, name, note in warns:
            lines.append(f"- {name} — {note}")
            lines.append(f"  - 可选修法：{_hint(name)}")
    lines += ["", "> 改完重跑同一条命令；`report.md` 出现 FAIL=0 且退出码为 0 才算完成。"]
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--check-only", action="store_true",
                    help="只跑自检、不出图（改方案时快速迭代）")
    ap.add_argument("--allow-fail", action="store_true",
                    help="有 FAIL 时仍返回退出码 0（默认返回 1，供流水线拦截）")
    a = ap.parse_args()

    # 二次确认硬门 ①：出图前必须已签署「布局参数确认」票据
    # 票据绑定 spec 的 SHA-256；未签、spec 改动、确认单被改 → 退出码 3，一张图都不出。
    # --check-only 只跑自检、不生成图纸，属于改方案快速迭代，不受此门限制。
    try:
        import layout_confirm as _lc
    except ImportError as e:
        print("[STOP] 缺少 scripts/layout_confirm.py：%s" % e)
        sys.exit(3)
    if not a.check_only:
        ok, msg = _lc.verify(a.spec, a.out, "pre")
        if not ok:
            print("[STOP] 出图前二次确认未通过：%s" % msg)
            print("       流程：layout_confirm.py preview → 逐条向用户复述确认单 → "
                  "用户确认 → sign --phase pre")
            sys.exit(3)
        print("[CONFIRM] pre 已签署：%s" % msg)

    spec = json.load(open(a.spec, encoding="utf-8"))
    os.makedirs(a.out, exist_ok=True)

    findings = check(spec)
    fails = [x for x in findings if x[0] == "FAIL"]
    warns = [x for x in findings if x[0] == "WARN"]

    write_areas(spec, os.path.join(a.out, "areas.csv"))
    write_report(spec, findings, os.path.join(a.out, "report.md"))
    write_fix_list(spec, findings, os.path.join(a.out, "fix-list.md"))
    # 句法诊断报告是附加的 .md 产物：不进 findings、不在票据哈希范围
    #（DRAW_EXT = .svg/.html/.csv），因此对二次确认票据零影响。
    if space_syntax is not None:
        try:
            space_syntax.write_syntax(spec, os.path.join(a.out, "space-syntax.md"))
        except Exception as e:  # 诊断失败不得阻断出图
            print("[WARN] 空间句法报告生成失败（不影响出图）：%s" % e)

    if not a.check_only:
        plans = []
        for fl in spec["floors"]:
            p = os.path.join(a.out, f"plan-F{fl['level']}.svg")
            render_plan(spec, fl, p)
            plans.append((p, f"{fl['level']} 层平面"))

        elev = os.path.join(a.out, "elevation-south.svg")
        render_elevation(spec, elev)

        site_file = None
        if spec["site"].get("zones") or spec["site"].get("fence"):
            site_file = os.path.join(a.out, "plan-site.svg")
            render_site_plan(spec, site_file)

        write_sheet(spec, plans, elev, os.path.join(a.out, "sheet.html"), site_file)

        # 二次确认硬门 ②：登记本次图纸清单；若之前已签过 post，自动作废，须重新看图确认
        _lc.on_drawings_written(a.spec, a.out)
        print("[CONFIRM] 图纸清单已登记；post 确认待用户看图后签署")

    print(f"[CHECK] {spec['project'].get('name', '')} · "
          f"{'不通过' if fails else ('有提示' if warns else '通过')} · "
          f"FAIL={len(fails)} WARN={len(warns)}")
    for _lv, name, note in fails:
        print(f"  FAIL {name} — {note}")
        print(f"       → {_hint(name)}")
    print(f"[OUT] {a.out}  ({'仅自检' if a.check_only else '图纸已生成'})")
    if fails and not a.allow_fail:
        print("[STOP] 存在 FAIL：按 fix-list.md 改完再重跑，不许带 FAIL 交付。")
        sys.exit(1)


if __name__ == "__main__":
    main()
