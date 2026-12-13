#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""庭院外观图出图器（rural-villa-exterior）

从二维方案的 spec.json（地块 / 院墙 / 院门 / 分区 / 配房 / 逐层轮廓与门窗）推导三维体量，
叠加 facade.json 的外装材质与颜色，出四张图：

  view-axon.svg     鸟瞰外观（全院 + 主楼 + 配房 + 院墙院门）
  view-street.svg   街景人视（院门、院墙、主楼探出）
  view-facade.svg   正立面材料标注图（层高、洞口、材料编号）
  palette.svg       材质板（色块 + 名称 + 色号 + 参考单价）
  materials.csv     材料用量与造价估算
  report.md         外装自检（明度对比、材质数、造价、构造提醒）
  prompt.txt        给 AI 图像模型的写实效果图提示词
  sheet.html        打印稿

只用标准库；不修改二维方案，不碰平面。
"""

import argparse
import json
import math
import os
import sys

# ---------------------------------------------------------------- 颜色

def _rgb(c):
    c = c.strip().lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


def _hex(r, g, b):
    return "#%02x%02x%02x" % (max(0, min(255, int(round(r)))),
                              max(0, min(255, int(round(g)))),
                              max(0, min(255, int(round(b)))))


def shade(c, f):
    """f<1 变暗，f>1 变亮（toward white）"""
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
    """相对明度 0-100（近似感知亮度）"""
    r, g, b = _rgb(c)
    return 100.0 * (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255.0


def contrast(a, b):
    return abs(lum(a) - lum(b))


# ---------------------------------------------------------------- 预设

PRESETS = {
    "现代简约": {
        "style": "现代简约",
        "wall": {"material": "仿石漆（水包水）", "color": "#F2EEE5", "color_name": "暖白",
                 "unit_price": 110, "note": "光滑面，15–20 年"},
        "base": {"material": "深灰花岗岩", "color": "#5C6064", "h": 450, "unit_price": 350,
                 "note": "勒脚，压住房子"},
        "accent": {"material": "木纹铝板", "color": "#B08155", "unit_price": 450,
                   "note": "只用在门头与阳台背景"},
        "window": {"material": "断桥铝系统窗", "frame": "#3C4045", "glass": "#93A9B6",
                   "unit_price": 1500, "note": "氟碳深灰，窄框"},
        "roof": {"material": "女儿墙 + 铝板压顶", "color": "#D9D6CF", "cap": "#6E6E6A"},
        "fence": {"material": "砖砌 + 同色仿石漆", "color": "#EAE5DA", "cap": "#8C8880",
                  "h": 2200, "unit_price": 550, "note": "墙是背景"},
        "gate": {"material": "铝艺对开门", "color": "#35383B", "price": 12000, "note": "深灰，细框"},
        "paving": {"material": "石英砖 600×300", "color": "#A8A49B", "joint": "#8E8A82",
                   "unit_price": 200},
        "green": {"tree": "#5D7B48", "tree2": "#729056", "shrub": "#6B8655",
                  "lawn": "#8C9E63", "soil": "#9A8064"},
    },
    "新中式": {
        "style": "新中式",
        "wall": {"material": "仿石漆（水包砂）", "color": "#F3EEE2", "color_name": "米白",
                 "unit_price": 280, "note": "白墙灰瓦"},
        "base": {"material": "青石", "color": "#585C5A", "h": 400, "unit_price": 380,
                 "note": "石砌台基"},
        "accent": {"material": "木格栅（铝木）", "color": "#7A5334", "unit_price": 520,
                   "note": "只做门头/阳台点睛"},
        "window": {"material": "断桥铝 + 木纹转印", "frame": "#4A3A2C", "glass": "#8FA6B0",
                   "unit_price": 1800, "note": "深色框，格子分格"},
        "roof": {"material": "深灰水泥瓦 25–30°", "color": "#4C5054", "cap": "#2F3235"},
        "fence": {"material": "白墙 + 灰瓦压顶", "color": "#F1ECE0", "cap": "#5A5E60",
                  "h": 2200, "unit_price": 650},
        "gate": {"material": "铝艺 + 木饰", "color": "#3A3A38", "price": 16000},
        "paving": {"material": "青石板 + 卵石收边", "color": "#9A9A92", "joint": "#7C7C74",
                   "unit_price": 260},
        "green": {"tree": "#4E6B3E", "tree2": "#637F4B", "shrub": "#5E7A4C",
                  "lawn": "#86985F", "soil": "#8E7558"},
    },
    "宋式": {
        "style": "宋式",
        "wall": {"material": "仿石漆（水包砂）", "color": "#F0EBDE", "color_name": "米白",
                 "unit_price": 280},
        "base": {"material": "石砌台基", "color": "#6A6A62", "h": 450, "unit_price": 400},
        "accent": {"material": "木色枋柱（铝木）", "color": "#5B4230", "unit_price": 600,
                   "note": "檐下枋柱、格栅窗"},
        "window": {"material": "铝包木", "frame": "#5A4433", "glass": "#93A7AD",
                   "unit_price": 2800},
        "roof": {"material": "青灰筒瓦，缓坡", "color": "#565B5C", "cap": "#33383A"},
        "fence": {"material": "白墙 + 木门", "color": "#EFEADC", "cap": "#6E6A62",
                  "h": 2200, "unit_price": 620},
        "gate": {"material": "铝木对开", "color": "#6B4B33", "price": 15000},
        "paving": {"material": "素面石材 + 白砂", "color": "#A5A198", "joint": "#85817A",
                   "unit_price": 280},
        "green": {"tree": "#4C6640", "tree2": "#5F7A4D", "shrub": "#587148",
                  "lawn": "#8B9963", "soil": "#8C7657"},
    },
    "侘寂": {
        "style": "侘寂 / 夯土",
        "wall": {"material": "微水泥", "color": "#C9C2B4", "color_name": "水泥米灰",
                 "unit_price": 320, "note": "必须做抗裂网"},
        "base": {"material": "同色微水泥", "color": "#BDB5A6", "h": 400,
                 "unit_price": 320},
        "accent": {"material": "夯土板", "color": "#B99B79", "unit_price": 380},
        "window": {"material": "断桥铝系统窗", "frame": "#3F3A34", "glass": "#8FA2A6",
                   "unit_price": 1500},
        "roof": {"material": "薄檐 + 石压顶", "color": "#B9B2A4", "cap": "#6B665C"},
        "fence": {"material": "夯土色饰面 + 石压顶", "color": "#C2B6A2", "cap": "#726A5C",
                  "h": 2100, "unit_price": 600},
        "gate": {"material": "实木对开", "color": "#7A5334", "price": 14000},
        "paving": {"material": "水洗石 + 汀步", "color": "#B0A897", "joint": "#938B7C",
                   "unit_price": 220},
        "green": {"tree": "#5A6E45", "tree2": "#6E8053", "shrub": "#64764B",
                  "lawn": "#909A6A", "soil": "#9C8265"},
    },
}

ALIAS = {
    "现代": "现代简约", "现代风": "现代简约", "极简": "现代简约", "现代简约": "现代简约",
    "新中式": "新中式", "中式": "新中式",
    "宋": "宋式", "宋式": "宋式",
    "侘寂": "侘寂", "夯土": "侘寂",
}


def preset(name):
    key = ALIAS.get((name or "").strip(), "现代简约")
    return json.loads(json.dumps(PRESETS[key]))


def merge(base, over):
    """over 覆盖 base（浅合并，字典逐键）"""
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            merge(base[k], v)
        else:
            base[k] = v
    return base


# ---------------------------------------------------------------- 几何

def bbox_walls(walls):
    x1 = min(min(w["x1"], w["x2"]) - w.get("t", 240) / 2.0 for w in walls)
    x2 = max(max(w["x1"], w["x2"]) + w.get("t", 240) / 2.0 for w in walls)
    y1 = min(min(w["y1"], w["y2"]) - w.get("t", 240) / 2.0 for w in walls)
    y2 = max(max(w["y1"], w["y2"]) + w.get("t", 240) / 2.0 for w in walls)
    return x1, y1, x2, y2


def floor_boxes(spec):
    """每层体量：外轮廓 + 标高 + 门窗洞口"""
    out = []
    z = 0
    for f in sorted(spec["floors"], key=lambda x: x["level"]):
        walls = f.get("walls") or []
        if walls:
            x1, y1, x2, y2 = bbox_walls(walls)
        else:
            fp = (f.get("footprint") or [{}])[0]
            x1, y1 = fp.get("x", 0), fp.get("y", 0)
            x2, y2 = x1 + fp.get("w", 0), y1 + fp.get("d", 0)
        h = f.get("height", 3300)
        ops_s, ops_w = [], []
        for d in f.get("doors") or []:
            if d.get("dir") == "h" and abs(d["y"] - y1) < 320:
                ops_s.append({"type": "door", "x": d["x"], "w": d["w"],
                              "z": z, "h": d.get("h", 2100),
                              "kind": d.get("kind", "opening")})
            elif d.get("dir") == "v" and abs(d["x"] - x1) < 320:
                ops_w.append({"type": "door", "x": d["y"], "w": d["w"], "z": z,
                              "h": d.get("h", 2100), "kind": d.get("kind", "opening")})
        for w in f.get("windows") or []:
            if w.get("dir") == "h" and abs(w["y"] - y1) < 320:
                ops_s.append({"type": "win", "x": w["x"], "w": w["w"],
                              "z": z + w.get("sill", 900), "h": w.get("h", 1500)})
            elif w.get("dir") == "v" and abs(w["x"] - x1) < 320:
                ops_w.append({"type": "win", "x": w["y"], "w": w["w"],
                              "z": z + w.get("sill", 900), "h": w.get("h", 1500)})
        out.append({"level": f["level"], "z0": z, "z1": z + h, "h": h,
                    "x1": x1, "y1": y1, "x2": x2, "y2": y2,
                    "ops_s": ops_s, "ops_w": ops_w,
                    "balconies": f.get("balconies") or []})
        z += h
    return out


def fence_segments(site, cut_south=None):
    W, D = site["width"], site["depth"]
    fe = site.get("fence") or {}
    t = fe.get("t", 240)
    h = fe.get("h", 2200)
    gate = fe.get("gate") or {}
    gs = gate.get("side", "s")
    gx = gate.get("x", W / 2)
    gw = gate.get("w", 3000)
    segs = []
    # 南（含门洞）
    if gs == "s":
        if gx - gw / 2 > 0:
            segs.append({"x1": 0, "y1": 0, "x2": gx - gw / 2, "y2": 0, "h": h, "face": "s"})
        if gx + gw / 2 < W:
            segs.append({"x1": gx + gw / 2, "y1": 0, "x2": W, "y2": 0, "h": h, "face": "s"})
    else:
        segs.append({"x1": 0, "y1": 0, "x2": W, "y2": 0, "h": h, "face": "s"})
    segs.append({"x1": 0, "y1": D, "x2": W, "y2": D, "h": h, "face": "n"})
    segs.append({"x1": 0, "y1": 0, "x2": 0, "y2": D, "h": h, "face": "w"})
    segs.append({"x1": W, "y1": 0, "x2": W, "y2": D, "h": h, "face": "e"})
    if cut_south:
        for s in segs:
            if s["face"] == "s":
                s["h"] = cut_south
    return segs, {"t": t, "h": h, "gate": gate, "gx": gx, "gw": gw, "side": gs}


# ---------------------------------------------------------------- 投影

class View:
    def __init__(self, k, m, zs, s, ox, oy):
        self.k, self.m, self.zs, self.s, self.ox, self.oy = k, m, zs, s, ox, oy

    def p(self, x, y, z=0):
        return (self.ox + (x - y) * self.k * self.s,
                self.oy + (-(x + y) * self.m - z * self.zs) * self.s)


def fit_view(kind, site, hmax, W, H, pad_top=70, pad=60, ybase=0, xr=None):
    Wd, Dd = site["width"], site["depth"]
    if kind == "axon":
        k, m, zs = 0.86, 0.50, 0.84
        y0, y1 = 0, Dd
    elif kind == "street":
        k, m, zs = 0.94, 0.20, 1.00
        y0, y1 = -4200, Dd
    else:  # facade：正投影只看 x/z，深度不参与（y 固定在房子南墙）
        k, m, zs = 1.0, 0.0, 1.0
        y0, y1 = ybase, ybase
    # 投影包围体积的 8 个角点求真实范围（xr 可覆盖 x 取值范围，正立面按主楼取景）
    xs = xr if xr is not None else (0, Wd)
    us, vs = [], []
    for x in xs:
        for y in (y0, y1):
            for z in (0, hmax):
                us.append((x - y) * k)
                vs.append(-(x + y) * m - z * zs)
    u0, u1 = min(us), max(us)
    v0, v1 = min(vs), max(vs)
    sw = (W - 2 * pad) / max(1e-6, (u1 - u0))
    sh = (H - pad_top - pad) / max(1e-6, (v1 - v0))
    s = min(sw, sh)
    ox = pad - u0 * s
    oy = (H - pad) - v1 * s
    return View(k, m, zs, s, ox, oy)


# ---------------------------------------------------------------- 画布

FONT = "Microsoft YaHei, PingFang SC, Noto Sans SC, sans-serif"


class Canvas:
    def __init__(self, w, h, view, fac, title, sub=""):
        self.w, self.h, self.v, self.fac = w, h, view, fac
        self.body, self.defs = [], []
        self._n = 0
        self.title, self.sub = title, sub

    def uid(self, p="u"):
        self._n += 1
        return "%s%d" % (p, self._n)

    def add(self, s):
        self.body.append(s)

    def poly(self, pts3, fill="none", stroke="none", sw=1.0, op=1.0, extra=""):
        pts = " ".join("%.1f,%.1f" % self.v.p(*p) for p in pts3)
        self.add('<polygon points="%s" fill="%s" stroke="%s" stroke-width="%.1f" '
                 'opacity="%.2f" %s/>' % (pts, fill, stroke, sw, op, extra))

    def line(self, a, b, stroke="#333", sw=1, dash="", extra=""):
        x1, y1 = self.v.p(*a)
        x2, y2 = self.v.p(*b)
        d = ' stroke-dasharray="%s"' % dash if dash else ""
        self.add('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="%s" '
                 'stroke-width="%.1f"%s %s/>' % (x1, y1, x2, y2, stroke, sw, d, extra))

    def txt(self, x, y, s, size=13, fill="#2b2b2b", anchor="start", weight="400",
            op=1.0, family=FONT, ls=0):
        self.add('<text x="%.1f" y="%.1f" font-family="%s" font-size="%d" fill="%s" '
                 'text-anchor="%s" font-weight="%s" opacity="%.2f" letter-spacing="%s">%s</text>'
                 % (x, y, family, size, fill, anchor, weight, op, ls, esc(s)))

    def screen_txt(self, sx, sy, s, **kw):
        self.add('<text x="%.1f" y="%.1f" font-family="%s" font-size="%d" fill="%s" '
                 'text-anchor="%s" font-weight="%s">%s</text>'
                 % (sx, sy, FONT, kw.get("size", 13), kw.get("fill", "#2b2b2b"),
                    kw.get("anchor", "start"), kw.get("weight", "400"), esc(s)))

    def svg(self):
        return ('<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" '
                'viewBox="0 0 %d %d">\n<defs>%s</defs>\n%s\n</svg>'
                % (self.w, self.h, self.w, self.h, "\n".join(self.defs), "\n".join(self.body)))


def esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


# ---------------------------------------------------------------- 图案 / 渐变

def build_defs(cv, ground=True, wall=True):
    v, fac = cv.v, cv.fac
    M_g = "matrix(%.5f,%.5f,%.5f,%.5f,0,0)" % (v.k * v.s, -v.m * v.s, -v.k * v.s, -v.m * v.s)
    M_w = "matrix(%.5f,%.5f,%.5f,%.5f,0,0)" % (v.k * v.s, -v.m * v.s, 0, -v.zs * v.s)
    pav, joint = fac["paving"]["color"], fac["paving"]["joint"]
    cv.defs.append(
        '<pattern id="pave" width="600" height="300" patternUnits="userSpaceOnUse" '
        'patternTransform="%s"><rect width="600" height="300" fill="%s"/>'
        '<rect x="3" y="3" width="594" height="294" fill="%s"/>'
        '<rect x="303" y="3" width="294" height="294" fill="%s"/></pattern>'
        % (M_g, joint, pav, shade(pav, 0.965)))
    cv.defs.append(
        '<pattern id="pav2" width="400" height="400" patternUnits="userSpaceOnUse" '
        'patternTransform="%s"><rect width="400" height="400" fill="%s"/>'
        '<rect x="4" y="4" width="392" height="392" fill="%s"/></pattern>'
        % (M_g, shade(joint, 0.95), shade(pav, 0.9)))
    cv.defs.append(
        '<pattern id="soil" width="300" height="120" patternUnits="userSpaceOnUse" '
        'patternTransform="%s"><rect width="300" height="120" fill="%s"/>'
        '<path d="M0 30H300M0 74H300" stroke="%s" stroke-width="10" opacity=".55"/></pattern>'
        % (M_g, fac["green"]["soil"], shade(fac["green"]["soil"], 0.8)))
    cv.defs.append(
        '<pattern id="stone" width="600" height="300" patternUnits="userSpaceOnUse" '
        'patternTransform="%s">'
        '<rect width="600" height="300" fill="%s"/>'
        '<path d="M0 100H600M0 200H600M180 0V100M420 100V200M260 200V300" '
        'stroke="%s" stroke-width="5" opacity=".8"/></pattern>'
        % (M_w, shade(cv.fac["base"]["color"], 1.04), shade(cv.fac["base"]["color"], 0.86)))
    cv.defs.append(
        '<pattern id="wood" width="150" height="900" patternUnits="userSpaceOnUse" '
        'patternTransform="%s"><rect width="150" height="900" fill="%s"/>'
        '<path d="M0 0V900M75 0V900" stroke="%s" stroke-width="4" opacity=".55"/>'
        '<path d="M22 0V900M118 0V900" stroke="%s" stroke-width="2" opacity=".3"/></pattern>'
        % (M_w, fac["accent"]["color"], shade(fac["accent"]["color"], 0.8),
           shade(fac["accent"]["color"], 1.15)))
    cv.defs.append(
        '<linearGradient id="glass" x1="0" y1="0" x2="0.35" y2="1">'
        '<stop offset="0" stop-color="%s"/><stop offset="0.45" stop-color="%s"/>'
        '<stop offset="1" stop-color="%s"/></linearGradient>'
        % (shade(fac["window"]["glass"], 1.25), fac["window"]["glass"],
           shade(fac["window"]["glass"], 0.78)))
    cv.defs.append(
        '<linearGradient id="sky" x1="0" y1="0" x2="0" y2="1">'
        '<stop offset="0" stop-color="#e8eef2"/><stop offset="0.55" stop-color="#f4f2ec"/>'
        '<stop offset="1" stop-color="#fbfaf6"/></linearGradient>')
    cv.defs.append(
        '<filter id="soft" x="-30%" y="-30%" width="160%" height="160%">'
        '<feGaussianBlur stdDeviation="7"/></filter>')


def wall_overlay(cv, pts3, strength=0.10):
    """墙面竖向明暗，增加体积感"""
    cv.poly(pts3, fill="url(#vg)", op=strength)


def defs_grad_v(cv):
    cv.defs.append('<linearGradient id="vg" x1="0" y1="0" x2="0" y2="1">'
                   '<stop offset="0" stop-color="#000" stop-opacity="0.55"/>'
                   '<stop offset="0.45" stop-color="#000" stop-opacity="0"/>'
                   '<stop offset="1" stop-color="#000" stop-opacity="0.0"/></linearGradient>')


# ---------------------------------------------------------------- 场景元素

def ground(cv, site, fac, road=False):
    W, D = site["width"], site["depth"]
    cv.poly([(0, 0, 0), (W, 0, 0), (W, D, 0), (0, D, 0)], fill="url(#pave)")
    if road:
        cv.poly([(0, -4200, 0), (W + 1400, -4200, 0), (W + 1400, -60, 0), (0, -60, 0)],
                fill="#b9b7b0")
        cv.poly([(0, -4200, 0), (W + 1400, -4200, 0), (W + 1400, -3900, 0), (0, -3900, 0)],
                fill="#a8a69f")
        for i in range(-1, 7):
            x = 900 + i * 2600
            cv.poly([(x, -2300, 0), (x + 1500, -2300, 0), (x + 1500, -2100, 0), (x, -2100, 0)],
                    fill="#e9e7e0", op=0.85)
        cv.poly([(0, -120, 0), (W, -120, 0), (W, 0, 0), (0, 0, 0)], fill="#cfcabf")


def zones(cv, site):
    for z in site.get("zones") or []:
        t = z.get("type")
        if t in ("parking",):
            cv.poly([(z["x"], z["y"], 2), (z["x"] + z["w"], z["y"], 2),
                     (z["x"] + z["w"], z["y"] + z["d"], 2), (z["x"], z["y"] + z["d"], 2)],
                    fill="url(#pav2)")
        elif t in ("garden", "field"):
            cv.poly([(z["x"], z["y"], 2), (z["x"] + z["w"], z["y"], 2),
                     (z["x"] + z["w"], z["y"] + z["d"], 2), (z["x"], z["y"] + z["d"], 2)],
                    fill="url(#soil)")
        elif t in ("lawn",):
            cv.poly([(z["x"], z["y"], 2), (z["x"] + z["w"], z["y"], 2),
                     (z["x"] + z["w"], z["y"] + z["d"], 2), (z["x"], z["y"] + z["d"], 2)],
                    fill=cv.fac["green"]["lawn"], op=0.9)


def hull(pts):
    pts = sorted(set((round(p[0], 1), round(p[1], 1)) for p in pts))
    if len(pts) <= 2:
        return pts

    def cr(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lo, up = [], []
    for p in pts:
        while len(lo) >= 2 and cr(lo[-2], lo[-1], p) <= 0:
            lo.pop()
        lo.append(p)
    for p in reversed(pts):
        while len(up) >= 2 and cr(up[-2], up[-1], p) <= 0:
            up.pop()
        up.append(p)
    return lo[:-1] + up[:-1]


def shadow(cv, rect, h, sun=(0.62, 0.62), op=0.14):
    x1, y1, x2, y2 = rect
    dx, dy = h * sun[0], h * sun[1]
    pts = [(x1, y1), (x2, y1), (x2, y2), (x1, y2),
           (x1 + dx, y1 + dy), (x2 + dx, y1 + dy), (x2 + dx, y2 + dy), (x1 + dx, y2 + dy)]
    hp = hull(pts)
    cv.poly([(p[0], p[1], 1) for p in hp], fill="#3a352b", op=op, extra='filter="url(#soft)"')


def tree(cv, x, y, h=6000, r=1900, seed=1):
    fac = cv.fac["green"]
    s = cv.v.s
    bx, by = cv.v.p(x, y, 0)
    th = h * cv.v.zs * s
    tw = max(3, r * 0.09 * s)
    cv.add('<path d="M%.1f %.1f L%.1f %.1f L%.1f %.1f Z" fill="%s"/>'
           % (bx - tw, by, bx + tw, by, bx + tw * 0.3, by - th * 0.62,
              shade(fac["tree"], 0.55)))
    cx, cy = bx, by - th * 0.66
    rr = r * s
    blobs = [(-0.42, 0.12, 0.62), (0.40, 0.02, 0.58), (-0.05, -0.34, 0.72),
             (0.18, 0.34, 0.50), (-0.30, -0.22, 0.44)]
    for i, (ox, oy, rs) in enumerate(blobs):
        cv.add('<circle cx="%.1f" cy="%.1f" r="%.1f" fill="%s" opacity=".97"/>'
               % (cx + ox * rr, cy + oy * rr, rr * rs,
                  fac["tree2"] if i % 2 == 0 else fac["tree"]))
    cv.add('<circle cx="%.1f" cy="%.1f" r="%.1f" fill="%s" opacity=".55"/>'
           % (cx - rr * 0.34, cy - rr * 0.3, rr * 0.34, shade(fac["tree2"], 1.18)))


def shrub(cv, x, y, r=700, h=700):
    fac = cv.fac["green"]
    s = cv.v.s
    bx, by = cv.v.p(x, y, 0)
    for ox, oy, rs in ((-0.5, 0, 0.7), (0.1, -0.12, 0.85), (0.62, 0.05, 0.62)):
        cv.add('<circle cx="%.1f" cy="%.1f" r="%.1f" fill="%s"/>'
               % (bx + ox * r * s, by - h * s * 0.5 + oy * r * s, r * s * rs,
                  fac["shrub"]))


def fence(cv, site, seg, fe, fac, badge=False):
    t = fe["t"]
    h = seg["h"]
    c = fac["fence"]["color"]
    cap = fac["fence"]["cap"]
    ss = {"s": -1, "n": 1, "e": 1, "w": -1}
    x1, y1, x2, y2 = seg["x1"], seg["y1"], seg["x2"], seg["y2"]
    if seg["face"] in ("s", "n"):
        y = y1
        cv.poly([(x1, y, 0), (x2, y, 0), (x2, y, h), (x1, y, h)], fill=c)
        cv.poly([(x1, y, h), (x2, y, h), (x2, y + ss[seg["face"]] * t, h),
                 (x1, y + ss[seg["face"]] * t, h)], fill=cap)
        cv.poly([(x1, y, h), (x1, y + ss[seg["face"]] * t, h),
                 (x1, y + ss[seg["face"]] * t, 0), (x1, y, 0)], fill=shade(c, 0.9))
        # 压顶线
        cv.line((x1, y, h), (x2, y, h), stroke=cap, sw=1.6)
    else:
        x = x1
        cv.poly([(x, y1, 0), (x, y2, 0), (x, y2, h), (x, y1, h)],
                fill=shade(c, 0.94) if seg["face"] == "e" else c)
        cv.poly([(x, y1, h), (x, y2, h), (x + ss[seg["face"]] * t, y2, h),
                 (x + ss[seg["face"]] * t, y1, h)], fill=cap)
        cv.line((x, y1, h), (x, y2, h), stroke=cap, sw=1.6)


def opening(cv, fac, plane, pos, w, z, h, kind="win"):
    """plane: 's'（南面，pos=x）或 'w'（西面，pos=y）"""
    fr = fac["window"]["frame"]
    y1 = fac["_y1"] if plane == "s" else None
    x1 = fac["_x1"]
    fw = 55
    if plane == "s":
        y = y1
        cv.poly([(pos - w / 2, y, z), (pos + w / 2, y, z), (pos + w / 2, y, z + h),
                 (pos - w / 2, y, z + h)], fill=fr)
        cv.poly([(pos - w / 2 + fw, y, z + fw), (pos + w / 2 - fw, y, z + fw),
                 (pos + w / 2 - fw, y, z + h - fw), (pos - w / 2 + fw, y, z + h - fw)],
                fill="url(#glass)" if kind == "win" else shade(fr, 1.22))
        if kind == "win":
            cv.poly([(pos - w / 2 + fw, y, z + h * 0.55), (pos + w / 2 - fw, y, z + h * 0.55),
                     (pos + w / 2 - fw, y, z + h - fw), (pos - w / 2 + fw, y, z + h - fw)],
                    fill=shade(fac["window"]["glass"], 0.72), op=0.55)
    else:
        x = x1
        cv.poly([(x, pos - w / 2, z), (x, pos + w / 2, z), (x, pos + w / 2, z + h),
                 (x, pos - w / 2, z + h)], fill=fr)
        cv.poly([(x, pos - w / 2 + fw, z + fw), (x, pos + w / 2 - fw, z + fw),
                 (x, pos + w / 2 - fw, z + h - fw), (x, pos - w / 2 + fw, z + h - fw)],
                fill="url(#glass)" if kind == "win" else shade(fr, 1.22))


def house(cv, boxes, fac, spec, mode="axon", dims=False):
    """mode: axon / street / facade"""
    wall = fac["wall"]["color"]
    base = fac["base"]
    roof = fac["roof"]
    elev = spec.get("elevation") or {}
    flat = (elev.get("roof", "flat") == "flat")
    rh = elev.get("roof_height", 900) if not flat else 600
    top = boxes[-1]

    for b in boxes:
        x1, y1, x2, y2 = b["x1"], b["y1"], b["x2"], b["y2"]
        z0, z1 = b["z0"], b["z1"]
        fac["_y1"], fac["_x1"] = y1, x1
        bh = base["h"] if b["level"] == 1 else 0
        # 南立面
        cv.poly([(x1, y1, z0), (x2, y1, z0), (x2, y1, z1), (x1, y1, z1)], fill=wall)
        if bh:
            cv.poly([(x1, y1, z0), (x2, y1, z0), (x2, y1, z0 + bh), (x1, y1, z0 + bh)],
                    fill="url(#stone)")
        for op in b["ops_s"]:
            if op.get("kind") == "main":
                opening(cv, fac, "s", op["x"], op["w"] + 120, z0, op["h"], "door")
            else:
                opening(cv, fac, "s", op["x"], op["w"], op["z"], op["h"],
                        "win" if op["type"] == "win" else "door")
        # 西立面（正立面图剔除）
        if mode != "facade":
            cv.poly([(x1, y1, z0), (x1, y2, z0), (x1, y2, z1), (x1, y1, z1)],
                    fill=shade(wall, 0.90))
            if bh:
                cv.poly([(x1, y1, z0), (x1, y2, z0), (x1, y2, z0 + bh), (x1, y1, z0 + bh)],
                        fill=shade(base["color"], 0.92))
            for op in b["ops_w"]:
                opening(cv, fac, "w", op["x"], op["w"], op["z"], op["h"],
                        "win" if op["type"] == "win" else "door")
        # 阳台
        for bal in b["balconies"]:
            bx1, by1 = bal["x"], bal["y"]
            bx2, by2 = bx1 + bal["w"], by1 + bal["d"]
            slab = 160
            cv.poly([(bx1, by1, z0 - slab), (bx2, by1, z0 - slab), (bx2, by2, z0 - slab),
                     (bx1, by2, z0 - slab)], fill=shade(wall, 0.82))
            cv.poly([(bx1, by1, z0), (bx2, by1, z0), (bx2, by1, z0 - slab),
                     (bx1, by1, z0 - slab)], fill=shade(wall, 0.72))
            cv.poly([(bx1, by1, z0), (bx2, by1, z0), (bx2, by2, z0), (bx1, by2, z0)],
                    fill=shade(wall, 0.99))
            rail = 1050
            if by1 < y1:  # 南侧悬挑
                cv.poly([(bx1, by1, z0), (bx2, by1, z0), (bx2, by1, z0 + rail),
                         (bx1, by1, z0 + rail)], fill="#cfe0e4", op=0.34)
                cv.line((bx1, by1, z0 + rail), (bx2, by1, z0 + rail), stroke="#4a4f56", sw=2.4)
                cv.poly([(bx1, by1, z0), (bx1, by2, z0), (bx1, by2, z0 + rail),
                         (bx1, by1, z0 + rail)], fill="#cfe0e4", op=0.28)
        # 屋面
        if b is top:
            if flat:
                cv.poly([(x1, y1, z1), (x2, y1, z1), (x2, y2, z1), (x1, y2, z1)],
                        fill=shade(roof["color"], 0.97))
                pt = 240
                # 女儿墙（南 + 西）
                cv.poly([(x1, y1, z1), (x2, y1, z1), (x2, y1, z1 + rh), (x1, y1, z1 + rh)],
                        fill=shade(wall, 0.97))
                cv.poly([(x1, y1, z1 + rh), (x2, y1, z1 + rh), (x2, y1 + pt, z1 + rh),
                         (x1, y1 + pt, z1 + rh)], fill=roof["cap"])
                if mode != "facade":
                    cv.poly([(x1, y1, z1), (x1, y2, z1), (x1, y2, z1 + rh), (x1, y1, z1 + rh)],
                            fill=shade(wall, 0.90))
                    cv.poly([(x1, y1, z1 + rh), (x1, y2, z1 + rh), (x1 + pt, y2, z1 + rh),
                             (x1 + pt, y1, z1 + rh)], fill=shade(roof["cap"], 0.95))
            else:
                eave = 600
                ymid = (y1 + y2) / 2
                cv.poly([(x1 - eave, y1 - eave, z1), (x2 + eave, y1 - eave, z1),
                         (x2 + eave, ymid, z1 + rh), (x1 - eave, ymid, z1 + rh)],
                        fill=roof["color"])
                cv.poly([(x1 - eave, y1 - eave, z1), (x1 - eave, ymid, z1 + rh),
                         (x1, ymid, z1 + rh), (x1, y1, z1)], fill=roof["cap"])
                cv.poly([(x1 - eave, ymid, z1 + rh), (x2 + eave, ymid, z1 + rh),
                         (x2, ymid, z1 + rh), (x1, ymid, z1 + rh)], fill=shade(roof["cap"], 0.9))
                cv.poly([(x1 - eave, y1 - eave, z1), (x2 + eave, y1 - eave, z1),
                         (x2 + eave, y1 - eave, z1 - 120), (x1 - eave, y1 - eave, z1 - 120)],
                        fill=shade(roof["cap"], 0.85))


def annex_box(cv, site, fac):
    an = site.get("annex")
    if not an:
        return
    x1, y1 = an["x"], an["y"]
    x2, y2 = x1 + an["w"], y1 + an["d"]
    h = an.get("h", 3000)
    wall = shade(fac["fence"]["color"], 0.99)
    cv.poly([(x1, y1, 0), (x2, y1, 0), (x2, y1, h), (x1, y1, h)], fill=wall)
    cv.poly([(x1, y1, 0), (x1, y2, 0), (x1, y2, h), (x1, y1, h)], fill=shade(wall, 0.9))
    cv.poly([(x1, y1, h), (x2, y1, h), (x2, y2, h), (x1, y2, h)],
            fill=shade(fac["roof"]["color"], 0.92))
    # 门
    dw = 900
    cv.poly([(x1 + an["w"] * 0.55, y1, 0), (x1 + an["w"] * 0.55 + dw, y1, 0),
             (x1 + an["w"] * 0.55 + dw, y1, 2000), (x1 + an["w"] * 0.55, y1, 2000)],
            fill=fac["gate"]["color"])


def gate_leaf(cv, fac, gx, gw, gh, ang=62.0):
    """院门：向内开启的双扇（平面内旋转）"""
    c = fac["gate"]["color"]
    half = gw / 2.0
    a = math.radians(ang)
    for sgn in (-1, 1):
        hx = gx + sgn * half
        dx = -sgn * half * math.cos(a) * 0  # 铰链在门垛
        # 门扇从铰链向内（+y）摆开
        x_end = hx - sgn * half * math.cos(a)
        y_end = half * math.sin(a)
        cv.poly([(hx, 0, 0), (x_end, y_end, 0), (x_end, y_end, gh), (hx, 0, gh)],
                fill=c, stroke=shade(c, 0.6), sw=1.2)
        # 竖档
        for t in (0.25, 0.5, 0.75):
            px1 = hx + (x_end - hx) * t
            py1 = 0 + (y_end - 0) * t
            cv.line((px1, py1, 0.15 * gh), (px1, py1, 0.85 * gh),
                    stroke=shade(c, 1.5), sw=1.1)
    # 门垛
    for sgn in (-1, 1):
        px = gx + sgn * (half + 200)
        cv.poly([(px - 200, -120, 0), (px + 200, -120, 0), (px + 200, -120, gh + 300),
                 (px - 200, -120, gh + 300)], fill=shade(fac["fence"]["color"], 0.97))
        cv.poly([(px - 200, -120, gh + 300), (px + 200, -120, gh + 300),
                 (px + 200, 200, gh + 300), (px - 200, 200, gh + 300)],
                fill=fac["fence"]["cap"])
        # 门头灯
        cv.add('<circle cx="%.1f" cy="%.1f" r="%.1f" fill="#f6e3b8"/>'
               % (cv.v.p(px, -140, gh + 180)[0], cv.v.p(px, -140, gh + 180)[1], max(3, 5 * cv.v.s)))


def badge(cv, x, y, z, n, label=""):
    sx, sy = cv.v.p(x, y, z)
    cv.add('<circle cx="%.1f" cy="%.1f" r="15" fill="#2f3336" opacity=".88"/>'
           % (sx, sy))
    cv.add('<circle cx="%.1f" cy="%.1f" r="15" fill="none" stroke="#fff" stroke-width="1.4" '
           'opacity=".7"/>' % (sx, sy))
    cv.add('<text x="%.1f" y="%.1f" font-family="%s" font-size="15" fill="#fff" '
           'text-anchor="middle" font-weight="700" dominant-baseline="central">%s</text>'
           % (sx, sy + 0.5, FONT, n))


def legend(cv, y, items, W):
    cv.add('<rect x="0" y="%d" width="%d" height="%d" fill="#ffffff" opacity=".92"/>'
           % (y - 14, W, cv.h - y + 14))
    cv.add('<line x1="60" y1="%d" x2="%d" y2="%d" stroke="#d8d4cb" stroke-width="1"/>'
           % (y - 14, W - 60, y - 14))
    n = len(items)
    colw = (W - 120) / max(1, n)
    for i, (num, name, mat, color) in enumerate(items):
        x = 62 + i * colw
        cv.add('<rect x="%.1f" y="%.1f" width="22" height="22" rx="4" fill="%s" stroke="#0002"/>'
               % (x, y + 12, color))
        cv.add('<text x="%.1f" y="%.1f" font-family="%s" font-size="12.5" '
               'fill="#4b4b46" font-weight="600">%s</text>'
               % (x + 30, y + 21, FONT, esc("%s %s" % (num, name))))
        cv.add('<text x="%.1f" y="%.1f" font-family="%s" font-size="11.5" fill="#8a8a83">%s</text>'
               % (x + 30, y + 37, FONT, esc(mat)))


# ---------------------------------------------------------------- 视图：鸟瞰

def render_axon(spec, fac, W=1720, H=1260):
    site = spec["site"]
    boxes = floor_boxes(spec)
    hmax = boxes[-1]["z1"] + 1400
    v = fit_view("axon", site, hmax, W, H, pad_top=96, pad=70)
    cv = Canvas(W, H, v, fac, "%s · 鸟瞰外观" % fac["style"])
    cv.add('<rect width="%d" height="%d" fill="url(#sky)"/>' % (W, H))
    build_defs(cv)
    defs_grad_v(cv)

    ground(cv, site, fac)
    zones(cv, site)
    # 阴影
    shadow(cv, (boxes[0]["x1"], boxes[0]["y1"], boxes[0]["x2"], boxes[0]["y2"]),
           boxes[-1]["z1"] + 600, op=0.18)
    an = site.get("annex")
    if an:
        shadow(cv, (an["x"], an["y"], an["x"] + an["w"], an["y"] + an["d"]), an.get("h", 3000),
               op=0.13)
    # 北侧/东侧院墙（远端）
    segs, fe = fence_segments(site, cut_south=1100)
    for s in segs:
        if s["face"] in ("n", "e"):
            fence(cv, site, s, fe, fac)
    # 后院乔木
    for z in site.get("zones") or []:
        if z.get("type") == "tree":
            cx, cy = z["x"] + z["w"] / 2, z["y"] + z["d"] / 2
            tree(cv, cx, cy, h=6500 if cy > site["depth"] * 0.6 else 5800,
                 r=z["w"] * 0.95 + 300)
    annex_box(cv, site, fac)
    house(cv, boxes, fac, spec)
    # 西侧院墙（近端，画在房子之后）
    for s in segs:
        if s["face"] == "w":
            fence(cv, site, s, fe, fac)
    # 南侧剖切墙 + 院门
    for s in segs:
        if s["face"] == "s":
            fence(cv, site, s, fe, fac)
    gate_leaf(cv, fac, fe["gx"], fe["gw"], fe["gate"].get("h", 2400))
    # 前院灌木
    shrub(cv, 500, 900, 700, 800)
    shrub(cv, 420, 2100, 600, 700)
    shrub(cv, site["width"] - 700, 1200, 800, 900)

    # 编号
    b0 = boxes[0]
    badge(cv, b0["x2"] - 1800, b0["y1"], b0["z1"] + 2200, "1")
    badge(cv, b0["x1"] + 900, b0["y1"], 520, "2")
    badge(cv, b0["x1"] + 4200, b0["y1"], 2500, "3")
    badge(cv, 0, site["depth"] * 0.42, 1500, "4")
    badge(cv, fe["gx"] + 900, 0, 1900, "5")
    badge(cv, site["width"] * 0.52, 2600, 60, "6")

    # 标题
    cv.add('<text x="70" y="58" font-family="%s" font-size="27" font-weight="700" '
           'fill="#23262a">%s</text>' % (FONT, esc(spec.get("project", {}).get("name", "自建别墅"))))
    cv.add('<text x="70" y="84" font-family="%s" font-size="13.5" fill="#6d6d66">'
           '外观鸟瞰 · %s · 由平面 spec 推导，开间/窗洞/院门位置与二维图一致</text>'
           % (FONT, esc(fac["style"])))
    cv.add('<text x="%d" y="58" font-family="%s" font-size="12" fill="#8a8a83" '
           'text-anchor="end">RURAL VILLA · EXTERIOR VIEW</text>' % (W - 70, FONT))

    legend(cv, H - 86, [
        ("①", "主墙", "%s / %s" % (fac["wall"]["color_name"], fac["wall"]["material"]),
         fac["wall"]["color"]),
        ("②", "基座", "%s %dmm" % (fac["base"]["material"], fac["base"]["h"]), fac["base"]["color"]),
        ("③", "门窗", "%s · %s" % (fac["window"]["material"], fac["window"]["frame"]),
         fac["window"]["frame"]),
        ("④", "院墙", "%s %dmm" % (fac["fence"]["material"], fac["fence"]["h"]), fac["fence"]["color"]),
        ("⑤", "院门", fac["gate"]["material"], fac["gate"]["color"]),
        ("⑥", "铺装", fac["paving"]["material"], fac["paving"]["color"]),
    ], W)
    return cv.svg()


# ---------------------------------------------------------------- 视图：街景

def render_street(spec, fac, W=1720, H=1120):
    site = spec["site"]
    boxes = floor_boxes(spec)
    hmax = boxes[-1]["z1"] + 1400
    v = fit_view("street", site, hmax, W, H, pad_top=96, pad=60)
    cv = Canvas(W, H, v, fac, "%s · 街景" % fac["style"])
    cv.add('<rect width="%d" height="%d" fill="url(#sky)"/>' % (W, H))
    build_defs(cv)
    defs_grad_v(cv)

    ground(cv, site, fac, road=True)
    zones(cv, site)
    shadow(cv, (boxes[0]["x1"], boxes[0]["y1"], boxes[0]["x2"], boxes[0]["y2"]),
           boxes[-1]["z1"] + 600, op=0.14)
    segs, fe = fence_segments(site, cut_south=None)
    for s in segs:
        if s["face"] in ("n", "e"):
            fence(cv, site, s, fe, fac)
    for z in site.get("zones") or []:
        if z.get("type") == "tree":
            cx, cy = z["x"] + z["w"] / 2, z["y"] + z["d"] / 2
            if cy > site["depth"] * 0.55:
                tree(cv, cx, cy, 7000, z["w"] * 1.0 + 400)
    house(cv, boxes, fac, spec)
    for z in site.get("zones") or []:
        if z.get("type") == "tree":
            cx, cy = z["x"] + z["w"] / 2, z["y"] + z["d"] / 2
            if cy <= site["depth"] * 0.55:
                tree(cv, cx, cy, 5200, z["w"] * 0.9 + 300)
    for s in segs:
        if s["face"] == "w":
            fence(cv, site, s, fe, fac)
    for s in segs:
        if s["face"] == "s":
            fence(cv, site, s, fe, fac)
    gate_leaf(cv, fac, fe["gx"], fe["gw"], fe["gate"].get("h", 2400), ang=70)
    shrub(cv, 700, 260, 500, 520)
    shrub(cv, site["width"] - 900, 300, 600, 600)

    cv.add('<text x="60" y="56" font-family="%s" font-size="26" font-weight="700" '
           'fill="#23262a">街景 · %s</text>' % (FONT, esc(spec.get("project", {}).get("name", ""))))
    cv.add('<text x="60" y="82" font-family="%s" font-size="13" fill="#6d6d66">'
           '院门 %d 宽 · 院墙 %d 高 · 主楼 %d 层 %.1f m</text>'
           % (FONT, fe["gw"], fe["h"], len(boxes), boxes[-1]["z1"] / 1000.0))
    return cv.svg()


# ---------------------------------------------------------------- 视图：正立面

def render_facade(spec, fac, W=1720, H=1080):
    site = spec["site"]
    boxes = floor_boxes(spec)
    hmax = boxes[-1]["z1"] + 1400
    x1, y1, x2, y2 = boxes[0]["x1"], boxes[0]["y1"], boxes[0]["x2"], boxes[0]["y2"]
    v = fit_view("facade", site, hmax, W, H, pad_top=110, pad=110,
                 ybase=boxes[0]["y1"], xr=(x1 - 2400, x2 + 1400))
    cv = Canvas(W, H, v, fac, "正立面")
    cv.add('<rect width="%d" height="%d" fill="#fdfdfb"/>' % (W, H))
    build_defs(cv)
    defs_grad_v(cv)
    # 地面
    cv.poly([(x1 - 3000, y1, 0), (x2 + 3000, y1, 0), (x2 + 3000, y1, -260),
             (x1 - 3000, y1, -260)], fill="#cfcbc2")
    cv.line((x1 - 3200, y1, 0), (x2 + 2600, y1, 0), stroke="#3a3a35", sw=2.4)
    house(cv, boxes, fac, spec, mode="facade", dims=True)

    # 层高标注
    ox = x1 - 900
    for b in boxes:
        y_a, y_b = v.p(ox, y1, b["z0"])[1], v.p(ox, y1, b["z1"])[1]
        sx = v.p(ox, y1, 0)[0]
        cv.add('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="#7a7a72" stroke-width="1"/>'
               % (sx, y_a, sx, y_b))
        for yy in (y_a, y_b):
            cv.add('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="#7a7a72" stroke-width="1"/>'
                   % (sx - 6, yy, sx + 6, yy))
        cv.add('<text x="%.1f" y="%.1f" font-family="%s" font-size="12.5" fill="#6b6b64" '
               'text-anchor="middle">%dF %.2fm</text>'
               % (sx - 26, (y_a + y_b) / 2 + 4, FONT, b["level"], b["h"] / 1000.0))
    ztop = boxes[-1]["z1"]
    sxa, sya = v.p(x1 - 2100, y1, 0)
    sxb, syb = v.p(x1 - 2100, y1, ztop)
    cv.add('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="#5f5f58" stroke-width="1.2"/>'
           % (sxa, sya, sxb, syb))
    cv.add('<text x="%.1f" y="%.1f" font-family="%s" font-size="13" font-weight="600" '
           'fill="#3f3f3a" text-anchor="middle">总高 %.2fm</text>'
           % (sxa - 22, (sya + syb) / 2, FONT, ztop / 1000.0))

    # 总宽
    wa = v.p(x1, y1, 0)[0], v.p(x1, y1, 0)[1]
    wb = v.p(x2, y1, 0)[0], v.p(x2, y1, 0)[1]
    yy = wa[1] + 54
    cv.add('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="#5f5f58" stroke-width="1.2"/>'
           % (wa[0], yy, wb[0], yy))
    for px in (wa[0], wb[0]):
        cv.add('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="#5f5f58" stroke-width="1.2"/>'
               % (px, yy - 6, px, yy + 6))
    cv.add('<text x="%.1f" y="%.1f" font-family="%s" font-size="13" font-weight="600" '
           'fill="#3f3f3a" text-anchor="middle">面宽 %.2fm</text>'
           % ((wa[0] + wb[0]) / 2, yy + 22, FONT, (x2 - x1) / 1000.0))

    # 材料引注
    notes = [
        ("1", "主墙 %s %s" % (fac["wall"]["color_name"], fac["wall"]["material"]),
         fac["wall"]["color"], (x2 - 2000, y1, ztop - 700), (x2 + 220, ztop - 200)),
        ("2", "基座 %s %dmm" % (fac["base"]["material"], fac["base"]["h"]),
         fac["base"]["color"], (x1 + 4200, y1, 260), (x1 + 4300, -160)),
        ("3", "门窗 %s" % fac["window"]["material"], fac["window"]["frame"],
         (x2 - 3600, y1, 2200), (x2 - 500, y1, ztop + 900)),
        ("4", "屋面 %s" % fac["roof"]["material"], fac["roof"]["color"],
         ((x1 + x2) / 2, y1, ztop + 400), (x2 + 200, ztop + 1500)),
    ]
    for num, label, color, anchor, txt_at in notes:
        ax, ay = v.p(*anchor)
        tx, ty = v.p(txt_at[0], y1, txt_at[1])
        cv.add('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="#55554f" '
               'stroke-width="1" stroke-dasharray="3 3"/>' % (ax, ay, tx, ty))
        cv.add('<circle cx="%.1f" cy="%.1f" r="4" fill="#3a3d40"/>' % (ax, ay))
        cv.add('<circle cx="%.1f" cy="%.1f" r="10" fill="%s" stroke="#3a3d40" stroke-width="1"/>'
               % (tx, ty, color))
        cv.add('<text x="%.1f" y="%.1f" font-family="%s" font-size="12.5" fill="#3f3f3a" '
               'font-weight="600">%s %s</text>'
               % (tx + 16, ty + 5, FONT, num, esc(label)))

    cv.add('<text x="60" y="60" font-family="%s" font-size="25" font-weight="700" '
           'fill="#23262a">正立面 · 材料标注</text>' % FONT)
    cv.add('<text x="60" y="86" font-family="%s" font-size="13" fill="#6d6d66">'
           '洞口位置取自二维平面，不做美化的挪动；比例 1:100 参考</text>' % FONT)
    return cv.svg()


# ---------------------------------------------------------------- 材质板

def render_palette(fac, W=1720, H=960):
    cv = Canvas(W, H, View(1, 0, 1, 1, 0, 0), fac, "材质板")
    cv.add('<rect width="%d" height="%d" fill="#fbfaf6"/>' % (W, H))
    cv.add('<text x="70" y="70" font-family="%s" font-size="27" font-weight="700" '
           'fill="#23262a">材质板 · %s</text>' % (FONT, esc(fac["style"])))
    cv.add('<text x="70" y="98" font-family="%s" font-size="13" fill="#6d6d66">'
           '六项外装选择的落地版本：颜色可拿色号去调色，材质可拿名称去询价</text>' % FONT)

    items = [
        ("1", "主墙", fac["wall"]["material"], fac["wall"]["color"], fac["wall"].get("color_name", "")),
        ("2", "基座勒脚", "%s · 高 %dmm" % (fac["base"]["material"], fac["base"]["h"]),
         fac["base"]["color"], ""),
        ("3", "点缀（门头/阳台）", fac["accent"]["material"], fac["accent"]["color"], ""),
        ("4", "门窗框", fac["window"]["material"], fac["window"]["frame"], ""),
        ("5", "玻璃", "Low-E 中空 / 灰玻可选", fac["window"]["glass"], ""),
        ("6", "屋面", fac["roof"]["material"], fac["roof"]["color"], ""),
        ("7", "院墙", "%s · 高 %dmm" % (fac["fence"]["material"], fac["fence"]["h"]),
         fac["fence"]["color"], ""),
        ("8", "院墙压顶", "石材/铝板压顶，出挑 30–50", fac["fence"]["cap"], ""),
        ("9", "院门", fac["gate"]["material"], fac["gate"]["color"], ""),
        ("10", "院坝铺装", fac["paving"]["material"], fac["paving"]["color"], ""),
    ]
    cols, cw, ch = 5, 300, 300
    x0, y0 = 70, 150
    for i, (num, name, mat, color, extra) in enumerate(items):
        cx = x0 + (i % cols) * (cw + 26)
        cy = y0 + (i // cols) * (ch + 26)
        cv.add('<rect x="%d" y="%d" width="%d" height="%d" rx="8" fill="#fff" '
               'stroke="#e2ded4"/>' % (cx, cy, cw, ch))
        cv.add('<rect x="%d" y="%d" width="%d" height="150" rx="8" fill="%s"/>'
               % (cx, cy, cw, color))
        cv.add('<rect x="%d" y="%d" width="%d" height="18" fill="%s"/>'
               % (cx, cy + 132, cw, color))
        cv.add('<circle cx="%d" cy="%d" r="14" fill="#2f3336"/>' % (cx + 22, cy + 22))
        cv.add('<text x="%d" y="%d" font-family="%s" font-size="14" fill="#fff" '
               'text-anchor="middle" font-weight="700" dominant-baseline="central">%s</text>'
               % (cx + 22, cy + 23, FONT, num))
        cv.add('<text x="%d" y="%d" font-family="%s" font-size="15.5" font-weight="700" '
               'fill="#2b2b28">%s</text>' % (cx + 16, cy + 180, FONT, esc(name)))
        # 材料名换行
        words = mat
        lines = []
        while len(words) > 17:
            cut = words.rfind(" ", 0, 17)
            if cut < 6:
                cut = 17
            lines.append(words[:cut])
            words = words[cut:].strip()
        lines.append(words)
        for j, ln in enumerate(lines[:2]):
            cv.add('<text x="%d" y="%d" font-family="%s" font-size="12.5" fill="#6a6a62">%s</text>'
                   % (cx + 16, cy + 204 + j * 18, FONT, esc(ln)))
        cv.add('<text x="%d" y="%d" font-family="Consolas, monospace" font-size="12.5" '
               'fill="#8c8c84">%s</text>' % (cx + 16, cy + 258, color.upper()))
        if extra:
            cv.add('<text x="%d" y="%d" font-family="%s" font-size="11.5" fill="#9a9a92">%s</text>'
                   % (cx + 16, cy + 278, FONT, esc(extra)))
    cv.add('<text x="70" y="%d" font-family="%s" font-size="11.5" fill="#9a9a92">'
           '色号为屏幕近似值，实际以厂家色卡/样板为准；同一栋房子外装材质不超过 3 种（门窗金属不计）。</text>'
           % (H - 26, FONT))
    return cv.svg()


# ---------------------------------------------------------------- 估算与自检

def areas(spec, fac):
    boxes = floor_boxes(spec)
    per = 2 * ((boxes[0]["x2"] - boxes[0]["x1"]) + (boxes[0]["y2"] - boxes[0]["y1"]))
    wall = 0.0
    win_a = 0.0
    for b in boxes:
        wall += per * b["h"] / 1e6
        for op in b["ops_s"] + b["ops_w"]:
            a = op["w"] * op["h"] / 1e6
            win_a += a
    net_wall = max(0.0, wall - win_a * 0.9)
    site = spec["site"]
    fe = site.get("fence") or {}
    g = fe.get("gate") or {}
    flen = (2 * (site["width"] + site["depth"]) - g.get("w", 3000)) / 1000.0
    pave = sum(z["w"] * z["d"] for z in site.get("zones") or []
               if z.get("type") in ("thresh", "parking", "path")) / 1e6
    return {"wall": net_wall, "win": win_a, "flen": flen, "pave": pave, "per": per / 1000.0}


def cost_table(spec, fac):
    a = areas(spec, fac)
    rows = [
        ("主墙饰面", fac["wall"]["material"], a["wall"], fac["wall"]["unit_price"]),
        ("基座勒脚", fac["base"]["material"], a["per"] * fac["base"]["h"] / 1000.0,
         fac["base"]["unit_price"]),
        ("门窗", fac["window"]["material"], a["win"], fac["window"]["unit_price"]),
        ("院墙", fac["fence"]["material"], a["flen"], fac["fence"]["unit_price"]),
        ("院坝铺装", fac["paving"]["material"], a["pave"], fac["paving"]["unit_price"]),
    ]
    out = []
    for name, mat, qty, price in rows:
        out.append({"部位": name, "材料": mat, "数量": round(qty, 1),
                    "单位": "延米" if name == "院墙" else "㎡",
                    "单价": price, "小计": round(qty * price)})
    out.append({"部位": "院门", "材料": fac["gate"]["material"], "数量": 1, "单位": "樘",
                "单价": fac["gate"]["price"], "小计": fac["gate"]["price"]})
    return out, a


def check(spec, fac, cost):
    res = []
    wl = fac["wall"]["color"]
    fr = fac["window"]["frame"]
    # 1 明度对比
    d = contrast(wl, fr)
    if d < 25:
        res.append(("WARN", "主墙与门窗框明度差偏小",
                    "差 %.0f（建议 ≥25）；5 米外窗框会糊进墙里，立面失去线条" % d))
    else:
        res.append(("PASS", "主墙/窗框对比", "明度差 %.0f，线条清晰" % d))
    # 2 纯白
    if lum(wl) > 96:
        res.append(("WARN", "主墙接近纯白",
                    "纯白阳光下刺眼、雨天泛黄、两年发灰；建议换 #F2EEE5 一档暖白"))
    # 3 深色满墙
    if lum(wl) < 38:
        res.append(("WARN", "主墙过深", "明度 %.0f；阴天整栋显沉重，建议深色只做基座/门头" % lum(wl)))
    # 4 材质数量
    mats = {fac["wall"]["material"], fac["base"]["material"], fac["accent"]["material"]}
    if len(mats) > 3:
        res.append(("WARN", "外装材质偏多", "%d 种（建议 ≤3）；立面容易碎，砍到主墙+基座+一处点缀" % len(mats)))
    else:
        res.append(("PASS", "材质数量", "%d 种，克制" % len(mats)))
    # 5 院墙
    fh, gh = fac["fence"]["h"], fac["fence"]["h"]
    if not (1700 <= fh <= 2400):
        res.append(("WARN", "院墙高度", "%d mm；实体墙宜 1800–2200，过高压院子且多地有限制" % fh))
    else:
        res.append(("PASS", "院墙高度", "%d mm" % fh))
    # 6 院门
    g = (spec["site"].get("fence") or {}).get("gate") or {}
    gw = g.get("w", 0)
    ghh = g.get("h", 2400)
    if gw < 2600:
        res.append(("WARN", "院门偏窄", "%d mm；进车要 ≥3000" % gw))
    else:
        res.append(("PASS", "院门宽度", "%d mm，可进车" % gw))
    if ghh - g.get("h", ghh) > 0:
        pass
    if ghh > fh + 400:
        res.append(("WARN", "门头高于院墙过多", "门 %d / 墙 %d；主次容易颠倒" % (ghh, fh)))
    # 7 铺装材质
    if "大理石" in fac["paving"]["material"]:
        res.append(("WARN", "室外禁用大理石", "泛碱必花，改花岗岩火烧面或石英砖"))
    # 8 造价
    total = sum(r["小计"] for r in cost)
    a = areas(spec, fac)
    per = total / max(1.0, a["wall"])
    res.append(("PASS", "外装估算", "合计约 %.1f 万（外墙单方 %.0f 元/㎡，含院墙/铺装/院门）"
                % (total / 10000.0, per)))
    # 9 与平面一致
    nb = sum(len(b["ops_s"]) for b in floor_boxes(spec))
    res.append(("PASS", "图平一致", "南立面 %d 个洞口取自平面，无手工增删" % nb))
    return res


def write_report(spec, fac, res, cost, a, path):
    L = []
    L.append("# 外观自检 · %s\n" % fac["style"])
    L.append("> 由 `exterior_render.py` 生成。只做外装层面的提醒，不做结构与规范审查。\n")
    fail = [r for r in res if r[0] == "FAIL"]
    warn = [r for r in res if r[0] == "WARN"]
    L.append("**结论：%d FAIL / %d WARN / %d PASS**\n" % (len(fail), len(warn),
                                                        len(res) - len(fail) - len(warn)))
    L.append("## 一、六项选定\n")
    L.append("| 项 | 选择 | 色号 | 要点 |")
    L.append("|---|---|---|---|")
    L.append("| 外装类型 | %s | — | 体量不动，只做材质与色彩 |" % fac["style"])
    L.append("| 主墙 | %s / %s | `%s` | %s |" % (fac["wall"].get("color_name", ""),
                                              fac["wall"]["material"], fac["wall"]["color"],
                                              fac["wall"].get("note", "")))
    L.append("| 基座 | %s | `%s` | 高 %d，比主墙深 3 个明度阶 |"
             % (fac["base"]["material"], fac["base"]["color"], fac["base"]["h"]))
    L.append("| 门窗 | %s | `%s` | 玻璃 `%s` |" % (fac["window"]["material"],
                                                 fac["window"]["frame"], fac["window"]["glass"]))
    L.append("| 院墙 | %s | `%s` | 压顶 `%s`，高 %d |"
             % (fac["fence"]["material"], fac["fence"]["color"], fac["fence"]["cap"],
                fac["fence"]["h"]))
    L.append("| 院门 | %s | `%s` | 宽 %d |"
             % (fac["gate"]["material"], fac["gate"]["color"],
                ((spec["site"].get("fence") or {}).get("gate") or {}).get("w", 0)))
    L.append("\n## 二、自检\n")
    L.append("| 级别 | 项 | 说明 |")
    L.append("|---|---|---|")
    for lv, name, note in res:
        L.append("| %s | %s | %s |" % (lv, name, note))
    L.append("\n## 三、工程量与造价（参考）\n")
    L.append("| 部位 | 材料 | 数量 | 单价 | 小计（元） |")
    L.append("|---|---|---|---|---|")
    for r in cost:
        L.append("| %s | %s | %.1f %s | %d 元/%s | %s |"
                 % (r["部位"], r["材料"], r["数量"], r["单位"], r["单价"], r["单位"],
                    format(r["小计"], ",")))
    L.append("| **合计** | | | | **%s** |" % format(sum(r["小计"] for r in cost), ","))
    L.append("\n- 外墙展开面积 ≈ %.1f ㎡（周长 %.1f m × 层高，已扣洞口 90%%）" % (a["wall"], a["per"]))
    L.append("- 门窗面积 %.1f ㎡，院墙 %.1f 延米，院坝铺装 %.1f ㎡" % (a["win"], a["flen"], a["pave"]))
    L.append("- **价格为参考区间中值，需当地询价 ±15%–30%**；不含脚手架、吊篮、外墙清洗\n")
    L.append("## 四、施工与构造提醒\n")
    L.append("1. 基层：抹灰前挂网，阳角做护角；仿石漆必须用抗碱底漆，否则返碱发花。")
    L.append("2. 分格：仿石漆按 1.5–1.8m 分格（或按开间），留 15mm 缝，避免大面积开裂。")
    L.append("3. 压顶：女儿墙、院墙、窗台一律做压顶并出挑 30–50，下口做滴水线。")
    L.append("4. 窗：窗台外低内高 10–15mm，窗框与墙体留 15mm 缝打中性硅酮胶。")
    L.append("5. 散水：宽 600–800、坡度 5%，与墙之间留 10mm 缝灌沥青麻丝。")
    L.append("6. 雨水管：暗藏或同色，不要白色 PVC 明管。")
    L.append("7. 样板：外墙先做 1㎡ 样板，业主确认色差与颗粒度后再大面积施工。")
    L.append("\n## 五、边界\n")
    L.append("本图为方案阶段的外装意象与工程量估算，**不作为施工依据**；实际施工须由当地有资质的人员出图并确认材料样板。村容村貌、围墙高度、外立面颜色在部分地区有统一要求，动工前问村委会/镇建办。")
    open(path, "w", encoding="utf-8").write("\n".join(L))


def write_prompt(spec, fac, path):
    site = spec["site"]
    g = (site.get("fence") or {}).get("gate") or {}
    boxes = floor_boxes(spec)
    w = (boxes[0]["x2"] - boxes[0]["x1"]) / 1000.0
    d = (boxes[0]["y2"] - boxes[0]["y1"]) / 1000.0
    floors = len(boxes)
    h = boxes[-1]["z1"] / 1000.0
    zh = (
        "建筑外观摄影，%s风格%d层乡村别墅，面宽%.1f米、进深%.1f米、总高%.1f米，"
        "平屋顶带女儿墙；主墙%s（%s，色号%s），基座%s高%dmm，"
        "门窗为%s（框色%s），局部%s点缀门头与阳台；"
        "院墙%s高%dmm带%s压顶，院门为%s（%s）对开、向内开启，宽%d；"
        "院坝%s铺装，一侧停车，一侧菜地与配房，院内桂花与修剪绿篱；"
        "阴天转晴的柔和侧光，25度俯角从院门外看向主楼，广角但地平线平直，"
        "真实材质纹理，8k，建筑摄影，无人物，无文字，无水印。"
        % (fac["style"], floors, w, d, h, fac["wall"].get("color_name", ""),
           fac["wall"]["material"], fac["wall"]["color"], fac["base"]["material"],
           fac["base"]["h"], fac["window"]["material"], fac["window"]["frame"],
           fac["accent"]["material"], fac["fence"]["material"], fac["fence"]["h"],
           fac["fence"]["cap"], fac["gate"]["material"], fac["gate"]["color"],
           g.get("w", 3000), fac["paving"]["material"])
    )
    en = (
        "architectural exterior photograph of a %d-storey modern Chinese rural villa, "
        "%.1f x %.1f m footprint, %.1f m tall, flat roof with parapet; "
        "main wall in %s finish color %s, %s plinth %dmm high, "
        "%s windows with %s frames, %s accent at entrance canopy and balcony; "
        "%s courtyard wall %dmm high with stone coping, %s double gate with %s finish; "
        "%s paving, parking on one side, vegetable beds and a small utility annex behind; "
        "osmanthus tree and clipped hedges; soft overcast-to-sunlight, 25 degree elevated "
        "view from outside the gate, straight horizon, photorealistic materials, 8k, "
        "no people, no text, no watermark"
        % (floors, w, d, h, fac["wall"]["material"], fac["wall"]["color"],
           fac["base"]["material"], fac["base"]["h"], fac["window"]["material"],
           fac["window"]["frame"], fac["accent"]["material"], fac["fence"]["material"],
           fac["fence"]["h"], fac["gate"]["material"], fac["gate"]["color"],
           fac["paving"]["material"])
    )
    open(path, "w", encoding="utf-8").write("【中文提示词】\n%s\n\n【English prompt】\n%s\n" % (zh, en))


def write_sheet(out, spec, fac, rel, cost):
    imgs = "".join('<figure><img src="%s"/><figcaption>%s</figcaption></figure>' % (f, c)
                   for f, c in rel)
    rows = "".join("<tr><td>%s</td><td>%s</td><td>%s %s</td><td>%d</td><td>%s</td></tr>"
                   % (r["部位"], r["材料"], r["数量"], r["单位"], r["单价"],
                      format(r["小计"], ",")) for r in cost)
    total = format(sum(r["小计"] for r in cost), ",")
    html = """<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8">
