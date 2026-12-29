# -*- coding: utf-8 -*-
"""
keirin.kdreams.jp から当日の出走表データを取得するスクレイパー。
- 当日開催されている競輪場・レース一覧を取得
- 各レースの racedetail ページから、選手データ（総評・級班・脚質・ギヤ倍数・
  競走得点・決まり手回数・着度数）と「並び予想」テキストを抽出する

サイトの構造変更に弱い部分があるため、複数のフォールバック手段を用意している。
一定期間ごとに実際の出力を目視確認することをおすすめします。
"""

import re
import time
import datetime
import requests
from bs4 import BeautifulSoup, NavigableString

BASE = "https://keirin.kdreams.jp"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
}
REQUEST_INTERVAL_SEC = 1.5  # サイトへの負荷を抑えるための最低待機時間


def _get(url, bust_cache=False, **kwargs):
    headers = dict(HEADERS)
    if bust_cache:
        # 中間キャッシュ（CDN等）が古いページを返している疑いがある場合に使う。
        # クエリパラメータで実質的に別URL扱いにしつつ、明示的にキャッシュ無効化も指定する。
        headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        headers["Pragma"] = "no-cache"
        sep = "&" if "?" in url else "?"
        url = f"{url}{sep}_ts={int(time.time())}"
    resp = requests.get(url, headers=headers, timeout=20, **kwargs)
    resp.raise_for_status()
    # 文字コードは明示的にUTF-8固定にする。
    # resp.apparent_encoding（chardet等によるヒューリスティック自動判定）は、
    # 日本語UTF-8ページを誤ってキリル文字系エンコーディング等と誤判定し、
    # ページ全体が文字化けすることがあった（このサイトはUTF-8で配信されるため、
    # 自動判定に頼らずUTF-8で固定する方が確実）。
    resp.encoding = "utf-8"
    time.sleep(REQUEST_INTERVAL_SEC)
    return resp.text


def _page_shows_date(html, date):
    """
    ページ内に「本日 YYYY年M月D日」という表記があれば、それが期待する日付と
    一致するかを確認する。表記が見つからない場合は None（判定不能）を返す。
    """
    m = re.search(r"本日[^\d]{0,80}(\d{4})年(\d{1,2})月(\d{1,2})日", html)
    if not m:
        return None
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    return (y, mo, d) == (date.year, date.month, date.day)


def _extract_todays_links_from_kaisai_html(html):
    """
    ページのHTMLから、競輪場ごとに「本日」の racecard リンクを抽出する。

    実際に https://keirin.kdreams.jp/midnight/ のページ構造を直接確認したところ、
    複数日開催では「初日」「2日目」「最終日」それぞれに個別の出走表リンクが
    存在しており（1競輪場につき1リンクだけ、という以前の想定は誤りだった）、
    「本日」という文字列は該当する日程のタブラベルに直接付与される形
    （例："最終日本日"）で、その直後に該当日のracecardリンクが続く。
    そのため、単純にブロック内最初のリンクを採用すると、今日が初日でない
    競輪場（2日目・最終日）で常に初日のデータを拾ってしまう不具合があった。

    正しくは、競輪場の見出しでブロックに区切ったうえで、ブロック内に
    複数の racecard リンクがある場合は「本日」という文字列に最も近い
    （直後の）ものを選ぶ。1つしか無ければそれを採用する。
    """
    venues = {}
    heading_pattern = re.compile(r'href="https://keirin\.kdreams\.jp/([a-z]+)/(?:\?[^"]*)?"')
    headings = [(m.start(), m.group(1)) for m in heading_pattern.finditer(html)]

    racecard_pattern = re.compile(r'href="[^"]*/([a-z]+)/racecard/(\d{14})/[^"]*"')
    today_marker_positions = [m.start() for m in re.finditer("本日", html)]

    for idx, (pos, slug) in enumerate(headings):
        if slug in venues:
            continue
        block_start = pos
        block_end = headings[idx + 1][0] if idx + 1 < len(headings) else len(html)
        block = html[block_start:block_end]

        links_in_block = [
            (m.start(), m.group(2))
            for m in racecard_pattern.finditer(block)
            if m.group(1) == slug
        ]
        if not links_in_block:
            continue
        if len(links_in_block) == 1:
            venues[slug] = links_in_block[0][1]
            continue

        # 複数ある場合は、ブロック内の「本日」マーカーに最も近い（直後の）ものを選ぶ
        block_today_positions = [p - block_start for p in today_marker_positions if block_start <= p < block_end]
        if block_today_positions:
            today_pos = block_today_positions[0]
            after = [(p, kdid) for p, kdid in links_in_block if p >= today_pos]
            chosen = min(after, key=lambda x: x[0]) if after else min(links_in_block, key=lambda x: x[0])
        else:
            # 「本日」マーカーが見つからない場合は先頭を採用（従来動作へのフォールバック）
            chosen = min(links_in_block, key=lambda x: x[0])
        venues[slug] = chosen[1]

    return venues


