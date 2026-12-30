"""競輪 展開シナリオAI(12/30夜)。展開を「Sを取るライン(前受け)」×「Bを取るライン(主導権)」の組み合わせで何通りも考える。
  P(S=ラインa)              … 主導権AIの S(tenkai2 の pS をライン合計)
  P(B=ラインb | S=a)        … Sのラインを答えとして与えて学習した「Bを取るか」(scen_B.txt)
  P(1着・3着内 | S=a, B=b)  … SとBのラインを答えとして与えて学習(scen_W.txt / scen_3.txt)
  シナリオAIの1着率 = Σ P(a) P(b|a) P(1着|a,b)
シナリオの型: 前受け先行(SのラインがそのままBも) / 押えて先行(SのラインをBのラインが押さえる) / 後ろから叩く(Bが最後方のライン)
答え: Kドリームスの結果のS/B(2025〜2026、約5.1万レース)。確認(tools/k_scen.py・半年ごとの当て合い、2026前半/後半):
  今のAIと 1着率は 0.6:0.4 で掛け合わせ(幾何平均)、3着内率は 0.6:0.4 で平均 → 1着の対数損失 1.4222→1.4130 / 1.4291→1.4229、
  本命の1着率 46.90→46.84% / 45.70→45.82%、3着内1位の3着内率 80.30→80.43% / 79.95→80.16%
"""
import os
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
ALPHA = 0.6   # 今のAIの重み(残りがシナリオAI)
_M = {}
TYPES = ("前受け先行", "押えて先行", "後ろから叩く")


def stype(a, b, nl):
    return TYPES[0] if a == b else (TYPES[2] if b == nl - 1 else TYPES[1])


def cond(D, a, b=None):
    o = pd.DataFrame(index=D.index)
    o["c_myS"] = (D.line_order == a).astype(float); o["c_Sord"] = a
    o["c_rel_S"] = D.line_order - a
    if b is not None:
        o["c_myB"] = (D.line_order == b).astype(float); o["c_Bord"] = b
        o["c_rel_B"] = D.line_order - b; o["c_SB_same"] = (np.asarray(a) == np.asarray(b)).astype(float) * np.ones(len(D))
        o["c_Blast"] = (np.asarray(b) == D.n_lines - 1).astype(float)
        o["c_myB_pos"] = o.c_myB * D.lpos; o["c_behindB"] = (o.c_rel_B == 1).astype(float)
    return o


def fit(tr, RF, rounds=300):
    import lightgbm as lgb
    PB = dict(objective="binary", learning_rate=0.05, num_leaves=31, min_data_in_leaf=100, feature_fraction=0.8, bagging_fraction=0.8, bagging_freq=1, lambda_l2=1.0, verbose=-1, num_threads=2)
    tr = tr[tr.Sline.notna()]
    c1 = cond(tr, tr.Sline.values); c2 = cond(tr, tr.Sline.values, tr.Bline.values)
    return (lgb.train(PB, lgb.Dataset(pd.concat([tr[RF], c1], axis=1), tr.isB), rounds),
            lgb.train(PB, lgb.Dataset(pd.concat([tr[RF], c2], axis=1), tr.win), rounds),
            lgb.train(PB, lgb.Dataset(pd.concat([tr[RF], c2], axis=1), tr.top3), rounds))


def apply(ap, M, RF, detail=False):
    """→ (選手ごとの sc_win・sc_top3, シナリオの一覧[race_id, S, B, p, 上位3人])"""
    mB, mW, m3 = M
    out_w = pd.Series(0.0, index=ap.index); out_3 = pd.Series(0.0, index=ap.index); SC = []
    pSl = ap.groupby(["race_id", "line_order"]).pS.sum()
    nl_max = int(ap.n_lines.max()); PBa = {}
    for a in range(nl_max):
        ok = ap.n_lines > a
        if not ok.any(): continue
        D = ap[ok]; q = pd.Series(mB.predict(pd.concat([D[RF], cond(D, a)], axis=1).astype(float)), index=D.index)
        q = q / q.groupby(D.race_id).transform("sum")
        PBa[a] = q.groupby([D.race_id, D.line_order]).sum()
    for a in PBa:
        for b in range(nl_max):
            ok = ap.n_lines > max(a, b)
            if not ok.any(): continue
            D = ap[ok]
            w = pd.Series(list(zip(D.race_id, [a] * len(D)))).map(pSl).fillna(0).values * pd.Series(list(zip(D.race_id, [b] * len(D)))).map(PBa[a]).fillna(0).values
            Xc = pd.concat([D[RF], cond(D, a, b)], axis=1).astype(float)
            zw = mW.predict(Xc, raw_score=True); e = np.exp(zw - pd.Series(zw, index=D.index).groupby(D.race_id).transform("max").values)
            pw = e / pd.Series(e, index=D.index).groupby(D.race_id).transform("sum").values
            q3 = m3.predict(Xc); q3 = q3 * D.n.clip(upper=3).values / pd.Series(q3, index=D.index).groupby(D.race_id).transform("sum").values
            out_w.loc[D.index] += w * pw; out_3.loc[D.index] += w * q3
            if detail:
                g = pd.DataFrame({"r": D.race_id.values, "car": D.car.values, "w": w, "pw": pw})
                for r, x in g.groupby("r"):
                    x = x.sort_values("pw", ascending=False)
                    SC.append(dict(race_id=r, S=a, B=b, p=float(x.w.iloc[0]), top=[[int(c), round(float(v), 3)] for c, v in zip(x.car[:3], x.pw[:3])]))
    tw = out_w.groupby(ap.race_id).transform("sum"); t3 = out_3.groupby(ap.race_id).transform("sum")
    return pd.DataFrame({"sc_win": out_w / tw, "sc_top3": out_3 / t3 * ap.n.clip(upper=3)}, index=ap.index), SC


def save(M):
    for k, m in zip(("B", "W", "3"), M):
        m.save_model(os.path.join(HERE, f"scen_{k}.txt"))


def load():
    if "M" not in _M:
        import lightgbm as lgb
        try:
            _M["M"] = tuple(lgb.Booster(model_file=os.path.join(HERE, f"scen_{k}.txt")) for k in ("B", "W", "3"))
        except Exception:  # noqa: BLE001
            _M["M"] = None
    return _M["M"]


def live(D):
    """D: tenkai2.add_live 済みの1レース(race_id='r'、TK・OF・pS あり) → (sc_win, sc_top3 の Series(Dのindex), シナリオ一覧(起こりやすい順))"""
    M = load()
    if M is None or "pS" not in D or D["pS"].isna().all():
        return None, None, None
    import tenkai2
    RF = tenkai2.load()[1] + tenkai2.OF
    for c in RF:
        if c not in D: D[c] = np.nan
    o, SC = apply(D, M, RF, detail=True)
    nl = int(D.n_lines.iloc[0])
    lines = {int(k): [int(c) for c in g.sort_values("lpos").car] for k, g in D.groupby("line_order")}
    tot = sum(s["p"] for s in SC) or 1
    SC = sorted([dict(s, p=s["p"] / tot, type=stype(s["S"], s["B"], nl), Sl=lines.get(s["S"]), Bl=lines.get(s["B"])) for s in SC], key=lambda s: -s["p"])
    return o["sc_win"], o["sc_top3"], SC
