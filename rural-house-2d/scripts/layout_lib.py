#!/usr/bin/env python3
"""布局辅助库：只给房间矩形，墙 / 窗 / 楼梯自动生成，门显式指定。

用途：做多方案比选时，改房间排布不必重画墙线——房间边界即墙中线，
公共边自动去重，外墙自动 240；窗按房间类型套用统一窗台/窗高并避开已开门洞。

用法（在项目脚本里）：
    import layout_lib as L
    rooms = [L.room("客厅", "living", 6820, 6120, 4600, 4500, 0.22), ...]
    doors = [L.door(4620, 7200, 1300, "v", kind="main", h=2400), ...]
    f1 = L.make_floor(1, 3300, rooms, doors, (4620, 6120, 14880, 17380))
"""
# 各房间类型的默认窗台高 / 窗高（mm）
SILL = {"living": (300, 2400), "elder": (600, 1800), "bedroom": (900, 1500),
        "dining": (900, 1500), "kitchen": (1100, 1100), "study": (900, 1500),
        "toilet": (1500, 900), "utility": (1200, 900), "corridor": (1800, 900),
        "storage": (1500, 900), "stair": (1800, 1100)}


def wall(x1, y1, x2, y2, t=120):
    return {"x1": x1, "y1": y1, "x2": x2, "y2": y2, "t": t}


def room(name, rtype, x, y, w, d, ratio=None):
    r = {"name": name, "type": rtype, "x": x, "y": y, "w": w, "d": d}
    if ratio is not None:
        r["window_ratio"] = ratio
    return r


def door(x, y, w, d="h", kind="opening", h=2100, swing=1):
    return {"x": x, "y": y, "dir": d, "w": w, "h": h, "kind": kind, "swing": swing}


def win(x, y, w, d="h", sill=900, h=1500):
    return {"x": x, "y": y, "dir": d, "w": w, "sill": sill, "h": h}


def walls_from_rooms(rooms, bounds):
    """外墙 240 + 房间公共边 120（按坐标去重，避免重复画线）。"""
    x0, y0, x1, y1 = bounds
    ws = [wall(x0, y0, x1, y0, 240), wall(x0, y1, x1, y1, 240),
          wall(x0, y0, x0, y1, 240), wall(x1, y0, x1, y1, 240)]
    seen = set()
    for r in rooms:
        rx0, ry0 = r["x"], r["y"]
        rx1, ry1 = r["x"] + r["w"], r["y"] + r["d"]
        for seg in ((rx0, ry0, rx1, ry0), (rx0, ry1, rx1, ry1),
                    (rx0, ry0, rx0, ry1), (rx1, ry0, rx1, ry1)):
            a, b, c, d = seg
            if b == d and b in (y0, y1):
                continue
            if a == c and a in (x0, x1):
                continue
            key = tuple(sorted([(a, b), (c, d)]))
            if key in seen:
                continue
            seen.add(key)
            ws.append(wall(a, b, c, d, 120))
    return ws


def windows_from_rooms(rooms, bounds, doors):
    """外墙开窗：宽度 = min(2000, 边长-700)，遇门洞则跳过该段。"""
    x0, y0, x1, y1 = bounds
    out = []
    for r in rooms:
        t = r.get("type", "bedroom")
        sill, hgt = SILL.get(t, (900, 1500))
        rx0, ry0 = r["x"], r["y"]
        rx1, ry1 = rx0 + r["w"], ry0 + r["d"]
        sides = []
        if abs(ry0 - y0) < 1:
            sides.append(("h", y0, rx0, rx1))
        if abs(ry1 - y1) < 1:
            sides.append(("h", y1, rx0, rx1))
        if abs(rx0 - x0) < 1:
            sides.append(("v", x0, ry0, ry1))
        if abs(rx1 - x1) < 1:
            sides.append(("v", x1, ry0, ry1))
        for dr, line, lo, hi in sides:
            length = hi - lo
            ww = min(2000, length - 700)
            if length < 1500 or ww < 900:
                continue
            center = (lo + hi) / 2
            clash = False
            for od in doors:
                if od["dir"] != dr:
                    continue
                if dr == "h" and abs(od["y"] - line) < 1 and abs(od["x"] - center) < (od["w"] + ww) / 2 + 200:
                    clash = True
                if dr == "v" and abs(od["x"] - line) < 1 and abs(od["y"] - center) < (od["w"] + ww) / 2 + 200:
                    clash = True
            if clash:
                continue
            if dr == "h":
                out.append(win(int(center), line, int(ww), "h", sill, hgt))
            else:
                out.append(win(line, int(center), int(ww), "v", sill, hgt))
    return out


