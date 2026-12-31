"""12/31: noteの記事のチェック項目で競輪AIを見直す。
 1) 作り直しの安定: 乱数を変えて2段目(1着率)を3回作り直し、2026前半/後半の本命1着率がどれだけぶれるか
 2) 月ごと: 2026年の月ごとの本命1着率・3着内率(特定の月だけ良くないか)
 3) AIが特に高く見た層: 本命の1着率の帯ごとの予想と実際
 4) 資金配分AI: 上位の大きな当たりを除いた回収率、月ごとの均等買いとの差"""
import sys, json, numpy as np, pandas as pd, lightgbm as lgb
sys.path.insert(0, "scripts"); import ml_ai, tenkai2 as T2
te = pd.read_parquet("/home/claude/data_k/k_man_te.parquet"); nm = "今の本番"
te["half"] = np.where(te.date < 20260701, "前半", "後半")
fav = te.loc[te.groupby("race_id")["p_win_" + nm].idxmax()]; fav3 = te.loc[te.groupby("race_id")["p_top3_" + nm].idxmax()]
print("== 2) 月ごと(本命1着率 / 3着内率1位の3着内率)")
m = fav.groupby("ym").agg(R=("win", "size"), 本命1着=("win", "mean")).join(fav3.groupby("ym").agg(本命3着内=("top3", "mean")))
print((m.assign(本命1着=m.本命1着 * 100, 本命3着内=m.本命3着内 * 100)).round(1).to_string())
print("== 3) 本命の1着率の帯ごと(予想→実際)")
print(fav.groupby([pd.cut(fav["p_win_" + nm], [0, .3, .4, .5, .6, .7, .8, 1]), "half"], observed=True).agg(R=("win", "size"), 予想=("p_win_" + nm, "mean"), 実際=("win", "mean")).round(3).unstack("half").to_string())
# 4) 資金配分AI
X = pd.read_parquet("/home/claude/data_k/k_stake_X.parquet"); TH = json.load(open("/home/claude/data_k/k_stake_theta.json"))["全部"]
F = ["lo_dev", "lrank", "val", "val_dev", "same_line", "a_front", "a_bante"]
X = X[X.date >= 20260101]
def W(d, z): e = np.exp(z - pd.Series(z, index=d.index).groupby(d.sid).transform("max").values); return e / pd.Series(e, index=d.index).groupby(d.sid).transform("sum").values
print("== 4) 資金配分AI: 大きな当たりを除いた回収率(2026年、予算3,000円)")
for st, d in X.groupby("set"):
    out = []
    for nm2, z in (("均等", np.zeros(len(d))), ("配分AI", d[F].values @ np.array(TH))):
        s = np.maximum(100, np.round(W(d, z) * 3000 / 100) * 100); r = pd.Series(s * d.odds.values * d.hit.values, index=d.index).groupby(d.sid).sum(); c = pd.Series(s, index=d.index).groupby(d.sid).sum()
        rr = r.sort_values(ascending=False); cc = c.sum()
        mm = pd.Series(r.values, index=r.index).groupby(r.index.str[6:12]).sum() / c.groupby(c.index.str[6:12]).sum()
        out.append((nm2, r.sum() / cc * 100, rr.iloc[10:].sum() / cc * 100, rr.iloc[30:].sum() / cc * 100, mm))
    (a, ra, ra10, ra30, ma), (b, rb, rb10, rb30, mb) = out
    win = (mb > ma).sum(); print(f"  {st}: 回収 均等 {ra:.1f}% → AI {rb:.1f}% | 上位10本を除くと {ra10:.1f}% → {rb10:.1f}% | 上位30本を除くと {ra30:.1f}% → {rb30:.1f}% | 月ごとにAIが上の月 {win}/{len(ma)}")
# 1) 作り直しの安定
X2 = pd.read_parquet("/home/claude/data_k/k_exv_X.parquet").merge(pd.read_parquet("/home/claude/data_k/k_scen_feats.parquet"), on=["race_id", "car"], how="left")
R = json.load(open("/home/claude/data_k/k_exv_res.json")); BASE = [f for f in ml_ai.FEATS_PRE if f in X2.columns]
NOW = BASE + T2.TK + T2.TS + T2.OF + T2.BS + R["F"] + R["LXF"] + R["VF"]
tr = X2[(X2.ym >= 202501) & (X2.ym <= 202511)]; va = X2[X2.ym == 202512]; tt = X2[X2.yr == "2026"].copy(); tt["half"] = np.where(tt.date < 20260701, "前半", "後半")
print("== 1) 作り直しの安定(乱数だけ変えて3回)")
for seed in (1, 2, 3):
    P = dict(objective="binary", learning_rate=0.03, num_leaves=31, min_data_in_leaf=100, feature_fraction=0.8, bagging_fraction=0.8, bagging_freq=1, lambda_l2=1.0, verbose=-1, num_threads=2, seed=seed)
    m = lgb.train(P, lgb.Dataset(tr[NOW], tr.win), 4000, valid_sets=[lgb.Dataset(va[NOW], va.win)], callbacks=[lgb.early_stopping(150, verbose=False)])
    z = m.predict(tt[NOW], num_iteration=m.best_iteration, raw_score=True); e = np.exp(z - pd.Series(z, index=tt.index).groupby(tt.race_id).transform("max").values)
    p = e / pd.Series(e, index=tt.index).groupby(tt.race_id).transform("sum").values
    zz = np.exp(0.6 * np.log(np.clip(p, 1e-9, 1)) + 0.4 * np.log(tt.sc_win.clip(1e-9))); tt["q"] = zz / pd.Series(zz, index=tt.index).groupby(tt.race_id).transform("sum").values
    f = tt.loc[tt.groupby("race_id").q.idxmax()]; print(f"  乱数{seed}: 本命1着率 前半 {f[f.half=='前半'].win.mean()*100:.2f}% 後半 {f[f.half=='後半'].win.mean()*100:.2f}%", flush=True)
