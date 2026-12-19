# -*- coding: utf-8 -*-
"""
締切が近づいているレースを検出し、ntfy.sh経由でスマホにプッシュ通知を送るスクリプト。

仕組み：
- run_daily.py が書き出した docs/_deadlines.json（今日のレース一覧・締切時刻）を読む
  （毎回スクレイピングし直すと負荷が大きいため、軽量なキャッシュファイルだけを見る）
- 現在時刻（JST）から見て、締切が「あと8〜13分」のレースを探す
- 該当レースがあれば ntfy.sh にHTTP POSTして通知を送る
- 同じレースに何度も通知しないよう、送信済みレースIDを docs/_notified.json に記録する

事前準備：
- スマホに ntfy アプリ（iOS/Android、無料）をインストール
- .github/workflows/notify.yml の NTFY_TOPIC を、他人に推測されにくいランダムな文字列に変更する
  （例: "keirin-alert-8f3ac2b1"）
- ntfyアプリで、同じトピック名を「購読（Subscribe to topic）」する
"""

import os
import json
import datetime
import urllib.request
from zoneinfo import ZoneInfo

JST = ZoneInfo("Asia/Tokyo")
DOCS_DIR = os.path.join(os.path.dirname(__file__), "..", "docs")
DEADLINES_PATH = os.path.join(DOCS_DIR, "_deadlines.json")
NOTIFIED_PATH = os.path.join(DOCS_DIR, "_notified.json")

# 締切のこの分数前から通知対象にする（窓を広めに取り、5分間隔チェックの取りこぼしを防ぐ）
NOTIFY_WINDOW_MIN = 4
NOTIFY_WINDOW_MAX = 15

NTFY_TOPIC = os.environ.get("NTFY_TOPIC", "")
NTFY_URL = f"https://ntfy.sh/{NTFY_TOPIC}" if NTFY_TOPIC else None

PAGES_BASE_URL = os.environ.get("PAGES_BASE_URL", "")  # 例: https://shogun524.github.io/keirin-scraper


def minutes_until(deadline_str, now):
    try:
        h, m = map(int, deadline_str.split(":"))
    except (ValueError, AttributeError):
        return None
    deadline_minutes = h * 60 + m
    now_minutes = now.hour * 60 + now.minute
    return deadline_minutes - now_minutes


AITE_PATH = os.path.join(DOCS_DIR, "aite_data.json")


def konsen(R):
    """12/15: 混戦の狙い目(ui_page.html の kxOf と同じ判定)。1着の人気10%以上が4人以上のレースで、
    人気1位ではない・自分も人気10%以上・逃げ・3人以上のラインの先頭・予想印◎でも得点1位でもない選手。
    2025年7月〜2026年11月(約3.8万レース)で 1着 19.2%／19.4%(人気 16.3%)、2車単 狙い目→番手 回収89%／89%"""
    J = R.get("j") or []
    q, S, n = {}, 0.0, 0
    for x in J:
        if len(x) > 4 and x[4] and x[4] > 0:
            q[x[0]] = q.get(x[0], 0) + 1 / x[4]; S += 1 / x[4]; n += 1
    if not S or n < len(J) * 0.6:
        return None
    q = {k: v / S for k, v in q.items()}
    n10 = sum(1 for v in q.values() if v >= 0.10)
    if n10 < 4:
        return None
    fav = max(q, key=q.get)
    ent = R.get("ent") or []
    top = max([e.get("sc") or 0 for e in ent] or [0])
    names = {c[0]: c[1] for c in (R.get("cars") or [])}
    rk = sorted(q, key=q.get, reverse=True)
    out = []
    for e in ent:
        c = e["c"]
        ln = next((L for L in (R.get("nr") or []) if c in L), [c])
        if c == fav or q.get(c, 0) < 0.10 or e.get("tac") != "逃" or len(ln) < 3 or ln[0] != c or e.get("mk") == "◎" or (e.get("sc") or 0) >= top:
            continue
        ban = ln[1]
        pt = [ban] + [x for x in rk if x not in (c, ban)][:3]
        t3 = [f"{c}-{a}-{b}" for a in pt for b in pt if a != b]
        out.append(dict(c=c, nm=names.get(c, ""), q=q.get(c, 0), ban=ban, t2=f"{c}-{ban}", t3=t3))
    return dict(L=out, n10=n10) if out else None


