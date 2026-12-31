"""12/31: 万車(3連単の払戻が1万円以上)のレースの特徴を調べて、AIに入れる。
1) 万車AI: レースごとに「万車になる確率」を出走表と1段目の読み(展開・主導権・展開シナリオ、どれも当て合い)だけで出す。半年ごと4つで当て合い
2) 特徴: 万車AIで効いている材料と、材料ごとの万車率・本命(3着内率1位)の3着内率
3) 1着率・3着内率のAI(2段目)に 万車AIの確率 と 本命かどうか×万車の確率 を足して、2026前半/後半で今の本番(展開シナリオと0.6:0.4)と比べる"""
import sys, json, gzip, numpy as np, pandas as pd, lightgbm as lgb
sys.path.insert(0, "scripts"); import ml_ai, tenkai2 as T2
X = pd.read_parquet("/home/claude/data_k/k_exv_X.parquet").merge(pd.read_parquet("/home/claude/data_k/k_scen_feats.parquet"), on=["race_id", "car"], how="left")
R0 = json.load(open("/home/claude/data_k/k_exv_res.json"))
pay = {}
for l in gzip.open("data/wt_odds.jsonl.gz", "rt"):
    d = json.loads(l); p = d["payoff"] if isinstance(d["payoff"], dict) else json.loads(d["payoff"])
    v = list((p.get("3連単") or {}).values())
    if v: pay[d["race_id"]] = max(v)
X["pay3"] = X.race_id.map(pay); X = X[X.pay3.notna()].copy(); X["man"] = (X.pay3 >= 10000).astype(int)
# レースの材料(どれも締切前に分かるもの)
g = X.groupby("race_id")
srt = lambda c, k: g[c].transform(lambda s: s.nlargest(k).iloc[-1] if len(s) >= k else np.nan)
X["sc_top"] = g.sc_win.transform("max"); X["sc_2"] = srt("sc_win", 2); X["sc_gap"] = X.sc_top - X.sc_2
X["sc_ent"] = g.sc_win.transform(lambda s: -(s.clip(1e-9) * np.log(s.clip(1e-9))).sum())
X["sc3_top"] = g.sc_top3.transform("max"); X["sc3_3"] = srt("sc_top3", 3); X["sc3_4"] = srt("sc_top3", 4); X["sc3_gap34"] = X.sc3_3 - X.sc3_4
X["score_gap12"] = g.score.transform(lambda s: s.nlargest(2).diff().abs().iloc[-1] if len(s) > 1 else np.nan)
X["pBmax"] = g.pB.transform("max"); X["pSmax"] = g.pS.transform("max"); X["tline_top"] = g.t_line.transform("max")
X["tline_2"] = g.t_line.transform(lambda s: s.drop_duplicates().nlargest(2).iloc[-1] if s.nunique() > 1 else np.nan); X["tline_gap"] = X.tline_top - X.tline_2
fav = X.loc[X.groupby("race_id").sc_top3.idxmax()].set_index("race_id")   # 本命(3着内率1位)
for c in ["style", "lpos", "lsize", "is_tanki", "form_t3", "age", "score", "nige_pow", "front_nige", "ex_chigirare", "ex_pos_t3d", "vn_t3d", "pB_line", "t_line", "line_order", "c_tanki", "c_jiriki", "rec_acc"]:
    if c in fav: X["fav_" + c] = X.race_id.map(fav[c])
RF = ["n", "n_lines", "race_cls", "venue", "nige1", "nige2", "nige_gap", "n_jiriki_lead", "mogaki", "sc_top", "sc_gap", "sc_ent", "sc3_top", "sc3_gap34", "score_gap12", "pBmax", "pSmax", "tline_top", "tline_gap"] + [c for c in X.columns if c.startswith("fav_")]
RF = [c for c in RF if c in X.columns]
Rt = X.drop_duplicates("race_id").copy()
P = dict(objective="binary", learning_rate=0.03, num_leaves=15, min_data_in_leaf=100, feature_fraction=0.8, bagging_fraction=0.8, bagging_freq=1, lambda_l2=3, verbose=-1, num_threads=2)
HB = (Rt.date // 100 % 100 > 6).astype(int) + 2 * (Rt.yr == "2026").astype(int)
Rt["p_man"] = np.nan; imp = 0
for k in range(4):
    tr = Rt[HB != k]; m = lgb.train(P, lgb.Dataset(tr[RF], tr.man), 500); Rt.loc[HB == k, "p_man"] = m.predict(Rt.loc[HB == k, RF]); imp = imp + pd.Series(m.feature_importance("gain"), index=RF)
X["p_man"] = X.race_id.map(Rt.set_index("race_id").p_man)
print("万車率 全体", round(Rt.man.mean() * 100, 1), "%  レース", len(Rt))
t = Rt[Rt.yr == "2026"]
print("万車AIの当たり(2026・当て合い): 予想の帯ごとの実際の万車率");
print(t.groupby(pd.cut(t.p_man, [0, .2, .3, .4, .5, .6, .7, 1]), observed=True).agg(R=("man", "size"), 予想=("p_man", "mean"), 実際=("man", "mean")).round(3).to_string())
print("効いている材料", (imp / imp.sum()).sort_values(ascending=False).head(12).round(3).to_dict())
# 本命(3着内率1位)の実際の3着内: 万車AIの帯ごと
favr = X.loc[X.groupby("race_id").sc_top3.idxmax()]
favr = favr[favr.yr == "2026"]
print("本命(展開シナリオの3着内率1位)の3着内率: 万車AIの帯ごと")
print(favr.groupby(pd.cut(favr.p_man, [0, .3, .5, .7, 1]), observed=True).agg(R=("top3", "size"), 本命の3着内_予想=("sc_top3", "mean"), 本命の3着内_実際=("top3", "mean"), 本命の1着_実際=("win", "mean")).round(3).to_string())
X[["race_id", "car", "p_man"] + [c for c in RF if c not in X.columns[:0]]].drop_duplicates(["race_id", "car"]).to_parquet("/home/claude/data_k/k_man_feats.parquet")
json.dump(dict(RF=RF), open("/home/claude/data_k/k_man_res.json", "w"), ensure_ascii=False)
