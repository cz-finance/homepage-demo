"""逐题重跑。评分信息与检索、作答完全分离。"""
import json
from decimal import Decimal
from qa import QA,ROOT

# 依巨潮原报告第二节逐页核对。代码、PDF 页、本年营收、本年归母、上年归母（元）。
REFERENCE="""000568 8 31196248208.33 13472986476.01 13246394700.59
000596 7 23577928065.99 5517251073.10 4589164052.80
000729 11 14667016921.50 1055678539.28 644714424.03
000799 8 1423329132.44 12493289.41 547812758.32
000858 7 89175178322.70 31853172533.98 30210585269.30
000860 7 9125832461.81 231171053.79 -295598061.91
000869 8 3277278347 305210999 532438907
000929 7 210529976.66 -99869954.23 -46720689.86
000995 7 172394180.24 27700337.57 -15009369.05
002304 7 28876296993.56 6673388602.12 10015930040.27
002461 7 5731079366.33 810273197.13 623507931.85
002646 8 1254840734.21 42135340.70 89581301.49"""
GOLD={c:(int(p),Decimal(v),Decimal(e),Decimal(a)) for c,p,v,e,a in (s.split() for s in REFERENCE.splitlines())}
# 题型、参考答案、要求出现的信息、可接受的引用页、复核说明。
CHECKS=[
("指标","89,175,178,322.70 元，同比增长 7.09%。",["891.75 亿元","增长 7.09%"],[("000858",7)],"取营业收入行，区别于酒类收入。"),
("指标","扣非归母为 1,040,637,380.31 元，同比增长 108.03%。",["10.41 亿元","增长 108.03%"],[("000729",11)],"核对扣非行，普通归母净利润的同比增幅为 63.74%。"),
("续表","期末总资产 40,522,413,702.09 元。",["405.22 亿元"],[("000596",8)],"第 7 页开始的表在第 8 页延续。总资产应读年末列。"),
("指标","经营现金流净额为 −84,812,942.62 元。",["-8481.29 万元"],[("000929",7)],"核对负号和万元换算。"),
("渠道","直销模式收入为 34,388,776,115.28 元，占公司营业收入的 38.56%。",["343.89 亿元","38.56%"],[("000858",13)],"分母是公司营业收入。直销行的 12.89% 是同比。"),
("原因","按管理层原文，销售商品收到的现金减少，支付的税费也减少。",["销售商品收到的现金减少","支付的税费减少"],[("000799",18)],"按管理层披露是否复述完整评分。支付税费减少会抵消部分流入降幅，不能把两项都当成负贡献。"),
("全景","五粮液 891.75 亿元、泸州老窖 311.96 亿元、洋河股份 288.76 亿元。",["五粮液 891.75","泸州老窖 311.96","洋河股份 288.76"],[("000858",7),("000568",8),("002304",7)],"对照十二份原表金额后排序。合并营收含非酒类业务。"),
("全景","顺鑫农业和皇台酒业共 2 家。",["2 家","顺鑫农业","皇台酒业"],[("000860",7),("000995",7)],"逐家检验上年归母为负、本年为正，避免把亏损收窄算作扭亏。"),
("产品占比","69.60 ÷ 400.44 ≈ 17.38%，两项单位均为万千升。",["17.38%","69.60","400.44"],[("000729",2),("000729",17)],"同段核对两项销量且单位一致后再相除。"),
("跨公司计算","泸州老窖 43.19%，洋河股份 23.11%，相差 20.08 个百分点。",["43.19%","23.11%","20.08 个百分点"],[("000568",8),("002304",7)],"分别用归母净利润除以营业收入，以未舍入的比率相减。")
]

