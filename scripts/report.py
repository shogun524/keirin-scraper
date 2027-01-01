# -*- coding: utf-8 -*-
"""
1日分のレース予測結果を、スマホでそのまま見られる静的HTMLレポートに変換する。
GitHub Pages で公開する docs/ 以下のファイルを生成する。

構成：
  docs/index.html        … 競輪場の一覧（本日開催しているところだけ明るく表示）
  docs/{venue}/index.html … その競輪場のレース一覧（タブでレースを切り替え）
"""

import datetime
import html
import json
import math
import os
import re
from zoneinfo import ZoneInfo
from model import KIMARITE_LABELS, KIMARITE
import honmei_tags  # noqa: E402
from venue_data import VENUE_BANK_DATA, bank_class, straight_tendency, kimarite_venue_average

VENUE_NAMES = {
    "hakodate": "函館", "aomori": "青森", "iwakitaira": "いわき平",
    "yahiko": "弥彦", "maebashi": "前橋", "toride": "取手", "utsunomiya": "宇都宮",
    "omiya": "大宮", "seibuen": "西武園", "keiokaku": "京王閣", "tachikawa": "立川",
    "matsudo": "松戸", "chiba": "千葉", "kawasaki": "川崎", "hiratsuka": "平塚",
    "odawara": "小田原", "ito": "伊東", "shizuoka": "静岡",
    "nagoya": "名古屋", "gifu": "岐阜", "ogaki": "大垣", "toyohashi": "豊橋",
    "toyama": "富山", "matsusaka": "松阪", "yokkaichi": "四日市",
    "fukui": "福井", "nara": "奈良", "mukomachi": "向日町", "wakayama": "和歌山", "kishiwada": "岸和田",
    "tamano": "玉野", "hiroshima": "広島", "hofu": "防府",
    "takamatsu": "高松", "komatsushima": "小松島", "kochi": "高知", "matsuyama": "松山",
    "kokura": "小倉", "kurume": "久留米", "takeo": "武雄", "sasebo": "佐世保",
    "beppu": "別府", "kumamoto": "熊本",
}
VENUE_GRID = [
    ["hakodate", "aomori", "iwakitaira", "yahiko"],
    ["maebashi", "toride", "utsunomiya", "omiya"],
    ["seibuen", "keiokaku", "tachikawa", "matsudo"],
    ["chiba", "kawasaki", "hiratsuka", "odawara"],
    ["ito", "shizuoka", "nagoya", "gifu"],
    ["ogaki", "toyohashi", "toyama", "matsusaka"],
    ["yokkaichi", "fukui", "nara", "mukomachi"],
    ["wakayama", "kishiwada", "tamano", "hiroshima"],
    ["hofu", "takamatsu", "komatsushima", "kochi"],
    ["matsuyama", "kokura", "kurume", "takeo"],
    ["sasebo", "beppu", "kumamoto"],
]

CAR_COLORS = {
    1: ("#ffffff", "#1b2430"), 2: ("#1b1b1b", "#ffffff"), 3: ("#d8322a", "#ffffff"),
    4: ("#1f5fc4", "#ffffff"), 5: ("#e8c221", "#1b2430"), 6: ("#2f8f4e", "#ffffff"),
    7: ("#e07a1f", "#ffffff"), 8: ("#e2699a", "#ffffff"), 9: ("#8a5fb0", "#ffffff"),
}
KIMARITE_COLORS = {"逃": "#c1443b", "捲": "#e07a1f", "差": "#1f5fc4", "マ": "#2f8f4e"}

COMMON_STYLE = """
  :root{
    --board:#0f2018; --board2:#1a3226; --paper:#faf6ec; --paper2:#f1ead4;
    --ink:#182420; --ink-soft:#5c6b60; --line:#ddd2ae; --gold:#c69a4e;
    --pine:#2f6b4f; --brick:#a8402f; --slate:#3a6486;
    /* 旧変数名のエイリアス（既存CSSルールとの互換性維持のため） */
    --navy:var(--board); --navy2:var(--board2); --border:var(--line);
  }
  *{box-sizing:border-box;}
  html{ -webkit-text-size-adjust:100%; }
  body{ margin:0; background:var(--paper); color:var(--ink); font-family:"Hiragino Sans","Hiragino Kaku Gothic ProN","Yu Gothic","Noto Sans JP","Meiryo",sans-serif; }
  .num{ font-variant-numeric:tabular-nums; font-feature-settings:"tnum" 1; }
  header{ background:linear-gradient(155deg,var(--board),var(--board2)); color:#fff; padding:20px 18px 0; }
  header .top-row{ display:flex; justify-content:space-between; align-items:baseline; flex-wrap:wrap; gap:8px; }
  header h1{ margin:0; font-size:20px; font-family:"Hiragino Sans","Hiragino Kaku Gothic ProN","Yu Gothic","Noto Sans JP","Meiryo",sans-serif; font-weight:700; letter-spacing:.02em; }
  header h1 a{ border-bottom:1px solid rgba(255,255,255,.35); padding-bottom:1px; }
  header .date{ color:var(--gold); font-size:12.5px; font-family:"Hiragino Sans","Hiragino Kaku Gothic ProN","Yu Gothic","Noto Sans JP","Meiryo",sans-serif; }
  header p{ margin:7px 0 0; color:#bcc9bf; font-size:12.5px; }
  header p.tagline{ color:#a9bcae; }
  header nav.top-nav{ margin-top:8px; display:flex; flex-wrap:wrap; gap:4px 14px; }
  header nav.top-nav a{ font-size:12px; color:#cdd9ce; border-bottom:1px solid rgba(255,255,255,.3); }
  .gate-stripe{ display:flex; height:5px; margin-top:16px; }
  .gate-stripe span{ flex:1; }
  a{ color:inherit; text-decoration:none; }
  footer{ text-align:center; color:var(--ink-soft); font-size:11px; padding:26px 14px 30px; line-height:1.7; }
"""

GATE_STRIPE_CAR_ORDER = [1, 2, 3, 4, 5, 6, 7, 8, 9]


def gate_stripe_html():
    """9車の公式カラーを並べた帯。競輪の発走ゲートの並びをモチーフにした共通の装飾要素。"""
    bars = "".join(f'<span style="background:{car_color(c)[0]};"></span>' for c in GATE_STRIPE_CAR_ORDER)
    return f'<div class="gate-stripe">{bars}</div>'


def car_color(car):
    return CAR_COLORS.get(((car - 1) % 9) + 1, ("#888", "#fff"))


def svg_bar_chart(rows, height=170):
    by_car = sorted(rows, key=lambda r: r["car"])
    n = len(by_car)
    width = max(n * 46, 260)
    max_val = max((r["adjusted"] for r in by_car), default=1) or 1
    bar_w = 28
    gap = (width - n * bar_w) / (n + 1)
    plot_h = height - 34

    bars = ""
    for i, r in enumerate(by_car):
        x = gap + i * (bar_w + gap)
        h = max((r["adjusted"] / max_val) * plot_h, 2)
        y = plot_h - h + 10
        bg, fg = car_color(r["car"])
        bars += f"""
        <rect x="{x:.1f}" y="{y:.1f}" width="{bar_w}" height="{h:.1f}" fill="{bg}" stroke="#1b2430" stroke-width="1" rx="3"/>
        <text x="{x+bar_w/2:.1f}" y="{y-4:.1f}" font-size="10" text-anchor="middle" fill="#1b2430">{r['adjusted']:.1f}%</text>
        <text x="{x+bar_w/2:.1f}" y="{plot_h+24:.1f}" font-size="11" text-anchor="middle" fill="{fg}"
              style="paint-order:stroke; stroke:{bg}; stroke-width:5px;">{r['car']}</text>"""

    return f"""<svg viewBox="0 0 {width} {height}" width="100%" style="max-width:{width}px; display:block; margin:0 auto;">
      <line x1="0" y1="{plot_h+10:.1f}" x2="{width}" y2="{plot_h+10:.1f}" stroke="var(--line)" stroke-width="1"/>
      {bars}
    </svg>"""


def svg_donut_chart(kimarite_ratio, size=150):
    cx = cy = size / 2
    r_outer = size / 2 - 6
    r_inner = r_outer * 0.55
    total = sum(kimarite_ratio.values()) or 1
    start_angle = -90
    paths = ""
    legend = ""
    import math as _m
    for t in KIMARITE:
        val = kimarite_ratio.get(t, 0)
        frac = val / total
        angle = frac * 360
        end_angle = start_angle + angle
        large_arc = 1 if angle > 180 else 0

        def pt(a, r):
            rad = _m.radians(a)
            return cx + r * _m.cos(rad), cy + r * _m.sin(rad)

        x1o, y1o = pt(start_angle, r_outer)
        x2o, y2o = pt(end_angle, r_outer)
        x1i, y1i = pt(end_angle, r_inner)
        x2i, y2i = pt(start_angle, r_inner)
        color = KIMARITE_COLORS[t]
        if frac > 0.001:
            paths += (f'<path d="M{x1o:.1f},{y1o:.1f} A{r_outer:.1f},{r_outer:.1f} 0 {large_arc} 1 {x2o:.1f},{y2o:.1f} '
                       f'L{x1i:.1f},{y1i:.1f} A{r_inner:.1f},{r_inner:.1f} 0 {large_arc} 0 {x2i:.1f},{y2i:.1f} Z" '
                       f'fill="{color}"/>')
        legend += (f'<div style="display:flex;align-items:center;gap:5px;font-size:11.5px;">'
                   f'<span style="width:10px;height:10px;border-radius:2px;background:{color};display:inline-block;"></span>'
                   f'{KIMARITE_LABELS[t]} {val:.0f}%</div>')
        start_angle = end_angle

    return f"""<div style="display:flex;align-items:center;gap:14px;flex-wrap:wrap;justify-content:center;">
      <svg viewBox="0 0 {size} {size}" width="{size}" height="{size}">{paths}</svg>
      <div style="display:flex;flex-direction:column;gap:4px;">{legend}</div>
    </div>"""


def svg_track_diagram(circumference, literal_straight, center_cant, width=360, height=260):
    """
    競輪場のコースレイアウト概略図（スタジアム形＝直線+半円のトラック）。
    周長（333/400/500）に応じて直線部分の長さを変え、実際の規模差を反映する。
    コーナー半径は固定にすることで、どのクラスでもラベルがviewBox内に収まるようにしている。
    数値の正確なジオメトリ図ではなく、相対的な形の違いを伝える模式図。
    """
    bclass = bank_class(circumference)
    # 周長クラスごとの直線部分の長さ（333は小回りで直線が短く、500は大回りで直線が長い）
    straight_lengths = {"333": 46, "400": 78, "500": 118}
    straight_len = straight_lengths.get(bclass, straight_lengths["400"])
    r = 62  # コーナー半径（固定。これによりどのクラスでも縦方向のレイアウトが揃う）

    cx, cy = width / 2, height / 2 - 4
    x_left = cx - straight_len / 2
    x_right = cx + straight_len / 2
    y_top = cy - r
    y_bottom = cy + r

    outer_path = (
        f"M{x_left:.1f},{y_top:.1f} "
        f"L{x_right:.1f},{y_top:.1f} "
        f"A{r:.1f},{r:.1f} 0 0 1 {x_right:.1f},{y_bottom:.1f} "
        f"L{x_left:.1f},{y_bottom:.1f} "
        f"A{r:.1f},{r:.1f} 0 0 1 {x_left:.1f},{y_top:.1f} Z"
    )
    inner_r = r * 0.66
    ix_left, ix_right = cx - straight_len / 2, cx + straight_len / 2
    iy_top, iy_bottom = cy - inner_r, cy + inner_r
    inner_path = (
        f"M{ix_left:.1f},{iy_top:.1f} "
        f"L{ix_right:.1f},{iy_top:.1f} "
        f"A{inner_r:.1f},{inner_r:.1f} 0 0 1 {ix_right:.1f},{iy_bottom:.1f} "
        f"L{ix_left:.1f},{iy_bottom:.1f} "
        f"A{inner_r:.1f},{inner_r:.1f} 0 0 1 {ix_left:.1f},{iy_top:.1f} Z"
    )

    straight_label = f"みなし直線 {literal_straight}m" if literal_straight is not None else ""
    cant_label = f"カント {center_cant}" if center_cant else ""

    return f"""<svg viewBox="0 0 {width} {height}" width="100%" style="max-width:{width}px; display:block; margin:0 auto;">
      <path d="{outer_path}" fill="none" stroke="#0e1b2b" stroke-width="14" stroke-linejoin="round"/>
      <path d="{outer_path}" fill="#f6f3ec" stroke="var(--gold)" stroke-width="1.5" stroke-linejoin="round"/>
      <path d="{inner_path}" fill="none" stroke="#b8ab8a" stroke-width="1" stroke-dasharray="3,3"/>
      <line x1="{x_right - 6:.1f}" y1="{y_top+7:.1f}" x2="{x_right - 6:.1f}" y2="{y_bottom-7:.1f}" stroke="var(--brick)" stroke-width="2"/>
      <text x="{cx:.1f}" y="{y_top - 16:.1f}" font-size="14" text-anchor="middle" fill="#0e1b2b" font-weight="700">1周 {circumference or '—'}</text>
      <text x="{cx:.1f}" y="{y_bottom + 24:.1f}" font-size="11" text-anchor="middle" fill="var(--ink-soft)">{straight_label}</text>
      <text x="{cx:.1f}" y="{y_bottom + 40:.1f}" font-size="10" text-anchor="middle" fill="#8a9099">{cant_label}</text>
      <text x="{x_right - 6:.1f}" y="{y_top - 2:.1f}" font-size="9.5" text-anchor="end" fill="var(--brick)">ゴール</text>
    </svg>"""


KIMARITE_DISPLAY = [t for t in KIMARITE if t != "マ"]  # マーク（マ）は表示から除外


def render_kimarite_table(kimarite_ratio, venue_slug=None):
    venue_avg = kimarite_venue_average(venue_slug) if venue_slug else None
    venue_name = VENUE_NAMES.get(venue_slug, venue_slug) if venue_slug else ""

    cells = "".join(f"<th>{KIMARITE_LABELS[t]}</th>" for t in KIMARITE_DISPLAY)
    vals = ""
    for t in KIMARITE_DISPLAY:
        v = kimarite_ratio.get(t, 0)
        if venue_avg and t in venue_avg:
            diff = v - venue_avg[t]
            if abs(diff) < 0.1:
                cell_html = '<span class="dim">±0.0%</span>'
            else:
                arrow = "↑" if diff > 0 else "↓"
                cls = "delta-up" if diff > 0 else "delta-down"
                cell_html = f'<span class="{cls}">{abs(diff):.1f}%{arrow}</span>'
        else:
            cell_html = '<span class="dim">-</span>'
        vals += f"<td>{cell_html}</td>"

    avg_note = ""
    if venue_avg:
        avg_note = (f"<p class='dim' style='margin:4px 0 0;'>{venue_name}競輪の場平均"
                     f"（1着・A級7車ベース、<a href='bank.html'>詳細</a>）と比べた今回の予測構成比の上昇率／低下率です。</p>")
    else:
        avg_note = "<p class='dim' style='margin:4px 0 0;'>この競輪場の場平均データはまだありません。</p>"

    return f"""
    <table class="main kimarite-table"><thead><tr>{cells}</tr></thead><tbody><tr>{vals}</tr></tbody></table>
    {avg_note}"""


import json as _json


def build_matrix_payload(racers, second_place_matrix, full_third_place_data, top_car):
    """タップ式ウィジェット用に、1着→2着→3着の確率データを全組み合わせ分JSON化する。"""
    by_car = sorted(racers, key=lambda r: r["car"])
    name_by_car = {r["car"]: r["name"] for r in by_car}

    def entry(car, name, prob):
        bg, fg = car_color(car)
        return {"car": car, "name": name, "prob": round(prob, 1), "bg": bg, "fg": fg}

    data = {}
    for r in by_car:
        car = r["car"]
        second_list = [entry(c["car"], name_by_car.get(c["car"], ""), c["prob"])
                       for c in second_place_matrix.get(car, [])]
        third_by_second = {
            str(second_car): [entry(c["car"], name_by_car.get(c["car"], ""), c["prob"]) for c in candidates]
            for second_car, candidates in full_third_place_data.get(car, {}).items()
        }
        default_second = second_list[0]["car"] if second_list else None
        data[str(car)] = {"second": second_list, "third_by_second": third_by_second, "default_second": default_second}

    cars_meta = [{"car": r["car"], **dict(zip(("bg", "fg"), car_color(r["car"])))} for r in by_car]
    return {"default": top_car, "cars": cars_meta, "data": data}


def render_matrix_widget(tab_id, payload):
    payload_json = _json.dumps(payload, ensure_ascii=False)
    return f"""
    <div class="mw" data-tab="{tab_id}">
      <div class="mw-label">1着候補を選ぶ</div>
      <div class="mw-chips" id="{tab_id}_chips1"></div>
      <div class="mw-label">2着候補を選ぶ</div>
      <div class="mw-bars mw-tappable" id="{tab_id}_bars2"></div>
      <div class="mw-label" id="{tab_id}_label3"></div>
      <div class="mw-bars" id="{tab_id}_bars3"></div>
    </div>
    <script>window.MATRIX_DATA=window.MATRIX_DATA||{{}}; window.MATRIX_DATA["{tab_id}"]={payload_json};</script>"""


def build_trifecta_payload(trifecta, rows):
    """
    3連単を1着候補（車番）ごとにグループ化し、タップ式ウィジェット用にJSON化する。
    戻り値: {"default": 車番, "cars": [{"car":,"bg":,"fg":,"total":その車が1着の合計確率}, ...],
             "groups": {"車番文字列": [{"second":,"second_name":,"third":,"third_name":,"prob":}, ...]}}
    """
    if not trifecta or not trifecta.get("combos"):
        return None

    groups = {}
    car_totals = {}
    for c in trifecta["combos"]:
        car = c["first"]
        groups.setdefault(str(car), []).append({
            "second": c["second"], "second_name": c["second_name"],
            "third": c["third"], "third_name": c["third_name"],
            "prob": round(c["prob"], 2),
            "badges": c.get("badges") or [], "odds": c.get("odds"),
        })
        car_totals[car] = car_totals.get(car, 0) + c["prob"]

    for lst in groups.values():
        lst.sort(key=lambda x: -x["prob"])

    cars_meta = []
    for car in sorted(car_totals, key=lambda c: -car_totals[c]):
        bg, fg = car_color(car)
        cars_meta.append({"car": car, "bg": bg, "fg": fg, "total": round(car_totals[car], 1)})

    default_car = cars_meta[0]["car"] if cars_meta else None
    # 買い目ビルダー用：全組み合わせを確率順に [1着,2着,3着,確率%,オッズ,補正前AI%]
    all_combos = [[c["first"], c["second"], c["third"], round(c["prob"], 3), c.get("odds"),
                   (round(c["ai"], 3) if c.get("ai") is not None else None)]
                  for c in sorted(trifecta["combos"], key=lambda x: -x["prob"])]
    return {"default": default_car, "cars": cars_meta, "groups": groups, "buy": trifecta.get("buy"),
            "all": all_combos}


def render_auto_box(auto, car_color_fn=None):
    """自動判定した『このレースの買い方』を、予想タブの一番上に出す"""
    if not auto:
        return ""
    def chip(k, p, o):
        cars = "".join(f'<span class="car" style="background:{car_color(int(n))[0]};color:{car_color(int(n))[1]};">{n}</span>'
                       for n in k.split("-"))
        return (f'<div class="auto-row"><span class="auto-k">{cars}</span>'
                f'<span class="tf-prob">{p:.2f}%</span>' + (f'<span class="tf-odds">{o}倍</span>' if o else "") + "</div>")
    rows = "".join(chip(k, p, o) for k, p, o in zip(auto["keys"], auto["probs"], auto["odds"] or [None] * len(auto["keys"])))
    syn = f'・合成オッズ <b>{auto["synth"]}倍</b>' if auto.get("synth") else "・オッズ発売後に合成オッズを表示"
    src = "" if auto.get("mode") == "odds" else '<div class="buy-note">オッズ発売前のため補正AIの順位で仮に選んでいます。発売後の更新で選び直します。</div>'
    keys = " ".join(auto["keys"])
    return f"""
    <div class="auto-box">
      <div class="auto-title"><span class="auto-type">{auto["type"]}</span>このレースの買い方：<b>{auto["plan"]}</b></div>
      {'<div class="buy-note"><b>過去の成績では、この型は回収率が控除後の水準(約75%)を超えていないため、見送りを目安にしています。</b>以下は参考の5点です。</div>' if auto.get("skip") else ""}
      <div class="auto-sum">{len(auto["keys"])}点・当たる見込み <b>{auto["p"]}%</b>{syn}</div>
      <div class="tf-list">{rows}</div>
      <div class="buy-note">{keys}<br>判定の根拠：{auto["hist"]}（人気ベースの確率で試算・回収を保証するものではありません）</div>
      {src}
    </div>"""


def render_ana_box(ana):
    """穴目予想（万車券の出やすさと、50倍以上の穴目5点）を予想タブに出す"""
    if not ana:
        return ""
    chance = ana["man_chance"]
    mo = ana.get("man_odds")
    ref = mo if mo is not None else chance
    level = "高め" if ref >= 33 else ("ふつう" if ref >= 18 else "低め")
    rate = (f'<b>万車率 {mo}%</b>（オッズから計算）／過去の目安 {chance}%' if mo is not None
            else f'<b>過去の目安 {chance}%</b>（オッズ発売後に、オッズから計算した万車率も表示）')
    rows = ""
    for k, p, o in zip(ana.get("keys") or [], ana.get("probs") or [], ana.get("odds") or []):
        cars = "".join(f'<span class="car" style="background:{car_color(int(n))[0]};color:{car_color(int(n))[1]};">{n}</span>'
                       for n in k.split("-"))
        rows += (f'<div class="auto-row"><span class="auto-k">{cars}</span>'
                 f'<span class="tf-prob">{p:.2f}%</span><span class="tf-odds">{o}倍</span></div>')
    body = (f'<div class="auto-sum">穴目5点（50倍以上で確率が高い順）・当たる見込み <b>{ana["p"]}%</b></div>'
            f'<div class="tf-list">{rows}</div>') if rows else \
        '<div class="buy-note">オッズ発売後に、穴目の5点を表示します。</div>'
    girls = "（ガールズは万車券が出にくい傾向）" if ana.get("girls") else ""
    return f"""
    <div class="auto-box ana-box">
      <div class="auto-title"><span class="auto-type">穴目</span>万車券（100倍以上）の出やすさ：<b>{level}</b></div>
      <div class="auto-sum">{rate}</div>
      <div class="buy-note">本命の1着率が{ana["top"]}%のレース。本命が弱いほど万車券が出やすい傾向です{girls}。</div>
      {body}
      <div class="buy-note">根拠：{ana["hist"]}。回収率は控除後の水準(約75%)を超えていないため、参考の穴目です（回収を保証するものではありません）。</div>
    </div>"""


def render_buy_box(buy):
    """買い目の目安（本線・押さえ）のまとめ。market_fix.mark_buys が作った情報を表示する。"""
    if not buy:
        return ""
    h = buy.get("hist") or {}
    src = "人気（オッズ）ベース" if buy.get("mode") == "odds" else "補正AI（オッズ発売前）"
    syn = (f'合成オッズ 本線{buy["synth_honsen"]}倍／10点{buy["synth_all"]}倍'
           if buy.get("synth_all") else "オッズ発売後に合成オッズを表示")
    def chips(keys):
        return " ".join(f'<span class="buy-k">{k}</span>' for k in keys)
    ai = (f'<div class="buy-line"><span class="tf-badge b-ai">AI1位</span>{buy["ai_top"]}</div>'
          if buy.get("ai_top") else "")
    return f"""
    <div class="buy-box">
      <div class="buy-title">買い目の目安 <span class="buy-src">{src}</span></div>
      <div class="buy-line"><span class="tf-badge b-hon">本線</span>{chips(buy["honsen"])}</div>
      <div class="buy-line"><span class="tf-badge b-osa">押さえ</span>{chips(buy["osae"])}</div>
      {ai}
      <div class="buy-note">見込み 本線5点{buy["p_honsen"]}%／10点{buy["p_all"]}%・{syn}。
      過去{h.get("n", 0)}レースの実績{"" if buy.get("mode") == "odds" else "（補正前AIの順位）"}: 本線{h.get("honsen", "-")}%・10点{h.get("osae", "-")}%が的中。
      合成オッズが「100÷見込み%」より低いと、当たっても割に合いません。</div>
    </div>"""


def render_trifecta_groups(tab_id, payload):
    """1着候補（車番）をタップすると、その車が1着になる買い目上位を表示する。"""
    if not payload:
        return ""
    payload_json = _json.dumps(payload, ensure_ascii=False)
    return f"""
    <div class="mw-chips" id="{tab_id}_tf_chips"></div>
    <div class="tf-list" id="{tab_id}_tf_list"></div>

    <script>window.TRIFECTA_DATA=window.TRIFECTA_DATA||{{}}; window.TRIFECTA_DATA["{tab_id}"]={payload_json};</script>"""


def render_odds_trend_block(info):
    """
    投票の盛り上がり（発売票数の伸び）を表示する。十分なスナップショットが
    蓄積されるまでは何も表示しない（1〜2回の実行だけでは「動き」とは言えないため）。
    """
    trend = info.get("odds_trend")
    if not trend or trend.get("snapshot_count", 0) < 2:
        return ""
    growth = trend["growth_pct"]
    if growth >= 15:
        arrow, cls = "↑↑", "delta-up"
    elif growth >= 3:
        arrow, cls = "↑", "delta-up"
    elif growth <= -3:
        arrow, cls = "↓", "delta-down"
    else:
        arrow, cls = "→", "dim"
    return (f'<p class="dim" style="margin:2px 0 0;">投票状況: {trend["latest"]:,}票 '
            f'<span class="{cls}">{arrow} 初回計測比 {growth:+.0f}%</span></p>')


def render_form_badge(form_trend):
    """直近の調子（フォーム）バッジ。安定（flat）またはデータ不足なら何も表示しない。"""
    if not form_trend or form_trend.get("trend") == "flat":
        return ""
    arrow = "↑" if form_trend["trend"] == "up" else "↓"
    cls = "delta-up" if form_trend["trend"] == "up" else "delta-down"
    return f'<span class="{cls}" style="font-size:10px;">調子{arrow}</span>'


def render_rivalry_badge(rivalry_summary):
    """対戦相性（選手間の相性）バッジ。五分五分に近い場合や、データ不足なら何も表示しない。"""
    if not rivalry_summary:
        return ""
    rate = rivalry_summary["avg_win_rate"]
    if rate >= 0.6:
        return f'<span class="delta-up" style="font-size:10px;">対戦相性◎({rate*100:.0f}%)</span>'
    if rate <= 0.4:
        return f'<span class="delta-down" style="font-size:10px;">対戦相性△({rate*100:.0f}%)</span>'
    return ""


def render_odds_alert_badge(info):
    """オッズ妙味アラート（投票の伸びが同時間帯の他レースより鈍いレース候補）バッジ。"""
    if not info.get("odds_value_alert"):
        return ""
    return '<span class="value-alert-badge">🔍 妙味候補</span>'


def build_development_payload(development_simulation):
    if not development_simulation:
        return None
    return development_simulation


def _car_badge(car):
    bg, fg = car_color(car)
    return f'<span class="car" style="background:{bg};color:{fg};">{car}</span>'


def render_development_block(payload):
    """展開パターン別の1着候補。上位2パターンのみ、簡潔に表示する。"""
    if not payload:
        return ""
    scenario_blocks = []
    for s in payload["scenarios"][:2]:
        picks_html = "".join(
            f'<span class="dev-pick">{_car_badge(c["car"])} {c["win_pct"]:.0f}%</span>'
            for c in s["conditional_win_rates"][:3]
        )
        scenario_blocks.append(f"""
        <div class="dev-scenario-block">
          <div class="dev-scenario-row">
            <span class="dev-scenario-label">{s["label"]}</span>
            <span class="dev-scenario-pct">{s["share"]:.0f}%</span>
          </div>
          <div class="dev-picks">{picks_html}</div>
        </div>""")
    return f"""
    <div class="mw-label">展開別の1着候補</div>
    <div class="dev-scenarios">{"".join(scenario_blocks)}</div>"""


_DEV_CX, _DEV_CY, _DEV_HALF_LEN, _DEV_R = 200, 150, 80, 70


def _dev_track_xy(fraction, r):
    """report.py 側の静的SVG用に、JSのdevTrackXYと全く同じ幾何学を複製したもの
    （コーナーラベルなど、アニメーションしない固定要素の座標を置くため）。"""
    import math
    cx, cy, half_len = _DEV_CX, _DEV_CY, _DEV_HALF_LEN
    if fraction < 0.25:
        t1 = fraction / 0.25
        a1 = math.radians(90 - 180 * t1)
        return (cx + half_len) + r * math.cos(a1), cy + r * math.sin(a1)
    elif fraction < 0.5:
        t2 = (fraction - 0.25) / 0.25
        return (cx + half_len) - t2 * (2 * half_len), cy - r
    elif fraction < 0.75:
        t3 = (fraction - 0.5) / 0.25
        a3 = math.radians(-90 - 180 * t3)
        return (cx - half_len) + r * math.cos(a3), cy + r * math.sin(a3)
    else:
        t4 = (fraction - 0.75) / 0.25
        return (cx - half_len) + t4 * (2 * half_len), cy + r


def _dev_stadium_path(r):
    cx, cy, half_len = _DEV_CX, _DEV_CY, _DEV_HALF_LEN
    return (f"M {cx+half_len},{cy-r} L {cx-half_len},{cy-r} "
            f"A {r},{r} 0 0 0 {cx-half_len},{cy+r} "
            f"L {cx+half_len},{cy+r} "
            f"A {r},{r} 0 0 0 {cx+half_len},{cy-r} Z")


def render_development_animation(tab_id, payload):
    """
    展開シミュレーションを、実際のバンク形状（ホームストレッチ・バックストレッチ・
    2つのコーナー）を模したSVGトラック上で動くアニメーションとして再生するウィジェット。
    向正面（バックストレッチ）入口から残り1周半をアニメーション化し、各車の進路（レーン）
    の動きで捲り（外から一気に）・差し（直線だけ外に出す）といった決まり手の違いも表現する。

    画面の手前（下側）にゴール（ホームストレッチ）、奥（上側）に向正面（バックストレッチ）
    を配置する。実際の競輪と同じ反時計回り（左回り）で周回する。同じラインの選手は
    線で結び、ライン単位のまとまりが見た目でも分かるようにする。

    見た目は、緑の芝生の走路・ねずみ色の路面・内外のレーンガイドライン・コーナー番号
    （1〜4コーナー）・進行方向の矢印を描いた、実際のバンクに近いトラック背景の上で、
    車体（簡易的な自転車アイコン）が進行方向を向いて走るようにしている（ユーザー提示の
    参考イメージ「KEIRIN TACTICS 競輪展開ボード」の見た目に寄せたもの。ただし今回は
    見た目の改善のみで、あちらのような手動配置エディタ機能は追加していない）。
    """
    if not payload or not payload.get("animation"):
        return ""
    anim = payload["animation"]
    line_groups = {}
    for c in anim["cars"]:
        if c.get("line_index") is not None:
            line_groups.setdefault(c["line_index"], []).append(c)
    lines_html = ""
    for idx, members in line_groups.items():
        if len(members) < 2:
            continue
        members = sorted(members, key=lambda x: x["line_position"])
        lines_html += f'<polyline id="{tab_id}_devline_{idx}" class="dev-line-connector" points=""/>'

    cars_html = ""
    for c in anim["cars"]:
        bg, fg = car_color(c["car"])
        cars_html += f"""
        <g id="{tab_id}_dev_car_{c["car"]}" class="dev-car-icon">
          <g id="{tab_id}_dev_car_{c["car"]}_bike">
            <ellipse class="dev-bike-wheel" cx="-6.5" cy="0" rx="2.3" ry="2.3"/>
            <ellipse class="dev-bike-wheel" cx="6.5" cy="0" rx="2.3" ry="2.3"/>
            <line class="dev-bike-frame" x1="-6.5" y1="0" x2="6.5" y2="0"/>
            <ellipse class="dev-bike-rider" cx="0" cy="0" rx="5.6" ry="3.3" fill="{bg}"/>
          </g>
          <text id="{tab_id}_dev_car_{c["car"]}_t" class="dev-car-label" fill="{fg}">{c["car"]}</text>
        </g>"""

    road_outer_r = _DEV_R + 54
    road_inner_r = _DEV_R - 12
    guide_inner_r = _DEV_R - 4
    guide_outer_r = _DEV_R + 42 + 4
    road_path = _dev_stadium_path(road_outer_r) + " " + _dev_stadium_path(road_inner_r)
    field_path = _dev_stadium_path(road_inner_r)

    corner_labels = []
    for label, frac in (("２コーナー", 0.19), ("１コーナー", 0.06),
                         ("３コーナー", 0.56), ("４コーナー", 0.69)):
        lx, ly = _dev_track_xy(frac, road_outer_r + 12)
        corner_labels.append(f'<text class="dev-track-corner-label" x="{lx:.1f}" y="{ly:.1f}">{label}</text>')

    field_label_y_back = _DEV_CY - (road_inner_r - 16)
    field_label_y_home = _DEV_CY + (road_inner_r - 16)

    payload_json = _json.dumps(anim, ensure_ascii=False)
    return f"""
    <div class="mw-label">展開シミュレーション（向正面から残り1周半）</div>
    <div class="dev-anim-note">※ このアニメーションは「最も起こりやすい展開パターン」の中の1つの具体例です。
    表の「予測1着率」は全パターンを確率で加重平均した数字なので、このアニメーションの着順と
    一致しないことがあります。</div>
    <button type="button" class="dev-play-btn" onclick="playDevAnimation('{tab_id}')">▶ 再生</button>
    <div class="dev-track-wrap">
      <svg id="{tab_id}_dev_svg" class="dev-track-svg" viewBox="0 0 400 300" preserveAspectRatio="xMidYMid meet">
        <defs>
          <pattern id="devGrassStripes" width="14" height="14" patternUnits="userSpaceOnUse" patternTransform="rotate(0)">
            <rect width="14" height="14" fill="#4f8a52"/>
            <rect width="7" height="14" fill="#5a9a5d"/>
          </pattern>
        </defs>
        <path class="dev-track-road" fill-rule="evenodd" d="{road_path}"/>
        <path class="dev-track-field" d="{field_path}"/>
        <path class="dev-lane-guide dev-lane-guide-inner" d="{_dev_stadium_path(guide_inner_r)}"/>
        <path class="dev-lane-guide dev-lane-guide-outer" d="{_dev_stadium_path(guide_outer_r)}"/>
        {''.join(corner_labels)}
        <text class="dev-track-field-label" x="{_DEV_CX}" y="{field_label_y_back:.1f}">バック</text>
        <text class="dev-track-field-label" x="{_DEV_CX}" y="{field_label_y_home:.1f}">ホーム</text>
        <text class="dev-track-arrow" x="{_DEV_CX - 30}" y="{_DEV_CY - (road_inner_r - 16):.1f}">&#8249;</text>
        <text class="dev-track-arrow" x="{_DEV_CX + 30}" y="{_DEV_CY + (road_inner_r - 16):.1f}">&#8250;</text>
        <text class="dev-track-caption" x="{_DEV_CX}" y="12">向正面（バックストレッチ）</text>
        <line class="dev-finish-line-svg" x1="{_DEV_CX + _DEV_HALF_LEN}" y1="{_DEV_CY + guide_inner_r:.1f}" x2="{_DEV_CX + _DEV_HALF_LEN}" y2="{_DEV_CY + guide_outer_r:.1f}"/>
        <text class="dev-track-caption dev-track-caption-goal" x="{_DEV_CX}" y="294">ゴール（ホームストレッチ）</text>
        {lines_html}
        {cars_html}
      </svg>
    </div>
    <script>window.DEV_ANIM_DATA=window.DEV_ANIM_DATA||{{}}; window.DEV_ANIM_DATA["{tab_id}"]={payload_json};</script>"""


def render_hole_candidates_block(candidates):
    """穴目候補。目立たせすぎないよう最有力1名だけを一行で示す。"""
    if not candidates:
        return ""
    c = candidates[0]
    return f"""
    <div class="hole-line">{_car_badge(c["car"])} {c["name"]} <span class="hole-tag">穴目候補</span></div>"""


def render_line_info_block(result, race_title=""):
    # ガールズ競輪（全員単騎、女子選手7名）はライン概念が無いため表示しない
    if "ガールズ" in (race_title or ""):
        return ""

    line_map = result.get("line_map") or {}
    if not line_map:
        return ('<div class="line-info-block warn">⚠ 並び予想を検出できませんでした。'
                '決まり手予測・展開補正はライン情報なしで計算されています。</div>')

    by_line = {}
    for car, info in line_map.items():
        by_line.setdefault(info["line_index"], []).append((info["position"], car))

    def badge(car):
        bg, fg = car_color(car)
        return f'<span class="car" style="background:{bg};color:{fg}">{car}</span>'

    parts = []
    for li in sorted(by_line):
        members = sorted(by_line[li])
        cars_html = '<span class="line-arrow">→</span>'.join(badge(car) for _, car in members)
        parts.append(f'<span class="line-group">{cars_html}</span>')
    return '<div class="line-info-block ok">' + "".join(parts) + '</div>'


def ai_keshi(result):
    """AI推奨の買い目(本線・押さえ・AI1位・このレースの買い方・穴目5点)= 当たらないので『消し目』として扱う組"""
    tri = (result or {}).get("trifecta") or {}
    buy, auto, ana = tri.get("buy") or {}, tri.get("auto") or {}, tri.get("ana") or {}
    keys = list(buy.get("honsen") or []) + list(buy.get("osae") or []) + ([buy["ai_top"]] if buy.get("ai_top") else [])
    keys += list(auto.get("keys") or []) + list(ana.get("keys") or [])
    return list(dict.fromkeys(k for k in keys if k))


def _hit_line(info, cls="hitline"):
    """的中率重視の買い目(人気順・回収率は見ない)。hit_plan.py 参照"""
    h = info.get("hit")
    if not h or not h.get("items"):
        return ""
    parts = " ／ ".join(f'{b} <b>{t}</b> <span class="hp">{p:.0%}</span>' for b, t, p in h["items"])
    return (f'<p class="{cls}" title="過去51,075レースの的中率(1番人気の1着率×車立てごと)">'
            f'<b style="color:#2E7D46">本命(的中重視)</b>: {parts} <span class="dim">回収率75%前後</span></p>')


def render_manshaken_box(info):
    """万車率・配当の目安・推奨買い目(買うべきレースのページと同じ判定)の帯"""
    mv = info.get("manshaken")
    rec = info.get("recommend")
    if not mv and rec is None:
        return ""
    parts = []
    if mv:
        lvl = "#C8402A" if mv["man"] >= 0.4 else ("#2F6B4F" if mv["man"] < 0.2 else "inherit")
        line = (f'<span class="dim">万車率 <b style="color:{lvl}">{mv["man"] * 100:.0f}%</b> ・ 配当の目安 {mv["q50"]:,.0f}円'
                f'({mv["q25"]:,.0f}〜{mv["q75"]:,.0f}円)')
        if mv.get("chu") is not None:
            line += f' ・ 中穴率 {mv["chu"]:.0%}'
        parts.append(line + '</span>')
    else:
        parts.append('万車率 <span class="dim">オッズ待ち</span>')
    # 11/15〜 本命・穴の両立: 本命レースでも買い目を出す。表示は3連単だけ(的中重視のワイド・2車複・3連複は出さない)
    keshi = info.get("ai_keshi") or []
    if rec:
        pass   # 11/15: 消し目も含めて表示する(買い目から外さない)
        rec = [x for x in rec if x[2]]
    if rec is not None:
        if rec:
            col = {"win": "#C8402A", "big": "#B8862B", "ref": "#7A8494", "ana": "#6A4FA0"}
            def _lab(k, label):
                short = "参考" if k == "ref" else label
                tip = label.replace("参考 ", "") if k == "ref" else ""
                return (f'<span style="background:{col.get(k, "#7A8494")};color:#fff;font-size:11px;font-weight:700;'
                        f'padding:1px 6px;border-radius:999px">{short}</span>' + (f' <span class="dim">{tip}</span>' if tip else ""))
            win = [x for x in rec if x[0] != "ref"]
            ref = [x for x in rec if x[0] == "ref"]
            items = "<br>".join(f'{_lab(k, label)} <b>{" ".join(t)}</b>' for k, label, t in win)
            if ref:
                rtxt = "<br>".join(f'{_lab(k, label)} <b>{" ".join(t)}</b>' for k, label, t in ref)
                items = (items + "<br>" if items else '<span class="dim">回収率100%超えの形に当たらないレース(見送り推奨)</span><br>') + \
                    f'<details><summary class="dim">参考の買い目(過去の回収率72〜85%・勝ち筋ではない)</summary>{rtxt}</details>'

            parts.insert(0, items)
        else:
            parts.insert(0, '<b>買い目(3連単)</b> <span class="dim">見送り(回収率の高い形に当たらない)</span>')
    if keshi:
        parts.append(f'<details style="display:inline"><summary class="dim">消し目 {len(keshi)}組</summary>'
                     '<span class="dim">AIが推す組(過去は当たりにくかった。買い目からは外していない): ' + " ".join(f'<s>{k}</s>' for k in keshi[:12]) + '</span></details>')
    return ('<div class="mansha-box" style="margin:6px 0 0;padding-top:6px;border-top:1px dashed #ddd;font-size:13px;line-height:1.8">'
            '<div style="font-weight:800;font-size:12px;color:#C8402A">'
            '回収率重視の買い目(過去の検証で回収率100%超え)</div>' + '<br>'.join(parts) +
            ' <a href="../picks.html" style="font-size:12px">ルールの説明</a></div>')


def render_formation_rows(tickets):
    """3連単の組の集まり -> フォーメーションの行(1着 → 2着 → 3着)。
    同じ1着・2着の3着をまとめ、3着の組が同じ2着をまとめ、さらに中身が同じ1着をまとめる"""
    by = {}
    for a, b, c in tickets:
        by.setdefault(a, {}).setdefault(b, set()).add(c)
    rows = {}
    for a, sec in by.items():
        grp = {}
        for b, th in sec.items():
            grp.setdefault(tuple(sorted(th)), []).append(b)
        key = tuple(sorted((tuple(sorted(bs)), th) for th, bs in grp.items()))
        rows.setdefault(key, []).append(a)
    badge = lambda c: f'<span class="car" style="background:{car_color(c)[0]};color:{car_color(c)[1]}">{c}</span>'  # noqa: E731
    out = []
    for key, heads in sorted(rows.items(), key=lambda kv: (sorted(kv[1])[0])):
        for bs, th in key:
            n = len([1 for a in heads for b in bs for c in th if len({a, b, c}) == 3])
            out.append(f'<div class="fm-row"><span class="fm-c">{"".join(badge(a) for a in sorted(heads))}</span><span class="fm-a">→</span>'
                       f'<span class="fm-c">{"".join(badge(b) for b in bs)}</span><span class="fm-a">→</span>'
                       f'<span class="fm-c">{"".join(badge(c) for c in th)}</span><span class="fm-n">{n}点</span></div>')
    return '<div class="fm"><div class="fm-head"><span>1着</span><span></span><span>2着</span><span></span><span>3着</span><span></span></div>' + "".join(out) + "</div>"


BUY_MAX = 20   # 買うべき出目の上限(消し目が上位の組を消すと、合成2倍まで数十点になることがあるため)


def render_formation_builder(tab_id, result, keshi=None):
    """3連単フォーメーションを組む道具: 1着・2着・3着の車番を押すと、点数・当たる確率・合成オッズ・期待回収率と
    買い目の一覧(確率・オッズ・期待値)を出す。確率は tri_model(市場+ラインの決まり方)。オッズが無いときは出さない"""
    jt, od = result.get("tri_joint"), result.get("tri_odds")
    if not jt or not od:
        return ""
    cars = sorted(r["car"] for r in result["rows"])
    data = {f"{a}-{b}-{c}": [round(p, 6), od.get((a, b, c))] for (a, b, c), p in jt.items() if od.get((a, b, c))}
    p1, p2, p3 = ({c: 0.0 for c in cars} for _ in range(3))
    for (a, b, c), p in jt.items():
        p1[a] = p1.get(a, 0) + p
        p2[b] = p2.get(b, 0) + p
        p3[c] = p3.get(c, 0) + p
    names = {r["car"]: r["name"] for r in result["rows"]}
    rows = "".join(
        f'<tr><td><span class="car" style="background:{car_color(c)[0]};color:{car_color(c)[1]}">{c}</span> {names.get(c, "")}</td>'
        f'<td>{p1[c]:.1%}</td><td>{p2[c]:.1%}</td><td>{p3[c]:.1%}</td><td>{p1[c] + p2[c] + p3[c]:.1%}</td></tr>'
        for c in sorted(cars, key=lambda c: -p1[c]))
    top_p = sorted(data.items(), key=lambda kv: -kv[1][0])[:8]
    # 買うべき出目: 1着率10%以上の選手を1着(頭)にした組を、消し目を除いて来る確率の高い順に全部。
    #   上から足していき、合成オッズが2倍を切る手前で止める
    base = [c for c in cars if p1[c] >= 0.10]
    ks = set()   # 11/15: 消し目も含める
    cand = sorted(((k, v) for k, v in data.items() if int(k.split("-")[0]) in base and k not in ks), key=lambda kv: -kv[1][0])
    buy, inv = [], 0.0
    for k, v in cand:
        if 1 / (inv + 1 / v[1]) < 2 or len(buy) >= BUY_MAX:
            break
        buy.append((k, v))
        inv += 1 / v[1]
    if buy:
        form_html = render_formation_rows([tuple(int(x) for x in k.split("-")) for k, _ in buy])
        bp = sum(v[0] for _, v in buy)
        bc = 1 / sum(1 / v[1] for _, v in buy)
        buy_html = (f'<div class="fb-buy"><b>買うべき出目</b> <span class="dim">(1着率10%以上の{"・".join(map(str, base))}を頭に、'
                    f'来る確率の高い順に合成2倍まで(最大20点)・{len(buy)}点・当たる確率{bp:.1%}・合成{bc:.1f}倍)</span><br>'
                    + form_html
                    + '<details><summary class="dim">1点ずつ(オッズ・確率)</summary>'
                    + " ／ ".join(f'<b>{k}</b> {v[1]:.1f}倍 <span class="dim">({v[0]:.1%})</span>' for k, v in buy) + '</details>'
                    + '<div class="dim" style="font-size:11px">2026年の検証(約2万3千レース・消し目は除かずに計算): 平均7.7点・的中率36%・回収率76%。'
                      '合成2倍まで買うので当たりやすいが、当たっても配当は小さめ。</div></div>')
    else:
        buy_html = (f'<div class="fb-buy dim">買うべき出目: 1着率10%以上の選手({"・".join(map(str, base)) or "なし"})を頭にした組では、'
                    '合成オッズ2倍以上にならない</div>')
    top_ev = sorted(((k, v) for k, v in data.items() if v[1] < 300), key=lambda kv: -kv[1][0] * kv[1][1])[:8]
    li = lambda xs: "".join(f'<li><b>{k}</b> {v[0]:.1%} ・ {v[1]:.1f}倍 ・ 期待値{v[0] * v[1]:.2f}</li>' for k, v in xs)  # noqa: E731
    btn = lambda pos: "".join(  # noqa: E731
        f'<button type="button" class="fb-b" data-pos="{pos}" data-car="{c}" '
        f'style="--bg:{car_color(c)[0]};--fg:{car_color(c)[1]}">{c}</button>' for c in cars)
    fid = f"fb_{tab_id}"
    result["_buy_html"] = buy_html
    return f"""
<div class="fb" id="{fid}">
  <div class="fb-h">3連単フォーメーションを組む</div>
  <p class="dim" style="margin:2px 0 6px">確率 = 3連単オッズ(みんなの評価)に、市場が織り込み切れていないラインの決まり方を足したもの
  (過去5万レースで、オッズだけより少しよく当たる)。期待値 = 確率 × オッズ(1.0で回収率100%の見込み)。</p>
  {buy_html}
  <div class="fb-row"><span>1着</span>{btn(1)}</div>
  <div class="fb-row"><span>2着</span>{btn(2)}</div>
  <div class="fb-row"><span>3着</span>{btn(3)}</div>
  <div class="fb-out">車番を押して選ぶ(もう一度押すと外す)</div>
  <details><summary>材料: 選手ごとの1着・2着・3着の確率</summary>
    <table class="fb-t"><tr><th>選手</th><th>1着</th><th>2着</th><th>3着</th><th>3着内</th></tr>{rows}</table></details>
  <details><summary>材料: 来やすい組 / 期待値の高い組(300倍未満)</summary>
    <div class="fb-two"><div><b>来やすい順</b><ol>{li(top_p)}</ol></div><div><b>期待値の高い順</b><ol>{li(top_ev)}</ol></div></div></details>
  <script>(function(){{
    var D={json.dumps(data)}, root=document.getElementById("{fid}"), sel={{1:[],2:[],3:[]}};
    function upd(){{
      var T=[],P=0,inv=0,ev=0;
      sel[1].forEach(function(a){{sel[2].forEach(function(b){{sel[3].forEach(function(c){{
        if(a!=b&&b!=c&&a!=c){{var k=a+"-"+b+"-"+c,v=D[k]; if(v){{T.push([k,v]);P+=v[0];inv+=1/v[1];ev+=v[0]*v[1];}}}}}});}});}});
      var o=root.querySelector(".fb-out");
      if(!T.length){{o.innerHTML="車番を押して選ぶ(もう一度押すと外す)";return;}}
      var comp=1/inv, warn=comp<2?' <b style="color:#C8402A">合成オッズ2倍未満</b>':'';
      T.sort(function(x,y){{return y[1][0]*y[1][1]-x[1][0]*x[1][1];}});
      o.innerHTML="<b>"+T.length+"点</b> ・ 当たる確率 <b>"+(P*100).toFixed(1)+"%</b> ・ 合成オッズ <b>"+comp.toFixed(1)+"倍</b>"+warn+
        " ・ 期待回収率 <b>"+(ev/T.length*100).toFixed(0)+"%</b><div class='fb-list'>"+
        T.slice(0,30).map(function(t){{var e=t[1][0]*t[1][1];return "<span"+(e>=1?" class='good'":"")+">"+t[0]+" "+t[1][1].toFixed(1)+"倍("+(t[1][0]*100).toFixed(1)+"%)</span>";}}).join(" ")+
        (T.length>30?" …":"")+"</div>";
    }}
    root.querySelectorAll(".fb-b").forEach(function(b){{b.addEventListener("click",function(){{
      var p=b.dataset.pos,c=+b.dataset.car,i=sel[p].indexOf(c);
      if(i>=0){{sel[p].splice(i,1);b.classList.remove("on");}}else{{sel[p].push(c);b.classList.add("on");}} upd();}});}});
  }})();</script>
</div>"""


def _dev_sim_html(tab_id, result):
    try:
        import dev_sim
        return dev_sim.render(tab_id, result)
    except Exception as e:  # noqa: BLE001
        print(f"[WARN] dev_sim: {e}")
        return ""


def _nk_id(race_data):
    """Kドリームスの出走表URL・日付・レース番号 -> netkeirin の race_id(YYYYMMDD+場コード+レース番号)"""
    info = race_data["race_info"]
    url = race_data.get("url") or info.get("url") or ""
    m = re.search(r"/racedetail/(\d{2})", url)
    if not m:
        return None
    d = info.get("date") or ""
    d = d.replace("-", "") if d else None
    return None if not d else f"{d}{m.group(1)}{int(info['race_no']):02d}"


def _live_data_html(race_data, result):
    """直前オッズで1着率・3着内率を計算し直すための値(オッズ以外の部分)。ページの LIVE_SCRIPT が使う"""
    s0 = result.get("tri_s0")
    nkid = _nk_id(race_data)
    if not s0 or not nkid:
        return ""
    import tri_model
    w = tri_model.weights()
    data = {"w0": w[0], "w1": w[1], "s0": {f"{a}-{b}-{c}": round(v, 4) for (a, b, c), v in s0.items()}}
    return f'<script>window.LIVE=window.LIVE||{{}};LIVE["{nkid}"]={json.dumps(data)};</script><span class="live-id" data-nkid="{nkid}"></span>'


LIVE_SCRIPT = """
(function(){
  if(!window.LIVE) return;
  function upd(){
    fetch('../_live_odds.json?t='+Date.now()).then(function(r){return r.json();}).then(function(J){
      document.querySelectorAll('.live-id').forEach(function(el){
        var id=el.dataset.nkid, L=LIVE[id], O=J.races&&J.races[id]; if(!L||!O) return;
        var inv=0,k; for(k in O.tri){ if(O.tri[k]>0) inv+=1/O.tri[k]; }
        var s={},m=-1e9; for(k in L.s0){ var o=O.tri[k]; if(!o) continue; var lq=Math.log((1/o)/inv); s[k]=L.w0*lq+L.w1*lq*lq+L.s0[k]; if(s[k]>m)m=s[k]; }
        var z=0; for(k in s){ s[k]=Math.exp(s[k]-m); z+=s[k]; }
        var p1={},p3={}; for(k in s){ var p=s[k]/z, c=k.split('-'); p1[c[0]]=(p1[c[0]]||0)+p; [0,1,2].forEach(function(i){p3[c[i]]=(p3[c[i]]||0)+p;}); }
        var panel=el.closest('.race-panel'); if(!panel) return;
        panel.querySelectorAll('td.lv1').forEach(function(td){ var b=td.querySelector('b'); var v=p1[td.dataset.car]; if(b&&v!=null){ b.textContent=(v*100).toFixed(1)+'%'; b.style.color='#1E5FA8'; }});
        panel.querySelectorAll('td.lv3').forEach(function(td){ var v=p3[td.dataset.car]; if(v!=null){ td.textContent=Math.round(v*100)+'%'; td.style.color='#1E5FA8'; }});
        var n=panel.querySelector('.live-note'); if(n){ n.style.display='block';
          n.innerHTML='🔵 直前オッズを反映 '+O.at+(O.mins!=null?'(締切'+(O.mins>0?O.mins.toFixed(0)+'分前':'後')+')':'')+' ・ 1着率・3着内を計算し直し(青字)'; }
      });
    }).catch(function(){});
  }
  upd(); setInterval(upd, 60000);
})();
"""


def render_tag_line(result):
    """◎の一言と推し(JRA版と同じ。honmei_tags.py)。それぞれの過去の実際の勝率も出す"""
    tags = honmei_tags.race_tags(result)
    names = {r["car"]: r["name"] for r in result.get("rows") or []}
    if not tags:
        mk = honmei_tags.marks(result.get("rows") or [], result)
        h = next((c for c, m in mk.items() if m == "◎"), None)
        return (f'<div>◎ <b>{h}番 {names.get(h, "")}</b> <span class="st">(◎の過去 {honmei_tags.MARK_STATS["◎"]}。'
                f'一言はオッズが出てから)</span></div>') if h else ""
    parts = []
    for c, t in tags.items():
        key = "推し" if t[2] == "推し" else next(k for k, v in honmei_tags.TAGS.items() if v[0] == t[0])
        parts.append(f'<div>{"推し" if t[2] == "推し" else "◎"} <b>{c}番 {names.get(c, "")}</b>{honmei_tags.tag_html(t)} '
                     f'<span class="st">過去 {honmei_tags.TAG_STATS[key]}</span></div>')
    return "".join(parts)


def render_race_card(race_data, tab_id):
    info = race_data["race_info"]
    result = race_data["prediction"]
    if not result:
        return f'<div id="{tab_id}" class="race-panel" style="display:none;"><p>このレースはデータを取得できませんでした。</p></div>'

    title = info.get("title", "")
    top = result["top"]
    high_prob = result["is_high_prob"]

    mks = honmei_tags.marks(result["rows"], result)
    tags = honmei_tags.race_tags(result)
    aip = honmei_tags.ai_probs(result["rows"])
    odds_mode = result.get("fix_mode") == "odds"
    # 機械学習AIは学習で確率が合っているので、今までのAI用の補正表(calib)は通さない
    cw = ({c: v / 100 for c, v in aip.items()} if result.get("ml")
          else honmei_tags.calib_win({c: v / 100 for c, v in aip.items()}))
    rows_html = ""
    for r in sorted(result["rows"], key=lambda r: -aip[r["car"]]):
        bg, fg = car_color(r["car"])
        highlight = "background:#fff4de;" if (high_prob and r["car"] == top["car"]) else ""
        line_label = "単騎"
        if r["line_info"]:
            pos = r["line_info"]["position"]
            line_label = "先頭" if pos == 1 else f"{pos}番手"
        cr = r.get("course_record")
        cr_html = ""
        if cr:
            cr_html = f'<br><span class="dim">当地{cr["races"]}走{cr["wins"]}勝{cr["top3"]}連対</span>'
        form_badge_html = render_form_badge(r.get("form_trend"))
        rivalry_badge_html = render_rivalry_badge(r.get("rivalry_summary"))
        extra_badges = " ".join(x for x in [form_badge_html, rivalry_badge_html] if x)
        extra_badges_html = f'<br>{extra_badges}' if extra_badges else ""

        base_pct = r["base"] * 100
        adjusted_pct = r["adjusted"]
        rise = adjusted_pct - base_pct
        if abs(rise) < 0.05:
            rise_html = '<span class="dim">±0.0pt</span>'
        else:
            arrow = "↑" if rise > 0 else "↓"
            cls = "delta-up" if rise > 0 else "delta-down"
            rise_html = f'<span class="{cls}">{abs(rise):.1f}pt{arrow}</span>'
        if odds_mode:
            rate_html = f'<b>{adjusted_pct:.1f}%</b><br><span class="rt-ai">AI {aip[r["car"]]:.0f}%</span>'
            place_pct = r.get("place_rate", 0)
        else:
            # 12/27: オッズが出る前は「予想オッズ」(市場の1着率の予想を、控除25%で倍率にしたもの)を出す
            _pm = r.get("pred_mkt")
            rate_html = (f'<b>{cw[r["car"]] * 100:.1f}%</b><br><span class="rt-ai" title="予想オッズ: オッズが出る前に、売れ方を予想した1着の倍率(目安)">'
                         + (f'予想{0.75 / (_pm / 100):.1f}倍' if _pm and _pm > 0 else 'オッズ前') + '</span>')
            place_pct = (r.get("place_rate", 0) if result.get("ml")
                         else honmei_tags.calib_place(r.get("place_rate", 0) / 100) * 100)

        rows_html += f"""
        <tr style="{highlight}">
          <td><span class="aimk">{mks.get(r['car'], '')}</span><span class="car" style="background:{bg};color:{fg}">{r['car']}</span></td>
          <td>{r['name']}{honmei_tags.tag_html(tags.get(r['car']))}<br><span class="dim">{r['rank']}・{line_label}・{KIMARITE_LABELS.get(r['dominant_type'], '-')}</span>{cr_html}{extra_badges_html}</td>
          <td class="lv1" data-car="{r['car']}">{rate_html}</td>
          <td class="lv3" data-car="{r['car']}">{place_pct:.0f}%</td>
        </tr>"""

    banner_html = ""
    if high_prob:
        banner_html = (f'<div class="banner-high">{top["car"]}号車 {top["name"]} が本命'
                        f'（予測1着率 {top["adjusted"]:.1f}%）</div>')

    bar_chart = svg_bar_chart(result["rows"])
    line_info_html = render_line_info_block(result, title)
    odds_trend_html = render_odds_trend_block(info)
    kimarite_table_html = render_kimarite_table(result["kimarite_ratio"], info.get("venue"))
    matrix_payload = build_matrix_payload(result["rows"], result["second_place_matrix"], result["full_third_place_data"], top["car"])
    matrix_widget_html = render_matrix_widget(tab_id, matrix_payload)
    trifecta_payload = build_trifecta_payload(result.get("trifecta"), result["rows"])
    trifecta_html = render_trifecta_groups(tab_id, trifecta_payload)
    dev_payload = build_development_payload(result.get("development_simulation"))
    dev_anim_html = render_development_animation(tab_id, dev_payload)
    dev_html = render_development_block(dev_payload)
    hole_html = render_hole_candidates_block(result.get("hole_candidates"))

    deadline = info.get("deadline")
    deadline_html = f'<span class="deadline">締切 {deadline}</span>' if deadline else ""
    odds_alert_html = render_odds_alert_badge(info)
    pick_color = car_color(top["car"])[0]
    has_trifecta = bool(trifecta_payload)
    has_dev = bool(dev_payload) or bool(hole_html) or bool(result.get("trifecta"))
    formula_html = ""   # 勝利の方程式は計算(ログ)だけ使い、表示はしない(11/22)
    _ai_boxes = render_auto_box((result.get("trifecta") or {}).get("auto")) + render_ana_box((result.get("trifecta") or {}).get("ana"))
    auto_html = ""
    # AIの出目による買い方・穴目は当たらないので出さない(組は「消し目」として買い目の帯に出す)
    subtab_bar_html = ""
    # 3連単・展開・方程式のタブは使わないので出さない(11/22 画面をシンプルに)。予想の表だけ
    has_trifecta = has_dev = False
    if has_trifecta or has_dev or formula_html:
        buttons = ['<button class="subtab-btn active" id="' + tab_id + '_subbtn_main" '
                   'onclick="showSubTab(\'' + tab_id + '\',\'main\',this)">予想</button>']
        if has_trifecta:
            buttons.append('<button class="subtab-btn" id="' + tab_id + '_subbtn_tf" '
                            'onclick="showSubTab(\'' + tab_id + '\',\'tf\',this)">3連単</button>')
        if has_dev:
            buttons.append('<button class="subtab-btn" id="' + tab_id + '_subbtn_dev" '
                            'onclick="showSubTab(\'' + tab_id + '\',\'dev\',this)">展開</button>')
        if formula_html:
            buttons.append('<button class="subtab-btn" id="' + tab_id + '_subbtn_kf" '
                            'onclick="showSubTab(\'' + tab_id + '\',\'kf\',this)">方程式</button>')
        subtab_bar_html = '<div class="subtab-bar">' + "".join(buttons) + '</div>'
    kf_block_html = ""
    if formula_html:
        kf_block_html = f'''
    <div id="{tab_id}_sub_kf" class="subtab-panel" style="display:none;">
      {formula_html}
    </div>'''
    fb_html = render_formation_builder(tab_id, result, None)
    trifecta_block_html = ""
    if has_trifecta:
        trifecta_block_html = f"""
    <div id="{tab_id}_sub_tf" class="subtab-panel" style="display:none;">
      {fb_html}
      <div class="chart-block">{matrix_widget_html}</div>
      {trifecta_html}
    </div>"""
    dev_block_html = ""
    if has_dev:
        dev_block_html = f"""
    <div id="{tab_id}_sub_dev" class="subtab-panel" style="display:none;">
      {_dev_sim_html(tab_id, result) or dev_anim_html}
      <div class="chart-block">{kimarite_table_html}</div>
      {hole_html}
      {dev_html}
    </div>"""
    return f"""
    <div id="{tab_id}" class="race-panel" style="display:none;">
      {_live_data_html(race_data, result)}
      <div class="race-card" style="--pick-color:{pick_color};">
        <div class="live-note" style="display:none"></div>
        <div class="race-head">
          <span class="raceno">{info['race_no']}R</span>
          <span class="title">{title}</span>
          {deadline_html}
          {odds_alert_html}
        </div>
        {banner_html}
        <div class="sumbox">{render_tag_line(result)}{_role_line(result, "roles")}{render_manshaken_box(info)}{('<details><summary class="dim">的中重視の出目(1着率10%以上が頭・合成2倍まで。過去の回収率76%)</summary>' + result["_buy_html"] + '</details>') if result.get("_buy_html") else ""}</div>
        {line_info_html}
        {odds_trend_html}
        {subtab_bar_html}
    <div id="{tab_id}_sub_main" class="subtab-panel">
        {auto_html}
        <table class="main">
          <thead><tr><th>印・車</th><th>選手<br><span class="mmv">級班・位置・決まり手</span></th><th>1着率</th><th>3着内</th></tr></thead>
          <tbody>{rows_html}</tbody>
        </table>


        {honmei_tags.GUIDE}
    </div>
    {trifecta_block_html}
    {dev_block_html}
    {kf_block_html}
      </div>
    </div>"""


RACE_PANEL_STYLE = honmei_tags.CSS + """
  main{ max-width:720px; margin:0 auto; padding:16px 10px 60px; }
  .tab-bar{ display:flex; gap:6px; overflow-x:auto; padding:14px 2px 14px; -webkit-overflow-scrolling:touch; }
  .tab-btn{ flex:0 0 auto; background:var(--paper); border:1px solid var(--line); border-radius:3px; padding:7px 13px;
            font-size:13px; font-weight:600; cursor:pointer; color:var(--ink); text-align:center; }
  .tab-btn .tab-deadline{ font-size:10px; font-weight:400; color:var(--ink-soft); }
  .tab-btn.active .tab-deadline{ color:#cfe0d5; }
  .tab-btn.active{ background:var(--board); color:#fff; border-color:var(--board); }
  .race-card{ background:var(--paper); border:1px solid var(--line); border-top:3px solid var(--pick-color,var(--board));
              border-radius:2px; padding:16px; }
  .race-head{ display:flex; gap:10px; align-items:baseline; margin-bottom:10px; flex-wrap:wrap; }
  .race-head .raceno{ font-family:"Hiragino Sans","Hiragino Kaku Gothic ProN","Yu Gothic","Noto Sans JP","Meiryo",sans-serif; font-weight:700; font-size:17px; color:var(--board); }
  .race-head .title{ color:var(--ink-soft); font-size:12.5px; }
  .race-head .deadline{ margin-left:auto; background:var(--paper2); border-radius:3px; padding:2px 9px; font-size:12px; color:var(--ink); font-weight:600; }
  .banner-high{ background:linear-gradient(120deg,#fbf1de,#f5e5c2); border:1px solid var(--gold); border-radius:3px;
                padding:9px 11px; font-size:13.5px; margin-bottom:10px; }
  .banner-normal{ background:var(--paper2); border-radius:3px; padding:9px 11px; font-size:13.5px; margin-bottom:10px; color:var(--ink-soft); }
  .note{ font-size:12px; color:var(--brick); margin:4px 0; }
  table.main{ width:100%; border-collapse:collapse; font-size:12px; }
  table.main th{ background:var(--board); color:#e9ecea; font-weight:500; padding:6px 4px; border-bottom:2px solid var(--gold); }
  table.main td{ padding:6px 4px; text-align:center; border-bottom:1px solid var(--line); }
  table.main tbody tr:nth-child(even){ background:rgba(198,154,78,.06); }
  .dim{ color:var(--ink-soft); font-size:10px; }
  .car{ display:inline-flex; align-items:center; justify-content:center; width:21px; height:21px; border-radius:50%;
        font-size:11px; font-weight:700; border:1px solid rgba(0,0,0,.18); }
  .sub-wrap{ display:flex; gap:16px; margin-top:10px; flex-wrap:wrap; }
  .sub-wrap h4{ font-size:12px; margin:0 0 4px; color:var(--ink-soft); font-weight:600; }
  table.sub{ font-size:12px; border-collapse:collapse; }
  table.sub td{ padding:2px 8px 2px 0; }
  .chart-block{ margin-top:18px; border-top:1px solid var(--line); padding-top:14px; }
  .chart-block h4{ font-size:12.5px; color:var(--ink-soft); margin:0 0 10px; text-align:center; font-weight:600; }
  .kimarite-table th, .kimarite-table td{ text-align:center; }
  .kimarite-table td{ font-family:ui-monospace,"SF Mono",Menlo,monospace; }
  .delta-up{ color:var(--brick); font-size:11px; font-weight:700; }
  .delta-down{ color:var(--slate); font-size:11px; font-weight:700; }
  .mw-label{ font-size:12px; color:var(--ink-soft); margin:14px 0 8px; font-weight:600; }
  .mw-label:first-child{ margin-top:0; }
  .mw-chips{ display:flex; gap:6px; flex-wrap:wrap; }
  .mw-chip{ width:34px; height:34px; border-radius:50%; border:2px solid var(--line); background:var(--paper);
            font-size:14px; font-weight:700; color:var(--ink); cursor:pointer; }
  .mw-chip.active{ border-color:transparent; box-shadow:0 0 0 2px var(--board); }
  .tf-chip{ min-width:44px; height:auto; border-radius:8px; border:2px solid var(--line); background:var(--paper);
            font-size:13px; font-weight:700; color:var(--ink); cursor:pointer; padding:5px 8px; line-height:1.3; }
  .tf-chip .mw-chip-sub{ display:block; font-size:9px; font-weight:600; opacity:.85; }
  .mw-bar-row{ display:flex; align-items:center; gap:8px; padding:5px 0; }
  .mw-bar-row-tap{ cursor:pointer; border-radius:4px; padding:5px 4px; margin:0 -4px; }
  .mw-bar-row-tap.active{ background:rgba(198,154,78,.16); }
  .mw-bar-row-tap:not(.active) .mw-bar-fill{ opacity:.55; }
  .mw-bar-name{ font-size:12px; color:var(--ink); flex:0 0 auto; width:64px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
  .mw-bar-track{ flex:1; height:9px; background:var(--paper2); border-radius:5px; overflow:hidden; }
  .mw-bar-fill{ display:block; height:100%; background:linear-gradient(90deg,var(--pine),#4c8a68); border-radius:5px; }
  .mw-bar-val{ flex:0 0 auto; width:30px; text-align:right; font-size:13px; font-weight:700; color:var(--pine); }
  .line-info-block{ font-size:12px; border-radius:3px; padding:10px 11px; margin:10px 0; display:flex; flex-wrap:wrap; gap:12px; align-items:center; }
  .line-info-block.ok{ background:#eef4ec; border:1px solid #c7dcc0; }
  .line-info-block.warn{ background:var(--paper2); color:#8a5a12; border:1px solid #e0cfa0; }
  .line-group{ display:inline-flex; align-items:center; gap:3px; }
  .line-arrow{ color:var(--ink-soft); font-size:11px; }
  .tf-be{ margin-left:8px; font-size:11px; color:#2f6b3a; white-space:nowrap; }
  .tf-badge{ display:inline-block; font-size:10px; font-weight:700; padding:1px 6px; border-radius:4px; margin-left:4px; white-space:nowrap; }
  .b-hon{ background:#b8322a; color:#fff; } .b-osa{ background:#e8d9b5; color:#5a4310; } .b-ai{ background:#1f4e8c; color:#fff; }
  .tf-odds{ margin-left:6px; font-size:11px; color:var(--ink-soft); white-space:nowrap; }
  .buy-box{ border:1px solid var(--line); border-radius:6px; padding:8px 10px; margin:6px 0 10px; background:rgba(198,154,78,.06); }
  .buy-title{ font-weight:700; font-size:13px; margin-bottom:4px; } .buy-src{ font-weight:400; font-size:11px; color:var(--ink-soft); }
  .buy-line{ display:flex; flex-wrap:wrap; align-items:center; gap:4px; margin:3px 0; font-size:12px; }
  .buy-line .tf-badge{ margin-left:0; margin-right:4px; }
  .buy-k{ font-variant-numeric:tabular-nums; border:1px solid var(--line); border-radius:4px; padding:0 5px; background:var(--paper); }
  .b-rec{ background:#2f6b3a; color:#fff; }
  .tab-btn.hon{ opacity:.45; }
  .tab-ana{ display:inline-block; margin-left:2px; background:#6A4FA0; color:#fff; font-size:9px; font-weight:700; padding:0 4px; border-radius:999px; vertical-align:middle; }
  .tab-hon{ font-size:9px; color:#888; }
  details.ai-ref{ margin:8px 0; border:1px solid #ddd; border-radius:8px; padding:6px 10px; background:#fff; }
  details.ai-ref summary{ cursor:pointer; font-size:13px; font-weight:700; color:#666; }
  .auto-box{ border:2px solid #2f6b3a; border-radius:8px; padding:10px 12px; margin:8px 0 12px; background:rgba(47,107,58,.06); }
  .auto-title{ font-size:14px; margin-bottom:4px; } .auto-type{ display:inline-block; background:#2f6b3a; color:#fff; font-size:11px; font-weight:700; border-radius:4px; padding:1px 7px; margin-right:6px; }
  .auto-sum{ font-size:13px; margin-bottom:4px; }
  .auto-row{ display:flex; align-items:center; gap:10px; padding:4px 2px; border-bottom:1px solid var(--line); }
  .auto-k{ flex:1; display:flex; gap:4px; }
  .bd-wrap{ border-top:2px solid var(--line); margin-top:14px; padding-top:10px; }
  .bd-row{ display:flex; flex-wrap:wrap; align-items:center; gap:6px; margin:6px 0; font-size:12px; }
  .bd-row select, .bd-row input{ font:inherit; font-size:13px; padding:3px 4px; border:1px solid var(--line); border-radius:4px; background:var(--paper); color:inherit; }
  .bd-row input[type=number]{ width:58px; }
  .bd-head{ min-width:30px; height:28px; border:2px solid var(--line); border-radius:6px; background:transparent; font-weight:700; cursor:pointer; color:inherit; }
  .bd-hint{ color:var(--ink-soft); font-size:11px; }
  .bd-sum{ font-size:13px; margin:8px 0 4px; line-height:1.6; }
  .bd-good{ color:#2f6b3a; }
  .bd-hist{ font-size:11px; color:var(--ink-soft); }
  .bd-copy{ display:flex; flex-wrap:wrap; gap:8px; align-items:center; margin-top:6px; font-size:12px; }
  .bd-copy button{ font:inherit; font-size:12px; padding:4px 10px; border:1px solid var(--line); border-radius:4px; background:var(--paper); cursor:pointer; color:inherit; }
  .bd-keys{ color:var(--ink-soft); word-break:break-all; }
  .buy-note{ font-size:11px; color:var(--ink-soft); margin-top:4px; line-height:1.5; }
  .tf-list{ display:flex; flex-direction:column; gap:2px; }
  .tf-row{ display:flex; align-items:center; gap:10px; padding:6px 4px; border-bottom:1px solid var(--line); }
  .tf-row:first-child{ background:rgba(198,154,78,.10); border-radius:3px; }
  .tf-rank{ flex:0 0 auto; width:18px; text-align:center; font-size:12px; font-weight:700; color:var(--ink-soft); }
  .tf-combo{ flex:1; display:flex; align-items:center; gap:5px; }
  .tf-arrow{ color:var(--ink-soft); font-size:12px; }
  .tf-prob{ flex:0 0 auto; font-size:13px; font-weight:700; color:var(--brick); min-width:52px; text-align:right; }
  .subtab-bar{ display:flex; gap:6px; margin:12px 0 10px; border-bottom:1px solid var(--line); }
  .subtab-btn{ background:none; border:none; border-bottom:2px solid transparent; padding:7px 4px; margin-bottom:-1px;
               font-size:13px; font-weight:600; color:var(--ink-soft); cursor:pointer; }
  .subtab-btn.active{ color:var(--board); border-bottom-color:var(--gold); }
  .subtab-panel{ }
  .value-alert-badge{ background:#fdecc8; border:1px solid var(--gold); color:#8a5a12; border-radius:3px;
                       padding:2px 8px; font-size:11px; font-weight:700; }
  .dev-scenarios{ display:flex; flex-direction:column; gap:8px; }
  .dev-scenario-block{ background:var(--paper2); border-radius:4px; padding:7px 10px; }
  .dev-scenario-row{ display:flex; align-items:center; justify-content:space-between; gap:8px; }
  .dev-scenario-label{ font-size:12px; color:var(--ink); font-weight:600; }
  .dev-scenario-pct{ font-size:13px; font-weight:700; color:#b8763f; }
  .dev-picks{ margin-top:5px; font-size:11.5px; color:var(--ink-soft); display:flex; align-items:center; gap:6px; flex-wrap:wrap; }
  .dev-pick{ display:inline-flex; align-items:center; gap:3px; font-weight:700; color:var(--ink); }
  .hole-line{ font-size:13px; font-weight:600; color:var(--ink); display:flex; align-items:center; gap:6px; margin-bottom:10px; }
  .hole-tag{ font-size:10px; font-weight:700; color:#8a5a12; background:#fdecc8; border-radius:3px; padding:1px 6px; }
  .dev-anim-note{ font-size:10.5px; color:var(--ink-soft); line-height:1.5; margin:-4px 0 9px; }
  .dev-play-btn{ background:var(--board); color:#fff; border:none; border-radius:4px; padding:7px 16px;
                 font-size:12.5px; font-weight:700; cursor:pointer; margin-bottom:10px; }
  .dev-track-wrap{ background:#cfd6c6; border-radius:8px; padding:6px; margin-bottom:14px; }
  .dev-track-svg{ width:100%; height:auto; display:block; }
  .dev-track-road{ fill:#9a9d97; stroke:#7d8077; stroke-width:1; }
  .dev-track-field{ fill:url(#devGrassStripes); }
  .dev-lane-guide{ fill:none; stroke-width:1.1; opacity:.55; }
  .dev-lane-guide-inner{ stroke:#c0392b; }
  .dev-lane-guide-outer{ stroke:#2d5fa8; }
  .dev-finish-line-svg{ stroke:#fff; stroke-width:3; }
  .dev-track-caption{ font-size:10px; font-weight:700; text-anchor:middle; fill:var(--ink-soft); }
  .dev-track-caption-goal{ fill:#8a5a12; }
  .dev-track-corner-label{ font-size:7px; font-weight:700; text-anchor:middle; fill:#5c6b60; opacity:.75; }
  .dev-track-field-label{ font-size:8px; font-weight:700; text-anchor:middle; fill:rgba(255,255,255,.55); letter-spacing:1px; }
  .dev-track-arrow{ font-size:11px; font-weight:700; text-anchor:middle; fill:rgba(255,255,255,.6); }
  .dev-car-icon{ transition:none; }
  .dev-bike-wheel{ fill:#2a2a2a; }
  .dev-bike-frame{ stroke:#2a2a2a; stroke-width:1.4; stroke-linecap:round; }
  .dev-bike-rider{ stroke:rgba(0,0,0,.3); stroke-width:.6; }
  .dev-car-label{ font-size:7.5px; font-weight:800; text-anchor:middle; pointer-events:none; dominant-baseline:central; }
  .dev-line-connector{ fill:none; stroke:#fff; stroke-width:2.5; stroke-linecap:round; opacity:.5; }
  @media (max-width:420px){
    table.main{ font-size:10.5px; }
    table.main th, table.main td{ padding:4px 3px; }
  }
"""

TAB_SCRIPT = """
function showTab(id, btn){
  document.querySelectorAll('.race-panel').forEach(function(p){ p.style.display = 'none'; });
  document.querySelectorAll('.tab-btn').forEach(function(b){ b.classList.remove('active'); });
  document.getElementById(id).style.display = '';
  btn.classList.add('active');
}

// レースパネル内の「予想」「3連単」サブタブ切り替え
function showSubTab(tabId, which, btn){
  ['main', 'tf', 'dev', 'kf'].forEach(function(key){
    var panel = document.getElementById(tabId + '_sub_' + key);
    if(panel) panel.style.display = (which === key) ? '' : 'none';
  });
  var bar = btn.parentElement;
  if(bar){
    bar.querySelectorAll('.subtab-btn').forEach(function(b){ b.classList.remove('active'); });
  }
  btn.classList.add('active');
}

// 「HH:MM」形式の締切時刻と、日本時間での現在時刻から、締切までの残り分数を返す。
// 開いた瞬間のブラウザの時計を使うため、ページ生成時刻に関わらず常に正しく判定できる。
function minutesUntilDeadline(deadlineStr, nowJstMinutes){
  if(!deadlineStr) return 1e9;
  const parts = deadlineStr.split(':');
  if(parts.length !== 2) return 1e9;
  const deadlineMinutes = parseInt(parts[0],10)*60 + parseInt(parts[1],10);
  const diff = deadlineMinutes - nowJstMinutes;
  if(diff < -5) return 1e9 + (-diff); // 5分以上過ぎているものは終了扱いで後方へ
  return diff < 0 ? 0 : diff;
}

function getNowJstMinutes(){
  // タイムゾーンに関わらず、日本時間（Asia/Tokyo）の「今」の分を取得する
  const parts = new Intl.DateTimeFormat('ja-JP', {
    timeZone: 'Asia/Tokyo', hour: '2-digit', minute: '2-digit', hour12: false
  }).formatToParts(new Date());
  const h = parseInt(parts.find(p=>p.type==='hour').value, 10);
  const m = parseInt(parts.find(p=>p.type==='minute').value, 10);
  return h*60 + m;
}

// タップ式の2着・3着ウィジェット（表4・表5の代わり）
function barRowHtml(c, tappable, onclickAttr){
  const pct = Math.min(Math.max(c.prob, 2), 100);
  const activeCls = c.active ? ' active' : '';
  const clickAttr = tappable ? ' onclick="'+onclickAttr+'"' : '';
  return '<div class="mw-bar-row'+(tappable?' mw-bar-row-tap':'')+activeCls+'"'+clickAttr+'>' +
    '<span class="car" style="background:'+c.bg+';color:'+c.fg+';">'+c.car+'</span>' +
    '<span class="mw-bar-name">'+c.name+'</span>' +
    '<span class="mw-bar-track"><span class="mw-bar-fill" style="width:'+pct+'%;"></span></span>' +
    '<span class="mw-bar-val num">'+c.prob.toFixed(0)+'</span>' +
  '</div>';
}
function renderMatrixWidget(tabId){
  const payload = window.MATRIX_DATA && window.MATRIX_DATA[tabId];
  if(!payload) return;
  const car = payload.selected || payload.default;
  const chipsEl = document.getElementById(tabId+'_chips1');
  if(!chipsEl) return;
  chipsEl.innerHTML = payload.cars.map(function(c){
    const isActive = c.car === car;
    const bg = isActive ? c.bg : 'transparent';
    const fg = isActive ? c.fg : 'inherit';
    return '<button type="button" class="mw-chip'+(isActive?' active':'')+'" ' +
      'style="background:'+bg+';color:'+fg+';border-color:'+c.bg+';" ' +
      'onclick="selectMatrixFirst(\\''+tabId+'\\','+c.car+')">'+c.car+'</button>';
  }).join('');
  const data = payload.data[String(car)] || {second:[], third_by_second:{}};
  const secondCar = payload.selectedSecond && payload.selectedSecond[car] ? payload.selectedSecond[car] : data.default_second;
  const bars2El = document.getElementById(tabId+'_bars2');
  bars2El.innerHTML = data.second.length ? data.second.map(function(c2){
    const marked = Object.assign({}, c2, {active: c2.car === secondCar});
    return barRowHtml(marked, true, 'selectMatrixSecond(\\''+tabId+'\\','+car+','+c2.car+')');
  }).join('') : '<p class="dim">データがありません</p>';

  const label3El = document.getElementById(tabId+'_label3');
  const bars3El = document.getElementById(tabId+'_bars3');
  const thirdList = secondCar ? (data.third_by_second[String(secondCar)] || []) : [];
  if(secondCar){
    label3El.textContent = car+'→'+secondCar+'のとき3着に来るのは';
    bars3El.innerHTML = thirdList.length ? thirdList.map(function(c3){ return barRowHtml(c3, false); }).join('') : '<p class="dim">データがありません</p>';
  } else {
    label3El.textContent = '';
    bars3El.innerHTML = '';
  }
}
function selectMatrixFirst(tabId, car){
  window.MATRIX_DATA[tabId].selected = car;
  renderMatrixWidget(tabId);
}
function selectMatrixSecond(tabId, firstCar, secondCar){
  const payload = window.MATRIX_DATA[tabId];
  payload.selectedSecond = payload.selectedSecond || {};
  payload.selectedSecond[firstCar] = secondCar;
  renderMatrixWidget(tabId);
}

// 3連単一覧（1着候補ごとにタップで絞り込み）
function renderTrifectaGroups(tabId){
  const payload = window.TRIFECTA_DATA && window.TRIFECTA_DATA[tabId];
  if(!payload) return;
  const car = payload.selected || payload.default;
  const chipsEl = document.getElementById(tabId+'_tf_chips');
  if(!chipsEl) return;
  chipsEl.innerHTML = payload.cars.map(function(c){
    const isActive = c.car === car;
    const bg = isActive ? c.bg : 'transparent';
    const fg = isActive ? c.fg : 'inherit';
    return '<button type="button" class="tf-chip'+(isActive?' active':'')+'"' +
      ' style="background:'+bg+';color:'+fg+';border-color:'+c.bg+';"' +
      ' onclick="selectTrifectaCar(\\''+tabId+'\\','+c.car+')">'+c.car+'号車<span class="mw-chip-sub">'+c.total.toFixed(1)+'%</span></button>';
  }).join('');
  const list = payload.groups[String(car)] || [];
  const listEl = document.getElementById(tabId+'_tf_list');
  listEl.innerHTML = list.length ? list.map(function(c, i){
    return '<div class="tf-row">' +
      '<span class="tf-rank">'+(i+1)+'</span>' +
      '<span class="tf-combo">' +
        '<span class="car" style="background:'+payload.cars.find(function(x){return x.car===car;}).bg+';color:'+payload.cars.find(function(x){return x.car===car;}).fg+';">'+car+'</span>' +
        '<span class="tf-arrow">\\u2192</span>' +
        '<span class="car" style="background:'+carColorLookup(payload,c.second).bg+';color:'+carColorLookup(payload,c.second).fg+';">'+c.second+'</span>' +
        '<span class="tf-arrow">\\u2192</span>' +
        '<span class="car" style="background:'+carColorLookup(payload,c.third).bg+';color:'+carColorLookup(payload,c.third).fg+';">'+c.third+'</span>' +
      '</span>' +
      ((c.badges||[]).length ? '<span class="tf-badge" style="background:#555;color:#fff">消し(AI推奨)</span>' : '') +
      '<span class="tf-prob">'+c.prob.toFixed(2)+'%</span>' +
      (c.odds ? '<span class="tf-odds">'+c.odds+'倍</span>' : '') +
      '<span class="tf-be" title="この倍率以上のオッズなら、予測が正しいとき期待値が100円超えになります">'+(c.prob>0?(100/c.prob).toFixed(c.prob>=1?0:0):'-')+'倍〜</span>' +
    '</div>';
  }).join('') : '<p class="dim">データがありません</p>';
  bdInit(tabId);
}
function carColorLookup(payload, car){
  const found = payload.cars.find(function(x){ return x.car === car; });
  return found || {bg:'#888', fg:'#fff'};
}
function selectTrifectaCar(tabId, car){
  window.TRIFECTA_DATA[tabId].selected = car;
  renderTrifectaGroups(tabId);
}

// ---- 買い目ビルダー ----
// 実績は人気ベースの確率順で試算した的中率／回収率。本線・押さえは10/24〜10/26の181レース、それ以外は10/23・10/24の86レース
var BD_PRESETS = [
  ['honsen','本線(1-5位)','181レース 39%／83%'], ['osae','押さえまで(1-10位)','181レース 52%／76%'],
  ['osae2','押さえの押さえまで(1-20位)','86レース 72%／84%'], ['osae2only','押さえの押さえだけ(11-20位)','86レース 13%／68%'],
  ['synth','合成オッズ目標まで広げる','86レース 目標3倍で17%／73%'], ['ana','穴(30-150倍の確率上位10点)','86レース 16%／76%'],
  ['oana','大穴(100-500倍の確率上位10点)','86レース 8%／109%'], ['aiana','AI穴(AIが人気の1.5倍以上評価・20倍以上)','86レース 3%／29%'],
  ['custom','自由に設定','—']
];
function bdState(p){
  if(!p.bd) p.bd = {preset:'osae', rf:1, rt:10, omin:'', omax:'', synth:3, csynth:0, max:0, heads:[]};
  return p.bd;
}
function bdUntil(list, T){
  var out = [], inv = 0;
  for(var i=0;i<list.length;i++){
    var c = list[i]; if(!c.o) continue;
    var ni = inv + 1/c.o;
    if(1/ni < T) break;
    out.push(c); inv = ni;
  }
  return out;
}
function bdSelect(p, st){
  var A = (p.all||[]).map(function(c,i){ return {k:c[0]+'-'+c[1]+'-'+c[2], f:c[0], p:c[3], o:c[4], ai:c[5], r:i+1}; });
  if(st.heads.length) A = A.filter(function(c){ return st.heads.indexOf(c.f) >= 0; });
  var S;
  switch(st.preset){
    case 'honsen': S = A.filter(function(c){return c.r<=5;}); break;
    case 'osae': S = A.filter(function(c){return c.r<=10;}); break;
    case 'osae2': S = A.filter(function(c){return c.r<=20;}); break;
    case 'osae2only': S = A.filter(function(c){return c.r>10 && c.r<=20;}); break;
    case 'synth': S = bdUntil(A, +st.synth || 3); break;
    case 'ana': S = A.filter(function(c){return c.o && c.o>=30 && c.o<=150;}).slice(0,10); break;
    case 'oana': S = A.filter(function(c){return c.o && c.o>=100 && c.o<=500;}).slice(0,10); break;
    case 'aiana': S = A.filter(function(c){return c.o && c.o>=20 && c.ai!=null && c.ai>=1.5*c.p;})
                      .sort(function(a,b){return b.ai-a.ai;}).slice(0,10); break;
    default:
      S = A.filter(function(c){
        return c.r >= (+st.rf||1) && c.r <= (+st.rt||9999) &&
          (st.omin==='' || (c.o && c.o >= +st.omin)) && (st.omax==='' || (c.o && c.o <= +st.omax));
      });
      if(+st.csynth > 0) S = bdUntil(S, +st.csynth);
      if(+st.max > 0) S = S.slice(0, +st.max);
  }
  return S;
}
function bdInit(tabId){
  var p = window.TRIFECTA_DATA[tabId], el = document.getElementById(tabId+'_bd_ctl');
  if(!p || !el || !p.all || p.bdReady) return;
  p.bdReady = true;
  var st = bdState(p);
  var opts = BD_PRESETS.map(function(x){ return '<option value="'+x[0]+'"'+(x[0]===st.preset?' selected':'')+'>'+x[1]+'</option>'; }).join('');
  var heads = p.cars.slice().sort(function(a,b){return a.car-b.car;}).map(function(c){
    return '<button type="button" class="bd-head" data-car="'+c.car+'" style="border-color:'+c.bg+'" onclick="bdHead(\\''+tabId+'\\','+c.car+',this)">'+c.car+'</button>';
  }).join('');
  el.innerHTML =
    '<div class="bd-row"><label>買い方 <select id="'+tabId+'_bd_preset" onchange="bdSet(\\''+tabId+'\\',\\'preset\\',this.value)">'+opts+'</select></label></div>' +
    '<div class="bd-row">1着を絞る '+heads+'<span class="bd-hint">(押さない＝全部)</span></div>' +
    '<div class="bd-row bd-custom" id="'+tabId+'_bd_custom">' +
      '<label>順位 <input type="number" min="1" value="'+st.rf+'" onchange="bdSet(\\''+tabId+'\\',\\'rf\\',this.value)">〜<input type="number" min="1" value="'+st.rt+'" onchange="bdSet(\\''+tabId+'\\',\\'rt\\',this.value)">位</label>' +
      '<label>オッズ <input type="number" min="1" placeholder="下限" onchange="bdSet(\\''+tabId+'\\',\\'omin\\',this.value)">〜<input type="number" min="1" placeholder="上限" onchange="bdSet(\\''+tabId+'\\',\\'omax\\',this.value)">倍</label>' +
      '<label>最大 <input type="number" min="0" value="0" onchange="bdSet(\\''+tabId+'\\',\\'max\\',this.value)">点(0=制限なし)</label>' +
      '<label>合成オッズ <input type="number" min="0" step="0.5" value="0" onchange="bdSet(\\''+tabId+'\\',\\'csynth\\',this.value)">倍以上を保つ(0=なし)</label>' +
    '</div>' +
    '<div class="bd-row" id="'+tabId+'_bd_synthrow"><label>合成オッズの目標 <input type="number" min="0" step="0.5" value="'+st.synth+'" onchange="bdSet(\\''+tabId+'\\',\\'synth\\',this.value)">倍以上を保って広げる</label></div>';
  bdRender(tabId);
}
function bdSet(tabId, key, val){
  var p = window.TRIFECTA_DATA[tabId], st = bdState(p);
  st[key] = (key==='preset') ? val : (val===''?'':val);
  bdRender(tabId);
}
function bdHead(tabId, car, btn){
  var p = window.TRIFECTA_DATA[tabId], st = bdState(p), i = st.heads.indexOf(car);
  if(i >= 0){ st.heads.splice(i,1); btn.classList.remove('on'); btn.style.background=''; btn.style.color=''; }
  else { st.heads.push(car); btn.classList.add('on'); var c = carColorLookup(p, car); btn.style.background=c.bg; btn.style.color=c.fg; }
  bdRender(tabId);
}
function bdRender(tabId){
  var p = window.TRIFECTA_DATA[tabId], st = bdState(p), out = document.getElementById(tabId+'_bd_out');
  if(!out) return;
  var cu = document.getElementById(tabId+'_bd_custom'), sr = document.getElementById(tabId+'_bd_synthrow');
  if(cu) cu.style.display = st.preset==='custom' ? '' : 'none';
  if(sr) sr.style.display = st.preset==='synth' ? '' : 'none';
  var S = bdSelect(p, st);
  var hasOdds = S.length && S.every(function(c){return c.o;});
  var prob = S.reduce(function(a,c){return a+c.p;},0);
  var inv = hasOdds ? S.reduce(function(a,c){return a+1/c.o;},0) : 0;
  var syn = inv ? 1/inv : null;
  var ev = syn ? prob*syn/100 : null;
  var hist = (BD_PRESETS.filter(function(x){return x[0]===st.preset;})[0]||[])[2];
  var head = '<div class="bd-sum"><b>'+S.length+'点</b>・当たる見込み <b>'+prob.toFixed(1)+'%</b>' +
    (syn ? '・合成オッズ <b>'+syn.toFixed(1)+'倍</b>・期待値 <b class="'+(ev>=1?'bd-good':'')+'">'+ev.toFixed(2)+'</b>' : '・オッズ発売前（合成オッズは発売後に表示）') +
    (hist && hist!=='—' ? '<div class="bd-hist">過去の実績(的中率／回収率): '+hist+(st.heads.length?'(1着を絞らない場合の数字)':'')+'</div>' : '') + '</div>';
  var list = S.length ? S.map(function(c){
    var parts = c.k.split('-').map(Number);
    return '<div class="tf-row"><span class="tf-rank">'+c.r+'</span><span class="tf-combo">' +
      parts.map(function(n){ var cc = carColorLookup(p,n); return '<span class="car" style="background:'+cc.bg+';color:'+cc.fg+';">'+n+'</span>'; }).join('<span class="tf-arrow">→</span>') +
      '</span><span class="tf-prob">'+c.p.toFixed(2)+'%</span>' + (c.o?'<span class="tf-odds">'+c.o+'倍</span>':'') +
      (c.ai!=null?'<span class="tf-odds">AI '+c.ai.toFixed(2)+'%</span>':'') + '</div>';
  }).join('') : '<p class="dim">条件に合う買い目がありません</p>';
  var keys = S.map(function(c){return c.k;}).join(' ');
  out.innerHTML = head + '<div class="tf-list">'+list+'</div>' +
    (S.length ? '<div class="bd-copy"><button type="button" onclick="bdCopy(this)" data-k="'+keys+'">買い目をコピー</button><span class="bd-keys">'+keys+'</span></div>' : '');
}
function bdCopy(btn){
  var t = btn.getAttribute('data-k');
  if(navigator.clipboard){ navigator.clipboard.writeText(t).then(function(){ btn.textContent='コピーしました'; }, function(){ btn.textContent='長押しで選択してください'; }); }
}

// 展開シミュレーションのアニメーション再生（実際のバンク形状の上を動かす）
// トラック座標系: 中心(200,120)、直線半長80、コーナー基準半径70、レーン幅30
// （report.py の SVG <path>（dev-track-outline）とここのジオメトリ定数は対応している）
// 画面の奥（上側 y小）を向正面（バックストレッチ）、手前（下側 y大）をゴール
// （ホームストレッチ）とする。フィニッシュ（fraction=0=1.0）は、ホームストレッチが
// 手前右側のコーナーに入る直前（x=cx+halfLen側）に位置する。実際の競輪と同じ
// 反時計回り（左回り）：ゴール→右コーナー→向正面→左コーナー→ゴール、の順で周回する。
function devTrackXY(fraction, lane){
  var cx = 200, cy = 150, halfLen = 80, R = 70, laneW = 42;
  var r = R + lane * laneW;
  if(fraction < 0.25){
    // 右側コーナー（ゴール側→向正面側、外側＝右に膨らむ）
    var t1 = fraction / 0.25;
    var a1 = (90 - 180 * t1) * Math.PI / 180;
    return { x: (cx + halfLen) + r * Math.cos(a1), y: cy + r * Math.sin(a1) };
  } else if(fraction < 0.5){
    // 向正面（バックストレッチ、奥＝上側）: 右端→左端
    var t2 = (fraction - 0.25) / 0.25;
    return { x: (cx + halfLen) - t2 * (2 * halfLen), y: cy - r };
  } else if(fraction < 0.75){
    // 左側コーナー（向正面側→ゴール側、外側＝左に膨らむ）
    var t3 = (fraction - 0.5) / 0.25;
    var a3 = (-90 - 180 * t3) * Math.PI / 180;
    return { x: (cx - halfLen) + r * Math.cos(a3), y: cy + r * Math.sin(a3) };
  } else {
    // ホームストレッチ（ゴール、手前＝下側）: 左端→フィニッシュ(x=cx+halfLen)
    var t4 = (fraction - 0.75) / 0.25;
    return { x: (cx - halfLen) + t4 * (2 * halfLen), y: cy + r };
  }
}
function devFractionFromPosition(track, positionLaps){
  // positionLaps は既に「実際の周回距離（周）」そのもの（race_simulation.py の
  // build_animation 参照）。start_fraction はアニメーション開始地点（向正面あたり）
  // のトラック位置で、そこに周回距離をそのまま足すだけでよい（0-100换算は不要）。
  var f = track.start_fraction + positionLaps;
  return f - Math.floor(f);
}
// 進行方向の接線角度（度）を、fractionをごく僅かに前後にずらした2点から求める。
// 反時計回りに周回しているので、常に「少し先」の点との差分を使う。
function devTrackAngle(fraction, lane){
  var eps = 0.004;
  var f0 = fraction, f1 = fraction + eps;
  if(f1 >= 1) f1 -= 1;
  var p0 = devTrackXY(f0, lane);
  var p1 = devTrackXY(f1, lane);
  return Math.atan2(p1.y - p0.y, p1.x - p0.x) * 180 / Math.PI;
}
// 車体アイコン（<g class="dev-car-icon">、内側に回転用の<g>_bike、きょうだい要素に
// 直立したまま表示する車番<text>）の位置と向きをまとめて更新する。
function setDevCarPose(tabId, car, x, y, angleDeg){
  var outer = document.getElementById(tabId + '_dev_car_' + car);
  var bike = document.getElementById(tabId + '_dev_car_' + car + '_bike');
  if(outer){ outer.setAttribute('transform', 'translate(' + x + ',' + y + ')'); }
  if(bike){ bike.setAttribute('transform', 'rotate(' + angleDeg.toFixed(1) + ')'); }
}
function updateDevLineConnectors(tabId, anim, xyByCar){
  var groups = {};
  anim.cars.forEach(function(c){
    if(c.line_index === null || c.line_index === undefined) return;
    (groups[c.line_index] = groups[c.line_index] || []).push(c);
  });
  Object.keys(groups).forEach(function(idx){
    var members = groups[idx];
    if(members.length < 2) return;
    members.sort(function(a, b){ return a.line_position - b.line_position; });
    var el = document.getElementById(tabId + '_devline_' + idx);
    if(!el) return;
    var pts = members.map(function(c){
      var xy = xyByCar[c.car];
      return xy ? (xy.x + ',' + xy.y) : '';
    }).join(' ');
    el.setAttribute('points', pts);
  });
}
// Catmull-Romスプラインで5点のチェックポイントを滑らかに通す（各区間の境目で
// 速度が0にならず、ずっと同じ調子で動き続けるようにするため）。端点は同じ値を
// 複製して扱う（クランプ）。
function devCatmullRom(values, u){
  var n = values.length;
  var i = Math.floor(u);
  if(i < 0) i = 0;
  if(i > n - 2) i = n - 2;
  var t = u - i;
  var p0 = values[Math.max(i - 1, 0)];
  var p1 = values[i];
  var p2 = values[Math.min(i + 1, n - 1)];
  var p3 = values[Math.min(i + 2, n - 1)];
  var t2 = t * t, t3 = t2 * t;
  return 0.5 * ((2 * p1) + (-p0 + p2) * t +
    (2 * p0 - 5 * p1 + 4 * p2 - p3) * t2 +
    (-p0 + 3 * p1 - 3 * p2 + p3) * t3);
}
function placeDevCarsAtU(tabId, anim, u){
  var xyByCar = {};
  anim.cars.forEach(function(c){
    var pos = devCatmullRom(c.positions, u);
    var lane = devCatmullRom(c.lanes, u);
    var frac = devFractionFromPosition(anim.track, pos);
    var xy = devTrackXY(frac, lane);
    var angle = devTrackAngle(frac, lane);
    xyByCar[c.car] = xy;
    setDevCarPose(tabId, c.car, xy.x, xy.y, angle);
  });
  updateDevLineConnectors(tabId, anim, xyByCar);
}
function initDevTrack(tabId){
  var anim = window.DEV_ANIM_DATA && window.DEV_ANIM_DATA[tabId];
  if(!anim) return;
  placeDevCarsAtU(tabId, anim, 0);
}
function playDevAnimation(tabId){
  var anim = window.DEV_ANIM_DATA && window.DEV_ANIM_DATA[tabId];
  if(!anim) return;
  var totalMs = 9000; // ゆっくり・途切れず動く見た目にするため、やや長めの一定速度で通しで再生する
  var maxU = anim.checkpoints - 1;
  placeDevCarsAtU(tabId, anim, 0);
  var start = null;
  function frame(now){
    if(start === null) start = now;
    var t = Math.min((now - start) / totalMs, 1);
    placeDevCarsAtU(tabId, anim, t * maxU);
    if(t < 1){ requestAnimationFrame(frame); }
  }
  requestAnimationFrame(frame);
}

window.addEventListener('DOMContentLoaded', function(){
  const tabs = Array.from(document.querySelectorAll('.tab-btn'));
  if(window.MATRIX_DATA){
    Object.keys(window.MATRIX_DATA).forEach(renderMatrixWidget);
  }
  if(window.TRIFECTA_DATA){
    Object.keys(window.TRIFECTA_DATA).forEach(renderTrifectaGroups);
  }
  if(window.DEV_ANIM_DATA){
    Object.keys(window.DEV_ANIM_DATA).forEach(initDevTrack);
  }
  if(tabs.length === 0) return;
  // まとめページ（本命1着率45%超レース一覧など）からの「?r=5」のような直接リンクが
  // あれば、そのレース番号のタブを優先して開く。無ければ従来どおり締切が一番近い
  // レースを自動で開く。
  const rParam = new URLSearchParams(window.location.search).get('r');
  if(rParam){
    const direct = tabs.find(function(t){ return t.getAttribute('data-race-no') === rParam; });
    if(direct){ direct.click(); return; }
  }
  // 見ていたレースを覚えておき、「最新を表示」や再読み込みのあとも同じレースを開く(11/22)
  const SK = 'sel:' + location.pathname;
  tabs.forEach(function(t){ t.addEventListener('click', function(e){ if(e.isTrusted){ try{ sessionStorage.setItem(SK, t.getAttribute('data-race-no')); }catch(_){} } }); });
  let saved = null; try{ saved = sessionStorage.getItem(SK); }catch(_){}
  if(saved){
    const back = tabs.find(function(t){ return t.getAttribute('data-race-no') === saved; });
    if(back){ back.click(); return; }
  }
  const nowJstMinutes = getNowJstMinutes();
  let best = tabs[0], bestMins = Infinity;
  tabs.forEach(function(t){
    const mins = minutesUntilDeadline(t.getAttribute('data-deadline'), nowJstMinutes);
    if(mins < bestMins){ bestMins = mins; best = t; }
  });
  best.click();
});
"""


def _minutes_until_deadline(deadline_str, now):
    """
    "HH:MM" 形式の締切時刻と現在時刻(datetime)から、締切までの残り分数を返す。
    すでに締切を過ぎている場合は非常に大きな値を返し、並び替えで後方に回す。
    締切時刻が取得できていない場合も同様に後方に回す。
    """
    if not deadline_str:
        return 10**9
    try:
        h, m = map(int, deadline_str.split(":"))
    except (ValueError, AttributeError):
        return 10**9
    deadline_minutes = h * 60 + m
    now_minutes = now.hour * 60 + now.minute
    diff = deadline_minutes - now_minutes
    if diff < -5:  # 5分以上過ぎているものは「終了」扱いで後方へ
        return 10**9 + (-diff)
    return diff if diff >= 0 else 0


# 本命・穴の見分け(11/21): 万車率(100倍以上の3連単に入っている支持の割合)を、レースの格と頭数ごとの基準で比べる。
# 以前は全レース共通で「30%未満=本命・それ以外で買い目があれば穴」だったため、S級9車(重賞)は万車率がもともと
# 40〜55%あり、ほぼ全レースが「穴」になっていた。winticket 2025〜26年(約5万レース)の分布の下側30%を本命、上側30%を穴とする。
MAN_TH = {("A", 7): (0.212, 0.310), ("S", 7): (0.260, 0.345), ("A", 9): (0.30, 0.42), ("S", 9): (0.42, 0.55)}


def man_level(info, rows=None):
    """'hon'(本命) / 'ana'(穴) / None(普通)"""
    mv = (info or {}).get("manshaken") or {}
    man = mv.get("man")
    if man is None:
        return None
    rows = rows or []
    n9 = 9 if len(rows) >= 8 else 7
    s = sum(1 for r in rows if str(r.get("rank", "")).startswith("S"))
    cls = "S" if rows and s >= len(rows) / 2 else "A"
    lo, hi = MAN_TH.get((cls, n9), (0.30, 0.45))
    return "hon" if man < lo else "ana" if man >= hi else None


def render_venue_page(venue, races, date, now=None):
    date_str = date.strftime("%Y年%m月%d日")
    venue_name = VENUE_NAMES.get(venue, venue)
    # レース番号順に並べる（「今に一番近いレース」の判定は開いた瞬間にブラウザ側のJSで行う）
    races = sorted(races, key=lambda r: r["race_info"]["race_no"])

    tabs = ""
    panels = ""
    for r in races:
        no = r["race_info"]["race_no"]
        deadline = r["race_info"].get("deadline") or ""
        tab_id = f"race{no}"
        _lv = man_level(r["race_info"], (r.get("prediction") or {}).get("rows"))
        _hon = _lv == "hon"
        _ana = _lv == "ana"
        label = (f"{no}R" + ("<span class='tab-ana'>穴</span>" if _ana else "") +
                 (f"<br><span class='tab-deadline'>{deadline}</span>" if deadline else "") +
                 ("<br><span class='tab-hon'>本命</span>" if _hon else ""))
        tabs += (f'<button class="tab-btn{" hon" if _hon else ""}" data-deadline="{deadline}" data-race-no="{no}" '
                 f'onclick="showTab(\'{tab_id}\', this)">{label}</button>')
        r["race_info"].setdefault("date", date.strftime("%Y%m%d"))
        panels += render_race_card(r, tab_id)

    return f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{venue_name}競輪 AI予想 {date_str}</title>
<style>{COMMON_STYLE}{RACE_PANEL_STYLE}</style>
</head>
<body>
<header>
  <div class="top-row">
    <h1>&larr; <a href="../index.html">{venue_name}競輪</a></h1>
    <span class="date">{date_str}</span>
  </div>
  {gate_stripe_html()}
</header>
<main>
  <div class="tab-bar">{tabs if tabs else "<p>本日このレース場のデータは取得できませんでした。</p>"}</div>
  {panels}
</main>
<footer>このページはGitHub Actionsにより毎朝自動生成されています。予測はAIモデルによる参考情報であり、的中を保証するものではありません。</footer>
<script>{TAB_SCRIPT}</script>
<script>{LIVE_SCRIPT}</script>
</body>
</html>"""


def _race_flags(rd):
    """レースの特記事項（本命が堅い／拮抗／妙味候補）のキー一覧を返す。"""
    flags = []
    result = rd.get("prediction")
    if man_level(rd["race_info"], (result or {}).get("rows")) == "hon":
        return ["honmei"]
    if [x for x in (rd["race_info"].get("recommend") or []) if x[2]]:
        flags.append("ana")
    if result:
        if result.get("is_close_race"):
            flags.append("close")
    if rd["race_info"].get("odds_value_alert"):
        flags.append("value")
    return flags


def render_index(all_race_data, date=None, now=None):
    import json
    date = date or datetime.date.today()
    weekday_map = {0: "月", 1: "火", 2: "水", 3: "木", 4: "金", 5: "土", 6: "日"}
    date_str = f"{date.strftime('%Y年%m月%d日')}({weekday_map[date.weekday()]})"

    by_venue = {}
    for rd in all_race_data:
        v = rd["race_info"]["venue"]
        by_venue.setdefault(v, []).append(rd)

    # 全レースの (venue, race_no, deadline) をJSに渡し、開いた瞬間に一番近いものを選ばせる
    all_races_json = json.dumps([
        {"venue": rd["race_info"]["venue"], "name": VENUE_NAMES.get(rd["race_info"]["venue"], rd["race_info"]["venue"]),
         "race_no": rd["race_info"]["race_no"], "deadline": rd["race_info"].get("deadline"),
         "flags": _race_flags(rd),
         "rec": [[lb, " ".join(ts)] for k, lb, ts in (rd["race_info"].get("recommend") or []) if k != "ref"],
         "man": round((rd["race_info"].get("manshaken") or {}).get("man") or 0, 3)}
        for rd in all_race_data if rd["race_info"].get("deadline")
    ], ensure_ascii=False)

    from zoneinfo import ZoneInfo as _ZI
    updated_str = (now or datetime.datetime.now(_ZI("Asia/Tokyo"))).strftime("%m/%d %H:%M")

    def venue_card(slug):
        name = VENUE_NAMES.get(slug, slug)
        races = by_venue.get(slug)
        if not races:
            return f'<div class="venue-card inactive"><span class="vname">{name}</span></div>'

        races_sorted = sorted(races, key=lambda r: r["race_info"]["race_no"])
        races_json = json.dumps([
            {"race_no": r["race_info"]["race_no"], "deadline": r["race_info"].get("deadline")}
            for r in races_sorted
        ], ensure_ascii=False)
        races_json_attr = races_json.replace('"', "&quot;")
        return f"""
        <a class="venue-card active" href="{slug}/index.html" data-races="{races_json_attr}">
          <span class="vname">{name}</span>
          <span class="meta next-race-meta">…</span>
        </a>"""

    # 開催している場だけをカードで並べる(開催なしの場を全部並べると画面の大半が灰色のタイルになるため)
    open_slugs = [v for row in VENUE_GRID for v in row if v and by_venue.get(v)]
    rows_html = ""
    for i in range(0, len(open_slugs), 2):
        rows_html += '<div class="venue-row">' + "".join(venue_card(v) for v in open_slugs[i:i + 2]) + '</div>'
    if not open_slugs:
        rows_html = '<p class="dim">本日の開催はありません。</p>'

    index_script = """
    function minutesUntilDeadline(deadlineStr, nowJstMinutes){
      if(!deadlineStr) return 1e9;
      const parts = deadlineStr.split(':');
      if(parts.length !== 2) return 1e9;
      const deadlineMinutes = parseInt(parts[0],10)*60 + parseInt(parts[1],10);
      const diff = deadlineMinutes - nowJstMinutes;
      if(diff < -5) return 1e9 + (-diff);
      return diff < 0 ? 0 : diff;
    }
    function getNowJstMinutes(){
      const parts = new Intl.DateTimeFormat('ja-JP', {
        timeZone: 'Asia/Tokyo', hour: '2-digit', minute: '2-digit', hour12: false
      }).formatToParts(new Date());
      const h = parseInt(parts.find(p=>p.type==='hour').value, 10);
      const m = parseInt(parts.find(p=>p.type==='minute').value, 10);
      return h*60 + m;
    }
    window.addEventListener('DOMContentLoaded', function(){
      const races = ALL_RACES_DATA;
      const nowJstMinutes = getNowJstMinutes();

      // 「まもなく締切のレース」一覧（1件だけだと直前すぎて買えないことがあるため、近い順に複数件表示する）
      const box = document.getElementById('upcomingListBox');
      if(races.length && box){
        const withMins = races.map(function(r){
          return {r: r, mins: minutesUntilDeadline(r.deadline, nowJstMinutes)};
        });
        withMins.sort(function(a,b){ return a.mins - b.mins; });
        const recs = withMins.filter(function(x){ return x.mins < 1e9 && (x.r.rec||[]).length; });
        const upcoming = recs.slice(0, 12);
        let html = '<h2 class="section">回収率重視の買い目(これからのレース)</h2>' +
          '<p class="dim" style="font-size:12px;margin:0 0 6px">過去の検証(2025〜2026年 約5万レース)で回収率100%を超えた形に当たったレースだけ。( )は過去の回収率</p>';
        if(upcoming.length){
          html += '<div class="upcoming-list">';
          upcoming.forEach(function(x, idx){
            const r = x.r;
            const soon = x.mins <= 5 ? ' soon' : '';
            const bets = r.rec.map(function(b){ return '<span class="up-bet"><span class="up-badge up-badge-man">' + b[0] + '</span> <b>' + b[1] + '</b></span>'; }).join('');
            html += '<a class="upcoming-row' + soon + '" href="' + r.venue + '/index.html?r=' + r.race_no + '">' +
              '<span class="up-rank">' + (idx+1) + '</span>' +
              '<span class="up-main"><span class="up-name">' + r.name + ' ' + r.race_no + 'R</span>' +
              '<span class="up-badges up-bets">' + bets + '</span></span>' +
              '<span class="up-time">' + r.deadline + '<br>(あと約' + x.mins + '分)</span></a>';
          });
          html += '</div>';
        } else {
          html += '<p class="dim">今日これから締切のレースに、回収率重視の買い目はありません。</p>';
        }
        box.innerHTML = html;
      }

      // 各競輪場カードの「次走」表示（現在時刻に一番近いレース番号・締切）
      document.querySelectorAll('.venue-card[data-races]').forEach(function(card){
        let venueRaces;
        try { venueRaces = JSON.parse(card.getAttribute('data-races')); } catch(e){ venueRaces = []; }
        const metaEl = card.querySelector('.next-race-meta');
        if(!metaEl) return;
        let best = null, bestMins = Infinity;
        venueRaces.forEach(function(r){
          const mins = minutesUntilDeadline(r.deadline, nowJstMinutes);
          if(mins < bestMins){ bestMins = mins; best = r; }
        });
        if(!best){ metaEl.textContent = venueRaces.length + 'レース'; return; }
        if(bestMins >= 1e9){
          metaEl.textContent = '本日終了';
        } else {
          metaEl.textContent = '次走 ' + best.race_no + 'R（' + (best.deadline || '') + '）';
        }
      });
    });
    """.replace("ALL_RACES_DATA", all_races_json)

    return f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>競輪AI予想 {date_str}</title>
<style>
{COMMON_STYLE}
  main{{ max-width:900px; margin:0 auto; padding:16px 10px 60px; }}
  h2.section{{ font-size:14px; color:var(--ink-soft); margin:18px 0 10px; }}
  {_TABNAV_STYLE}
  .venue-row{{ display:grid; grid-template-columns:repeat(4,1fr); gap:8px; margin-bottom:8px; }}
  .venue-card{{ border-radius:8px; padding:14px 10px; min-height:64px; display:flex; flex-direction:column; justify-content:center; gap:4px; }}
  .venue-card.active{{ background:#fff; border:1px solid var(--border); box-shadow:0 1px 3px rgba(0,0,0,.06); }}
  .venue-card.active .vname{{ font-weight:800; font-size:14px; color:var(--ink); }}
  .venue-card.active .meta{{ font-size:11px; color:var(--ink-soft); }}
  .venue-card.inactive{{ background:#eee9dd; opacity:.55; }}
  .venue-card.inactive .vname{{ font-size:13px; color:#9a9488; }}
  .venue-card.active .meta.next-race-meta{{ font-size:11px; color:#b5482f; font-weight:700; }}
  .upcoming-list{{ display:flex; flex-direction:column; gap:6px; margin-bottom:20px; }}
  .upcoming-row{{ display:flex; align-items:center; gap:10px; background:#fff; border:1px solid var(--border);
                  border-radius:8px; padding:9px 12px; font-size:13px; }}
  .upcoming-row.soon{{ background:linear-gradient(135deg,#fff4de,#fbe9c9); border-color:var(--gold); }}
  .up-rank{{ display:inline-flex; align-items:center; justify-content:center; width:20px; height:20px; border-radius:50%;
             background:var(--navy); color:#fff; font-size:11px; font-weight:700; flex:0 0 auto; }}
  .up-main{{ flex:1; min-width:0; display:flex; flex-direction:column; gap:4px; }}
  .up-name{{ font-weight:700; color:var(--ink); }}
  .up-badges{{ display:flex; flex-wrap:wrap; gap:4px; }}
  .up-badge{{ font-size:10.5px; font-weight:700; color:#fff; border-radius:4px; padding:1px 6px; }}
  .up-badge-high{{ background:var(--brick); }} .up-badge-close{{ background:var(--slate); }}
  .up-badge-ana{{ background:#6A4FA0; }} .up-badge-man{{ background:#C8402A; }}
  .up-bets{{ display:flex; flex-direction:column; gap:2px; }} .up-bet{{ font-size:12px; }}
  .up-badge-value{{ background:#8a5a12; }}
  .up-time{{ font-size:12px; color:#8a5a12; font-weight:700; white-space:nowrap; }}
  @media (max-width:520px){{ .venue-row{{ grid-template-columns:repeat(2,1fr); }} }}
</style>
</head>
<body>
<header>
  <div class="top-row">
    <h1>競輪AI予想</h1>
    <span class="date">{date_str}</span>
  </div>
  <p class="tagline">回収率重視。過去に回収率100%を超えた買い方だけを出します。</p>
  {gate_stripe_html()}
</header>
<main>
  <div id="upcomingListBox"></div>
  {_tab_grid_html()}
  <h2 class="section">本日の開催場</h2>
  {rows_html if by_venue else "<p style='text-align:center;color:var(--ink-soft);'>本日は取得できたレースがありませんでした。</p>"}
</main>
<footer>最終更新 {updated_str}（1時間おきに自動更新）<br>このページはGitHub Actionsにより自動生成されています。予測はAIモデルによる参考情報であり、的中を保証するものではありません。</footer>
<script>{index_script}</script>
</body>
</html>"""


def render_venues_page(date=None):
    date = date or datetime.date.today()
    weekday_map = {0: "月", 1: "火", 2: "水", 3: "木", 4: "金", 5: "土", 6: "日"}
    date_str = f"{date.strftime('%Y年%m月%d日')}({weekday_map[date.weekday()]})"

    def fmt(v, unit=""):
        return f"{v}{unit}" if v is not None else "—"

    rows_html = ""
    for slug, name in VENUE_NAMES.items():
        d = VENUE_BANK_DATA.get(slug, {})
        bclass = bank_class(d.get("circumference"))
        tendency = straight_tendency(d.get("literal_straight"))
        bclass_badge = f'<span class="bclass-badge bclass-{bclass}">{bclass}</span>' if bclass else ""
        tendency_badge = f'<span class="tendency-badge">{tendency}</span>' if tendency else ""
        note = d.get("note")

        if note:
            rows_html += f"""
            <tr>
              <td class="vname-cell">{name}</td>
              <td colspan="9" class="dim">{note}</td>
            </tr>"""
            continue

        rows_html += f"""
        <tr>
          <td class="vname-cell"><a href="{slug}/bank.html">{name}</a> {bclass_badge}</td>
          <td>{fmt(d.get('literal_straight'), 'm')} {tendency_badge}</td>
          <td>{fmt(d.get('center_cant'))}</td>
          <td>{fmt(d.get('straight_cant'))}</td>
          <td>{fmt(d.get('home_width'), 'm')}</td>
          <td>{fmt(d.get('back_width'), 'm')}</td>
          <td>{fmt(d.get('center_width'), 'm')}</td>
          <td>{fmt(d.get('record_time'))}<br><span class="dim">{fmt(d.get('record_holder'))}</span></td>
          <td>{fmt(d.get('nige_1st'), '%')}</td>
          <td>{fmt(d.get('sashi_1st'), '%')}</td>
          <td>{fmt(d.get('makuri_1st'), '%')}</td>
        </tr>"""

    return f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>全競輪場データ | 競輪AI予想</title>
<style>
{COMMON_STYLE}
  main{{ max-width:1100px; margin:0 auto; padding:16px 10px 60px; }}
  h2.section{{ font-size:14px; color:var(--ink-soft); margin:18px 0 10px; }}
  .table-scroll{{ overflow-x:auto; }}
  table.venues{{ width:100%; border-collapse:collapse; font-size:12px; background:#fff; }}
  table.venues th, table.venues td{{ border:1px solid var(--border); padding:6px 8px; text-align:center; white-space:nowrap; }}
  table.venues td.vname-cell a{{ color:var(--navy); text-decoration:underline; }}
  table.venues th{{ background:var(--paper2); position:sticky; top:0; }}
  table.venues td.vname-cell, table.venues th:first-child{{ text-align:left; white-space:nowrap; font-weight:700; }}
  .bclass-badge{{ display:inline-block; border-radius:4px; padding:0 5px; font-size:10px; font-weight:700; margin-left:4px; }}
  .bclass-333{{ background:#e3f0ff; color:var(--slate); }}
  .bclass-400{{ background:var(--paper2); color:var(--ink-soft); }}
  .bclass-500{{ background:#fde3e3; color:var(--brick); }}
  .tendency-badge{{ display:block; font-size:9.5px; color:var(--ink-soft); font-weight:400; margin-top:1px; white-space:nowrap; }}
  .dim{{ color:var(--ink-soft); font-size:10.5px; }}
  .legend{{ background:#f7f5ee; border:1px dashed var(--border); border-radius:8px; padding:10px 12px; font-size:12px; color:var(--ink-soft); margin-bottom:14px; }}
</style>
</head>
<body>
<header>
  <div class="top-row">
    <h1>&larr; <a href="index.html">全競輪場データ</a></h1>
    <span class="date">{date_str}</span>
  </div>
  <p class="tagline">全国43場のバンク特性を1枚で。</p>
  {gate_stripe_html()}
</header>
<main>
  <div class="legend">
    周長バッジ：<span class="bclass-badge bclass-333">333</span>は小回り・先行有利の傾向、
    <span class="bclass-badge bclass-500">500</span>は大回り・差し有利の傾向、
    <span class="bclass-badge bclass-400">400</span>はその中間（全国で最も多い標準的なバンク）です。
    決まり手出現率はA級7車・2021〜2025年の集計（参考値）。
  </div>
  <div class="table-scroll">
    <table class="venues">
      <thead>
        <tr>
          <th>競輪場</th><th>みなし直線</th><th>センターカント</th><th>直線カント</th>
          <th>ホーム幅員</th><th>バック幅員</th><th>センター幅員</th><th>バンクレコード</th>
          <th>逃げ1着率</th><th>差し1着率</th><th>捲り1着率</th>
        </tr>
      </thead>
      <tbody>{rows_html}</tbody>
    </table>
  </div>
</main>
<footer>データ出典：keirin-brother.com「競輪場のバンクの特徴」（元データ: KEIRIN.JP）、決まり手出現率は競輪CLUBデータ分析。物理的な施設特性のため、更新頻度は低いです。</footer>
</body>
</html>"""


def _fmt_date_jp(date=None):
    date = date or datetime.date.today()
    weekday_map = {0: "月", 1: "火", 2: "水", 3: "木", 4: "金", 5: "土", 6: "日"}
    return f"{date.strftime('%Y年%m月%d日')}({weekday_map[date.weekday()]})"


# 集計ページ（本命が堅い／拮抗／妙味／全レース早見表）の一覧。
# ナビゲーションの並び順・文言はここ1か所で管理する。
AGG_GROUPS = [
    ("レースをさがす", [
        ("picks.html", "今日の推奨一覧・成績"),
        ("drops.html", "オッズ急落"),
        ("close_race.html", "拮抗レース"),
    ]),
    ("選手・開催場・成績", [
        ("results.html", "予想成績"),
        ("venues.html", "全競輪場データ"),
        ("print.html", "印刷用"),
    ]),
]
AGG_PAGES = [item for _, items in AGG_GROUPS for item in items]


def _agg_nav_html(current=None):
    """集計ページ上部の「タブ」ストリップ（横スクロール、現在のページは自動で見える位置へ）。"""
    tabs = "".join(
        f'<a class="tab-link{" current" if href == current else ""}" href="{href}">{label}</a>'
        for href, label in AGG_PAGES)
    return f'<nav class="tab-strip" aria-label="ページ切替">{tabs}</nav>'


def _tab_grid_html():
    """トップページ用：グループ見出しつきの大きなタブボタン（全ページが一目で見える）。"""
    out = []
    for title, items in AGG_GROUPS:
        links = "".join(f'<a class="tab-link" href="{href}">{label}</a>' for href, label in items)
        out.append(f'<div class="tab-group-title">{title}</div><nav class="tab-grid">{links}</nav>')
    return "".join(out)


_TABNAV_STYLE = """
  .tab-link{ display:flex; align-items:center; justify-content:center; text-align:center; min-height:46px; padding:8px 12px;
             font-size:14px; font-weight:700; color:var(--ink); background:#fff; border:1px solid var(--border);
             border-bottom:4px solid var(--border); border-radius:10px 10px 4px 4px; white-space:nowrap;
             -webkit-tap-highlight-color:transparent; }
  .tab-link:active{ transform:translateY(1px); background:var(--paper2); }
  .tab-link.current{ background:var(--navy); color:#fff; border-color:var(--navy); border-bottom-color:var(--gold); }
  .tab-strip{ display:flex; gap:6px; overflow-x:auto; margin:0 0 14px; padding:2px 2px 6px; -webkit-overflow-scrolling:touch; scrollbar-width:none; }
  .tab-strip::-webkit-scrollbar{ display:none; }
  .tab-strip .tab-link{ flex:0 0 auto; }
  .tab-group-title{ font-size:12px; color:var(--ink-soft); font-weight:700; margin:12px 0 6px; }
  .tab-grid{ display:grid; grid-template-columns:repeat(auto-fit,minmax(138px,1fr)); gap:8px; margin-bottom:4px; }
"""


_AGG_SCRIPT = """
    function minutesUntilDeadline(deadlineStr, nowJstMinutes){
      if(!deadlineStr) return 1e9;
      const parts = deadlineStr.split(':');
      if(parts.length !== 2) return 1e9;
      const deadlineMinutes = parseInt(parts[0],10)*60 + parseInt(parts[1],10);
      const diff = deadlineMinutes - nowJstMinutes;
      if(diff < -5) return 1e9 + (-diff);
      return diff < 0 ? 0 : diff;
    }
    function getNowJstMinutes(){
      const parts = new Intl.DateTimeFormat('ja-JP', {
        timeZone: 'Asia/Tokyo', hour: '2-digit', minute: '2-digit', hour12: false
      }).formatToParts(new Date());
      const h = parseInt(parts.find(p=>p.type==='hour').value, 10);
      const m = parseInt(parts.find(p=>p.type==='minute').value, 10);
      return h*60 + m;
    }
    window.addEventListener('DOMContentLoaded', function(){
      const cur = document.querySelector('.tab-strip .tab-link.current');
      if(cur && cur.scrollIntoView){ cur.scrollIntoView({inline:'center', block:'nearest'}); }
      const nowJstMinutes = getNowJstMinutes();
      document.querySelectorAll('[data-deadline]').forEach(function(el){
        const mins = minutesUntilDeadline(el.getAttribute('data-deadline'), nowJstMinutes);
        if(mins <= 5){ el.classList.add('soon'); }
        if(mins >= 1e9){ el.classList.add('ended'); }
      });
    });
"""

_AGG_STYLE = _TABNAV_STYLE + """
  main{ max-width:720px; margin:0 auto; padding:16px 10px 60px; }
  .hp-lead{ font-size:12.5px; color:var(--ink-soft); margin:0 0 14px; }
  .hp-list{ display:flex; flex-direction:column; gap:8px; }
  .hp-card{ display:block; background:#fff; border:1px solid var(--border); border-radius:8px;
             padding:10px 12px; text-decoration:none; color:inherit; }
  .hp-card.soon{ background:linear-gradient(135deg,#fff4de,#fbe9c9); border-color:var(--gold); }
  .hp-card.ended{ opacity:.45; }
  .hp-card-head{ display:flex; justify-content:space-between; align-items:baseline; margin-bottom:6px; }
  .hp-venue{ font-weight:700; font-size:13px; color:var(--ink); }
  .hp-deadline{ font-size:12px; font-weight:700; color:#8a5a12; }
  .hp-card-body{ display:flex; align-items:center; gap:8px; flex-wrap:wrap; }
  .hp-name{ font-size:13px; color:var(--ink); flex:1; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
  .hp-line{ font-size:11px; }
  .hp-pct{ font-size:15px; font-weight:800; color:var(--brick); }
  .hp-sub{ font-size:11.5px; color:var(--ink-soft); margin-top:5px; }
  .hp-contender{ display:inline-flex; align-items:center; gap:4px; font-size:13px; font-weight:700; color:var(--brick); margin-right:8px; }
  .hp-sub-inline{ font-size:11px; font-weight:400; color:var(--ink-soft); margin-left:2px; }
  .dim{ color:var(--ink-soft); }
"""


def _render_race_list_page(*, title, heading, tagline, lead, entries, empty_msg, current, date_str):
    """
    全競輪場横断の「条件に合うレースだけ」一覧ページの共通レンダラ。
    entries: [{"venue","venue_name","race_no","deadline","body_html"}]。
    締切が近い順（締切不明・既に終了したものは後方）に並べて表示する。
    各カードは各場ページの該当レースタブ（?r=N）に直接リンクする。
    """
    from zoneinfo import ZoneInfo as _ZoneInfo
    now_jst = datetime.datetime.now(_ZoneInfo("Asia/Tokyo"))
    entries = sorted(entries, key=lambda e: _minutes_until_deadline(e["deadline"], now_jst))

    cards_html = ""
    for e in entries:
        deadline_html = f'<span class="hp-deadline">{e["deadline"]}</span>' if e["deadline"] else ""
        cards_html += f"""
        <a class="hp-card" href="{e['venue']}/index.html?r={e['race_no']}" data-deadline="{e['deadline'] or ''}">
          <div class="hp-card-head">
            <span class="hp-venue">{e['venue_name']} {e['race_no']}R</span>
            {deadline_html}
          </div>
          {e['body_html']}
        </a>"""

    return f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{title} | 競輪AI予想</title>
<style>
{COMMON_STYLE}{_AGG_STYLE}
</style>
</head>
<body>
<header>
  <div class="top-row">
    <h1>&larr; <a href="index.html">{heading}</a></h1>
    <span class="date">{date_str}</span>
  </div>
  <p class="tagline">{tagline}</p>
  {gate_stripe_html()}
</header>
<main>
  {_agg_nav_html(current)}
  <p class="hp-lead">{lead.format(n=len(entries))}</p>
  <div class="hp-list">
    {cards_html if entries else f"<p style='text-align:center;color:var(--ink-soft);'>{empty_msg}</p>"}
  </div>
</main>
<footer>このページはGitHub Actionsにより毎朝自動生成されています。予測はAIモデルによる参考情報であり、的中を保証するものではありません。</footer>
<script>{_AGG_SCRIPT}</script>
</body>
</html>"""


def _line_label_of(row):
    info = row.get("line_info")
    if not info:
        return "単騎"
    return "先頭" if info["position"] == 1 else f'{info["position"]}番手'


def _race_entry(rd, body_html):
    info = rd["race_info"]
    return {
        "venue": info["venue"],
        "venue_name": VENUE_NAMES.get(info["venue"], info["venue"]),
        "race_no": info["race_no"],
        "deadline": info.get("deadline"),
        "body_html": body_html,
    }


def render_high_prob_page(all_race_data, date=None):
    """
    本命の予測1着率が一定以上（model.py の DEFAULT_SETTINGS["th_high"]、既定55%）の
    レースだけを、全競輪場横断でまとめた一覧ページ。各レースの is_high_prob は
    predict_race() が既に th_high で判定済みの値をそのまま使う（閾値の定義を
    ここで重複して持たない。基準を変えたい場合は model.py 側の設定を変えれば
    自動的にこのページにも反映される）。
    """
    entries = []
    for rd in all_race_data:
        result = rd.get("prediction")
        if not result or not result.get("is_high_prob"):
            continue
        top = result["top"]
        bg, fg = car_color(top["car"])
        body = f"""
          <div class="hp-card-body">
            <span class="car" style="background:{bg};color:{fg};">{top['car']}</span>
            <span class="hp-name">{top['name']}</span>
            <span class="hp-line dim">{_line_label_of(top)}</span>
            <span class="hp-pct">{top['adjusted']:.1f}%</span>
          </div>"""
        entries.append(_race_entry(rd, body))
    return _render_race_list_page(
        title="本命1着率55%超レース一覧", heading="本命1着率55%超レース",
        tagline="予測1着率が55%を超えた、今日の本命が堅いレースだけを集めました。",
        lead="対象：{n}レース（予測1着率55%超。全競輪場・本日開催分）",
        entries=entries, empty_msg="本日は該当するレースがありませんでした。",
        current="high_prob.html", date_str=_fmt_date_jp(date))


def render_close_race_page(all_race_data, date=None):
    """
    拮抗しているレース（予測3着内率が60%以上の選手が1人もいない＝抜けた選手がいない混戦）を
    横断表示する。判定は predict_race() の is_close_race（settings["th_close_place"]、既定60%）を
    そのまま使い、ここでは閾値を持たない。カードには予測1着率の上位3車を、1着率と3着内率つきで
    並べ、誰と誰が競っているかが一目で分かるようにする。
    """
    entries = []
    for rd in all_race_data:
        result = rd.get("prediction")
        if not result or not result.get("is_close_race"):
            continue
        limit = result["settings"]["th_close_place"]
        picks_html = ""
        for r in result["rows"][:3]:
            bg, fg = car_color(r["car"])
            picks_html += (f'<span class="hp-contender"><span class="car" style="background:{bg};color:{fg};">'
                           f'{r["car"]}</span>{r["adjusted"]:.1f}%'
                           f'<span class="hp-sub-inline">3着内{r.get("place_rate", 0):.0f}%</span></span>')
        body = f"""
          <div class="hp-card-body">{picks_html}</div>
          <div class="hp-sub">3着内率の最高 {result['max_place_rate']:.1f}%（{limit}%以上の選手がいない）　1位と2位の差 {result['top_gap']:.1f}pt</div>"""
        entries.append(_race_entry(rd, body))
    return _render_race_list_page(
        title="拮抗しているレース", heading="拮抗しているレース",
        tagline="3着内率60%以上の選手がいない、抜けた本命のいない混戦レースです。",
        lead="対象：{n}レース（予測3着内率が60%以上の選手がいない。全競輪場・本日開催分）。各選手の数字は「予測1着率 / 3着内率」です。",
        entries=entries, empty_msg="本日は該当するレースがありませんでした。",
        current="close_race.html", date_str=_fmt_date_jp(date))


def render_hole_page(all_race_data=None, date=None):
    """
    【廃止済みページ】穴目候補の一覧ページは廃止した。古い run_daily.py（このページを
    書き出す版）と組み合わさっても import エラーで日次処理全体が止まらないよう、
    廃止の案内だけを返す関数を残している。
    """
    return f"""<!DOCTYPE html>
<html lang="ja"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>このページは終了しました | 競輪AI予想</title><style>{COMMON_STYLE}</style></head>
<body><header><div class="top-row"><h1>&larr; <a href="index.html">競輪AI予想</a></h1></div></header>
<main style="max-width:600px;margin:0 auto;padding:30px 14px;text-align:center;color:var(--ink-soft);">
このページは終了しました。<br><a href="index.html" style="text-decoration:underline;">トップページへ</a></main></body></html>"""


def render_value_page(all_race_data, date=None):
    """
    オッズ妙味アラート（odds_alerts.py：本命の確信度が高いのに、投票の伸びが同時間帯の他レース
    より鈍いレース）に該当するレースを横断表示する。車券ごとのオッズは取得できていないため、
    あくまで「投票状況」ベースの簡易な指標であることをリード文で明記する。
    """
    entries = []
    for rd in all_race_data:
        info = rd["race_info"]
        result = rd.get("prediction")
        if not result or not info.get("odds_value_alert"):
            continue
        top = result["top"]
        bg, fg = car_color(top["car"])
        trend = info.get("odds_trend")
        if trend and trend.get("snapshot_count", 0) >= 2:
            vote_html = f'投票状況: {trend["latest"]:,}票（初回計測比 {trend["growth_pct"]:+.0f}%）'
        else:
            vote_html = "投票状況: 計測中（まだ伸びを判定できる回数に達していません）"
        body = f"""
          <div class="hp-card-body">
            <span class="car" style="background:{bg};color:{fg};">{top['car']}</span>
            <span class="hp-name">{top['name']}</span>
            <span class="hp-line dim">{_line_label_of(top)}</span>
            <span class="hp-pct">{top['adjusted']:.1f}%</span>
          </div>
          <div class="hp-sub">{vote_html}</div>"""
        entries.append(_race_entry(rd, body))
    return _render_race_list_page(
        title="投票が鈍い本命レース（妙味候補）", heading="投票が鈍い本命レース",
        tagline="モデルが本命を強く推すのに、まだ投票が集まっていないレースです。",
        lead=("対象：{n}レース（予測1着率55%以上かつ、発売票数の伸びが同時間帯の他レースより鈍い）。"
              "車券ごとのオッズは取得できていないため、レース全体の投票状況から見た簡易な目安です。"),
        entries=entries, empty_msg="本日は該当するレースがありません（投票の計測回数が足りない場合も含みます）。",
        current="value.html", date_str=_fmt_date_jp(date))


_OVERVIEW_SCRIPT = """
    window.addEventListener('DOMContentLoaded', function(){
      const table = document.getElementById('__TID__');
      if(!table) return;
      const tbody = table.tBodies[0];
      const ths = table.tHead.rows[0].cells;
      let sortCol = __COL__, sortDir = __DIR__;
      function cellVal(tr, i){
        const v = tr.cells[i].getAttribute('data-sort');
        return v === null ? tr.cells[i].textContent : v;
      }
      function applySort(){
        const rows = Array.from(tbody.rows);
        rows.sort(function(a, b){
          const x = cellVal(a, sortCol), y = cellVal(b, sortCol);
          // 「10:05」のような文字列を parseFloat で10と誤読しないよう、完全な数値表記のときだけ数値比較する
          const isNum = function(v){ return /^-?\\d+(\\.\\d+)?$/.test(String(v).trim()); };
          const cmp = (isNum(x) && isNum(y)) ? (parseFloat(x) - parseFloat(y)) : String(x).localeCompare(String(y), 'ja');
          return cmp * sortDir;
        });
        rows.forEach(function(r){ tbody.appendChild(r); });
        Array.from(ths).forEach(function(th, i){
          th.classList.toggle('sorted-asc', i === sortCol && sortDir === 1);
          th.classList.toggle('sorted-desc', i === sortCol && sortDir === -1);
        });
      }
      Array.from(ths).forEach(function(th, i){
        if(!th.hasAttribute('data-sortable')) return;
        th.style.cursor = 'pointer';
        th.addEventListener('click', function(){
          if(sortCol === i){ sortDir = -sortDir; } else { sortCol = i; sortDir = th.getAttribute('data-default-dir') === 'desc' ? -1 : 1; }
          applySort();
        });
      });
      function refilter(){
        const active = Array.from(document.querySelectorAll('.ov-filter.on')).map(function(b){ return b.getAttribute('data-flag'); });
        const q = (window.__ovSearch || '').toLowerCase();
        Array.from(tbody.rows).forEach(function(tr){
          const flags = (tr.getAttribute('data-flags') || '').split(' ');
          const okFlag = active.every(function(f){ return flags.indexOf(f) >= 0; });
          const okName = !q || (tr.getAttribute('data-name') || '').toLowerCase().indexOf(q) >= 0;
          tr.style.display = (okFlag && okName) ? '' : 'none';
        });
      }
      window.__ovRefilter = refilter;
      document.querySelectorAll('.ov-filter').forEach(function(btn){
        btn.addEventListener('click', function(){ btn.classList.toggle('on'); refilter(); });
      });
      applySort();
    });
"""


def render_overview_page(all_race_data, date=None):
    """
    本日の全レースを1つの表に並べた早見表。本命・予測1着率・1位2位の差・予測決まり手・
    各種フラグ（本命堅い／拮抗／妙味）を列にして、列見出しクリックで並べ替え、
    フラグボタンで絞り込みができる。「どのレースを見るか」を決めるための入口ページ。
    """
    rows_html = ""
    count = 0
    for rd in all_race_data:
        result = rd.get("prediction")
        if not result:
            continue
        count += 1
        info = rd["race_info"]
        top = result["top"]
        second = result["rows"][1] if len(result["rows"]) > 1 else None
        bg, fg = car_color(top["car"])
        flags = []
        badges = []
        if result.get("is_high_prob"):
            flags.append("high"); badges.append('<span class="ov-badge ov-high">堅</span>')
        if result.get("is_close_race"):
            flags.append("close"); badges.append('<span class="ov-badge ov-close">拮抗</span>')
        if info.get("odds_value_alert"):
            flags.append("value"); badges.append('<span class="ov-badge ov-value">妙味</span>')
        deadline = info.get("deadline") or ""
        gap = result.get("top_gap")
        second_pct = f"{second['adjusted']:.1f}%" if second else "—"
        gap_html = f"{gap:.1f}" if gap is not None else "—"
        venue_name = VENUE_NAMES.get(info["venue"], info["venue"])
        rows_html += f"""
        <tr data-flags="{' '.join(flags)}" data-deadline="{deadline}">
          <td data-sort="{venue_name}{info['race_no']:02d}"><a href="{info['venue']}/index.html?r={info['race_no']}">{venue_name} {info['race_no']}R</a></td>
          <td data-sort="{deadline or '99:99'}">{deadline or '—'}</td>
          <td data-sort="{top['car']}"><span class="car" style="background:{bg};color:{fg};">{top['car']}</span> {top['name']}</td>
          <td data-sort="{top['adjusted']:.2f}"><b>{top['adjusted']:.1f}%</b></td>
          <td data-sort="{second['adjusted'] if second else 0:.2f}">{second_pct}</td>
          <td data-sort="{gap if gap is not None else 999:.2f}">{gap_html}</td>
          <td data-sort="{KIMARITE_LABELS.get(top['dominant_type'], '-')}">{KIMARITE_LABELS.get(top['dominant_type'], '-')}</td>
          <td data-sort="{len(flags)}">{''.join(badges) or '<span class="dim">—</span>'}</td>
        </tr>"""

    style = """
  main.wide{ max-width:980px; }
  .ov-filters{ display:flex; flex-wrap:wrap; gap:6px; margin:0 0 10px; align-items:center; }
  .ov-filters .lbl{ font-size:12px; color:var(--ink-soft); }
  .ov-filter{ font-size:12px; padding:4px 10px; border:1px solid var(--border); border-radius:999px; background:#fff; color:var(--ink-soft); cursor:pointer; font-family:inherit; }
  .ov-filter.on{ background:var(--gold); border-color:var(--gold); color:#fff; font-weight:700; }
  .ov-scroll{ overflow-x:auto; }
  table.ov{ width:100%; border-collapse:collapse; font-size:13px; background:#fff; }
  table.ov th, table.ov td{ border:1px solid var(--border); padding:6px 8px; text-align:center; white-space:nowrap; }
  table.ov th{ background:var(--paper2); position:sticky; top:0; }
  table.ov th[data-sortable]:after{ content:" \\2195"; color:#b9b3a3; font-size:10px; }
  table.ov th.sorted-asc:after{ content:" \\25B2"; color:var(--brick); }
  table.ov th.sorted-desc:after{ content:" \\25BC"; color:var(--brick); }
  table.ov td:first-child, table.ov td:nth-child(3){ text-align:left; }
  table.ov td a{ color:var(--navy); text-decoration:underline; }
  table.ov tr.soon{ background:#fff4de; }
  table.ov tr.ended{ opacity:.45; }
  .ov-badge{ display:inline-block; font-size:10.5px; font-weight:700; border-radius:4px; padding:1px 6px; margin:0 2px; color:#fff; }
  .ov-high{ background:var(--brick); } .ov-close{ background:var(--slate); }
  .ov-value{ background:#8a5a12; }
"""
    return f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>全レース早見表 | 競輪AI予想</title>
<style>
{COMMON_STYLE}{_AGG_STYLE}{style}
</style>
</head>
<body>
<header>
  <div class="top-row">
    <h1>&larr; <a href="index.html">全レース早見表</a></h1>
    <span class="date">{_fmt_date_jp(date)}</span>
  </div>
  <p class="tagline">今日の全レースを1枚で。見出しをタップで並べ替え、ボタンで絞り込み。</p>
  {gate_stripe_html()}
</header>
<main class="wide">
  {_agg_nav_html("overview.html")}
  <p class="hp-lead">対象：{count}レース（全競輪場・本日開催分）。「差」は予測1着率の1位と2位の差（pt）。</p>
  <div class="ov-filters"><span class="lbl">絞り込み:</span>
    <button type="button" class="ov-filter" data-flag="high">堅</button>
    <button type="button" class="ov-filter" data-flag="close">拮抗</button>
    <button type="button" class="ov-filter" data-flag="value">妙味</button>
  </div>
  <div class="ov-scroll">
    <table class="ov" id="ovTable">
      <thead><tr>
        <th data-sortable>レース</th><th data-sortable>締切</th><th data-sortable>本命</th>
        <th data-sortable data-default-dir="desc">本命1着率</th><th data-sortable data-default-dir="desc">2位</th>
        <th data-sortable>差</th><th data-sortable>予測決まり手</th><th data-sortable data-default-dir="desc">注目</th>
      </tr></thead>
      <tbody>{rows_html}</tbody>
    </table>
  </div>
  {"" if count else "<p style='text-align:center;color:var(--ink-soft);'>本日は取得できたレースがありませんでした。</p>"}
</main>
<footer>このページはGitHub Actionsにより毎朝自動生成されています。予測はAIモデルによる参考情報であり、的中を保証するものではありません。</footer>
<script>{_AGG_SCRIPT}{_sortable_table_script("ovTable", 1, 1)}</script>
</body>
</html>"""


COURSE_STRONG_MIN_RACES = 5     # 「当地巧者」と呼ぶのに必要な当地での最低出走数
COURSE_STRONG_TOP3_RATE = 0.6   # 同、当地での3着内率の下限


def _sortable_table_script(table_id, init_col, init_dir):
    """列見出しクリックで並べ替え、.ov-filter ボタンで data-flags 絞り込みができる共通スクリプト。"""
    return (_OVERVIEW_SCRIPT
            .replace("__TID__", table_id)
            .replace("__COL__", str(init_col))
            .replace("__DIR__", str(init_dir)))


_TABLE_STYLE = """
  main.wide{ max-width:980px; }
  .ov-filters{ display:flex; flex-wrap:wrap; gap:6px; margin:0 0 10px; align-items:center; }
  .ov-filters .lbl{ font-size:12px; color:var(--ink-soft); }
  .ov-filter{ font-size:12px; padding:4px 10px; border:1px solid var(--border); border-radius:999px; background:#fff; color:var(--ink-soft); cursor:pointer; font-family:inherit; }
  .ov-filter.on{ background:var(--gold); border-color:var(--gold); color:#fff; font-weight:700; }
  .ov-search{ font-size:13px; padding:5px 10px; border:1px solid var(--border); border-radius:6px; font-family:inherit; width:150px; }
  .ov-scroll{ overflow-x:auto; }
  table.ov{ width:100%; border-collapse:collapse; font-size:13px; background:#fff; }
  table.ov th, table.ov td{ border:1px solid var(--border); padding:6px 8px; text-align:center; white-space:nowrap; }
  table.ov th{ background:var(--paper2); position:sticky; top:0; }
  table.ov th[data-sortable]:after{ content:" \\2195"; color:#b9b3a3; font-size:10px; }
  table.ov th.sorted-asc:after{ content:" \\25B2"; color:var(--brick); }
  table.ov th.sorted-desc:after{ content:" \\25BC"; color:var(--brick); }
  table.ov td.l{ text-align:left; }
  table.ov td a{ color:var(--navy); text-decoration:underline; }
  table.ov tr.soon{ background:#fff4de; }
  table.ov tr.ended{ opacity:.45; }
  .ov-badge{ display:inline-block; font-size:10.5px; font-weight:700; border-radius:4px; padding:1px 6px; margin:0 2px; color:#fff; }
  .ov-high{ background:var(--brick); } .ov-close{ background:var(--slate); }
  .ov-value{ background:#8a5a12; }
  .ov-up{ background:var(--pine); } .ov-down{ background:var(--brick); } .ov-home{ background:#8a5a12; }
"""


def _page_shell(*, title, heading, tagline, date_str, body, current, script="", extra_style="", wide=True):
    return f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{title} | 競輪AI予想</title>
<style>
{COMMON_STYLE}{_AGG_STYLE}{_TABLE_STYLE}{extra_style}
</style>
</head>
<body>
<header>
  <div class="top-row">
    <h1>&larr; <a href="index.html">{heading}</a></h1>
    <span class="date">{date_str}</span>
  </div>
  <p class="tagline">{tagline}</p>
  {gate_stripe_html()}
</header>
<main{' class="wide"' if wide else ''}>
  {_agg_nav_html(current)}
  {body}
</main>
<footer>このページはGitHub Actionsにより自動生成されています。予測はAIモデルによる参考情報であり、的中を保証するものではありません。</footer>
<script>{_AGG_SCRIPT}{script}</script>
</body>
</html>"""


def render_players_page(all_race_data, date=None):
    """
    本日の出走選手を1人1行で並べた選手一覧。レース横断で「今日調子の上がっている選手」
    「当地(そのバンク)で強い選手」「名前での検索」ができる、選手目線の入口ページ。
    """
    rows_html = ""
    count = 0
    for rd in all_race_data:
        result = rd.get("prediction")
        if not result:
            continue
        info = rd["race_info"]
        venue_name = VENUE_NAMES.get(info["venue"], info["venue"])
        deadline = info.get("deadline") or ""
        for rank_in_race, r in enumerate(result["rows"], start=1):
            count += 1
            bg, fg = car_color(r["car"])
            flags, badges = [], []
            ft = r.get("form_trend")
            if ft and ft.get("trend") == "up":
                flags.append("up"); badges.append('<span class="ov-badge ov-up">調子↑</span>')
            elif ft and ft.get("trend") == "down":
                flags.append("down"); badges.append('<span class="ov-badge ov-down">調子↓</span>')
            cr = r.get("course_record")
            cr_txt = "—"
            cr_sort = -1
            if cr:
                cr_txt = f'{cr["races"]}走{cr["wins"]}勝{cr["top3"]}連対'
                cr_sort = cr["top3"] / cr["races"] if cr["races"] else -1
                if cr["races"] >= COURSE_STRONG_MIN_RACES and cr_sort >= COURSE_STRONG_TOP3_RATE:
                    flags.append("home"); badges.append('<span class="ov-badge ov-home">当地巧者</span>')
            rows_html += f"""
        <tr data-flags="{' '.join(flags)}" data-name="{r['name']}" data-deadline="{deadline}">
          <td class="l" data-sort="{r['name']}"><span class="car" style="background:{bg};color:{fg};">{r['car']}</span> {r['name']}</td>
          <td class="l" data-sort="{venue_name}{info['race_no']:02d}"><a href="{info['venue']}/index.html?r={info['race_no']}">{venue_name} {info['race_no']}R</a></td>
          <td data-sort="{deadline or '99:99'}">{deadline or '—'}</td>
          <td data-sort="{r['adjusted']:.2f}"><b>{r['adjusted']:.1f}%</b></td>
          <td data-sort="{rank_in_race}">{rank_in_race}位</td>
          <td>{r['rank']}</td>
          <td>{KIMARITE_LABELS.get(r['dominant_type'], '-')}</td>
          <td data-sort="{cr_sort:.3f}">{cr_txt}</td>
          <td data-sort="{len(flags)}">{''.join(badges) or '<span class="dim">—</span>'}</td>
        </tr>"""

    body = f"""
  <p class="hp-lead">対象：{count}人（全競輪場・本日開催分）。見出しタップで並べ替え。当地巧者＝当地で{COURSE_STRONG_MIN_RACES}走以上かつ3着内率{int(COURSE_STRONG_TOP3_RATE*100)}%以上。</p>
  <div class="ov-filters"><span class="lbl">絞り込み:</span>
    <button type="button" class="ov-filter" data-flag="up">調子↑</button>
    <button type="button" class="ov-filter" data-flag="down">調子↓</button>
    <button type="button" class="ov-filter" data-flag="home">当地巧者</button>
    <input type="search" id="ovSearch" class="ov-search" placeholder="選手名で検索">
  </div>
  <div class="ov-scroll">
    <table class="ov" id="plTable">
      <thead><tr>
        <th data-sortable>選手</th><th data-sortable>レース</th><th data-sortable>締切</th>
        <th data-sortable data-default-dir="desc">予測1着率</th><th data-sortable>レース内順位</th>
        <th>級班</th><th>予測決まり手</th><th data-sortable data-default-dir="desc">当地成績</th>
        <th data-sortable data-default-dir="desc">注目</th>
      </tr></thead>
      <tbody>{rows_html}</tbody>
    </table>
  </div>
  {"" if count else "<p style='text-align:center;color:var(--ink-soft);'>本日は取得できたレースがありませんでした。</p>"}"""
    search_js = """
    window.addEventListener('DOMContentLoaded', function(){
      const box = document.getElementById('ovSearch');
      if(!box) return;
      box.addEventListener('input', function(){
        window.__ovSearch = box.value.trim();
        if(window.__ovRefilter) window.__ovRefilter();
      });
    });
"""
    return _page_shell(
        title="本日の出走選手一覧", heading="本日の出走選手", date_str=_fmt_date_jp(date),
        tagline="今日走る全選手を1枚で。調子・当地成績・予測1着率でさがせます。",
        body=body, current="players.html",
        script=_sortable_table_script("plTable", 3, -1) + search_js)


def render_venues_today_page(all_race_data, date=None):
    """
    本日の開催場ごとのサマリ。レース数、本命の予測1着率の平均、堅い／拮抗のレース数、
    予測決まり手の構成（全レース平均）、バンク周長を1行にまとめ、「今日どの場が堅いか／荒れそうか」
    を比べられるようにする。
    """
    by_venue = {}
    for rd in all_race_data:
        if rd.get("prediction"):
            by_venue.setdefault(rd["race_info"]["venue"], []).append(rd)

    rows_html = ""
    for venue, rds in by_venue.items():
        n = len(rds)
        avg_top = sum(r["prediction"]["top"]["adjusted"] for r in rds) / n
        n_high = sum(1 for r in rds if r["prediction"].get("is_high_prob"))
        n_close = sum(1 for r in rds if r["prediction"].get("is_close_race"))
        gaps = [r["prediction"]["top_gap"] for r in rds if r["prediction"].get("top_gap") is not None]
        avg_gap = sum(gaps) / len(gaps) if gaps else 0.0
        kim = {t: sum(r["prediction"]["kimarite_ratio"].get(t, 0) for r in rds) / n for t in KIMARITE}
        d = VENUE_BANK_DATA.get(venue, {})
        bclass = bank_class(d.get("circumference")) or "—"
        name = VENUE_NAMES.get(venue, venue)
        kim_cells = "".join(f'<td data-sort="{kim[t]:.1f}">{kim[t]:.0f}%</td>' for t in KIMARITE)
        rows_html += f"""
        <tr>
          <td class="l" data-sort="{name}"><a href="{venue}/index.html">{name}</a></td>
          <td data-sort="{n}">{n}</td>
          <td data-sort="{avg_top:.2f}"><b>{avg_top:.1f}%</b></td>
          <td data-sort="{avg_gap:.2f}">{avg_gap:.1f}</td>
          <td data-sort="{n_high}">{n_high}</td>
          <td data-sort="{n_close}">{n_close}</td>
          {kim_cells}
          <td data-sort="{bclass}">{bclass}</td>
        </tr>"""

    kim_heads = "".join(f'<th data-sortable data-default-dir="desc">{KIMARITE_LABELS[t]}</th>' for t in KIMARITE)
    body = f"""
  <p class="hp-lead">対象：{len(by_venue)}場（本日開催分）。「本命平均」は各レースの本命の予測1着率の平均、「差」は1位と2位の差の平均です。
  数字が大きいほど本命が堅く、小さいほど混戦気味の開催場です。決まり手は各レースの予測構成の平均です。</p>
  <div class="ov-scroll">
    <table class="ov" id="vtTable">
      <thead><tr>
        <th data-sortable>競輪場</th><th data-sortable data-default-dir="desc">レース数</th>
        <th data-sortable data-default-dir="desc">本命平均</th><th data-sortable data-default-dir="desc">差(平均)</th>
        <th data-sortable data-default-dir="desc">堅</th><th data-sortable data-default-dir="desc">拮抗</th>
        {kim_heads}<th data-sortable>バンク</th>
      </tr></thead>
      <tbody>{rows_html}</tbody>
    </table>
  </div>
  {"" if by_venue else "<p style='text-align:center;color:var(--ink-soft);'>本日は取得できたレースがありませんでした。</p>"}"""
    return _page_shell(
        title="開催場別サマリ", heading="開催場別サマリ", date_str=_fmt_date_jp(date),
        tagline="今日どの開催場が堅いか、荒れそうかを横並びで比較。",
        body=body, current="venues_today.html", script=_sortable_table_script("vtTable", 2, -1))


def render_results_page(log, date=None, model_params=None, eval_report=None):
    """
    予想成績ページ。prediction_log に溜めた「予想」と「確定結果」から、
    本命が実際に何%勝ったか／予測1着率は実際と合っているか（キャリブレーション）／
    堅い・拮抗の区分ごとの成績／日別の成績／直近の答え合わせ を表示する。
    サンプルが少ないうちは数字がブレるため、件数を必ず併記する。
    """
    from prediction_log import compute_prediction_stats
    stats = compute_prediction_stats(log or {})
    ov = stats["overall"]

    # モデルの毎日の自動補正の状況（calibration.py）
    mp = model_params or {}
    n_cal = mp.get("n", 0)
    min_cal = mp.get("min_races", 120)
    if mp.get("active"):
        cal_line = (f'<b>適用中</b>：1着率の絞り込み {mp.get("default", 0):.2f} → <b>{mp["sharpness_first"]:.2f}</b>'
                    f'（補正に使った{n_cal}レース／1レースあたり対数尤度 {mp.get("ll_per_race_default", 0):.3f} → {mp.get("ll_per_race_new", 0):.3f}、大きいほど良い）')
    elif n_cal >= min_cal:
        cal_line = (f'<b>適用なし（基準値{mp.get("default", 0):.2f}のまま）</b>：{n_cal}レースで探した結果、改善が偶然の範囲'
                    f'（尤度比 {mp.get("lr", 0):.1f} ＜ 3.84）だったため')
    else:
        cal_line = f'<b>学習中</b>：補正に使えるレースが{n_cal}件（{min_cal}件以上で適用開始。それまでは基準値のまま）'
    grp_lines = ""
    for g, label in (("7", "7車立て(A級など)"), ("9", "9車立て(S級・重賞など)")):
        gp = (mp.get("groups") or {}).get(g)
        if not gp:
            continue
        if gp.get("active"):
            grp_lines += (f'<br>2着・3着の確率（{label}）：<b>適用中</b>　絞り込み {gp.get("default_sharp23", 0):.2f} → <b>{gp["sharp23_mult"] * 1.3:.2f}</b>、'
                          f'ライン追走 {gp.get("default_line_follow_bonus", 45):.0f} → <b>{gp["line_follow_bonus"]:.0f}</b>'
                          f'（{gp["n"]}レース／1レースあたり対数尤度 {gp.get("ll_per_race_default", 0):.3f} → {gp.get("ll_per_race_new", 0):.3f}、大きいほど良い）')
        elif gp.get("n", 0) >= gp.get("min_races", 100):
            grp_lines += (f'<br>2着・3着の確率（{label}）：<b>適用なし（基準値のまま）</b>　{gp["n"]}レースで探した結果、'
                          f'改善が偶然の範囲（尤度比 {gp.get("lr", 0):.1f} ＜ 5.99）')
        else:
            grp_lines += f'<br>2着・3着の確率（{label}）：<b>学習中</b>　補正に使えるレース {gp.get("n", 0)}件（{gp.get("min_races", 100)}件以上で適用開始）'
    grp_lines += ('<br>勝利の方程式バフ：<b>廃止</b>　検証で、決まり手補正を入れたあとは方程式の上乗せに効果が見つからなかったため、'
                  '1着率には掛けていません（方程式は参考の指標として表示のみ）。')
    names = {"s1": "1着の決まり手補正", "s2": "2着の同ライン補正", "s3": "3着の同ライン補正"}
    for g, label in (("7", "7車以下"), ("9", "8車以上")):
        st = (mp.get("stage_cal") or {}).get(g) or {}
        for k in ("s1", "s2", "s3"):
            info = st.get(k)
            if not info:
                continue
            if info.get("active"):
                coef = "、".join(f"{kk}={vv:+.2f}" if kk not in ("a", "slope") else f"{ {'a': '傾き', 'slope': '傾き'}[kk]}={vv:.2f}"
                                 for kk, vv in info["coef"].items())
                grp_lines += (f'<br>{names[k]}（{label}）：<b>適用中</b>　{coef}'
                              f'（{info["n"]}レース／日抜き検証で1レースあたり対数損失 {info.get("loo_gain_per_race", 0):+.3f} 改善'
                              f'・{info.get("loo_days_better", 0)}/{info.get("loo_days", 0)}日で改善）')
            elif info.get("n", 0) < info.get("min_races", 200) or info.get("venues", 0) < info.get("min_venues", 6):
                grp_lines += (f'<br>{names[k]}（{label}）：<b>学習中</b>　使えるレース {info.get("n", 0)}件・開催場 {info.get("venues", 0)}か所'
                              f'（{info.get("min_races", 200)}件以上・開催場{info.get("min_venues", 6)}か所以上で適用開始）')
            else:
                grp_lines += (f'<br>{names[k]}（{label}）：<b>見送り</b>　{info.get("n", 0)}レースで探したが、'
                              f'偶然の範囲または日ごとに安定せず（尤度比 {info.get("lr", 0):.1f}）')
    model_html = (f'<div class="hp-lead" style="margin-top:8px;">モデルの自動補正（毎日1回）：{cal_line}{grp_lines}'
                  f'<br><span class="dim">更新日 {mp.get("updated", "—")}。各選手の予測を記録したレースの答え合わせから、1着率の絞り込みと、2着・3着の確率（絞り込み・ライン追走の強さ）に加え、1着の決まり手補正と2着・3着の同ライン補正を見直します。偶然では説明しにくいと確認できた補正だけを適用します。</span></div>')

    def pct(v):
        return f"{v:.1f}%"

    def tile(label, value, sub=""):
        return (f'<div class="rs-tile"><div class="rs-label">{label}</div><div class="rs-value">{value}</div>'
                f'<div class="rs-sub">{sub}</div></div>')

    if ov["n"]:
        tiles = "".join([
            tile("本命の1着率", pct(ov["top1"]), f"予測の平均 {pct(ov['pred_top'])}"),
            tile("本命の連対率(2着以内)", pct(ov["top2"])),
            tile("本命の3着内率", pct(ov["top3"])),
            tile("予想上位3車ボックス", pct(ov["box3"]), "3連複の的中率"),
            tile("3連単 予想1位の組合せ", pct(ov["tri1"]), f"上位5点なら {pct(ov['tri5'])}"),
        ])
        low_note = ("<p class='hp-lead'>※ 件数が少ないうちは数字が大きくブレます（目安：100レース以上で傾向が見えてきます）。</p>"
                    if ov["n"] < 100 else "")
        summary = f'<p class="hp-lead">集計対象：結果が確定した{ov["n"]}レース（結果待ち{stats["pending_count"]}件）。</p>{low_note}<div class="rs-tiles">{tiles}</div>{model_html}'
    else:
        summary = (f'<p class="hp-lead">まだ結果が確定したレースがありません（記録中：{stats["tracked_count"]}レース、'
                   f'結果待ち{stats["pending_count"]}件）。予想は毎時の自動実行のたびに記録され、締切後に結果と照合されます。</p>{model_html}')

    def seg_row(label, s):
        if not s["n"]:
            return f'<tr><td class="l">{label}</td><td>0</td><td colspan="5" class="dim">—</td></tr>'
        return (f'<tr><td class="l">{label}</td><td>{s["n"]}</td><td>{pct(s["pred_top"])}</td>'
                f'<td><b>{pct(s["top1"])}</b></td><td>{pct(s["top3"])}</td><td>{pct(s["box3"])}</td><td>{pct(s["tri5"])}</td></tr>')

    fa = stats.get("formula") or {"n": 0}
    if fa["n"]:
        def frow(label, t):
            if not t["n"]:
                return f'<tr><td class="l">{label}</td><td>0</td><td colspan="8" class="dim">—</td></tr>'
            r = lambda k: f'{t[k] / t["n"] * 100:.1f}%'
            return (f'<tr><td class="l">{label}</td><td>{t["n"]}</td>'
                    f'<td><b>{r("f1")}</b></td><td>{r("f2")}</td><td>{r("f3")}</td><td>{r("fbox")}</td>'
                    f'<td><b>{r("a1")}</b></td><td>{r("a2")}</td><td>{r("a3")}</td><td>{r("abox")}</td></tr>')
        sg = fa["seg"]
        formula_html = (f'<h2 class="section">勝利の方程式の成績（AIの本命と比較）</h2>'
            f'<p class="hp-lead">方程式を記録した{fa["n"]}レースでの比較です（方程式の1位とAIの本命が同じ車だったレース：{sg["same"]["n"]}件）。'
            f'M指数は自動推定の初期値で計算しています。BOXは上位3車の組が3着内の3車と一致した割合です。</p>'
            f'<div class="ov-scroll"><table class="ov"><thead><tr><th rowspan="2">区分</th><th rowspan="2">件数</th>'
            f'<th colspan="4">方程式の上位</th><th colspan="4">AIの上位</th></tr>'
            f'<tr><th>1位が1着</th><th>1位が2着内</th><th>1位が3着内</th><th>上位3車BOX</th>'
            f'<th>本命が1着</th><th>本命が2着内</th><th>本命が3着内</th><th>上位3車BOX</th></tr></thead><tbody>'
            + frow("全体", fa)
            + frow("1位が一致", sg["same"]) + frow("1位が不一致", sg["diff"])
            + frow("1位と2位の差10点以上", sg["gap_big"]) + frow("1位と2位の差10点未満", sg["gap_small"])
            + '</tbody></table></div>' + _formula_analysis_html(fa.get("analysis") or {}))
    else:
        formula_html = ('<h2 class="section">勝利の方程式の成績</h2>'
            '<p class="hp-lead">方程式の記録は今後の予想から始まります。結果が溜まるとAIの本命との比較がここに出ます。</p>')
    seg = stats["segments"]
    seg_html = f"""
  <h2 class="section">区分ごとの成績</h2>
  <div class="ov-scroll"><table class="ov"><thead><tr>
    <th>区分</th><th>件数</th><th>本命予測の平均</th><th>本命1着率</th><th>本命3着内</th><th>3連複BOX</th><th>3連単上位5点</th>
  </tr></thead><tbody>
    {seg_row("本命が堅い", seg["high"])}{seg_row("拮抗", seg["close"])}{seg_row("その他", seg["other"])}
  </tbody></table></div>"""

    cal_rows = ""
    for c in stats["calibration"]:
        if not c["n"]:
            cal_rows += f'<tr><td class="l">{c["label"]}</td><td>0</td><td colspan="3" class="dim">—</td></tr>'
            continue
        diff = c["top1"] - c["pred_top"]
        cls = "delta-up" if diff >= 0 else "delta-down"
        cal_rows += (f'<tr><td class="l">{c["label"]}</td><td>{c["n"]}</td><td>{pct(c["pred_top"])}</td>'
                     f'<td><b>{pct(c["top1"])}</b></td><td><span class="{cls}">{diff:+.1f}pt</span></td></tr>')
    cal_html = f"""
  <h2 class="section">予測1着率は当たっているか（本命の予測1着率の帯ごと）</h2>
  <p class="hp-lead">「予測の平均」と「実際の1着率」が近いほど、数字を信用できます。件数が少ない帯は参考程度に。</p>
  <div class="ov-scroll"><table class="ov"><thead><tr>
    <th>本命の予測1着率</th><th>件数</th><th>予測の平均</th><th>実際の1着率</th><th>差</th>
  </tr></thead><tbody>{cal_rows}</tbody></table></div>"""

    day_rows = "".join(
        f'<tr><td class="l">{d["date"]}</td><td>{d["n"]}</td><td><b>{pct(d["top1"])}</b></td><td>{pct(d["top3"])}</td><td>{pct(d["box3"])}</td></tr>'
        for d in stats["by_day"][:14])
    day_html = f"""
  <h2 class="section">日別の成績（直近14日）</h2>
  <div class="ov-scroll"><table class="ov"><thead><tr>
    <th>日付</th><th>件数</th><th>本命1着率</th><th>本命3着内</th><th>3連複BOX</th>
  </tr></thead><tbody>{day_rows or '<tr><td colspan="5" class="dim">—</td></tr>'}</tbody></table></div>""" if stats["by_day"] else ""

    recent_rows = ""
    for e in stats["recent"][:30]:
        fin = e["result"]["finish_order"]
        top = e["order"][0]
        mark = "◎" if fin[0] == top else ("○" if top in fin[:3] else "×")
        mcls = "delta-up" if mark != "×" else "delta-down"
        venue_name = VENUE_NAMES.get(e["venue"], e["venue"])
        tri = e["trifecta"][0] if e["trifecta"] else None
        tri_txt = "-".join(map(str, tri)) if tri else "—"
        tri_hit = " 的中" if tri and tri == fin[:3] else ""
        recent_rows += (f'<tr><td class="l">{e["date"][5:]} {venue_name} {e["race_no"]}R</td>'
                        f'<td>{top}</td><td><span class="{mcls}"><b>{mark}</b></span></td>'
                        f'<td>{"-".join(map(str, fin[:3]))}</td><td>{tri_txt}{tri_hit}</td></tr>')
    recent_html = f"""
  <h2 class="section">直近の答え合わせ（新しい順・最大30件）</h2>
  <p class="hp-lead">◎＝本命が1着、○＝本命が3着以内、×＝圏外。</p>
  <div class="ov-scroll"><table class="ov"><thead><tr>
    <th>レース</th><th>本命</th><th>結果</th><th>確定(1-2-3着)</th><th>予想の3連単1位</th>
  </tr></thead><tbody>{recent_rows}</tbody></table></div>""" if recent_rows else ""

    style = """
  main.wide{ max-width:820px; }
  h2.section{ font-size:14px; color:var(--ink-soft); margin:22px 0 8px; }
  .rs-tiles{ display:grid; grid-template-columns:repeat(auto-fit,minmax(150px,1fr)); gap:8px; margin:0 0 6px; }
  .rs-tile{ background:#fff; border:1px solid var(--border); border-radius:8px; padding:10px 12px; }
  .rs-label{ font-size:11.5px; color:var(--ink-soft); }
  .rs-value{ font-size:22px; font-weight:800; color:var(--brick); margin-top:2px; font-variant-numeric:tabular-nums; }
  .rs-sub{ font-size:11px; color:var(--ink-soft); margin-top:2px; min-height:14px; }
  .delta-up{ color:var(--pine); } .delta-down{ color:var(--brick); }
  .kf-note{ font-size:12px; color:var(--ink-soft); line-height:1.7; margin:4px 0 8px; }
"""
    return _page_shell(
        title="予想成績", heading="予想成績", date_str=_fmt_date_jp(date),
        tagline="AIの予想は実際どれくらい当たったか。毎時自動で記録して答え合わせしています。",
        body=render_results_header(stats, eval_report) + summary + render_eval_section(eval_report) + seg_html + ("" if (eval_report and eval_report.get("n_races")) else cal_html) + day_html + render_recent_table(stats),
        current="results.html", extra_style=style)


def render_venue_bank_page(slug, date=None):
    date = date or datetime.date.today()
    weekday_map = {0: "月", 1: "火", 2: "水", 3: "木", 4: "金", 5: "土", 6: "日"}
    date_str = f"{date.strftime('%Y年%m月%d日')}({weekday_map[date.weekday()]})"
    name = VENUE_NAMES.get(slug, slug)
    d = VENUE_BANK_DATA.get(slug, {})

    if d.get("note"):
        body = f'<p class="dim" style="text-align:center;padding:30px 10px;">{d["note"]}</p>'
        return f"""<!DOCTYPE html>
<html lang="ja"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{name}競輪 データ | 競輪AI予想</title><style>{COMMON_STYLE}</style></head>
<body><header><div class="top-row"><h1>&larr; <a href="../venues.html">{name}競輪</a></h1></div></header>
<main style="max-width:700px;margin:0 auto;padding:16px 10px;">{body}</main></body></html>"""

    bclass = bank_class(d.get("circumference"))
    tendency = straight_tendency(d.get("literal_straight"))
    track_svg = svg_track_diagram(d.get("circumference"), d.get("literal_straight"), d.get("center_cant"))

    avg1 = kimarite_venue_average(slug) or {}
    kimarite_1st_table = ""
    if avg1:
        cells = "".join(f"<th>{KIMARITE_LABELS[t]}</th>" for t in KIMARITE)
        vals = "".join(f"<td>{avg1.get(t,0):.1f}%</td>" for t in KIMARITE)
        kimarite_1st_table = f"""
        <table class="main"><thead><tr>{cells}</tr></thead><tbody><tr>{vals}</tr></tbody></table>"""

    kimarite_2nd_table = ""
    if d.get("nige_2nd") is not None:
        kimarite_2nd_table = f"""
        <table class="main">
          <thead><tr><th>逃げ</th><th>差し</th><th>捲り</th><th>マーク</th></tr></thead>
          <tbody><tr>
            <td>{d.get('nige_2nd',0):.1f}%</td><td>{d.get('sashi_2nd',0):.1f}%</td>
            <td>{d.get('makuri_2nd',0):.1f}%</td><td>{d.get('mark_2nd',0):.1f}%</td>
          </tr></tbody>
        </table>"""

    bclass_badge = f'<span class="bclass-badge bclass-{bclass}">{bclass}バンク</span>' if bclass else ""
    tendency_note = f"<p class='dim' style='margin:4px 0 0;'>みなし直線の傾向：<b>{tendency}</b></p>" if tendency else ""

    def stat_row(label, value):
        return f'<div class="stat-row"><span class="stat-label">{label}</span><span class="stat-value">{value}</span></div>'

    stats_html = "".join([
        stat_row("周長", d.get("circumference") or "—"),
        stat_row("みなし直線", f"{d.get('literal_straight')}m" if d.get("literal_straight") is not None else "—"),
        stat_row("センター部路面傾斜（カント）", d.get("center_cant") or "—"),
        stat_row("直線部路面傾斜", d.get("straight_cant") or "—"),
        stat_row("ホーム幅員", f"{d.get('home_width')}m" if d.get("home_width") is not None else "—"),
        stat_row("バック幅員", f"{d.get('back_width')}m" if d.get("back_width") is not None else "—"),
        stat_row("センター幅員", f"{d.get('center_width')}m" if d.get("center_width") is not None else "—"),
        stat_row("バンクレコード", f"{d.get('record_time')}（{d.get('record_holder')} {d.get('record_date')}）"
                 if d.get("record_time") else "—"),
    ])

    return f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{name}競輪 バンクデータ | 競輪AI予想</title>
<style>
{COMMON_STYLE}{RACE_PANEL_STYLE}
  .stat-row{{ display:flex; justify-content:space-between; padding:7px 4px; border-bottom:1px solid var(--border); font-size:13px; }}
  .stat-row:last-child{{ border-bottom:none; }}
  .stat-label{{ color:var(--ink-soft); }}
  .stat-value{{ font-weight:700; }}
  .track-card{{ background:#fff; border:1px solid var(--border); border-radius:8px; padding:14px; margin-bottom:14px; }}
</style>
</head>
<body>
<header>
  <div class="top-row">
    <h1>&larr; <a href="../venues.html">{name}競輪</a></h1>
    <span class="date">{date_str}</span>
  </div>
  <p class="tagline">{bclass_badge if bclass else ""}</p>
  {gate_stripe_html()}
</header>
<main style="max-width:720px;margin:0 auto;padding:14px 10px 60px;">
  <div class="track-card">
    <h4 style="text-align:center;">コースレイアウト（模式図）</h4>
    {track_svg}
    {tendency_note}
  </div>

  <div class="track-card">
    <h4>バンク基本データ</h4>
    {stats_html}
  </div>

  <div class="track-card">
    <h4>決まり手の場平均（1着・A級7車ベース）</h4>
    <p class="dim" style="margin:0 0 8px;">元データが逃げ・差し・捲りの1着出現率のみのため、マークは残差（100%からの引き算）で算出した参考値です。各レースの「決まり手構成」表では、この場平均との差分を↑↓で表示します。</p>
    {kimarite_1st_table}
  </div>

  <div class="track-card">
    <h4>決まり手の場平均（2着・A級7車ベース）</h4>
    {kimarite_2nd_table if kimarite_2nd_table else "<p class='dim'>データなし</p>"}
  </div>

  <div class="track-card">
    <a href="index.html" style="font-size:13px;">この競輪場の本日のレース予想を見る &rarr;</a>
  </div>
</main>
<footer>データ出典：keirin-brother.com「競輪場のバンクの特徴」（元データ: KEIRIN.JP）、決まり手出現率は競輪CLUBデータ分析。</footer>
</body>
</html>"""


# ============================================================
# 印刷用ページ（A4で紙に出す／PDFに保存する用）
# ============================================================
_PRINT_STYLE = """
  main.wide{ max-width:1250px; }
  .pv-quick{ display:flex; flex-wrap:wrap; gap:6px; margin:4px 0 8px; }
  .pv-quick button, .pv-controls .mini{ border:1px solid #1f3a5f; background:#fff; color:#1f3a5f; border-radius:999px; padding:6px 12px; font-size:12.5px; font-weight:700; }
  .pv-controls .mini{ padding:2px 10px; font-size:11.5px; margin-left:6px; }
  .pv-vrow{ border-top:1px solid #e3ddcf; padding:8px 0; }
  .pv-vname{ font-weight:700; margin-bottom:6px; }
  .pv-chips{ display:grid; grid-template-columns:repeat(auto-fill, minmax(66px,1fr)); gap:6px; }
  .rc-chip input{ position:absolute; opacity:0; pointer-events:none; }
  .rc-chip span{ display:flex; flex-direction:column; align-items:center; border:2px solid #cfc8b8; border-radius:8px; padding:4px 2px; background:#efece4; color:#8a8478; cursor:pointer; line-height:1.25; }
  .rc-chip b{ font-size:14px; } .rc-chip small{ font-size:10px; } .rc-chip i{ font-style:normal; font-size:11px; font-weight:700; color:#222; }
  .rc-chip em{ font-style:normal; font-size:11px; font-weight:700; } .rc-chip em u{ text-decoration:none; font-size:9.5px; margin-left:2px; color:#888; }
  .rc-chip input:checked + span{ background:#fff; border-color:#1f3a5f; color:#111; box-shadow:inset 0 -3px 0 #1f3a5f; }
  .rc-chip.hi em{ color:#c0392b; } .rc-chip.hon em{ color:#888; }
  .pv-count{ font-weight:700; }
  .pv-card{ overflow-x:auto; }
  .pv-controls{ background:var(--paper2); border:1px solid #d8d2c4; border-radius:10px; padding:12px; margin:10px 0 14px; }
  .pv-controls h3{ margin:0 0 6px; font-size:14px; }
  .pv-row{ display:flex; flex-wrap:wrap; gap:6px 14px; align-items:center; margin:6px 0; font-size:13px; }
  .pv-row label{ display:inline-flex; align-items:center; gap:4px; }
  .pv-vchips{ display:flex; flex-wrap:wrap; gap:6px; }
  .pv-vchips label{ border:1px solid #bbb; border-radius:999px; padding:6px 12px; background:#fff; min-height:34px; }
  .pv-controls select, .pv-controls button{ font:inherit; font-size:14px; padding:8px 12px; border-radius:8px; border:1px solid #999; background:#fff; }
  .pv-made{ margin:6px 0; font-size:13px; } .pv-open{ display:inline-block; background:#c0392b; color:#fff !important; padding:9px 16px; border-radius:6px; font-weight:700; text-decoration:none; }
  .pv-print-btn{ background:#1f3a5f !important; color:#fff !important; border-color:#1f3a5f !important; font-weight:700; padding:10px 18px !important; }
  .pv-hint{ font-size:12px; color:#666; margin:6px 0 0; line-height:1.6; }
  .pv-venue{ margin:0 0 14px; }
  .pv-venue > h2{ font-size:16px; margin:12px 0 6px; padding:4px 8px; border-left:5px solid #1f3a5f; background:#f1efe8; }
  .pv-grid{ display:grid; grid-template-columns:1fr; gap:12px; }
  .pv-grid.two{ grid-template-columns:repeat(2, minmax(0,1fr)); gap:8px; }
  .pv-grid.two .pv-opt, .pv-grid.two .pv-mxwrap{ display:none; }
  .pv-card{ border:1.5px solid #333; border-radius:5px; padding:8px 10px; background:#fff; color:#111; break-inside:avoid; page-break-inside:avoid; font-size:12.5px; }
  .pv-head{ display:flex; justify-content:space-between; align-items:baseline; gap:8px; border-bottom:2px solid #111; padding-bottom:3px; margin-bottom:5px; }
  .pv-head b{ font-size:19px; }
  .pv-head .pv-t{ font-size:13px; color:#222; }
  .pv-flags span{ display:inline-block; border:1.5px solid #111; border-radius:4px; padding:0 6px; font-size:12px; font-weight:700; margin-left:4px; }
  .pv-sub{ font-size:12px; color:#222; margin:2px 0; line-height:1.55; }
  .pv-sub b{ font-weight:700; }
  table.pv-t{ width:100%; border-collapse:collapse; font-size:12px; margin-top:5px; }
  table.pv-t th, table.pv-t td{ border:1px solid #aaa; padding:3px 4px; text-align:center; line-height:1.35; white-space:nowrap; }
  table.pv-t th{ background:#e9e9e9; font-weight:700; font-size:11px; }
  table.pv-t td.nm{ text-align:left; }
  table.pv-t td.pv-note{ font-size:10.5px; white-space:normal; line-height:1.25; }
  table.pv-t tr.top td{ font-weight:700; background:#f3f3f3; }
  table.pv-t td.hl{ font-weight:700; }
  .pv-car{ display:inline-block; min-width:20px; border-radius:4px; border:1px solid #333; font-weight:700; }
  .pv-mid{ display:grid; grid-template-columns:minmax(0,1fr) minmax(0,1.3fr); gap:10px; margin-top:7px; }
  .pv-grid.two .pv-mid{ grid-template-columns:1fr; }
  .pv-box{ border:1px solid #aaa; border-radius:4px; padding:3px 6px; }
  .pv-box-t{ font-size:11.5px; font-weight:700; color:#222; border-bottom:1px solid #ccc; margin-bottom:2px; }
  .pv-tri{ font-size:12px; display:grid; grid-template-columns:1fr 1fr; gap:0 14px; }
  .pv-tri div{ display:flex; justify-content:space-between; border-bottom:1px dotted #bbb; line-height:1.55; }
  .pv-head-row{ font-size:12px; line-height:1.6; }
  .pv-mxwrap{ margin-top:9px; }
  .pv-mxhead{ display:none; font-size:15px; font-weight:700; margin-bottom:6px; padding-bottom:3px; border-bottom:2px solid #111; }
  .pv-mxtitle{ font-size:12.5px; font-weight:700; margin-bottom:4px; padding-bottom:2px; border-bottom:2px solid #333; }
  .pv-mxgrid{ display:grid; grid-template-columns:repeat(2, minmax(0,1fr)); gap:10px 12px; }
  .pv-mx{ break-inside:avoid; page-break-inside:avoid; }
  .pv-mx-h{ font-size:12px; font-weight:700; margin-bottom:2px; }
  table.pv-m{ width:100%; border-collapse:collapse; font-size:11.5px; table-layout:fixed; }
  table.pv-m th, table.pv-m td{ border:1px solid #bbb; text-align:center; padding:2px 0; line-height:1.3; }
  table.pv-m th{ background:#ececec; font-size:11px; }
  table.pv-m td.dg{ background:#d8d8d8; }
  table.pv-m td.sum, table.pv-m th.sum{ background:#f1f1f1; font-weight:700; }
  table.pv-m td.v1{ background:#e8e8e8; } table.pv-m td.v2{ background:#cfcfcf; font-weight:700; } table.pv-m td.v3{ background:#a8a8a8; font-weight:700; }
  table.pv-t td.sm{ font-size:10.5px; }
  table.pv-t td.pv-rc{ text-align:left; font-size:10px; line-height:1.4; white-space:normal; background:#fafafa; border-top:none; }
  table.pv-t td.pv-rc b{ font-weight:700; }
  table.pv-t td.pv-rc .cm{ color:#111; }
  .pv-pref{ font-size:9.5px; color:#444; font-weight:400; }
  .pv-mix{ display:grid; grid-template-columns:repeat(4, minmax(0,1fr)); gap:0 10px; }
  .pv-mix .pv-box-t{ font-size:11px; }
  .pv-tickets{ margin-top:7px; display:grid; grid-template-columns:minmax(0,1fr) minmax(0,1.5fr); gap:10px; }
  .pv-grid.two .pv-tickets{ grid-template-columns:1fr; }
  .pv-view{ border:1.5px solid #333; border-radius:4px; padding:4px 8px; margin-top:6px; font-size:12.5px; line-height:1.65; background:#f8f8f8; }
  .pv-view b.t{ font-size:12px; border:1px solid #111; border-radius:3px; padding:0 5px; margin-right:6px; }
  .pv-form{ font-size:11px; margin-top:3px; border-top:1px dotted #999; padding-top:2px; }
  .pv-memo{ margin-top:7px; border-top:1px dashed #888; min-height:20px; font-size:11px; color:#777; }
  .pv-mxnote{ font-size:10.5px; color:#555; margin-top:3px; }
  .roles span{ margin-right:10px; } .roles small{ color:#777; }
  .hitline .hp, .hitline-in .hp, span .hp{ color:#0E7C66; font-weight:800; }
  /* 新聞風の出走表 */
  .reg3{ color:#b03024; font-size:.9em; } .reg2{ color:#7a6a4a; font-size:.85em; font-weight:400; }
  .jr{ display:inline-block; margin-left:4px; font-size:9px; font-weight:700; color:#fff; background:#1f3a5f; border-radius:3px; padding:0 3px; vertical-align:middle; }
  table.pv-t{ min-width:1100px; table-layout:fixed; }
  .pv-grid.two table.pv-t{ min-width:0; table-layout:auto; } .pv-grid.two col{ width:auto !important; }
  table.pv-t td{ vertical-align:middle; }
  .pv-car.big{ min-width:26px; font-size:17px; line-height:1.4; }
  table.pv-t td.mkc{ font-size:17px; font-weight:900; } table.pv-t td.ai{ color:#c0392b; }
  table.pv-t td.nm .rn{ font-size:15px; font-weight:700; }
  table.pv-t td.sc b{ font-size:15px; }
  table.pv-t td.st{ text-align:left; line-height:1.35; } table.pv-t td.st b{ font-weight:700; }
  table.pv-t td.aiw{ text-align:left; } table.pv-t td.aiw > b{ font-size:16px; } table.pv-t td.aiw small{ font-size:9px; }
  .pv-bar{ display:inline-block; vertical-align:middle; width:34px; height:5px; background:#e5e5e5; border-radius:2px; margin-left:4px; }
  .pv-bar span{ display:block; height:100%; background:#c0392b; border-radius:2px; }
  table.pv-t td.rcn{ text-align:left; white-space:normal; padding:2px 3px; }
  table.pv-t td.rcn.none{ background:repeating-linear-gradient(135deg,transparent 0 6px,#eee 6px 7px); }
  .rv{ font-size:9.5px; color:#555; } .rit{ display:flex; flex-wrap:wrap; gap:2px 4px; }
  .ri{ display:inline-flex; align-items:center; gap:1px; font-size:10px; } .ri i{ font-style:normal; color:#333; }
  .ri b{ display:inline-block; min-width:16px; text-align:center; font-size:13px; font-weight:900; border-radius:3px; color:#444; }
  .ri b.f1{ background:#c0392b; color:#fff; } .ri b.f23{ background:#f6d6d2; color:#b03024; }
  table.pv-t td.oth{ text-align:left; line-height:1.4; } .oth b.up{ color:#c0392b; } .oth b.dn{ color:#2a6ad1; }
  table.pv-t td.memo{ background:#fff; }
  table.pv-t tr.rc td{ border-top:none; }
  col.k-car{ width:34px; } col.k-mk{ width:30px; } col.k-nm{ width:170px; } col.k-sc{ width:46px; } col.k-st{ width:62px; } col.k-sb{ width:96px; }
  col.k-ai{ width:92px; } col.k-oth{ width:118px; } col.k-memo{ width:70px; } col.k-cm{ width:150px; }
  table.pv-t td.cmt{ text-align:left; white-space:normal; font-size:10px; line-height:1.25; }
  .rit .rv{ margin-right:3px; }
  @media print{
    @page{ size:A4 landscape; margin:7mm; }
    html, body{ background:#fff !important; }
    header, footer, nav.tab-strip, .pv-controls, .gate-stripe, .jx-top{ display:none !important; }
    main, main.wide{ max-width:none !important; padding:0 !important; margin:0 !important; }
    .pv-venue{ margin:0; }
    .pv-car, table.pv-m td, table.pv-m th, table.pv-t th, table.pv-t td{ -webkit-print-color-adjust:exact; print-color-adjust:exact; }
    .pv-grid:not(.two){ gap:10px; display:block; }
    .pv-grid:not(.two) .pv-card{ break-inside:avoid; page-break-inside:avoid; margin:0 0 10px; }
    table.pv-t tr{ break-inside:avoid; }
    .pv-mxwrap{ break-inside:avoid; page-break-inside:avoid; }
  }
"""

# 印刷用の詰めた見た目。印刷時(@media print)と、印刷前に1レースが1枚に入るか測るとき(html.pvp)の両方で使う
_PRINT_COMPACT = """
.pv-card{ overflow:visible; border-color:#000; margin:0; } table.pv-t{ min-width:0; }
.pv-grid:not(.two) .pv-card{ padding:3px 6px; }
.pv-venue:has(.pv-grid:not(.two)) > h2{ display:none; }
.pv-venue > h2{ margin-top:0; }
.pv-head{ padding-bottom:1px; margin-bottom:2px; } .pv-head b{ font-size:16px; }
.pv-sub{ font-size:10.5px; margin:1px 0; line-height:1.35; } .pv-box{ padding:1px 6px; } .pv-box-t{ font-size:10.5px; margin-bottom:0; }
table.pv-t{ margin-top:3px; } table.pv-t th{ font-size:9.5px; padding:1px 2px; }
table.pv-t th, table.pv-t td{ padding:1px 3px; line-height:1.18; }
table.pv-t td.nm .rn{ font-size:13px; } .pv-pref{ font-size:8.8px; } table.pv-t td.sm{ font-size:9.5px; }
.pv-car.big{ font-size:14px; } table.pv-t td.mkc{ font-size:14px; } table.pv-t td.sc b, table.pv-t td.aiw > b{ font-size:13px; }
.ri{ font-size:9px; } .ri b{ font-size:11px; min-width:14px; } .rv{ font-size:8.5px; }
table.pv-t td.pv-rc{ font-size:9px; line-height:1.15; padding:0 3px; }
.pv-view{ font-size:10.5px; line-height:1.45; padding:2px 6px; margin-top:3px; }
.pv-mxwrap{ margin-top:3px; }
.pv-mxtitle{ font-size:10px; margin-bottom:1px; padding-bottom:0; border-bottom-width:1px; }
.pv-grid .pv-mxgrid{ grid-template-columns:repeat(auto-fill, minmax(200px, 1fr)); gap:3px 8px; }
.pv-mx-h{ font-size:9.5px; margin-bottom:0; } .pv-mx-h .pv-car{ min-width:14px; font-size:9.5px; }
table.pv-m{ font-size:8.6px; } table.pv-m th{ font-size:8.4px; } table.pv-m th, table.pv-m td{ padding:0; line-height:1.12; }
.pv-mxnote{ font-size:8px; margin-top:1px; line-height:1.2; }
.pv-top{ display:block; }
.pv-topl{ display:grid; grid-template-columns:minmax(0,1fr) minmax(0,1fr); column-gap:10px; align-items:start; }
.pv-topl > .pv-box{ grid-column:1; grid-row:1 / span 8; }
.pv-topl > :not(.pv-box){ grid-column:2; }
.pv-topl .pv-view{ margin-top:1px; }
table.pv-t th, table.pv-t td{ padding:0 3px; }
.pv-mxnote{ font-weight:400; } .pv-mxtitle{ border-bottom:none; }
.pv-head b{ font-size:14px; } .pv-head{ margin-bottom:1px; line-height:1.15; } .pv-flags span{ font-size:10px; padding:0 4px; }
.pv-car.big{ font-size:12px; line-height:1.15; min-width:20px; } table.pv-t td.mkc{ font-size:12px; line-height:1.1; }
table.pv-t td.nm .rn{ font-size:12px; line-height:1.15; } .pv-pref{ line-height:1.15; }
table.pv-t td.sc b, table.pv-t td.aiw > b{ font-size:12px; } table.pv-t td.aiw{ line-height:1.1; } table.pv-t td.aiw .sm{ line-height:1.15; }
.ri b{ font-size:10px; line-height:1.15; } .rit{ line-height:1.15; }
table.pv-t th{ line-height:1.1; font-size:9px; }
table.pv-m{ font-size:8px; } table.pv-m th{ font-size:8px; } table.pv-m th, table.pv-m td{ line-height:1.05; }
.pv-grid .pv-mxgrid{ display:flex; flex-wrap:wrap; gap:2px 10px; }
.pv-mx{ width:auto; }
table.pv-m{ width:auto; table-layout:auto; } table.pv-m td, table.pv-m th{ min-width:20px; padding:0 1px; }
col.k-nm{ width:150px; } col.k-st{ width:76px; } col.k-sb{ width:80px; } col.k-oth{ width:92px; } col.k-cm{ width:116px; }
table.pv-t th{ white-space:normal; }
.rit .ri{ white-space:nowrap; }
.pv-view{ font-size:10px; line-height:1.35; }
table.pv-t td.rcn{ padding:1px 2px; } .rit{ gap:0 3px; }
table.pv-t td.cmt{ font-size:9px; line-height:1.2; }
table.pv-t td.st, table.pv-t td.oth{ line-height:1.2; }
"""


def _scoped_css(css, scope):
    out = []
    for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        sels = [x.strip() for x in sel.split(",") if x.strip()]
        out.append(", ".join(f"{scope} {x}" for x in sels) + "{" + body + "}")
    return "\n".join(out)


_PRINT_STYLE += "\n@media print{\n" + _PRINT_COMPACT + "\n}\n" + _scoped_css(_PRINT_COMPACT, "html.pvp")

_PRINT_STYLE += """
/* ---- 12/3 印刷用の作り直し(pz-) ---- */
.pv-card.pz{ border:none; border-radius:0; padding:0; background:#fff; color:#15171c; font-size:12px; overflow:visible;
  box-shadow:0 0 0 1.5px #14213d; -webkit-print-color-adjust:exact; print-color-adjust:exact; }
.pz-head{ display:flex; align-items:stretch; background:#14213d; color:#fff; }
.pz-rn{ display:flex; align-items:baseline; gap:6px; padding:4px 12px 3px; background:#0b1428; border-right:4px solid #c9a227; }
.pz-v{ font-size:15px; font-weight:700; letter-spacing:.08em; }
.pz-no{ font-family:"Hiragino Mincho ProN","Yu Mincho","Noto Serif JP",serif; font-size:28px; font-weight:900; line-height:1; color:#f3d36b; }
.pz-no small{ font-size:15px; margin-left:1px; }
.pz-ti{ flex:1; display:flex; flex-direction:column; justify-content:center; padding:2px 12px; line-height:1.25; }
.pz-ti b{ font-size:14px; letter-spacing:.04em; } .pz-ti span{ font-size:11px; color:#c8d0de; }
.pz-ms{ display:flex; align-items:center; gap:4px; padding:0 10px; }
.pz-m{ display:flex; flex-direction:column; align-items:center; background:rgba(255,255,255,.08); border-radius:4px; padding:2px 8px; font-size:9.5px; color:#c8d0de; line-height:1.2; }
.pz-m b{ font-size:14px; color:#fff; }
.pz-mid{ display:grid; grid-template-columns:auto minmax(0,1fr); gap:4px 14px; align-items:center; padding:5px 10px 4px; border-bottom:1px solid #d6d9e0; background:#f6f4ee; }
.pz-nr{ display:flex; align-items:center; gap:6px; flex-wrap:wrap; }
.pz-bl{ font-size:10px; font-weight:700; color:#14213d; border:1px solid #14213d; border-radius:3px; padding:0 4px; }
.pz-ln{ display:inline-flex; gap:1px; padding:2px; border-radius:4px; background:#e4e0d4; }
.pz-c{ display:inline-flex; align-items:center; justify-content:center; min-width:22px; height:22px; border-radius:4px; border:1px solid rgba(0,0,0,.35); font-weight:800; font-size:13px; }
.pz-c.sm{ min-width:18px; height:18px; font-size:11px; border-radius:3px; }
.pz-buy{ display:flex; flex-direction:column; gap:2px; }
.pz-br{ display:flex; align-items:center; flex-wrap:wrap; gap:3px 6px; }
.pz-bt{ font-size:10px; font-weight:700; color:#fff; border-radius:3px; padding:1px 6px; }
.pz-bt.ev{ background:#1f6b45; } .pz-bt.hon{ background:#14213d; } .pz-bt.ana{ background:#b3261e; margin-left:6px; }
.pz-tk{ display:inline-flex; align-items:baseline; gap:3px; border-bottom:1px solid #b9b3a3; padding:0 2px; }
.pz-tk b{ font-size:13px; letter-spacing:.02em; } .pz-tk small{ font-size:9.5px; color:#5d6472; } .pz-tk i{ font-style:normal; color:#b3261e; font-weight:800; }
.pz-none{ font-size:11px; color:#8a8f99; }
table.pz-t{ width:100%; border-collapse:collapse; }
table.pz-t th{ background:#e9ebf0; color:#14213d; font-size:10px; font-weight:700; padding:2px 4px; border-bottom:1.5px solid #14213d; text-align:center; white-space:nowrap; }
table.pz-t th.l{ text-align:left; }
table.pz-t td{ border-bottom:1px solid #e1e3e8; padding:2px 4px; text-align:center; vertical-align:middle; white-space:nowrap; }
table.pz-t tr:nth-child(odd) td{ background:#fbfbfd; }
table.pz-t tr.pz-top td{ background:#fdf6e0; }
.pz-mk{ font-size:16px; font-weight:800; color:#b3261e; width:22px; } .pz-mk.rp{ color:#3a3f4a; font-size:13px; font-weight:600; }
.pz-nm{ text-align:left !important; }
.pz-nm .n{ font-size:14.5px; font-weight:800; letter-spacing:.03em; }
.pz-nm .s{ font-size:9.5px; color:#555b66; } .pz-nm .s b{ color:#14213d; }
.pz-jr{ font-size:9px; font-weight:700; color:#fff; background:#b3261e; border-radius:3px; padding:0 3px; margin-left:4px; vertical-align:2px; }
.pz-sc{ font-size:13px; font-weight:700; font-variant-numeric:tabular-nums; }
.pz-p{ min-width:78px; }
.pz-p .v b{ font-size:16px; font-weight:800; font-variant-numeric:tabular-nums; } .pz-p .v small{ font-size:10px; }
.pz-p .bar{ height:4px; background:#e6e8ee; border-radius:2px; margin:1px 4px; } .pz-p .bar span{ display:block; height:100%; background:#b3261e; border-radius:2px; }
.pz-p .s{ font-size:9.5px; color:#555b66; }
.pz-lab{ display:inline-block; margin-top:1px; font-size:9px; font-weight:700; border-radius:3px; padding:0 4px; }
.pz-lab.ok{ background:#1f6b45; color:#fff; } .pz-lab.ng{ background:#d9d6cc; color:#5a5647; }
.pz-pop{ font-size:13px; font-weight:700; } .pz-pop small{ font-size:9px; font-weight:400; }
.pz-rc{ text-align:left !important; min-width:70px; }
.pz-rh{ font-size:8.5px; color:#7a7f8a; }
.pz-rr{ display:flex; gap:3px; flex-wrap:wrap; }
.pz-ri{ display:inline-flex; align-items:baseline; gap:1px; } .pz-ri i{ font-style:normal; font-size:8.5px; color:#555b66; }
.pz-ri b{ font-size:12px; min-width:13px; text-align:center; border-radius:2px; }
.pz-ri b.f1{ background:#b3261e; color:#fff; } .pz-ri b.f23{ background:#f6d5d2; }
.pz-ot{ font-size:11px; font-weight:700; } .pz-ot small{ font-weight:400; font-size:9px; color:#555b66; }
.pz-cm{ white-space:normal !important; text-align:left !important; font-size:10px; line-height:1.3; max-width:150px; color:#2b2f38; }
.pv-grid.two .pz-mid{ grid-template-columns:1fr; }
html.pvp .pv-card.pz, .pv-card.pz{ padding:0; }
html.pvp table.pz-t td{ padding:1px 3px; } html.pvp .pz-nm .n{ font-size:13px; }
@media print{ table.pz-t td{ padding:1px 3px; } .pz-nm .n{ font-size:13px; } }
"""

_PRINT_SCRIPT = """
(function(){
  var ctl = document.querySelector('.pv-controls');
  var KEY = 'keirin-print-' + (ctl ? ctl.dataset.date : '');
  var boxes = Array.prototype.slice.call(document.querySelectorAll('.pv-r'));
  var venues = Array.prototype.slice.call(document.querySelectorAll('.pv-venue'));
  function nowHM(){ var d=new Date(); return ('0'+d.getHours()).slice(-2)+':'+('0'+d.getMinutes()).slice(-2); }
  function card(b){ return document.getElementById(b.value); }
  function save(){ try{ var m={}; boxes.forEach(function(b){ m[b.value]=b.checked?1:0; }); localStorage.setItem(KEY, JSON.stringify(m)); }catch(e){} }
  try{ var m=JSON.parse(localStorage.getItem(KEY)||'{}'); boxes.forEach(function(b){ if(b.value in m) b.checked=!!m[b.value]; }); }catch(e){}
  function apply(){
    var two = document.getElementById('pvCols').value === '2';
    var n = 0;
    boxes.forEach(function(b){
      var c = card(b); if (!c) return;
      c.style.display = b.checked ? '' : 'none'; if (b.checked) n++;
    });
    venues.forEach(function(v){
      var any = Array.prototype.some.call(v.querySelectorAll('.pv-card'), function(c){ return c.style.display !== 'none'; });
      v.style.display = any ? '' : 'none';
      var g = v.querySelector('.pv-grid');
      if (g){ g.classList.toggle('two', two); }
    });
    document.getElementById('pvCount').textContent = n + 'レース選択中';
    document.getElementById('pvPrint').disabled = (n === 0); document.getElementById('pvPdf').disabled = (n === 0);
    save();
  }
  document.querySelectorAll('.pv-quick button').forEach(function(btn){ btn.addEventListener('click', function(){
    var q = btn.dataset.q, hm = nowHM();
    boxes.forEach(function(b){ var c = card(b); if (!c) return; var f = ' ' + (c.dataset.flags || '') + ' ';
      b.checked = q === 'all' ? true : q === 'none' ? false : q === 'future' ? !(c.dataset.deadline && c.dataset.deadline < hm) : f.indexOf(' ' + q + ' ') >= 0; });
    apply();
  }); });
  document.querySelectorAll('.pv-vrow .mini').forEach(function(btn){ btn.addEventListener('click', function(){
    var on = btn.dataset.act === 'von';
    btn.closest('.pv-vrow').querySelectorAll('.pv-r').forEach(function(b){ b.checked = on; }); apply();
  }); });
  boxes.forEach(function(b){ b.addEventListener('change', apply); });
  document.querySelectorAll('#pvCols').forEach(function(el){ el.addEventListener('change', apply); });
  // 詳細: 印刷の前に各レースの高さを測り、なるべく「1枚に2レース」入る大きさにする。
  // 入らないレース(9車立てなど)は1枚に1レース。横に広げてから縮める(zoom)と折り返しが減るので、縮める量は少なくて済む。
  var PW = 1066, PH = 734, GAP = 10;   // A4横・余白7mm の印刷範囲(CSSのpx)
  function fitCards(on){
    var html = document.documentElement, two = document.getElementById('pvCols').value === '2';
    var cs = boxes.filter(function(b){ return b.checked; }).map(card).filter(Boolean);
    document.querySelectorAll('.pv-card').forEach(function(c){ c.style.zoom = ''; c.style.width = ''; c.style.maxWidth = ''; delete c.dataset.z; delete c.dataset.ph; });
    html.classList.remove('pvp');
    if (!on || two) return;
    html.classList.add('pvp');
    var HALF = (PH - GAP) / 2;
    cs.forEach(function(c){
      c.style.maxWidth = 'none'; c.style.boxSizing = 'border-box';
      function hAt(z){ c.style.width = Math.round(PW / z) + 'px'; return c.offsetHeight * z; }
      var z = 0, zs = [1, 0.96, 0.92, 0.88, 0.84, 0.8, 0.76];
      for (var i = 0; i < zs.length; i++) { if (hAt(zs[i]) <= HALF) { z = zs[i]; break; } }
      if (!z) { var zf = [1, 0.96, 0.92, 0.88, 0.84, 0.8, 0.76, 0.72, 0.68]; for (var j = 0; j < zf.length; j++) { z = zf[j]; if (hAt(z) <= PH) break; } }
      var h = hAt(z);
      c.dataset.z = z; c.dataset.ph = Math.ceil(h);
      if (z < 1) c.style.zoom = z; else c.style.width = '';
    });
  }
  window.addEventListener('beforeprint', function(){ apply(); fitCards(true); });
  window.addEventListener('afterprint', function(){ fitCards(false); });
  window.pvFit = fitCards;
  document.getElementById('pvPrint').addEventListener('click', function(){ apply(); fitCards(true); window.print(); });
  // 「選んだレースをPDFにする」: スマホ・アプリ内ブラウザでは window.print() が動かないので、
  // 選んだレースを1枚ずつ画像にしてスマホの中でPDFにする(html2canvas + jsPDF)。
  var made = document.getElementById('pvMade');
  function loadJs(src, ok){ return ok() ? Promise.resolve() : new Promise(function(res, rej){
    var s = document.createElement('script'); s.src = src; s.onload = res; s.onerror = function(){ rej('読み込み失敗 ' + src); }; document.head.appendChild(s); }); }
  document.getElementById('pvPdf').addEventListener('click', function(){
    apply();
    var btn = this, two = document.getElementById('pvCols').value === '2';
    var cards = boxes.filter(function(b){ return b.checked; }).map(card).filter(Boolean);
    if (!cards.length) return;
    btn.disabled = true; made.textContent = 'PDFを作っています…(0/' + cards.length + 'レース)';
    var W = two ? 210 : 297, H = two ? 297 : 210, M = 6, CW = W - 2*M, CH = H - 2*M, y = M, ys = [M, M], first = true;
    var pdf, parked = [];
    // 画像にするたびにページ全体が複製されるので、選んでいないレースは一時的に外して軽くする(終わったら戻す)
    boxes.forEach(function(b){ var c = card(b); if (c && !b.checked && c.parentNode){ var mk = document.createComment('pv'); c.parentNode.replaceChild(mk, c); parked.push([mk, c]); } });
    function unpark(){ parked.forEach(function(x){ if (x[0].parentNode) x[0].parentNode.replaceChild(x[1], x[0]); }); parked = []; }
    loadJs('html2canvas.min.js', function(){ return !!window.html2canvas; })
    .then(function(){ return loadJs('jspdf.umd.min.js', function(){ return !!(window.jspdf && window.jspdf.jsPDF); }); })
    .then(function(){
      pdf = new window.jspdf.jsPDF({ orientation: two ? 'portrait' : 'landscape', unit: 'mm', format: 'a4', compress: true });
      // 1枚の画像をページに収める(はみ出すときは切らずに縮める)
      function shot(el, prep, ww){
        return window.html2canvas(el, { scale: 1.6, backgroundColor: '#ffffff', windowWidth: ww || 1150, logging: false, useCORS: true,
          onclone: function(doc){ prep(doc); } })
        .then(function(cv){ var r = { img: cv.toDataURL('image/jpeg', 0.8), w: cv.width, h: cv.height }; cv.width = cv.height = 0; return r; });
      }
      function fit(r, maxW, maxH){ var k = Math.min(maxW / r.w, maxH / r.h); return [r.w * k, r.h * k]; }
      function unclip(doc, id){  // 横スクロールで隠れている部分も写す
        var c = doc.getElementById(id); if (!c) return c;
        var sw = c.scrollWidth; if (sw > c.clientWidth + 2) { c.style.width = sw + 'px'; c.style.maxWidth = 'none'; } c.style.overflow = 'visible';
        return c;
      }
      if (!two) fitCards(true);   // 印刷と同じく、1レースが1枚に入る幅と大きさを決める
      return cards.reduce(function(p, c, i){ return p.then(function(){
        var z = parseFloat(c.dataset.z || '1'), cw = Math.round(PW / z);
        return shot(c, function(doc){
          if (two) { unclip(doc, c.id); return; }
          var cc = doc.getElementById(c.id); if (!cc) return;
          cc.style.zoom = ''; cc.style.width = cw + 'px'; cc.style.maxWidth = 'none'; cc.style.overflow = 'visible';
        }, two ? 1150 : cw + 40)
        .then(function(r){
          if (two) {  // 2列: 左右の列に上から詰める(入らなければ次のページ)
            var colW = (CW - 4) / 2, d = fit(r, colW, CH);
            var k = ys[0] <= ys[1] ? 0 : 1;
            if (ys[k] + d[1] > H - M) { k = 1 - k; if (ys[k] + d[1] > H - M) { if (!first) pdf.addPage(); ys = [M, M]; k = 0; } }
            first = false;
            pdf.addImage(r.img, 'JPEG', M + k * (colW + 4), ys[k], d[0], d[1]); ys[k] += d[1] + 4;
            return;
          }
          // 上から詰める(1枚に2レース入るなら2レース)
          var d = fit(r, CW, CH);
          if (first) { first = false; y = M; } else if (y + d[1] > H - M + 0.5) { pdf.addPage(); y = M; }
          pdf.addImage(r.img, 'JPEG', M + (CW - d[0]) / 2, y, d[0], d[1]); y += d[1] + 3;
        }).then(function(){ made.textContent = 'PDFを作っています…(' + (i+1) + '/' + cards.length + 'レース)'; });
      }); }, Promise.resolve());
    }).then(function(){
      var url = URL.createObjectURL(pdf.output('blob')), n = pdf.getNumberOfPages();
      var fn = 'keirin_' + ((ctl && ctl.dataset.date) || '') + '.pdf';
      made.innerHTML = '<a class="pv-open" href="' + url + '" target="_blank" download="' + fn + '">できたPDFを開く(' + n + '枚)</a>' +
        '<small> ' + nowHM() + '時点の内容</small>';
    }).catch(function(e){ made.textContent = 'PDFを作れませんでした(' + e + ')。パソコンなら「ブラウザで印刷」を使ってください。'; })
      .then(function(){ fitCards(false); unpark(); btn.disabled = false; });
  });
  apply();
})();
"""

_AI_MARKS = ["◎", "○", "▲", "△"]


from keirin_region import says_jiriki  # noqa: E402


def _lines_label(rows, with_region=False):
    """出走表の並び（ライン）を「1-2-3 ／ 4-5 ／ 6」の形で表す（ラインは並び予想の順、単騎は最後）。
    with_region=True なら各ラインに地区のまとまり（3人同地区・前2人同県）を添える（keirin_region.py の検証を参照）。"""
    from keirin_region import line_relation
    lines, singles = {}, []
    pref = {r["car"]: r.get("pref") for r in rows}
    for r in rows:
        li = r.get("line_info")
        if li:
            lines.setdefault(li["line_index"], []).append((li["position"], r["car"]))
        else:
            singles.append(r["car"])
    parts = []
    for k in sorted(lines):
        cars = [c for _, c in sorted(lines[k])]
        txt = "-".join(str(c) for c in cars)
        if with_region and len(cars) >= 2:
            rel = line_relation([pref.get(c) for c in cars])
            if rel["same3"]:
                txt += f'<span class="reg3">〔{rel["label"]}〕</span>'
            elif rel["label"] in ("前2人同県", "前2人同地区"):
                txt += f'<span class="reg2">〔{rel["label"]}〕</span>'
        parts.append(txt)
    parts += [str(c) for c in sorted(singles)]
    return " ／ ".join(parts)


def _mx_class(v):
    return "v3" if v >= 3.0 else ("v2" if v >= 1.5 else ("v1" if v >= 0.7 else ""))


def _head_matrix_html(result, head_row, cars):
    """1着=head の出目確率表。縦=2着、横=3着、セルは3連単の確率(%)、右端は「その2着になる確率の合計」。"""
    y = head_row["car"]
    p1 = head_row["adjusted"]
    sec = {c["car"]: c["prob"] / 100 for c in (result.get("second_place_matrix") or {}).get(y, [])}
    thirds = (result.get("full_third_place_data") or {}).get(y, {})
    others = [c for c in cars if c != y]
    head = "".join(f'<th>{c}</th>' for c in others)
    body = ""
    for z in others:
        p2 = sec.get(z, 0.0)
        t = {c["car"]: c["prob"] / 100 for c in thirds.get(z, [])}
        cells = ""
        for w in others:
            if w == z:
                cells += '<td class="dg"></td>'
                continue
            v = p1 * p2 * t.get(w, 0.0)  # p1は%なので、結果も%
            cells += f'<td class="{_mx_class(v)}">{v:.1f}</td>' if v >= 0.05 else '<td>-</td>'
        body += f'<tr><th>{z}</th>{cells}<td class="sum">{p1 * p2:.1f}</td></tr>'
    bg, fg = car_color(y)
    return (f'<div class="pv-mx" data-p1="{p1:.2f}"><div class="pv-mx-h"><span class="pv-car" style="background:{bg};color:{fg};">{y}</span>'
            f' {head_row["name"]}　1着 {p1:.1f}%　<span style="font-weight:400">（縦＝2着／横＝3着）</span></div>'
            f'<table class="pv-m"><tr><th></th>{head}<th class="sum">2着計</th></tr>{body}</table></div>')


_KIND_SHORT = [("チャレンジ", "チャ"), ("Ａ級", "A"), ("Ｓ級", "S"), ("Ｂ級", "B"), ("準決勝", "準決"), ("決勝", "決"),
               ("予選", "予"), ("特選", "特"), ("選抜", "選"), ("一般", "一"), ("初日", "初"), ("ガールズ", "G")]


def _recent_txt(items):
    """日別成績を「10/4 A予6」のような短い表記に。"""
    out = []
    for it in items:
        kind = it.get("kind", "")
        for a, b in _KIND_SHORT:
            kind = kind.replace(a, b)
        fin = it.get("finish", "")
        fin = fin[:-1] if fin.endswith("着") else fin
        out.append(f'{it.get("date", "")} {kind}<b>{fin}</b>')
    return " ／ ".join(out)


def _rider_comment(r, rank, pos, kp):
    """データから作る短い一言コメント（紙面用）。"""
    bits = []
    if rank == 0:
        bits.append("AIの本命")
    elif rank == 1:
        bits.append("対抗格")
    li = r.get("line_info")
    if li and li.get("line_size", 1) > 1:
        bits.append(f'{li["line_size"]}車ラインの{pos}')
    else:
        bits.append("単騎")
    if kp.get("type") and kp.get("ratio", 0) >= 0.38:
        bits.append(f'{kp["type"]}中心({kp["ratio"] * 100:.0f}%)')
    ft = r.get("form_trend")
    if ft and ft.get("trend") == "up":
        bits.append("調子上向き")
    elif ft and ft.get("trend") == "down":
        bits.append("調子下降気味")
    cr = r.get("course_record")
    if cr and cr.get("wins", 0) >= 2:
        bits.append(f'当地{cr["wins"]}勝')
    rv = r.get("rivalry_summary")
    if rv and rv.get("avg_win_rate", 0.5) >= 0.6:
        bits.append("このメンバーに相性良")
    return "、".join(bits[:4])


def _ticket_lists(result):
    """3連単の全組み合わせ確率から、2車単・2車複・ワイド・3連複の確率上位を作る。"""
    combos = (result.get("trifecta") or {}).get("combos", [])
    ni, nf, wd, tr3 = {}, {}, {}, {}
    for c in combos:
        f, s_, t, pr = c["first"], c["second"], c["third"], c["prob"]
        ni[(f, s_)] = ni.get((f, s_), 0) + pr
        k2 = tuple(sorted((f, s_)))
        nf[k2] = nf.get(k2, 0) + pr
        k3 = tuple(sorted((f, s_, t)))
        tr3[k3] = tr3.get(k3, 0) + pr
        for pair in ((f, s_), (f, t), (s_, t)):
            kk = tuple(sorted(pair))
            wd[kk] = wd.get(kk, 0) + pr
    def top(d, n, sep):
        return [(sep.join(str(x) for x in k), v) for k, v in sorted(d.items(), key=lambda kv: -kv[1])[:n]]
    return {"2車単": top(ni, 5, "→"), "2車複": top(nf, 5, "-"), "ワイド": top(wd, 5, "-"), "3連複": top(tr3, 5, "-")}


def _formation_text(result):
    """AI上位から組む3連単フォーメーション（1着:上位2車／2着:上位4車／3着:上位5車）の点数と的中確率。"""
    rows = result["rows"]
    order = [r["car"] for r in rows]
    if len(order) < 5:
        return ""
    f1, f2, f3 = set(order[:2]), set(order[:4]), set(order[:5])
    pts, prob = 0, 0.0
    for c in (result.get("trifecta") or {}).get("combos", []):
        if c["first"] in f1 and c["second"] in f2 and c["third"] in f3 and len({c["first"], c["second"], c["third"]}) == 3:
            pts += 1
            prob += c["prob"]
    def j(x):
        return "".join(str(c) for c in order[:x])
    return (f'フォーメーション例：1着 {j(2)} ／ 2着 {j(4)} ／ 3着 {j(5)}（{pts}点・的中確率の目安 {prob:.1f}%）')


def _view_text(result, rows, flags):
    """レース全体の見立て（自動文）。"""
    marks = [f'{_AI_MARKS[i]}{r["car"]}' for i, r in enumerate(rows[:4])]
    top = rows[0]
    parts = [f'本命は <b>{top["car"]}番 {top["name"]}</b>（1着{top["adjusted"]:.0f}%、3着内{top.get("place_rate", 0):.0f}%）。']
    if len(rows) > 1:
        parts.append(f'対抗以下は {" ".join(marks[1:])}。')
    if "high" in flags:
        parts.append("抜けた本命がいる堅めの一戦。")
    elif "close" in flags:
        parts.append("3着内率で抜けた選手がいない混戦。ヒモ荒れに注意。")
    kr = result.get("kimarite_ratio") or {}
    if kr:
        k, v = max(kr.items(), key=lambda kv: kv[1])
        parts.append(f'決まり手は{k}が中心（{v:.0f}%）。')
    dev = (result.get("development_simulation") or {}).get("scenarios") or []
    if dev:
        parts.append(f'展開は「{dev[0]["label"]}」（{dev[0]["share"]:.0f}%）が最有力。')
    return " ".join(parts)


# ---- 頭向き・軸向き・相手(11/22。1人は1つの区分だけ=被らない)。AIの1着率・3着内率から。
# 2026年(学習に使っていない年)の約17万人で確かめた実際の数字:
#   頭向き = 3着内率50%以上で、1着率÷3着内率が0.45以上 → 1着45%・2着内67%・3着内78%(1着まで来る。軸にもなる)
#   軸向き = 頭向き以外で3着内率55%以上 → 1着19%・2着内48%・3着内67%(崩れにくいが勝ち切りは少ない。3連単なら2・3着に)
#   相手   = 3着内率35〜55% → 3着内44%
ROLE_DEF = ("頭向き=1着まで来やすい(過去 1着45%・3着内78%)　軸向き=崩れにくいが1着は少ない(過去 1着19%・3着内67%。3連単なら2・3着)　"
            "相手=3着内率35〜55%(過去 3着内44%)")


def race_roles(result):
    """[(区分, [(車番, 1着率%, 3着内率%), ...]), ...]。1人は1つの区分だけ"""
    rows = (result or {}).get("rows") or []
    if not rows:
        return []
    aip = honmei_tags.ai_probs(rows)
    p3 = {r["car"]: float(r.get("place_rate") or 0) for r in rows}
    atama, jiku, aite = [], [], []
    for c in sorted(p3, key=lambda c: -p3[c]):
        w, q = aip.get(c, 0.0), p3[c]
        x = (c, w, q)
        if q >= 50 and w / q >= 0.45:
            atama.append(x)
        elif q >= 55:
            jiku.append(x)
        elif q >= 35:
            aite.append(x)
    out = [("頭向き", atama), ("軸向き", jiku), ("相手", aite)]
    return [(k, v) for k, v in out if v]


def _role_line(result, cls="roles"):
    rr = race_roles(result)
    if not rr:
        return ""
    def one(k, v):
        if k == "相手":
            return " ".join(f"{c}" for c, w, q in v)
        return " ".join(f"<b>{c}</b>({q:.0f}%)" for c, w, q in v)
    txt = "　".join(f'<span class="role-{i}">{k}：{one(k, v)}</span>' for i, (k, v) in enumerate(rr))
    return f'<div class="{cls}" title="{ROLE_DEF}">{txt}<small>（）は3着内率</small></div>'


def _print_card_html(rd):
    """印刷用の1レース(12/3 作り直し)。上に濃紺の帯(場・R・種別・締切・万車率)、並びと買い目、選手の表。
    1着率・印・おすすめの頭/買わなくていいはサイトのカードと同じ。"""
    result = rd.get("prediction")
    if not result:
        return ""
    info = rd["race_info"]
    rows = result["rows"]
    venue_name = VENUE_NAMES.get(info["venue"], info["venue"])
    deadline = info.get("deadline") or ""
    odds_mode = result.get("fix_mode") == "odds"
    _mv = info.get("manshaken") or {}
    _lv = man_level(info, rows)
    flags = ["honmei"] if _lv == "hon" else ["nothonmei"] + (["ana"] if _lv == "ana" else [])
    if result.get("is_close_race"):
        flags.append("close")
    if info.get("odds_value_alert"):
        flags.append("value")

    shown = {r["car"]: float(r.get("adjusted") or 0) for r in rows}
    order = honmei_tags.honmei_order(result) or sorted(shown, key=lambda c: -shown[c])   # 1/2: オッズ後は3着内率の順
    mk = {c: m for c, m in zip(order, "◎○▲△×")}
    ms = _mkt_share(result)
    pop = {c: i + 1 for i, c in enumerate(sorted(ms, key=lambda c: -ms[c]))}
    best, skip = _head_labels(result, shown, info) if odds_mode else (None, set())

    def chip(c, cls="pz-c"):
        bg, fg = car_color(c)
        return f'<span class="{cls}" style="background:{bg};color:{fg}">{c}</span>'

    # 並び
    lines, singles = {}, []
    for r in rows:
        li = r.get("line_info")
        if li and li.get("line_size", 1) > 1:
            lines.setdefault(li["line_index"], []).append((li["position"], r["car"]))
        else:
            singles.append(r["car"])
    groups = [[c for _, c in sorted(v)] for k, v in sorted(lines.items())] + [[c] for c in sorted(singles)]
    narabi = "".join(f'<span class="pz-ln">{"".join(chip(c, "pz-c sm") for c in g)}</span>' for g in groups)

    # 買い目(期待値1以上・本命3穴2)
    nb = {b["key"]: b for b in new_bets(info, result)}
    def tks(b, star=True):
        st = b.get("tk_star") or [False] * b["n"]
        return "".join(f'<span class="pz-tk">{"<i>◎</i>" if (star and sr) else ""}<b>{"-".join(map(str, k))}</b><small>{o:.1f}</small></span>'
                       for k, (e, o), sr in zip(b["tickets"], b["tk_ev"], st))
    buy = ""
    ev = nb.get("ev")
    if ev is not None:
        body = ("オッズ待ち" if ev["comp"] is None else (tks(ev) if ev["n"] else '<span class="pz-none">なし</span>'))
        buy += f'<div class="pz-br"><span class="pz-bt ev">期待値1以上</span>{body}</div>'
    hk = nb.get("hk")
    if hk is not None and hk["comp"] is not None and hk["n"]:
        nh = hk["n_hon"]
        z = list(zip(hk["tickets"], hk["tk_ev"]))
        f = lambda zz: "".join(f'<span class="pz-tk"><b>{"-".join(map(str, k))}</b><small>{o:.1f}</small></span>' for k, (e, o) in zz) or '<span class="pz-none">—</span>'
        buy += (f'<div class="pz-br"><span class="pz-bt hon">本命</span>{f(z[:nh])}'
                f'<span class="pz-bt ana">穴</span>{f(z[nh:])}</div>')
    man = (f'<span class="pz-m">万車率<b>{_mv["man"] * 100:.0f}%</b></span><span class="pz-m">配当の目安<b>{_mv["q50"]:,.0f}円</b></span>'
           if _mv.get("man") is not None else '<span class="pz-m">万車率<b>—</b></span>')

    def num(v, fmt="{:.1f}"):
        return fmt.format(v) if isinstance(v, (int, float)) else "-"

    def recent(items, head):
        if not items:
            return '<td class="pv-opt pz-rc"></td>'
        its = ""
        for it in items:
            kind = it.get("kind", "")
            for x, y in _KIND_SHORT:
                kind = kind.replace(x, y)
            fin = str(it.get("finish", ""))
            fin = fin[:-1] if fin.endswith("着") else fin
            fc = "f1" if fin == "1" else ("f23" if fin in ("2", "3") else "")
            its += f'<span class="pz-ri"><i>{kind}</i><b class="{fc}">{fin or "-"}</b></span>'
        return f'<td class="pv-opt pz-rc"><div class="pz-rh">{head}</div><div class="pz-rr">{its}</div></td>'

    trs = ""
    for c in order:
        r = next(x for x in rows if x["car"] == c)
        li = r.get("line_info")
        pos = "単騎" if not li or li.get("line_size", 1) == 1 else ("先頭" if li["position"] == 1 else f'{li["position"]}番手')
        age, per = r.get("age"), r.get("period")
        prof = " ".join(x for x in [r.get("pref") or "", f"{int(age)}歳" if age else "", f"{int(per)}期" if per else ""] if x)
        w1 = shown[c]
        lab = ('<span class="pz-lab ok">おすすめの頭</span>' if c == best
               else ('<span class="pz-lab ng">買わなくていい</span>' if c in skip else ""))
        rec = r.get("recent") or {}
        fin = r.get("finishes") or {}
        cr = r.get("course_record")
        oth = f'{fin.get("f1", 0)}-{fin.get("f2", 0)}-{fin.get("f3", 0)}-{fin.get("fo", 0)}'
        if cr:
            oth += f'<br><small>当地 {cr["races"]}走{cr["wins"]}勝</small>'
        cm = str(r.get("comment") or "").strip()
        jr = '<span class="pz-jr">自力</span>' if says_jiriki(r.get("comment")) else ""
        trs += (f'<tr class="{"pz-top" if c == order[0] else ""}">'
                f'<td class="pz-car">{chip(c)}</td>'
                f'<td class="pz-mk">{mk.get(c, "")}</td>'
                f'<td class="pz-mk rp">{r.get("mark") or ""}</td>'
                f'<td class="pz-nm"><div class="n">{html.escape(str(r.get("name", "")))}{jr}</div>'
                f'<div class="s"><b>{r.get("rank") or ""}</b> {r.get("tactic") or ""} ・ {pos} ・ {prof} ・ ギア{num(r.get("gear"), "{:.2f}")}</div></td>'
                f'<td class="pz-sc">{num(r.get("score"))}</td>'
                f'<td class="pz-p"><div class="v"><b>{w1:.1f}</b><small>%</small></div>'
                f'<div class="bar"><span style="width:{min(w1 * 1.6, 100):.0f}%"></span></div>'
                f'<div class="s">3着内 {float(r.get("place_rate") or 0):.0f}%</div>{lab}</td>'
                f'<td class="pz-pop">{(str(pop[c]) + "<small>人気</small>") if c in pop else "—"}</td>'
                f'{recent(rec.get("now"), "今場所")}'
                f'{recent(rec.get("prev"), "前 " + (rec.get("prev_venue") or ""))}'
                f'{recent(rec.get("prev2"), "前々 " + (rec.get("prev2_venue") or ""))}'
                f'<td class="pv-opt pz-ot">{oth}<br><small>勝{num(r.get("win_rate"))} 3連{num(r.get("rentai3"))} B{num(r.get("b_count"), "{:.0f}")}</small></td>'
                f'<td class="pv-opt pz-cm">{html.escape(cm[:44])}</td></tr>')
    thead = ('<tr><th>車</th><th>AI</th><th>記者</th><th class="l">選手</th><th>得点</th><th>1着率</th><th>人気</th>'
             '<th class="pv-opt">今場所</th><th class="pv-opt">前場所</th><th class="pv-opt">前々場所</th><th class="pv-opt">通算</th>'
             '<th class="pv-opt l">選手コメント</th></tr>')
    return f"""
    <div class="pv-card pz" id="pv-{info['venue']}-{info['race_no']}" data-venue="{info['venue']}" data-flags="{' '.join(flags)}" data-deadline="{deadline}">
      <div class="pz-head">
        <div class="pz-rn"><span class="pz-v">{venue_name}</span><span class="pz-no">{info['race_no']}<small>R</small></span></div>
        <div class="pz-ti"><b>{html.escape(str(info.get("title") or ""))}</b><span>{len(rows)}車立て{('　締切 ' + deadline) if deadline else ''}</span></div>
        <div class="pz-ms">{man}</div>
      </div>
      <div class="pz-mid">
        <div class="pz-nr"><span class="pz-bl">並び</span>{narabi}</div>
        <div class="pz-buy">{buy}</div>
      </div>
      <table class="pz-t">{thead}{trs}</table>
    </div>"""


def render_print_page(all_race_data, date=None):
    """
    A4の紙に出す（またはPDFに保存する）ための「印刷用」ページ。開催場・絞り込み・列数・3連単の
    点数を画面上で選び、「印刷／PDF保存」を押すとブラウザの印刷画面が開く。
    開催場ごとに改ページされ、操作パネルやナビは印刷に出ない。
    """
    by_venue = {}
    for rd in all_race_data:
        if rd.get("prediction"):
            by_venue.setdefault(rd["race_info"]["venue"], []).append(rd)
    venue_order = sorted(by_venue, key=lambda v: VENUE_NAMES.get(v, v))
    sections, picker = "", ""
    for v in venue_order:
        rds = sorted(by_venue[v], key=lambda rd: rd["race_info"]["race_no"])
        name = VENUE_NAMES.get(v, v)
        chips = ""
        for rd in rds:
            info = rd["race_info"]
            mv = info.get("manshaken") or {}
            man = mv.get("man")
            _lv = man_level(info, rd["prediction"]["rows"])
            hon = _lv == "hon"
            cls = "hon" if hon else ("hi" if _lv == "ana" else "")
            n_car = len(rd["prediction"]["rows"])
            chips += (f'<label class="rc-chip {cls}"><input type="checkbox" class="pv-r" value="pv-{v}-{info["race_no"]}"'
                      f' data-hon="{1 if hon else 0}"{"" if hon else " checked"}>'
                      f'<span><b>{info["race_no"]}R</b><small>{info.get("deadline") or ""}</small><i>{n_car}車</i>'
                      f'<em>{"-" if man is None else f"{man * 100:.0f}%"}{"<u>本命</u>" if hon else ""}</em></span></label>')
        picker += (f'<div class="pv-vrow"><div class="pv-vname">{name}'
                   f'<button type="button" class="mini" data-act="von">全部</button><button type="button" class="mini" data-act="voff">外す</button></div>'
                   f'<div class="pv-chips">{chips}</div></div>')
        sections += (f'<section class="pv-venue"><h2>{name}　{_fmt_date_jp(date)}</h2>'
                     f'<div class="pv-grid">{"".join(_print_card_html(rd) for rd in rds)}</div></section>')
    n_races = sum(len(x) for x in by_venue.values())
    controls = f"""
  <div class="pv-controls" data-date="{date}">
    <h3>印刷するレースを選ぶ（全{n_races}レース）</h3>
    <div class="pv-quick">
      <button type="button" data-q="nothonmei">本命を除く（穴党）</button><button type="button" data-q="ana">穴目のあるレース</button>
      <button type="button" data-q="close">拮抗</button><button type="button" data-q="future">締切前</button>
      <button type="button" data-q="all">全部</button><button type="button" data-q="none">全部外す</button>
    </div>
    {picker}
    <div class="pv-row">
      <label>レイアウト
        <select id="pvCols"><option value="1">詳細（A4横に2レース・9車立ては1枚）</option><option value="2">簡易（2列）</option></select></label>
      <span class="pv-count" id="pvCount"></span>
    </div>
    <div class="pv-row"><button type="button" class="pv-print-btn" id="pvPdf">選んだレースをPDFにする</button>
      <button type="button" id="pvPrint">ブラウザで印刷（パソコン向け）</button></div>
    <div class="pv-made" id="pvMade"></div>
    <p class="pv-hint">レース番号をタップで 選ぶ／外す（下の数字＝万車率、赤＝荒れそう、灰色の「本命」＝万車率30%未満で見送り。最初は本命以外が選ばれています）。
    選んだレースだけ下に表示・印刷されます（選択はこのブラウザに覚えておきます）。「選んだレースをPDFにする」→「できたPDFを開く」で、選んだレースだけのPDFができます
    （スマホ・LINEなどアプリ内ブラウザでも使えます。そこから印刷・保存）。「ブラウザで印刷」はパソコン向けです。<br>
    表の見方：記者＝記者の印、AI＝予測1着率の上位印（◎○▲△）、AI 1着%（赤い棒）・2着・3着内％はAIの予測。
    今場所・前場所・前々場所＝レース種別と着順（1着は赤地、2〜3着はピンク）。▶はデータから作った一言。
    回収率重視の買い目＝過去の検証で回収率100%を超えた形(推奨一覧のページと同じ判定)。</p>
  </div>"""
    body = controls + (sections or '<p class="dim">本日は予想できたレースがありません。</p>')
    return _page_shell(
        title="印刷用 予想一覧", heading="印刷用 予想一覧",
        tagline="本日の予想をA4で印刷・PDF保存できる形にまとめました。",
        date_str=_fmt_date_jp(date), body=body, current="print.html",
        script=_PRINT_SCRIPT, extra_style=_PRINT_STYLE)


# ---------------------------------------------------------------------------
# 勝利の方程式（能力値 + L指数 + M指数 = 期待値）。計算は formula.py。
# ---------------------------------------------------------------------------
from formula import compute_formula as _compute_formula, is_girls as _is_girls

_KF_STYLE = """
  .kf-note{ font-size:12px; color:var(--dim,#666); line-height:1.7; margin:6px 0 8px; }
  .kf-sum{ font-size:13px; margin:6px 0 8px; line-height:1.7; }
  .kf{ display:flex; flex-direction:column; gap:8px; }
  .kf-row{ border:1px solid var(--line,#ddd); border-radius:6px; padding:8px 10px; background:#fff; }
  .kf-row.kf-top{ background:#fff4de; border-color:#e0b872; }
  .kf-h{ display:flex; align-items:center; gap:8px; }
  .kf-h .kf-nm{ flex:1; min-width:0; font-weight:700; font-size:14px; }
  .kf-h .kf-nm small{ font-weight:400; color:#777; margin-left:5px; font-size:11px; }
  .kf-big{ text-align:right; line-height:1.1; }
  .kf-total{ font-size:22px; font-weight:800; font-variant-numeric:tabular-nums; }
  .kf-big small{ display:block; font-size:10.5px; color:#777; }
  .kf-eq{ display:flex; align-items:center; flex-wrap:wrap; gap:4px 6px; margin-top:6px; font-size:13px; }
  .kf-eq .kf-t{ background:#f1ede3; border-radius:4px; padding:2px 7px; font-variant-numeric:tabular-nums; }
  .kf-eq .kf-t b{ font-size:14px; }
  .kf-eq .kf-op{ color:#999; }
  .kf-det{ margin-top:5px; font-size:11.5px; color:#666; line-height:1.6; }
  .kf-why{ margin-top:3px; font-size:11.5px; color:#8a6d3b; line-height:1.6; }
  input.kf-m{ width:46px; font:inherit; font-size:15px; text-align:center; padding:2px; border:1px solid #bbb; border-radius:4px; }
  .kf-btn{ font:inherit; font-size:12px; padding:4px 10px; border:1px solid #999; background:#fff; border-radius:4px; cursor:pointer; }
"""

_KF_SCRIPT = """<script>
if(!window.__kfInit){ window.__kfInit=true;
  window.kfDay=function(){ try{ return new Date().toLocaleDateString('sv-SE'); }catch(e){ return ''; } };
  window.kfRecalc=function(t){
    var rows=[].slice.call(t.querySelectorAll('.kf-row')), vals=[];
    rows.forEach(function(tr){
      var inp=tr.querySelector('.kf-m'), m=parseFloat(inp.value); if(isNaN(m)) m=0; m=Math.max(0,Math.min(10,m));
      var tot=parseFloat(tr.getAttribute('data-ab'))+parseFloat(tr.getAttribute('data-l'))+m;
      tr.querySelector('.kf-total').textContent=tot.toFixed(1); vals.push([tot,tr]);
    });
    vals.sort(function(a,b){return b[0]-a[0];});
    vals.forEach(function(v,i){ v[1].querySelector('.kf-rank').textContent=(i+1); v[1].classList.toggle('kf-top',i===0); });
  };
  window.kfBind=function(t){
    var key=t.getAttribute('data-key'), day=window.kfDay();
    t.querySelectorAll('.kf-m').forEach(function(inp){
      var k='kfM_'+day+'_'+key+'_'+inp.getAttribute('data-car');
      try{ var s=localStorage.getItem(k); if(s!==null) inp.value=s; }catch(e){}
      inp.addEventListener('input',function(){ try{ localStorage.setItem(k,inp.value); }catch(e){} kfRecalc(t); });
    });
    var rb=t.parentElement.querySelector('.kf-reset');
    if(rb) rb.addEventListener('click',function(){
      t.querySelectorAll('.kf-m').forEach(function(inp){ inp.value=inp.getAttribute('data-def');
        try{ localStorage.removeItem('kfM_'+day+'_'+key+'_'+inp.getAttribute('data-car')); }catch(e){} });
      kfRecalc(t);
    });
    kfRecalc(t);
  };
}
(function(){ var s=document.currentScript; var t=s.parentElement.querySelector('.kf'); if(t) kfBind(t); })();
</script>"""


def _formula_for(race_data):
    result = race_data.get("prediction")
    if not result:
        return None
    info = race_data["race_info"]
    if _is_girls(result["rows"], info.get("title", "")):
        return None
    f = _compute_formula(result["rows"], info.get("venue"), info.get("title", ""))
    ai_order = [r["car"] for r in result["rows"]]
    for x in f:
        x["ai_rank"] = ai_order.index(x["car"]) + 1
    return f


def render_formula_block(race_data, uid):
    """1レース分の方程式表（Mは手で書き換え可）。uid はページ内で一意なキー。"""
    f = _formula_for(race_data)
    if not f:
        return ""
    info = race_data["race_info"]
    key = f'{info.get("venue")}_{info.get("race_no")}'
    pred = race_data["prediction"]
    pre = pred.get("pre_buff") or {}
    fbuff = pred.get("formula_buff") or 0.0
    adj_by_car = {r["car"]: r["adjusted"] for r in pred["rows"]}
    trs = ""
    for x in f:
        bg, fg = car_color(x["car"])
        b = "-" if x["b"] is None else f'{x["b"]}'
        why = f'<div class="kf-why">Mの内訳：{" ／ ".join(x["m_why"])}</div>' if x["m_why"] else '<div class="kf-why">Mの内訳：加点なし</div>'
        age = f'{x["age"]}歳' if x["age"] else ""
        pen = f'−{x["age_pen"]}' if x["age_pen"] else "0"
        buff_txt = ""
        if fbuff and x["car"] in pre:
            d = adj_by_car[x["car"]] - pre[x["car"]]
            buff_txt = (f'<div class="kf-why" style="color:#2f6b3a;">方程式バフ（強さ{fbuff:.2f}）：AIの1着率 '
                        f'{pre[x["car"]]:.1f}% → <b>{adj_by_car[x["car"]]:.1f}%</b>（{d:+.1f}pt）</div>')
        trs += (f'<div class="kf-row{" kf-top" if x["rank"] == 1 else ""}" data-ab="{x["ability"]:.2f}" data-l="{x["L"]}">'
                f'<div class="kf-h"><span class="car" style="background:{bg};color:{fg}">{x["car"]}</span>'
                f'<div class="kf-nm">{x["name"]}<small>{age}</small></div>'
                f'<div class="kf-big"><span class="kf-total">{x["total"]:.1f}</span>'
                f'<small>方程式 <b class="kf-rank">{x["rank"]}</b>位 / AI {x["ai_rank"]}位</small></div></div>'
                f'<div class="kf-eq"><span class="kf-t">能力値 <b>{x["ability"]:.1f}</b></span><span class="kf-op">＋</span>'
                f'<span class="kf-t">L指数 <b>{x["L"]}</b></span><span class="kf-op">＋</span>'
                f'<span class="kf-t">M指数 <input class="kf-m" type="number" min="0" max="10" step="1" inputmode="numeric" '
                f'data-car="{x["car"]}" data-def="{x["m"]}" value="{x["m"]}"></span></div>'
                f'<div class="kf-det">能力値＝得点 {x["score"]:.1f} ＋ B {b} ＋ 逃捲差 {x["kim3"]} − 年齢減 {x["age_pen"] if x["age_pen"] else 0}'
                f'　／　L＝{x["line_size"]}人×3</div>{why}{buff_txt}</div>')
    top = f[0]
    ai_top = min(f, key=lambda x: x["ai_rank"])
    agree = "AIの本命と一致" if top["car"] == ai_top["car"] else f'AIの本命は{ai_top["car"]}番（方程式では{ai_top["rank"]}位）'
    missing = any(x["b"] is None for x in f)
    warn = "（B回数が取れていない選手は0として計算）" if missing else ""
    return f"""
    <div class="kf-wrap">
      <div class="kf-sum">方程式の1位：<b>{top['car']}番 {top['name']}</b>（{top['total']:.1f}）／ {agree}</div>
      <div class="kf" data-key="{key}">{trs}</div>
      <div class="kf-note">能力値＝競走得点＋B回数＋逃・捲・差の回数−(年齢−35)／L指数＝ライン人数×3／M指数(0〜10)＝やる気。初期値は0から、得点順位・車番・ライン位置・相性・地元戦・決勝などで加点（根拠はM欄の下に表示）。数字を直すと即再計算（このブラウザに保存）。{warn}
      <button type="button" class="kf-btn kf-reset">M指数を初期値に戻す</button></div>
      {_KF_SCRIPT}
    </div>"""


def render_formula_page(all_race_data, date=None):
    by_venue = {}
    for rd in all_race_data:
        if rd.get("prediction"):
            by_venue.setdefault(rd["race_info"]["venue"], []).append(rd)
    body = ('<p class="kf-note">動画で紹介されていた「勝利の方程式」（能力値＋L指数＋M指数＝期待値）を全レースに当てはめた一覧です。'
            'AIの確率予測とは別系統のルールベースの指数で、当たるかどうかは「予想成績」ページで答え合わせしています。'
            '「期待値」は配当を掛けた期待値ではなく、動画の呼び方に合わせた点数です。ガールズ戦はラインが無いため対象外です。</p>')
    for v in sorted(by_venue, key=lambda v: VENUE_NAMES.get(v, v)):
        body += f'<h2 style="font-size:16px;margin:22px 0 6px;">{VENUE_NAMES.get(v, v)}</h2>'
        for rd in sorted(by_venue[v], key=lambda rd: rd["race_info"]["race_no"]):
            info = rd["race_info"]
            if not _formula_for(rd):
                continue  # ガールズ戦はラインが無いので対象外
            body += (f'<details style="margin:6px 0;border:1px solid var(--line,#ddd);border-radius:4px;padding:6px 8px;">'
                     f'<summary style="cursor:pointer;font-weight:700;">{info["race_no"]}R　<span style="font-weight:400">{info.get("title") or ""}</span>'
                     f'　<span class="dim">{_formula_summary(rd)}</span></summary>{render_formula_block(rd, "")}</details>')
    if not by_venue:
        body += '<p class="dim">本日は予想できたレースがありません。</p>'
    return _page_shell(
        title="勝利の方程式", heading="勝利の方程式",
        tagline="能力値＋L指数＋M指数＝期待値。全レースの点数一覧。",
        date_str=_fmt_date_jp(date), body=body, current="formula.html", extra_style=_KF_STYLE, wide=False)


def _formula_summary(rd):
    f = _formula_for(rd)
    if not f:
        return ""
    return f'方程式1位 {f[0]["car"]}番（{f[0]["total"]:.0f}）'


def formula_top(race_data):
    """ログ用：方程式の上位（車番, 期待値）。"""
    f = _formula_for(race_data)
    return [[x["car"], round(x["total"], 1)] for x in f] if f else None


def _formula_analysis_html(an):
    """予想成績ページ：勝利の方程式の場合分け分析（順位別・期待値の帯別・差・タグ別・車立て別）。"""
    if not an or not an.get("n"):
        return ""
    pc = lambda a, b: f'{a / b * 100:.1f}%' if b else "—"

    def tbl(title, note, first, rows_html, head_cols):
        return (f'<h3 style="font-size:14px;margin:16px 0 4px;">{title}</h3><p class="kf-note">{note}</p>'
                f'<div class="ov-scroll"><table class="ov"><thead><tr><th>{first}</th><th>件数</th>{head_cols}</tr></thead>'
                f'<tbody>{rows_html}</tbody></table></div>')

    cmp_head = ('<th>方程式 1着</th><th>2着内</th><th>3着内</th><th>AI 1着</th><th>2着内</th><th>3着内</th>')

    def cmp_row(label, t):
        n = t["n"]
        if not n:
            return f'<tr><td class="l">{label}</td><td>0</td><td colspan="6" class="dim">—</td></tr>'
        return (f'<tr><td class="l">{label}</td><td>{n}</td><td><b>{pc(t["w"], n)}</b></td><td>{pc(t["p2"], n)}</td><td>{pc(t["p3"], n)}</td>'
                f'<td><b>{pc(t["aw"], n)}</b></td><td>{pc(t["ap2"], n)}</td><td>{pc(t["ap3"], n)}</td></tr>')

    html = f'<h3 style="font-size:15px;margin:22px 0 2px;">方程式の場合分け分析（{an["n"]}レース）</h3>'
    html += tbl("順位別：方程式で◯位だった選手の成績",
                "方程式の◯位／AIの◯位が、実際に1着・2着内・3着内に入った割合。順位が下がるほど下がっていれば、方程式の並びが機能しています。",
                "順位", "".join(cmp_row(f"{k}位", t) for k, t in an["by_rank"].items()), cmp_head)
    if an.get("by_top"):
        html += tbl("1位の期待値の高さ別（件数がほぼ等しい4区分）",
                    "方程式1位の点数が高いレースほど、1位が来やすいか。右はそのレースのAI本命の成績です。",
                    "1位の期待値", "".join(cmp_row(l, t) for l, t in an["by_top"]), cmp_head)
    if an.get("by_gap"):
        html += tbl("1位と2位の点差別（4区分）", "点差が開くほど1位が堅くなるか。",
                    "1位−2位", "".join(cmp_row(l, t) for l, t in an["by_gap"]), cmp_head)
    if an.get("by_value"):
        rows_v = "".join(
            f'<tr><td class="l">{l}</td><td>{t["n"]}</td><td><b>{pc(t["w"], t["n"])}</b></td><td>{pc(t["p3"], t["n"])}</td></tr>'
            for l, t in an["by_value"])
        html += tbl("選手の期待値別（全選手を5区分）", "順位に関係なく、期待値の絶対値が高い選手がどれだけ来るか。",
                    "期待値", rows_v, '<th>1着</th><th>3着内</th>')
    html += tbl("タグ別（堅い／拮抗）", "方程式の1位が、AIの「堅い」「拮抗」判定のレースでどう働くか。",
                "区分", "".join(cmp_row(l, t) for l, t in an["by_tag"]), cmp_head)
    if an.get("by_gapfix"):
        html += tbl("方程式の点差（固定しきい値）", "2026-10-11時点で「点差5未満は本命が当たりにくい」という観察があり、その前向き検証用です（境界は毎回同じ）。",
                    "1位−2位", "".join(cmp_row(l, t) for l, t in an["by_gapfix"]), cmp_head)
    html += tbl("車立て別", "7車以下と8車以上（9車の重賞など）の比較。",
                "区分", "".join(cmp_row(l, t) for l, t in an["by_cars"]), cmp_head)
    return html


# ---------------------------------------------------------------------------
# 予想成績ページ：統計的に正しい評価の表示（元データは docs/_prediction_log.json と docs/_eval_report.json）
# ---------------------------------------------------------------------------
def _reliability_svg(rows, title):
    """校正グラフ：横=予測確率、縦=実際の1着率。縦線は95%信頼区間、点線は理想（y=x）。"""
    rows = [r for r in rows if r["n"] >= 10]      # 件数が少なすぎる帯は区間が広すぎるのでグラフには描かない（表には出る）
    if not rows:
        return ""
    W, H, L, B, T, R = 340, 300, 38, 32, 14, 12
    top = min(100.0, float(math.ceil(max(max(r["ci_hi"] for r in rows), max(r["pred"] for r in rows)) / 10.0) * 10))
    top = max(top, 20.0)
    xs = lambda v: L + (W - L - R) * v / top
    ys = lambda v: H - B - (H - B - T) * v / top
    g = [f'<line x1="{L}" y1="{ys(0)}" x2="{W - R}" y2="{ys(0)}" stroke="#999"/>',
         f'<line x1="{L}" y1="{ys(0)}" x2="{L}" y2="{ys(top)}" stroke="#999"/>',
         f'<line x1="{xs(0)}" y1="{ys(0)}" x2="{xs(top)}" y2="{ys(top)}" stroke="#bbb" stroke-dasharray="4 3"/>']
    t = 0
    while t <= top:
        g.append(f'<text x="{L - 4}" y="{ys(t) + 3}" font-size="9" text-anchor="end" fill="#666">{t:.0f}</text>')
        g.append(f'<text x="{xs(t)}" y="{H - B + 12}" font-size="9" text-anchor="middle" fill="#666">{t:.0f}</text>')
        t += top / 5 if top / 5 >= 1 else 1
    for r in rows:
        ok = r["ci_contains_pred"]
        col = "#2f6b3a" if ok else "#b5472f"
        x, y = xs(r["pred"]), ys(r["actual"])
        g.append(f'<line x1="{x}" y1="{ys(min(r["ci_lo"], top))}" x2="{x}" y2="{ys(min(r["ci_hi"], top))}" stroke="{col}" stroke-width="2"/>')
        g.append(f'<circle cx="{x}" cy="{y}" r="4" fill="{col}"/>')
        g.append(f'<text x="{x + 6}" y="{y - 5}" font-size="9" fill="#444">n={r["n"]}</text>')
    g.append(f'<text x="{(L + W - R) / 2}" y="{H - 4}" font-size="10" text-anchor="middle" fill="#444">予測確率（%）</text>')
    g.append(f'<text x="10" y="{(T + H - B) / 2}" font-size="10" fill="#444" transform="rotate(-90 10 {(T + H - B) / 2})" text-anchor="middle">実際の1着率（%）</text>')
    return (f'<svg viewBox="0 0 {W} {H}" width="100%" style="max-width:{W}px" role="img" aria-label="{title}">'
            + "".join(g) + '</svg>')


def render_eval_section(rep):
    """予想成績ページに差し込む、確率の質・校正・前向き検証・回収率の欄。rep は evaluation.build_report の結果。"""
    if not rep or not rep.get("n_races"):
        return ('<h2 class="section">確率の質と前向き検証</h2><p class="hp-lead">評価できるレース（締切前に記録され、結果が確定したもの）がまだありません。'
                '回収率・収支は、払戻・オッズをログに保存していないため<b>評価不能</b>です。</p>')
    n = rep["n_races"]
    mf, m0 = rep.get("metrics_final") or {}, rep.get("metrics_pre_buff") or {}
    f3 = lambda v: "—" if v is None else f"{v:.3f}"
    tiles = "".join(
        f'<div class="rs-tile"><div class="rs-label">{a}</div><div class="rs-value">{b}</div><div class="rs-sub">{c}</div></div>'
        for a, b, c in [
            ("Log Loss（小さいほど良い）", f3(mf.get("logloss")), f'ランダム={f3(mf.get("uniform_logloss"))}'),
            ("Brier（小さいほど良い）", f3(mf.get("brier")), "多クラス（全選手の合計）"),
            ("本命の的中（1着）", f'{mf.get("accuracy", 0):.1f}%', f"{n}レース"),
        ])
    html = ('<h2 class="section">確率の質と前向き検証（指標は別々に見ます）</h2>'
            f'<p class="hp-lead">評価期間 {rep["period"][0]} 〜 {rep["period"][1]}、{n}レース。{rep.get("exclusion", "")}。'
            f'<br>的中率・確率の質（Log Loss／Brier／校正）・回収率・収支は<b>別の指標</b>です。的中率が高くても確率が正しい／儲かるとは限りません。</p>'
            f'<div class="rs-tiles">{tiles}</div>'
            f'<div class="rs-tile" style="margin-top:8px;"><div class="rs-label">回収率・収支</div><div class="rs-value">評価不能</div>'
            f'<div class="rs-sub">{rep.get("payout", "")}</div></div>')
    cal = rep.get("calibration_all") or []
    if cal:
        rows = "".join(
            f'<tr><td class="l">{r["lo"]}〜{r["hi"]}%</td><td>{r["n"]}</td><td>{r["pred"]:.1f}%</td><td><b>{r["actual"]:.1f}%</b></td>'
            f'<td>{r["ci_lo"]:.1f}〜{r["ci_hi"]:.1f}%</td>'
            f'<td><span class="{"delta-up" if r["ci_contains_pred"] else "delta-down"}">{r["diff"]:+.1f}pt{"" if r["ci_contains_pred"] else "（区間外）"}</span></td></tr>'
            for r in cal)
        html += ('<h3 style="font-size:14px;margin:16px 0 4px;">校正：全選手の予測1着率と実際（95%信頼区間つき）</h3>'
                 '<p class="kf-note">緑＝予測が信頼区間の中（偶然の範囲）、赤＝区間の外（ズレが偶然では説明しにくい）。縦線が信頼区間、点線が理想です。</p>'
                 + _reliability_svg(cal, "全選手の校正グラフ")
                 + '<div class="ov-scroll"><table class="ov"><thead><tr><th>予測帯</th><th>選手数</th><th>予測平均</th><th>実際の1着率</th><th>95%区間</th><th>差</th></tr></thead>'
                 f'<tbody>{rows}</tbody></table></div>')
    fav = rep.get("favorite_bands") or []
    if fav:
        rows = "".join(
            f'<tr><td class="l">{r["lo"]}〜{r["hi"]}%</td><td>{r["n"]}</td><td>{r["pred"]:.1f}%</td><td><b>{r["actual"]:.1f}%</b></td>'
            f'<td>{r["ci_lo"]:.1f}〜{r["ci_hi"]:.1f}%</td>'
            f'<td><span class="{"delta-up" if r["ci_contains_pred"] else "delta-down"}">{r["diff"]:+.1f}pt{"" if r["ci_contains_pred"] else "（区間外）"}</span></td></tr>'
            for r in fav)
        html += ('<h3 style="font-size:14px;margin:16px 0 4px;">校正：本命の予測1着率の帯別（95%信頼区間つき）</h3>'
                 '<div class="ov-scroll"><table class="ov"><thead><tr><th>本命の予測</th><th>レース数</th><th>予測平均</th><th>実際の1着率</th><th>95%区間</th><th>差</th></tr></thead>'
                 f'<tbody>{rows}</tbody></table></div>')
    wf = rep.get("walk_forward") or {}
    if wf.get("n_test"):
        label = {"uniform": "ランダム（基準）", "current(p0)": "現行AI（バフ前）", "gamma_refit": "絞り込み(γ)を前日までで再学習",
                 "gamma+formula": "γ再学習＋勝利の方程式バフ", "isotonic": "等調回帰で校正（候補）"}
        rows = ""
        for k, v in (wf.get("models") or {}).items():
            d = v.get("logloss_diff_vs_current")
            ci = v.get("diff_ci")
            rows += (f'<tr><td class="l">{label.get(k, k)}</td><td>{v["logloss"]:.4f}</td><td>{v["brier"]:.4f}</td>'
                     f'<td>{"—" if d is None else f"{d:+.4f}"}</td><td>{"—" if not ci else f"{ci[0]:+.4f}〜{ci[1]:+.4f}"}</td>'
                     f'<td class="l">{v.get("verdict", "基準")}</td></tr>')
        html += (f'<h3 style="font-size:14px;margin:16px 0 4px;">前向き検証（日付順ウォークフォワード）</h3>'
                 f'<p class="kf-note">各日、前日までのデータだけで補正を学習し、その日のレースを評価。評価レース {wf["n_test"]}件（{wf["first_test_day"]}以降）。'
                 f'損失の差は現行AIとの差で、負なら改善。区間は日単位ブートストラップの95%区間で、0をまたぐ間は「改善とは言えない」ので本番へは採用しません。</p>'
                 '<div class="ov-scroll"><table class="ov"><thead><tr><th>モデル</th><th>Log Loss</th><th>Brier</th><th>差（Log Loss）</th><th>差の95%区間</th><th>判定</th></tr></thead>'
                 f'<tbody>{rows}</tbody></table></div>')
    else:
        html += (f'<p class="hp-lead">前向き検証は、学習に必要な{60}レース以上が日付をまたいで溜まるまで<b>評価不能</b>です。</p>')
    html += (f'<p class="kf-note">計算根拠：docs/_prediction_log.json（予想・結果の原データ）→ docs/_eval_report.json（この欄の数値）。'
             f'更新 {rep.get("generated", "—")}（JST）。</p>')
    return html


def render_results_header(stats, rep, updated=None):
    """予想成績ページの最上部：集計期間・確定件数・結果待ち・除外・更新日時と、更新が止まっていたときの警告。"""
    ov = stats["overall"]
    ex = stats.get("excluded") or {}
    per = stats.get("period")
    per_txt = f"{per[0]} 〜 {per[1]}" if per else "—"
    upd = (rep or {}).get("generated") or updated or ""
    warn = (f'<div id="rsStale" data-updated="{upd}" style="display:none;background:#fdecea;border:1px solid #b5472f;color:#7a2a1b;'
            f'padding:8px 10px;border-radius:6px;margin:0 0 8px;font-size:13px;">⚠ 最終更新（{upd} JST）から3時間以上たっています。'
            f'自動更新が止まっているか、データ取得に失敗している可能性があります。表示中の成績は古い可能性があります。</div>')
    script = ("<script>(function(){var el=document.getElementById('rsStale');if(!el)return;var u=el.getAttribute('data-updated');"
              "if(!u)return;var t=Date.parse(u.replace(' ','T')+':00+09:00');if(isNaN(t))return;"
              "if(Date.now()-t>3*3600*1000)el.style.display='block';})();</script>")
    return (warn + '<div class="rs-tile" style="margin:0 0 8px;"><div class="rs-label">集計の範囲</div>'
            f'<div style="font-size:13px;line-height:1.8;">期間 <b>{per_txt}</b>／結果確定（評価対象） <b>{ov.get("n", 0)}</b>レース／結果待ち <b>{stats.get("pending_count", 0)}</b>件'
            f'<br>評価から除外：締切後に記録 {ex.get("late", 0)}件・着順不足（中止/欠場/解析失敗） {ex.get("short", 0)}件・着順が壊れていて結果を取り直し中 {ex.get("bad_order", 0)}件'
            f'／記録時刻なしの旧ログ（含めています） {ex.get("no_time", 0)}件'
            f'<br>最終更新 {upd or "—"}（JST）。同着は着順の数字だけでは判別できないため、現在は評価不能として扱っていません。</div></div>' + script)


def render_recent_table(stats, limit=100):
    """直近の答え合わせ（予想時刻・本命・予測確率・結果・3連単・オッズ取得可否・的中判定）。日付・競輪場・車立てで絞り込める。"""
    rows, venues, dates = "", {}, set()
    for e in stats["recent"][:limit]:
        fin = e["result"]["finish_order"]
        top = e["order"][0]
        mark = "◎" if fin[0] == top else ("○" if top in fin[:3] else "×")
        venues[e["venue"]] = VENUE_NAMES.get(e["venue"], e["venue"])
        dates.add(e["date"])
        n_cars = e.get("n_cars") or len(e["order"])
        prob = next((p for c, p, *_ in (e.get("probs") or []) if c == top), None)
        tri = e["trifecta"] or []
        tri_txt = "-".join(map(str, tri[0])) if tri else "—"
        hit = any(t == fin[:3] for t in tri[:5])
        rec = (e.get("rec_at") or "—")[5:]
        rows += (f'<tr data-v="{e["venue"]}" data-d="{e["date"]}" data-c="{"8" if n_cars >= 8 else "7"}">'
                 f'<td class="l">{e["date"][5:]} {VENUE_NAMES.get(e["venue"], e["venue"])} {e["race_no"]}R</td><td>{rec}</td>'
                 f'<td>{top}{"" if prob is None else f"<br><span class=dim>{prob:.0f}%</span>"}</td>'
                 f'<td><b class="{"delta-up" if mark != "×" else "delta-down"}">{mark}</b></td>'
                 f'<td>{"-".join(map(str, fin[:3]))}</td><td>{tri_txt}{" 的中" if hit else ""}<br><span class="dim">上位5点{"的中" if hit else "外れ"}</span></td>'
                 f'<td class="dim">取得なし</td></tr>')
    if not rows:
        return ""
    vopt = "".join(f'<option value="{k}">{v}</option>' for k, v in sorted(venues.items(), key=lambda kv: kv[1]))
    dopt = "".join(f'<option value="{d}">{d}</option>' for d in sorted(dates, reverse=True))
    script = ("<script>(function(){var t=document.getElementById('rcTbl');if(!t)return;var f=['rcV','rcD','rcC'].map(function(i){return document.getElementById(i);});"
              "function ap(){var v=f[0].value,d=f[1].value,c=f[2].value,n=0;[].slice.call(t.querySelectorAll('tbody tr')).forEach(function(r){"
              "var ok=(!v||r.dataset.v===v)&&(!d||r.dataset.d===d)&&(!c||r.dataset.c===c);r.style.display=ok?'':'none';if(ok)n++;});"
              "var m=document.getElementById('rcN');if(m)m.textContent=n;}f.forEach(function(x){x.addEventListener('change',ap);});})();</script>")
    return (f'<h2 class="section">直近の答え合わせ（新しい順・最大{limit}件）</h2>'
            '<p class="hp-lead">◎＝本命が1着、○＝本命が3着以内、×＝圏外。件数が少ない絞り込みでは割合を判断しないでください。'
            'オッズは現在保存していないため「取得なし」です（回収率は評価不能）。</p>'
            '<div class="pv-row" style="display:flex;gap:8px;flex-wrap:wrap;margin:6px 0;">'
            f'<label>日付 <select id="rcD"><option value="">すべて</option>{dopt}</select></label>'
            f'<label>競輪場 <select id="rcV"><option value="">すべて</option>{vopt}</select></label>'
            '<label>車立て <select id="rcC"><option value="">すべて</option><option value="7">7車以下</option><option value="8">8車以上</option></select></label>'
            f'<span class="dim">表示 <b id="rcN">{len(stats["recent"][:limit])}</b>件</span></div>'
            '<div class="ov-scroll"><table class="ov" id="rcTbl"><thead><tr><th>レース</th><th>予想時刻</th><th>本命(予測)</th><th>結果</th><th>確定(1-2-3着)</th><th>予想の3連単1位／上位5点</th><th>オッズ</th></tr></thead>'
            f'<tbody>{rows}</tbody></table></div>' + script)


# ---------------------------------------------------------------- JRAと同じ形のトップページ(11/21)
def _mkt_share(result):
    """3連単オッズから、各車の1着の取り分(=人気の1着率)"""
    t = result.get("tri_odds") or {}
    tot = sum(1 / o for o in t.values() if o and o > 1)
    if not tot:
        return {}
    out = {}
    for k, o in t.items():
        if o and o > 1:
            out[k[0]] = out.get(k[0], 0) + 1 / o / tot
    return out


def _value_tag(ratio):
    if ratio is None:
        return ""
    if ratio >= 1.3:
        return '<span class="vt vt-big">妙味大</span>'
    if ratio >= 1.15:
        return '<span class="vt vt-ok">妙味あり</span>'
    if ratio <= 0.8:
        return '<span class="vt vt-bad">過剰人気</span>'
    return '<span class="vt vt-mid">妥当</span>'


# ---- AIの買い目(11/24)。3連単「1着は全員、2・3着を固める」。
# 2025・2026年の7車立て(F1・F2・ガールズ以外)約2万5千レースで、AIは採点する年を学習していない数字:
#   回収率重視 = 全員 → AI1〜2位 → 3着内率1〜4位(30点)・合成4倍以上のときだけ → 的中17〜19%・回収率115%/104%
#   的中重視   = 全員 → AI1〜2位 → 人気1〜5位(40点)・合成3倍以上のときだけ   → 的中22〜23%・回収率96%/94%
NEW_BETS = [
    # 11/26: 7車立ての3連単フォーメーションを総当たり(一般戦 約24万通り・ガールズ 約20万通り、2025/2026の両方)。
    # 両方の年で100%を超え、10万円を超える配当を10万円で頭打ちにしても100%を超えたものだけ。どちらも「本命を2着に固定」する形。
    dict(key="hon2", seg="ippan", name="本命2着", first=("all",), second=("M", 0, 1), third=("Q", 0, 3), cmin=15.0,
         note="過去(7車・F1/F2) 的中5〜6%・回収率225〜261%(10万で頭打ち146〜155%)"),
    dict(key="gir", seg="girls", name="ガールズ", first=("M", 0, 5), second=("A", 0, 1), third=("M", 0, 4), cmin=4.0,
         note="過去(ガールズ7車) 的中10〜11%・回収率107〜121%(10万で頭打ち103〜111%)"),
    # 11/26: 1点2倍(または3倍)未満の目は買わない前提で、全券種のフォーメーションを総当たり(約345万通り)。
    # 両方の年で100%超えだが、総当たりの中の上位なので偶然の可能性が高い → 「参考・検証中」で実績を見る。
    dict(key="sw", seg="S", bt="ワイド", ref=True, name="S級ワイド", first=("M", 0, 3), second=("A", 1, 3), cmin=4.0, th=3.0,
         note="参考・検証中 過去(S級7車) 的中20%・回収率120%/107%(1点3倍未満は買わない)"),
    dict(key="cw", seg="chal_day", bt="ワイド", ref=True, name="チャレンジワイド", first=("M", 0, 1), second=("Q", 1, 4), cmin=4.0, th=3.0,
         note="参考・検証中 過去(チャレンジ7車・日中/ナイター) 的中18%・回収率106%/104%(1点3倍未満は買わない)"),
    dict(key="c3", seg="chal", bt="3連単", ref=True, name="チャレンジ3連単", first=("Q", 0, 3), second=("M", 0, 4), third=("M", 1, 3), cmin=6.0, th=2.0,
         note="参考・検証中 過去(チャレンジ7車) 的中12%・回収率148%/106%(10万で頭打ち113%/106%、1点2倍未満は買わない)"),
]
_SET_NAME = {"A": "AI", "Q": "3着内率", "M": "人気"}


def _set_label(spec):
    if spec[0] == "all":
        return "全員"
    s, a, b = spec
    return f"{_SET_NAME[s]}{a + 1}位" if b - a == 1 else f"{_SET_NAME[s]}{a + 1}〜{b}位"


def _segs(info, girls):
    """買い方の区分: girls / ippan(ガールズ以外すべて) / S / chal / chal_day(チャレンジの日中・ナイター)"""
    if girls:
        return {"girls"}
    t = (info.get("title") or "").replace("Ｓ", "S")
    sg = {"ippan"}
    if t.startswith("S級"):
        sg.add("S")
    if "チャレンジ" in t:
        sg.add("chal")
        try:
            h = int(str(info.get("deadline") or "").split(":")[0])
            if 3 <= h < 21:
                sg.add("chal_day")
        except ValueError:
            pass
    return sg


def new_bets(info, result):
    """[{name, fst, sec, thd, tickets, n, comp, buy, note, verified}]。オッズが無いときは comp=None。
    7車立てのガールズはガールズの買い方、それ以外は本命2着(7車立て以外は参考)。S級・チャレンジは参考の買い方も"""
    if not result or not result.get("rows"):
        return []
    rows = result["rows"]
    aip = honmei_tags.ai_probs(rows)
    cars = [r["car"] for r in rows]
    A = sorted(cars, key=lambda c: -aip.get(c, 0))
    Q = sorted(cars, key=lambda c: -float(next(r.get("place_rate") or 0 for r in rows if r["car"] == c)))
    ms = _mkt_share(result)
    M = sorted(ms, key=lambda c: -ms[c]) if ms else []
    src = dict(A=A, Q=Q, M=M)
    girls = _is_girls(rows, info.get("title") or "")
    segs = _segs(info, girls)
    out = []
    for b in NEW_BETS:
        if b["seg"] not in segs:
            continue
        bt = b.get("bt", "3連単")
        od = (result.get("wide_odds") if bt == "ワイド" else result.get("tri_odds")) or {}
        verified = len(rows) == 7
        pick = lambda spec: cars if spec[0] == "all" else src[spec[0]][spec[1]:spec[2]]
        fst, sec = pick(b["first"]), pick(b["second"])
        thd = pick(b["third"]) if b.get("third") else None
        if not (fst and sec and (thd or bt == "ワイド")):
            out.append(dict(b, bt=bt, fst=fst, sec=sec, thd=thd, tickets=[], n=0, comp=None, buy=False, verified=verified))
            continue
        if bt == "ワイド":
            tk = sorted({tuple(sorted((a, x))) for a in fst for x in sec if a != x})
        else:
            tk = [(a, x, y) for a in fst for x in sec for y in thd if len({a, x, y}) == 3]
        th = b.get("th", 0)
        if od and th:   # 1点のオッズが th 倍未満の目は買わない
            tk = [k for k in tk if (od.get(k) or 0) >= th]
        inv = sum(1 / od[k] for k in tk if od.get(k) and od[k] > 1)
        comp = (1 / inv) if inv else (0.0 if od else None)
        out.append(dict(b, bt=bt, fst=fst, sec=sec, thd=thd, tickets=tk, n=len(tk), comp=comp,
                        buy=bool(comp and comp >= b["cmin"] and verified), verified=verified))
    acls = bool(re.search(r"[AＡ]級", str(info.get("title") or "") + str(info.get("class") or "")))
    for ev in (hk_bet(result), ev_bet(result, acls=acls), ev_bet(result, 0.9, 1.0, "ev9", acls=acls), ev_bet(result, acls=acls, key="eva")):
        if ev:
            out.append(ev)
    return out


# 12/1: 期待値(サイトの3連単の当たる率×オッズ)が1.0以上で、オッズ10〜30倍の目だけ買う。
# 過去約5万レース(1着率1〜3位が頭・最終オッズ): 2025 回収119%/102%(10〜20倍/20〜30倍)・2026 120%/110%、約4か月ごと6期間すべて100%超え。
# ただし過去は最終オッズでの計算。買うときは締切前のオッズなので、締切前の判定で記録して実際に100%を超えるか確かめる(検証中)。
# 12/1夕: 0.9〜1.0も「ev9」として別に出して記録(過去 回収 0.9〜0.95: 85%/91%、0.95〜1.0: 90%/99%)
# 12/1夜: 20〜30倍をやめて20倍未満に(2025で条件を探して2026で確認):
#   期待値1以上・20倍未満・頭1〜3位        2025 120%・2026 117%(約2点/日)
#   うちA級・頭が1着率1〜2位(◎・key=eva)  2025 144%・2026 145%(約1点/日、約3か月ごと8期間すべて112%以上)
#   期待値0.9〜1・20倍未満                 2025 88%・2026 99%
EV_MIN, EV_OLO, EV_OHI = 1.0, 0.0, 20.0


def ev_bet(result, lo=EV_MIN, hi=99.0, key="ev", acls=False):
    jt, od = (result or {}).get("tri_joint"), (result or {}).get("tri_odds")
    if not jt:
        return None
    p1 = {}
    for k, p in jt.items():
        p1[k[0]] = p1.get(k[0], 0) + p
    heads = sorted(p1, key=lambda c: -p1[c])[:3]
    if key == "eva" and not acls:
        return None
    base = dict(key=key, name={"ev": "期待値1以上", "ev9": "期待値0.9〜1", "eva": "期待値1以上◎"}[key], bt="3連単", first=("all",), second=("all",), third=("all",), fst=[], sec=[], thd=[], cmin=0.0,
                verified=True, note="")
    if not od:
        return dict(base, tickets=[], tk_ev=[], n=0, comp=None, buy=False)
    hs = heads[:2] if key == "eva" else heads
    tk = sorted([(k, jt[k] * od[k]) for k in jt if k[0] in hs and od.get(k) and EV_OLO <= od[k] < EV_OHI and lo <= jt[k] * od[k] < hi],
                key=lambda z: -z[1])
    inv = sum(1 / od[k] for k, _ in tk)
    star = [bool(acls and k[0] in heads[:2]) for k, _ in tk]   # ◎ = A級で頭が1着率1〜2位
    return dict(base, tickets=[k for k, _ in tk], tk_ev=[(round(e, 3), od[k]) for k, e in tk], tk_star=star, n=len(tk),
                comp=(1 / inv) if inv else 0.0, buy=bool(tk))


def hk_bet(result):
    """12/1: 本命3点・穴2点。1着率1〜3位が頭の3連単から、10倍未満を期待値の高い順に最大3点、10〜30倍を期待値の高い順に2点。
    過去約5万レース(最終オッズ): 平均3.4点・的中27〜29%(本命の目で18〜20%)・回収80〜81%。的中重視で、回収は100%に届かない"""
    jt, od = (result or {}).get("tri_joint"), (result or {}).get("tri_odds")
    if not jt:
        return None
    p1 = {}
    for k, p in jt.items():
        p1[k[0]] = p1.get(k[0], 0) + p
    heads = sorted(p1, key=lambda c: -p1[c])[:3]
    base = dict(key="hk", name="本命3・穴2", bt="3連単", first=("all",), second=("all",), third=("all",), fst=[], sec=[], thd=[], cmin=0.0,
                verified=True, note="")
    if not od:
        return dict(base, tickets=[], tk_ev=[], n=0, comp=None, buy=False, n_hon=0)
    L = [(k, jt[k] * od[k], od[k]) for k in jt if k[0] in heads and od.get(k)]
    hon = sorted([z for z in L if z[2] < 10], key=lambda z: -z[1])[:3]
    ana = sorted([z for z in L if 10 <= z[2] < 30], key=lambda z: -z[1])[:2]
    tk = hon + ana
    inv = sum(1 / z[2] for z in tk)
    return dict(base, tickets=[z[0] for z in tk], tk_ev=[(round(z[1], 3), z[2]) for z in tk], n=len(tk), n_hon=len(hon),
                comp=(1 / inv) if inv else 0.0, buy=bool(tk))


def _hk_html(b):
    if b["comp"] is None:
        body = '<span class="nb-st wait">オッズ待ち</span>'
    else:
        it = lambda k, e, o: (f'<b>{"-".join(map(str, k))}</b> <small>{o:.1f}倍・期待値<span class="{"evg" if e >= 0.9 else ""}">{e:.2f}</span></small>')
        z = list(zip(b["tickets"], b["tk_ev"]))
        hon, ana = z[:b["n_hon"]], z[b["n_hon"]:]
        body = ('<span class="hk-l">本命</span> ' + ("　".join(it(k, e, o) for k, (e, o) in hon) or "—")
                + '<br><span class="hk-l ana">穴</span> ' + ("　".join(it(k, e, o) for k, (e, o) in ana) or "—")
                + f'<br><small>{b["n"]}点・合成{b["comp"]:.1f}倍</small>')
    return (f'<div class="nb nb-hk"><span class="nb-name">本命3・穴2</span> 3連単<br>{body}'
            f'<div class="nb-note">1着率1〜3位が頭。10倍未満を期待値の高い順に最大3点、10〜30倍を2点。過去は的中27〜29%・回収80〜81%(的中重視・100%には届かない)。'
            f'緑の期待値は0.9以上</div></div>')


def _ev_html(b):
    if b["comp"] is None:
        body = '<span class="nb-st wait">オッズ待ち</span>'
    elif not b["n"]:
        body = '<span class="nb-st skip">なし</span>'
    else:
        st = b.get("tk_star") or [False] * b["n"]
        body = "　".join(f'{"<b class=evs>◎</b>" if sr else ""}<b>{"-".join(map(str, k))}</b> <small>{o:.1f}倍・期待値{e:.2f}</small>'
                         for k, (e, o), sr in zip(b["tickets"], b["tk_ev"], st))
        body = f'<span class="nb-st buy">あり</span> {body}'
    note = ("1着率1〜3位が頭・20倍未満で、当たる率×オッズが1以上の目・1点ずつ。過去は回収117〜120%。"
            "◎はA級で頭が1着率1〜2位の目で、過去は回収144〜145%(どちらも最終オッズで計算)。締切前のオッズで記録して確かめ中"
            if b["key"] == "ev" else "同じ条件(20倍未満)で期待値0.9〜1の目。過去は回収88〜99%(最終オッズで計算)。記録して確かめ中")
    return (f'<div class="nb nb-{b["key"]}"><span class="nb-name">{b["name"]}</span> 3連単 {body}'
            f'<div class="nb-note">{note}</div></div>')


def _bet_short(x):
    j = lambda v: "・".join(map(str, v))
    if x.get("key") in ("ev", "ev9", "hk", "eva"):
        return "3連単 " + " ".join("-".join(map(str, k)) for k in x["tickets"])
    f1 = "全員" if x["first"][0] == "all" else j(x["fst"])
    if x.get("bt") == "ワイド":
        return "ワイド " + " ".join(f"{a}-{b}" for a, b in x["tickets"])
    return f'{f1}→{j(x["sec"])}→{j(x["thd"])}'


def _bets_html(bets, cls="nbets"):
    bets = [b for b in bets if not b.get("ref")]   # 11/28 シンプルに: 参考(検証中)の買い方はカードに出さない(成績の記録は続ける)
    if not bets:
        return ""
    lis = ""
    for b in bets:
        if b["key"] == "eva":   # 「期待値1以上」の◎の分。記録用で、表示は期待値1以上の行の◎
            continue
        if b["key"] == "hk":
            lis += _hk_html(b)
            continue
        if b["key"] in ("ev", "ev9"):
            lis += _ev_html(b)
            continue
        j = lambda x: "・".join(map(str, x))
        f1 = "全員" if b["first"][0] == "all" else f'<b>{j(b["fst"])}</b>'
        wide = b.get("bt") == "ワイド"
        lab = (f'{_set_label(b["first"])} − {_set_label(b["second"])}' if wide else
               f'{_set_label(b["first"])}→{_set_label(b["second"])}→{_set_label(b["third"])}')
        if wide:
            form = (f'{f1} − <b>{j(b["sec"])}</b>' + (f' <small>({" ".join(f"{x}-{y}" for x, y in b["tickets"])})</small>' if b["tickets"] else "")
                    if b["sec"] and b["fst"] else f'{lab} (オッズ待ち)')
        else:
            form = (f'{f1} → <b>{j(b["sec"])}</b> → <b>{j(b["thd"])}</b>' if b["thd"] and b["sec"] and b["fst"] else f'{lab} (オッズ待ち)')
        if b["comp"] is None:
            st = '<span class="nb-st wait">オッズ待ち</span>'
        elif b["buy"] and b.get("ref"):
            st = f'<span class="nb-st skip">条件一致</span> 合成{b["comp"]:.1f}倍<small>(検証中・買い推奨ではありません)</small>'
        elif b["buy"]:
            st = f'<span class="nb-st buy">買い</span> 合成{b["comp"]:.1f}倍'
        else:
            st = f'<span class="nb-st skip">見送り</span> 合成{b["comp"]:.1f}倍<small>(条件{b["cmin"]:.0f}倍以上)</small>'
        if b["comp"] is not None and not b["n"]:
            st = f'<span class="nb-st skip">見送り</span><small>(1点{b["th"]:.0f}倍以上の目なし)</small>'
        lis += (f'<div class="nb nb-{b["key"]}{" nb-ref" if b.get("ref") else ""}"><span class="nb-name">{b["name"]}</span> {b.get("bt", "3連単")} {form} '
                f'<small>{b["n"]}点</small>　{st}'
                f'<div class="nb-note">{lab}・{b["note"]}</div></div>')
    note = "" if all(b["verified"] for b in bets) else '<div class="nb-note">※検証は7車立てだけ。このレースは買い対象外(参考)</div>'
    return f'<div class="{cls}">{lis}{note}</div>'


NB_CSS = """
  .nbets { margin: 6px 14px 4px; font-size: .82rem; line-height: 1.6; }
  .nbets .nb { padding: 3px 0; border-top: 1px dashed #E2D8C3; }
  .nbets .nb:first-child { border-top: none; }
  .nbets .nb-name { display: inline-block; font-weight: 700; color: #1F4D3A; margin-right: 4px; }
  .nbets .nb-teki .nb-name, .nbets .nb-girt .nb-name { color: #8A5A00; }
  .nbets .nb-ref .nb-name { color: #5B6B8A; }
  .nbets .hk-l { display: inline-block; min-width: 2.6em; font-weight: 700; color: #1F4D3A; } .nbets .hk-l.ana { color: #C0392B; }
  td.pct .bh { display: inline-block; margin-top: 2px; padding: 0 6px; border-radius: 3px; font-size: .68rem; font-weight: 700; }
  td.pct .bh-buy { background: #1F7A3A; color: #fff; } td.pct .bh-skip { background: #E3DED4; color: #8A7F6E; }
  .nbets .evg { color: #1F7A3A; font-weight: 700; } .nbets .evs { color: #C0392B; margin-right: 2px; }
  .res-line { margin: 4px 0 6px; padding: 6px 10px; background: #F3EEDC; border-radius: 8px; font-size: .85rem; display: flex; flex-wrap: wrap; align-items: center; gap: 4px 6px; }
  .res-line .carx { display: inline-flex; width: 22px; height: 22px; align-items: center; justify-content: center; border-radius: 4px; font-weight: 700; font-size: .8rem; border: 1px solid #0002; }
  .res-line .rs-bets { margin-left: 6px; font-size: .78rem; } .rs-hit { color: #2E7D46; } .rs-miss { color: #9a9286; }
  .ana-line { margin: 6px 0 0; font-size: .82rem; }
  .ana-line .ana-hd { display: flex; align-items: baseline; gap: 6px; margin-bottom: 2px; }
  .ana-line .ana-it { display: flex; align-items: center; gap: 6px; padding: 2px 0; white-space: nowrap; }
  .ana-line b { color: #8A5A00; } .ana-line .a1 { font-weight: 700; } .ana-line small { color: var(--ink-soft); font-size: .7rem; }
  .ana-line .carx { display: inline-flex; width: 20px; height: 20px; align-items: center; justify-content: center; border-radius: 4px; font-weight: 700; font-size: .75rem; border: 1px solid #0002; }
  .nbets .nb-ref .nb-name::after { content: "参考"; margin-left: 4px; padding: 0 4px; border: 1px solid #5B6B8A; border-radius: 3px; font-size: .68rem; font-weight: 400; }
  .nb-st { display: inline-block; padding: 0 6px; border-radius: 4px; font-weight: 700; font-size: .78rem; }
  .nb-st.buy { background: #C0392B; color: #fff; }
  .nb-st.skip { background: #EEE8DA; color: #7A6F5E; }
  .nb-st.wait { background: #EEE8DA; color: #7A6F5E; }
  .nbets small { color: #8A7F6E; }
  .nb-note { font-size: .72rem; color: #8A7F6E; }
  td.pct.ca-up { background: #FDECEA; } td.pct.ca-up b { color: #C0392B; }
  td.pct.ca-down { background: #E8F0FA; } td.pct.ca-down b { color: #1E5FA8; }
  .ana-line .ab { display: inline-block; min-width: 4.4em; text-align: center; padding: 0 4px; border-radius: 3px; font-size: .68rem; font-weight: 700; color: #fff; }
  .ana-line .ab-up { background: #C0392B; } .ana-line .ab-dn { background: #1E5FA8; }
  .ana-line .a1.ca-up { color: #C0392B; } .ana-line .a1.ca-down { color: #1E5FA8; }
  .ca-legend { font-size: .72rem; color: #8A7F6E; margin: 2px 14px 6px; }
  .ca-legend .u { color: #C0392B; font-weight: 700; } .ca-legend .d { color: #1E5FA8; font-weight: 700; }
"""


_PRINT_STYLE += NB_CSS.replace("  .nbets {", "  .pv-card .nbets {") + """
  .pv-nb { font-size:11px; margin:1px 0; line-height:1.45; } .pv-nb .nb { padding:0; }
  .pv-nb .nb-st { font-size:10px; } .pv-nb .nb-note { font-size:9.5px; }
"""


def _tri_hit_plan(result):
    """3連単 的中重視: 1着率10%以上の選手を頭に、来る確率の高い順に合成2倍まで(最大20点)。オッズが無いときは None"""
    jt, od = result.get("tri_joint"), result.get("tri_odds")
    if not jt or not od:
        return None
    p1 = {}
    for (a, b, c), p in jt.items():
        p1[a] = p1.get(a, 0) + p
    base = [c for c, v in p1.items() if v >= 0.10]
    cand = sorted(((k, p, od.get(k)) for k, p in jt.items() if k[0] in base and od.get(k)), key=lambda x: -x[1])
    buy, inv = [], 0.0
    for k, p, o in cand:
        if 1 / (inv + 1 / o) < 2 or len(buy) >= BUY_MAX:
            break
        buy.append((k, p, o))
        inv += 1 / o
    if not buy:
        return None
    return dict(base=sorted(base, key=lambda c: -p1[c]), buy=buy, p=sum(x[1] for x in buy), comp=1 / inv)


def _hit_lines(info, result):
    """JRAと同じ: 的中率重視(ワイド・2車複・3連複)と3連単の的中重視の行"""
    out = ""
    h = info.get("hit") or {}
    if h.get("items"):
        parts = " ／ ".join(f'{bt} {t} <span class="hp">{p:.0%}</span>' for bt, t, p in h["items"])
        out += f'<p class="hitline">的中率重視: {parts}</p>'
    tp = _tri_hit_plan(result) if result else None
    if tp:
        tk = " / ".join("-".join(map(str, k)) for k, _, _ in tp["buy"][:12]) + (" …" if len(tp["buy"]) > 12 else "")
        out += (f'<p class="trioline">3連単 的中重視({"・".join(map(str, tp["base"]))}が頭・{len(tp["buy"])}点・'
                f'的中約{tp["p"]:.0%}・合成{tp["comp"]:.1f}倍・過去の回収率76%): <b>{tk}</b></p>')
    return out


_RES = {}   # (会場, レース番号) -> {"combo": "3-1-5", "pay": 12340}  (render_jra_index で _nb_log.json から読む)


def _load_res(date):
    global _RES
    _RES = {}
    try:
        import os as _os
        d = json.load(open(_os.path.join(_os.path.dirname(__file__), "..", "docs", "_nb_log.json"), encoding="utf-8"))
        for e in d.values():
            if e.get("date") == date.isoformat() and (e.get("res") or {}).get("combo"):
                _RES[(e["venue"], int(e["race_no"]))] = e["res"]
    except Exception as ex:  # noqa: BLE001
        print(f"[WARN] 結果の読み込みに失敗: {ex}")


def _res_line(info, bets):
    r = _RES.get((info["venue"], int(info["race_no"])))
    if not r:
        return ""
    combo = r["combo"]
    cars = "".join(f'<span class="carx" style="background:{CAR_COLORS.get(int(c), ("#888", "#fff"))[0]};color:{CAR_COLORS.get(int(c), ("#888", "#fff"))[1]}">{c}</span>'
                   for c in combo.split("-"))
    hits = []
    for b in bets or []:
        if b.get("ref") or not b.get("buy"):
            continue
        tk = {"-".join(map(str, t)) for t in b.get("tickets") or []}
        hits.append(f'{b["name"]} <b class="{"rs-hit" if combo in tk else "rs-miss"}">{"的中" if combo in tk else "外れ"}</b>')
    return (f'<p class="res-line"><b>結果</b> {cars} 3連単 <b>{r["pay"]:,}円</b>'
            + (f'<span class="rs-bets">{"　".join(hits)}</span>' if hits else "") + '</p>')


JST = ZoneInfo("Asia/Tokyo")
_LOCK_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "docs", "_label_lock.json")
_LOCK = None
LOCK_MIN = 15   # 12/5: 締切15分前の判定で「おすすめの頭」「買わなくていい」を固定(直前のオッズの動きで変わって買えないため)


def _lock_store():
    global _LOCK
    if _LOCK is None:
        try:
            with open(_LOCK_PATH, encoding="utf-8") as f:
                _LOCK = json.load(f)
        except (OSError, ValueError):
            _LOCK = {}
        cut = (datetime.date.today() - datetime.timedelta(days=3)).isoformat()
        _LOCK = {k: v for k, v in _LOCK.items() if k[:10] >= cut}
    return _LOCK


def _head_labels(result, shown, info=None):
    """(おすすめの頭, {買わなくていいの車}) 。shown は {車: 1着率%}。1着率10%以上の選手だけ。
    info を渡すと、締切LOCK_MIN分前を過ぎた最初の判定を docs/_label_lock.json に残し、それ以降はその判定を返す"""
    key = None
    info = None   # 12/5: 固定はやめた(直前のオッズで判定したほうが当たるため)。オッズの更新を2分おきにして直前まで追う
    if info:
        try:
            now = datetime.datetime.now(JST)
            h, m = map(int, str(info.get("deadline") or "").split(":")[:2])
            dl = now.replace(hour=0, minute=0, second=0, microsecond=0) + datetime.timedelta(hours=h, minutes=m)
            key = f'{now.date().isoformat()}_{info["venue"]}_{int(info["race_no"])}'
            st = _lock_store()
            if key in st:
                v = st[key]
                return v.get("best"), set(v.get("skip") or [])
            if now < dl - datetime.timedelta(minutes=LOCK_MIN):
                key = None   # まだ固定しない
        except (ValueError, KeyError, TypeError):
            key = None
    ev = {c: _head_ev(result, c) for c, v in shown.items() if v >= 10}
    ev = {c: v for c, v in ev.items() if v is not None}
    skip = {c for c, v in ev.items() if v <= 0.70}
    ok = {c: v for c, v in ev.items() if c not in skip}
    best = max(ok, key=ok.get) if ok else None
    if key and ev:
        st = _lock_store()
        st[key] = {"best": best, "skip": sorted(skip), "at": datetime.datetime.now(JST).strftime("%H:%M")}
        try:
            with open(_LOCK_PATH, "w", encoding="utf-8") as f:
                json.dump(st, f, ensure_ascii=False)
        except OSError:
            pass
    return best, skip


def _label_locked(info):
    try:
        return f'{datetime.datetime.now(JST).date().isoformat()}_{info["venue"]}_{int(info["race_no"])}' in _lock_store()
    except (KeyError, TypeError, ValueError):
        return False


def _head_ev(result, h, cap=3.0, mx=20):
    """その選手を頭にした合成cap倍の買い目(当たる率の高い順・入れると合成を切る目は飛ばす・最大mx点)の期待値の平均"""
    jt, od = (result or {}).get("tri_joint"), (result or {}).get("tri_odds")
    if not jt or not od:
        return None
    L = sorted([(k, p) for k, p in jt.items() if k[0] == h and od.get(k)], key=lambda z: -z[1])
    inv, ev = 0.0, []
    for k, p in L:
        if len(ev) >= mx:
            break
        o = od[k]
        if 1 / (inv + 1 / o) < cap:
            continue
        inv += 1 / o
        ev.append(p * o)
    return sum(ev) / len(ev) if ev else None


def _fav_risk(result, shown):
    """12/6夜: 1着率1位が来なさそうかの目印(AIの数字だけ)。→ ("強"|"注意"|None, 1位の車)
    強: 1位の1着率30%未満、または2位との差5%以内、または「1着率÷2連対率」0.55未満 → 過去約5万レース(2025/2026)で1位の1着率31〜32%(全体49%)・約16%のレース
    注意: 40%未満、または差10%以内、または÷2連対率0.60未満 → 1着率36%・約22%のレース。それ以外は58%"""
    if not shown or len(shown) < 2:
        return None, None
    o = sorted(shown, key=lambda c: -shown[c]); t = o[0]; top = shown[t] / 100; gap = (shown[t] - shown[o[1]]) / 100
    conv = 1.0
    jt = (result or {}).get("tri_joint")
    if jt:
        p1 = sum(p for k, p in jt.items() if k[0] == t); p2 = p1 + sum(p for k, p in jt.items() if k[1] == t)
        conv = p1 / p2 if p2 > 0 else 1.0
    if top < 0.30 or gap <= 0.05 or conv < 0.55:
        return "強", t
    if top < 0.40 or gap <= 0.10 or conv < 0.60:
        return "注意", t
    return None, t

def _alloc_heads(result, shown, cap=3.0, mx=20):
    """12/6: 1着率10%以上の選手を全部頭にして、当たる率の高い順に合成cap倍を切らないところまで入れる(最大mx点)。
    → {車: 点数}, 買い目, 的中見込み。オッズが安い頭は自然に点数が0〜少なくなる(「買わなくていい」の代わり)。
    過去約5万レース(2025/2026): 平均5.5点・的中25%・回収69〜71%。頭を絞る/期待値順にしても的中・回収はほぼ同じだった"""
    jt, od = (result or {}).get("tri_joint"), (result or {}).get("tri_odds")
    if not jt or not od:
        return None
    heads = {c for c, v in shown.items() if v >= 15}   # 12/6夜: 10%→15%。過去約5万レースで頭は平均2.9人→2.2人、的中25%は同じ、回収69〜71%→71%
    L = sorted([(k, p) for k, p in jt.items() if k[0] in heads and od.get(k)], key=lambda z: -z[1])
    inv, tk = 0.0, []
    for k, p in L:
        if len(tk) >= mx:
            break
        o = od[k]
        if 1 / (inv + 1 / o) < cap:
            continue
        inv += 1 / o
        tk.append(k)
    cnt = {c: sum(1 for k in tk if k[0] == c) for c in heads}
    return cnt, tk, sum(jt[k] for k in tk), (1 / inv if inv else None)


def _man_bets(result, n=10):
    """12/6: 万車狙い。1万円以上つく目(3連単100倍以上)だけを、AIの当たる率の高い順にn点。
    AIの万車率 = 1万円以上つく目のAI確率の合計(過去約5万レースで実際の万車率とほぼ一致: 66%と出して64〜70%)。
    万車率40%以上のレースで10点: 的中7%前後・回収77〜81%(それ以外のレースは65〜70%)"""
    jt, od = (result or {}).get("tri_joint"), (result or {}).get("tri_odds")
    if not jt or not od:
        return None
    big = sorted([(k, p) for k, p in jt.items() if (od.get(k) or 0) >= 100], key=lambda z: -z[1])
    return sum(p for _, p in big), [(k, p, od[k]) for k, p in big[:n]]


def _ana_line(result):
    """穴を買うならここから(11/29): 3連単が100倍以上(万車)で決まるとしたら、各選手が3着以内に入る率(オッズから)。上位3人。
    2025〜2026年の万車1万4千レースで、表示の率と実際がほぼ一致。1位の選手は57%で3着以内(人気1位52%・AI1位50%より高い)。
    万車レースだけで学習したモデル(ライン・脚質・AI・コメント込み)も試したが、この率を超えなかった"""
    tri = (result or {}).get("tri_odds") or {}
    if len(tri) < 30:
        return ""
    from wt_manshaken import BETA
    w = {k: (1 / o) ** BETA for k, o in tri.items() if o}
    tot = sum(v for k, v in w.items() if tri[k] >= 100)
    if not tot:
        return ""
    p, p1 = {}, {}
    for k, v in w.items():
        if tri[k] >= 100:
            p1[k[0]] = p1.get(k[0], 0) + v / tot
            for c in k:
                p[c] = p.get(c, 0) + v / tot
    top = sorted(p, key=lambda c: -p[c])[:3]
    import card_adj
    ca = result.get("card_adj") or {}
    if ca:   # 出走表の補正(11/30)を1着にも掛ける
        q = {c: v * (ca.get(c) or {}).get("r", 1.0) for c, v in p1.items()}
        z = sum(q.values()) or 1
        p1 = {c: v / z for c, v in q.items()}
    # 3人の中での来やすさ(11/30): 2025/2026年の穴3人 約14万頭で
    #   得点4位以下・逃げ → 1着が%の1.11〜1.19倍・おまかせ回収84〜92%(3人全部は74〜76%)
    #   得点1位・得点1〜3位の追込 → %の0.93〜0.96倍(おまかせ回収69〜74%)
    rws = {r["car"]: r for r in result.get("rows") or []}
    scs = sorted((r.get("score") for r in rws.values() if isinstance(r.get("score"), (int, float))), reverse=True)
    def _badge(c):
        r = rws.get(c) or {}
        sc = r.get("score")
        if not isinstance(sc, (int, float)) or len(scs) < len(rws) / 2:
            return '<span class="ab"></span>'
        rk = scs.index(sc) + 1
        st = str(r.get("tactic") or "")
        if rk >= 4 and st == "逃":
            return '<span class="ab ab-up">来やすい</span>'
        # 「来にくい」(得点1位・上位の追込)は11/30にやめた: %より数%低いだけで、もともと一番強い選手なので普通に1着に来る
        return '<span class="ab"></span>'
    items = "".join(f'<span class="ana-it"><span class="carx" style="background:{CAR_COLORS.get(c, ("#888", "#fff"))[0]};color:{CAR_COLORS.get(c, ("#888", "#fff"))[1]}">{c}</span>'
                    f'{_badge(c)}<span class="a1">1着{p1.get(c, 0):.0%}</span>・3着内{p[c]:.0%}</span>' for c in top)
    return (f'<div class="ana-line"><div class="ana-hd"><b>穴を買うならここから</b><small>(万車になるときの率)</small></div>{items}</div>')


def _jra_card(rd, vi):
    import jra_layout as J
    info, result = rd["race_info"], rd["prediction"]
    no = info["race_no"]
    if not result:
        return J.race_card(no, J.esc(info.get("title", "")), "データを取得できませんでした")
    rows = result["rows"]
    odds_mode = result.get("fix_mode") == "odds"
    aip = honmei_tags.ai_probs(rows)
    mks = honmei_tags.marks(rows, result)
    tags = honmei_tags.race_tags(result)
    ms = _mkt_share(result)
    pop = {c: i + 1 for i, c in enumerate(sorted(ms, key=lambda c: -ms[c]))}
    cw = ({c: v / 100 for c, v in aip.items()} if result.get("ml")
          else honmei_tags.calib_win({c: v / 100 for c, v in aip.items()}))
    top = max(aip, key=aip.get) if aip else None
    body = ""
    # 1着率は1つに統一(11/28): オッズがあるときはAIとオッズを合わせた込%(過去5万レースで当たり方が一番正確)、無いときはAI
    shown = ({r["car"]: r["adjusted"] for r in rows} if odds_mode else {c: v * 100 for c, v in cw.items()})
    top = max(shown, key=shown.get) if shown else top
    mks = {c: m for c, m in zip(honmei_tags.honmei_order(result) or sorted(shown, key=lambda c: -shown[c]), "◎○▲△")}   # 印: オッズ後は3着内率の順(1/2)、前は1着率の順
    # 12/2夜: おすすめの頭 = 1着率10%以上で、頭にした合成3倍の買い目の期待値の平均が一番高い選手(0.70以下=買わなくていい は除く)。
    # 過去約5万レース: 1着率1位を頭にするより回収が高い 2025 77%(1位74%)・2026 76%(1位70%)、約3か月ごと8期間すべてで上回った(差は2〜10%)
    best_head, skip_heads = _head_labels(result, shown, info) if odds_mode else (None, set())
    alloc = _alloc_heads(result, shown) if odds_mode else None   # 12/6: 「買わなくていい」の代わりに、頭ごとの点数
    fav_lv, _ = _fav_risk(result, shown)
    for r in sorted(rows, key=lambda r: -shown.get(r["car"], 0)):
        c = r["car"]
        bg, fg = car_color(c)
        mk = mks.get(c, "")
        mk_cell = f'<span class="mark">{mk}</span>' if mk else f'<span class="rk">{sorted(shown, key=lambda x: -shown[x]).index(c) + 1}</span>'
        li = r.get("line_info")
        pos = ("単騎" if not li or li.get("line_size", 1) == 1 else ("先頭" if li["position"] == 1 else f'{li["position"]}番手'))
        sub = " ・ ".join(x for x in [str(r.get("rank") or ""), str(r.get("tactic") or ""), pos,
                                      f'{r.get("score"):.1f}点' if isinstance(r.get("score"), (int, float)) else ""] if x)
        ai = shown.get(c, 0)
        p3 = r.get("place_rate", 0)
        if not result.get("ml") and not odds_mode:
            p3 = honmei_tags.calib_place(p3 / 100) * 100
        mm = ""
        # 12/2夜: 1着率10%以上の選手に「買わなくていい」。その選手を頭にした合成3倍の買い目(当たる率順・最大20点)の
        # 期待値(当たる率×オッズ)の平均が0.70以下 = 1着には%どおり来るが、買い目が買われすぎで配当が安い。
        # 過去約5万レース: 頭にして買うと回収 2025 63%・2026 60%(約3か月ごと8期間すべて58〜65%)、それ以外の頭は74〜79%
        # (12/2夕の「買い/見送り」は差が小さく1日では逆に出ることが多いのでやめた)
        _lk = ""
        if c == top and fav_lv:
            mm += f'<br><span class="bh bh-skip">{"1位だけど来ないかも" if fav_lv == "強" else "1位だけど注意"}</span>'
        if alloc and c in alloc[0]:
            k_ = alloc[0][c]
            mm += (f'<br><span class="bh bh-buy">頭で{k_}点</span>' if k_ else '<br><span class="bh bh-skip">合成3倍では買えない</span>')
        odds = (f'{pop[c]}番人気<br><small class="plc">{ms[c] * 100:.0f}%</small>' if c in pop else '<span class="na">オッズ待ち</span>')
        vt = _value_tag(r["adjusted"] / 100 / ms[c]) if odds_mode and ms.get(c) else ""
        import card_adj
        tn = ""   # 12/1夜: 赤青の色分けはやめた(青でも1着率1位なら普通に来て紛らわしい)。補正は1着率の数字に入っている
        body += f"""
        <tr class="{"top-pick" if c == top else ""}">
          <td class="c">{mk_cell}</td>
          <td class="c ubc"><span class="carb" style="background:{bg};color:{fg}">{c}</span></td>
          <td class="horse">{J.esc(r.get("name", ""))}<br><small class="sub">{J.esc(sub)}</small></td>
          <td class="r od">{odds}</td>
          <td class="r pct{tn}"><b>{ai:.1f}</b><small>%</small><br><small class="sub">3着内{p3:.0f}%</small>{mm}</td>
        </tr>"""
    lv = man_level(info, rows)
    mv = info.get("manshaken") or {}
    chips = ""
    if mv.get("man") is not None:
        cls = "hi" if lv == "ana" else ("lo" if lv == "hon" else "")
        chips += (f'<p class="manbaken">万車率 <b class="{cls}">{mv["man"] * 100:.0f}%</b>'
                  f'<span class="sep">・</span>目安 <b>{mv["q50"]:,.0f}円</b>'
                  + (f'<span class="sep">・</span><b>{"本命" if lv == "hon" else "穴"}</b>' if lv else "") + '</p>')
    else:
        chips += '<p class="manbaken muted">万車率 オッズ待ち</p>'
    if fav_lv:
        chips += (f'<p class="manbaken"><b class="hi">{"1着率1位(" + str(top) + "番)が来ないかも" if fav_lv == "強" else "1着率1位(" + str(top) + "番)に注意"}</b>'
                  f'<br><small>{"過去、この目印の1位が1着に来たのは約3割(ふだんは約5割)" if fav_lv == "強" else "過去、この目印の1位が1着に来たのは約36%(ふだんは約5割)"}</small></p>')
    if alloc and alloc[1]:
        cnt, tk, hp, comp = alloc
        chips += (f'<p class="manbaken">1着率15%以上を全部頭に・合成3倍: <b>{len(tk)}点</b><span class="sep">・</span>的中見込み <b>{hp * 100:.0f}%</b>'
                  + (f'<span class="sep">・</span>合成 <b>{comp:.1f}倍</b>' if comp else "") + '<br><small>'
                  + " ".join("-".join(map(str, k)) for k in tk) + '</small></p>')
    mb = _man_bets(result) if odds_mode else None
    if mb and mb[1]:
        mp, L = mb
        chips += (f'<details class="manbaken"{" open" if mp >= 0.4 else ""}><summary>万車狙い(AIの万車率 <b class="{"hi" if mp >= 0.4 else ""}">{mp * 100:.0f}%</b>)</summary>'
                  + '<small>1万円以上つく目をAIの当たる率の高い順に10点: ' + " ".join(f'{"-".join(map(str, k))}<span class="muted">({o:.0f}倍)</span>' for k, p, o in L)
                  + f'<br>この10点の的中見込み {sum(p for _, p, _ in L) * 100:.1f}%。過去: 万車率40%以上のレースで10点買うと的中7%前後・回収77〜81%(それ以外のレースは65〜70%)。</small></details>')
    chips = _res_line(info, new_bets(info, result)) + chips   # 12/2: 「穴を買うならここから」はやめた(来ない)
    line_txt = rd.get("line_prediction_text") or ""   # 11/28 シンプルに: 頭向き・軸向き・相手の行はやめる
    sub_html = (f'{VENUE_NAMES.get(info["venue"], info["venue"])} <span class="post-time">締切 {info.get("deadline") or ""}</span>'
                + (f' <small>並び {J.esc(line_txt)}</small>' if line_txt and len(line_txt) < 40 else ""))
    # 11/24 シンプルに: 買い目はAIの買い目(回収率重視・的中重視)だけ、詳しいページへのリンクと妙味の列はやめる
    cols = [("印", 26), ("番", 50), ("名前", None), ("人気", 62), ("1着率", 64)]
    import aite
    return J.race_card(no, J.esc(info.get("title", "")), sub_html, chips, _bets_html(new_bets(info, result)), cols, body,
                       extra_html=aite.card_html(info))


def render_jra_index(all_race_data, date=None, now=None):
    """JRA週末AI予想と同じ形のトップページ: 会場タブ → レースタブ → 6列の表"""
    try:
        _load_res(date or datetime.date.today())
    except Exception:  # noqa: BLE001
        pass
    import jra_layout as J
    date = date or datetime.date.today()
    now = now or datetime.datetime.now(ZoneInfo("Asia/Tokyo"))
    hm = now.strftime("%H:%M")
    wd = "月火水木金土日"[date.weekday()]
    by = {}
    for rd in all_race_data:
        by.setdefault(rd["race_info"]["venue"], []).append(rd)
    order = sorted(by, key=lambda v: min((rd["race_info"].get("deadline") or "99") for rd in by[v]))
    venues, n_odds, n_all, upcoming, allr = [], 0, 0, [], []
    for vi, v in enumerate(order):
        rds = sorted(by[v], key=lambda rd: rd["race_info"]["race_no"])
        races = []
        nxt = next((rd["race_info"]["race_no"] for rd in rds if (rd["race_info"].get("deadline") or "") > hm), None)
        for rd in rds:
            info = rd["race_info"]
            n_all += 1
            if rd.get("prediction") and rd["prediction"].get("fix_mode") == "odds":
                n_odds += 1
            nb = new_bets(info, rd.get("prediction"))
            buys = [x for x in nb if x["buy"] and not x.get("ref") and x["key"] not in ("hk", "eva")]   # 参考(検証中)と毎レース出る本命3・穴2はトップに出さない
            star = "★" if buys else ""
            card = _jra_card(rd, vi)
            races.append((info["race_no"], star, card))
            if buys and (info.get("deadline") or "") > hm:
                upcoming.append((info.get("deadline") or "", VENUE_NAMES.get(v, v), info["race_no"], vi, buys))
        venues.append((VENUE_NAMES.get(v, v), races, nxt))
        for rd in rds:
            dl = rd["race_info"].get("deadline") or ""
            if dl:
                allr.append((dl, VENUE_NAMES.get(v, v), int(rd["race_info"]["race_no"]), vi, rd["race_info"].get("title") or ""))
    vlist = [(name, races) for name, races, nxt in venues]
    # 締切が近いレース(11/29): 全会場から締切が近い順に。押すとそのレースを開く。残り時間は1秒ごとに更新
    allr.sort()
    soon = ('<div class="soon"><h2>締切が近いレース</h2><div class="soon-list">'
            + "".join(f'<button type="button" class="soon-b" data-dl="{dl}" data-v="{vi}" data-r="{no}">'
                      f'<b>{vn} {no}R</b><span class="soon-t">{J.esc(tt)}</span><span class="soon-c">締切 {dl}</span></button>'
                      for dl, vn, no, vi, tt in allr)
            + '<p class="soon-none" hidden>今日のレースは全部締め切りました</p></div></div>'
            + """<script>
(function(){
  var MAX = 4;
  function go(v, r){ var b = document.querySelector('.tab-btn[data-tab="tab-' + v + '"]'); if (b) b.click();
    var p = document.getElementById('tab-' + v); var rb = p && p.querySelector('.race-tab-btn[data-no="' + r + '"]'); if (rb) rb.click();
    var c = p && p.querySelector('.race-panel.active') || p; if (c) c.scrollIntoView({behavior:'smooth', block:'start'});
    try { history.replaceState(null, '', '?v=' + v + '&r=' + r); } catch(e){} }
  function tick(){
    var now = new Date(), shown = 0;
    document.querySelectorAll('.soon-b').forEach(function(b){
      var hm = b.dataset.dl.split(':'), t = new Date(now); t.setHours(+hm[0], +hm[1], 0, 0);
      var sec = Math.floor((t - now) / 1000);
      if (sec < 0 || shown >= MAX) { b.hidden = true; return; }
      b.hidden = false; shown++;
      var m = Math.floor(sec / 60), s = sec % 60;
      b.querySelector('.soon-c').textContent = '締切 ' + b.dataset.dl + '・あと' + (m >= 60 ? Math.floor(m/60) + '時間' + (m%60) + '分' : m + '分' + ('0' + s).slice(-2) + '秒');
      b.classList.toggle('urgent', sec < 300);
    });
    var n = document.querySelector('.soon-none'); if (n) n.hidden = shown > 0;
  }
  document.querySelectorAll('.soon-b').forEach(function(b){ b.addEventListener('click', function(){ go(b.dataset.v, b.dataset.r); }); });
  tick(); setInterval(tick, 1000);
})();
</script>""")
    upcoming.sort()
    lis = "".join(f'<li><a href="?v={vi}&r={no}"><b>{vn}{no}R</b></a> 締切{dl}　'
                  + "　".join(f'<span class="nb-st buy">{x["name"]}</span> {_bet_short(x)}'
                              f'（{x["n"]}点・合成{x["comp"]:.1f}倍）' for x in buys)
                  + '</li>' for dl, vn, no, vi, buys in upcoming[:15])
    summary = (f'<section class="aibet-summary"><h2>今日の買い目 <small>これからのレース・条件に合うもの</small></h2>'
               + (f'<ul>{lis}</ul>' if lis else '<p class="aibet-none">これからのレースで条件に合うものはありません</p>')
               + '<p class="aibet-none">※過去2年の検証は通っていますが、的中は5〜11%で外れが長く続くことがあり、もうかる保証はありません。'
                 '実績は成績ページで毎日更新しています。お金を入れるなら、なくなっても困らない額を先に決めてください。'
                 'S級ワイドなどの「参考」は検証中のため、ここには出しません。</p></section>')
    guide = """<details class="guide"><summary>このサイトの見方</summary><ul>
  <li><b>AIの買い目</b> … 2025・2026年の7車立てで、両方の年に回収率100%を超えた買い方だけ。
    <br>本命2着 = 全員 → 1番人気 → 3着内率1〜3位(3連単10点)。合成15倍以上のときだけ買う(過去 的中5〜6%・回収率225〜261%)。
    <br>ガールズ = 人気1〜5位 → AI1位 → 人気1〜4位。合成4倍以上(過去 的中10〜11%・回収率107〜121%)。
    <br><b>参考</b>(11/27〜・検証中・買い推奨ではない。サイトには出さず、成績ページで記録だけ) = 1点2〜3倍未満の目は買わない前提で全券種を総当たりした中の上位。S級ワイド(人気1〜3位−AI2〜3位)、チャレンジワイド(1番人気−3着内率2〜4位・日中/ナイター)、チャレンジ3連単(3着内率1〜3位→人気1〜4位→人気2〜3位)。何百万通りの中の上位なので偶然の可能性が高く、成績ページの実績で確かめています。</li>
  <li><b>1着率 ・ 3着内</b> … オッズが出ているときはAIとオッズ(ライン・選手コメント込み)を合わせた率、出る前はAIだけの率。過去5万レースで、表示した%と実際の結果がほぼ一致しています。並び順もこの1着率の順。</li>
  <li><b>人気</b> … 3連単オッズから見た1着の人気順と、オッズから見た1着率。</li>
  <li><b>1着率1位が来ないかも / 注意</b> … AIの数字だけで出す目印。1位の1着率が30%未満・2位との差が5%以内などのときに「来ないかも」(過去約5万レースで1位の1着率31〜32%)、40%未満・差10%以内などで「注意」(36%)。ふだんの1位は約5割。</li>
  <li><b>頭でN点 / 合成3倍では買えない</b> … 1着率15%以上の選手を全部頭にして、当たる率の高い順に合成3倍を切らないところまで入れたときの、その選手が頭の点数(12/6から「買わなくていい」の代わり)。オッズが安い頭は点数が0になります(1着に来ても合成3倍の買い目が組めないという意味)。頭は10%以上だと多すぎるので15%以上に(過去約5万レースで頭は平均2.9人→2.2人、平均5.5点・的中25%は同じ、回収71%)。</li>
  <li style="display:none"><b>買わなくていい</b> … 1着率10%以上の選手に出ます。その選手を頭にして合成3倍で買うときの買い目が、オッズ的に買われすぎ(当たる率×オッズの平均が0.70以下)の選手。1着には%どおり来ますが、来ても配当が安いので、頭で買うと過去約5万レースで回収60〜63%(それ以外の頭は74〜79%)。直前のオッズで判定し直します(2分おき)。</li>
  <li><b>おすすめの頭</b> … 1着率10%以上の選手のうち、頭にして合成3倍で買うときの買い目の期待値(当たる率×オッズ)の平均が一番高い選手。1レースに1人。過去約5万レースで、1着率1位を頭にするより回収率が高く(76〜77% と 70〜74%)、約3か月ごとの8期間すべてで上回りました。100%には届かないので頭選びの目安に。</li>
  <li><b>万車率・本命/穴</b> … 100倍以上の3連単に入っている支持の割合。級と車立てごとの過去と比べて、下側3割=本命・上側3割=穴。</li>
  <li><b>★</b> … AIの買い目が「買い」になっているレース。</li>
</ul></details>"""
    meta = f'<b>{date.strftime("%Y-%m-%d")}({wd})</b> ・ 更新 {now.strftime("%Y-%m-%d %H:%M")} ・ オッズ取得 {n_odds}/{n_all}レース'
    links = [("印刷用", "print.html"), ("成績", "results.html"), ("オッズ急落", "drops.html")]
    import aite, json as _json
    aite_js = aite.INDEX_JS.replace("__COLORS__", _json.dumps({str(k): v for k, v in aite.CAR_COLORS.items()}))
    links = [("AI相手選び", "aite.html")] + links
    soon_css = """
  .soon { margin: 0 0 12px; } .soon h2 { font-size: .95rem; margin: 0 0 6px; }
  .soon-list { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 6px; }
  .soon-b { text-align: left; border: 1px solid var(--paper-line); background: #fff; border-radius: 10px; padding: 8px 10px; cursor: pointer; font: inherit; color: var(--ink); }
  .soon-b b { display: block; font-size: .95rem; } .soon-t { display: block; font-size: .7rem; color: var(--ink-soft); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .soon-c { display: block; font-size: .78rem; font-variant-numeric: tabular-nums; margin-top: 2px; }
  .soon-b.urgent { border-color: #B0433A; } .soon-b.urgent .soon-c { color: #B0433A; font-weight: 700; }
  .soon-none { font-size: .8rem; color: var(--ink-soft); }
"""
    page = J.page("競輪AI予想", meta, vlist, f"<style>{NB_CSS}{aite.INDEX_CSS}{soon_css}</style>" + soon + guide + summary + aite_js, links,
                  "https://github.com/shogun524/keirin-scraper/actions/workflows/daily.yml",
                  footer_html="<p>確率は過去のデータからの推定で、的中や回収を保証するものではありません。車券の最終判断はご自身でお願いします。</p>")
    # 各会場で「次のレース」を初期表示にする
    for vi, (name, races, nxt) in enumerate(venues):
        if nxt is not None:
            page = page.replace(f'data-race="race-{vi}-', f'data-race="race-{vi}-', 1)
            page = page.replace(f'class="race-tab-btn " data-race="race-{vi}-{[r[0] for r in races].index(nxt)}"',
                                f'class="race-tab-btn next" data-race="race-{vi}-{[r[0] for r in races].index(nxt)}"', 1)
            page = page.replace(f'class="race-tab-btn active" data-race="race-{vi}-{[r[0] for r in races].index(nxt)}"',
                                f'class="race-tab-btn active next" data-race="race-{vi}-{[r[0] for r in races].index(nxt)}"', 1)
    return page
