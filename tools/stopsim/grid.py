"""AIの確率を使った買い方の条件を、前半で選び、後半で確かめる。どれも「その日プラスになったらやめる」つき。
cands: {名前: DataFrame[day, key, stake, ret]}"""
import numpy as np, pandas as pd

def day_stop(b):
    """b: その期間の買い目 → (やめない回収, やめる回収, プラス日%, 日数, 点数, やめるの収支, 1日の点数)"""
    b = b.sort_values(["day", "key"])
    Ai = Ao = Bi = Bo = 0; plus = 0; nd = 0
    for d, g in b.groupby("day", sort=False):
        s = g.stake.values; r = g.ret.values; nd += 1
        Ai += s.sum(); Ao += r.sum()
        cum = np.cumsum(r - s); h = np.nonzero(cum > 0)[0]; k = h[0] + 1 if len(h) else len(s)
        Bi += s[:k].sum(); Bo += r[:k].sum(); plus += r[:k].sum() > s[:k].sum()
    if not Ai: return None
    return dict(A=Ao / Ai * 100, B=Bo / Bi * 100, plus=plus / nd * 100, days=nd, pts=int(Ai / 100), Bp=Bo - Bi, Ap=Ao - Ai, pd=Bi / 100 / nd)

def select(cands, mid, min_pts=300, top=8, title=""):
    rows = []
    for nm, b in cands.items():
        if b is None or not len(b): continue
        f = day_stop(b[b.day < mid]); s = day_stop(b[b.day >= mid])
        if not f or not s or f["pts"] < min_pts: continue
        rows.append((nm, f, s))
    rows.sort(key=lambda x: -x[1]["B"])
    print(f"\n== {title}  条件 {len(rows)}通り。前半(〜{mid})で「プラスでやめる」の回収率が高かった順に{top}つ → 後半(条件を決めるのに使っていない)")
    for nm, f, s in rows[:top]:
        print(f"{nm:46s} 前半 やめない{f['A']:6.1f}% やめる{f['B']:6.1f}% ({f['pts']}点) | 後半 やめない{s['A']:6.1f}% やめる{s['B']:6.1f}% プラス日{s['plus']:4.1f}% 1日{s['pd']:5.1f}点 ({s['pts']}点 {s['days']}日) 収支{s['Bp']/1e4:+.1f}万", flush=True)
    ok = [r for r in rows if r[1]["A"] >= 100 and r[2]["A"] >= 100 and r[1]["pts"] >= min_pts and r[2]["pts"] >= min_pts]
    print(f"   前半も後半も『やめない』で100%以上: {len(ok)}通り " + ", ".join(f"{r[0]}({r[1]['A']:.0f}/{r[2]['A']:.0f}%)" for r in ok[:10]))
    return rows
