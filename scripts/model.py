# -*- coding: utf-8 -*-
"""
競輪AI予想モデル（keirin_predictor_v2.html のロジックをPythonに移植したもの）
学習済みRidge回帰の重み、決まり手のAI予測、ライン補正、2着・3着予測などを
すべて含む。scraper.py が収集したレースデータをこのモジュールに渡して計算する。
"""

import math

from venue_data import kimarite_venue_average, straight_category
from race_simulation import simulate_race_development
from rivalry_records import get_rivalry_summary, rivalry_multiplier
from form_records import get_form_trend, form_multiplier
from hole_index import compute_hole_candidates
from formula import compute_formula, is_girls

# ============================================================
# 学習済みモデル（2020〜2025年・43,650レース／出走306,577人分のデータで学習）
# ============================================================
MODEL = {
    "intercept": -2.2616982157477947,
    "field_size_weight": -0.14499,
    "weights": {
        "総評": -0.96958, "枠番": -0.13012, "ギヤ倍数": 0.62829,
        "競走得点": 0.49021, "年齢": -0.53961, "期別": 0.28119,
        "×": 1.76224, "▲": 0.43882, "△": 1.22149,
        "○": 2.10183, "◎": 3.21779, "注": 0.90767, "★": -0.05684,
        "両": -0.6957, "追": -0.89212, "逃": -0.62603,
    },
}
RANK_NORM_COLS = ["総評", "枠番", "ギヤ倍数", "競走得点", "年齢", "期別"]
MARKS = ["×", "▲", "△", "○", "◎", "注", "★"]
TACTICS = ["逃", "追", "両"]
RANKS = ["SS", "S1", "S2", "A1", "A2", "A3", "L1"]
KIMARITE = ["逃", "捲", "差", "マ"]
KIMARITE_LABELS = {"逃": "逃げ", "捲": "捲り", "差": "差し", "マ": "マーク"}

TACTIC_KIMARITE_PRIOR = {
    "逃": {"逃": 0.50, "捲": 0.25, "差": 0.15, "マ": 0.10},
    "追": {"逃": 0.05, "捲": 0.15, "差": 0.40, "マ": 0.40},
    "両": {"逃": 0.25, "捲": 0.25, "差": 0.25, "マ": 0.25},
}
LINE_CONTEXT_KIMARITE_PRIOR = {
    1: {"逃": 0.45, "捲": 0.30, "差": 0.15, "マ": 0.10},
    2: {"逃": 0.05, "捲": 0.15, "差": 0.55, "マ": 0.25},
    3: {"逃": 0.03, "捲": 0.10, "差": 0.25, "マ": 0.62},
}
KIMARITE_SAMPLE_CAP = 15
LINE_POSITION_KIMARITE = {1: ["逃", "捲"], 2: ["差"], 3: ["マ"]}


def rank_normalize(values):
    n = len(values)
    if n <= 1:
        return [0.0] * n
    sorted_vals = sorted(values)
    return [sorted_vals.index(v) / (n - 1) for v in values]


OLD_MODEL = {
    "intercept": 0.08025409628633257,
    "field_size_weight": 0.00853568299742552,
    "weights": {
        "総評": -0.17441777667716216, "枠番": 0.0030596892764230155, "ギヤ倍数": 0.043544445460426275,
        "競走得点": -0.006948280966864034, "年齢": 0.0011073490366931872, "期別": -0.006020843473665809,
        "×": 0.0112119209187471, "▲": 0.0010803586778149069, "△": 0.005733939297667219,
        "○": 0.010015564675994619, "◎": 0.037199070221735596, "注": 0.004132824493750195, "★": 0.025401795838274687,
        "両": 0.0047269896598747165, "追": -0.02957627880837295, "逃": 0.024849289147551967,
        "A1": -0.016776242355594165, "A2": -0.02402381564712001, "A3": -0.032634468028605916,
        "L1": -0.009585017758308476, "S1": 0.02608815611052486, "S2": -0.004735058188392152, "SS": 0.06166644587262267,
    },
}


def compute_old_model_place_rates(racers):
    """
    旧モデル（Ridge回帰・複数着順を含む実績ベース）による「予測3着内率」の参考値。
    新モデル（ロジスティック回帰）が純粋な勝率であるのに対し、旧モデルは総合的な
    実績の強さを反映した値に近いため、3着以内（複勝圏）に来る強さの目安として使う。
    毎レース必ず3人が3着以内に入るため、100%ではなく min(3,頭数)×100% を
    合計値として正規化する。
    """
    cols = {}
    field_map = {"総評": "souhyou", "枠番": "waku", "ギヤ倍数": "gear", "競走得点": "score", "年齢": "age", "期別": "period"}
    for c in RANK_NORM_COLS:
        cols[c] = rank_normalize([r[field_map[c]] for r in racers])
    field_size = len(racers)

    raw = []
    for i, r in enumerate(racers):
        s = OLD_MODEL["intercept"]
        for c in RANK_NORM_COLS:
            s += OLD_MODEL["weights"][c] * cols[c][i]
        s += OLD_MODEL["field_size_weight"] * field_size
        if r.get("mark") in MARKS:
            s += OLD_MODEL["weights"][r["mark"]]
        if r.get("tactic") in TACTICS:
            s += OLD_MODEL["weights"][r["tactic"]]
        if r.get("rank") in RANKS:
            s += OLD_MODEL["weights"][r["rank"]]
        raw.append(max(s, 0.005))

    slots = min(3, len(racers))
    total = sum(raw) or 1.0
    return [min((v / total) * 100 * slots, 99) for v in raw]


