"""建库后运行 python -m unittest -v。"""
import hashlib
import json
import unittest
from qa import QA,ROOT,DATA,volume_share
from evaluate import judge

class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine=QA()
        cls.qs=json.loads((ROOT/"questions.json").read_text("utf8"))

    def test_reports(self):
        self.assertEqual(len(self.engine.sources),12)
        for c,s in self.engine.sources.items():
            self.assertEqual(hashlib.sha256((DATA/"pdf"/(c+".pdf")).read_bytes()).hexdigest(),s["sha256"])

    def test_chunks(self):
        idx=self.engine.idx
        self.assertEqual(len(idx.docs),len({d["id"] for d in idx.docs}))
        self.assertEqual(idx.emb.shape,(len(idx.docs),128))
        lengths={s["code"]:s["pages"] for s in self.engine.stats}
        for d in idx.docs:
            self.assertTrue(d["name"] and d["section"] and 1<=d["page"]<=lengths[d["code"]])
            if d["kind"]=="表格":
                self.assertEqual(len({len(row) for row in d["rows"]}),1)

    def test_question_sets(self):
        for base in (True,False):
            passed=[]
            for n,q in enumerate(self.qs,1):
                r=self.engine.ask(q,base)
                for j in r["refs"]:
                    h=r["hits"][j-1]
                    self.assertTrue(h["url"].endswith("#page="+str(h["page"])))
                passed.append(judge(n,r)["correct"])
            self.assertEqual([i+1 for i,v in enumerate(passed) if not v],[9] if base else [])

    def test_other_queries(self):
        for q,answer in [("002461的归母净利润是多少？","8.10 亿元"),("五粮液2023年营收","832.72 亿元"),
                         ("所有公司中哪家公司基本每股收益最低？","兰州黄河"),("12家公司中有哪些亏损？","兰州黄河")]:
            self.assertIn(answer,self.engine.ask(q)["answer"])
        answer=self.engine.ask("五粮液2024年营收和归母净利润分别是多少？")["answer"]
        self.assertIn("891.75",answer)
        self.assertIn("318.53",answer)

    def test_limits(self):
        for q in ["五粮液2025年营业收入","贵州茅台2024年营收","洋河股份上半年营业收入"]:
            self.assertEqual(self.engine.ask(q)["status"],"未作答")
        self.assertIsNone(volume_share("A1销量占全年啤酒销量",dict(kind="段落",text="啤酒销量50万吨，其中A1销量10万千升。")))

if __name__=="__main__":unittest.main()
