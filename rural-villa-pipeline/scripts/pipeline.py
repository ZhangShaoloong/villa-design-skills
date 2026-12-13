#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""乡村别墅方案流水线：顺序编排状态机（纯 Python 标准库）。

起点固定 S1，依次 S1→S6。只负责顺序 / 交接 / 门控 / 回退：
  - 不改任何子 skill，不生成或改写 spec.json / facade.json / rebar.json
  - 契约文件由问答结果结构化写入后，用 contract 命令登记
  - 每阶段门全过、前置 done、契约哈希未变，才允许 run

退出码：0 正常 / 1 参数错误 / 2 前置未完成 / 3 门未过 / 4 契约问题 / 5 子脚本失败
        6 等待出图后人工确认（HOLD，非错误；S2 图纸已生成但未置 done）
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

SKILLS_LOCAL = Path(__file__).resolve().parents[2]
SKILLS_GLOBAL = Path.home() / ".workbuddy" / "skills"
_vi_override = os.environ.get("VILLA_SKILLS_ROOT")
SKILL_BASES = ([Path(_vi_override)] if _vi_override else [SKILLS_LOCAL, SKILLS_GLOBAL])
STATE_NAME = "pipeline-state.json"

STAGES = [
    {"id": "S1", "skill": "rural-yard-brainstorm", "title": "需求收敛（起点）",
     "gates": ["mode", "converge"], "needs": ["spec"], "allow_change": ["spec"],
     "commands": [], "outputs": ["brief.md"]},
    {"id": "S2", "skill": "rural-house-2d", "title": "二维方案与出图",
     "gates": ["interview", "shortlist", "layout_pre", "fail0"], "needs": ["spec"],
     "allow_change": ["spec"],
     # layout_post 不是 run 的前置门（那时还没图），由 finalize 单独校验
     "post_gates": ["layout_post"],
     "commands": [["rural-house-2d", "render.py", "--spec", "{spec}",
                   "--out", "{root}/out/2d"]],
     "outputs": ["out/2d/report.md", "out/2d/sheet.html"]},
    {"id": "S3", "skill": "rural-villa-exterior", "title": "庭院外观 4 图",
     "gates": ["exterior6"], "needs": ["spec", "facade"],
     "allow_change": ["facade"],
     "commands": [["rural-villa-exterior", "exterior_render.py",
                   "--spec", "{spec}", "--facade", "{facade}",
                   "--out", "{root}/out/exterior"]],
     "outputs": ["out/exterior/report.md", "out/exterior/sheet.html"]},
    {"id": "S4", "skill": "rural-villa-3d", "title": "带材质 3D 模型",
     "gates": ["3d5"], "needs": ["spec", "facade"], "allow_change": [],
     "commands": [["rural-villa-3d", "render3d.py",
                   "--spec", "{spec}", "--facade", "{facade}",
                   "--out", "{root}/out/3d"]],
     "outputs": ["out/3d/model.json", "out/3d/sheet.html"]},
    {"id": "S5", "skill": "rural-villa-render", "title": "写实渲染与换装",
     "gates": ["render5"], "needs": ["spec", "facade"],
     "allow_change": [],
     "commands": [["rural-villa-render", "render_photoreal.py",
                   "--spec", "{spec}", "--facade", "{facade}",
                   "--model", "{model}", "--out", "{root}/out/render"]],
     "outputs": ["out/render/studio.html", "out/render/facade-resolved.json"]},
    {"id": "S6", "skill": "rural-villa-rebar", "title": "方案级配筋图",
     "gates": ["rebar7_safety"], "needs": ["spec", "rebar"],
     "allow_change": ["rebar"],
     "commands": [["rural-villa-rebar", "rebar_calc.py",
                   "--spec", "{spec}", "--rebar", "{rebar}",
                   "--out", "{root}/out/rebar"],
                  ["rural-villa-rebar", "rebar_render.py",
                   "--spec", "{spec}", "--structure", "{structure}",
                   "--out", "{root}/out/rebar"]],
     "outputs": ["out/rebar/structure.json", "out/rebar/report.md",
                 "out/rebar/bars.csv"]},
]
IDS = [s["id"] for s in STAGES]
SMAP = {s["id"]: s for s in STAGES}
CONTRACT_KEYS = ["spec", "facade", "rebar"]