def find_todays_venues(date=None):
    """
    当日開催されている競輪場スラッグと kaisaiDateId の組を抽出する。

    重要な注意点：kaisaiDateId に埋め込まれている日付は「開催が始まった日
    （初日の日付）」であり、複数日開催（2日目・最終日など）では「今日の日付」
    と一致しない。そのため日付の突き合わせでは判定しない。

    情報源は /kaisai/YYYY/MM/DD/ を主とする。このURL自体に日付が明示されている
    ため、CDN等にキャッシュされていても「違う日の内容」を掴む心配が無い
    （トップページの「本日の開催」は、URLが日付非依存のため、キャッシュされると
    古い日の内容のまま返ってくることがあり、実際に運用中に発生した）。
    トップページは補完用としてのみ使う。

    戻り値: [{"venue": "gifu", "kaisai_date_id": "43202608120100"}, ...]
    """
    date = date or datetime.date.today()
    venues = {}  # slug -> kaisai_date_id

    try:
        kaisai_url = f"{BASE}/kaisai/{date.strftime('%Y/%m/%d')}/"
        html = _get(kaisai_url)
        if date > datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9))).date():
            # 12/27: 明日以降の日は、ページの「本日」が実際の今日を指すので使えない。
            #   ページにある racecard リンク(競輪場2桁+開催初日8桁+日目2桁+2桁)から、その日に当たる日目のIDを作る
            for m in re.finditer(r'href="[^"]*/([a-z]+)/racecard/(\d{2})(\d{8})(\d{2})(\d{2})/', html):
                slug, vc, st, _, tail = m.groups()
                try:
                    start = datetime.datetime.strptime(st, "%Y%m%d").date()
                except ValueError:
                    continue
                day = (date - start).days + 1
                if 1 <= day <= 9:
                    venues.setdefault(slug, f"{vc}{st}{day:02d}{tail}")
        else:
            venues = _extract_todays_links_from_kaisai_html(html)
        print(f"[INFO] 開催一覧ページ（{date}）から {len(venues)} 開催を検出しました。")
    except requests.RequestException as e:
        print(f"[WARN] 開催一覧ページの取得に失敗しました: {e}")

    # 補完用：トップページの「本日の開催」欄にしか出ていない競輪場があれば追加で拾う。
    # トップページはURLが日付非依存でキャッシュに弱いため、表示日付を検証し、
    # ズレていればキャッシュ回避して再取得する。
    try:
        if date > datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9))).date():
            raise requests.RequestException("先の日はトップページの補完をしない")
        html2 = _get(BASE + "/")
        date_ok = _page_shows_date(html2, date)
        if date_ok is False:
            print(f"[WARN] トップページに表示されている日付が本日({date})と一致しません。キャッシュ回避して再取得します。")
            html2 = _get(BASE + "/", bust_cache=True)
            date_ok = _page_shows_date(html2, date)
            if date_ok is False:
                print("[WARN] 再取得後も日付が一致しませんでした。トップページの補完はスキップします。")
                html2 = None

        if html2 is not None:
            today_pos = html2.find("本日の開催")
            tomorrow_pos = html2.find("明日の開催")
            extra = {}
            if today_pos != -1:
                end = tomorrow_pos if tomorrow_pos != -1 and tomorrow_pos > today_pos else len(html2)
                extra = _extract_todays_links_from_kaisai_html(html2[today_pos:end])
            added = 0
            for slug, kdid in extra.items():
                if slug not in venues:
                    venues[slug] = kdid
                    added += 1
            if added:
                print(f"[INFO] トップページから追加で {added} 開催を検出しました。")
    except requests.RequestException as e:
        print(f"[WARN] トップページの取得に失敗しました: {e}")

    result = [{"venue": slug, "kaisai_date_id": kdid} for slug, kdid in venues.items() if slug]
    print(f"[INFO] 本日開催中と判定した競輪場: {[r['venue'] for r in result]}")
    return result


def _racecard_page_date(html):
    """
    racecard一覧ページの <title> / meta description には、必ずその日程の
    実際のカレンダー日付が "YYYY年MM月DD日" の形で入っている（サーバー側で
    確実にレンダリングされるため、"本日" バッジのような表示に依存する方式より
    確実に判定できる）。見つからなければ None を返す。
    """
    m = re.search(r"(\d{4})年(\d{1,2})月(\d{1,2})日", html[:3000])
    if not m:
        return None
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)))


def resolve_correct_kaisai_date_id(venue, kaisai_date_id, date):
    """
    venue の racecard ページを実際に取得し、ページに表示されている日付が
    期待する日付（date）と一致するか検証する。一致しなければ、日程番号
    （kaisai_date_id の11〜12桁目）を 01〜09 まで順に変えて再取得し、
    日付が一致するものを探す。

    背景：開催一覧ページ内の「本日」マーカーやリンクの並び順に基づいて
    正しい日程を推定する方式は、サイト側のページ構造の変化に弱く、
    複数日開催で誤った日（初日など）を掴んでしまう不具合が繰り返し発生した。
    racecardページの<title>に実際の日付が明記されていることを利用し、
    実際にページを取得して確認する、より確実な方式に切り替える。

    戻り値: (正しいkaisai_date_id, そのページのHTML) のタプル。見つからなければ (元のkaisai_date_id, 元のHTML)。
    """
    url = f"{BASE}/{venue}/racecard/{kaisai_date_id}/"
    html = _get(url)
    page_date = _racecard_page_date(html)
    expected = (date.year, date.month, date.day)

    if page_date == expected:
        return kaisai_date_id, html

    if page_date is not None:
        print(f"[WARN] {venue}: racecardページの表示日付{page_date}が本日{expected}と一致しません。"
              f"日程番号を変えて再取得を試みます。")

    prefix = kaisai_date_id[:10]   # 競輪場コード(2) + 開催開始日(8)
    session = kaisai_date_id[12:]  # 末尾2桁（通常00）
    for day_no in range(1, 10):
        candidate_id = f"{prefix}{day_no:02d}{session}"
        if candidate_id == kaisai_date_id:
            continue  # 既に試した
        try:
            candidate_html = _get(f"{BASE}/{venue}/racecard/{candidate_id}/")
        except requests.RequestException:
            continue
        candidate_date = _racecard_page_date(candidate_html)
        if candidate_date == expected:
            print(f"[INFO] {venue}: 日程番号{day_no:02d}で本日({expected})のページを発見しました。")
            return candidate_id, candidate_html

    print(f"[WARN] {venue}: 日程番号を1〜9まで試しましたが、本日({expected})に一致するページが見つかりませんでした。"
          f"元のページ（{kaisai_date_id}）をそのまま使用します。")
    return kaisai_date_id, html


