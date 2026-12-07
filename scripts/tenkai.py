"""競輪 展開AI(12/7)。オッズも予想AIも使わず、出走表(脚質・決まり手の回数・得点・並び・今場所など)だけで、
「誰がどの決まり手で1着になりそうか」「どのラインでワンツーになりそうか」を出し、展開を文章で説明する。
  選手モデル tenkai_rider.txt: 4クラス(1着でない/逃げ/捲り/差し)。2025で学習→2026で確認: 決まり手の予想はほぼ実際どおり
      (逃げ予想0.57→実際0.62、捲り0.44→0.45、差し0.59→0.58 など)。一番有力なラインから1着が出た率 64%
  ラインモデル tenkai_line.txt: そのラインが1・2着を独占するか。2026: 予想0.49→実際0.48、0.70→0.70
学習: tools/k_tenkai.py, tools/k_tenkai_fit.py
"""
import os
import json
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
_M = {}
KIM = ["逃げ", "捲り", "差し"]


def _load():
    if "r" not in _M:
        import lightgbm as lgb
        try:
            _M["r"] = lgb.Booster(model_file=os.path.join(HERE, "tenkai_rider.txt"))
            _M["l"] = lgb.Booster(model_file=os.path.join(HERE, "tenkai_line.txt"))
            _M["f"] = json.load(open(os.path.join(HERE, "tenkai_feats.json")))
        except Exception:  # noqa: BLE001
            _M["r"] = None
    return _M["r"]


def _extras(D):
    tot = (D.k_nige + D.k_makuri + D.k_sashi + D.k_mark).replace(0, np.nan)
    D["nige_pow"] = D.k_nige / tot
    D["mak_pow"] = D.k_makuri / tot
    lead = D[D.lpos == 1]
    ln = (lead.nige_pow.fillna(0) * (lead["style"] == 0))
    fmap = dict(zip(lead.line_id, ln)); smap = dict(zip(lead.line_id, lead.score))
    D["front_nige"] = D.line_id.map(fmap)
    D["front_score"] = D.line_id.map(smap)
    v = np.sort(ln.values)
    D["nige1"] = v[-1] if len(v) else 0.0
    D["nige2"] = v[-2] if len(v) >= 2 else 0.0
    D["is_top_nige_line"] = (D.front_nige >= D.nige1 - 1e-9).astype(int)
    D["n_jiriki"] = int((lead["style"] == 0).sum())
    return D


def analyze(racers, line_text, venue_slug=None):
    """→ dict(kim={逃げ,捲り,差し: 確率}, sc=[[車, 決まり手, 確率]...上位], lines=[{cars, win, one2}], txt=[文...], tags=[...])。失敗したら None"""
    m = _load()
    if m is None:
        return None
    import ml_ai
    D = ml_ai.features(racers, line_text, venue_slug)
    if D.empty or len(D) < 3:
        return None
    D = _extras(D)
    F = _M["f"]
    Z = m.predict(D[F["TF"]].astype(float))
    W = Z[:, 1:]
    W = W / W.sum()
    cars = [int(c) for c in D.car]
    name = {int(r["car"]): str(r.get("name") or "").split()[0] for r in racers}
    kim = {KIM[i]: float(W[:, i].sum()) for i in range(3)}
    pw = dict(zip(cars, W.sum(1)))
    sc = sorted([(cars[i], KIM[k], float(W[i, k])) for i in range(len(cars)) for k in range(3)], key=lambda t: -t[2])
    # ライン
    L = []
    for lid, g in D.groupby("line_id"):
        g = g.sort_values("lpos")
        row = dict(size=len(g), front_nige=g.front_nige.iloc[0], front_score=g.score.iloc[0], ls=g.score.sum(), lm=g.score.mean(), lmin=g.score.min(),
                   nige1=g.nige1.iloc[0], nige2=g.nige2.iloc[0], topn=g.is_top_nige_line.iloc[0], n=len(D), nl=D.line_id.nunique(),
                   sk=g.score_rank.min(), lform=g.form_t3.mean(), r3=g.r3.mean())
        L.append((lid, [int(c) for c in g.car], row))
    LD = pd.DataFrame([r for _, _, r in L])
    LD["lrank"] = LD.ls.rank(ascending=False); LD["lm_gap"] = LD.lm - LD.lm.max()
    one2 = _M["l"].predict(LD[F["LF"]].astype(float))
    lines = []
    for (lid, cs, row), o in zip(L, one2):
        lines.append(dict(cars=cs, win=round(float(sum(pw.get(c, 0) for c in cs)), 3), one2=round(float(o) if len(cs) >= 2 else 0.0, 3),
                          lead_style=int(D.loc[D.car == cs[0], "style"].iloc[0]), nige=float(np.nan_to_num(row["front_nige"] if row["front_nige"] is not None else 0.0))))
    lines.sort(key=lambda x: -x["win"])
    txt, tags = _text(D, lines, kim, sc, name)
    sen = sorted([x for x in lines if x["lead_style"] == 0 or x["nige"] >= .25], key=lambda x: -x["nige"])
    return dict(shu=sen[0]["cars"] if sen else None, nige={str(x["cars"][0]): (round(float(x["nige"]), 3) if x["nige"] == x["nige"] else 0.0) for x in lines},
                pk={str(c): [round(float(W[i, k]), 4) for k in range(3)] for i, c in enumerate(cars)},
                kim={k: round(v, 3) for k, v in kim.items()}, sc=[[c, k, round(p, 3)] for c, k, p in sc[:6]],
                lines=[dict(cars=x["cars"], win=x["win"], one2=x["one2"]) for x in lines], txt=txt, tags=tags)


