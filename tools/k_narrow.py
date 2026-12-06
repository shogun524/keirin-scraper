"""機械的に買い目を絞る: 2026年後半(補正モデルの学習に使っていない)で、合成3倍・確率順・最大20点"""
import pickle, itertools, numpy as np, pandas as pd
D = pickle.load(open('/home/claude/data_k/k_aite_cache.pkl', 'rb')); rids = pickle.load(open('/home/claude/data_k/k_aite_rids.pkl', 'rb'))
Q = pd.read_parquet('/home/claude/data_k/k_q_late.parquet'); G = {r: g.set_index('car') for r, g in Q.groupby('race_id')}
def run(T, H, cap=3.0, mx=20):
    s = 0; tk = []
    for k, p, o in T:
        if k[0] not in H: continue
        if len(tk) >= mx: break
        if 1 / (s + 1 / o) < cap: continue
        tk.append(k); s += 1 / o
    return tk
rows = []
for i, (yr, seg, n, J, O, P) in enumerate(D):
    g = G.get(rids[i])
    if g is None: continue
    w = np.argwhere(P > 0)
    if not len(w): continue
    win = tuple(map(int, w[0])); pay = float(P[win]); N = J.shape[0]
    p1 = J.sum((1, 2)); p3 = p1 + J.sum((0, 2)) + J.sum((0, 1))
    q = np.array([g.q.get(c, np.nan) for c in range(N)]); mk = np.array([g.mk.get(c, np.nan) for c in range(N)])
    r = np.where(np.isnan(q) | np.isnan(mk) | (mk <= 0), 1, q / np.where(mk > 0, mk, 1))
    # 補正した出目確率: 1着の選手ごとに q/mk 倍
    J2 = J * r[:, None, None]; J2 = J2 / J2.sum(); p1b = J2.sum((1, 2))
    def combos(JJ, ok23=None):
        return sorted([(k, JJ[k], O[k]) for k in itertools.permutations(range(N), 3) if JJ[k] > 0 and O[k] > 0 and (ok23 is None or (ok23[k[1]] and ok23[k[2]]))], key=lambda t: -t[1])
    T0 = combos(J); kesi = p3 >= .10; T3 = combos(J2, kesi)
    H0 = set(np.where(p1 >= .15)[0]); thin = set(np.where((p1 >= .10) & (r < .85))[0])
    S = {'今のおすすめ(15%以上を頭)': run(T0, H0),
         '「1着薄い」を頭から外す': run(T0, H0 - thin),
         '補正した1着率で15%以上を頭': run(combos(J2), set(np.where(p1b >= .15)[0])),
         '補正+消し(3着内10%未満)を2・3着から外す': run(T3, set(np.where(p1b >= .15)[0])),
         '補正+消し外す+頭は上位2人まで': run(T3, set([h for h in np.argsort(-p1b)[:2] if p1b[h] >= .15]))}
    for nm, tk in S.items():
        hit = win in tk; rows.append((nm, len(tk), hit, pay if hit else 0, len(tk) == 0))
d = pd.DataFrame(rows, columns=['nm', 'pts', 'hit', 'ret', 'none'])
G2 = d.groupby('nm', sort=False).agg(レース=('pts', 'size'), 平均点数=('pts', 'mean'), 的中=('hit', 'mean'), ret=('ret', 'sum'), 点=('pts', 'sum'), 買えない=('none', 'mean'))
G2['回収'] = G2.ret / G2.点 / 100; print(G2.drop(columns=['ret', '点']).round(3).to_string())
