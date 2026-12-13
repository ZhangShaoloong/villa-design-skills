#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""二维布局图「二次确认」硬门：确认单 / 票据 / 校验（纯标准库）。

两道门，都绑定 spec.json 的 SHA-256，任何改动自动作废：

  pre  —— 出图前确认布局参数。render.py 与 pipeline.py 都会校验，未过退出码 3。
  post —— 出图后确认图纸。pipeline.py run 出图后 HOLD(6)，finalize 才置 done。

命令：
  preview  --spec S --out D                    生成/刷新确认单，两道确认重置为 pending
  sign     --spec S --out D --phase pre|post  用户确认后由主 Agent 签署
  verify   --spec S --out D --phase pre|post  校验，未过退出码 3
  manifest --spec S --out D                  出图后由 render.py 自动调用（回填时可手跑）
  status   --out D                           查看两道门状态

退出码：0 正常 / 1 参数或文件错误 / 3 确认未过或已失效。
"""
import argparse
import hashlib
import json
import os
import sys
from datetime import datetime
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

TICKET = "layout-confirm.json"
SUMMARY = "layout-summary.md"
MANIFEST = "drawings-manifest.json"
VERSION = 1
DRAW_EXT = (".svg", ".html", ".csv")
EXIT_UNCONFIRMED = 3


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def file_sha(path):
    try:
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return None


def text_sha(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def ticket_path(out):
    return os.path.join(out, TICKET)


def summary_path(out):
    return os.path.join(out, SUMMARY)


def manifest_path(out):
    return os.path.join(out, MANIFEST)


def read_summary_sha(out):
    """读回确认单正文再算哈希。

    Windows 文本模式写入会把 \n 转成 \r\n，直接对文件做字节哈希会与
    票据里记录的正文哈希不符；统一用「读回后的正文」比较才跨平台一致。
    """
    try:
        with open(summary_path(out), encoding="utf-8") as f:
            return text_sha(f.read())
    except OSError:
        return None


def load_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def load_ticket(out):
    return load_json(ticket_path(out))


def save_ticket(out, t):
    save_json(ticket_path(out), t)


def scan_drawings(out):
    d = Path(out)
    res = {}
    if not d.is_dir():
        return res
    for p in sorted(d.iterdir()):
        if p.is_file() and p.suffix.lower() in DRAW_EXT:
            res[p.name] = file_sha(p)
    return res


def drawings_digest(drawings):
    return text_sha(json.dumps(drawings, ensure_ascii=False, sort_keys=True))


def get_check():
    """按需加载同目录 render.py 的 check()，避免顶层循环导入。"""
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    import render
    return render.check


def min_opening_gap(spec):
    """同一墙线上相邻洞口边缘最小净距（mm）。

    口径见 rural-villa-rebar/references/rebar-library.md：
    x/y 是洞口中心，w 是洞宽，净距 = (c2-w2/2) - (c1+w1/2)。
    dir=="v" 表示墙沿 y 向延伸（按 x 分组、按 y 排序），"h" 反之。
    """
    best, where = None, ""
    for fl in spec.get("floors", []):
        groups = {}
        for kind, arr in (("门", fl.get("doors", [])), ("窗", fl.get("windows", []))):
            for o in arr:
                vertical = o.get("dir") == "v"
                key = ("v", round(o["x"])) if vertical else ("h", round(o["y"]))
                coord = o["y"] if vertical else o["x"]
                groups.setdefault(key, []).append((coord, float(o.get("w", 0)), kind))
        for key, arr in groups.items():
            arr.sort()
            for (c1, w1, k1), (c2, w2, k2) in zip(arr, arr[1:]):
                gap = (c2 - w2 / 2) - (c1 + w1 / 2)
                if best is None or gap < best:
                    best = gap
                    where = "%s层 %s向墙@%d mm，%s→%s" % (
                        fl["level"], "纵" if key[0] == "v" else "横", key[1], k1, k2)
    return best, where


def metrics(spec, findings):
    floors = spec.get("floors", [])
    thick = sorted({int(w["t"]) for fl in floors
                    for w in fl.get("walls", []) if "t" in w})
    rooms = {"F%s" % fl["level"]: len(fl.get("rooms", [])) for fl in floors}
    area = {"F%s" % fl["level"]: round(
        sum(r["w"] * r["d"] for r in fl.get("rooms", [])) / 1e6, 1) for fl in floors}
    gap, where = min_opening_gap(spec)
    mains = [d.get("w") for fl in floors for d in fl.get("doors", [])
             if d.get("kind") == "main"]
    site = spec.get("site", {})
    w, d = site.get("width"), site.get("depth")
    if isinstance(w, (int, float)) and isinstance(d, (int, float)):
        site_m = "%g×%g" % (w / 1000, d / 1000)   # spec 用 mm，确认单用 m
    else:
        site_m = "%s×%s" % (w, d)
    assumed = []

    def walk(o, path=""):
        if isinstance(o, dict):
            if o.get("assumed") is True:
                assumed.append(path or "顶层")
            for k, v in o.items():
                walk(v, "%s.%s" % (path, k) if path else k)
        elif isinstance(o, list):
            for i, v in enumerate(o):
                walk(v, "%s[%d]" % (path, i))
    walk(spec)

    return {
        "floors": len(floors),
        "site_m": site_m,
        "style": (spec.get("style") or {}).get("name", "未声明"),
        "wall_thickness_mm": thick,
        "room_counts": rooms,
        "net_area_m2": area,
        "doors": sum(len(fl.get("doors", [])) for fl in floors),
        "windows": sum(len(fl.get("windows", [])) for fl in floors),
        "main_door_mm": mains[0] if mains else None,
        "min_opening_gap_mm": None if gap is None else round(gap),
        "min_opening_gap_at": where,
        "stairs": [fl.get("stairs", {}).get("shape") for fl in floors
                   if fl.get("stairs")],
        "zones": len(site.get("zones", [])),
        "FAIL": sum(1 for x in findings if x[0] == "FAIL"),
        "WARN": sum(1 for x in findings if x[0] == "WARN"),
        "assumed": assumed,
    }


def build_summary(spec, findings, m, spec_sha):
    fl = spec.get("floors", [])
    lines = [
        "# 二维布局确认单 · 出图前（第 1 道确认）", "",
        "- 生成时间：%s" % now(),
        "- spec：`%s`" % spec.get("_path", "spec.json"),
        "- spec SHA-256：`%s`（前 8 位 `%s`）" % (spec_sha, spec_sha[:8]),
        "- **本确认单与 spec 哈希绑定；改动 spec 后两道确认自动作废**", "",
        "## 一、总体", "",
        "| 项 | 值 |", "|---|---|",
        "| 项目 | %s |" % (spec.get("project", {}).get("name", "未命名")),
        "| 风格 | %s |" % m["style"],
        "| 宅基地 | %s m |" % m["site_m"],
        "| 层数 / 层高 | %d 层 / %s mm |" % (
            m["floors"], "、".join(str(x.get("height")) for x in fl)),
        "| 承重墙厚 | %s mm |" % ("、".join(str(x) for x in m["wall_thickness_mm"]) or "未声明"),
        "| 结构提示 | %s |" % (
            "⚠ 存在 <240 mm 墙，砖混承重墙不成立，须改 240" if any(
                x < 240 for x in m["wall_thickness_mm"]) else "全部 ≥240 mm，符合砖混承重墙下限"),
        "| 自检 | FAIL %d / WARN %d |" % (m["FAIL"], m["WARN"]),
        "", "## 二、逐层房间清单（房间矩形净面积 ㎡，坐标为 mm）", "",
        "| 层 | 房间 | 类型 | 净面积 | 左下角 (x,y) mm |", "|---|---|---|---|---|",
    ]
    for f in fl:
        for r in f.get("rooms", []):
            lines.append("| F%s | %s | %s | %.1f | %d, %d |" % (
                f["level"], r.get("name", "?"), r.get("type", "?"),
                r["w"] * r["d"] / 1e6, r["x"], r["y"]))
    for k, v in m["net_area_m2"].items():
        lines.append("| %s | **小计（%d 间）** | — | **%.1f** | — |" %
                     (k, m["room_counts"].get(k, 0), v))
    lines += [
        "", "## 三、门窗与洞口（最容易出结构硬伤的一段）", "",
        "- 主入口洞宽：**%s mm**；门洞合计 %d 个、窗洞合计 %d 个" % (
            m["main_door_mm"] if m["main_door_mm"] else "未设 main 门",
            m["doors"], m["windows"]),
        "- 同一墙线相邻洞口最小净距：**%s mm**（%s）" % (
            m["min_opening_gap_mm"] if m["min_opening_gap_mm"] is not None else "无",
            m["min_opening_gap_at"] or "—"),
        "- 判读：%s" % (
            "⚠ <900 mm，砖混窗间墙/门垛不足，须调洞口位置或加构造柱" if (
                m["min_opening_gap_mm"] is not None and m["min_opening_gap_mm"] < 900)
            else "≥900 mm，满足砖混窗间墙常规下限"),
        "", "## 四、楼梯", "",
        "- 形式：%s（两层以上须为 U 型双跑）" % ("、".join(m["stairs"]) or "未声明"),
    ]
    for f in fl:
        s = f.get("stairs") or {}
        if s:
            lines.append("- F%s：位置 (%d, %d)，%d×%d mm" % (
                f["level"], s.get("x", 0), s.get("y", 0), s.get("w", 0), s.get("d", 0)))
    lines += ["", "## 五、庭院分区", ""]
    zones = spec.get("site", {}).get("zones", [])
    if zones:
        for z in zones:
            lines.append("- %s（%s）：%.1f ㎡" % (
                z.get("name", "?"), z.get("type", "?"), z["w"] * z["d"] / 1e6))
    else:
        lines.append("- 未定义庭院分区")
    lines += ["", "## 六、自检明细（出图器 check-only 结果）", ""]
    if findings:
        for lv, name, note in findings:
            lines.append("- **%s** %s — %s" % (lv, name, note))
    else:
        lines.append("- 无 FAIL / WARN")
    lines += ["", "## 七、推定与待实测项", ""]
    if m["assumed"]:
        for x in m["assumed"]:
            lines.append("- ⚠ `%s` 标记为推定值，未实测" % x)
    else:
        lines.append("- spec 内无 `assumed: true` 标记；宅基地实测、邻房墙高、地勘仍须另行复核")
    lines += [
        "", "## 八、请逐条确认", "",
        "1. 上面每层的房间清单、间数与净面积，与你要的格局一致",
        "2. 承重墙厚 %s mm（砖混须 240）" % ("、".join(str(x) for x in m["wall_thickness_mm"]) or "?"),
        "3. 主入口 %s mm、门窗位置与数量，尤其最小洞口净距 %s mm" % (
            m["main_door_mm"] or "?", m["min_opening_gap_mm"]),
        "4. 楼梯形式与位置、庭院分区及面积",
        "5. 自检 FAIL=%d（必须为 0）、WARN=%d（逐条已说明并接受）" % (m["FAIL"], m["WARN"]),
        "6. 所有推定项已写明，未实测项仍列入待办",
        "", "> 确认后主 Agent 执行 `sign --phase pre`，票据记录签名时间与备注；",
        "> 之后才可生成 SVG。出图后还有第 2 道「图纸确认」。", "",
    ]
    return "\n".join(lines)


def new_ticket(spec_path, spec_sha, summary_sha, m, drawings_sha):
    return {
        "version": VERSION,
        "created_at": now(),
        "spec_path": os.path.abspath(spec_path),
        "spec_sha256": spec_sha,
        "summary_sha256": summary_sha,
        "drawings_sha256": drawings_sha,
        "metrics": m,
        "phases": {
            "pre": {"status": "pending", "confirmed_at": None, "note": ""},
            "post": {"status": "pending", "confirmed_at": None, "note": ""},
        },
        "voided": [],
    }


def diff_metrics(old, new):
    keys = ["site_m", "style", "wall_thickness_mm", "room_counts", "net_area_m2",
            "doors", "windows", "main_door_mm", "min_opening_gap_mm", "stairs",
            "zones", "FAIL", "WARN"]
    out = []
    for k in keys:
        a, b = (old or {}).get(k), new.get(k)
        if a != b:
            out.append("  %-22s %s  →  %s" % (k, a, b))
    return out


def verify(spec_path, out, phase):
    """返回 (ok, msg)。供 render.py / pipeline.py 共用。"""
    t = load_ticket(out)
    if not t:
        return False, "未找到确认票据 %s；先跑 layout_confirm.py preview 生成确认单并请用户确认" % ticket_path(out)
    if t.get("version") != VERSION:
        return False, "票据版本 %s 与当前 %s 不符；重新 preview" % (t.get("version"), VERSION)
    if not os.path.isfile(spec_path):
        return False, "spec 不存在：%s" % spec_path
    cur = file_sha(spec_path)
    if t.get("spec_sha256") != cur:
        return False, ("spec.json 已变化（%s → %s），两道二次确认自动作废；"
                       "重新 preview → 用户确认 → sign" %
                       (str(t.get("spec_sha256"))[:8], cur[:8]))
    p = t.get("phases", {}).get(phase, {})
    if p.get("status") != "confirmed":
        return False, "%s 确认尚未签署（当前 %s）；需用户确认后跑 sign --phase %s" % (
            phase, p.get("status", "缺失"), phase)
    if phase == "pre":
        s = read_summary_sha(out)
        if t.get("summary_sha256") != s:
            return False, "布局确认单内容已变，pre 确认作废；重新 preview → 确认 → sign"
    else:
        if t.get("phases", {}).get("pre", {}).get("status") != "confirmed":
            return False, "出图前（pre）确认未签署，不能签收图纸"
        d = drawings_digest(scan_drawings(out))
        if t.get("drawings_sha256") != d:
            return False, ("图纸文件已变化或重新生成，post 确认自动作废；"
                           "重新看图后再 sign --phase post")
    return True, "%s 确认有效（签署于 %s，spec %s）" % (
        phase, p.get("confirmed_at"), cur[:8])


def on_drawings_written(spec_path, out):
    """出图完成后由 render.py 调用：登记图纸清单，作废旧的 post 确认。"""
    t = load_ticket(out)
    if not t:
        return
    d = scan_drawings(out)
    save_json(manifest_path(out), {
        "generated_at": now(),
        "spec_sha256": t.get("spec_sha256"),
        "files": d,
        "count": len(d),
    })
    t["drawings_sha256"] = drawings_digest(d)
    post = t["phases"]["post"]
    if post.get("status") == "confirmed":
        post["status"] = "pending"
        post["confirmed_at"] = None
        post["note"] = ""
        t.setdefault("voided", []).append({"at": now(), "reason": "图纸重新生成，post 确认作废"})
    save_ticket(out, t)


def cmd_preview(a):
    if not os.path.isfile(a.spec):
        raise SystemExit("spec 不存在：%s" % a.spec)
    os.makedirs(a.out, exist_ok=True)
    spec = load_json(a.spec)
    if spec is None:
        raise SystemExit("spec 解析失败：%s" % a.spec)
    spec["_path"] = os.path.abspath(a.spec)
    spec_sha = file_sha(a.spec)
    findings = get_check()(spec)
    m = metrics(spec, findings)
    summary = build_summary(spec, findings, m, spec_sha)
    with open(summary_path(a.out), "w", encoding="utf-8", newline="\n") as f:
        f.write(summary)
    summary_sha = read_summary_sha(a.out)

    old = load_ticket(a.out)
    if old and old.get("spec_sha256") != spec_sha:
        print("[preview] ⚠ spec 已变化，原有两道确认全部作废。与上次确认单的差异：")
        for line in diff_metrics(old.get("metrics"), m):
            print(line)
        print("")
    elif old:
        was = [k for k, v in old.get("phases", {}).items()
               if v.get("status") == "confirmed"]
        if was:
            print("[preview] 重新生成确认单，已签署的 %s 确认重置为 pending。" % "、".join(was))
    t = new_ticket(a.spec, spec_sha, summary_sha, m,
                   drawings_digest(scan_drawings(a.out)))
    if old:
        t["voided"] = old.get("voided", [])
    save_ticket(a.out, t)

    print("[preview] 确认单 → %s" % summary_path(a.out))
    print("[preview] 票据   → %s（pre/post 均为 pending）" % ticket_path(a.out))
    print("  %d 层 / 宅基地 %s m / 风格 %s" % (m["floors"], m["site_m"], m["style"]))
    print("  房间 %s，净面积 %s ㎡" % (m["room_counts"], m["net_area_m2"]))
    print("  承重墙厚 %s mm；门 %d / 窗 %d；主入口 %s mm" % (
        m["wall_thickness_mm"], m["doors"], m["windows"], m["main_door_mm"]))
    print("  最小相邻洞口净距 %s mm（%s）" % (
        m["min_opening_gap_mm"], m["min_opening_gap_at"] or "—"))
    print("  自检 FAIL=%d WARN=%d；推定项 %d 个" % (
        m["FAIL"], m["WARN"], len(m["assumed"])))
    print("  → 请逐条向用户复述并确认，确认后跑：sign --phase pre")
    return 0


def cmd_sign(a):
    t = load_ticket(a.out)
    if not t:
        raise SystemExit("票据不存在，先跑 preview")
    if a.phase not in ("pre", "post"):
        raise SystemExit("--phase 只能是 pre|post")
    cur = file_sha(a.spec) if os.path.isfile(a.spec) else None
    if not cur:
        raise SystemExit("spec 不存在：%s" % a.spec)
    if t.get("spec_sha256") != cur:
        print("[拒绝] spec 已变化，确认单过期；重新 preview → 用户确认 → sign")
        return EXIT_UNCONFIRMED
    if a.phase == "pre":
        if t.get("summary_sha256") != read_summary_sha(a.out):
            print("[拒绝] 确认单内容已变；重新 preview → 用户确认 → sign")
            return EXIT_UNCONFIRMED
    else:
        if t.get("phases", {}).get("pre", {}).get("status") != "confirmed":
            print("[拒绝] pre 未签署，不能签收图纸")
            return EXIT_UNCONFIRMED
        if t.get("drawings_sha256") != drawings_digest(scan_drawings(a.out)):
            print("[拒绝] 图纸清单与票据不符（可能尚未出图或刚重出）；先出图再签收")
            return EXIT_UNCONFIRMED
        if not os.path.isfile(manifest_path(a.out)):
            print("[拒绝] 缺少图纸清单 %s" % manifest_path(a.out))
            return EXIT_UNCONFIRMED
    t["phases"][a.phase] = {
        "status": "confirmed", "confirmed_at": now(),
        "note": a.note or "用户已确认",
        "spec_sha8": cur[:8],
    }
    save_ticket(a.out, t)
    print("[sign] %s 确认已签署 · %s · spec %s" %
          (a.phase, t["phases"][a.phase]["confirmed_at"], cur[:8]))
    if a.phase == "pre":
        print("  → 现在可以出图（render.py / pipeline.py run --stage S2）")
    else:
        print("  → 现在可以登记 layout_post 门并 finalize")
    return 0


def cmd_verify_cmd(a):
    ok, msg = verify(a.spec, a.out, a.phase)
    print("[verify] %s：%s" % (a.phase, "通过" if ok else "未通过"))
    print("  " + msg)
    return 0 if ok else EXIT_UNCONFIRMED


def cmd_manifest(a):
    t = load_ticket(a.out)
    if not t:
        raise SystemExit("票据不存在，先跑 preview")
    on_drawings_written(a.spec, a.out)
    d = scan_drawings(a.out)
    print("[manifest] 登记 %d 个图纸文件 → %s" % (len(d), manifest_path(a.out)))
    print("  post 确认已重置为 pending，须重新看图后签收")
    return 0


def cmd_status(a):
    t = load_ticket(a.out)
    if not t:
        print("[status] 未生成确认票据；先跑 preview")
        return EXIT_UNCONFIRMED
    print("=" * 62)
    print("二维布局二次确认 · spec %s · 生成于 %s" %
          (str(t.get("spec_sha256"))[:8], t.get("created_at")))
    print("=" * 62)
    cur = file_sha(t.get("spec_path", "")) if t.get("spec_path") else None
    print("  spec 状态：%s" % (
        "一致" if cur == t.get("spec_sha256") else "⚠ 已变化，确认全部作废"))
    for phase, label in (("pre", "① 出图前 · 布局参数"), ("post", "② 出图后 · 图纸")):
        p = t["phases"][phase]
        print("  %-20s %-10s %s" % (
            label, p.get("status"), p.get("confirmed_at") or "—"))
        if p.get("note"):
            print("      note: %s" % p["note"])
    if t.get("voided"):
        print("  作废记录：%d 条（最近：%s）" %
              (len(t["voided"]), t["voided"][-1].get("reason")))
    print("=" * 62)
    return 0


def main():
    ap = argparse.ArgumentParser(description="二维布局图二次确认（双票据硬门）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    for name, fn in [("preview", cmd_preview), ("sign", cmd_sign),
                     ("verify", cmd_verify_cmd), ("manifest", cmd_manifest)]:
        p = sub.add_parser(name, help=fn.__doc__ or name)
        p.add_argument("--spec", required=True)
        p.add_argument("--out", required=True)
        if name == "sign":
            p.add_argument("--phase", required=True, choices=["pre", "post"])
            p.add_argument("--note", default="")
        if name == "verify":
            p.add_argument("--phase", required=True, choices=["pre", "post"])
        p.set_defaults(fn=fn)

    p = sub.add_parser("status", help="查看两道确认状态")
    p.add_argument("--out", required=True)
    p.set_defaults(fn=cmd_status)

    a = ap.parse_args()
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