def find_race_urls_for_venue(venue, kaisai_date_id, date=None):
    """
    venue の racecard 一覧ページから、その日の各レースの racedetail URL を取得する。
    戻り値: [{"race_no": 1, "url": "https://.../gifu/racedetail/.../"}, ...]

    注意：racecard ページには「他の日程のレースへのショートカットリンク」等、
    今回リクエストした日程（kaisai_date_id）以外のレースへのリンクが紛れ込んでいる
    ことがある。race_no（末尾2桁）だけで辞書に格納すると、後から現れた別日程の
    リンクに上書きされて、日程がズレたレースを取得してしまう危険があるため、
    race_id の先頭14桁が今回リクエストした kaisai_date_id と一致するものだけを採用する。

    さらに、そもそも渡された kaisai_date_id 自体が「今日」を指していない
    ケース（複数日開催で日程を取り違えている）があるため、まず
    resolve_correct_kaisai_date_id で実際のページの表示日付を検証し、
    必要なら正しい日程番号に補正してから処理する。
    """
    if date is not None:
        kaisai_date_id, html = resolve_correct_kaisai_date_id(venue, kaisai_date_id, date)
        # 12/27: 明日以降の日で、その日のページが見つからなければ(その場は今日で終わり、など)その場は使わない
        pd_ = _racecard_page_date(html)
        if date > datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9))).date() and pd_ is not None and pd_ != (date.year, date.month, date.day):
            print(f"[INFO] {venue}: {date} の出走表はまだ出ていないので読み飛ばします。")
            return []
    else:
        html = _get(f"{BASE}/{venue}/racecard/{kaisai_date_id}/")

    soup = BeautifulSoup(html, "html.parser")

    races = {}
    skipped_other_day = 0
    for a in soup.find_all("a", href=True):
        m = re.search(rf"/{venue}/racedetail/(\d{{14,18}})/?(?:\?|$)", a["href"])
        if not m:
            continue
        race_id = m.group(1)
        if len(race_id) < 16 or race_id[:14] != kaisai_date_id:
            skipped_other_day += 1
            continue
        race_no = int(race_id[-2:])
        if 1 <= race_no <= 12:
            races[race_no] = f"{BASE}/{venue}/racedetail/{race_id}/"

    if skipped_other_day:
        print(f"[INFO] {venue}: 別日程宛と判定して読み飛ばしたリンクが {skipped_other_day} 件ありました。")
    print(f"[INFO] {venue}: racecard一覧から {len(races)} レース分のURLを検出しました。")
    return [{"race_no": no, "url": races[no]} for no in sorted(races)]


# ============================================================
# レース詳細ページの解析
# ============================================================
_RANK_RE = r"(?:SS|S1|S2|A1|A2|A3|L1)"
_TACTIC_RE = r"[逃追両]"
_MARK_RE = r"[×▲△○◎注★]"


def _clean_text(html):
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style"]):
        tag.decompose()
    text = soup.get_text("\n")
    # 連続する空白/改行を単一スペースへ正規化しつつ、行区切りは保持
    lines = [re.sub(r"[ \t\u3000]+", " ", ln).strip() for ln in text.split("\n")]
    return [ln for ln in lines if ln]


# ============================================================
# 選手データのトークン走査パーサー（keirin_predictor_v2.html の貼り付け解析ロジックと
# 同じ考え方を採用。1つの巨大な正規表現より、種類ごとのトークン判定の方が
# 表記ゆれ（府県名が空白で分割される、級班の位置がずれる等）に強い）
# ============================================================
def _is_mark(t):
    return bool(re.match(rf"^{_MARK_RE}$", t))


def _is_rank(t):
    return bool(re.match(rf"^{_RANK_RE}$", t, re.IGNORECASE))


def _is_tactic(t):
    return bool(re.match(rf"^{_TACTIC_RE}$", t))


def _is_kanji(t):
    return bool(re.match(r"^[一-龥々〆ヵヶぁ-んァ-ヶー・]+$", t))


def _is_num(t):
    return bool(re.match(r"^-?\d+(\.\d+)?$", t))


def _is_int(t):
    return bool(re.match(r"^\d+$", t))


def _is_score_decimal(t):
    return bool(re.match(r"^\d{1,3}\.\d{2}$", t))


def _is_rate_decimal(t):
    return bool(re.match(r"^\d{1,3}\.\d{1}$", t))


def _is_gear(t):
    return bool(re.match(r"^[3-4]\.\d{2}$", t))


PREFS = {"北海道", "青森", "岩手", "宮城", "秋田", "山形", "福島", "茨城", "栃木", "群馬", "埼玉", "千葉", "東京", "神奈川", "新潟", "富山", "石川", "福井",
         "山梨", "長野", "岐阜", "静岡", "愛知", "三重", "滋賀", "京都", "大阪", "兵庫", "奈良", "和歌山", "鳥取", "島根", "岡山", "広島", "山口", "徳島",
         "香川", "愛媛", "高知", "福岡", "佐賀", "長崎", "熊本", "大分", "宮崎", "鹿児島", "沖縄"}


def _extract_age_period_rank(t):
    m = re.search(rf"(\d{{1,2}})\s*/\s*(\d{{2,3}})(?:\s*/\s*({_RANK_RE}))?", t, re.IGNORECASE)
    if not m:
        return None
    return {
        "age": float(m.group(1)), "period": float(m.group(2)),
        "rank": m.group(3).upper() if m.group(3) else None,
    }


