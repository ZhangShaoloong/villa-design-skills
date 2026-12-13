#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""农村自建房 给排水方案级示意图生成器（独立旁支，纯标准库）。

用法：
    python plumbing_render.py --spec <项目>/spec.json \
        [--config <项目>/plumbing.json] --out <项目>/out/plumbing-graph

产出（只写独立目录，不进出图票据范围）：
    plumbing-site.svg   场地给排水总平示意（水表 / 化粪池三格式 / 污废雨走向）
    plumbing-F<n>.svg   各层用水点位、立管与管线走向示意
    plumbing-points.json 器具与立管点位清单（mm 坐标，便于复核）
    index.html          汇总预览（浏览器直接打开 / 打印）

输入只读：rural-house-2d 的 spec.json + 本技能可选的 plumbing.json。
不修改 spec、不碰 render.py / layout_confirm.py / pipeline.py。

边界（重要）：
    - 方案级示意，用于早期沟通；不标管径、坡度、管材，不做水力计算。
    - 立管位置、管线走向均为"按房间功能推断的示意"，不是施工定位。
    - 不得用于施工、报建、审图、材料下料。施工须由设备专业出图。

数值与条号出处见 references/plumbing-standards.md。
"""

import argparse
import json
import math
import os
import sys
from xml.sax.saxutils import escape

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
try:
    import plumbing_check as pc
except Exception:                                    # pragma: no cover
    pc = None

FONT = "Microsoft YaHei, PingFang SC, SimSun, sans-serif"
INK = "#1f1f1f"
THIN = "#666660"
MUTED = "#8a8a84"
WALL = "#2c2c2a"
LINE = "#bdb9ae"
BG = "#fcfbf8"
PANEL = "#f5f3ed"

C_WATER = "#1565c0"     # 给水：蓝实线
C_HOT = "#c62828"       # 热水：红点划线
C_SEWER = "#8b5e3c"     # 污水：棕虚线
C_RAIN = "#2e7d32"      # 雨水：绿点线
C_RISER = "#5e35b1"     # 立管：紫

ZONE_FILL = {
    "thresh": "#f8f1dc", "yard": "#fbf6ea", "parking": "#eceff3",
    "garden": "#edf3e5", "septic": "#f4ece6", "well": "#e7f0f5",
    "path": "#f3f2ed", "tree": "#e9f1e2", "annex": "#f1efe8",
}
ZONE_STROKE = {
    "thresh": "#c3ac72", "yard": "#c7b591", "parking": "#98a5b2",
    "garden": "#86a667", "septic": "#a68b74", "well": "#6c93a7",
    "path": "#b0ac9f", "tree": "#6f8f5a", "annex": "#97907f",
}

DISCLAIMER = "方案级示意 · 非施工图 · 不标管径/坡度 · 不得施工或报建"

# 按房间功能推断器具点位：(标签, 相对房间的 x, y 比例, 器具类型)
FIXTURES = {
    "kitchen": [("洗涤盆", 0.68, 0.74, "basin")],
    "toilet": [("坐便器", 0.28, 0.70, "wc"),
               ("洗脸盆", 0.72, 0.70, "basin"),
               ("淋浴地漏", 0.50, 0.22, "drain")],
    "bathroom": [("坐便器", 0.28, 0.70, "wc"),
                 ("洗脸盆", 0.72, 0.70, "basin"),
                 ("淋浴地漏", 0.50, 0.22, "drain")],
    "utility": [("洗衣机", 0.48, 0.52, "washer"),
                ("地漏", 0.80, 0.20, "drain")],
    "balcony": [("洗衣机位", 0.50, 0.50, "washer")],
}
DRAIN_KINDS = {"wc", "basin", "drain", "washer"}
WATER_KINDS = {"wc", "basin", "washer", "heater"}


def fx(v):
    return f"{v:.2f}"


SHORT_LABEL = {"wc": "坐便", "basin": "洗盆", "drain": "地漏",
               "washer": "洗衣机", "heater": "热水"}


def tag(svg, x, y, text, size=9, fill=THIN, anchor="start", op=0.88):
    """带浅白底的文字标注：避免管线压字、字压字。"""
    s = str(text)
    units = sum(1.0 if ord(c) > 127 else 0.56 for c in s)
    w = units * size * 1.02 + 5
    h = size * 1.3
    if anchor == "middle":
        x0 = x - w / 2
    elif anchor == "end":
        x0 = x - w
    else:
        x0 = x
    svg.rect(x0, y - h / 2, w, h, fill="#ffffff", stroke="none", op=op)
    svg.text(x, y, s, size, anchor=anchor, fill=fill)


class Svg:
    """极简 SVG 绘制器（与 rural-house-2d/render.py 接口兼容，另加 poly）。"""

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
            f'stroke-linecap="round" stroke-linejoin="round"{das}/>'
        )

    def poly(self, pts, fill="none", stroke=INK, sw=1, dash=None):
        d = "M" + " L".join(f"{fx(x)} {fx(y)}" for x, y in pts) + " Z"
        self.path(d, stroke, sw, fill=fill, dash=dash)

    def circle(self, cx, cy, r, fill=INK, stroke="none", sw=1, dash=None):
        das = f' stroke-dasharray="{dash}"' if dash else ""
        self.add(
            f'<circle cx="{fx(cx)}" cy="{fx(cy)}" r="{fx(r)}" fill="{fill}" '
            f'stroke="{stroke}" stroke-width="{sw}"{das}/>'
        )

    def ellipse(self, cx, cy, rx, ry, fill="none", stroke=INK, sw=1):
        self.add(
            f'<ellipse cx="{fx(cx)}" cy="{fx(cy)}" rx="{fx(rx)}" ry="{fx(ry)}" '
            f'fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>'
        )

    def text(self, x, y, s, size=12, anchor="start", fill=INK, weight="400", baseline="middle"):
        self.add(
            f'<text x="{fx(x)}" y="{fx(y)}" font-family="{FONT}" font-size="{size}" '
            f'font-weight="{weight}" fill="{fill}" text-anchor="{anchor}" '
            f'dominant-baseline="{baseline}">{escape(str(s))}</text>'
        )

    def render(self, title, desc):
        head = (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="100%" '
            f'viewBox="0 0 {self.w} {self.h}" font-family="{FONT}">'
            f'<title>{escape(title)}</title><desc>{escape(desc)}</desc>'
            f'<rect x="0" y="0" width="{self.w}" height="{self.h}" fill="{BG}"/>'
        )
        return head + "".join(self.parts) + "</svg>"


# ---------------------------------------------------------------------------
# 视图与几何
# ---------------------------------------------------------------------------

def _rooms(floor):
    return [r for r in floor.get("rooms", [])
            if r.get("type") not in ("courtyard", "terrace", "balcony_open", "void")]


def _room_bbox(floor):
    rs = _rooms(floor)
    if not rs:
        return None
    x1 = min(r["x"] for r in rs)
    y1 = min(r["y"] for r in rs)
    x2 = max(r["x"] + r.get("w", 0) for r in rs)
    y2 = max(r["y"] + r.get("d", 0) for r in rs)
    return {"x": x1, "y": y1, "w": x2 - x1, "d": y2 - y1,
            "x2": x2, "y2": y2}


def _floor_view(floor):
    """按建筑轮廓放大，图区 x=50..810, y=96..716。"""
    bb = _room_bbox(floor)
    if not bb:
        return (lambda v: v), (lambda v: v), 1.0, None
    s = min(760 / bb["w"], 620 / bb["d"]) * 0.95
    ox = 50 + (760 - bb["w"] * s) / 2
    oy = 96 + (620 - bb["d"] * s) / 2

    def X(x):
        return ox + (x - bb["x"]) * s

    def Y(y):
        return oy + (bb["y2"] - y) * s

    return X, Y, s, bb


def _site_view(spec):
    site = spec.get("site", {})
    SW, SD = site.get("width", 16000), site.get("depth", 22000)
    s = min(760 / SW, 620 / SD) * 0.95
    ox = 50 + (760 - SW * s) / 2
    oy = 96 + (620 - SD * s) / 2

    def X(x):
        return ox + x * s

    def Y(y):
        return oy + (SD - y) * s

    return X, Y, s, SW, SD


def _ortho(svg, pts, color, dash=None, sw=1.8, arrow=True):
    """正交折线；pts 为屏幕坐标序列。"""
    if len(pts) < 2:
        return
    d = "M" + " L".join(f"{fx(x)} {fx(y)}" for x, y in pts)
    svg.path(d, color, sw, dash=dash)
    if arrow:
        (x1, y1), (x2, y2) = pts[-2], pts[-1]
        ang = math.atan2(y2 - y1, x2 - x1)
        L = 7
        for delta in (2.6, -2.6):
            svg.line(x2, y2, x2 - L * math.cos(ang + delta),
                     y2 - L * math.sin(ang + delta), color, 1.6)


def _arrow_only(svg, x, y, angle, color):
    L = 8
    for delta in (2.7, -2.7):
        svg.line(x, y, x - L * math.cos(angle + delta),
                 y - L * math.sin(angle + delta), color, 1.6)


# ---------------------------------------------------------------------------
# 器具符号
# ---------------------------------------------------------------------------

def sym_wc(svg, x, y):
    svg.rect(x - 7, y - 9, 14, 5, fill="#ffffff", stroke=THIN, sw=1)
    svg.ellipse(x, y + 2, 6.5, 8, fill="#ffffff", stroke=THIN, sw=1)
    svg.ellipse(x, y + 2, 3.6, 4.5, fill="none", stroke=THIN, sw=0.7)


def sym_basin(svg, x, y):
    svg.rect(x - 8, y - 6, 16, 12, rx=4, fill="#ffffff", stroke=THIN, sw=1)
    svg.circle(x, y, 2.4, fill="none", stroke=THIN, sw=0.8)
    svg.line(x, y - 10, x, y - 6, THIN, 1)
    svg.line(x - 3, y - 10, x + 3, y - 10, THIN, 1)


def sym_drain(svg, x, y):
    svg.circle(x, y, 7, fill="#ffffff", stroke=THIN, sw=1.1)
    svg.line(x - 4, y - 4, x + 4, y + 4, THIN, 0.9)
    svg.line(x + 4, y - 4, x - 4, y + 4, THIN, 0.9)


def sym_washer(svg, x, y):
    svg.rect(x - 9, y - 9, 18, 18, rx=2, fill="#ffffff", stroke=THIN, sw=1)
    svg.circle(x, y + 1, 5.4, fill="none", stroke=THIN, sw=1)
    svg.line(x - 6, y - 6, x + 6, y - 6, THIN, 0.9)


def sym_heater(svg, x, y):
    svg.rect(x - 9, y - 11, 18, 22, rx=5, fill="#fff5f2", stroke=C_HOT, sw=1.2)
    svg.path(f"M{fx(x - 3)} {fx(y + 5)} L{fx(x)} {fx(y - 3)} L{fx(x + 3)} {fx(y + 5)} "
             f"L{fx(x)} {fx(y + 9)} Z", fill="none", stroke=C_HOT, sw=1)


def sym_riser(svg, x, y, label, color=C_RISER):
    svg.circle(x, y, 9, fill="#ffffff", stroke=color, sw=2)
    svg.circle(x, y, 3.2, fill=color)
    tag(svg, x + 13, y - 8, label, 10, fill=color)


def sym_meter(svg, x, y):
    svg.circle(x, y, 11, fill="#ffffff", stroke=C_WATER, sw=2)
    svg.text(x, y, "表", 11, anchor="middle", fill=C_WATER, weight="600")
    svg.text(x + 15, y - 6, "水表井", 9, fill=C_WATER)


def sym_manhole(svg, x, y, label="井"):
    svg.circle(x, y, 8, fill="#ffffff", stroke=C_SEWER, sw=1.5)
    svg.text(x, y, label, 9, anchor="middle", fill=C_SEWER)


def draw_fixture(svg, kind, x, y):
    if kind == "wc":
        sym_wc(svg, x, y)
    elif kind == "basin":
        sym_basin(svg, x, y)
    elif kind == "drain":
        sym_drain(svg, x, y)
    elif kind == "washer":
        sym_washer(svg, x, y)
    elif kind == "heater":
        sym_heater(svg, x, y)


# ---------------------------------------------------------------------------
# 推断点位与立管
# ---------------------------------------------------------------------------

def _corner_in_room(r, bb):
    """取房间四角中离建筑外轮廓最近的一角，作为立管示意位。"""
    inset = 220
    cands = [(r["x"] + inset, r["y"] + inset),
             (r["x"] + r["w"] - inset, r["y"] + inset),
             (r["x"] + inset, r["y"] + r["d"] - inset),
             (r["x"] + r["w"] - inset, r["y"] + r["d"] - inset)]
    if not bb:
        return cands[0]

    def edge_dist(p):
        return min(p[0] - bb["x"], bb["x2"] - p[0],
                   p[1] - bb["y"], bb["y2"] - p[1])

    return min(cands, key=edge_dist)


def infer_points(spec, cfg):
    """返回 {fixtures, risers, points}；坐标为 mm。"""
    fixtures, risers, points = [], [], []
    hot = cfg.get("hot_water")
    gh = cfg.get("gas_heater_location")

    for fi, floor in enumerate(spec.get("floors", [])):
        level = floor.get("level", fi + 1)
        tag = f"{level}F"
        bb = _room_bbox(floor)
        rooms = _rooms(floor)

        # 立管：给水总立管取门厅，排水立管取厨房与卫生间
        entry = next((r for r in rooms if r.get("type") in ("entry", "foyer")), None)
        kitchen = next((r for r in rooms if r.get("type") == "kitchen"), None)
        toilets = [r for r in rooms if r.get("type") in ("toilet", "bathroom")]

        if entry:
            x, y = _corner_in_room(entry, bb)
            risers.append({"floor": fi, "level": tag, "name": f"JL-1({tag})",
                           "kind": "water", "room": entry.get("name", "门厅"),
                           "x": x, "y": y})
            points.append({"floor": tag, "room": entry.get("name", "门厅"),
                           "label": "给水总立管 JL-1", "kind": "riser",
                           "x_mm": x, "y_mm": y})
        if kitchen:
            x, y = _corner_in_room(kitchen, bb)
            risers.append({"floor": fi, "level": tag, "name": f"PL-1({tag})",
                           "kind": "sewer", "room": kitchen.get("name", "厨房"),
                           "x": x, "y": y})
            points.append({"floor": tag, "room": kitchen.get("name", "厨房"),
                           "label": "厨房排水立管 PL-1", "kind": "riser",
                           "x_mm": x, "y_mm": y})
        for i, t in enumerate(toilets, 1):
            x, y = _corner_in_room(t, bb)
            num = i + 1
            risers.append({"floor": fi, "level": tag, "name": f"PL-{num}({tag})",
                           "kind": "sewer", "room": t.get("name", "卫生间"),
                           "x": x, "y": y})
            points.append({"floor": tag, "room": t.get("name", "卫生间"),
                           "label": f"卫生间排水立管 PL-{num}", "kind": "riser",
                           "x_mm": x, "y_mm": y})

        # 器具
        for r in rooms:
            fs = FIXTURES.get(r.get("type"), [])
            for label, ax, ay, kind in fs:
                x = r["x"] + r["w"] * ax
                y = r["y"] + r["d"] * ay
                fixtures.append({"floor": fi, "level": tag, "room": r.get("name", ""),
                                 "label": label, "kind": kind,
                                 "x": x, "y": y})
                points.append({"floor": tag, "room": r.get("name", ""), "label": label,
                               "kind": kind, "x_mm": round(x, 1), "y_mm": round(y, 1)})

        # 热水预留点：优先阳台/洗衣间/厨房
        if hot in ("reserved", "central", "local"):
            host = (next((r for r in rooms if r.get("type") == "balcony"), None)
                    or next((r for r in rooms if r.get("type") == "utility"), None)
                    or kitchen)
            if host:
                x = host["x"] + host["w"] * 0.18
                y = host["y"] + host["d"] * 0.72
                note = f"热水预留（配置：{hot}" + (f" / {gh}" if gh else "") + "）"
                fixtures.append({"floor": fi, "level": tag, "room": host.get("name", ""),
                                 "label": note, "kind": "heater", "x": x, "y": y})
                points.append({"floor": tag, "room": host.get("name", ""), "label": note,
                               "kind": "heater", "x_mm": round(x, 1), "y_mm": round(y, 1)})

    return {"fixtures": fixtures, "risers": risers, "points": points}


def _findings(spec, cfg):
    if pc is None:
        return []
    try:
        ch = pc.Checks()
        pc.check_site(spec, cfg, ch, False)
        pc.check_points(spec, cfg, ch, False)
        return [x for x in ch.items if x["level"] in ("FAIL", "WARN")]
    except Exception:
        return []


# ---------------------------------------------------------------------------
# 图面组件
# ---------------------------------------------------------------------------

def _frame(svg, title, sub, project):
    svg.rect(14, 14, 1172, 872, stroke=INK, sw=1.4)
    svg.text(38, 44, title, 19, fill=INK, weight="600")
    svg.text(38, 68, sub, 11, fill=THIN)
    svg.text(1162, 44, project, 12, anchor="end", fill=THIN)
    svg.line(38, 82, 1162, 82, LINE, 1)


def _panel(svg, x, y, w, h, title, lines, color=INK):
    svg.rect(x, y, w, h, fill=PANEL, stroke=LINE, sw=1)
    svg.text(x + 12, y + 20, title, 12, fill=color, weight="600")
    svg.line(x + 12, y + 32, x + w - 12, y + 32, LINE, 0.8)
    yy = y + 50
    for ln in lines:
        if isinstance(ln, tuple):
            text, col = ln
        else:
            text, col = ln, THIN
        svg.text(x + 12, yy, text, 10, fill=col)
        yy += 17
    return yy


def _legend_lines(svg, x, y):
    items = [(C_WATER, "给水干管 / 支管（走向示意）"),
             (C_HOT, "热水或预留（dash-dot）"),
             (C_SEWER, "污废水 → 立管 → 化粪池"),
             (C_RAIN, "屋面雨水 → 散水 → 排放口"),
             (C_RISER, "立管示意位（非施工定位）")]
    for i, (col, label) in enumerate(items):
        yy = y + i * 22
        dash = {C_HOT: "7 3 2 3", C_SEWER: "7 4", C_RAIN: "2 4"}.get(col)
        svg.line(x, yy, x + 34, yy, col, 2, dash=dash)
        svg.text(x + 42, yy, label, 10, fill=THIN)


def _disclaimer(svg, x, y, w):
    svg.rect(x, y, w, 44, fill="#fff4f2", stroke="#e0a9a0", sw=1)
    svg.text(x + 10, y + 15, "边界声明", 10, fill="#a23528", weight="600")
    svg.text(x + 10, y + 31, DISCLAIMER, 9.5, fill="#a23528")
    svg.text(x + 10, y + 41, "管径 / 坡度 / 管材 / 检查井做法由设备专业施工图确定",
             8.5, fill="#a23528")


def _plan_base(svg, floor, X, Y, s):
    bb = _room_bbox(floor)
    for r in _rooms(floor):
        x, y, w, d = X(r["x"]), Y(r["y"] + r.get("d", 0)), r["w"] * s, r["d"] * s
        svg.rect(x, y, w, d, fill="#f7f5ef", stroke=LINE, sw=0.9)
    # 墙线（若有）
    for wll in floor.get("walls", []):
        t = wll.get("t", 240)
        tpx = max(t * s, 2.2)
        if wll["y1"] == wll["y2"]:
            svg.rect(X(min(wll["x1"], wll["x2"])), Y(wll["y1"] + t / 2),
                     abs(wll["x2"] - wll["x1"]) * s, tpx, fill=WALL, stroke="none")
        else:
            svg.rect(X(wll["x1"] - t / 2), Y(max(wll["y1"], wll["y2"])),
                     tpx, abs(wll["y2"] - wll["y1"]) * s, fill=WALL, stroke="none")
    if bb:
        svg.text(50, 732, f"建筑轮廓 {bb['w']/1000:.2f} × {bb['d']/1000:.2f} m"
                 f"　·　本图按建筑轮廓放大，与总平面比例不同", 10, fill=MUTED)


def _plan_labels(svg, floor, X, Y, s):
    """房间名最后画（压在管线之上），带白底避免被管线切字。"""
    for r in _rooms(floor):
        w = r.get("w", 0) * s
        if w < 42:
            continue
        cx = X(r["x"] + r["w"] / 2)
        cy = Y(r["y"] + r["d"] / 2) - 4
        tag(svg, cx, cy, r.get("name", ""), 10, fill="#4a4a46", anchor="middle")


def draw_floor(spec, cfg, floor, fi, inferred, findings, out_path):
    level = floor.get("level", fi + 1)
    project = (spec.get("project") or {}).get("name", "未命名项目")
    svg = Svg(1200, 900)
    _frame(svg, f"{level}F 给排水点位与走向示意",
           "按房间功能推断 · 方案沟通用 · 立管与线路均非施工定位", project)
    X, Y, s, bb = _floor_view(floor)
    _plan_base(svg, floor, X, Y, s)

    fx_ = [f for f in inferred["fixtures"] if f["floor"] == fi]
    rx_ = [r for r in inferred["risers"] if r["floor"] == fi]

    water_riser = next((r for r in rx_ if r["kind"] == "water"), None)
    sewer_risers = [r for r in rx_ if r["kind"] == "sewer"]
    heater = next((f for f in fx_ if f["kind"] == "heater"), None)

    # 给水管：总立管 → 各用水器具
    if water_riser:
        jx, jy = X(water_riser["x"]), Y(water_riser["y"])
        for f in fx_:
            if f["kind"] not in WATER_KINDS:
                continue
            px, py = X(f["x"]), Y(f["y"])
            _ortho(svg, [(jx, jy), (jx, py), (px, py)], C_WATER, sw=1.5, arrow=True)

    # 热水：预留点 → 洗涤盆 / 洗脸盆
    if heater:
        hx, hy = X(heater["x"]), Y(heater["y"])
        for f in fx_:
            if f["kind"] != "basin":
                continue
            px, py = X(f["x"]), Y(f["y"])
            _ortho(svg, [(hx, hy), (hx, py), (px, py)], C_HOT,
                   dash="7 3 2 3", sw=1.3, arrow=True)

    # 排水：器具 → 最近排水立管
    sewer_pts = [(X(r["x"]), Y(r["y"]), r) for r in sewer_risers]
    for f in fx_:
        if f["kind"] not in DRAIN_KINDS or not sewer_pts:
            continue
        px, py = X(f["x"]), Y(f["y"])
        rx, ry, _ = min(sewer_pts, key=lambda t: math.hypot(t[0] - px, t[1] - py))
        _ortho(svg, [(px, py), (px, ry), (rx, ry)], C_SEWER,
               dash="7 4", sw=1.6, arrow=True)

    # 房间名在管线之上；器具符号与立管最后画
    _plan_labels(svg, floor, X, Y, s)
    for f in fx_:
        draw_fixture(svg, f["kind"], X(f["x"]), Y(f["y"]))
        tag(svg, X(f["x"]) + 12, Y(f["y"]) + 11,
            SHORT_LABEL.get(f["kind"], f["label"]), 9, fill=THIN)
    for r in rx_:
        sym_riser(svg, X(r["x"]), Y(r["y"]), r["name"])

    svg.text(58, 756, "蓝=给水　红=热水/预留　棕=排水　紫=立管（均为示意走向，非施工定位）",
             10, fill=THIN)

    # 右侧面板
    px, pw = 836, 330
    _panel(svg, px, 96, pw, 176, "图例 · 管路性质", [])
    _legend_lines(svg, px + 14, 142)
    _panel(svg, px, 284, pw, 150, "器具符号", [])
    sym_wc(svg, px + 30, 332)
    svg.text(px + 52, 332, "坐便器", 10, fill=THIN)
    sym_basin(svg, px + 130, 332)
    svg.text(px + 152, 332, "洗涤盆/洗脸盆", 10, fill=THIN)
    sym_drain(svg, px + 30, 372)
    svg.text(px + 52, 372, "地漏", 10, fill=THIN)
    sym_washer(svg, px + 130, 372)
    svg.text(px + 152, 372, "洗衣机位", 10, fill=THIN)
    sym_riser(svg, px + 30, 410, "JL-1", C_RISER)
    svg.text(px + 92, 410, "立管示意位", 10, fill=THIN)

    warn_lines = []
    for it in findings[:5]:
        warn_lines.append((f"{it['level']} {it['title']}",
                           "#a23528" if it["level"] == "FAIL" else "#8a5a12"))
    if not warn_lines:
        warn_lines = [("本层无场地/点位级 WARN", "#2e7d32")]
    _panel(svg, px, 446, pw, 170, "校核提示（来自 plumbing_check）", warn_lines)
    svg.text(px + 12, 628, "完整结论见 plumbing-report.md", 9, fill=MUTED)
    _disclaimer(svg, px, 660, pw)

    with open(out_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(svg.render(f"{project} {level}F 给排水示意", DISCLAIMER))
    return out_path


def _septic(svg, z, X, Y, s, cfg):
    x1, y1, x2, y2 = z["x"], z["y"], z["x"] + z["w"], z["y"] + z["d"]
    sx, sy, sw, sh = X(x1), Y(y2), (x2 - x1) * s, (y2 - y1) * s
    svg.rect(sx, sy, sw, sh, fill="#f4ece6", stroke=C_SEWER, sw=1.6)
    # 三格式容积比 2:1:3（示意）
    ratio = [2, 1, 3]
    acc = 0
    for i, part in enumerate(ratio):
        wx = sw * acc / sum(ratio)
        ww = sw * part / sum(ratio)
        svg.rect(sx + wx, sy, ww, sh, fill="none", stroke=C_SEWER, sw=0.8)
        svg.text(sx + wx + ww / 2, sy + sh / 2, f"{i+1}#", 9,
                 anchor="middle", fill=C_SEWER)
        acc += part
    # 通气管与清掏口
    svg.line(sx + sw * 0.1, sy, sx + sw * 0.1, sy - 16, C_SEWER, 1.2)
    svg.path(f"M{fx(sx + sw*0.1 - 5)} {fx(sy - 16)} L{fx(sx + sw*0.1)} {fx(sy - 24)} "
             f"L{fx(sx + sw*0.1 + 5)} {fx(sy - 16)}", fill="none", stroke=C_SEWER, sw=1.2)
    svg.text(sx + sw * 0.1 + 8, sy - 20, "通气", 8.5, fill=C_SEWER)
    for f in (0.3, 0.6, 0.88):
        svg.circle(sx + sw * f, sy + sh / 2, 2.6, fill="#ffffff", stroke=C_SEWER, sw=0.9)
    vol = (cfg.get("septic") or {}).get("volume_m3")
    tag(svg, sx + sw / 2, sy - 40,
        f"三格式化粪池 {vol if vol is not None else '容积待定'} m³",
        9.5, fill=C_SEWER, anchor="middle")
    tag(svg, sx + sw / 2, sy - 25, "通气 + 清掏口须可开启", 8.5,
        fill=MUTED, anchor="middle")


def _exit_point(bb, target_cx, target_cy):
    cx = bb["x"] + bb["w"] / 2
    cy = bb["y"] + bb["d"] / 2
    if abs(target_cx - cx) / max(bb["w"] / 2, 1) > abs(target_cy - cy) / max(bb["d"] / 2, 1):
        return (bb["x2"] + 600 if target_cx > cx else bb["x"] - 600, cy)
    return (cx, bb["y2"] + 600 if target_cy > cy else bb["y"] - 600)


def draw_site(spec, cfg, inferred, findings, out_path):
    project = (spec.get("project") or {}).get("name", "未命名项目")
    site = spec.get("site", {})
    svg = Svg(1200, 900)
    _frame(svg, "场地给排水总平示意",
           "给水 / 污废水 / 雨水三路走向 · 化粪池与水源防护 · 方案沟通用", project)
    X, Y, s, SW, SD = _site_view(spec)
    zone_labels = []

    # 宅基地与分区
    svg.rect(X(0), Y(SD), SW * s, SD * s, fill="none", stroke=MUTED, sw=1, dash="8 6")
    svg.text(X(SW) + 5, Y(SD) + 10, "宅基地红线", 9, fill=MUTED)
    for z in site.get("zones", []) or []:
        t = z.get("type", "yard")
        fill = ZONE_FILL.get(t, "#f5f3ed")
        stroke = ZONE_STROKE.get(t, LINE)
        if t == "septic":
            continue
        svg.rect(X(z["x"]), Y(z["y"] + z["d"]), z["w"] * s, z["d"] * s,
                 fill=fill, stroke=stroke, sw=0.9)
        if z["w"] * s > 54:
            zone_labels.append((X(z["x"] + z["w"] / 2),
                                Y(z["y"] + z["d"] / 2), z.get("name", "")))

    # 建筑轮廓
    bb = _room_bbox(spec.get("floors", [{}])[0]) if spec.get("floors") else None
    if bb:
        svg.rect(X(bb["x"]), Y(bb["y2"]), bb["w"] * s, bb["d"] * s,
                 fill="#e8e5dc", stroke=WALL, sw=1.6)
        svg.text(X(bb["x"] + bb["w"] / 2), Y(bb["y"] + bb["d"] / 2),
                 "建筑投影", 12, anchor="middle", fill=THIN)
    for a in (site.get("annex") if isinstance(site.get("annex"), list)
              else [site.get("annex")] if site.get("annex") else []):
        svg.rect(X(a["x"]), Y(a["y"] + a["d"]), a["w"] * s, a["d"] * s,
                 fill=ZONE_FILL["annex"], stroke=ZONE_STROKE["annex"], sw=1)
        svg.text(X(a["x"] + a["w"] / 2), Y(a["y"] + a["d"] / 2),
                 a.get("name", "配房"), 9, anchor="middle", fill=THIN)

    septics = [z for z in site.get("zones", []) or [] if z.get("type") == "septic"]
    wells = [z for z in site.get("zones", []) or [] if z.get("type") == "well"]

    # 水表井：优先院门附近
    gate = (site.get("fence") or {}).get("gate") or {}
    if gate.get("side") == "s" and gate.get("x") is not None:
        mx, my = gate["x"] + gate.get("w", 3000) / 2 + 600, 1200
    else:
        mx, my = SW * 0.25, SD * 0.12
    sym_meter(svg, X(mx), Y(my))

    # 入户点：主入口门或建筑南边中点
    main_door = None
    for f in spec.get("floors", []):
        for d in f.get("doors", []):
            if d.get("kind") == "main":
                main_door = d
                break
        if main_door:
            break
    if main_door:
        hx, hy = main_door["x"], main_door["y"]
    elif bb:
        hx, hy = bb["x"] + bb["w"] / 2, bb["y"]
    else:
        hx, hy = SW / 2, SD / 2
    _ortho(svg, [(X(mx), Y(my)), (X(mx), Y(hy)), (X(hx), Y(hy))],
           C_WATER, sw=2.1, arrow=True)
    tag(svg, X(mx) + 16, Y(my) + 26, "市政/入户给水", 9.5, fill=C_WATER)
    tag(svg, X(hx) + 10, Y(hy) - 14, "入户 → 见各层图", 9, fill=C_WATER)

    # 污水：室内排水立管 → 室外 → 化粪池
    if septics and bb:
        sp = septics[0]
        scx, scy = sp["x"] + sp["w"] / 2, sp["y"] + sp["d"] / 2
        ex, ey = _exit_point(bb, scx, scy)
        sewer_risers = [r for r in inferred["risers"] if r["kind"] == "sewer"]
        if sewer_risers:
            r = sewer_risers[0]
            pts = [(X(r["x"]), Y(r["y"])), (X(ex), Y(r["y"])),
                   (X(ex), Y(ey)), (X(scx), Y(ey)), (X(scx), Y(scy))]
            _ortho(svg, pts, C_SEWER, dash="7 4", sw=2.1, arrow=True)
            sym_manhole(svg, X(ex), Y(ey))
            tag(svg, X(ex) + 14, Y(ey) + 12, "检查井", 9, fill=C_SEWER)
            tag(svg, X(ex) + 14, Y(ey) + 28, "污水干管 → 化粪池", 9, fill=C_SEWER)
        _septic(svg, sp, X, Y, s, cfg)
        tag(svg, X(scx) + sp["w"] * s / 2, Y(scy) + 34, "按当地要求接驳/清掏", 8.5, fill=MUTED)

    # 水井防护提示
    for wl in wells:
        svg.rect(X(wl["x"]), Y(wl["y"] + wl["d"]), wl["w"] * s, wl["d"] * s,
                 fill=ZONE_FILL["well"], stroke=ZONE_STROKE["well"], sw=1.5)
        svg.text(X(wl["x"] + wl["w"] / 2), Y(wl["y"] + wl["d"] / 2),
                 "水井", 10, anchor="middle", fill=C_WATER)
        svg.circle(X(wl["x"] + wl["w"] / 2), Y(wl["y"] + wl["d"] / 2),
                   10 * s / 0.03 if s > 0 else 10, fill="none",
                   stroke=C_WATER, sw=0.7, dash="3 3")

    # 雨水：屋面四角 → 散水 → 南侧排放口
    if bb:
        off = 700
        corners = [(bb["x"] - off, bb["y2"] + off), (bb["x2"] + off, bb["y2"] + off),
                   (bb["x2"] + off, bb["y"] - off), (bb["x"] - off, bb["y"] - off)]
        road_side = (site.get("road") or {}).get("side", "s")
        if road_side == "s":
            out_x, out_y = hx, 0
        elif road_side == "n":
            out_x, out_y = hx, SD
        elif road_side == "e":
            out_x, out_y = SW, hy
        else:
            out_x, out_y = 0, hy
        for cx, cy in corners:
            _ortho(svg, [(X(cx), Y(cy)), (X(cx), Y(hy)), (X(out_x), Y(hy)),
                          (X(out_x), Y(out_y))], C_RAIN, dash="2 4", sw=1.2, arrow=False)
            svg.circle(X(cx), Y(cy), 3, fill=C_RAIN)
        tag(svg, X(out_x) + 12, Y(out_y) - 10, "雨水排放口（雨污分流）", 9, fill=C_RAIN)
        tag(svg, X(bb["x"]) + 8, Y(bb["y2"]) - 14, "屋面落水 → 散水雨水口", 9, fill=C_RAIN)

    # 分区名最后画（压在管线上方，带白底）
    for lx, ly, txt in zone_labels:
        tag(svg, lx, ly, txt, 9, fill=THIN, anchor="middle")

    # 右侧面板
    px, pw = 836, 330
    _panel(svg, px, 96, pw, 176, "图例 · 三路走向", [])
    _legend_lines(svg, px + 14, 142)
    _panel(svg, px, 284, pw, 176, "场地要点", [
        ("雨污必须分流：污水经化粪池，雨水直排", THIN),
        ("化粪池宜高出地面 ≥100 mm，留清掏口与通气", THIN),
        ("自备井与化粪池 / 污染源按当地防护间距核实", THIN),
        ("室内地面低于室外井盖时须压力排水 + 防倒灌", THIN),
    ])
    warn_lines = [(f"{it['level']} {it['title']}",
                   "#a23528" if it["level"] == "FAIL" else "#8a5a12")
                  for it in findings[:5]]
    if not warn_lines:
        warn_lines = [("场地与点位校核无 WARN", "#2e7d32")]
    _panel(svg, px, 472, pw, 144, "校核提示", warn_lines)
    _disclaimer(svg, px, 660, pw)
    svg.text(58, 756, "场地坐标单位 mm · 管线为走向示意，不代表管径、坡度或管材",
             10, fill=THIN)

    with open(out_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(svg.render(f"{project} 场地给排水示意", DISCLAIMER))
    return out_path


def write_index(spec, out_dir, names, counts):
    project = (spec.get("project") or {}).get("name", "未命名项目")
    cards = "\n".join(
        f'<section class="card"><h2>{escape(label)}</h2>'
        f'<img src="{escape(name)}" alt="{escape(label)}"></section>'
        for label, name in names)
    html = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>{escape(project)} · 给排水方案示意</title>
<style>
body{{font-family:"Microsoft YaHei","PingFang SC",sans-serif;background:#f2f1ed;color:#222;margin:0;padding:24px}}
header,section.card{{max-width:1240px;margin:0 auto 20px;background:#fff;border:1px solid #dcd9d0;border-radius:4px;padding:18px 22px}}
h1{{font-size:20px;margin:0 0 6px}} h2{{font-size:15px;margin:0 0 12px;color:#444}}
.meta{{color:#777;font-size:12px;line-height:1.8}}
.warn{{background:#fff4f2;border:1px solid #e0a9a0;color:#a23528;padding:10px 12px;font-size:12px;margin-top:12px}}
img{{width:100%;height:auto;display:block;border:1px solid #ece9e2}}
</style></head><body>
<header><h1>{escape(project)} · 给排水方案级示意</h1>
<div class="meta">来源：<code>spec.json</code> + <code>plumbing.json</code>（若提供） ·
校核结论：FAIL {counts.get('FAIL',0)} / WARN {counts.get('WARN',0)} /
TIP {counts.get('TIP',0)} / PASS {counts.get('PASS',0)}<br>
生成图件：{len(names)} 张 · 配套报告 <code>plumbing-report.md</code></div>
<div class="warn">{escape(DISCLAIMER)}。立管位置与管线走向均按房间功能推断，仅供方案沟通；
施工须由设备专业按现行规范出图。</div></header>
{cards}
</body></html>
"""
    path = os.path.join(out_dir, "index.html")
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(html)
    return path


