"""ボート・競輪 共通: 予測精度モデルと回収率モデル。
E: 1行1艇(1車) [rid, who, half, win, top3, p_ai, p3_ai, mk, mk3, +要素]  (mk, mk3 は3連単オッズから作った市場の1着率・3着内率)
O: 3連単の全組 [rid, a, b, c, odds]
前半で作り後半で確認 / 後半で作り前半で確認。"""
import numpy as np, pandas as pd, lightgbm as lgb

P = dict(objective="binary", learning_rate=0.03, num_leaves=31, min_data_in_leaf=300, feature_fraction=0.8,
         bagging_fraction=0.8, bagging_freq=1, lambda_l2=5.0, verbose=-1, num_threads=2, seed=1)


def lg(x): x = np.clip(np.asarray(x, float), 1e-5, 1 - 1e-5); return np.log(x / (1 - x))


def norm(s, g, k=1.0):
    return s / s.groupby(g).transform("sum") * k


def market(O):
    O = O.copy(); O["inv"] = 1 / O.odds
    tot = O.groupby("rid").inv.transform("sum")
    mk = O.groupby(["rid", "a"]).inv.sum() / O.groupby("rid").inv.sum()
    parts = [O.groupby(["rid", k]).inv.sum().rename_axis(["rid", "who"]) for k in "abc"]
    mk3 = pd.concat(parts, axis=1).sum(1) / O.groupby("rid").inv.sum()
    return mk.rename_axis(["rid", "who"]).rename("mk"), mk3.rename("mk3")


def fit_pred(tr, te, feats, tgt, init=None, cat=()):
    it = lg(tr[init]) if init else None
    dt = lgb.Dataset(tr[feats], tr[tgt], init_score=it, categorical_feature=list(cat))
    # 木の本数: 学習側の中で日付の後ろ2割を確かめ用にして決める
    cut = tr.date.quantile(0.8); a, b = tr.date < cut, tr.date >= cut
    da = lgb.Dataset(tr.loc[a, feats], tr.loc[a, tgt], init_score=it[a.values] if init else None, categorical_feature=list(cat))
    db = lgb.Dataset(tr.loc[b, feats], tr.loc[b, tgt], init_score=it[b.values] if init else None, reference=da, categorical_feature=list(cat))
    m = lgb.train(P, da, 3000, valid_sets=[db], callbacks=[lgb.early_stopping(100, verbose=False)])
    nb = max(1, m.best_iteration)
    m = lgb.train(P, dt, int(nb * 1.15) + 1)
    raw = m.predict(te[feats], raw_score=True) + (lg(te[init]) if init else 0)
    return raw, nb


def run(E, O, acc_feats, roi_feats, cat=(), head_ex=None, name=""):
    """戻り: E に acc_win/acc_top3/roi_win/roi_top3(交差で当てた値)を付けたもの、O に各モデルの3連単の確率"""
    E = E.copy()
    for c in ["acc_win", "acc_top3", "roi_win", "roi_top3"]: E[c] = np.nan
    for a, b in [("前半", "後半"), ("後半", "前半")]:
        tr, te = E[E.half == a], E[E.half == b]
        r, n1 = fit_pred(tr, te, acc_feats, "win", cat=cat); E.loc[te.index, "acc_win"] = r
        r, n2 = fit_pred(tr, te, acc_feats, "top3", cat=cat); E.loc[te.index, "acc_top3"] = 1 / (1 + np.exp(-r))
        r, n3 = fit_pred(tr, te, roi_feats, "win", init="mk", cat=cat); E.loc[te.index, "roi_win"] = r
        r, n4 = fit_pred(tr, te, roi_feats, "top3", init="mk3", cat=cat); E.loc[te.index, "roi_top3"] = 1 / (1 + np.exp(-r))
        print(f"  {name} {a}で作る 木の本数 精度{n1}/{n2} 回収{n3}/{n4}", flush=True)
    for c in ["acc_win", "roi_win"]:
        q = 1 / (1 + np.exp(-E[c])); E[c] = q / q.groupby(E.rid).transform("sum")   # 1艇ずつの確率を、レースの合計が1になるように割る
    return E


