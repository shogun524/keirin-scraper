"""診断(12/10): winticketの出走表の「EXデータ」がどこに入っているか調べる。今日の開催の1Rを開いて、
データのキー全部と、EXっぽい名前のキー・「かまし」などの文字が入っている場所を書き出す"""
import sys, os, json, re, datetime
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import wt_backfill as W
JST = datetime.timezone(datetime.timedelta(hours=9))
today = datetime.datetime.now(JST).strftime("%Y%m%d")
cups = [c for c in W.month_cups(today[:6]) if c["start"].replace("-", "") <= today <= c["end"].replace("-", "")]
c = cups[0]; idx = (datetime.date(int(today[:4]), int(today[4:6]), int(today[6:])) - datetime.date.fromisoformat(c["start"][:10])).days + 1
out = {"cup": c, "index": idx, "pages": {}}
def walk(x, path, hits):
    if isinstance(x, dict):
        for k, v in x.items():
            if re.search(r"(?i)^ex|ex[A-Z_]|kamashi|tsuppari|extra", k): hits.append([path + "." + k, str(v)[:400]])
            walk(v, path + "." + k, hits)
    elif isinstance(x, list):
        for i, v in enumerate(x[:3]): walk(v, f"{path}[{i}]", hits)
    elif isinstance(x, str) and re.search("かまし|つっぱり|突っ張", x): hits.append([path, x[:200]])
for suf in ["", "?tab=ex", "/ex", "?type=ex", "/exdata"]:
    url = f"{W.BASE}/{c['slug']}/racecard/{c['cup']}/{idx}/1{suf}"
    try:
        st, html = W.get_state(url); q = W.queries(st); hits = []; walk(st, "", hits)
        R = q.get("FETCH_KEIRIN_RACE") or {}
        out["pages"][suf or "base"] = {"url": url, "query_keys": list(q.keys()), "race_top": list(R.keys()),
            "entries0": (R.get("entries") or [{}])[0], "records0": (R.get("records") or [{}])[0], "players0": (R.get("players") or [{}])[0],
            "hits": hits[:60], "html_kamashi": [m.start() for m in re.finditer("かまし|EXデータ|EX", html)][:20],
            "other_q": {k: str(v)[:1500] for k, v in q.items() if k not in ("FETCH_KEIRIN_RACE", "FETCH_KEIRIN_RACE_ODDS")}}
        i = html.find("EXデータ")
        if i >= 0: out["pages"][suf or "base"]["html_ex"] = html[max(0, i - 1500): i + 3000]
    except Exception as e:
        out["pages"][suf or "base"] = {"url": url, "err": str(e)[:300]}
json.dump(out, open("/tmp/kd_probe.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
open("/tmp/kd_page.html", "w").write("x")
print(json.dumps(out, ensure_ascii=False)[:3000])
