"""首次用 --discover 从巨潮搜索原始版本。默认按已审定的 sources.json 下载并验哈希。"""
import argparse, json, hashlib, re, time
from pathlib import Path
from urllib import request, parse
from concurrent.futures import ThreadPoolExecutor

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "sources.json"
PDF = ROOT / "data" / "pdf"
CODES = "000568 000596 000729 000799 000858 000860 000869 000929 000995 002304 002461 002646".split()
HOME = "https://www.cninfo.com.cn"

def get(url, data=None):
    for attempt in range(4):
        try:
            headers = {"User-Agent":"Mozilla/5.0", "Referer": HOME + "/", "Accept":"*/*"}
            if data:
                headers["X-Requested-With"] = "XMLHttpRequest"
            req = request.Request(url, parse.urlencode(data).encode() if data else None, headers)
            with request.urlopen(req,timeout=45) as response:
                return response.read()
        except OSError:
            if attempt==3: raise
            time.sleep(2 ** attempt)

def discover():
    companies = json.loads(get(HOME+"/new/data/szse_stock.json"))["stockList"]
    records = []
    for code in CODES:
        org = next(x['orgId'] for x in companies if x["code"]==code)
        params = dict(pageNum=1,pageSize=30,column="szse",tabName="fulltext",plate="",
                      stock=code+","+org,searchkey="",secid="",category="category_ndbg_szsh",
                      trade="",seDate="2025-01-01~2025-05-01",sortName="",sortType="",isHLtitle="true")
        rows = json.loads(get(HOME + "/new/hisAnnouncement/query",params))["announcements"] or []
        hits = [x for x in rows if "2024" in x["announcementTitle"] and
                "年度报告" in x["announcementTitle"] and not re.search("摘要|英文|外文|取消|审计|更正|更新|修订|说明|公告|意见|提示", x["announcementTitle"])]
        if not hits: raise ValueError((code, [x['announcementTitle'] for x in rows]))
        row = min(hits,key=lambda x:x["announcementTime"])
        records.append(dict(code=code,name=re.sub(r'\s+', '', row['secName']),
                            title=re.sub(r"<[^>]+>", "", row["announcementTitle"]),
                            url="https://static.cninfo.com.cn/" + row['adjunctUrl'].lstrip("/")))
        print(records[-1],flush=True)
        time.sleep(.45)
    return records

def download(info):
    file = PDF / (info["code"]+".pdf")
    if not info["url"].startswith("https://static.cninfo.com.cn/finalpage/"):
        raise ValueError(info["url"])
    b = file.read_bytes() if file.exists() else get(info["url"])
    sha = hashlib.sha256(b).hexdigest()
    if not b.startswith(b"%PDF-") or len(b)<250000 or sha!=info.get('sha256',sha):
        raise ValueError(f"{info['code']} 内容或哈希异常，请核对源文件。")
    if not file.exists(): file.write_bytes(b)
    print(info["name"],len(b),sha[:12],flush=True)
    return {**info,"sha256":sha}

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--discover",action="store_true")
    args=ap.parse_args()
    PDF.mkdir(parents=True,exist_ok=True)
    items = discover() if args.discover else json.loads(SRC.read_text("utf8"))
    if args.discover: SRC.write_text(json.dumps(items,ensure_ascii=False,indent=2)+"\n","utf8")
    with ThreadPoolExecutor(3) as pool: result = list(pool.map(download,items))
    if args.discover: SRC.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n","utf8")