def assert_no_overlap(rooms, tol=50):
    """房间矩形重叠即抛错（生成阶段拦截，别等到出图门禁）。

    两块矩形只能共边，不能相交；重叠处会画出两条互相矛盾的墙。
    """
    for i in range(len(rooms)):
        for j in range(i + 1, len(rooms)):
            a, b = rooms[i], rooms[j]
            ix = min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"])
            iy = min(a["y"] + a["d"], b["y"] + b["d"]) - max(a["y"], b["y"])
            if ix > tol and iy > tol:
                raise ValueError(
                    f"「{a['name']}」与「{b['name']}」重叠 {ix}×{iy} mm——"
                    f"改 x/y/w/d 使两块矩形只共边不相交")
    return True


def make_floor(level, height, rooms, doors, bounds, stair_name="楼梯间"):
    """组装一层：墙/窗自动，stairs 自动挂到楼梯间。房间重叠会直接抛错。"""
    assert_no_overlap(rooms)
    stairs = None
    for r in rooms:
        if r["name"] == stair_name:
            stairs = {"x": r["x"], "y": r["y"], "w": r["w"], "d": r["d"], "shape": "u"}
    return {"level": level, "height": height,
            "walls": walls_from_rooms(rooms, bounds),
            "rooms": rooms, "stairs": stairs, "doors": doors,
            "windows": windows_from_rooms(rooms, bounds, doors)}


def summarize(spec, check_fn):
    """统计 FAIL/WARN 与关键动线指标，供多方案比选表使用。"""
    res = check_fn(spec)
    out = {"FAIL": 0, "WARN": 0, "items": res}
    for lv, title, detail in res:
        if lv in ("FAIL", "WARN"):
            out[lv] += 1
            out.setdefault("warns", []).append(f"{title}：{detail}")
    return out


# ---------------- 非矩形轮廓（L 形 / 前后分栋）----------------
def _covered(seg, outline, tol=1.5):
    """房间边是否整段落在某段外墙中心线上（是则该段不画内墙、可开窗）。"""
    x1, y1, x2, y2 = seg
    for ox1, oy1, ox2, oy2 in outline:
        if abs(y1 - y2) < tol and abs(oy1 - oy2) < tol and abs(y1 - oy1) < tol:
            lo, hi = sorted((x1, x2))
            olo, ohi = sorted((ox1, ox2))
            if lo >= olo - tol and hi <= ohi + tol:
                return True
        if abs(x1 - x2) < tol and abs(ox1 - ox2) < tol and abs(x1 - ox1) < tol:
            lo, hi = sorted((y1, y2))
            olo, ohi = sorted((oy1, oy2))
            if lo >= olo - tol and hi <= ohi + tol:
                return True
    return False


def walls_from_outline(rooms, outline):
    """外墙按 outline 显式给（240），其余房间公共边自动 120 并去重。"""
    ws = [wall(*s, t=240) for s in outline]
    seen = set()
    for r in rooms:
        a, b = r["x"], r["y"]
        c, d = a + r["w"], b + r["d"]
        for seg in ((a, b, c, b), (a, d, c, d), (a, b, a, d), (c, b, c, d)):
            if _covered(seg, outline):
                continue
            key = tuple(sorted([(seg[0], seg[1]), (seg[2], seg[3])]))
            if key in seen:
                continue
            seen.add(key)
            ws.append(wall(*seg, t=120))
    return ws


