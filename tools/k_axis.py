"""競輪: 本命が「頭向き」(1着固定)か「軸向き」(2・3着もある)かを自動で決めるルールを探す(12/11)。
1) サイトのAIを過去のレース(2026年7月〜11月中旬)で再現し、確定オッズ・払戻と、本命の材料(出走表・AIの数字)を集める
   ・機械学習AIは2025年だけで学習し直したもの(2026年を学習に使わない)。1着率の補正(win_fix)は2026年前半で作ったもの
2) 買い方: サイトのおすすめ(1着率15%以上を頭、頭ごとに確率の高い順に、その頭の60%を覆うか4点まで)。
   本命だけ、ルールで「軸向き」と決めたら、本命の頭の目の代わりに「本命が1〜3着のどこかに入る目」を確率の高い順に
   (本命が3着内に入る確率の60%を覆うか、軸の点数の上限まで)買う
3) 7〜9月でルール(材料1つ・2つのしきい値)を探して回収率が一番高いものを選び、10〜11月で確かめる
使い方: python tools/k_axis.py replay  → /home/claude/wt/k_axis.pkl
        python tools/k_axis.py search
"""
import sys, os, json, gzip, ast, pickle, itertools, numpy as np, pandas as pd
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.join(HERE, "..", "scripts")); sys.path.insert(0, HERE)
WT = os.environ.get("WT", "/home/claude/wt")


def replay():
    import ml_ai, model, market_fix
    from k_ex import racer_dict
    from k_grade_bt import ml_2025, recent_index, recent_of
    ml_2025()
    R = pd.read_csv(f"{WT}/wt_races.csv", dtype={"race_id": str, "cup_id": str})
    R = R[R.date >= 20260701]
    keep = set(R.race_id); O = {}
    for l in gzip.open(f"{WT}/wt_odds.jsonl.gz", "rt"):
        d = json.loads(l)
        if d["race_id"] not in keep: continue
        lv = lambda x: x if isinstance(x, dict) else ast.literal_eval(x)
        try:
            od = lv(d["odds"]).get("3連単") or []; pay = lv(d["payoff"]).get("3連単") or {}
        except Exception: continue
        o3 = {tuple(int(c) for c in k.split(".")): float(v) for k, v, *_ in od if v}
        if o3 and pay: O[d["race_id"]] = (o3, {tuple(int(c) for c in k.split(".")): int(v) for k, v in pay.items()})
    RR = pd.read_csv(f"{WT}/wt_races.csv", dtype={"race_id": str, "cup_id": str}, usecols=["race_id", "cup_id", "start_at"])
    E = pd.read_csv(f"{WT}/wt_entries.csv", dtype={"race_id": str, "player_id": str}, low_memory=False).merge(RR, on="race_id", how="left")
    IX = recent_index(E[E.absent == 0])
    E = E[E.race_id.isin(O) & (E.absent == 0)]
    G = dict(tuple(E.groupby("race_id")))
    out = []
    for r in R.itertuples():
        g = G.get(r.race_id)
        if r.race_id not in O or g is None or len(g) < 5: continue
        o3, pay = O[r.race_id]
        racers = []
        for x in g.itertuples():
            d = racer_dict(x); tot = (x.first or 0) + (x.second or 0) + (x.third or 0) + (x.others or 0)
            d.update(name=x.name, souhyou=3.0, pref="", win_rate=round(100 * (x.first or 0) / tot, 1) if tot else 0, rentai2=round(100 * ((x.first or 0) + (x.second or 0)) / tot, 1) if tot else 0,
                     rentai3=round(100 * ((x.first or 0) + (x.second or 0) + (x.third or 0)) / tot, 1) if tot else 0, recent=recent_of(IX, x.player_id, x.start_at, x.cup_id))
            racers.append(d)
        lt = r.line_text if isinstance(r.line_text, str) else ""
        try:
            res = model.predict_race(racers, lt, venue_slug=r.venue_slug, race_title=str(r.race_type))
            market_fix.apply(res, racers, o3)
            D = ml_ai.features(racers, lt, r.venue_slug, str(r.race_type))
        except Exception:
            continue
        combos = (res.get("trifecta") or {}).get("combos") or []
        tot = sum(c["prob"] for c in combos)
        if not tot: continue
        P = {(c["first"], c["second"], c["third"]): c["prob"] / tot for c in combos}
        win = list(pay.keys())[0]
        # 市場(オッズ)だけの1着率
        inv = {k: 1 / v for k, v in o3.items()}; s = sum(inv.values())
        mp1 = {}
        for k, v in inv.items(): mp1[k[0]] = mp1.get(k[0], 0) + v / s
        out.append(dict(race_id=r.race_id, date=r.date, grade=r.grade, N=sorted(int(c) for c in g.car),
                        P=P, o3=o3, win=win, pay=pay[win], mp1=mp1, D=D.set_index("car").to_dict("index")))
        if len(out) % 1000 == 0: print(len(out), flush=True)
    pickle.dump(out, open(f"{WT}/k_axis.pkl", "wb")); print("保存", len(out))


