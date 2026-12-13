#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
sketch_parse.py — rural-yard-brainstorm Mode B 草图识读结构化工具

纯标准库。三个子命令：
  parse    --sketch FILE.svg --out DIR [--width MM] [--depth MM]
           矢量草图 → sketch.json + sketch-overlay.svg + sketch-report.md
  confirm  --sketch-json FILE [--note TEXT]
           人工看过复核图后置 confirmed=true（导出 spec 的前置门）
  export   --sketch-json FILE --out DIR [--base-spec FILE] [--answers FILE]
           → site-from-sketch.json + spec-from-sketch.json + ask-list.md

位图草图：主持人用多模态读图后按 references/sketch-schema.md 手填 sketch.json，
再走 confirm → export，坐标换算与自检由本脚本统一负责。
"""
import argparse
import json
import math
import os
import re
import sys
import xml.etree.ElementTree as ET
from datetime import date

ZONE_TYPES = {"thresh", "yard", "parking", "garden", "septic", "well",
              "livestock", "shed", "tree", "path"}
POINT_MIN_MM = {"septic": 1200, "well": 800, "tree": 1200, "shed": 1500}
KEYWORDS = [
    (r"化粪|粪池", "septic"), (r"水井|井", "well"), (r"菜地|菜园|花园|花池", "garden"),
    (r"院坝|晒场|晒粮|晒坝", "thresh"), (r"停车|车位|车库", "parking"),
    (r"柴|农具|工具|设备|棚|配房|厢房", "annex"),
    (r"主楼|正房|房屋|房子|主体", "building"),
    (r"院门|大门|门", "gate"), (r"村道|道路|马路|路", "road"),
]
MUST_ASK = [
    ("Q1", "宅基地实测面宽 × 进深（草图尺寸不能代替实测）"),
    ("Q2", "总预算（含装修与否）"),
    ("Q4", "四邻每侧墙高与距离、有无窗对窗"),
    ("Q5", "常住几口、是否三代同住、老人行动能力"),
    ("Q6", "做饭用燃气 / 柴火 / 两者（决定是否独立灶房）"),
    ("Q9", "院子最重要的两个用途（草图给出位置，优先级仍须本人定）"),
    ("Q13", "想盖几层（占地轮廓已由草图给出）"),
    ("Q13b", "每层房间清单、哪个带卫生间"),
    ("Q14", "房屋风格：新中式 / 现代简约 / 宋式 / 无偏好"),
    ("Q14b", "二层要不要露台或阳台；洗的衣服晾在哪"),
    ("Q15", "堂屋用途 / 红白事是否在家办 / 是否设神位"),
    ("Q15b", "楼梯间放在房子哪个位置"),
    ("Q17", "当地朝向 / 开门 / 层高的讲究"),
    ("Q18", "本村工匠还是专业队、砖混还是框架"),
    ("Q19", "工期与是否分期"),
    ("Q20", "两层以上按双跑 U 型楼梯预留（2.6×4.0 m）"),
]
SKIP_ASK = ["Q3", "Q7", "Q8", "Q8b", "Q10", "Q11", "Q12", "Q13", "Q16"]


# ---------------------------------------------------------------- SVG 解析
def _local(tag):
    return tag.split("}")[-1] if "}" in tag else tag


def _attrs(el):
    return {k.split("}")[-1]: v for k, v in el.attrib.items()}


def _num(v, default=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _bbox_from_attrs(a):
    if "x" in a and "y" in a and "width" in a and "height" in a:
        return [_num(a["x"]), _num(a["y"]), _num(a["width"]), _num(a["height"])]
    return None


def _points(a):
    raw = a.get("points", "")
    nums = re.findall(r"-?\d+(?:\.\d+)?", raw)
    return [[float(nums[i]), float(nums[i + 1])] for i in range(0, len(nums) - 1, 2)]


def parse_svg(path):
    """返回 (elements, inner_xml, canvas_wh)。elements: [{kind, tag, bbox, poly, attrs, text}]"""
    txt = open(path, encoding="utf-8").read()
    root = ET.fromstring(txt)
    vb = _attrs(root).get("viewBox", "")
    if vb:
        v = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", vb)]
        canvas = [v[2], v[3]] if len(v) >= 4 else [1000, 1000]
    else:
        canvas = [_num(_attrs(root).get("width"), 1000),
                  _num(_attrs(root).get("height"), 1000)]
    inner = re.sub(r"^.*?<svg[^>]*>", "", txt, count=1, flags=re.S)
    inner = re.sub(r"</svg>\s*$", "", inner, flags=re.S)

    elements = []
    for el in root.iter():
        tag = _local(el.tag)
        if tag in ("svg", "g", "defs", "style", "title", "desc"):
            continue
        a = _attrs(el)
        bx = _bbox_from_attrs(a)
        poly = None
        if tag in ("polygon", "polyline") and a.get("points"):
            poly = _points(a)
            if poly:
                xs = [p[0] for p in poly]
                ys = [p[1] for p in poly]
                bx = [min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)]
        elif tag == "line":
            x1, y1 = _num(a.get("x1")), _num(a.get("y1"))
            x2, y2 = _num(a.get("x2")), _num(a.get("y2"))
            bx = [min(x1, x2), min(y1, y2), abs(x2 - x1), abs(y2 - y1)]
            poly = [[x1, y1], [x2, y2]]
        elif tag in ("circle", "ellipse"):
            cx, cy = _num(a.get("cx")), _num(a.get("cy"))
            rx = _num(a.get("r")) or _num(a.get("rx"))
            ry = _num(a.get("r")) or _num(a.get("ry"))
            bx = [cx - rx, cy - ry, 2 * rx, 2 * ry]
        text = "".join(el.itertext()).strip() if tag == "text" else ""
        elements.append({"kind": a.get("data-kind"), "tag": tag, "bbox": bx,
                         "poly": poly, "attrs": a, "text": text})
    return elements, inner, canvas


def _guess_kind(e):
    """无 data-kind 时按文字关键词 + 几何启发兜底"""
    s = (e["text"] or "") + " " + e["attrs"].get("data-label", "")
    for pat, k in KEYWORDS:
        if re.search(pat, s):
            return k
    return None


def _polygon_area(poly):
    if not poly or len(poly) < 3:
        return 0.0
    return abs(sum(poly[i][0] * poly[(i + 1) % len(poly)][1] -
                   poly[(i + 1) % len(poly)][0] * poly[i][1]
                   for i in range(len(poly))) / 2.0)


def build_sketch(elements, source, source_type, width_mm=None, depth_mm=None):
    """把 SVG 元素归集成 sketch.json（含换算、标定、判定、自检）"""
    tagged = [e for e in elements if e["kind"]]
    # 无标注图：按几何启发补 kind
    untagged_rects = [e for e in elements if not e["kind"] and e["bbox"]
                      and e["bbox"][2] > 20 and e["bbox"][3] > 20]
    guessed = False
    if not tagged:
        for e in elements:
            k = _guess_kind(e)
            if not k:
                continue
            # 文字标签没有矩形，不能冒充几何要素；只保留 gate/road 这类点状线索
            if not e["bbox"] and k in ("site", "building", "annex", "zone"):
                continue
            e["kind"] = k
            tagged.append(e)
        # 最大闭合框 = site；房屋取「界内明显内缩、面积最大」的矩形，避免把贴边分区误判为主楼
        if untagged_rects and not any(e["kind"] == "site" and e["bbox"] for e in tagged):
            biggest = max(untagged_rects, key=lambda z: z["bbox"][2] * z["bbox"][3])
            biggest["kind"] = "site"
            tagged.append(biggest)
            sx, sy, sw, sh = biggest["bbox"]
            if not any(e["kind"] == "building" and e["bbox"] for e in tagged):
                cands = [e for e in untagged_rects if e is not biggest
                         and e["bbox"][0] > sx + 0.02 * sw
                         and e["bbox"][2] < 0.95 * sw
                         and e["bbox"][3] > 0.08 * sh]
                if cands:
                    second = max(cands, key=lambda z: z["bbox"][2] * z["bbox"][3])
                    second["kind"] = "building"
                    tagged.append(second)
        guessed = True
        elements = tagged
    else:
        elements = tagged

    sites = [e for e in elements if e["kind"] == "site" and e["bbox"]]
    buildings = [e for e in elements if e["kind"] == "building" and e["bbox"]]

    # --- 宅基地 bbox ---
    if sites:
        s = max(sites, key=lambda z: z["bbox"][2] * z["bbox"][3])
        x0, y0, w, h = s["bbox"]
        site_poly = s["poly"] or [[x0, y0], [x0 + w, y0], [x0 + w, y0 + h], [x0, y0 + h]]
    else:
        x0, y0, w, h = 0.0, 0.0, 0.0, 0.0
        site_poly = []

    issues = []

    # --- 比例标定 ---
    dims = []
    for e in elements:
        if e["kind"] == "dim" and e["attrs"].get("data-mm"):
            mm = _num(e["attrs"]["data-mm"])
            ref = e["attrs"].get("data-ref", "w")
            dims.append({"label": e["text"] or e["attrs"].get("data-mm"),
                         "mm": mm, "ref": ref, "confidence": "high"})
    scales = []
    for d in dims:
        base = w if d["ref"] == "w" else h
        if base > 0:
            scales.append(d["mm"] / base)
    if scales:
        scale = sum(scales) / len(scales)
        mode = "A"
        note = "按草图尺寸标注标定：%s" % ", ".join("%s=%dmm" % (d["label"], d["mm"]) for d in dims)
        if max(scales) - min(scales) > 0.05 * scale:
            issues.append({"level": "WARN", "code": "DIM_CONFLICT",
                           "msg": "多处尺寸标注推出的比例不一致（%.1f~%.1f mm/px），以用户口述实测为准"
                                  % (min(scales), max(scales))})
    elif width_mm or depth_mm:
        scale = (width_mm / w) if width_mm else (depth_mm / h)
        mode = "B"
        note = "按用户实测 %s 反推比例" % ("面宽" if width_mm else "进深")
    else:
        scale = None
        mode = "C"
        note = "无标注、无实测：仅保留归一化拓扑，禁止写绝对尺寸"
        issues.append({"level": "WARN", "code": "NO_SCALE",
                       "msg": "C 档：未写绝对尺寸，必须先补 Q1 实测宽深才能导出 spec"})

    y_bottom = y0 + h

    def mm_rect(bx):
        if scale is None or not bx:
            return None
        return {"x": round((bx[0] - x0) * scale),
                "y": round((y_bottom - (bx[1] + bx[3])) * scale),
                "w": round(bx[2] * scale), "d": round(bx[3] * scale),
                "assumed": True}

    def norm_rect(bx):
        if not bx or not w or not h:
            return None
        return [round((bx[0] - x0) / w, 4), round((y_bottom - (bx[1] + bx[3])) / h, 4),
                round(bx[2] / w, 4), round(bx[3] / h, 4)]

    # --- 房屋 ---
    building = None
    if buildings:
        b = max(buildings, key=lambda z: z["bbox"][2] * z["bbox"][3])
        building = {"bbox_px": [round(v, 1) for v in b["bbox"]],
                    "bbox_norm": norm_rect(b["bbox"]), "bbox_mm": mm_rect(b["bbox"]),
                    "confidence": "medium" if guessed else "high",
                    "label": b["attrs"].get("data-label") or b["text"] or "主楼"}
    else:
        issues.append({"level": "FAIL", "code": "NO_BUILDING",
                       "msg": "未找到房屋主体轮廓（Mode B 合格线之一）"})

    # --- 配房 ---
    annex = []
    for e in elements:
        if e["kind"] != "annex" or not e["bbox"]:
            continue
        uses = [u.strip() for u in e["attrs"].get("data-uses", "").split(",") if u.strip()]
        annex.append({"bbox_px": [round(v, 1) for v in e["bbox"]],
                      "bbox_mm": mm_rect(e["bbox"]), "uses": uses or ["工具房"],
                      "confidence": "medium" if guessed else "high",
                      "label": e["attrs"].get("data-label") or e["text"] or "配房"})

    # --- 分区 ---
    zones = []
    for e in elements:
        if e["kind"] != "zone" or not e["bbox"]:
            continue
        zt = e["attrs"].get("data-type") or "yard"
        if zt not in ZONE_TYPES:
            issues.append({"level": "FAIL", "code": "BAD_ZONE_TYPE",
                           "msg": "未知分区类型 %s（须落在 spec zones 枚举内）" % zt})
            continue
        bx = list(e["bbox"])
        mr = mm_rect(bx)
        if zt in POINT_MIN_MM and mr and (mr["w"] < POINT_MIN_MM[zt] or mr["d"] < POINT_MIN_MM[zt]):
            mx, my = mr["x"] + mr["w"] / 2, mr["y"] + mr["d"] / 2
            s = POINT_MIN_MM[zt]
            mr = {"x": round(mx - s / 2), "y": round(my - s / 2),
                  "w": s, "d": s, "assumed": True}
        zones.append({"type": zt, "name": e["attrs"].get("data-name") or e["text"] or zt,
                      "bbox_px": [round(v, 1) for v in bx], "bbox_mm": mr,
                      "confidence": "medium" if guessed else "high"})

    # --- 院门 ---
    gate = None
    for e in elements:
        if e["kind"] != "gate" or not e["bbox"]:
            continue
        bx = e["bbox"]
        cx, cy = bx[0] + bx[2] / 2, bx[1] + bx[3] / 2
        dist = {"s": abs(cy - (y0 + h)), "n": abs(cy - y0),
                "w": abs(cx - x0), "e": abs(cx - (x0 + w))}
        side = e["attrs"].get("data-side") or min(dist, key=dist.get)
        ratio = ((cx - x0) / w) if side in ("s", "n") else ((cy - y0) / h)
        ratio = max(0.0, min(1.0, ratio))
        pos = "left" if ratio < 1 / 3 else ("right" if ratio > 2 / 3 else "middle")
        cmm = [round((cx - x0) * scale), round((y_bottom - cy) * scale)] if scale else None
        gate = {"side": side, "center_px": [round(cx, 1), round(cy, 1)],
                "center_mm": cmm, "center_ratio": round(ratio, 3),
                "gate_pos": pos, "width_mm": 3000,
                "confidence": "medium" if guessed else "high",
                "note": "缺口中心在 %s 侧 %s，约 %.0f%%" % (side, pos, ratio * 100)}
        break
    if not gate:
        issues.append({"level": "WARN", "code": "NO_GATE",
                       "msg": "未识别院门，须补问 Q11（院门位置）"})

    # --- 道路 / 指北 ---
    road_side, road_conf = None, "missing"
    for e in elements:
        if e["kind"] != "road":
            continue
        side = e["attrs"].get("data-side")
        if not side and e["bbox"]:
            cx, cy = e["bbox"][0] + e["bbox"][2] / 2, e["bbox"][1] + e["bbox"][3] / 2
            dist = {"s": abs(cy - (y0 + h)), "n": abs(cy - y0),
                    "w": abs(cx - x0), "e": abs(cx - (x0 + w))}
            side = min(dist, key=dist.get)
        if side:
            road_side = side
            road_conf = "medium" if guessed else "high"
            break
    if not road_side:
        road_side = "s"
        road_conf = "low"
        issues.append({"level": "WARN", "code": "NO_ROAD",
                       "msg": "未识别临路侧，默认南侧 s；P3 须口头确认"})
    north = "up"
    for e in elements:
        if e["kind"] == "north":
            t = (e["text"] or "").upper()
            if "S" in t or "下" in t:
                north = "down"
            elif "E" in t or "右" in t:
                north = "right"
            elif "W" in t or "左" in t:
                north = "left"
            break

    # --- 形状 / 尺寸 ---
    poly_area = _polygon_area(site_poly) if site_poly else 0.0
    irregular = bool(poly_area and abs(poly_area - w * h) > 0.05 * w * h)
    if irregular:
        issues.append({"level": "WARN", "code": "IRREGULAR_SITE",
                       "msg": "异形宅基地（外接框与边界面积差 >5%），须补问 Q3 四边长度"})
    site_mm = None
    if scale:
        site_mm = {"width": round(w * scale), "depth": round(h * scale), "assumed": True}
        if width_mm and abs(site_mm["width"] - width_mm) > 0.05 * width_mm:
            issues.append({"level": "WARN", "code": "DIM_CONFLICT",
                           "msg": "草图标注面宽 %d mm 与用户实测 %d mm 不符，以实测为准"
                                  % (site_mm["width"], width_mm)})
        if depth_mm and abs(site_mm["depth"] - depth_mm) > 0.05 * depth_mm:
            issues.append({"level": "WARN", "code": "DIM_CONFLICT",
                           "msg": "草图标注进深 %d mm 与用户实测 %d mm 不符，以实测为准"
                                  % (site_mm["depth"], depth_mm)})
    if w <= 0 or h <= 0:
        issues.append({"level": "FAIL", "code": "NO_SITE",
                       "msg": "未找到唯一宅基地边界（Mode B 合格线之一）"})

    # --- 越界 / 比例失真 / 分区重叠 ---
    if building and building["bbox_mm"] and site_mm:
        b = building["bbox_mm"]
        W, D = site_mm["width"], site_mm["depth"]
        if b["x"] < -50 or b["y"] < -50 or b["x"] + b["w"] > W + 50 or b["y"] + b["d"] > D + 50:
            issues.append({"level": "FAIL", "code": "BUILDING_OUTSIDE",
                           "msg": "房屋轮廓超出宅基地边界"})
        cover = (b["w"] * b["d"]) / max(W * D, 1)
        if cover > 0.70 or cover < 0.15:
            issues.append({"level": "WARN", "code": "SCALE_DISTORT",
                           "msg": "房屋占地率 %.1f%% 偏离常见区间 15~70%%，手绘比例可能失真，须口头确认" % (cover * 100)})
    for i, a in enumerate(zones):
        for b in zones[i + 1:]:
            if not a["bbox_mm"] or not b["bbox_mm"]:
                continue
            A, B = a["bbox_mm"], b["bbox_mm"]
            iw = max(0, min(A["x"] + A["w"], B["x"] + B["w"]) - max(A["x"], B["x"]))
            ih = max(0, min(A["y"] + A["d"], B["y"] + B["d"]) - max(A["y"], B["y"]))
            mn = min(A["w"] * A["d"], B["w"] * B["d"])
            # 停车位画在院坝内属正常嵌套（重叠 ≥80% 小面积）不报警；部分重叠才可疑
            if mn > 0 and 0.2 * mn < iw * ih < 0.8 * mn:
                issues.append({"level": "WARN", "code": "ZONE_OVERLAP",
                               "msg": "分区「%s」与「%s」部分重叠 >20%%，请核对边界" %
                                      (a["name"], b["name"])})
    if gate and road_side and gate["side"] != road_side:
        issues.append({"level": "WARN", "code": "BAD_GATE",
                       "msg": "院门在 %s 侧，但临路侧识别为 %s；请确认门是否开在不临路一侧"
                              % (gate["side"], road_side)})

    # --- 形制判定 ---
    typology = {"code": "unknown", "name": "未判定", "confidence": "low",
                "note": "仅作 P2 比选起点，不锁定"}
    if building and building["bbox_mm"] and site_mm:
        b = building["bbox_mm"]
        W, D = site_mm["width"], site_mm["depth"]
        gaps = {"s": b["y"], "n": D - (b["y"] + b["d"]),
                "w": b["x"], "e": W - (b["x"] + b["w"])}
        if gaps["s"] >= 4500 and gaps["n"] >= 3500:
            code, name = "T4", "前后双院"
        elif gaps["s"] >= 4500 and gaps["n"] < 3500:
            code, name = "T1", "前院式"
        elif gaps["n"] >= 3500 and gaps["s"] < 3000:
            code, name = "T2", "后院式"
        elif (gaps["w"] >= 3500 or gaps["e"] >= 3500) and gaps["s"] + gaps["n"] < 5000:
            code, name = "T3", "侧院式"
        elif len(annex) >= 1 and (gaps["w"] >= 3000 or gaps["e"] >= 3000):
            code, name = "T5", "合院式（含配房围合）"
        else:
            code, name = "unknown", "未判定"
        typology = {"code": code, "name": name, "gaps_mm": {k: round(v) for k, v in gaps.items()},
                    "confidence": "medium", "note": "仅作 P2 比选起点，不锁定"}

    if guessed:
        issues.append({"level": "WARN", "code": "LOW_CONFIDENCE",
                       "msg": "SVG 无 data-kind 标注，要素按几何/关键词推断，全部置信度降为 medium"})
        if not zones:
            issues.append({"level": "WARN", "code": "ZONES_MANUAL",
                           "msg": "无标注草图不自动识别庭院分区，请按 sketch-schema.md 人工补填 zones[]"})
    if not any(i["level"] == "FAIL" for i in issues):
        issues.append({"level": "PASS", "code": "SKETCH_OK",
                       "msg": "宅基地 / 房屋边界合法，分区类型合规" +
                              ("（C 档仅拓扑，未校验绝对尺寸）" if scale is None else "")})

    missing = ["neighbors", "budget", "family", "rooms", "style", "customs", "build"]
    if not gate:
        missing.append("gate")
    if scale is None:
        missing.append("site_measured")

    return {
        "meta": {"mode": "sketch", "source": os.path.abspath(source),
                 "source_type": source_type, "date": date.today().isoformat(),
                 "scale_mode": mode, "scale_mm_per_px": round(scale, 4) if scale else None,
                 "scale_note": note, "north": north,
                 "north_confidence": "medium" if north != "up" else "low",
                 "image_px": None},
        "site_poly_px": [[round(p[0], 1), round(p[1], 1)] for p in site_poly],
        "site_bbox_px": [round(x0, 1), round(y0, 1), round(w, 1), round(h, 1)],
        "site_mm": site_mm, "shape": "irregular" if irregular else "rect",
        "road_side": road_side, "road_confidence": road_conf,
        "dimensions": dims, "building": building, "annex": annex,
        "zones": zones, "gate": gate, "typology": typology,
        "issues": issues, "missing": missing, "confirmed": False,
    }


# ---------------------------------------------------------------- 复核图
C_SITE, C_BLD, C_ZONE, C_GATE, C_ANNEX = "#1d4ed8", "#dc2626", "#059669", "#ea580c", "#7c3aed"


def make_overlay(sketch, source):
    """在原草图上叠加识读结果，产出人工确认门用的复核图"""
    txt = open(source, encoding="utf-8").read()
    m = re.search(r"<svg[^>]*viewBox=\"([^\"]+)\"", txt)
    vb = m.group(1) if m else "0 0 1000 1000"
    v = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", vb)]
    vx, vy, vw, vh = (v + [0, 0, 1000, 1000])[:4]
    inner = re.sub(r"^.*?<svg[^>]*>", "", txt, count=1, flags=re.S)
    inner = re.sub(r"</svg>\s*$", "", inner, flags=re.S)
    W, H = int(vw * 1.45), int(vh * 1.06)
    rx = vw + 30

    def rect_px(bx, color, dash="", lw=2.2, label=""):
        if not bx:
            return ""
        s = ('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" fill="none" '
             'stroke="%s" stroke-width="%.1f" %s/>' %
             (bx[0], bx[1], bx[2], bx[3], color, lw,
              ('stroke-dasharray="%s"' % dash) if dash else ""))
        if label:
            s += ('<text x="%.1f" y="%.1f" font-size="13" fill="%s" '
                  'font-family="sans-serif">%s</text>' %
                  (bx[0] + 4, bx[1] + 16, color, label))
        return s

    g = []
    sb = sketch["site_bbox_px"]
    g.append(rect_px(sb, C_SITE, lw=3.0, label="宅基地边界"))
    b = sketch["building"]
    if b:
        g.append(rect_px(b["bbox_px"], C_BLD, lw=2.6, label="房屋主体"))
    for a in sketch["annex"]:
        g.append(rect_px(a["bbox_px"], C_ANNEX, dash="6,4", label=a["label"]))
    for z in sketch["zones"]:
        g.append(rect_px(z["bbox_px"], C_ZONE, dash="5,4", lw=1.6))
    gt = sketch["gate"]
    if gt:
        cx, cy = gt["center_px"]
        g.append('<circle cx="%.1f" cy="%.1f" r="11" fill="none" stroke="%s" stroke-width="3"/>'
                 % (cx, cy, C_GATE))
        g.append('<text x="%.1f" y="%.1f" font-size="13" fill="%s" font-family="sans-serif">院门</text>'
                 % (cx + 14, cy - 12, C_GATE))

    lines = [
        ("识读结论", 19, "#111827", True),
    ]
    sm = sketch["site_mm"]
    lines.append(("比例标定：%s 档%s" % (sketch["meta"]["scale_mode"],
                  "（%.1f mm/px）" % sketch["meta"]["scale_mm_per_px"]
                  if sketch["meta"]["scale_mm_per_px"] else "（仅拓扑）"), 14, "#374151", False))
    lines.append(("宅基地：%s" % ("%d × %d mm（assumed）" % (sm["width"], sm["depth"]) if sm
                  else "尺寸待实测，只保留拓扑"), 14, "#374151", False))
    if b and b["bbox_mm"]:
        bm = b["bbox_mm"]
        lines.append(("房屋轮廓：%.1f × %.1f m，位于 %s" %
                      (bm["w"] / 1000, bm["d"] / 1000, "地块中北侧" if bm["y"] > 6000 else "地块南侧"),
                      14, "#374151", False))
    lines.append(("庭院形制：%s %s" % (sketch["typology"]["code"], sketch["typology"]["name"]),
                  14, "#374151", False))
    if gt:
        lines.append(("院门：%s 侧 · %s（%.0f%%）· 宽 %d mm" %
                      (gt["side"], gt["gate_pos"], gt["center_ratio"] * 100, gt["width_mm"]),
                      14, "#374151", False))
    lines.append(("临路侧：%s（置信度 %s）｜指北：%s" %
                  (sketch["road_side"], sketch["road_confidence"], sketch["meta"]["north"]),
                  14, "#374151", False))
    lines.append(("分区 %d 个｜配房 %d 个" % (len(sketch["zones"]), len(sketch["annex"])),
                  14, "#374151", False))
    lines.append(("", 10, "#fff", False))
    lines.append(("自检", 16, "#111827", True))
    for it in sketch["issues"][:8]:
        col = "#dc2626" if it["level"] == "FAIL" else ("#b45309" if it["level"] == "WARN" else "#059669")
        lines.append(("%s %s：%s" % (it["level"], it["code"], it["msg"][:26]), 12.5, col, False))
    lines.append(("", 10, "#fff", False))
    lines.append(("⚠ 请逐项核对", 16, "#dc2626", True))
    for t in ["蓝=宅基地　红=房屋　绿虚=庭院分区", "紫虚=配房　橙圈=院门",
              "所有尺寸均为草图推定，assumed: true", "确认前不得导出 spec.json",
              "草图尺寸不能替代现场实测"]:
        lines.append((t, 13, "#b91c1c", False))

    ty = 40
    for t, fs, col, bold in lines:
        if t:
            g.append('<text x="%d" y="%d" font-size="%s" fill="%s" font-family="sans-serif" %s>%s</text>'
                     % (rx, ty, fs, col, 'font-weight="bold"' if bold else "",
                        t.replace("&", "&amp;").replace("<", "&lt;")))
        ty += fs + 9

    return ('<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" '
            'viewBox="0 0 %d %d" font-family="sans-serif">'
            '<rect width="%d" height="%d" fill="#ffffff"/>'
            '<rect x="%d" y="20" width="%d" height="%d" fill="#f9fafb" stroke="#d1d5db"/>'
            '<g opacity="0.45">%s</g><g>%s</g>'
            '<text x="30" y="%d" font-size="15" fill="#111827" font-family="sans-serif">'
            '草图识读复核图 · Mode B · 未经确认不得出图</text></svg>'
            % (W, H, W, H, W, H, rx, W - rx - 30, vh, inner, "".join(g), vh + 24))


# ---------------------------------------------------------------- 报告 / 导出
def make_report(sk):
    L = ["# 草图识读报告（Mode B）", "",
         "> 输入：`%s`（%s）｜比例标定：**%s 档**｜生成日期：%s" %
         (os.path.basename(sk["meta"]["source"]), sk["meta"]["source_type"],
          sk["meta"]["scale_mode"], sk["meta"]["date"]), "",
         "> ⚠ 所有由草图推得的尺寸均为 `source: sketch` + `assumed: true`，**不能替代现场实测**。", "",
         "## 一、识读结论", "",
         "| 项 | 结论 | 置信度 |", "|---|---|---|"]
    sm = sk["site_mm"]
    L.append("| 宅基地 | %s | %s |" %
             ("%d × %d mm（%.1f × %.1f m）" % (sm["width"], sm["depth"],
              sm["width"] / 1000, sm["depth"] / 1000) if sm else "仅拓扑，无绝对尺寸", "assumed"))
    L.append("| 形状 / 临路 | %s / %s 侧 | %s |" %
             (sk["shape"], sk["road_side"], sk["road_confidence"]))
    b = sk["building"]
    if b and b["bbox_mm"]:
        bm = b["bbox_mm"]
        L.append("| 房屋主体 | x=%d y=%d，%.1f × %.1f m | %s |" %
                 (bm["x"], bm["y"], bm["w"] / 1000, bm["d"] / 1000, b["confidence"]))
    L.append("| 庭院形制 | %s %s（仅比选起点） | %s |" %
             (sk["typology"]["code"], sk["typology"]["name"], sk["typology"]["confidence"]))
    g = sk["gate"]
    L.append("| 院门 | %s | %s |" %
             ("%s 侧 · %s · 中心 %.0f%% · 宽 %d mm" %
              (g["side"], g["gate_pos"], g["center_ratio"] * 100, g["width_mm"])
              if g else "未识别，须补问 Q11", g["confidence"] if g else "missing"))
    L.append("| 庭院分区 | %d 个：%s | — |" %
             (len(sk["zones"]), "、".join(z["name"] for z in sk["zones"]) or "无"))
    L.append("| 配房 | %d 个 | — |" % len(sk["annex"]))
    L += ["", "## 二、自检", "", "| 级别 | 编号 | 内容 |", "|---|---|---|"]
    for it in sk["issues"]:
        L.append("| %s | %s | %s |" % (it["level"], it["code"], it["msg"]))
    nf = sum(1 for i in sk["issues"] if i["level"] == "FAIL")
    nw = sum(1 for i in sk["issues"] if i["level"] == "WARN")
    L += ["", "**FAIL %d / WARN %d**。有 FAIL 时不得进入确认门与出图。" % (nf, nw), "",
          "## 三、草图已代答 / 仍须补问", "",
          "- **已代答**：Q3 形状与临路侧、Q8 停车、Q8b 配房、Q9/Q10 院子用途与前后、Q11 院门、Q12 化粪池/井/树、Q13 占地。",
          "- **仍须补问**（一次一问）：" + "、".join(q for q, _ in MUST_ASK) + "。",
          "- 裁剪明细见 `references/question-ladder.md` §草图模式题目裁剪。", "",
          "## 四、待实测确认清单", "",
          "1. 宅基地四边实测尺寸（当前 `assumed: true`，由草图推定）",
          "2. 当地宅基地面积上限、退界与层数限值",
          "3. 四邻墙高、距离与窗对窗情况",
          "4. 化粪池 / 水井现场位置与间距", "",
          "## 五、确认门", "",
          "- 复核图：`sketch-overlay.svg`（蓝=宅基地、红=房屋、绿虚=分区、紫虚=配房、橙圈=院门）。",
          "- 请用户逐项确认「宅基地 __×__、房子在 __、院子是 __ 院、院门在 __ 侧偏 __」。",
          "- 确认后执行 `sketch_parse.py confirm --sketch-json sketch.json`；未确认时 `export` 拒绝导出（退出码 3）。", "",
          "> 本图为 L0 方案级示意，未做地勘、实测与结构计算，不得用于施工、报建或审图。"]
    return "\n".join(L) + "\n"


def build_site(sk):
    """sketch.json → spec.json 的 site 层"""
    sm = sk["site_mm"]
    if not sm:
        raise ValueError("C 档（无比例标定）：禁止导出绝对尺寸；请先补 Q1 实测宽深")
    W, D = sm["width"], sm["depth"]
    site = {"width": W, "depth": D,
            "setback": {"n": 0, "s": 0, "e": 0, "w": 0},
            "road": {"side": sk["road_side"], "name": "村道"},
            "fence": {"t": 240, "h": 2200}, "zones": []}
    g = sk["gate"]
    if g:
        gate = {"side": g["side"], "w": g["width_mm"], "h": 2400}
        if g["side"] in ("s", "n"):
            gate["x"] = round(g["center_ratio"] * W)
        else:
            gate["y"] = round((1 - g["center_ratio"]) * D)
        site["fence"]["gate"] = gate
    for z in sk["zones"]:
        r = z["bbox_mm"]
        if not r:
            continue
        site["zones"].append({"name": z["name"], "type": z["type"],
                              "x": r["x"], "y": r["y"], "w": r["w"], "d": r["d"]})
    if sk["annex"]:
        a = sk["annex"][0]["bbox_mm"]
        if a:
            site["annex"] = {"name": "配房", "x": a["x"], "y": a["y"],
                             "w": a["w"], "d": a["d"], "h": 3000,
                             "uses": sk["annex"][0]["uses"],
                             "note": "由草图识别；服务功能是否移出主楼须复核"}
    return site


def make_ask_list(sk):
    L = ["# 草图模式 · 补问清单", "",
         "> 一次只问一个问题，每题带选项 + 推荐默认；答完立即落 `answers.json` 并报进度。",
         "> 草图已代答 Q3/Q8/Q8b/Q10/Q11/Q12、部分代答 Q9 与 Q13（占地），下列题目**不可省略**。", "",
         "| 题号 | 必问内容 |", "|---|---|"]
    for q, t in MUST_ASK:
        L.append("| %s | %s |" % (q, t))
    extra = []
    if not sk["gate"]:
        extra.append(("Q11", "草图未画院门：门在临路侧哪一段、从门到堂屋门是否一眼望穿"))
    if sk["road_confidence"] == "low":
        extra.append(("Q3", "复核：图上方是否为北、临路是否确在南侧"))
    if sk["shape"] == "irregular":
        extra.append(("Q3b", "异形地块四边长度与夹角"))
    if sk["meta"]["north_confidence"] != "high":
        extra.append(("Q0", "指北针方向确认（默认图上=北）"))
    if extra:
        L += ["", "## 因识读缺口追加", "", "| 题号 | 内容 |", "|---|---|"]
        for q, t in extra:
            L.append("| %s | %s |" % (q, t))
    L += ["", "## 可跳过", "", "- " + "、".join(SKIP_ASK) + "（草图已给出或由功能清单直报制合并）。",
          "- Q16 在功能清单直报制下本就跳过；R2 整轮由草图承担。", "",
          "预计补问 **%d 题**（问答模式 15–20 题）。P2 三方案比选仍不可跳过："
          "给「按草图原样 / 优化院门与车位 / 换一种形制」三案对照表。" % (len(MUST_ASK) + len(extra))]
    return "\n".join(L) + "\n"


# ---------------------------------------------------------------- CLI
def _save(path, data, text=False):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(data if text else json.dumps(data, ensure_ascii=False, indent=2))


def main():
    ap = argparse.ArgumentParser(description="草图识读结构化（Mode B）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("parse", help="矢量草图 → sketch.json + 复核图 + 报告")
    p.add_argument("--sketch", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--width", type=float, help="实测面宽 mm（B 档标定）")
    p.add_argument("--depth", type=float, help="实测进深 mm（B 档标定）")

    p = sub.add_parser("confirm", help="人工确认复核图后置 confirmed=true")
    p.add_argument("--sketch-json", required=True)
    p.add_argument("--note", default="")

    p = sub.add_parser("export", help="导出 site 层 / spec / 补问清单")
    p.add_argument("--sketch-json", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--base-spec", help="可选：完整 spec 模板，替换其中的 site 层")
    p.add_argument("--answers", help="可选：answers.json，仅用于写入审计信息")

    args = ap.parse_args()

    if args.cmd == "parse":
        if not os.path.isfile(args.sketch):
            print("ERROR: 草图文件不存在 %s" % args.sketch, file=sys.stderr)
            return 2
        els, _, canvas = parse_svg(args.sketch)
        src_type = "svg_auto" if any(e["kind"] for e in els) else "svg_assisted"
        sk = build_sketch(els, args.sketch, src_type, args.width, args.depth)
        sk["meta"]["image_px"] = [int(canvas[0]), int(canvas[1])]
        out = args.out
        os.makedirs(out, exist_ok=True)
        _save(os.path.join(out, "sketch.json"), sk)
        _save(os.path.join(out, "sketch-overlay.svg"), make_overlay(sk, args.sketch), text=True)
        _save(os.path.join(out, "sketch-report.md"), make_report(sk), text=True)
        nf = sum(1 for i in sk["issues"] if i["level"] == "FAIL")
        nw = sum(1 for i in sk["issues"] if i["level"] == "WARN")
        print("PARSE OK  mode=%s scale=%s 形制=%s %s | FAIL %d / WARN %d"
              % (sk["meta"]["scale_mode"], sk["meta"]["scale_mm_per_px"],
                 sk["typology"]["code"], sk["typology"]["name"], nf, nw))
        print("  → %s" % os.path.join(out, "sketch.json"))
        print("  → %s" % os.path.join(out, "sketch-overlay.svg"))
        print("  → %s" % os.path.join(out, "sketch-report.md"))
        if nf:
            print("  存在 FAIL，请修正草图或补标注后再走确认门")
        return 0

    if args.cmd == "confirm":
        if not os.path.isfile(args.sketch_json):
            print("ERROR: 找不到 %s" % args.sketch_json, file=sys.stderr)
            return 2
        sk = json.load(open(args.sketch_json, encoding="utf-8"))
        if any(i["level"] == "FAIL" for i in sk["issues"]):
            print("ERROR: 存在 FAIL，不得确认", file=sys.stderr)
            return 2
        sk["confirmed"] = True
        sk["meta"]["confirmed_at"] = date.today().isoformat()
        if args.note:
            sk["meta"]["confirm_note"] = args.note
        _save(args.sketch_json, sk)
        print("CONFIRMED  %s" % args.sketch_json)
        return 0

    if args.cmd == "export":
        sk = json.load(open(args.sketch_json, encoding="utf-8"))
        if not sk.get("confirmed"):
            print("ERROR: 复核图尚未经用户确认（confirmed=false）。"
                  "请先执行 confirm 子命令。", file=sys.stderr)
            return 3
        try:
            site = build_site(sk)
        except ValueError as e:
            print("ERROR: %s" % e, file=sys.stderr)
            return 3
        out = args.out
        os.makedirs(out, exist_ok=True)
        _save(os.path.join(out, "site-from-sketch.json"), site)
        _save(os.path.join(out, "ask-list.md"), make_ask_list(sk), text=True)
        if args.base_spec and os.path.isfile(args.base_spec):
            spec = json.load(open(args.base_spec, encoding="utf-8"))
            spec["site"] = site
            if args.answers and os.path.isfile(args.answers):
                ans = json.load(open(args.answers, encoding="utf-8"))
                spec.setdefault("project", {})["intake"] = "sketch+answers"
                if isinstance(ans.get("house"), dict) and ans["house"].get("style"):
                    spec["style"] = {"name": ans["house"]["style"]}
            spec.setdefault("project", {})["sketch_note"] = (
                "site 层由草图推定（assumed: true）；floors 层沿用模板，须按补问清单重排")
            _save(os.path.join(out, "spec-from-sketch.json"), spec)
            print("  → %s" % os.path.join(out, "spec-from-sketch.json"))
        b = sk["building"]["bbox_mm"] if sk["building"] else None
        print("EXPORT OK  site %d×%d mm | zones %d | gate %s | 补问 %d 题"
              % (site["width"], site["depth"], len(site["zones"]),
                 site["fence"].get("gate", {}).get("side", "无"),
                 len(MUST_ASK)))
        if b:
            print("  房屋轮廓 %.1f×%.1f m @ (%d,%d) —— 作为下游排房间的边界约束，不直接写进 floors"
                  % (b["w"] / 1000, b["d"] / 1000, b["x"], b["y"]))
        print("  → %s" % os.path.join(out, "site-from-sketch.json"))
        print("  → %s" % os.path.join(out, "ask-list.md"))
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
