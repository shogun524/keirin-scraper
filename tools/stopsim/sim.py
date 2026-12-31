"""「その日プラスになったらやめる」ルールの検証(12/31)。
各ルールで 1点100円の買い目を 締切順に並べ、日ごとに
  A: やめない(その日の全レースを買う)
  B: その日の累計がプラスになった時点でやめる(ならなければ最後まで買う)
を比べる。期間を前半・後半に分けて両方見る。"""
import json, gzip, collections, sys
import numpy as np, pandas as pd

def run(bets):
    """bets: DataFrame[day, key(順), stake, ret]  → 結果の dict"""
    bets = bets.sort_values(["day", "key"])
    out = {}
    days = sorted(bets.day.unique()); mid = days[len(days) // 2]
    for half, sub in (("全期間", bets), ("前半", bets[bets.day < mid]), ("後半", bets[bets.day >= mid])):
        A_in = A_out = B_in = B_out = 0; plusA = plusB = 0; nd = 0; worstB = 0; Bdays_loss = []
        for d, g in sub.groupby("day", sort=False):
            nd += 1
            s = g.stake.values; r = g.ret.values
            A_in += s.sum(); A_out += r.sum(); plusA += r.sum() > s.sum()
            cum = np.cumsum(r - s); hit = np.nonzero(cum > 0)[0]
            k = hit[0] + 1 if len(hit) else len(s)
            bi, bo = s[:k].sum(), r[:k].sum()
            B_in += bi; B_out += bo; plusB += bo > bi; worstB = min(worstB, bo - bi)
        out[half] = dict(days=nd, pts=int(A_in // 100), A_roi=A_out / A_in * 100 if A_in else 0, A_plus=plusA / nd * 100 if nd else 0,
                         B_roi=B_out / B_in * 100 if B_in else 0, B_plus=plusB / nd * 100 if nd else 0,
                         B_pts_day=B_in / 100 / nd if nd else 0, B_profit=(B_out - B_in), worst=worstB, A_profit=A_out - A_in)
    return out

def show(name, res):
    a, f, b = res["全期間"], res["前半"], res["後半"]
    print(f"{name:34s} 日{a['days']:4d} 点{a['pts']:7d} | やめない 回収{a['A_roi']:5.1f}% プラス日{a['A_plus']:4.1f}% 収支{a['A_profit']/1e4:+7.1f}万"
          f" | プラスでやめる 回収{a['B_roi']:5.1f}% プラス日{a['B_plus']:4.1f}% 1日{a['B_pts_day']:5.1f}点 収支{a['B_profit']/1e4:+7.1f}万 最悪日{a['worst']/1e4:+6.1f}万"
          f" | 前半 {f['A_roi']:5.1f}/{f['B_roi']:5.1f}% 後半 {b['A_roi']:5.1f}/{b['B_roi']:5.1f}%", flush=True)
