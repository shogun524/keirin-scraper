"""競輪 展開の読み(12/30)。1着率・3着内率のAI(ml_ai)の前に、出走表だけで「展開」を読んで材料にする。
  展開の材料(手作り): 逃げ力・捲り力、ラインの先頭の逃げ力、先行争い(自力の先頭の数・逃げ力の1番手と2番手の差・もがき合い)、
                     番手・3番手が前の逃げ力の恩恵を受けるか、単騎、ラインの得点差
  展開の読み(1段目のAI。scripts/tenkai2_*.txt):
     決まり手AI   各選手が 逃げ/捲り/差し・マーク で1着になる確率(レース内で合計1)
     勝つラインAI ラインごとに、そのラインから1着が出る確率(レース内で合計1)
     ラインの中   そのラインが勝つとき、ラインの中で誰が1着か
     ワンツー     そのラインで1・2着を独占するか / 3着内に何人入るか
  → 勝つライン × ラインの中で誰か(t_hier2)、このレースは逃げ/捲り/差しのどれで決まりそうか(race_*)など
学習・確認: tools/k_tenkai2.py(2025で学習→2026前半・後半で確認。1着の対数損失 1.4438→1.4355 / 1.4589→1.4437、
            本命の1着率 46.4→46.7% / 45.0→45.5%、3着内1位の3着内率 79.5→79.8% / 79.5→79.8%)
"""
import os
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
TK = ["nige_pow", "mak_pow", "sashi_pow", "jiriki", "front_nige", "front_mak", "nige1", "nige2", "nige_gap", "n_jiriki_lead",
      "my_line_nige_rank", "is_bante", "is_3ban", "is_tanki", "bante_benefit", "sanban_benefit", "mogaki", "mak_vs_mogaki", "line_score_gap"]
TS = ["t_nige", "t_mak", "t_sashi", "t_line", "t_line_rank", "t_win", "t_in", "t_line12", "t_line3", "t_share", "t_hier", "t_hier2",
      "race_nige", "race_mak", "race_sashi", "t_line_top"]
LF = ["size", "fn", "fm", "fs", "ls", "lmx", "lmin", "n1", "n2", "ng", "nj", "nr", "n", "nl", "lf", "lr3", "lr1", "lm", "lm_gap", "lrank", "lmx_gap", "venue", "rc"]
NAMES = ("rider", "line", "inline", "line12", "line3")
# 12/30: 並び順(並び予想の書き順=周回の前から)と主導権AI(誰がB=バックを最初に通過するか。Sも)。答えはKドリームスの結果(tools/kd_result_backfill.py)
OF = ["line_order", "line_order_r", "is_maeuke", "is_last_line"]
BS = ["pB", "pS", "pB_line", "pB_line_rank", "pB_line_other_max", "pB_rank", "pB_bante", "pB_3ban", "pB_self_front", "pS_line", "pB_max"]
_M = {}


