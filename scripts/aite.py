"""
AI相手選び(11/27)。舟券サイトの「アタマの相手」「AI相手選び」を参考にした機能。
  write(all_race_data, today, docs)  … docs/aite_data.json(全レースの3連単の出目確率とオッズ)と docs/aite.html を書く
  card_html(info)                    … トップのレースカードに入れる「アタマの相手」(開くと読み込む)と「AI相手選び」へのリンク
  INDEX_JS                           … トップページで「アタマの相手」を描くスクリプト
確率は予想ページと同じ3連単の出目確率(オッズがあるときはオッズ・ラインと合わせたもの、無いときはAIだけ)。
"""
import datetime
import json
import re
import os
from zoneinfo import ZoneInfo

JST = ZoneInfo("Asia/Tokyo")
CAR_COLORS = {
    1: ("#ffffff", "#1b2430"), 2: ("#1b1b1b", "#ffffff"), 3: ("#d8322a", "#ffffff"),
    4: ("#1f5fc4", "#ffffff"), 5: ("#e8c221", "#1b2430"), 6: ("#2f8f4e", "#ffffff"),
    7: ("#e07a1f", "#ffffff"), 8: ("#e2699a", "#ffffff"), 9: ("#8a5fb0", "#ffffff"),
}


def race_key(info):
    return f'{info["venue"]}_{int(info["race_no"])}'


def _venue_order(all_race_data):
    """トップページ(render_jra_index)と同じ会場の並び → {venue: 番号}"""
    by = {}
    for rd in all_race_data:
        by.setdefault(rd["race_info"]["venue"], []).append(rd)
    order = sorted(by, key=lambda v: min((rd["race_info"].get("deadline") or "99") for rd in by[v]))
    return {v: i for i, v in enumerate(order)}


def _girls(res, info):
    try:
        from report import _is_girls
        return _is_girls(res["rows"], info.get("title") or "")
    except Exception:  # noqa: BLE001
        return "ガールズ" in (info.get("title") or "")


# おまかせ(11/27): 本命の1着率×頭数・ガールズの形ごとに、2025・2026年の約5万レースで
# 「どちらの年も的中30%以上」の中から回収率(10万で頭打ち)の低い方の年が一番良いフォーメーションを選んだもの。
# 集合: all=全員 / p1,a,b=1着率の(a+1)〜b位 / t3,a,b=3着内率の(a+1)〜b位。
# 別の年で選んで確かめると全体で回収率73%前後(的中31〜33%)。100%は超えない。
AUTO = {"70": {"f": [["p1", 0, 3], ["t3", 0, 3], ["all"]], "pts": 32.1, "hit": 0.357, "roi": [0.822, 0.812], "R": 507}, "71": {"f": [["p1", 0, 5], ["p1", 1, 4], ["t3", 0, 4]], "pts": 28.3, "hit": 0.315, "roi": [0.768, 0.778], "R": 7670}, "72": {"f": [["p1", 0, 2], ["p1", 0, 4], ["t3", 2, 5]], "pts": 13.7, "hit": 0.338, "roi": [0.788, 0.787], "R": 11811}, "73": {"f": [["p1", 0, 3], ["t3", 0, 3], ["t3", 0, 4]], "pts": 13.3, "hit": 0.429, "roi": [0.764, 0.774], "R": 9559}, "74": {"f": [["t3", 0, 1], ["t3", 0, 2], ["all"]], "pts": 4.9, "hit": 0.396, "roi": [0.772, 0.805], "R": 12542}, "90": {"f": [["p1", 0, 5], ["t3", 0, 5], ["t3", 0, 4]], "pts": 49.8, "hit": 0.342, "roi": [0.874, 0.842], "R": 260}, "91": {"f": [["t3", 0, 3], ["t3", 0, 5], ["t3", 0, 5]], "pts": 36.0, "hit": 0.359, "roi": [0.772, 0.744], "R": 1509}, "92": {"f": [["p1", 0, 2], ["t3", 0, 5], ["t3", 0, 4]], "pts": 18.0, "hit": 0.303, "roi": [0.823, 0.852], "R": 1379}, "93": {"f": [["t3", 0, 5], ["t3", 1, 3], ["t3", 0, 5]], "pts": 24.0, "hit": 0.329, "roi": [0.91, 0.911], "R": 765}, "94": {"f": [["p1", 0, 3], ["p1", 0, 3], ["t3", 0, 4]], "pts": 12.6, "hit": 0.359, "roi": [1.04, 0.989], "R": 647}, "G1": {"f": [["p1", 0, 5], ["t3", 0, 4], ["t3", 1, 3]], "pts": 18.0, "hit": 0.321, "roi": [1.07, 1.049], "R": 131}, "G2": {"f": [["t3", 0, 2], ["p1", 0, 5], ["p1", 3, 6]], "pts": 19.7, "hit": 0.313, "roi": [0.952, 0.953], "R": 409}, "G3": {"f": [["t3", 0, 1], ["all"], ["t3", 2, 5]], "pts": 14.6, "hit": 0.32, "roi": [1.299, 1.119], "R": 603}, "G4": {"f": [["t3", 0, 3], ["p1", 1, 4], ["t3", 1, 3]], "pts": 6.0, "hit": 0.379, "roi": [0.837, 0.869], "R": 2958}}


def _grades():
    """docs/_race_board.json から (場名, R) → グレード(G1/G2/G3/GP、一般はNone)"""
    try:
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs", "_race_board.json"), encoding="utf-8") as f:
            return {(r.get("venue"), int(r.get("race_no") or 0)): r.get("grade") for r in json.load(f).get("races", [])}
    except (OSError, ValueError):
        return {}


def _num(x, nd=1):
    try:
        return round(float(x), nd)
    except (TypeError, ValueError):
        return None


_PZ = None


def _pz(r):
    """12/27: 選手ごとの1着率のずれ(k_player_z.json: 名前|期 → [z, 1着数, 1着率の合計, 走った数])。
    2025/7〜2026/2 でずれた選手は 2026/3〜11 でも同じ向きに +2〜3pt ずれていた(逆も)"""
    global _PZ
    if _PZ is None:
        try:
            _PZ = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "k_player_z.json"), encoding="utf-8"))
        except Exception:  # noqa: BLE001
            _PZ = {}
    try:
        k = str(r.get("name") or "").replace(" ", "").replace("　", "") + "|" + str(int(float(r.get("period") or 0)))
    except Exception:  # noqa: BLE001
        return None
    return _PZ.get(k)


def _ent(r):
    """新しいページの出走表用: 選手1人分"""
    li = r.get("line_info") or {}
    pos = "単騎" if not li or li.get("line_size", 1) == 1 else ("先頭" if li.get("position") == 1 else f'{li.get("position")}番手')
    rec = r.get("recent") or {}
    def fins(items):
        out = []
        for it in (items or [])[:4]:
            f = str(it.get("finish", "")); f = f[:-1] if f.endswith("着") else f
            out.append([str(it.get("kind") or "")[:2], f])
        return out
    fin = r.get("finishes") or {}; cr = r.get("course_record") or {}
    return dict(c=int(r["car"]), pref=str(r.get("pref") or ""), age=_num(r.get("age"), 0), per=_num(r.get("period"), 0), tac=r.get("tactic") or "", pos=pos,
                gear=_num(r.get("gear"), 2), sc=_num(r.get("score"), 2), mk=r.get("mark") or "", wr=_num(r.get("win_rate")), r3=_num(r.get("rentai3")),
                b=_num(r.get("b_count"), 0), fin=[int(_num(fin.get(x, 0), 0) or 0) for x in ("f1", "f2", "f3", "fo")],
                cr=[_num(cr.get("races"), 0), _num(cr.get("wins"), 0)] if cr else None, cm=str(r.get("comment") or "")[:60],
                now=fins(rec.get("now")), prev=fins(rec.get("prev")), pv=rec.get("prev_venue") or "", prev2=fins(rec.get("prev2")), pv2=rec.get("prev2_venue") or "",
                pm=_num(r.get("pred_mkt"), 1), pz=_pz(r))   # 12/27: 予想オッズの1着率(%)、選手ごとのずれ


def _res_of(info):
    """結果(report._RES: 前の回の結果取り込み)→ {"order":[1着,2着,3着], "pay": 3連単の払戻}"""
    try:
        import report
        r = report._RES.get((info["venue"], int(info["race_no"])))
    except Exception:  # noqa: BLE001
        r = None
    if not r or not r.get("combo"):
        return None
    return {"order": [int(x) for x in r["combo"].split("-")], "pay": r.get("payout") or r.get("pay")}


def _narabi(rows):
    """並び(ライン): [[車,車,...], [車], ...]"""
    lines = {}
    for r in rows:
        li = r.get("line_info") or {}
        lines.setdefault(li.get("line_index", f"s{r['car']}"), []).append((li.get("position", 1), r["car"]))
    return [[c for _, c in sorted(v)] for v in lines.values()]


def _tenkai(res, info):
    """展開AI(tenkai.py: オッズも予想AIも使わない別のAI)の見通しと説明文"""
    try:
        import tenkai
        ctx = res.get("ml_ctx") or [None, None]
        lt = ctx[0] or ",".join("-".join(map(str, g)) for g in _narabi(res["rows"]))
        return tenkai.analyze(sorted(res["rows"], key=lambda r: r["car"]), lt, ctx[1] or info.get("venue"))
    except Exception as e:  # noqa: BLE001
        print(f"[WARN] 展開AI: {e}")
        return None


def _nonan(x):
    if isinstance(x, float):
        return None if x != x or x in (float("inf"), float("-inf")) else x
    if isinstance(x, dict):
        return {k: _nonan(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_nonan(v) for v in x]
    return x


_CTX = {}


def _ctx_data():
    """1着率のものさし(scripts/k_ctx.json: 選手のふだんの1着率・場ごとの本命・本命の1着率の分布)。tools/k_ctx.py で作る"""
    if "d" not in _CTX:
        try:
            _CTX["d"] = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "k_ctx.json"), encoding="utf-8"))
        except Exception:  # noqa: BLE001
            _CTX["d"] = {}
    return _CTX["d"]


