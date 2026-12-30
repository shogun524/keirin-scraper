"""競輪: WINTICKETの「EXデータ」を自前のデータで作り直す(12/10)。
WINTICKETで取ってあった過去のレース(2025/1〜2026/11中旬)から、選手ごとに条件別の着順(1着・2着・3着・着外)を数える。
  位置別   : ライン先頭(2車以上のラインの先頭) / 番手 / 3番手以降 / 単騎
  レース種別: 予選 / 準決勝 / 決勝 / シード戦(初日特選など) / 敗者戦(一般・選抜・特選)
  周長別   : 333 / 400 / 500 バンク
  天候別   : 晴れ / 曇り / 雨 / 雪
  時間帯別 : モーニング / デイ / ナイター / ミッドナイト(その開催日の1Rの発走時刻で決める)
  戦法別   : ちぎり率(ライン先頭で3着内に入り、番手が着外) / ちぎられ率(番手で、先頭が3着内なのに自分は着外)
※ かまし・つっぱり・飛びつき・競りは、レースの中の動きのデータが無いので作れない。

使い方:
  python tools/k_ex.py eval   … AIに入れて効くか(2025で学習、2026年1〜3月で止めどころ、2026年4月〜で確認)
  python tools/k_ex.py save   … 本番用: AIを全期間で作り直して保存 + 選手ごとの表 scripts/k_ex.json
  python tools/k_ex.py table  … 表示用の表 scripts/k_ex.json だけ作る
結果(12/10): 2026年4月〜で 1着の対数損失 1.4497→1.4492、3着内AUC 0.7761→0.7754。ほぼ変わらないのでAIには入れず、表示だけ(table)
"""
import sys, os, json, re, numpy as np, pandas as pd, lightgbm as lgb
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.join(HERE, "..", "scripts"))
import ml_ai
WT = os.environ.get("WT", "/home/claude/wt")
B333 = {"前橋", "小田原", "伊東", "奈良", "富山", "松戸", "防府"}; B500 = {"大宮", "宇都宮", "高知"}
CATS = {"pos": ["先頭", "番手", "3番手以降", "単騎"], "rt": ["予選", "準決勝", "決勝", "シード戦", "敗者戦"],
        "bank": ["333", "400", "500"], "wx": ["晴れ", "曇り", "雨", "雪"], "slot": ["モーニング", "デイ", "ナイター", "ミッドナイト"]}
K = 8.0   # 少ない回数は、その選手のふだんの率に寄せる


def rtype(t):
    t = str(t)
    if "準" in t: return "準決勝"
    if "決勝" in t: return "決勝"
    if "予" in t: return "予選"
    if t.startswith("初特") or "初日特選" in t or "特秀" in t or "ドリーム" in t or "特別優秀" in t: return "シード戦"
    return "敗者戦"


def load():
    E = pd.read_csv(f"{WT}/wt_entries.csv", dtype={"race_id": str, "player_id": str}, low_memory=False)
    R = pd.read_csv(f"{WT}/wt_races.csv", dtype={"race_id": str, "cup_id": str})
    E = E.merge(R[["race_id", "cup_id", "date", "start_at", "venue", "venue_slug", "race_type", "weather", "line_text", "class"]], on="race_id", how="left")
    E = E[E.absent == 0].copy()
    E["fin"] = E["finish"].where(E["finish"].notna(), np.where(E["accident"].isin(["落車", "失格", "故障"]), 9, np.nan))
    E["bank"] = np.where(E.venue.isin(B333), "333", np.where(E.venue.isin(B500), "500", "400"))
    E["wx"] = E.weather.where(E.weather.isin(CATS["wx"]), "晴れ")
    h = pd.to_datetime(E.start_at, unit="s").dt.tz_localize("UTC").dt.tz_convert("Asia/Tokyo")
    E["hh"] = h.dt.hour + h.dt.minute / 60
    first = E.groupby(["cup_id", "date"]).hh.transform("min")
    E["slot"] = np.where(first < 9.6, "モーニング", np.where(first >= 20, "ミッドナイト", np.where(first >= 14, "ナイター", "デイ")))
    E["rt"] = E.race_type.map(rtype)
    E["pos"] = np.where(E.line_size <= 1, "単騎", np.where(E.line_pos == 0, "先頭", np.where(E.line_pos == 1, "番手", "3番手以降")))
    # ちぎり・ちぎられ: 同じラインの先頭・番手の着
    key = E.race_id + "_" + E.line_no.astype(str)
    lead = E[E.line_pos == 0].set_index(key[E.line_pos == 0]).fin; ban = E[E.line_pos == 1].set_index(key[E.line_pos == 1]).fin
    E["lead_fin"] = key.map(lead[~lead.index.duplicated()]); E["ban_fin"] = key.map(ban[~ban.index.duplicated()])
    E["chg_n"] = ((E.pos == "先頭") & (E.fin <= 3) & E.ban_fin.notna()).astype(float); E["chg_y"] = E.chg_n * (E.ban_fin > 3)
    E["chd_n"] = ((E.pos == "番手") & (E.lead_fin <= 3)).astype(float); E["chd_y"] = E.chd_n * (E.fin > 3)
    E["w"] = (E.fin == 1).astype(float); E["s2"] = (E.fin == 2).astype(float); E["s3"] = (E.fin == 3).astype(float); E["t3"] = (E.fin <= 3).astype(float)
    E["one"] = E.fin.notna().astype(float)
    return E.sort_values(["start_at", "race_id"]).reset_index(drop=True)