def add_tk(X):
    """X: race_id, line_id, lpos, lsize, style, k_*, score, line_sum, line_mean ... → 展開の材料を足す"""
    X = X.copy()
    X["lk"] = X["race_id"].astype(str) + "_" + X["line_id"].astype(int).astype(str)
    tot = (X.k_nige + X.k_makuri + X.k_sashi + X.k_mark).replace(0, np.nan)
    X["nige_pow"] = X.k_nige / tot; X["mak_pow"] = X.k_makuri / tot; X["sashi_pow"] = (X.k_sashi + X.k_mark) / tot
    X["jiriki"] = ((X["style"] == 0) | ((X.nige_pow.fillna(0) + X.mak_pow.fillna(0)) >= 0.5)).astype(int)
    lead = X[X.lpos == 1].copy(); lead["ln"] = lead.nige_pow.fillna(0) * lead.jiriki; lead["lm"] = lead.mak_pow.fillna(0) * lead.jiriki
    X["front_nige"] = X.lk.map(dict(zip(lead.lk, lead.ln))); X["front_mak"] = X.lk.map(dict(zip(lead.lk, lead.lm)))
    X["front_sc"] = X.lk.map(dict(zip(lead.lk, lead.score)))
    srt = lead.sort_values(["race_id", "ln"], ascending=[True, False])
    n1 = srt.groupby("race_id").ln.nth(0); n2 = srt.groupby("race_id").ln.nth(1)
    X["nige1"] = X.race_id.map(dict(zip(srt.loc[n1.index, "race_id"], n1)))
    X["nige2"] = X.race_id.map(dict(zip(srt.loc[n2.index, "race_id"], n2))).fillna(0)
    X["nige_gap"] = X.nige1 - X.nige2
    X["n_jiriki_lead"] = X.race_id.map(lead.groupby("race_id").jiriki.sum())
    X["my_line_nige_rank"] = X.lk.map(dict(zip(lead.lk, lead.groupby("race_id").ln.rank(ascending=False, method="min"))))
    X["is_bante"] = (X.lpos == 2).astype(int); X["is_3ban"] = (X.lpos >= 3).astype(int); X["is_tanki"] = (X.lsize == 1).astype(int)
    X["bante_benefit"] = X.front_nige * X.is_bante
    X["sanban_benefit"] = X.front_nige * X.is_3ban
    X["mogaki"] = (X.nige2 >= 0.3).astype(int) * (X.nige_gap <= 0.15).astype(int)
    X["mak_vs_mogaki"] = X.mak_pow.fillna(0) * X.lpos.eq(1) * X.mogaki
    X["line_score_gap"] = X.line_sum / X.lsize - X.groupby("race_id").line_mean.transform("max")
    return X


def add_order(X):
    X = X.copy()
    X["line_order"] = X.groupby("race_id").line_id.rank(method="dense") - 1
    X["line_order_r"] = X.line_order / (X.n_lines - 1).replace(0, np.nan)
    X["is_maeuke"] = (X.line_order == 0).astype(int); X["is_last_line"] = (X.line_order == X.n_lines - 1).astype(int)
    return X


def bfit(tr, BF, rounds=300):
    import lightgbm as lgb
    PB = dict(objective="binary", learning_rate=0.05, num_leaves=31, min_data_in_leaf=100, feature_fraction=0.8, bagging_fraction=0.8, bagging_freq=1, lambda_l2=1.0, verbose=-1, num_threads=2)
    return {k: lgb.train(PB, lgb.Dataset(tr[BF], tr[k]), rounds) for k in ("isB", "isS")}


def bapply(ap, M, BF):
    o = pd.DataFrame(index=ap.index)
    for k, nm in (("isB", "pB"), ("isS", "pS")):
        q = pd.Series(M[k].predict(ap[BF].astype(float)), index=ap.index); o[nm] = q / q.groupby(ap.race_id).transform("sum")
    o["pB_line"] = o.pB.groupby(ap.lk).transform("sum")
    o["pB_line_rank"] = o.pB_line.groupby(ap.race_id).rank(ascending=False, method="dense")
    Lb = pd.DataFrame({"r": ap.race_id, "lk": ap.lk, "v": o.pB_line}).drop_duplicates("lk")
    oth = {}
    for r, g in Lb.groupby("r"):
        v = g.set_index("lk").v
        for k in v.index: oth[k] = v.drop(k).max() if len(v) > 1 else 0.0
    o["pB_line_other_max"] = ap.lk.map(oth).values
    o["pB_rank"] = o.pB.groupby(ap.race_id).rank(ascending=False, method="min")
    o["pB_bante"] = o.pB_line * ap.is_bante.values; o["pB_3ban"] = o.pB_line * ap.is_3ban.values
    o["pB_self_front"] = o.pB * (ap.lpos.values == 1)
    o["pS_line"] = o.pS.groupby(ap.lk).transform("sum")
    o["pB_max"] = o.pB.groupby(ap.race_id).transform("max")
    return o[BS]


