from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
from urllib.request import Request, build_opener, HTTPRedirectHandler
from html.parser import HTMLParser
from html import unescape
import os, json, socket, ipaddress, re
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

def decimal_number(v):
    s = re.sub(r"[^0-9,.\-]", "", str(v or "")).strip()
    if not s:
        return None
    if re.fullmatch(r"\d{1,3}([.,]\d{3})+", s):
        s = re.sub(r"[.,]", "", s)
    elif "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    else:
        s = s.replace(",", ".")
    try:
        n = float(s)
        if n <= 0:
            return None
        return int(n) if n.is_integer() else round(n, 4)
    except Exception:
        return None

class VisibleTextParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts=[]
        self.skip=0
        self.meta={}
        self.in_title=False
        self.title=[]
    def handle_starttag(self, tag, attrs):
        a=dict(attrs)
        if tag in ("script","style","noscript"):
            self.skip += 1
        if tag=="title":
            self.in_title=True
        if tag=="meta":
            key=(a.get("property") or a.get("name") or "").lower()
            if key and a.get("content"):
                self.meta[key]=a.get("content")
    def handle_endtag(self, tag):
        if tag in ("script","style","noscript") and self.skip:
            self.skip -= 1
        if tag=="title":
            self.in_title=False
        if tag in ("p","div","li","td","dd","dt","section","br","h1","h2","h3","h4"):
            self.parts.append(" ")
    def handle_data(self, data):
        if self.in_title:
            self.title.append(data)
        if not self.skip:
            self.parts.append(data)

def first_number(text, patterns):
    for p in patterns:
        m=re.search(p,text,re.I|re.S)
        if m:
            n=decimal_number(m.group(1))
            if n:
                return n
    return None

def parse_listing(html_text, url):
    p=VisibleTextParser()
    try:
        p.feed(html_text)
    except Exception:
        pass
    text=re.sub(r"\s+"," ",unescape(" ".join(p.parts))).strip()
    title=(p.meta.get("og:title") or "".join(p.title) or "").strip()
    desc=(p.meta.get("og:description") or "").strip()
    all_text=re.sub(r"\s+"," ",f"{title} {desc} {text}").strip()
    out={}

    price=first_number(all_text,[
        r"(?:USD|U\$S|US\$|U\$D)\s*([0-9][0-9.,]*)",
        r"\bprecio\s*[:\-]?\s*(?:USD|U\$S|US\$)?\s*([0-9][0-9.,]*)",
    ])
    if price: out["price"]=price

    covered=first_number(all_text,[
        r"(?:Superficie\s+cubierta|Sup\.?\s*cubierta)\s*[:\-]?\s*([0-9][0-9.,]*)",
        r"([0-9][0-9.,]*)\s*m\s*[²2]\s*cubiert[ao]s?",
        r"cubiert[ao]s?\s*[:\-]?\s*([0-9][0-9.,]*)\s*m\s*[²2]",
    ])
    if covered: out["covered"]=covered

    total=first_number(all_text,[
        r"(?:Total\s+construido|Superficie\s+total|Sup\.?\s*total)\s*[:\-]?\s*([0-9][0-9.,]*)",
        r"([0-9][0-9.,]*)\s*m\s*[²2]\s*(?:construid[ao]s?|totales?)",
    ])
    if total: out["total"]=total

    land=first_number(all_text,[
        r"(?:Superficie\s+(?:de\s+)?terreno|Terreno)\s*[:\-]?\s*([0-9][0-9.,]*)",
        r"([0-9][0-9.,]*)\s*m\s*[²2]\s*(?:de\s+)?terreno",
    ])
    if land: out["land"]=land

    m=re.search(r"\b(\d+)\s+dormitorios?\b",all_text,re.I)
    if m: out["bedrooms"]=m.group(1)
    m=re.search(r"\b(\d+)\s+baños?\b",all_text,re.I)
    if m: out["bathrooms"]=m.group(1)

    low=all_text.lower()
    if re.search(r"\bph\b",low): out["type"]="PH"
    elif "departamento" in low or "depto" in low: out["type"]="Departamento"
    elif re.search(r"\bcasa\b",low): out["type"]="Casa"
    elif "terreno" in low or "lote" in low: out["type"]="Terreno"
    elif re.search(r"\blocal\b",low): out["type"]="Local comercial"
    elif "galpón" in low or "galpon" in low: out["type"]="Galpón"

    # Calle y altura: prioriza títulos, luego texto.
    street_re=r"([A-ZÁÉÍÓÚÑa-záéíóúñ][A-ZÁÉÍÓÚÑa-záéíóúñ .'\-]{1,45}(?:\s+al)?\s+\d{2,5})"
    for source in (title, text[:2500]):
        candidates=re.findall(street_re,source)
        candidates=[re.sub(r"\s+"," ",x).strip(" -|") for x in candidates]
        candidates=[x for x in candidates if not re.match(r"^[A-Z]{2,5}\d",x)]
        if candidates:
            out["address"]=min(candidates,key=len)
            break
    if "address" not in out and title:
        out["address"]=re.sub(r"\s*[-|].*$","",title).strip()

    image=p.meta.get("og:image") or p.meta.get("og:image:secure_url")
    if image:
        out["photo"]=image

    out["notes"]="Lectura automática del portal. Precio y superficies deben revisarse antes de emitir el ACM."
    return out

def fetch_listing(url):
    validate_url(url)
    opener = build_opener(SafeRedirect())
    req = Request(url, headers={
        "User-Agent": "Mozilla/5.0 (compatible; LMFlowACMPresentado/2.1)",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "es-AR,es;q=0.9,en;q=0.6",
    })
    with opener.open(req, timeout=18) as r:
        raw = r.read(3000001)
        if len(raw) > 3000000:
            raise ValueError("La publicación es demasiado extensa para leerla automáticamente.")
        charset = r.headers.get_content_charset() or "utf-8"
        html_text = raw.decode(charset, errors="replace")
        return html_text, r.geturl()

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
                return self.send_body(200, b'{"ok":true,"version":"2.1"}')
            if p.path == "/":
                body = Path(__file__).with_name("index.html").read_bytes()
                return self.send_body(200, body, "text/html; charset=utf-8")
            if p.path == "/api/read":
                qs = parse_qs(p.query)
                if "url" not in qs or not qs["url"]:
                    raise ValueError("Falta el link de la publicación.")
                url = qs["url"][0]
                html_text, final_url = fetch_listing(url)
                parsed = parse_listing(html_text, final_url)
                body = json.dumps({"html": html_text, "final_url": final_url, "parsed": parsed}, ensure_ascii=False).encode("utf-8")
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
