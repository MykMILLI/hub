"""Headlines for the Mavae home screen: four desks that take turns (news, pop culture, tech,
kitchen & home), several outlets each, with pictures, summaries and an in-app reader.

Outlets historically aligned with Republican / MAGA / conservative politics are never used: they
aren't in the default feeds, and BLOCKED drops them even if someone adds one to the config or a
feed links out to one.
"""
from __future__ import annotations

import hashlib
import html
import ipaddress
import re
import socket
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin, urlparse

import requests

UA = 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36 HomeHub-Mavae/2'

# key, label, emoji, feeds (outlet name, url)
DESKS = [
    ('news', 'Top news', '📰', [
        ('NPR', 'https://feeds.npr.org/1001/rss.xml'),
        ('BBC News', 'https://feeds.bbci.co.uk/news/rss.xml'),
        ('PBS NewsHour', 'https://www.pbs.org/newshour/feeds/rss/headlines'),
        ('The Guardian', 'https://www.theguardian.com/us-news/rss'),
        ('CBS News', 'https://www.cbsnews.com/latest/rss/main'),
        ('NBC News', 'https://feeds.nbcnews.com/nbcnews/public/news'),
    ]),
    ('pop', 'Pop culture', '🎬', [
        ('Variety', 'https://variety.com/feed/'),
        ('The Hollywood Reporter', 'https://www.hollywoodreporter.com/feed/'),
        ('Vulture', 'https://www.vulture.com/rss/index.xml'),
        ('BBC Culture', 'https://feeds.bbci.co.uk/news/entertainment_and_arts/rss.xml'),
    ]),
    ('tech', 'Tech', '💻', [
        ('The Verge', 'https://www.theverge.com/rss/index.xml'),
        ('Ars Technica', 'https://feeds.arstechnica.com/arstechnica/index'),
        ('Engadget', 'https://www.engadget.com/rss.xml'),
        ('TechCrunch', 'https://techcrunch.com/feed/'),
    ]),
    ('kitchen', 'Kitchen & home', '🍳', [
        ('Budget Bytes', 'https://www.budgetbytes.com/feed/'),
        ('Smitten Kitchen', 'https://smittenkitchen.com/feed/'),
        ('The Kitchn', 'https://www.thekitchn.com/main.rss'),
        ('Apartment Therapy', 'https://www.apartmenttherapy.com/main.rss'),
        ('Bon Appétit', 'https://www.bonappetit.com/feed/rss'),
    ]),
]
BY_DESK = {d[0]: d for d in DESKS}

BLOCKED = {
    'foxnews.com', 'foxbusiness.com', 'breitbart.com', 'nypost.com', 'dailywire.com', 'newsmax.com',
    'washingtonexaminer.com', 'dailycaller.com', 'oann.com', 'theblaze.com', 'townhall.com', 'nationalreview.com',
    'washingtontimes.com', 'theepochtimes.com', 'thefederalist.com', 'redstate.com', 'pjmedia.com', 'dailysignal.com',
    'thegatewaypundit.com', 'westernjournal.com', 'freebeacon.com', 'newsbusters.org', 'americanthinker.com',
    'bizpacreview.com', 'twitchy.com', 'hotair.com', 'lifenews.com', 'cnsnews.com', 'theamericanconservative.com',
    'spectator.org', 'nysun.com', 'outkick.com', 'rumble.com', 'zerohedge.com', 'dailymail.co.uk', 'thesun.co.uk',
    'washingtonfreebeacon.com', 'judicialwatch.org', 'thepostmillennial.com', 'dailywire.co', 'newsmaxtv.com',
    'realclearpolitics.com', 'thefp.com', 'nypost.co', 'foxweather.com', 'americangreatness.com',
}

NS = {'media': 'http://search.yahoo.com/mrss/', 'content': 'http://purl.org/rss/1.0/modules/content/',
      'dc': 'http://purl.org/dc/elements/1.1/', 'atom': 'http://www.w3.org/2005/Atom'}


def blocked(url: str) -> bool:
    host = (urlparse(url or '').hostname or '').lower()
    return any(host == d or host.endswith('.' + d) for d in BLOCKED)


def item_id(link: str) -> str:
    return hashlib.sha1((link or '').encode()).hexdigest()[:16]