def lines(D):
    agg = dict(size=("lsize", "first"), fn=("front_nige", "first"), fm=("front_mak", "first"), fs=("front_sc", "first"),
               ls=("score", "sum"), lmx=("score", "max"), lmin=("score", "min"), n1=("nige1", "first"), n2=("nige2", "first"), ng=("nige_gap", "first"),
               nj=("n_jiriki_lead", "first"), nr=("my_line_nige_rank", "first"), n=("n", "first"), nl=("n_lines", "first"), lf=("form_t3", "mean"),
               lr3=("r3", "mean"), lr1=("r1", "max"), venue=("venue", "first"), rc=("race_cls", "first"))
    if "win" in D:
        agg["w"] = ("win", "max")
    L = D.groupby(["race_id", "lk"]).agg(**agg).reset_index()
    L["lm"] = L.ls / L["size"]; L["lm_gap"] = L.lm - L.groupby("race_id").lm.transform("max"); L["lrank"] = L.groupby("race_id").ls.rank(ascending=False)
    L["lmx_gap"] = L.lmx - L.groupby("race_id").lmx.transform("max")
    return L


def fit(tr, RF, rounds=(400, 400, 300, 300, 300)):
    """tr: 結果つき(win, finish, ky=1着の決まり手 0/1逃/2捲/3差マ)。→ {名前: モデル}"""
    import lightgbm as lgb
    PM = dict(objective="multiclass", num_class=4, learning_rate=0.05, num_leaves=31, min_data_in_leaf=200, feature_fraction=0.8, bagging_fraction=0.8, bagging_freq=1, lambda_l2=1.0, verbose=-1, num_threads=2)
    PB = dict(PM, objective="binary"); PB.pop("num_class")
    M = {"rider": lgb.train(PM, lgb.Dataset(tr[RF], tr.ky), rounds[0])}
    Lt = lines(tr)
    M["line"] = lgb.train(PB, lgb.Dataset(Lt[LF], Lt.w), rounds[1])
    trw = tr[tr.lk.map(Lt.set_index("lk").w) == 1]
    M["inline"] = lgb.train(PB, lgb.Dataset(trw[RF], trw.win), rounds[2])
    t2 = tr.assign(_t2=(tr.finish <= 2).astype(int), _t3=(tr.finish <= 3).astype(int)).groupby("lk").agg(_t2=("_t2", "sum"), _t3=("_t3", "sum"))
    Lt["y12"] = (Lt.lk.map(t2._t2) >= 2).astype(int); Lt["y3"] = Lt.lk.map(t2._t3).fillna(0)
    M["line12"] = lgb.train(PB, lgb.Dataset(Lt[LF], Lt.y12), rounds[3])
    M["line3"] = lgb.train(dict(PB, objective="poisson"), lgb.Dataset(Lt[LF], Lt.y3), rounds[4])
    return M


def apply(ap, M, RF):
    """ap: add_tk 済み → 展開の読み(TS)の DataFrame(ap と同じ index)"""
    Z = M["rider"].predict(ap[RF].astype(float)); W = Z[:, 1:]
    s = pd.Series(W.sum(1), index=ap.index).groupby(ap.race_id).transform("sum").values
    out = pd.DataFrame(W / s[:, None], columns=["t_nige", "t_mak", "t_sashi"], index=ap.index)
    La = lines(ap)
    La["pl"] = M["line"].predict(La[LF].astype(float)); La["pl"] = La.pl / La.groupby("race_id").pl.transform("sum")
    out["t_line"] = ap.lk.map(dict(zip(La.lk, La.pl))).values
    out["t_line_rank"] = ap.lk.map(dict(zip(La.lk, La.groupby("race_id").pl.rank(ascending=False, method="min")))).values
    out["t_win"] = out[["t_nige", "t_mak", "t_sashi"]].sum(1)
    qi = pd.Series(M["inline"].predict(ap[RF].astype(float)), index=ap.index); out["t_in"] = (qi / qi.groupby(ap.lk).transform("sum")).values
    La["p12"] = M["line12"].predict(La[LF].astype(float)); La["e3"] = M["line3"].predict(La[LF].astype(float))
    out["t_line12"] = ap.lk.map(dict(zip(La.lk, La.p12))).values; out["t_line3"] = ap.lk.map(dict(zip(La.lk, La.e3))).values
    out["t_share"] = out.t_win / pd.Series(out.t_win.values, index=ap.index).groupby(ap.lk).transform("sum").values
    out["t_hier"] = out.t_line * out.t_share
    out["t_hier2"] = out.t_line * out.t_in
    g = pd.DataFrame({"r": ap.race_id.values, "n": out.t_nige.values, "m": out.t_mak.values, "s": out.t_sashi.values}).groupby("r")
    for c, k in (("n", "race_nige"), ("m", "race_mak"), ("s", "race_sashi")):
        out[k] = ap.race_id.map(g[c].sum()).values
    out["t_line_top"] = ap.race_id.map(pd.Series(out.t_line.values, index=ap.index).groupby(ap.race_id).max()).values
    return out[TS]


