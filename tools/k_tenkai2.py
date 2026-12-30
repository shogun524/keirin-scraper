"""12/30: 競輪AIに「展開」を読ませる実験。
1段目(展開を読む): 出走表だけで
   - 選手ごとに「逃げ/捲り/差し・マークで1着になる確率」(決まり手AI)
   - ラインごとに「このラインから1着が出る確率」(勝つラインAI)
   - 先行争い(自力の先頭が何人いるか・逃げ力の1番手と2番手の差)、番手・3番手が前の逃げ力の恩恵を受けるか など
 2025年の分は前半・後半で互いに当て合い(自分の学習に使っていない予想)、2026年は2025年全部で学習したもので予想
2段目(1着率・3着内率): 今の材料 + 1段目の展開の読み。2025/1〜11で学習、2025/12で止めどころ、2026(前半・後半)で確認
"""
import sys, json, numpy as np, pandas as pd, lightgbm as lgb
sys.path.insert(0, "/home/claude/keirin-scraper/scripts"); import ml_ai
X = pd.read_parquet("/home/claude/data_k/kx.parquet")
X = X[X.finish.notna()].copy()
X["win"] = (X.finish == 1).astype(int); X["top3"] = (X.finish <= 3).astype(int)
X["ym"] = X.date // 100
KM = {"逃": 1, "捲": 2, "差": 3, "マ": 3}
X["ky"] = np.where(X.finish == 1, X.factor.map(KM).fillna(0), 0).astype(int)
X["lk"] = X.race_id + "_" + X.line_id.astype(int).astype(str)
# ---- 展開の材料(手作り)
tot = (X.k_nige + X.k_makuri + X.k_sashi + X.k_mark).replace(0, np.nan)
X["nige_pow"] = X.k_nige / tot; X["mak_pow"] = X.k_makuri / tot; X["sashi_pow"] = (X.k_sashi + X.k_mark) / tot
X["jiriki"] = ((X["style"] == 0) | ((X.nige_pow.fillna(0) + X.mak_pow.fillna(0)) >= 0.5)).astype(int)
lead = X[X.lpos == 1].copy(); lead["ln"] = lead.nige_pow.fillna(0) * lead.jiriki; lead["lm"] = lead.mak_pow.fillna(0) * lead.jiriki
X["front_nige"] = X.lk.map(dict(zip(lead.lk, lead.ln))); X["front_mak"] = X.lk.map(dict(zip(lead.lk, lead.lm)))
X["front_sc"] = X.lk.map(dict(zip(lead.lk, lead.score)))
srt = lead.sort_values(["race_id", "ln"], ascending=[True, False])
n1 = srt.groupby("race_id").ln.nth(0); n2 = srt.groupby("race_id").ln.nth(1)
X["nige1"] = X.race_id.map(dict(zip(srt.loc[n1.index, "race_id"], n1))); X["nige2"] = X.race_id.map(dict(zip(srt.loc[n2.index, "race_id"], n2))).fillna(0)
X["nige_gap"] = X.nige1 - X.nige2                                   # 先行争い: 小さいほどもがき合い
X["n_jiriki_lead"] = X.race_id.map(lead.groupby("race_id").jiriki.sum())   # 自力の先頭の数
X["my_line_nige_rank"] = X.lk.map(dict(zip(lead.lk, lead.groupby("race_id").ln.rank(ascending=False, method="min"))))
X["is_bante"] = (X.lpos == 2).astype(int); X["is_3ban"] = (X.lpos >= 3).astype(int); X["is_tanki"] = (X.lsize == 1).astype(int)
X["bante_benefit"] = X.front_nige * X.is_bante                      # 番手: 前が逃げる力
X["sanban_benefit"] = X.front_nige * X.is_3ban
X["mogaki"] = (X.nige2 >= 0.3).astype(int) * (X.nige_gap <= 0.15).astype(int)   # 強い先行が2人いて力が近い
X["mak_vs_mogaki"] = X.mak_pow.fillna(0) * X.lpos.eq(1) * X.mogaki
X["line_score_gap"] = X.line_sum / X.lsize - X.groupby("race_id").line_mean.transform("max")
TK = ["nige_pow", "mak_pow", "sashi_pow", "jiriki", "front_nige", "front_mak", "nige1", "nige2", "nige_gap", "n_jiriki_lead",
      "my_line_nige_rank", "is_bante", "is_3ban", "is_tanki", "bante_benefit", "sanban_benefit", "mogaki", "mak_vs_mogaki", "line_score_gap"]