<title>%s · 外观</title><style>
@page{size:A3 landscape;margin:10mm}
body{font-family:"Microsoft YaHei",sans-serif;margin:0;background:#f2f0ea;color:#26282b}
.page{width:277mm;margin:0 auto;background:#fff;padding:10mm;box-sizing:border-box}
h1{font-size:20px;margin:0 0 2mm}
h2{font-size:13px;margin:6mm 0 2mm;color:#4a4d50;border-left:4px solid #6b7f5c;padding-left:6px}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:4mm}
figure{margin:0;border:1px solid #e3dfd6;background:#fff}
figure img{width:100%%;display:block}
figcaption{font-size:10px;color:#7a7a72;padding:2mm 3mm}
table{width:100%%;border-collapse:collapse;font-size:10.5px}
th,td{border-bottom:1px solid #e8e4db;padding:1.6mm 2mm;text-align:left}
th{background:#f7f5f0}
.foot{font-size:9.5px;color:#8a8a82;margin-top:4mm;line-height:1.6}
@media print{body{background:#fff}.page{width:auto;padding:0}}
</style></head><body><div class="page">
<h1>%s · 庭院外观（%s）</h1>
<div class="grid">%s</div>
<h2>外装工程量与造价（参考）</h2>
<table><tr><th>部位</th><th>材料</th><th>数量</th><th>单价</th><th>小计（元）</th></tr>
%s<tr><th>合计</th><th></th><th></th><th></th><th>%s</th></tr></table>
<div class="foot">本图为方案阶段外观意象与估算，不作为施工依据。色号为屏幕近似，以厂家色卡为准。<br>
价格为参考区间中值，需当地询价；村容村貌与围墙高度有地方规定，动工前先问村委会/镇建办。</div>
</div></body></html>""" % (spec.get("project", {}).get("name", "自建别墅"),
                          spec.get("project", {}).get("name", "自建别墅"), fac["style"],
                          imgs, rows, total)
    open(out, "w", encoding="utf-8").write(html)


# ---------------------------------------------------------------- 主流程

def load_facade(path, spec):
    style = ((spec.get("style") or {}).get("name") or "现代简约")
    fac = preset(style)
    if path and os.path.exists(path):
        merge(fac, json.load(open(path, encoding="utf-8")))
    return fac


def main():
    ap = argparse.ArgumentParser(description="庭院外观图出图器")
    ap.add_argument("--spec", required=True, help="二维方案的 spec.json")
    ap.add_argument("--facade", help="外装配色 facade.json（不给则按风格预设）")
    ap.add_argument("--out", required=True, help="输出目录")
    ap.add_argument("--style", help="覆盖风格：现代简约/新中式/宋式/侘寂")
    args = ap.parse_args()

    spec = json.load(open(args.spec, encoding="utf-8"))
    if args.style:
        spec.setdefault("style", {})["name"] = args.style
    fac = load_facade(args.facade, spec)
    out = args.out
    os.makedirs(out, exist_ok=True)

    if "site" not in spec or not spec.get("floors"):
        print("spec 缺少 site/floors，无法出外观图", file=sys.stderr)
        return 2

    open(os.path.join(out, "view-axon.svg"), "w", encoding="utf-8").write(render_axon(spec, fac))
    open(os.path.join(out, "view-street.svg"), "w", encoding="utf-8").write(render_street(spec, fac))
    open(os.path.join(out, "view-facade.svg"), "w", encoding="utf-8").write(render_facade(spec, fac))
    open(os.path.join(out, "palette.svg"), "w", encoding="utf-8").write(render_palette(fac))

    cost, a = cost_table(spec, fac)
    with open(os.path.join(out, "materials.csv"), "w", encoding="utf-8-sig") as f:
        f.write("部位,材料,数量,单位,单价,小计\n")
        for r in cost:
            f.write("%s,%s,%.1f,%s,%d,%d\n" % (r["部位"], r["材料"], r["数量"], r["单位"],
                                               r["单价"], r["小计"]))
        f.write("合计,,,,,%d\n" % sum(r["小计"] for r in cost))

    res = check(spec, fac, cost)
    write_report(spec, fac, res, cost, a, os.path.join(out, "report.md"))
    write_prompt(spec, fac, os.path.join(out, "prompt.txt"))
    write_sheet(os.path.join(out, "sheet.html"), spec, fac, [
        ("view-axon.svg", "鸟瞰外观：全院格局与六项材质"),
        ("view-street.svg", "街景人视：院门、院墙、主楼探出"),
        ("view-facade.svg", "正立面：洞口与层高"),
        ("palette.svg", "材质板：色号可直接调色"),
    ], cost)

    warn = [r for r in res if r[0] == "WARN"]
    print("出图完成：%s" % out)
    print("外装：%s / %s / %s / %s" % (fac["wall"]["material"], fac["wall"]["color_name"],
                                     fac["window"]["material"], fac["gate"]["material"]))
    print("估算：%.1f 万元；WARN %d 项" % (sum(r["小计"] for r in cost) / 10000.0, len(warn)))
    for r in warn:
        print("  WARN %s：%s" % (r[1], r[2]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