def harville(O, E, col):
    P_ = E.set_index(["rid", "who"])[col]
    pa = P_.reindex(pd.MultiIndex.from_arrays([O.rid, O.a])).values
    pb = P_.reindex(pd.MultiIndex.from_arrays([O.rid, O.b])).values
    pc = P_.reindex(pd.MultiIndex.from_arrays([O.rid, O.c])).values
    return pa * pb / np.clip(1 - pa, 1e-6, None) * pc / np.clip(1 - pa - pb, 1e-6, None)


def report_hit(E, cols):
    out = []
    E = E.copy(); E["pop"] = E.mk
    for nm, c in cols:
        t = E[E.groupby("rid")[c].rank(ascending=False, method="first") == 1]
        g = t.groupby("half")
        out.append(f"  {nm:14s} " + "  ".join(f"{h}: 1着{g.win.mean()[h]*100:5.1f}% 3着内{g.top3.mean()[h]*100:5.1f}%" for h in ["前半", "後半"]))
    return "\n".join(out)


def ll(E, col, y):
    q = E[col].clip(1e-6, 1 - 1e-6)
    if y == "win":
        w = E[E.win == 1]; return {h: float(-np.log(w[w.half == h][col].clip(1e-6)).mean()) for h in ["前半", "後半"]}
    l = -(E[y] * np.log(q) + (1 - E[y]) * np.log(1 - q)); return {h: float(l[E.half == h].mean()) for h in ["前半", "後半"]}


def bets(O, pcol, mask=None, min_n=150):
    """3連単: 期待値(確率×オッズ)の条件を片方の半年で選び、もう片方で確認。戻り: 行のリスト"""
    O = O if mask is None else O[mask]
    O = O.assign(ev=O[pcol] * O.odds)
    O = O[O.ev >= 1.0]
    O["evr"] = O.groupby("rid").ev.rank(ascending=False, method="first")
    grid = [(th, lo, hi, k) for th in [1.0, 1.2, 1.5, 2.0, 3.0]
            for lo, hi in [(1, 30), (1, 100), (10, 100), (30, 300), (100, 1000), (1, 100000)] for k in [1, 3, 99]]
    def pick(d, th, lo, hi, k):
        return d[(d.ev >= th) & (d.odds >= lo) & (d.odds <= hi) & (d.evr <= k)]
    def st(s):
        nr = s.rid.nunique()
        return dict(n=len(s), races=nr, hit=s.hit.mean() if len(s) else 0, race_hit=s.groupby("rid").hit.max().mean() if nr else 0,
                    roi=(s.hit * s.odds).sum() / len(s) if len(s) else 0)
    out = []
    for a, b in [("前半", "後半"), ("後半", "前半")]:
        A, B = O[O.half == a], O[O.half == b]
        best = None
        for g in grid:
            s = pick(A, *g)
            if len(s) < min_n: continue
            r = st(s)["roi"]
            if best is None or r > best[0]: best = (r, g)
        if best is None: continue
        sa, sb = st(pick(A, *best[1])), st(pick(B, *best[1]))
        out.append(dict(sel=a, chk=b, cond=best[1], **{"選_" + k: v for k, v in sa.items()}, **{"確_" + k: v for k, v in sb.items()}))
    return out


def fmt_bets(rows, label):
    o = []
    for r in rows:
        th, lo, hi, k = r["cond"]
        o.append(f"  {label}: {r['sel']}で選んだ条件(期待値{th}以上・{lo}〜{hi}倍・1レース上位{k if k < 99 else '全部'}) "
                 f"{r['sel']} {r['選_n']}点 回収{r['選_roi']*100:.0f}% → {r['chk']} {r['確_n']}点 {r['確_races']}レース 的中{r['確_hit']*100:.1f}%(レース単位{r['確_race_hit']*100:.1f}%) 回収{r['確_roi']*100:.0f}%")
    return "\n".join(o)