BASE = [f for f in ml_ai.FEATS_PRE if f in X.columns]
PM = dict(objective="multiclass", num_class=4, learning_rate=0.05, num_leaves=31, min_data_in_leaf=200, feature_fraction=0.8, bagging_fraction=0.8, bagging_freq=1, lambda_l2=1.0, verbose=-1, num_threads=2)
PB = dict(objective="binary", learning_rate=0.05, num_leaves=31, min_data_in_leaf=200, feature_fraction=0.8, bagging_fraction=0.8, bagging_freq=1, lambda_l2=1.0, verbose=-1, num_threads=2)
RF = BASE + TK
assert len(set(RF)) == len(RF), [c for c in RF if RF.count(c) > 1]
# ラインの表
def lines(D):
    L = D.groupby(["race_id", "lk"]).agg(size=("lsize", "first"), fn=("front_nige", "first"), fm=("front_mak", "first"), fs=("front_sc", "first"),
        ls=("score", "sum"), lmx=("score", "max"), lmin=("score", "min"), n1=("nige1", "first"), n2=("nige2", "first"), ng=("nige_gap", "first"),
        nj=("n_jiriki_lead", "first"), nr=("my_line_nige_rank", "first"), n=("n", "first"), nl=("n_lines", "first"), lf=("form_t3", "mean"),
        lr3=("r3", "mean"), lr1=("r1", "max"), w=("win", "max"), ym=("ym", "first"), venue=("venue", "first"), rc=("race_cls", "first")).reset_index()
    L["lm"] = L.ls / L["size"]; L["lm_gap"] = L.lm - L.groupby("race_id").lm.transform("max"); L["lrank"] = L.groupby("race_id").ls.rank(ascending=False)
    L["lmx_gap"] = L.lmx - L.groupby("race_id").lmx.transform("max")
    return L
