"""12/30: 主導権AI(誰がB=バックを最初に通過するか)を作って、1着率・3着内率のAIに入れて効くか確かめる。
B・Sの答え: Kドリームスの結果(tools/kd_result_backfill.py → /home/claude/data_k/kdr/*.jsonl.gz、2026年分)
主導権AIは2026前半で学習→後半に、後半で学習→前半に当て合い、2025年分は2026年全部で学習したもので予想。
1着率・3着内率のAI: 2025/1〜11で学習・12月で止めどころ・2026前半/後半で確認(今の本番=+展開 と比べる)"""
import sys, glob, gzip, json, numpy as np, pandas as pd, lightgbm as lgb
sys.path.insert(0, "/home/claude/keirin-scraper/scripts"); import ml_ai, tenkai2 as T2
X = pd.read_parquet("/home/claude/data_k/kx.parquet"); X = X[X.finish.notna()].copy()
X["win"] = (X.finish == 1).astype(int); X["top3"] = (X.finish <= 3).astype(int); X["ym"] = X.date // 100
X["ky"] = np.where(X.finish == 1, X.factor.map({"逃": 1, "捲": 2, "差": 3, "マ": 3}).fillna(0), 0).astype(int)
X = T2.add_tk(X)
X = T2.add_order(X); OF = T2.OF
# 答え(2026)
rows = []
for f in sorted(glob.glob("/home/claude/data_k/kdr/kdr_*.jsonl.gz")):
    for l in gzip.open(f, "rt", encoding="utf-8"):
        d = json.loads(l)
        for r in d["res"]:
            rows.append((d["race_id"], int(r["car"]), int("B" in r["sb"]), int("S" in r["sb"])))
Y = pd.DataFrame(rows, columns=["race_id", "car", "isB", "isS"])
X = X.merge(Y, on=["race_id", "car"], how="left")
lab = X.isB.notna() & X.race_id.map(X.groupby("race_id").isB.sum() == 1)
print("答えのあるレース", X[lab].race_id.nunique(), flush=True)
BASE = [f for f in ml_ai.FEATS_PRE if f in X.columns]; RF = BASE + T2.TK
BF = RF + OF
BS = T2.BS
bfit = lambda tr: T2.bfit(tr, BF)
bapply = lambda ap, M: T2.bapply(ap, M, BF)
y26 = X.yr == "2026"; h1 = X.date < 20260701
L = X[lab]
# 12/30夜: 2025年のS/Bも集めたので、半年ごとの4つに分けて「ほかの3つで学習 → 残り1つを予想」(答えのない期間は全部で学習したもので予想)
HB = (X.date // 100 % 100 > 6).astype(int) + 2 * (X.yr == "2026").astype(int)
parts = []
for k in range(4):
    trk = L[HB[L.index] != k]
    if L[HB[L.index] == k].empty:
        continue
    parts.append(bapply(X[HB == k], bfit(trk)))
done = pd.concat(parts).index
rest = X.index.difference(done)
if len(rest): parts.append(bapply(X.loc[rest], bfit(L)))
X = pd.concat([X, pd.concat(parts).reindex(X.index)], axis=1)
# 主導権AIそのものの当たり
t = X[lab]; top = t.loc[t.groupby("race_id").pB.idxmax()]
for h, d in top.groupby(top.yr + np.where(top.date // 100 % 100 <= 6, "前半", "後半")):
    print(f"主導権AI {h}: 一番Bを取りそうな選手が実際にB {d.isB.mean()*100:.1f}% ({len(d)}R)", flush=True)
tl = t.drop_duplicates("lk"); tl = tl.assign(bl=tl.lk.map(t.groupby("lk").isB.max()))
tl = tl.loc[tl.groupby("race_id").pB_line.idxmax()]; print("  一番Bを取りそうなラインが実際にB", round(tl.bl.mean() * 100, 1), "%")
# B を取った選手・ラインの成績(実際)
w = t.assign(bl=t.lk.map(t.groupby("lk").isB.max()))
print("  Bを取った選手の1着率", round(t[t.isB == 1].win.mean() * 100, 1), "% / Bのラインの番手の1着率", round(w[(w.bl == 1) & (w.lpos == 2)].win.mean() * 100, 1), "%")
# 1段目(展開の読み)も当て合いで
y25 = X.yr == "2025"; h25 = X.date < 20250701
pt = [T2.apply(X[b], T2.fit(X[a], RF), RF) for a, b in ((y25 & h25, y25 & ~h25), (y25 & ~h25, y25 & h25), (y25, ~y25))]
X = pd.concat([X, pd.concat(pt).reindex(X.index)], axis=1)
P = dict(objective="binary", learning_rate=0.03, num_leaves=31, min_data_in_leaf=100, feature_fraction=0.8, bagging_fraction=0.8, bagging_freq=1, lambda_l2=1.0, verbose=-1, num_threads=2)
X.to_parquet("/home/claude/data_k/k_bline_X.parquet")
if "--dump" in sys.argv: sys.exit()
tr = X[(X.ym >= 202501) & (X.ym <= 202511)]; va = X[X.ym == 202512]; te = X[y26].copy()
VARS = {"今のAI(+展開)": BASE + T2.TK + T2.TS, "+並び順+主導権": BASE + T2.TK + T2.TS + OF + BS}
IT = {}
for nm, FF in VARS.items():
    for tg in ("win", "top3"):
        m = lgb.train(P, lgb.Dataset(tr[FF], tr[tg]), 4000, valid_sets=[lgb.Dataset(va[FF], va[tg])], callbacks=[lgb.early_stopping(150, verbose=False)])
        z = m.predict(te[FF], num_iteration=m.best_iteration, raw_score=True)
        if tg == "win":
            e = np.exp(z - pd.Series(z, index=te.index).groupby(te.race_id).transform("max").values); p = e / pd.Series(e, index=te.index).groupby(te.race_id).transform("sum").values
        else:
            q = 1 / (1 + np.exp(-z)); p = q * te.n.clip(upper=3).values / pd.Series(q, index=te.index).groupby(te.race_id).transform("sum").values
        te[f"p_{tg}_{nm}"] = p; IT.setdefault(nm, {})[tg] = m.best_iteration
print(IT, flush=True)
te.to_parquet("/home/claude/data_k/k_bline_te.parquet"); X[["race_id", "car"] + BS + OF].to_parquet("/home/claude/data_k/k_bline_feats.parquet")
if "--save" in sys.argv:
    MB = T2.bfit(L, BF); T2.save(T2.fit(X, RF), RF, MB)
    FF = VARS["+並び順+主導権"]
    for tg in ("win", "top3"):
        m = lgb.train(P, lgb.Dataset(X[FF], X[tg]), int(IT["+並び順+主導権"][tg] * 1.15)); m.save_model(f"/home/claude/keirin-scraper/scripts/ml_ai_{tg}.txt")
    print("保存しました")