def _lname(cs, name):
    if len(cs) == 1:
        return f"{cs[0]}番{name.get(cs[0], '')}(単騎)"
    return f"{cs[0]}番{name.get(cs[0], '')}のライン({'-'.join(map(str, cs))})"


def _pct(p):
    return f"{round(p * 100)}%"


def _text(D, lines, kim, sc, name):
    """展開の説明文。数字はすべて展開AIの確率"""
    txt, tags = [], []
    nl = len(lines)
    shape = {2: "二分戦", 3: "三分戦", 4: "四分戦"}.get(nl, f"{nl}分戦" if nl < 5 else "細切れ")
    txt.append(f"並びは {' / '.join('-'.join(map(str, x['cars'])) for x in sorted(lines, key=lambda x: x['cars'][0]))} の{shape}。")
    # 先行力
    sen = sorted([x for x in lines if x["lead_style"] == 0 or x["nige"] >= .25], key=lambda x: -x["nige"])
    if sen:
        a = sen[0]
        txt.append(f"いちばん先行力があるのは{_lname(a['cars'], name)}。主導権(前で風を切る役)はここが取りそう。")
        if len(sen) >= 2 and sen[1]["nige"] >= max(.2, a["nige"] * .6):
            b = sen[1]
            txt.append(f"{_lname(b['cars'], name)}も先行型なので、主導権争い(もがき合い)になる可能性がある。過去のデータでは、先行争いが激しいときは番手より先行選手のほうが残りやすい。")
            tags.append("先行争い")
    else:
        txt.append("はっきりした先行型がいない。誰が前に出るか読みにくく、スローな流れから捲り・差しの勝負になりやすい。")
        tags.append("先行不在")
    # 決まり手
    km = max(kim, key=kim.get)
    txt.append(f"決まり手の見込みは 逃げ{_pct(kim['逃げ'])}・捲り{_pct(kim['捲り'])}・差し{_pct(kim['差し'])}。" +
               {"逃げ": "逃げ切りが本線。", "捲り": "後ろから捲る展開が本線。", "差し": "番手や3番手が差す展開が本線。"}[km])
    if kim["逃げ"] >= .40:
        tags.append("逃げ有利")
    if kim["捲り"] >= .40:
        tags.append("捲り有利")
    # シナリオ
    pos = dict(zip([int(c) for c in D.car], D.lpos)); size = dict(zip([int(c) for c in D.car], D.lsize))
    def how(c, k):
        if k == "差し":
            return "単騎から差す" if size[c] == 1 else ("番手から差す" if pos[c] == 2 else f"{int(pos[c])}番手から差す" if pos[c] >= 3 else "差す")
        return {"逃げ": "逃げ切る", "捲り": "捲り切る"}[k]
    s = [f"{i + 1}. {c}番{name.get(c, '')}が{how(c, k)}({_pct(p)})" for i, (c, k, p) in enumerate(sc[:3])]
    txt.append("ありそうな勝ち方: " + " / ".join(s))
    # ライン
    top = lines[0]
    txt.append(f"1着が出やすいのは{_lname(top['cars'], name)}で{_pct(top['win'])}。")
    w2 = max([x for x in lines if len(x["cars"]) >= 2] or [None], key=lambda x: x["one2"] if x else 0)
    if w2 and w2["one2"] >= .25:
        txt.append(f"{_lname(w2['cars'], name)}のワンツー(1・2着独占)は{_pct(w2['one2'])}。" + ("ライン決着が濃い。" if w2["one2"] >= .4 else ""))
        if w2["one2"] >= .4:
            tags.append("ライン決着")
    elif w2:
        txt.append("どのラインもワンツーは薄く、ラインが崩れて別線どうしの決着になりやすい。")
        tags.append("別線決着")
    if top["win"] < .35:
        tags.append("混戦")
    return txt, tags