def prior(E, by, cols):
    """by ごとに、そのレースより前の合計(同じ発走時刻のレースは含めない)"""
    g = E.groupby(by + ["start_at"])[cols].sum().groupby(level=list(range(len(by)))).cumsum()
    g = g - E.groupby(by + ["start_at"])[cols].sum()
    return E[by + ["start_at"]].merge(g.reset_index(), on=by + ["start_at"], how="left")[cols].values


def ex_feats(E):
    C = ["one", "w", "t3"]
    a = prior(E, ["player_id"], C); E["all_n"], E["all_w"], E["all_t3"] = a[:, 0], a[:, 1], a[:, 2]
    bw = (E.all_w + 1) / (E.all_n + 7); bt = (E.all_t3 + 3) / (E.all_n + 7)
    F = []
    for c in CATS:
        a = prior(E, ["player_id", c], C)
        if c == "wx": continue   # 天候は当日の出走表に無いのでAIには入れない(表示だけ)
        n, w, t3 = a[:, 0], a[:, 1], a[:, 2]
        E[f"ex_{c}_n"] = n; E[f"ex_{c}_w"] = (w + K * bw) / (n + K); E[f"ex_{c}_t3"] = (t3 + K * bt) / (n + K)
        E[f"ex_{c}_wd"] = E[f"ex_{c}_w"] - bw; E[f"ex_{c}_t3d"] = E[f"ex_{c}_t3"] - bt
        F += [f"ex_{c}_n", f"ex_{c}_wd", f"ex_{c}_t3d"]
    a = prior(E, ["player_id"], ["chg_n", "chg_y", "chd_n", "chd_y"])
    E["ex_chigiri"] = (a[:, 1] + 2 * 0.3) / (a[:, 0] + 2); E["ex_chigirare"] = (a[:, 3] + 2 * 0.3) / (a[:, 2] + 2)
    F += ["ex_chigiri", "ex_chigirare"]
    # レースの中での比べっこ(ライン先頭の自分 × 番手のちぎられ率 など)
    for c in ["ex_pos_wd", "ex_pos_t3d"]:
        E[c + "_rk"] = E.groupby("race_id")[c].rank(ascending=False, method="min"); F.append(c + "_rk")
    return E, F


def racer_dict(r):
    rank = {1: "S", 2: "A", 4: "L"}.get(int(r.cls), "A") + str(int(r.grp) if r.grp == r.grp else 1)
    inv = {v: k for k, v in ml_ai.MARK_N.items()}
    return dict(car=int(r.car), score=r.race_point, rank=rank, tactic=r.style, gear=r.gear, age=r.age, period=r.term,
                kimarite={"逃": r.front_runner, "捲": r.stalker, "差": r.deep_closer, "マ": r.marker},
                finishes={"f1": r.first, "f2": r.second, "f3": r.third, "fo": r.others}, s_count=r.standing, b_count=r.back,
                mark=inv.get(int(r.mark) if r.mark == r.mark else 0, ""), waku=r.bracket, comment=r.comment)


