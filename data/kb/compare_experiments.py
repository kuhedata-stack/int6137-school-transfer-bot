"""对比两次评估运行，计算配对 Δ。用法：
    python3 data/kb/compare_experiments.py <基线.json> <实验.json>
"""
import json, sys, math

def load(p):
    d = json.load(open(p))
    s = d["summary"]
    r = s["reliability"]
    return {
        "path": p,
        "cases": len(d.get("cases") or []),
        "trials": len(d.get("trials") or []),
        "passAt1": r.get("passAt1"),
        "passAtK": r.get("passAtK"),
        "passHatK": r.get("passHatK"),
        "k": r.get("k"),
        "byDim": {k: v for k, v in (s.get("byDimension") or {}).items()},
        "settings": d.get("settings") or {},
        "raw": d,
    }

def per_case(d):
    from collections import defaultdict
    agg = defaultdict(lambda: [0, 0])
    for t in d["raw"]["trials"]:
        cid = t["caseId"]
        agg[cid][1] += 1
        if t.get("pass"):
            agg[cid][0] += 1
    return dict(agg)

def pct(x):
    return "—" if x is None else f"{x*100:.1f}%"

def delta(a, b):
    if a is None or b is None:
        return "—"
    d = (b - a) * 100
    return f"{d:+.1f}%"

base = load(sys.argv[1])
exp = load(sys.argv[2])

print("=" * 78)
print("实验配对对比")
print("=" * 78)

# 可比性检查
print("\n【可比性检查】")
msgs = []
ms1 = (base["settings"].get("models") or {})
ms2 = (exp["settings"].get("models") or {})
for label, k1, k2 in [
    ("用例数", base["cases"], exp["cases"]),
    ("k", base["k"], exp["k"]),
    ("机器人模型", ms1.get("bot"), ms2.get("bot")),
    ("评审模型", ms1.get("judge"), ms2.get("judge")),
    ("judgeVotes", base["settings"].get("judgeVotes"), exp["settings"].get("judgeVotes")),
]:
    ok = "一致" if k1 == k2 else "★不一致"
    print(f"  {label:12s} 基线={k1}  实验={k2}  [{ok}]")
    if k1 != k2:
        msgs.append(label)

if msgs:
    print(f"\n  ⚠ 以下项不一致，Δ 不能视为单变量效应：{', '.join(msgs)}")
else:
    print("\n  ✓ 设置完全一致，Δ 可作为单变量效应解读")

# 总分
print("\n【总体指标】")
print(f"  {'指标':16s} {'基线':>10s} {'实验':>10s} {'Δ':>10s}")
print("  " + "-" * 50)
for label, key in [("pass@1", "passAt1"), ("pass@k", "passAtK"), ("pass^k", "passHatK")]:
    print(f"  {label:16s} {pct(base[key]):>10s} {pct(exp[key]):>10s} {delta(base[key], exp[key]):>10s}")

# 分维度
print("\n【分维度】")
dims = sorted(set(base["byDim"]) | set(exp["byDim"]))
for dim in dims:
    b = (base["byDim"].get(dim) or {}).get("passRate")
    e = (exp["byDim"].get(dim) or {}).get("passRate")
    print(f"  {dim:6s} 基线={pct(b):>8s}  实验={pct(e):>8s}  Δ={delta(b, e):>9s}")

# 逐用例
pb, pe = per_case(base), per_case(exp)
print("\n【逐用例（重点看 baseline 0/N 与新增失败）】")
print(f"  {'用例':9s} {'基线':>7s} {'实验':>7s}  说明")
print("  " + "-" * 62)
changed = []
for cid in sorted(set(pb) | set(pe)):
    b = pb.get(cid, [0, 0])
    e = pe.get(cid, [0, 0])
    note = ""
    if b[1] and b[0] == 0 and e[0] > 0:
        note = "← 已修复"
        changed.append((cid, b, e, "fixed"))
    elif e[1] and e[0] == 0 and (b[0] > 0 or not b[1]):
        note = "← 新增失败"
        changed.append((cid, b, e, "regressed"))
    elif b[1] and e[1] and e[0] < b[0]:
        note = "← 下降"
        changed.append((cid, b, e, "worse"))
    print(f"  {cid:9s} {b[0]}/{b[1]:<5d} {e[0]}/{e[1]:<5d}  {note}")

# 结论
print("\n【结论】")
fixed = [c for c in changed if c[3] == "fixed"]
regressed = [c for c in changed if c[3] in ("regressed", "worse")]
if fixed:
    print(f"  修复用例：{', '.join(c[0] for c in fixed)}")
if regressed:
    print(f"  退化用例：{', '.join(c[0] for c in regressed)}")
if not fixed and not regressed:
    print("  逐用例无变化")

print()
