"""12/30: 過去レースのKドリームスの結果(着順・上り・決まり手・S/B)を集める。B(バックを最初に通過=主導権)を「展開」の答えとして学習に使う。
使い方: python tools/kd_result_backfill.py 202601 [件数] → /tmp/kdr_YYYYMM.jsonl.gz
"""
import sys, os, re, csv, json, gzip, time
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import scraper
ym = sys.argv[1]; lim = int(sys.argv[2]) if len(sys.argv) > 2 else 0
rows = list(csv.DictReader(open(os.path.join(os.path.dirname(__file__), "kd_list", f"{ym}.csv"))))
if lim: rows = rows[:lim]
TD = re.compile(r"<td[^>]*>(.*?)</td>", re.S); TAG = re.compile(r"<[^>]+>")


def parse(h):
    i = h.find('class="result_table"')
    if i < 0:
        return None
    t = h[i:h.find("</table>", i)]
    out = []
    for tr in re.findall(r"<tr>(.*?)</tr>", t, re.S)[1:]:
        c = [TAG.sub("", x).strip() for x in TD.findall(tr)]
        if len(c) < 8 or not c[2].isdigit():
            continue
        out.append(dict(fin=c[1], car=int(c[2]), sa=c[4], agari=c[5], kim=c[6], sb=c[7]))   # 12/31: 着差(sa)も
    return out or None


def one(r):
    url = f"{scraper.BASE}/{r['slug']}/racedetail/{r['kd']}/?pageType=result"
    for a in range(3):
        try:
            h = scraper._get(url); h = h.text if hasattr(h, "text") else h
            return r["race_id"], parse(h)
        except Exception as e:  # noqa: BLE001
            time.sleep(2 * (a + 1))
    return r["race_id"], None


out = gzip.open(f"/tmp/kdr_{ym}.jsonl.gz", "wt", encoding="utf-8"); ok = bad = 0; t0 = time.time()
with ThreadPoolExecutor(3) as ex:
    for i, (rid, res) in enumerate(ex.map(one, rows)):
        if res: ok += 1; out.write(json.dumps({"race_id": rid, "res": res}, ensure_ascii=False) + "\n")
        else: bad += 1
        if i % 500 == 0: print(i, ok, bad, round(time.time() - t0), flush=True)
out.close(); print("done", ym, ok, bad)
