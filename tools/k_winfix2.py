"""12/30夜: オッズを入れたあとの1着率の補正(win_fix)を、新しいAI(展開+主導権+EX+場ごと+展開シナリオ)の数字で学習し直す。
新しいAIの2026年の予想は当て合い(学習に使っていない)のもの(tools/k_scen_eval.py の 今の本番 × 展開シナリオ を 0.6:0.4)。
市場の1着率 mk = 確定3連単オッズから出した各車の1着の率。2026前半で学習→後半で確認 / 後半で学習→前半で確認。
比べる: オッズだけ / 今の本番の win_fix.txt(前のAI向け。新しいAIの数字を入れる) / 新しい補正"""
import sys, json, gzip, numpy as np, pandas as pd, lightgbm as lgb
sys.path.insert(0, "/home/claude/keirin-scraper/scripts"); import win_fix
te = pd.read_parquet("/home/claude/data_k/k_scen_te.parquet")
a = 0.6
z = np.exp(a * np.log(te["p_win_今の本番"].clip(1e-9)) + (1 - a) * np.log(te.sc_win.clip(1e-9))); te["p"] = z / z.groupby(te.race_id).transform("sum")
te["p3"] = a * te["p_top3_今の本番"] + (1 - a) * te.sc_top3
mk = {}
for l in gzip.open("data/wt_odds.jsonl.gz", "rt"):
    d = json.loads(l)
    if not str(d["race_id"]).endswith("2026", 4, 8): pass
    o = d["odds"] if isinstance(d["odds"], dict) else json.loads(d["odds"])
    inv = {}
    for k, v, *_ in o.get("3連単", []):
        if v: c = int(k.split(".")[0]); inv[c] = inv.get(c, 0) + 1 / float(v)
    s = sum(inv.values())
    if s: mk.update({(d["race_id"], c): v / s for c, v in inv.items()})
te["mk"] = [mk.get((r, int(c)), np.nan) for r, c in zip(te.race_id, te.car)]
ok = te.groupby("race_id").mk.transform(lambda s: s.notna().all()); T = te[ok].copy()
T["half"] = np.where(T.date < 20260701, "前半", "後半")
T["lmk"] = np.log(T.mk.clip(1e-4)); T["lai"] = np.log(T.p.clip(1e-4)); T["ai_mk"] = T.lai - T.lmk
T["mk_rk"] = T.groupby("race_id").mk.rank(ascending=False); T["mk_gap"] = T.mk - T.groupby("race_id").mk.transform("max")
T["comp"] = T.groupby("race_id").mk.transform(lambda s: (s >= .1).sum())
F = win_fix.F
P = dict(objective="binary", learning_rate=0.02, num_leaves=15, min_data_in_leaf=300, feature_fraction=0.7, bagging_fraction=0.8, bagging_freq=1, lambda_l2=5, verbose=-1, num_threads=2)
lo = lambda x: np.log(x.clip(1e-4, .999) / (1 - x.clip(1e-4, .999)))
def pred(m, d):
    z = m.predict(d[F].astype(float), raw_score=True) + lo(d.mk); s = pd.Series(1 / (1 + np.exp(-z)), index=d.index); return s / s.groupby(d.race_id).transform("sum")
old = lgb.Booster(model_file="scripts/win_fix.txt")
ll = lambda d, c: -np.log(np.clip(d.loc[d.win == 1, c], 1e-9, 1)).mean()
def top(d, c): t = d.loc[d.groupby("race_id")[c].idxmax()]; return t.win.mean() * 100
for tr_h, te_h in (("前半", "後半"), ("後半", "前半")):
    A = T[T.half == tr_h]; B = T[T.half == te_h].copy()
    m = lgb.train(P, lgb.Dataset(A[F], A.win, init_score=lo(A.mk)), 400)
    B["q_new"] = pred(m, B); B["q_old"] = pred(old, B)
    print(f"{te_h}で確認({B.race_id.nunique()}R):", " / ".join(f"{nm} 1着LL {ll(B, c):.4f} 本命1着率 {top(B, c):.2f}%" for nm, c in (("オッズだけ", "mk"), ("新しいAIだけ", "p"), ("今の補正(前のAI向け)", "q_old"), ("新しい補正", "q_new"))), flush=True)
    imp = pd.Series(m.feature_importance("gain"), index=F); print("  効いている材料", (imp / imp.sum()).sort_values(ascending=False).head(5).round(3).to_dict())
T.to_parquet("/home/claude/data_k/k_winfix2_T.parquet")
if "--save" in sys.argv:
    m = lgb.train(P, lgb.Dataset(T[F], T.win, init_score=lo(T.mk)), 450); m.save_model("scripts/win_fix.txt"); print("保存しました", len(T))