def base_feats(E):
    """今の競輪AI(ml_ai)と同じ特徴量。直前の指数(今場所・前場所の着順)は過去の出走から作る(k_pre.py と同じ)"""
    cache = f"{WT}/ml_feats_pre.parquet"
    if os.path.exists(cache): return pd.read_parquet(cache)
    E = E.sort_values(["player_id", "start_at"]).copy()
    out = np.full((len(E), 9), np.nan); pos = {k: i for i, k in enumerate(E.index)}
    for pid, g in E.groupby("player_id", sort=False):
        cups = g.cup_id.values; fin = g.fin.values; acc = g.accident.isin(["落車", "失格"]).values; ii = [pos[k] for k in g.index]
        order, seen = [], {}
        for c in cups:
            if c not in seen: seen[c] = len(order); order.append(c)
        cf = {c: [] for c in order}; ca = {c: [] for c in order}
        for j in range(len(g)):
            c = cups[j]; k = seen[c]
            now = [x for x in cf[c] if x == x]; prev = [x for x in cf[order[k - 1]] if x == x] if k >= 1 else []; prev2 = [x for x in cf[order[k - 2]] if x == x] if k >= 2 else []
            out[ii[j]] = [len(now), np.mean(now) if now else np.nan, np.mean([x <= 3 for x in now]) if now else np.nan, now[-1] if now else np.nan,
                          np.mean(prev) if prev else np.nan, np.mean([x <= 3 for x in prev]) if prev else np.nan, np.mean(prev2) if prev2 else np.nan,
                          sum(ca[c]) + (sum(ca[order[k - 1]]) if k >= 1 else 0), sum(x == 1 for x in now + prev) / max(1, len(now + prev))]
            cf[c].append(fin[j]); ca[c].append(acc[j])
    S = pd.DataFrame(out, index=E.index, columns=["now_n", "now_avg", "now_t3", "now_last", "prev_avg", "prev_t3", "prev2_avg", "rec_acc", "rec_w"])
    E = E.join(S)
    tot = (E["first"] + E["second"] + E["third"] + E["others"]).replace(0, np.nan)
    rec_t3 = (E.now_t3.fillna(0) * E.now_n.fillna(0) + E.prev_t3.fillna(E.now_t3).fillna(0) * 3) / (E.now_n.fillna(0) + 3)
    E["form_t3"] = rec_t3 - (E["first"] + E["second"] + E["third"]) / tot; E["form_w"] = E.rec_w - E["first"] / tot
    cm = E.comment.fillna("")
    for k, v in ml_ai.KW.items(): E[k] = cm.str.contains(v).astype(int)
    rows = []
    for rid, g in E.groupby("race_id"):
        D = ml_ai.features([racer_dict(r) for r in g.itertuples()], g.line_text.iloc[0], g.venue_slug.iloc[0])
        D["race_id"] = rid; rows.append(D[["race_id", "car"] + ml_ai.FEATS])
    X = pd.concat(rows)
    NEW = ["now_n", "now_avg", "now_t3", "now_last", "prev_avg", "prev_t3", "prev2_avg", "rec_acc", "form_t3", "form_w"] + list(ml_ai.KW)
    X = X.merge(E[["race_id", "car"] + NEW], on=["race_id", "car"], how="left")
    for c2 in ("form_t3", "now_avg"):
        g = X.groupby("race_id")[c2]; X[c2 + "_dev"] = X[c2] - g.transform("mean"); X[c2 + "_rk"] = g.rank(ascending=(c2 == "now_avg"), method="min")
    X.to_parquet(cache); return X


P = dict(objective="binary", learning_rate=0.03, num_leaves=31, min_data_in_leaf=100, feature_fraction=0.8, bagging_fraction=0.8, bagging_freq=1, lambda_l2=1.0, verbose=-1, num_threads=4)


def soft(raw, rid):
    s = pd.Series(raw, index=rid.index); e = np.exp(s - s.groupby(rid).transform("max")); return (e / e.groupby(rid).transform("sum")).values


