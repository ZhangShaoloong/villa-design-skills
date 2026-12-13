# 修改清单 · 示例：10m×11m 两层农房

**没有 FAIL 项**，可以交付；下面是需要向用户说明的 WARN。

## WARN 4 项（逐条向用户说明，接受与否写入 decision-log）

- 1F 楼梯未声明双跑几何 — 层高 3400，直跑需进深 ≥5050；两层以上强烈建议 shape:'u' 双跑楼梯
  - 可选修法：按 references/spec-schema.md 的踏步几何改尺寸，两层以上声明 shape:'u'
- 2F 楼梯未声明双跑几何 — 层高 3300，直跑需进深 ≥4800；两层以上强烈建议 shape:'u' 双跑楼梯
  - 可选修法：按 references/spec-schema.md 的踏步几何改尺寸，两层以上声明 shape:'u'
- 1F 洗衣与晾晒不在同层 — 晾晒位于 [2] 层，湿衣须跨层转运；可在洗衣间旁设晾杆或改分配
  - 可选修法：见 references/circulation.md 第九、十节
- 未布置院落 — 只给了住宅轮廓，前院/后院/化粪池/柴垛无位置
  - 可选修法：见 references/circulation.md 第九、十节

> 改完重跑同一条命令；`report.md` 出现 FAIL=0 且退出码为 0 才算完成。