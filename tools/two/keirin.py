"""競輪: 予測精度モデルと回収率モデル(2026/1〜11/13・今のAIの先行き予想 k_winfix2_T と wt_odds の3連単確定オッズ)"""
import sys, json, gzip; sys.path.insert(0, "/home/claude/two")
import numpy as np, pandas as pd
from core import *
cols = ["race_id", "car", "date", "half", "finish", "win", "top3", "p", "p3", "n", "lpos", "lsize", "line_rank", "score_z", "score_rank",
        "style", "race_cls", "girls", "n_lines", "is_bante", "is_tanki", "mark"]
E = pd.read_parquet("/home/claude/data_k/k_winfix2_T.parquet", columns=cols).rename(columns={"race_id": "rid", "car": "who", "p": "p_ai", "p3": "p3_ai"})
E["rid"] = E.rid.astype(str); E["who"] = E.who.astype(int)
want = set(E.rid); rows = []
with gzip.open("/home/claude/nkl/wt_odds.jsonl.gz", "rt") as f:
    for ln in f:
        j = json.loads(ln)
        if j["race_id"] not in want or "3連単" not in j.get("odds", {}): continue
        for c, o, *_ in j["odds"]["3連単"]:
            if o:
                a, b, cc = map(int, c.split(".")); rows.append((j["race_id"], a, b, cc, float(o)))
O = pd.DataFrame(rows, columns=["rid", "a", "b", "c", "odds"]).drop_duplicates(["rid", "a", "b", "c"])
nn = E.groupby("rid").n.first()
cnt = O.groupby("rid").size(); need = (nn * (nn - 1) * (nn - 2)).reindex(cnt.index)
O = O[O.rid.isin(cnt[cnt >= need * 0.95].index)]
mk, mk3 = market(O)
E = E.join(mk, on=["rid", "who"]).join(mk3, on=["rid", "who"])
E = E[E.rid.isin(O.rid.unique()) & E.finish.notna() & E.p_ai.notna() & E.mk.notna()]
ok = E.groupby("rid").agg(w=("win", "sum"), t=("top3", "sum")); E = E[E.rid.isin(ok[(ok.w == 1) & (ok.t == 3)].index)].copy()
E["l_ai"], E["l_ai3"], E["l_mk"], E["l_mk3"] = lg(E.p_ai), lg(E.p3_ai), lg(E.mk), lg(E.mk3)
E["ai_rk"] = E.groupby("rid").p_ai.rank(ascending=False); E["mk_rk"] = E.groupby("rid").mk.rank(ascending=False)
E["ai_mk"] = E.l_ai - E.l_mk
base = ["who", "n", "lpos", "lsize", "line_rank", "score_z", "score_rank", "style", "race_cls", "girls", "n_lines", "is_bante", "is_tanki", "mark"]
ACC = base + ["l_ai", "l_ai3", "ai_rk", "l_mk", "l_mk3", "mk_rk", "ai_mk"]
ROI = base + ["l_ai", "l_ai3", "ai_rk"]
for c in base: E[c] = pd.to_numeric(E[c], errors="coerce")
print("レース", E.rid.nunique(), E.groupby("half").rid.nunique().to_dict(), flush=True)
E = run(E, O, ACC, ROI, name="競輪")
E.to_parquet("/tmp/two_keirin_E.parquet")
O = O[O.rid.isin(E.rid.unique())].copy()
fin = E[E.finish <= 3].pivot_table(index="rid", columns="finish", values="who", aggfunc="first")
O["hit"] = ((O.a.values == fin[1].reindex(O.rid).values) & (O.b.values == fin[2].reindex(O.rid).values) & (O.c.values == fin[3].reindex(O.rid).values)).astype(int)
O["half"] = O.rid.map(E.groupby("rid").half.first())
for c in ["p_ai", "mk", "acc_win", "roi_win"]:
    O["h_" + c] = harville(O, E.assign(p_ai=norm(E.p_ai, E.rid)), c)
O.to_parquet("/tmp/two_keirin_O.parquet")
L = [("人気(オッズ)", "mk"), ("今のAI", "p_ai"), ("精度モデル1着", "acc_win"), ("精度モデル3着内", "acc_top3"), ("回収率モデル", "roi_win")]
print("\n== ◎(その並べ方の1位)の1着率・3着内率 =="); print(report_hit(E, L))
for nn_ in [7, 9]:
    print(f"\n== {nn_}車立て =="); print(report_hit(E[E.n == nn_], L))
print("\n== 勝った選手に付けた確率の外れ具合(小さいほど良い) ==")
for c in ["mk", "p_ai", "acc_win", "roi_win"]: print(" ", c, {k: round(v, 4) for k, v in ll(E.assign(p_ai=norm(E.p_ai, E.rid)), c, "win").items()})
print("\n== 3連単 全部買う ==", {h: round((O[O.half == h].hit * O[O.half == h].odds).mean() * 100, 1) for h in ["前半", "後半"]})
print("\n== 3連単: 期待値の条件(片方で選びもう片方で確認) ==")
for nm, c in [("人気(オッズ)のまま", "h_mk"), ("今のAI", "h_p_ai"), ("精度モデル", "h_acc_win"), ("回収率モデル", "h_roi_win")]:
    print(fmt_bets(bets(O, c), nm))