def compute_base_scores(racers):
    """racers: list of dict with souhyou, waku, gear, score, age, period, mark, tactic, rank"""
    cols = {}
    field_map = {"総評": "souhyou", "枠番": "waku", "ギヤ倍数": "gear", "競走得点": "score", "年齢": "age", "期別": "period"}
    for c in RANK_NORM_COLS:
        cols[c] = rank_normalize([r[field_map[c]] for r in racers])

    field_size = len(racers)
    scores = []
    for i, r in enumerate(racers):
        z = MODEL["intercept"]
        for c in RANK_NORM_COLS:
            z += MODEL["weights"][c] * cols[c][i]
        z += MODEL["field_size_weight"] * field_size
        if r.get("mark") in MARKS:
            z += MODEL["weights"][r["mark"]]
        if r.get("tactic") in TACTICS:
            z += MODEL["weights"][r["tactic"]]
        # 級班（RANKS）は競走得点との相関が強く学習を不安定にするため、
        # 新モデルでは特徴量から除外している（表示・他の補正では引き続き使用）
        # ロジスティック回帰なのでシグモイド関数で0〜1の確率に変換する
        p = 1 / (1 + math.exp(-z))
        scores.append(max(p, 0.001))
    return scores


def compute_kimarite_prediction(racers, line_map):
    """line_map: dict car -> {"line_index":int, "position":int, "line_size":int}"""
    results = []
    for r in racers:
        total = sum(r["kimarite"].get(t, 0) for t in KIMARITE)
        if total > 0:
            personal = {t: r["kimarite"].get(t, 0) / total for t in KIMARITE}
            sample_weight = min(total, KIMARITE_SAMPLE_CAP) / KIMARITE_SAMPLE_CAP
        else:
            personal = TACTIC_KIMARITE_PRIOR.get(r.get("tactic"), TACTIC_KIMARITE_PRIOR["両"])
            sample_weight = 0.0

        info = line_map.get(r["car"])
        probs = dict(personal)
        if info and info["line_size"] > 1:
            pos_key = min(info["position"], 3)
            context = LINE_CONTEXT_KIMARITE_PRIOR[pos_key]
            personal_weight = 0.55 + 0.35 * sample_weight  # 実績厚いほど本人傾向重視（0.55〜0.9。以前は0.3〜0.8）
            probs = {t: personal_weight * personal[t] + (1 - personal_weight) * context[t] for t in KIMARITE}

        s = sum(probs.values()) or 1.0
        probs = {t: v / s for t, v in probs.items()}
        best_type = max(KIMARITE, key=lambda t: probs[t])
        results.append({"type": best_type, "ratio": probs[best_type], "total": total, "probs": probs})
    return results


def compute_kimarite_adjustment(racers, dominant, kimarite_ratio):
    front_weight = [d["probs"]["逃"] + d["probs"]["捲"] * 0.6 for d in dominant]
    total_front = sum(front_weight)
    pace_index = (total_front / len(racers)) if racers else 0.0
    nige_count = sum(1 for d in dominant if d["type"] == "逃")

    dev_scores = []
    for i, r in enumerate(racers):
        d = dominant[i]
        confidence_factor = max(0.0, min(1.0, (d["ratio"] - 0.25) / 0.75))
        # レース全体の決まり手構成の中で、自分の予測決まり手がどれだけ主流か（0〜1）。
        # これが無いと「独走できそうか」だけを見てしまい、レース全体では滅多に決まらない
        # 決まり手（構成比が最も低いもの）を予測された選手まで高く評価してしまう。
        composition_share = (kimarite_ratio.get(d["type"], 25.0) / 100) if kimarite_ratio else 0.25

        situational = 0.25
        if d["type"] in ("逃", "捲"):
            situational = (front_weight[i] / total_front) if total_front > 0 else 1.0 / len(racers)
        elif d["type"] in ("差", "マ"):
            situational = pace_index

        dev_scores.append(confidence_factor * composition_share * (0.5 + 0.5 * situational))

    return dev_scores, nige_count, pace_index


def compute_kimarite_ratio(dominant):
    scores = {t: 0.0 for t in KIMARITE}
    for d in dominant:
        for t in KIMARITE:
            scores[t] += d["probs"][t]
    total = sum(scores.values()) or 1.0
    return {t: (v / total) * 100 for t, v in scores.items()}


def compute_line_adjustment(racers, line_map, kimarite_ratio, position_strength, support_strength, solo_penalty):
    adj = []
    for r in racers:
        info = line_map.get(r["car"])
        if not info or info["line_size"] <= 1:
            adj.append(max(1 - solo_penalty / 100, 0.5))
            continue
        pos_key = min(info["position"], 3)
        relevant_types = LINE_POSITION_KIMARITE.get(pos_key, ["マ"])
        relevant_ratio = sum(kimarite_ratio.get(t, 0) for t in relevant_types)
        diff = (relevant_ratio - 25) / 100
        position_match_mult = 1 + diff * (position_strength / 100) * 2

        teammates = info["line_size"] - 1
        pos_weight = 1.0 if info["position"] == 1 else 0.4 / info["position"]
        support_mult = 1 + (support_strength / 100) * math.sqrt(min(teammates, 4)) * pos_weight

        adj.append(max(position_match_mult * support_mult, 0.4))
    return adj


def compute_adjusted_rates(base_scores, line_adj_mults, dev_scores, development_weight, sharpness=1):
    w = max(0.0, min(0.8, development_weight / 100))  # 0〜0.8にクリップ（基礎スコアの重みを完全にゼロにはしない）
    raw = []
    for i, s in enumerate(base_scores):
        base_term = max(s, 0.0005) ** (1 - w)
        dev_term = (max(dev_scores[i] if dev_scores else 0, 0.01) + 0.02) ** w
        raw.append(max(base_term * dev_term * line_adj_mults[i], 0))
    # 表示用：基礎スコア単体に対して最終的に何倍になったか（展開補正の目安として使う）
    effective_mult = [raw[i] / max(base_scores[i], 0.0005) for i in range(len(base_scores))]
    total = sum(raw) or 1.0
    rates = [(v / total) * 100 for v in raw]
    if sharpness and sharpness != 1:
        powered = [max(v, 0.001) ** sharpness for v in rates]
        psum = sum(powered) or 1.0
        rates = [(p / psum) * 100 for p in powered]
    return rates, effective_mult, raw


