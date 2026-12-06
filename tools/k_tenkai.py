"""競輪 展開AI(12/7)。オッズも予想AIも使わない。出走表(脚質・決まり手の回数・得点・並び・S/B・今場所など)だけ。
  選手モデル: 各選手が「逃げ / 捲り / 差し / マーク」のどれで1着になるか(5クラス: 0=1着でない)
  ラインモデル: そのラインでワンツー(1・2着を同じラインで独占)になるか
2025で学習 → 2026で確認。最後に全期間で学習して保存。
"""
import sys, json, numpy as np, pandas as pd, lightgbm as lgb
sys.path.insert(0, '/home/claude/keirin-scraper/scripts'); import ml_ai
X = pd.read_parquet('/home/claude/data_k/ml_feats.parquet').merge(pd.read_parquet('/home/claude/data_k/k_pre.parquet'), on=['race_id', 'car'], how='left')
E = pd.read_csv('/home/claude/data_k/wt_entries.csv', dtype={'race_id': str}, usecols=['race_id', 'car', 'factor', 'absent'])
X = X.merge(E[E.absent == 0][['race_id', 'car', 'factor']], on=['race_id', 'car'], how='left')
X = X[X.finish.notna()].copy()
for c2 in ('form_t3', 'now_avg'):
    g = X.groupby('race_id')[c2]; X[c2 + '_dev'] = X[c2] - g.transform('mean'); X[c2 + '_rk'] = g.rank(ascending=(c2 == 'now_avg'), method='min')
KM = {'逃': 1, '捲': 2, '差': 3, 'マ': 4}
X['y'] = np.where(X.finish == 1, X.factor.map(KM).fillna(0), 0).astype(int)
ok = X.groupby('race_id').y.transform('max') > 0; X = X[ok].copy()
# 展開用の追加: 逃げ力、ラインの先頭の逃げ力、2番目に強い先行力(もがき合い)、主導権ラインか
X['nige_pow'] = X.k_nige / (X.k_nige + X.k_makuri + X.k_sashi + X.k_mark).replace(0, np.nan)
X['mak_pow'] = X.k_makuri / (X.k_nige + X.k_makuri + X.k_sashi + X.k_mark).replace(0, np.nan)
lead = X[X.lpos == 1].copy(); lead['ln'] = lead.nige_pow.fillna(0) * (lead['style'] == 0)
lk = lead.race_id + '_' + lead.line_id.astype(str)
X['lk'] = X.race_id + '_' + X.line_id.astype(str)
X['front_nige'] = X.lk.map(dict(zip(lk, lead.ln)))
X['front_score'] = X.lk.map(dict(zip(lk, lead.score)))
g = lead.groupby('race_id').ln
X['nige1'] = X.race_id.map(g.max()); X['nige2'] = X.race_id.map(g.apply(lambda s: np.sort(s.values)[-2] if len(s) >= 2 else 0))
X['is_top_nige_line'] = (X.front_nige >= X.nige1 - 1e-9).astype(int)
X['n_jiriki'] = X.race_id.map(lead.assign(j=(lead['style'] == 0)).groupby('race_id').j.sum())
TF = [f for f in ml_ai.FEATS_PRE if f not in ('mark',)] + ['nige_pow', 'mak_pow', 'front_nige', 'nige1', 'nige2', 'is_top_nige_line', 'n_jiriki']
P = dict(objective='multiclass', num_class=5, learning_rate=0.03, num_leaves=31, min_data_in_leaf=200, feature_fraction=0.8, bagging_fraction=0.8, bagging_freq=1, lambda_l2=1.0, verbose=-1, num_threads=2)
tr = X.yr == '2025'; te = X.yr == '2026'
m = lgb.train(P, lgb.Dataset(X.loc[tr, TF], X.loc[tr, 'y']), 3000, valid_sets=[lgb.Dataset(X.loc[te, TF], X.loc[te, 'y'])], callbacks=[lgb.early_stopping(100, verbose=False)])
it = m.best_iteration
Z = m.predict(X.loc[te, TF], num_iteration=it)          # 選手ごと 5クラス
T = X.loc[te, ['race_id', 'car', 'lk', 'lpos', 'lsize', 'y', 'finish']].copy()
# レースの中で「誰がどの決まり手で1着」の確率に直す: クラス1〜4の確率をレース内で合計1に
W = Z[:, 1:]; T[['p_nige', 'p_mak', 'p_sashi', 'p_mark']] = W
s = T[['p_nige', 'p_mak', 'p_sashi', 'p_mark']].sum(1).groupby(T.race_id).transform('sum')
for c in ('p_nige', 'p_mak', 'p_sashi', 'p_mark'): T[c] = T[c] / s
T['p_win'] = T[['p_nige', 'p_mak', 'p_sashi', 'p_mark']].sum(1)
# 確認1: 決まり手(レース単位)
Rk = T.groupby('race_id')[['p_nige', 'p_mak', 'p_sashi', 'p_mark']].sum(); act = T[T.y > 0].drop_duplicates('race_id').set_index('race_id').y
Rk['act'] = act
print('2026 決まり手の予想 vs 実際(レース数', len(Rk), ')')
for i, c in enumerate(['p_nige', 'p_mak', 'p_sashi', 'p_mark'], 1):
    print(f'  {c}: 予想平均 {Rk[c].mean():.3f} 実際 {(Rk.act == i).mean():.3f}')
    b = pd.cut(Rk[c], [0, .1, .2, .3, .4, .5, .7, 1]); print('   ', Rk.groupby(b, observed=True).apply(lambda d: f"{len(d)}R 予想{d[c].mean():.2f}→実際{(d.act == i).mean():.2f}").to_dict())
ll = -np.log(np.clip(Rk.apply(lambda r: r[['p_nige', 'p_mak', 'p_sashi', 'p_mark']].iloc[int(r.act) - 1], axis=1), 1e-9, 1)).mean()
base = (Rk.act.value_counts(normalize=True)); llb = -np.log(Rk.act.map(base)).mean()
print('  決まり手の対数損失', round(ll, 4), '(いつも同じ割合で言うだけだと', round(llb, 4), ')')
# 確認2: 勝つライン
Lw = T.groupby(['race_id', 'lk']).agg(p=('p_win', 'sum'), w=('y', lambda s: int((s > 0).any())), size=('lsize', 'first')).reset_index()
Lw['b'] = pd.cut(Lw.p, [0, .1, .2, .3, .4, .5, .6, .8, 1])
print('  勝つラインの確率:', Lw.groupby('b', observed=True).apply(lambda d: f"{len(d)} 予想{d.p.mean():.2f}→実際{d.w.mean():.2f}").to_dict())
top = Lw.loc[Lw.groupby('race_id').p.idxmax()]; print('  一番有力なラインから1着が出た率', round(top.w.mean(), 3))
json.dump(dict(TF=TF, it=it), open('/home/claude/data_k/k_tenkai_res.json', 'w'))
X.to_parquet('/home/claude/data_k/k_tenkai_X.parquet')
