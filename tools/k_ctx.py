"""競輪の1着率の「ものさし」(12/7): 選手のふだんの1着率、場ごとの本命の1着率、本命の1着率の分布。2026年(〜11/13)のオッズの1着率(サイトの数字の元)から"""
import json, re, numpy as np, pandas as pd
T = pd.read_parquet('/home/claude/data_k/k_nocome_T.parquet')[['race_id', 'car', 'mk', 'win', 'venue']]
E = pd.read_csv('/home/claude/data_k/wt_entries.csv', dtype={'race_id': str}, usecols=['race_id', 'car', 'name', 'term'])
R = pd.read_csv('/home/claude/data_k/wt_races.csv', dtype={'race_id': str}, usecols=['race_id', 'venue_slug', 'date'])
T = T.merge(E, on=['race_id', 'car'], how='left').merge(R, on='race_id', how='left')
T['key'] = T.name.astype(str).str.replace(r'\s', '', regex=True) + '|' + T.term.astype('Int64').astype(str)
T['rk'] = T.groupby('race_id').mk.rank(ascending=False, method='first')
last = T.date.max(); T6 = T[T.date >= last - 600]   # 直近およそ6か月
P = {}
for k, g in T6.groupby('key'):
    if len(g) >= 3: P[k] = [len(g), round(g.mk.mean(), 3), round(g.win.mean(), 3), round((g.rk == 1).mean(), 3)]
fav = T[T.rk == 1]
V = {}
for v, g in fav.groupby('venue_slug'):
    V[v.replace('iwakidaira', 'iwakitaira')] = [len(g), round(g.mk.mean(), 3), round(g.win.mean(), 3)]
q = [round(x, 3) for x in np.quantile(fav.mk, np.linspace(0, 1, 21))]
r2 = [round(x, 3) for x in np.quantile(T[T.rk == 2].mk, np.linspace(0, 1, 21))]
out = dict(asof=int(last), rider=P, venue=V, favq=q, r2q=r2, fav_mean=round(fav.mk.mean(), 3), fav_win=round(fav.win.mean(), 3))
json.dump(out, open('/home/claude/keirin-scraper/scripts/k_ctx.json', 'w'), ensure_ascii=False, separators=(',', ':'))
print(len(P), '人', len(V), '場', '本命の1着率 中央値', q[10], '平均', out['fav_mean'], '実際', out['fav_win'])
print(sorted(V.items(), key=lambda x: -x[1][1])[:3], sorted(V.items(), key=lambda x: x[1][1])[:3])
