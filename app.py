from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
from urllib.request import Request, build_opener, HTTPRedirectHandler
import os, json, socket, ipaddress
from pathlib import Path
HOSTS=("ficha.info","tokkobroker.com","argenprop.com","zonaprop.com.ar","remax.com.ar")
def validate(url):
    u=urlparse(url)
    h=u.hostname or ""
    if u.scheme!="https" or u.username or u.password or u.port not in (443,None) or not any(h==x or h.endswith("."+x) for x in HOSTS):
        raise ValueError("Portal no admitido")
    if not all(ipaddress.ip_address(a[4][0]).is_global for a in socket.getaddrinfo(h,443)):
        raise ValueError("Red no autorizada")
class Redirect(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        validate(newurl)
        return super().redirect_request(req,fp,code,msg,headers,newurl)
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        p=urlparse(self.path)
        status=200
        typ="application/json"
        try:
            if p.path=="/healthz": body=b'{"ok":true}'
            elif p.path=="/":
                body=Path(__file__).with_name("index.html").read_bytes()
                typ="text/html; charset=utf-8"
            elif p.path=="/api/read":
                url=parse_qs(p.query)["url"][0]
                validate(url)
                with build_opener(Redirect()).open(Request(url,headers={"User-Agent":"LMFlowACM/1.0","Accept":"text/html"}),timeout=15) as r:
                    raw=r.read(2500001)
                    if len(raw)>2500000: raise ValueError("Ficha demasiado extensa")
                    body=json.dumps({"html":raw.decode(r.headers.get_content_charset() or "utf-8",errors="replace")}).encode()
            else: status=404;body=b'{}'
        except Exception as e:
            status=422;body=json.dumps({"error":str(e)}).encode()
        self.send_response(status)
        self.send_header("Content-Type",typ)
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Cache-Control","no-store")
        self.end_headers()
        self.wfile.write(body)
if __name__=="__main__":
    ThreadingHTTPServer(("0.0.0.0",int(os.environ.get("PORT",10000))),Handler).serve_forever()
