"""Import de recettes depuis un lien (TikTok, Instagram, YouTube, article de blog) ou un texte collé.

Ce module ne fait QUE récupérer du texte brut (légende, page, description, transcription) :
la mise en forme, la traduction et la conversion des unités sont faites ensuite par UN appel au LLM (app.py).

Bibliothèque standard uniquement (urllib) : sur un compte PythonAnywhere gratuit, urllib passe tout seul
par le proxy du compte (variables https_proxy). Ce proxy n'autorise que certains sites :
www.tiktok.com, .instagram.com, .facebook.com, .cdninstagram.com, .fbcdn.net, api.groq.com, api.allorigins.win…
Les blogs non autorisés passent donc par api.allorigins.win en secours.

yt-dlp est OPTIONNEL : s'il est installé, le serveur tente de récupérer l'audio d'une vidéo dont la légende
ne contient pas la recette. Sinon l'utilisateur peut envoyer le fichier vidéo lui-même depuis le site.
"""
import html
import ipaddress
import json
import os
import re
import socket
import urllib.error
import urllib.parse
import urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
FETCH_TIMEOUT = 12
MAX_PAGE_BYTES = 3_000_000
MAX_MEDIA_BYTES = 24_000_000          # Whisper (plan gratuit Groq) : 25 Mo maximum par fichier
MAX_CONTENT_CHARS = 14_000            # texte envoyé au LLM
ALLORIGINS = "https://api.allorigins.win/raw?url="

PLATFORM_LABELS = {"tiktok": "TikTok", "instagram": "Instagram", "youtube": "YouTube", "web": "le web", "text": "un texte collé"}
VIDEO_PLATFORMS = {"tiktok", "instagram", "youtube"}


class ImportProblem(Exception):
    """Problème expliqué à l'utilisateur (message en français)."""
    def __init__(self, message, code="import_failed", status=422):
        super().__init__(message)
        self.message, self.code, self.status = message, code, status


# ==========================================
# 🔗 LIENS
# ==========================================
_URL_RE = re.compile(r"https?://[^\s<>\"'«»]+", re.I)

def first_url(text):
    """Premier lien d'un texte partagé (« Regarde cette recette ! https://vm.tiktok.com/xxx/ »)."""
    m = _URL_RE.search(str(text or ""))
    return m.group(0).rstrip(".,;:!?)]}") if m else ""

def detect_platform(url):
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    if host.endswith("tiktok.com"):
        return "tiktok"
    if host.endswith("instagram.com") or host == "instagr.am":
        return "instagram"
    if host.endswith("youtube.com") or host == "youtu.be":
        return "youtube"
    return "web"

def _public_host(host):
    """False si le nom désigne une adresse non publique (réseau privé, boucle locale, lien local,
    métadonnées du cloud…). Un nom qui ne se résout pas ici est laissé passer : la requête échouera
    d'elle-même (ou sera refusée par le proxy du serveur). Limite connue : un DNS qui change de
    réponse entre ce contrôle et la connexion (« DNS rebinding ») n'est pas couvert."""
    try:
        infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError, OSError):
        return True
    for info in infos:
        try:
            addr = ipaddress.ip_address(info[4][0].split("%")[0])
        except ValueError:
            return False
        addr = getattr(addr, "ipv4_mapped", None) or addr
        if not addr.is_global:
            return False
    return True

def valid_url(url):
    parts = urllib.parse.urlsplit(str(url or ""))
    host = (parts.hostname or "").lower()
    if parts.scheme not in ("http", "https") or not host or "." not in host:
        return False
    try:
        if parts.port not in (None, 80, 443):   # pas de balayage de ports
            return False
    except ValueError:
        return False
    # Jamais d'adresse interne (le serveur ne doit pas servir de rebond vers son propre réseau).
    if host in ("localhost",) or host.endswith(".local") or re.fullmatch(r"[\d.]+|\[?[0-9a-f:]+\]?", host):
        return False
    return _public_host(host)