def compute_confidence(racers):
    SAMPLE_CAP = 25
    results = []
    for r in racers:
        f = r["finishes"]
        total = f["f1"] + f["f2"] + f["f3"] + f["fo"]
        if total <= 0:
            results.append({"total": 0, "rentai_rate": 0.0, "score": 0.0})
            continue
        rentai_rate = (f["f1"] + f["f2"]) / total
        sample_factor = min(total, SAMPLE_CAP) / SAMPLE_CAP
        score = (sample_factor * 0.6 + rentai_rate * 0.4) * 100
        results.append({"total": total, "rentai_rate": rentai_rate, "score": score})
    return results


def apply_confidence_shrinkage(base_scores, confidence, shrink_strength):
    """
    信頼度シュリンケージ：信頼度が低い（サンプルが薄い・不安定な）選手の
    基礎スコアを、レース平均側へ引き寄せる。これにより「信頼度」が単なる
    表示用の別指標ではなく、実際に1着率の計算に反映されるようになる。
    """
    avg = sum(base_scores) / len(base_scores) if base_scores else 0
    s = max(0.0, min(1.0, shrink_strength / 100))
    result = []
    for score, conf in zip(base_scores, confidence):
        conf_weight = max(0.0, min(1.0, conf["score"] / 100))
        shrink_amount = s * (1 - conf_weight)
        result.append(score * (1 - shrink_amount) + avg * shrink_amount)
    return result


def sharpen_probabilities(scored, exponent):
    powered = [max(r["prob"], 0.001) ** exponent for r in scored]
    total = sum(powered) or 1.0
    for r, p in zip(scored, powered):
        r["prob"] = (p / total) * 100
    return scored


def apply_place_calibration(scored, cal):
    """
    2着・3着の確率への追加補正（calibration.py が毎日学習。ゲートを通ったときだけ cal が渡される）。
      確率 ∝ 確率^slope × exp(adj×[1着/2着と同ラインで隣（距離1以内）] + same×[同ライン])
    cal=None なら何もしない。scored の各要素は "same_line" と "dist"（同ラインでの最短距離）を持つこと。
    """
    if not cal:
        return scored
    slope = float(cal.get("slope", 1.0))
    ta, ts = float(cal.get("adj", 0.0)), float(cal.get("same", 0.0))
    w = []
    for x in scored:
        d = x.get("dist")
        v = max(x["prob"], 1e-6) ** slope
        if x.get("same_line"):
            v *= math.exp(ts + (ta if d is not None and d <= 1 else 0.0))
        w.append(v)
    t = sum(w) or 1.0
    for x, v in zip(scored, w):
        x["prob"] = v / t * 100
    return scored


def apply_first_place_tilt(rates, dominant, tilt, positions=None):
    """
    1着率への補正（calibration.py が学習）。
      確率 ∝ 確率^a × exp(θ[予測決まり手] + hinge×max(0, ln(確率) − ln 0.30) + pos2×[ライン内3番手以降])
    実績では、逃・捲りの勝ちを少なく、差し・マークの勝ちを多く見積もり、さらに本命級（30%超）を過信していた。
    tilt=None なら何もしない。rates は%（合計100）。positions はライン内の位置（先頭0, 番手1, …。ラインなしは None）。
    """
    if not tilt:
        return list(rates)
    a = float(tilt.get("a", 1.0))
    h, q = float(tilt.get("hinge", 0.0)), float(tilt.get("pos2", 0.0))
    tot = sum(max(r, 1e-9) for r in rates) or 1.0
    positions = positions or [None] * len(rates)
    w = []
    for r, d, pos in zip(rates, dominant, positions):
        lp = math.log(max(r, 1e-9) / tot)
        z = a * lp + float(tilt.get(d["type"], 0.0)) + h * max(0.0, lp - math.log(0.30)) \
            + (q if (pos is not None and pos >= 2) else 0.0)
        w.append(math.exp(z))
    t = sum(w) or 1.0
    return [v / t * 100 for v in w]


def compute_second_place_candidates(racers, winner_idx, base_scores, dominant, line_map,
                                     adv_bonus, adv_penalty, line_follow_bonus, sharpness, cal=None):
    winner_type = dominant[winner_idx]["type"]
    winner_car = racers[winner_idx]["car"]
    winner_info = line_map.get(winner_car)

    scored = []
    for i, r in enumerate(racers):
        if i == winner_idx:
            continue
        score = base_scores[i]
        o_info = line_map.get(r["car"])
        same_line = bool(winner_info and o_info and winner_info["line_index"] == o_info["line_index"]
                          and winner_info["line_size"] > 1)
        if same_line:
            distance = abs(o_info["position"] - winner_info["position"])
            proximity_weight = 1.0 if distance <= 1 else 1 / (distance + 1)
            score *= 1 + line_follow_bonus / 100 * proximity_weight
        else:
            same_type = winner_type and dominant[i]["type"] == winner_type
            score *= (1 - adv_penalty / 100) if same_type else (1 + adv_bonus / 100)
        scored.append({**r, "score": max(score, 0), "same_line": same_line, "idx": i,
                       "dist": abs(o_info["position"] - winner_info["position"]) if same_line else None})

    total = sum(x["score"] for x in scored) or 1.0
    for x in scored:
        x["prob"] = (x["score"] / total) * 100
    sharpen_probabilities(scored, sharpness)
    apply_place_calibration(scored, cal)
    scored.sort(key=lambda x: -x["prob"])
    return scored


