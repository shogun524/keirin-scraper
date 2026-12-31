exec(open("jra_ai.py").read().split("select(C")[0])
for nm in ["3連単 AI1→2→3位 1位≥0.15 2位≥0.15 どちらか4番人気以下","3連単 AI1→2→3位 1位≥0.2 2位≥0.15 どちらか4番人気以下"]:
    b=C[nm]
    for h,x in (("前半",b[b.day<mid]),("後半",b[b.day>=mid])):
        hits=x.ret[x.ret>0].sort_values(ascending=False)
        print(nm,h,len(x),"点 的中",len(hits),"回 払戻",list(hits.astype(int)[:6]),"一番大きい1本を除いた回収",round((x.ret.sum()-hits.iloc[0])/len(x),1),"%")
