"""12/30夜: オッズが出る前の「AI × 予想オッズ」の混ぜ方(ml_ai_mkt.json の a, b)を、新しいAIの数字で決め直す。
予想オッズのモデル(ml_ai_mkt.txt)は2026/1〜4で学習しているので、確認は2026/5〜11だけ: 5〜8月で決めて9〜11月で確認 / その逆"""
import sys, json, numpy as np, pandas as pd, lightgbm as lgb
from scipy.optimize import minimize
sys.path.insert(0, "/home/claude/keirin-scraper/scripts"); import ml_ai
te = pd.read_parquet("/home/claude/data_k/k_scen_te.parquet")
X = pd.read_parquet("/home/claude/data_k/k_exv_X.parquet", columns=None)
X = X[X.yr == "2026"]
mm = ml_ai._load("mkt"); z = mm.predict(X[mm.feature_name()].astype(float), raw_score=True)
e = np.exp(z - pd.Series(z, index=X.index).groupby(X.race_id).transform("max").values); X["pm"] = e / pd.Series(e, index=X.index).groupby(X.race_id).transform("sum").values
te = te.merge(X[["race_id", "car", "pm"]], on=["race_id", "car"], how="left")
a0 = 0.6; zz = np.exp(a0 * np.log(te["p_win_今の本番"].clip(1e-9)) + (1 - a0) * np.log(te.sc_win.clip(1e-9))); te["p"] = zz / zz.groupby(te.race_id).transform("sum")
te = te[te.ym >= 202605].copy(); te["g"] = np.where(te.ym <= 202608, "5-8月", "9-11月")
def blend(d, a, b):
    z = np.exp(a * np.log(d.p.clip(1e-9)) + b * np.log(d.pm.clip(1e-9))); return z / z.groupby(d.race_id).transform("sum")
ll = lambda d, q: -np.log(q[d.win == 1].clip(1e-9)).mean()
top = lambda d, q: d.loc[q.groupby(d.race_id).idxmax()].win.mean() * 100
res = {}
for fit_g, chk_g in (("5-8月", "9-11月"), ("9-11月", "5-8月")):
    A = te[te.g == fit_g]; B = te[te.g == chk_g]
    o = minimize(lambda v: ll(A, blend(A, v[0], v[1])), [0.6, 0.4], method="Nelder-Mead"); a, b = o.x; res[fit_g] = (a, b)
    print(f"{fit_g}で決めた a={a:.3f} b={b:.3f} → {chk_g}: AIだけ LL {ll(B, B.p):.4f} 本命 {top(B, B.p):.2f}% / 今の a,b(0.395,0.408) LL {ll(B, blend(B, .3951, .4075)):.4f} 本命 {top(B, blend(B, .3951, .4075)):.2f}% / 新しい a,b LL {ll(B, blend(B, a, b)):.4f} 本命 {top(B, blend(B, a, b)):.2f}%")
o = minimize(lambda v: ll(te, blend(te, v[0], v[1])), [0.6, 0.4], method="Nelder-Mead"); print("全部(5〜11月)で決めると", o.x.round(4))
if "--save" in sys.argv:
    json.dump({"a": round(float(o.x[0]), 4), "b": round(float(o.x[1]), 4), "note": "12/30夜: 新しいAI(展開+主導権+EX+場ごと+展開シナリオ)向けに決め直し。1着率 = AI^a × 予想オッズの1着率^b(レースで合計1)。2026/5〜8で決めて9〜11で確認・その逆(tools/k_blendmkt2.py)"},
              open("scripts/ml_ai_mkt.json", "w"), ensure_ascii=False); print("保存しました")