def compute_third_place_candidates(racers, winner_idx, second_idx, base_scores, dominant, line_map,
                                    adv_bonus, adv_penalty, line_follow_bonus, sharpness, cal=None):
    ref_types = [dominant[winner_idx]["type"], dominant[second_idx]["type"]]
    ref_infos = [
        {"car": racers[winner_idx]["car"], "info": line_map.get(racers[winner_idx]["car"])},
        {"car": racers[second_idx]["car"], "info": line_map.get(racers[second_idx]["car"])},
    ]
    excluded = {winner_idx, second_idx}
    scored = []
    for i, r in enumerate(racers):
        if i in excluded:
            continue
        score = base_scores[i]
        o_info = line_map.get(r["car"])
        best_same_line = None
        for ref in ref_infos:
            if not ref["info"] or not o_info:
                continue
            if ref["info"]["line_index"] == o_info["line_index"] and ref["info"]["line_size"] > 1:
                distance = abs(o_info["position"] - ref["info"]["position"])
                if best_same_line is None or distance < best_same_line:
                    best_same_line = distance

        if best_same_line is not None:
            proximity_weight = 1.0 if best_same_line <= 1 else 1 / (best_same_line + 1)
            score *= 1 + line_follow_bonus / 100 * 0.7 * proximity_weight
        else:
            same_type_count = sum(1 for t in ref_types if t == dominant[i]["type"])
            if same_type_count > 0:
                score *= (1 - adv_penalty / 100) ** same_type_count
            else:
                score *= 1 + adv_bonus / 100
        scored.append({**r, "score": max(score, 0), "same_line": best_same_line is not None, "idx": i,
                       "dist": best_same_line})

    total = sum(x["score"] for x in scored) or 1.0
    for x in scored:
        x["prob"] = (x["score"] / total) * 100
    sharpen_probabilities(scored, sharpness)
    apply_place_calibration(scored, cal)
    scored.sort(key=lambda x: -x["prob"])
    return scored


# ============================================================
# 全号車マトリクス（表4：各号車が仮に1着だった場合の2着確率／
#                  表5：さらに2着も確定したうえでの3着確率）
# ============================================================
def compute_second_place_matrix(racers, base_scores, dominant, line_map,
                                 adv_bonus, adv_penalty, line_follow_bonus, sharpness, cal2=None):
    """
    戻り値: {winner_car: [{"car":.., "name":.., "prob":.., "same_line":..}, ...]}
    """
    matrix = {}
    for i, r in enumerate(racers):
        candidates = compute_second_place_candidates(
            racers, i, base_scores, dominant, line_map, adv_bonus, adv_penalty, line_follow_bonus, sharpness,
            cal=cal2)
        matrix[r["car"]] = candidates
    return matrix


def compute_third_place_matrix(racers, base_scores, dominant, line_map,
                                adv_bonus, adv_penalty, line_follow_bonus, sharpness,
                                second_place_matrix=None, cal2=None, cal3=None):
    """
    各号車が仮に1着だった場合、その号車における最有力2着候補を自動選定した上で、
    3着候補の確率を算出する。
    戻り値: {winner_car: {"second_car": int, "candidates": [...]}}
    """
    if second_place_matrix is None:
        second_place_matrix = compute_second_place_matrix(
            racers, base_scores, dominant, line_map, adv_bonus, adv_penalty, line_follow_bonus, sharpness,
            cal2=cal2)

    matrix = {}
    if len(racers) <= 2:
        return matrix
    for i, r in enumerate(racers):
        second_candidates = second_place_matrix.get(r["car"], [])
        if not second_candidates:
            continue
        second_car = second_candidates[0]["car"]
        second_idx = next((j for j, rr in enumerate(racers) if rr["car"] == second_car), None)
        if second_idx is None:
            continue
        third_candidates = compute_third_place_candidates(
            racers, i, second_idx, base_scores, dominant, line_map,
            adv_bonus, adv_penalty, line_follow_bonus, sharpness, cal=cal3)
        matrix[r["car"]] = {"second_car": second_car, "candidates": third_candidates}
    return matrix


def compute_full_third_place_data(racers, base_scores, dominant, line_map,
                                   adv_bonus, adv_penalty, line_follow_bonus, sharpness, cal3=None):
    """
    「1着候補→2着候補→3着候補」をすべてタップで選べるようにするため、
    あり得る (1着, 2着) の組み合わせすべてについて3着候補を計算しておく
    （最有力の2着だけに絞らない全網羅版）。9車立てでも 9×8=72通りなので
    計算コストは軽い。
    戻り値: {winner_car: {second_car: [third_candidates...]}}
    """
    result = {}
    n = len(racers)
    if n <= 2:
        return result
    for i, r in enumerate(racers):
        result[r["car"]] = {}
        for j, r2 in enumerate(racers):
            if i == j:
                continue
            third_candidates = compute_third_place_candidates(
                racers, i, j, base_scores, dominant, line_map,
                adv_bonus, adv_penalty, line_follow_bonus, sharpness, cal=cal3)
            result[r["car"]][r2["car"]] = third_candidates
    return result


def compute_marginal_place_rates(final_rates, rows, second_place_matrix, third_place_matrix):
    """
    「予測3着内率」を、実際にモデルが計算した2着・3着の確率分布を積み上げて
    P(1着)+P(2着)+P(3着) として算出する。

    以前は別モデル（旧Ridge回帰）による独立した参考値を使っていたが、1着率
    （新モデル）と全く別に計算されているため、たまに1着率を下回るという
    論理的に矛盾した表示になってしまっていた（「3着内に入ったら、ほぼ1着に
    しか来ない」ように見える不自然な結果はこれが原因）。
    同じモデルの計算結果を積み上げる方式にすることで、1着率との整合性が
    構造的に保証され、2着・3着で入ってくる現実的なばらつきも反映される。

    ※ 3着確率は、表5と同じく「各1着候補について最有力な2着候補を1つだけ
      自動選定し、その条件下での3着確率」を使う近似計算（すべての2着候補の
      組み合わせを網羅的に積分してはいない）。表4・表5の表示とも一貫性がある。
    """
    first_by_car = {r["car"]: r["adjusted"] / 100 for r in rows}
    second_marginal = {r["car"]: 0.0 for r in rows}
    third_marginal = {r["car"]: 0.0 for r in rows}

    for y_car, candidates in second_place_matrix.items():
        y_prob = first_by_car.get(y_car, 0.0)
        for c in candidates:
            second_marginal[c["car"]] = second_marginal.get(c["car"], 0.0) + y_prob * (c["prob"] / 100)

    for y_car, entry in third_place_matrix.items():
        y_prob = first_by_car.get(y_car, 0.0)
        z_car = entry["second_car"]
        z_prob = 0.0
        for c in second_place_matrix.get(y_car, []):
            if c["car"] == z_car:
                z_prob = c["prob"] / 100
                break
        for c in entry["candidates"]:
            third_marginal[c["car"]] = third_marginal.get(c["car"], 0.0) + y_prob * z_prob * (c["prob"] / 100)

    place_rates = {}
    for r in rows:
        car = r["car"]
        total = first_by_car.get(car, 0.0) + second_marginal.get(car, 0.0) + third_marginal.get(car, 0.0)
        place_rates[car] = min(total * 100, 99.5)
    return place_rates


