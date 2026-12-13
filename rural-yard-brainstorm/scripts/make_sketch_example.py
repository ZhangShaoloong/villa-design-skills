#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
make_sketch_example.py — 生成「带庭院和房屋基本形状」的示例草图（Mode B 输入样例）

产出两张：
  yard-sketch.svg        带 data-kind 标注，走 svg_auto 自动解析通道（推荐给用户的画法）
  yard-sketch-plain.svg  无标注，走 svg_assisted 兜底通道，演示置信度降级与人工补填

默认 16×22 m 宅基地 / 主楼 13.5×10.8 m / 前后双院，与 rural_project_v4 同口径，方便对照。
"""
import argparse
import os

W_MM, D_MM = 16000, 22000
PX0, PY0 = 100.0, 80.0          # 宅基地左上角（像素）
MMPP = 20.0                     # mm per px
PW, PH = W_MM / MMPP, D_MM / MMPP
VB_W, VB_H = 1000, 1320


def X(mm):
    return PX0 + mm / MMPP


def Y(mm):
    return PY0 + PH - mm / MMPP


def R(x, y, w, d):
    return (X(x), Y(y + d), w / MMPP, d / MMPP)


def rect(x, y, w, d, fill, stroke, extra="", sw=2):
    a, b, c, e = R(x, y, w, d)
    return ('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" '
            'fill="%s" stroke="%s" stroke-width="%s" %s/>'
            % (a, b, c, e, fill, stroke, sw, extra))


def label(x, y, text, size=15, color="#374151", extra=""):
    return ('<text x="%.1f" y="%.1f" font-size="%s" fill="%s" '
            'font-family="Microsoft YaHei, sans-serif" %s>%s</text>'
            % (x, y, size, color, extra, text))


# (名称, 类型, x, y, w, d, 填充, 描边)
ZONES = [
    ("前院 · 院坝（晒粮）", "thresh", 150, 200, 15600, 5600, "#fef3c7", "#d6a419"),
    ("停车位", "parking", 1000, 400, 2500, 5000, "#fde68a", "#b45309"),
    ("后院 · 菜地", "garden", 4800, 18500, 9000, 3000, "#dcfce7", "#16a34a"),
    ("化粪池", "septic", 14700, 19000, 1200, 1200, "#fee2e2", "#dc2626"),
    ("桂花树", "tree", 11000, 2200, 1200, 1200, "#d9f99d", "#65a30d"),
]
BUILDING = (1250, 7600, 13500, 10800)
ANNEX = (1200, 19000, 3000, 1800)
GATE = (2500, 5500)  # 南侧边界上的 x 范围 mm


def build(tagged):
    P = []
    P.append('<rect width="%d" height="%d" fill="#fffdf7"/>' % (VB_W, VB_H))
    P.append(label(30, 34, "宅基地草图 · 上北下南 · 示意不按比例", 17, "#111827",
                   'font-weight="bold"'))
    P.append(label(30, 56, "手绘总平面：外框=宅基地，灰块=房屋，色块=院子，边界缺口=院门", 13, "#6b7280"))

    # 院外道路（带标注时给 data-kind）
    road_kind = 'data-kind="road" data-side="s"' if tagged else ""
    P.append('<line x1="100" y1="1255" x2="900" y2="1255" stroke="#9ca3af" '
             'stroke-width="16" stroke-linecap="round" %s/>' % road_kind)
    P.append(label(430, 1290, "村 道（南侧临路）", 15, "#4b5563"))

    # 宅基地边界
    site_kind = 'data-kind="site"' if tagged else ""
    P.append(rect(0, 0, W_MM, D_MM, "none", "#4b5563", site_kind, sw=4))

    # 分区
    for name, zt, x, y, w, d, fill, stroke in ZONES:
        attrs = ('data-kind="zone" data-type="%s" data-name="%s"' % (zt, name)) if tagged else ""
        P.append(rect(x, y, w, d, fill, stroke,
                      'stroke-dasharray="7,5" opacity="0.9" %s' % attrs))
        a, b, c, e = R(x, y, w, d)
        if zt == "thresh":
            lx, ly = a + c - 215, b + 22          # 右上角，避开停车位标签
        elif zt == "parking":
            lx, ly = a + 10, b + e / 2            # 车位矩形中部
        else:
            lx, ly = a + 8, b + 20
        P.append(label(lx, ly, name, 13 if zt not in ("septic", "tree") else 11, stroke))

    # 配房
    ax, ay, aw, ad = ANNEX
    annex_kind = ('data-kind="annex" data-label="配房" data-uses="工具房,设备房"'
                  if tagged else "")
    P.append(rect(ax, ay, aw, ad, "#ede9fe", "#7c3aed", annex_kind))
    a, b, _, _ = R(ax, ay, aw, ad)
    P.append(label(a + 6, b + 20, "配房 · 工具/设备", 11, "#6d28d9"))

    # 主楼
    bx, by, bw, bd = BUILDING
    b_kind = 'data-kind="building" data-label="主楼（两层）"' if tagged else ""
    P.append(rect(bx, by, bw, bd, "#e5e7eb", "#1f2937", b_kind, sw=3.5))
    a, b, c, e = R(bx, by, bw, bd)
    # 手绘感的平行竖线填充示意（不参与解析）
    for i in range(26, int(c), 26):
        P.append('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" '
                 'stroke="#cbd5e1" stroke-width="1"/>'
                 % (a + i, b, a + i, b + e))
    P.append(label(a + c / 2 - 60, b + e / 2, "主 楼（两层）", 22, "#111827",
                   'font-weight="bold"'))
    P.append(label(a + c / 2 - 95, b + e / 2 + 26, "约 13.5 × 10.8 m", 14, "#4b5563"))

    # 院门：用白色粗线擦开边界形成缺口
    g_kind = 'data-kind="gate"' if tagged else ""
    P.append('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="#fffdf7" '
             'stroke-width="10" %s/>' % (X(GATE[0]), Y(0), X(GATE[1]), Y(0), g_kind))
    P.append('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="#ea580c" '
             'stroke-width="3" stroke-dasharray="6,4"/>'
             % (X(GATE[0]), Y(0), X(GATE[1]), Y(0)))
    P.append(label(X(GATE[0]) - 6, Y(0) + 26, "院门", 14, "#c2410c"))

    # 尺寸标注
    dim_kind_w = 'data-kind="dim" data-mm="16000" data-ref="w"' if tagged else ""
    dim_kind_d = 'data-kind="dim" data-mm="22000" data-ref="d"' if tagged else ""
    P.append(label(455, 72, "≈ 16 m", 15, "#1d4ed8",
                   'font-weight="bold" %s' % dim_kind_w))
    P.append(label(28, 640, "≈ 22 m", 15, "#1d4ed8",
                   'font-weight="bold" %s' % dim_kind_d))
    P.append('<line x1="100" y1="86" x2="900" y2="86" stroke="#93c5fd" stroke-width="1.5" '
             'stroke-dasharray="4,4"/>')

    # 指北
    n_kind = 'data-kind="north"' if tagged else ""
    P.append(label(930, 110, "N ↑", 20, "#111827",
                   'font-weight="bold" %s' % n_kind))
    P.append(label(30, 1310, "说明：形状与方位为示意；尺寸以现场实测为准。", 12, "#9ca3af"))

    return ('<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" '
            'viewBox="0 0 %d %d" font-family="Microsoft YaHei, sans-serif">%s</svg>'
            % (VB_W, VB_H, VB_W, VB_H, "".join(P)))


def main():
    ap = argparse.ArgumentParser(description="生成示例草图 SVG")
    ap.add_argument("--out", required=True, help="输出目录")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    for name, tagged in (("yard-sketch.svg", True), ("yard-sketch-plain.svg", False)):
        p = os.path.join(args.out, name)
        with open(p, "w", encoding="utf-8") as f:
            f.write(build(tagged))
        print("WROTE %s (%s)" % (p, "svg_auto" if tagged else "svg_assisted"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