def parse_racer_tokens(full_text):
    """並び予想より前の本体テーブル部分から、トークン走査で選手データを抽出する"""
    # ライン予想（並び予想／ライン予想／隊列予想など）以降（コメント・オッズ等）は解析対象から除外
    body = full_text
    for lbl in ("並び予想", "ライン予想", "予想ライン", "隊列予想"):
        body = body.split(lbl)[0]
    tokens = body.split()
    racers = []
    pos = 0
    n = len(tokens)

    while pos < n:
        start_pos = pos
        try:
            mark = ""
            if _is_mark(tokens[pos]):
                mark = tokens[pos]
                pos += 1

            if not _is_num(tokens[pos]):
                pos += 1
                continue
            souhyou = float(tokens[pos]); pos += 1
            if not _is_num(tokens[pos]):
                raise ValueError("枠番/車番が見つかりません")
            n1 = float(tokens[pos]); pos += 1
            if pos < n and _is_num(tokens[pos]):
                n2 = float(tokens[pos]); pos += 1
                waku, car = n1, n2
            else:
                waku, car = n1, n1

            name_parts = []
            pref_frag = ""
            ap = None
            safety = 0
            while pos < n and safety < 6:
                safety += 1
                t = tokens[pos]
                apm = _extract_age_period_rank(t)
                if apm:
                    ap = apm
                    mpref = re.match(r"^([^\d/]+)", t)
                    if mpref:
                        pref_frag += mpref.group(1)
                    pos += 1
                    break
                if _is_kanji(t) and not _is_rank(t) and not _is_tactic(t):
                    next_tok = tokens[pos + 1] if pos + 1 < n else None
                    next_ap = _extract_age_period_rank(next_tok) if next_tok else None
                    # 12/11: 1文字は「府県名の断片」のときだけ(次の年齢/期別の前の文字とつないで府県名になるとき)。
                    #   名前が1文字の選手(勝俣 亮 など)が苗字だけになっていたのを直す
                    mnext = re.match(r"^([^\d/]+)", next_tok) if next_ap else None
                    if len(t) == 1 and next_ap and name_parts and (t + (mnext.group(1) if mnext else "")) in PREFS:
                        pref_frag += t
                        pos += 1  # 府県名の1文字断片
                    else:
                        name_parts.append(t)
                        pos += 1
                else:
                    break
            name = " ".join(name_parts)
            if not ap:
                raise ValueError("年齢/期別が見つかりません")

            rank = ap["rank"]
            if not rank and pos < n and _is_rank(tokens[pos]):
                rank = tokens[pos].upper()
                pos += 1
            rank = rank or "A3"

            if pos >= n or not _is_tactic(tokens[pos]):
                raise ValueError("脚質が見つかりません")
            tactic = tokens[pos]; pos += 1

            if pos >= n or not (_is_gear(tokens[pos]) or _is_num(tokens[pos])):
                raise ValueError("ギヤ倍数が見つかりません")
            gear = float(tokens[pos]); pos += 1
            # ギヤ倍数変更（例："3.93\n3.92"のように新旧2つの値が並ぶ）に対応。
            # 直後にもう一つギヤ倍数らしき値（[3-4].xx）が続く場合は変更後の値として
            # 読み飛ばす（後続の競走得点の位置がズレるのを防ぐ）
            if pos < n and _is_gear(tokens[pos]):
                gear = float(tokens[pos]); pos += 1

            if pos >= n or not _is_num(tokens[pos]):
                raise ValueError("競走得点が見つかりません")
            score = float(tokens[pos]); pos += 1

            nums = []
            while pos < n and _is_num(tokens[pos]) and len(nums) < 13:
                nums.append(float(tokens[pos])); pos += 1
            # S,B,逃,捲,差,マ,1着,2着,3着,着外,勝率,2連対率,3連対率
            nige = int(nums[2]) if len(nums) > 2 else 0
            makuri = int(nums[3]) if len(nums) > 3 else 0
            sashi = int(nums[4]) if len(nums) > 4 else 0
            mark_k = int(nums[5]) if len(nums) > 5 else 0
            f1 = int(nums[6]) if len(nums) > 6 else 0
            f2 = int(nums[7]) if len(nums) > 7 else 0
            f3 = int(nums[8]) if len(nums) > 8 else 0
            fo = int(nums[9]) if len(nums) > 9 else 0
            # 新聞用の追加項目（無い場合はNone）：S・B回数、勝率・2連対率・3連対率
            s_cnt = int(nums[0]) if len(nums) > 0 else None
            b_cnt = int(nums[1]) if len(nums) > 1 else None
            win_rate = nums[10] if len(nums) > 10 else None
            rentai2 = nums[11] if len(nums) > 11 else None
            rentai3 = nums[12] if len(nums) > 12 else None

            if not (1 <= car <= 9):
                continue

            racers.append({
                "car": int(car), "name": name, "mark": mark, "rank": rank, "tactic": tactic,
                "souhyou": souhyou, "waku": waku, "gear": gear, "score": score,
                "age": ap["age"], "period": ap["period"],
                "kimarite": {"逃": nige, "捲": makuri, "差": sashi, "マ": mark_k},
                "finishes": {"f1": f1, "f2": f2, "f3": f3, "fo": fo},
                "pref": pref_frag.strip(), "s_count": s_cnt, "b_count": b_cnt,
                "win_rate": win_rate, "rentai2": rentai2, "rentai3": rentai3,
            })
        except (ValueError, IndexError):
            pos = start_pos + 1

    return racers


def parse_recent_results(html):
    """
    出走表の「今場所成績／前場所成績／前々場所成績」欄（各選手の日別の 日付・種目・着順・上り）を
    読み取る。実ページの構造（診断ログで確認）：
      <tr class="n1"> <td class="bracket">枠</td> <td class="num"><span>車番</span></td>
        <td class="rider">名前<br><span class="home">府県/年齢/期</span></td> <td>競走得点</td>
        <td><p class="stadium">開催場</p><ul><li><span>10/4</span><span>Ａ級予選</span><span>6着</span><span>10.5</span>…</li>…</ul></td> ×3
    戻り値: {車番: {"now": [..], "prev": [..], "prev2": [..], "prev_venue": str, "prev2_venue": str}}
    各要素は {"date","kind","finish","agari"}。構造が違って読めない場合は空dictを返す（例外は投げない）。
    """
    out = {}
    try:
        soup = BeautifulSoup(html, "html.parser")
        for tr in soup.find_all("tr"):
            num_td = tr.find("td", class_="num")
            rider_td = tr.find("td", class_="rider")
            if not num_td or not rider_td:
                continue
            m = re.search(r"[1-9]", num_td.get_text())
            if not m:
                continue
            car = int(m.group(0))
            blocks = []
            for td in rider_td.find_next_siblings("td"):
                if td.find("ul") is None:
                    continue
                items = []
                for li in td.find_all("li"):
                    spans = [sp.get_text(strip=True) for sp in li.find_all("span", recursive=False) if not sp.find("a")]
                    spans = [x for x in spans if x]
                    if len(spans) < 3:
                        continue
                    items.append({"date": spans[0], "kind": spans[1], "finish": spans[2],
                                  "agari": spans[3] if len(spans) > 3 else ""})
                st = td.find("p", class_="stadium")
                blocks.append((st.get_text(strip=True) if st else "", items))
            if not blocks:
                continue
            rec = {"now": blocks[0][1], "prev": [], "prev2": [], "prev_venue": "", "prev2_venue": ""}
            if len(blocks) > 1:
                rec["prev_venue"], rec["prev"] = blocks[1]
            if len(blocks) > 2:
                rec["prev2_venue"], rec["prev2"] = blocks[2]
            out.setdefault(car, rec)
    except Exception as e:  # 失敗しても出走表の取得自体は止めない
        print(f"[WARN] 今場所・前場所成績の読み取りに失敗しました: {e}")
        return {}
    return out


