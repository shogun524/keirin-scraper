"""競輪 着順着差AI(12/31・Betimo風を自前で)。選手同士で「どちらが先着するか」(scripts/pair_model.txt。学習: tools/k_pair.py)を全部の組で出し、
先着できる人数の見込みの順に、全員の予想着順を最下位まで並べる。
確認(2025で学習→2026前半/後半): 2人のどちらが先着するかの当たり 70.3%、着順AIの1位が1着 46.3% / 45.2%・3着内 80.2% / 80.1%、
予想着順と実際の着順の近さ(ケンドール) 0.41、上位3人の並びがそのまま3連単で当たる 9.3% / 8.8%"""
import os, json, itertools
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
_M = {}


def _load():
    if "m" not in _M:
        import lightgbm as lgb
        p = os.path.join(HERE, "pair_model.txt")
        _M["m"] = lgb.Booster(model_file=p) if os.path.exists(p) else None
        _M["f"] = json.load(open(os.path.join(HERE, "pair_feats.json"))) if _M["m"] is not None else None
    return _M["m"], _M["f"]


def order(D):
    """D: 展開の読み・主導権・EX・展開シナリオ(sc_win, sc_top3)つきの1レース → [[車番, 先着できる人数の見込み, [[相手, 先着する率], ...]], ...](予想着順の順)"""
    m, FF = _load()
    if m is None:
        return None
    F, IF, RFX = FF["F"], FF["IF"], FF["RFX"]
    D = D.reset_index(drop=True)
    for c in IF + RFX:
        if c not in D: D[c] = np.nan
    if "lk" not in D: D["lk"] = D["race_id"].astype(str) + "_" + D["line_id"].astype(int).astype(str)
    pr = list(itertools.permutations(range(len(D)), 2))
    A = D.loc[[a for a, _ in pr]].reset_index(drop=True); B = D.loc[[b for _, b in pr]].reset_index(drop=True)
    P = {}
    for c in IF:
        P["i_" + c] = A[c].values; P["j_" + c] = B[c].values; P["d_" + c] = A[c].values - B[c].values
    for c in RFX: P[c] = A[c].values
    P["same_line"] = (A.lk.values == B.lk.values).astype(int); P["i_ahead_in_line"] = P["same_line"] * (A.lpos.values < B.lpos.values)
    P = pd.DataFrame(P)
    q = m.predict(P[F].astype(float))
    Q = {}
    for (a, b), v in zip(pr, q): Q[(a, b)] = v
    Qs = {(a, b): (Q[(a, b)] + 1 - Q[(b, a)]) / 2 for a, b in pr}
    ps = {a: sum(Qs[(a, b)] for b in range(len(D)) if b != a) for a in range(len(D))}
    od = sorted(ps, key=lambda a: -ps[a])
    return [[int(D.car[a]), round(float(ps[a]), 2), [[int(D.car[b]), round(float(Qs[(a, b)]), 2)] for b in od if b != a]] for a in od]
