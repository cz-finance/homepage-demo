"""从混合召回的证据回答。运行时不读取测评题或答案。"""
import json, re, unicodedata
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from index import ROOT,DATA,Index,terms

METRICS=[
 ("扣非归母净利润","归属于上市公司股东的扣除非经常性损益的净利润","扣非|扣除非经常"),
 ("归母净利润","归属于上市公司股东的净利润","归母|归属.*净利润|净利润|扭亏|亏损转"),
 ("经营现金流净额","经营活动产生的现金流量净额","经营.*现金|经营净现金流|经营性现金流"),
 ("总资产","总资产","总资产|资产总额"),
 ("归母净资产","归属于上市公司股东的净资产","净资产$|净资产(?!收益率)"),
 ("基本每股收益","基本每股收益","基本每股收益|EPS|(?<!稀释)每股收益"),
 ("稀释每股收益","稀释每股收益","稀释每股收益"),
 ("加权平均净资产收益率","加权平均净资产收益率","ROE|净资产收益率"),
 ("营业收入","营业收入","营收|营业收入|营业额|收入"),
]
NAMES={a:b for a,b,c in METRICS}
def norm(s): return unicodedata.normalize("NFKC",s).replace(" ","").upper()
def number(s): return Decimal(s.replace(",","").replace("−","-"))
def rounded(v): return str(v.quantize(Decimal("0.01"),rounding=ROUND_HALF_UP))
def money(v):
    if abs(v)>=100000000: return rounded(v/100000000)+" 亿元"
    return rounded(v/10000)+" 万元"
def display(metric,v):
    if "每股" in metric: return f"{v} 元/股"
    if "率" in metric: return rounded(v)+"%"
    return money(v)
def metric_for(q):
    if '归母净利率' in q: return "归母净利率"
    if "归母净资产" in q: return "归母净资产"
    return next((a for a,b,c in METRICS if re.search(c,q)),None)

def annual(d,metric):
    rows=d.get("rows",[])
    if not rows or not d['section'].startswith("第二节"): return None
    head=rows[0]
    if len(head)!=5 or head[1:3]!=["2024年","2023年"] or "增减" not in str(head[3]):return None
    if metric=="归母净利率":
        net=annual(d,"归母净利润")
        rev=annual(d,"营业收入")
        if net and rev and rev[0] and rev[1]:
            return [net[k]/rev[k]*100 for k in (0,1)]+["",net[3],rev[3]]
        return None
    for row in rows[1:]:
        if len(row)!=5 or (row[0] or "").split("（")[0].split("(")[0]!=NAMES[metric]:continue
        try: return [number(cell.rstrip("%")) for cell in row[1:3]]+[row[3],row]
        except (InvalidOperation,AttributeError): return None

def channel(d,word):
    rr=d.get("rows",[])
    if len(rr)<3 or len(rr[0])!=6 or rr[0][1] not in ("本报告期","2024年") or rr[1][2]!="占营业收入比重":return None
    for r in rr[2:]:
        label=(r[0] or "").split("：")[-1]
        if label in [word,word+"模式",word+"渠道"] and r[2] and r[2].endswith("%"):
            try:return number(r[1]),r[2],r
            except (InvalidOperation,AttributeError): pass

def key_sentence(q,chunk):
    words=set(terms(q))
    candidates=re.split(r"[。\n！？]",chunk)
    pairs=[(len(set(terms(s))&words),s.strip()) for s in candidates if len(s.strip())>8]
    return max(pairs,default=(0,""),key=lambda x:x[0])

