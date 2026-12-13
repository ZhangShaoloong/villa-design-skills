#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""空间句法 / JPG 动线指标（方案级诊断，纯标准库，只读 spec）。

方法依据：Dawes, M. J., Ostwald, M. J., & Lee, J. H. (2021),
"Examining control, centrality and flexibility in Palladio's villa plans
using space syntax measurements", Frontiers of Architectural Research 10(3):467-482.
DOI 10.1016/j.foar.2021.02.002

口径（v0.2，见 rural-house-2d/references/villa-thinking.md）：
- 功能空间 = 节点，门 = 边（justified plan graph, JPG）；锚点换任何空间不改变数学结果
- **门连接图复用出图器 render._door_graph()**，本模块不再自己解析门坐标，避免两张图打架
- **外部 carrier 不纳入**：农房一层常有 4~5 个直通室外的门，压成单一外部节点会凭空
  造出 N-1 条"院→房→院"假环路（论文里帕拉第奥别墅只有 1~2 个外门，不受影响）
- C   Connectivity：节点度数
- CV  Control Value：SUM(1/C(neighbor))，衡量谁卡着别人的可达性（Klarqvist 1993）
- MD  Mean Depth：到同一连通分量内所有其他节点的平均拓扑步数
- RA  Relative Asymmetry = 2(MD-1)/(k-2)，k 为该节点所在连通分量大小
- i   Integration = 1/RA（跨平面不可比，仅同层排序用）
- iRRA = 1/RRA，RRA = RA/D_k，D_k 为 diamond 标准化常数；用于跨平面排序
- cycle rank = E - V + 连通分量数（独立室内回路数）
- 叶节点 = degree 1 的悬挂空间（论文所称 "appended spaces"）

**H / H*（Difference Factor）不计算**：论文未给出完整算式，按通用 Shannon 熵复算
得到 H*=3~5（论文样本 0.46~0.85），口径未对齐。也不拿 0.7 阈值下任何结论。

