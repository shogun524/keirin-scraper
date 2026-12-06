"""過去レースのKドリームス出走表から、各選手の今場所・前場所・前々場所の成績(着順・上りタイム)を集める(12/7)。
サイトが当日に読むのと同じページ・同じ読み方(scraper.parse_recent_results)なので、学習と本番で同じ数字になる。
使い方: python tools/kd_backfill.py 202611  → /tmp/kd_YYYYMM.jsonl.gz
"""
import sys, os, json, gzip, csv, time, random
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import scraper
ym = sys.argv[1]; lim = int(sys.argv[2]) if len(sys.argv) > 2 else 0
rows = list(csv.DictReader(open(os.path.join(os.path.dirname(__file__), "kd_list", f"{ym}.csv"))))
if lim: rows = rows[:lim]
out = gzip.open(f"/tmp/kd_{ym}.jsonl.gz", "wt", encoding="utf-8"); ok = bad = 0; t0 = time.time()
DBG = [0]
def one(r):
    url = f"{scraper.BASE}/{r['slug']}/racedetail/{r['kd']}/"
    for a in range(3):
        try:
            h = scraper._get(url); h = h.text if hasattr(h, "text") else h
            rec = scraper.parse_recent_results(h)
            if not rec and DBG[0] < 3:
                DBG[0] += 1; print("DBG", url, len(h), "今場所" in h, "上り" in h, h[:0], scraper._clean_text(h)[:40], flush=True)
            return r["race_id"], rec
        except Exception as e:  # noqa: BLE001
            if DBG[0] < 3: DBG[0] += 1; print("ERR", url, repr(e)[:300], flush=True)
            time.sleep(2 * (a + 1))
    return r["race_id"], None
with ThreadPoolExecutor(3) as ex:
    for i, (rid, rec) in enumerate(ex.map(one, rows)):
        if rec: ok += 1; out.write(json.dumps({"race_id": rid, "rec": {str(k): v for k, v in rec.items()}}, ensure_ascii=False) + "\n")
        else: bad += 1
        if i % 200 == 0: print(i, len(rows), "ok", ok, "ng", bad, round(time.time() - t0), "s", flush=True)
out.close(); print("done", ym, "ok", ok, "ng", bad)