def _ctx(res, info):
    C = _ctx_data()
    if not C:
        return None
    rid = {}
    for r in res["rows"]:
        try:
            per = str(int(float(r.get("period"))))
        except (TypeError, ValueError):
            per = ""
        k = re.sub(r"\s", "", str(r.get("name") or "")) + "|" + per
        v = (C.get("rider") or {}).get(k)
        if v:
            rid[int(r["car"])] = v   # [走数, ふだんの1着率, 実際の1着率, 本命になった率]
    return dict(r=rid, v=(C.get("venue") or {}).get(info.get("venue")))


def _axis(rd, res, j):
    """12/11: 本命(1着率1位)が軸向きなら1(tools/k_axis.py)。
    本命の最近の調子(今場所・前場所の3着内率 − ふだんの3着内率)が +0.023 未満 = 調子が上がっていないときは軸向き。
    2026年7〜11月(約1万レース、AIの再現)で、おすすめの回収率 80.7%→81.7%、的中 43.7%→47.6%(5か月中4か月で同じか上)"""
    try:
        import ml_ai
        p1 = {}
        for a, b, c, p, *_ in j: p1[a] = p1.get(a, 0) + p
        if not p1: return None
        f = max(p1, key=p1.get)
        ctx = (res.get("ml_ctx") or ["", None]) + [None]
        D = ml_ai.features(rd.get("racers") or [], ctx[0], ctx[1], ctx[2])
        v = D.loc[D["car"] == f, "form_t3"]
        if not len(v) or v.iloc[0] != v.iloc[0]: return None
        return 1 if float(v.iloc[0]) < 0.023 else 0
    except Exception as e:  # noqa: BLE001
        print(f"[WARN] 軸向き: {e}")
        return None


def _ex(rd):
    """12/10: EXデータ(tools/k_ex.py で作った選手ごとの条件別の着数) → {車番: {...}}"""
    try:
        import ml_ai
        T = ml_ai.ex_table().get("racers") or {}
        out = {}
        vs = (rd.get("race_info") or {}).get("venue")
        for r in rd.get("racers") or []:
            t = T.get(ml_ai.ex_key(r) or "")
            if t:
                t = {k: v for k, v in t.items() if k != "venue"}   # 12/30: 場ごとの着数は、このレースの場の分だけ(この場)
                t["here"] = {"この場": ((T.get(ml_ai.ex_key(r) or "") or {}).get("venue") or {}).get(vs) or [0, 0, 0, 0]}
                out[str(r["car"])] = t
        return out or None
    except Exception as e:  # noqa: BLE001
        print(f"[WARN] EXデータ: {e}")
        return None


def _lp(rd, res, j):
    """12/30: ラインの力(自前のラインパワー)。scripts/tenkai2.py の 勝つラインAI・主導権AI・ワンツーAI・3着内人数AI
    → [[車番の並び(前から), このラインから1着が出る率, 主導権(B)を取る率, ワンツー率, 3着内に入る人数の見込み, AIの1着率の合計], ...](周回の前から)"""
    try:
        import ml_ai, tenkai2
        ctx = (res.get("ml_ctx") or ["", None]) + [None]
        D = ml_ai.features(rd.get("racers") or [], ctx[0], ctx[1], ctx[2])
        if D.empty or D["line_id"].nunique() < 2: return None
        D = tenkai2.add_live(D)
        p1 = {}
        for a, b, c, p, *_ in j: p1[a] = p1.get(a, 0) + p
        tot = sum(p1.values()) or 1
        out = []
        for lid, g in D.sort_values("lpos").groupby("line_id", sort=True):
            r0 = g.iloc[0]
            v = lambda c: round(float(r0[c]), 3) if c in g and r0[c] == r0[c] else None
            out.append([[int(x) for x in g["car"]], v("t_line"), v("pB_line"), v("t_line12"), v("t_line3"), round(sum(p1.get(int(x), 0) for x in g["car"]) / tot, 3)])
        return out
    except Exception as e:  # noqa: BLE001
        print(f"[WARN] ラインの力: {e}")
        return None


def _sc(rd, res):
    """12/30夜: 展開シナリオ(上位4つ)。[[起こりやすさ, 型, Sのライン, Bのライン, [[車番, そのシナリオでの1着率]x3]], ...]"""
    try:
        import ml_ai
        ctx = (res.get("ml_ctx") or ["", None]) + [None]
        S = ml_ai.scenarios(rd.get("racers") or [], ctx[0], ctx[1], ctx[2])
        if not S: return None
        return [[round(x["p"], 3), x["type"], x["Sl"], x["Bl"], x["top"]] for x in S[:4]]
    except Exception as e:  # noqa: BLE001
        print(f"[WARN] 展開シナリオ: {e}")
        return None


def _ord(rd, res):
    """12/31: 着順着差AI → [[車番, 先着できる人数の見込み, 次の順位の人に先着する率], ...](予想着順の順)"""
    try:
        import ml_ai
        ctx = (res.get("ml_ctx") or ["", None]) + [None]
        O = ml_ai.pair_order(rd.get("racers") or [], ctx[0], ctx[1], ctx[2])
        if not O: return None
        out = []
        for i, (c, ps, vs) in enumerate(O):
            nxt = O[i + 1][0] if i + 1 < len(O) else None
            out.append([c, ps, next((v for b, v in vs if b == nxt), None)])
        return out
    except Exception as e:  # noqa: BLE001
        print(f"[WARN] 着順着差AI: {e}")
        return None


def build_data(all_race_data, today):
    from report import VENUE_NAMES
    vo = _venue_order(all_race_data)
    GR = _grades()
    races = []
    for rd in all_race_data:
        info, res = rd.get("race_info") or {}, rd.get("prediction")
        if not res or not res.get("rows"):
            continue
        combos = (res.get("trifecta") or {}).get("combos") or []
        tot = sum(c["prob"] for c in combos) or 0
        if not tot:
            continue
        od = res.get("tri_odds") or {}
        # 12/27: 3連単の「予想オッズ」(ml_ai.predict_3t)を6つ目に入れる(オッズが出たあとも、実際のオッズと比べるため)
        po = {}
        if True:
            try:
                import ml_ai
                pm = {int(r["car"]): (r.get("pred_mkt") or 0) / 100 for r in res["rows"] if r.get("pred_mkt")}
                ln = {}
                for r in res["rows"]:
                    li = r.get("line_info") or {}
                    ln[int(r["car"])] = (li.get("line_index", f"s{r['car']}"), max(0, int(li.get("position", 1) or 1) - 1), int(li.get("line_size", 1) or 1))
                po = ml_ai.predict_3t(pm, ln) or {}
            except Exception as e:  # noqa: BLE001
                print(f"[WARN] 3連単の予想オッズ: {e}")
        j = []
        for c in combos:
            k = (c["first"], c["second"], c["third"])
            o = od.get(k)
            j.append([k[0], k[1], k[2], round(c["prob"] / tot * 1e5), round(o, 1) if o else 0] + ([round(po[k], 1)] if po.get(k) else []))
        races.append(dict(
            k=race_key(info), v=VENUE_NAMES.get(info["venue"], info["venue"]), vi=vo.get(info["venue"], 0),
            no=int(info["race_no"]), t=info.get("title") or "", dl=info.get("deadline") or "",
            mode="odds" if res.get("fix_mode") == "odds" else "ai", g=1 if _girls(res, info) else 0,
            gr=GR.get((VENUE_NAMES.get(info["venue"], info["venue"]), int(info["race_no"]))) or "",
            cars=[[r["car"], r.get("name") or "", str(r.get("rank") or "")] for r in sorted(res["rows"], key=lambda r: r["car"])],
            ent=[_ent(r) for r in sorted(res["rows"], key=lambda r: r["car"])], nr=_narabi(res["rows"]),
            o3f={"-".join(map(str, sorted(k))): round(float(v), 1) for k, v in (res.get("trio_odds") or {}).items()},
            ou={"-".join(map(str, sorted(k))): round(float(v), 1) for k, v in (res.get("quin_odds") or {}).items()},
            ow={"-".join(map(str, sorted(k))): round(float(v if not isinstance(v, (list, tuple)) else v[0]), 1) for k, v in (res.get("wide_odds") or {}).items()},
            res=_res_of(info), tk=_tenkai(res, info), cx=_ctx(res, info), ex=_ex(rd), ax=_axis(rd, res, j), lp=_lp(rd, res, j), sc=_sc(rd, res), od2=_ord(rd, res),
            j=j))
    races.sort(key=lambda r: (r["vi"], r["no"]))
    now = datetime.datetime.now(JST)
    C = _ctx_data()
    try:
        import ml_ai; exa = ml_ai.ex_table().get("asof")
    except Exception:  # noqa: BLE001
        exa = None
    return dict(date=today.isoformat(), updated=now.strftime("%H:%M"), races=races, auto=AUTO, exa=exa,
                cxg=dict(favq=C.get("favq"), r2q=C.get("r2q"), fav_mean=C.get("fav_mean"), fav_win=C.get("fav_win"), asof=C.get("asof")) if C else None)


