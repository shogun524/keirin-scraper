"""12/31: 着順着差AIの「着差(何車身)」。Kドリームスの結果の着差(sa)から、1着からどれだけ離れたか(車身)を作り、
ペア(i, j)ごとに「iがjより何車身前か」を回帰で学ぶ(材料は着順AIと同じ)。
選手ごとの位置 = jとの差の平均(足し算の位置として一番合う値)。並べた隣どうしの差が「何車身」。
2025年1〜11月で学習、12月で止めどころ、2026前半/後半で確認。
車輪は 0.4車身、大差は 10車身として計算(大差は外れ値なので、確認は8車身まで)。"""
import sys, json, gzip, glob, re, itertools, numpy as np, pandas as pd, lightgbm as lgb
sys.path.insert(0, "scripts")

Z = str.maketrans("０１２３４５６７８９／", "0123456789/")
def sa_val(s):
    s = (s or "").translate(Z)
    if not s: return 0.0
    if s == "大差": return 10.0
    if s == "タイヤ差": return 0.03
    if s == "微差": return 0.01
    unit = 0.4 if "車輪" in s else 1.0
    s = s.replace("車輪", " ").replace("車身", " ")
    v = 0.0
    for t in s.split():
        if "/" in t: a, b = t.split("/"); v += int(a) / int(b)
        else: v += int(t)
    return v * unit

rows = []
for f in sorted(glob.glob("/home/claude/data_k/kdr/kdr_*.jsonl.gz")):
    for l in gzip.open(f, "rt"):
        d = json.loads(l); cum = 0.0; ok = True
        res = sorted([r for r in d["res"] if str(r.get("fin", "")).isdigit()], key=lambda r: int(r["fin"]))
        for k, r in enumerate(res):
            if k == 0 and r.get("sa"): ok = False
            cum += sa_val(r.get("sa")) if k else 0.0
            rows.append((d["race_id"], int(r["car"]), cum, sa_val(r.get("sa"))))
M = pd.DataFrame(rows, columns=["race_id", "car", "behind", "sa"])
print("着差つき", M.race_id.nunique(), "レース", flush=True)

X = pd.read_parquet("/home/claude/data_k/k_exv_X.parquet").merge(pd.read_parquet("/home/claude/data_k/k_scen_feats.parquet"), on=["race_id", "car"], how="left")
X = X[X.finish.notna() & (X.finish < 10)].merge(M, on=["race_id", "car"], how="inner")
X = X[X.groupby("race_id").car.transform("count") == X.groupby("race_id").n.transform("first")]   # 全員の着差があるレースだけ
X = X.reset_index(drop=True)
FE = json.load(open("scripts/pair_feats.json")); IF, RFX = FE["IF"], FE["RFX"]

def pairs(D):
    out = []
    for rid, g in D.groupby("race_id", sort=False):
        idx = g.index.values
        out += [(idx[i], idx[j]) for i, j in itertools.permutations(range(len(idx)), 2)]
    a = np.array(out); A = D.loc[a[:, 0]].reset_index(drop=True); B = D.loc[a[:, 1]].reset_index(drop=True)
    P = pd.DataFrame({"race_id": A.race_id, "ci": A.car, "cj": B.car})
    for c in IF:
        P["i_" + c] = A[c].values; P["j_" + c] = B[c].values; P["d_" + c] = A[c].values - B[c].values
    for c in RFX: P[c] = A[c].values
    P["same_line"] = (A.lk.values == B.lk.values).astype(int); P["i_ahead_in_line"] = P.same_line * (A.lpos.values < B.lpos.values)
    P["y"] = np.clip(B.behind.values, 0, 8) - np.clip(A.behind.values, 0, 8)   # iがjより何車身前か(大差は8で頭打ち)
    return P

tr = X[(X.ym >= 202501) & (X.ym <= 202511)]; va = X[X.ym == 202512]; te = X[X.yr == "2026"]
Ptr, Pva, Pte = pairs(tr), pairs(va), pairs(te)
F = json.load(open("scripts/pair_feats.json"))["F"]
PR = dict(objective="huber", alpha=1.5, learning_rate=0.05, num_leaves=63, min_data_in_leaf=200, feature_fraction=0.7, bagging_fraction=0.8, bagging_freq=1, verbose=-1, num_threads=2)
m = lgb.train(PR, lgb.Dataset(Ptr[F], Ptr.y), 3000, valid_sets=[lgb.Dataset(Pva[F], Pva.y)], callbacks=[lgb.early_stopping(100, verbose=False)])
Pte["g"] = m.predict(Pte[F], num_iteration=m.best_iteration)
k = Pte.set_index(["race_id", "ci", "cj"]).g; rev = Pte.set_index(["race_id", "cj", "ci"]).g.reindex(k.index).values
Pte["gs"] = (k.values - rev) / 2
pos = Pte.groupby(["race_id", "ci"]).gs.mean().rename("pos").reset_index().rename(columns={"ci": "car"})   # 大きいほど前
pr = pd.read_parquet("/home/claude/data_k/k_pair_te.parquet")
te2 = te.merge(pos, on=["race_id", "car"]).merge(pr, on=["race_id", "car"])
te2["half"] = np.where(te2.date < 20260701, "前半", "後半")
# 予想の着順(着順AI)で並べ、隣どうしの「何車身」= 位置の差
te2 = te2.sort_values(["race_id", "prank"])
te2["pred_gap"] = (te2.groupby("race_id").pos.shift(1) - te2.pos).clip(lower=0)
# 確認: 実際の着順で並べたとき、隣どうしの実際の着差と、予想の位置の差
te3 = te2.sort_values(["race_id", "finish"]).copy()
te3["act_gap"] = te3.sa.clip(upper=8); te3["pg"] = (te3.groupby("race_id").pos.shift(1) - te3.pos)
te3 = te3[te3.finish > 1]
base = te3.groupby("finish").act_gap.transform("median")   # 着順ごとのいつもの着差
for h, d in te3.groupby("half"):
    b = base.loc[d.index]
    mae_ai = (d.pg.clip(lower=0) - d.act_gap).abs().mean(); mae_b = (b - d.act_gap).abs().mean()
    c = np.corrcoef(d.pg, d.act_gap)[0, 1]
    # 1着と2着の差が大きい(2車身以上)かを当てる
    big = d[d.finish == 2]; pb = big.pg >= 1.5; ab = big.act_gap >= 2
    print(f"{h}: 隣どうしの着差の外れ(平均) AI {mae_ai:.3f}車身 / いつもの着差(着順ごとの中央値) {mae_b:.3f}車身 | AIの差と実際の相関 {c:.3f} | "
          f"1-2着が2車身以上になる率: AIが1.5車身以上と出したとき {ab[pb].mean()*100:.1f}% ({pb.sum()}R) / それ以外 {ab[~pb].mean()*100:.1f}%", flush=True)
m.save_model("/home/claude/data_k/k_margin_model.txt")
if "--save" in sys.argv:
    m.save_model("scripts/margin_model.txt"); print("保存しました", m.best_iteration)
