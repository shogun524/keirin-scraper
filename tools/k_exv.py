"""12/30: EXデータ(位置別・レース種別・バンク・時間帯の成績、ちぎり率・ちぎられ率)と、選手の場ごとの成績を、今の本番の競輪AI(展開+主導権入り)に足して効くか。
ラインのかたち(二分戦・三分戦・四分戦・細切れ)ごとにも確かめる。EXはどれも「そのレースより前」の成績だけ(tools/k_ex.py の prior)。
展開に効くように、ライン単位の材料も作る: 自分のラインの先頭のちぎり率(番手から見て)、番手のちぎられ率(先頭から見て)、ラインの先頭・番手の位置別成績"""
import os, sys, json, numpy as np, pandas as pd, lightgbm as lgb
os.environ.setdefault("WT", "/home/claude/keirin-scraper/data")
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, "..", "scripts"))
import k_ex, ml_ai, tenkai2 as T2
E = k_ex.load(); E, F = k_ex.ex_feats(E)
C = ["one", "w", "t3"]
a = k_ex.prior(E, ["player_id", "venue_slug"], C)
bw = (E.all_w + 1) / (E.all_n + 7); bt = (E.all_t3 + 3) / (E.all_n + 7)
E["vn_n"] = a[:, 0]; E["vn_wd"] = (a[:, 1] + k_ex.K * bw) / (a[:, 0] + k_ex.K) - bw; E["vn_t3d"] = (a[:, 2] + k_ex.K * bt) / (a[:, 0] + k_ex.K) - bt
VF = ["vn_n", "vn_wd", "vn_t3d"]
for c in ["vn_wd", "vn_t3d"]:
    E[c + "_rk"] = E.groupby("race_id")[c].rank(ascending=False, method="min"); VF.append(c + "_rk")
X = pd.read_parquet("/home/claude/data_k/k_bline_X.parquet")
X = X.merge(E[["race_id", "car"] + F + VF].drop_duplicates(["race_id", "car"]), on=["race_id", "car"], how="left")
# ライン単位(展開): 先頭のちぎり率・番手のちぎられ率・先頭/番手の位置別の成績
lead = X[X.lpos == 1].set_index("lk"); ban = X[X.lpos == 2].set_index("lk")
X["ln_front_chigiri"] = X.lk.map(lead.ex_chigiri[~lead.index.duplicated()]); X["ln_bante_chigirare"] = X.lk.map(ban.ex_chigirare[~ban.index.duplicated()])
X["ln_front_pos_wd"] = X.lk.map(lead.ex_pos_wd[~lead.index.duplicated()]); X["ln_bante_pos_t3d"] = X.lk.map(ban.ex_pos_t3d[~ban.index.duplicated()])
X["my_front_chigiri_x"] = X.ln_front_chigiri * X.is_bante          # 番手: 前がちぎる人か
X["my_bante_chigirare_x"] = X.ln_bante_chigirare * (X.lpos == 1)  # 先頭: 後ろがちぎられやすいか
LXF = ["ln_front_chigiri", "ln_bante_chigirare", "ln_front_pos_wd", "ln_bante_pos_t3d", "my_front_chigiri_x", "my_bante_chigirare_x"]
BASE = [f for f in ml_ai.FEATS_PRE if f in X.columns]; NOW = BASE + T2.TK + T2.TS + T2.OF + T2.BS
P = dict(objective="binary", learning_rate=0.03, num_leaves=31, min_data_in_leaf=100, feature_fraction=0.8, bagging_fraction=0.8, bagging_freq=1, lambda_l2=1.0, verbose=-1, num_threads=2)
tr = X[(X.ym >= 202501) & (X.ym <= 202511)]; va = X[X.ym == 202512]; te = X[X.yr == "2026"].copy()
VARS = {"今の本番": NOW, "+場ごとの成績": NOW + VF, "+EXデータ": NOW + F + LXF, "+EX+場ごと": NOW + F + LXF + VF}
IT = {}
for nm, FF in VARS.items():
    for tg in ("win", "top3"):
        m = lgb.train(P, lgb.Dataset(tr[FF], tr[tg]), 4000, valid_sets=[lgb.Dataset(va[FF], va[tg])], callbacks=[lgb.early_stopping(150, verbose=False)])
        z = m.predict(te[FF], num_iteration=m.best_iteration, raw_score=True)
        if tg == "win":
            e = np.exp(z - pd.Series(z, index=te.index).groupby(te.race_id).transform("max").values); p = e / pd.Series(e, index=te.index).groupby(te.race_id).transform("sum").values
            if nm != "今の本番":
                imp = pd.Series(m.feature_importance("gain"), index=FF); imp = imp / imp.sum(); new = [c for c in FF if c not in NOW]
                print(" ", nm, "新しい材料の重要度", imp[new].sort_values(ascending=False).head(6).round(4).to_dict(), flush=True)
        else:
            q = 1 / (1 + np.exp(-z)); p = q * te.n.clip(upper=3).values / pd.Series(q, index=te.index).groupby(te.race_id).transform("sum").values
        te[f"p_{tg}_{nm}"] = p; IT.setdefault(nm, {})[tg] = m.best_iteration
    print(nm, IT[nm], flush=True)
te.to_parquet("/home/claude/data_k/k_exv_te.parquet"); json.dump(dict(IT=IT, F=F, VF=VF, LXF=LXF), open("/home/claude/data_k/k_exv_res.json", "w"), ensure_ascii=False)
if "--dumpX" in sys.argv: X.to_parquet("/home/claude/data_k/k_exv_X.parquet")
