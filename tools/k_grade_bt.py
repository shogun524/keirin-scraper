"""競輪: 重賞(G1・G2・G3)だけで、買い方の回収率・的中率を調べる(12/10)。
サイトのAIを、WINTICKETで取ってあった過去のレース(2026年7月〜11月中旬)で再現して、確定オッズ・払戻で数える。
  ・機械学習AI(ml_ai)は2025年だけで学習し直したものに差し替え(2026年を学習に使わない)
  ・1着率の補正(win_fix)は2026年前半で作ったものなので、確認は7月以降だけ
比べのため、一般戦(F1・F2)も同じ期間から同じ数だけ無作為に取って同じように数える。
使い方: python tools/k_grade_bt.py
"""
import sys, os, json, gzip, ast, random, numpy as np, pandas as pd, lightgbm as lgb
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.join(HERE, "..", "scripts")); sys.path.insert(0, HERE)
import ml_ai, model, market_fix
from k_ex import racer_dict, P as LGBP
WT = os.environ.get("WT", "/home/claude/wt")


def ml_2025():
    """ml_ai を2025年だけで学習し直して差し替える"""
    X = pd.read_parquet(f"{WT}/ml_feats_pre.parquet")
    E = pd.read_csv(f"{WT}/wt_entries.csv", dtype={"race_id": str}, usecols=["race_id", "car", "finish"], low_memory=False)
    R = pd.read_csv(f"{WT}/wt_races.csv", dtype={"race_id": str}, usecols=["race_id", "date"])
    X = X.merge(E, on=["race_id", "car"]).merge(R, on="race_id"); X = X[X.finish.notna()]
    it = json.load(open(f"{WT}/k_ex_res.json"))["今のAI"]
    for tg, y in (("win", X.finish == 1), ("top3", X.finish <= 3)):
        tr = X.date < 20260101
        ml_ai._MODELS[tg] = lgb.train(LGBP, lgb.Dataset(X.loc[tr, ml_ai.FEATS_PRE], y[tr].astype(int)), it[tg])
    print("ml_ai を2025年だけで学習し直しました", flush=True)


def load(n_gen):
    R = pd.read_csv(f"{WT}/wt_races.csv", dtype={"race_id": str})
    R = R[(R.date >= 20260701)]
    G = R[R.grade.isin(["G1", "G2", "G3", "GP"])]; F = R[R.grade.isin(["F1", "F2"])]
    random.seed(0); F = F.loc[random.sample(list(F.index), min(n_gen, len(F)))]
    keep = set(G.race_id) | set(F.race_id)
    O = {}
    for l in gzip.open(f"{WT}/wt_odds.jsonl.gz", "rt"):
        d = json.loads(l)
        if d["race_id"] not in keep: continue
        try:
            lv = lambda x: x if isinstance(x, dict) else ast.literal_eval(x)
            od = lv(d["odds"]).get("3連単") or []; pay = lv(d["payoff"]).get("3連単") or {}
        except Exception: continue
        o3 = {tuple(int(c) for c in k.split(".")): float(v) for k, v, *_ in od if v}
        if o3 and pay: O[d["race_id"]] = (o3, {tuple(int(c) for c in k.split(".")): int(v) for k, v in pay.items()})
    E = pd.read_csv(f"{WT}/wt_entries.csv", dtype={"race_id": str, "player_id": str}, low_memory=False)
    RR = pd.read_csv(f"{WT}/wt_races.csv", dtype={"race_id": str, "cup_id": str}, usecols=["race_id", "cup_id", "start_at"])
    E = E.merge(RR, on="race_id", how="left")
    IX = recent_index(E[E.absent == 0])
    E = E[E.race_id.isin(O) & (E.absent == 0)]
    return pd.concat([G.assign(kind="重賞"), F.assign(kind="一般")]), E, O, IX


def recent_index(E_all):
    """選手ごとの過去の出走(発走時刻・開催・着) → 出走表の「今場所・前場所・前々場所」を作る用"""
    E_all = E_all.sort_values("start_at")
    fin = E_all["finish"].map(lambda x: str(int(x)) if x == x else "").where(E_all["finish"].notna(), E_all["accident"].fillna("").str[:1])
    return {pid: (g.start_at.values, g.cup_id.values, fin.loc[g.index].values) for pid, g in E_all.assign(fin=fin).groupby("player_id")}


def recent_of(IX, pid, t, cup):
    if pid not in IX: return {"now": [], "prev": [], "prev2": []}
    ts, cups, fins = IX[pid]; j = np.searchsorted(ts, t)
    now = [{"finish": f} for tt, c, f in zip(ts[:j], cups[:j], fins[:j]) if c == cup]
    order = []
    for c in cups[:j][::-1]:
        if c != cup and c not in order: order.append(c)
        if len(order) >= 2: break
    pv = [[{"finish": f} for c, f in zip(cups[:j], fins[:j]) if c == oc] for oc in order]
    return {"now": now, "prev": pv[0] if pv else [], "prev2": pv[1] if len(pv) > 1 else []}


