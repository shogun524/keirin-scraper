"""12/30夜: 本番用の作り直し(tools/k_exv.py の「+EX+場ごと」)。
1段目(展開の読み)・主導権AI(2025+2026のS/B)を全期間で学習して保存、2段目(ml_ai_win/top3)を 今の材料+展開+並び順+主導権+EXデータ+場ごとの成績 で全期間学習して保存。
材料は k_exv.py --dumpX の X(当て合いの展開の読み・主導権つき)"""
import os, sys, json, lightgbm as lgb, pandas as pd
sys.path.insert(0, "/home/claude/keirin-scraper/scripts"); import ml_ai, tenkai2 as T2
X = pd.read_parquet("/home/claude/data_k/k_exv_X.parquet"); R = json.load(open("/home/claude/data_k/k_exv_res.json"))
BASE = [f for f in ml_ai.FEATS_PRE if f in X.columns]; RF = BASE + T2.TK; BF = RF + T2.OF
lab = X.isB.notna() & X.race_id.map(X.groupby("race_id").isB.sum() == 1)
MB = T2.bfit(X[lab], BF); T2.save(T2.fit(X, RF), RF, MB)
F = BASE + T2.TK + T2.TS + T2.OF + T2.BS + R["F"] + R["LXF"] + R["VF"]
P = dict(objective="binary", learning_rate=0.03, num_leaves=31, min_data_in_leaf=100, feature_fraction=0.8, bagging_fraction=0.8, bagging_freq=1, lambda_l2=1.0, verbose=-1, num_threads=2)
for tg in ("win", "top3"):
    m = lgb.train(P, lgb.Dataset(X[F], X[tg]), int(R["IT"]["+EX+場ごと"][tg] * 1.15)); m.save_model(f"/home/claude/keirin-scraper/scripts/ml_ai_{tg}.txt")
print("保存しました", len(F))
