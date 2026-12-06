"""競輪の理論・指数を作って、1着率の補正(オッズ+要因)に足すと良くなるか。2026年前半で学習 → 後半で確認(12/7)
  相性理論: 当所(このバンク)の成績 − ふだんの成績
  展開理論: 自力型の数・主導権を取りそうなライン・その番手・もがき合い(自力型どうしの先行争い)
  風理論: 風速 × 脚質(先行は向かい風に弱い、など)
  勝ち上がり理論: 前の日の着順・勝ち上がり戦かどうか
"""
import numpy as np, pandas as pd, lightgbm as lgb
T = pd.read_parquet('/home/claude/data_k/k_nocome_T.parquet')
H = pd.read_parquet('/home/claude/data_k/k_hist.parquet')
R = pd.read_csv('/home/claude/data_k/wt_races.csv', dtype={'race_id': str})[['race_id', 'wind', 'weather', 'distance', 'lap']]
T = T.merge(H[['race_id', 'car', 'h_v_n', 'h_v_t3', 'h_v_win', 'h_t3_20', 'h_win20', 'h_series_prev', 'up', 'h_f_nige10', 'h_days']], on=['race_id', 'car'], how='left')
T = T.merge(R, on='race_id', how='left')
# --- 基本(win_fix と同じ) ---
T['lmk'] = np.log(T.mk.clip(1e-4)); T['lai'] = np.log(T.p.clip(1e-4)); T['ai_mk'] = T.lai - T.lmk
T['mk_rk'] = T.groupby('race_id').mk.rank(ascending=False); T['mk_gap'] = T.mk - T.groupby('race_id').mk.transform('max')
T['comp'] = T.groupby('race_id').mk.transform(lambda s: (s >= .1).sum())
BASE = ['lmk', 'lai', 'ai_mk', 'mk_rk', 'mk_gap', 'comp', 'p3', 'style', 'lpos', 'lsize', 'n_nige_style', 'line_has_nige', 'score_rank', 'score_diff', 'line_rank',
        'rec_acc', 'now_avg', 'now_last', 'prev_avg', 'form_t3', 'form_w', 'c_jiriki', 'c_tanki', 'c_jizai', 'c_mark', 'c_good', 'c_bad', 'n', 'gear', 'age', 'cls', 'race_cls', 'venue']
