"""12/30夜: オッズを入れたあとの3着内率の補正(top3_fix)。市場の3着内率(確定3連単オッズから、その車を含む目の 1/オッズ の合計)を出発点に、
新しいAIの3着内率・1着率と出走表の材料で上げ下げを学ぶ(win_fix の3着内版)。AIの数字は2026年の当て合いのもの。
2026前半で学習→後半で確認 / その逆。--save で2026年全部で学習して scripts/top3_fix.txt"""
import sys, json, gzip, numpy as np, pandas as pd, lightgbm as lgb
sys.path.insert(0, "scripts"); import win_fix
T = pd.read_parquet("/home/claude/data_k/k_winfix2_T.parquet")
m3 = {}
for l in gzip.open("data/wt_odds.jsonl.gz", "rt"):
    d = json.loads(l); o = d["odds"] if isinstance(d["odds"], dict) else json.loads(d["odds"])
    inv = {}; tot = 0
    for k, v, *_ in o.get("3連単", []):
        if v:
            tot += 1 / float(v)
            for c in k.split("."): inv[int(c)] = inv.get(int(c), 0) + 1 / float(v)
    if tot: m3.update({(d["race_id"], c): v / tot for c, v in inv.items()})
T["mk3"] = [m3.get((r, int(c)), np.nan) for r, c in zip(T.race_id, T.car)]
T = T[T.groupby("race_id").mk3.transform(lambda s: s.notna().all())].copy()
T["lmk3"] = np.log(T.mk3.clip(1e-4)); T["lp3"] = np.log(T.p3.clip(1e-4)); T["p3_mk3"] = T.lp3 - T.lmk3
T["mk3_rk"] = T.groupby("race_id").mk3.rank(ascending=False)
F = win_fix.F + ["lmk3", "lp3", "p3_mk3", "mk3_rk"]
P = dict(objective="binary", learning_rate=0.02, num_leaves=15, min_data_in_leaf=300, feature_fraction=0.7, bagging_fraction=0.8, bagging_freq=1, lambda_l2=5, verbose=-1, num_threads=2)
lo = lambda x: np.log(x.clip(1e-4, .999) / (1 - x.clip(1e-4, .999)))
def pred(m, d):
    z = m.predict(d[F].astype(float), raw_score=True) + lo(d.mk3); q = pd.Series(1 / (1 + np.exp(-z)), index=d.index)
    return (q * d.n.clip(upper=3).values / q.groupby(d.race_id).transform("sum")).clip(upper=0.98)
def rep(d, c):
    t = d.loc[d.groupby("race_id")[c].idxmax()]; k3 = d[d.groupby("race_id")[c].rank(ascending=False, method="first") <= 3]
    q = d[c].clip(1e-6, 1 - 1e-6); ll = -(d.top3 * np.log(q) + (1 - d.top3) * np.log(1 - q)).mean()
    return f"1位の3着内 {t.top3.mean()*100:.2f}% 上位3人の3着内 {k3.top3.mean()*100:.2f}% LL {ll:.4f}"
for a, b in (("前半", "後半"), ("後半", "前半")):
    A = T[T.half == a]; B = T[T.half == b].copy()
    m = lgb.train(P, lgb.Dataset(A[F], A.top3, init_score=lo(A.mk3)), 400); B["q3"] = pred(m, B)
    print(f"{b}で確認({B.race_id.nunique()}R): 市場 {rep(B, 'mk3')} | AIだけ {rep(B, 'p3')} | 補正 {rep(B, 'q3')}", flush=True)
if "--save" in sys.argv:
    m = lgb.train(P, lgb.Dataset(T[F], T.top3, init_score=lo(T.mk3)), 450); m.save_model("scripts/top3_fix.txt"); json.dump(F, open("scripts/top3_fix_feats.json", "w")); print("保存しました")