def write(all_race_data, today, docs):
    data = build_data(all_race_data, today)
    with open(os.path.join(docs, "aite_data.json"), "w", encoding="utf-8") as f:
        json.dump(_nonan(data), f, ensure_ascii=False, separators=(",", ":"), allow_nan=False)   # 12/7: NaNが混じるとページが読めなくなるので null に
    with open(os.path.join(docs, "aite.html"), "w", encoding="utf-8") as f:
        f.write(PAGE.replace("__COLORS__", json.dumps({str(k): v for k, v in CAR_COLORS.items()})))
    # 12/6: ボートと同じ作りの新しいページ(new.html)。aite_data.json を読んで動く
    try:
        tpl = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "ui_page.html"), encoding="utf-8").read()
        cfg = dict(name="KEIRIN AI", unit="車", old="index.html", rate={"3t": 0.75, "3f": 0.75, "2f": 0.75, "wide": 0.75},
                   bts=["3t", "3f", "2f", "wide"], colors={str(k): list(v) for k, v in CAR_COLORS.items()})
        for fn in ("new.html", "index.html"):   # 12/6: 新しいページをトップ(index.html)にする(元のページはやめた)
            with open(os.path.join(docs, fn), "w", encoding="utf-8") as f:
                f.write(tpl.replace("/*CFG*/null", json.dumps(cfg, ensure_ascii=False)))
    except OSError as e:
        print(f"[WARN] new.html: {e}")
    print(f"[INFO] AI相手選び: {len(data['races'])}レース分の出目確率を書き出しました")


def card_html(info):
    k = race_key(info)
    return (f'<details class="aite-fold" data-k="{k}"><summary>アタマの相手 <small>頭ごとの2着率・3着率</small></summary>'
            f'<div class="aite-body">読み込み中…</div></details>'
            f'<a class="aite-link" href="aite.html?k={k}">AI相手選び <small>頭・BOX・あるなしで買い目を作る</small> ›</a>')


INDEX_CSS = """
  .card-extra { padding: 0 14px 12px; }
  .aite-fold { border-top: 1px solid var(--paper-line); margin-top: 6px; }
  .aite-fold > summary { cursor: pointer; list-style: none; padding: 10px 0 8px; font-weight: 700; font-size: .88rem;
    display: flex; align-items: center; gap: 6px; }
  .aite-fold > summary::-webkit-details-marker { display: none; }
  .aite-fold > summary::after { content: "開く ▼"; margin-left: auto; font-size: .75rem; font-weight: 500; color: var(--ink-soft); }
  .aite-fold[open] > summary::after { content: "閉じる ▲"; }
  .aite-fold > summary small { font-weight: 400; color: var(--ink-soft); font-size: .72rem; }
  .ah-heads { display: flex; gap: 6px; flex-wrap: wrap; margin: 2px 0 8px; }
  .ah-heads button { width: 38px; height: 38px; border-radius: 8px; border: 1px solid #0002; font-weight: 700; font-size: 1rem;
    cursor: pointer; opacity: .45; font-family: inherit; }
  .ah-heads button.on { opacity: 1; outline: 3px solid var(--ink); outline-offset: 1px; }
  .ah-cap { font-size: .8rem; margin: 0 0 6px; } .ah-cap b { font-size: .95rem; } .ah-cap small { color: var(--ink-soft); }
  table.ah { width: 100%; border-collapse: collapse; font-size: .85rem; }
  table.ah th { font-size: .7rem; font-weight: 500; color: var(--ink-soft); text-align: left; padding: 2px 4px 4px;
    border-bottom: 2px solid var(--ink); }
  table.ah td { padding: 6px 4px; border-bottom: 1px solid var(--paper-line); vertical-align: middle; }
  .ah-pair { display: inline-flex; min-width: 44px; justify-content: center; padding: 4px 6px; border-radius: 6px;
    font-weight: 700; font-variant-numeric: tabular-nums; }
  .ah-p2 { font-size: 1.05rem; font-weight: 700; font-variant-numeric: tabular-nums; white-space: nowrap; }
  .ah-3 { display: flex; flex-wrap: wrap; gap: 2px 8px; }
  .ah-3 span { white-space: nowrap; font-variant-numeric: tabular-nums; font-weight: 700; }
  .ah-3 i { display: inline-block; min-width: 16px; text-align: center; border-radius: 3px; font-style: normal; font-size: .7rem;
    padding: 0 3px; margin-right: 2px; border: 1px solid #0002; }
  .ah-3 .hi { color: var(--good); } .ah-3 .lo { color: #9a9286; font-weight: 500; }
  tr.ah-faint td { opacity: .45; }
  .ah-axis { margin-top: 10px; } .ah-axis h4 { font-size: .75rem; color: var(--ink-soft); font-weight: 500; margin: 0 0 4px; }
  .ah-bar { display: grid; grid-template-columns: 26px 5.5em 1fr 34px; align-items: center; gap: 6px; font-size: .8rem; padding: 3px 0; }
  .ah-bar .bx { height: 12px; border-radius: 3px; background: #9fb8a9; }
  .ah-bar.top .bx { background: var(--turf); } .ah-bar b { font-variant-numeric: tabular-nums; text-align: right; }
  .ah-bar .nm { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
  .carx { display: inline-flex; width: 22px; height: 22px; align-items: center; justify-content: center; border-radius: 4px;
    font-weight: 700; font-size: .8rem; border: 1px solid #0002; }
  .ah-note { font-size: .7rem; color: var(--ink-soft); margin: 8px 0 0; line-height: 1.6; }
  .aite-link { display: block; margin-top: 8px; padding: 11px 14px; border-radius: 10px; background: var(--turf); color: #fff;
    text-decoration: none; font-weight: 700; font-size: .9rem; }
  .aite-link small { font-weight: 400; color: #CFE3D8; font-size: .72rem; margin-left: 4px; }
"""

INDEX_JS = r"""
<script>
(function(){
  var COL = __COLORS__;
  var P = null;
  function load(){ if (!P) P = fetch('aite_data.json?t=' + Date.now()).then(function(r){ return r.json(); }); return P; }
  function cc(c){ var x = COL[String(c)] || ['#888','#fff']; return 'background:' + x[0] + ';color:' + x[1]; }
  function draw(box, R, h){
    var p1 = {}, p12 = {}, p123 = {}, cars = R.cars.map(function(x){ return x[0]; });
    R.j.forEach(function(t){ var a=t[0], b=t[1], c=t[2], p=t[3]/1e5;
      p1[a] = (p1[a]||0) + p; p12[a+'-'+b] = (p12[a+'-'+b]||0) + p; p123[a+'-'+b+'-'+c] = p; });
    if (h == null) h = cars.slice().sort(function(a,b){ return (p1[b]||0)-(p1[a]||0); })[0];
    var name = {}; R.cars.forEach(function(x){ name[x[0]] = x[1]; });
    var ph = p1[h] || 1e-9;
    var html = '<div class="ah-heads">' + cars.map(function(c){
      return '<button type="button" data-h="' + c + '" class="' + (c==h?'on':'') + '" style="' + cc(c) + '">' + c + '</button>'; }).join('') + '</div>';
    html += '<p class="ah-cap"><b>' + h + 'アタマの相手</b> <small>' + name[h] + '・' + h + '番の1着率 ' + Math.floor(ph*100) + '%</small></p>';
    html += '<table class="ah"><thead><tr><th style="width:56px"></th><th style="width:58px">2着率</th><th>3着率(その並びのとき)</th></tr></thead><tbody>';
    var sec = cars.filter(function(x){ return x!=h; }).sort(function(a,b){ return (p12[h+'-'+b]||0)-(p12[h+'-'+a]||0); });
    sec.forEach(function(x){
      var pp = (p12[h+'-'+x]||0), r2 = pp/ph;
      var th = cars.filter(function(y){ return y!=h && y!=x; }).sort(function(a,b){ return (p123[h+'-'+x+'-'+b]||0)-(p123[h+'-'+x+'-'+a]||0); });
      var chips = th.map(function(y){ var r3 = pp ? Math.floor((p123[h+'-'+x+'-'+y]||0)/pp*100) : 0;
        return '<span class="' + (r3>=31?'hi':(r3<=19?'lo':'')) + '"><i style="' + cc(y) + '">' + y + '</i>' + r3 + '</span>'; }).join('');
      html += '<tr class="' + (r2 < 0.05 ? 'ah-faint' : '') + '"><td><span class="ah-pair" style="' + cc(x) + '">' + h + x + '</span></td>'
            + '<td class="ah-p2">' + Math.floor(r2*100) + '%<small style="display:block;font-size:.62rem;font-weight:400;color:var(--ink-soft)">' + h + '-' + x + ' ' + (pp*100).toFixed(1) + '%</small></td><td><div class="ah-3">' + chips + '</div></td></tr>';
    });
    html += '</tbody></table>';
    var ax = sec.map(function(x){ var s = 0; R.j.forEach(function(t){ if (t[0]==h && (t[1]==x || t[2]==x)) s += t[3]/1e5; });
      return [x, Math.round(s/ph*100)]; }).sort(function(a,b){ return b[1]-a[1]; });
    var mx = Math.max.apply(null, ax.map(function(a){ return a[1]; }).concat([1]));
    html += '<div class="ah-axis"><h4>軸候補 … ' + h + 'が1着のとき2着か3着に来る率(2着率+3着率)</h4>' + ax.map(function(a, i){
      return '<div class="ah-bar' + (i==0?' top':'') + '"><span class="carx" style="' + cc(a[0]) + '">' + a[0] + '</span><span class="nm">' + name[a[0]]
        + '</span><span class="bx" style="width:' + Math.max(2, a[1]/mx*100) + '%"></span><b>' + a[1] + '</b></div>'; }).join('') + '</div>';
    html += '<p class="ah-note">※' + (R.mode=='odds' ? 'AIとオッズ・ラインを合わせた' : 'AIだけの') + '3連単の出目確率から計算(%は切り捨て・' + R_upd + '時点)。'
          + '2着率＝' + h + 'が1着のとき2着に来る率。3着率＝その並び(1着→2着)のとき残りが3着に来る率。緑＝31以上、薄い灰＝19以下、薄い行は2着率5%未満の参考値。2着率の下の小さい%は、その2車で1着・2着が決まる率(2車単が当たる率)。3連単1点が当たる率は、さらに3着率を掛けた数字(例: 12%×30%＝約4%)。</p>';
    box.innerHTML = html;
    box.querySelectorAll('.ah-heads button').forEach(function(b){ b.addEventListener('click', function(){ draw(box, R, +b.dataset.h); }); });
  }
  var R_upd = '';
  function init(){ document.querySelectorAll('details.aite-fold').forEach(function(d){
    d.addEventListener('toggle', function(){
      if (!d.open || d.dataset.done) return;
      var box = d.querySelector('.aite-body');
      load().then(function(D){
        R_upd = D.updated;
        var R = D.races.filter(function(r){ return r.k == d.dataset.k; })[0];
        if (!R) { box.textContent = 'このレースの確率はまだありません'; return; }
        d.dataset.done = 1; draw(box, R, null);
      }).catch(function(){ box.textContent = '読み込めませんでした'; P = null; });
    });
  }); }
  if (document.readyState == 'loading') document.addEventListener('DOMContentLoaded', init); else init();
})();
</script>
"""

