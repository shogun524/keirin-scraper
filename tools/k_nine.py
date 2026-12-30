"""12/30: 9車立て(8・9車)を別に見る実験。k_bline.py --dump の X を使う。2025/1〜11で学習・12月で止めどころ・2026前半/後半の9車立てで確認"""
import sys, json, numpy as np, pandas as pd, lightgbm as lgb
sys.path.insert(0, "/home/claude/keirin-scraper/scripts"); import ml_ai, tenkai2 as T2
X = pd.read_parquet("/home/claude/data_k/k_bline_X.parquet")
BASE = [f for f in ml_ai.FEATS_PRE if f in X.columns]; F = BASE + T2.TK + T2.TS + T2.OF + T2.BS
nine = X.n >= 8
print("9車立てのレース数", X[nine].groupby("yr").race_id.nunique().to_dict())
P = dict(objective="binary", learning_rate=0.03, num_leaves=31, min_data_in_leaf=100, feature_fraction=0.8, bagging_fraction=0.8, bagging_freq=1, lambda_l2=1.0, verbose=-1, num_threads=2)
tr = X[(X.ym >= 202501) & (X.ym <= 202511)]; va = X[X.ym == 202512]; te = X[(X.yr == "2026") & nine].copy()
def run(nm, trd, vad, w=None, params=P):
    for tg in ("win", "top3"):
        m = lgb.train(params, lgb.Dataset(trd[F], trd[tg], weight=None if w is None else w(trd)), 4000, valid_sets=[lgb.Dataset(vad[F], vad[tg], weight=None if w is None else w(vad))], callbacks=[lgb.early_stopping(150, verbose=False)])
        z = m.predict(te[F], num_iteration=m.best_iteration, raw_score=True)
        if tg == "win":
            e = np.exp(z - pd.Series(z, index=te.index).groupby(te.race_id).transform("max").values); p = e / pd.Series(e, index=te.index).groupby(te.race_id).transform("sum").values
        else:
            q = 1 / (1 + np.exp(-z)); p = q * 3 / pd.Series(q, index=te.index).groupby(te.race_id).transform("sum").values
        te[f"p_{tg}_{nm}"] = p
    print(nm, "done", flush=True)
run("今のAI", tr, va)
run("9車だけで学習", tr[tr.n >= 8], va[va.n >= 8], params=dict(P, min_data_in_leaf=50, num_leaves=15))
run("9車を重く(×4)", tr, va, w=lambda d: np.where(d.n >= 8, 4.0, 1.0))
run("9車を重く(×10)", tr, va, w=lambda d: np.where(d.n >= 8, 10.0, 1.0))
te.to_parquet("/home/claude/data_k/k_nine_te.parquet")