三条帕拉第奥检验里，本工具只判「控制」与「中心性」，「灵活性」标注为不判。
"""
import argparse
import json
import math
import os
from collections import deque

PAPER = ("Dawes, Ostwald & Lee (2021), *Frontiers of Architectural Research* "
         "10(3):467-482, DOI 10.1016/j.foar.2021.02.002")

HALL_TYPES = ("hall", "living")
CORRIDOR_TYPES = ("corridor", "thresh", "entry")
STAIR_TYPES = ("stair",)

# 可选告警的双条件阈值（见 references/villa-thinking.md）
CV_RANK_LIMIT = 3
CV_CORRIDOR_MIN = 2.5


def _renderer_graph(floor):
    """优先复用出图器的门连接图；失败时返回 None。"""
    try:
        from render import _door_graph
    except Exception:
        return None, 0
    try:
        adj, ext, _warns = _door_graph(floor)
        n = len(floor.get("rooms", []))
        return [set(adj.get(i, ())) for i in range(n)], len(ext)
    except Exception:
        return None, 0


def _legacy_graph(floor):
    """降级解析器：renderer 不可导入时使用（精确坐标匹配，无容差）。"""
    rooms = floor.get("rooms", [])
    n = len(rooms)
    adj = [set() for _ in range(n)]
    bad = []
    for d in floor.get("doors", []):
        x, y, dr = d["x"], d["y"], d["dir"]
        cand = []
        for i, r in enumerate(rooms):
            x0, y0 = r["x"], r["y"]
            x1, y1 = x0 + r["w"], y0 + r["d"]
            if dr == "v":
                if (abs(x - x0) < 1 or abs(x - x1) < 1) and y0 <= y <= y1:
                    cand.append(i)
            else:
                if (abs(y - y0) < 1 or abs(y - y1) < 1) and x0 <= x <= x1:
                    cand.append(i)
        cand = sorted(set(cand))
        if len(cand) >= 2:
            adj[cand[0]].add(cand[1])
            adj[cand[1]].add(cand[0])
        elif d.get("kind") != "main":
            bad.append((d.get("kind"), x, y, len(cand)))
        if len(cand) > 2:
            bad.append(("多房间共墙", x, y, len(cand)))
    return adj, bad


def door_graph(floor, adj=None):
    """返回 (rooms, adj_list, bad, ext_count)。

    adj：render._door_graph() 的 dict 形式（房间索引 → 邻居索引集合）。
    传入时直接使用；不传时自动复用出图器，再降级到本地解析。
    """
    rooms = floor.get("rooms", [])
    n = len(rooms)
    if adj is not None:
        g = [set(adj.get(i, ())) for i in range(n)]
        return rooms, g, [], None
    g, ext_count = _renderer_graph(floor)
    if g is not None:
        return rooms, g, [], ext_count
    g, bad = _legacy_graph(floor)
    return rooms, g, bad, None


def _diamond(k):
    """Hillier & Hanson 的 D_k（diamond 图相对不对称度）。"""
    if k < 4:
        return 0.0
    return 2 * (k * (math.log2((k + 2) / 3.0) - 1) + 1) / ((k - 1) * (k - 2))


def analyze(floor, adj=None):
    """计算单层的 JPG 指标。adj 可由出图器直接传入，保证图一致。"""
    rooms, g, bad, ext_count = door_graph(floor, adj)
    n = len(rooms)
    names = [r.get("name", "?") for r in rooms]
    types = [r.get("type", "?") for r in rooms]

    C = [len(g[i]) for i in range(n)]
    CV = [sum(1.0 / C[j] for j in g[i] if C[j]) for i in range(n)]

    # 全对最短路径；同时求连通分量数
    dist = []
    for s in range(n):
        dd = [-1] * n
        dd[s] = 0
        q = deque([s])
        while q:
            u = q.popleft()
            for v in g[u]:
                if dd[v] < 0:
                    dd[v] = dd[u] + 1
                    q.append(v)
        dist.append(dd)

    comp, seen = 0, set()
    for s in range(n):
        if s in seen:
            continue
        comp += 1
        stack = [s]
        seen.add(s)
        while stack:
            u = stack.pop()
            for v in g[u]:
                if v not in seen:
                    seen.add(v)
                    stack.append(v)

    MD, I, IRRA = [], [], []
    for s in range(n):
        reach = [d for j, d in enumerate(dist[s]) if j != s and d >= 0]
        k = len(reach) + 1
        md = sum(reach) / (k - 1) if k > 1 else 0.0
        ra = 2 * (md - 1) / (k - 2) if k > 2 else 0.0
        dk = _diamond(k)
        rra = ra / dk if dk > 0 else 0.0
        MD.append(md)
        I.append(1.0 / ra if ra > 0 else 0.0)
        IRRA.append(1.0 / rra if rra > 0 else 0.0)

    E = sum(len(a) for a in g) // 2
    cycles = E - n + comp

    # 用 type 而不是房间中文名定位，避免"走道/走廊/过厅"命名不一致时静默取错
    halls = [i for i in range(n) if types[i] in HALL_TYPES]
    corrs = [i for i in range(n) if types[i] in CORRIDOR_TYPES]
    stairs = [i for i in range(n) if types[i] in STAIR_TYPES]
    entry = next((i for i in range(n) if types[i] == "entry"), 0)

    hall_cv = max((CV[i] for i in halls), default=0.0)
    hall_i = max((IRRA[i] for i in halls), default=0.0)
    hall_rank = 1 + sum(1 for v in CV if v > hall_cv + 1e-9) if halls else None
    hall_i_rank = 1 + sum(1 for v in IRRA if v > hall_i + 1e-9) if halls else None
    corr_cv = max((CV[i] for i in corrs), default=0.0)
    corr_idx = max(corrs, key=lambda i: CV[i]) if corrs else None
    hall_idx = max(halls, key=lambda i: CV[i]) if halls else None

    bottleneck = bool(halls and corr_idx is not None
                      and hall_rank is not None and hall_rank > CV_RANK_LIMIT
                      and corr_cv >= CV_CORRIDOR_MIN)

    return dict(names=names, types=types, C=C, CV=CV, MD=MD, I=I, IRRA=IRRA,
                dist=dist, E=E, V=n, cycles=cycles,
                leaves=sum(1 for c in C if c == 1),
                halls=halls, corrs=corrs, stairs=stairs, entry=entry,
                hall_idx=hall_idx, hall_cv=hall_cv, hall_rank=hall_rank,
                hall_i_rank=hall_i_rank, corr_idx=corr_idx, corr_cv=corr_cv,
                bottleneck=bottleneck, bad=bad, ext_count=ext_count)


def section(m, tag):
    """单层指标表（CLI 与自动报告共用）。"""
    out = [f"### {tag}", "",
           "| 指标 | 值 |", "|---|---|",
           f"| 空间数 V / 门连接 E | {m['V']} / {m['E']} |",
           f"| 独立室内环路 cycle rank | {m['cycles']} |",
           f"| 悬挂叶节点 | {m['leaves']} |"]
    if m["ext_count"] is not None and m["ext_count"] >= 3:
        out.append(f"| 直通室外门 | {m['ext_count']}（多外门，故外部不建节点） |")
    if m["hall_idx"] is not None:
        i = m["hall_idx"]
        out.append(f"| 主厅 {m['names'][i]} C / CV / iRRA | "
                   f"{m['C'][i]} / {m['CV'][i]:.2f} / {m['IRRA'][i]:.2f}"
                   f"（CV 全场第 {m['hall_rank']}，iRRA 全场第 {m['hall_i_rank']}） |")
    if m["corr_idx"] is not None:
        i = m["corr_idx"]
        out.append(f"| 最高控制值交通空间 {m['names'][i]} | "
                   f"C={m['C'][i]} / CV={m['CV'][i]:.2f} |")
    for i in m["stairs"][:2]:
        rank = 1 + sum(1 for v in m["CV"] if v > m["CV"][i])
        out.append(f"| 楼梯间 {m['names'][i]} | C={m['C'][i]} / CV={m['CV'][i]:.2f}"
                   f"（全场第 {rank}） |")

    out += ["", "#### 帕拉第奥三检验（本层）", "",
            "| 检验 | 结论 | 说明 |", "|---|---|---|"]
    if m["hall_idx"] is None:
        out.append("| 控制 / 中心性 | 不判 | 本层无 hall/living 类型空间 |")
    else:
        ctrl = "符合" if m["hall_rank"] == 1 else "不符合"
        cent = "符合" if m["hall_i_rank"] == 1 else "不符合"
        out.append(f"| 控制 H1 | {ctrl} | 论文 8/10 别墅主厅 C/CV 居首；本层主厅 CV 第 {m['hall_rank']} |")
        out.append(f"| 中心性 H2 | {cent} | 论文 9/10 主厅整合度居首；本层主厅 iRRA 第 {m['hall_i_rank']} |")
    out.append("| 灵活性 H3 | **不判** | H/H* 口径未对齐，不计算、不套 0.7 阈值 |")
    if m["bottleneck"]:
        out += ["", f"> ⚠ **单点瓶颈**：主厅 CV 排名跌出前 {CV_RANK_LIMIT}，"
                f"而「{m['names'][m['corr_idx']]}」CV={m['corr_cv']:.2f} ≥ {CV_CORRIDOR_MIN}。"
                "全宅动线被交通空间捏着，主厅不承担控制作用。"]
    out += ["", "| 房间 | 类型 | C | CV | i | iRRA | 距门厅跳数 |",
            "|---|---|---:|---:|---:|---:|---:|"]
    root = m["entry"]
    for k in sorted(range(m["V"]), key=lambda i: -m["CV"][i]):
        d = m["dist"][root][k]
        out.append(f"| {m['names'][k]} | {m['types'][k]} | {m['C'][k]} | {m['CV'][k]:.2f} | "
                   f"{m['I'][k]:.2f} | {m['IRRA'][k]:.2f} | {d if d >= 0 else '不可达'} |")
    if m["bad"]:
        out += ["", f"> 门位异常：{m['bad']}"]
    out.append("")
    return out


def syntax_findings(spec):
    """可选告警：仅当 spec 里显式写了 "syntax": {"warn": true} 才启用。

    默认关闭 → check() 的 findings 完全不变 → layout-summary.md 哈希不变
    → 已签的二次确认票据不作废（见 SKILL.md S6.0）。
    """
    cfg = spec.get("syntax") or {}
    if not isinstance(cfg, dict) or not cfg.get("warn"):
        return []
    site = spec.get("site") or {}
    villa = bool(site.get("annex")) or bool(spec.get("villa"))
    if not villa:
        return []
    floors = spec.get("floors") or []
    if not floors:
        return []
    f1 = next((f for f in floors if f.get("level") == 1), floors[0])
    adj = None
    try:
        g, _ext = _renderer_graph(f1)
        if g is not None:
            adj = {i: set(v) for i, v in enumerate(g)}
    except Exception:
        adj = None
    m = analyze(f1, adj)
    if not m["halls"]:
        return []
    if m["bottleneck"]:
        return [("WARN", "动线核心虚化 / 单点瓶颈",
                 f"主厅{m['names'][m['hall_idx']]} CV={m['hall_cv']:.2f}（全场第{m['hall_rank']}），"
                 f"{m['names'][m['corr_idx']]} CV={m['corr_cv']:.2f}；"
                 "卧室路径可能全靠一条走廊，宜让厅堂直接连通主要分区")]
    return [("PASS", "空间句法控制值",
            f"主厅{m['names'][m['hall_idx']]} CV={m['hall_cv']:.2f} "
            f"（全场第{m['hall_rank']}），室内环路 {m['cycles']} 条")]


def render_syntax_md(spec, floors_list=None):
    """生成完整报告文本；floors_list 可传对比基线。"""
    floors = spec.get("floors") or []
    lines = ["# 空间句法动线指标（JPG）", "",
             f"> 方法依据：{PAPER}。房间=节点、门=边；图与出图器 `_door_graph()` 同源。",
             "> **外部 carrier 不纳入**，只统计室内环路：农房一层常有多个外门，"
             "压成单一外部节点会凭空造出 N−1 条假环。",
             "> `i = 1/RA`（同层排序用）；`iRRA = 1/RRA`（D_k 标准化，可跨平面排序）。"
             "H/H* 口径未对齐，本报告不计算、也不用 0.7 阈值下结论。", ""]
    if floors_list:
        lines += ["## 修正前（对比基线）", ""]
        for f in floors_list:
            lines += section(analyze(f), f"F{f.get('level', '?')}")
    lines += ["## 当前方案", ""]
    for f in floors:
        lines += section(analyze(f), f"F{f.get('level', '?')}")
    lines += ["## 判读", "",
              "1. **控制值 CV**：谁捏着别人的门。主厅（堂屋/客厅）CV 居首 = 核心明确；"
              "走廊/过厅 CV 居首 = 单点瓶颈、动线成树。论文 8/10 别墅符合前者。",
              "2. **楼梯**：论文称楼梯是「过渡空间，不是社会空间」。C 宜小、CV 应接近 0；"
              "CV 进全场前三，说明它在替别的房间把门（对应论文「楼梯甩到边缘、只能经 loggia 进入」策略）。",
              "3. **环路与叶节点**：cycle rank = 0 是纯树、路径唯一；"
              "叶节点越多、线性分支越长，平面越难承受功能置换与多人同时使用。",
              "4. **不判的项**：灵活性（H/H*）与任何 0.70 阈值；跨楼层数值不直接比较"
              "（`_door_graph` 逐层建图，层间楼梯不连成图）。", ""]
    return "\n".join(lines)


def write_syntax(spec, out_path):
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(render_syntax_md(spec))
    return out_path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec", required=True)
    ap.add_argument("--compare", help="修正前 spec，仅用于生成对比基线")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    now = json.load(open(a.spec, encoding="utf-8"))
    old = json.load(open(a.compare, encoding="utf-8")) if a.compare else None
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    text = render_syntax_md(now, old.get("floors") if old else None)
    with open(a.out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    print("written", a.out)
    for f in now["floors"]:
        m = analyze(f)
        print("F%s V=%d E=%d cycles=%d leaves=%d hall_CV_rank=%s" %
              (f.get("level", "?"), m["V"], m["E"], m["cycles"],
               m["leaves"], m["hall_rank"]))


if __name__ == "__main__":
    main()
