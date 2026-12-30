"""3着内率の補正(12/30夜): オッズが出ているとき、市場の3着内率(3連単オッズで、その車を含む目の 1/オッズ の合計)を出発点に、
機械学習AIの3着内率・1着率・出走表の材料で上げ下げ(scripts/top3_fix.txt。学習: tools/k_top3fix.py)。
確認(2026前半で作って後半 / その逆): 3着内率1位の3着内 市場 81.31→81.47% / 81.83→81.83%、上位3人の3着内 68.49→68.49% / 67.83→67.91%、対数損失も両方で良くなった。
使い方: market_fix.apply(オッズあり)の最後に apply(result, racers, odds)。各車の place_rate を置き換える(3連単の一覧はそのまま)"""
import os
import json
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
_M = {}


def _model():
    if "m" not in _M:
        import lightgbm as lgb
        p = os.path.join(HERE, "top3_fix.txt")
        _M["m"] = lgb.Booster(model_file=p) if os.path.exists(p) else None
        _M["F"] = json.load(open(os.path.join(HERE, "top3_fix_feats.json"))) if _M["m"] is not None else None
    return _M["m"], _M["F"]


def apply(result, racers, odds):
    m, F = _model()
    if m is None or not odds:
        return None
    import ml_ai
    ctx = (result.get("ml_ctx") or ["", None]) + [None]
    D = ml_ai.features(racers, ctx[0], ctx[1], ctx[2])
    if D.empty:
        return None
    p1, p3 = ml_ai.predict(racers, ctx[0], ctx[1], ctx[2])
    if not p1 or not p3:
        return None
    inv, inv3, tot = {}, {}, 0.0
    for (a, b, c), o in odds.items():
        if o and o > 0:
            tot += 1.0 / o; inv[int(a)] = inv.get(int(a), 0.0) + 1.0 / o
            for x in (a, b, c): inv3[int(x)] = inv3.get(int(x), 0.0) + 1.0 / o
    if tot <= 0:
        return None
    cars = [int(c) for c in D["car"]]
    D = D.copy()
    mk = np.array([inv.get(c, 0.0) / tot for c in cars]); mk3 = np.array([inv3.get(c, 0.0) / tot for c in cars])
    D["mk"] = mk; D["lmk"] = np.log(np.clip(mk, 1e-4, None)); D["lai"] = np.log(np.clip([p1.get(c, 0.0) for c in cars], 1e-4, None))
    D["ai_mk"] = D["lai"] - D["lmk"]; D["mk_rk"] = D["mk"].rank(ascending=False); D["mk_gap"] = D["mk"] - D["mk"].max(); D["comp"] = int((mk >= 0.10).sum())
    D["p3"] = [p3.get(c, np.nan) for c in cars]
    D["lmk3"] = np.log(np.clip(mk3, 1e-4, None)); D["lp3"] = np.log(np.clip(D["p3"].astype(float), 1e-4, None)); D["p3_mk3"] = D["lp3"] - D["lmk3"]
    D["mk3_rk"] = D["lmk3"].rank(ascending=False)
    for c in F:
        if c not in D: D[c] = np.nan
    x = np.clip(mk3, 1e-4, 0.999)
    z = m.predict(D[F].astype(float), raw_score=True) + np.log(x / (1 - x))
    q = 1 / (1 + np.exp(-z)); q = np.clip(q * min(3, len(cars)) / q.sum(), 0, 0.98)
    qq = dict(zip(cars, q))
    for r in result.get("rows") or []:
        if int(r["car"]) in qq:
            r["place_rate"] = float(qq[int(r["car"])]) * 100
    result["top3_fix"] = {c: round(float(v), 3) for c, v in qq.items()}
    if result.get("rows"):
        result["max_place_rate"] = max(r["place_rate"] for r in result["rows"])
    return qq
