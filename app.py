"""Private, authenticated Meu Repertório fork. REST routes remain compatible with API Cifras."""
import os
import json
import re
import secrets
import time
from collections import deque
from threading import Lock
from urllib.parse import urlsplit

import requests
from bs4 import BeautifulSoup
from flask import Flask, jsonify, request

app = Flask(__name__)
app.config.update(DEBUG=False, TESTING=False, MAX_CONTENT_LENGTH=4096)
HOST = "www.cifraclub.com.br"
SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,119}")
PATH = re.compile(r"/([a-z0-9][a-z0-9-]{0,119})/([a-z0-9][a-z0-9-]{0,119})/?")
DEMO_PATH = "meu-repertorio/cancao-de-teste"
DEMO_HTML = """<!doctype html><html lang="pt-BR"><head>
<title>Canção de teste (original)</title></head><body>
<nav>Meu Repertório</nav><h1>Canção de teste</h1>
<pre>Tom: C<br>Capotraste: 2
[Intro]
<b>C</b> <b>G</b> <b>Am</b> <b>F</b>
[Verso]
C                  G
Meu violão encontra um caminho
Am                    F
Cada acorde desenha um destino
[Solo]
e|--0-3-5--|
B|---------|</pre>
<footer>Exemplo original de extração; não corresponde a uma música publicada.</footer>
</body></html>"""
calls = deque()
lock = Lock()

def mode():
    return "live" if os.getenv("CIFRA_LIVE_ENABLED") == "1" else "demo"

def catalog():
    if mode() == "demo":
        return {DEMO_PATH}
    entries = set()
    for item in os.getenv("CIFRA_ALLOWED_SONGS", "").split(","):
        item = item.strip().strip("/")
        if PATH.fullmatch("/" + item):
            entries.add(item)
    return entries

def canonical_url(path):
    return "https://" + HOST + "/" + path + "/"

def parse_song_url(raw):
    if not raw or len(raw) > 400 or any(ord(c) < 32 for c in raw):
        return None
    try:
        u = urlsplit(raw)
        match = PATH.fullmatch(u.path)
        if (u.scheme != "https" or u.netloc.lower() not in (HOST, "cifraclub.com.br")
                or u.query or u.fragment or not match):
            return None
        return "/".join(match.groups())
    except ValueError:
        return None

def pretty(s):
    return s.replace("-", " ").title()

def error(message, status):
    return jsonify(success=False, error=message), status

@app.before_request
def guard():
    # Health and landing disclose no credential/content. All other routes fail closed.
    if request.endpoint in ("health",):
        return None
    key = os.getenv("CIFRA_API_TOKEN", "")
    if len(key) < 32 or not re.fullmatch(r"[A-Za-z0-9_+/=-]{32,256}", key):
        return error("Servidor sem chave válida.", 503)
    supplied = request.headers.get("Authorization", "")
    if not secrets.compare_digest(supplied.encode("utf-8"), ("Bearer " + key).encode("utf-8")):
        return error("Chave de acesso ausente ou inválida.", 401)
    # One worker, two threads on Render. Limit authenticated requests without storing IPs.
    with lock:
        now = time.monotonic()
        while calls and now - calls[0] >= 60:
            calls.popleft()
        if len(calls) >= 20:
            return error("Limite de consultas por minuto.", 429)
        calls.append(now)
    if len(request.query_string) > 1200:
        return error("Consulta muito longa.", 400)

@app.after_request
def security_headers(response):
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response

@app.get("/")
@app.get("/health")
def health():
    return jsonify(status="healthy", service="Meu Repertório", mode=mode(), search_version="4.2")

@app.get("/artist/<artist_slug>")
@app.get("/artist/<artist_slug>/songs")
def artist(artist_slug):
    if not SLUG.fullmatch(artist_slug):
        return error("Artista inválido.", 400)
    items = []
    for path in sorted(catalog()):
        a, name = path.split("/")
        if a == artist_slug:
            title = "Canção de teste" if mode() == "demo" else pretty(name)
            items.append({"name": title, "url": canonical_url(path), "artist": a})
    return jsonify(artist=pretty(artist_slug), count=len(items), songs=items, demo=mode()=="demo")

def extract_cifra_html(raw):
    """Parse only preformatted blocks; preserve chord spacing and line breaks.
    This function does not contact the network or render the HTML."""
    if not raw or len(raw) > 2 * 1024 * 1024:
        return None
    soup = BeautifulSoup(raw, "html.parser")
    for tag in soup.find_all(["script", "style", "iframe", "object", "template", "noscript"]):
        tag.decompose()
    parts = []
    for block in soup.find_all(["pre", "textarea"]):
        for br in block.find_all("br"):
            br.replace_with("\n")
        value = block.get_text().replace("\r\n", "\n").replace("\r", "\n").replace("\xa0", " ")
        # Chord-only rows, inline ChordPro, or tablature rows.
        chord = r"[A-G](?:#|b)?(?:m|maj|min|sus|add|dim|aug)?[0-9]*(?:/[A-G](?:#|b)?)?"
        musical = any(re.fullmatch(r"\s*"+chord+r"(?:\s+"+chord+r")+\s*", line)
                      or re.search(r"\["+chord+r"\]",line)
                      or re.match(r"\s*[eEABDG][|][-0-9hpb/\\x~ ]{2,}",line)
                      for line in value.splitlines())
        if value.strip() and musical:
            parts.append(value.strip("\r\n"))
    if not parts:
        return None
    result = "\n\n".join(parts)
    return result if len(result) <= 500000 else None

