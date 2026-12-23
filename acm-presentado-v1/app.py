from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
from urllib.request import Request, build_opener, HTTPRedirectHandler
import os, json, socket, ipaddress
from pathlib import Path

ALLOWED_HOSTS = (
    "ficha.info", "remax.com.ar", "zonaprop.com.ar", "argenprop.com",
    "tokkobroker.com", "propia.com.ar"
)

def allowed_host(host):
    host = (host or "").lower().rstrip(".")
    return any(host == root or host.endswith("." + root) for root in ALLOWED_HOSTS)

def validate_url(url):
    u = urlparse(url)
    host = u.hostname or ""
    if u.scheme != "https" or u.username or u.password or u.port not in (443, None):
        raise ValueError("El link debe ser HTTPS y no contener credenciales.")
    if not allowed_host(host):
        raise ValueError("Portal no admitido todavía para lectura automática.")
    addrs = socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
    if not addrs:
        raise ValueError("No se pudo resolver el portal.")
    for a in addrs:
        ip = ipaddress.ip_address(a[4][0])
        if not ip.is_global:
            raise ValueError("Red no autorizada.")
    return u

class SafeRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        validate_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)

class Handler(BaseHTTPRequestHandler):
    def send_body(self, status, body, content_type="application/json; charset=utf-8"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        p = urlparse(self.path)
        try:
            if p.path == "/healthz":
                return self.send_body(200, b'{"ok":true}')
            if p.path == "/":
                body = Path(__file__).with_name("index.html").read_bytes()
                return self.send_body(200, body, "text/html; charset=utf-8")
            if p.path == "/api/read":
                qs = parse_qs(p.query)
                if "url" not in qs or not qs["url"]:
                    raise ValueError("Falta el link de la publicación.")
                url = qs["url"][0]
                validate_url(url)
                opener = build_opener(SafeRedirect())
                req = Request(url, headers={
                    "User-Agent": "Mozilla/5.0 (compatible; LMFlowACMPresentado/2.0)",
                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                    "Accept-Language": "es-AR,es;q=0.9,en;q=0.6",
                })
                with opener.open(req, timeout=18) as r:
                    raw = r.read(3000001)
                    if len(raw) > 3000000:
                        raise ValueError("La publicación es demasiado extensa para leerla automáticamente.")
                    charset = r.headers.get_content_charset() or "utf-8"
                    html = raw.decode(charset, errors="replace")
                    body = json.dumps({"html": html, "final_url": r.geturl()}, ensure_ascii=False).encode("utf-8")
                    return self.send_body(200, body)
            return self.send_body(404, b'{"error":"No encontrado"}')
        except Exception as e:
            body = json.dumps({"error": str(e)}, ensure_ascii=False).encode("utf-8")
            return self.send_body(422, body)

    def log_message(self, fmt, *args):
        pass

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "10000"))
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
