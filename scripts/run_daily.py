# -*- coding: utf-8 -*-
"""
1時間おきに実行されるメインスクリプト（並び予想が日中〜夕方にかけて随時
公開されるため、1回の朝実行だけでは間に合わないレースがある。1時間おきに
再実行することで、後から公開された分も次の実行で拾えるようにしている）。
1. 本日開催のレースを全てスクレイピング
2. 各レースをAIモデルで計算
3. 前日以前に生成された競輪場フォルダを削除し（古いデータが残らないように）、
   docs/index.html（競輪場一覧）と docs/{venue}/index.html（レース一覧・タブ切替）を書き出す
   （GitHub Pagesで公開される）
"""

import os
import sys
import json
import shutil
import datetime
import traceback
from zoneinfo import ZoneInfo

# ログ出力（GitHub Actionsのコンソール）が実行環境のロケール設定次第で
# UTF-8以外にフォールバックし、日本語が文字化けして見えることがある。
# ここで明示的にUTF-8へ固定し、print() の表示自体が原因で「文字化けしている
# ように見える」ケースを切り分けられるようにする。
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except AttributeError:
    pass  # Python 3.6以前など reconfigure が無い環境では何もしない

from scraper import fetch_all_todays_races
from model import predict_race
from report import (ai_keshi, render_index, render_venue_page, render_venues_page, render_venue_bank_page,
                     render_high_prob_page, render_close_race_page,
                     render_value_page, render_overview_page, render_players_page,
                     render_venues_today_page, render_results_page, render_print_page, render_formula_page, VENUE_NAMES)
from course_records import update_course_records, get_course_record
from rivalry_records import update_rivalry_records
from prediction_log import refresh_log
from evaluation import build_report, save_report, load_report
from calibration import get_overrides, update_params, load_params
from form_records import update_form_records
from odds_alerts import compute_odds_value_alerts
from retrain_check import check_retrain_trigger
import buy_stats

JST = ZoneInfo("Asia/Tokyo")
DOCS_DIR = os.path.join(os.path.dirname(__file__), "..", "docs")


ODDS_HISTORY_PATH = os.path.join(DOCS_DIR, "_odds_history.json")
ODDS_HISTORY_MAX_SNAPSHOTS = 30  # 1レースあたり保持するスナップショット数の上限（1時間おき実行なら約1.25日分）


def update_odds_history(all_race_data, today, now_str):
    """
    投票の盛り上がり具合（発売票数）を毎時記録し、時系列データとして蓄積する。
    完全な3連単オッズの組み合わせ表はまだ取得できていないが（scraper.extract_betting_volume
    のdocstring参照）、発売票数の推移だけでも「投票が伸びているレース＝注目度が高い
    レース」の簡易な指標として使える。将来的にオッズの完全な組み合わせ表が取得できる
    ようになった際、同じ仕組みでそちらも時系列蓄積できるよう汎用的な構造にしてある。
    戻り値: {race_key: {"venue":,"race_no":,"venue_name":,"trend":{...}}, ...}（当日分のみ）
    """
    history = {}
    if os.path.exists(ODDS_HISTORY_PATH):
        try:
            with open(ODDS_HISTORY_PATH, "r", encoding="utf-8") as f:
                history = json.load(f)
        except (json.JSONDecodeError, OSError) as e:
            print(f"[WARN] docs/_odds_history.json の読み込みに失敗したため初期化します: {e}")
            history = {}

    today_str = today.isoformat()
    updated_count = 0
    for rd in all_race_data:
        info = rd["race_info"]
        vol = info.get("betting_volume")
        if not vol:
            continue
        race_key = f"{info['venue']}_{info['race_no']}_{today_str}"
        entry = history.setdefault(race_key, {
            "venue": info["venue"], "race_no": info["race_no"], "date": today_str, "snapshots": [],
        })
        snapshots = entry["snapshots"]
        # 直近のスナップショットと票数が同じ（サイト側オッズがまだ更新されていない）場合は
        # 記録を増やさない（1時間おき実行なので、変化が無い間は無駄にファイルを太らせない）
        if not snapshots or snapshots[-1]["ticket_total"] != vol["ticket_total"]:
            snapshots.append({"ts": now_str, "ticket_total": vol["ticket_total"], "as_of": vol.get("as_of")})
            updated_count += 1
        if len(snapshots) > ODDS_HISTORY_MAX_SNAPSHOTS:
            entry["snapshots"] = snapshots[-ODDS_HISTORY_MAX_SNAPSHOTS:]

    # 当日分以外（前日以前）のレースは削除し、ファイルサイズが際限なく増えないようにする
    history = {k: v for k, v in history.items() if v.get("date") == today_str}

    with open(ODDS_HISTORY_PATH, "w", encoding="utf-8") as f:
        json.dump(history, f, ensure_ascii=False, indent=2)
    print(f"[INFO] docs/_odds_history.json を更新しました（新規スナップショット{updated_count}件、当日{len(history)}レース分）。")

    # 各レースの投票トレンド（本日の最初のスナップショット比でどれだけ伸びたか）を返す
    trends = {}
    for race_key, entry in history.items():
        snaps = entry["snapshots"]
        if len(snaps) < 2:
            continue
        first, latest = snaps[0]["ticket_total"], snaps[-1]["ticket_total"]
        if first > 0:
            trends[race_key] = {
                "first": first, "latest": latest,
                "growth_pct": (latest - first) / first * 100,
                "snapshot_count": len(snaps),
            }
    return trends


