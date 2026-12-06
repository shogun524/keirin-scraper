"""1着率の補正モデル(オッズ+要因)を2026年全部で学習して保存。機械学習AIの予想は2025だけで学習したもの(学習に使っていない年の予想)"""
import pandas as pd, numpy as np, lightgbm as lgb, json
T = pd.read_parquet('/home/claude/data_k/k_nocome_T.parquet')
T['lmk'] = np.log(T.mk.clip(1e-4)); T['lai'] = np.log(T.p.clip(1e-4)); T['ai_mk'] = T.lai - T.lmk
T['mk_rk'] = T.groupby('race_id').mk.rank(ascending=False); T['mk_gap'] = T.mk - T.groupby('race_id').mk.transform('max')
T['comp'] = T.groupby('race_id').mk.transform(lambda s: (s >= .1).sum())
F = ['lmk', 'lai', 'ai_mk', 'mk_rk', 'mk_gap', 'comp', 'p3', 'style', 'lpos', 'lsize', 'n_nige_style', 'line_has_nige', 'score_rank', 'score_diff', 'line_rank',
     'rec_acc', 'now_avg', 'now_last', 'prev_avg', 'form_t3', 'form_w', 'c_jiriki', 'c_tanki', 'c_jizai', 'c_mark', 'c_good', 'c_bad', 'n', 'gear', 'age', 'cls', 'race_cls', 'venue']
P = dict(objective='binary', learning_rate=0.02, num_leaves=15, min_data_in_leaf=300, feature_fraction=0.7, bagging_fraction=0.8, bagging_freq=1, lambda_l2=5, verbose=-1, num_threads=2)
def lo(x): x = x.clip(1e-4, .999); return np.log(x / (1 - x))
# 'day' を外しても同じくらいか、前半→後半で確認
A = T[T.half == '前半']; B = T[T.half == '後半'].copy()
m = lgb.train(P, lgb.Dataset(A[F], A.win, init_score=lo(A.mk)), 400)
z = m.predict(B[F], raw_score=True) + lo(B.mk); s = pd.Series(1 / (1 + np.exp(-z)), index=B.index); B['q'] = s / s.groupby(B.race_id).transform('sum')
ll = lambda d, c: -np.log(np.clip(d.loc[d.win == 1, c], 1e-9, 1)).mean()
print('後半: オッズだけ', round(ll(B, 'mk'), 4), '補正', round(ll(B, 'q'), 4))
m = lgb.train(P, lgb.Dataset(T[F], T.win, init_score=lo(T.mk)), 450)
m.save_model('/home/claude/keirin-scraper/scripts/win_fix.txt'); print('saved', len(T))
