"""競輪: 直前にわかる情報の指数(12/6夜)
  今場所の成績(この開催の前の日までの着順)、前場所・前々場所の着順、
  調子指数 = 直近(今場所+前場所)の3着内率 − 4か月成績の3着内率 、 直近の1着率 − 4か月の1着率
  落車指数 = 直近(今場所+前場所)の落車・失格の数
  コメント = 自力・単騎・自在・3番手・「君/さん(誰かの後ろ)」・調子の良い言葉/悪い言葉
どれも本番のサイトでも取れる(出走表の 今場所・前場所・前々場所・コメント)。
評価: 2025で学習 → 2026年1〜3月で早期終了 → 2026年4月〜でテスト。元のAIと同じ手順で比べる。
"""
import sys, re, json, numpy as np, pandas as pd, lightgbm as lgb
sys.path.insert(0, '/home/claude/keirin-scraper/scripts')
import ml_ai

E = pd.read_csv('/home/claude/data_k/wt_entries.csv', dtype={'race_id': str})
R = pd.read_csv('/home/claude/data_k/wt_races.csv', dtype={'race_id': str, 'cup_id': str})
E = E.merge(R[['race_id', 'cup_id', 'date', 'start_at', 'venue']], on='race_id', how='left')
E = E[E.absent == 0].copy()
# 着: 落車・失格・故障は9(着外扱い)
E['fin'] = E['finish'].where(E['finish'].notna(), np.where(E['accident'].isin(['落車', '失格', '故障']), 9, np.nan))
E['acc'] = E['accident'].isin(['落車', '失格']).astype(int)
E = E.sort_values(['player_id', 'start_at'])

def meet_stats(E):
    """選手ごとに時系列で: 今場所(同じcup_idの前のレース)、前場所・前々場所(その前の別のcup)"""
    out = np.full((len(E), 9), np.nan)
    idx = {k: i for i, k in enumerate(E.index)}
    for pid, g in E.groupby('player_id', sort=False):
        cups = g['cup_id'].values; fin = g['fin'].values; acc = g['acc'].values; ii = [idx[k] for k in g.index]
        # cupごとの着順リスト(時系列)
        order = []; seen = {}
        for c in cups:
            if c not in seen: seen[c] = len(order); order.append(c)
        cf = {c: [] for c in order}; ca = {c: [] for c in order}
        for j in range(len(g)):
            c = cups[j]; k = seen[c]
            now = [x for x in cf[c] if not np.isnan(x)]
            prev = [x for x in cf[order[k - 1]] if not np.isnan(x)] if k >= 1 else []
            prev2 = [x for x in cf[order[k - 2]] if not np.isnan(x)] if k >= 2 else []
            a_now = sum(ca[c]); a_prev = sum(ca[order[k - 1]]) if k >= 1 else 0
            out[ii[j]] = [len(now), np.mean(now) if now else np.nan, np.mean([x <= 3 for x in now]) if now else np.nan,
                          (now[-1] if now else np.nan), np.mean(prev) if prev else np.nan, np.mean([x <= 3 for x in prev]) if prev else np.nan,
                          np.mean(prev2) if prev2 else np.nan, a_now + a_prev, sum(x == 1 for x in now + prev) / max(1, len(now + prev))]
            cf[c].append(fin[j]); ca[c].append(acc[j])
    cols = ['now_n', 'now_avg', 'now_t3', 'now_last', 'prev_avg', 'prev_t3', 'prev2_avg', 'rec_acc', 'rec_w']
    return pd.DataFrame(out, index=E.index, columns=cols)