def volume_share(q,d):
    """仅处理同一段明确写出两项销量、单位完全相同、分子有产品标识的情形。"""
    if d["kind"]!="段落":return None
    match=re.search(r"([A-Z]+\d+[A-Z]*)的?销量占(?:全年|公司|总)?([\u4e00-\u9fff]{1,6}?)总?销量",q)
    if not match:return None
    product,category=match.groups()
    text=norm(d["text"]).replace("\n","")
    pattern=r"(?:的)?销量(?:为|达|达到)?([\d,]+(?:\.\d+)?)(万千升|千升|万吨|吨|万箱|箱|万瓶|瓶)"
    total=re.search(re.escape(category)+pattern,text)
    sub=re.search(re.escape(product)+pattern,text)
    if not total or not sub or total[2]!=sub[2] or total.end()>sub.start():return None
    if "其中" not in text[total.end():sub.start()] or "。" in text[total.end():sub.start()]:return None
    a,b=number(sub[1]),number(total[1])
    if not 0<=a<=b or not b:return None
    return (product,category,a,b,sub[2])

def topn(q):
    m=re.search(r"前([一二三四五六七八九十]|\d+)",q)
    if m:return int(m[1]) if m[1].isdigit() else "一二三四五六七八九十".index(m[1])+1
    if re.search("最高|最低|最大|最小|第一",q):return 1

