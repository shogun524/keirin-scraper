"""競輪おすすめ: 合成3倍(今) vs 「頭が来たとき当たる見込み」で決める。2026年、頭=1着率15%以上"""
import pickle, itertools, numpy as np, pandas as pd
D = pickle.load(open('/home/claude/data_k/k_aite_cache.pkl', 'rb'))
rows = []
for yr, seg, n, J, O, P in D:
    if yr != '2026' and yr != 2026: continue
    w = np.argwhere(P > 0)
    if not len(w): continue
    win = tuple(map(int, w[0])); pay = float(P[win]); N = J.shape[0]
    p1 = J.sum((1, 2)); H = [h for h in range(N) if p1[h] >= .15]
    T = sorted([(k, J[k], O[k]) for k in itertools.permutations(range(N), 3) if J[k] > 0 and O[k] > 0], key=lambda t: -t[1])
    s = 0; tk = []
    for k, p, o in T:
        if k[0] not in H: continue
        if len(tk) >= 20: break
        if 1 / (s + 1 / o) < 3: continue
        tk.append(k); s += 1 / o
    rows.append(('合成3倍(今)', len(tk), win in tk, pay if win in tk else 0, win[0] in H))
    for cov in (.5, .6, .7, .8):
        for mx in (4, 6, 8):
            tk = []
            for h in H:
                L = [t for t in T if t[0][0] == h]; tot = sum(t[1] for t in L); cv = 0; c = 0
                for k, p, o in L:
                    if c >= mx or cv >= cov * tot: break
                    tk.append(k); cv += p; c += 1
            rows.append((f'見込み{int(cov*100)}% 最大{mx}点', len(tk), win in tk, pay if win in tk else 0, win[0] in H))
d = pd.DataFrame(rows, columns=['nm', 'pts', 'hit', 'ret', 'hw'])
g = d.groupby('nm', sort=False).agg(平均点数=('pts', 'mean'), 的中=('hit', 'mean'), ret=('ret', 'sum'), n=('pts', 'sum'))
g['頭が1着のとき的中'] = d[d.hw].groupby('nm', sort=False).hit.mean(); g['回収'] = g.ret / g.n / 100
print(g.drop(columns=['ret', 'n']).round(3).to_string())