# ============================================================
# 3連単の自動組み立て
# 1着率×2着条件付き確率×3着条件付き確率（決まり手率・ライン補正を織り込み済み）
# から、あり得る(1着,2着,3着)の組み合わせすべての「真の同時確率」を計算し、
# 確率が高い順に上位N点を提示する。
# 「指数が大きい順に単純に組む」方式ではない点に注意：例えば単独の1着率は
# 一番低い車でも、実際に1着になった車との相性（ライン・決まり手）が良ければ
# 2着・3着の条件付き確率が高くなり、結果として上位に来ることがある。
# ============================================================
def compute_trifecta_combos(rows, second_place_matrix, full_third_place_data, max_combos=6):
    """
    rows: predict_race内で組み立て済みの各車の行データ（"car","name","adjusted"を含む）
    second_place_matrix: {1着車: [2着候補(prob付き), ...]}
    full_third_place_data: {1着車: {2着車: [3着候補(prob付き), ...]}}
    戻り値: {
        "combos": [{"first":,"first_name":,"second":,"second_name":,
                     "third":,"third_name":,"prob":}, ...]（確率降順、上位max_combos件）,
        "total_combos_possible": 全組み合わせ数（n×(n-1)×(n-2)）,
        "coverage": 上位max_combos件の確率合計（%）,
        "total_prob_check": 全組み合わせの確率合計（%、100%に近いはずの健全性チェック用）,
    }
    """
    n = len(rows)
    if n < 3:
        return None

    name_by_car = {r["car"]: r["name"] for r in rows}
    first_prob_by_car = {r["car"]: r["adjusted"] / 100 for r in rows}

    all_combos = []
    for first_car, first_prob in first_prob_by_car.items():
        if first_prob <= 0:
            continue
        seconds = second_place_matrix.get(first_car, [])
        for sc in seconds:
            second_car = sc["car"]
            second_prob = sc["prob"] / 100
            if second_prob <= 0:
                continue
            thirds = full_third_place_data.get(first_car, {}).get(second_car, [])
            for tc in thirds:
                third_car = tc["car"]
                third_prob = tc["prob"] / 100
                if third_prob <= 0:
                    continue
                joint = first_prob * second_prob * third_prob
                all_combos.append({
                    "first": first_car, "first_name": name_by_car.get(first_car, ""),
                    "second": second_car, "second_name": name_by_car.get(second_car, ""),
                    "third": third_car, "third_name": name_by_car.get(third_car, ""),
                    "prob": joint * 100,
                })

    all_combos.sort(key=lambda x: -x["prob"])
    total_prob_check = sum(c["prob"] for c in all_combos)
    top = all_combos[:max_combos]
    coverage = sum(c["prob"] for c in top)

    return {
        "combos": top,
        "total_combos_possible": n * (n - 1) * (n - 2),
        "coverage": coverage,
        "total_prob_check": total_prob_check,
    }


# ============================================================
# バンク特性×脚質の相性
# レース場ごとの決まり手構成（場平均。venue_data.kimarite_venue_average）と、
# 各選手の予測決まり手（compute_kimarite_prediction の確率分布）を照らし合わせ、
# 「その選手が得意な決まり手が、その競輪場では出やすいかどうか」を1着率に
# 追加で反映する。例えば差し脚質の選手でも、直線が長く差しが決まりやすい
# バンクでは追加のプラス補正が乗る。
# ============================================================
def compute_bank_tactic_affinity(dominant, venue_slug, affinity_strength):
    """
    戻り値: 各選手のスコアに掛け合わせる倍率のリスト（1.0が中立）。
    venue_slugのバンクデータが無い場合や、affinity_strengthが0の場合は
    全員1.0（補正なし）を返す。
    """
    n = len(dominant)
    if not venue_slug or not affinity_strength:
        return [1.0] * n
    venue_avg = kimarite_venue_average(venue_slug)
    if not venue_avg:
        return [1.0] * n

    strength = max(0.0, min(1.0, affinity_strength / 100))
    mults = []
    for d in dominant:
        probs = d["probs"]
        # 各決まり手について「場平均(25%基準)からの乖離」を、その選手が
        # その決まり手で来る確率で重み付けして合算する（-1〜+1程度の範囲）。
        affinity = sum(probs.get(t, 0.0) * (venue_avg.get(t, 25.0) - 25.0) / 25.0 for t in KIMARITE)
        mult = 1 + strength * affinity
        mults.append(max(mult, 0.6))
    return mults