@app.get("/extract/demo")
def extract_demo():
    text = extract_cifra_html(DEMO_HTML)
    if not text:
        return error("Falha ao extrair a demonstração original.", 500)
    return jsonify(success=True, demo=True, title="Canção de teste (demonstração)",
                   artist="Meu Repertório", cifra=text, extractor="html-pre")

def fetch_authorized_song(path):
    """Only exact configured HTTPS paths, never caller-provided netloc or redirects."""
    started = time.monotonic()
    with requests.Session() as session:
        with session.get(canonical_url(path), headers={"User-Agent": "MeuRepertorio/3.1 (personal authorized access)"},
                         timeout=(5, 8), allow_redirects=False, stream=True) as response:
            if response.status_code != 200:
                return None, response.status_code
            kind = response.headers.get("Content-Type", "").lower()
            if "text/html" not in kind:
                return None, 502
            body = bytearray()
            for chunk in response.iter_content(chunk_size=16384):
                body.extend(chunk)
                if len(body) > 2 * 1024 * 1024 or time.monotonic() - started > 15:
                    return None, 502
    text = extract_cifra_html(body)
    return (text, 200) if text else (None, 404)


@app.get("/cifra")
def cifra():
    path = parse_song_url(request.args.get("url", ""))
    if not path:
        return error("Informe um link HTTPS de música do domínio permitido.", 400)
    if path not in catalog():
        return error("Música fora do catálogo autorizado para este teste.", 404)
    if mode() == "demo":
        return extract_demo()
    try:
        text, status = fetch_authorized_song(path)
    except requests.RequestException:
        return error("Fonte indisponível.", 502)
    if status != 200:
        code = status if status in (403,404,429) else 502
        return error("Fonte não retornou cifra autorizada.", code)
    return jsonify(success=True, demo=False, url=canonical_url(path), cifra=text)


# Discover reference pages only. Never fetch the result page in this route.
SERPER_ENDPOINT = "https://google.serper.dev/search"
SEARCH_HOSTS = {
    "cifraclub.com.br": "Cifra Club", "www.cifraclub.com.br": "Cifra Club",
    "cifra.com.br": "Cifra.com.br", "www.cifra.com.br": "Cifra.com.br",
    "cifras.com.br": "Cifras.com.br", "www.cifras.com.br": "Cifras.com.br",
    "vagalume.com.br": "Vagalume", "www.vagalume.com.br": "Vagalume",
    "chordify.net": "Chordify", "www.chordify.net": "Chordify",
    "tabs.ultimate-guitar.com": "Ultimate Guitar",
    "acordesweb.com": "AcordesWeb", "www.acordesweb.com": "AcordesWeb",
    "cifralize.com.br": "Cifralize", "www.cifralize.com.br": "Cifralize",
}
def search_term(value):
    if not value or len(value) > 300:
        return ""
    # No user-supplied query operators; only names are sent.
    return " ".join("".join(c if c.isalnum() else " " for c in value).split())[:180]

def search_candidate(item):
    if not isinstance(item, dict):
        return None
    link, title = item.get("link"), item.get("title")
    if not isinstance(link,str) or not isinstance(title,str) or not title.strip() or len(link)>1500:
        return None
    if any(ord(c)<32 for c in link):
        return None
    try:
        u = urlsplit(link)
        if u.scheme != "https" or u.netloc.lower() not in SEARCH_HOSTS or not u.path.startswith("/") or u.path == "/":
            return None
        # Remove tracking parameters and fragments. No third-party links are followed.
        url = "https://" + u.netloc.lower() + u.path
        path = parse_song_url(url)
        source=SEARCH_HOSTS[u.netloc.lower()]
        if source == "Cifralize" and not PATH.fullmatch(u.path):
            return None
        if source == "Cifralize" and u.path.split("/")[1] in {"c", "blog", "api", "embed", "docs", "search", "playlist", "playlists", "admin"}:
            return None
        if source == "Cifra Club" and not path:
            return None
        if source == "Cifras.com.br" and not re.fullmatch(r"/cifra/[^/]+/[^/]+/?",u.path):
            return None
        if source == "Vagalume" and not re.fullmatch(r"/[^/]+/[^/]+-cifrada\.html",u.path):
            return None
        permitted = mode()=="live" and path is not None and path in catalog()
        return {"title":title.strip()[:250], "url":url, "source":SEARCH_HOSTS[u.netloc.lower()], "can_import":permitted}
    except ValueError:
        return None

@app.get("/search/status")
def search_status():
    return jsonify(provider="serper", configured=bool(os.getenv("SERPER_API_KEY","").strip()),
                   searxng_configured=searx_configured(),
                   fallback=searx_configured())

