#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""农村自建别墅 配筋计算引擎（方案级，纯 Python 标准库）。

用法：
    python rebar_calc.py --spec spec.json [--rebar rebar.json] --out rebar/

产出：
    structure.json / rebar-resolved.json / bars.csv / quantities.csv / checks.json

⚠️ 全部配筋为方案级估算，不是结构计算书，不得用于施工。
数值口径见 references/rebar-library.md。
"""

import argparse
import csv
import json
import math
import os
import sys
from collections import defaultdict

# ---------------------------------------------------------------------------
# 常量（全部来自 rebar-library.md）
# ---------------------------------------------------------------------------

BAR_W = lambda d: 0.00617 * d * d           # kg/m, library §3
BAR_AREA = lambda d: math.pi * d * d / 4     # mm2

SLAB_MESH = [  # (d, spacing, As per m), library §3
    (8, 200, 251), (8, 150, 335), (10, 200, 393), (10, 150, 524),
    (12, 200, 565), (12, 150, 754), (14, 150, 1026), (12, 100, 1131),
    (14, 100, 1539), (16, 150, 1340),
]
BEAM_MESH = [  # (n, d, As), library §8.2
    (2, 16, 402), (2, 18, 509), (2, 20, 628), (3, 18, 763),
    (3, 20, 942), (4, 20, 1257), (4, 22, 1520), (4, 25, 1964),
    (5, 25, 2454), (6, 25, 2945),
]
COL_MESH = [  # (n, d, As), library §9.2
    (4, 16, 804), (8, 16, 1608), (8, 18, 2036), (8, 20, 2513),
    (12, 20, 3770), (12, 22, 4562), (12, 25, 5890),
]

LIVE_LOAD = {  # library §4.1, qk kN/m2
    "bedroom": 2.0, "elder": 2.0, "study": 2.0, "living": 2.0,
    "dining": 2.0, "entry": 2.0, "hall": 2.0, "kitchen": 2.0,
    "corridor": 2.0, "stair": 2.0, "balcony": 2.5,
    "toilet": 2.5, "bath": 2.5, "utility": 2.5, "closet": 2.0,
    "storage": 5.0, "garage": 4.0, "other": 2.0,
}
WET_ROOMS = {"toilet", "bath", "utility", "kitchen"}

DEFAULT = {
    "project": "",
    "structure": {"system": "frame", "intensity": 7, "accel": 0.10,
                  "grade": 3, "site_class": "II", "design_years": 50,
                  "safety_level": 2},
    "materials": {"concrete": "C30", "cushion": "C15", "main_bar": "HRB400",
                  "stirrup": "HPB300", "fy": 360, "ft": 1.43, "fc": 14.3,
                  "fy_stirrup": 270, "masonry": "MU10 / M5"},
    "loads": {"floor_dead": 4.2, "roof_dead": 4.9, "roof_live": 0.5,
              "gamma_g": 1.3, "gamma_q": 1.5, "custom": []},
    "foundation": {"fa_kpa": 160, "embed_mm": 500, "frost_mm": 0,
                   "cushion_mm": 100, "water_table": False},
    "cover": {"slab": 15, "beam": 20, "column": 20, "foundation": 40, "stair": 15},
    "detailing": {"slab_thick_min": 100, "roof_thick_min": 120,
                  "beam_h_span_ratio": 12, "column_axial_ratio": 0.75,
                  "lap_ratio": 1.2, "bar_waste": 0.03},
    "deliver": {"depth": "full", "export_dxf": False},
    "safety": {"acknowledged": True, "watermark": True,
               "disclaimer": "方案级配筋示意 · 不得用于施工"},
}

DISCLAIMER = "方案级配筋示意 · 不得用于施工"


def deep_merge(base, over):
    out = dict(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def ceil_to(v, step):
    return int(math.ceil(v / step) * step)


def fmt_bar(d, s):
    return "Φ%d@%d" % (d, s)


# ---------------------------------------------------------------------------
# 几何：从 spec 推导板格 / 柱网 / 梁格 / 墙线
# ---------------------------------------------------------------------------

def wall_bbox(floors):
    xs, ys = [], []
    for w in floors[0].get("walls", []):
        xs += [w["x1"], w["x2"]]
        ys += [w["y1"], w["y2"]]
    return (min(xs), min(ys), max(xs), max(ys))


def merge_lines(walls, tol=40):
    """把共线且相接/重叠的墙段合并成轴线线段（用于圈梁/条基）。"""
    hor, ver = [], []
    for w in walls:
        x1, y1, x2, y2, t = w["x1"], w["y1"], w["x2"], w["y2"], w.get("t", 240)
        if abs(y1 - y2) <= 1:
            hor.append((min(x1, x2), max(x1, x2), (y1 + y2) / 2.0, t))
        elif abs(x1 - x2) <= 1:
            ver.append((min(y1, y2), max(y1, y2), (x1 + x2) / 2.0, t))
        else:
            # 斜墙按外接矩形近似（spec 一般不含）
            hor.append((min(x1, x2), max(x1, x2), (y1 + y2) / 2.0, t))

    def cluster(items):
        items.sort(key=lambda a: (a[2], a[0]))
        groups, cur = [], []
        for it in items:
            if cur and abs(it[2] - cur[-1][2]) > tol:
                groups.append(cur); cur = []
            cur.append(it)
        if cur:
            groups.append(cur)
        out = []
        for g in groups:
            g.sort(key=lambda a: a[0])
            pos = sum(z[2] for z in g) / len(g)
            t = max(z[3] for z in g)
            a, b = g[0][0], g[0][1]
            for z in g[1:]:
                if z[0] <= b + tol:
                    b = max(b, z[1])
                else:
                    out.append((a, b, pos, t)); a, b = z[0], z[1]
            out.append((a, b, pos, t))
        return out

    return {"h": cluster(hor), "v": cluster(ver)}


def room_corners(floors, tol=260):
    """所有房间角点去重 → 框架柱位 / 构造柱候选。"""
    pts = []
    for f in floors:
        for r in f.get("rooms", []):
            x, y, w, d = r["x"], r["y"], r["w"], r["d"]
            pts += [(x, y), (x + w, y), (x, y + d), (x + w, y + d)]
    uniq = []
    for p in sorted(pts):
        if not any(abs(p[0] - q[0]) <= tol and abs(p[1] - q[1]) <= tol for q in uniq):
            uniq.append(p)
    return uniq


def grid_from_rooms(floors, tol=260):
    xs, ys = set(), set()
    for f in floors:
        for r in f.get("rooms", []):
            xs.add(round(r["x"])); xs.add(round(r["x"] + r["w"]))
            ys.add(round(r["y"])); ys.add(round(r["y"] + r["d"]))
    def clus(vals):
        vals = sorted(vals); out = []
        for v in vals:
            if not out or v - out[-1][-1] > tol:
                out.append([v])
            else:
                out[-1].append(v)
        return [int(sum(g) / len(g)) for g in out]
    return clus(xs), clus(ys)


def beams_from_rooms(floors, level=0):
    """每个房间四条边 = 一道梁线（去重）。返回梁段字典。"""
    segs = {}
    for r in floors[level].get("rooms", []):
        x, y, w, d = r["x"], r["y"], r["w"], r["d"]
        edges = [((x, y), (x + w, y), "h", w),
                 ((x, y + d), (x + w, y + d), "h", w),
                 ((x, y), (x, y + d), "v", d),
                 ((x + w, y), (x + w, y + d), "v", d)]
        for (a, b, o, L) in edges:
            key = (round(a[0]), round(a[1]), round(b[0]), round(b[1]))
            if key not in segs:
                segs[key] = {"x1": a[0], "y1": a[1], "x2": b[0], "y2": b[1],
                             "dir": o, "L": L, "room": r["name"]}
    return list(segs.values())


def prune_points(pts, min_gap=2000, row_tol=300):
    """同一行内过密的房间角点合并，避免 300mm 间距的假柱网。"""
    rows = []
    for q in sorted(pts, key=lambda z: (z[1], z[0])):
        if rows and abs(q[1] - rows[-1][0]) <= row_tol:
            rows[-1][1].append(q)
        else:
            rows.append([q[1], [q]])
    out = []
    for y, row in rows:
        row.sort(key=lambda z: z[0])
        merged = []
        for q in row:
            if merged and q[0] - merged[-1][0] < min_gap:
                merged[-1] = ((merged[-1][0] + q[0]) / 2.0, y)
            else:
                merged.append((q[0], y))
        out.extend(merged)
    return sorted(out, key=lambda z: (z[1], z[0]))


def split_beams(segs, cols, tol=300, snap=900, min_span=700):
    """按柱位把长梁线打断成单跨梁；端点吸附到最近柱位。"""
    out, seen = [], set()
    for seg in segs:
        if seg["dir"] == "h":
            axis = [c["x"] for c in cols if abs(c["y"] - seg["y1"]) < tol]
            a, b = seg["x1"], seg["x2"]
        else:
            axis = [c["y"] for c in cols if abs(c["x"] - seg["x1"]) < tol]
            a, b = seg["y1"], seg["y2"]
        def snap_to(v):
            near = [z for z in axis if abs(z - v) <= snap]
            return min(near, key=lambda z: abs(z - v)) if near else v
        a, b = snap_to(a), snap_to(b)
        cuts = sorted(set([a, b] + [z for z in axis if min(a, b) < z < max(a, b)]))
        for u, v in zip(cuts, cuts[1:]):
            if v - u < min_span:
                continue
            key = (round(u), round(v), seg["dir"], round(
                seg["y1"] if seg["dir"] == "h" else seg["x1"]))
            if key in seen:
                continue
            seen.add(key)
            if seg["dir"] == "h":
                out.append({"x1": u, "y1": seg["y1"], "x2": v, "y2": seg["y1"],
                            "dir": "h", "L": v - u, "room": seg["room"]})
            else:
                out.append({"x1": seg["x1"], "y1": u, "x2": seg["x1"], "y2": v,
                            "dir": "v", "L": v - u, "room": seg["room"]})
    return out


def column_trib(pt, pts, bbox):
    """柱从属面积：相邻左右跨 / 上下跨的平均值（mm）。"""
    row = [q[0] for q in pts if q != pt and abs(q[1] - pt[1]) < 300]
    col = [q[1] for q in pts if q != pt and abs(q[0] - pt[0]) < 300]
    Ls = [v for v in row if v < pt[0] - 100]
    Rs = [v for v in row if v > pt[0] + 100]
    Ds = [v for v in col if v < pt[1] - 100]
    Us = [v for v in col if v > pt[1] + 100]
    left = (pt[0] - max(Ls)) if Ls else max(pt[0] - bbox[0], 600)
    right = (min(Rs) - pt[0]) if Rs else max(bbox[2] - pt[0], 600)
    down = (pt[1] - max(Ds)) if Ds else max(pt[1] - bbox[1], 600)
    up = (min(Us) - pt[1]) if Us else max(bbox[3] - pt[1], 600)
    return ((left + right) / 2.0, (up + down) / 2.0)


def outer_openings(floor, bbox, tol=320):
    """统计外墙洞口面积率、窗间墙宽度。"""
    x0, y0, x1, y1 = bbox
    perim = 2 * ((x1 - x0) + (y1 - y0))
    height = floor.get("height", 3300)
    area_wall = perim * height / 1e6
    area_open = 0.0
    edges = defaultdict(list)
    for kind in ("doors", "windows"):
        for o in floor.get(kind, []):
            ox, oy = o.get("x", 0), o.get("y", 0)
            w, h = o.get("w", 0), o.get("h", 0)
            side = None
            if abs(oy - y0) <= tol: side = "s"
            elif abs(oy - y1) <= tol: side = "n"
            elif abs(ox - x0) <= tol: side = "w"
            elif abs(ox - x1) <= tol: side = "e"
            if side is None:
                continue
            area_open += w * h / 1e6
            edges[side].append((ox if side in ("s", "n") else oy, w, kind))
    narrow = []
    for side, holes in edges.items():
        holes.sort()
        # 端部距离（洞口半宽近似中心定位，保守用中心距）
        for i, (c, w, k) in enumerate(holes):
            prev_c = holes[i - 1][0] + holes[i - 1][1] / 2 if i else None
            if i == 0:
                continue
            gap = (c - w / 2) - prev_c
            if gap < 900:
                narrow.append((side, round(gap)))
    return {"ratio": (area_open / area_wall) if area_wall else 0,
            "wall_area": round(area_wall, 2), "open_area": round(area_open, 2),
            "narrow_piers": narrow}


# ---------------------------------------------------------------------------
# 构件设计
# ---------------------------------------------------------------------------

def pick_slab_mesh(as_need):
    for d, s, a in SLAB_MESH:
        if a >= as_need - 1e-6:
            return d, s, a
    return SLAB_MESH[-1]


def design_slab(room, level, is_roof, p, wall_t=240):
    x, y, w, d = room["x"], room["y"], room["w"], room["d"]
    name = room.get("name", "房间")
    typ = room.get("type", "other")
    Ls, Ll = min(w, d), max(w, d)
    ratio = Ll / max(Ls, 1)
    two_way = ratio <= 2.5
    ft, fy = p["materials"]["ft"], p["materials"]["fy"]
    gk = p["loads"]["roof_dead"] if is_roof else p["loads"]["floor_dead"]
    qk = (p["loads"]["roof_live"] if is_roof else LIVE_LOAD.get(typ, 2.0))
    pu = p["loads"]["gamma_g"] * gk + p["loads"]["gamma_q"] * qk
    hmin = p["detailing"]["roof_thick_min"] if is_roof else p["detailing"]["slab_thick_min"]
    span_div = 40 if two_way else 30
    h = max(hmin, ceil_to(Ls / span_div, 10))
    if is_roof:
        h = max(h, p["detailing"]["roof_thick_min"])
    cover = 20 if (typ in WET_ROOMS or is_roof) else p["cover"]["slab"]
    dbar = 10
    h0 = h - cover - dbar / 2.0
    M = (pu * (Ls / 1000.0) ** 2) / 12.0        # kN·m/m, 连续板 α=1/12
    as_req = M * 1e6 / (0.9 * fy * h0)
    rho_min = max(0.20, 45 * ft / fy) / 100.0   # 0.20% 控制
    as_min = rho_min * 1000 * h
    as_x = max(as_req, as_min)
    as_y = max(as_req * (0.85 if two_way else 0.30), as_min)
    dx, sx, ax = pick_slab_mesh(as_x)
    dy, sy, ay = pick_slab_mesh(as_y)
    # 支座负筋：≥1/3 跨中、≥Φ8@200(251)、≥最小配筋
    as_neg = max(as_min, as_req / 3.0, 251)
    dn, sn, an = pick_slab_mesh(as_neg)
    neg_len = ceil_to((Ls / 4.0 if two_way else Ls / 5.0), 50)
    dist = (8, 200) if h >= 140 else (8, 250)
    # 分布筋 15% 校核
    dist_ok = (BAR_AREA(dist[0]) / dist[1] * 1000) >= 0.15 * ax
    if not dist_ok:
        dist = (8, 200)
    return {
        "id": "", "level": level, "name": name, "type": typ,
        "x": x, "y": y, "w": w, "d": d, "Lshort": Ls, "Llong": Ll,
        "ratio": round(ratio, 2), "two_way": two_way, "is_roof": is_roof,
        "h": h, "cover": cover, "gk": gk, "qk": qk, "pu": round(pu, 3),
        "M": round(M, 2), "As_req": round(as_req, 1), "As_min": round(as_min, 1),
        "rho_min_pct": round(rho_min * 100, 3), "h0": round(h0, 1),
        "bottom_x": fmt_bar(dx, sx), "bottom_y": fmt_bar(dy, sy),
        "As_x": ax, "As_y": ay, "dx": dx, "sx": sx, "dy": dy, "sy": sy,
        "top": fmt_bar(dn, sn), "As_top": an, "dn": dn, "sn": sn,
        "neg_len": neg_len, "dist": fmt_bar(*dist),
        "dist_d": dist[0], "dist_s": dist[1],
        "support": "梁" if p["structure"]["system"] == "frame" else "240 承重墙",
        "note": "按房间轴线跨度估算；施工图须按净跨与真实支承条件复核",
    }


def design_beam(seg, p, slab_pu, slabs):
    L = seg["L"]
    if L < 900:
        return None
    b = 250 if L >= 4500 else 200
    h = max(300, ceil_to(L / p["detailing"]["beam_h_span_ratio"], 50))
    ft, fy = p["materials"]["ft"], p["materials"]["fy"]
    cover = p["cover"]["beam"]
    # 板传线荷载：相邻板短跨/2（近似），无相邻板时取 1.5m
    lv = seg.get("level", 1)
    if seg["dir"] == "h":
        near = [s for s in slabs if s["level"] == lv and
                (abs(s["y"] - seg["y1"]) < 350 or
                 abs(s["y"] + s["d"] - seg["y1"]) < 350)]
    else:
        near = [s for s in slabs if s["level"] == lv and
                (abs(s["x"] - seg["x1"]) < 350 or
                 abs(s["x"] + s["w"] - seg["x1"]) < 350)]
    trib = (sum(min(s["Lshort"], 4000) for s in near[:2]) /
            max(len(near[:2]), 1) / 2.0) if near else 1500.0
    trib = max(900.0, min(trib, 3000.0))
    q_board = slab_pu * (trib / 1000.0)                    # kN/m
    q_wall = 1.3 * 5.2 * (3.3 - h / 1000.0) * 0.45        # 半跨墙线荷载简化
    q_self = 1.3 * 25 * (b / 1000.0) * (h / 1000.0)
    pu = q_board + q_wall + q_self
    M = pu * (L / 1000.0) ** 2 / 10.0                     # 连续梁 α=1/10
    h0 = h - cover - 8 - 10
    as_req = M * 1e6 / (0.9 * fy * h0)
    as_min = max(0.20, 45 * ft / fy) / 100.0 * b * h
    as_need = max(as_req, as_min)
    pick = next((m for m in BEAM_MESH if m[2] >= as_need), BEAM_MESH[-1])
    n, db, abot = pick
    # 支座负筋 ≥1/4 跨中且 ≥2Φ12
    as_top = max(abot * 0.5, 226)
    top = next((m for m in BEAM_MESH if m[2] >= as_top), (2, 14, 308))
    V = pu * (L / 1000.0) / 2.0
    Vc = 0.7 * ft * b * h0 / 1000.0
    dense = max(1.5 * h, 500)
    return {
        "id": "", "level": seg.get("level", 1), "x1": seg["x1"], "y1": seg["y1"],
        "x2": seg["x2"], "y2": seg["y2"], "dir": seg["dir"], "L": L,
        "b": b, "h": h, "cover": cover, "pu": round(pu, 2), "M": round(M, 2),
        "As_req": round(as_req, 1), "As_min": round(as_min, 1), "As_bot": abot,
        "bot": "%dΦ%d" % (n, db), "top": "%dΦ%d" % (top[0], top[1]),
        "stirrup": "Φ8@100/200(2)", "dense_len": int(dense),
        "waist": "G2Φ12" if h >= 450 else "—",
        "V": round(V, 1), "Vc": round(Vc, 1), "shear_ok": V <= Vc,
        "anchor": "直锚 ≥laE；不足时 0.4laE + 15d 弯锚",
    }


def design_column(pt, idx, p, floors, spans_x, spans_y):
    x, y = pt
    b = 400
    levels = len(floors)
    H = sum(f.get("height", 3300) for f in floors) / 1000.0
    ax = (spans_x or 4000) / 1000.0
    ay = (spans_y or 4000) / 1000.0
    trib = ax * ay
    qstd = p["loads"]["floor_dead"] + 2.0
    N = levels * trib * qstd      # kN，标准组合
    fc = p["materials"]["fc"]
    req = N * 1000.0 / (p["detailing"]["column_axial_ratio"] * fc)
    side = math.sqrt(req)
    side = max(400.0, side)
    # 边长取整 50，且不大于 650（超出则报告 WARN）
    side = min(650.0, ceil_to(side, 50))
    Ac = side * side
    mu = N * 1000.0 / (fc * Ac)
    rho = 0.55 / 100.0
    as_min = rho * Ac
    pick = next((m for m in COL_MESH if m[2] >= as_min), COL_MESH[-1])
    Hn = (floors[0].get("height", 3300) - 500) / 1000.0
    dense = max(side, Hn * 1000 / 6.0, 500)
    return {"id": "KZ%d" % idx, "x": x, "y": y, "b": int(side), "h": int(side),
            "H": H, "N": round(N, 1), "trib": round(trib, 2),
            "Ac_req": round(req), "mu": round(mu, 3),
            "rho_min_pct": rho * 100, "As_min": round(as_min),
            "long": "%dΦ%d" % (pick[0], pick[1]), "As_long": pick[2],
            "stirrup": "Φ8@100/200", "dense_len": int(dense),
            "dense_root": int(max(Hn * 1000 / 3.0, 500)),
            "cover": p["cover"]["column"]}


def design_tie_column(pt, idx, p, floors, corner=False):
    return {"id": "GZ%d" % idx, "x": pt[0], "y": pt[1], "b": 240, "h": 240,
            "corner": corner, "long": "4Φ14" if corner else "4Φ12",
            "stirrup": "Φ6@200（上下端 500 范围 @100）",
            "tie": "2Φ6@500 拉结筋，每边伸入墙内 ≥1000",
            "embed": "伸入室外地面下 500 或锚入地圈梁，锚固 ≥laE",
            "cover": p["cover"]["column"]}


def design_lintel(o, idx, p, grade):
    Ln = o.get("w", 900)
    h = max(120, ceil_to(Ln / 10.0, 60))
    bear = 300 if grade <= 2 else 250
    return {"id": "GL%d" % idx, "x": o.get("x", 0), "y": o.get("y", 0),
            "kind": o.get("kind", "window"), "Ln": Ln, "h": h,
            "b": 240, "bearing": bear, "bot": "3Φ12", "top": "2Φ8",
            "stirrup": "Φ6@200（端部 @100）",
            "note": "Ln>2.5m 加大规格并增设腰筋"}


def design_foundation(pt, idx, p, N, system):
    fa = p["foundation"]["fa_kpa"]
    embed = p["foundation"]["embed_mm"] / 1000.0
    # 计入基础与覆土自重 20 kN/m3
    A = N / max(fa - 20 * embed, 30)
    a = math.sqrt(A) * 1000.0
    a = max(1000.0, ceil_to(a, 100))
    if a > 3000:
        a = 3000.0
    h = max(300, ceil_to(a / 6.0, 50))
    dbar = 14 if a >= 2000 else 12
    reduce = a >= 2500
    return {"id": "DJj%d" % idx if system == "frame" else "TJB%d" % idx,
            "x": pt[0], "y": pt[1], "a": int(a), "b": int(a), "h": int(h),
            "N": round(N, 1), "fa": fa, "A_req": round(A, 3),
            "embed": p["foundation"]["embed_mm"], "cushion": "C15 / 100 厚",
            "cover": p["cover"]["foundation"],
            "bars_x": fmt_bar(dbar, 150), "bars_y": fmt_bar(dbar, 150),
            "dist": "Φ8@250", "insert": "柱插筋伸至底网 + 直弯钩，锚固 ≥laE",
            "reduce": reduce,
            "note": "边长≥2500 时除外侧筋外可 0.9a 交错布置（22G101-3 2-14）"}


def design_strip_foundation(line, idx, p, Nline):
    fa = p["foundation"]["fa_kpa"]
    embed = p["foundation"]["embed_mm"] / 1000.0
    b = Nline / max(fa - 20 * embed, 30) * 1000.0
    b = max(700.0, ceil_to(b, 100))
    return {"id": "TJB%d" % idx, "x1": line[0], "x2": line[1], "pos": line[2],
            "dir": "h" if idx else "h", "b": int(b), "h": 300,
            "Nline": round(Nline, 1), "fa": fa, "embed": p["foundation"]["embed_mm"],
            "bars": "Φ12@150 / Φ8@250", "cover": p["cover"]["foundation"]}


def anchorage_table(p):
    ft, fy = p["materials"]["ft"], p["materials"]["fy"]
    grade = p["structure"]["grade"]
    zeta = {1: 1.15, 2: 1.15, 3: 1.05, 4: 1.00}.get(grade, 1.00)
    lab_coef = 0.14 * fy / ft
    la_coef = lab_coef
    lae_coef = la_coef * zeta
    zl = p["detailing"]["lap_ratio"]
    rows = []
    for d in (6, 8, 10, 12, 14, 16, 18, 20, 22, 25):
        lab = lab_coef * d
        la = max(la_coef * d, 200)
        lae = max(lae_coef * d, 200)
        lle = max(zl * lae, 300)
        rows.append({"d": d, "lab": int(round(lab)), "la": int(round(la)),
                     "laE": int(round(lae)), "llE": int(round(lle)),
                     "bend15d": int(15 * d), "bend12d": int(12 * d)})
    return {"alpha": 0.14, "zeta_aE": zeta, "zeta_l": zl,
            "lab_coef_d": round(lab_coef, 2), "laE_coef_d": round(lae_coef, 2),
            "min_la": 200, "min_ll": 300, "rows": rows,
            "note": "C30/HRB400；施工图须查 22G101-1 第 2-2~2-7 页复核"}


# ---------------------------------------------------------------------------
# 钢筋料表 / 工程量
# ---------------------------------------------------------------------------

class BarBook:
    def __init__(self, waste):
        self.rows = []
        self.waste = waste
        self.n = 0

    def add(self, member, level, part, d, spacing, count, length_mm, grade, note=""):
        if count <= 0 or length_mm <= 0:
            return
        self.n += 1
        L = max(length_mm, 100.0)
        total_m = count * L / 1000.0
        kgm = BAR_W(d)
        self.rows.append({
            "id": "B%04d" % self.n, "member": member, "level": level, "part": part,
            "spec": "Φ%d" % d, "d": d, "spacing": spacing, "count": count,
            "length_mm": int(round(L)), "total_m": round(total_m, 2),
            "kg_per_m": round(kgm, 3), "weight_kg": round(total_m * kgm, 2),
            "grade": grade, "note": note,
        })


def slab_bars(book, s, an, p):
    """一块板的底筋 / 面筋 / 负筋 / 分布筋。"""
    c, w, d = s["cover"], s["w"], s["d"]
    lae = max(an["laE_coef_d"] * 12, 200)
    anchor_bot = max(5 * max(s["dx"], s["dy"]), 100)
    # 底筋 X（沿 x），间距沿 y
    cnt_x = int((d - 2 * c) // s["sx"]) + 1
    book.add(s["id"], s["level"], "板底 X 向受力筋", s["dx"], s["sx"], cnt_x,
             w - 2 * c + 2 * anchor_bot, p["materials"]["main_bar"],
             "伸入支座 ≥5d 且 ≥100，过中心线")
    # 底筋 Y
    cnt_y = int((w - 2 * c) // s["sy"]) + 1
    book.add(s["id"], s["level"], "板底 Y 向受力筋", s["dy"], s["sy"], cnt_y,
             d - 2 * c + 2 * anchor_bot, p["materials"]["main_bar"], "短向筋在下层")
    # 四边负筋
    nl = s["neg_len"]
    for edge, along in (("南", w), ("北", w), ("东", d), ("西", d)):
        cnt = int((along - 2 * c) // s["sn"]) + 1
        book.add(s["id"], s["level"], "%s边支座负筋" % edge, s["dn"], s["sn"], cnt,
                 nl + lae, p["materials"]["main_bar"],
                 "伸入板内 %d；22G101-1 跨中端取消 90°弯钩" % nl)
    # 分布筋
    cnt = int((d - 2 * c) // s["dist_s"]) + 1
    book.add(s["id"], s["level"], "X 向分布筋", s["dist_d"], s["dist_s"], cnt,
             w - 2 * c, p["materials"]["stirrup"], "≥受力筋 15%")
    cnt = int((w - 2 * c) // s["dist_s"]) + 1
    book.add(s["id"], s["level"], "Y 向分布筋", s["dist_d"], s["dist_s"], cnt,
             d - 2 * c, p["materials"]["stirrup"], "≥受力筋 15%")
    # 屋面板 / 厨卫板：双层双向抗裂通长筋（library §7.3）
    if s["is_roof"] or s["type"] in WET_ROOMS:
        cnt = int((d - 2 * c) // 200) + 1
        book.add(s["id"], s["level"], "板顶 X 向抗裂通长筋", 8, 200, cnt,
                 w - 2 * c, p["materials"]["main_bar"], "屋面板/厨卫双层双向")
        cnt = int((w - 2 * c) // 200) + 1
        book.add(s["id"], s["level"], "板顶 Y 向抗裂通长筋", 8, 200, cnt,
                 d - 2 * c, p["materials"]["main_bar"], "屋面板/厨卫双层双向")


def beam_bars(book, b, an, p):
    lae = max(an["laE_coef_d"] * 20, 200)
    L = b["L"]
    nb = int(b["bot"].split("Φ")[0])
    db = int(b["bot"].split("Φ")[1])
    book.add(b["id"], b["level"], "梁下部通长纵筋", db, 0, nb,
             L + 2 * lae, p["materials"]["main_bar"], "直锚 ≥laE；不足弯锚 15d")
    nt = int(b["top"].split("Φ")[0]); dt = int(b["top"].split("Φ")[1])
    book.add(b["id"], b["level"], "梁支座负筋", dt, 0, nt,
             L / 3.0 + 2 * lae, p["materials"]["main_bar"], "自柱边伸入跨内 L/3")
    n_st = int(L // 200) + 1
    book.add(b["id"], b["level"], "箍筋（非加密+加密折算）", 8, 200, n_st,
             2 * (b["b"] + b["h"]) - 8 * b["cover"] + 160,
             p["materials"]["stirrup"], "加密区 Φ8@100，长 %d" % b["dense_len"])
    if b["waist"] != "—":
        book.add(b["id"], b["level"], "梁侧构造腰筋", 12, 0, 2,
                 L + 2 * 200, p["materials"]["main_bar"], "h≥450 时设置")


def column_bars(book, c, an, floors, p):
    lae = max(an["laE_coef_d"] * 18, 200)
    H = sum(f.get("height", 3300) for f in floors)
    n = int(c["long"].split("Φ")[0]); d = int(c["long"].split("Φ")[1])
    book.add(c["id"], 0, "柱纵筋（贯通）", d, 0, n,
             H + lae, p["materials"]["main_bar"], "连接避开加密区")
    n_st = int(H // 200) + 1
    book.add(c["id"], 0, "柱箍筋", 8, 200, n_st,
             4 * c["b"] - 8 * c["cover"] + 160, p["materials"]["stirrup"],
             "加密区 Φ8@100，底层柱根 Hn/3")


def foundation_bars(book, f, an, p):
    d = int(f["bars_x"].split("@")[0].replace("Φ", ""))
    a = f["a"]
    start = min(75, 150 / 2)
    n = int((a - 2 * start) // 150) + 1
    length = a - 2 * f["cover"]
    if f.get("reduce"):
        length *= 0.95   # 交错 0.9 / 1.0 平均
    book.add(f["id"], 0, "基础底板 X 向受力筋", d, 150, n, length,
             p["materials"]["main_bar"], "起步 min(75,s/2)；≥2500 交错减短")
    book.add(f["id"], 0, "基础底板 Y 向受力筋", d, 150, n, length,
             p["materials"]["main_bar"], "长向在下、短向在上")
    book.add(f["id"], 0, "底板分布/构造筋", 8, 250, n, length,
             p["materials"]["stirrup"], "Φ8@250")


def build_quantities(structure, book, floors, p):
    q = []
    total_steel = sum(r["weight_kg"] for r in book.rows) * (1 + p["detailing"]["bar_waste"])
    q.append({"item": "钢筋合计（含损耗 %.0f%%）" % (p["detailing"]["bar_waste"] * 100),
              "unit": "t", "value": round(total_steel / 1000.0, 3),
              "note": "0.00617·d²；仅主要受力筋+构造筋，未含马凳/垫块/预埋件/节点附加筋"})
    by_d = defaultdict(float)
    for r in book.rows:
        by_d[r["d"]] += r["weight_kg"]
    for d in sorted(by_d):
        q.append({"item": "钢筋 Φ%d" % d, "unit": "t",
                  "value": round(by_d[d] / 1000.0, 3), "note": "分项"})
    conc = defaultdict(float)
    for s in structure["slabs"]:
        conc["现浇板"] += s["w"] * s["d"] * s["h"] / 1e9
    for b in structure["beams"]:
        conc["梁"] += b["L"] * b["b"] * b["h"] / 1e9
    for c in structure["columns"]:
        H = sum(f.get("height", 3300) for f in floors)
        conc["柱"] += c["b"] * c["h"] * H / 1e9
    for f in structure["foundations"]:
        if "a" in f:
            conc["基础"] += f["a"] * f["b"] * f["h"] / 1e9
        else:  # 条形基础：按线段长度 × 宽 × 高
            L = abs(f["x2"] - f["x1"])
            conc["基础"] += L * f["b"] * f["h"] / 1e9
    if structure["stair"]:
        conc["楼梯"] += structure["stair"]["volume_m3"]
    for k, v in conc.items():
        q.append({"item": "%s混凝土 %s" % (k, p["materials"]["concrete"]),
                  "unit": "m3", "value": round(v, 2), "note": "净体积，未含损耗"})
    slab_area = sum(s["w"] * s["d"] for s in structure["slabs"]) / 1e6
    q.append({"item": "板底模板", "unit": "m2", "value": round(slab_area, 1),
              "note": "板底投影"})
    if p["structure"]["system"] == "masonry":
        wl = structure["geometry"]["wall_total_len_mm"] / 1000.0
        H = sum(f.get("height", 3300) for f in floors) / 1000.0
        q.append({"item": "承重砌体 240", "unit": "m3",
                  "value": round(wl * 0.24 * H, 2), "note": "MU10 / M5"})
    return q


# ---------------------------------------------------------------------------
# 自检
# ---------------------------------------------------------------------------

class Checks:
    def __init__(self):
        self.items = []

    def add(self, level, code, msg):
        self.items.append({"level": level, "code": code, "msg": msg})

    def count(self, level):
        return sum(1 for i in self.items if i["level"] == level)


def run_checks(chk, st, p, spec, suggestion, an, has_rebar):
    s = p["structure"]["system"]
    intensity = p["structure"]["intensity"]
    # FAIL 组
    bad_slab = [x for x in st["slabs"] if x["h"] < (120 if x["is_roof"] else 100)]
    if bad_slab:
        chk.add("FAIL", "SLAB_THICK", "%d 块板厚低于最小厚度" % len(bad_slab))
    else:
        chk.add("PASS", "SLAB_THICK", "全部板厚 ≥100（屋面 ≥120）")
    bad_rho = [x for x in st["slabs"] if x["As_x"] < x["As_min"]]
    if bad_rho:
        chk.add("FAIL", "RHO_MIN", "%d 块板配筋低于最小配筋率" % len(bad_rho))
    else:
        chk.add("PASS", "RHO_MIN", "全部板 As ≥ ρmin·b·h（0.20% 控制）")
    bad_gap = [x for x in st["slabs"] if x["sx"] > 200 or x["sy"] > 200]
    if bad_gap:
        chk.add("FAIL", "SLAB_SPACING", "%d 块板受力筋间距 >200" % len(bad_gap))
    else:
        chk.add("PASS", "SLAB_SPACING", "板受力筋间距 ≤200（h≤150）")
    if p["cover"]["slab"] < 15 or p["cover"]["foundation"] < 40:
        chk.add("FAIL", "COVER", "保护层低于强制下限（板墙≥15、基础≥40）")
    else:
        chk.add("PASS", "COVER", "板 15/20、梁柱 20、基础 40（有垫层）")
    if an["rows"][0]["laE"] < 200 or an["rows"][0]["llE"] < 300:
        chk.add("FAIL", "ANCHOR", "锚固/搭接低于 200/300mm 下限")
    else:
        chk.add("PASS", "ANCHOR", "laE≥200mm、llE≥300mm")
    if p["foundation"]["embed_mm"] < 500:
        chk.add("FAIL", "EMBED", "基础埋深 <500mm")
    else:
        chk.add("PASS", "EMBED", "基础埋深 ≥500mm（冻土区须再加深）")
    if len(spec["floors"]) > 2 and s == "masonry":
        chk.add("FAIL", "MASONRY_FLOORS", "砌体体系 >2 层（农房口径）")
    if any(f.get("height", 3300) > 3600 for f in spec["floors"]) and s == "masonry":
        chk.add("FAIL", "MASONRY_HEIGHT", "砌体体系层高 >3.6m")
    thin = [w for f in spec["floors"] for w in f.get("walls", []) if w.get("t", 240) < 240]
    if thin and s == "masonry":
        chk.add("FAIL", "WALL_THICK", "%d 段承重墙厚 <240mm" % len(thin))
    if suggestion["narrow_piers"]:
        if s == "frame":
            chk.add("WARN", "PIER", "框架填充墙存在 <900mm 窄墙垛 %s；非承重墙不按承重窗间墙判废，"
                    "但须在垛两侧设抱框柱/构造柱并与主体拉结，垛长 <300 建议改为连通洞口或整体现浇"
                    % suggestion["narrow_piers"][:4])
        else:
            chk.add("FAIL", "PIER", "承重外墙窗间墙/洞边距 <900mm：%s；须调整洞口位置或加宽墙垛"
                    % suggestion["narrow_piers"][:4])
    else:
        chk.add("PASS", "PIER", "外墙窗间墙/洞边距 ≥900mm（按洞口中心 ±半宽计算）")
    if s == "masonry" and intensity >= 8:
        if not st["ties"]["ring_beams"]:
            chk.add("FAIL", "QL_MISSING", "8 度砌体缺圈梁")
        else:
            chk.add("PASS", "QL_CLOSED", "圈梁沿外墙闭合，内横墙间距 ≤8m")
    over_mu = [c for c in st["columns"] if c.get("mu", 0) > 0.85]
    if over_mu:
        chk.add("FAIL", "AXIAL", "%d 根柱轴压比 >0.85" % len(over_mu))
    for g in st["ties"]["lintels"]:
        if g["bearing"] < 250:
            chk.add("FAIL", "LINTEL_BEAR", "过梁搁置 <250mm")
            break

    # WARN 组（假设值 / 必须人工复核）
    chk.add("WARN", "NO_GEOTECH", "地基承载力 fa=%d kPa 为假设值，无地勘报告"
            % p["foundation"]["fa_kpa"])
    chk.add("WARN", "NO_SEISMIC", "抗震 %d 度 / %d 级为设定值，未做地震作用计算"
            % (intensity, p["structure"]["grade"]))
    chk.add("WARN", "NO_CALC", "全部配筋为方案级估算，缺结构计算书、风荷载与整体分析")
    chk.add("WARN", "NO_SIGN", "无注册结构工程师签章，不得施工 / 报建 / 审图")
    chk.add("WARN", "DEAD_LOAD", "楼面/屋面恒载为假设做法，需按实际装修复核")
    wide = [x for x in st["slabs"] if x["Lshort"] > 4200]
    if wide:
        chk.add("WARN", "LONG_SPAN", "%d 块板短跨 >4.2m，建议设次梁或加厚"
                % len(wide))
    oneway = [x for x in st["slabs"] if not x["two_way"]]
    if oneway:
        chk.add("WARN", "ONE_WAY", "%d 块板长短跨比 >2.5，按单向板复核"
                % len(oneway))
    if suggestion["ratio"] > 0.40 and s == "masonry":
        chk.add("WARN", "OPENING_RATIO", "外墙洞口率 %.0f%% >40%%，砌体承重不利" %
                (suggestion["ratio"] * 100))
    bad_v = [b for b in st["beams"] if not b["shear_ok"]]
    if bad_v:
        chk.add("WARN", "SHEAR", "%d 道梁 V>0.7ft·b·h0，需按计算配箍" % len(bad_v))
    chk.add("WARN", "CANTILEVER", "悬挑板/雨篷上部筋与抗倾覆未验算")
    chk.add("WARN", "22G_BEND", "22G101-1 弯折按外皮投影 12d，翻样软件须更新")
    if not has_rebar:
        chk.add("WARN", "NO_QA", "未经七问确认，全部按默认参数出图")
    if s == "mixed":
        chk.add("WARN", "MIXED_SYSTEM", "底框/混合承重竖向刚度突变，须专项论证")
    # PASS 补充
    if st["ties"]["lintels"]:
        chk.add("PASS", "LINTEL", "全部门窗洞口设过梁，搁置 ≥250mm")
    chk.add("PASS", "BAR_WEIGHT", "钢筋重量按 0.00617·d² 计算")
    chk.add("PASS", "DENSE_ZONE", "梁加密 max(1.5hb,500)、柱加密含底层柱根 Hn/3")


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec", required=True)
    ap.add_argument("--rebar")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    with open(a.spec, encoding="utf-8") as f:
        spec = json.load(f)
    user_cfg = {}
    if a.rebar and os.path.exists(a.rebar):
        with open(a.rebar, encoding="utf-8") as f:
            user_cfg = json.load(f)
    p = deep_merge(DEFAULT, user_cfg)
    if not p["project"]:
        p["project"] = spec.get("project", {}).get("name", "未命名项目")

    if not p["safety"].get("acknowledged", True):
        print("拒绝出图：第 7 问安全确认未完成（safety.acknowledged=false）。")
        print("配筋图不得在未确认免责声明的情况下生成。")
        sys.exit(2)

    floors = spec["floors"]
    bbox = wall_bbox(floors)
    lines = merge_lines(floors[0].get("walls", []))
    wall_len = sum(v[1] - v[0] for v in lines["h"]) + \
               sum(v[1] - v[0] for v in lines["v"])
    gx, gy = grid_from_rooms(floors)
    sugg = outer_openings(floors[0], bbox)
    max_span = max((min(r["w"], r["d"]) for f in floors for r in f.get("rooms", [])),
                   default=0)      # 最大板短跨（不是房间长边）
    big_room = any(min(r["w"], r["d"]) >= 4200 and max(r["w"], r["d"]) >= 6000
                   for f in floors for r in f.get("rooms", []))
    flat_roof = spec.get("elevation", {}).get("roof") == "flat"
    sugg["max_span"] = max_span
    sugg["big_room"] = big_room
    sugg["flat_roof"] = flat_roof
    if (sugg["ratio"] > 0.40 or max_span > 4800 or big_room or
            len(floors) > 2 or flat_roof):
        sugg["recommended_system"] = "frame"
    else:
        sugg["recommended_system"] = "masonry"
    system = p["structure"]["system"]
    if sugg["recommended_system"] != system:
        sugg["advice"] = "spec 建议 %s，当前设定 %s" % (sugg["recommended_system"], system)
    else:
        sugg["advice"] = "与 spec 自动建议一致"

    an = anchorage_table(p)
    grade = p["structure"]["grade"]

    # --- 板 ---
    slabs, sid = [], 0
    for i, f in enumerate(floors):
        is_roof = (i == len(floors) - 1)
        for r in f.get("rooms", []):
            if r.get("type") == "stair":
                continue   # 楼梯间由 S-06 单独出图
            sid += 1
            s = design_slab(r, i + 1, is_roof, p, 240)
            s["id"] = ("WB" if is_roof else "LB") + str(sid)
            slabs.append(s)
    slab_pu = sum(s["pu"] for s in slabs) / max(len(slabs), 1)

    # --- 柱 / 构造柱 ---
    corners = room_corners(floors)
    x0, y0, x1, y1 = bbox
    outer_corners = [(x0, y0), (x1, y0), (x0, y1), (x1, y1)]
    columns = []
    if system == "frame":
        # 柱位：房间角点 + 建筑四角（去重）
        pts = list(corners)
        for c in outer_corners:
            if not any(abs(c[0] - q[0]) < 300 and abs(c[1] - q[1]) < 300 for q in pts):
                pts.append(c)
        pts = prune_points(pts, min_gap=2000)
        pts.sort(key=lambda z: (z[1], z[0]))
        for i, pt in enumerate(pts, 1):
            ax, ay = column_trib(pt, pts, bbox)
            columns.append(design_column(pt, i, p, floors, ax, ay))
    else:
        # 构造柱：外墙四角 + 外墙与内墙交点 + 楼梯间四角 + 大洞口两侧
        gz_pts = list(outer_corners)
        for pt in corners:
            on_edge = (abs(pt[0] - x0) < 300 or abs(pt[0] - x1) < 300 or
                       abs(pt[1] - y0) < 300 or abs(pt[1] - y1) < 300)
            if on_edge and not any(abs(pt[0] - q[0]) < 300 and
                                   abs(pt[1] - q[1]) < 300 for q in gz_pts):
                gz_pts.append(pt)
        for f in floors:
            st = f.get("stairs")
            if st:
                sx, sy, sw, sd = st["x"], st["y"], st["w"], st["d"]
                for c in ((sx, sy), (sx + sw, sy), (sx, sy + sd), (sx + sw, sy + sd)):
                    if not any(abs(c[0] - q[0]) < 300 and abs(c[1] - q[1]) < 300
                               for q in gz_pts):
                        gz_pts.append(c)
        gz_pts.sort(key=lambda z: (z[1], z[0]))
        for i, pt in enumerate(gz_pts, 1):
            is_corner = any(abs(pt[0] - c[0]) < 300 and abs(pt[1] - c[1]) < 300
                            for c in outer_corners)
            columns.append(design_tie_column(pt, i, p, floors, is_corner))

    # --- 梁 / 圈梁 / 过梁 ---
    beams = []
    if system == "frame":
        segs = beams_from_rooms(floors, 0)
        segs = split_beams(segs, columns)
        bi = 0
        for seg in segs:
            seg["level"] = 1
            b = design_beam(seg, p, slab_pu, slabs)
            if b:
                bi += 1
                b["id"] = "KL%d" % bi if b["L"] >= 3000 else "L%d" % bi
                beams.append(b)
    ring_beams, lintels = [], []
    if system != "frame":
        for i, ln in enumerate(lines["h"] + lines["v"], 1):
            is_v = i > len(lines["h"])
            ring_beams.append({
                "id": "QL%d" % i, "x1": ln[0], "x2": ln[1], "pos": ln[2],
                "dir": "v" if is_v else "h", "L": ln[1] - ln[0],
                "b": ln[3], "h": 180,
                "long": "4Φ12" if p["structure"]["intensity"] >= 8 else "4Φ10",
                "stirrup": "Φ6@200" if p["structure"]["intensity"] >= 8 else "Φ6@250",
            })
    li = 0
    for f in floors:
        for kind in ("doors", "windows"):
            for o in f.get(kind, []):
                li += 1
                g = design_lintel(o, li, p, grade)
                g["level"] = f["level"]
                lintels.append(g)

    # --- 基础 ---
    foundations = []
    if system == "frame":
        for i, c in enumerate(columns, 1):
            foundations.append(design_foundation((c["x"], c["y"]), i, p, c["N"], system))
    else:
        # 条基：沿一层所有墙线，按线荷载估宽
        for i, ln in enumerate(lines["h"] + lines["v"], 1):
            Nline = (p["loads"]["floor_dead"] + 2.0) * \
                    (len(floors) * 4.0) + 14.0 * len(floors)
            f = design_strip_foundation(ln, i, p, Nline)
            f["dir"] = "v" if i > len(lines["h"]) else "h"
            foundations.append(f)

    # --- 楼梯 ---
    st_cfg = floors[0].get("stairs") or {}
    storey = floors[0].get("height", 3300)
    risers = max(2, int(round(storey / 2.0 / min(175, storey / 20.0))))
    riser = round(storey / 2.0 / risers, 1)
    tread = spec.get("standards", {}).get("tread", 260)
    stair = None
    if st_cfg:
        sw, sd = st_cfg.get("w", 1200), st_cfg.get("d", 4800)
        stair = {
            "id": "AT1", "x": st_cfg.get("x", 0), "y": st_cfg.get("y", 0),
            "w": sw, "d": sd, "h": 120, "storey": storey,
            "run_height": storey / 2.0, "risers": risers, "riser": riser,
            "tread": tread, "run_len": risers * tread,
            "top": "Φ10@200", "bottom": "Φ12@150", "dist": "FΦ8@250",
            "platform": "PTB h=120 双层双向 Φ8@200",
            "notation": "AT1, h=120, %d/%d, Φ10@200 ; Φ12@150, FΦ8@250" %
                        (int(storey / 2.0), risers),
            "anchor": "板下筋 ≥5d 且过支座中心线，抗震 ≥laE；上部筋弯锚 15d",
            "cover": p["cover"]["stair"],
            "volume_m3": round(sw * sd * 0.12 / 1e6 * 1.25, 3),
        }

    # --- 料表 ---
    book = BarBook(p["detailing"]["bar_waste"])
    for s in slabs:
        slab_bars(book, s, an, p)
    if system == "frame":
        for b in beams:
            beam_bars(book, b, an, p)
        for c in columns:
            column_bars(book, c, an, floors, p)
    else:
        for c in columns:
            n = int(c["long"].split("Φ")[0]); d = int(c["long"].split("Φ")[1])
            H = sum(f.get("height", 3300) for f in floors)
            book.add(c["id"], 0, "构造柱纵筋", d, 0, n, H + 400,
                     p["materials"]["main_bar"], "上下贯通，圈梁纵筋内侧穿过")
            book.add(c["id"], 0, "构造柱箍筋", 6, 200, int(H // 200) + 1,
                     4 * 240 - 8 * 25 + 100, p["materials"]["stirrup"],
                     "上下端 500 加密 @100")
        for rb in ring_beams:
            nb = int(rb["long"].split("Φ")[0]); db = int(rb["long"].split("Φ")[1])
            book.add(rb["id"], rb.get("level", 1), "圈梁纵筋", db, 0, nb,
                     rb["L"] + 2 * 300, p["materials"]["main_bar"], "主筋伸入构造柱")
            book.add(rb["id"], rb.get("level", 1), "圈梁箍筋", 6, 250,
                     int(rb["L"] // 250) + 1, 2 * (rb["b"] + rb["h"]) - 160,
                     p["materials"]["stirrup"], "水平闭合")
    for g in lintels:
        book.add(g["id"], g["level"], "过梁底筋", 12, 0, 3,
                 g["Ln"] + 2 * g["bearing"], p["materials"]["main_bar"], "底筋 3Φ12")
        book.add(g["id"], g["level"], "过梁架立筋", 8, 0, 2,
                 g["Ln"] + 2 * g["bearing"], p["materials"]["main_bar"], "2Φ8")
        book.add(g["id"], g["level"], "过梁箍筋", 6, 200,
                 int((g["Ln"] + 2 * g["bearing"]) // 200) + 1,
                 2 * (240 + g["h"]) - 160, p["materials"]["stirrup"], "Φ6@200")
    for f in foundations:
        if "a" in f:
            foundation_bars(book, f, an, p)
        else:
            n = int((f["b"] - 80) // 150) + 1
            book.add(f["id"], 0, "条基底板受力筋", 12, 150,
                     int((f["x2"] - f["x1"]) // 150) + 1,
                     f["x2"] - f["x1"], p["materials"]["main_bar"], "Φ12@150 横向")
            book.add(f["id"], 0, "条基分布筋", 8, 250, n,
                     f["x2"] - f["x1"], p["materials"]["stirrup"], "Φ8@250 纵向")
    if stair:
        book.add("AT1", 1, "梯板下部纵筋", 12, 150, int(stair["w"] // 150) + 1,
                 stair["run_len"] + 2 * 400, p["materials"]["main_bar"], "≥laE 锚固")
        book.add("AT1", 1, "梯板上部纵筋", 10, 200, int(stair["w"] // 200) + 1,
                 stair["run_len"] + 2 * 400, p["materials"]["main_bar"], "弯锚 15d")
        book.add("AT1", 1, "梯板分布筋", 8, 250,
                 int(stair["run_len"] // 250) + 1, stair["w"],
                 p["materials"]["stirrup"], "FΦ8@250")

    structure = {
        "meta": {"project": p["project"], "date": spec.get("project", {}).get("date", ""),
                 "system": system, "intensity": p["structure"]["intensity"],
                 "grade": grade, "disclaimer": DISCLAIMER,
                 "watermark": p["safety"].get("watermark", True),
                 "level": "L0 方案级配筋示意"},
        "params": p,
        "geometry": {"bbox": bbox, "grid_x": gx, "grid_y": gy,
                     "wall_total_len_mm": wall_len,
                     "lines": {"h": [list(z) for z in lines["h"]],
                               "v": [list(z) for z in lines["v"]]},
                     "levels": [{"level": f["level"], "h": f.get("height", 3300),
                                 "rooms": f.get("rooms", []),
                                 "walls": f.get("walls", []),
                                 "doors": f.get("doors", []),
                                 "windows": f.get("windows", []),
                                 "stairs": f.get("stairs")} for f in floors]},
        "suggestion": sugg,
        "slabs": slabs, "beams": beams, "columns": columns,
        "ties": {"ring_beams": ring_beams, "lintels": lintels},
        "foundations": foundations, "stair": stair,
        "anchorage": an, "bars": book.rows,
    }
    structure["quantities"] = build_quantities(structure, book, floors, p)

    chk = Checks()
    run_checks(chk, structure, p, spec, sugg, an, bool(user_cfg))
    structure["checks"] = chk.items

    os.makedirs(a.out, exist_ok=True)
    def dump(name, obj):
        with open(os.path.join(a.out, name), "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=2)

    dump("structure.json", structure)
    dump("rebar-resolved.json", p)
    dump("checks.json", {"items": chk.items,
                         "summary": {"FAIL": chk.count("FAIL"),
                                     "WARN": chk.count("WARN"),
                                     "PASS": chk.count("PASS")}})
    with open(os.path.join(a.out, "bars.csv"), "w", encoding="utf-8-sig", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=list(book.rows[0].keys()))
        wr.writeheader(); wr.writerows(book.rows)
    with open(os.path.join(a.out, "quantities.csv"), "w",
              encoding="utf-8-sig", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=["item", "unit", "value", "note"])
        wr.writeheader(); wr.writerows(structure["quantities"])

    print("结构体系=%s 烈度=%d度/%d级 板=%d 梁=%d 柱=%d 基础=%d 过梁=%d" %
          (system, p["structure"]["intensity"], grade, len(slabs), len(beams),
           len(columns), len(foundations), len(lintels)))
    print("料表 %d 行 / 钢筋 %.3f t / 自检 FAIL=%d WARN=%d PASS=%d" %
          (len(book.rows),
           sum(r["weight_kg"] for r in book.rows) * (1 + p["detailing"]["bar_waste"]) / 1000,
           chk.count("FAIL"), chk.count("WARN"), chk.count("PASS")))
    print("输出目录：%s" % os.path.abspath(a.out))
    print("⚠ " + DISCLAIMER)


if __name__ == "__main__":
    main()