def parse_comments(html):
    """出走表の「選手コメント」欄 -> {車番: コメント}"""
    out = {}
    try:
        soup = BeautifulSoup(html, "html.parser")
        for td in soup.select("td.comment"):
            tr = td.find_parent("tr")
            num = tr.select_one("td.num") if tr else None
            t = td.get_text(" ", strip=True)
            if num and t and num.get_text(strip=True).isdigit():
                out.setdefault(int(num.get_text(strip=True)), t)
    except Exception as e:  # noqa: BLE001
        print(f"[WARN] 選手コメントの読み取りに失敗: {e}")
    return out


def parse_race_detail(html, venue, race_no):
    """
    racedetail ページのHTMLから、選手データと並び予想テキストを抽出する。
    戻り値: (race_info dict, racers list, line_prediction_text str)
    """
    lines = _clean_text(html)
    full_text = " ".join(lines)

    # 11/25: 前は「S B」(成績欄のS・B回数の見出し)を拾っていた。Ｓ級/Ａ級/Ｌ級…の「級」が付くものだけをレース名にする
    race_title_match = re.search(r"([ＡＳＬＢASLB]級[0-9０-９予選特選準決勝一般特一次二初日優秀選抜特秀ガールズチャレンジ　 ]{0,14})", full_text)
    race_title = race_title_match.group(1).strip() if race_title_match else ""

    deadline_match = re.search(r"締切(?:時間)?\s*(\d{1,2}:\d{2})", full_text)
    deadline = deadline_match.group(1) if deadline_match else None

    # 並び予想の役割語（サイトの表記ゆれに対応：追い上げ／追上、競り合い区間を示す「競り」など）
    ROLE_WORDS = "先行|追込|押え先|自在|追い上げ|追上|競り|カマシ|イン待|捲|差|逃"
    line_role_re = re.compile(rf"\d+\s*(?:{ROLE_WORDS})")
    # 「(4競り5競り)(3競り7競り)」のように括弧で競り合いペアを示す表記にも対応するため、
    # 数字・役割語の前後にある丸括弧も連続とみなして拾う
    #
    # 【重要なバグの修正】以前は「数字＋役割語」が3つ以上"連続"する最初の1箇所だけを
    # search() で拾っていた。これだと、単騎（役割語なしの裸の数字だけで示される
    # 選手。例："2先行 6追込 1差 7追込 5 3先行 4追込" の「5」）がライン予想の途中に
    # 挟まると、そこで「連続」が途切れたとみなされ、それより後ろにある正当なライン
    # （上の例の「3-4」）が search() の最初のマッチに含まれず、丸ごと検出されずに
    # 消えてしまっていた（実際にユーザー報告で確認された不具合：「2-6」「1-7」は
    # 検出されたのに「3-4」だけ反映されない、というケース）。
    # そこで、各トークンは「数字＋役割語」だけでなく「役割語なしの裸の数字一桁
    # （単騎選手）」も許容するように緩和した。ただし裸の数字を無制限に許すと、
    # 並び予想のすぐ後ろにある無関係な数字（開催日付「2026年」や発売票数など）まで
    # 誤って取り込んでしまうため、裸の数字は「直後に別の数字や年月日を示す文字が
    # 続かない」場合に限定し、暴走的な誤検出を防いでいる。
    seq_re = re.compile(
        rf"((?:[（(]?\s*(?:\d+\s*(?:{ROLE_WORDS})|[1-9](?![年月日時分円票:：\d]))\s*[）)]?\s*){{3,9}})"
    )

    line_pred_text = ""
    line_labels = ("並び予想", "ライン予想", "予想ライン", "隊列予想")
    label_pos = None
    for lbl in line_labels:
        p = full_text.find(lbl)
        if p != -1 and (label_pos is None or p < label_pos):
            label_pos = p

    if label_pos is not None:
        # ラベル発見位置以降のテキストから、決まり手の並び（数字+役割語が3つ以上連続する箇所）を探す。
        # サイトによっては「4」「自在」のように数字と役割語が別々の行になっているが、
        # full_text は行を半角スペースで連結したものなので、"4 自在" のように1個のスペースを挟んだ
        # 形で連続しており、\s* を挟む正規表現でそのまま拾える。
        after_label = full_text[label_pos:]
        m = seq_re.search(after_label)
        if m:
            line_pred_text = m.group(1).strip()

    if not line_pred_text:
        # ラベル自体が見つからなかった場合の最終手段：
        # ページ全体から「数字+役割語」が3つ以上連続する箇所を並び予想とみなす
        m = seq_re.search(full_text)
        if m:
            line_pred_text = m.group(1).strip()

    racers = parse_racer_tokens(full_text)

    if not racers:
        # 選手データが1件も取れなかった場合の診断ログ：
        # print() 表示自体の文字コードで文字化けして見える可能性があるため、
        # unicode_escape で機種依存しない形式でも併記する
        snippet = re.sub(r"\s+", " ", full_text[:600])
        snippet_escaped = snippet.encode("unicode_escape").decode("ascii")
        print(f"[DEBUG] {venue} {race_no}R: 選手データの解析に失敗しました。テキスト冒頭600文字: {snippet}")
        print(f"[DEBUG] {venue} {race_no}R: 同内容をunicode_escapeで表示: {snippet_escaped[:600]}")

    # 重複除去（車番ベース、最初の一致を優先）
    seen = set()
    unique_racers = []
    for r in racers:
        if r["car"] in seen:
            continue
        seen.add(r["car"])
        unique_racers.append(r)
    unique_racers.sort(key=lambda r: r["car"])
    recent = parse_recent_results(html) if unique_racers else {}
    for r in unique_racers:
        if r["car"] in recent:
            r["recent"] = recent[r["car"]]
    cm = parse_comments(html) if unique_racers else {}   # 選手コメント(11/27〜 AIの補正に使う)
    for r in unique_racers:
        if cm.get(r["car"]):
            r["comment"] = cm[r["car"]]

    # 車番が飛んでいないかチェック（例：1〜7号車のはずが6号車しか無い、など）。
    # 選手データの解析自体は成功している（racers=0 にはならない）ため、これまで
    # 気づきにくかった「一部の号車だけ抜け落ちる」不具合を検出するための診断ログ。
    if unique_racers:
        found_cars = {r["car"] for r in unique_racers}
        max_car = max(found_cars)
        missing = sorted(set(range(1, max_car + 1)) - found_cars)
        if missing:
            print(f"[WARN] {venue} {race_no}R: 車番が飛んでいます（欠けている号車: {missing}）。"
                  f"検出できた号車: {sorted(found_cars)}")

    race_info = {"venue": venue, "race_no": race_no, "title": race_title, "deadline": deadline}
    return race_info, unique_racers, line_pred_text