# ==========================================
# 🌐 TÉLÉCHARGEMENT
# ==========================================
class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    """Chaque redirection est contrôlée comme l'adresse de départ."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not valid_url(urllib.parse.urljoin(req.full_url, newurl)):
            raise urllib.error.URLError("redirection vers une adresse refusée")
        return super().redirect_request(req, fp, code, msg, headers, newurl)

_OPENER = urllib.request.build_opener(_SafeRedirect)

def _open(url, accept="text/html,application/json;q=0.9,*/*;q=0.8", timeout=FETCH_TIMEOUT, headers=None):
    if not valid_url(url):
        raise ImportProblem("Ce lien n'est pas valide.", "bad_url", 400)
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept,
                                               "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.8", **(headers or {})})
    return _OPENER.open(req, timeout=timeout)

def _decode(raw, resp):
    charset = resp.headers.get_content_charset() or "utf-8"
    try:
        return raw.decode(charset, errors="replace")
    except LookupError:
        return raw.decode("utf-8", errors="replace")

def http_get(url, max_bytes=MAX_PAGE_BYTES, **kw):
    with _open(url, **kw) as resp:
        raw = resp.read(max_bytes + 1)[:max_bytes]
        return _decode(raw, resp), resp.geturl()

def http_get_json(url, **kw):
    text, _ = http_get(url, accept="application/json", **kw)
    return json.loads(text)

def http_get_bytes(url, headers=None, max_bytes=MAX_MEDIA_BYTES):
    with _open(url, accept="*/*", timeout=40, headers=headers) as resp:
        size = int(resp.headers.get("Content-Length") or 0)
        if size > max_bytes:
            raise ImportProblem("La vidéo est trop lourde pour être écoutée (25 Mo maximum).", "media_too_big")
        raw = resp.read(max_bytes + 1)
        if len(raw) > max_bytes:
            raise ImportProblem("La vidéo est trop lourde pour être écoutée (25 Mo maximum).", "media_too_big")
        return raw, (resp.headers.get_content_type() or "")

def fetch_page(url):
    """Page web : directement, puis via allorigins si le proxy du serveur refuse le site."""
    errors = []
    for attempt in (url, ALLORIGINS + urllib.parse.quote(url, safe="")):
        try:
            text, final = http_get(attempt)
            if len(text.strip()) > 200:
                return text, (final if attempt == url else url)
        except Exception as e:   # proxy PythonAnywhere (403 Tunnel), timeout, 404…
            errors.append(f"{type(e).__name__}: {e}"[:160])
    raise ImportProblem("Impossible d'ouvrir cette page depuis le serveur. Copie le texte de la recette et colle-le dans le champ texte.",
                        "page_unreachable", 422)


# ==========================================
# 🧹 HTML → TEXTE
# ==========================================
def strip_tags(fragment):
    s = re.sub(r"(?is)<(script|style|noscript|svg|template)[^>]*>.*?</\1>", " ", fragment)
    s = re.sub(r"(?i)<br\s*/?>|</(p|div|li|h[1-6]|tr|section|article)>", "\n", s)
    s = re.sub(r"(?i)</?(b|i|em|strong|span|a|u|small|mark|sup|sub)\b[^>]*>", "", s)   # balises en ligne : pas d'espace ajout\u00e9
    s = re.sub(r"(?s)<[^>]+>", " ", s)
    s = html.unescape(s)
    s = re.sub(r"[ \t\u00a0]+", " ", s)
    s = re.sub(r" ([.,])", r"\1", s)
    s = re.sub(r"\n\s*\n+", "\n", s)
    return s.strip()

def meta_content(page, *names):
    for name in names:
        for pattern in (
            rf'<meta[^>]+(?:property|name)=["\']{re.escape(name)}["\'][^>]*content=["\']([^"\']*)["\']',
            rf'<meta[^>]+content=["\']([^"\']*)["\'][^>]*(?:property|name)=["\']{re.escape(name)}["\']',
        ):
            m = re.search(pattern, page, re.I)
            if m and m.group(1).strip():
                return html.unescape(m.group(1)).strip()
    return ""

def page_language(page):
    m = re.search(r'<html[^>]*\blang=["\']([a-zA-Z-]{2,8})', page)
    return m.group(1).split("-")[0].lower() if m else ""

def main_text(page):
    """Texte lisible d'un article (sans menus ni pied de page)."""
    m = re.search(r"(?is)<(article|main)[^>]*>(.*?)</\1>", page)
    body = m.group(2) if m else page
    body = re.sub(r"(?is)<(nav|header|footer|aside|form)[^>]*>.*?</\1>", " ", body)
    return strip_tags(body)


