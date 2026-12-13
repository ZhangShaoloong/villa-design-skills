#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""农村自建房 给排水方案级校核（纯 Python 标准库）。

用法：
    python plumbing_check.py --spec <项目>/spec.json [--config <项目>/plumbing.json] \
        --out <项目>/out/plumbing [--check-only] [--warn-hint]

输入：
    spec.json（必需）   rural-house-2d 的几何与场地真源
    plumbing.json（可选）人工确认的给排水参数快照；缺省时全部按"未确认"给提示

输出（写到 --out 目录）：
    plumbing-report.md   可读报告（PASS/WARN/TIP/FAIL 四级）
    plumbing-check.json  机器可读 findings + 依据条号 + 免责声明
    plumbing-fix-list.md 仅 WARN 的待办清单（供 decision-log）；TIP 不进

边界：
    - 本脚本不修改 spec.json、不碰 render.py / layout_confirm.py / pipeline.py
    - 不输出 .svg / .html / .csv（不进出图票据 DRAW_EXT，零回归）
    - L1 场地底线：可自动判定 → WARN/PASS
    - L2 点位提示：只提示不改分 → TIP（默认不进 WARN 计数，--warn-hint 可改为 WARN）
    - 方案级示意，不做管径水力计算、不做消防/市政管网、不得用于施工

