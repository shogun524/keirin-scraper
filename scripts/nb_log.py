"""
AIの買い目(3連単「1着は全員」の回収率重視・的中重視)の記録と成績(11/24)。

- log(all_race_data, today): 締切前のレースの買い目(合成オッズ・買い/見送り・買い目の一覧)を docs/_nb_log.json に上書き保存。
  締切を過ぎたら上書きしない(=締切前の最後の判定が残る)。
- tally(): 締切から5分以上たって結果がまだのレースの3連単の結果と払戻を netkeiba から取って採点。
- section_html(): 成績ページに出す「AIの買い目の成績(回収率)」の欄。
"""
import datetime
import json
import os
import time
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
DOCS = os.path.join(HERE, "..", "docs")
LOG = os.path.join(DOCS, "_nb_log.json")
JST = ZoneInfo("Asia/Tokyo")


def _load():
    try:
        with open(LOG, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save(d):
    with open(LOG, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, separators=(",", ":"))


def _board(today):
    try:
        with open(os.path.join(DOCS, "_race_board.json"), encoding="utf-8") as f:
            b = json.load(f)
    except (OSError, ValueError):
        return {}
    if b.get("date") != today.isoformat():
        return {}
    out = {}
    for r in b.get("races", []):
        u = str(r.get("url", ""))
        if u.startswith("nk:"):
            out[(r.get("slug"), int(r["race_no"]))] = (u.split(":")[1], r.get("close_at"))
    return out


def log(all_race_data, today):
    from report import new_bets
    d = _load()
    bd = _board(today)
    now = time.time()
    n = 0
    for rd in all_race_data:
        info, res = rd.get("race_info") or {}, rd.get("prediction")
        if not res:
            continue
        no = int(info["race_no"])
        rid, close_at = bd.get((info["venue"], no), (None, None))
        if close_at is None:
            hm = info.get("deadline") or ""
            try:
                h, m = map(int, hm.split(":"))
                close_at = datetime.datetime(today.year, today.month, today.day, h, m, tzinfo=JST).timestamp()
            except ValueError:
                continue
        if now >= close_at:
            continue
        bets = new_bets(info, res)
        if not bets or all(b["comp"] is None for b in bets):
            continue
        key = f"{today.isoformat()}_{info['venue']}_{no}"
        old = d.get(key) or {}
        try:   # 出走表の補正の色(赤▲/青▼)と表示の1着率も残す(11/30)
            import card_adj
            ca = {str(r["car"]): card_adj.tone(res, r["car"]) for r in res["rows"] if card_adj.tone(res, r["car"])}
            p1 = {str(r["car"]): round(float(r.get("adjusted") or 0), 1) for r in res["rows"]}
        except Exception:  # noqa: BLE001
            ca, p1 = {}, {}
        d[key] = dict(date=today.isoformat(), venue=info["venue"], race_no=no, rid=rid or old.get("rid"), close_at=close_at,
                      n_cars=len(res["rows"]), logged_at=int(now), ca=ca, p1=p1,
                      rules={b["key"]: dict(name=b["name"], buy=b["buy"], comp=round(b["comp"], 2) if b["comp"] else None,
                                            n=b["n"], verified=b["verified"], bt=b.get("bt", "3連単"),
                                            tickets=["-".join(map(str, t)) for t in b["tickets"]],
                                            **({"ev": b["tk_ev"]} if b.get("tk_ev") else {})) for b in bets})
        n += 1
    _save(d)
    print(f"[INFO] AIの買い目を記録しました({n}レース)")


def ensure(all_race_data, today):
    """1/1: 結果を取るための控え。締切を過ぎたあとに初めて更新が動いた日でも、全レースの結果がページに出るように、
    まだ記録していないレースを買い目なしで入れておく(朝一番の更新ではオッズがまだ出ず、買い目が作れないため記録されていなかった)"""
    d = _load(); bd = _board(today); n = 0
    for rd in all_race_data:
        info = rd.get("race_info") or {}
        try:
            no = int(info["race_no"])
        except (KeyError, ValueError, TypeError):
            continue
        key = f"{today.isoformat()}_{info.get('venue')}_{no}"
        if key in d: continue
        rid, close_at = bd.get((info.get("venue"), no), (None, None))
        if not rid: continue
        if close_at is None:
            try:
                h, m = map(int, (info.get("deadline") or "").split(":"))
                close_at = datetime.datetime(today.year, today.month, today.day, h, m, tzinfo=JST).timestamp()
            except ValueError:
                continue
        d[key] = dict(date=today.isoformat(), venue=info["venue"], race_no=no, rid=rid, close_at=close_at, n_cars=len((rd.get("prediction") or {}).get("rows") or []),
                      logged_at=int(time.time()), ca={}, p1={}, rules={}, stub=True)
        n += 1
    if n:
        _save(d); print(f"[INFO] 結果を取るための控えを{n}レース分入れました")


def tally(max_fetch=150):
    import nk_api
    d = _load()
    now = time.time()
    k = 0
    for key, e in sorted(d.items()):
        if e.get("res") or not e.get("rid") or now < (e.get("close_at") or 0) + 300:
            continue
        if now > (e.get("close_at") or 0) + 3 * 86400:   # 3日たっても取れないものはあきらめる
            e["res"] = {"none": True}
            continue
        if k >= max_fetch:
            break
        k += 1
        try:
            pay = nk_api.result(e["rid"])
        except Exception as ex:  # noqa: BLE001
            print(f"[WARN] 結果の取得に失敗 {key}: {ex}")
            continue
        if not pay or not pay.get("3連単"):
            continue
        combo, yen = pay["3連単"][0]
        e["res"] = {"combo": combo, "pay": int(yen),
                    "wide": {"-".join(map(str, sorted(int(x) for x in k.split("-")))): int(v) for k, v in (pay.get("ワイド") or [])}}
    _save(d)
    print(f"[INFO] AIの買い目の結果を{k}レース確認しました")


def _ret(e, r):
    """そのレースで1点100円ずつ買ったときの払戻"""
    ru = e["rules"][r]
    if ru.get("bt") == "ワイド":
        w = e["res"].get("wide") or {}
        return sum(w.get(t, 0) for t in ru["tickets"])
    return e["res"]["pay"] if e["res"]["combo"] in ru["tickets"] else 0


def _stats(rows):
    rows = [(e, r) for e, r in rows if e["rules"][r].get("bt") != "ワイド" or "wide" in e["res"]]
    R = len(rows)
    pts = sum(e["rules"][r]["n"] for e, r in rows)
    rets = [_ret(e, r) for e, r in rows]
    return R, pts, sum(1 for x in rets if x), sum(rets)


def section_html():
    d = _load()
    done = [e for e in d.values() if e.get("res") and e["res"].get("combo")]
    if not done:
        return ('<section><h2 class="section">AIの買い目の成績（回収率）</h2>'
                '<p>まだ結果の出たレースがありません。11/24から記録を始めました。</p></section>')

    def row(label, rows):
        R, pts, h, ret = _stats(rows)
        inv = pts * 100
        roi = f"{ret / inv:.0%}" if inv else "—"
        hr = f"{h / R:.0%}" if R else "—"
        return (f'<tr><td class="l">{label}</td><td>{R}</td><td>{pts}</td><td>{inv:,}円</td><td>{h}</td><td>{hr}</td>'
                f'<td>{ret:,}円</td><td><b>{roi}</b></td></tr>')
    head = ('<thead><tr><th class="l">買い方</th><th>レース</th><th>点数</th><th>投資(100円ずつ)</th><th>的中</th><th>的中率</th>'
            '<th>払戻</th><th>回収率</th></tr></thead>')
    trs = ""
    for rk, name, cond in (("ev", "期待値1以上(1着率1〜3位が頭・12/1夜から20倍未満、それまで10〜30倍)", "当たる率×オッズが1以上の目を1点ずつ"),
                           ("eva", "期待値1以上◎(A級・頭が1着率1〜2位・20倍未満)", "当たる率×オッズが1以上の目を1点ずつ"),
                           ("ev9", "期待値0.9〜1(同じ条件)", "当たる率×オッズが0.9〜1の目を1点ずつ"),
                           ("hk", "本命3・穴2(10倍未満を期待値順に3点・10〜30倍を2点)", "毎レース"), ("hon2", "本命2着(全員→1番人気→3着内率1〜3位)", "合成15倍以上"), ("gir", "ガールズ(人気1〜5位→AI1位→人気1〜4位)", "合成4倍以上"),
                           ("girt", "ガールズ的中重視(3着内率1〜3位→3着内率2〜4位→人気2〜4位)", "合成2倍以上"),
                           ("sw", "参考・S級ワイド(人気1〜3位−AI2〜3位)", "1点3倍以上の目・4倍以上"),
                           ("cw", "参考・チャレンジワイド(1番人気−3着内率2〜4位・日中/ナイター)", "1点3倍以上の目・4倍以上"),
                           ("c3", "参考・チャレンジ3連単(3着内率1〜3位→人気1〜4位→人気2〜3位)", "1点2倍以上の目・合成6倍以上"),
                           ("kai", "旧・回収率重視", "合成4倍以上"), ("teki", "旧・的中重視", "合成3倍以上")):
        if not any(rk in e["rules"] for e in done):
            continue
        buy = [(e, rk) for e in done if e["rules"].get(rk, {}).get("buy")]
        trs += row(f'<b>{name}</b>（{cond}で買い）' + ("" if rk in ("ev", "ev9", "hk", "eva") else "・7車立て"), [x for x in buy if x[0]["rules"][rk]["verified"]])
        if rk in ("ev", "ev9", "hk", "eva"):
            continue
        if rk in ("kai", "teki"):
            trs += row(f'{name}・それ以外(参考)', [x for x in buy if not x[0]["rules"][rk]["verified"]])
        allv = [(e, rk) for e in done if rk in e["rules"] and e["rules"][rk]["verified"] and e["rules"][rk]["comp"]]
        trs += row(f'<small>{name}・条件を無視して7車立てを全部買ったら</small>', allv)
    # 日別(7車立て・条件どおり)
    days = sorted({e["date"] for e in done}, reverse=True)[:14]
    dtr = ""
    for dd in days:
        cells = ""
        for rk in ("hk", "ev", "eva", "ev9", "hon2", "gir", "girt", "sw", "cw", "c3"):
            rows = [(e, rk) for e in done if e["date"] == dd and e["rules"].get(rk, {}).get("buy") and e["rules"][rk]["verified"]]
            R, pts, h, ret = _stats(rows)
            cells += f'<td>{R}R {h}的中 <b>{(ret / (pts * 100)):.0%}</b></td>' if pts else '<td>—</td>'
        dtr += f'<tr><td class="l">{dd}</td>{cells}</tr>'
    first = min(e["date"] for e in done)
    return (f'<section><h2 class="section">AIの買い目の成績（回収率）</h2>'
            f'<p style="font-size:13px;">3連単。本命2着＝全員→1番人気→3着内率1〜3位(10点・合成15倍以上で買い・7車立て一般戦)、'
            f'ガールズ＝人気1〜5位→AI1位→人気1〜4位(9点・合成4倍以上で買い・7車立て)。11/26から。'
            f'締切前の最後の判定で「買い」だったレースを、1点100円で買ったとして計算（{first}〜、結果確定 {len(done)}レース）。'
            f'過去の検証(2025/2026)は 本命2着 225〜261%・的中5〜6%、ガールズ 107〜121%・的中10〜11%(大きい配当を10万円で頭打ちにして103〜155%)。旧＝11/24〜25の買い方。'
            f'参考＝11/27から。1点2〜3倍未満の目を買わない条件で全券種を総当たりした中の上位で、偶然の可能性も高いため実績で確かめ中。</p>'
            f'<div class="table-scroll"><table class="ov">{head}<tbody>{trs}</tbody></table></div>'
            f'<h3 style="font-size:14px;margin:10px 0 4px;">日別（7車立て・条件どおり）</h3>'
            f'<div class="table-scroll"><table class="ov"><thead><tr><th class="l">日付</th><th>本命3・穴2</th><th>期待値1以上</th><th>期待値1以上◎</th><th>期待値0.9〜1</th><th>本命2着</th><th>ガールズ</th><th>ガールズ的中重視</th><th>S級ワイド</th><th>チャレンジワイド</th><th>チャレンジ3連単</th></tr></thead>'
            f'<tbody>{dtr}</tbody></table></div></section>')


def ca_section_html():
    """出走表の補正で赤▲(来やすい)/青▼(来にくい)になった選手の実際の成績(11/30から)"""
    d = _load()
    done = [e for e in d.values() if e.get("p1") and e.get("res") and e["res"].get("combo")]
    if not done:
        return ""
    st = {k: [0, 0, 0.0, 0] for k in ("up", "down", "")}
    days = {}
    for e in done:
        top = [int(x) for x in e["res"]["combo"].split("-")]
        for c, p in e["p1"].items():
            k = (e.get("ca") or {}).get(c, "")
            for t in (st[k], days.setdefault(e["date"], {k2: [0, 0, 0.0, 0] for k2 in st})[k]):
                t[0] += 1
                t[1] += int(c) == top[0]
                t[2] += p / 100
                t[3] += int(c) in top
    lab = {"up": '<b style="color:#C0392B">赤▲ 来やすい</b>', "down": '<b style="color:#1E5FA8">青▼ 来にくい</b>', "": "色なし"}
    def cell(t):
        n, w, e, t3 = t
        return (f"<td>{n}</td><td>{w}</td><td><b>{w / n:.1%}</b></td><td>{e / n:.1%}</td><td>{t3 / n:.0%}</td>" if n
                else "<td>0</td><td colspan=4>—</td>")
    trs = "".join(f'<tr><td class="l">{lab[k]}</td>{cell(st[k])}</tr>' for k in ("up", "down", ""))
    dtr = ""
    for dd in sorted(days, reverse=True)[:14]:
        cs = ""
        for k in ("up", "down"):
            n, w, e, _ = days[dd][k]
            cs += f"<td>{n}人 1着{w}（{w / n:.0%}・表示{e / n:.0%}）</td>" if n else "<td>—</td>"
        dtr += f'<tr><td class="l">{dd}</td>{cs}</tr>'
    races = len(done)
    return (f'<section><h2 class="section">1着率の色（赤▲・青▼）の成績</h2>'
            f'<p style="font-size:13px;">出走表の補正で赤▲(来やすい)・青▼(来にくい)になった選手が実際に何回1着に来たか（{min(e["date"] for e in done)}〜・{races}レース）。'
            f'「表示の1着率」より実際が高ければ赤は当たり、低ければ青は当たり。</p>'
            f'<div class="table-scroll"><table class="ov"><thead><tr><th class="l">色</th><th>人数</th><th>1着</th><th>実際の1着率</th><th>表示の1着率</th><th>3着内</th></tr></thead>'
            f'<tbody>{trs}</tbody></table></div>'
            f'<h3 style="font-size:14px;margin:10px 0 4px;">日別</h3>'
            f'<div class="table-scroll"><table class="ov"><thead><tr><th class="l">日付</th><th>赤▲</th><th>青▼</th></tr></thead><tbody>{dtr}</tbody></table></div></section>')
