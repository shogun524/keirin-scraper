"""12/31: 着順着差AI(Betimo風を自前で)。選手同士で「どちらが先着するか」を学び、全員の着順を最下位まで出す。
材料: 2人それぞれの材料(今のAIの材料・展開の読み・主導権・展開シナリオ・EX・場ごと)と、その差、2人の関係(同じラインか・前後・ライン内の位置)
答え: 着順(2025〜2026)。2025で学習 → 2026前半/後半で確認(展開の読みなどは当て合いのもの)
着差は Kドリームスの結果から集め直し中(集まったら「何車身」も出す)"""
import sys, json, numpy as np, pandas as pd, lightgbm as lgb, itertools
sys.path.insert(0, "scripts"); import ml_ai, tenkai2 as T2
X = pd.read_parquet("/home/claude/data_k/k_exv_X.parquet").merge(pd.read_parquet("/home/claude/data_k/k_scen_feats.parquet"), on=["race_id", "car"], how="left")
R0 = json.load(open("/home/claude/data_k/k_exv_res.json"))
X = X[X.finish.notna() & (X.finish < 10)].copy()
IF = ["score", "form_t3", "form_w", "r1", "r3", "style", "lpos", "lsize", "is_tanki", "line_order", "nige_pow", "mak_pow", "sashi_pow", "front_nige", "bante_benefit",
      "t_win", "t_line", "t_hier2", "t_line3", "pB", "pS", "pB_line", "sc_win", "sc_top3", "ex_pos_t3d", "ex_chigirare", "ex_chigiri", "vn_t3d", "age", "gear"]
IF = [c for c in IF if c in X.columns]
RFX = ["n", "n_lines", "race_cls", "venue", "nige_gap", "n_jiriki_lead"]
def pairs(D):
    out = []
    for rid, g in D.groupby("race_id", sort=False):
        idx = g.index.values
        for i, j in itertools.permutations(range(len(idx)), 2):
            out.append((idx[i], idx[j]))
    a = np.array(out); A = D.loc[a[:, 0]].reset_index(drop=True); B = D.loc[a[:, 1]].reset_index(drop=True)
    P = pd.DataFrame({"race_id": A.race_id, "ci": A.car, "cj": B.car})
    for c in IF:
        P["i_" + c] = A[c].values; P["j_" + c] = B[c].values; P["d_" + c] = A[c].values - B[c].values
    for c in RFX: P[c] = A[c].values
    P["same_line"] = (A.lk.values == B.lk.values).astype(int); P["i_ahead_in_line"] = P.same_line * (A.lpos.values < B.lpos.values)
    P["y"] = (A.finish.values < B.finish.values).astype(int); P["yr"] = A.yr.values; P["date"] = A.date.values; P["ym"] = A.ym.values
    return P
tr = X[(X.ym >= 202501) & (X.ym <= 202511)]; va = X[X.ym == 202512]; te = X[X.yr == "2026"]
Ptr, Pva, Pte = pairs(tr), pairs(va), pairs(te)
F = [c for c in Ptr.columns if c not in ("race_id", "ci", "cj", "y", "yr", "date", "ym")]
print("ペア", len(Ptr), len(Pte), "材料", len(F), flush=True)
P = dict(objective="binary", learning_rate=0.05, num_leaves=63, min_data_in_leaf=200, feature_fraction=0.7, bagging_fraction=0.8, bagging_freq=1, lambda_l2=1.0, verbose=-1, num_threads=2)
m = lgb.train(P, lgb.Dataset(Ptr[F], Ptr.y), 3000, valid_sets=[lgb.Dataset(Pva[F], Pva.y)], callbacks=[lgb.early_stopping(100, verbose=False)])
Pte["q"] = m.predict(Pte[F], num_iteration=m.best_iteration)
# 対称にする: P(i>j) と 1-P(j>i) の平均
k = Pte.set_index(["race_id", "ci", "cj"]).q; rev = Pte.set_index(["race_id", "cj", "ci"]).q.reindex(k.index).values
Pte["qs"] = (k.values + (1 - rev)) / 2
print("ペアの当たり(2026): 先着すると出した方が先着した率", round(((Pte.qs > .5) == (Pte.y == 1)).mean() * 100, 2), "%", flush=True)
S = Pte.groupby(["race_id", "ci"]).qs.sum().rename("ps").reset_index().rename(columns={"ci": "car"})   # 先着できる人数の見込み
te2 = te.merge(S, on=["race_id", "car"])
te2["prank"] = te2.groupby("race_id").ps.rank(ascending=False, method="first")
te2["half"] = np.where(te2.date < 20260701, "前半", "後半")
for h, d in te2.groupby("half"):
    top = d[d.prank == 1]; t3 = d[d.prank <= 3]
    sc = d.loc[d.groupby("race_id").sc_win.idxmax()]
    exact = d[d.prank <= 3].groupby("race_id").apply(lambda g: list(g.sort_values("prank").finish.astype(int)) == [1, 2, 3]).mean()
    tau = d.groupby("race_id").apply(lambda g: g[["prank", "finish"]].corr("kendall").iloc[0, 1]).mean()
    print(f"{h}: 着順AIの1位が1着 {top.win.mean()*100:.2f}% / 3着内 {top.top3.mean()*100:.2f}% | 上位3人のうち3着内 {t3.top3.mean()*100:.1f}% | 着順の並びの近さ(ケンドール) {tau:.3f} | 3連単ぴったり {exact*100:.2f}%  (参考: 展開シナリオAIの本命1着 {sc.win.mean()*100:.2f}%)", flush=True)
m.save_model("/home/claude/data_k/k_pair_model.txt"); json.dump(F, open("/home/claude/data_k/k_pair_feats.json", "w"))
te2[["race_id", "car", "ps", "prank"]].to_parquet("/home/claude/data_k/k_pair_te.parquet")

if "--save" in sys.argv:   # 本番用: 2025〜2026全部で学習し直して scripts/pair_model.txt

    m.save_model("scripts/pair_model.txt")   # 全期間で学習し直すとメモリが足りないので、2025で学習したもの(確認したもの)をそのまま本番に
    json.dump(dict(F=F, IF=IF, RFX=RFX), open("scripts/pair_feats.json", "w"), ensure_ascii=False); print("保存しました", m.best_iteration)
