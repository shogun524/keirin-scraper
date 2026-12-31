import sys, json, gzip, itertools
import numpy as np, pandas as pd
sys.path.insert(0, "/home/claude/stopsim"); from grid import select

rc = pd.read_csv("/home/claude/nkl/wt_races.csv", dtype={"race_id": str, "date": str}, usecols=["race_id", "date", "close_at"])
CL = dict(zip(rc.race_id, zip(rc.date, rc.close_at)))
t = pd.read_parquet("/home/claude/data_k/k_winfix2_T.parquet", columns=["race_id", "car", "p", "p3", "mk"])
AI = {rid: g for rid, g in t.groupby("race_id")}
rows = {k: [] for k in ("2車単", "2車複", "ワイド", "3連複", "3連単")}

def harv(p):
    n = len(p); P = {}
    for i, j, k in itertools.permutations(range(n), 3):
        a = p[i]; b = p[j] / (1 - a); c = p[k] / (1 - a - p[j])
        P[(i, j, k)] = a * b * c
    return P

for l in gzip.open("/home/claude/nkl/wt_odds.jsonl.gz", "rt"):
    d = json.loads(l); rid = d["race_id"]
    if rid not in AI or rid not in CL or not d.get("final") or not d.get("payoff"): continue
    day, key = CL[rid]; g = AI[rid]
    cars = g.car.astype(int).tolist()
    for src in ("ai", "mix"):
        p = g.p.values if src == "ai" else np.sqrt(g.p.values * g.mk.values)
        p = np.clip(p / p.sum(), 1e-6, 0.999)
        P3 = harv(p)
        agg = {"2車単": {}, "2車複": {}, "ワイド": {}, "3連複": {}, "3連単": {}}
        for (i, j, k), v in P3.items():
            a, b, c = cars[i], cars[j], cars[k]
            agg["3連単"][f"{a}.{b}.{c}"] = v
            agg["2車単"][f"{a}.{b}"] = agg["2車単"].get(f"{a}.{b}", 0) + v
            s = sorted((a, b)); agg["2車複"][f"{s[0]}.{s[1]}"] = agg["2車複"].get(f"{s[0]}.{s[1]}", 0) + v
            s3 = sorted((a, b, c)); agg["3連複"][".".join(map(str, s3))] = agg["3連複"].get(".".join(map(str, s3)), 0) + v
            for x, y in itertools.combinations(s3, 2): agg["ワイド"][f"{x}.{y}"] = agg["ワイド"].get(f"{x}.{y}", 0) + v
        for bt, m in agg.items():
            od = {x[0]: x[1] for x in d["odds"].get(bt) or []}
            pay = (d["payoff"].get(bt) or {})
            items = sorted(m.items(), key=lambda kv: -kv[1])
            if bt == "3連単": items = [kv for kv in items if kv[1] >= 0.005][:60]
            for rk, (c, v) in enumerate(items, 1):
                o = od.get(c)
                if not o: continue
                rows[bt].append((src, day, key, rk, v, float(o), float(pay.get(c, 0))))
T = {bt: pd.DataFrame(r, columns=["src", "day", "key", "rk", "prob", "odds", "ret"]) for bt, r in rows.items()}
days = sorted(T["2車単"].day.unique()); mid = days[len(days) // 2]
print("days", len(days), days[0], days[-1], "mid", mid, {k: len(v) for k, v in T.items()}, flush=True)

C = {}
GRID = {"2車単": (.05, .1, .15, .2, .3), "2車複": (.1, .2, .3, .4), "ワイド": (.2, .3, .4, .5, .6), "3連複": (.03, .05, .1, .15, .2), "3連単": (.01, .02, .04, .06, .1)}
for bt, T0 in T.items():
    for src in ("ai", "mix"):
        X = T0[T0.src == src]; ev = X.prob * X.odds
        for th in GRID[bt]:
            for e in (0, 1.0, 1.2, 1.5, 2.0):
                for rkmax in (1, 3, 99):
                    s = (X.prob >= th) & (ev >= e) & (X.rk <= rkmax)
                    d = X[s]
                    C[f"{bt} {'AI' if src=='ai' else 'AI+オッズ'} 確率≥{th} 期待値≥{e} {'上位'+str(rkmax)+'まで' if rkmax < 99 else '全部'}"] = pd.DataFrame({"day": d.day, "key": d.key, "stake": 100, "ret": d.ret})
select(C, mid, min_pts=300, top=20, title="競輪 全レース(2026/1〜11/13、AIは学習に使っていない期間)")
