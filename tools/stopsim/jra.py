import sys, itertools, collections
import numpy as np, pandas as pd
sys.path.insert(0, "/home/claude/stopsim"); from sim import run, show

f = pd.read_parquet("/home/claude/jra-scraper/data/features.parquet", columns=["race_id", "race_date", "umaban", "popularity", "odds_win", "field_size", "finish"])
f["race_id"] = f.race_id.astype(str); f = f[f.race_id.str[:4] >= "2019"]
f = f[f.field_size >= 14].dropna(subset=["popularity", "odds_win"])
f["umaban"] = f.umaban.astype(int); f["popularity"] = f.popularity.astype(int)
p = pd.read_csv("/tmp/jra/payouts.csv", dtype=str)
PAY = {}
for r in p.itertuples():
    PAY[(r.race_id, r.bet_type, r.combo)] = float(r.payout)
have = set(p.race_id)
f = f[f.race_id.isin(have)]
w = pd.read_parquet("/tmp/jra/wf_preds.parquet", columns=["race_id", "umaban", "ai_rank", "ai_win"])
w["race_id"] = w.race_id.astype(str); w["umaban"] = w.umaban.astype(int)
f = f.merge(w, on=["race_id", "umaban"], how="left")
f["day"] = pd.to_datetime(f.race_date).dt.strftime("%Y%m%d")
f["key"] = f.race_id.str[-2:].astype(int) * 100 + f.race_id.str[4:6].astype(int)
print("races", f.race_id.nunique(), "days", f.day.nunique(), f.day.min(), f.day.max(), flush=True)

ORD = {"単勝", "複勝", "馬単", "3連単"}
def combo(bt, xs):
    xs = list(xs) if bt in ORD else sorted(xs)
    return "-".join(map(str, xs))

races = []
for rid, g in f.groupby("race_id", sort=False):
    g = g.sort_values("popularity")
    races.append((rid, g.day.iat[0], g.key.iat[0], g))

def rule(fn, ai=False):
    rows = []
    for rid, day, key, g in races:
        if ai and g.ai_rank.isna().all(): continue
        for bt, c in fn(g) or []:
            rows.append((day, key, 100, PAY.get((rid, bt, combo(bt, c)), 0.0)))
    return pd.DataFrame(rows, columns=["day", "key", "stake", "ret"])

def pop(g, k):
    x = g[g.popularity == k]
    return int(x.umaban.iat[0]) if len(x) else None

def ai1(g):
    x = g[g.ai_rank == 1]
    return x.iloc[0] if len(x) else None

R = {
 "単勝 1番人気": lambda g: [("単勝", [pop(g, 1)])],
 "単勝 2番人気": lambda g: [("単勝", [pop(g, 2)])],
 "単勝 3番人気": lambda g: [("単勝", [pop(g, 3)])],
 "単勝 4〜6番人気(3点)": lambda g: [("単勝", [pop(g, k)]) for k in (4, 5, 6)],
 "単勝 10〜20倍の全部": lambda g: [("単勝", [u]) for u in g[(g.odds_win >= 10) & (g.odds_win < 20)].umaban],
 "単勝 1番人気が2倍未満のときだけ": lambda g: [("単勝", [pop(g, 1)])] if g.odds_win.iat[0] < 2 else [],
 "複勝 1番人気": lambda g: [("複勝", [pop(g, 1)])],
 "複勝 2番人気": lambda g: [("複勝", [pop(g, 2)])],
 "複勝 3番人気": lambda g: [("複勝", [pop(g, 3)])],
 "複勝 単勝5〜10倍の全部": lambda g: [("複勝", [u]) for u in g[(g.odds_win >= 5) & (g.odds_win < 10)].umaban],
 "複勝 1番人気が3倍以上のとき2番人気": lambda g: [("複勝", [pop(g, 2)])] if g.odds_win.iat[0] >= 3 else [],
 "ワイド 1-2番人気": lambda g: [("ワイド", [pop(g, 1), pop(g, 2)])],
 "ワイド 1〜3番人気ボックス(3点)": lambda g: [("ワイド", c) for c in itertools.combinations([pop(g, k) for k in (1, 2, 3)], 2)],
 "ワイド 1番人気-4〜7番人気(4点)": lambda g: [("ワイド", [pop(g, 1), pop(g, k)]) for k in (4, 5, 6, 7)],
 "馬連 1-2番人気": lambda g: [("馬連", [pop(g, 1), pop(g, 2)])],
 "馬連 1番人気-2〜5番人気(4点)": lambda g: [("馬連", [pop(g, 1), pop(g, k)]) for k in (2, 3, 4, 5)],
 "馬単 1→2番人気": lambda g: [("馬単", [pop(g, 1), pop(g, 2)])],
 "3連複 1-2-3番人気": lambda g: [("3連複", [pop(g, 1), pop(g, 2), pop(g, 3)])],
 "3連複 1番人気軸-2〜6番人気(10点)": lambda g: [("3連複", [pop(g, 1), *c]) for c in itertools.combinations([pop(g, k) for k in range(2, 7)], 2)],
 "3連単 1→2→3番人気": lambda g: [("3連単", [pop(g, 1), pop(g, 2), pop(g, 3)])],
 "3連単 1〜3番人気ボックス(6点)": lambda g: [("3連単", c) for c in itertools.permutations([pop(g, k) for k in (1, 2, 3)])],
}
AIR = {
 "[AI] 単勝 AI本命": lambda g: [("単勝", [int(ai1(g).umaban)])] if ai1(g) is not None else [],
 "[AI] 複勝 AI本命": lambda g: [("複勝", [int(ai1(g).umaban)])] if ai1(g) is not None else [],
 "[AI] 単勝 AI本命が4番人気以下": lambda g: [("単勝", [int(ai1(g).umaban)])] if ai1(g) is not None and ai1(g).popularity >= 4 else [],
 "[AI] 複勝 AI本命が4番人気以下": lambda g: [("複勝", [int(ai1(g).umaban)])] if ai1(g) is not None and ai1(g).popularity >= 4 else [],
 "[AI] ワイド AI本命-1番人気(本命≠1人気)": lambda g: [("ワイド", [int(ai1(g).umaban), pop(g, 1)])] if ai1(g) is not None and ai1(g).popularity != 1 else [],
 "[AI] 単勝 AI勝率×オッズ≥1.2": lambda g: [("単勝", [int(u)]) for u, a, o in zip(g.umaban, g.ai_win, g.odds_win) if a == a and a * o >= 1.2],
}
for name, fn in R.items():
    show(name, run(rule(fn)))
print("--- AI(2023/1〜2026/11、学習に使っていない期間の予測)")
for name, fn in AIR.items():
    show(name, run(rule(fn, ai=True)))