LF = ["size", "fn", "fm", "fs", "ls", "lmx", "lmin", "n1", "n2", "ng", "nj", "nr", "n", "nl", "lf", "lr3", "lr1", "lm", "lm_gap", "lrank", "lmx_gap", "venue", "rc"]
def stage1(tr, ap):
    """tr で学習 → ap に 展開の読み を付ける"""
    m = lgb.train(PM, lgb.Dataset(tr[RF], tr.ky), 400)
    Z = m.predict(ap[RF]); W = Z[:, 1:]; s = pd.Series(W.sum(1), index=ap.index).groupby(ap.race_id).transform("sum").values
    out = pd.DataFrame(W / s[:, None], columns=["t_nige", "t_mak", "t_sashi"], index=ap.index)
    Lt, La = lines(tr), lines(ap)
    ml = lgb.train(PB, lgb.Dataset(Lt[LF], Lt.w), 400)
    La["pl"] = ml.predict(La[LF]); La["pl"] = La.pl / La.groupby("race_id").pl.transform("sum")
    out["t_line"] = ap.lk.map(dict(zip(La.lk, La.pl))).values
    out["t_line_rank"] = ap.lk.map(dict(zip(La.lk, La.groupby("race_id").pl.rank(ascending=False, method="min")))).values
    out["t_win"] = out[["t_nige", "t_mak", "t_sashi"]].sum(1)
    # 12/30 v2: ラインの中で誰が勝つか(勝ったラインの選手だけで学習)・ラインのワンツー・ラインから3着内に何人
    trw = tr[tr.lk.map(Lt.set_index("lk").w) == 1]
    mi = lgb.train(PB, lgb.Dataset(trw[RF], trw.win), 300)
    qi = pd.Series(mi.predict(ap[RF]), index=ap.index); out["t_in"] = (qi / qi.groupby(ap.lk).transform("sum")).values
    t2 = tr.assign(_t2=(tr.finish <= 2).astype(int), _t3=(tr.finish <= 3).astype(int)).groupby("lk").agg(_t2=("_t2", "sum"), _t3=("_t3", "sum"))
    Lt["y12"] = (Lt.lk.map(t2._t2) >= 2).astype(int); Lt["y3"] = Lt.lk.map(t2._t3).fillna(0)
    m12 = lgb.train(PB, lgb.Dataset(Lt[LF], Lt.y12), 300); m3 = lgb.train(dict(PB, objective="poisson"), lgb.Dataset(Lt[LF], Lt.y3), 300)
    La["p12"] = m12.predict(La[LF]); La["e3"] = m3.predict(La[LF])
    out["t_line12"] = ap.lk.map(dict(zip(La.lk, La.p12))).values; out["t_line3"] = ap.lk.map(dict(zip(La.lk, La.e3))).values
    out["t_share"] = out.t_win / pd.Series(out.t_win.values, index=ap.index).groupby(ap.lk).transform("sum").values   # ラインの中での取り分
    out["t_hier"] = out.t_line * out.t_share
    out["t_hier2"] = out.t_line * out.t_in                                      # 勝つライン × ラインの中で誰か
    g = pd.DataFrame({"r": ap.race_id.values, "n": out.t_nige.values, "m": out.t_mak.values, "s": out.t_sashi.values}).groupby("r")
    for c, k in (("n", "race_nige"), ("m", "race_mak"), ("s", "race_sashi")): out[k] = ap.race_id.map(g[c].sum()).values   # このレースは逃げ/捲り/差しで決まりそうか
    out["t_line_top"] = ap.race_id.map(pd.Series(out.t_line.values, index=ap.index).groupby(ap.race_id).max()).values
    return out
y25 = X.yr == "2025"; h1 = X.date < 20250701
T1 = []
for a, b in ((y25 & h1, y25 & ~h1), (y25 & ~h1, y25 & h1)):
    T1.append(stage1(X[a], X[b]))
T1.append(stage1(X[y25], X[~y25]))
T1 = pd.concat(T1).reindex(X.index)
TS = list(T1.columns); X = pd.concat([X, T1], axis=1)
print("1段目できた", TS, flush=True)
# ---- 2段目
P = dict(objective="binary", learning_rate=0.03, num_leaves=31, min_data_in_leaf=100, feature_fraction=0.8, bagging_fraction=0.8, bagging_freq=1, lambda_l2=1.0, verbose=-1, num_threads=2)
tr = X[(X.ym >= 202501) & (X.ym <= 202511)]; va = X[X.ym == 202512]; te = X[X.yr == "2026"].copy()
VARS = {"今のAI": BASE, "+展開の材料+展開の読み(v2)": BASE + TK + TS}
res = {}
for nm, F in VARS.items():
    for tg in ("win", "top3"):
        m = lgb.train(P, lgb.Dataset(tr[F], tr[tg]), 4000, valid_sets=[lgb.Dataset(va[F], va[tg])], callbacks=[lgb.early_stopping(150, verbose=False)])
        z = m.predict(te[F], num_iteration=m.best_iteration, raw_score=True)
        if tg == "win":
            e = np.exp(z - pd.Series(z, index=te.index).groupby(te.race_id).transform("max").values); p = e / pd.Series(e, index=te.index).groupby(te.race_id).transform("sum").values
        else:
            q = 1 / (1 + np.exp(-z)); p = q * te.n.clip(upper=3).values / pd.Series(q, index=te.index).groupby(te.race_id).transform("sum").values
        te[f"p_{tg}_{nm}"] = p; res.setdefault(nm, {})[tg] = m.best_iteration
    print(nm, res[nm], flush=True)
te.to_parquet("/home/claude/data_k/k_tenkai2b_te.parquet")
json.dump(dict(res=res, TK=TK, TS=TS, BASE=BASE), open("/home/claude/data_k/k_tenkai2b_res.json", "w"), ensure_ascii=False)
