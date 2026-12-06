"""診断: winticketの終わったレースの結果に、上りタイムなどが入っているか(キーを全部出す)"""
import sys, os, json
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import wt_backfill as W
st, html = W.get_state(f"{W.BASE}/nagoya/racecard/2024123042/3/3")
q = W.queries(st); R = q.get("FETCH_KEIRIN_RACE") or {}
out = {"query_keys": list(q.keys()), "race_keys": list((R.get("race") or {}).keys()),
       "results0": (R.get("results") or [{}])[0], "records0": (R.get("records") or [{}])[0], "entries0": (R.get("entries") or [{}])[0],
       "top_keys": list(R.keys())}
for k, v in q.items():
    if k not in ("FETCH_KEIRIN_RACE",) and isinstance(v, dict): out["q_" + k] = {kk: (str(vv)[:300]) for kk, vv in list(v.items())[:30]}
json.dump(out, open("/tmp/kd_probe.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
open("/tmp/kd_page.html", "w").write(html[:5])
print(json.dumps(out, ensure_ascii=False)[:6000])
