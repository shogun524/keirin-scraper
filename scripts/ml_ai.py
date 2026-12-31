"""
競輪の機械学習AI(11/21〜。JRAと同じく「過去のレース結果から学習したモデル」で1着率・3着内率を出す)。

学習: winticket の 2025〜2026年のレース(約5万レース)。オッズは使わない(選手データ・並び予想・印・バンクだけ)。
特徴量は KDドリームス / winticket どちらの選手データ(model.predict_race に渡す racers)からも同じように作れるものだけ。
  選手: 競走得点、級班、脚質、ギア、年齢、期別、決まり手の回数(逃・捲・差・マ)、着回数(1/2/3/着外)、S・B回数、印、枠
  レース内の比較: 得点の順位・平均との差、ライン(位置・人数・ラインの得点合計と順位・前の選手の得点)、
                逃げ選手の人数、同じラインの逃げ選手の有無
  レース: 車立て、級(S/A/L)、バンク
モデル: scripts/ml_ai_win.txt(1着)・scripts/ml_ai_top3.txt(3着内)。LightGBM。レースごとに合計1(3着内は合計3)にそろえる。

使い方(予想側): import ml_ai; p1, p3 = ml_ai.predict(racers, line_text, venue_slug) → {車番: 確率}
"""
import json
import os

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "..", "data")
MARK_N = {"◎": 1, "○": 2, "▲": 3, "△": 4, "×": 5, "注": 6}
STYLE_N = {"逃": 0, "両": 1, "追": 2}
VENUES = ["hakodate", "aomori", "iwakitaira", "yahiko", "maebashi", "toride", "utsunomiya", "omiya", "seibuen",
          "keiokaku", "tachikawa", "matsudo", "chiba", "kawasaki", "hiratsuka", "odawara", "ito", "shizuoka",
          "nagoya", "gifu", "ogaki", "toyohashi", "toyama", "matsusaka", "yokkaichi", "fukui", "nara", "mukomachi",
          "wakayama", "kishiwada", "tamano", "hiroshima", "hofu", "takamatsu", "komatsushima", "kochi",
          "matsuyama", "kokura", "kurume", "takeo", "sasebo", "beppu", "kumamoto"]


def _rank_n(rank):
    r = str(rank or "")
    if r.startswith("SS"):
        return 0, 0
    if r.startswith("S"):
        return 1, int(r[1:] or 2) if r[1:].isdigit() else 2
    if r.startswith("L"):
        return 4, 1
    return 2, int(r[1:]) if r[1:].isdigit() else 2


def _num(x, d=np.nan):
    try:
        v = float(x)
        return v if np.isfinite(v) else d
    except (TypeError, ValueError):
        return d