def strategies(P, O3, N):
    p1 = {a: sum(v for k, v in P.items() if k[0] == a) for a in N}
    fav = max(N, key=lambda a: p1[a])
    def colored(h):
        tot = p1[h] or 1; v = {}
        for a in N:
            if a == h: continue
            q2 = sum(p for k, p in P.items() if k[0] == h and k[1] == a) / tot; q3 = sum(p for k, p in P.items() if k[0] == h and k[2] == a) / tot
            v[a] = (q2, q3, q2 + q3)
        col = set()
        for i in range(3):
            vals = sorted({x[i] for x in v.values()}, reverse=True)[:2]
            col |= {a for a, x in v.items() if x[i] > 0 and x[i] in vals}
        return col
    col = colored(fav); rest = [a for a in N if a != fav and a not in col]
    A = [(fav, b, c) for b in col for c in rest] + [(fav, c, b) for b in col for c in rest]
    A_plus = A + [(fav, b, c) for b in col for c in col if b != c]
    Bh = [x for x in N if x != fav and p1[x] >= .10]; B = []; B2 = []
    for x in Bh:
        others = [a for a in N if a not in (x, fav)]
        B += [(x, fav, c) for c in others] + [(x, c, fav) for c in others]
        cx = [a for a in colored(x) if a != fav]
        B2 += [(x, fav, c) for c in cx] + [(x, c, fav) for c in cx]
    rec = []
    for h in [a for a in N if p1[a] >= .15]:
        L = sorted([(k, p) for k, p in P.items() if k[0] == h], key=lambda t: -t[1]); cv = 0
        for k, p in L:
            if len([t for t in rec if t[0] == h]) >= 4 or cv >= .6 * p1[h]: break
            rec.append(k); cv += p
    return {"参考 サイトのおすすめ": rec, "① 本命-色=それ以外": A, "①+ 色どうしも": A_plus, "② 10%以上頭-本命=総流し": B,
            "②' 10%以上頭-本命=頭の色": B2, "①+②' 合わせて": A_plus + B2}


def main():
    ml_2025()
    races, E, O, IX = load(2500)
    rows = []; n = 0; LAB = []
    for r in races.itertuples():
        g = E[E.race_id == r.race_id]
        if r.race_id not in O or len(g) < 5: continue
        o3, pay = O[r.race_id]
        racers = []
        for x in g.itertuples():
            d = racer_dict(x); tot = (x.first or 0) + (x.second or 0) + (x.third or 0) + (x.others or 0)
            d.update(name=x.name, souhyou=3.0, pref="", win_rate=round(100 * (x.first or 0) / tot, 1) if tot else 0, rentai2=round(100 * ((x.first or 0) + (x.second or 0)) / tot, 1) if tot else 0,
                     rentai3=round(100 * ((x.first or 0) + (x.second or 0) + (x.third or 0)) / tot, 1) if tot else 0, recent=recent_of(IX, x.player_id, x.start_at, x.cup_id))
            racers.append(d)
        try:
            res = model.predict_race(racers, r.line_text if isinstance(r.line_text, str) else "", venue_slug=r.venue_slug, race_title=str(r.race_type))
            market_fix.apply(res, racers, o3)
        except Exception as e:  # noqa: BLE001
            if n < 3: print("[ERR]", repr(e)[:300])
            continue
        combos = (res.get("trifecta") or {}).get("combos") or []
        tot = sum(c["prob"] for c in combos)
        if not tot: continue
        P = {(c["first"], c["second"], c["third"]): c["prob"] / tot for c in combos}
        N = sorted({int(x.car) for x in g.itertuples()})
        win = list(pay.keys())[0]; py = pay[win]
        # 本命のラベル(サイトの favRisk と同じ): 混戦=2、やや不安=1
        p1 = {a: sum(v for k, v in P.items() if k[0] == a) for a in N}; t2 = {a: sum(v for k, v in P.items() if a in k[:2]) for a in N}
        srt = sorted(N, key=lambda a: -p1[a]); f0 = srt[0]; t = p1[f0]; gap = t - p1[srt[1]]; cv = t / t2[f0] if t2[f0] > 0 else 1
        lab = 2 if (t < .30 or gap <= .05 or cv < .55) else 1 if (t < .40 or gap <= .10 or cv < .60) else 0
        LAB.append(dict(kind=r.kind, grade=r.grade, lab=lab, p1=t, gap=gap, cv=cv, fav_w=int(win[0] == f0), fav_t2=int(f0 in win[:2]), fav_t3=int(f0 in win), month=r.date // 100))
        for nm, T in strategies(P, o3, N).items():
            T = list(dict.fromkeys(T))
            rows.append(dict(kind=r.kind, grade=r.grade, nm=nm, pts=len(T), buy=len(T) > 0, hit=win in T, ret=py if win in T else 0, month=r.date // 100))
        n += 1
        if n % 500 == 0: print(n, flush=True)
    d = pd.DataFrame(rows); d.to_parquet(f"{WT}/k_grade_bt.parquet"); pd.DataFrame(LAB).to_parquet(f"{WT}/k_label.parquet")
    for kind in ("重賞", "一般"):
        s = d[(d.kind == kind) & d.buy]
        print(f"\n== {kind} {d[(d.kind == kind) & (d.nm == '参考 サイトのおすすめ')].shape[0]}レース")
        g = s.groupby("nm", sort=False).agg(買ったレース=("pts", "size"), 平均点数=("pts", "mean"), 的中率=("hit", "mean"), 払戻=("ret", "sum"), 点=("pts", "sum"))
        g["回収率"] = g.払戻 / (g.点 * 100)
        g["最大の1本を除く"] = [(x.ret.sum() - x.ret.max()) / (x.pts.sum() * 100) for _, x in s.groupby("nm", sort=False)]
        print(g.drop(columns=["払戻", "点"]).round(3).to_string())
        if kind == "重賞":
            m = s.groupby(["nm", "month"], sort=False).apply(lambda x: round(x.ret.sum() / (x.pts.sum() * 100), 2)).unstack(); print(m.to_string())
            m = s.groupby(["nm", "grade"], sort=False).apply(lambda x: round(x.ret.sum() / (x.pts.sum() * 100), 2)).unstack(); print(m.to_string())


if __name__ == "__main__":
    main()
