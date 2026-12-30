"""12/30夜: 展開シナリオAI(tools/k_scen.py の当て合いの sc_win/sc_top3)を、今の本番(+EX+場ごと)の材料に足して効くか"""
import sys, json, numpy as np, pandas as pd, lightgbm as lgb
sys.path.insert(0, "/home/claude/keirin-scraper/scripts"); import ml_ai, tenkai2 as T2
X = pd.read_parquet("/home/claude/data_k/k_exv_X.parquet").merge(pd.read_parquet("/home/claude/data_k/k_scen_feats.parquet"), on=["race_id", "car"], how="left")
R = json.load(open("/home/claude/data_k/k_exv_res.json"))
BASE = [f for f in ml_ai.FEATS_PRE if f in X.columns]; NOW = BASE + T2.TK + T2.TS + T2.OF + T2.BS + R["F"] + R["LXF"] + R["VF"]
for c in ("sc_win", "sc_top3"):
    X[c + "_rk"] = X.groupby("race_id")[c].rank(ascending=False, method="min"); X[c + "_gap"] = X[c] - X.groupby("race_id")[c].transform("max")
SCF = ["sc_win", "sc_top3", "sc_win_rk", "sc_top3_rk", "sc_win_gap", "sc_top3_gap"]
P = dict(objective="binary", learning_rate=0.03, num_leaves=31, min_data_in_leaf=100, feature_fraction=0.8, bagging_fraction=0.8, bagging_freq=1, lambda_l2=1.0, verbose=-1, num_threads=2)
tr = X[(X.ym >= 202501) & (X.ym <= 202511)]; va = X[X.ym == 202512]; te = X[X.yr == "2026"].copy()
IT = {}
for nm, FF in (("今の本番", NOW), ("+展開シナリオ", NOW + SCF)):
    for tg in ("win", "top3"):
        m = lgb.train(P, lgb.Dataset(tr[FF], tr[tg]), 4000, valid_sets=[lgb.Dataset(va[FF], va[tg])], callbacks=[lgb.early_stopping(150, verbose=False)])
        z = m.predict(te[FF], num_iteration=m.best_iteration, raw_score=True)
        if tg == "win":
            e = np.exp(z - pd.Series(z, index=te.index).groupby(te.race_id).transform("max").values); p = e / pd.Series(e, index=te.index).groupby(te.race_id).transform("sum").values
        else:
            q = 1 / (1 + np.exp(-z)); p = q * te.n.clip(upper=3).values / pd.Series(q, index=te.index).groupby(te.race_id).transform("sum").values
        te[f"p_{tg}_{nm}"] = p; IT.setdefault(nm, {})[tg] = m.best_iteration
    print(nm, IT[nm], flush=True)
te["p_win_シナリオAIだけ"] = te.sc_win; te["p_top3_シナリオAIだけ"] = te.sc_top3
te.to_parquet("/home/claude/data_k/k_scen_te.parquet"); json.dump(dict(IT=IT, SCF=SCF), open("/home/claude/data_k/k_scen_res.json", "w"), ensure_ascii=False)