def features(racers, line_text, venue_slug=None, title=None):
    """racers(model.predict_race と同じ形)から特徴量の表(1行1選手)。title はレース名(EXデータのレース種別に使う)"""
    import model
    lm = model.parse_line_prediction_text(line_text or "") or {}
    rows = []
    for r in racers:
        cls, grp = _rank_n(r.get("rank"))
        k = r.get("kimarite") or {}
        f = r.get("finishes") or {}
        f1, f2, f3, fo = (_num(f.get(x), 0) for x in ("f1", "f2", "f3", "fo"))
        nrun = f1 + f2 + f3 + fo
        L = lm.get(int(r["car"])) or {}
        rows.append(dict(
            car=int(r["car"]), score=_num(r.get("score")), cls=cls, grp=grp, style=STYLE_N.get(str(r.get("tactic", ""))[:1], 1),
            gear=_num(r.get("gear")), age=_num(r.get("age")), term=_num(r.get("period")),
            k_nige=_num(k.get("逃"), 0), k_makuri=_num(k.get("捲"), 0), k_sashi=_num(k.get("差"), 0), k_mark=_num(k.get("マ"), 0),
            f1=f1, f2=f2, f3=f3, fo=fo, r1=f1 / nrun if nrun else np.nan, r3=(f1 + f2 + f3) / nrun if nrun else np.nan,
            s_cnt=_num(r.get("s_count"), 0), b_cnt=_num(r.get("b_count"), 0),
            mark=MARK_N.get(str(r.get("mark") or ""), 0), waku=_num(r.get("waku")),
            line_id=L.get("line_index", -1 - int(r["car"])), lpos=L.get("position", 1), lsize=L.get("line_size", 1)))
    D = pd.DataFrame(rows)
    if D.empty:
        return D
    n = len(D)
    D["n"] = n
    D["score_rank"] = D["score"].rank(ascending=False, method="min")
    D["score_diff"] = D["score"] - D["score"].mean()
    D["score_z"] = D["score_diff"] / (D["score"].std() or 1)
    D["score_gap_top"] = D["score"] - D["score"].max()
    lg = D.groupby("line_id")["score"]
    D["line_sum"] = D["line_id"].map(lg.sum())
    D["line_mean"] = D["line_id"].map(lg.mean())
    ls = D.drop_duplicates("line_id").set_index("line_id")["line_sum"].rank(ascending=False, method="min")
    D["line_rank"] = D["line_id"].map(ls)
    D["n_lines"] = D["line_id"].nunique()
    lead = D.sort_values("lpos").groupby("line_id")["score"].first()
    D["lead_score"] = D["line_id"].map(lead)
    prev = {}
    for _, g in D.sort_values("lpos").groupby("line_id"):
        sc = g["score"].tolist()
        for i, c in enumerate(g["car"]):
            prev[c] = sc[i - 1] if i > 0 else np.nan
    D["front_score"] = D["car"].map(prev)
    D["nige_share"] = D["k_nige"] / (D["k_nige"].sum() or 1)
    D["n_nige_style"] = (D["style"] == 0).sum()
    D["line_has_nige"] = D["line_id"].map(D.groupby("line_id")["k_nige"].sum()) - D["k_nige"]
    D["mark_any"] = (D["mark"] > 0).astype(int)
    D["race_cls"] = 4 if (D["cls"] == 4).all() else (1 if (D["cls"] <= 1).mean() >= 0.5 else 2)
    D["venue"] = VENUES.index(venue_slug) if venue_slug in VENUES else -1
    _pre_feats(D, racers)
    if any(c.startswith("ex_") for c in (_load("win").feature_name() if _load("win") else [])):   # EXデータはモデルが使うときだけ
        try:
            _ex_feats(D, racers, venue_slug, title)
        except Exception as e:  # noqa: BLE001
            print("[WARN] EXデータ:", e)
    return D


# 12/10: EXデータ(tools/k_ex.py。WINTICKETのEXデータを自前の過去データで作り直したもの)。選手ごとの条件別の着数 → scripts/k_ex.json
#   AIに入れて2026年4月〜で確認: 1着の対数損失 1.4497→1.4492、3着内AUC 0.7761→0.7754 でほぼ変わらないので、今はサイトの表示だけ
B333 = {"maebashi", "odawara", "ito", "nara", "toyama", "matsudo", "hofu"}; B500 = {"omiya", "utsunomiya", "kochi"}
SLOT = {}   # run_daily.py が入れる: {場: その日の1Rの締切(時)}。無いときはデイ扱い
_EX = {}


def ex_table():
    if "t" not in _EX:
        p = os.path.join(HERE, "k_ex.json")
        _EX["t"] = json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}
    return _EX["t"]


def rtype(t):
    t = str(t or "")
    if "準" in t: return "準決勝"
    if "決勝" in t: return "決勝"
    if "予" in t: return "予選"
    if t.startswith("初特") or "初日特選" in t or "特秀" in t or "ドリーム" in t or "特別優秀" in t: return "シード戦"
    return "敗者戦"


def ex_key(r):
    import re as _re
    try: return _re.sub(r"\s", "", str(r.get("name") or "")) + "_" + str(int(float(r.get("period"))))
    except (TypeError, ValueError): return None


