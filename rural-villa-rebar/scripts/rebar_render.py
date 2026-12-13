#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""农村自建别墅 配筋图出图器（方案级，纯 Python 标准库，输出 SVG + HTML + report.md）。

用法：
    python rebar_render.py --spec spec.json --structure rebar/structure.json --out rebar/
    [--depth full|compact|foundation_slab] [--no-watermark] [--no-sheet] [--scale 100]

⚠ 每张图带"方案级配筋示意 · 不得用于施工"水印。
"""

import argparse
import html
import json
import math
import os
from xml.sax.saxutils import escape

FONT = "Microsoft YaHei, PingFang SC, SimSun, sans-serif"
INK = "#1f1f1f"
WALL = "#2c2c2a"
THIN = "#666660"
MUTED = "#8a8a84"
ACCENT = "#185FA5"
REBAR = "#b02a2a"
GRID = "#9aa4ad"
FILL = "#f4f2ed"
FILL2 = "#e8ecf1"
PAPER = "#ffffff"
WARN = "#b45309"

W, H = 1600, 1130
PLOT = (62, 92, 1470, 840)     # x, y, w, h
DISCLAIMER = "方案级配筋示意 · 不得用于施工"


def E(s):
    return escape(str(s))


class Sheet:
    def __init__(self, title, code, scale, meta, watermark=True):
        self.title = title
        self.code = code
        self.scale = scale
        self.meta = meta
        self.watermark = watermark
        self.buf = []

    def add(self, s):
        self.buf.append(s)

    def text(self, x, y, s, size=16, color=INK, anchor="start", weight="normal",
             rotate=None, opacity=1.0, family=FONT):
        tr = ' transform="rotate(%s %.1f %.1f)"' % (rotate, x, y) if rotate else ""
        self.add('<text x="%.1f" y="%.1f" font-family="%s" font-size="%s" '
                 'fill="%s" text-anchor="%s" font-weight="%s" opacity="%s"%s>%s</text>' %
                 (x, y, family, size, color, anchor, weight, opacity, tr, E(s)))

    def line(self, x1, y1, x2, y2, color=INK, w=1, dash=None, opacity=1.0):
        d = ' stroke-dasharray="%s"' % dash if dash else ""
        self.add('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="%s" '
                 'stroke-width="%s"%s opacity="%s"/>' % (x1, y1, x2, y2, color, w, d, opacity))

    def rect(self, x, y, w, h, fill="none", stroke=INK, sw=1, dash=None, opacity=1.0, rx=0):
        d = ' stroke-dasharray="%s"' % dash if dash else ""
        self.add('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" fill="%s" '
                 'stroke="%s" stroke-width="%s"%s opacity="%s" rx="%s"/>' %
                 (x, y, w, h, fill, stroke, sw, d, opacity, rx))

    def circle(self, x, y, r, fill="none", stroke=INK, sw=1):
        self.add('<circle cx="%.1f" cy="%.1f" r="%.1f" fill="%s" stroke="%s" '
                 'stroke-width="%s"/>' % (x, y, r, fill, stroke, sw))

    def poly(self, pts, fill="none", stroke=INK, sw=1, dash=None, close=False):
        d = ' stroke-dasharray="%s"' % dash if dash else ""
        tag = "polygon" if close else "polyline"
        p = " ".join("%.1f,%.1f" % (a, b) for a, b in pts)
        self.add('<%s points="%s" fill="%s" stroke="%s" stroke-width="%s"%s/>' %
                 (tag, p, fill, stroke, sw, d))

    def leader(self, x1, y1, x2, y2, label, color=INK, size=14, anchor="start"):
        self.line(x1, y1, x2, y2, color, 0.9)
        self.circle(x1, y1, 2.2, color, color, 1)
        self.text(x2 + (4 if anchor == "start" else -4), y2 - 5, label,
                  size, color, anchor)

    def dim_h(self, x1, x2, y, label, color=ACCENT):
        self.line(x1, y, x2, y, color, 0.9)
        self.line(x1, y - 5, x1, y + 5, color, 0.9)
        self.line(x2, y - 5, x2, y + 5, color, 0.9)
        self.text((x1 + x2) / 2, y - 8, label, 13, color, "middle")

    def box_title(self, x, y, w, s, color=INK):
        self.rect(x, y, w, 30, "#eef1f4", color, 0.8)
        self.text(x + 10, y + 21, s, 16, color, weight="bold")

    def fit(self, bbox, box=None, pad=46):
        bx, by, bw, bh = box or PLOT
        x0, y0, x1, y1 = bbox
        sw, sh = max(x1 - x0, 1), max(y1 - y0, 1)
        s = min((bw - 2 * pad) / sw, (bh - 2 * pad) / sh)
        left = bx + (bw - sw * s) / 2
        top = by + (bh - sh * s) / 2
        return (lambda x, y: (left + (x - x0) * s, top + (y1 - y) * s)), s

    def frame(self):
        self.rect(28, 28, W - 56, H - 56, "none", INK, 1.6)
        self.rect(42, 42, W - 84, H - 84, "none", THIN, 0.7)
        # 顶部标题带
        self.rect(42, 42, W - 84, 46, "#f1f3f5", THIN, 0.7)
        self.text(60, 73, self.meta.get("project", ""), 19, INK, weight="bold")
        self.text(W - 62, 73, self.title, 20, INK, "end", "bold")
        self.line(42, 88, W - 42, 88, THIN, 0.7)
        # 页脚警示（水印字样本身在最底层，见 save()）
        if self.watermark:
            self.text(64, H - 70, "⚠ " + DISCLAIMER, 17, REBAR, weight="bold")
            self.text(64, H - 48, "须由注册结构工程师依据地勘报告与结构计算书复核签章后方可施工",
                      14, REBAR)
        # 图签
        tx, ty, tw, th = W - 470, H - 168, 428, 126
        self.rect(tx, ty, tw, th, "#fbfbfa", INK, 1.2)
        for i in range(1, 4):
            self.line(tx, ty + i * 31.5, tx + tw, ty + i * 31.5, THIN, 0.7)
        self.line(tx + 250, ty + 31.5, tx + 250, ty + th, THIN, 0.7)
        self.text(tx + 10, ty + 22, "图名  " + self.title, 15, INK, weight="bold")
        self.text(tx + 10, ty + 53, "图号  " + self.code, 14, INK)
        self.text(tx + 262, ty + 53, "比例  " + self.scale, 14, INK)
        self.text(tx + 10, ty + 85, "体系  %s / %d度 %d级" %
                  (self.meta.get("system", ""), self.meta.get("intensity", 7),
                   self.meta.get("grade", 3)), 14, INK)
        self.text(tx + 262, ty + 85, "日期  " + self.meta.get("date", ""), 14, INK)
        self.text(tx + 10, ty + 116, "L0 方案级 · 非施工图 · 不得施工", 14, REBAR, weight="bold")
        self.text(tx + 262, ty + 116, "单位 mm / 标高 m", 14, THIN)

    def save(self, path):
        self.frame()
        head = ('<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" '
                'viewBox="0 0 %d %d" font-family="%s">' % (W, H, W, H, FONT))
        bg = '<rect width="%d" height="%d" fill="%s"/>' % (W, H, PAPER)
        # 水印置于最底层，避免压住正文
        wm = ""
        if self.watermark:
            wm = ('<text x="%.1f" y="%.1f" font-family="%s" font-size="78" fill="%s" '
                  'text-anchor="middle" font-weight="bold" opacity="0.055" '
                  'transform="rotate(-18 %.1f %.1f)">%s</text>' %
                  (W / 2, H / 2 + 60, FONT, REBAR, W / 2, H / 2 + 60, E(DISCLAIMER)))
        with open(path, "w", encoding="utf-8") as f:
            f.write(head + bg + wm + "\n".join(self.buf) + "</svg>")


# ---------------------------------------------------------------------------
# 通用平面底图
# ---------------------------------------------------------------------------

def draw_base_plan(sh, st, level=0, box=None, show_rooms=True):
    g = st["geometry"]
    bbox = g["bbox"]
    f, s = sh.fit(bbox, box)
    lv = g["levels"][level]
    x0, y0, x1, y1 = bbox
    # 轴线
    for i, gx in enumerate(g["grid_x"]):
        px, _ = f(gx, y0)
        sh.line(px, f(gx, y1)[1] - 14, px, f(gx, y0)[1] + 14, GRID, 0.8, "9,4,2,4")
        sh.circle(px, f(gx, y1)[1] - 26, 13, PAPER, ACCENT, 1)
        sh.text(px, f(gx, y1)[1] - 21, chr(65 + i) if i < 26 else str(i), 12, ACCENT, "middle")
    for j, gy in enumerate(g["grid_y"]):
        _, py = f(x0, gy)
        sh.line(f(x0, gy)[0] - 14, py, f(x1, gy)[0] + 14, py, GRID, 0.8, "9,4,2,4")
        sh.circle(f(x0, gy)[0] - 26, py, 13, PAPER, ACCENT, 1)
        sh.text(f(x0, gy)[0] - 26, py + 5, str(j + 1), 12, ACCENT, "middle")
    # 房间填充
    if show_rooms:
        for r in lv["rooms"]:
            ax, ay = f(r["x"], r["y"] + r["d"])
            bx, by = f(r["x"] + r["w"], r["y"])
            sh.rect(ax, ay, bx - ax, by - ay, FILL, "#d8d5cf", 0.6)
    # 墙线
    for w in lv["walls"]:
        ax, ay = f(w["x1"], w["y1"])
        bx, by = f(w["x2"], w["y2"])
        sh.line(ax, ay, bx, by, WALL, max(2.2, w.get("t", 240) * s * 0.9), opacity=0.82)
    # 外轮廓尺寸
    pxa, pya = f(x0, y0); pxb, pyb = f(x1, y1)
    sh.dim_h(pxb, pxa, pya + 26, "%d" % (x1 - x0))
    sh.text(pxb - 34, (pya + pyb) / 2, "%d" % (y1 - y0), 13, ACCENT, "middle",
            rotate=-90)
    return f, s


def table(sh, x, y, widths, headers, rows, row_h=27, size=13, head_fill="#e9edf2"):
    total = sum(widths)
    sh.rect(x, y, total, row_h, head_fill, THIN, 0.8)
    cx = x
    for w, htxt in zip(widths, headers):
        sh.line(cx, y, cx, y + row_h * (len(rows) + 1), THIN, 0.6)
        sh.text(cx + 6, y + 18, htxt, size, INK, weight="bold")
        cx += w
    sh.line(x + total, y, x + total, y + row_h * (len(rows) + 1), THIN, 0.6)
    for i, row in enumerate(rows):
        ry = y + row_h * (i + 1)
        sh.line(x, ry, x + total, ry, THIN, 0.6)
        cx = x
        for w, val in zip(widths, row):
            sh.text(cx + 6, ry + 18, val, size, INK)
            cx += w
    sh.line(x, y + row_h * (len(rows) + 1), x + total, y + row_h * (len(rows) + 1), THIN, 0.8)
    return y + row_h * (len(rows) + 1)


# ---------------------------------------------------------------------------
# S-00 结构设计总说明
# ---------------------------------------------------------------------------

def s00_notes(sh, st, p, an):
    """两栏排版：左 一/二/三/五，右 四/六；各区块 y 坐标互不重叠。"""
    m = st["meta"]
    L, R = 70, 820

    # ---------- 左栏 ----------
    sh.text(L, 128, "一、工程概况与设计依据", 19, INK, weight="bold")
    info = [
        ["工程名称", m["project"], "结构体系",
         "现浇混凝土框架" if m["system"] == "frame" else
         ("砌体承重（砖混）" if m["system"] == "masonry" else "底框/混合（不推荐）")],
        ["层数 / 层高", "%d 层 / %s mm" % (len(st["geometry"]["levels"]),
         "/".join(str(l["h"]) for l in st["geometry"]["levels"])),
         "抗震设防", "%d 度 / %.2fg / %d 级 / %s 类场地" %
         (p["structure"]["intensity"], p["structure"]["accel"],
          p["structure"]["grade"], p["structure"]["site_class"])],
        ["混凝土", "%s（主体）/ %s（垫层）" %
         (p["materials"]["concrete"], p["materials"]["cushion"]),
         "钢筋", "%s fy=%s / %s fy=%s MPa" %
         (p["materials"]["main_bar"], p["materials"]["fy"],
          p["materials"]["stirrup"], p["materials"]["fy_stirrup"])],
        ["砌体", p["materials"]["masonry"], "设计年限 / 安全等级",
         "%d 年 / %d 级" % (p["structure"]["design_years"], p["structure"]["safety_level"])],
    ]
    table(sh, L, 142, [110, 250, 110, 250], ["项目", "内容", "项目", "内容"], info, 28, 12)

    sh.text(L, 302, "主要依据：GB 55001/55002/55003/55008-2021、GB 50010-2010(2015)、GB 50009-2012、", 12, THIN)
    sh.text(L, 320, "GB 50011-2010(2016)、GB 50007-2011、GB 50003-2011、22G101-1/-2/-3、", 12, THIN)
    sh.text(L, 338, "22G614-1、G322-1~4、《农村危房改造基本安全技术导则》。", 12, THIN)
    sh.text(L, 356, "注：22G101 系列 2022-05-01 实施替代 16G101；混凝土最低 C25、HPB300 末端 180°弯钩。", 12, WARN)

    sh.text(L, 392, "二、荷载与组合", 19, INK, weight="bold")
    loads = [
        ["卧室 / 客厅 / 厨房 / 走廊 / 楼梯", "2.0", "卫生间 / 阳台", "2.5"],
        ["储藏室", "5.0", "屋面（不上人 / 上人）", "0.5 / 2.0"],
        ["楼面恒载 gk", "%.2f" % p["loads"]["floor_dead"], "屋面恒载 gk",
         "%.2f" % p["loads"]["roof_dead"]],
        ["基本组合", "p = %.1f·gk + %.1f·qk" %
         (p["loads"]["gamma_g"], p["loads"]["gamma_q"]),
         "依据", "GB 55001 §3.1.13（强条）"],
    ]
    table(sh, L, 406, [230, 150, 180, 160],
          ["项目", "标准值 kN/m²", "项目", "标准值 kN/m²"], loads, 26, 12)

    sh.text(L, 570, "三、混凝土保护层（最外层钢筋外缘起算，50 年）", 19, INK, weight="bold")
    cov = [
        ["一类（室内干燥）", "15", "20", "楼板 / 梯板 15；梁柱 20"],
        ["二 a（厨卫、潮湿）", "20", "25", "厨卫板、屋面板取 20"],
        ["二 b（露天、干湿交替）", "25", "35", "露台、女儿墙按此复核"],
        ["基础（有 C15 垫层 100）", "40", "40", "无垫层时 ≥70"],
    ]
    table(sh, L, 584, [190, 90, 90, 350],
          ["环境类别", "板/墙 mm", "梁/柱 mm", "本工程取值与说明"], cov, 26, 12)

    sh.text(L, 748, "五、通用构造说明", 19, INK, weight="bold")
    notes = [
        "1  板：楼板厚 ≥100、屋面板 ≥120；受力筋间距 ≤200（h≤150）；最小配筋率 max(0.20%,45ft/fy)。",
        "2  板支座负筋 ≥Φ8@200、≥跨中 1/3；伸入板内双向 ≥短跨/4、单向 ≥L0/5；分布筋 ≥15%。",
        "3  双向板短向底筋在下；板底筋伸入支座 ≥5d 且过中心线；板伸入承重墙 ≥120。",
        "4  22G101-1：负筋跨中端取消 90°弯钩；HPB300 末端 180°弯钩；端支座弯锚弯后 12d。",
        "5  梁加密区二~四级 max(1.5hb,500)；柱加密 max(长边,Hn/6,500)、底层柱根 ≥Hn/3。",
        "6  砌体：GZ 240×240 / 4Φ12 / Φ6@200；先砌墙后浇柱、马牙槎；2Φ6@500 拉结每边 ≥1000。",
        "7  QL 水平闭合、内横墙间距 ≤8m；GL 每端搁置 ≥250；承重窗间墙 ≥900；承重墙 ≥240。",
        "8  基础埋深 ≥500、垫层 C15/100、保护层 40；负筋设马凳防踩踏；养护 ≥7d。",
        "9  钢筋重量 0.00617·d² kg/m；料表为估算量，正式下料须按 22G 外皮口径翻样。",
    ]
    for i, t in enumerate(notes):
        sh.text(L, 768 + i * 17, t, 12, INK)

    # ---------- 右栏 ----------
    sh.text(R, 128, "四、受拉钢筋锚固与搭接速查（C30 / HRB400 / d≤25）", 18, INK, weight="bold")
    sh.text(R, 150, "lab=α·fy/ft·d=%.2fd；laE=%.2fd（ζaE=%.2f）；llE=ζl·laE（ζl=%.1f）；"
            "la/laE≥200、llE≥300" % (an["lab_coef_d"], an["laE_coef_d"],
                                      an["zeta_aE"], an["zeta_l"]), 12, THIN)
    rows = [[str(r["d"]), str(r["lab"]), str(r["la"]), str(r["laE"]),
             str(r["llE"]), str(r["bend15d"])] for r in an["rows"][:8]]
    table(sh, R, 162, [92, 92, 92, 92, 92, 110],
          ["d", "lab", "la", "laE", "llE", "15d"], rows, 20, 12)
    for i, t in enumerate([
        "仅列 d=6~20；d=22/25 见 structure.json。",
        "ζa 修正：d>25→1.10、环氧涂层→1.25、施工扰动→1.10；保护层 3d→0.80、5d→0.70，可连乘。",
        "搭接区段 1.3llE；梁板墙受拉接头 ≤25%、柱 ≤50%；接头避开梁端/柱端加密区。",
        "搭接区箍筋间距 ≤5d 且 ≤100；HPB300 受拉末端 180°弯钩，弯后直段 ≥3d。",
    ]):
        sh.text(R, 362 + i * 22, t, 12, THIN)

    sh.text(R, 470, "六、本工程关键构造做法一览", 18, INK, weight="bold")
    slabs, beams, cols, fds = st["slabs"], st["beams"], st["columns"], st["foundations"]
    smax = max((b["L"] for b in beams), default=0)
    c0 = cols[0] if cols else {"b": 400, "h": 400}
    f0 = fds[0] if fds else {"a": 1000, "h": 300}
    stair = st.get("stair", {})
    key = [
        ["现浇板", "%d 块 / h=%d~%d" % (len(slabs), min(s["h"] for s in slabs),
                                     max(s["h"] for s in slabs)),
         "双向板短向底筋在下；支座负筋 Φ8@200，分布筋 ≥15%"],
        ["框架梁", "%d 道 / 最大跨 %d" % (len(beams), smax),
         "加密区 max(1.5hb,500)，第一道箍筋距柱边 ≤50"],
        ["框架柱", "%d 根 / %d×%d" % (len(cols), c0["b"], c0["h"]),
         "底层柱根加密 ≥Hn/3；节点核心区按加密区配箍"],
        [(["独立基础", "%d 个 / %d×%d×%d" % (len(fds), f0["a"], f0["a"], f0["h"]),
           "垫层 C15/100、保护层 40；开挖后验槽、及时浇筑"] if (fds and "a" in fds[0]) else
          ["墙下条基", "%d 段 / 宽 %d×高 %d" % (len(fds), max(f["b"] for f in fds), f0["h"]),
           "垫层 C15/100、保护层 40；开挖后验槽、及时浇筑"])] [0],
        ["过梁", "%d 道 / 搁置 250" % len(st["ties"].get("lintels", [])),
         "Ln>2.5m 加大截面并增设腰筋；洞口上方不得砌承重墙"],
        ["填充墙", "抱框柱 / 拉结筋 2Φ6@500",
         "墙长 >5m 或洞口 >2.1m 设构造柱；窄墙垛须现浇或加抱框"],
        ["楼梯", "%s / h=%d / %d 级" % (stair.get("id", "AT1"), stair.get("h", 120),
                                      stair.get("risers", 10)),
         "梯板下部 Φ12@150、上部 Φ10@200；平台板双层双向"],
    ]
    table(sh, R, 484, [110, 220, 390], ["构件", "本工程取值", "构造要点"], key, 26, 12)
    for i, t in enumerate([
        "柱网由 spec 房间角点合并生成，截面按构造下限控制，轴压比须由结构计算复核。",
        "基础尺寸按 fa=%.0f kPa 假定值估算，无地勘报告，正式设计必须按实测承载力重算。" %
        p["foundation"]["fa_kpa"],
    ]):
        sh.text(R, 716 + i * 22, t, 12, WARN)

    chk = st["checks"]
    nf = sum(1 for c in chk if c["level"] == "FAIL")
    nw = sum(1 for c in chk if c["level"] == "WARN")
    npass = sum(1 for c in chk if c["level"] == "PASS")
    sh.text(R, 780, "七、自检摘要（详见 report.md）", 18, INK, weight="bold")
    sh.text(R, 804, "FAIL %d / WARN %d / PASS %d；FAIL 为硬约束，须调整方案后重出图。" %
            (nf, nw, npass), 12, INK)
    warn_codes = [c["code"] for c in chk if c["level"] == "WARN"][:5]
    sh.text(R, 826, "主要待复核：" + "、".join(warn_codes), 12, WARN)
    sh.text(R, 848, "本套图尺寸单位 mm、标高单位 m，比例见各图图签；", 12, THIN)
    sh.text(R, 870, "钢筋规格以 22G101 平法标注为准，bars.csv 仅供工程量估算。", 12, THIN)

    # 免责声明框（避开右下角图签 x≥1130、y≥962）
    sh.rect(L, 930, 1045, 102, "#fdf1f1", REBAR, 1.4)
    sh.text(L + 18, 958, "⚠ 免责声明（重要）", 18, REBAR, weight="bold")
    sh.text(L + 18, 984, "本套图为 L0 方案级配筋示意，用于方案沟通与工程量估算，不是结构施工图；"
            "未做地勘、地震作用计算、风荷载与整体结构分析。", 13.5, REBAR)
    sh.text(L + 18, 1008, "不得用于施工、报建、审图或钢筋下料。正式施工前必须由注册结构工程师"
            "依据实测地勘报告与结构计算书复核、出施工图并签章。", 13.5, REBAR)


# ---------------------------------------------------------------------------
# S-01 基础平面及配筋
# ---------------------------------------------------------------------------

def s01_foundation(sh, st, p):
    bx, by, bw, bh = PLOT[0], PLOT[1], 1080, PLOT[3]
    f, s = draw_base_plan(sh, st, 0, (bx, by, bw, bh))
    sysname = st["meta"]["system"]
    if sysname == "frame":
        for fd in st["foundations"]:
            cx, cy = f(fd["x"], fd["y"])
            a = fd["a"] * s
            sh.rect(cx - a / 2, cy - a / 2, a, a, "#e6ecf3", ACCENT, 1.1)
            # 双向底板筋示意
            for k in range(1, 5):
                sh.line(cx - a / 2 + 3, cy - a / 2 + a * k / 5,
                        cx + a / 2 - 3, cy - a / 2 + a * k / 5, REBAR, 0.8, opacity=0.75)
                sh.line(cx - a / 2 + a * k / 5, cy - a / 2 + 3,
                        cx - a / 2 + a * k / 5, cy + a / 2 - 3, REBAR, 0.8, opacity=0.75)
            sh.text(cx, cy - a / 2 - 7, fd["id"], 12, ACCENT, "middle", "bold")
        # 地梁连线（柱间）
        cols = st["columns"]
        for c in cols:
            for o in cols:
                if o is c:
                    continue
                dx, dy = abs(o["x"] - c["x"]), abs(o["y"] - c["y"])
                if (dx < 6000 and dy < 300) or (dy < 6000 and dx < 300):
                    if o["x"] > c["x"] or o["y"] > c["y"]:
                        A = f(c["x"], c["y"]); B = f(o["x"], o["y"])
                        sh.line(A[0], A[1], B[0], B[1], "#8a9bab", 1.2, "6,3")
    else:
        for fd in st["foundations"]:
            if fd["dir"] == "h":
                A = f(fd["x1"], fd["pos"]); B = f(fd["x2"], fd["pos"])
                sh.line(A[0], A[1], B[0], B[1], ACCENT, max(3, fd["b"] * s * 0.55), opacity=0.55)
                sh.text((A[0] + B[0]) / 2, A[1] - 8, fd["id"], 11, ACCENT, "middle")
            else:
                A = f(fd["pos"], fd["x1"]); B = f(fd["pos"], fd["x2"])
                sh.line(A[0], A[1], B[0], B[1], ACCENT, max(3, fd["b"] * s * 0.55), opacity=0.55)
        sh.leader(650, 250, 700, 180, "TJB 墙下条基：%s；地圈梁 QL 沿墙闭合" %
                  (st["foundations"][0]["bars"] if st["foundations"] else "Φ12@150/Φ8@250"),
                  ACCENT, 13)

    # 右侧说明 + 剖面大样
    rx, ry = 1170, 110
    sh.box_title(rx, ry, 370, "基础设计参数与构造")
    pars = [
        ["地基承载力 fa", "%d kPa（假设值，须地勘）" % p["foundation"]["fa_kpa"]],
        ["基础埋深", "≥%d mm" % p["foundation"]["embed_mm"]],
        ["冻土深度", "%d mm（未提供）" % p["foundation"]["frost_mm"]],
        ["垫层", "C15 / %d 厚，每边宽出 100" % p["foundation"]["cushion_mm"]],
        ["保护层", "%d mm（有垫层，自垫层顶算）" % p["cover"]["foundation"]],
        ["基础混凝土", p["materials"]["concrete"]],
        ["底板受力筋", "Φ12~Φ14@150 双向"],
        ["分布筋", "Φ8@250"],
        ["起步筋", "min(75, s/2)"],
        ["减短构造", "边长 ≥2500：除外侧筋外 0.9a 交错"],
    ]
    yy = ry + 38
    for k, v in pars:
        sh.text(rx + 8, yy, k, 12.5, THIN)
        sh.text(rx + 150, yy, v, 12.5, INK)
        sh.line(rx + 4, yy + 6, rx + 366, yy + 6, "#e3e5e8", 0.6)
        yy += 23
    sh.text(rx + 8, yy + 14, "⚠ fa 未实测，基础尺寸仅为估算", 13, REBAR, weight="bold")

    # 剖面大样
    dy0 = 430
    sh.box_title(rx, dy0, 370, "基础剖面大样（示意 1:20）")
    cx = rx + 185
    base_y = dy0 + 250
    aw, ah = 240, 130
    sh.rect(cx - aw / 2, base_y - ah, aw, ah, "#eef2f6", INK, 1.4)
    sh.rect(cx - aw / 2 - 16, base_y, aw + 32, 16, "#e4e1da", THIN, 1)
    sh.text(cx, base_y + 30, "C15 垫层 100", 12, THIN, "middle")
    # 柱 / 墙（顶面下移，避免压住栏目条）
    sh.rect(cx - 35, base_y - ah - 80, 70, 80, "#dfe6ed", INK, 1.3)
    sh.text(cx + 48, base_y - ah - 40, "KZ / 承重墙", 12, INK)
    # 插筋
    for k in (-24, 0, 24):
        sh.line(cx + k, base_y - ah - 70, cx + k, base_y - 18, REBAR, 1.8)
        sh.line(cx + k, base_y - 18, cx + k + 18, base_y - 18, REBAR, 1.8)
    # 底网
    for k in (-3, 3):
        sh.line(cx - aw / 2 + 8, base_y - 12 + k, cx + aw / 2 - 8,
                base_y - 12 + k, REBAR, 1.8)
    for k in range(-3, 4):
        sh.circle(cx + k * 30, base_y - 20, 3, REBAR, REBAR, 1)
    sh.dim_h(cx - aw / 2, cx + aw / 2, base_y + 52, "a = %d" %
             (st["foundations"][0]["a"] if "a" in st["foundations"][0] else 1000))
    sh.leader(cx + aw / 2 - 10, base_y - 15, cx + 110, base_y - 60,
              "底板筋 保护层 40", REBAR, 12)
    sh.leader(cx - 20, base_y - ah - 50, cx - 140, base_y - ah - 30,
              "插筋 ≥laE", REBAR, 12)
    sh.text(rx + 8, dy0 + 292, "注：基础高度 ≥300；锥形边缘 ≥200；台阶宽高比 ≤2.5。", 12, THIN)
    sh.text(rx + 8, dy0 + 312, "基坑开挖后必须验槽，防暴晒水泡，完工立即分层回填。", 12, WARN)

    # 平面配筋说明（替代横穿平面的长引线）
    ny = 766
    sh.box_title(rx, ny, 370, "平面配筋说明")
    fd0 = st["foundations"][0] if st["foundations"] else {"bars_x": "Φ12@150"}
    for i, t in enumerate([
        "1  DJj 独基：底板双向 %s / 分布 Φ8@250。" % fd0.get("bars_x", "Φ12@150"),
        "2  DKL 地梁沿柱网连接柱基，截面须结构计算确定。",
        "3  柱插筋伸至基础底网 + 直弯钩，锚固 ≥laE。",
        "4  独基边长 ≥2500 时，除外侧筋外可 0.9a 交错减短。",
        "5  柱位与二维墙线对齐；轴线尺寸以平面标注为准。",
    ]):
        sh.text(rx + 8, ny + 40 + i * 24, t, 12, INK)


# ---------------------------------------------------------------------------
# S-02 柱 / 构造柱
# ---------------------------------------------------------------------------

def s02_columns(sh, st, p):
    f, s = draw_base_plan(sh, st, 0, (62, 92, 1010, 840))
    frame = st["meta"]["system"] == "frame"
    for c in st["columns"]:
        px, py = f(c["x"], c["y"])
        side = max(11, c["b"] * s)
        sh.rect(px - side / 2, py - side / 2, side, side, WALL if frame else REBAR,
                WALL if frame else REBAR, 1)
        sh.text(px + side / 2 + 5, py - side / 2 - 3, c["id"], 11.5,
                ACCENT if frame else REBAR, weight="bold")
    # 图例
    sh.text(80, 905, "■ %s：%d 根，位置由 spec 房间角点与外墙四角推导，未作挪动。" %
            ("框架柱 KZ" if frame else "构造柱 GZ", len(st["columns"])), 14, INK)
    sh.text(80, 928, "柱位与二维平面墙线严格对齐；实际柱网须由结构工程师结合梁格与建筑功能复核。",
            13, THIN)

    rx, ry = 1090, 110
    sh.box_title(rx, ry, 450, "柱配筋表（%s）" % ("框架柱 KZ" if frame else "构造柱 GZ"))
    if frame:
        rows = [[c["id"], "%d×%d" % (c["b"], c["h"]), c["long"],
                 c["stirrup"], "%.2f" % c["mu"]] for c in st["columns"][:14]]
        if len(st["columns"]) > 14:
            rows.append(["…", "共 %d 根" % len(st["columns"]), "其余同上", "同上", "—"])
        table(sh, rx, ry + 38, [72, 90, 92, 132, 64],
              ["编号", "截面", "纵筋", "箍筋", "轴压比"], rows, 25, 12)
        yy = ry + 38 + 25 * (len(rows) + 1) + 16
        info = [
            "轴压比控制 μ≤0.85（三级抗震），本方案估算按 0.75 取截面。",
            "全部纵筋最小配筋率 0.55%（400MPa 级，GB 55008 表 4.4.6）。",
            "加密区 max(截面长边, Hn/6, 500)；底层柱根 ≥Hn/3。",
            "角筋 ≥Φ14；纵筋间距 ≤200；接头避开加密区。",
            "柱纵筋锚入基础 ≥laE，基础高 ≤900 时伸至底网并做直弯钩。",
        ]
    else:
        rows = [[c["id"], "240×240", c["long"], "Φ6@200",
                 "角柱" if c["corner"] else "一般"] for c in st["columns"][:14]]
        if len(st["columns"]) > 14:
            rows.append(["…", "共 %d 根" % len(st["columns"]), "其余同上", "同上", "—"])
        table(sh, rx, ry + 38, [72, 92, 92, 132, 62],
              ["编号", "截面", "纵筋", "箍筋", "部位"], rows, 25, 12)
        yy = ry + 38 + 25 * (len(rows) + 1) + 16
        info = [
            "设置部位：房屋四角、楼梯间四角、内外墙交接处、",
            "大洞口两侧；8 度二层按隔开间加密（见总说明）。",
            "先砌墙后浇柱，墙留马牙槎，沿高每 500 设 2Φ6 拉结筋，",
            "每边伸入墙内 ≥1000；柱纵筋在圈梁纵筋内侧穿过、上下贯通。",
            "柱上下端 500 范围箍筋加密 @100；角柱加大为 4Φ14。",
        ]
    for i, t in enumerate(info):
        sh.text(rx + 6, yy + i * 22, t, 12.5, INK)

    # 柱截面大样
    dy0 = 700
    sh.box_title(rx, dy0, 450, "柱截面配筋大样（示意）")
    cx, cy = rx + 140, dy0 + 145
    q = 130
    sh.rect(cx - q / 2, cy - q / 2, q, q, "#eef2f6", INK, 1.4)
    sh.rect(cx - q / 2 + 12, cy - q / 2 + 12, q - 24, q - 24, "none", REBAR, 2)
    pts = [(cx - q / 2 + 12, cy - q / 2 + 12), (cx, cy - q / 2 + 12),
           (cx + q / 2 - 12, cy - q / 2 + 12),
           (cx + q / 2 - 12, cy), (cx + q / 2 - 12, cy + q / 2 - 12),
           (cx, cy + q / 2 - 12), (cx - q / 2 + 12, cy + q / 2 - 12),
           (cx - q / 2 + 12, cy)]
    for a, b in pts:
        sh.circle(a, b, 5.5, REBAR, REBAR, 1)
    sh.dim_h(cx - q / 2, cx + q / 2, cy - q / 2 - 18, "b = %d" %
             (st["columns"][0]["b"] if st["columns"] else 400))
    sh.leader(cx + q / 2 - 12, cy - q / 2 + 12, cx + 110, cy - 80,
              "封闭箍筋 Φ8@100/200", REBAR, 12)
    sh.leader(cx, cy + q / 2 - 12, cx + 110, cy + 95,
              "纵筋 %s" % (st["columns"][0]["long"] if st["columns"] else "8Φ18"),
              REBAR, 12)
    sh.text(rx + 6, dy0 + 265, "保护层 %d mm（最外层箍筋外缘起算）" %
            p["cover"]["column"], 12.5, THIN)
    sh.text(rx + 6, dy0 + 286, "箍筋加密区示意：柱端与底层柱根，间距 100。", 12.5, THIN)


# ---------------------------------------------------------------------------
# S-03 梁 / 圈梁过梁
# ---------------------------------------------------------------------------

def s03_beams(sh, st, p):
    frame = st["meta"]["system"] == "frame"
    f, s = draw_base_plan(sh, st, 0, (62, 92, 1010, 840), show_rooms=False)
    if frame:
        for b in st["beams"]:
            A = f(b["x1"], b["y1"]); B = f(b["x2"], b["y2"])
            sh.line(A[0], A[1], B[0], B[1], "#37474f", 3.2)
        # 标注代表性梁（跨长前 8）
        tops = sorted(st["beams"], key=lambda z: -z["L"])[:8]
        for i, b in enumerate(tops):
            A = f(b["x1"], b["y1"]); B = f(b["x2"], b["y2"])
            mx, my = (A[0] + B[0]) / 2, (A[1] + B[1]) / 2
            off = -14 if i % 2 == 0 else 20
            sh.text(mx, my + off, "%s %d×%d" % (b["id"], b["b"], b["h"]),
                    11, ACCENT, "middle", "bold")
        # 集中标注统一放右侧栏，平面内只保留梁号与截面，避免长引线横穿图面
        sh.text(80, 905, "梁线按房间边界生成（共 %d 道），与二维墙线对齐；平法集中标注见右侧。"
                % len(st["beams"]), 14, INK)
    else:
        for rb in st["ties"]["ring_beams"]:
            if rb["dir"] == "h":
                A = f(rb["x1"], rb["pos"]); B = f(rb["x2"], rb["pos"])
            else:
                A = f(rb["pos"], rb["x1"]); B = f(rb["pos"], rb["x2"])
            sh.line(A[0], A[1], B[0], B[1], "#37474f", 3.0, "10,3")
        sh.text(80, 905, "圈梁 QL 沿所有承重墙水平闭合（共 %d 段）；虚线表示楼盖标高处圈梁。"
                % len(st["ties"]["ring_beams"]), 14, INK)
    sh.text(80, 928, "⚠ 梁/圈梁截面与配筋为方案级估算，须按真实支承条件与内力计算复核。", 13, WARN)

    rx, ry = 1090, 110
    sh.box_title(rx, ry, 450, "平法集中标注示例与梁构造")
    if frame and st["beams"]:
        b = sorted(st["beams"], key=lambda z: -z["L"])[0]
        sh.text(rx + 8, ry + 56, "%s(%d跨)  %d×%d" % (b["id"], 1, b["b"], b["h"]),
                16, ACCENT, weight="bold")
        sh.text(rx + 8, ry + 80, "%s   %s ; %s" % (b["stirrup"], b["top"], b["bot"]),
                14, INK)
        sh.text(rx + 8, ry + 102, "%s   加密区 %d" % (b["waist"], b["dense_len"]), 14, INK)
        sh.text(rx + 8, ry + 128, "箍筋加密：二~四级 max(1.5hb, 500) = %d mm" %
                b["dense_len"], 12.5, THIN)
        sh.text(rx + 8, ry + 148, "第一道箍筋距柱边 ≤50；主次梁交接每侧 3 道 @50。", 12.5, THIN)
        sh.text(rx + 8, ry + 168, "梁端锚固：直锚 ≥laE；不足时 0.4laE + 15d 弯锚。", 12.5, THIN)
        sh.text(rx + 8, ry + 188, "梁端受压区高度/有效高度：二、三级 ≤0.35。", 12.5, THIN)
        bad = sum(1 for z in st["beams"] if not z["shear_ok"])
        sh.text(rx + 8, ry + 212, "抗剪简化校核：%d 道梁 V>0.7ft·b·h0，需按计算配箍。" % bad,
                12.5, WARN if bad else THIN)
        # 梁截面大样
        dy0 = 350
        sh.box_title(rx, dy0, 450, "梁截面配筋大样")
        cx, cy = rx + 150, dy0 + 150
        bw, bh = 100, 150
        sh.rect(cx - bw / 2, cy - bh / 2, bw, bh, "#eef2f6", INK, 1.4)
        sh.rect(cx - bw / 2 + 9, cy - bh / 2 + 9, bw - 18, bh - 18,
                "none", REBAR, 2)
        for k in range(3):
            sh.circle(cx - 26 + k * 26, cy + bh / 2 - 15, 5, REBAR, REBAR, 1)
            sh.circle(cx - 26 + k * 26, cy - bh / 2 + 15, 4.5, REBAR, REBAR, 1)
        sh.dim_h(cx - bw / 2, cx + bw / 2, cy - bh / 2 - 16, "b=%d" % b["b"])
        sh.text(cx - bw / 2 - 20, cy, "h=%d" % b["h"], 12, ACCENT, "end")
        sh.leader(cx + bw / 2 - 9, cy + bh / 2 - 9, cx + 130, cy + 100,
                  "下部纵筋 %s" % b["bot"], REBAR, 12)
        sh.leader(cx + bw / 2 - 9, cy - bh / 2 + 9, cx + 130, cy - 100,
                  "支座负筋 %s" % b["top"], REBAR, 12)
        sh.text(rx + 8, dy0 + 300, "保护层 %d mm；h≥450 时两侧设构造腰筋。" %
                p["cover"]["beam"], 12.5, THIN)
    else:
        rb = st["ties"]["ring_beams"][0] if st["ties"]["ring_beams"] else None
        sh.text(rx + 8, ry + 58, "QL 圈梁：%d×%d / %s / %s" %
                (rb["b"], rb["h"], rb["long"], rb["stirrup"]) if rb else "圈梁", 14, INK)
        sh.text(rx + 8, ry + 88, "设置：基础顶、各层楼盖、屋盖标高处，水平闭合。", 13, INK)
        sh.text(rx + 8, ry + 112, "内横墙方向圈梁间距 ≤8m；被洞口截断时设附加圈梁，", 13, INK)
        sh.text(rx + 8, ry + 134, "搭接 ≥2×垂直距离且 ≥1000mm。", 13, INK)
        sh.text(rx + 8, ry + 166, "现浇楼盖与墙可靠连接时可不另设圈梁，但楼板沿", 13, INK)
        sh.text(rx + 8, ry + 188, "墙周边须加 2Φ10 通长筋并与构造柱可靠连接。", 13, INK)
        dy0 = 320
        sh.box_title(rx, dy0, 450, "过梁 GL 选用表（节选）")
        rows = [[g["id"], str(g["Ln"]), str(g["h"]), g["bot"], str(g["bearing"])]
                for g in st["ties"]["lintels"][:12]]
        table(sh, rx, dy0 + 38, [70, 90, 90, 100, 100],
              ["编号", "净跨", "梁高", "底筋", "每端搁置"], rows, 23, 12)
        sh.text(rx + 8, dy0 + 38 + 23 * (len(rows) + 1) + 20,
                "共 %d 樘洞口；架立 2Φ8、箍筋 Φ6@200（端部 @100）。" %
                len(st["ties"]["lintels"]), 12.5, THIN)
        sh.text(rx + 8, dy0 + 38 + 23 * (len(rows) + 1) + 42,
                "过梁宽同墙厚 240；Ln>2.5m 加大规格并增设腰筋。", 12.5, THIN)

    # 加密区示意
    ey = 720
    sh.box_title(rx, ey, 450, "梁端箍筋加密区示意")
    sh.line(rx + 30, ey + 90, rx + 420, ey + 90, WALL, 5)
    sh.rect(rx + 30, ey + 62, 110, 56, "none", REBAR, 1, "4,3")
    sh.rect(rx + 310, ey + 62, 110, 56, "none", REBAR, 1, "4,3")
    for i in range(7):
        sh.line(rx + 36 + i * 15, ey + 66, rx + 36 + i * 15, ey + 114, REBAR, 1.1)
    for i in range(7):
        sh.line(rx + 316 + i * 15, ey + 66, rx + 316 + i * 15, ey + 114, REBAR, 1.1)
    for i in range(5):
        sh.line(rx + 150 + i * 32, ey + 66, rx + 150 + i * 32, ey + 114, REBAR, 1.1)
    sh.dim_h(rx + 30, rx + 140, ey + 140, "≥1.5hb 且 ≥500")
    sh.text(rx + 30, ey + 172, "加密区 Φ8@100 / 非加密区 Φ8@200；第一道距柱边 ≤50mm。",
            12.5, THIN)


# ---------------------------------------------------------------------------
# S-04 / S-05 板配筋
# ---------------------------------------------------------------------------

def s_slab(sh, st, p, level):
    is_roof = (level == len(st["geometry"]["levels"]) - 1)
    slabs = [s for s in st["slabs"] if s["level"] == level + 1]
    f, s = draw_base_plan(sh, st, level, (62, 92, 1010, 840))
    for sl in slabs:
        ax, ay = f(sl["x"], sl["y"] + sl["d"])
        bx, by = f(sl["x"] + sl["w"], sl["y"])
        sh.rect(ax, ay, bx - ax, by - ay, "#faf8f3", "#c9c5bc", 0.7)
        # 负筋示意（四边短线）
        n = min(16, sl["neg_len"] * s * 0.45)
        for k in range(1, 5):
            xx = ax + (bx - ax) * k / 5
            sh.line(xx, ay + 3, xx, ay + n, REBAR, 1.1, opacity=0.85)
            sh.line(xx, by - 3, xx, by - n, REBAR, 1.1, opacity=0.85)
        for k in range(1, 5):
            yy = ay + (by - ay) * k / 5
            sh.line(ax + 3, yy, ax + n, yy, REBAR, 1.1, opacity=0.85)
            sh.line(bx - 3, yy, bx - n, yy, REBAR, 1.1, opacity=0.85)
        cx, cy = (ax + bx) / 2, (ay + by) / 2
        small = (bx - ax) < 90 or (by - ay) < 55
        sh.text(cx, cy - 16, "%s  h=%d" % (sl["id"], sl["h"]), 12 if small else 13,
                INK, "middle", "bold")
        if not small:
            sh.text(cx, cy + 2, "B:X%s Y%s" % (sl["bottom_x"], sl["bottom_y"]),
                    10.5, ACCENT, "middle")
            sh.text(cx, cy + 18, "T:%s  %s" % (sl["top"], sl["dist"]),
                    10.5, REBAR, "middle")
    # 楼梯间标注
    st_cfg = st["geometry"]["levels"][level].get("stairs")
    if st_cfg:
        ax, ay = f(st_cfg["x"], st_cfg["y"] + st_cfg["d"])
        bx, by = f(st_cfg["x"] + st_cfg["w"], st_cfg["y"])
        sh.rect(ax, ay, bx - ax, by - ay, FILL2, ACCENT, 1, "5,3")
        sh.text((ax + bx) / 2, (ay + by) / 2, "楼梯间\n见 S-06", 12, ACCENT, "middle")
    sh.text(80, 905, "红色短线 = 板支座负筋（伸入板内 ≥%s）；B=板底、T=板顶；分布筋 %s。" %
            ("短跨/4（双向）或 L0/5（单向）", "Φ8@250 或 Φ8@200"), 14, INK)
    sh.text(80, 928, "板格按房间净空划分，未表达实际支承梁位置；施工图须按真实板格与净跨复核。", 13, WARN)

    rx, ry = 1090, 110
    sh.box_title(rx, ry, 450, "%s板配筋表（共 %d 块）" %
                 ("屋面" if is_roof else "楼面", len(slabs)))
    rows = []
    for sl in slabs[:14]:
        rows.append([sl["id"], "%d" % sl["h"], sl["name"][:6],
                     "X%s" % sl["bottom_x"], sl["top"]])
    if len(slabs) > 14:
        rows.append(["…", "共 %d 块" % len(slabs), "其余", "见 structure.json", "—"])
    table(sh, rx, ry + 38, [62, 58, 108, 122, 100],
          ["编号", "h", "房间", "板底 X", "板顶负筋"], rows, 23, 11.5)
    yy = ry + 38 + 23 * (len(rows) + 1) + 14
    notes = [
        "板厚：max(%d, Lshort/40 双向 / Lshort/30 单向)。" %
        (120 if is_roof else 100),
        "最小配筋率 max(0.20%%, 45ft/fy) = %.2f%%（C30/HRB400）。" %
        (slabs[0]["rho_min_pct"] if slabs else 0.20),
        "支座负筋 ≥Φ8@200、≥跨中 1/3，伸入板内 %s。" %
        ("短跨/4" if not is_roof else "短跨/4"),
        "分布筋 ≥受力筋 15%%；%s 板厚用 Φ8@250，≥140 用 Φ8@200。" %
        ("100~130" if not is_roof else "120"),
        "屋面板双层双向、周边构造筋加强；上人屋面活载另取 2.0。" if is_roof
        else "板底筋伸入支座 ≥5d 且过中心线，伸入承重墙 ≥120。",
        "板角、房屋端部开间、洞口周边加放射筋或双向网片。",
        "⚠ 负筋必须设马凳/支架，浇筑时严禁踩踏。",
    ]
    for i, t in enumerate(notes):
        sh.text(rx + 6, yy + i * 22, t, 12.5, WARN if t.startswith("⚠") else INK)

    # 板配筋剖面大样
    dy0 = 690
    sh.box_title(rx, dy0, 450, "板支座配筋剖面大样（示意）")
    x1, x2 = rx + 40, rx + 410
    ytop, ybot = dy0 + 130, dy0 + 190
    sh.rect(x1, ytop, x2 - x1, ybot - ytop, "#eef2f6", INK, 1.2)
    sh.rect(x1 - 26, ytop - 40, 34, ybot - ytop + 80, "#dfe6ed", INK, 1.2)
    sh.text(x1 - 9, ytop - 48, "梁/墙", 12, INK, "middle")
    # 底筋
    sh.line(x1 - 10, ybot - 12, x2 - 8, ybot - 12, REBAR, 2)
    for k in range(9):
        sh.circle(x1 + 22 + k * 40, ybot - 12, 2.6, REBAR, REBAR, 1)
    # 负筋
    sh.line(x1 - 20, ytop + 12, x1 + 190, ytop + 12, REBAR, 2)
    sh.line(x1 - 20, ytop + 12, x1 - 20, ytop - 16, REBAR, 2)
    sh.dim_h(x1, x1 + 190, ytop - 34, "≥Lshort/4")
    sh.text(x2 - 8, ybot + 26, "板底受力筋（短向在下）", 12, REBAR, "end")
    sh.text(x2 - 8, ytop + 34, "板面支座负筋，22G101-1 跨中端取消弯钩", 11.5, THIN, "end")
    sh.text(rx + 8, dy0 + 265, "保护层 %d mm；双向板短向底筋在下、长向在上。" %
            p["cover"]["slab"], 12.5, THIN)
    sh.text(rx + 8, dy0 + 286, "洞口 <300 钢筋绕行；300~1000 每侧加强 ≥2Φ10。", 12.5, THIN)


# ---------------------------------------------------------------------------
# S-06 楼梯
# ---------------------------------------------------------------------------

def s06_stair(sh, st, p):
    stc = st["stair"]
    an = st["anchorage"]
    sh.box_title(70, 110, 660, "楼梯平面（AT 型板式楼梯）")
    if not stc:
        sh.text(90, 170, "spec 未提供楼梯（floors[].stairs），本图不出梯板配筋。", 15, WARN)
        return
    x0, y0 = 150, 180
    sw, sd = 220, 420
    sh.rect(x0, y0, sw, sd, "#faf8f3", INK, 1.4)
    nr = stc["risers"]
    for i in range(1, nr):
        yy = y0 + sd * i / nr
        sh.line(x0, yy, x0 + sw, yy, THIN, 0.9)
    sh.line(x0 + sw / 2, y0 + 12, x0 + sw / 2, y0 + sd - 12, ACCENT, 1.6)
    sh.poly([(x0 + sw / 2 - 7, y0 + 30), (x0 + sw / 2, y0 + 14),
             (x0 + sw / 2 + 7, y0 + 30)], "none", ACCENT, 1.6)
    sh.text(x0 + sw / 2 + 16, y0 + 26, "上", 14, ACCENT)
    sh.text(x0 + sw / 2, y0 + sd + 26, "梯段宽 %d" % stc["w"], 13, INK, "middle")
    sh.text(x0 - 16, y0 + sd / 2, "梯跑长 %d" % stc["run_len"], 13, INK, "middle",
            rotate=-90)
    sh.dim_h(x0, x0 + sw, y0 - 16, "%d" % stc["w"])
    sh.text(x0 + sw + 30, y0 + 40, "AT1  h=%d" % stc["h"], 15, ACCENT, weight="bold")
    sh.text(x0 + sw + 30, y0 + 66, "%d 级 × 踏高 %.1f" % (nr, stc["riser"]), 13, INK)
    sh.text(x0 + sw + 30, y0 + 88, "踏宽 %d" % stc["tread"], 13, INK)
    sh.text(x0 + sw + 30, y0 + 110, "单跑高 %d" % int(stc["run_height"]), 13, INK)
    sh.text(x0 + sw + 30, y0 + 140, "平台板 PTB h=120", 13, INK)
    sh.text(x0 + sw + 30, y0 + 162, "双层双向 Φ8@200", 13, INK)
    sh.text(x0 + sw + 30, y0 + 200, "⚠ 楼梯间四角应设构造柱", 13, WARN)
    sh.text(x0 + sw + 30, y0 + 222, "（砌体体系，见 S-02）", 13, WARN)

    # 剖面
    sh.box_title(770, 110, 770, "梯板剖面与配筋（示意）")
    px, py = 820, 220
    sh.line(px, py + 300, px + 180, py + 300, WALL, 4)
    sh.line(px + 180, py + 300, px + 620, py + 90, WALL, 4)
    sh.line(px + 620, py + 90, px + 730, py + 90, WALL, 4)
    sh.line(px, py + 300 - 22, px + 180, py + 300 - 22, REBAR, 2)
    sh.line(px + 180, py + 300 - 22, px + 620, py + 90 - 22, REBAR, 2)
    sh.line(px + 620, py + 90 - 22, px + 730, py + 90 - 22, REBAR, 2)
    sh.line(px + 180, py + 300 + 18, px + 620, py + 90 + 18, REBAR, 2)
    sh.text(px + 330, py + 185, "梯板下部纵筋 Φ12@150", 13, REBAR, rotate=-25)
    sh.text(px + 330, py + 155, "梯板上部纵筋 Φ10@200", 13, ACCENT, rotate=-25)
    sh.text(px + 20, py + 335, "下端梯梁 TL", 12, THIN)
    sh.text(px + 630, py + 72, "上端梯梁 / 平台板", 12, THIN)
    sh.text(px + 20, py + 370, "板下筋伸入支座 ≥5d 且过中心线，抗震 ≥laE；上部筋弯锚水平段 ≥0.35lab + 15d。",
            12.5, INK)
    sh.text(px + 20, py + 394, "分布筋 FΦ8@250 垂直于主筋、绑扎在主筋内侧，伸入支座 ≥100；HPB300 末端 180° 弯钩。",
            12.5, INK)
    sh.text(px + 20, py + 418, "梯板保护层 %d mm；ATa/ATb 滑动支座设 5mm 聚四氟乙烯板（本方案按 AT 整体式）。" %
            p["cover"]["stair"], 12.5, INK)

    # 平法标注
    sh.box_title(70, 660, 1470, "梯板平法集中标注（22G101-2）")
    sh.text(92, 718, stc["notation"], 22, ACCENT, weight="bold")
    sh.text(92, 748, "读作：AT1 型；梯板厚 h=120；踏步段总高 %d / %d 级；"
            "上部纵筋 Φ10@200 ；下部纵筋 Φ12@150 ；分布筋 FΦ8@250。" %
            (int(stc["run_height"]), nr), 14, INK)
    rows = [
        ["构件", "厚度 h", "上部纵筋", "下部纵筋", "分布筋", "保护层"],
        ["AT1 梯板", "120", stc["top"], stc["bottom"], "Φ8@250", "15"],
        ["PTB 平台板", "120", "Φ8@200 双向", "Φ8@200 双向", "—", "15"],
    ]
    table(sh, 92, 770, [240, 160, 250, 250, 220, 160], rows[0], rows[1:], 30, 14)
    notes = [
        "1  TZ 梯柱落在框架梁上时，梁两侧各设附加箍筋 3 道 @50，直径同梁箍筋。",
        "2  折板楼梯（凹折/凸折）钢筋须在折角处互锚，严禁直接切断。",
        "3  施工时配合建筑图预埋栏杆预埋件；梯板混凝土强度同楼层。",
        "4  本图为 AT 型整体式（参与抗震）；如改滑动支座，须由结构工程师重新确定型号与配筋。",
    ]
    for i, t in enumerate(notes):
        sh.text(92, 890 + i * 24, t, 13, INK)


# ---------------------------------------------------------------------------
# S-07 节点大样
# ---------------------------------------------------------------------------

def s07_details(sh, st, p):
    an = st["anchorage"]
    cells = [
        (62, 92, "① 构造柱与马牙槎 / 拉结筋"),
        (420, 92, "② 圈梁 QL 截面"),
        (778, 92, "③ 过梁 GL 截面"),
        (1136, 92, "④ 板支座负筋构造"),
        (62, 500, "⑤ 梁柱节点与箍筋加密"),
        (420, 500, "⑥ 基础插筋锚固"),
        (778, 500, "⑦ 板角放射筋 / 洞口加强"),
        (1136, 500, "⑧ 锚固搭接速查（C30/HRB400）"),
    ]
    cw, ch = 340, 380
    for x, y, t in cells:
        sh.rect(x, y, cw, ch, "#fcfcfa", THIN, 0.8)
        sh.rect(x, y, cw, 32, "#eef1f4", THIN, 0.8)
        sh.text(x + 10, y + 22, t, 14.5, INK, weight="bold")

    # ① GZ
    x, y = 62, 92
    cx, cy = x + 150, y + 200
    sh.rect(cx - 45, cy - 90, 90, 180, "#e4e7ea", INK, 1.2)
    for k in range(6):
        yy = cy - 80 + k * 30
        sh.rect(cx - 55, yy, 10, 16, "#cfd4d8", THIN, 0.8)
        sh.rect(cx + 45, yy, 10, 16, "#cfd4d8", THIN, 0.8)
    sh.rect(cx - 33, cy - 78, 66, 156, "none", REBAR, 1.8)
    for a in (cx - 33, cx + 33):
        for b in (cy - 78, cy + 78):
            sh.circle(a, b, 4.5, REBAR, REBAR, 1)
    for k in range(5):
        yy = cy - 70 + k * 34
        sh.line(cx - 130, yy, cx - 45, yy, REBAR, 1.2)
        sh.line(cx + 45, yy, cx + 130, yy, REBAR, 1.2)
    sh.text(cx, cy - 102, "4Φ12 / Φ6@200", 12, INK, "middle")
    for i, t in enumerate(["240×240；角柱 4Φ14", "先砌墙后浇柱，马牙槎先退后进",
                           "2Φ6@500，每边伸入墙 ≥1000", "上下端 500 加密 @100"]):
        sh.text(x + 12, y + 310 + i * 17, t, 11.5, THIN)

    # ② QL
    x, y = 420, 92
    cx, cy = x + 170, y + 190
    sh.rect(cx - 100, cy - 55, 200, 110, "#eef2f6", INK, 1.3)
    sh.rect(cx - 88, cy - 43, 176, 86, "none", REBAR, 2)
    for a in (cx - 88, cx + 88):
        for b in (cy - 43, cy + 43):
            sh.circle(a, b, 5, REBAR, REBAR, 1)
    sh.dim_h(cx - 100, cx + 100, cy - 70, "240（同墙厚）")
    sh.text(cx, cy + 82, "h ≥120（地基较差 ≥180）", 12, INK, "middle")
    for i, t in enumerate(["4Φ10（6/7 度）/ 4Φ12（8 度）",
                           "Φ6@250 / Φ6@200（8 度）", "水平闭合，内横墙间距 ≤8m",
                           "主筋伸入构造柱内；纵筋在柱内侧穿过"]):
        sh.text(x + 12, y + 310 + i * 17, t, 11.5, THIN)

    # ③ GL
    x, y = 778, 92
    cx, cy = x + 170, y + 190
    sh.rect(cx - 110, cy - 42, 220, 84, "#eef2f6", INK, 1.3)
    sh.rect(cx - 98, cy - 30, 196, 60, "none", REBAR, 1.8)
    for k in range(3):
        sh.circle(cx - 70 + k * 70, cy + 22, 5, REBAR, REBAR, 1)
    for k in range(2):
        sh.circle(cx - 50 + k * 100, cy - 22, 4, REBAR, REBAR, 1)
    sh.line(cx - 150, cy + 42, cx - 110, cy + 42, THIN, 1)
    sh.line(cx + 110, cy + 42, cx + 150, cy + 42, THIN, 1)
    sh.text(cx, cy + 72, "每端搁置 ≥250（抗震 ≥300）", 12, INK, "middle")
    for i, t in enumerate(["梁高 max(120, Ln/10)，宽同墙厚", "底 3Φ12 / 架立 2Φ8 / Φ6@200",
                           "Ln>2.5m 加大规格并增设腰筋", "严禁省略过梁或用砖+钢筋替代"]):
        sh.text(x + 12, y + 310 + i * 17, t, 11.5, THIN)

    # ④ 板负筋
    x, y = 1136, 92
    cx, cy = x + 60, y + 195
    sh.rect(cx, cy - 40, 230, 80, "#eef2f6", INK, 1.2)
    sh.rect(cx - 26, cy - 70, 32, 140, "#dfe6ed", INK, 1.2)
    sh.line(cx - 20, cy - 28, cx + 160, cy - 28, REBAR, 2.2)
    sh.line(cx - 20, cy - 28, cx - 20, cy - 52, REBAR, 2.2)
    sh.line(cx, cy + 28, cx + 230, cy + 28, REBAR, 2.2)
    sh.dim_h(cx, cx + 160, cy - 62, "≥Lshort/4")
    sh.text(cx + 115, cy + 55, "马凳 / 支架（防踩踏）", 11.5, WARN, "middle")
    for i, t in enumerate(["负筋 ≥Φ8@200、≥跨中 1/3", "双向板伸入 ≥短跨 1/4；单向 ≥L0/5",
                           "22G101-1：跨中端取消 90° 弯钩", "板底筋 ≥5d 且过支座中心线"]):
        sh.text(x + 12, y + 310 + i * 17, t, 11.5, THIN)

    # ⑤ 梁柱节点
    x, y = 62, 500
    cx, cy = x + 170, y + 165
    sh.rect(cx - 26, cy - 130, 52, 260, "#dfe6ed", INK, 1.3)
    sh.rect(cx - 150, cy - 28, 124, 56, "#eef2f6", INK, 1.2)
    sh.rect(cx + 26, cy - 28, 124, 56, "#eef2f6", INK, 1.2)
    for k in range(6):
        sh.line(cx - 145 + k * 20, cy - 24, cx - 145 + k * 20, cy + 24, REBAR, 1)
        sh.line(cx + 35 + k * 20, cy - 24, cx + 35 + k * 20, cy + 24, REBAR, 1)
    for k in range(7):
        sh.line(cx - 22, cy - 120 + k * 20, cx + 22, cy - 120 + k * 20, REBAR, 1)
    sh.dim_h(cx - 150, cx - 26, cy - 50, "≥1.5hb / 500")
    for i, t in enumerate(["柱端加密 max(长边, Hn/6, 500)", "底层柱根 ≥Hn/3；节点核心区加密",
                           "梁纵筋直锚 ≥laE，不足 0.4laE+15d", "第一道箍筋距柱边 ≤50"]):
        sh.text(x + 12, y + 310 + i * 17, t, 11.5, THIN)

    # ⑥ 基础插筋
    x, y = 420, 500
    cx, cy = x + 170, y + 190
    sh.rect(cx - 110, cy + 10, 220, 60, "#eef2f6", INK, 1.3)
    sh.rect(cx - 126, cy + 70, 252, 16, "#e4e1da", THIN, 1)
    sh.rect(cx - 32, cy - 130, 64, 140, "#dfe6ed", INK, 1.3)
    for k in (-20, 0, 20):
        sh.line(cx + k, cy - 120, cx + k, cy + 52, REBAR, 2)
        sh.line(cx + k, cy + 52, cx + k + 22, cy + 52, REBAR, 2)
    for k in range(6):
        sh.circle(cx - 95 + k * 38, cy + 48, 3, REBAR, REBAR, 1)
    sh.text(cx, cy + 100, "C15 垫层 100 / 保护层 40", 11.5, INK, "middle")
    for i, t in enumerate(["基础高 ≤900 时插筋伸至底网", "端部做直弯钩，锚固 ≥laE",
                           "构造柱可不单独设基础，入地 500", "或锚入埋深 <500 的地圈梁"]):
        sh.text(x + 12, y + 310 + i * 17, t, 11.5, THIN)

    # ⑦ 板角 / 洞口
    x, y = 778, 500
    cx, cy = x + 170, y + 190
    sh.rect(cx - 110, cy - 90, 220, 180, "#faf8f3", INK, 1.2)
    for k in range(5):
        ang = math.radians(20 + k * 12)
        sh.line(cx - 110, cy - 90,
                cx - 110 + 150 * math.cos(ang), cy - 90 + 150 * math.sin(ang),
                REBAR, 1.2)
    sh.rect(cx + 10, cy + 10, 60, 50, PAPER, REBAR, 1.4, "4,3")
    sh.text(cx + 40, cy + 88, "洞口", 11.5, REBAR, "middle")
    for i, t in enumerate(["板跨短边 >4.8m 时板角加强", "洞口 <300：钢筋绕行不加固",
                           "300~1000：每侧加强 ≥被切断筋 1/2 且 ≥2Φ10",
                           ">1000 或洞边有集中荷载：设边梁/暗梁"]):
        sh.text(x + 12, y + 310 + i * 17, t, 11.5, THIN)

    # ⑧ 锚固搭接表
    x, y = 1136, 500
    rows = [[str(r["d"]), str(r["la"]), str(r["laE"]), str(r["llE"])]
            for r in an["rows"][:8]]
    table(sh, x + 12, y + 46, [76, 76, 76, 76], ["d", "la", "laE", "llE"], rows, 24, 11.5)
    for i, t in enumerate(["ζaE：一二级 1.15 / 三级 1.05 / 四级 1.00",
                           "ζl：25%→1.2 / 50%→1.4 / 100%→1.6",
                           "la、laE ≥200；llE ≥300；受压锚固 ≥0.7la",
                           "HPB300 末端 180° 弯钩；锚固区强度取实际混凝土等级",
                           "接头避开梁端、柱端加密区；连接区段 1.3llE"]):
        sh.text(x + 12, y + 280 + i * 19, t, 11, THIN)


# ---------------------------------------------------------------------------
# report.md
# ---------------------------------------------------------------------------

def write_report(path, st, p, figs):
    m = st["meta"]
    chk = st["checks"]
    nf = sum(1 for c in chk if c["level"] == "FAIL")
    nw = sum(1 for c in chk if c["level"] == "WARN")
    npass = sum(1 for c in chk if c["level"] == "PASS")
    L = []
    A = L.append
    A("# 配筋图 · 自检报告（L0 方案级）\n")
    A("> ⚠️ **" + DISCLAIMER + "**\n")
    A("> 本套图用于方案沟通与工程量估算，**不是结构施工图**；不得用于施工、报建、审图或钢筋下料。\n")
    A("> 正式施工前必须由**注册结构工程师**依据实测地勘报告与结构计算书复核、出施工图并签章。\n")
    A("\n## 一、参数复述\n")
    A("| 项 | 值 |\n|---|---|")
    A("| 项目 | %s |" % m["project"])
    A("| 结构体系 | %s |" % ("现浇混凝土框架" if m["system"] == "frame" else
                            "砌体承重（砖混）" if m["system"] == "masonry" else "底框/混合（不推荐）"))
    A("| 层数 / 层高 | %d 层 / %s mm |" % (len(st["geometry"]["levels"]),
        " + ".join(str(l["h"]) for l in st["geometry"]["levels"])))
    A("| 抗震设防 | %d 度 / %.2fg / %d 级 / %s 类场地 |" %
      (p["structure"]["intensity"], p["structure"]["accel"],
       p["structure"]["grade"], p["structure"]["site_class"]))
    A("| 材料 | %s / %s 主筋 / %s 箍筋 / %s 垫层 |" %
      (p["materials"]["concrete"], p["materials"]["main_bar"],
       p["materials"]["stirrup"], p["materials"]["cushion"]))
    A("| 荷载 | 楼面 gk=%.2f、屋面 gk=%.2f、屋面 qk=%.2f kN/m²；p=%.1fG+%.1fQ |" %
      (p["loads"]["floor_dead"], p["loads"]["roof_dead"], p["loads"]["roof_live"],
       p["loads"]["gamma_g"], p["loads"]["gamma_q"]))
    A("| 地基 | fa=%d kPa（**假设值**）、埋深 ≥%d mm、冻深 %d mm |" %
      (p["foundation"]["fa_kpa"], p["foundation"]["embed_mm"], p["foundation"]["frost_mm"]))
    A("| 保护层 | 板 %d / 梁柱 %d / 基础 %d / 梯板 %d mm |" %
      (p["cover"]["slab"], p["cover"]["beam"], p["cover"]["foundation"], p["cover"]["stair"]))
    A("| 出图深度 | %s，共 %d 张 |" % (p["deliver"]["depth"], len(figs)))
    sug = st["suggestion"]
    A("| 体系建议 | spec 自动建议 **%s**（外墙洞口率 %.1f%%、最大板短跨 %d mm、"
      "大开间 %s、平屋顶 %s）；%s |" %
      (sug["recommended_system"], sug["ratio"] * 100, sug["max_span"],
       "有" if sug.get("big_room") else "无", "是" if sug.get("flat_roof") else "否",
       sug["advice"]))
    A("\n规范依据见 `references/rebar-library.md` §1（28 条来源）。\n")

    A("\n## 二、配筋汇总\n")
    if st["slabs"]:
        A("**板**（%d 块）" % len(st["slabs"]))
        A("\n| 层 | 代表板 | 板厚 | 板底 X / Y | 板顶负筋 | 分布筋 | 最小配筋率 |")
        A("|---|---|---|---|---|---|---|")
        seen = set()
        for s in st["slabs"]:
            k = (s["level"], s["h"], s["bottom_x"], s["bottom_y"])
            if k in seen:
                continue
            seen.add(k)
            A("| %d | %s | %d | %s / %s | %s | %s | %.2f%% |" %
              (s["level"], s["id"], s["h"], s["bottom_x"], s["bottom_y"],
               s["top"], s["dist"], s["rho_min_pct"]))
        wide = [s for s in st["slabs"] if s["Lshort"] > 4200]
        if wide:
            A("\n> 短跨 >4.2m 的板：%s —— 建议设次梁或加厚，本方案按轴线跨估算。\n" %
              "、".join("%s(%d)" % (s["id"], s["Lshort"]) for s in wide[:6]))
    if st["beams"]:
        A("\n**梁**（%d 道，框架）" % len(st["beams"]))
        A("\n| 代表梁 | 跨长 | 截面 | 下部 / 上部 | 箍筋 | 加密区 |")
        A("|---|---|---|---|---|---|")
        for b in sorted(st["beams"], key=lambda z: -z["L"])[:6]:
            A("| %s | %d | %d×%d | %s / %s | %s | %d |" %
              (b["id"], b["L"], b["b"], b["h"], b["bot"], b["top"],
               b["stirrup"], b["dense_len"]))
    if st["columns"]:
        c = st["columns"][0]
        A("\n**柱 / 构造柱**（%d 根）：代表 %s，截面 %d×%d，纵筋 %s，箍筋 %s。"
          "柱网由 spec 房间角点按最小间距 2000 mm 合并后生成；截面由构造下限控制，"
          "轴压比远低于限值。" %
          (len(st["columns"]), c["id"], c["b"], c["h"], c["long"], c["stirrup"]))
    if st["foundations"]:
        f0 = st["foundations"][0]
        A("\n**基础**（%d 个/段）：%s，%s，%s，埋深 %d mm，fa=%d kPa（假设）。" %
          (len(st["foundations"]), f0["id"],
           ("%d×%d×%d" % (f0["a"], f0["b"], f0["h"])) if "a" in f0 else
           ("宽 %d / 高 %d" % (f0["b"], f0["h"])),
           f0.get("bars_x", f0.get("bars", "Φ12@150")),
           p["foundation"]["embed_mm"], p["foundation"]["fa_kpa"]))
    if st["stair"]:
        A("\n**楼梯**：`%s`；平台板 %s。" %
          (st["stair"]["notation"], st["stair"]["platform"]))
    A("\n**构造措施**：构造柱 %d 根（砌体）、圈梁 %d 段、过梁 %d 樘（全洞口设置）。" %
      (len(st["columns"]) if m["system"] != "frame" else 0,
       len(st["ties"]["ring_beams"]), len(st["ties"]["lintels"])))

    A("\n## 三、工程量（估算）\n")
    A("| 项目 | 单位 | 数值 | 说明 |\n|---|---|---|---|")
    for q in st["quantities"]:
        A("| %s | %s | %s | %s |" % (q["item"], q["unit"], q["value"], q["note"]))
    A("\n> 钢筋量 ±15~25%%、混凝土量 ±5%%；仅用于方案估算，正式预算以施工图预算为准。"
      "料表 %d 行见 `bars.csv`。" % len(st["bars"]))

    A("\n## 四、自检结果：FAIL %d / WARN %d / PASS %d\n" % (nf, nw, npass))
    A("| 级别 | 编号 | 内容 |\n|---|---|---|")
    for c in chk:
        A("| %s | %s | %s |" % (c["level"], c["code"], c["msg"]))
    pier_bad = [c for c in chk if c["code"] == "PIER" and c["level"] != "PASS"]
    if pier_bad:
        A("\n> **PIER 说明**（%s）：%s\n"
          "本 skill 不擅自挪动门窗 —— 请回到二维方案调整洞位、缩窄洞口或合并洞口后重新出图；"
          "若坚持保留，须由结构工程师设置洞口边框柱/构造柱专项加强。\n"
          % (pier_bad[0]["level"], pier_bad[0]["msg"]))
    bl = [b["L"] for b in st["beams"]]
    if bl:
        geom_note = ("柱位由各层房间角点去重后按最小间距 2000mm 合并；梁线按房间边界生成后，"
                     "再沿柱位打断为单跨（本例单跨 %d–%d mm），避免出现 13.5m 无支点的假梁。" %
                     (min(bl), max(bl)))
    else:
        geom_note = ("柱位由各层房间角点去重后按最小间距 2000mm 合并；本例为砌体承重，"
                     "不生成框架梁（圈梁 QL / 过梁 GL 见 S-03），承重体系为 240 墙 + 构造柱。")
    A("\n> **几何口径**：%s 板格按房间净空划分，未表达真实支承梁位置。\n" % geom_note)
    A("\n> **料表完整度**：`bars.csv` 仅统计板/梁/柱/基础/楼梯/过梁的主要受力筋与构造筋，"
      "未含马凳、垫块、预埋件、节点附加筋、二次结构拉结筋及损耗以外的施工措施筋。"
      "**不得作为采购或结算依据**，正式料单以施工图翻样为准。\n")

    A("\n## 五、开工前强制复核项（缺一不可）\n")
    for i, t in enumerate([
        "**地勘报告**：确认地基承载力 fa、持力层、地下水、冻深、软弱下卧层；本图 fa=160 kPa 是假设值。",
        "**当地抗震设防参数**：烈度、设计基本地震加速度、设计地震分组、场地类别，由主管部门确认。",
        "**结构计算书**：由注册结构工程师完成荷载、地震作用、风荷载、整体分析、构件承载力与变形验算。",
        "**施工图与审图**：本图不是施工图；须重新出正式结构施工图、完成审查并签章。",
        "**现场验槽与材料复检**：基坑验槽、钢筋进场复检、混凝土试块、隐蔽工程验收。",
    ], 1):
        A("%d. %s" % (i, t))

    A("\n## 六、失真边界\n")
    for i, t in enumerate([
        "不是施工图：不表达钢筋精确定位、接头位置、马凳、垫块与预埋件。",
        "无地勘：基础尺寸可能严重偏小或偏大。",
        "无抗震计算：仅按构造措施出图，未验算层间位移、扭转与薄弱层。",
        "无整体分析：梁柱按单跨简支/连续近似，未考虑空间协同与活载不利布置。",
        "未验算悬挑构件（阳台/雨篷）上部筋与抗倾覆。",
        "不覆盖桩基、地下室、挡土墙、边坡、钢结构、木结构、装配式与加固改造。",
        "22G101-1 弯折按外皮投影 12d，施工队翻样软件须更新到 22G 版本。",
    ], 1):
        A("%d. %s" % (i, t))

    A("\n## 七、图纸清单\n")
    for code, name in figs:
        A("- `%s` — %s" % (code, name))
    A("\n其他文件：`structure.json`（完整结构数据）、`rebar-resolved.json`（生效参数快照）、"
      "`bars.csv`（钢筋料表）、`quantities.csv`（工程量）、`checks.json`（机器可读自检）、"
      "`sheet.html`（A3 打印稿）。\n")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(L))


def write_sheet(path, figs, st, p):
    cards = []
    for code, name in figs:
        cards.append('<figure><img src="%s.svg" alt="%s"/><figcaption>%s · %s</figcaption></figure>'
                     % (code, html.escape(name), code, html.escape(name)))
    doc = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<title>%s · 配筋图打印稿</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#e9ecef;font-family:"Microsoft YaHei",SimSun,sans-serif;color:#1f1f1f}
header{background:#fff;padding:22px 32px;border-bottom:3px solid #185FA5}
h1{margin:0;font-size:22px} .sub{color:#666;font-size:13px;margin-top:6px}
.warn{background:#fdf1f1;border:1px solid #b02a2a;color:#b02a2a;padding:10px 14px;margin:14px 32px;font-size:14px;font-weight:bold}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:16px;padding:16px 32px 40px}
figure{margin:0;background:#fff;padding:10px;border:1px solid #cfd4d8}
figure img{width:100%%;display:block}figcaption{font-size:13px;color:#444;padding:8px 4px 2px;text-align:center}
.meta{padding:0 32px 16px;font-size:13px;color:#555}
@media print{body{background:#fff}.grid{grid-template-columns:1fr;padding:0}figure{page-break-after:always;border:0}header,.warn,.meta{display:none}}
</style></head><body>
<header><h1>%s · 配筋图（L0 方案级）</h1>
<div class="sub">结构体系 %s · %d 度 / %d 级 · %s · 共 %d 张 · A3 横向打印</div></header>
<div class="warn">⚠ %s —— 须由注册结构工程师依据地勘报告与结构计算书复核签章后方可施工</div>
<div class="meta">项目参数见 report.md；数值真源见 references/rebar-library.md；钢筋料表见 bars.csv。</div>
<div class="grid">%s</div></body></html>""" % (
        html.escape(st["meta"]["project"]), html.escape(st["meta"]["project"]),
        st["meta"]["system"], st["meta"]["intensity"], st["meta"]["grade"],
        p["materials"]["concrete"], len(figs), DISCLAIMER, "".join(cards))
    with open(path, "w", encoding="utf-8") as f:
        f.write(doc)


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec", required=True)
    ap.add_argument("--structure", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--depth", default="full",
                    choices=["full", "compact", "foundation_slab", "full_detailed"])
    ap.add_argument("--no-watermark", action="store_true")
    ap.add_argument("--no-sheet", action="store_true")
    ap.add_argument("--scale", type=int, default=100)
    a = ap.parse_args()

    with open(a.spec, encoding="utf-8") as f:
        spec = json.load(f)
    with open(a.structure, encoding="utf-8") as f:
        st = json.load(f)
    p = st["params"]
    wm = st["meta"].get("watermark", True) and not a.no_watermark
    os.makedirs(a.out, exist_ok=True)

    meta = {
        "project": st["meta"]["project"], "date": st["meta"]["date"],
        "system": st["meta"]["system"], "intensity": st["meta"]["intensity"],
        "grade": st["meta"]["grade"],
    }
    figs = []

    def emit(code, svgname, title, scale, draw):
        sh = Sheet(title, code, scale, meta, wm)
        draw(sh)
        sh.save(os.path.join(a.out, code + ".svg"))
        figs.append((code, svgname))

    depth = p["deliver"].get("depth", a.depth)
    if a.depth != "full":
        depth = a.depth

    nlev = len(st["geometry"]["levels"])
    builders = [
        ("S-00-notes", "结构设计总说明", "1:100", lambda s: s00_notes(s, st, p, st["anchorage"])),
        ("S-01-foundation", "基础平面及配筋", "1:%d" % a.scale, lambda s: s01_foundation(s, st, p)),
        ("S-02-columns", "柱 / 构造柱平面布置及配筋", "1:%d" % a.scale, lambda s: s02_columns(s, st, p)),
        ("S-03-beams", "梁平法 / 圈梁过梁", "1:%d" % a.scale, lambda s: s03_beams(s, st, p)),
    ]
    for i in range(nlev):
        nm = "屋面板配筋" if i == nlev - 1 else "第%d层顶板配筋" % (i + 2)
        if i == nlev - 1:
            code = "S-05-slab-roof"
        elif i == 0:
            code = "S-04-slab-F1"
        else:
            code = "S-04b-slab-F%d" % (i + 1)
        builders.append((code, nm, "1:%d" % a.scale,
                         (lambda lv: (lambda s: s_slab(s, st, p, lv)))(i)))
    builders += [
        ("S-06-stair", "楼梯 AT 型配筋详图", "1:50", lambda s: s06_stair(s, st, p)),
        ("S-07-details", "通用节点大样", "示意", lambda s: s07_details(s, st, p)),
    ]
    if depth in ("compact",):
        keep = {"S-00-notes", "S-01-foundation", "S-04-slab-F1", "S-07-details"}
        builders = [b for b in builders if b[0] in keep]
    elif depth == "foundation_slab":
        keep = {"S-01-foundation", "S-04-slab-F1", "S-05-slab-roof"}
        builders = [b for b in builders if b[0] in keep]

    for code, title, scale, draw in builders:
        emit(code, title, title, scale, draw)

    write_report(os.path.join(a.out, "report.md"), st, p, [(c, n) for c, n in figs])
    if not a.no_sheet:
        write_sheet(os.path.join(a.out, "sheet.html"), [(c, n) for c, n in figs], st, p)
    print("出图 %d 张：%s" % (len(figs), ", ".join(c for c, _ in figs)))
    print("报告 report.md / 打印稿 sheet.html 已生成（输出目录 %s）" % os.path.abspath(a.out))
    print("⚠ " + DISCLAIMER)


if __name__ == "__main__":
    main()
