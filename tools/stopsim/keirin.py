import sys, json, gzip, itertools
import pandas as pd, numpy as np
sys.path.insert(0, "/home/claude/stopsim"); from sim import run, show

rc = pd.read_csv("/home/claude/nkl/wt_races.csv", dtype={"race_id": str, "date": str}, usecols=["race_id", "date", "close_at", "entries"])
CL = dict(zip(rc.race_id, zip(rc.date, rc.close_at, rc.entries)))
t = pd.read_parquet("/home/claude/data_k/k_winfix2_T.parquet", columns=["race_id", "car", "p", "p3"])
AI = {}
for rid, g in t.groupby("race_id"):
    g = g.sort_values("p", ascending=False); AI[rid] = (list(g.car.astype(int)), list(g.sort_values("p3", ascending=False).car.astype(int)))

races = []
for l in gzip.open("/home/claude/nkl/wt_odds.jsonl.gz", "rt"):
    d = json.loads(l)
    if not d.get("final") or d["race_id"] not in CL or not d.get("payoff"): continue
    day, ca, n = CL[d["race_id"]]
    races.append((d["race_id"], day, ca, n, d["odds"], d["payoff"]))
print("races", len(races), min(r[1] for r in races), max(r[1] for r in races), flush=True)

def key(bt, c):
    c = list(c)
    if bt in ("2車複", "ワイド", "3連複"): c = sorted(c)
    return ".".join(map(str, c))

def top(od, bt, k=1):
    L = sorted(od.get(bt) or [], key=lambda x: x[1])
    return L[:k]

def bets(fn, ai=False):
    rows = []
    for rid, day, ca, n, od, pay in races:
        if ai and rid not in AI: continue
        for bt, c in fn(od, n, AI.get(rid)) or []:
            rows.append((day, ca, 100, float((pay.get(bt) or {}).get(c if isinstance(c, str) else key(bt, c), 0))))
    return pd.DataFrame(rows, columns=["day", "key", "stake", "ret"])

def band(bt, lo, hi):
    return lambda od, n, a: [(bt, x[0]) for x in od.get(bt) or [] if lo <= x[1] < hi]

R = {
 "2車複 1番人気": lambda od, n, a: [("2車複", x[0]) for x in top(od, "2車複")],
 "2車単 1番人気": lambda od, n, a: [("2車単", x[0]) for x in top(od, "2車単")],
 "ワイド 1番人気": lambda od, n, a: [("ワイド", x[0]) for x in top(od, "ワイド")],
 "ワイド 2〜4番人気(3点)": lambda od, n, a: [("ワイド", x[0]) for x in top(od, "ワイド", 4)[1:]],
 "3連複 1番人気": lambda od, n, a: [("3連複", x[0]) for x in top(od, "3連複")],
 "3連複 1〜5番人気(5点)": lambda od, n, a: [("3連複", x[0]) for x in top(od, "3連複", 5)],
 "3連単 1番人気": lambda od, n, a: [("3連単", x[0]) for x in top(od, "3連単")],
 "3連単 1〜5番人気(5点)": lambda od, n, a: [("3連単", x[0]) for x in top(od, "3連単", 5)],
 "3連単 1〜10番人気(10点)": lambda od, n, a: [("3連単", x[0]) for x in top(od, "3連単", 10)],
 "2車単 10〜20倍の全部": band("2車単", 10, 20),
 "ワイド 5〜10倍の全部": band("ワイド", 5, 10),
 "3連複 10〜30倍の全部": band("3連複", 10, 30),
 "3連単 30〜100倍の全部": band("3連単", 30, 100),
 "3連単 1番人気が10倍未満のときだけ1番人気": lambda od, n, a: [("3連単", x[0]) for x in top(od, "3連単") if x[1] < 10],
 "2車複 1番人気が3倍以上のとき2〜3番人気": lambda od, n, a: [("2車複", x[0]) for x in top(od, "2車複", 3)[1:]] if top(od, "2車複") and top(od, "2車複")[0][1] >= 3 else [],
}
AIR = {
 "[AI] 2車単 AI本命→AI2位": lambda od, n, a: [("2車単", (a[0][0], a[0][1]))],
 "[AI] 2車複 AI本命-AI2位": lambda od, n, a: [("2車複", (a[0][0], a[0][1]))],
 "[AI] ワイド AI3着内1位-2位": lambda od, n, a: [("ワイド", (a[1][0], a[1][1]))],
 "[AI] 3連複 AI3着内上位3人": lambda od, n, a: [("3連複", a[1][:3])],
 "[AI] 3連単 AI本命→2位→3位": lambda od, n, a: [("3連単", a[0][:3])],
 "[AI] 3連単 AI本命1着固定-2,3,4位(6点)": lambda od, n, a: [("3連単", (a[0][0], x, y)) for x, y in itertools.permutations(a[0][1:4], 2)],
 "[AI] 3連複 AI本命軸-2〜5位(6点)": lambda od, n, a: [("3連複", (a[0][0], x, y)) for x, y in itertools.combinations(a[0][1:5], 2)],
}
for k, fn in R.items(): show(k, run(bets(fn)))
print("--- AI(2026/1〜11/13、学習に使っていない期間)")
for k, fn in AIR.items(): show(k, run(bets(fn, ai=True)))