def _ex_feats(D, racers, venue_slug, title):
    T = (ex_table().get("racers") or {})
    if not T:
        return
    R = {int(r["car"]): r for r in racers}
    h = SLOT.get(venue_slug)
    slot = "デイ" if h is None else ("モーニング" if h < 9.6 else "ミッドナイト" if h >= 20 else "ナイター" if h >= 14 else "デイ")
    bank = "333" if venue_slug in B333 else "500" if venue_slug in B500 else "400"
    K = 8.0; rows = []
    for _, d in D.iterrows():
        t = T.get(ex_key(R.get(int(d["car"]), {})) or "", {})
        pos = "単騎" if d["lsize"] <= 1 else ("先頭" if d["lpos"] == 1 else "番手" if d["lpos"] == 2 else "3番手以降")
        allc = [sum(v[i] for v in (t.get("pos") or {}).values()) for i in range(4)]; n = sum(allc)
        bw = (allc[0] + 1) / (n + 7); bt = (sum(allc[:3]) + 3) / (n + 7)
        v = {}
        for c, val in (("pos", pos), ("rt", rtype(title)), ("bank", bank), ("slot", slot)):
            x = (t.get(c) or {}).get(val) or [0, 0, 0, 0]; m = sum(x)
            v[f"ex_{c}_n"] = m; v[f"ex_{c}_wd"] = (x[0] + K * bw) / (m + K) - bw; v[f"ex_{c}_t3d"] = (sum(x[:3]) + K * bt) / (m + K) - bt
        x = (t.get("venue") or {}).get(venue_slug or "") or [0, 0, 0, 0]; m = sum(x)   # 12/30: 選手の場ごとの成績
        v["vn_n"] = m; v["vn_wd"] = (x[0] + K * bw) / (m + K) - bw; v["vn_t3d"] = (sum(x[:3]) + K * bt) / (m + K) - bt
        a = t.get("lead") or [0, 0]; b = t.get("led") or [0, 0]
        v["ex_chigiri"] = (a[0] + 0.6) / (a[1] + 2); v["ex_chigirare"] = (b[0] + 0.6) / (b[1] + 2)
        rows.append(v)
    X = pd.DataFrame(rows, index=D.index)
    for k in X.columns: D[k] = X[k]
    for c in ["ex_pos_wd", "ex_pos_t3d", "vn_wd", "vn_t3d"]: D[c + "_rk"] = D[c].rank(ascending=False, method="min")


# 12/6夜: 直前にわかる情報の指数(今場所・前場所・前々場所の着順、調子指数、落車、コメント)。
#   2025で学習→2026年4月〜で確認: 1着の対数損失 1.4592→1.4499、本命の勝率 45.1%→45.5%、3着内AUC 0.7744→0.7761
KW = {"c_jiriki": "自力|先行|逃げ|カマシ|仕掛", "c_tanki": "単騎", "c_jizai": "自在|何でも|臨機|流れ", "c_sanban": "３番手|3番手|三番手",
      "c_mark": "君|さん|へ。|へ$|後ろ|付いて|ついて|番手", "c_good": "良い|いい|良く|上向|好調|軽い|仕上が|戻って|手応え",
      "c_bad": "悪|重い|疲れ|痛|怪我|ケガ|不安|落車|まだ|いまいち|イマイチ|調整"}
PRE_NEW = ["now_n", "now_avg", "now_t3", "now_last", "prev_avg", "prev_t3", "prev2_avg", "rec_acc", "form_t3", "form_w"] + list(KW) + \
          ["form_t3_dev", "form_t3_rk", "now_avg_dev", "now_avg_rk"]


def _fins(items):
    """出走表の今場所などの着順 → 数字のリスト(落車・失格・故障は9、欠場などは除く)、落車・失格の数"""
    out, acc = [], 0
    for it in items or []:
        f = str(it.get("finish", "")).replace("着", "").strip()
        f = f.translate(str.maketrans("０１２３４５６７８９", "0123456789"))
        if f.isdigit():
            out.append(float(f))
        elif f[:1] in ("落", "失", "故"):
            out.append(9.0); acc += f[:1] in ("落", "失")
    return out, acc


def _pre_feats(D, racers):
    import re as _re
    R = {int(r["car"]): r for r in racers}
    rows = []
    for c in D["car"]:
        r = R.get(int(c)) or {}
        rec = r.get("recent")
        f = r.get("finishes") or {}
        f1, f2, f3, fo = (_num(f.get(x), 0) for x in ("f1", "f2", "f3", "fo"))
        tot = f1 + f2 + f3 + fo
        if rec is None:
            v = dict(now_n=np.nan, now_avg=np.nan, now_t3=np.nan, now_last=np.nan, prev_avg=np.nan, prev_t3=np.nan, prev2_avg=np.nan, rec_acc=np.nan, form_t3=np.nan, form_w=np.nan)
        else:
            now, a1 = _fins(rec.get("now")); prev, a2 = _fins(rec.get("prev")); prev2, _ = _fins(rec.get("prev2"))
            now_t3 = np.mean([x <= 3 for x in now]) if now else np.nan
            prev_t3 = np.mean([x <= 3 for x in prev]) if prev else np.nan
            pt = prev_t3 if not np.isnan(prev_t3) else (now_t3 if not np.isnan(now_t3) else 0.0)
            rec_t3 = ((0 if np.isnan(now_t3) else now_t3) * len(now) + pt * 3) / (len(now) + 3)
            both = now + prev
            v = dict(now_n=len(now), now_avg=np.mean(now) if now else np.nan, now_t3=now_t3, now_last=now[-1] if now else np.nan,
                     prev_avg=np.mean(prev) if prev else np.nan, prev_t3=prev_t3, prev2_avg=np.mean(prev2) if prev2 else np.nan, rec_acc=a1 + a2,
                     form_t3=rec_t3 - (f1 + f2 + f3) / tot if tot else np.nan,
                     form_w=sum(x == 1 for x in both) / max(1, len(both)) - f1 / tot if tot else np.nan)
        cm = str(r.get("comment") or "")
        for k, pat in KW.items():
            v[k] = int(bool(_re.search(pat, cm)))
        rows.append(v)
    X = pd.DataFrame(rows, index=D.index)
    for k in X.columns:
        D[k] = X[k]
    for c2 in ("form_t3", "now_avg"):
        D[c2 + "_dev"] = D[c2] - D[c2].mean()
        D[c2 + "_rk"] = D[c2].rank(ascending=(c2 == "now_avg"), method="min")


