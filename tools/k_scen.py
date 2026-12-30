"""12/30夜: 展開シナリオAI。展開を「Sを取るライン(前受け)」×「Bを取るライン(主導権)」の組み合わせで何通りも考え、
シナリオごとの起こりやすさと、そのシナリオでの1着率・3着内率を出して、全部を足し合わせる。
  P(S=ラインa)              … 主導権AIの S(tenkai2 の pS を ライン合計)
  P(B=ラインb | S=a)        … Sのラインを答えとして与えて学習した「Bを取るか」
  P(1着・3着内 | S=a, B=b)  … SとBのラインを答えとして与えて学習
  1着率 = Σ P(a) P(b|a) P(1着|a,b)
シナリオの型: 前受け先行(S=B) / 押えて先行(BがSより後ろ・最後方ではない) / 後ろから叩く(Bが最後方)
答え: Kドリームスの結果のS/B(2025〜2026)。半年ごと4つに分けて当て合い(ほかの3つで学習→残りを予想)"""
import sys, json, numpy as np, pandas as pd, lightgbm as lgb
sys.path.insert(0, "/home/claude/keirin-scraper/scripts"); import ml_ai, tenkai2 as T2
X = pd.read_parquet("/home/claude/data_k/k_exv_X.parquet")
lab = X.isB.notna() & X.race_id.map(X.groupby("race_id").isB.sum() == 1)
X["Sline"] = X.race_id.map(X[X.isS == 1].drop_duplicates("race_id").set_index("race_id").line_order)
X["Bline"] = X.race_id.map(X[X.isB == 1].drop_duplicates("race_id").set_index("race_id").line_order)
BASE = [f for f in ml_ai.FEATS_PRE if f in X.columns]; RF = BASE + T2.TK + T2.OF
def cond(D, a, b=None):
    """シナリオ(Sのラインの順番 a、Bのラインの順番 b)の材料"""
    o = pd.DataFrame(index=D.index)
    o["c_myS"] = (D.line_order == a).astype(float); o["c_Sord"] = float(a) if np.isscalar(a) else a
    o["c_rel_S"] = D.line_order - a
    if b is not None:
        o["c_myB"] = (D.line_order == b).astype(float); o["c_Bord"] = b
        o["c_rel_B"] = D.line_order - b; o["c_SB_same"] = (np.asarray(a) == np.asarray(b)).astype(float) * np.ones(len(D))
        o["c_Blast"] = (np.asarray(b) == D.n_lines - 1).astype(float)
        o["c_myB_pos"] = o.c_myB * D.lpos; o["c_behindB"] = (o.c_rel_B == 1).astype(float)
    return o
CB = ["c_myS", "c_Sord", "c_rel_S"]; CW = CB + ["c_myB", "c_Bord", "c_rel_B", "c_SB_same", "c_Blast", "c_myB_pos", "c_behindB"]
PB = dict(objective="binary", learning_rate=0.05, num_leaves=31, min_data_in_leaf=100, feature_fraction=0.8, bagging_fraction=0.8, bagging_freq=1, lambda_l2=1.0, verbose=-1, num_threads=2)
def fit(tr):
    tr = tr[tr.Sline.notna()]
    c1 = cond(tr, tr.Sline.values); c2 = cond(tr, tr.Sline.values, tr.Bline.values)
    mB = lgb.train(PB, lgb.Dataset(pd.concat([tr[RF], c1], axis=1), tr.isB), 300)
    mW = lgb.train(PB, lgb.Dataset(pd.concat([tr[RF], c2], axis=1), tr.win), 300)
    m3 = lgb.train(PB, lgb.Dataset(pd.concat([tr[RF], c2], axis=1), tr.top3), 300)
    return mB, mW, m3
def apply(ap, M, keep=4):
    """→ 選手ごとの シナリオを足し合わせた 1着率・3着内率、レースごとの上位シナリオ"""
    mB, mW, m3 = M
    out_w = pd.Series(0.0, index=ap.index); out_3 = pd.Series(0.0, index=ap.index); SC = []
    # Sのライン: 主導権AIの pS をライン合計
    pSl = ap.groupby(["race_id", "line_order"]).pS.sum()
    R = ap.race_id
    nl_max = int(ap.n_lines.max())
    PBa = {}
    for a in range(nl_max):
        ok = ap.n_lines > a
        if not ok.any(): continue
        D = ap[ok]; q = pd.Series(mB.predict(pd.concat([D[RF], cond(D, a)], axis=1)), index=D.index)
        q = q / q.groupby(D.race_id).transform("sum")
        PBa[a] = q.groupby([D.race_id, D.line_order]).sum()
    for a in range(nl_max):
        if a not in PBa: continue
        for b in range(nl_max):
            ok = (ap.n_lines > max(a, b))
            if not ok.any(): continue
            D = ap[ok]
            ps = pd.Series(list(zip(D.race_id, [a] * len(D)))).map(pSl).fillna(0).values
            pb = pd.Series(list(zip(D.race_id, [b] * len(D)))).map(PBa[a]).fillna(0).values
            w = ps * pb
            Xc = pd.concat([D[RF], cond(D, a, b)], axis=1)
            zw = mW.predict(Xc, raw_score=True); e = np.exp(zw - pd.Series(zw, index=D.index).groupby(D.race_id).transform("max").values)
            pw = e / pd.Series(e, index=D.index).groupby(D.race_id).transform("sum").values
            q3 = mW.predict(Xc) * 0 + m3.predict(Xc); q3 = q3 * D.n.clip(upper=3).values / pd.Series(q3, index=D.index).groupby(D.race_id).transform("sum").values
            out_w.loc[D.index] += w * pw; out_3.loc[D.index] += w * q3
            g = pd.DataFrame({"r": D.race_id.values, "car": D.car.values, "w": w, "pw": pw})
            top = g.loc[g.groupby("r").pw.idxmax()]
            SC.append(pd.DataFrame({"race_id": top.r.values, "S": a, "B": b, "p": top.w.values, "top_car": top.car.values, "top_pw": top.pw.values}))
    tw = out_w.groupby(R).transform("sum"); t3 = out_3.groupby(R).transform("sum")
    return pd.DataFrame({"sc_win": out_w / tw, "sc_top3": out_3 / t3 * ap.n.clip(upper=3)}, index=ap.index), pd.concat(SC)
L = X[lab]
HB = (X.date // 100 % 100 > 6).astype(int) + 2 * (X.yr == "2026").astype(int)
parts, scs = [], []
for k in range(4):
    M = fit(L[HB[L.index] != k]); o, sc = apply(X[HB == k], M); parts.append(o); scs.append(sc); print("fold", k, flush=True)
X = pd.concat([X, pd.concat(parts).reindex(X.index)], axis=1)
pd.concat(scs).to_parquet("/home/claude/data_k/k_scen_sc.parquet")
X[["race_id", "car", "sc_win", "sc_top3"]].to_parquet("/home/claude/data_k/k_scen_feats.parquet")
# シナリオAIだけの当たり(2026)
te = X[X.yr == "2026"].copy(); te["half"] = np.where(te.date < 20260701, "前半", "後半")
for h, d in te.groupby("half"):
    top = d.loc[d.groupby("race_id").sc_win.idxmax()]; print(h, "シナリオAIだけの本命1着率", round(top.win.mean() * 100, 2), "1着LL", round(-np.log(d[d.win == 1].sc_win.clip(1e-6)).mean(), 4))