def windows_from_outline(rooms, outline, doors):
    """只在外墙段开窗；窗宽 min(2000, 边长-700)，遇门洞跳过。"""
    out = []
    for r in rooms:
        t = r.get("type", "bedroom")
        sill, hgt = SILL.get(t, (900, 1500))
        a, b = r["x"], r["y"]
        c, d = a + r["w"], b + r["d"]
        for seg, dr in (((a, b, c, b), "h"), ((a, d, c, d), "h"),
                        ((a, b, a, d), "v"), ((c, b, c, d), "v")):
            if not _covered(seg, outline):
                continue
            length = (c - a) if dr == "h" else (d - b)
            ww = min(2000, length - 700)
            if length < 1600 or ww < 900:
                continue
            if dr == "h":
                line, center = seg[1], (a + c) / 2
            else:
                line, center = seg[0], (b + d) / 2
            clash = False
            for od in doors:
                if od["dir"] != dr:
                    continue
                if dr == "h" and abs(od["y"] - line) < 1 and \
                        abs(od["x"] - center) < (od["w"] + ww) / 2 + 250:
                    clash = True
                if dr == "v" and abs(od["x"] - line) < 1 and \
                        abs(od["y"] - center) < (od["w"] + ww) / 2 + 250:
                    clash = True
            if clash:
                continue
            if dr == "h":
                out.append(win(int(center), int(line), int(ww), "h", sill, hgt))
            else:
                out.append(win(int(line), int(center), int(ww), "v", sill, hgt))
    return out


def make_floor_outline(level, height, rooms, doors, outline, stair_name="楼梯间"):
    stairs = None
    for r in rooms:
        if r["name"] == stair_name:
            stairs = {"x": r["x"], "y": r["y"], "w": r["w"], "d": r["d"], "shape": "u"}
    return {"level": level, "height": height,
            "walls": walls_from_outline(rooms, outline),
            "rooms": rooms, "stairs": stairs, "doors": doors,
            "windows": windows_from_outline(rooms, outline, doors)}


# ---------------- 门：按房间关系自动定位 ----------------
def door_between(a, b, w=900, frac=0.5, kind="opening", h=2100, swing=1):
    """在两房间的公共墙上开门（取重叠段，位置按 frac 取点并自动内缩）。"""
    ax, ay, aw, ad = a["x"], a["y"], a["w"], a["d"]
    bx, by, bw, bd = b["x"], b["y"], b["w"], b["d"]
    for (pa, pb) in ((a, b), (b, a)):
        if abs(pa["x"] + pa["w"] - pb["x"]) <= 2:      # 竖墙
            lo, hi = max(pa["y"], pb["y"]), min(pa["y"] + pa["d"], pb["y"] + pb["d"])
            if hi - lo < w + 100:
                continue
            cy = min(max(lo + w / 2 + 60, lo + (hi - lo) * frac), hi - w / 2 - 60)
            return door(int(pb["x"]), int(cy), w, "v", kind=kind, h=h, swing=swing)
        if abs(pa["y"] + pa["d"] - pb["y"]) <= 2:      # 横墙
            lo, hi = max(pa["x"], pb["x"]), min(pa["x"] + pa["w"], pb["x"] + pb["w"])
            if hi - lo < w + 100:
                continue
            cx = min(max(lo + w / 2 + 60, lo + (hi - lo) * frac), hi - w / 2 - 60)
            return door(int(cx), int(pb["y"]), w, "h", kind=kind, h=h, swing=swing)
    raise ValueError(f"{a['name']} 与 {b['name']} 之间没有足够长的公共墙（门宽 {w}）")


def door_out(room, side, w=900, frac=0.5, kind="opening", h=2100):
    """在外墙上开门：side = n/s/w/e。"""
    if side in ("n", "s"):
        y = room["y"] + room["d"] if side == "n" else room["y"]
        x = room["x"] + room["w"] * frac
        return door(int(x), int(y), w, "h", kind=kind, h=h)
    x = room["x"] + room["w"] if side == "e" else room["x"]
    y = room["y"] + room["d"] * frac
    return door(int(x), int(y), w, "v", kind=kind, h=h)