def judge(n,r):
    typ,expected,keys,pages,note=CHECKS[n-1]
    refs=[r["hits"][j-1] for j in r["refs"]]
    locations={(d["code"],d["page"]) for d in refs}
    ok=(r["status"]=="已作答" and all(k in r["answer"] for k in keys)
        and (bool(locations&set(pages)) if n==9 else locations==set(pages)))
    if n in (7,8):
        link={d["code"]:d["page"] for d in r["hits"]}
        ok &= link=={c:x[0] for c,x in GOLD.items()}
        ok &= len(r["items"])==12
        for item in r["items"]:
            p,rev,net,prev=GOLD[item["code"]]
            ok &= Decimal(item["value"])==(rev if n==7 else net)
            if n==8: ok &= Decimal(item["prior"])==prev and item["match"]==(prev<0<net)
        if n==7:
            ok &= [v["code"] for v in r["items"]]==sorted(GOLD,key=lambda code:-GOLD[code][1])
    if not ok:
        note=("产品介绍和其他含“比例”的表格排进前四，未召回同时列出两项销量的段落。首轮也缺少同单位相除规则，未给出比例。"
              if n==9 and not any(x["page"] in [2,17] for x in r["hits"]) else "未完整通过数值、出处或样本覆盖检查，请对照答案和证据复核。")
    return dict(type=typ,reference=expected,correct=ok,review=note)

def run():
    qa=QA()
    qs=json.loads((ROOT/"questions.json").read_text("utf8"))
    assert len(qs)==len(CHECKS)==10
    records=[]
    for baseline in (True,False):
        for n,q in enumerate(qs,1):
            r=qa.ask(q,baseline)
            rec=dict(run="首轮" if baseline else "改进后",number=n,**judge(n,r),**r)
            # 公共记录只保留可复查的定位、检索分数和回答，不复制整段年报及无关个人资料。
            rec["hits"]=[{k:v for k,v in h.items() if k not in ("text","rows")} for h in r["hits"]]
            records.append(rec)
    (ROOT/"results.json").write_text(json.dumps(records,ensure_ascii=False,indent=2)+"\n","utf8")
    out=["# 年报问答逐题记录","",
         "以 2024 年年报首次披露版本为准。引用页为 PDF 自第 1 页起的页序。完整的候选分数、召回顺序及证据链接见 [results.json](results.json)。",
         "","回答须同时满足要点、金额或比率、引用页检查。全景题还要逐家匹配 12 家的原始金额、年份及顺序或符号。仅定位、不回答均记未通过。",
         "","| 轮次 | 通过 | 说明 |","|---|---:|---|"]
    for name in ("首轮","改进后"):
        score=sum(x["correct"] for x in records if x["run"]==name)
        print(name,score,"/ 10")
        out.append(f'| {name} | {score}/10 | '+("固定 10 题，记录最终返回的全部块。" if name=="首轮" else "同题回测，仅增加同段销量约束和比值计算。不能据此估计新题表现。")+" |")
    for i in range(10):
        first,last=records[i],records[i+10]
        out+=["",f'## {i+1:02d}　{first["question"]}',"",f'**{first["type"]}**　参考答案为{first["reference"]}',""]
        for r in (first,last):
            out+=['**'+r["run"]+" · "+("通过" if r["correct"] else "未通过")+"**　"+r["answer"],"",r["review"],""]
            if r is last and first["hits"]==last["hits"]:
                out.append("改进后的召回块与首轮相同。")
                continue
            out += ["| 次序 | 公司及原页 | 块编号 | 章节 | BM25 | 向量余弦 | 用于回答 |",
                    "|---:|---|---|---|---:|---:|---|"]
            for j,d in enumerate(r["hits"],1):
                out.append(f'| {j} | [{d["name"]} p.{d["page"]}]({d["url"]}) | {d["id"]} | {d["section"]} | {d["bm25"]:.2f} | {d["cosine"]:.3f} | '+("引用" if j in r["refs"] else ("纳入比较" if i in (6,7) else "候选"))+" |")
            out.append("")
    (ROOT/"results.md").write_text("\n".join(out)+"\n","utf8")
if __name__=="__main__":run()
