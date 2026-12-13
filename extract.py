"""按 PDF 页序提取完整页文本、表格单元格和可检索块。"""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import argparse, hashlib, json, re, time, unicodedata
import pdfplumber
from download import ROOT, SRC, PDF

DATA = ROOT/"data"
PAGES = DATA/"pages"
BLOCKS = DATA/"chunks.jsonl"
def clean(s):
    return re.sub(r"\s+", "", s or "").replace("\u00ad","").replace("\u200b","")
def dump(x):
    return json.dumps(x,ensure_ascii=False,separators=(",",":"))
def chapter(text, old):
    found=[]
    for i,line in enumerate(text.splitlines()):
        s=clean(line)
        if s=="致股东信":
            found.append(s)
        m=re.match(r"^第([一二三四五六七八九十])节(.{2,28})$",s)
        if m and not re.search(r"[.．…]{2}|\d+$",s):
            name=m[2]
            if any(w in name for w in ("重要提示","公司简介","管理层讨论","公司治理","环境","重要事项","股份变动","优先股","债券","财务报告")):
                if i>16 and not found:
                    found.append(old)
                found.append(s)
    return " / ".join(dict.fromkeys(found)) if found else old

def pages_for(code):
    previous="封面及目录"
    with (PAGES/(code+".jsonl")).open(encoding="utf8") as file:
        for line in file:
            page=json.loads(line)
            page["section"]=chapter(page["raw"],previous)
            previous=page["section"].split(" / ")[-1]
            yield page
def extract(info):
    code=info["code"]
    path = PDF / f"{code}.pdf"
    if hashlib.sha256(path.read_bytes()).hexdigest()!=info["sha256"]:
        raise ValueError(f"{code} 与来源清单不符")
    target=PAGES/(code+".jsonl")
    label="封面及目录"
    with pdfplumber.open(path) as doc, target.with_suffix(".part").open("w",encoding="utf8") as out:
        for p in doc.pages:
            text=p.extract_text(x_tolerance=2) or ""
            label=chapter(text,label.split(" / ")[-1])
            # 去掉填色背景矩形，保留成表的细线与窄矩形。否则一行常被切成多行。
            pp=p.filter(lambda x:x["object_type"]!="rect" or min(x["width"],x["height"])<2.2)
            tables=[]
            for t in pp.find_tables():
                rows=[[clean(c) if c is not None else None for c in row] for row in t.extract(x_tolerance=2)]
                if rows and len(rows[0])>=2 and sum(bool(c) for row in rows for c in row)>=2:
                    tables.append(dict(box=[round(x,1) for x in t.bbox],rows=rows))
            def outside(x):
                if x["object_type"]!="char": return False
                cx=(x["x0"]+x["x1"])/2
                cy=(x["top"]+x["bottom"])/2
                return not any(a<=cx<=b and y<=cy<=z for a,y,b,z in boxes)
            boxes=[t["box"] for t in tables]
            prose=p.filter(outside).extract_text(x_tolerance=2) if boxes else text
            out.write(dump(dict(page=p.page_number,section=label,raw=text,prose=prose,tables=tables))+"\n")
            p.close()
        n=len(doc.pages)
    target.with_suffix(".part").replace(target)
    print(info["name"],n,flush=True)
    return n

def split_text(s,limit=460):
    s="\n".join(line.strip() for line in s.splitlines() if not re.fullmatch(r"[\s~\-—]*\d{1,3}[\s~\-—]*|.{0,40}2024\s*年年?度报告全文",line.strip()))
    s=re.sub(r"(?<=[\u4e00-\u9fff，、])\n(?=[\u4e00-\u9fff])","",s)
    while s:
        cut=len(s)
        if cut>limit:
            cut=max(s.rfind(ch,limit//2,limit) for ch in "。！？\n")+1 or limit
        piece=s[:cut].strip()
        if piece: yield piece
        s=s[cut:]

def chunks(info):
    code=info["code"]
    name=unicodedata.normalize("NFKC",info["name"])
    prior=None
    for p in pages_for(code):
        base=dict(code=code,name=name,page=p["page"],section=p["section"])
        prefix=f'{code}-P{p["page"]:03}'
        for k,s in enumerate(split_text(p["prose"]),1):
            yield dict(**base,id=f"{prefix}-S{k}",kind="段落",text=s)
        previous,prior=prior,None
        for k,t in enumerate(p["tables"],1):
            rows=t["rows"]
            heading=[]
            copied=None
            if k==1 and previous and len(previous[0])==len(rows[0]) and t["box"][1]<130 and \
               any(re.search(r"[\d,]{2,}\.",str(x)) for x in rows[0]) and previous[1]==p['section']:
                heading=[previous[0]]
                copied=p["page"]-1
            if not copied and any(re.search("2024年|第一季度|本报告期|项目|本期发生额|期末余额|营业成本|金额",c or "") for c in rows[0]):
                heading=[rows[0]]
                if len(rows)>1 and any(re.match("金额|占营业收入|调整前|调整后|账面余额",c or "") for c in rows[1]):
                    heading.append(rows[1])
            if heading and t["box"][3]>690: prior=(heading[0],p["section"])
            start=len(heading) if not copied else 0
            if start==len(rows): start=0; heading=[]
            while start<len(rows):
                stop=start+1
                while stop<len(rows) and stop-start<12 and sum(len(c or "") for r in rows[start:stop+1] for c in r)<690:
                    stop+=1
                matrix=heading+rows[start:stop]
                text="\n".join(" | ".join(c or "" for c in r) for r in matrix)
                yield dict(**base,id=f"{prefix}-T{k}R{start+1}",kind="表格",text=text,rows=matrix,
                           table=k,first=start+1,header=len(heading),header_page=copied)
                start=stop

def combine(items):
    stats=[]
    with BLOCKS.open("w",encoding="utf8") as out:
        for info in items:
            pages=list(pages_for(info["code"]))
            count=0
            for x in chunks(info):
                out.write(dump(x)+"\n")
                count+=1
            stats.append(dict(code=info["code"],name=info["name"],pages=len(pages),tables=sum(len(p["tables"]) for p in pages),
                              chunks=count,empty=[p["page"] for p in pages if not p["raw"].strip()],
                              sections=list(dict.fromkeys(p["section"] for p in pages))))
    (DATA/"stats.json").write_text(json.dumps(stats,ensure_ascii=False,indent=2),"utf8")
    print({k:sum(r[k] for r in stats) for k in ("pages","tables","chunks")})

if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("--workers",type=int,default=3)
    ap.add_argument("--reuse",action="store_true",help="复用本地逐页提取结果，只重新切块")
    options=ap.parse_args()
    PAGES.mkdir(parents=True,exist_ok=True)
    items=json.loads(SRC.read_text("utf8"))
    start=time.perf_counter()
    if not options.reuse:
        with ProcessPoolExecutor(options.workers) as pool:
            list(pool.map(extract,items))
    combine(items)
    print("用时 %.1f 秒"%(time.perf_counter()-start))