def clean_stale_venue_dirs(active_venues):
    """
    docs/ 以下にある競輪場フォルダのうち、本日の開催に含まれないものを削除する。
    （前日以前のデータがそのまま残って古い予想が表示され続けるのを防ぐ）
    """
    if not os.path.isdir(DOCS_DIR):
        return
    all_known_slugs = set(VENUE_NAMES.keys())
    removed = []
    for name in os.listdir(DOCS_DIR):
        path = os.path.join(DOCS_DIR, name)
        if not os.path.isdir(path):
            continue
        if name in all_known_slugs and name not in active_venues:
            shutil.rmtree(path)
            removed.append(name)
    if removed:
        print(f"[INFO] 本日開催していない競輪場の古いフォルダを削除しました: {removed}")


RACES_CACHE = os.path.join(os.path.dirname(__file__), "..", "cache", "races_today.pkl.gz")


def _save_races_cache(races, today):
    import gzip, pickle
    try:
        os.makedirs(os.path.dirname(RACES_CACHE), exist_ok=True)
        with gzip.open(RACES_CACHE, "wb") as f:
            pickle.dump((today.isoformat(), races), f)
    except Exception as e:  # noqa: BLE001
        print(f"[WARN] 出走表の保存に失敗: {e}")


def _load_races_cache(today):
    import gzip, pickle
    try:
        with gzip.open(RACES_CACHE, "rb") as f:
            d, races = pickle.load(f)
    except Exception:  # noqa: BLE001
        return None
    return races if d == today.isoformat() else None


ODDS_FINAL_DIR = os.path.join(os.path.dirname(__file__), "..", "cache", "odds_final")


def _freeze_odds(kd_odds, races, today):
    """締切を過ぎたレースは、取れたオッズをファイルに残す。取れなかったら残したものを使う(レース後も予想・成績を見られるように)。
    ワイドのオッズも一緒に(alt_source / winticket_source の WIDE)"""
    import gzip
    import sys as _s
    os.makedirs(ODDS_FINAL_DIR, exist_ok=True)
    now = datetime.datetime.now(JST)
    if today > now.date():   # 12/29: 明日の分を前日に作るときは、締切を過ぎた扱いにしない(前日のオッズを最終として残さない)
        return kd_odds
    wmods = [m for m in (_s.modules.get("alt_source"), _s.modules.get("winticket_source")) if m is not None and hasattr(m, "WIDE")]
    kept = loaded = 0
    for race in races:
        info = race["race_info"]
        if info.get("source") == "winticket":
            continue
        key = (info["venue"], info["race_no"])
        hm = info.get("deadline") or ""
        try:
            h, m = map(int, hm.split(":"))
        except ValueError:
            continue
        if now < now.replace(hour=h, minute=m, second=0, microsecond=0):
            continue
        fn = os.path.join(ODDS_FINAL_DIR, f"{today.isoformat()}_{info['venue']}_{int(info['race_no'])}.json.gz")
        tri = kd_odds.get(key) or kd_odds.get((key[0], int(key[1])))
        if tri:
            wide = next((m.WIDE.get(key) or m.WIDE.get((key[0], int(key[1]))) for m in wmods if (m.WIDE.get(key) or m.WIDE.get((key[0], int(key[1]))))), None)
            with gzip.open(fn, "wt", encoding="utf-8") as f:
                json.dump({"tri": {"-".join(map(str, k)): v for k, v in tri.items()},
                           "wide": {"-".join(map(str, k)): v for k, v in (wide or {}).items()}}, f, separators=(",", ":"))
            kept += 1
        elif os.path.exists(fn):
            with gzip.open(fn, "rt", encoding="utf-8") as f:
                o = json.load(f)
            kd_odds[key] = {tuple(int(x) for x in k.split("-")): v for k, v in o["tri"].items()}
            if o.get("wide") and wmods:
                wmods[0].WIDE[key] = {tuple(int(x) for x in k.split("-")): v for k, v in o["wide"].items()}
            loaded += 1
    for f in os.listdir(ODDS_FINAL_DIR):   # 3日より前のものは消す
        if f[:10] < (today - datetime.timedelta(days=3)).isoformat():
            os.remove(os.path.join(ODDS_FINAL_DIR, f))
    if kept or loaded:
        print(f"[INFO] 終わったレースのオッズ: 保存{kept}・残したものを使う{loaded}")
    return kd_odds


