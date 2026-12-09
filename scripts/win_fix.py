"""1着率の補正(12/7): オッズの1着率に、機械学習AI・脚質・ラインの位置・年齢・落車・調子・コメントなどを足して直す。
モデル: scripts/win_fix.txt(LightGBM。オッズの1着率を出発点にして、どれだけ上げ下げするかを学習)。
確認(2026年前半で作って後半で確認、約1万レース):
  1着の対数損失 オッズだけ 1.3443 → 補正 1.3367
  おすすめ(1着率15%以上を頭・合成3倍): 的中 25.4%→25.9%、回収 70.2%→80.3%(7〜11月の毎月、補正のほうが上)
使い方: market_fix.apply の中で adjust_joint(jt, result, racers, odds)。3連単の出目確率の「1着の車」に q/mk を掛ける。
"""
import os
import math
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
_M = {}
F = ['lmk', 'lai', 'ai_mk', 'mk_rk', 'mk_gap', 'comp', 'p3', 'style', 'lpos', 'lsize', 'n_nige_style', 'line_has_nige', 'score_rank', 'score_diff', 'line_rank',
     'rec_acc', 'now_avg', 'now_last', 'prev_avg', 'form_t3', 'form_w', 'c_jiriki', 'c_tanki', 'c_jizai', 'c_mark', 'c_good', 'c_bad', 'n', 'gear', 'age', 'cls', 'race_cls', 'venue']


def _model():
    if "m" not in _M:
        import lightgbm as lgb
        p = os.path.join(HERE, "win_fix.txt")
        _M["m"] = lgb.Booster(model_file=p) if os.path.exists(p) else None
    return _M["m"]


def ratios(result, racers, odds):
    """→ {車番: 補正後の1着率 ÷ オッズの1着率}。使えないときは None"""
    m = _model()
    if m is None or not odds:
        return None
    import ml_ai
    ctx = (result.get("ml_ctx") or ["", None]) + [None]
    line_text, venue, title = ctx[0], ctx[1], ctx[2]
    D = ml_ai.features(racers, line_text, venue, title)
    if D.empty:
        return None
    p1, p3 = ml_ai.predict(racers, line_text, venue, title)
    if not p1:
        return None
    inv = {}
    for (a, _, _), o in odds.items():
        if o and o > 0:
            inv[int(a)] = inv.get(int(a), 0.0) + 1.0 / o
    tot = sum(inv.values())
    if tot <= 0:
        return None
    cars = [int(c) for c in D["car"]]
    mk = np.array([inv.get(c, 0.0) / tot for c in cars])
    D = D.copy()
    D["mk"] = mk
    D["lmk"] = np.log(np.clip(mk, 1e-4, None))
    D["lai"] = np.log(np.clip([p1.get(c, 0.0) for c in cars], 1e-4, None))
    D["ai_mk"] = D["lai"] - D["lmk"]
    D["mk_rk"] = D["mk"].rank(ascending=False)
    D["mk_gap"] = D["mk"] - D["mk"].max()
    D["comp"] = int((mk >= 0.10).sum())
    D["p3"] = [(p3 or {}).get(c, np.nan) for c in cars]
    x = np.clip(mk, 1e-4, 0.999)
    z = m.predict(D[F].astype(float), raw_score=True) + np.log(x / (1 - x))
    q = 1 / (1 + np.exp(-z))
    q = q / q.sum()
    return {c: float(qq / max(mm, 1e-4)) for c, qq, mm in zip(cars, q, mk) if mm > 0}


def adjust_joint(joint, result, racers, odds):
    """3連単の同時確率の、1着の車ごとに q/mk を掛けて正規化。失敗したら None(呼び出し側で元の補正に戻す)"""
    try:
        r = ratios(result, racers, odds)
    except Exception as e:  # noqa: BLE001
        print(f"[WARN] 1着率の補正に失敗: {e}")
        return None
    if not r or not joint:
        return None
    s0 = result.get("tri_s0")
    if isinstance(s0, dict):   # 直前オッズでページ側が計算し直すときにも補正が入るように(対数で足す)
        for k in s0:
            s0[k] += math.log(max(r.get(int(k[0]), 1.0), 1e-6))
    new = {k: p * r.get(int(k[0]), 1.0) for k, p in joint.items()}
    z = sum(new.values()) or 1
    result["win_fix"] = {int(c): round(v, 3) for c, v in r.items()}
    return {k: v / z for k, v in new.items()}