def kaya(R):
    """12/15: 人気が怪しい(ui_page.html の kayaOf と同じ判定)。A 人気1位か◎がラインの先頭で番手の人気3%以下、B ◎なのに人気3位以下。
    重賞(G3以上)では出さない(重賞の人気1位は人気以上に来ていて、重賞だけの条件は年をまたいで当てはまらなかった)"""
    if str(R.get("gr") or "") in ("G1", "G2", "G3", "GP"):
        return None
    J = R.get("j") or []
    q, S, n = {}, 0.0, 0
    for x in J:
        if len(x) > 4 and x[4] and x[4] > 0:
            q[x[0]] = q.get(x[0], 0) + 1 / x[4]; S += 1 / x[4]; n += 1
    if not S or n < len(J) * 0.6:
        return None
    q = {k: v / S for k, v in q.items()}
    rk = sorted(q, key=q.get, reverse=True); fav = rk[0]
    names = {c[0]: c[1] for c in (R.get("cars") or [])}
    out = []
    for e in R.get("ent") or []:
        c = e["c"]; is_fav = c == fav; is_hon = e.get("mk") == "◎"
        if not (is_fav or is_hon):
            continue
        ln = next((L for L in (R.get("nr") or []) if c in L), [c])
        r = rk.index(c) + 1 if c in rk else 9
        if len(ln) >= 2 and ln[0] == c and q.get(ln[1], 0) <= 0.03:
            out.append(f"⚠{c}番 {names.get(c, '')} {'人気1位' if is_fav else '予想印◎'}{'(鉄板)' if q.get(c, 0) >= 0.5 else ''} 人気{q.get(c, 0)*100:.0f}%なのに番手{ln[1]}番の人気{q.get(ln[1], 0)*100:.0f}%(後ろが弱い)")
        if is_hon and r >= 3:
            out.append(f"⚠{c}番 {names.get(c, '')} 予想印◎なのに人気{r}位")
    return out or None


def kg_ana(R):
    """12/15: 重賞の穴(ui_page.html の kgAna と同じ判定)。重賞で、ラインの先頭が1着の人気30%以上のとき、その後ろで人気3%以下の選手は3着に残りやすい"""
    if str(R.get("gr") or "") not in ("G1", "G2", "G3", "GP"):
        return None
    J = R.get("j") or []
    q, S, n = {}, 0.0, 0
    for x in J:
        if len(x) > 4 and x[4] and x[4] > 0:
            q[x[0]] = q.get(x[0], 0) + 1 / x[4]; S += 1 / x[4]; n += 1
    if not S or n < len(J) * 0.6:
        return None
    q = {k: v / S for k, v in q.items()}; fav = max(q, key=q.get)
    names = {c[0]: c[1] for c in (R.get("cars") or [])}
    out = []
    for L in R.get("nr") or []:
        if len(L) < 2 or q.get(L[0], 0) < 0.30:
            continue
        for c in L[1:]:
            if c == fav or q.get(c, 0) > 0.03:
                continue
            out.append(f"🎯{c}番 {names.get(c, '')} 人気{q.get(c, 0)*100:.0f}%: {L[0]}番(人気{q.get(L[0], 0)*100:.0f}%)のラインの{L.index(c)+1}番目。3着の候補")
    # 12/15: 重賞の1着候補 = 人気1位が40%未満のときの人気2位(1着 24.4%／25.1%、人気 22.8%／22.5%)
    rk = sorted(q, key=q.get, reverse=True)
    if len(rk) >= 2 and q[rk[0]] < 0.40:
        out.insert(0, f"🎯1着候補 {rk[1]}番 {names.get(rk[1], '')} 人気2位{q[rk[1]]*100:.0f}%(人気1位が{q[rk[0]]*100:.0f}%と抜けていない)")
    return out or None