# ============================================================
# ライン予想テキストの解析（並び予想: "← 4先行 1追込 6押え先 2追込 7押え先 3追込 5追込"）
# 「追込」だけが同じラインの継続を表し、それ以外の役割語（先行・押え先・自在・追い上げ等）は
# 新しいラインの先頭を表す、という競輪の並び予想表記の慣例に基づいて解析する。
# ============================================================
def parse_line_prediction_text(text):
    """
    並び予想テキストの解析。以下の2つの形式に対応する。
    1. スクレイピングしたサイトのテキスト形式（例："4先行1追込6押え先2追込"）
       スペース区切りの有無に依存せず、「数字＋役割語」の並びを正規表現で
       直接抜き出す方式。全角数字にも対応するため、事前に半角へ正規化する。
       「(4競り5競り)(3競り7競り)」のように括弧で競り合いペアを示す表記にも対応する
       （括弧の開始は新しいラインの区切りとして扱い、括弧内の「競り」は「追込」と
       同様に同じラインへの継続とみなす）。
    2. 手動入力のハイフン・カンマ記法（例："5-1,4,6-2,3-7"）
       keirin_predictor_v2.html（スタンドアロン版）と同じ書式。
       同じラインは先頭→後方をハイフンでつなぎ、ライン同士はカンマで区切る。
       役割語が1つも見つからなかった場合にこちらの形式として解釈する。
    """
    if not text:
        return {}
    import re as _re
    # 全角数字→半角数字に正規化
    zen = "０１２３４５６７８９"
    han = "0123456789"
    text = text.translate(str.maketrans(zen, han))
    text = text.replace("←", " ").replace("→", " ")

    ROLE_WORDS = "先行|追込|押え先|自在|追い上げ|追上|競り|カマシ|イン待|捲|差|逃"
    pairs = _re.findall(rf"([（(]?)\s*(\d+)\s*({ROLE_WORDS})", text)

    if not pairs:
        # 役割語が見つからない場合は、ハイフン・カンマ記法として解釈する
        return _parse_line_hyphen_notation(text)

    lines = []
    current = []
    for paren, car_str, role in pairs:
        car = int(car_str)
        if paren in ("(", "（"):
            # 括弧の開始＝新しい競り合いグループの先頭
            if current:
                lines.append(current)
            current = [car]
        elif role in ("追込", "競り") and current:
            current.append(car)
        else:
            if current:
                lines.append(current)
            current = [car]
    if current:
        lines.append(current)

    line_map = {}
    for li, members in enumerate(lines):
        for pos, car in enumerate(members):
            line_map[car] = {"line_index": li, "position": pos + 1, "line_size": len(members)}
    return line_map


def _parse_line_hyphen_notation(text):
    """"5-1,4,6-2,3-7" のようなハイフン・カンマ記法を解析する。"""
    import re as _re
    line_map = {}
    groups = [g.strip() for g in _re.split(r"[,、，\n]", text) if g.strip()]
    for gi, g in enumerate(groups):
        cars_str = [s for s in _re.split(r"[-－―ー\s]+", g) if s]
        cars = []
        for s in cars_str:
            try:
                n = int(s)
                if n > 0:
                    cars.append(n)
            except ValueError:
                continue
        for pos, car in enumerate(cars):
            line_map[car] = {"line_index": gi, "position": pos + 1, "line_size": len(cars)}
    return line_map


# ============================================================
# レース全体の予測を計算するメイン関数
# ============================================================
DEFAULT_SETTINGS = {
    "th_high": 55, "th_list": 10, "close_threshold": 8,
    # 「拮抗しているレース」の判定：予測3着内率が th_close_place（%）以上の選手が1人もいなければ拮抗
    # （抜けた本命がいない混戦）。close_threshold（本命と並ぶ「信頼度比較グループ」を作るための
    # 1着率の幅）とは用途が別なので分けている。
    "th_close_place": 60,
    "development_weight": 55,
    "line_strength": 30, "line_support": 8, "solo_penalty": 6,
    "line_follow_bonus": 45, "adv_bonus": 10, "adv_penalty": 15,
    "sharpness": 1.3, "confidence_shrink": 20,
    # 1着率の絞り込み（2着・3着側の sharpness とは別に調整できる）。予想成績の答え合わせ
    # （2日間106レース）で、本命の実際の1着率（45.3%）が予測の平均（34.5%）を大きく上回り、
    # 予測が控えめすぎたため、1.3→1.75に上げた。件数が貯まったら見直す。
    "sharpness_first": 1.75,
    # 勝利の方程式バフ：方程式の期待値をレース内でz得点にし、1着率に exp(formula_buff × z) を掛ける（0=無効）。
    # 毎日の自動補正（calibration.py）が成績から決める。ガールズ戦（ラインなし）には掛けない。
    # 勝利の方程式を1着率に混ぜる: 1着率 ∝ (AIの1着率)^formula_ai_pow × exp(formula_buff × 方程式のz得点)
    # 11/15: winticket 2025年(約2万7千レース)で推定、2026年で検証(1レースあたりの対数損失 1.5751 → 1.5517)
    "formula_buff": 0.283,
    "formula_ai_pow": 0.712,
    "trifecta_max_combos": 999,  # 実質無制限（7車立て210通り／9車立て504通りまで、全組み合わせを一覧表示するため）
    "bank_affinity_strength": 15,
    "rivalry_strength": 12,
    "form_strength": 8,
    "simulation_trials": 3000,
}