def main(argv=None):
    ap = argparse.ArgumentParser(description="农村自建房给排水方案级示意图")
    ap.add_argument("--spec", required=True, help="rural-house-2d 的 spec.json")
    ap.add_argument("--config", help="可选 plumbing.json（人工确认快照）")
    ap.add_argument("--out", required=True, help="独立输出目录（勿用现有出图目录）")
    a = ap.parse_args(argv)

    try:
        spec = json.load(open(a.spec, encoding="utf-8"))
    except Exception as e:
        print("[PLUMB-GRAPH] 无法读取 spec.json：%s" % e, file=sys.stderr)
        return 2
    cfg = {}
    if a.config:
        try:
            cfg = json.load(open(a.config, encoding="utf-8"))
        except Exception as e:
            print("[PLUMB-GRAPH] 无法读取 plumbing.json：%s" % e, file=sys.stderr)
            return 2

    os.makedirs(a.out, exist_ok=True)
    inferred = infer_points(spec, cfg)
    findings = _findings(spec, cfg)
    counts = {lv: (sum(1 for x in findings if x["level"] == lv)) for lv in ("FAIL", "WARN")}
    if pc is not None:
        try:
            ch = pc.Checks()
            pc.check_site(spec, cfg, ch, False)
            pc.check_points(spec, cfg, ch, False)
            counts = {lv: ch.count(lv) for lv in pc.LEVELS}
        except Exception:
            pass

    names = []
    p = os.path.join(a.out, "plumbing-site.svg")
    draw_site(spec, cfg, inferred, findings, p)
    names.append(("场地给排水总平示意", "plumbing-site.svg"))
    for fi, floor in enumerate(spec.get("floors", [])):
        level = floor.get("level", fi + 1)
        name = f"plumbing-F{level}.svg"
        draw_floor(spec, cfg, floor, fi, inferred, findings, os.path.join(a.out, name))
        names.append((f"{level}F 点位与走向示意", name))

    with open(os.path.join(a.out, "plumbing-points.json"), "w",
              encoding="utf-8", newline="\n") as fh:
        json.dump({"project": (spec.get("project") or {}).get("name", ""),
                   "disclaimer": DISCLAIMER,
                   "note": "坐标为 mm，来自 spec.json；立管/线路为示意推断，非施工定位",
                   "points": inferred["points"]}, fh, ensure_ascii=False, indent=2)

    write_index(spec, a.out, names, counts)
    print("[PLUMB-GRAPH] %s · %d 张图 · 点位 %d 个 · FAIL=%d WARN=%d" %
          ((spec.get("project") or {}).get("name", "未命名项目"), len(names),
           len(inferred["points"]), counts.get("FAIL", 0), counts.get("WARN", 0)))
    print("written", a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