def now():
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


def sha8(path):
    try:
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()[:8]
    except OSError:
        return None


def state_path(root):
    return root / STATE_NAME


def load(root):
    p = state_path(root)
    if not p.is_file():
        raise SystemExit("未找到 %s；请先执行 init。" % p)
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def save(root, st):
    st["updated_at"] = now()
    with open(state_path(root), "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=2)


def required_gates(sid, st):
    g = list(SMAP[sid]["gates"])
    if sid == "S1" and st.get("mode") == "B" and "review" not in g:
        g.append("review")
    return g


def stage_ok(st, sid):
    return st["stages"][sid]["status"] == "done"


def precheck(root, st, sid):
    """返回 (code, msg)。0 表示可以执行本阶段。"""
    idx = IDS.index(sid)
    for prev in IDS[:idx]:
        if not stage_ok(st, prev):
            return 2, "前置阶段 %s 尚未 done（当前状态 %s）" % (
                prev, st["stages"][prev]["status"])
    missing = [g for g in required_gates(sid, st)
               if g not in st["stages"][sid].get("gates", {})]
    if missing:
        return 3, "确认门未过：%s" % "、".join(missing)
    allow = set(SMAP[sid]["allow_change"])
    for key in SMAP[sid]["needs"]:
        c = st["contracts"].get(key) or {}
        p = c.get("path")
        if not p or not os.path.isfile(p):
            return 4, "契约 %s 未登记或文件不存在；先跑 contract --set %s=<路径>" % (key, key)
        if key not in allow and c.get("sha8") and sha8(p) != c["sha8"]:
            return 4, ("契约 %s 内容已变（%s → %s）；请 rewind 到 %s 并重过确认门"
                       % (key, c["sha8"], sha8(p), sid))
    if sid == "S5":
        m = root / "out" / "3d" / "model.json"
        if not m.is_file():
            return 4, "缺少 S4 产物 %s" % m
    if sid == "S2":
        # 二次确认硬门 ①：即使绕过流水线手跑 render.py，脚本层也会再拦一次
        ok, msg = _lc_verify(root, st, "pre")
        if not ok:
            return 3, "出图前二次确认（票据层）未通过：%s" % msg
    return 0, ""


def finish_stage(root, st, sid):
    for key in SMAP[sid].get("allow_change", []):
        c = st["contracts"].get(key)
        if c and c.get("path") and os.path.isfile(c["path"]):
            c["sha8"] = sha8(c["path"])
    st["stages"][sid]["status"] = "done"
    st["stages"][sid]["finished_at"] = now()
    idx = IDS.index(sid)
    st["current_stage"] = IDS[idx + 1] if idx + 1 < len(IDS) else "COMPLETE"
    save(root, st)


def script_path(skill, name):
    for base in SKILL_BASES:
        p = base / skill / "scripts" / name
        if p.is_file():
            return str(p)
    return None


def _lc_verify(root, st, phase):
    """调用 rural-house-2d/scripts/layout_confirm.py 的 verify，返回 (ok, msg)。

    票据绑定 spec 的 SHA-256；spec 或图纸任何改动，已签确认自动失效。
    """
    p = script_path("rural-house-2d", "layout_confirm.py")
    if not p:
        return False, "缺少 rural-house-2d/scripts/layout_confirm.py"
    import importlib.util
    s = importlib.util.spec_from_file_location("villa_layout_confirm", p)
    mod = importlib.util.module_from_spec(s)
    s.loader.exec_module(mod)
    spec = (st["contracts"].get("spec") or {}).get("path")
    if not spec:
        return False, "spec 契约未登记"
    return mod.verify(spec, str(root / "out" / "2d"), phase)


def _invalidate_confirm(root):
    """rewind 到 S2 或更早时，把两道确认一并作废。"""
    p = root / "out" / "2d" / "layout-confirm.json"
    if not p.is_file():
        return
    try:
        t = json.loads(p.read_text(encoding="utf-8"))
        for ph in ("pre", "post"):
            t["phases"][ph] = {"status": "pending", "confirmed_at": None, "note": ""}
        t.setdefault("voided", []).append(
            {"at": now(), "reason": "rewind 到 S2，两道二次确认作废"})
        p.write_text(json.dumps(t, ensure_ascii=False, indent=2), encoding="utf-8")
        print("[rewind] 二维布局两道确认已作废，须重新 preview → 用户确认 → sign。")
    except Exception as e:
        print("[warn] 确认票据作废失败：%s" % e)


def render_cmd(tpl, root, st):
    c = st["contracts"]
    vals = {"root": str(root).replace("\\", "/")}
    for k in CONTRACT_KEYS:
        vals[k] = (c.get(k) or {}).get("path") or ""
    vals["model"] = str(root / "out" / "3d" / "model.json").replace("\\", "/")
    vals["structure"] = str(root / "out" / "rebar" / "structure.json").replace("\\", "/")
    out = [x.format(**vals) for x in tpl]
    exe = script_path(out[0], out[1])
    if not exe:
        raise SystemExit("缺少脚本：%s/scripts/%s" % (out[0], out[1]))
    return [exe] + out[2:]


def cmd_init(a):
    root = Path(a.project).resolve()
    root.mkdir(parents=True, exist_ok=True)
    p = state_path(root)
    if p.is_file() and not a.force:
        raise SystemExit("状态文件已存在：%s（要重建请加 --force）" % p)
    st = {"project_id": a.name or root.name, "created_at": now(),
          "current_stage": "S1", "mode": None,
          "contracts": {k: {"path": None, "sha8": None} for k in CONTRACT_KEYS},
          "stages": {s["id"]: {"status": "pending", "gates": {}} for s in STAGES},
          "assumptions": [], "decision_log": "decision-log.md"}
    if a.spec:
        q = str(Path(a.spec).resolve())
        if not os.path.isfile(q):
            raise SystemExit("指定的 spec 不存在：%s" % q)
        st["contracts"]["spec"] = {"path": q, "sha8": sha8(q)}
    save(root, st)
    print("[init] 项目 %s" % root)
    print("  project_id   : %s" % st["project_id"])
    print("  current_stage: S1（起点固定：rural-yard-brainstorm）")
    if a.spec:
        print("  spec         : %s (%s)" % (q, st["contracts"]["spec"]["sha8"]))
    print("  下一步：Skill(rural-yard-brainstorm) → gate → contract → advance")
    return 0


def cmd_status(a):
    root = Path(a.project).resolve()
    st = load(root)
    print("=" * 68)
    print("项目 %s   当前阶段 %s   模式 %s" %
          (st["project_id"], st["current_stage"], st.get("mode") or "未选"))
    print("=" * 68)
    for s in STAGES:
        sid = s["id"]
        rec = st["stages"][sid]
        gates = required_gates(sid, st)
        passed = [g for g in gates if g in rec.get("gates", {})]
        mark = {"done": "[done]", "pending": "[    ]", "stale": "[stale]"}[rec["status"]]
        print("%s %-3s %-11s %-24s 门 %d/%d" %
              (mark, sid, s["skill"].replace("rural-villa-", "").replace("rural-", ""),
               s["title"], len(passed), len(gates)))
        todo = [g for g in gates if g not in passed]
        if rec["status"] != "done" and todo:
            print("        待过门：%s" % "、".join(todo))
        if (sid == "S2" and rec["status"] != "done"
                and (root / "out" / "2d" / "layout-confirm.json").is_file()):
            ok, _ = _lc_verify(root, st, "post")
            print("        出图后确认(post)：%s" %
                  ("已签署，可 finalize" if ok else "待用户看图后签署"))
    print("-" * 68)
    for k in CONTRACT_KEYS:
        c = st["contracts"].get(k) or {}
        p, h = c.get("path"), c.get("sha8")
        cur = sha8(p) if p and os.path.isfile(p) else None
        flag = "OK" if p and h and cur == h else ("未登记" if not p else "已变化/未刷新")
        print("  %-7s %-9s %s" % (k, h or "-", flag))
    if st.get("assumptions"):
        print("-" * 68)
        for x in st["assumptions"]:
            print("  ! 假设值：%s" % x)
    nxt = st["current_stage"]
    if nxt in SMAP:
        print("=" * 68)
        print("下一步：Skill(%s) → 走完问答与确认门 → gate/contract → %s" %
              (SMAP[nxt]["skill"], "advance" if nxt == "S1" else "run --stage " + nxt))
    else:
        print("=" * 68 + "\n全流程已完成。")
    return 0


def cmd_gate(a):
    root = Path(a.project).resolve()
    st = load(root)
    sid = a.stage.upper()
    if sid not in SMAP:
        raise SystemExit("未知阶段 %s" % sid)
    # 二次确认门不能空登记：必须有用户确认后签署的有效票据
    if sid == "S2" and a.gate in ("layout_pre", "layout_post"):
        phase = "pre" if a.gate == "layout_pre" else "post"
        ok, msg = _lc_verify(root, st, phase)
        if not ok:
            print("[拒绝] %s 门需要有效的 %s 确认票据：%s" % (a.gate, phase, msg))
            print("       用户确认后先跑 layout_confirm.py sign --phase %s" % phase)
            return 3
    if a.gate == "mode":
        if a.value not in ("A", "B", "skip"):
            raise SystemExit("mode 门必须 --value A|B|skip")
        if sid != "S1":
            raise SystemExit("mode 门只属于 S1")
        st["mode"] = a.value
        st["stages"]["S1"]["gates"]["mode"] = a.value
    else:
        st["stages"][sid]["gates"][a.gate] = a.note or "已确认"
        st["stages"][sid]["gates"]["_time_" + a.gate] = now()
    save(root, st)
    print("[gate] %s / %s 已登记%s" % (sid, a.gate,
          "（mode=%s）" % a.value if a.gate == "mode" else ""))
    miss = [g for g in required_gates(sid, st)
            if g not in st["stages"][sid]["gates"]]
    print("  该阶段剩余门：%s" % ("、".join(miss) if miss else "无，全部通过"))
    return 0


def cmd_contract(a):
    root = Path(a.project).resolve()
    st = load(root)
    if "=" not in a.set:
        raise SystemExit("格式：--set spec=D:/.../spec.json")
    k, v = a.set.split("=", 1)
    if k not in CONTRACT_KEYS:
        raise SystemExit("契约名只能是 %s" % "/".join(CONTRACT_KEYS))
    p = str(Path(v).resolve())
    if not os.path.isfile(p):
        raise SystemExit("文件不存在：%s" % p)
    st["contracts"][k] = {"path": p, "sha8": sha8(p)}
    save(root, st)
    print("[contract] %s → %s (%s)" % (k, p, st["contracts"][k]["sha8"]))
    return 0


def cmd_advance(a):
    root = Path(a.project).resolve()
    st = load(root)
    sid = a.stage.upper()
    if sid != "S1":
        raise SystemExit("advance 只用于无出图命令的 S1；S2~S6 请用 run")
    code, msg = precheck(root, st, sid)
    if code:
        print("[拒绝] %s (exit %d)" % (msg, code))
        return code
    for rel in SMAP[sid]["outputs"]:
        if not (root / rel).is_file():
            print("  [warn] 建议产出 %s 未找到" % rel)
    finish_stage(root, st, sid)
    print("[advance] S1 done → current_stage = %s" % st["current_stage"])
    return 0


def cmd_run(a):
    root = Path(a.project).resolve()
    st = load(root)
    sid = a.stage.upper()
    if sid not in SMAP:
        raise SystemExit("未知阶段 %s" % sid)
    if sid == "S1":
        raise SystemExit("S1 用 advance；S2~S6 才用 run")
    code, msg = precheck(root, st, sid)
    if code:
        print("[拒绝] %s (exit %d)" % (msg, code))
        return code
    cmds = [render_cmd(t, root, st) for t in SMAP[sid]["commands"]]
    print("=" * 68)
    print("[run] %s · %s" % (sid, SMAP[sid]["title"]))
    for c in cmds:
        print("  $ %s" % " ".join(os.path.basename(c[0]) if i == 0 else x
                                  for i, x in enumerate(c)))
    if a.dry_run:
        print("[dry-run] 未执行。")
        return 0
    for c in cmds:
        py = os.environ.get("VILLA_PYTHON") or sys.executable
        r = subprocess.run([py] + c, cwd=str(root),
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True, encoding="utf-8", errors="replace")
        tail = (r.stdout or "").strip().splitlines()[-6:]
        for line in tail:
            print("    " + line)
        if r.returncode != 0:
            print("[FAIL] 子脚本退出码 %d，阶段 %s 保持未完成。" %
                  (r.returncode, sid))
            return 5
    miss = [rel for rel in SMAP[sid]["outputs"] if not (root / rel).is_file()]
    if miss:
        print("[warn] 以下预期产物未找到：%s" % "、".join(miss))
    if sid == "S2":
        # 二次确认硬门 ②：图纸刚生成/重生成，post 票据必然是 pending，S2 不许直接 done
        ok, msg = _lc_verify(root, st, "post")
        if not ok:
            print("=" * 68)
            print("[HOLD] S2 图纸已生成，等待第 2 道确认（出图后确认）。")
            print("  票据状态：%s" % msg)
            print("  把 out/2d 的图纸给用户看 → 用户确认定稿后依次执行：")
            print("    layout_confirm.py sign --spec <spec> --out <out/2d> --phase post")
            print("    pipeline.py gate --project <P> --stage S2 --gate layout_post")
            print("    pipeline.py finalize --project <P> --stage S2")
            print("  S2 保持未完成，不会进入 S3。（exit 6 = 等待人工确认，非错误）")
            return 6
    finish_stage(root, st, sid)
    print("[OK] %s done → current_stage = %s" % (sid, st["current_stage"]))
    return 0


def cmd_finalize(a):
    """S2 出图后确认收尾：校验两道门 + 两道票据，通过才置 done。"""
    root = Path(a.project).resolve()
    st = load(root)
    sid = a.stage.upper()
    if sid != "S2":
        raise SystemExit("finalize 只用于 S2（出图后确认收尾）；其它阶段用 run")
    code, msg = precheck(root, st, sid)
    if code:
        print("[拒绝] %s (exit %d)" % (msg, code))
        return code
    rec = st["stages"][sid]
    miss_gate = [g for g in SMAP[sid].get("post_gates", [])
                 if g not in rec.get("gates", {})]
    if miss_gate:
        print("[拒绝] 缺确认门：%s" % "、".join(miss_gate))
        return 3
    ok, msg = _lc_verify(root, st, "post")
    if not ok:
        print("[拒绝] 出图后确认票据无效：%s" % msg)
        return 3
    miss = [rel for rel in SMAP[sid]["outputs"] if not (root / rel).is_file()]
    if miss:
        print("[warn] 以下预期产物未找到：%s" % "、".join(miss))
    finish_stage(root, st, sid)
    print("[OK] 两道二次确认齐备 → %s done → current_stage = %s" %
          (sid, st["current_stage"]))
    return 0


def cmd_rewind(a):
    root = Path(a.project).resolve()
    st = load(root)
    sid = a.stage.upper()
    if sid not in SMAP:
        raise SystemExit("未知阶段 %s" % sid)
    idx = IDS.index(sid)
    for s in IDS[idx:]:
        st["stages"][s]["status"] = "stale"
        st["stages"][s]["gates"] = {}
        st["stages"][s].pop("finished_at", None)
    st["current_stage"] = sid
    save(root, st)
    if idx <= IDS.index("S2"):
        _invalidate_confirm(root)
    print("[rewind] %s 及之后共 %d 个阶段置 stale，确认门已清空。" %
          (sid, len(IDS) - idx))
    print("  请从 Skill(%s) 重新走问答与确认门。" % SMAP[sid]["skill"])
    return 0


def cmd_verify(a):
    root = Path(a.project).resolve()
    st = load(root)
    print("=" * 68)
    print("[verify] %s" % st["project_id"])
    bad = 0
    for s in STAGES:
        sid = s["id"]
        rec = st["stages"][sid]
        if rec["status"] != "done":
            print("  %s  %-8s %s" % (sid, rec["status"], s["title"]))
            continue
        miss = [rel for rel in s["outputs"] if not (root / rel).is_file()]
        gates = [g for g in required_gates(sid, st)
                 if g not in rec.get("gates", {})]
        gates += [g for g in s.get("post_gates", [])
                  if g not in rec.get("gates", {})]
        ok = not miss and not gates
        if not ok:
            bad += 1
        print("  %s  done     %-22s %s" %
              (sid, s["title"], "OK" if ok else "注意"))
        if miss:
            print("       缺产物：%s" % "、".join(miss))
        if gates:
            print("       缺门：%s" % "、".join(gates))
        if sid == "S2":
            for ph in ("pre", "post"):
                ok, msg = _lc_verify(root, st, ph)
                if not ok:
                    print("       ! %s 确认票据失效：%s" % (ph, msg))
                    bad += 1
    for k in CONTRACT_KEYS:
        c = st["contracts"].get(k) or {}
        p, h = c.get("path"), c.get("sha8")
        if not p:
            continue
        cur = sha8(p)
        if h and cur != h:
            print("  ! 契约 %s 哈希变化 %s → %s，下游可能已过期" % (k, h, cur))
            bad += 1
    print("=" * 68)
    print("结论：%s（%d 项需处理）" % ("全部通过" if bad == 0 else "有事项待复核", bad))
    return 0 if bad == 0 else 4


def main():
    ap = argparse.ArgumentParser(description="乡村别墅方案流水线顺序编排状态机")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("init", help="新建项目，起点固定 S1")
    p.add_argument("--project", required=True)
    p.add_argument("--name")
    p.add_argument("--spec", help="已有 spec.json 时直接登记")
    p.add_argument("--force", action="store_true")
    p.set_defaults(fn=cmd_init)

    for name, h in [("status", "查看当前阶段与门"), ("verify", "全链体检")]:
        p = sub.add_parser(name, help=h)
        p.add_argument("--project", required=True)
        p.set_defaults(fn=cmd_status if name == "status" else cmd_verify)

    p = sub.add_parser("gate", help="登记人工确认门")
    p.add_argument("--project", required=True)
    p.add_argument("--stage", required=True)
    p.add_argument("--gate", required=True)
    p.add_argument("--value", help="mode 门专用：A|B|skip")
    p.add_argument("--note", default="")
    p.set_defaults(fn=cmd_gate)

    p = sub.add_parser("contract", help="登记契约文件")
    p.add_argument("--project", required=True)
    p.add_argument("--set", required=True, dest="set")
    p.set_defaults(fn=cmd_contract)

    for name, fn in [("advance", cmd_advance), ("run", cmd_run),
                     ("rewind", cmd_rewind), ("finalize", cmd_finalize)]:
        p = sub.add_parser(name, help=fn.__doc__ or name)
        p.add_argument("--project", required=True)
        p.add_argument("--stage", required=True)
        if name == "run":
            p.add_argument("--dry-run", action="store_true")
        p.set_defaults(fn=fn)

    a = ap.parse_args()
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
