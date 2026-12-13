#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""geometry3d.py — 把 spec.json 的二维几何 + facade.json 的外装材质，构造成 3D 面片模型。

坐标约定（与 rural-house-2d 一致，单位 mm）：
    x 向东为正，y 向北为正（y=0 是地块南边界），z 向上为正。

Face 结构：
    {"p": [(x,y,z)...], "m": 材质id, "n": (nx,ny,nz) 外法线,
     "part": 部位说明, "tag": shell/roof/site/interior/furniture/shadow,
     "lvl": 层号, "k": 亮度系数, "a": 不透明度}

只做表达，不发明几何：所有洞口/层高/院门/分区都来自 spec。
"""

import math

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


# ---------------------------------------------------------------- 内置预设（软依赖 rural-villa-exterior）

BUILTIN_PRESETS = {
    "现代简约": {
        "style": "现代简约",
        "wall": {"material": "仿石漆（水包水）", "color": "#F2EEE5", "color_name": "暖白", "unit_price": 110},
        "base": {"material": "深灰花岗岩", "color": "#5C6064", "h": 450, "unit_price": 350},
        "accent": {"material": "木纹铝板", "color": "#B08155", "unit_price": 450},
        "window": {"material": "断桥铝系统窗", "frame": "#3C4045", "glass": "#93A9B6", "unit_price": 1500},
        "roof": {"material": "女儿墙 + 铝板压顶", "color": "#D9D6CF", "cap": "#6E6E6A"},
        "fence": {"material": "砖砌 + 同色仿石漆", "color": "#EAE5DA", "cap": "#8C8880", "h": 2200, "unit_price": 550},
        "gate": {"material": "铝艺对开门", "color": "#35383B", "price": 12000},
        "paving": {"material": "石英砖 600×300", "color": "#A8A49B", "joint": "#8E8A82", "unit_price": 200},
        "green": {"tree": "#5D7B48", "tree2": "#729056", "lawn": "#8C9E63", "soil": "#9A8064"},
    },
    "新中式": {
        "style": "新中式",
        "wall": {"material": "仿石漆（水包砂）", "color": "#F3EEE2", "color_name": "米白", "unit_price": 280},
        "base": {"material": "青石", "color": "#585C5A", "h": 400, "unit_price": 380},
        "accent": {"material": "木格栅（铝木）", "color": "#7A5334", "unit_price": 520},
        "window": {"material": "断桥铝 + 木纹转印", "frame": "#4A3A2C", "glass": "#8FA6B0", "unit_price": 1800},
        "roof": {"material": "深灰水泥瓦 25–30°", "color": "#4C5054", "cap": "#2F3235"},
        "fence": {"material": "白墙 + 灰瓦压顶", "color": "#F1ECE0", "cap": "#5A5E60", "h": 2200, "unit_price": 650},
        "gate": {"material": "铝艺 + 木饰", "color": "#3A3A38", "price": 16000},
        "paving": {"material": "青石板 + 卵石收边", "color": "#9A9A92", "joint": "#7C7C74", "unit_price": 260},
        "green": {"tree": "#4E6B3E", "tree2": "#637F4B", "lawn": "#86985F", "soil": "#8E7558"},
    },
    "宋式": {
        "style": "宋式",
        "wall": {"material": "仿石漆（水包砂）", "color": "#F0EBDE", "color_name": "米白", "unit_price": 280},
        "base": {"material": "石砌台基", "color": "#6A6A62", "h": 450, "unit_price": 400},
        "accent": {"material": "木色枋柱（铝木）", "color": "#5B4230", "unit_price": 600},
        "window": {"material": "铝包木", "frame": "#5A4433", "glass": "#93A7AD", "unit_price": 2800},
        "roof": {"material": "青灰筒瓦，缓坡", "color": "#565B5C", "cap": "#33383A"},
        "fence": {"material": "白墙 + 木门", "color": "#EFEADC", "cap": "#6E6A62", "h": 2200, "unit_price": 620},
        "gate": {"material": "铝木对开", "color": "#6B4B33", "price": 15000},
        "paving": {"material": "素面石材 + 白砂", "color": "#A5A198", "joint": "#85817A", "unit_price": 280},
        "green": {"tree": "#4C6640", "tree2": "#5F7A4D", "lawn": "#8B9963", "soil": "#8C7657"},
    },
    "侘寂": {
        "style": "侘寂 / 夯土",
        "wall": {"material": "微水泥", "color": "#C9C2B4", "color_name": "水泥米灰", "unit_price": 320},
        "base": {"material": "同色微水泥", "color": "#BDB5A6", "h": 400, "unit_price": 320},
        "accent": {"material": "夯土板", "color": "#B99B79", "unit_price": 380},
        "window": {"material": "断桥铝系统窗", "frame": "#3F3A34", "glass": "#8FA2A6", "unit_price": 1500},
        "roof": {"material": "薄檐 + 石压顶", "color": "#B9B2A4", "cap": "#6B665C"},
        "fence": {"material": "夯土色饰面 + 石压顶", "color": "#C2B6A2", "cap": "#726A5C", "h": 2100, "unit_price": 600},
        "gate": {"material": "实木对开", "color": "#7A5334", "price": 14000},
        "paving": {"material": "水洗石 + 汀步", "color": "#B0A897", "joint": "#938B7C", "unit_price": 220},
        "green": {"tree": "#5A6E45", "tree2": "#6E8053", "lawn": "#909A6A", "soil": "#9C8265"},
    },
}

ALIAS = {"现代": "现代简约", "现代风": "现代简约", "极简": "现代简约",
         "中式": "新中式", "宋": "宋式", "夯土": "侘寂"}


def preset(name):
    key = ALIAS.get((name or "").strip(), (name or "").strip())
    if key not in BUILTIN_PRESETS:
        key = "现代简约"
    import json as _json
    return _json.loads(_json.dumps(BUILTIN_PRESETS[key]))


def merge(base, over):
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            merge(base[k], v)
        else:
            base[k] = v
    return base


# ---------------------------------------------------------------- 材质表

def material_table(fac):
    """facade.json -> 材质字典。scope='ext' 的才计入外装造价。"""
    w, b, a = fac["wall"], fac["base"], fac["accent"]
    win, roof, fence = fac["window"], fac["roof"], fac["fence"]
    gate, pav, green = fac["gate"], fac["paving"], fac["green"]
    M = {}

    def put(k, name, color, tex, price=0, rough=0.85, metal=0.0, scope="ext", alpha=1.0):
        M[k] = {"name": name, "color": color, "tex": tex, "price": price,
                "rough": rough, "metal": metal, "scope": scope, "alpha": alpha,
                "joint": pav.get("joint", "#8E8A82")}

    put("wall", w["material"], w["color"], "grit", w.get("unit_price", 110))
    put("base", b["material"], b["color"], "stone", b.get("unit_price", 350), rough=0.7)
    put("accent", a["material"], a["color"], "wood", a.get("unit_price", 450), metal=0.25)
    put("frame", "断桥铝窗框 / 金属收边", win["frame"], "metal", 0, rough=0.35, metal=0.75)
    put("glass", win["material"] + "（玻璃）", win["glass"], "glass",
        win.get("unit_price", 1500), rough=0.08, metal=0.1, alpha=0.92)
    put("railglass", "阳台玻璃栏板", win["glass"], "glass", 600,
        rough=0.1, metal=0.1, alpha=0.6)
    put("door", "入户门 / 门扇", shade(a["color"], 0.72), "wood", 0, metal=0.2)
    put("void", "门洞深处", "#2B2B29", "flat", 0, scope="other")
    put("roof", roof["material"], roof["color"],
        "tile" if "瓦" in roof["material"] else "flat", 0, rough=0.9)
    put("cap", "女儿墙 / 院墙压顶", roof["cap"], "stone", 0, rough=0.65)
    put("fence", fence["material"], fence["color"], "flat", fence.get("unit_price", 550))
    put("fencecap", "院墙压顶", fence["cap"], "stone", 0, rough=0.65)
    put("gate", gate["material"], gate["color"], "metal", gate.get("price", 12000),
        rough=0.4, metal=0.7, scope="gate")
    put("paving", pav["material"], pav["color"], "stone", pav.get("unit_price", 200), rough=0.9)
    put("paving2", "停车位 / 深一档铺装", shade(pav["color"], 0.86), "stone",
        pav.get("unit_price", 200), rough=0.9)
    put("ground", "素土 / 未铺装", mix(pav["color"], "#8C8C84", 0.45), "flat", 0, scope="other")
    put("lawn", "草坪", green["lawn"], "grass", 0, scope="other")
    put("soil", "菜地 / 树池", green["soil"], "soil", 0, scope="other")
    put("tree", "乔木冠", green["tree"], "grass", 0, scope="other")
    put("tree2", "乔木冠（亮面）", green["tree2"], "grass", 0, scope="other")
    put("trunk", "树干", "#6B5842", "wood", 0, scope="other")
    put("slab", "楼板 / 室内结构", "#CFC9BC", "flat", 0, scope="other")
    put("floor_in", "室内地面（示意）", "#C9B08C", "floor", 0, scope="other")
    put("wall_in", "内墙（剖切矮墙）", "#EDE9E0", "flat", 0, scope="other")
    put("furn", "家具尺度体块", "#9C8A70", "wood", 0, scope="other")
    put("furn2", "家具尺度体块（深）", "#6E7B80", "flat", 0, scope="other")
    put("shadow", "地面投影", "#000000", "flat", 0, scope="other", alpha=0.15)
    return M


# ---------------------------------------------------------------- 面片模型

class Model:
    def __init__(self):
        self.faces = []
        self.stats = {"openings": 0, "windows": 0, "doors": 0, "rooms": 0, "trees": 0}

    def add(self, pts, mat, n, part, tag="shell", lvl=0, k=1.0, a=None):
        if len(pts) < 3:
            return
        self.faces.append({"p": [tuple(p) for p in pts], "m": mat, "n": tuple(n),
                           "part": part, "tag": tag, "lvl": lvl, "k": k,
                           "a": a})

    def box(self, x1, y1, z1, x2, y2, z2, mat, part, tag="shell", lvl=0,
            top=True, bottom=False, sides=True, cap=None):
        """轴对齐长方体；外法线朝外。"""
        if x2 - x1 < 1 or y2 - y1 < 1 or z2 - z1 < 1:
            return
        c = mat
        if sides:
            self.add([(x1, y1, z1), (x2, y1, z1), (x2, y1, z2), (x1, y1, z2)],
                     c, (0, -1, 0), part, tag, lvl)
            self.add([(x2, y2, z1), (x1, y2, z1), (x1, y2, z2), (x2, y2, z2)],
                     c, (0, 1, 0), part, tag, lvl)
            self.add([(x1, y2, z1), (x1, y1, z1), (x1, y1, z2), (x1, y2, z2)],
                     c, (-1, 0, 0), part, tag, lvl)
            self.add([(x2, y1, z1), (x2, y2, z1), (x2, y2, z2), (x2, y1, z2)],
                     c, (1, 0, 0), part, tag, lvl)
        if top:
            self.add([(x1, y1, z2), (x2, y1, z2), (x2, y2, z2), (x1, y2, z2)],
                     cap or c, (0, 0, 1), part + " 顶面", tag, lvl)
        if bottom:
            self.add([(x1, y2, z1), (x2, y2, z1), (x2, y1, z1), (x1, y1, z1)],
                     c, (0, 0, -1), part + " 底面", tag, lvl)


def _map(plane, u, z, x1, y1, x2, y2, depth=0):
    """把 (u,z) 映射到世界坐标；depth>0 表示向墙内退。"""
    if plane == "s":
        return (u, y1 + depth, z)
    if plane == "n":
        return (u, y2 - depth, z)
    if plane == "w":
        return (x1 + depth, u, z)
    return (x2 - depth, u, z)


def _normal(plane):
    return {"s": (0, -1, 0), "n": (0, 1, 0), "w": (-1, 0, 0), "e": (1, 0, 0)}[plane]


def wall_grid(md, plane, u0, u1, z0, z1, openings, x1, y1, x2, y2,
              lvl, part, base_h=0, wall_t=240):
    """按洞口切分墙面 → 生成墙面片 + 洞口侧壁 + 玻璃/门板/框。

    openings: [{"ua","ub","za","zb","kind"}]，kind: win/door/main/opening
    """
    us = [u0, u1]
    zs = [z0, z1]
    for o in openings:
        us += [max(u0, o["ua"]), min(u1, o["ub"])]
        zs += [max(z0, o["za"]), min(z1, o["zb"])]
    if base_h:
        zs.append(min(z1, z0 + base_h))
    us = sorted(set(round(v, 1) for v in us if u0 - 1 <= v <= u1 + 1))
    zs = sorted(set(round(v, 1) for v in zs if z0 - 1 <= v <= z1 + 1))
    n = _normal(plane)

    for i in range(len(us) - 1):
        ua, ub = us[i], us[i + 1]
        for j in range(len(zs) - 1):
            za, zb = zs[j], zs[j + 1]
            if ub - ua < 1 or zb - za < 1:
                continue
            uc, zc = (ua + ub) / 2, (za + zb) / 2
            if any(o["ua"] < uc < o["ub"] and o["za"] < zc < o["zb"] for o in openings):
                continue
            mat = "base" if (base_h and zc < z0 + base_h and lvl == 1) else "wall"
            pts = [_map(plane, ua, za, x1, y1, x2, y2),
                   _map(plane, ub, za, x1, y1, x2, y2),
                   _map(plane, ub, zb, x1, y1, x2, y2),
                   _map(plane, ua, zb, x1, y1, x2, y2)]
            md.add(pts, mat, n, part, "shell", lvl)

    # 洞口：侧壁（进深） + 玻璃/门板 + 框
    dep = wall_t
    for o in openings:
        ua, ub = max(u0, o["ua"]), min(u1, o["ub"])
        za, zb = max(z0, o["za"]), min(z1, o["zb"])
        if ub - ua < 1 or zb - za < 1:
            continue
        fw = 55.0
        # 四片侧壁：用墙面外法线保证可见，亮度压暗
        side = [
            ([(ua, za), (ub, za)], (0, 0, 1)),
            ([(ua, zb), (ub, zb)], (0, 0, -1)),
            ([(ua, za), (ua, zb)], (1, 0, 0)),
            ([(ub, za), (ub, zb)], (-1, 0, 0)),
        ]
        for (p0, p1), sn in side:
            q0 = _map(plane, p0[0], p0[1], x1, y1, x2, y2)
            q1 = _map(plane, p1[0], p1[1], x1, y1, x2, y2)
            r0 = _map(plane, p0[0], p0[1], x1, y1, x2, y2, dep)
            r1 = _map(plane, p1[0], p1[1], x1, y1, x2, y2, dep)
            md.add([q0, q1, r1, r0], "wall", n, part + " 洞口侧壁", "shell", lvl, k=0.82)

        if o["kind"] == "win":
            inner = [_map(plane, ua + fw, za + fw, x1, y1, x2, y2, dep - 30),
                     _map(plane, ub - fw, za + fw, x1, y1, x2, y2, dep - 30),
                     _map(plane, ub - fw, zb - fw, x1, y1, x2, y2, dep - 30),
                     _map(plane, ua + fw, zb - fw, x1, y1, x2, y2, dep - 30)]
            md.add(inner, "glass", n, part + " 玻璃", "shell", lvl)
            # 框：四条窄边
            strips = [((ua, ub, za, za + fw)), ((ua, ub, zb - fw, zb)),
                      ((ua, ua + fw, za, zb)), ((ub - fw, ub, za, zb))]
            for sa, sb, sc, sd in strips:
                q = [_map(plane, sa, sc, x1, y1, x2, y2, 8),
                     _map(plane, sb, sc, x1, y1, x2, y2, 8),
                     _map(plane, sb, sd, x1, y1, x2, y2, 8),
                     _map(plane, sa, sd, x1, y1, x2, y2, 8)]
                md.add(q, "frame", n, part + " 窗框", "shell", lvl)
            # 中横梃
            zm = za + (zb - za) * 0.52
            md.add([_map(plane, ua + fw, zm - 22, x1, y1, x2, y2, 20),
                    _map(plane, ub - fw, zm - 22, x1, y1, x2, y2, 20),
                    _map(plane, ub - fw, zm + 22, x1, y1, x2, y2, 20),
                    _map(plane, ua + fw, zm + 22, x1, y1, x2, y2, 20)],
                   "frame", n, part + " 窗梃", "shell", lvl)
        else:
            if o["kind"] == "opening":
                mat = "void"
            elif o["kind"] == "main":
                mat = "door"
            else:
                mat = "door"
            inner = [_map(plane, ua + 10, za, x1, y1, x2, y2, dep - 20),
                     _map(plane, ub - 10, za, x1, y1, x2, y2, dep - 20),
                     _map(plane, ub - 10, zb - 10, x1, y1, x2, y2, dep - 20),
                     _map(plane, ua + 10, zb - 10, x1, y1, x2, y2, dep - 20)]
            md.add(inner, mat, n, part + (" 门洞" if mat == "void" else " 门扇"),
                   "shell", lvl, k=0.9)
            if mat == "door":
                md.add([_map(plane, ua + 10, za, x1, y1, x2, y2, 8),
                        _map(plane, ua + 70, za, x1, y1, x2, y2, 8),
                        _map(plane, ua + 70, zb - 10, x1, y1, x2, y2, 8),
                        _map(plane, ua + 10, zb - 10, x1, y1, x2, y2, 8)],
                       "frame", n, part + " 门套", "shell", lvl)


# ---------------------------------------------------------------- 体量辅助

def bbox_walls(walls):
    x1 = min(min(w["x1"], w["x2"]) - w.get("t", 240) / 2.0 for w in walls)
    x2 = max(max(w["x1"], w["x2"]) + w.get("t", 240) / 2.0 for w in walls)
    y1 = min(min(w["y1"], w["y2"]) - w.get("t", 240) / 2.0 for w in walls)
    y2 = max(max(w["y1"], w["y2"]) + w.get("t", 240) / 2.0 for w in walls)
    return x1, y1, x2, y2


def _collect_openings(fl, z0, x1, y1, x2, y2, tol=340):
    """把该层门窗分配到 s/n/w/e 四面。spec 的 x/y 是洞口中心。"""
    out = {"s": [], "n": [], "w": [], "e": []}
    for src, kind in ((fl.get("doors") or [], "door"), (fl.get("windows") or [], "win")):
        for d in src:
            w = d.get("w", 900)
            h = d.get("h", 2100)
            z = z0 + (d.get("sill", 0) if kind == "win" else 0)
            k = kind if kind == "win" else ("main" if d.get("kind") == "main"
                                           else "opening" if d.get("kind") == "opening" else "door")
            item = None
            if d.get("dir") == "h":
                if abs(d["y"] - y1) < tol:
                    item, face = d["x"], "s"
                elif abs(d["y"] - y2) < tol:
                    item, face = d["x"], "n"
            else:
                if abs(d["x"] - x1) < tol:
                    item, face = d["y"], "w"
                elif abs(d["x"] - x2) < tol:
                    item, face = d["y"], "e"
            if item is None:
                continue  # 内墙门窗，不在外立面
            u0, u1 = (x1, x2) if face in ("s", "n") else (y1, y2)
            out[face].append({"ua": max(u0, item - w / 2), "ub": min(u1, item + w / 2),
                              "za": z, "zb": min(z0 + fl.get("height", 3300), z + h),
                              "kind": k})
    return out


def _roof(md, spec, fac, x1, y1, x2, y2, ztop, lvl):
    elev = spec.get("elevation") or {}
    if elev.get("roof", "flat") != "flat":
        rh = elev.get("roof_height", 1200)
        W, D = x2 - x1, y2 - y1
        yc, xc = (y1 + y2) / 2, (x1 + x2) / 2
        if W >= D:
            rx = D / 2
            ridge = [(x1 + rx, yc, ztop + rh), (x2 - rx, yc, ztop + rh)]
            md.add([(x1, y1, ztop), (x2, y1, ztop), ridge[1], ridge[0]],
                   "roof", (0, -0.6, 0.8), "坡屋面 南坡", "roof", lvl)
            md.add([(x2, y2, ztop), (x1, y2, ztop), ridge[0], ridge[1]],
                   "roof", (0, 0.6, 0.8), "坡屋面 北坡", "roof", lvl)
            md.add([(x1, y1, ztop), ridge[0], (x1, y2, ztop)],
                   "roof", (-0.8, 0, 0.6), "坡屋面 西坡", "roof", lvl)
            md.add([(x2, y2, ztop), ridge[1], (x2, y1, ztop)],
                   "roof", (0.8, 0, 0.6), "坡屋面 东坡", "roof", lvl)
        else:
            ry = W / 2
            ridge = [(xc, y1 + ry, ztop + rh), (xc, y2 - ry, ztop + rh)]
            md.add([(x1, y1, ztop), ridge[0], ridge[1], (x1, y2, ztop)],
                   "roof", (-0.8, 0, 0.6), "坡屋面 西坡", "roof", lvl)
            md.add([(x2, y2, ztop), ridge[1], ridge[0], (x2, y1, ztop)],
                   "roof", (0.8, 0, 0.6), "坡屋面 东坡", "roof", lvl)
            md.add([(x1, y1, ztop), (x2, y1, ztop), ridge[0]],
                   "roof", (0, -0.6, 0.8), "坡屋面 南坡", "roof", lvl)
            md.add([(x2, y2, ztop), (x1, y2, ztop), ridge[1]],
                   "roof", (0, 0.6, 0.8), "坡屋面 北坡", "roof", lvl)
    else:
        rh = elev.get("roof_height", 1000)
        md.add([(x1, y1, ztop), (x2, y1, ztop), (x2, y2, ztop), (x1, y2, ztop)],
               "roof", (0, 0, 1), "平屋面", "roof", lvl)
        pt = 120
        for (ax, ay, bx, by, n, name) in (
            (x1, y1, x2, y1 + pt, (0, -1, 0), "女儿墙 南"),
            (x1, y2 - pt, x2, y2, (0, 1, 0), "女儿墙 北"),
            (x1, y1, x1 + pt, y2, (-1, 0, 0), "女儿墙 西"),
            (x2 - pt, y1, x2, y2, (1, 0, 0), "女儿墙 东"),
        ):
            md.box(ax, ay, ztop, bx, by, ztop + rh, "wall", name, "roof", lvl,
                   top=True, cap="cap")


def _tree(md, x, y, w, d, z, mat, mat2):
    cx, cy = x + w / 2, y + d / 2
    r = min(w, d) / 2
    trunk_r = max(110, r * 0.16)
    # 树干：8 边棱柱
    n = 8
    ring = [(cx + trunk_r * math.cos(2 * math.pi * i / n),
             cy + trunk_r * math.sin(2 * math.pi * i / n)) for i in range(n)]
    for i in range(n):
        j = (i + 1) % n
        md.add([(ring[i][0], ring[i][1], z), (ring[j][0], ring[j][1], z),
                (ring[j][0], ring[j][1], z + 1900), (ring[i][0], ring[i][1], z + 1900)],
               "trunk", (ring[i][0] - cx, ring[i][1] - cy, 0), "树干", "site")
    # 树冠：两层低模球
    for cz, cr, mm in ((z + 2600, r * 1.05, mat), (z + 3500, r * 0.78, mat2)):
        nu, nv = 10, 5
        for a in range(nv):
            t0, t1 = math.pi * a / nv, math.pi * (a + 1) / nv
            for b in range(nu):
                p0, p1 = 2 * math.pi * b / nu, 2 * math.pi * (b + 1) / nu
                def pt(t, p):
                    return (cx + cr * math.sin(t) * math.cos(p),
                            cy + cr * math.sin(t) * math.sin(p),
                            cz + cr * 0.82 * math.cos(t))
                q = [pt(t0, p0), pt(t1, p0), pt(t1, p1), pt(t0, p1)]
                md.add(q, mm, (math.sin((t0 + t1) / 2) * math.cos((p0 + p1) / 2),
                               math.sin((t0 + t1) / 2) * math.sin((p0 + p1) / 2),
                               math.cos((t0 + t1) / 2)), "树冠", "site")
    md.stats["trees"] += 1


def _furniture(md, r, z0):
    """按房间类型放 1–2 个尺度体块（不是布置方案）。"""
    x, y, w, d = r["x"], r["y"], r["w"], r["d"]
    t = r.get("type", "")
    cx, cy = x + w / 2, y + d / 2

    def fb(dx, dy, dw, dd, h, mat="furn"):
        md.box(cx + dx - dw / 2, cy + dy - dd / 2, z0 + 30,
               cx + dx + dw / 2, cy + dy + dd / 2, z0 + 30 + h,
               mat, r["name"] + " 家具", "furniture", r.get("level", 1))

    if t in ("bedroom", "elder"):
        fb(0, -d * 0.12, min(2000, w * 0.62), min(1500, d * 0.55), 520)
        fb(-w * 0.32, -d * 0.33, 450, 400, 480, "furn2")
    elif t == "living":
        fb(0, d * 0.22, min(2200, w * 0.6), 850, 420, "furn2")
        fb(0, -d * 0.12, 1100, 600, 380)
    elif t == "dining":
        fb(0, 0, min(1500, w * 0.55), min(900, d * 0.4), 750)
    elif t == "kitchen":
        fb(0, d * 0.34, min(2400, w * 0.82), 600, 850, "furn2")
    elif t in ("toilet", "utility"):
        fb(-w * 0.2, -d * 0.2, 700, 400, 420)
    elif t == "study":
        fb(0, d * 0.2, min(1400, w * 0.6), 650, 740)
    elif t == "closet":
        fb(0, d * 0.3, min(1800, w * 0.8), 550, 2200, "furn2")
    elif t == "stair":
        steps = 9
        for i in range(steps):
            sy = y + 200 + i * (d - 400) / steps
            md.box(x + 120, sy, z0 + 30 + i * 170, x + w - 120,
                   sy + (d - 400) / steps - 40, z0 + 30 + (i + 1) * 170,
                   "slab", "楼梯踏步", "furniture", r.get("level", 1))


# ---------------------------------------------------------------- 主构造

def build_model(spec, fac, opts=None):
    """返回 {"faces", "mats", "meta", "stats"}"""
    opts = opts or {}
    md = Model()
    M = material_table(fac)
    site = spec["site"]
    W, D = site["width"], site["depth"]
    floors = sorted(spec["floors"], key=lambda f: f["level"])

    # ---- 1. 地面与分区
    md.add([(0, 0, 0), (W, 0, 0), (W, D, 0), (0, D, 0)], "ground", (0, 0, 1),
           "地块基底", "site")
    for z in site.get("zones") or []:
        zz = 6
        x, y, w, d = z["x"], z["y"], z["w"], z["d"]
        typ = z.get("type", "")
        if typ == "tree":
            md.add([(x, y, zz), (x + w, y, zz), (x + w, y + d, zz), (x, y + d, zz)],
                   "soil", (0, 0, 1), z["name"] + " 树池", "site")
            _tree(md, x, y, w, d, zz, "tree", "tree2")
            continue
        mat = ("soil" if typ == "garden" else "lawn" if typ == "lawn"
               else "paving2" if typ == "parking"
               else "paving" if typ in ("thresh", "dry", "court")
               else "slab" if typ in ("septic", "well") else "ground")
        md.add([(x, y, zz), (x + w, y, zz), (x + w, y + d, zz), (x, y + d, zz)],
               mat, (0, 0, 1), z["name"], "site")

    # ---- 2. 主楼逐层
    z = 0
    boxes = []
    for f in floors:
        walls = f.get("walls") or []
        if walls:
            x1, y1, x2, y2 = bbox_walls(walls)
        else:
            fp = (f.get("footprint") or [{}])[0]
            x1, y1 = fp.get("x", 0), fp.get("y", 0)
            x2, y2 = x1 + fp.get("w", 0), y1 + fp.get("d", 0)
        h = f.get("height", 3300)
        lvl = f["level"]
        boxes.append({"level": lvl, "z0": z, "z1": z + h, "h": h,
                      "x1": x1, "y1": y1, "x2": x2, "y2": y2})
        ops = _collect_openings(f, z, x1, y1, x2, y2)
        base_h = fac["base"].get("h", 450) if lvl == 1 else 0
        for face in ("s", "n", "w", "e"):
            u0, u1 = (x1, x2) if face in ("s", "n") else (y1, y2)
            wall_grid(md, face, u0, u1, z, z + h, ops[face], x1, y1, x2, y2,
                      lvl, "%dF %s墙" % (lvl, {"s": "南", "n": "北", "w": "西", "e": "东"}[face]),
                      base_h=base_h)
            for o in ops[face]:
                md.stats["openings"] += 1
                md.stats["windows" if o["kind"] == "win" else "doors"] += 1
        # 楼板（中间层）/ 屋面（最上层在后面统一加）
        if lvl != floors[-1]["level"]:
            md.add([(x1, y1, z + h), (x2, y1, z + h), (x2, y2, z + h), (x1, y2, z + h)],
                   "slab", (0, 0, 1), "%dF 楼板" % lvl, "shell", lvl)
        # 阳台
        for b in f.get("balconies") or []:
            bx, by, bw, bd = b["x"], b["y"], b["w"], b["d"]
            md.box(bx, by, z - 120, bx + bw, by + bd, z, "slab",
                   "%dF 悬挑阳台板" % lvl, "shell", lvl, cap="cap")
            gh = 1100
            dirn = b.get("dir", "s")
            if dirn == "s":
                md.add([(bx, by, z), (bx + bw, by, z), (bx + bw, by, z + gh), (bx, by, z + gh)],
                       "railglass", (0, -1, 0), "%dF 阳台玻璃栏板" % lvl, "shell", lvl, a=0.55)
                md.add([(bx, by, z + gh), (bx + bw, by, z + gh),
                        (bx + bw, by, z + gh + 60), (bx, by, z + gh + 60)],
                       "frame", (0, 0, 1), "阳台扶手", "shell", lvl)
            # 阳台门头点缀（accent 只占 10%，不做整面木墙）
            md.add([(bx, by + bd, z + 2350), (bx + bw, by + bd, z + 2350),
                    (bx + bw, by + bd, z + 2750), (bx, by + bd, z + 2750)],
                   "accent", (0, 1, 0), "%dF 阳台木色门头" % lvl, "shell", lvl)
            # 阳台侧板
            for sx in (bx, bx + bw - 100):
                md.box(sx, by, z, sx + 100, by + bd, z + 1100, "slab",
                       "%dF 阳台侧板" % lvl, "shell", lvl, cap="cap")
        z += h
    top = boxes[-1]
    _roof(md, spec, fac, top["x1"], top["y1"], top["x2"], top["y2"],
          top["z1"], top["level"])

    # ---- 3. 院墙 + 院门
    fe = site.get("fence") or {}
    ft, fh = fe.get("t", 240), fac["fence"].get("h", fe.get("h", 2200))
    gate = fe.get("gate") or {}
    gx, gw = gate.get("x", W / 2), gate.get("w", 3000)
    gside = gate.get("side", "s")
    segs = []
    if gside == "s":
        segs += [(0, 0, gx - gw / 2, 0), (gx + gw / 2, 0, W, 0)]
    else:
        segs += [(0, 0, W, 0)]
    segs += [(0, D, W, D), (0, 0, 0, D), (W, 0, W, D)]
    for (ax, ay, bx, by) in segs:
        if abs(bx - ax) + abs(by - ay) < 1:
            continue
        if ay == by == 0:
            wname = "院墙 南段"
        elif ay == by == D:
            wname = "院墙 北段"
        elif ax == bx == 0:
            wname = "院墙 西段"
        else:
            wname = "院墙 东段"
        x1, x2 = min(ax, bx) - (ft / 2 if ax == bx else 0), max(ax, bx) + (ft / 2 if ax == bx else 0)
        y1, y2 = min(ay, by) - (ft / 2 if ay == by else 0), max(ay, by) + (ft / 2 if ay == by else 0)
        md.box(x1, y1, 0, x2, y2, fh, "fence", wname, "site", cap="fencecap")
    # 门柱 + 门扇
    if gside == "s":
        for px in (gx - gw / 2, gx + gw / 2):
            md.box(px - 180, -ft / 2, 0, px + 180, ft / 2,
                   gate.get("h", 2400) + 200, "fence", "门柱", "site", cap="fencecap")
        gh = gate.get("h", 2400)
        for i in (0, 1):
            dx0 = gx - gw / 2 + i * gw / 2
            dx1 = dx0 + gw / 2
            md.box(dx0 + 40, 0, 60, dx1 - 40, 70, gh, "gate",
                   "院门 %s扇" % ("左" if i == 0 else "右"), "site")
            # 门扇竖梃线（用细面片表达）
            for k in range(1, 5):
                vx = dx0 + 40 + (dx1 - dx0 - 80) * k / 5
                md.add([(vx, -4, 90), (vx + 26, -4, 90), (vx + 26, -4, gh - 90),
                        (vx, -4, gh - 90)], "frame", (0, -1, 0), "门扇竖梃", "site")

    # ---- 4. 配房
    an = site.get("annex")
    if an:
        ax, ay, aw, ad = an["x"], an["y"], an["w"], an["d"]
        ah = an.get("h", 3000)
        md.box(ax, ay, 0, ax + aw, ay + ad, ah, "wall", "配房 · " + an.get("name", ""),
               "site", cap="roof")
        # 配房门（朝后院，简化为深色门洞）
        md.add([(ax + aw * 0.3, ay + ad, 0), (ax + aw * 0.7, ay + ad, 0),
                (ax + aw * 0.7, ay + ad, 2100), (ax + aw * 0.3, ay + ad, 2100)],
               "door", (0, 1, 0), "配房检修门", "site")

    # ---- 5. 揭顶：室内地面 / 内墙 / 家具
    if opts.get("interior", True):
        for idx, f in enumerate(floors):
            b = boxes[idx]
            z0 = b["z0"]
            for r in f.get("rooms") or []:
                rr = dict(r)
                rr["level"] = f["level"]
                md.add([(r["x"], r["y"], z0 + 20), (r["x"] + r["w"], r["y"], z0 + 20),
                        (r["x"] + r["w"], r["y"] + r["d"], z0 + 20),
                        (r["x"], r["y"] + r["d"], z0 + 20)],
                       "floor_in", (0, 0, 1), r["name"] + " 室内地面", "interior", f["level"])
                _furniture(md, rr, z0)
                md.stats["rooms"] += 1
            # 内墙（剖切矮墙，高 1500）
            for wl in f.get("walls") or []:
                t = wl.get("t", 120)
                wx1, wy1, wx2, wy2 = wl["x1"], wl["y1"], wl["x2"], wl["y2"]
                if abs(wy1 - wy2) < 1:
                    ix1, iy1, ix2, iy2 = min(wx1, wx2), wy1 - t / 2, max(wx1, wx2), wy1 + t / 2
                else:
                    ix1, iy1, ix2, iy2 = wx1 - t / 2, min(wy1, wy2), wx1 + t / 2, max(wy1, wy2)
                md.box(ix1, iy1, z0 + 20, ix2, iy2, z0 + 1500,
                       "wall_in", "%dF 内墙" % f["level"], "interior", f["level"],
                       cap="wall_in")

    # ---- 6. 地面投影（示意，太阳西南上方）
    L = (-0.5, -0.6, 0.62)
    off = (-L[0] / L[2] * 0.35, -L[1] / L[2] * 0.35)

    def shadow_box(x1, y1, x2, y2, h):
        dx, dy = off[0] * h, off[1] * h
        md.add([(x1, y1, 8), (x2, y1, 8), (x2 + dx, y1 + dy, 8), (x1 + dx, y1 + dy, 8)],
               "shadow", (0, 0, 1), "地面投影", "shadow", a=0.15)
        md.add([(x2, y1, 8), (x2, y2, 8), (x2 + dx, y2 + dy, 8), (x2 + dx, y1 + dy, 8)],
               "shadow", (0, 0, 1), "地面投影", "shadow", a=0.15)

    shadow_box(top["x1"], top["y1"], top["x2"], top["y2"], top["z1"])
    if an:
        shadow_box(an["x"], an["y"], an["x"] + an["w"], an["y"] + an["d"], an.get("h", 3000))

    return {"faces": md.faces, "mats": M, "stats": md.stats,
            "meta": {"site": [W, D], "boxes": boxes,
                     "style": fac.get("style", ""),
                     "height": top["z1"] + (spec.get("elevation") or {}).get("roof_height", 1000)}}


# ---------------------------------------------------------------- 面积

def face_area(p):
    """3D 多边形面积（Newell），返回 m²"""
    nx = ny = nz = 0.0
    for i in range(len(p)):
        a, b = p[i], p[(i + 1) % len(p)]
        nx += (a[1] - b[1]) * (a[2] + b[2])
        ny += (a[2] - b[2]) * (a[0] + b[0])
        nz += (a[0] - b[0]) * (a[1] + b[1])
    return 0.5 * math.sqrt(nx * nx + ny * ny + nz * nz) / 1e6