# ==========================================
# 📋 DONNÉES STRUCTURÉES schema.org/Recipe (la plupart des blogs de cuisine)
# ==========================================
def _iter_nodes(node):
    if isinstance(node, list):
        for item in node:
            yield from _iter_nodes(item)
    elif isinstance(node, dict):
        yield node
        for key in ("@graph", "mainEntity", "itemListElement", "item"):
            if key in node:
                yield from _iter_nodes(node[key])

def _is_recipe(node):
    t = node.get("@type")
    types = t if isinstance(t, list) else [t]
    return any(str(x).lower().endswith("recipe") for x in types if x)

def find_jsonld_recipe(page):
    for block in re.findall(r'(?is)<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', page):
        raw = html.unescape(block.strip()) if "&quot;" in block else block.strip()
        raw = re.sub(r"^\s*<!--|-->\s*$", "", raw)
        try:
            data = json.loads(raw)
        except ValueError:
            try:   # JSON avec retours à la ligne dans les chaînes (fréquent sur les blogs)
                data = json.loads(re.sub(r"[\r\n\t]+", " ", raw))
            except ValueError:
                continue
        for node in _iter_nodes(data):
            if _is_recipe(node):
                return node
    return None

def _txt(value):
    if isinstance(value, dict):
        return _txt(value.get("text") or value.get("name") or "")
    if isinstance(value, list):
        return ", ".join(_txt(v) for v in value if _txt(v))
    return strip_tags(str(value or "")) if value else ""

def _instructions(value):
    out = []
    if isinstance(value, str):
        out.extend(x.strip() for x in strip_tags(value).split("\n") if x.strip())
    elif isinstance(value, list):
        for item in value:
            out.extend(_instructions(item))
    elif isinstance(value, dict):
        if str(value.get("@type", "")).lower() == "howtosection" or "itemListElement" in value:
            name = _txt(value.get("name"))
            if name:
                out.append(f"[{name}]")
            out.extend(_instructions(value.get("itemListElement", [])))
        else:
            text = _txt(value.get("text") or value.get("name"))
            if text:
                out.append(text)
    return out

def _iso_minutes(value):
    m = re.fullmatch(r"P(?:\d+D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:\d+S)?", str(value or "").strip(), re.I)
    if not m or not (m.group(1) or m.group(2)):
        return ""
    return str(int(m.group(1) or 0) * 60 + int(m.group(2) or 0))

def recipe_to_text(node):
    """Recette schema.org → texte compact pour le LLM (il reste à traduire et à convertir les unités)."""
    author = node.get("author")
    if isinstance(author, list):
        author = author[0] if author else ""
    lines = [f"TITRE : {_txt(node.get('name'))}"]
    if _txt(author):
        lines.append(f"AUTEUR : {_txt(author)}")
    if _txt(node.get("recipeYield")):
        lines.append(f"PORTIONS (source) : {_txt(node.get('recipeYield'))}")
    for label, key in (("PRÉPARATION", "prepTime"), ("CUISSON", "cookTime"), ("TOTAL", "totalTime")):
        mins = _iso_minutes(node.get(key))
        if mins:
            lines.append(f"{label} : {mins} min")
    if _txt(node.get("description")):
        lines.append(f"DESCRIPTION : {_txt(node.get('description'))[:600]}")
    ingredients = node.get("recipeIngredient") or node.get("ingredients") or []
    if isinstance(ingredients, str):
        ingredients = [ingredients]
    lines.append("INGRÉDIENTS :")
    lines.extend(f"- {_txt(i)}" for i in ingredients if _txt(i))
    lines.append("ÉTAPES :")
    lines.extend(f"{n}. {s}" for n, s in enumerate(_instructions(node.get("recipeInstructions")), 1))
    return "\n".join(lines)


