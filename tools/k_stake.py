"""12/30夜: 資金配分AI(競輪の3連単)。自分で選んだ買い目と予算に対して、どの目にいくら置くかを決める。来る確率(AIの1着率など)に比例して配るのではなく、
オッズの形だけから「配ると回収率が上がる目」を学ぶ。材料(どれも確定前のオッズの形。AIの来る確率は使わない):
  オッズ(対数)・買い目の中での位置・全体の人気順、3連単全体から見たその目のつり合い(3連単のオッズから出した各車の1着の率で作った理論オッズと実際の差)、
  1・2着が同じラインか、1着がラインの先頭か番手か
配り方 w_i = softmax(θ・材料_i)(買い目の中で合計1)。θ は「回収率の平均」が最大になるように2025年で学習、2026前半・後半で確認。
比べる相手: 均等(同じ金額)、払戻均等(どれが来ても同じ払戻 = オッズに反比例)。
自分で選ぶ買い目の代わりに、よくある形を人気から作って試す: 1着固定の流し・ボックス・2頭軸・穴の1着流し"""
import gzip, json, sys, itertools, numpy as np, pandas as pd
R = pd.read_csv("data/wt_races.csv", dtype={"race_id": str}, usecols=["race_id", "date", "line_text", "entries"])
LT = dict(zip(R.race_id, R.line_text)); DT = dict(zip(R.race_id, R.date))
def lines(t):
    m = {}
    for i, g in enumerate(str(t).split(",")):
        for p, c in enumerate(g.split("-")):
            if c.strip().isdigit(): m[int(c)] = (i, p + 1)
    return m
rows = []
for l in gzip.open("data/wt_odds.jsonl.gz", "rt"):
    d = json.loads(l)
    o = d["odds"] if isinstance(d["odds"], dict) else json.loads(d["odds"])
    w = d["win"] if isinstance(d["win"], dict) else json.loads(d["win"])
    t3 = {tuple(int(x) for x in k.split(".")): float(v) for k, v, *_ in o.get("3連単", []) if v}
    t2 = {tuple(int(x) for x in k.split(".")): float(v) for k, v, *_ in o.get("2車単", []) if v}
    if len(t3) < 60 or not t2 or not w.get("3連単"): continue
    hit = tuple(int(x) for x in w["3連単"][0].split("."))
    cars = sorted({c for k in t3 for c in k})
    # 2車単から各車の1着の率(市場)
    pw = {c: sum(1 / v for (a, b, _c), v in t3.items() if a == c) for c in cars}; s = sum(pw.values()); pw = {c: v / s for c, v in pw.items()}   # 3連単のオッズから出した各車の1着の率(市場)
    fav = sorted(cars, key=lambda c: -pw[c])
    L = lines(LT.get(d["race_id"], ""))
    rk = {k: i + 1 for i, k in enumerate(sorted(t3, key=t3.get))}
    sets = {
        "1着固定流し": [(fav[0], b, c) for b in fav[1:4] for c in fav[1:5] if b != c],
        "4車ボックス": list(itertools.permutations(fav[:4], 3)),
        "2頭軸": [(a, b, c) for a in fav[:2] for b in fav[:3] for c in fav[:5] if len({a, b, c}) == 3],
        "穴の1着流し": [(a, b, c) for a in fav[2:5] for b in fav[:4] for c in fav[:5] if len({a, b, c}) == 3],
    }
    for nm, S in sets.items():
        S = [k for k in S if k in t3]
        if len(S) < 3: continue
        for k in S:
            a, b, c = k; pa, pb, pc = pw[a], pw[b], pw[c]
            harv = pa * pb / max(1e-9, 1 - pa) * pc / max(1e-9, 1 - pa - pb)
            la, lb = L.get(a, (-1 - a, 1)), L.get(b, (-1 - b, 1))
            rows.append((d["race_id"], DT.get(d["race_id"], 0), nm, a, b, c, t3[k], int(k == hit), rk[k], len(t3), harv, int(la[0] == lb[0]), la[1], lb[1]))
X = pd.DataFrame(rows, columns=["race_id", "date", "set", "a", "b", "c", "odds", "hit", "rank", "ncomb", "harv", "same_line", "a_pos", "b_pos"])
X["sid"] = X.race_id + "_" + X.set
X["lo"] = np.log(X.odds); X["lo_dev"] = X.lo - X.groupby("sid").lo.transform("mean")
X["lrank"] = np.log(X["rank"] / X.ncomb)
X["val"] = np.log(X.odds * X.harv / 0.75)          # >0: 2車単から見て3連単が付きすぎ(売れていない)
X["val_dev"] = X.val - X.groupby("sid").val.transform("mean")
X["a_front"] = (X.a_pos == 1).astype(float); X["a_bante"] = (X.a_pos == 2).astype(float)
X["k"] = X.groupby("sid").odds.transform("size")
F = ["lo_dev", "lrank", "val", "val_dev", "same_line", "a_front", "a_bante"]
X.to_parquet("/home/claude/data_k/k_stake_X.parquet")
print(X.groupby("set").sid.nunique().to_dict(), len(X), flush=True)
# 学習: 回収率の平均(買い目ごとに 予算1 を配る)を最大に。L2 つき勾配上昇
def roi(d, th):
    z = d[F].values @ th; z = z - pd.Series(z, index=d.index).groupby(d.sid).transform("max").values; e = np.exp(z)
    w = e / pd.Series(e, index=d.index).groupby(d.sid).transform("sum").values
    r = pd.Series(w * d.odds.values * d.hit.values, index=d.index).groupby(d.sid).sum()
    return r.mean(), w
def train(d, lam=0.02, it=400, lr=0.5):
    th = np.zeros(len(F)); M = d[F].values; sid = d.sid.values; o = d.odds.values * d.hit.values
    codes, uniq = pd.factorize(sid); n = len(uniq)
    for _ in range(it):
        z = M @ th; zm = np.zeros(n); np.maximum.at(zm, codes, z); e = np.exp(z - zm[codes]); se = np.bincount(codes, e, n); w = e / se[codes]
        R = np.bincount(codes, w * o, n)                      # 買い目ごとの払戻(予算1)
        # dR/dθ = Σ w_i o_i (f_i - Σ w_j f_j)
        fb = np.vstack([np.bincount(codes, w * M[:, j], n) for j in range(M.shape[1])]).T
        g = (np.vstack([np.bincount(codes, w * o * M[:, j], n) for j in range(M.shape[1])]).T - R[:, None] * fb).mean(0) - lam * th
        th += lr * g
    return th
tr = X[X.date < 20260101]; res = {}
for nm in ["全部"] + sorted(X.set.unique()):
    d = tr if nm == "全部" else tr[tr.set == nm]
    th = train(d); res[nm] = th
    print(nm, "θ", dict(zip(F, th.round(3))), flush=True)
json.dump({k: list(map(float, v)) for k, v in res.items()}, open("/home/claude/data_k/k_stake_theta.json", "w"), ensure_ascii=False)