def predict_race(racers, line_prediction_text, settings=None, venue_slug=None,
                  rivalry_records=None, form_records=None, race_title=None):
    """
    racers: list of dict, each with:
      car, name, mark, rank, tactic, souhyou, waku, gear, score, age, period,
      kimarite: {"逃":n,"捲":n,"差":n,"マ":n}, finishes: {"f1":n,"f2":n,"f3":n,"fo":n}
    line_prediction_text: raw "並び予想" string from the site
    venue_slug: レース場のスラッグ（バンク特性×脚質の相性補正に使用。省略時は補正なし）
    rivalry_records: rivalry_records.update_rivalry_records() が返す蓄積データ（省略時は補正なし）
    form_records: form_records.update_form_records() が返す蓄積データ（省略時は補正なし）
    Returns a dict with full prediction results.
    """
    s = {**DEFAULT_SETTINGS, **(settings or {})}
    if not racers:
        return None

    line_map = parse_line_prediction_text(line_prediction_text)
    # 2着・3着の確率を決める絞り込み（sharpness）は、車数が多いほど強める。
    # 同じ強さのままだと、9車立ては候補が増えた分だけ確率が薄まり（7車立てより上位の買い目が
    # 大幅に低くなる）、実際より平べったい予想になるため。7車立て以下は従来どおり。
    # 毎日の自動補正（calibration.py）が見つけた、車立て別（7車以下／8車以上）の2着・3着側の設定があれば使う
    go = ((s.get("group_overrides") or {}).get("9" if len(racers) >= 8 else "7")) or {}
    sharp23 = s["sharpness"] * go.get("sharp23_mult", max(1.0, (len(racers) - 1) / 6))
    lfb23 = go.get("line_follow_bonus", s["line_follow_bonus"])
    base_scores_raw = compute_base_scores(racers)
    confidence = compute_confidence(racers)
    base_scores = apply_confidence_shrinkage(base_scores_raw, confidence, s["confidence_shrink"])
    dominant = compute_kimarite_prediction(racers, line_map)
    kimarite_ratio = compute_kimarite_ratio(dominant)
    dev_scores, nige_count, pace_index = compute_kimarite_adjustment(racers, dominant, kimarite_ratio)
    line_adj = compute_line_adjustment(
        racers, line_map, kimarite_ratio, s["line_strength"], s["line_support"], s["solo_penalty"])
    bank_affinity_mult = compute_bank_tactic_affinity(dominant, venue_slug, s["bank_affinity_strength"])

    all_names = [r["name"] for r in racers]
    rivalry_summaries = []
    rivalry_mult = []
    form_trends = []
    form_mult = []
    for r in racers:
        rsum = get_rivalry_summary(rivalry_records, r["name"], all_names) if rivalry_records else None
        rivalry_summaries.append(rsum)
        rivalry_mult.append(rivalry_multiplier(rsum, s["rivalry_strength"] / 100))
        ftrend = get_form_trend(form_records, r["name"]) if form_records else None
        form_trends.append(ftrend)
        form_mult.append(form_multiplier(ftrend, s["form_strength"] / 100))

    combined_adj = [
        line_adj[i] * bank_affinity_mult[i] * rivalry_mult[i] * form_mult[i]
        for i in range(len(racers))
    ]
    sc = (s.get("stage_cal") or {}).get("9" if len(racers) >= 8 else "7") or {}
    # 決まり手補正(s1)が有効なときは、その補正が前提にしている既定の絞り込みを使う（日々のγ補正と二重にしない）
    gamma1 = DEFAULT_SETTINGS["sharpness_first"] if sc.get("s1") else s["sharpness_first"]
    final_rates, effective_mult, combined_scores = compute_adjusted_rates(
        base_scores, combined_adj, dev_scores, s["development_weight"], gamma1)

    # 勝利の方程式（能力値+L指数+M指数）：レース内のz得点。バフが有効なら1着率に掛ける。
    pre_buff_rates = list(final_rates)
    formula_z = None
    try:
        tmp = [{**r, "line_info": line_map.get(r["car"]), "dominant_type": dominant[i]["type"],
                "rivalry_summary": rivalry_summaries[i]} for i, r in enumerate(racers)]
        if len(racers) >= 3 and not is_girls(tmp, race_title):
            tot = {x["car"]: x["total"] for x in compute_formula(tmp, venue_slug, race_title or "")}
            vals = [tot[r["car"]] for r in racers]
            mean = sum(vals) / len(vals)
            sd = math.sqrt(sum((v - mean) ** 2 for v in vals) / len(vals))
            if sd > 0:
                formula_z = [(v - mean) / sd for v in vals]
    except Exception:
        formula_z = None
    # 決まり手による1着率の補正（ゲートを通ったときだけ。車立てグループ別）
    tilt = sc.get("s1")
    if tilt:
        final_rates = apply_first_place_tilt(
            final_rates, dominant, tilt,
            [(line_map[r["car"]]["position"] if r["car"] in line_map else None) for r in racers])
    cal2, cal3 = sc.get("s2"), sc.get("s3")
    if cal2 or cal3:
        # 2着・3着の同ライン補正は「既定のライン追走・絞り込み」を前提に学習しているので、
        # 有効なときは日々の自動補正(group_overrides)を使わず既定値に戻す（二重補正の防止）
        sharp23 = s["sharpness"] * max(1.0, (len(racers) - 1) / 6)
        lfb23 = s["line_follow_bonus"]
    fbuff = float(s.get("formula_buff") or 0.0)
    if fbuff and formula_z:
        apow = float(s.get("formula_ai_pow") or 1.0)
        boosted = [max(v, 1e-9) ** apow * math.exp(fbuff * z) for v, z in zip(final_rates, formula_z)]
        bsum = sum(boosted) or 1.0
        final_rates = [b / bsum * 100 for b in boosted]
    # 11/21: 機械学習AI(ml_ai.py。過去約5万レースで学習。JRAと同じ方式)があれば、1着率・3着内率はそちらを使う。
    #   2026年で確認: 1着の対数損失 1.455(今までのAI 1.580)、本命の勝率 45.5%(今までのAI 42.9%)
    ml_p1 = ml_p3 = None
    if s.get("use_ml", True):
        try:
            import ml_ai
            ml_p1, ml_p3 = ml_ai.predict(racers, line_prediction_text, venue_slug, race_title)
        except Exception as _e:  # noqa: BLE001
            print(f"[WARN] 機械学習AIを使えませんでした: {_e}")
    # 12/27: 「予想オッズ」(オッズが出る前の市場の1着率の予想)と見合わせる。2026/5〜11で 1着の対数損失 1.455→1.422
    ml_pm = None
    if ml_p1:
        try:
            ml_pm = ml_ai.predict_mkt(racers, line_prediction_text, venue_slug, race_title)
            ml_p1 = ml_ai.blend_mkt(ml_p1, ml_pm)
        except Exception as _e:  # noqa: BLE001
            print(f"[WARN] 予想オッズを使えませんでした: {_e}")
    if ml_p1:
        final_rates = [float(ml_p1.get(int(r["car"]), 0.0)) * 100 for r in racers]

    rows = []
    for i, r in enumerate(racers):
        rows.append({
            **r, "base": base_scores[i], "adj": effective_mult[i], "adjusted": final_rates[i],
            "dominant_type": dominant[i]["type"], "kimarite_prediction": dominant[i],
            "line_info": line_map.get(r["car"]), "confidence": confidence[i], "idx": i,
            "bank_affinity_mult": bank_affinity_mult[i],
            "rivalry_summary": rivalry_summaries[i], "rivalry_mult": rivalry_mult[i],
            "form_trend": form_trends[i], "form_mult": form_mult[i],
            # 12/27: 予想オッズの1着率(%)。2車単オッズの逆数の合計から作る市場の1着率を予想したもの
            "pred_mkt": round(float(ml_pm.get(int(r["car"]), 0.0)) * 100, 1) if ml_pm else None,
        })
    rows.sort(key=lambda x: -x["adjusted"])

    top = rows[0]
    second_candidates = compute_second_place_candidates(
        racers, top["idx"], combined_scores, dominant, line_map,
        s["adv_bonus"], s["adv_penalty"], lfb23, sharp23, cal=cal2)

    third_candidates = []
    if second_candidates and len(racers) > 2:
        second_idx = second_candidates[0]["idx"]
        third_candidates = compute_third_place_candidates(
            racers, top["idx"], second_idx, combined_scores, dominant, line_map,
            s["adv_bonus"], s["adv_penalty"], lfb23, sharp23, cal=cal3)

    close_group = [r for r in rows if top["adjusted"] - r["adjusted"] <= s["close_threshold"]]
    most_reliable = max(close_group, key=lambda r: r["confidence"]["score"]) if len(close_group) >= 2 else None

    second_place_matrix = compute_second_place_matrix(
        racers, combined_scores, dominant, line_map, s["adv_bonus"], s["adv_penalty"], lfb23, sharp23, cal2=cal2)
    third_place_matrix = compute_third_place_matrix(
        racers, combined_scores, dominant, line_map, s["adv_bonus"], s["adv_penalty"], lfb23, sharp23,
        second_place_matrix=second_place_matrix, cal2=cal2, cal3=cal3)
    full_third_place_data = compute_full_third_place_data(
        racers, combined_scores, dominant, line_map, s["adv_bonus"], s["adv_penalty"], lfb23, sharp23, cal3=cal3)

    # 「予測3着内率」を、同じモデルのP(1着)+P(2着)+P(3着)の積み上げから算出する
    # （1着率との整合性が構造的に保証される。詳細は関数のdocstring参照）
    marginal_place_rates = compute_marginal_place_rates(final_rates, rows, second_place_matrix, third_place_matrix)
    for row in rows:
        row["place_rate"] = marginal_place_rates.get(row["car"], row["adjusted"])
    if ml_p3:
        for row in rows:
            row["place_rate"] = float(min(ml_p3.get(int(row["car"]), 0.0) * 100, 99.5))

    trifecta = compute_trifecta_combos(rows, second_place_matrix, full_third_place_data, s["trifecta_max_combos"])

    # 展開シミュレーション：決まり手の実現パターン（先行決着/捲り決着/差し決着など）
    # ごとに、そのパターンが起きた場合に条件付きで誰が1着になりやすいかを
    # モンテカルロ試行で算出する（詳細は race_simulation.py のdocstring参照）。
    development_simulation = simulate_race_development(
        rows, trials=s["simulation_trials"], straight_category=straight_category(venue_slug))

    # 穴目指数：記者印（mark、既にモデルの特徴量として使われている＝大方の下馬評を
    # 反映）だけで並べた順位と、モデル総合評価（adjusted）の順位のズレ、および
    # ライン・バンク相性・対戦相性・調子補正によるトータルの倍率（adj）を材料に、
    # 「下馬評ほど目立たないが、データ上は浮上の芽がある」候補を抽出する
    # （詳細は hole_index.py のdocstring参照）。
    hole_candidates = compute_hole_candidates(rows, MODEL["weights"])

    return {
        "ml": bool(ml_p1),
        "ml_ctx": [line_prediction_text, venue_slug, race_title],   # 12/7: win_fix.py(1着率の補正)が機械学習AIを呼ぶ用
        "rows": rows,
        "top": top,
        "second_candidates": second_candidates[:5],
        "third_candidates": third_candidates[:5],
        "second_place_matrix": second_place_matrix,
        "third_place_matrix": third_place_matrix,
        "full_third_place_data": full_third_place_data,
        "trifecta": trifecta,
        "development_simulation": development_simulation,
        "hole_candidates": hole_candidates,
        "kimarite_ratio": kimarite_ratio,
        "pace_index": pace_index,
        "line_map": line_map,
        "line_prediction_text": line_prediction_text,
        "close_group": close_group,
        "most_reliable": most_reliable,
        "is_high_prob": top["adjusted"] >= s["th_high"],
        # 予測1着率の1位と2位の差（pt）。2車未満なら None（一覧ページの「差」表示用）。
        "top_gap": (rows[0]["adjusted"] - rows[1]["adjusted"]) if len(rows) >= 2 else None,
        # 拮抗レース判定：予測3着内率の最高が th_close_place（既定60%）未満＝抜けた選手がいない。
        "max_place_rate": max(r["place_rate"] for r in rows),
        "is_close_race": max(r["place_rate"] for r in rows) < s["th_close_place"],
        "venue_slug": venue_slug,
        "settings": s,
        # バフ前の1着率（毎日の自動補正の学習には、バフが掛かる前の値を使う）と、方程式のz得点
        "pre_buff": {r["car"]: round(pre_buff_rates[i], 3) for i, r in enumerate(racers)},
        "formula_z": ({r["car"]: round(formula_z[i], 3) for i, r in enumerate(racers)} if formula_z else None),
        "formula_buff": fbuff if formula_z else 0.0,
        "stage_cal_used": {k: bool(v) for k, v in (("s1", tilt), ("s2", cal2), ("s3", cal3))},
        # 2着・3着の毎日の自動補正（calibration.py）で再計算に使う入力（予想成績ログに記録する）
        "cond_inputs": {
            "scores": [round(float(x), 6) for x in combined_scores],
            "dom": [d["type"] for d in dominant],
            "line": [([line_map[r["car"]]["line_index"], line_map[r["car"]]["position"], line_map[r["car"]]["line_size"]]
                      if r["car"] in line_map else None) for r in racers],
            "cars": [r["car"] for r in racers],
            "adv_bonus": s["adv_bonus"], "adv_penalty": s["adv_penalty"],
            "line_follow_bonus": lfb23, "sharp23": sharp23,
        },
    }