def extract_betting_volume(full_text):
    """
    「発売票数19,594 2026/09/01 19:45現在」のような表記から、投票の盛り上がり具合
    （オッズの動きの簡易な代替指標）として、発売票数と更新時刻を抽出する。
    3連単オッズの完全な組み合わせ表（1着候補ごとの2着×3着マトリクス）はJSでの
    切り替えを伴い、実際の生HTML構造を確認できていないため、まずは正規表現だけで
    安定して拾える「発売票数」を時系列で記録するところから始める
    （run_daily.py が毎時これを記録し、docs/_odds_history.json に蓄積する）。
    戻り値: {"ticket_total": int, "as_of": "2026/09/01 19:45"} または None
    """
    m = re.search(r"発売票数\s*([\d,]+)\s*(\d{4}/\d{1,2}/\d{1,2}\s*\d{1,2}:\d{2})\s*現在", full_text)
    if not m:
        return None
    try:
        ticket_total = int(m.group(1).replace(",", ""))
    except ValueError:
        return None
    return {"ticket_total": ticket_total, "as_of": m.group(2)}


def extract_kd_tri(html):
    """12/29: racedetail ページの3連単オッズ表(1着ごとの表。列=2着・行=3着)を読む。
    netkeirin でオッズが取れないとき(GPの前日など)の代わりに使う。戻り値 {"1-2-6": 91.0, ...} または {}"""
    s = html.find('id="JS_ODDSCONTENTS_3rentan"')
    if s < 0:
        return {}
    e = html.find("3連単オッズ表 End", s)
    block = html[s:e if e > 0 else len(html)]
    out = {}
    for t in re.split(r'<table class="odds_table', block)[1:]:
        m = re.search(r'colspan="\d+"><span class="number">(\d)</span>', t)
        if not m:
            continue
        first = int(m.group(1))
        rows = re.findall(r'<tr>\s*<th class="n(\d)">\d</th>(.*?)</tr>', t, re.S)
        hdr = None
        for third, body in rows:
            cells = re.findall(r'<td(?: class="([^"]*)")?>([^<]*)</td>', body)
            if hdr is None:
                hdr = [c for c in range(1, 10) if c != first]
            if len(cells) != len(hdr):
                continue
            for second, (cls, v) in zip(hdr, cells):
                v = v.strip().replace(",", "")
                if "empty" in (cls or "") or not v:
                    continue
                try:
                    out[f"{first}-{second}-{int(third)}"] = float(v)
                except ValueError:
                    pass
    return out


def fetch_race(venue, race_no, url):
    html = _get(url)

    # 文字コード診断：既知の日本語文字列（"選手名"）が正しく含まれているかを確認する。
    # 含まれていなければ、_get() のUTF-8固定が効いていないか、そもそもサイト側の
    # 応答内容自体が想定と異なっている可能性が高い。
    if "選手名" not in html and "レース" not in html:
        sample = html[:120].encode("unicode_escape").decode("ascii")
        print(f"[DEBUG] {venue} {race_no}R: 既知の日本語文字列を検出できませんでした。"
              f"文字コード診断が必要かもしれません。冒頭120文字(unicode_escape): {sample}")

    race_info, racers, line_pred_text = parse_race_detail(html, venue, race_no)

    full_text_for_odds = " ".join(_clean_text(html))
    race_info["betting_volume"] = extract_betting_volume(full_text_for_odds)
    try:
        race_info["kd_tri"] = extract_kd_tri(html)
    except Exception:  # noqa: BLE001
        race_info["kd_tri"] = {}

    if not line_pred_text:
        # サイト自体が「並び予想がありません」というエラー表示を出しているケースがある
        # （ライン予想の提供元データが無いなど、こちら側のバグではなくサイト側の
        # データ欠落）。この場合は紛らわしい警告を出さず、その旨を明確にログする。
        if "一行並び予想がありません" in html or "並び予想がありません" in html:
            print(f"[INFO] {venue} {race_no}R: サイト側に並び予想データがありません"
                  f"（「一行並び予想がありません」の表示を検出）。ライン情報なしで計算します。")
            return race_info, racers, line_pred_text

        # 診断用ログ：それ以外の原因で拾えなかった場合の手がかりを残す
        in_raw_html = "並び予想" in html
        print(f"[DEBUG] {venue} {race_no}R: 並び予想を検出できませんでした。"
              f"（生HTML内に文字列「並び予想」を含むか: {in_raw_html}）")
        if in_raw_html:
            pos = html.find("並び予想")
            snippet = re.sub(r"\s+", " ", html[pos:pos + 1200])
            print(f"[DEBUG] 該当箇所の生HTML抜粋: {snippet}")
        else:
            # 「並び」だけでも探してみる（表記ゆれの可能性）
            if "並び" in html:
                pos = html.find("並び")
                snippet = re.sub(r"\s+", " ", html[pos:pos + 200])
                print(f"[DEBUG] 「並び」を含む箇所の生HTML抜粋: {snippet}")
            else:
                print("[DEBUG] 生HTML内に「並び」という文字列自体が見つかりませんでした。")

    return race_info, racers, line_pred_text