def _light_rest(all_race_data, today, by_venue):
    """軽い更新: AIの買い目の記録・印刷ページ・場ごとのページ・見た目だけ"""
    try:
        import nb_log
        nb_log.log(all_race_data, today)
    except Exception as e:  # noqa: BLE001
        print(f"[WARN] AIの買い目の記録に失敗: {e}")
    try:
        with open(os.path.join(DOCS_DIR, "print.html"), "w", encoding="utf-8") as f:
            f.write(render_print_page(all_race_data, today))
    except Exception as e:  # noqa: BLE001
        print(f"[WARN] print.html の生成に失敗: {e}")
    for venue, rs in by_venue.items():
        try:
            os.makedirs(os.path.join(DOCS_DIR, venue), exist_ok=True)
            with open(os.path.join(DOCS_DIR, venue, "index.html"), "w", encoding="utf-8") as f:
                f.write(render_venue_page(venue, rs, today))
        except Exception as e:  # noqa: BLE001
            print(f"[WARN] {venue} のページの生成に失敗: {e}")
    try:
        import jra_layout
        jra_layout.skin_keirin_docs(DOCS_DIR)
    except Exception as e:  # noqa: BLE001
        print(f"[WARN] ページの見た目をそろえられませんでした: {e}")
    print("[INFO] 軽い更新(オッズの取り直し)が終わりました")


def _fix_titles(races, today):
    """レース名が取れていない(「級」が無い)レースは netkeirin のレース名で埋める(11/25: 「S B」と出ていた)"""
    import re
    bad = [r for r in races if "級" not in str(r["race_info"].get("title") or "")]
    if not bad:
        return
    try:
        import nk_api
        from alt_source import kd_code
        nk = {(str(x["jyo_cd"]).zfill(2), x["race_no"]): x.get("name") or "" for x in nk_api.race_list(today.strftime("%Y%m%d"))}
    except Exception as e:  # noqa: BLE001
        print(f"[WARN] レース名の取り直しに失敗: {e}")
        nk = {}
    n = 0
    for r in bad:
        info = r["race_info"]
        name = nk.get((kd_code(r.get("url")), int(info["race_no"]))) or ""
        if not name and re.fullmatch(r"[A-Za-zＡ-Ｚ ]{1,4}", str(info.get("title") or "")):
            name = ""   # 「S B」のような取り違えは消す
        elif not name:
            continue
        info["title"] = re.sub(r"\s+", "", name)   # netkeirin は「Ｓ級　一　般」のように字の間に空白がある
        n += 1
    print(f"[INFO] レース名を{n}件直しました")