class QA:
    def __init__(self):
        self.idx=Index()
        self.sources={s["code"]:s for s in json.loads((ROOT/"sources.json").read_text("utf8"))}
        self.names={code:norm(s['name']) for code,s in self.sources.items()}
        self.stats=json.loads((DATA/"stats.json").read_text("utf8"))

    def retrieve(self,codes,query,kind,metric,word):
        bm,vec=self.idx.score(query)
        found=[]
        for code in codes:
            ix=self.idx.groups[code]
            rank_b={i:j+1 for j,i in enumerate(sorted(ix,key=lambda k:-bm[k])) if bm[i]>0}
            rank_v={i:j+1 for j,i in enumerate(sorted(ix,key=lambda k:-vec[k])) if vec[i]>0}
            def score(i):
                return sum(1/(60+rank[i]) for rank in (rank_b,rank_v) if i in rank)
            def suited(i):
                d=self.idx.docs[i]
                if kind=="指标":return int(annual(d,metric) is not None)
                if kind=="渠道":return int(channel(d,word) is not None)
                if kind=="销量占比":return int(volume_share(query,d) is not None)
                if kind=="原因":return int(d["kind"]=="段落" and bool(re.search("主要系|主要原因|主要是|主要由于",d["text"])))
                return 0
            candidates=[i for i in ix if rank_b.get(i,999)<=40 or rank_v.get(i,999)<=40]
            candidates.sort(key=lambda i:(-suited(i),-score(i),i))
            for i in candidates[:(1 if len(codes)>3 else 4)]:
                d=self.idx.docs[i]
                found.append(dict(**d,bm25=round(float(bm[i]),3),cosine=round(float(vec[i]),4),
                       bm_rank=rank_b.get(i),vector_rank=rank_v.get(i),rrf=round(score(i),6),
                       url=self.sources[code]["url"]+"#page="+str(d["page"])))
        return found

    def ask(self,question,baseline=False):
        q=norm(question.strip())
        codes=[c for c,n in self.names.items() if n in q or c in q or (n.endswith("A") and n[:-1] in q)]
        scope=bool(re.search("全景|全库|全部|样本|各家|所有|12家|十二家|哪几家|哪些公司|哪家公司|排名",q))
        result=dict(question=question,answer="",status="未作答",metric="",refs=[],hits=[],items=[],query="",scope=[])
        def stop(reason):
            result["answer"]=reason
            return result
        if not codes and scope:codes=list(self.names)
        if not codes:return stop("请写出样本内的公司简称或股票代码。要比较全部公司，可输入“12家公司”。")
        result["scope"]=codes
        for code in codes:
            q=q.replace(self.names[code],"",1).replace(code,"")
        if any(y not in ("2023","2024") for y in re.findall("20[0-9]{2}",q)) or re.search("季报|季度|半年|上半年|下半年|2023年?同比",q):
            return stop("当前按 2024 年年报回答全年问题，2023 年仅作为比较列。此期间需要另查。")
        metric=metric_for(q)
        if metric is None and "亏损" in q:
            metric="归母净利润"
        word=next((w for w in ("直销","经销") if w in q),None)
        why=bool(re.search("原因|为何|为什么|怎么解释",q))
        flip=bool(re.search("扭亏|亏损转|由亏|从亏|转盈",q))
        kind="指标" if metric else "摘录"
        if word:kind="渠道"
        if re.search("销量|销售量|平均售价|吨价|每吨|毛利率|合同负债|地区|分产品|酒类收入|白酒收入|研发|费用|母公司|分红",q):kind="摘录"
        if why:kind="原因"
        pair=(kind=="指标" and len(codes)==1 and metric in ("归母净利润","扣非归母净利润")
              and re.search("营收|营业收入",q) and re.search("和|与|及|、|分别",q))
        if pair and not re.search("占|比例|相差|比率",q):kind="多指标"
        if not baseline and len(codes)==1 and "2023" not in q and re.search(r"销量占.*销量",q):
            kind="销量占比"
        if kind=="多指标":
            query="营业收入 "+NAMES[metric]+" 2024年 2023年 本年比上年增减"
        elif kind=="指标":
            query=(NAMES.get(metric) or "营业收入 归属于上市公司股东的净利润")+" 2024年 2023年 本年比上年增减"
        elif kind=="原因":
            query=(NAMES.get(metric) or q)+" "+("减少" if re.search("减|降|下滑",q) else "变动")+" 主要系 原因"
        elif kind=="渠道":query=word+"模式 金额 占营业收入比重"
        else:query=re.sub("2024年|2023年","",q)
        result.update(query=query,metric=metric or "",kind=kind)
        hits=self.retrieve(codes,query,"指标" if kind=="多指标" else kind,metric,word)
        result["hits"]=hits
        if not hits:return stop("未检索到能回答该问题的原文。")
        def answer(s,refs,status="已作答"):
            result.update(answer=s,refs=refs,status=status)
            return result
        if kind=="多指标":
            year=1 if "2023" in q and "2024" not in q else 0
            for j,d in enumerate(hits,1):
                rev=annual(d,"营业收入")
                net=annual(d,metric)
                if rev and net:
                    result["items"]=[dict(name=d["name"],labels=[rev[3][0],net[3][0]],ref=j)]
                    s=f"{d['name']}{2024-year}年营业收入为 {money(rev[year])}，{metric}为 {money(net[year])}。"
                    if not year:s+=f"两项同比变动分别为 {rev[2]} 和 {net[2]}。"
                    return answer(s,[j])
            return stop("本次未能在同一张年报指标表中核实两项数据。")
        if kind=="销量占比":
            for j,d in enumerate(hits,1):
                parts=volume_share(query,d)
                if parts:
                    product,category,a,b,u=parts
                    return answer(f"{d['name']}的 {product} 销量占全年{category}销量约 {rounded(a*100/b)}%（{a} {u} ÷ {b} {u}）。",[j])
        if kind=="指标":
            if re.search("占比|占.*比例|增速排名|同比.*(最高|排名)|增长率.*(最高|排名)|增长最快|增幅最大|增速最高|合计|总和|平均值",q):
                return stop("已检索到指标表。这个比率或增速排名需要另行核算，不能用金额排名代替。")
            year=1 if "2023" in q and "2024" not in q and not flip else 0
            rows=[]
            for c in codes:
                for j,d in enumerate(hits,1):
                    if d["code"]!=c:continue
                    x=annual(d,metric)
                    if not x:continue
                    v=x[year]
                    rows.append(dict(name=d["name"],code=c,value=str(v),formatted=display(metric,v),prior=str(x[1]),
                                  change=x[2],ref=j,labels=[r[0] for r in x[3:]],match=(x[1]<0<x[0]) if flip else True))
                    break
            if len(rows)!=len(codes):
                return stop(f"仅核实 {len(rows)}/{len(codes)} 家的{metric}，证据不足，暂不下结论。")
            rows.sort(key=lambda r:Decimal(r["value"]),reverse=not re.search("最低|最小|从低",q))
            result["items"]=rows
            if flip and metric!="归母净利润":return stop("扭亏比较需明确采用归母净利润。")
            chosen=[r for r in rows if r["match"]]
            if not flip and len(rows)>1 and re.search("亏损|为负|负数",q):
                chosen=[r for r in rows if Decimal(r["value"])<0]
                period=2024-year
                s=f"{period}年{metric}为负的公司共 {len(chosen)} 家。"
                return answer(s+"、".join(r["name"]+" "+r["formatted"] for r in chosen)+("。" if chosen else ""),[r["ref"] for r in chosen])
            if not flip:chosen=chosen[:topn(q)]
            refs=[r["ref"] for r in chosen]
            if flip:
                lines=[f"{r['name']}（{money(Decimal(r['prior']))} → {r['formatted']}）" for r in chosen]
                return answer(f"共 {len(chosen)} 家公司的归母净利润由负转正。"+"、".join(lines)+("。" if lines else ""),refs)
            period="2023" if year else "2024"
            unit="年末" if metric in ("总资产","归母净资产") else "年"
            if len(rows)==1:
                r=rows[0]
                s=f"{r['name']}{period}{unit}{metric}为 {r['formatted']}"
                if not year and r["change"]:
                    change=r["change"]
                    if metric=="加权平均净资产收益率":
                        change=rounded(Decimal(r["value"])-Decimal(r["prior"]))+" 个百分点"
                    if re.fullmatch(r"-?\d+(\.\d+)?%",change):
                        s+=("，同比下降 "+change[1:] if change.startswith("-") else "，同比增长 "+change)
                    else:s+=f"，同比变动 {change}"
                return answer(s+"。",refs)
            if len(rows)==2 and re.search("差|高出|多出",q):
                delta=abs(Decimal(rows[0]["value"])-Decimal(rows[1]["value"]))
                diff=rounded(delta)+" 个百分点" if "率" in metric else display(metric,delta)
                return answer(f"{period}{unit}{metric}相差 {diff}。"+"，".join(r["name"]+"为 "+r["formatted"] for r in rows)+"。",refs)
            title=f"{period}{unit}{metric}"+("前 "+str(len(chosen))+" 名" if len(chosen)<len(rows) and len(chosen)>1 else "")
            return answer(title+"为"+"、".join(r["name"]+" "+r["formatted"] for r in chosen)+"。",refs)
        if kind=="渠道" and len(codes)==1 and "2023" not in q and not re.search("毛利|占酒类|比上年|同比|成本",q):
            for j,d in enumerate(hits,1):
                x=channel(d,word)
                if x:
                    result["items"]=[dict(name=d["name"],formatted=money(x[0]),value=str(x[0]),change=x[1],labels=[x[2][0]],ref=j)]
                    return answer(f"{d['name']}2024年{word}模式收入为 {money(x[0])}，占公司营业收入的 {x[1]}。",[j])
        if kind=="原因" and len(codes)==1 and metric and "2023" not in q:
            for j,d in enumerate(hits,1):
                if d["kind"]!="段落":continue
                s=re.search(re.escape(NAMES.get(metric,metric))+r"[^。；]{0,25}?(?:主要系|主要是|主要由于|主要原因)[^。]{2,150}。",norm(d["text"]).replace("\n",""))
                if s:return answer(d["name"]+"年报的解释为“"+s[0]+"”",[j])
        best=sorted([(key_sentence(query,d["text"]),j) for j,d in enumerate(hits,1) if d["kind"]=="段落"],reverse=True)
        if best and best[0][0][0]>=2:
            (_,s),j=best[0]
            return answer("原文摘录“"+s[:160]+"”。请对照原页核算，当前未得出完整答案。",[j],"仅定位")
        return answer("已找到相关材料，现有证据或计算规则不足以给出完整答案。请核对下方原页。",[1],"仅定位")