def send_lines(race, R, lines):
    """判定の文をボートと同じトピックに送る"""
    if not NTFY_URL:
        return False
    title = f"{race['venue']} {race['race_no']}R deadline {race['deadline']}"
    headers = {"Title": title.encode("ascii", "ignore").decode() or "keirin", "Tags": "bicyclist"}
    if PAGES_BASE_URL:
        headers["Click"] = f"{PAGES_BASE_URL.rstrip('/')}/index.html#k={R.get('k')}"
    body = f"競輪 {race['venue_name']} {race['race_no']}R 締切{race['deadline']}(あと約{race['mins']}分)\n" + "\n".join(lines)
    req = urllib.request.Request(NTFY_URL, data=body.encode("utf-8"), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            print(f"[INFO] 通知送信: {title} (status={resp.status})")
        return True
    except Exception as e:
        print(f"[WARN] 通知送信に失敗しました: {e}")
        return False


def send_alert(race, R, X):
    """混戦の狙い目の通知(ボートと同じトピックに送る)"""
    if not NTFY_URL:
        return False
    lines = []
    K = kaya(R)
    if K:
        lines.append("⚠競輪 人気が怪しい"); lines += K
    GA = kg_ana(R)
    if GA:
        lines.append("🎯競輪 重賞の穴(強い先行の後ろが3着に残る)"); lines += GA
    if X:
        lines.append(f"🎯競輪 混戦の狙い目(1着人気10%以上が{X['n10']}人)")
    for z in (X or {}).get("L", []):
        lines.append(f"{z['c']}番 {z['nm']} 人気{z['q']*100:.0f}% 逃げ・ライン先頭(番手{z['ban']}番)\n2車単 {z['t2']} / 3連単{len(z['t3'])}点 {' '.join(z['t3'])}")
    body = "\n".join(lines)
    title = f"{race['venue_name']} {race['race_no']}R deadline {race['deadline']}"
    headers = {"Title": title.encode("ascii", "ignore").decode() or "keirin", "Tags": "bicyclist"}
    if PAGES_BASE_URL:
        headers["Click"] = f"{PAGES_BASE_URL.rstrip('/')}/index.html#k={R['k']}"
    req = urllib.request.Request(NTFY_URL, data=(f"{race['venue_name']} {race['race_no']}R 締切{race['deadline']}(あと約{race['mins']}分)\n" + body).encode("utf-8"), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            print(f"[INFO] 通知送信: {title} (status={resp.status})")
        return True
    except Exception as e:
        print(f"[WARN] 通知送信に失敗しました: {e}")
        return False


def send_notification(race):
    if not NTFY_URL:
        print("[WARN] NTFY_TOPIC が設定されていないため通知をスキップします。")
        return False
    # ntfyのHTTPヘッダーはASCII前提のため、Titleは半角英数字に留め、
    # 日本語の詳細はリクエストボディ（UTF-8）側に入れる
    title_ascii = f"{race['venue']} {race['race_no']}R deadline soon"
    body = f"{race['venue_name']}競輪 {race['race_no']}R\n締切 {race['deadline']}（あと約{race['mins']}分）"
    link = f"{PAGES_BASE_URL.rstrip('/')}/{race['venue']}/index.html" if PAGES_BASE_URL else None

    headers = {
        "Title": title_ascii,
        "Priority": "high",
        "Tags": "rotating_light",
    }
    if link:
        headers["Click"] = link

    req = urllib.request.Request(
        NTFY_URL,
        data=body.encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            print(f"[INFO] 通知送信: {title_ascii} / {body} (status={resp.status})")
        return True
    except Exception as e:
        print(f"[WARN] 通知送信に失敗しました: {e}")
        return False


def main():
    # 12/19: 競輪の通知は止める(リポジトリ直下に notify_off.txt があれば送らない。再開するときはこのファイルを消す)
    if os.path.exists(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "notify_off.txt")):
        print("[INFO] notify_off.txt があるので競輪の通知は送りません")
        return
    now = datetime.datetime.now(JST)
    today_str = now.date().isoformat()

    if not os.path.exists(DEADLINES_PATH):
        print("[INFO] docs/_deadlines.json がまだ存在しません（本日分の生成前）。スキップします。")
        return

    with open(DEADLINES_PATH, "r", encoding="utf-8") as f:
        cache = json.load(f)

    if cache.get("date") != today_str:
        print(f"[INFO] キャッシュの日付({cache.get('date')})が今日({today_str})と異なるためスキップします。")
        return

    notified = {}
    if os.path.exists(NOTIFIED_PATH):
        try:
            with open(NOTIFIED_PATH, "r", encoding="utf-8") as f:
                notified = json.load(f)
        except (json.JSONDecodeError, OSError):
            notified = {}
    if notified.get("date") != today_str:
        notified = {"date": today_str, "sent": []}
    sent_set = set(notified.get("sent", []))

    targets = []
    for r in cache.get("races", []):
        mins = minutes_until(r.get("deadline"), now)
        if mins is None:
            continue
        race_key = f"{r['venue']}_{r['race_no']}"
        if NOTIFY_WINDOW_MIN <= mins <= NOTIFY_WINDOW_MAX and race_key not in sent_set:
            r["mins"] = mins
            r["key"] = race_key
            targets.append(r)

    print(f"[INFO] 現在時刻 {now.strftime('%H:%M')} JST / 通知対象レース {len(targets)} 件")

    # 12/15: 締切だけの通知はやめ、判定(ページと同じ ui_page.html の kAlertLines を node で呼ぶ)が出たレースだけ送る
    import subprocess
    here = os.path.dirname(os.path.abspath(__file__))
    try:
        out = subprocess.run(["node", os.path.join(here, "k_alerts.js"), os.path.join(here, "ui_page.html"), AITE_PATH], capture_output=True, text=True, timeout=60)
        AL = json.loads(out.stdout or "{}")
    except Exception as e:  # noqa: BLE001
        print(f"[WARN] 判定の呼び出し: {e}"); AL = {}
    try:
        A = {R["k"]: R for R in json.load(open(AITE_PATH, encoding="utf-8")).get("races", [])}
    except Exception:  # noqa: BLE001
        A = {}
    any_sent = False
    for r in targets:
        key = f"{r['venue']}_{int(r['race_no'])}"
        L = AL.get(key)
        if not L:
            sent_set.add(r["key"]); any_sent = True
            continue
        if send_lines(r, A.get(key) or {"k": key}, L):
            sent_set.add(r["key"])
            # 12/17: 送った時刻と中身も残す(ページのレースに「通知」のラベルを出すため)
            notified.setdefault("lines", {})[key] = {"t": now.strftime("%H:%M"), "L": L}
            any_sent = True

    if any_sent:
        notified["sent"] = sorted(sent_set)
        with open(NOTIFIED_PATH, "w", encoding="utf-8") as f:
            json.dump(notified, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
