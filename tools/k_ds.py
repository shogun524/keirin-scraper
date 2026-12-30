"""12/30: 展開AIの作り直し用データ。data/ml_feats_pre.parquet に 着順・決まり手・日付・ライン番号・S/B を付ける → /home/claude/data_k/kx.parquet"""
import numpy as np, pandas as pd
X = pd.read_parquet("data/ml_feats_pre.parquet")
X["race_id"] = X.race_id.astype(str)
E = pd.read_csv("data/wt_entries.csv", dtype={"race_id": str}, usecols=["race_id", "car", "finish", "factor", "absent", "standing", "back"])
R = pd.read_csv("data/wt_races.csv", dtype={"race_id": str}, usecols=["race_id", "date", "line_text", "line_type", "grade", "race_type", "venue_slug", "entries", "girls"])
X = X.merge(E, on=["race_id", "car"], how="left").merge(R, on="race_id", how="left")
def lid(r):
    m = {}
    for i, g in enumerate(str(r).split(",")):
        for p, c in enumerate(g.split("-")):
            if c.strip().isdigit(): m[int(c)] = (i, p + 1)
    return m
LM = {rid: lid(t) for rid, t in R[["race_id", "line_text"]].itertuples(index=False)}
X["line_id"] = [LM.get(r, {}).get(int(c), (np.nan, np.nan))[0] for r, c in zip(X.race_id, X.car)]
X["lpos2"] = [LM.get(r, {}).get(int(c), (np.nan, np.nan))[1] for r, c in zip(X.race_id, X.car)]
X["yr"] = X.date.astype(str).str[:4]
X = X[(X.absent != 1)]
print(X.shape, "lpos一致", round((X.lpos == X.lpos2).mean(), 4), X.yr.value_counts().to_dict(), "着順あり", X.finish.notna().mean().round(3))
print(X.factor.value_counts().head(8).to_dict())
X.to_parquet("/home/claude/data_k/kx.parquet")
