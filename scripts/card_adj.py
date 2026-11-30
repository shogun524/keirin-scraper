"""
出走表の特徴で1着率を補正する(11/30)。
本番の1着率(オッズ+ラインの決まり方 tri_model)を過去のレースで再現し、そこに出走表の特徴を足した条件付きロジットを学習。
2025年で学習→2026年で確かめて、良くなった特徴だけ使う(重みは W。学習は kwork/k_card2.py)。
  来にくい: 競走得点1位(-5%)・バック0回(-4%)・コメントが「展開・流れ・様子」(-12%)
  来やすい: 単騎で逃げ(+13%)・逃げ(+4%)・得点5位以下(+2%)
2着・3着も補正(W2/W3): 得点1位・バック0回は3着に少し来やすく、単騎逃げは2着に来にくい。
結果は result["card_adj"] = {車番: {"r": 補正後÷補正前の1着率, "why": [理由]}}。ページの色分けに使う。
"""
import math

# 2025+2026年 約5万レースで学習。2025で学習→2026で確認 損失 1.3384→1.3375、逆向き 1.3308→1.3299 とどちらも改善。
# 番手・追込/45歳以上/3番目のライン は年で向きが逆になったので使わない(0)
W = {"pt1": -0.054, "pt5": 0.024, "ban_oi": 0.0, "b0": -0.040, "age45": 0.0,
     "tan_nige": 0.122, "line3": 0.0, "nige": 0.035, "tenkai": -0.122}
# 2着・3着の補正(11/30夜)。青▼の選手は1着は来にくいが2・3着には%より少し多く来る(2025/2026とも)。
# 2025で学習→2026で確認・逆向きとも損失が下がった特徴だけ(学習は kwork/k_card3.py)
W2 = {"pt1": 0.017, "tan_nige": -0.131}
W3 = {"pt1": 0.057, "b0": 0.049}
LABEL = {"pt1": "得点1位", "pt5": "得点5位以下", "ban_oi": "番手・追込", "b0": "バック0回", "age45": "45歳以上",
         "tan_nige": "単騎・逃げ", "line3": "3番手のライン", "nige": "逃げ", "tenkai": "展開待ちコメント"}
TENKAI = ("展開", "流れ", "様子")


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def features(racers, line_map, comments=None):
    """車番 -> 当てはまる特徴のリスト"""
    comments = comments or {}
    sc = {r["car"]: _num(r.get("score")) for r in racers}
    if sum(1 for v in sc.values() if v is not None) < len(racers) / 2:
        return {}
    srt = sorted((v for v in sc.values() if v is not None), reverse=True)
    rk = {c: (srt.index(v) + 1 if v is not None else None) for c, v in sc.items()}
    by = {}
    for c, v in (line_map or {}).items():
        by.setdefault(v.get("line_index"), []).append(c)
    lsum = {li: sum(sc.get(c) or 0 for c in cs) for li, cs in by.items()}
    lsrt = sorted(lsum.values(), reverse=True)
    out = {}
    for r in racers:
        c = r["car"]
        li = (line_map or {}).get(c) or {}
        size, pos = li.get("line_size", 1), li.get("position", 1)
        st = str(r.get("tactic") or "")
        cm = str(comments.get(c) or comments.get(str(c)) or r.get("comment") or "")
        f = []
        if rk.get(c) == 1:
            f.append("pt1")
        if rk.get(c) and rk[c] >= 5:
            f.append("pt5")
        if size > 1 and pos == 2 and st == "追":
            f.append("ban_oi")
        if _num(r.get("b_count")) == 0:
            f.append("b0")
        if (_num(r.get("age")) or 0) >= 45:
            f.append("age45")
        if size == 1 and st == "逃":
            f.append("tan_nige")
        if size > 1 and li.get("line_index") in lsum and lsrt.index(lsum[li["line_index"]]) + 1 == 3:
            f.append("line3")
        if st == "逃":
            f.append("nige")
        if any(t in cm for t in TENKAI):
            f.append("tenkai")
        out[c] = f
    return out


def adjust_joint(joint, result, racers, comments=None):
    """3連単の同時確率 joint の1着の車に exp(Σ重み) を掛けて正規化し直す。result["card_adj"] に色分け用の値を残す"""
    try:
        fs = features(racers, result.get("line_map") or {}, comments)
    except Exception as e:  # noqa: BLE001
        print(f"[WARN] 出走表の補正に失敗: {e}")
        return joint
    if not fs or not joint:
        return joint
    lw1 = {c: sum(W[k] for k in f) for c, f in fs.items()}
    lw2 = {c: sum(W2.get(k, 0) for k in f) for c, f in fs.items()}
    lw3 = {c: sum(W3.get(k, 0) for k in f) for c, f in fs.items()}
    lw = lambda k: lw1.get(k[0], 0) + lw2.get(k[1], 0) + lw3.get(k[2], 0)
    s0 = result.get("tri_s0")
    if isinstance(s0, dict):   # 直前オッズでページ側が計算し直すときにも補正が入るように
        for k in s0:
            s0[k] += lw(k)
    p0 = {}
    for (a, _, _), p in joint.items():
        p0[a] = p0.get(a, 0) + p
    new = {k: p * math.exp(lw(k)) for k, p in joint.items()}
    z = sum(new.values()) or 1
    new = {k: v / z for k, v in new.items()}
    p1 = {}
    for (a, _, _), p in new.items():
        p1[a] = p1.get(a, 0) + p
    out = {}
    for c in p0:
        r = round(p1.get(c, 0) / p0[c], 3) if p0.get(c) else 1.0
        sg = 1 if r >= 1 else -1   # 色と同じ向きの理由だけ出す
        out[c] = {"r": r, "why": [LABEL[k] for k in fs.get(c, []) if W[k] * sg > 0]}
    result["card_adj"] = out
    return new


def tone(result, car):
    """色分け用: 'up'(%より来やすい) / 'down'(来にくい) / ''"""
    a = ((result or {}).get("card_adj") or {}).get(car) or {}
    r = a.get("r", 1.0)
    return "up" if r >= 1.05 else ("down" if r <= 0.95 else "")
