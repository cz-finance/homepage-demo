"""问答界面。本地启动，不向外部模型传送问题或文本。"""
import argparse, json, re, webbrowser
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import urlparse,parse_qs
from qa import QA,ROOT,DATA

class Handler(BaseHTTPRequestHandler):
    def send_content(self,data,kind):
        self.send_response(200)
        self.send_header("Content-Type",kind)
        self.send_header("Content-Length",str(len(data)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.end_headers()
        self.wfile.write(data)
    def obj(self,data):
        self.send_content(json.dumps(data,ensure_ascii=False).encode(),"application/json; charset=utf-8")
    def do_GET(self):
        url=urlparse(self.path)
        if url.path=="/":
            return self.send_content((ROOT/"index.html").read_bytes(),"text/html; charset=utf-8")
        if url.path=="/info":
            return self.obj(dict(stats=engine.stats,examples=json.loads((ROOT/"questions.json").read_text("utf8"))))
        if url.path=="/ask":
            params=parse_qs(url.query)
            q=params.get("q",[""])[0].strip()
            if not 1<=len(q)<=220: return self.send_error(400)
            return self.obj(engine.ask(q,params.get("baseline")==["1"]))
        if re.fullmatch("/pdf/[0-9]{6}",url.path):
            code=url.path.rsplit("/",1)[1]
            p=DATA/"pdf"/(code+".pdf")
            if code in engine.sources and p.is_file():return self.send_content(p.read_bytes(),"application/pdf")
        self.send_error(404)
    def log_message(self,*args):pass

if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("--port",type=int,default=8765)
    ap.add_argument("--open",action="store_true")
    args=ap.parse_args()
    engine=QA()
    with ThreadingHTTPServer(("127.0.0.1",args.port),Handler) as server:
        address="http://127.0.0.1:%s/"%server.server_port
        print(address,flush=True)
        if args.open:webbrowser.open(address)
        try:server.serve_forever()
        except KeyboardInterrupt:pass
