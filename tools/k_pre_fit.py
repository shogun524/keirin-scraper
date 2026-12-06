"""直前の指数を入れた競輪AIを全期間で学習して保存。学習用の特徴量は k_pre.py の作り方(過去の出走から)"""
import sys, json, numpy as np, pandas as pd, lightgbm as lgb
sys.path.insert(0, '/home/claude/keirin-scraper/scripts'); import ml_ai
X = pd.read_parquet('/home/claude/data_k/ml_feats.parquet').merge(pd.read_parquet('/home/claude/data_k/k_pre.parquet'), on=['race_id', 'car'], how='left')
X = X[X.finish.notna()].copy(); X['win'] = (X.finish == 1).astype(int); X['top3'] = (X.finish <= 3).astype(int)
for c2 in ('form_t3', 'now_avg'):
    g = X.groupby('race_id')[c2]; X[c2 + '_dev'] = X[c2] - g.transform('mean'); X[c2 + '_rk'] = g.rank(ascending=(c2 == 'now_avg'), method='min')
F = ml_ai.FEATS_PRE; it = json.load(open('/home/claude/data_k/k_pre_res.json'))['it']['+直前の指数']
P = dict(objective='binary', learning_rate=0.03, num_leaves=31, min_data_in_leaf=100, feature_fraction=0.8, bagging_fraction=0.8, bagging_freq=1, lambda_l2=1.0, verbose=-1, num_threads=2)
for tg in ('win', 'top3'):
    m = lgb.train(P, lgb.Dataset(X[F], X[tg]), int(it[tg] * 1.15)); m.save_model(f'/home/claude/keirin-scraper/scripts/ml_ai_{tg}.txt'); print(tg, it[tg])
