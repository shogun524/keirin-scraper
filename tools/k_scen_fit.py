"""12/30夜: 展開シナリオAI(scripts/tenkai_sc.py)を全期間のS/B(2025〜2026)で学習して保存"""
import sys, pandas as pd
sys.path.insert(0, "/home/claude/keirin-scraper/scripts"); import ml_ai, tenkai2 as T2, tenkai_sc as SC
X = pd.read_parquet("/home/claude/data_k/k_exv_X.parquet")
lab = X.isB.notna() & X.race_id.map(X.groupby("race_id").isB.sum() == 1)
X["Sline"] = X.race_id.map(X[X.isS == 1].drop_duplicates("race_id").set_index("race_id").line_order)
X["Bline"] = X.race_id.map(X[X.isB == 1].drop_duplicates("race_id").set_index("race_id").line_order)
RF = T2.load()[1] + T2.OF
SC.save(SC.fit(X[lab], RF)); print("保存しました")