# ---------- 買い方
COV, MAXH = .6, 4


def recs(P, N, fav_mode="頭", axis_cov=.6, axis_max=8):
    p1 = {a: sum(v for k, v in P.items() if k[0] == a) for a in N}
    fav = max(N, key=lambda a: p1[a])
    out = []
    for h in [a for a in N if p1[a] >= .15]:
        if h == fav and fav_mode == "軸": continue
        L = sorted([(k, p) for k, p in P.items() if k[0] == h], key=lambda t: -t[1]); cv = 0; c = 0
        for k, p in L:
            if c >= MAXH or cv >= COV * p1[h]: break
            out.append(k); cv += p; c += 1
    if fav_mode == "軸":
        t3 = sum(v for k, v in P.items() if fav in k)
        L = sorted([(k, p) for k, p in P.items() if fav in k], key=lambda t: -t[1]); cv = 0; c = 0
        for k, p in L:
            if c >= axis_max or cv >= axis_cov * t3: break
            if k not in out: out.append(k); c += 1
            cv += p
    return out


def feats(x):
    """本命の材料(AIの数字・出走表)"""
    P, N = x["P"], x["N"]
    p1 = {a: sum(v for k, v in P.items() if k[0] == a) for a in N}
    t2 = {a: sum(v for k, v in P.items() if a in k[:2]) for a in N}; t3 = {a: sum(v for k, v in P.items() if a in k) for a in N}
    s = sorted(N, key=lambda a: -p1[a]); f = s[0]
    d = x["D"].get(f, {})
    out = dict(ai_p1=p1[f], ai_t2=t2[f], ai_t3=t3[f], head_ratio=p1[f] / t3[f] if t3[f] else 1, gap=p1[f] - p1[s[1]], second_p1=p1[s[1]],
               mk_p1=x["mp1"].get(f, np.nan), ai_minus_mk=p1[f] - x["mp1"].get(f, np.nan), n=len(N),
               n10=sum(1 for a in N if p1[a] >= .10 and a != f))
    for k, v in d.items():   # 出走表から作った材料(機械学習AIの特徴量)は全部
        if isinstance(v, (int, float, np.integer, np.floating)) and not isinstance(v, bool): out["c_" + k] = float(v)
    return out


def evaluate(X, choose, **kw):
    pts = ret = hit = 0
    for x, f in X:
        m = choose(f)
        T = recs(x["P"], x["N"], m, **kw)
        pts += len(T)
        if x["win"] in T: ret += x["pay"]; hit += 1
    return ret / (pts * 100) if pts else 0, hit / len(X), pts / len(X)


def prep(data, **kw):
    """レースごとに「頭で買ったとき」「軸で買ったとき」の点数・払戻を先に数えておく"""
    rows = []
    for x in data:
        f = feats(x)
        for m in ("頭", "軸"):
            T = recs(x["P"], x["N"], m, **kw); h = x["win"] in T
            f[f"pts_{m}"] = len(T); f[f"ret_{m}"] = x["pay"] if h else 0; f[f"hit_{m}"] = int(h)
        f["date"] = x["date"]; f["grade"] = x["grade"]; rows.append(f)
    return pd.DataFrame(rows)