def _text(raw: str, limit: int = 0) -> str:
    raw = re.sub(r'<(script|style)[^>]*>.*?</\1>', ' ', raw or '', flags=re.S | re.I)
    out = re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', raw))).strip()
    if limit and len(out) > limit:
        out = out[:limit].rsplit(' ', 1)[0].rstrip(',;:') + '…'
    return out


def _when(raw: str) -> str:
    raw = (raw or '').strip()
    if not raw:
        return ''
    try:
        d = parsedate_to_datetime(raw)
    except (TypeError, ValueError):
        try:
            d = datetime.fromisoformat(raw.replace('Z', '+00:00'))
        except ValueError:
            return ''
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc).isoformat()


def _img(url: str, base: str = '') -> str:
    url = html.unescape((url or '').strip())
    if url.startswith('//'):
        url = 'https:' + url
    url = urljoin(base, url) if base else url
    return url[:600] if url.startswith('https://') else ''


def _image_of(node, body: str, base: str) -> str:
    for tag in ('media:content', 'media:thumbnail', 'media:group/media:content'):
        for m in node.findall(tag, NS):
            if (m.get('medium') in (None, 'image')) and not (m.get('type') or 'image').startswith(('video', 'audio')):
                u = _img(m.get('url'), base)
                if u:
                    return u
    for e in node.findall('enclosure'):
        if (e.get('type') or '').startswith('image'):
            u = _img(e.get('url'), base)
            if u:
                return u
    for e in node.findall('atom:link', NS):
        if e.get('rel') == 'enclosure' and (e.get('type') or '').startswith('image'):
            return _img(e.get('href'), base)
    m = re.search(r'<img[^>]+src=["\']([^"\']+)', body or '', re.I)
    return _img(m.group(1), base) if m else ''


def parse_feed(content: bytes, outlet: str, desk: str) -> list[dict]:
    """RSS 2.0 or Atom → items with title, link, outlet, published, summary, image, author."""
    root = ET.fromstring(content)
    out = []
    entries = list(root.iter('item')) or list(root.iter(f"{{{NS['atom']}}}entry"))
    for it in entries:
        atom = it.tag.startswith('{')
        if atom:
            title = _text(it.findtext('atom:title', '', NS))
            link_el = next((l for l in it.findall('atom:link', NS) if l.get('rel') in (None, 'alternate')), None)
            link = (link_el.get('href') if link_el is not None else '') or ''
            body = it.findtext('atom:content', '', NS) or it.findtext('atom:summary', '', NS)
            when = _when(it.findtext('atom:published', '', NS) or it.findtext('atom:updated', '', NS))
            author = _text(it.findtext('atom:author/atom:name', '', NS))
        else:
            title = _text(it.findtext('title') or '')
            link = (it.findtext('link') or '').strip()
            body = it.findtext('content:encoded', '', NS) or it.findtext('description') or ''
            when = _when(it.findtext('pubDate') or it.findtext('dc:date', '', NS))
            author = _text(it.findtext('dc:creator', '', NS) or it.findtext('author') or '')
        if not title or not link.startswith(('http://', 'https://')) or blocked(link):
            continue
        summary = _text((it.findtext('atom:summary', '', NS) if atom else it.findtext('description')) or body, 260)
        out.append({'id': item_id(link), 'desk': desk, 'title': title[:220], 'link': link[:600], 'source': outlet[:60],
                    'published': when, 'summary': summary, 'image': _image_of(it, body, link), 'author': author[:80]})
    return out


def fetch_feed(url: str, outlet: str, desk: str, http=requests) -> list[dict]:
    if blocked(url):
        return []
    r = http.get(url, timeout=8, headers={'User-Agent': UA, 'Accept': 'application/rss+xml, application/atom+xml, application/xml, text/xml'})
    r.raise_for_status()
    return parse_feed(r.content, outlet, desk)


def desk_feeds(desk: str, cfg: dict | None = None) -> list[tuple[str, str]]:
    """Defaults, plus/instead of config `news_desks: {news: [url or {name, url}], ...}`; blocked outlets are always dropped."""
    cfg = cfg or {}
    custom = (cfg.get('news_desks') or {}).get(desk)
    if desk == 'news' and not custom and cfg.get('news_feeds'):
        legacy = cfg['news_feeds']
        custom = legacy.split(',') if isinstance(legacy, str) else legacy
    feeds = list(BY_DESK[desk][3])
    for f in custom or []:
        name, url = (f.get('name') or '', f.get('url') or '') if isinstance(f, dict) else ('', str(f))
        url = url.strip()
        if url.startswith(('http://', 'https://')) and all(u != url for _, u in feeds):
            feeds.append((name or (urlparse(url).hostname or '').removeprefix('www.'), url))
    return [(n, u) for n, u in feeds if not blocked(u)][:8]