def main():
    # GitHub Actionsのランナーは基本的にUTCで動くため、日本時間の「今日」を明示的に計算する
    today = datetime.datetime.now(JST).date()
    # 12/27: KEIRIN_DATE=YYYY-MM-DD で、その日(明日など)の出走表と予想を作る(day_once.yml から)
    if os.environ.get("KEIRIN_DATE"):
        today = datetime.date.fromisoformat(os.environ["KEIRIN_DATE"])
    now_str = datetime.datetime.now(JST).strftime("%Y-%m-%d %H:%M")
    print(f"[INFO] {today} (JST) のレースを取得します...（実行時刻: {now_str}）")

    # 11/25: KEIRIN_LIGHT=1 のときは「オッズだけ取り直す軽い更新」(5分おき)。
    # 出走表は直前のフル更新が保存したものを使い、ページは index/print/場ごとだけ書き直す
    light = bool(os.environ.get("KEIRIN_LIGHT"))
    races = _load_races_cache(today) if light else None
    if light and not races:
        print("[INFO] 今日の出走表の保存がないため、軽い更新はしません")
        return
    # 12/27: 明日以降の日も Kドリームスから取る。まだ出走表が出ていないと今日のページが返るので、
    #   day_once.yml がログの「一致するページが見つかりませんでした」を見てページを書き換えないようにしている
    if races is None:
        try:
            races = fetch_all_todays_races(today)
        except Exception as e:
            print(f"[ERROR] レース取得中にエラーが発生しました: {e}")
            traceback.print_exc()
            races = []

    if not races:
        # kドリームズが取れない日（メンテナンス等）は winticket から同じ形式で取る
        try:
            import winticket_source
            races = winticket_source.fetch_all_todays_races(today)
            print(f"[INFO] kドリームズから取得できなかったため、winticketから {len(races)} レース取得しました。")
        except Exception as e:
            print(f"[ERROR] winticketからの取得にも失敗しました: {e}")
            traceback.print_exc()
            races = []

    print(f"[INFO] {len(races)} レース分のデータを取得しました。")
    _fix_titles(races, today)
    if not light:
        _save_races_cache(races, today)

    os.makedirs(DOCS_DIR, exist_ok=True)

    # 当地成績・対戦履歴・直近の調子の自前集計：締切を過ぎている（＝結果が出ている
    # 可能性が高い）レースだけ結果ページの取得を試みる（締切前のレースに毎回
    # アクセスするのを避けるための判定）。predict_race() が対戦履歴・調子を補正に
    # 使うため、予測を計算する前にこれらを更新しておく必要がある。
    now_hm = datetime.datetime.now(JST).strftime("%H:%M")
    finished_candidates = [
        {"venue": race["race_info"]["venue"], "race_no": race["race_info"]["race_no"], "url": race["url"]}
        for race in races
        if race["race_info"].get("deadline") and race["race_info"]["deadline"] < now_hm
    ] if not light else []   # 軽い更新では結果ページを取りに行かない(保存済みの集計を読むだけ)

    try:
        course_records, course_newly_processed = update_course_records(DOCS_DIR, finished_candidates, now_str)
    except Exception as e:
        print(f"[WARN] 当地成績（自前集計）の更新に失敗しました: {e}")
        course_records, course_newly_processed = {}, 0

    try:
        rivalry_records, _ = update_rivalry_records(DOCS_DIR, finished_candidates, now_str)
    except Exception as e:
        print(f"[WARN] 対戦履歴（自前集計）の更新に失敗しました: {e}")
        rivalry_records = {}

    try:
        form_records, _ = update_form_records(DOCS_DIR, finished_candidates, today.isoformat(), now_str)
    except Exception as e:
        print(f"[WARN] 直近の調子（自前集計）の更新に失敗しました: {e}")
        form_records = {}

    try:
        if not light:
          check_retrain_trigger(DOCS_DIR, course_newly_processed, today.isoformat())
    except Exception as e:
        print(f"[WARN] 再学習トリガーの判定に失敗しました: {e}")

    try:
        model_overrides = get_overrides(DOCS_DIR)  # 毎日の自動補正（calibration.py）で見直した設定
    except Exception as e:
        print(f"[WARN] モデル補正値の読み込みに失敗しました: {e}")
        model_overrides = {}
    if model_overrides:
        print(f"[INFO] 自動補正の設定を適用: {model_overrides}")

    # kドリームズのレースにも winticket と同じ「おすすめ予想」（補正・買い目の自動選択）を付けるため、
    # winticket から3連単オッズを集める（取れなければ補正AIの順位で代用）
    kd_odds = {}
    if any(r["race_info"].get("source") != "winticket" for r in races):
        try:
            import alt_source
            if alt_source.winticket_ok():
                import winticket_source
                kd_odds = winticket_source.fetch_odds_map(today)
            else:   # 11/15〜 winticket がアクセス制限中 → netkeirin のオッズ
                _fz = set()
                try:
                    for _f in os.listdir(ODDS_FINAL_DIR):
                        if _f.startswith(today.isoformat() + "_"):
                            _v, _n = _f[11:].rsplit(".json.gz", 1)[0].rsplit("_", 1)
                            _fz.add((_v, int(_n)))
                except FileNotFoundError:
                    pass
                kd_odds = alt_source.fetch_odds_map(races, today, frozen=_fz)
        except Exception as e:
            print(f"[WARN] kドリームズ用のオッズ取得に失敗しました（補正AIで代用）: {e}")
            kd_odds = {}
    # 12/29: netkeirin でオッズが取れなかったレースは、Kドリームスの racedetail に載っている3連単オッズを使う(GPの前日など)
    _kdn = 0
    for _r in races:
        _i = _r["race_info"]
        if _i.get("source") == "winticket" or not _i.get("kd_tri"):
            continue
        _k = (_i["venue"], _i["race_no"])
        if not (kd_odds.get(_k) or kd_odds.get((_k[0], int(_k[1])))):
            kd_odds[_k] = {tuple(int(x) for x in c.split("-")): v for c, v in _i["kd_tri"].items()}
            _kdn += 1
    if _kdn:
        print(f"[INFO] Kドリームスの3連単オッズで補ったレース: {_kdn}")
    try:   # 締切を過ぎたレースのオッズを残す(11/29: 終わったレースが「オッズ待ち」に戻らないように)
        kd_odds = _freeze_odds(kd_odds, races, today)
    except Exception as e:  # noqa: BLE001
        print(f"[WARN] 終わったレースのオッズの保存に失敗: {e}")

    # 「このレースの買い方」の判定の根拠：毎日の自動記録から集計した成績を画面に出す
    try:
        if not light:
            buy_stats.publish_hist(DOCS_DIR)
    except Exception as e:
        print(f"[WARN] 買い方の成績の読み込みに失敗しました（初期の文言を使います）: {e}")

    # 買うべきレース(wt_picks.py、この前に実行)が作った「推奨買い目」を各レースに付ける
    rec_board = {}
    try:
        with open(os.path.join(DOCS_DIR, "_race_board.json"), encoding="utf-8") as f:
            b = json.load(f)
        if b.get("date") == today.isoformat():
            rec_board = {(r.get("slug"), r["race_no"]): r for r in b["races"]}
    except (OSError, ValueError, KeyError):
        rec_board = {}
    try:
        from wt_manshaken import market_view
    except Exception as e:  # numpy が無い等
        print(f"[WARN] 万車率の計算を使えません: {e}")
        market_view = None

    ai_keshi_map = {}
    all_race_data = []
    try:   # 12/10: EXデータの時間帯(その場のその日の1Rの締切時刻)
        import ml_ai
        for race in races:
            v, dl = race["race_info"]["venue"], race["race_info"].get("deadline") or ""
            if ":" in dl:
                h = int(dl.split(":")[0]) + int(dl.split(":")[1]) / 60
                ml_ai.SLOT[v] = min(ml_ai.SLOT.get(v, 99), h)
    except Exception as e:  # noqa: BLE001
        print(f"[WARN] 時間帯: {e}")
    for race in races:
        try:
            result = predict_race(
                race["racers"], race["line_prediction_text"],
                venue_slug=race["race_info"]["venue"],
                rivalry_records=rivalry_records, form_records=form_records,
                settings=model_overrides or None,
                race_title=race["race_info"].get("title"),
            )
        except Exception as e:
            print(f"[WARN] {race['race_info']['venue']} {race['race_info']['race_no']}R の計算に失敗: {e}")
            result = None
        if result:
            try:   # 選手コメントでAIの1着率を補正(11/27)。コメントは出走表(netkeirin/winticket)か、買うべきレースの記録から
                import comment_adj
                _br = rec_board.get((race["race_info"]["venue"], race["race_info"]["race_no"])) or {}
                _cm = {str(r.get("car") or r.get("number") or ""): (r.get("comment") or "") for r in race["racers"]}
                for _k, _v in (_br.get("comments") or {}).items():
                    if _v and not _cm.get(str(_k)):
                        _cm[str(_k)] = _v
                comment_adj.apply(result, _cm)
            except Exception as e:  # noqa: BLE001
                print(f"[WARN] コメント補正に失敗: {e}")
            # 全レースを実績に合わせて補正（オッズがあれば人気ベース、無ければAIを補正）。
            # winticket のレースは自前のオッズ、kドリームズのレースは winticket から集めたオッズを使う
            try:
                import market_fix
                if race["race_info"].get("source") == "winticket":
                    odds = race.get("wt_odds")
                else:
                    odds = kd_odds.get((race["race_info"]["venue"], race["race_info"]["race_no"]))
                mtc = None
                try:  # 締切まで何分か(早いオッズほど確率を尖らせる)
                    hh, mm = map(int, str(race["race_info"].get("deadline") or "").split(":")[:2])
                    _now = datetime.datetime.now(JST)
                    mtc = (hh * 60 + mm) - (_now.hour * 60 + _now.minute)
                    mtc = mtc if mtc >= -30 else None
                except (ValueError, TypeError):
                    mtc = None
                market_fix.apply(result, race["racers"], odds, minutes_to_close=mtc)
                try:   # ワイドのオッズ(下限)。参考の買い方(S級・チャレンジのワイド)に使う
                    _k = (race["race_info"]["venue"], race["race_info"]["race_no"])
                    if race["race_info"].get("source") == "winticket":
                        result["wide_odds"] = race.get("wt_wide") or {}
                    else:
                        import sys as _sys
                        _w = {}
                        for _mn in ("alt_source", "winticket_source"):
                            _m = _sys.modules.get(_mn)
                            if _m and getattr(_m, "WIDE", None):
                                _w = _m.WIDE.get(_k) or _m.WIDE.get((_k[0], int(_k[1]))) or _w
                        result["wide_odds"] = _w
                except Exception as _e:  # noqa: BLE001
                    print(f"[WARN] ワイドのオッズ付けに失敗: {_e}")
                try:   # 12/6: 3連複・2車複のオッズ(新しいページのオッズ表・計算用)
                    _k = (race["race_info"]["venue"], race["race_info"]["race_no"])
                    if race["race_info"].get("source") == "winticket":
                        result["trio_odds"] = race.get("wt_trio") or {}; result["quin_odds"] = race.get("wt_quin") or {}
                    else:
                        import sys as _sys
                        for _nm, _attr in (("trio_odds", "TRIO"), ("quin_odds", "QUIN")):
                            _v = {}
                            for _mn in ("alt_source", "winticket_source"):
                                _m = _sys.modules.get(_mn)
                                if _m and getattr(_m, _attr, None):
                                    _v = getattr(_m, _attr).get(_k) or getattr(_m, _attr).get((_k[0], int(_k[1]))) or _v
                            result[_nm] = _v
                except Exception as _e:  # noqa: BLE001
                    print(f"[WARN] 3連複・2車複のオッズ付けに失敗: {_e}")
                from formula import is_girls
                market_fix.ana_plan(result, odds, is_girls(result["rows"], race["race_info"].get("title", "")))
            except Exception as e:
                print(f"[WARN] {race['race_info']['venue']} {race['race_info']['race_no']}R の補正に失敗: {e}")
        info = race["race_info"]
        br = rec_board.get((info["venue"], info["race_no"]))
        if br and br.get("man") is not None:
            # 買うべきレースのページと同じ値(直近3回の中央値)を使う。ページごとに数字が違うと混乱するため
            info["manshaken"] = {k: br.get(k) for k in ("man", "q25", "q50", "q75", "chu")}
        else:
            try:
                odds = race.get("wt_odds") if info.get("source") == "winticket" else kd_odds.get((info["venue"], info["race_no"]))
                info["manshaken"] = market_view(odds) if (market_view and odds) else None
            except Exception as e:
                print(f"[WARN] {info['venue']} {info['race_no']}R の万車率の計算に失敗: {e}")
                info["manshaken"] = None
        info["recommend"] = br.get("rec") if br else None
        info["hit"] = br.get("hit") if br else None
        if br and br.get("comments") and result:  # 前検コメント(ウィンチケット)。新聞の「自力」印に使う
            for row in result.get("rows", []):
                if not row.get("comment"):
                    row["comment"] = br["comments"].get(str(row["car"]), "")
        info["ai_keshi"] = ai_keshi(result)
        ai_keshi_map[f'{info["venue"]}:{info["race_no"]}'] = info["ai_keshi"]
        all_race_data.append({"race_info": race["race_info"], "prediction": result, "url": race.get("url"), "racers": race.get("racers")})

    # AI推奨の組(消し目)を保存: 買うべきレース(wt_picks.py)が次の更新で穴目・ルールから外すのに使う
    try:
        with open(os.path.join(DOCS_DIR, "_ai_keshi.json"), "w", encoding="utf-8") as f:
            json.dump(dict(date=today.isoformat(), races=ai_keshi_map), f, ensure_ascii=False)
    except OSError as e:
        print(f"[WARN] 消し目の保存に失敗: {e}")
    try:
        odds_trends = update_odds_history(all_race_data, today, now_str)
    except Exception as e:
        print(f"[WARN] オッズ履歴（発売票数）の記録に失敗しました: {e}")
        odds_trends = {}
    for rd in all_race_data:
        info = rd["race_info"]
        race_key = f"{info['venue']}_{info['race_no']}_{today.isoformat()}"
        info["odds_trend"] = odds_trends.get(race_key)

    try:
        odds_alerts = compute_odds_value_alerts(all_race_data)
        alerted_keys = {(a["venue"], a["race_no"]) for a in odds_alerts}
    except Exception as e:
        print(f"[WARN] オッズ妙味アラートの判定に失敗しました: {e}")
        alerted_keys = set()
    for rd in all_race_data:
        info = rd["race_info"]
        info["odds_value_alert"] = (info["venue"], info["race_no"]) in alerted_keys

    for rd in all_race_data:
        if not rd["prediction"]:
            continue
        venue = rd["race_info"]["venue"]
        for row in rd["prediction"]["rows"]:
            row["course_record"] = get_course_record(course_records, row["name"], venue)

    if os.environ.get("KEIRIN_DUMP"):  # 表示の確認用: 計算済みのレースデータを保存(本番では使わない)
        import pickle
        with open(os.environ["KEIRIN_DUMP"], "wb") as f:
            pickle.dump((all_race_data, today), f)

    by_venue = {}
    for rd in all_race_data:
        by_venue.setdefault(rd["race_info"]["venue"], []).append(rd)

    # 本日開催していない競輪場の古いフォルダ（前日以前のデータ）を先に削除
    if not light:
        clean_stale_venue_dirs(set(by_venue.keys()))

    # 終わったレースの結果を取る(トップのカード・AI相手選びに結果を出すため)。12/31: 全体の更新でも、ページを作る前に取る
    #   (前は全体の更新では後で取っていたので、1時間おきの軽い更新が止まっていると、ページに結果が1回遅れでしか出なかった)
    if True:
        try:
            import nb_log
            nb_log.ensure(all_race_data, today)
            nb_log.tally(max_fetch=40 if light else 150)
        except Exception as e:  # noqa: BLE001
            print(f"[WARN] 結果の取得に失敗: {e}")
    # トップページ（競輪場一覧）
    # 11/21: トップはJRA週末AI予想と同じ形(会場タブ → レースタブ → 表)。前の競輪場一覧の形は today.html に残す
    from report import render_jra_index
    try:
        index_html = render_jra_index(all_race_data, today)
    except Exception as e:  # noqa: BLE001
        print(f"[WARN] JRA形のトップページを作れませんでした({e})。前の形で出します")
        index_html = render_index(all_race_data, today)
    with open(os.path.join(DOCS_DIR, "index.html"), "w", encoding="utf-8") as f:
        f.write(index_html)
    with open(os.path.join(DOCS_DIR, "today.html"), "w", encoding="utf-8") as f:
        f.write(render_index(all_race_data, today))
    print("[INFO] docs/index.html を書き出しました。")
    try:   # AI相手選び(aite.html と出目確率のデータ)
        import aite
        aite.write(all_race_data, today, DOCS_DIR)
    except Exception as e:  # noqa: BLE001
        print(f"[WARN] AI相手選びを書き出せませんでした: {e}")

    if light:
        _light_rest(all_race_data, today, by_venue)
        return

    # 予想成績：今日の予想を記録し、締切を過ぎたレースの結果と照合する（失敗しても他の処理は続ける）
    try:
        prediction_log, _, _ = refresh_log(DOCS_DIR, all_race_data, today, now_hm)
    except Exception as e:
        print(f"[WARN] 予想成績ログの更新に失敗しました: {e}")
        prediction_log = {}

    # 買い方の成績ログ：締切前のおすすめを記録し、結果が出たレースを答え合わせして成績を増やす
    try:
        buy_stats.update(DOCS_DIR, all_race_data, prediction_log, today, now_hm)
    except Exception as e:
        print(f"[WARN] 買い方の成績ログの更新に失敗しました: {e}")

    # 検証・資金管理ページ：回収率の信頼区間・前向き検証・CLV・仮想資金（失敗しても他の処理は止めない）
    try:
        import edge_page
        edge_page.build(DOCS_DIR, today)
        print("[INFO] docs/edge.html を書き出しました。")
    except Exception as e:
        print(f"[WARN] 検証ページの生成に失敗しました: {e}")

    # モデルの毎日の自動補正：答え合わせ済みのレースから、1着率の絞り込みを見直す（1日1回）
    try:
        model_params = update_params(DOCS_DIR, prediction_log, today) if prediction_log else load_params(DOCS_DIR)
    except Exception as e:
        print(f"[WARN] モデルの自動補正に失敗しました: {e}")
        model_params = {}

    # 確率の質・校正・前向き検証の評価（docs/_eval_report.json）。失敗しても他の処理は止めない。
    try:
        eval_report = build_report(prediction_log, today) if prediction_log else {}
        if eval_report:
            save_report(DOCS_DIR, eval_report)
    except Exception as e:
        print(f"[WARN] 予想の評価レポートの作成に失敗しました: {e}")
        eval_report = load_report(DOCS_DIR)

    # AIの買い目(11/24〜)の記録と採点。成績ページに回収率を出す
    nb_html = ""
    try:
        import nb_log
        nb_log.tally()
        nb_log.log(all_race_data, today)
        nb_html = nb_log.section_html()   # 12/1夜: 赤青の色分けをやめたので色の成績欄も出さない(記録は続ける)
    except Exception as e:
        print(f"[WARN] AIの買い目の記録・採点に失敗しました: {e}")

    # 全競輪場横断の集計ページ（本命が堅い／拮抗／妙味／全レース早見表）。
    # 1ページの失敗が他のページや日次処理全体を止めないよう、ページごとに独立して書き出す。
    for filename, render_fn in (
        ("high_prob.html", render_high_prob_page),
        ("close_race.html", render_close_race_page),
        ("results.html", lambda data, d: render_results_page(prediction_log, d, model_params, eval_report).replace('<main class="wide">', '<main class="wide">' + nb_html, 1)),
        ("print.html", render_print_page),
    ):
        try:
            page_html = render_fn(all_race_data, today)
            with open(os.path.join(DOCS_DIR, filename), "w", encoding="utf-8") as f:
                f.write(page_html)
            print(f"[INFO] docs/{filename} を書き出しました。")
        except Exception as e:
            print(f"[WARN] docs/{filename} の生成に失敗しました: {e}")

    # 全競輪場データページ（バンク情報。物理的な施設特性なので日々変わらない）
    venues_html = render_venues_page(today)
    with open(os.path.join(DOCS_DIR, "venues.html"), "w", encoding="utf-8") as f:
        f.write(venues_html)
    print("[INFO] docs/venues.html を書き出しました。")

    # 競輪場ごとのページ（レース一覧・タブ切替）
    for venue, races_for_venue in by_venue.items():
        venue_dir = os.path.join(DOCS_DIR, venue)
        os.makedirs(venue_dir, exist_ok=True)
        venue_html = render_venue_page(venue, races_for_venue, today)
        with open(os.path.join(venue_dir, "index.html"), "w", encoding="utf-8") as f:
            f.write(venue_html)
        print(f"[INFO] docs/{venue}/index.html を書き出しました。")

    # 全43競輪場のバンクデータページ（本日開催していない場も含め、常に全場分を書き出す。
    # clean_stale_venue_dirs で本日非開催の場のフォルダごと削除されるため、その後に
    # 改めて全場分を用意することでリンク切れを防ぐ）
    for venue in VENUE_NAMES:
        venue_dir = os.path.join(DOCS_DIR, venue)
        os.makedirs(venue_dir, exist_ok=True)
        bank_html = render_venue_bank_page(venue, today)
        with open(os.path.join(venue_dir, "bank.html"), "w", encoding="utf-8") as f:
            f.write(bank_html)
    print(f"[INFO] docs/{{venue}}/bank.html を全{len(VENUE_NAMES)}場分書き出しました。")

    try:   # 11/21: ほかのページもJRAと同じ見た目のヘッダーに
        import jra_layout
        jra_layout.skin_keirin_docs(DOCS_DIR)
    except Exception as e:  # noqa: BLE001
        print(f"[WARN] ページの見た目をそろえられませんでした: {e}")

    # 通知チェック用の軽量な締切一覧キャッシュ（毎回スクレイピングし直さずに済むように）
    deadlines_cache = [
        {
            "venue": rd["race_info"]["venue"],
            "venue_name": VENUE_NAMES.get(rd["race_info"]["venue"], rd["race_info"]["venue"]),
            "race_no": rd["race_info"]["race_no"],
            "deadline": rd["race_info"].get("deadline"),
        }
        for rd in all_race_data if rd["race_info"].get("deadline")
    ]
    with open(os.path.join(DOCS_DIR, "_deadlines.json"), "w", encoding="utf-8") as f:
        json.dump({"date": today.isoformat(), "races": deadlines_cache}, f, ensure_ascii=False, indent=2)
    print(f"[INFO] docs/_deadlines.json を書き出しました（{len(deadlines_cache)}件）。")

    if len(races) == 0:
        print("[WARN] 取得できたレースが0件でした。サイト構造が変わっている可能性があります。")
        # 0件でもワークフロー自体は失敗させない（毎日の通知を止めないため）


if __name__ == "__main__":
    main()
