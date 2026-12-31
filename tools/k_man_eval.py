"""12/31: 万車AIの確率(tools/k_man.py の当て合い)を、1着率・3着内率のAI(2段目)に足して効くか。今の本番(+EX+場ごと → 展開シナリオと0.6:0.4)と比べる"""
import sys, json, numpy as np, pandas as pd, lightgbm as lgb
sys.path.insert(0, "scripts"); import ml_ai, tenkai2 as T2
X = pd.read_parquet("/home/claude/data_k/k_exv_X.parquet").merge(pd.read_parquet("/home/claude/data_k/k_scen_feats.parquet"), on=["race_id", "car"], how="left")
M = pd.read_parquet("/home/claude/data_k/k_man_feats.parquet")[["race_id", "car", "p_man", "sc_ent"]]
X = X.merge(M, on=["race_id", "car"], how="left")
X["sc3_rk"] = X.groupby("race_id").sc_top3.rank(ascending=False, method="first")
X["man_x_fav"] = X.p_man * (X.sc3_rk == 1); X["man_x_rk"] = X.p_man * X.sc3_rk
R = json.load(open("/home/claude/data_k/k_exv_res.json"))
BASE = [f for f in ml_ai.FEATS_PRE if f in X.columns]; NOW = BASE + T2.TK + T2.TS + T2.OF + T2.BS + R["F"] + R["LXF"] + R["VF"]
MF = ["p_man", "sc_ent", "man_x_fav", "man_x_rk"]
P = dict(objective="binary", learning_rate=0.03, num_leaves=31, min_data_in_leaf=100, feature_fraction=0.8, bagging_fraction=0.8, bagging_freq=1, lambda_l2=1.0, verbose=-1, num_threads=2)
tr = X[(X.ym >= 202501) & (X.ym <= 202511)]; va = X[X.ym == 202512]; te = X[X.yr == "2026"].copy()
for nm, FF in (("今の本番", NOW), ("+万車", NOW + MF)):
    for tg in ("win", "top3"):
        m = lgb.train(P, lgb.Dataset(tr[FF], tr[tg]), 4000, valid_sets=[lgb.Dataset(va[FF], va[tg])], callbacks=[lgb.early_stopping(150, verbose=False)])
        z = m.predict(te[FF], num_iteration=m.best_iteration, raw_score=True)
        if tg == "win":
            e = np.exp(z - pd.Series(z, index=te.index).groupby(te.race_id).transform("max").values); p = e / pd.Series(e, index=te.index).groupby(te.race_id).transform("sum").values
            zz = np.exp(0.6 * np.log(np.clip(p, 1e-9, 1)) + 0.4 * np.log(te.sc_win.clip(1e-9))); p = zz / pd.Series(zz, index=te.index).groupby(te.race_id).transform("sum").values
        else:
            q = 1 / (1 + np.exp(-z)); p = q * te.n.clip(upper=3).values / pd.Series(q, index=te.index).groupby(te.race_id).transform("sum").values; p = 0.6 * p + 0.4 * te.sc_top3.values
        te[f"p_{tg}_{nm}"] = p
    print(nm, flush=True)
te.to_parquet("/home/claude/data_k/k_man_te.parquet")
te["half"] = np.where(te.date < 20260701, "前半", "後半")
for h, d in te.groupby("half"):
    for nm in ("今の本番", "+万車"):
        t = d.loc[d.groupby("race_id")["p_win_" + nm].idxmax()]; t3 = d.loc[d.groupby("race_id")["p_top3_" + nm].idxmax()]
        hi = d[d.p_man >= 0.4]; t3h = hi.loc[hi.groupby("race_id")["p_top3_" + nm].idxmax()]
        print(f"{h} {nm}: 本命1着率 {t.win.mean()*100:.2f}% 1着LL {-np.log(d.loc[d.win==1,'p_win_'+nm].clip(1e-9)).mean():.4f} 3着内1位の3着内 {t3.top3.mean()*100:.2f}% | 万車AI40%以上のレース({hi.race_id.nunique()}R)で 3着内1位の3着内 {t3h.top3.mean()*100:.1f}%(予想 {t3h['p_top3_'+nm].mean()*100:.1f}%)")
