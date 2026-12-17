"""Private, authenticated Meu Repertório fork. REST routes remain compatible with API Cifras."""
import os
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
DEMO = """Tom: C
Capotraste: 2
[Intro]
C G Am F
[Verso]
C                  G
Meu violão encontra um caminho
Am                    F
Cada acorde desenha um destino
[Solo]
e|--0-3-5--|
B|---------|"""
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
    return jsonify(status="healthy", service="Meu Repertório", mode=mode())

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
    soup = BeautifulSoup(body, "html.parser")
    pre = soup.find("pre")
    if not pre:
        return None, 404
    text = pre.get_text().strip()
    if not text or len(text) > 500000:
        return None, 404
    return text, 200

@app.get("/cifra")
def cifra():
    path = parse_song_url(request.args.get("url", ""))
    if not path:
        return error("Informe um link HTTPS de música do domínio permitido.", 400)
    if path not in catalog():
        return error("Música fora do catálogo autorizado para este teste.", 404)
    if mode() == "demo":
        return jsonify(success=True, demo=True, title="Canção de teste (demonstração)", artist="Meu Repertório", cifra=DEMO)
    try:
        text, status = fetch_authorized_song(path)
    except requests.RequestException:
        return error("Fonte indisponível.", 502)
    if status != 200:
        code = status if status in (403,404,429) else 502
        return error("Fonte não retornou cifra autorizada.", code)
    return jsonify(success=True, demo=False, url=canonical_url(path), cifra=text)

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=3000, debug=False)