RESULT_KIMARITE_SET = {"逃", "捲", "差", "マ"}
RESULT_MARK_SET = {"×", "▲", "△", "○", "◎", "注", "★"}


def parse_race_result(html, venue, race_no):
    """
    racedetail ページに ?pageType=result を付けた「結果」ページから、着順・車番・
    選手名・決まり手を抽出する（予想成績・当地成績・対戦履歴・直近の調子の自前集計用）。

    表の見出しは「予想｜着順｜車番｜選手名｜着差｜上り｜決まり手｜S／B｜勝敗因」で、
    各行は 予想印(空のことがある)・着順・車番・選手名・着差・上り・決まり手・S／B・勝敗因
    の順に並ぶ。ただし、決まり手・S／B・勝敗因は【1着の選手など一部の行にしか値が入らず、
    空欄のセルはテキストとして出てこない】ため、「決まり手の語」を行の区切りにする方式
    （旧実装）では1着の行しか拾えず、2着以下を取りこぼしていた。
    そこで今は、1行の先頭にある「（予想印）＋着順(1〜9)＋車番(1〜9)＋選手名」という並びを
    目印にして行を区切り、次の行頭までのトークンの中から決まり手（逃・捲・差・マ のいずれか）
    を探す方式にしている。決まり手が無い行は kimarite=None。
    着順が数字でない行（失格・落車・欠場など）は着順表の対象外として読み飛ばす。

    「まだ確定していません」等の未確定表示、または着順の行が1つも拾えなかった場合は
    例外を投げず None を返す（拾えなかった場合は [DEBUG] で抜粋を残す）。
    戻り値: [{"finish":1,"car":3,"name":"田中 誇士","kimarite":"逃"}, ...] または None
    """
    lines = _clean_text(html)
    full_text = " ".join(lines)

    if "まだ確定していません" in full_text or "結果はまだ" in full_text:
        return None  # レースがまだ終わっていない（正常系。ログ不要）

    # 見出しの「着順」は、すぐ近くに「車番」が続くもの（＝着順表の見出し）を選ぶ
    # 見出しは「車番」が1セルとは限らない（「車」「番」に分かれる等）ため、着順の直後（数トークン内）に
    # 「車番」「車」「選手名」「着差」のいずれかが続くものを着順表の見出しとみなす。
    _hdr_words = {"車番", "車", "番", "選手名", "着差"}
    header_idx = next(
        (i for i, t in enumerate(lines)
         if t == "着順" and any(x in _hdr_words for x in lines[i + 1:i + 6])), None)
    if header_idx is None:
        print(f"[DEBUG] {venue} {race_no}R(結果): 着順表の列見出し（着順・車番）が見つからず、結果を解析できませんでした。")
        return None

    data = lines[header_idx + 1:]
    name_re = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff]")
    non_name = RESULT_MARK_SET | RESULT_KIMARITE_SET | {"車番", "選手名", "着差", "上り", "決まり手", "S／B", "S/B", "勝敗因", "予想", "着順"}

    def _is_digit_1to9(t):
        return len(t) == 1 and t in "123456789"

    def _is_name(t):
        return bool(name_re.search(t)) and t not in non_name and not t.isdigit()

    # 各行の先頭位置（着順・車番・選手名 の並びの「着順」の位置）を探す
    starts = []
    for i in range(len(data) - 2):
        if _is_digit_1to9(data[i]) and _is_digit_1to9(data[i + 1]) and _is_name(data[i + 2]):
            starts.append(i)

    results = []
    seen_cars = set()
    for n, i in enumerate(starts):
        end = starts[n + 1] if n + 1 < len(starts) else len(data)
        # 次の行の先頭にある予想印（着順の直前）は、この行の範囲から外す
        if n + 1 < len(starts) and end - 1 > i and data[end - 1] in RESULT_MARK_SET:
            end -= 1
        car = int(data[i + 1])
        if car in seen_cars:
            continue  # 同じ車番が重複して拾われた場合（ページ下部の別表など）は最初の1つだけ使う
        seen_cars.add(car)
        kimarite = next((t for t in data[i + 3:end] if t in RESULT_KIMARITE_SET), None)
        results.append({"finish": int(data[i]), "car": car, "name": data[i + 2], "kimarite": kimarite})
        if len(results) >= 9:
            break

    if not results:
        snippet = " | ".join(lines[header_idx:header_idx + 60])
        print(f"[DEBUG] {venue} {race_no}R(結果): 着順データの解析に失敗しました。抜粋: {snippet}")
        return None

    results.sort(key=lambda r: r["finish"])
    return results


def extract_race_id_from_url(url):
    """racedetail URLから16桁のrace_idを取り出す（結果ページ取得用）"""
    m = re.search(r"/racedetail/(\d{14,18})/?", url)
    return m.group(1) if m else None


LAST_RESULT_DIAG = {}  # 直近の結果取得の診断情報（予想成績ログの原因調査用）
_DAY_RESULT_CACHE = {}  # {(venue, 開催ID14桁): {race_no: 結果}}（同じ開催日の結果ページを何度も取りに行かないため）


def _rows_from_tokens(data):
    """トークン列から「着順(1-9)・車番(1-9)・選手名」の並びの行を拾い、
    [(位置, 着順, 車番, 名前, 決まり手)] を返す。"""
    name_re = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff]")
    non_name = RESULT_MARK_SET | RESULT_KIMARITE_SET | {"車番", "選手名", "着差", "上り", "決まり手", "S／B", "S/B", "勝敗因", "予想", "着順", "着"}

    def d(t):
        return len(t) == 1 and t in "123456789"

    def nm(t):
        return bool(name_re.search(t)) and t not in non_name and not t.isdigit()

    starts = [i for i in range(len(data) - 2) if d(data[i]) and d(data[i + 1]) and nm(data[i + 2])]
    rows = []
    for n, i in enumerate(starts):
        end = starts[n + 1] if n + 1 < len(starts) else min(len(data), i + 12)
        end = min(end, i + 12)
        kim = next((t for t in data[i + 3:end] if t in RESULT_KIMARITE_SET), None)
        rows.append((i, int(data[i]), int(data[i + 1]), data[i + 2], kim))
    return rows