def table(E):
    """本番の表示用: 選手(名前+期別)ごとの、全期間の条件別の着数と戦法の率"""
    E = E[E.fin.notna()]
    out = {}
    for (nm, term), g in E.groupby([E.name.str.replace(r"\s", "", regex=True), "term"]):
        d = {}
        for c, vals in CATS.items():
            d[c] = {v: [int((x.fin == 1).sum()), int((x.fin == 2).sum()), int((x.fin == 3).sum()), int((x.fin > 3).sum())] for v in vals for x in [g[g[c] == v]] if len(x)}
        d["lead"] = [int(g.chg_y.sum()), int(g.chg_n.sum())]; d["led"] = [int(g.chd_y.sum()), int(g.chd_n.sum())]
        # 12/30: 場ごとの着数(Kドリームスの場の名前にそろえる)
        d["venue"] = {{"iwakidaira": "iwakitaira"}.get(v, v): [int((x.fin == 1).sum()), int((x.fin == 2).sum()), int((x.fin == 3).sum()), int((x.fin > 3).sum())] for v, x in g.groupby("venue_slug")}
        out[f"{nm}_{int(term)}"] = d
    return out


def main(mode):
    if mode == "table":   # 表示用の表だけ(AIには入れない)
        E = load(); json.dump({"asof": int(E.date.max()), "racers": table(E)}, open(os.path.join(HERE, "..", "scripts", "k_ex.json"), "w"), ensure_ascii=False, separators=(",", ":"))
        print("k_ex.json", os.path.getsize(os.path.join(HERE, "..", "scripts", "k_ex.json")) // 1024, "KB"); return
    E = load(); E, F = ex_feats(E)
    X = base_feats(E)
    X = X.merge(E[["race_id", "car", "date", "fin"] + F + [f"ex_{c}_w" for c in CATS if c != "wx"] + [f"ex_{c}_t3" for c in CATS if c != "wx"]], on=["race_id", "car"], how="left")
    X = X[X.fin.notna()].copy(); X["win"] = (X.fin == 1).astype(int); X["top3"] = (X.fin <= 3).astype(int)
    B = ml_ai.FEATS_PRE; NEWF = F
    if mode == "eval":
        tr = X.date < 20260101; va = (X.date >= 20260101) & (X.date < 20260401); te = X.date >= 20260401
        print("テスト", X[te].race_id.nunique(), "レース")
        from sklearn.metrics import roc_auc_score
        res = {}
        for nm, FF in (("今のAI", B), ("+EXデータ", B + NEWF)):
            res[nm] = {}
            for tg in ("win", "top3"):
                m = lgb.train(P, lgb.Dataset(X.loc[tr, FF], X.loc[tr, tg]), 3000, valid_sets=[lgb.Dataset(X.loc[va, FF], X.loc[va, tg])], callbacks=[lgb.early_stopping(100, verbose=False)])
                raw = m.predict(X.loc[te, FF], raw_score=True, num_iteration=m.best_iteration); res[nm][tg] = m.best_iteration
                if tg == "win":
                    p = soft(raw, X.loc[te, "race_id"]); d = pd.DataFrame({"r": X.loc[te, "race_id"].values, "p": p, "y": X.loc[te, "win"].values})
                    print(nm, "1着の対数損失", round(-np.log(np.clip(d[d.y == 1].p, 1e-9, 1)).mean(), 4), "本命の勝率", round(d.loc[d.groupby("r").p.idxmax()].y.mean(), 4), flush=True)
                    if nm != "今のAI":
                        imp = pd.Series(m.feature_importance("gain"), index=FF); imp = imp / imp.sum(); print("  EXの重要度", imp[NEWF].sort_values(ascending=False).head(8).round(4).to_dict())
                else:
                    print(nm, "3着内AUC", round(roc_auc_score(X.loc[te, "top3"], raw), 4), flush=True)
        json.dump(res, open(f"{WT}/k_ex_res.json", "w"), ensure_ascii=False)
    else:
        it = json.load(open(f"{WT}/k_ex_res.json"))["+EXデータ"]
        for tg in ("win", "top3"):
            m = lgb.train(P, lgb.Dataset(X[B + NEWF], X[tg]), int(it[tg] * 1.15)); m.save_model(os.path.join(HERE, "..", "scripts", f"ml_ai_{tg}.txt"))
        json.dump({"asof": int(E.date.max()), "feats": NEWF, "racers": table(E)}, open(os.path.join(HERE, "..", "scripts", "k_ex.json"), "w"), ensure_ascii=False, separators=(",", ":"))
        print("保存しました")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "eval")