def search_serper(query):
    key = os.getenv("SERPER_API_KEY","").strip()
    if not key:
        return error("Serper não configurada no servidor.", 503)
    try:
        with requests.post(SERPER_ENDPOINT, headers={"X-API-KEY":key,"Content-Type":"application/json"},
            json={"q":query,"gl":"br","hl":"pt-br","num":10}, timeout=(5,12),allow_redirects=False,stream=True) as resp:
            if resp.status_code in (401,403):
                return error("Chave Serper recusada. Confira o servidor.", 424)
            if resp.status_code in (402,429):
                return error("Cota ou limite Serper atingido.", 429)
            if resp.status_code != 200:
                return error("Serviço de pesquisa indisponível.", 502)
            raw = bytearray()
            started = time.monotonic()
            for chunk in resp.iter_content(chunk_size=16384):
                raw.extend(chunk)
                if len(raw)>512*1024 or time.monotonic()-started>15:
                    return error("Resposta de pesquisa excedeu o limite.", 502)
        payload = json.loads(raw)
        organic = payload.get("organic", []) if isinstance(payload,dict) else None
        if not isinstance(organic,list):
            return error("Resposta de pesquisa inválida.",502)
        results=[]; seen=set()
        for item in organic[:20]:
            candidate=search_candidate(item)
            if candidate and candidate["url"] not in seen:
                seen.add(candidate["url"]);results.append(candidate)
                if len(results)>=8:
                    break
        return jsonify(success=True,provider="serper",results=results)
    except (requests.RequestException,ValueError,TypeError):
        return error("Falha ao consultar a pesquisa.",502)

# Optional, private SearXNG discovery. Never follow redirects or fetch result pages.
SEARXNG_ENDPOINT = "https://meu-repertorio-searxng.onrender.com/search"
def searx_configured():
    return len(os.getenv("SEARXNG_TOKEN", "").strip()) >= 32

def search_searxng(query):
    key = os.getenv("SEARXNG_TOKEN", "").strip()
    if not searx_configured():
        return error("SearXNG não configurado no servidor.", 503)
    try:
        with requests.get(SEARXNG_ENDPOINT, headers={"Authorization":"Bearer "+key},
                          params={"q":query}, timeout=(5,18), allow_redirects=False,stream=True) as resp:
            if resp.status_code != 200:
                return error("SearXNG temporariamente indisponível.",502)
            raw=bytearray()
            started=time.monotonic()
            for chunk in resp.iter_content(chunk_size=16384):
                raw.extend(chunk)
                if len(raw)>512*1024 or time.monotonic()-started>15:
                    return error("Resposta de pesquisa excedeu o limite.",502)
        payload=json.loads(raw)
        rows=payload.get("results", []) if isinstance(payload,dict) else None
        if not isinstance(rows,list):
            return error("Resposta de pesquisa inválida.",502)
        results=[]; seen=set()
        for item in rows[:30]:
            candidate=search_candidate(item)
            if candidate and candidate["url"] not in seen:
                seen.add(candidate["url"]); results.append(candidate)
                if len(results)>=8:
                    break
        return jsonify(success=True,provider="searxng",results=results)
    except (requests.RequestException, ValueError, TypeError):
        return error("Falha ao consultar SearXNG.",502)

@app.get("/search")
def web_search():
    raw_title=request.args.get("title","")
    clean_title=re.sub(r"\s*(?:\((?:ao vivo|live|acústico|acustico|b[oô]nus track|remaster(?:ed)?(?: \d{4})?)\)|[-–—]\s*(?:ao vivo|live|acústico|acustico|remaster(?:ed)?(?: \d{4})?))\s*$","",raw_title,flags=re.I)
    title = search_term(clean_title)
    raw_artist=request.args.get("artist","")
    any_artist=raw_artist == "__any_artist__"
    artist_name = "" if any_artist else search_term(raw_artist.replace("&"," e ").replace("+"," e "))
    if not title or (not artist_name and not any_artist):
        return error("Informe título e artista.", 400)
    query = " ".join(x for x in (title, artist_name, "cifra violão" if any_artist else "cifra") if x)
    provider = request.args.get("provider", "auto")
    if provider == "searxng":
        primary=search_searxng(query)
        if not isinstance(primary,tuple) and not primary.get_json().get("results"):
            fallback=search_searxng(" ".join(x for x in (title,artist_name,"cifraclub") if x))
            if not isinstance(fallback,tuple) and fallback.get_json().get("results"):
                return fallback
        return primary
    if provider not in ("auto", "serper"):
        return error("Provedor de pesquisa inválido.",400)
    primary = search_serper(query)
    if provider == "serper" or not searx_configured():
        return primary
    # Preserve working Serper results and error details. Only use the second
    # search if the primary is unavailable or has no permitted references.
    if not isinstance(primary,tuple) and primary.get_json().get("results"):
        return primary
    fallback=search_searxng(query)
    if not isinstance(fallback,tuple) and fallback.get_json().get("results"):
        return fallback
    return primary

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=3000, debug=False)