FEATS = ["score", "cls", "grp", "style", "gear", "age", "term", "k_nige", "k_makuri", "k_sashi", "k_mark", "f1", "f2", "f3", "fo",
         "r1", "r3", "s_cnt", "b_cnt", "mark", "waku", "lpos", "lsize", "n", "score_rank", "score_diff", "score_z", "score_gap_top",
         "line_sum", "line_mean", "line_rank", "n_lines", "lead_score", "front_score", "nige_share", "n_nige_style",
         "line_has_nige", "mark_any", "race_cls", "venue"]
FEATS_PRE = FEATS + PRE_NEW   # 12/6夜〜 のモデルはこちら

_MODELS = {}


def _load(name):
    if name not in _MODELS:
        import lightgbm as lgb
        p = os.path.join(HERE, f"ml_ai_{name}.txt")
        _MODELS[name] = lgb.Booster(model_file=p) if os.path.exists(p) else None
    return _MODELS[name]


def predict(racers, line_text, venue_slug=None, title=None):
    """→ (1着率 {車番: p}, 3着内率 {車番: p})。モデルが無ければ (None, None)"""
    mw, m3 = _load("win"), _load("top3")
    if mw is None:
        return None, None
    D = features(racers, line_text, venue_slug, title)
    if D.empty:
        return None, None
    if "t_hier2" in mw.feature_name():   # 12/30: 展開の読み(scripts/tenkai2.py)を使うモデル
        import tenkai2
        D = tenkai2.add_live(D)
        if "ln_front_chigiri" in mw.feature_name():
            D = tenkai2.add_ex_line(D)
    for c in mw.feature_name():
        if c not in D: D[c] = np.nan
    X = D[mw.feature_name()].astype(float)   # モデルが覚えている特徴量の順に(古いモデルでも新しいモデルでも動く)
    sw = mw.predict(X, raw_score=True)
    e = np.exp(sw - sw.max())
    p1 = e / e.sum()
    out3 = None
    if m3 is not None:
        q = 1 / (1 + np.exp(-m3.predict(D[m3.feature_name()].astype(float), raw_score=True)))
        q = np.clip(q * min(3, len(D)) / q.sum(), 0, 0.98)
        out3 = dict(zip(D["car"], q))
    if "t_hier2" in mw.feature_name():   # 12/30夜: 展開シナリオAI(scripts/tenkai_sc.py)と掛け合わせる
        try:
            import tenkai_sc
            sw, s3, _ = tenkai_sc.live(D)
            if sw is not None:
                a = tenkai_sc.ALPHA
                z = np.exp(a * np.log(np.clip(p1, 1e-9, 1)) + (1 - a) * np.log(np.clip(sw.values, 1e-9, 1))); p1 = z / z.sum()
                if out3 is not None:
                    out3 = {c: float(np.clip(a * out3[c] + (1 - a) * v, 0, 0.98)) for c, v in zip(D["car"], s3.values)}
        except Exception as e:  # noqa: BLE001
            print("[WARN] 展開シナリオAI:", e)
    return dict(zip(D["car"], p1)), out3


def scenarios(racers, line_text, venue_slug=None, title=None):
    """12/30夜: 展開シナリオ(起こりやすい順)。[{p, type, Sl, Bl, top:[[車番, そのシナリオでの1着率], ...]}, ...] 。無ければ None"""
    try:
        import tenkai2, tenkai_sc
        D = features(racers, line_text, venue_slug, title)
        if D.empty or D["line_id"].nunique() < 2:
            return None
        D = tenkai2.add_live(D)
        return tenkai_sc.live(D)[2]
    except Exception as e:  # noqa: BLE001
        print("[WARN] 展開シナリオ:", e)
        return None