_NOT_NAME = {"枠", "連", "複", "単", "ワイド", "車", "枠複", "枠単", "2車複", "2車単", "3連複", "3連単", "着"}


def _is_name(t):
    """選手名らしい文字列か（払戻の見出し「枠」「連」などは除く）。"""
    return bool(re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", t)) and t not in _NOT_NAME and len(t) >= 2


def parse_day_results(html):
    """
    開催日ごとの「払戻金・結果一覧」ページ（/{競輪場}/raceresult/{開催ID14桁}/）から、
    全レースの着順を取り出す。戻り値: {race_no: [{"finish","car","name","kimarite"}, ...]}

    実ページのテキスト構造（実測）は、レースごとに
      「1R | Ａ級一般 | 出走表詳細 | 確定オッズ | 結果・払戻金詳細 | ダイジェスト映像 | 投票 |
        1着 | 2着 | 3着 | 4 | 5 | 6 | 7 |   ← 着順の見出し（出走人数ぶん）
        2 | 工藤 文彦 | 7 | 高橋 幸司 | 4 | 井上 将志 | 1 | 中武 | ... |   ← 着順どおりの 車番・選手名
        2 | 枠 | 連 | 複 | ...（払戻金）」
    の順。決まり手はこのページには無いので kimarite は None。
    """
    lines = _clean_text(html)
    markers = []  # (行位置, レース番号)
    for i, t in enumerate(lines):
        m = re.fullmatch(r"(\d{1,2})R", t)
        if m and any(x == "出走表詳細" for x in lines[i + 1:i + 5]):
            markers.append((i, int(m.group(1))))

    out = {}
    for n, (pos, race_no) in enumerate(markers):
        end = markers[n + 1][0] if n + 1 < len(markers) else len(lines)
        seg = lines[pos:end]
        try:
            k0 = seg.index("1着")
        except ValueError:
            continue
        if seg[k0:k0 + 3] != ["1着", "2着", "3着"]:
            continue
        i = k0 + 3  # 「3着」の次の位置
        # 見出し「4」「5」…を読む。ただし「4 | 氏名」のように直後が氏名なら、それは見出しではなく
        # 着順の行（車番+氏名）なので読まない（欠場・失格で着順の行が見出しより少ないレースで、
        # 見出しの数字を車番と取り違えていた不具合の対策）。
        size, lab = 3, 4
        while i < len(seg) and seg[i] == str(lab) and not (i + 1 < len(seg) and _is_name(seg[i + 1])):
            size, lab, i = lab, lab + 1, i + 1
        pairs, seen = [], set()
        while len(pairs) < size and i + 1 < len(seg) and len(seg[i]) == 1 and seg[i] in "123456789" \
                and _is_name(seg[i + 1]) and int(seg[i]) not in seen:
            seen.add(int(seg[i]))
            pairs.append((int(seg[i]), seg[i + 1]))
            i += 2
        if len(pairs) >= 3:
            out[race_no] = [{"finish": f + 1, "car": c, "name": nm, "kimarite": None}
                            for f, (c, nm) in enumerate(pairs)]
    return out


def fetch_race_result(venue, race_id):
    """
    race_id: racedetail URLに含まれる16桁のID（開催ID14桁+レース番号2桁）。
    1) レース詳細の結果表示（pageType=KS_RACE_CARD_PAGE_TYPE_SHOW_RESULT）を読み、
    2) 読めなければ、開催日の結果一覧ページ（raceresult/{開催ID14桁}/）から該当レースを拾う。
    """
    race_no = int(race_id[-2:])
    kaisai_id = race_id[:-2]
    diag = {"venue": venue, "race_id": race_id}
    LAST_RESULT_DIAG.clear()

    diag["primary"] = "skipped"

    key = (venue, kaisai_id)
    if key not in _DAY_RESULT_CACHE:
        day_url = f"{BASE}/{venue}/raceresult/{kaisai_id}/"
        day_html = _get(day_url)
        _DAY_RESULT_CACHE[key] = parse_day_results(day_html)
        lines = _clean_text(day_html)
        diag.update({"day_url": day_url, "day_html_len": len(day_html),
                     "day_races": sorted(_DAY_RESULT_CACHE[key]),
                     "day_text_head": " | ".join(lines[:120])[:1500] if not _DAY_RESULT_CACHE[key] else ""})
    day = _DAY_RESULT_CACHE[key]
    res = day.get(race_no)
    diag["day_parsed"] = bool(res)
    LAST_RESULT_DIAG.update(diag)
    return res or None


def fetch_all_todays_races(date=None):
    """
    当日開催されている全レースのデータを取得する。
    戻り値: [{"race_info":..., "racers":[...], "line_prediction_text": "..."}, ...]
    """
    date = date or datetime.date.today()
    venues = find_todays_venues(date)
    all_races = []
    for v in venues:
        try:
            race_urls = find_race_urls_for_venue(v["venue"], v["kaisai_date_id"], date)
        except requests.RequestException as e:
            print(f"[WARN] {v['venue']} のレース一覧取得に失敗: {e}")
            continue
        venue_success = 0
        for r in race_urls:
            try:
                race_info, racers, line_pred_text = fetch_race(v["venue"], r["race_no"], r["url"])
            except requests.RequestException as e:
                print(f"[WARN] {v['venue']} {r['race_no']}R の取得に失敗: {e}")
                continue
            if len(racers) < 5:
                print(f"[WARN] {v['venue']} {r['race_no']}R: 選手データを{len(racers)}件しか取得できませんでした（スキップ）")
                continue
            all_races.append({
                "race_info": race_info,
                "racers": racers,
                "line_prediction_text": line_pred_text,
                "url": r["url"],
            })
            venue_success += 1
        print(f"[INFO] {v['venue']}: {venue_success}/{len(race_urls)} レースの取得に成功しました。")
    print(f"[INFO] 合計 {len(all_races)} レース分のデータを取得しました（開催 {len(venues)} 場）。")
    return all_races