# ==========================================
# 📱 RÉSEAUX SOCIAUX
# ==========================================
def fetch_tiktok(url):
    """Légende de la vidéo via l'oEmbed officiel de TikTok (sans clé). Les liens courts sont d'abord résolus."""
    candidates = [url]
    if not re.search(r"/(video|photo)/\d+", url):
        try:   # vm.tiktok.com, vt.tiktok.com, www.tiktok.com/t/… → lien complet
            _, final = http_get(url, max_bytes=200_000)
            if re.search(r"/(video|photo)/\d+", final):
                candidates.insert(0, final.split("?")[0])
        except Exception:
            pass
    last_error = None
    for candidate in candidates:
        try:
            data = http_get_json("https://www.tiktok.com/oembed?url=" + urllib.parse.quote(candidate, safe=""))
            return {
                "url": candidate,
                "caption": str(data.get("title") or "").strip(),
                "author": str(data.get("author_unique_id") or data.get("author_name") or "").strip(),
                "thumbnail": str(data.get("thumbnail_url") or ""),
            }
        except Exception as e:
            last_error = e
    raise ImportProblem(
        "TikTok n'a pas reconnu ce lien. Ouvre la vidéo dans ton navigateur, copie l'adresse complète "
        "(tiktok.com/@…/video/…) et réessaie, ou colle la légende dans le champ texte.",
        "tiktok_unreachable") from last_error

_IG_CODE = re.compile(r"instagram\.com/(?:[\w.]+/)?(?:p|reel|reels|tv)/([A-Za-z0-9_-]+)", re.I)

def _unescape_json_string(s):
    try:
        return json.loads(f'"{s}"')
    except ValueError:
        return s.replace("\\/", "/").replace("\\u0026", "&")

def find_escaped_value(page, key):
    """Valeur d'une clé JSON, même dans du JSON échappé plusieurs fois (« video_url », « text »…)."""
    m = re.search(r'\\*"' + re.escape(key) + r'\\*"\s*:\s*\\*"((?:[^"\\]|\\.)*?)\\*"', page)
    if not m:
        return ""
    value = m.group(1)
    for _ in range(3):
        if "\\" not in value:
            break
        value = _unescape_json_string(value)
    return value

def instagram_caption_from_embed(page):
    m = re.search(r'(?is)class="Caption"[^>]*>(.*?)(?:<div class="CaptionComments"|</div>\s*</div>)', page)
    if m:
        block = re.sub(r'(?is)<a[^>]+class="CaptionUsername"[^>]*>.*?</a>', " ", m.group(1))
        text = strip_tags(block)
        if text:
            return text
    return ""

def fetch_instagram(url):
    """Légende d'un post / Reel public : page « embed » d'Instagram, puis oEmbed sans jeton de Meta, puis balises og."""
    m = _IG_CODE.search(url)
    if not m:
        raise ImportProblem("Ce lien Instagram n'est pas reconnu : il faut le lien d'un post ou d'un Reel (instagram.com/reel/…).",
                            "instagram_bad_link")
    code = m.group(1)
    canonical = f"https://www.instagram.com/p/{code}/"
    info = {"url": canonical, "caption": "", "author": "", "thumbnail": "", "video_url": ""}
    try:
        page, _ = http_get(f"https://www.instagram.com/p/{code}/embed/captioned/")
        info["caption"] = instagram_caption_from_embed(page)
        info["video_url"] = find_escaped_value(page, "video_url")
        user = re.search(r'class="UsernameText"[^>]*>([^<]+)<', page) or re.search(r'class="CaptionUsername"[^>]*>([^<]+)<', page)
        info["author"] = html.unescape(user.group(1)).strip() if user else ""
        if not info["caption"]:
            info["caption"] = find_escaped_value(page, "text")
    except Exception:
        pass
    if not info["caption"]:
        try:   # Meta : oEmbed appelable sans jeton depuis juin 2026 (la légende est dans le blockquote)
            data = http_get_json("https://graph.facebook.com/v25.0/instagram_oembed?url=" + urllib.parse.quote(canonical, safe=""))
            info["caption"] = strip_tags(re.sub(r'(?is)<a[^>]*>\s*(View this post|Voir cette publication)[^<]*</a>', " ", data.get("html", "")))
            info["author"] = info["author"] or str(data.get("author_name") or "")
        except Exception:
            pass
    if not info["caption"]:
        try:
            page, _ = http_get(canonical)
            desc = meta_content(page, "og:description", "description")
            q = re.search(r'[:：]\s*["“](.+)["”]\s*\.?\s*$', desc, re.S)
            info["caption"] = (q.group(1) if q else desc).strip()
        except Exception:
            pass
    return info