# --- 相性理論 ---
T['ai_v_t3'] = np.where(T.h_v_n >= 3, T.h_v_t3 - T.h_t3_20, np.nan); T['ai_v_w'] = np.where(T.h_v_n >= 3, T.h_v_win - T.h_win20, np.nan)
AISHO = ['ai_v_t3', 'ai_v_w', 'h_v_n']
# --- 展開理論 ---
T['nige_pow'] = T.k_nige / (T.k_nige + T.k_makuri + T.k_sashi + T.k_mark).replace(0, np.nan)   # 逃げで勝つ割合
lead = T[T.lpos == 1].copy()   # ラインの先頭
lead['lead_nige'] = lead.nige_pow.fillna(0) * (lead['style'] == 0)
g = lead.groupby('race_id')
T['n_jiriki_lead'] = T.race_id.map(g.apply(lambda d: ((d['style'] == 0) & (d.lsize >= 2)).sum()))   # 自力型が先頭のライン(2人以上)の数
# 主導権: 先頭の逃げ力が一番強いライン
top_line = g.apply(lambda d: d.loc[d.lead_nige.idxmax(), 'line_id'] if len(d) else -99)
T['in_shudo'] = (T.line_id == T.race_id.map(top_line)).astype(int)
T['shudo_banete'] = ((T.in_shudo == 1) & (T.lpos == 2)).astype(int)
sec = g.lead_nige.apply(lambda s: np.sort(s.values)[-2] if len(s) >= 2 else 0)
T['mogaki'] = T.race_id.map(sec)                     # 2番目に強い先行力(大きいほど先行争い=もがき合い)
T['mogaki_x_ban'] = T.mogaki * (T.lpos == 2)         # もがき合いのときの番手
T['mogaki_x_lead'] = T.mogaki * (T.lpos == 1) * (T['style'] == 0)
T['front_nige'] = T.race_id.astype(str) + '_' + T.line_id.astype(str)
fl = lead.assign(k=lead.race_id.astype(str) + '_' + lead.line_id.astype(str)).set_index('k').nige_pow
T['front_nige'] = T.front_nige.map(fl).where(T.lpos >= 2)   # 自分のラインの先頭の逃げ力(番手・3番手用)
TENKAI = ['n_jiriki_lead', 'in_shudo', 'shudo_banete', 'mogaki', 'mogaki_x_ban', 'mogaki_x_lead', 'front_nige', 'nige_pow']
# --- 風理論 ---
T['wind_x_nige'] = T.wind * (T['style'] == 0); T['wind_x_lead'] = T.wind * (T.lpos == 1)
T['rain'] = T.weather.astype(str).str.contains('雨').astype(int)
KAZE = ['wind', 'wind_x_nige', 'wind_x_lead', 'rain']
# --- 勝ち上がり理論 ---
T['series_prev'] = T.h_series_prev; T['up'] = T.up
KACHI = ['series_prev', 'up', 'h_days']
P = dict(objective='binary', learning_rate=0.02, num_leaves=15, min_data_in_leaf=300, feature_fraction=0.7, bagging_fraction=0.8, bagging_freq=1, lambda_l2=5, verbose=-1, num_threads=2)
def lo(x): x = x.clip(1e-4, .999); return np.log(x / (1 - x))
A = T[T.half == '前半']; B = T[T.half == '後半'].copy()
def run(F):
    m = lgb.train(P, lgb.Dataset(A[F].astype(float), A.win, init_score=lo(A.mk)), 400)
    z = m.predict(B[F].astype(float), raw_score=True) + lo(B.mk); s = pd.Series(1 / (1 + np.exp(-z)), index=B.index)
    q = s / s.groupby(B.race_id).transform('sum')
    return -np.log(np.clip(q[B.win == 1], 1e-9, 1)).mean(), m
print('後半 1着の対数損失(小さいほど良い)  オッズだけ', round(-np.log(B.mk[B.win == 1].clip(1e-9)).mean(), 4))
b, _ = run(BASE); print('今の補正', round(b, 4))
for nm, G in (('相性理論', AISHO), ('展開理論', TENKAI), ('風理論', KAZE), ('勝ち上がり理論', KACHI), ('全部', AISHO + TENKAI + KAZE + KACHI)):
    l, m = run(BASE + G); imp = pd.Series(m.feature_importance('gain'), index=BASE + G); imp = imp / imp.sum()
    print(f'+{nm}', round(l, 4), '差', round(l - b, 4), ' 重要度', imp[G].sort_values(ascending=False).head(4).round(3).to_dict(), flush=True)
# 理論ごとの素の効き(オッズに比べて実際どれだけ来たか、1着率10%以上)
Hh = B[B.mk >= .1]
for nm, key in (('展開: 主導権ラインの番手', Hh.shudo_banete), ('展開: もがき合い強(上位25%)のときの番手', (Hh.mogaki >= T.mogaki.quantile(.75)) & (Hh.lpos == 2)),
                ('展開: もがき合い強のときの先行', (Hh.mogaki >= T.mogaki.quantile(.75)) & (Hh.lpos == 1) & (Hh['style'] == 0)),
                ('相性: 当所の3着内がふだんより+15%以上', Hh.ai_v_t3 >= .15), ('相性: 当所の3着内がふだんより−15%以下', Hh.ai_v_t3 <= -.15),
                ('風: 風速4m以上の先行', (Hh.wind >= 4) & (Hh['style'] == 0)), ('勝ち上がり: 前の日1着', Hh.series_prev == 1)):
    d = Hh[key]; print(nm, len(d), '人  オッズ', round(d.mk.mean(), 3), '実際', round(d.win.mean(), 3), '比', round(d.win.mean() / max(d.mk.mean(), 1e-9), 2))
T.to_parquet('/home/claude/data_k/k_theory_T.parquet')