PAGE = r"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>AI相手選び</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Shippori+Mincho:wght@600;800&family=Noto+Sans+JP:wght@400;500;700&display=swap" rel="stylesheet">
<style>
  :root { --turf:#1F4D3A; --turf-dark:#163A2B; --paper:#F6F1E4; --card:#FBF8F1; --line:#E4DAC0; --ink:#2A2118; --soft:#6B5F4D;
          --good:#2E7D46; --bad:#B0433A; --gold:#B8862B; }
  * { box-sizing: border-box; }
  body { margin:0; background:var(--paper); color:var(--ink); font-family:"Noto Sans JP",sans-serif; padding-bottom:96px; }
  header { background:var(--turf); color:#fff; padding:16px 16px 12px; }
  header .in { max-width:720px; margin:0 auto; display:flex; align-items:center; gap:12px; }
  header h1 { font-family:"Shippori Mincho",serif; margin:0; font-size:1.45rem; font-weight:800; }
  header p { margin:2px 0 0; font-size:.78rem; color:#CFE3D8; }
  header .badge { margin-left:auto; background:#fff; color:var(--turf); border-radius:10px; padding:6px 12px; text-align:center;
    font-weight:800; line-height:1.15; font-size:.85rem; }
  header .badge b { display:block; font-size:1.35rem; }
  main { max-width:720px; margin:0 auto; padding:0 16px; }
  .venues { display:flex; gap:6px; overflow-x:auto; padding:12px 0 6px; scrollbar-width:none; }
  .venues::-webkit-scrollbar, .races::-webkit-scrollbar { display:none; }
  .venues button { flex:0 0 auto; border:1px solid var(--line); background:#fff; color:var(--soft); font:inherit; font-weight:700;
    font-size:.82rem; padding:6px 12px; border-radius:8px; cursor:pointer; }
  .venues button.on { background:var(--ink); color:#fff; border-color:var(--ink); }
  .races { display:flex; gap:6px; overflow-x:auto; padding:4px 0 10px; scrollbar-width:none; border-bottom:1px solid var(--line); }
  .races button { flex:0 0 auto; min-width:52px; border:1px solid var(--line); background:#fff; color:var(--soft); font:inherit;
    font-size:.9rem; padding:7px 10px; border-radius:999px; cursor:pointer; }
  .races button.on { background:var(--ink); color:#fff; border-color:var(--ink); font-weight:700; }
  .races button.past { opacity:.45; }
  .rinfo { display:flex; justify-content:space-between; font-size:.8rem; color:var(--soft); padding:10px 0 4px; gap:8px; }
  .rinfo b { color:var(--ink); }
  .modes { display:grid; grid-template-columns:repeat(4,1fr); gap:8px; margin:8px 0 6px; }
  .modes button { border:none; background:#E8E2D3; color:var(--ink); font:inherit; font-size:.88rem; padding:12px 2px; border-radius:999px; cursor:pointer; }
  .modes button.on { background:var(--ink); color:#fff; font-weight:700; }
  .desc { font-size:.8rem; color:var(--soft); line-height:1.7; margin:6px 0 10px; }
  .crumb { font-size:.92rem; margin:6px 0 4px; display:flex; flex-wrap:wrap; gap:4px 10px; align-items:center; }
  .crumb a { color:var(--turf); cursor:pointer; text-decoration:underline; font-size:.8rem; }
  h3 { font-size:1.15rem; margin:16px 0 2px; }
  .sub { font-size:.78rem; color:var(--soft); margin:0 0 6px; }
  .row { display:grid; grid-template-columns:34px 1fr auto 104px; gap:10px; align-items:center; padding:10px 0; border-bottom:1px solid var(--line); }
  .row .nm { font-size:1rem; overflow:hidden; white-space:nowrap; text-overflow:ellipsis; }
  .row .nm small { color:var(--soft); font-size:.72rem; margin-left:4px; }
  .row .pc { font-size:1.2rem; font-weight:700; font-variant-numeric:tabular-nums; text-align:right; }
  .row .pc small { display:block; font-size:.66rem; white-space:nowrap; font-weight:400; color:var(--soft); }
  .row button { border:1px solid var(--turf); background:#fff; color:var(--turf); font:inherit; font-size:.85rem; padding:9px 4px;
    border-radius:8px; cursor:pointer; }
  .row button.on { background:var(--turf); color:#fff; font-weight:700; }
  .row button.off { border-color:var(--bad); color:var(--bad); }
  .row button.off.on { background:var(--bad); color:#fff; }
  .row.dim { opacity:.4; }
  .car { display:inline-flex; width:30px; height:30px; align-items:center; justify-content:center; border-radius:6px; font-weight:700;
    border:1px solid #0002; font-variant-numeric:tabular-nums; }
  .car.s { width:24px; height:24px; font-size:.82rem; border-radius:4px; }
  .prev { margin:14px 0; background:#fff; border:1px solid var(--line); border-radius:12px; padding:12px 14px; }
  .prev .l { display:flex; justify-content:space-between; align-items:baseline; font-size:.85rem; padding:2px 0; }
  .prev .l b { font-size:1.1rem; font-variant-numeric:tabular-nums; }
  .prev .big b { font-size:1.6rem; }
  .prev .good { color:var(--good); } .prev .bad { color:var(--bad); }
  .gpre { margin:6px 0 10px; padding:10px; border:2px solid #B8860B; border-radius:10px; background:#FFFBEF; }
  .gpre > b { font-size:.92rem; } .gpre > small { display:block; color:#6b6b6b; font-size:.72rem; margin:2px 0 8px; }
  .gbtn { display:grid; grid-template-columns:1fr 1fr; gap:6px; }
  .gbtn .gp { border:1px solid #B8860B; background:#fff; border-radius:8px; padding:8px 6px; font-weight:700; font-size:.9rem; color:#5a4300; font-family:inherit; }
  .gbtn .gp.on { background:#B8860B; color:#fff; } .gbtn .gp small { display:block; font-weight:400; font-size:.68rem; line-height:1.4; margin-top:2px; }
  .gclr { display:inline-block; margin-top:8px; font-size:.75rem; color:#5a4300; text-decoration:underline; cursor:pointer; }
  .capsel { margin:6px 0 10px; font-size:.85rem; } .capsel .cap { margin:0 4px 4px 0; padding:4px 10px; border:1px solid var(--line); border-radius:16px; background:#fff; } .capsel .cap.on { background:#1F4D3A; color:#fff; border-color:#1F4D3A; }
  .tk.are { background:#FFF4E5; } .aretag { color:#C0392B; font-size:.75rem; }
  .prev .vt { margin-top:4px; padding-top:6px; border-top:1px dashed var(--line); } .prev .vt b { font-size:1rem; }
  .prev .sm { font-size:.74rem; color:var(--soft); }
  .prev.ana { border-color:#E0B25A; background:#FFF9EC; }
  .add { width:100%; margin-top:10px; border:none; background:var(--turf); color:#fff; font:inherit; font-weight:700; font-size:1rem;
    padding:13px; border-radius:10px; cursor:pointer; }
  .add:disabled { background:#bdb5a3; cursor:default; }
  .bar { position:fixed; left:0; right:0; bottom:0; background:#fffdf8ee; backdrop-filter:blur(6px); border-top:1px solid var(--line);
    padding:10px 16px calc(10px + env(safe-area-inset-bottom)); }
  .bar .in { max-width:720px; margin:0 auto; display:flex; gap:8px; }
  .bar button, .bar a { flex:1; text-align:center; border:1px solid var(--turf); background:#fff; color:var(--turf); font:inherit;
    font-weight:700; font-size:.9rem; padding:11px 6px; border-radius:10px; cursor:pointer; text-decoration:none; }
  .bar button.main { background:var(--turf); color:#fff; flex:1.4; }
  .sheet-bg { position:fixed; inset:0; background:#0006; display:none; z-index:10; }
  .sheet { position:fixed; left:0; right:0; bottom:0; max-height:86vh; overflow:auto; background:var(--card); border-radius:18px 18px 0 0;
    z-index:11; transform:translateY(100%); transition:transform .2s; padding:0 16px calc(20px + env(safe-area-inset-bottom)); }
  .sheet.open { transform:none; } .sheet-bg.open { display:block; }
  .sheet .hd { position:sticky; top:0; background:var(--card); display:flex; align-items:center; gap:10px; padding:16px 0 10px;
    border-bottom:3px solid var(--ink); }
  .sheet .hd h2 { margin:0; font-size:1.2rem; } .sheet .hd span { color:var(--soft); font-size:.9rem; }
  .sheet .hd button { margin-left:auto; border:none; background:none; font-size:1.6rem; cursor:pointer; color:var(--ink); }
  .tk { display:flex; align-items:center; gap:8px; padding:6px 0; border-bottom:1px dashed var(--line); }
  .tk .cs { display:flex; align-items:center; gap:3px; flex-wrap:wrap; }
  .tk .cs em { color:var(--soft); font-style:normal; margin:0 1px; }
  .tk .p { margin-left:auto; font-variant-numeric:tabular-nums; font-weight:700; text-align:right; }
  .tk .p small { display:block; font-weight:400; color:var(--soft); font-size:.7rem; }
  .tk button { border:none; background:none; color:var(--soft); font:inherit; font-size:.85rem; cursor:pointer; padding:4px; }
  .alloc { background:#fff; border:1px solid var(--line); border-radius:12px; padding:10px 12px; margin:12px 0 6px; }
  .alloc label { font-weight:700; font-size:.95rem; } .alloc input { width:110px; font:inherit; font-size:1.05rem; padding:6px 8px; border:1px solid var(--line); border-radius:8px; text-align:right; }
  .alloc .how { display:flex; gap:6px; margin:8px 0 4px; } .alloc .how button { flex:1; border:1px solid var(--turf); background:#fff; color:var(--turf); font:inherit; font-size:.85rem; padding:8px; border-radius:8px; cursor:pointer; }
  .alloc .how button.on { background:var(--turf); color:#fff; font-weight:700; }
  .tk input.sel { width:20px; height:20px; accent-color:var(--turf); flex:0 0 auto; } .tk.off { opacity:.45; }
  .empty { color:var(--soft); font-size:.9rem; padding:18px 0; }
  .note { font-size:.74rem; color:var(--soft); line-height:1.7; margin:10px 0; }
  .clear { display:block; margin:10px auto; border:none; background:none; color:var(--turf); font:inherit; text-decoration:underline; cursor:pointer; }
  details.how { font-size:.8rem; color:var(--soft); margin:8px 0; } details.how summary { cursor:pointer; color:var(--turf); }
</style>
</head>
<body>
<header><div class="in">
  <div><h1>AI相手選び</h1><p id="hdate"></p></div>
  <div class="badge" id="hbadge"></div>
</div></header>
<main>
  <nav class="venues" id="venues"></nav>
  <nav class="races" id="races"></nav>
  <div class="rinfo" id="rinfo"></div>
  <div class="modes" id="modes">
    <button type="button" data-m="head">頭を選ぶ</button><button type="button" data-m="box">3車BOX</button><button type="button" data-m="aru">あるなし</button><button type="button" data-m="auto">おまかせ</button>
  </div>
  <div id="body"><p class="empty">読み込み中…</p></div>
  <details class="how"><summary>数字の見方</summary>
    <p>確率はトップページの予想と同じ3連単の出目確率です(オッズがあるときはAIとオッズ・ラインを合わせたもの、まだ無いときはAIだけ)。
    <b>AI的中見込み</b>＝選んだ目の確率の合計(過去5万レースで、見込みと実際の的中はほぼ同じ)。
    <b>平均的な合成</b>＝的中見込みの目に普通つく合成オッズ(競輪の払戻率は約75%なので 0.75÷的中見込み)。今の合成がこれより10%以上高ければ緑「妙味あり」、10%以上低ければ赤「辛い」。
    <b>得になる合成(必要合成オッズ)</b>＝1÷的中見込み。今の合成がこれを超えれば、AIの見立てでは払戻率を差し引いても得。
    オッズは5分おきの更新時点のもので、締切までに変わります。</p></details>
</main>
<div class="bar"><div class="in">
  <a id="back" href="index.html">新聞へ戻る</a>
  <button type="button" class="main" id="openList">買い目の一覧</button>
</div></div>
<div class="sheet-bg" id="sheetBg"></div>
<div class="sheet" id="sheet"></div>
<script>
(function(){
  var COL = __COLORS__;
  var D = null, R = null, mode = 'head', st = {};
  var LK = 'aite-list';
  var list = {};   // {date, races:{k:[ "1-2-3", ...]}}
  function cc(c){ var x = COL[String(c)] || ['#888','#fff']; return 'background:' + x[0] + ';color:' + x[1]; }
  function car(c, s){ return '<span class="car' + (s?' s':'') + '" style="' + cc(c) + '">' + c + '</span>'; }
  function pct(p, d){ return (p*100).toFixed(d==null?1:d) + '%'; }
  function esc(s){ return String(s).replace(/[&<>"]/g, function(m){ return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[m]; }); }
  function loadList(){ try { var x = JSON.parse(localStorage.getItem(LK) || 'null'); if (x && x.date == D.date) list = x; else list = {date:D.date, races:{}}; }
                        catch(e){ list = {date:D.date, races:{}}; } }
  function saveList(){ try { localStorage.setItem(LK, JSON.stringify(list)); } catch(e){} }
  function idx(){ // 確率とオッズの表
    var p = {}, o = {}, p1 = {}, p12 = {}, top3 = {};
    R.j.forEach(function(t){ var k = t[0]+'-'+t[1]+'-'+t[2], q = t[3]/1e5; p[k] = q; o[k] = t[4];
      p1[t[0]] = (p1[t[0]]||0) + q; p12[t[0]+'-'+t[1]] = (p12[t[0]+'-'+t[1]]||0) + q;
      [t[0],t[1],t[2]].forEach(function(c){ top3[c] = (top3[c]||0) + q; }); });
    R.P = p; R.O = o; R.p1 = p1; R.p12 = p12; R.top3 = top3;
    R.cars_ = R.cars.map(function(x){ return x[0]; }); R.name = {}; R.rank = {};
    R.cars.forEach(function(x){ R.name[x[0]] = x[1]; R.rank[x[0]] = x[2]; });
  }
  function stats(tks){
    var p = 0, inv = 0, ev = 0, n = 0, no = 0;
    tks.forEach(function(k){ p += R.P[k] || 0; n++; var o = R.O[k]; if (o > 0) { inv += 1/o; ev += (R.P[k]||0) * o; } else no++; });
    return {n:n, p:p, comp: inv ? 1/inv : 0, roi: (n && !no) ? ev/n : 0, no:no};
  }
  function prevHtml(tks, label){
    var s = stats(tks);
    if (!s.n) return '<div class="prev"><div class="l"><span>' + label + '</span><b>0点</b></div></div>';
    var need = s.p ? 1/s.p : 0, avg = need * 0.75;   // 競輪の払戻率は約75% → 普通の合成オッズは 必要×0.75 くらい
    var r = (s.comp && avg) ? s.comp / avg : 0, cls = '', vt = '';
    if (r) {
      var d = Math.round((r - 1) * 100);
      if (r >= 1.3) { cls = 'good'; vt = '平均より' + d + '%甘い(妙味大)'; }
      else if (r >= 1.1) { cls = 'good'; vt = '平均より' + d + '%甘い(妙味あり)'; }
      else if (r > 0.9) { vt = '平均並み'; }
      else { cls = 'bad'; vt = '平均より' + (-d) + '%辛い'; }
    }
    return '<div class="prev"><div class="l"><span>' + label + '</span><b>' + s.n + '点</b></div>'
      + '<div class="l big"><span>AI的中見込み</span><b>' + pct(s.p) + '</b></div>'
      + '<div class="l"><span>今の合成オッズ</span><b class="' + cls + '">' + (s.comp ? s.comp.toFixed(1) + '倍' : 'オッズ待ち') + '</b></div>'
      + '<div class="l"><span>平均的な合成(的中見込みから)</span><b>' + avg.toFixed(1) + '倍</b></div>'
      + (vt ? '<div class="l vt ' + cls + '"><span>オッズの妙味</span><b>' + vt + '</b></div>' : '')
      + '<div class="l sm"><span>得になる合成(必要合成オッズ)</span><span>' + need.toFixed(1) + '倍</span></div>'
      + '</div>';
  }
  function row(c, p, sub, btn, on, dim, cls){
    return '<div class="row' + (dim?' dim':'') + '">' + car(c) + '<div class="nm">' + esc(R.name[c]) + '<small>' + esc(R.rank[c]) + '</small></div>'
      + '<div class="pc">' + pct(p) + (sub ? '<small>' + sub + '</small>' : '') + '</div>'
      + '<button type="button" class="' + (cls||'') + (on?' on':'') + '" data-c="' + c + '">' + btn + '</button></div>';
  }
  // ---- 頭を選ぶ
  function headTickets(){ var t = [];
    if (st.h == null) return t;
    st.s.forEach(function(b){ st.t.forEach(function(c){ if (b!=c && b!=st.h && c!=st.h) t.push(st.h+'-'+b+'-'+c); }); });
    return t; }
  function drawHead(){
    var h = st.h, html = '<p class="desc">頭を1車、2着と3着を好きなだけ選ぶ。頭を変えて追加すれば、いくつもの頭の買い目を一覧に持てます。</p>';
    html += '<div class="crumb">1着 ' + (h!=null ? car(h,1) + ' <a data-act="h0">変更</a>' : '未選択') + '｜2着 ' + (st.s.length ? st.s.map(function(c){ return car(c,1); }).join('') : '未選択')
          + '｜3着 ' + (st.t.length ? st.t.map(function(c){ return car(c,1); }).join('') : '未選択') + '</div>';
    if (h == null) {
      html += '<h3>頭を選ぶ</h3><p class="sub">1着になると思う車を1車(1着率の高い順)</p>';
      R.cars_.slice().sort(function(a,b){ return R.p1[b]-R.p1[a]; }).forEach(function(c){ html += row(c, R.p1[c]||0, '', '頭にする', false); });
    } else {
      html += '<h3>2着を選ぶ</h3><p class="sub">' + h + 'が1着のときの2着率(高い順)。何車でも</p>';
      R.cars_.filter(function(c){ return c!=h; }).sort(function(a,b){ return (R.p12[h+'-'+b]||0)-(R.p12[h+'-'+a]||0); }).forEach(function(c){
        var r2 = (R.p12[h+'-'+c]||0) / (R.p1[h]||1);
        html += row(c, r2, h + '-' + c + 'で決まる率 ' + pct(R.p12[h+'-'+c]||0), st.s.indexOf(c)>=0 ? '2着から外す' : '2着にする', st.s.indexOf(c)>=0, false, 'k2'); });
      if (st.s.length) {
        html += '<h3>3着を選ぶ</h3><p class="sub">' + h + '→' + st.s.join('・') + ' のときの3着率(高い順)。何車でも</p>';
        var base = 0; st.s.forEach(function(b){ base += R.p12[h+'-'+b] || 0; });
        R.cars_.filter(function(c){ return c!=h; }).map(function(c){ var s = 0; st.s.forEach(function(b){ if (b!=c) s += R.P[h+'-'+b+'-'+c] || 0; }); return [c, base ? s/base : 0]; })
          .sort(function(a,b){ return b[1]-a[1]; }).forEach(function(x){
            html += row(x[0], x[1], st.s.length == 1 && st.s[0] != x[0] ? h + '-' + st.s[0] + '-' + x[0] + 'が当たる率 ' + pct(R.P[h+'-'+st.s[0]+'-'+x[0]]||0) : '', st.t.indexOf(x[0])>=0 ? '3着から外す' : '3着にする', st.t.indexOf(x[0])>=0, st.s.length==1 && st.s[0]==x[0], 'k3'); });
      }
    }
    var tk = headTickets();
    html += prevHtml(tk, h!=null ? h + '頭の買い目' : '買い目') + '<button type="button" class="add" id="add"' + (tk.length?'':' disabled') + '>一覧に追加</button>';
    return [html, tk];
  }
  // ---- 3車BOX
  function boxTickets(){ var t = [], c = st.b;
    c.forEach(function(a){ c.forEach(function(b){ c.forEach(function(d){ if (a!=b && b!=d && a!=d) t.push(a+'-'+b+'-'+d); }); }); }); return t; }
  function drawBox(){
    var html = '<p class="desc">3着以内に来ると思う車を3車以上選ぶと、その車の3連単ボックス(3車で6点・4車で24点)になります。</p>';
    html += '<h3>車を選ぶ</h3><p class="sub">3着以内に来る率の高い順</p>';
    R.cars_.slice().sort(function(a,b){ return R.top3[b]-R.top3[a]; }).forEach(function(c){
      html += row(c, R.top3[c]||0, '3着内', st.b.indexOf(c)>=0 ? '外す' : '入れる', st.b.indexOf(c)>=0, false, 'kb'); });
    var tk = boxTickets();
    html += prevHtml(tk, st.b.length + '車BOX') + '<button type="button" class="add" id="add"' + (tk.length?'':' disabled') + '>一覧に追加</button>';
    return [html, tk];
  }
  // ---- あるなし
  function aruTickets(){ var t = [];
    if (st.a == null) return t;
    R.j.forEach(function(x){ var s = [x[0],x[1],x[2]]; if (s.indexOf(st.a)>=0 && (st.n==null || s.indexOf(st.n)<0)) t.push(s.join('-')); }); return t; }
  function drawAru(){
    var html = '<p class="desc">3着以内に「来る」と思う車を1車、「来ない」と思う車を1車選ぶだけ。その車が1〜3着のどこかに入り、もう1車が外れる3連単を全部買います。頭が決めにくい・荒れそうなレース向き。</p>';
    html += '<h3>あるを選ぶ</h3><p class="sub">3着以内に来る率の高い順</p>';
    R.cars_.slice().sort(function(a,b){ return R.top3[b]-R.top3[a]; }).forEach(function(c){
      html += row(c, R.top3[c]||0, '3着内', st.a==c ? 'あるから外す' : 'あるにする', st.a==c, st.n==c, 'ka'); });
    if (st.a != null) {
      html += '<h3>なしを選ぶ</h3><p class="sub">' + st.a + 'が3着以内のとき、各車が3着以内に来る率(低いほど消しやすい)。選ばなくてもよい</p>';
      var pa = R.top3[st.a] || 1;
      R.cars_.filter(function(c){ return c!=st.a; }).map(function(c){ var s = 0;
        R.j.forEach(function(x){ var y = [x[0],x[1],x[2]]; if (y.indexOf(st.a)>=0 && y.indexOf(c)>=0) s += x[3]/1e5; }); return [c, s/pa]; })
        .sort(function(a,b){ return a[1]-b[1]; }).forEach(function(x){
          html += row(x[0], x[1], '3着内', st.n==x[0] ? 'なしから外す' : 'なしにする', st.n==x[0], false, 'kn off'); });
    }
    var tk = aruTickets();
    html += prevHtml(tk, 'あるなし') + '<button type="button" class="add" id="add"' + (tk.length?'':' disabled') + '>一覧に追加</button>';
    return [html, tk];
  }
  // ---- おまかせ: 頭だけ選ぶと、その頭の3連単を当たる率の高い順に自動で入れる(12/1〜)
  // 12/1夜: 合成の目安は選んだ頭ぜんぶを合わせた合成で守る(前は頭ごとに2倍 → 頭を3人選ぶと全体で1.4倍まで下がっていた)。
  // 選んだ頭の3連単をまとめて当たる率の高い順に入れ、入れると目安を切る目は飛ばす。最大20点。
  // 過去約5万レース(穴の3人を頭): 全体で合成3倍・最大20点 → 平均7〜8点・的中25%・回収74%(頭ごとに2倍だと40点・合成1.4倍・的中54%・回収72%)
  var CAPS = [2, 2.5, 3, 4, 5], MAXN = 20, COV = 0.78, ARE = 3;
  // 12/5: 重賞のおすすめ。全車を頭にして、当たる率の高い順に合成の目安まで(荒れ目の先入れはしない)。
  // 過去の重賞(G3以上・2025年2715R/2026年2421R、確定オッズ)で確認:
  //   的中重視 合成2倍・最大20点 → 平均14点・的中38.6%/38.5%・回収73%/74%
  //   バランス 合成2.5倍・最大10点 → 平均8点・的中29.3%/30.0%・回収79%/81%
  //   (今までのおまかせ=穴の3人を頭・合成3倍 → 的中26%/27%・回収75%/78%)
  var PRESETS = {hit: {cap: 2, n: 20, nm: '的中重視', d: '平均14点・的中約38%・回収約74%'}, bal: {cap: 2.5, n: 10, nm: 'バランス', d: '平均8点・的中約30%・回収約80%'}};
  var PRE = null;
  var CAP = 3; try { var _c = +localStorage.getItem('aite-cap'); if (CAPS.indexOf(_c) >= 0) CAP = _c; } catch(e){}
  function numCmp(a, b){ var x = a.split('-').map(Number), y = b.split('-').map(Number);
    for (var i = 0; i < x.length; i++) if (x[i] != y[i]) return x[i] - y[i]; return 0; }
  function candFor(h){
    var cand = [];
    R.cars_.forEach(function(b){ R.cars_.forEach(function(c){ if (b == h || c == h || b == c) return;
      var k = h+'-'+b+'-'+c; if ((R.P[k]||0) > 0) cand.push(k); }); });
    return cand;
  }
  function autoAll(heads){
    var cand = [];
    heads.forEach(function(h){ cand = cand.concat(candFor(h)); });
    cand.sort(function(a,b){ return (R.P[b]||0)-(R.P[a]||0); });
    var tk = [], inv = 0, are = [], cov = {};
    var fits = function(o){ return !(o > 0) || 1/(inv + 1/o) >= CAP; };
    // 本命(1着率1位)を頭に選んでいたら、2・3着が荒れたときの目(20倍以上で当たる率の高い3点)を先に入れる(目安を切らない分だけ)
    var top = R.cars_.slice().sort(function(a,b){ return (R.p1[b]||0)-(R.p1[a]||0); })[0];
    if (!PRE && heads.indexOf(top) >= 0) cand.forEach(function(k){ var o = R.O[k];
      if (are.length < ARE && k.split('-')[0] == top && o >= 20 && fits(o)) { are.push(k); tk.push(k); inv += 1/o; } });
    var mx = PRE ? PRESETS[PRE].n : MAXN;
    for (var i = 0; i < cand.length && tk.length < mx; i++) {
      var k = cand[i], o = R.O[k], h = k.split('-')[0];
      if (tk.indexOf(k) >= 0) continue;
      if (o > 0) { if (!fits(o)) continue; inv += 1/o; }
      else if ((cov[h]||0) >= COV) continue;   // オッズ待ち: 頭ごとに、その頭が来たときの的中見込み78%まで
      tk.push(k); cov[h] = (cov[h]||0) + (R.P[k]||0)/(R.p1[h]||1e-9);
    }
    return {tk:tk, are:are};
  }
  function autoFor(h, A){
    var ph = R.p1[h] || 1e-9;
    var tk = A.tk.filter(function(k){ return k.split('-')[0] == h; }), are = A.are.filter(function(k){ return k.split('-')[0] == h; });
    var s2 = {}, s3 = {};
    tk.forEach(function(k){ var c = k.split('-'); s2[c[1]] = (s2[c[1]]||0) + (R.P[k]||0)/ph; s3[c[2]] = (s3[c[2]]||0) + (R.P[k]||0)/ph; });
    var srt = function(m){ return Object.keys(m).map(function(x){ return [+x, m[x]]; }).sort(function(a,b){ return b[1]-a[1]; }); };
    var sec = srt(s2), thd = srt(s3);
    // 穴: この頭の3連単のうち、本線に入っていない20倍以上の目で、確率のわりにオッズが甘い(平均より10%以上)ものを最大8点
    var ana = [];
    R.cars_.forEach(function(b){ R.cars_.forEach(function(c){ var k = h+'-'+b+'-'+c;
      if (b == h || c == h || b == c || tk.indexOf(k) >= 0) return;
      var o = R.O[k], p = R.P[k] || 0; if (!(o >= 20) || p <= 0) return;
      var v = p * o / 0.75; if (v >= 1.1) ana.push([k, v]); }); });
    ana.sort(function(a,b){ return b[1]-a[1]; });
    return {sec:sec, thd:thd, tk:tk, are:are, ana:ana.slice(0, 8)};
  }
  function drawAuto(){
    var html = '<p class="desc">頭(1着)だけ選んでください。選んだ頭の3連単をまとめて当たる率の高い順に、全体の合成オッズが目安を切らないところまで(最大20点)自動で入れます。頭は何車選んでもOK。</p>';
    if (/^G/.test(R.gr || '')) {
      html += '<div class="gpre"><b>重賞(' + esc(R.gr) + ')のおすすめ</b><small>全車を頭にして、当たる率の高い順に自動で入れます(過去の重賞 約5,100レースで確認)</small><div class="gbtn">'
        + Object.keys(PRESETS).map(function(k){ var p = PRESETS[k]; return '<button type="button" class="gp' + (PRE == k ? ' on' : '') + '" data-pre="' + k + '">' + p.nm + '<small>合成' + p.cap + '倍・最大' + p.n + '点<br>' + p.d + '</small></button>'; }).join('')
        + '</div>' + (PRE ? '<a class="gclr" data-act="pre0">おすすめをやめて自分で頭を選ぶ</a>' : '') + '</div>';
    }
    html += '<div class="capsel">合成の目安 ' + CAPS.map(function(c){ return '<button type="button" class="cap' + (c == CAP ? ' on' : '') + '" data-cap="' + c + '">' + c + '倍以上</button>'; }).join('') + '</div>';
    html += '<h3>頭を選ぶ</h3><p class="sub">1着率の高い順</p>';
    R.cars_.slice().sort(function(a,b){ return R.p1[b]-R.p1[a]; }).forEach(function(c){ var on = st.ah.indexOf(c) >= 0;
      html += row(c, R.p1[c]||0, '1着率', on ? '頭から外す' : '頭にする', on, false, 'kah'); });
    var tk = [], A = autoAll(st.ah);
    st.ah.forEach(function(h){
      var x = autoFor(h, A); tk = tk.concat(x.tk);
      html += '<h3>' + car(h,1) + ' が頭のとき(自動)</h3>';
      var cv = 0; x.tk.forEach(function(k){ cv += (R.P[k]||0); });
      html += '<p class="sub">' + x.tk.length + '点・この頭が1着なら当たる見込み ' + Math.round(cv/(R.p1[h]||1e-9)*100) + '%' + (x.are.length ? '(うち荒れ目' + x.are.length + '点: 2・3着が荒れたとき用)' : '') + '</p>';
      html += '<p class="sub">2着に入れた車: ' + x.sec.map(function(z){ return car(z[0],1); }).join(' ') + '　3着に入れた車: ' + x.thd.map(function(z){ return car(z[0],1); }).join(' ') + '</p>';
      html += '<div class="prev">' + x.tk.slice().sort(numCmp).map(function(k){ var c = k.split('-');
        return '<div class="tk' + (x.are.indexOf(k) >= 0 ? ' are' : '') + '"><div class="cs">' + car(c[0],1) + '<em>-</em>' + car(c[1],1) + '<em>-</em>' + car(c[2],1) + '</div><div class="p">' + (x.are.indexOf(k) >= 0 ? '<b class="aretag">荒れ目</b> ' : '') + 'この目が当たる率 ' + pct(R.P[k]||0)
          + '<small>' + (R.O[k] ? R.O[k].toFixed(1) + '倍' : 'オッズ待ち') + '</small></div></div>'; }).join('') + '</div>';
      html += '<p class="sub"><b>穴</b>(本線以外で20倍以上・確率のわりにオッズが甘い目。一覧に入れると合成は目安を下回ります)</p>';
      if (x.ana.length) {
        if (st.ana) tk = tk.concat(x.ana.map(function(z){ return z[0]; }));
        html += '<div class="prev ana">' + x.ana.map(function(z){ var k = z[0], c = k.split('-');
          return '<div class="tk"><div class="cs">' + car(c[0],1) + '<em>-</em>' + car(c[1],1) + '<em>-</em>' + car(c[2],1) + '</div><div class="p">当たる率 ' + pct(R.P[k]||0)
            + '<small>' + R.O[k].toFixed(1) + '倍・平均より' + Math.round((z[1]-1)*100) + '%甘い</small></div></div>'; }).join('') + '</div>';
      } else html += '<p class="sub">' + (R.mode == 'odds' ? 'この頭では見つかりません' : 'オッズが出たら出ます') + '</p>';
    });
    if (st.ah.length) html += '<button type="button" class="clear" id="anaTog">' + (st.ana ? '穴を一覧に入れない' : '穴も一覧に入れる') + '</button>';
    if (!st.ah.length) html += '<p class="empty">頭を選ぶと、買い目が自動で出ます</p>';
    html += '<p class="note">2着率・3着率は「頭が1着だったときだけ」の率です。3連単1点が当たる率は、1着率×2着率×3着率なので、ずっと小さくなります(各目の右に出している%)。'
      + '合成3倍で買うと、的中はだいたい4回に1回(過去約5万レースで穴の3人を頭にして25%・回収74%)。合成を上げるほど点数と的中は減ります。回収率は100%を超えません。穴は当たる率が低い(多くは1%前後)ので、外れが続くのが普通です。</p>';
    html += prevHtml(tk, 'おまかせ') + '<button type="button" class="add" id="add"' + (tk.length?'':' disabled') + '>一覧に追加</button>';
    return [html, tk];
  }
  function draw(){
    document.querySelectorAll('#modes button').forEach(function(b){ b.classList.toggle('on', b.dataset.m == mode); });
    var r = mode == 'head' ? drawHead() : (mode == 'box' ? drawBox() : (mode == 'aru' ? drawAru() : drawAuto()));
    var body = document.getElementById('body'); body.innerHTML = r[0];
    body.querySelectorAll('.row button').forEach(function(b){ b.addEventListener('click', function(){ click(b); }); });
    var at = body.querySelector('#anaTog'); if (at) at.addEventListener('click', function(){ st.ana = !st.ana; draw(); });
    body.querySelectorAll('.capsel .cap').forEach(function(b){ b.addEventListener('click', function(){
      CAP = +b.dataset.cap; PRE = null; try { localStorage.setItem('aite-cap', CAP); } catch(e){} draw(); }); });
    body.querySelectorAll('.gpre .gp').forEach(function(b){ b.addEventListener('click', function(){
      PRE = b.dataset.pre; CAP = PRESETS[PRE].cap; st.ah = R.cars_.slice(); st.ana = false; draw(); }); });
    var p0 = body.querySelector('[data-act="pre0"]'); if (p0) p0.addEventListener('click', function(){ PRE = null; st.ah = []; draw(); });
    var h0 = body.querySelector('[data-act="h0"]'); if (h0) h0.addEventListener('click', function(){ st.h = null; st.s = []; st.t = []; draw(); });
    var add = document.getElementById('add');
    if (add) add.addEventListener('click', function(){
      var L = list.races[R.k] || []; r[1].forEach(function(k){ if (L.indexOf(k) < 0) L.push(k); }); list.races[R.k] = L; saveList();
      reset(); PRE = null; draw(); updBar(); openSheet(); });
    updBar();
  }
  function tog(a, c){ var i = a.indexOf(c); if (i>=0) a.splice(i,1); else a.push(c); }
  function click(b){
    var c = +b.dataset.c;
    if (mode == 'head') {
      if (st.h == null) { st.h = c; st.s = []; st.t = []; }
      else if (b.classList.contains('k2')) { tog(st.s, c); st.t = st.t.filter(function(x){ return st.s.length > 1 || st.s.indexOf(x) < 0; }); }
      else if (b.classList.contains('k3')) tog(st.t, c);
    } else if (mode == 'box') tog(st.b, c);
    else if (mode == 'auto') { PRE = null; tog(st.ah, c); }
    else if (b.classList.contains('ka')) { st.a = st.a == c ? null : c; if (st.n == st.a) st.n = null; }
    else st.n = st.n == c ? null : c;
    draw();
  }
  function reset(){ st = {h:null, s:[], t:[], b:[], a:null, n:null, ah:[], a2:null, a3:null, ana:false}; }
  function updBar(){ var L = list.races[R.k] || [];
    document.getElementById('openList').textContent = '買い目の一覧' + (L.length ? '(' + L.length + '点)' : ''); }
  var BK = 'aite-budget';
  function getB(){ try { return +(localStorage.getItem(BK) || 1000); } catch(e){ return 1000; } }
  function setB(v){ try { localStorage.setItem(BK, String(v)); } catch(e){} }
  function allocate(tks, budget, how){
    // how='inv': 払戻を均等(金額∝1/オッズ・12/1から初期値)、'high': √オッズ比例、'max': オッズ比例、'flat': 均等。100円単位・1点100円以上
    var n = tks.length, out = {};
    if (!n || budget < n * 100) return null;
    var w = tks.map(function(k){ var o = R.O[k] || 1; return how == 'flat' ? 1 : (how == 'max' ? o : (how == 'inv' ? 1/o : Math.sqrt(o))); }), sw = w.reduce(function(a,b){ return a+b; }, 0);
    var raw = w.map(function(x){ return budget * x / sw; }), st = raw.map(function(x){ return Math.max(100, Math.floor(x/100)*100); });
    var left = budget - st.reduce(function(a,b){ return a+b; }, 0);
    while (left < 0) { var i = st.indexOf(Math.max.apply(null, st)); if (st[i] <= 100) break; st[i] -= 100; left += 100; }
    var ord = raw.map(function(x, i){ return [x - st[i], w[i], i]; }).sort(function(a,b){ return b[0]-a[0] || b[1]-a[1]; });
    for (var j = 0; left >= 100; j = (j + 1) % n) { st[ord[j][2]] += 100; left -= 100; }
    tks.forEach(function(k, i){ out[k] = st[i]; });
    return out;
  }
  function openSheet(){
    var L = (list.races[R.k] || []).slice().sort(numCmp);   // 12/5: 車番の昇順(1-2-3 → 1-2-4 …)
    list.off = list.off || {}; var off = list.off[R.k] || [];
    var html = '<div class="hd"><h2>買い目の一覧</h2><span>' + esc(R.v) + ' ' + R.no + 'R</span><button type="button" id="close" aria-label="閉じる">×</button></div>';
    if (!L.length) html += '<p class="empty">まだ買い目がありません。頭・BOX・あるなし・おまかせで選んで「一覧に追加」を押してください。</p>';
    var on = L.filter(function(k){ return off.indexOf(k) < 0; });
    var B = getB(), how = list.how || 'inv', A = on.length ? allocate(on, B, how) : null;
    if (L.length) {
      html += '<div class="alloc"><label>資金 <input id="budget" type="number" inputmode="numeric" min="100" step="100" value="' + B + '"> 円</label>'
        + '<div class="how"><button type="button" data-how="inv" class="' + (how=='inv'?'on':'') + '">払戻を均等</button><button type="button" data-how="high" class="' + (how=='high'?'on':'') + '">高めに多く</button><button type="button" data-how="max" class="' + (how=='max'?'on':'') + '">もっと高めに</button><button type="button" data-how="flat" class="' + (how=='flat'?'on':'') + '">均等</button></div>'
        + '<p class="sub">チェックした目に配分します。「払戻を均等」はどの目が当たっても払戻がだいたい同じになるよう安い目に多く(おすすめ。過去約5万レースで回収74〜75%といちばん安定)。「高めに多く」はオッズが高い目ほど多く(金額は√オッズに比例)、「もっと高めに」はさらに高い目に寄せます(金額はオッズに比例)。100円単位・1点100円以上。</p></div>';
      if (on.length && !A) html += '<p class="empty" style="color:var(--bad)">資金が足りません(' + on.length + '点なら最低' + (on.length*100).toLocaleString() + '円)</p>';
    }
    L.forEach(function(k){ var c = k.split('-'), sel = off.indexOf(k) < 0, y = A && A[k], o = R.O[k];
      html += '<div class="tk' + (sel ? '' : ' off') + '"><input type="checkbox" class="sel" data-k="' + k + '"' + (sel ? ' checked' : '') + '>'
        + '<div class="cs">' + car(c[0],1) + '<em>-</em>' + car(c[1],1) + '<em>-</em>' + car(c[2],1) + '</div>'
        + '<div class="p">' + (y ? y.toLocaleString() + '円' : pct(R.P[k]||0)) + '<small>' + (o ? o.toFixed(1) + '倍' : 'オッズ待ち')
        + (y && o ? '・当たれば' + Math.floor(y * o).toLocaleString() + '円' : (y ? '' : '')) + '</small></div>'
        + '<button type="button" class="rm" data-k="' + k + '">外す</button></div>'; });
    if (A) {
      var tot = 0, mn = 1e18, mx = 0, gami = 0;
      on.forEach(function(k){ tot += A[k]; var r = R.O[k] ? A[k] * R.O[k] : 0; if (r) { mn = Math.min(mn, r); mx = Math.max(mx, r); } });
      on.forEach(function(k){ if (R.O[k] && A[k] * R.O[k] < tot) gami++; });
      html += '<div class="prev"><div class="l"><span>合計</span><b>' + on.length + '点・' + tot.toLocaleString() + '円</b></div>'
        + (mx ? '<div class="l"><span>当たったときの払戻</span><b>' + Math.floor(mn).toLocaleString() + '〜' + Math.floor(mx).toLocaleString() + '円</b></div>' : '')
        + '<div class="l"><span>当たっても元が取れない目(トリガミ)</span><b class="' + (gami ? 'bad' : 'good') + '">' + gami + '点</b></div>'
        + '<div class="l big"><span>AI的中見込み</span><b>' + pct(on.reduce(function(a,k){ return a + (R.P[k]||0); }, 0)) + '</b></div></div>';
      html += '<p class="note">資金を増やすほど配分の差がはっきり出ます(1点100円以上のため)。「高めに多く」「もっと高めに」は安い目が当たるとトリガミになりやすいので、上の点数を見て調整してください。オッズは5分おきの更新時点のものです。</p>';
    }
    if (L.length) html += '<button type="button" class="clear" id="clr">このレースの一覧を全部消す</button>';
    var others = Object.keys(list.races).filter(function(k){ return k != R.k && list.races[k].length; });
    if (others.length) html += '<p class="note">ほかのレースの一覧: ' + others.map(function(k){ var x = D.races.filter(function(r){ return r.k==k; })[0];
      return x ? '<a href="?k=' + k + '">' + esc(x.v) + x.no + 'R(' + list.races[k].length + '点)</a>' : ''; }).join(' ') + '</p>';
    html += '<button type="button" class="add" id="close2">閉じて選ぶに戻る</button>';
    var sh = document.getElementById('sheet'), y0 = sh.scrollTop; sh.innerHTML = html; sh.classList.add('open'); document.getElementById('sheetBg').classList.add('open'); sh.scrollTop = y0;
    sh.querySelectorAll('.tk .rm').forEach(function(b){ b.addEventListener('click', function(){
      list.races[R.k] = (list.races[R.k]||[]).filter(function(x){ return x != b.dataset.k; }); saveList(); updBar(); openSheet(); }); });
    sh.querySelectorAll('.tk .sel').forEach(function(b){ b.addEventListener('change', function(){
      var o = list.off[R.k] || []; if (b.checked) o = o.filter(function(x){ return x != b.dataset.k; }); else o.push(b.dataset.k);
      list.off[R.k] = o; saveList(); openSheet(); }); });
    sh.querySelectorAll('.how button').forEach(function(b){ b.addEventListener('click', function(){ list.how = b.dataset.how; saveList(); openSheet(); }); });
    var bi = document.getElementById('budget'); if (bi) bi.addEventListener('change', function(){ var v = Math.max(100, Math.round((+bi.value || 0) / 100) * 100); setB(v); openSheet(); });
    var clr = document.getElementById('clr'); if (clr) clr.addEventListener('click', function(){ delete list.races[R.k]; if (list.off) delete list.off[R.k]; saveList(); updBar(); openSheet(); });
    ['close','close2'].forEach(function(id){ document.getElementById(id).addEventListener('click', closeSheet); });
  }
  function closeSheet(){ document.getElementById('sheet').classList.remove('open'); document.getElementById('sheetBg').classList.remove('open'); }
  document.getElementById('sheetBg').addEventListener('click', closeSheet);
  document.getElementById('openList').addEventListener('click', openSheet);
  document.querySelectorAll('#modes button').forEach(function(b){ b.addEventListener('click', function(){ mode = b.dataset.m; draw(); }); });
  function pick(k){
    R = D.races.filter(function(r){ return r.k == k; })[0] || D.races[0];
    if (!R) { document.getElementById('body').innerHTML = '<p class="empty">今日のレースがありません</p>'; return; }
    idx(); reset();
    PRE = null;
    if (/^G/.test(R.gr || '')) { PRE = 'bal'; CAP = PRESETS.bal.cap; st.ah = R.cars_.slice(); st.ana = false; }   // 重賞はおすすめ(バランス)で開く
    var vs = []; D.races.forEach(function(r){ if (vs.indexOf(r.v) < 0) vs.push(r.v); });
    document.getElementById('venues').innerHTML = vs.map(function(v){ var f = D.races.filter(function(r){ return r.v == v; });
      var now = new Date(), hm = ('0'+now.getHours()).slice(-2) + ':' + ('0'+now.getMinutes()).slice(-2);
      var nx = f.filter(function(r){ return r.dl > hm; })[0] || f[f.length-1];
      return '<button type="button" data-k="' + nx.k + '" class="' + (v == R.v ? 'on' : '') + '">' + esc(v) + '</button>'; }).join('');
    var now = new Date(), hm = ('0'+now.getHours()).slice(-2) + ':' + ('0'+now.getMinutes()).slice(-2);
    document.getElementById('races').innerHTML = D.races.filter(function(r){ return r.v == R.v; }).map(function(r){
      return '<button type="button" data-k="' + r.k + '" class="' + (r.k == R.k ? 'on' : '') + (r.dl && r.dl <= hm ? ' past' : '') + '">' + r.no + 'R</button>'; }).join('');
    document.querySelectorAll('#venues button, #races button').forEach(function(b){ b.addEventListener('click', function(){
      history.replaceState(null, '', '?k=' + b.dataset.k); pick(b.dataset.k); }); });
    var on = document.querySelector('#races button.on'); if (on) on.scrollIntoView({inline:'center', block:'nearest'});
    document.getElementById('hbadge').innerHTML = esc(R.v) + '<b>' + R.no + 'R</b>';
    document.getElementById('rinfo').innerHTML = '<span><b>' + esc(R.t) + '</b>　締切 ' + esc(R.dl) + '</span><span>' + (R.mode == 'odds' ? 'AI+オッズ' : 'AIだけ(オッズ待ち)') + '・更新 ' + D.updated + '</span>';
    document.getElementById('back').href = 'index.html?v=' + R.vi + '&r=' + R.no;
    closeSheet(); draw();
  }
  fetch('aite_data.json?t=' + Date.now()).then(function(r){ return r.json(); }).then(function(d){
    D = d; document.getElementById('hdate').textContent = d.date + '・競輪';
    loadList();
    var q = new URLSearchParams(location.search).get('k');
    if (!q) { var now = new Date(), hm = ('0'+now.getHours()).slice(-2) + ':' + ('0'+now.getMinutes()).slice(-2);
      var nx = d.races.filter(function(r){ return r.dl > hm; }).sort(function(a,b){ return a.dl < b.dl ? -1 : 1; })[0]; q = nx ? nx.k : null; }
    pick(q);
  }).catch(function(){ document.getElementById('body').innerHTML = '<p class="empty">読み込めませんでした。少し待ってから開き直してください。</p>'; });
})();
</script>
</body>
</html>
"""