def roi(F, ax):
    pts = np.where(ax, F.pts_軸, F.pts_頭).sum(); ret = np.where(ax, F.ret_軸, F.ret_頭).sum(); hit = np.where(ax, F.hit_軸, F.hit_頭).mean()
    return ret / (pts * 100), hit, pts / len(F)


def search():
    data = pickle.load(open(f"{WT}/k_axis.pkl", "rb"))
    for kw in (dict(axis_cov=.5, axis_max=6), dict(axis_cov=.6, axis_max=8), dict(axis_cov=.7, axis_max=10)):
        F = prep(data, **kw); tu = F.date < 20261001; te = ~tu
        print("軸の広さ", kw, "いつも頭 調整", tuple(round(v, 3) for v in roi(F[tu], np.zeros(tu.sum(), bool))), "確認", tuple(round(v, 3) for v in roi(F[te], np.zeros(te.sum(), bool))),
              "| いつも軸 調整", tuple(round(v, 3) for v in roi(F[tu], np.ones(tu.sum(), bool))), "確認", tuple(round(v, 3) for v in roi(F[te], np.ones(te.sum(), bool))))
    F = prep(data); F.to_parquet(f"{WT}/k_axis_feats.parquet")
    tu = (F.date < 20261001).values; te = ~tu; T, S = F[tu], F[te]
    print("レース数 調整(7〜9月)", tu.sum(), "確認(10〜11月)", te.sum())
    cols = [c for c in F.columns if c not in ("date", "grade") and not c.startswith(("pts_", "ret_", "hit_")) and F[c].nunique() > 1]
    res = []
    for c in cols:
        v = T[c].values
        for th in np.unique(np.nanquantile(v[~np.isnan(v)], np.linspace(.1, .9, 9))):
            for side in (">=", "<"):
                ax = (v >= th) if side == ">=" else (v < th); ax = ax & ~np.isnan(v)
                if .05 <= ax.mean() <= .95: res.append((roi(T, ax)[0], c, side, th, ax.mean()))
    res.sort(key=lambda t: -t[0])
    def apply(D, c, side, th):
        v = D[c].values; ax = (v >= th) if side == ">=" else (v < th); return ax & ~np.isnan(v)
    print("\n材料1つ: 「軸にする」条件(7〜9月の回収率が高い順)")
    for r, c, side, th, sh in res[:15]:
        print(f"  {c} {side} {th:.3f} 軸{sh:.0%} 調整 {tuple(round(v, 3) for v in roi(T, apply(T, c, side, th)))} | 確認 {tuple(round(v, 3) for v in roi(S, apply(S, c, side, th)))} 軸{apply(S, c, side, th).mean():.0%}")
    top = res[:12]; res2 = []
    for (r1, c1, s1, t1, _), (r2, c2, s2, t2, _) in itertools.combinations(top, 2):
        if c1 == c2: continue
        for op in ("and", "or"):
            a, b = apply(T, c1, s1, t1), apply(T, c2, s2, t2); ax = (a & b) if op == "and" else (a | b)
            if .05 <= ax.mean() <= .95: res2.append((roi(T, ax)[0], (c1, s1, t1, op, c2, s2, t2), ax.mean()))
    res2.sort(key=lambda t: -t[0])
    print("\n材料2つ")
    for r, (c1, s1, t1, op, c2, s2, t2), sh in res2[:8]:
        A = lambda D: (apply(D, c1, s1, t1) & apply(D, c2, s2, t2)) if op == "and" else (apply(D, c1, s1, t1) | apply(D, c2, s2, t2))
        print(f"  {c1}{s1}{t1:.3f} {op} {c2}{s2}{t2:.3f} 軸{sh:.0%} 調整 {tuple(round(v, 3) for v in roi(T, A(T)))} | 確認 {tuple(round(v, 3) for v in roi(S, A(S)))}")
    pickle.dump(dict(res=res[:40], res2=res2[:40]), open(f"{WT}/k_axis_res.pkl", "wb"))


if __name__ == "__main__":
    replay() if sys.argv[1] == "replay" else search()