数值出处见 references/plumbing-standards.md。
"""

import argparse
import json
import math
import os
import sys
from datetime import datetime

DISCLAIMER = "方案级给排水校核示意 · 不做水力计算 · 不得用于施工或报建"
LEVELS = ("FAIL", "WARN", "TIP", "PASS")


# ---------------------------------------------------------------------------
# 工具
# ---------------------------------------------------------------------------

def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def _rects_overlap(a, b, tol=0):
    return not (a["x"] + a["w"] <= b["x"] + tol or
                b["x"] + b["w"] <= a["x"] + tol or
                a["y"] + a["d"] <= b["y"] + tol or
                b["y"] + b["d"] <= a["y"] + tol)


def _rect_gap(a, b):
    """两个矩形的最短边到边距离（mm），重叠返回 0。"""
    dx = max(a["x"] - (b["x"] + b["w"]), b["x"] - (a["x"] + a["w"]), 0)
    dy = max(a["y"] - (b["y"] + b["d"]), b["y"] - (a["y"] + a["d"]), 0)
    return math.hypot(dx, dy)


def _building_bbox(spec):
    """用所有楼层房间并集近似建筑外轮廓（mm）。"""
    pts = []
    for f in spec.get("floors", []):
        for r in f.get("rooms", []):
            if r.get("type") in ("courtyard", "terrace", "balcony", "void"):
                continue
            pts.append((r["x"], r["y"], r["x"] + r.get("w", 0), r["y"] + r.get("d", 0)))
    if not pts:
        return None
    return {"x": min(p[0] for p in pts), "y": min(p[1] for p in pts),
            "w": max(p[2] for p in pts) - min(p[0] for p in pts),
            "d": max(p[3] for p in pts) - min(p[1] for p in pts)}


def _share_wall(a, b, tol=150, min_overlap=600):
    """两房间是否共墙（用于卫生间贴卧室的噪声提示）。"""
    ax2, ay2 = a["x"] + a.get("w", 0), a["y"] + a.get("d", 0)
    bx2, by2 = b["x"] + b.get("w", 0), b["y"] + b.get("d", 0)
    vertical = abs(ax2 - b["x"]) <= tol or abs(bx2 - a["x"]) <= tol
    horizontal = abs(ay2 - b["y"]) <= tol or abs(by2 - a["y"]) <= tol
    if vertical and min(ay2, by2) - max(a["y"], b["y"]) >= min_overlap:
        return True
    if horizontal and min(ax2, bx2) - max(a["x"], b["x"]) >= min_overlap:
        return True
    return False


class Checks:
    def __init__(self):
        self.items = []

    def add(self, level, code, title, detail, basis=""):
        assert level in LEVELS, level
        self.items.append({"level": level, "code": code, "title": title,
                           "detail": detail, "basis": basis})

    def count(self, level):
        return sum(1 for x in self.items if x["level"] == level)


# ---------------------------------------------------------------------------
# L1 场地底线（自动判定）
# ---------------------------------------------------------------------------

def check_site(spec, cfg, ch, hint_as_warn=False):
    zones = spec.get("site", {}).get("zones", []) or []
    septics = [z for z in zones if z.get("type") == "septic"]
    wells = [z for z in zones if z.get("type") == "well"]
    gardens = [z for z in zones if z.get("type") == "garden"]
    bbox = _building_bbox(spec)
    sc = cfg.get("septic", {}) if isinstance(cfg.get("septic"), dict) else {}

    # --- 化粪池是否落实
    if not septics:
        ch.add("WARN", "SITE-SEPTIC-MISSING", "未明确化粪池位置",
               "须在院内落实位置、容积与清掏路径", "场地底线（方案级）")
    else:
        sp = septics[0]
        if bbox:
            gap = _rect_gap(sp, bbox) / 1000.0
            if gap < 0.6:
                ch.add("WARN", "SITE-SEPTIC-NEAR-WALL", "化粪池距建筑外墙过近",
                       "%.2f m（<0.6 m），须做防渗并留清掏口" % gap,
                       "地方农房导则（通用做法）")
            else:
                ch.add("PASS", "SITE-SEPTIC-GAP", "化粪池与建筑间距", "%.2f m" % gap)
        for wl in wells:
            d = _rect_gap(sp, wl) / 1000.0
            if d < 10:
                ch.add("WARN", "SITE-SEPTIC-NEAR-WELL", "化粪池距水井偏近",
                       "%.2f m（<10 m），须按当地要求核实并做防渗" % d,
                       "地方农房导则（饮用水源防护）")
            else:
                ch.add("PASS", "SITE-WELL-GAP", "化粪池与水井间距", "%.2f m" % d)
        for gd in gardens:
            if _rects_overlap(sp, gd):
                ch.add("WARN", "SITE-SEPTIC-IN-GARDEN", "化粪池落入菜地",
                       "清掏动线会穿菜地；宜移至院内硬化区并留出通车道",
                       "references/circulation.md §化粪池清掏动线")

        # --- 人工确认项
        vol = sc.get("volume_m3")
        if vol is None:
            ch.add("TIP", "SITE-SEPTIC-VOL-UNKNOWN", "化粪池容积未确认",
                   "三格式常见下限 1.5 m³（各地不同）；按常住人口与停留时间核算",
                   "GB/T 38836-2020 三格式户厕")
        elif float(vol) < 1.5:
            lv = "WARN" if not hint_as_warn else "WARN"
            ch.add(lv, "SITE-SEPTIC-VOL-SMALL", "化粪池容积偏小",
                   "%s m³，低于常见下限 1.5 m³；以当地导则为准" % vol,
                   "地方农房导则（非国标硬门槛）")
        else:
            ch.add("PASS", "SITE-SEPTIC-VOL", "化粪池容积", "%s m³" % vol)

        if sc.get("raised_mm") is not None and float(sc["raised_mm"]) < 100:
            ch.add("WARN", "SITE-SEPTIC-RAISE", "化粪池未高出地面",
                   "%s mm（宜≥100），雨水倒灌风险" % sc["raised_mm"],
                   "地方农房导则（防倒灌做法）")
        if sc.get("vent") is False:
            ch.add("WARN", "SITE-SEPTIC-VENT", "化粪池未设通气管",
                   "须从第一池接出通气，排气口远离门窗",
                   "GB 55020-2021 排水设施通气要求")
        if sc.get("access") is False:
            ch.add("WARN", "SITE-SEPTIC-ACCESS", "清掏口不可达",
                   "清掏口须露出、可开启，且不被车辆或构筑物压占", "场地底线")
        if sc.get("greywater_into_septic") is True:
            ch.add("WARN", "SITE-GREYWATER-MIX", "洗涤/厨房废水接入化粪池",
                   "黑灰水混接会破坏厌氧发酵；应分流或另设 greywater 处理",
                   "GB/T 38836-2020 三格式户厕")

    # --- 水源与井防护
    if cfg.get("water_source") == "well" and not wells:
        ch.add("WARN", "SITE-WELL-MISSING", "声明自备井但图上无水井",
               "须在 site.zones 中落实 well 分区并核对与污染源间距", "场地底线")
    if wells and not septics:
        ch.add("TIP", "SITE-WELL-NO-SEPTIC", "水井周边未标注化粪池",
               "核对周边 10 m 内有无厕所、畜禽舍、渗井等污染源", "饮用水源防护")

    # --- 雨污分流
    if cfg.get("rain_sewer_separate") is False:
        ch.add("FAIL", "SITE-RAIN-MIX", "生活污水接入雨水系统",
               "GB 55038-2025 §7.1.8 强制：生活污、废水不应排入雨水排水系统",
               "GB 55038-2025 §7.1.8")
    elif cfg.get("rain_sewer_separate") is True:
        ch.add("PASS", "SITE-RAIN-SEPARATE", "雨污分流已确认", "生活污水与雨水分别排放")
    else:
        ch.add("TIP", "SITE-RAIN-UNKNOWN", "雨污去向未确认",
               "记录屋面雨水与生活污水的各自排放去向（可写入 plumbing.json）",
               "GB 55027-2022 / GB 55038-2025 §7.1.8")

    # --- 室内地坪低于室外检查井盖
    ind = cfg.get("indoor_floor_m")
    out = cfg.get("outdoor_manhole_cover_m")
    if ind is not None and out is not None:
        if float(ind) < float(out) and not cfg.get("pressure_drainage"):
            ch.add("FAIL", "SITE-BACKFLOW", "室内地面低于室外检查井盖",
                   "须采用压力排水并设防倒灌措施（GB 55038-2025 §7.1.9 强制）",
                   "GB 55038-2025 §7.1.9")
        else:
            ch.add("PASS", "SITE-DRAIN-ELEV", "排水标高关系", "已满足或已设压力排水")
    else:
        ch.add("TIP", "SITE-DRAIN-ELEV-UNKNOWN", "室内外排水标高未确认",
               "低于室外井盖时须压力排水 + 防倒灌", "GB 55038-2025 §7.1.9")


# ---------------------------------------------------------------------------
# L2 点位提示（只提示不改分）
# ---------------------------------------------------------------------------

def check_points(spec, cfg, ch, hint_as_warn=False):
    hint = "WARN" if hint_as_warn else "TIP"
    floors = spec.get("floors", [])

    has_kitchen = any(r.get("type") == "kitchen" for f in floors for r in f.get("rooms", []))
    has_toilet = any(r.get("type") == "toilet" for f in floors for r in f.get("rooms", []))
    has_bed = any(r.get("type") in ("bedroom", "elder", "master")
                  for f in floors for r in f.get("rooms", []))

    if has_kitchen and has_toilet:
        if cfg.get("risers_shared") is True:
            ch.add("WARN", "PT-RISER-SHARED", "厨房与卫生间共用排水立管",
                   "GB 55038-2025 §7.1.5 强制：两者立管应分别设置",
                   "GB 55038-2025 §7.1.5")
        else:
            ch.add(hint, "PT-RISER-SEPARATE", "核对厨卫排水立管",
                   "厨房与卫生间排水立管应分别设置；方案图不画管路，施工阶段核对",
                   "GB 55038-2025 §7.1.5")

    if cfg.get("drain_through_bedroom") is True:
        ch.add("WARN", "PT-DRAIN-IN-BED", "排水管道穿越卧室",
               "GB 55038-2025 §7.1.6 强制：排水管道不应穿越卧室",
               "GB 55038-2025 §7.1.6")
    elif has_bed:
        ch.add(hint, "PT-DRAIN-BED-CHECK", "排水管不得穿越卧室",
               "立管、横管避开卧室与老人房；布置立管时复核", "GB 55038-2025 §7.1.6")

    # 卫生间贴卧室共墙 → 排水噪声提示（强条为噪声限值，方案阶段只能提示）
    for f in floors:
        rooms = f.get("rooms", [])
        toilets = [r for r in rooms if r.get("type") == "toilet"]
        beds = [r for r in rooms if r.get("type") in ("bedroom", "elder", "master")]
        for t in toilets:
            for b in beds:
                if _share_wall(t, b):
                    ch.add(hint, "PT-NOISE-ADJACENT", "卫生间与卧室共墙",
                           "%sF「%s」贴「%s」：排水立管不应贴共墙，须隔声包覆；卧室排水噪声 ≤33 dB" %
                           (f.get("level", "?"), t.get("name", "卫生间"), b.get("name", "卧室")),
                           "GB 55038-2025 §6.1.4")
                    break

    # 地漏水封
    seal = cfg.get("floor_drain_seal_mm")
    if seal is None:
        if has_toilet:
            ch.add(hint, "PT-SEAL-UNKNOWN", "地漏/存水弯水封未确认",
                   "淋浴与洗衣机处水封 ≥50 mm；无存水弯器具下方加存水弯；禁钟罩式地漏",
                   "GB 55038-2025 §7.1.7 / GB 55020-2021 §4.2.2~4.2.3")
    elif float(seal) < 50:
        ch.add("WARN", "PT-SEAL-SHORT", "地漏水封不足",
               "%s mm（<50 mm），返臭与有害气体风险" % seal, "GB 55038-2025 §7.1.7")
    else:
        ch.add("PASS", "PT-SEAL", "地漏水封", "%s mm" % seal)

    if cfg.get("bell_trap") is True:
        ch.add("WARN", "PT-BELL-TRAP", "采用钟罩式地漏/机械活瓣",
               "GB 55020-2021 §4.2.3 强制：严禁采用钟罩式结构地漏及活动机械活瓣替代水封",
               "GB 55020-2021 §4.2.3")

    # 燃气热水器
    gh = cfg.get("gas_heater_location")
    if gh == "bathroom":
        ch.add("WARN", "PT-GAS-IN-BATH", "浴室安装燃气热水器",
               "GB 55020-2021 §5.3.2 强制：严禁在浴室内安装燃气热水器",
               "GB 55020-2021 §5.3.2")
    elif gh:
        ch.add("PASS", "PT-GAS-LOCATION", "燃气热水器位置", str(gh))

    # 计量 / 热水预留 / 水压
    if cfg.get("meter_accessible") is False:
        ch.add("WARN", "PT-METER-BLOCKED", "水表位置不便检修",
               "GB 55038-2025 §7.1.3 强制：分类分户计量，水表位置便于管理检修",
               "GB 55038-2025 §7.1.3")
    elif cfg.get("meter_accessible") is True:
        ch.add("PASS", "PT-METER", "水表位置", "便于管理、安装、使用和检修")

    hw = cfg.get("hot_water")
    if hw in ("reserved", "central", "local"):
        ch.add("PASS", "PT-HOTWATER", "生活热水", str(hw))
    else:
        ch.add(hint, "PT-HOTWATER-UNKNOWN", "生活热水未安排",
               "应设生活热水系统或预留户式热水器位置与管道（GB 55038-2025 §7.1.4）",
               "GB 55038-2025 §7.1.4")

    p = cfg.get("outlet_pressure_mpa")
    if p is not None:
        if float(p) > 0.2 and not cfg.get("pressure_reducer"):
            ch.add("WARN", "PT-PRESSURE-HIGH", "用水点压力 >0.2 MPa 未减压",
                   "GB 55020-2021 §3.4.4 强制：>0.2 MPa 的配水支管应减压",
                   "GB 55020-2021 §3.4.4")
        else:
            ch.add("PASS", "PT-PRESSURE", "用水点压力", "%s MPa" % p)
    else:
        ch.add(hint, "PT-PRESSURE-UNKNOWN", "用水点压力未确认",
               "入户 >0.35 MPa 或末端 >0.2 MPa 须减压；套内用水点 ≥0.1 MPa",
               "GB 55020-2021 §3.4.4 / GB 55038-2025 §7.1.2")

    if cfg.get("cross_connection") is True:
        ch.add("WARN", "PT-CROSS-CONN", "生活饮用水与非饮用水管直接连接",
               "GB 55020-2021 §3.1.4 强制：严禁直连（中水/雨水/自备水源）",
               "GB 55020-2021 §3.1.4")

    if not has_toilet:
        ch.add("WARN", "PT-NO-TOILET", "图中未找到卫生间",
               "各层至少 1 个；方案回去补（与 2d 自检口径一致）", "方案底线")


# ---------------------------------------------------------------------------
# 输出
# ---------------------------------------------------------------------------

def render_report(project, spec_path, cfg_path, cfg, ch):
    n = {lv: ch.count(lv) for lv in LEVELS}
    lines = [
        "# 给排水方案级校核报告",
        "",
        "> " + DISCLAIMER,
        "",
        "- 项目：%s" % project,
        "- 生成时间：%s" % _now(),
        "- 输入 spec：`%s`" % spec_path,
        "- 人工确认快照：`%s`" % (cfg_path or "（未提供，全部按未确认给 TIP）"),
        "- 结论：FAIL %d / WARN %d / TIP %d / PASS %d" %
        (n["FAIL"], n["WARN"], n["TIP"], n["PASS"]),
        "",
        "## 判定说明",
        "",
        "- **L1 场地底线**（化粪池、水源、雨污、防倒灌）：可自动判定的给 WARN/PASS。",
        "- **L2 点位提示**（立管分设、水封、燃气热水器、噪声、水压等）：默认给 TIP，",
        "  只提示不改分；本方案图不含管路，不能替代施工阶段核对。",
        "- **FAIL** 只在人工明确声明违反强制条文时出现（雨污混接、倒灌、卫生器具等）。",
        "",
        "## 检查结果",
        "",
        "| 级别 | 编号 | 项目 | 说明 | 依据 |",
        "|---|---|---|---|---|",
    ]
    for it in ch.items:
        lines.append("| %s | %s | %s | %s | %s |" %
                     (it["level"], it["code"], it["title"],
                      it["detail"].replace("|", "/"), it["basis"]))
    lines += [
        "",
        "## 未覆盖（超出本技能边界）",
        "",
        "- 管径水力计算、设计秒流量、当量法、水头损失 —— 施工图阶段。",
        "- 消防给排水（GB 50974 / GB 50084）、市政管网接口（GB 55026/55027） —— 专项设计。",
        "- 室内给排水管路图与 GB/T 50106 标注 —— 本技能不出管路图。",
        "",
        "正式施工须按所在地现行规范与地方农房导则，由有资质单位复核。",
        "",
    ]
    return "\n".join(lines)


def write_text(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def main(argv=None):
    ap = argparse.ArgumentParser(description="农村自建房给排水方案级校核")
    ap.add_argument("--spec", required=True, help="rural-house-2d 的 spec.json")
    ap.add_argument("--config", help="可选 plumbing.json（人工确认快照）")
    ap.add_argument("--out", required=True, help="输出目录，如 <项目>/out/plumbing")
    ap.add_argument("--check-only", action="store_true", help="只打印结论，不写文件")
    ap.add_argument("--warn-hint", action="store_true", help="把 L2 的 TIP 升为 WARN（影响计数，不影响其他技能）")
    a = ap.parse_args(argv)

    try:
        spec = json.load(open(a.spec, encoding="utf-8"))
    except Exception as e:
        print("[PLUMB] 无法读取 spec.json：%s" % e, file=sys.stderr)
        return 2
    cfg = {}
    if a.config:
        try:
            cfg = json.load(open(a.config, encoding="utf-8"))
        except Exception as e:
            print("[PLUMB] 无法读取 plumbing.json：%s" % e, file=sys.stderr)
            return 2

    ch = Checks()
    check_site(spec, cfg, ch, a.warn_hint)
    check_points(spec, cfg, ch, a.warn_hint)
    project = (spec.get("project") or {}).get("name", "未命名项目")

    counts = {lv: ch.count(lv) for lv in LEVELS}
    summary = "[PLUMB] %s · FAIL=%d WARN=%d TIP=%d PASS=%d" % (
        project, counts["FAIL"], counts["WARN"], counts["TIP"], counts["PASS"])
    print(summary)
    for it in ch.items:
        if it["level"] in ("FAIL", "WARN"):
            print("  %-4s %-24s %s" % (it["level"], it["code"], it["title"]))

    if not a.check_only:
        os.makedirs(a.out, exist_ok=True)
        write_text(os.path.join(a.out, "plumbing-report.md"),
                   render_report(project, a.spec, a.config, cfg, ch))
        payload = {
            "project": project,
            "generated_at": _now(),
            "spec": os.path.abspath(a.spec),
            "config": os.path.abspath(a.config) if a.config else None,
            "disclaimer": DISCLAIMER,
            "counts": counts,
            "findings": ch.items,
            "out_of_scope": ["水力计算", "消防给排水", "市政管网", "室内管路图"],
        }
        with open(os.path.join(a.out, "plumbing-check.json"), "w", encoding="utf-8", newline="\n") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
        fixes = [x for x in ch.items if x["level"] == "WARN"]
        fix_lines = ["# 给排水待办（仅 WARN）", "", "> " + DISCLAIMER, ""]
        if fixes:
            for i, x in enumerate(fixes, 1):
                fix_lines += ["%d. **%s**（%s）— %s" %
                              (i, x["title"], x["code"], x["detail"]), ""]
        else:
            fix_lines.append("无 WARN。TIP 项见 `plumbing-report.md`。")
        write_text(os.path.join(a.out, "plumbing-fix-list.md"), "\n".join(fix_lines) + "\n")
        print("written", a.out)

    return 1 if counts["FAIL"] else 0


if __name__ == "__main__":
    sys.exit(main())