def save(M, RF, MB=None):
    import json
    if MB is not None:
        for k in ("isB", "isS"):
            MB[k].save_model(os.path.join(HERE, f"tenkai2_{k}.txt"))
    for k in NAMES:
        M[k].save_model(os.path.join(HERE, f"tenkai2_{k}.txt"))
    json.dump(RF, open(os.path.join(HERE, "tenkai2_rf.json"), "w"))


def load():
    if "M" not in _M:
        import json
        import lightgbm as lgb
        try:
            _M["M"] = {k: lgb.Booster(model_file=os.path.join(HERE, f"tenkai2_{k}.txt")) for k in NAMES}
            _M["RF"] = json.load(open(os.path.join(HERE, "tenkai2_rf.json")))
            _M["MB"] = {k: lgb.Booster(model_file=os.path.join(HERE, f"tenkai2_{k}.txt")) for k in ("isB", "isS")} if os.path.exists(os.path.join(HERE, "tenkai2_isB.txt")) else None
        except Exception:  # noqa: BLE001
            _M["M"] = None
    return _M["M"], _M.get("RF")


def add_live(D):
    """予想のとき: ml_ai.features の D(1レース分)に 展開の材料・展開の読み・並び順・主導権 を足す。モデルが無ければ NaN"""
    D = D.copy()
    D["race_id"] = "r"
    X = add_order(add_tk(D))
    M, RF = load()
    for c in TK + OF:
        D[c] = X[c].values
    if M is None:
        for c in TS + BS:
            D[c] = np.nan
        return D
    for c in RF:
        if c not in X:
            X[c] = np.nan
    T = apply(X, M, RF)
    for c in TS:
        D[c] = T[c].values
    MB = _M.get("MB")
    if MB is not None:
        B = bapply(X, MB, RF + OF)
        for c in BS:
            D[c] = B[c].values
    else:
        for c in BS:
            D[c] = np.nan
    return D


# 12/30夜: EXデータのライン単位(展開): 自分のラインの先頭のちぎり率・番手のちぎられ率・先頭/番手の位置別成績
LXF = ["ln_front_chigiri", "ln_bante_chigirare", "ln_front_pos_wd", "ln_bante_pos_t3d", "my_front_chigiri_x", "my_bante_chigirare_x"]


def add_ex_line(X):
    X = X.copy()
    if "lk" not in X:
        X["lk"] = X["race_id"].astype(str) + "_" + X["line_id"].astype(int).astype(str)
    for c in ("ex_chigiri", "ex_chigirare", "ex_pos_wd", "ex_pos_t3d"):
        if c not in X: X[c] = np.nan
    lead = X[X.lpos == 1].drop_duplicates("lk").set_index("lk"); ban = X[X.lpos == 2].drop_duplicates("lk").set_index("lk")
    X["ln_front_chigiri"] = X.lk.map(lead.ex_chigiri); X["ln_bante_chigirare"] = X.lk.map(ban.ex_chigirare)
    X["ln_front_pos_wd"] = X.lk.map(lead.ex_pos_wd); X["ln_bante_pos_t3d"] = X.lk.map(ban.ex_pos_t3d)
    X["my_front_chigiri_x"] = X.ln_front_chigiri * (X.lpos == 2).astype(int)
    X["my_bante_chigirare_x"] = X.ln_bante_chigirare * (X.lpos == 1)
    return X
