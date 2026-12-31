import sys, itertools
import numpy as np, pandas as pd
sys.path.insert(0, "/home/claude/stopsim"); from grid import select

w = pd.read_parquet("/tmp/jra/wf_preds.parquet", columns=["race_id", "race_date", "umaban", "finish", "odds_win", "popularity", "ai_win", "ai_top3", "field_size"])
w["race_id"] = w.race_id.astype(str); w = w[(w.field_size >= 14) & w.odds_win.notna() & (w.odds_win > 0)].copy()
w["umaban"] = w.umaban.astype(int); w["popularity"] = w.popularity.astype(int)
p = pd.read_csv("/tmp/jra/payouts.csv", dtype=str); p = p[p.race_id.isin(set(w.race_id))]
PAY = {(r.race_id, r.bet_type, r.combo): float(r.payout) for r in p.itertuples()}
w = w[w.race_id.isin(set(p.race_id))]
w["day"] = pd.to_datetime(w.race_date).dt.strftime("%Y%m%d"); w["key"] = w.race_id.str[-2:].astype(int) * 100 + w.race_id.str[4:6].astype(int)
g = w.groupby("race_id")
w["mk"] = (1 / w.odds_win) / g.odds_win.transform(lambda x: (1 / x).sum())
w["mix"] = np.sqrt(w.ai_win * w.mk); w["mix"] /= w.groupby("race_id").mix.transform("sum")
w["ai_rk"] = g.ai_win.rank(ascending=False, method="first"); w["a3_rk"] = g.ai_top3.rank(ascending=False, method="first")
w["mix_rk"] = w.groupby("race_id").mix.rank(ascending=False, method="first")
w["pay_win"] = [PAY.get((r, "単勝", str(u)), 0.0) for r, u in zip(w.race_id, w.umaban)]
w["pay_pl"] = [PAY.get((r, "複勝", str(u)), 0.0) for r, u in zip(w.race_id, w.umaban)]
days = sorted(w.day.unique()); mid = days[len(days) // 2]
print("races", w.race_id.nunique(), "days", len(days), days[0], days[-1], "mid", mid, flush=True)

def B(sel, col):
    d = w[sel]; return pd.DataFrame({"day": d.day.values, "key": d.key.values, "stake": 100, "ret": d[col].values})

C = {}
OB = {"全部": (0, 1e9), "5倍未満": (0, 5), "5〜15倍": (5, 15), "15〜50倍": (15, 50)}
for src in ("ai_win", "mix"):
    for t in (0, .1, .15, .2, .25, .3, .4):
        for e in (0, 1.0, 1.1, 1.2, 1.4, 1.7, 2.0):
            for on, (lo, hi) in OB.items():
                for only1 in (True, False):
                    s = (w[src] >= t) & (w[src] * w.odds_win >= e) & (w.odds_win >= lo) & (w.odds_win < hi)
                    if only1: s &= w[("ai_rk" if src == "ai_win" else "mix_rk")] == 1
                    C[f"単勝 {'AI' if src=='ai_win' else 'AI+オッズ'}{'本命' if only1 else '全馬'} 勝率≥{t} 期待値≥{e} {on}"] = B(s, "pay_win")
for t in (.3, .4, .5, .6, .7):
    for on, (lo, hi) in OB.items():
        for only1 in (True, False):
            s = (w.ai_top3 >= t) & (w.odds_win >= lo) & (w.odds_win < hi)
            if only1: s &= w.a3_rk == 1
            C[f"複勝 AI3着内{'1位' if only1 else '全馬'} 3着内率≥{t} 単勝{on}"] = B(s, "pay_pl")
# AI上位どうしの組
rows = []
for rid, d in w.groupby("race_id", sort=False):
    d = d.sort_values("ai_rk"); a = d.umaban.tolist(); a3 = d.sort_values("a3_rk").umaban.tolist()
    rows.append(dict(day=d.day.iat[0], key=d.key.iat[0], p1=d.ai_win.iat[0], p2=d.ai_win.iat[1], q1=d.sort_values("a3_rk").ai_top3.iat[0], q2=d.sort_values("a3_rk").ai_top3.iat[1],
                     q3=d.sort_values("a3_rk").ai_top3.iat[2], pop1=d.popularity.iat[0], pop2=d.popularity.iat[1],
                     wide=PAY.get((rid, "ワイド", "-".join(map(str, sorted(a3[:2])))), 0.0),
                     umaren=PAY.get((rid, "馬連", "-".join(map(str, sorted(a[:2])))), 0.0),
                     umatan=PAY.get((rid, "馬単", f"{a[0]}-{a[1]}"), 0.0),
                     sanfuku=PAY.get((rid, "3連複", "-".join(map(str, sorted(a3[:3])))), 0.0),
                     santan=PAY.get((rid, "3連単", f"{a[0]}-{a[1]}-{a[2]}"), 0.0)))
R = pd.DataFrame(rows)
for bt, col, pc in (("ワイド AI3着内1-2位", "wide", "q"), ("馬連 AI1-2位", "umaren", "p"), ("馬単 AI1→2位", "umatan", "p"), ("3連複 AI3着内1-2-3位", "sanfuku", "q"), ("3連単 AI1→2→3位", "santan", "p")):
    for t1 in ((.3, .4, .5, .6) if pc == "q" else (.15, .2, .25, .3, .4)):
        for t2 in ((0, .3, .4, .5) if pc == "q" else (0, .1, .15, .2)):
            for pk in (1, 2, 4):
                s = (R[pc + "1"] >= t1) & (R[pc + "2"] >= t2) & ((R.pop1 >= pk) | (R.pop2 >= pk))
                d = R[s]; C[f"{bt} 1位≥{t1} 2位≥{t2} どちらか{pk}番人気以下"] = pd.DataFrame({"day": d.day, "key": d.key, "stake": 100, "ret": d[col]})
select(C, mid, min_pts=300, top=15, title="JRA 14頭以上(2023/1〜2026/11、AIは学習に使っていない期間の予測)")