def mix(groups: list[list[dict]], limit: int = 14) -> list[dict]:
    """Newest first within each outlet, then taken in turn so one outlet can't fill the desk."""
    groups = [sorted(g, key=lambda i: i['published'], reverse=True) for g in groups if g]
    seen, out = set(), []
    for rank in range(max((len(g) for g in groups), default=0)):
        row = sorted((g[rank] for g in groups if rank < len(g)), key=lambda i: i['published'], reverse=True)
        for it in row:
            key = re.sub(r'\W+', '', it['title'].lower())[:60]
            if it['id'] not in seen and key not in seen:
                seen |= {it['id'], key}
                out.append(it)
    return out[:limit]


# ---------------------------------------------------------------- reading an article in the app
def _public_host(url: str) -> bool:
    host = urlparse(url).hostname or ''
    try:
        for info in socket.getaddrinfo(host, None):
            ip = ipaddress.ip_address(info[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
                return False
    except (OSError, ValueError):
        return False
    return True


DROP = ['script', 'style', 'noscript', 'nav', 'header', 'footer', 'aside', 'form', 'button', 'svg', 'iframe', 'figcaption']
JUNK = re.compile(r'(newsletter|subscribe|sign up|advertis|related|share|comment|cookie|promo|paywall|recommend|social|byline|breadcrumb|footer|sidebar)', re.I)


def read_article(url: str, http=requests) -> dict:
    """The story's own text, for reading on the home screen. Empty `blocks` when the site won't share it."""
    if blocked(url) or not url.startswith(('http://', 'https://')) or not _public_host(url):
        return {'blocks': []}
    from bs4 import BeautifulSoup
    r = http.get(url, timeout=10, headers={'User-Agent': UA, 'Accept': 'text/html'}, allow_redirects=True)
    final = getattr(r, 'url', url) or url
    if r.status_code != 200 or blocked(final) or not _public_host(final):
        return {'blocks': []}
    soup = BeautifulSoup(r.text[:3_000_000], 'html.parser')

    def meta(*names):
        for n in names:
            m = soup.find('meta', attrs={'property': n}) or soup.find('meta', attrs={'name': n})
            if m and m.get('content'):
                return m['content']
        return ''
    image = _img(meta('og:image', 'twitter:image'), final)
    author = _text(meta('author', 'article:author', 'parsely-author'), 80)
    if author.startswith('http'):
        author = ''
    for t in soup(DROP):
        t.decompose()
    for t in soup.find_all(attrs={'class': JUNK}):
        if t.name not in ('article', 'main', 'body'):
            t.decompose()
    scope = soup.find('article') or soup.find(attrs={'itemprop': 'articleBody'}) or soup.find('main')
    if not scope or len(scope.find_all('p')) < 3:            # pick the element holding the most paragraph text
        best, score = soup.body or soup, 0
        for div in soup.find_all(['div', 'section']):
            s = sum(len(p.get_text(' ', strip=True)) for p in div.find_all('p', recursive=False))
            if s > score:
                best, score = div, s
        scope = best
    blocks, total = [], 0
    for el in scope.find_all(['p', 'h2', 'h3', 'li', 'blockquote']):
        if el.find_parent(['blockquote']) and el.name != 'blockquote':
            continue
        if el.name == 'li' and not el.find_parent(['ol', 'ul']):
            continue
        txt = _text(str(el))
        if len(txt) < (2 if el.name in ('h2', 'h3', 'li') else 40):
            continue
        kind = {'h2': 'h', 'h3': 'h', 'li': 'li', 'blockquote': 'quote'}.get(el.name, 'p')
        if blocks and blocks[-1]['text'] == txt:
            continue
        blocks.append({'type': kind, 'text': txt[:2000]})
        total += len(txt)
        if total > 40000 or len(blocks) > 160:
            break
    if sum(1 for b in blocks if b['type'] == 'p') < 2:
        blocks = []
    return {'blocks': blocks, 'image': image, 'author': author, 'final_url': final[:600]}