S = meet_stats(E); E = E.join(S)
tot = (E['first'] + E['second'] + E['third'] + E['others']).replace(0, np.nan)
rec_t3 = (E['now_t3'].fillna(0) * E['now_n'].fillna(0) + E['prev_t3'].fillna(E['now_t3']).fillna(0) * 3) / (E['now_n'].fillna(0) + 3)
E['form_t3'] = rec_t3 - (E['first'] + E['second'] + E['third']) / tot          # 調子指数(3着内)
E['form_w'] = E['rec_w'] - E['first'] / tot                                         # 調子指数(1着)
c = E['comment'].fillna('')
KW = {'c_jiriki': '自力|先行|逃げ|カマシ|仕掛', 'c_tanki': '単騎', 'c_jizai': '自在|何でも|臨機|流れ', 'c_sanban': '３番手|3番手|三番手',
      'c_mark': '君|さん|へ。|へ$|後ろ|付いて|ついて|番手', 'c_good': '良い|いい|良く|上向|好調|軽い|仕上が|戻って|手応え',
      'c_bad': '悪|重い|疲れ|痛|怪我|ケガ|不安|落車|まだ|いまいち|イマイチ|調整'}
for k, v in KW.items(): E[k] = c.str.contains(v).astype(int)
NEW = ['now_n', 'now_avg', 'now_t3', 'now_last', 'prev_avg', 'prev_t3', 'prev2_avg', 'rec_acc', 'form_t3', 'form_w'] + list(KW)
E[['race_id', 'car'] + NEW].to_parquet('/home/claude/data_k/k_pre.parquet')

X = pd.read_parquet('/home/claude/data_k/ml_feats.parquet')
X = X.merge(E[['race_id', 'car', 'date'] + NEW], on=['race_id', 'car'], how='left')
X = X[X.finish.notna()].copy(); X['win'] = (X.finish == 1).astype(int); X['top3'] = (X.finish <= 3).astype(int)
for c2 in ('form_t3', 'now_avg'):   # レース内の比較
    g = X.groupby('race_id')[c2]; X[c2 + '_dev'] = X[c2] - g.transform('mean'); X[c2 + '_rk'] = g.rank(ascending=(c2 == 'now_avg'), method='min')
NEW += ['form_t3_dev', 'form_t3_rk', 'now_avg_dev', 'now_avg_rk']
P = dict(objective='binary', learning_rate=0.03, num_leaves=31, min_data_in_leaf=100, feature_fraction=0.8, bagging_fraction=0.8, bagging_freq=1, lambda_l2=1.0, verbose=-1, num_threads=2)
def soft(raw, rid):
    s = pd.Series(raw, index=rid.index); e = np.exp(s - s.groupby(rid).transform('max')); return (e / e.groupby(rid).transform('sum')).values
tr = X.yr == '2025'; va = (X.yr == '2026') & (X.date < 20260401); te = (X.yr == '2026') & (X.date >= 20260401)
print('テスト', X[te].race_id.nunique(), 'レース')
from sklearn.metrics import roc_auc_score
res = {}
for nm, F in (('元のAI', ml_ai.FEATS), ('+直前の指数', ml_ai.FEATS + NEW)):
    out = {}
    for tg in ('win', 'top3'):
        m = lgb.train(P, lgb.Dataset(X.loc[tr, F], X.loc[tr, tg]), 3000, valid_sets=[lgb.Dataset(X.loc[va, F], X.loc[va, tg])], callbacks=[lgb.early_stopping(100, verbose=False)])
        raw = m.predict(X.loc[te, F], raw_score=True, num_iteration=m.best_iteration); out[tg] = m.best_iteration
        if tg == 'win':
            p = soft(raw, X.loc[te, 'race_id']); d = pd.DataFrame({'r': X.loc[te, 'race_id'].values, 'p': p, 'y': X.loc[te, 'win'].values})
            ll = -np.log(np.clip(d[d.y == 1].p, 1e-9, 1)).mean(); top = d.loc[d.groupby('r').p.idxmax()].y.mean()
            print(nm, '1着の対数損失', round(ll, 4), '本命の勝率', round(top, 4), flush=True)
            if nm != '元のAI':
                imp = pd.Series(m.feature_importance('gain'), index=F); imp = imp / imp.sum(); print('  直前の指数の重要度', imp[NEW].sort_values(ascending=False).head(10).round(4).to_dict())
        else:
            print(nm, '3着内AUC', round(roc_auc_score(X.loc[te, 'top3'], raw), 4), flush=True)
    res[nm] = out
json.dump(dict(NEW=NEW, it=res), open('/home/claude/data_k/k_pre_res.json', 'w'), ensure_ascii=False)