def fetch_youtube(url):
    """Titre + description complète d'une vidéo YouTube (youtube.com n'est pas autorisé : passage par allorigins)."""
    page, _ = fetch_page(url)
    desc = find_escaped_value(page, "shortDescription") or meta_content(page, "og:description", "description")
    return {
        "url": url,
        "caption": (meta_content(page, "og:title", "title") + "\n" + desc).strip(),
        "author": find_escaped_value(page, "author") or meta_content(page, "og:site_name"),
        "thumbnail": meta_content(page, "og:image"),
    }

def fetch_web(url):
    page, final = fetch_page(url)
    node = find_jsonld_recipe(page)
    title = meta_content(page, "og:title") or (re.search(r"(?is)<title[^>]*>(.*?)</title>", page) or [None, ""])[1]
    info = {
        "url": final,
        "title": strip_tags(title or ""),
        "author": meta_content(page, "author", "article:author", "og:site_name"),
        "thumbnail": meta_content(page, "og:image"),
        "language": page_language(page),
        "structured": bool(node),
    }
    if node:
        info["content"] = recipe_to_text(node)
        info["title"] = _txt(node.get("name")) or info["title"]
    else:
        desc = meta_content(page, "og:description", "description")
        info["content"] = f"TITRE : {info['title']}\n{desc}\n{main_text(page)}"
    return info


# ==========================================
# 🎧 AUDIO (V3) : récupération côté serveur, quand c'est possible
# ==========================================
def download_media(url, hint_url=""):
    """Renvoie (octets, nom de fichier) de la vidéo/audio, ou lève ImportProblem.
    1) URL directe déjà connue (page embed Instagram, CDN autorisé) ; 2) yt-dlp s'il est installé."""
    if hint_url:
        try:
            data, ctype = http_get_bytes(hint_url)
            return data, "video.mp4" if "mp4" in ctype or not ctype else "media." + ctype.split("/")[-1]
        except ImportProblem:
            raise
        except Exception:
            pass
    try:
        import yt_dlp   # optionnel : pip install yt-dlp
    except ImportError:
        raise ImportProblem("Le serveur ne sait pas récupérer l'audio de cette vidéo. Envoie le fichier vidéo dans le champ prévu.",
                            "audio_unavailable")
    opts = {"quiet": True, "no_warnings": True, "skip_download": True, "noplaylist": True,
            "format": "bestaudio[filesize<24M]/bestaudio/best[filesize<24M]/best"}
    proxy = os.environ.get("https_proxy") or os.environ.get("HTTPS_PROXY")
    if proxy:
        opts["proxy"] = proxy
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
        media_url = info.get("url") or next((f.get("url") for f in reversed(info.get("formats") or []) if f.get("url")), "")
        if not media_url:
            raise ValueError("aucun flux")
        data, _ = http_get_bytes(media_url, headers=info.get("http_headers") or {})
        return data, f"media.{info.get('ext') or 'mp4'}"
    except ImportProblem:
        raise
    except Exception as e:
        raise ImportProblem("Impossible de récupérer l'audio de cette vidéo depuis le serveur. "
                            "Enregistre la vidéo sur ton téléphone et envoie-la dans le champ prévu.",
                            "audio_unavailable") from e


# ==========================================
# 🧠 PRÉPARATION DU TEXTE POUR LE LLM
# ==========================================
_UNIT_WORDS = r"(g|gr|kg|ml|cl|dl|l|cups?|tbsp|tsp|oz|lb|lbs|c\.?\s?à\.?\s?[sc]|cuill|tasse|pinch|pincée|grammes?|cucchia|cucharad|EL|TL)"

def recipe_score(text):
    """Nombre de lignes qui ressemblent à des ingrédients avec quantité (« 200 g farine », « 2 cups flour »)."""
    t = str(text or "")
    qty_lines = len(re.findall(r"(?im)^\W*(\d+[\d.,/½¼¾]*|[½¼¾])\s*" + _UNIT_WORDS + r"?\b", t))
    inline = len(re.findall(r"\b\d+[\d.,/]*\s*" + _UNIT_WORDS + r"\b", t, re.I))
    return max(qty_lines, inline)

def looks_like_recipe(text):
    return recipe_score(text) >= 3 and len(str(text or "")) >= 80

def clip(text, limit=MAX_CONTENT_CHARS):
    text = re.sub(r"[ \t]+", " ", str(text or "")).strip()
    return text if len(text) <= limit else text[:limit] + "\n[…texte coupé…]"
