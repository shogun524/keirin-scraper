"""12/30: 展開の読み(scripts/tenkai2.py)を入れた競輪AI(ml_ai_win/top3)。
確認: 1段目は2025前半・後半で互いに当て合い、2026は2025全部で学習したもの。2段目は2025/1〜11で学習・12月で止めどころ・2026前半/後半で確認
保存(--save): 1段目は全期間で学習し直して保存、2段目は(当て合いの)展開の読みつきで全期間学習して ml_ai_win/top3 に保存"""
import sys, json, numpy as np, pandas as pd, lightgbm as lgb
sys.path.insert(0, "/home/claude/keirin-scraper/scripts"); import ml_ai, tenkai2 as T2
X = pd.read_parquet("/home/claude/data_k/kx.parquet"); X = X[X.finish.notna()].copy()
X["win"] = (X.finish == 1).astype(int); X["top3"] = (X.finish <= 3).astype(int); X["ym"] = X.date // 100
X["ky"] = np.where(X.finish == 1, X.factor.map({"逃": 1, "捲": 2, "差": 3, "マ": 3}).fillna(0), 0).astype(int)
X = T2.add_tk(X)
BASE = [f for f in ml_ai.FEATS_PRE if f in X.columns]; RF = BASE + T2.TK
y25 = X.yr == "2025"; h1 = X.date < 20250701
parts = [T2.apply(X[b], T2.fit(X[a], RF), RF) for a, b in ((y25 & h1, y25 & ~h1), (y25 & ~h1, y25 & h1), (y25, ~y25))]
X = pd.concat([X, pd.concat(parts).reindex(X.index)], axis=1)
P = dict(objective="binary", learning_rate=0.03, num_leaves=31, min_data_in_leaf=100, feature_fraction=0.8, bagging_fraction=0.8, bagging_freq=1, lambda_l2=1.0, verbose=-1, num_threads=2)
tr = X[(X.ym >= 202501) & (X.ym <= 202511)]; va = X[X.ym == 202512]; te = X[X.yr == "2026"].copy()
F = BASE + T2.TK + T2.TS; IT = {}
for nm, FF in (("今のAI", BASE), ("+展開", F)):
    for tg in ("win", "top3"):
        m = lgb.train(P, lgb.Dataset(tr[FF], tr[tg]), 4000, valid_sets=[lgb.Dataset(va[FF], va[tg])], callbacks=[lgb.early_stopping(150, verbose=False)])
        z = m.predict(te[FF], num_iteration=m.best_iteration, raw_score=True)
        if tg == "win":
            e = np.exp(z - pd.Series(z, index=te.index).groupby(te.race_id).transform("max").values); p = e / pd.Series(e, index=te.index).groupby(te.race_id).transform("sum").values
        else:
            q = 1 / (1 + np.exp(-z)); p = q * te.n.clip(upper=3).values / pd.Series(q, index=te.index).groupby(te.race_id).transform("sum").values
        te[f"p_{tg}_{nm}"] = p; IT.setdefault(nm, {})[tg] = m.best_iteration
print(IT, flush=True)
te.to_parquet("/home/claude/data_k/k_tenkai2_fit_te.parquet")
if "--save" in sys.argv:
    T2.save(T2.fit(X, RF), RF)
    for tg in ("win", "top3"):
        m = lgb.train(P, lgb.Dataset(X[F], X[tg]), int(IT["+展開"][tg] * 1.15)); m.save_model(f"/home/claude/keirin-scraper/scripts/ml_ai_{tg}.txt")
    print("保存しました", {k: int(v * 1.15) for k, v in IT["+展開"].items()})
