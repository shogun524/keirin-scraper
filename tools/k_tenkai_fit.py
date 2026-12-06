"""展開AIの保存: 選手モデル(どの決まり手で1着か)と ラインモデル(ワンツーになるか)"""
import json, numpy as np, pandas as pd, lightgbm as lgb
X = pd.read_parquet('/home/claude/data_k/k_tenkai_X.parquet'); R = json.load(open('/home/claude/data_k/k_tenkai_res.json'))
TF = R['TF']; X['y'] = X.y.replace(4, 3)   # マークで1着はほぼ無いので差しにまとめる → 0〜3
P = dict(objective='multiclass', num_class=4, learning_rate=0.03, num_leaves=31, min_data_in_leaf=200, feature_fraction=0.8, bagging_fraction=0.8, bagging_freq=1, lambda_l2=1.0, verbose=-1, num_threads=2)
m = lgb.train(P, lgb.Dataset(X[TF], X.y), int(R['it'] * 1.1)); m.save_model('/home/claude/keirin-scraper/scripts/tenkai_rider.txt')
# ライン: そのラインの選手が1・2着を独占するか
X['top2'] = (X.finish <= 2).astype(int)
L = X.groupby(['race_id', 'lk']).agg(yr=('yr', 'first'), size=('lsize', 'first'), front_nige=('front_nige', 'first'), front_score=('front_score', 'first'),
                                     ls=('score', 'sum'), lm=('score', 'mean'), lmin=('score', 'min'), nige1=('nige1', 'first'), nige2=('nige2', 'first'),
                                     topn=('is_top_nige_line', 'first'), n=('n', 'first'), nl=('n_lines', 'first'), t2=('top2', 'sum'),
                                     sk=('score_rank', 'min'), lform=('form_t3', 'mean'), r3=('r3', 'mean')).reset_index()
L['lrank'] = L.groupby('race_id').ls.rank(ascending=False); L['lm_gap'] = L.lm - L.groupby('race_id').lm.transform('max')
L['y'] = (L.t2 >= 2).astype(int)
LF = ['size', 'front_nige', 'front_score', 'ls', 'lm', 'lmin', 'nige1', 'nige2', 'topn', 'n', 'nl', 'sk', 'lform', 'r3', 'lrank', 'lm_gap']
PB = dict(objective='binary', learning_rate=0.03, num_leaves=31, min_data_in_leaf=200, feature_fraction=0.8, bagging_fraction=0.8, bagging_freq=1, lambda_l2=1.0, verbose=-1, num_threads=2)
tr, te = L.yr == '2025', L.yr == '2026'
ml = lgb.train(PB, lgb.Dataset(L.loc[tr, LF], L.loc[tr, 'y']), 2000, valid_sets=[lgb.Dataset(L.loc[te, LF], L.loc[te, 'y'])], callbacks=[lgb.early_stopping(100, verbose=False)])
p = ml.predict(L.loc[te, LF], num_iteration=ml.best_iteration); t = L.loc[te].assign(p=p)
t = t[t['size'] >= 2]
print('2026 ラインのワンツー: 予想', round(t.p.mean(), 3), '実際', round(t.y.mean(), 3))
print(t.groupby(pd.cut(t.p, [0, .05, .1, .2, .3, .4, .6, 1]), observed=True).apply(lambda d: f"{len(d)} 予想{d.p.mean():.2f}→実際{d.y.mean():.2f}").to_dict())
ml = lgb.train(PB, lgb.Dataset(L[LF], L.y), int(ml.best_iteration * 1.1)); ml.save_model('/home/claude/keirin-scraper/scripts/tenkai_line.txt')
json.dump(dict(TF=TF, LF=LF), open('/home/claude/keirin-scraper/scripts/tenkai_feats.json', 'w'))
print('saved')