def pair_order(racers, line_text, venue_slug=None, title=None):
    """12/31: 着順着差AI(scripts/pair_ai.py)。全員の予想着順(最下位まで)。無ければ None"""
    try:
        import tenkai2, tenkai_sc, pair_ai
        D = features(racers, line_text, venue_slug, title)
        if D.empty or D["line_id"].nunique() < 2:
            return None
        D = tenkai2.add_ex_line(tenkai2.add_live(D))
        sw, s3, _ = tenkai_sc.live(D)
        if sw is not None:
            D["sc_win"] = sw.values; D["sc_top3"] = s3.values
        return pair_ai.order(D)
    except Exception as e:  # noqa: BLE001
        print("[WARN] 着順着差AI:", e)
        return None


def predict_mkt(racers, line_text, venue_slug=None, title=None):
    """12/27: 「予想オッズ」。オッズが出る前に、市場(確定2車単オッズから出した1着率)がどうなりそうかを予想する(ml_ai_mkt.txt)。
    → {車番: 市場の1着率の予想}。モデルが無ければ None"""
    mm = _load("mkt")
    if mm is None:
        return None
    D = features(racers, line_text, venue_slug, title)
    if D.empty:
        return None
    for c in mm.feature_name():
        if c not in D: D[c] = np.nan
    z = mm.predict(D[mm.feature_name()].astype(float), raw_score=True)
    e = np.exp(z - z.max())
    return dict(zip(D["car"], e / e.sum()))


def blend_mkt(p1, pm):
    """12/27: 1着率 = AI^a × 予想オッズの1着率^b(レースで合計1)。a, b は ml_ai_mkt.json(2026/1〜4で決め、2026/5〜11で確認)"""
    if not p1 or not pm:
        return p1
    try:
        w = json.load(open(os.path.join(HERE, "ml_ai_mkt.json"), encoding="utf-8"))
    except OSError:
        return p1
    z = {c: w["a"] * np.log(max(p1[c], 1e-6)) + w["b"] * np.log(max(pm.get(c, 1e-6), 1e-6)) for c in p1}
    mx = max(z.values()); e = {c: np.exp(v - mx) for c, v in z.items()}; t = sum(e.values())
    return {c: v / t for c, v in e.items()}


def predict_3t(pm, lines):
    """12/27: 3連単の「予想オッズ」(ml_ai_3t.txt)。オッズが出る前に、3連単の各目の倍率を予想する。
    pm: {車番: 予想オッズの1着率}、lines: {車番: (ラインの番号, ラインの中の位置 0=先頭, ラインの人数)}
    学習: 2026/1〜4 と 5〜11 の約8,000レースの確定3連単オッズ。5〜11月で確認: レース内の順位の相関 0.93、
          1番人気の目が当たる 59%、上位10点のうち7.3点が一致、倍率のずれは真ん中で1.4倍
    → {(1着,2着,3着): 倍率}"""
    mm = _load("3t")
    if mm is None or not pm:
        return None
    cars = sorted(pm); n = len(cars)
    rk = {c: i + 1 for i, c in enumerate(sorted(cars, key=lambda c: -pm[c]))}
    L = {c: lines.get(c, (f"s{c}", 0, 1)) for c in cars}
    keys, X = [], []
    for x in cars:
        for y in cars:
            if y == x: continue
            for z in cars:
                if z in (x, y): continue
                px, py, pz = max(pm[x], 1e-6), max(pm[y], 1e-6), max(pm[z], 1e-6)
                h = px * py / max(1 - px, 1e-6) * pz / max(1 - px - py, 1e-6)
                lx, ly, lz = L[x], L[y], L[z]
                keys.append((x, y, z))
                X.append([np.log(px), np.log(py), np.log(pz), np.log(min(h, 1)), rk[x], rk[y], rk[z], n,
                          int(lx[0] == ly[0]), int(ly[0] == lz[0]), int(lx[0] == lz[0]),
                          int(lx[0] == ly[0] and ly[1] == lx[1] + 1), int(ly[0] == lz[0] and lz[1] == ly[1] + 1),
                          lx[1], ly[1], lz[1], lx[2], ly[2], lz[2]])
    lo = mm.predict(np.array(X, dtype=float))
    return {k: float(np.exp(v)) for k, v in zip(keys, lo)}
