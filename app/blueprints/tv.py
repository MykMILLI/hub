"""Live TV in Home Hub: search the household's MILLITOP TV channels and watch them in a
pop-up. Channel lists come from MILLITOP (the same sources the TV app uses); streams are
relayed by this server, so provider addresses and logins never reach a browser."""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import re
import socket
import threading
import time
from datetime import datetime
from urllib.parse import quote, urljoin, urlparse

import requests
from flask import Response, current_app, jsonify, request, stream_with_context

from . import main_bp
from .. import db
from ..models import TvChannelPick
from ..security import sanitize_text
from .fitness import _num, _viewer

CACHE_SECONDS = 15 * 60
CHUNK = 64 * 1024
MAX_PLAYLIST = 4 * 1024 * 1024
_CACHE: dict = {'at': 0.0, 'channels': [], 'by_key': {}, 'sources': [], 'hosts': set(), 'error': ''}
_LOCK = threading.Lock()


# ---------------------------------------------------------------- channels from MILLITOP
def _key(ch: dict) -> str:
    return hashlib.sha1(f"{ch.get('source')}|{ch.get('id')}|{ch.get('url')}".encode()).hexdigest()[:16]


def load_channels(member: str, refresh: bool = False, fetch=None) -> dict:
    """The household's channels (cached 15 minutes)."""
    with _LOCK:
        fresh = _CACHE['channels'] and time.time() - _CACHE['at'] < CACHE_SECONDS
    if fresh and not refresh:
        return _CACHE
    from .mavae import _bridge, _who
    url, key = _bridge()
    if not url or not key:
        _CACHE['error'] = 'MILLITOP TV is not connected to Home Hub.'
        return _CACHE
    try:
        r = (fetch or requests.post)(f'{url}/api/hub/tv/channels', json={**_who(member), 'refresh': refresh},
                                     headers={'x-hub-key': key, 'User-Agent': 'HomeHub-TV/1'}, timeout=60)
        data = r.json() if r.content else {}
    except (requests.RequestException, ValueError):
        _CACHE['error'] = "Couldn't reach MILLITOP TV for the channel list."
        return _CACHE
    if r.status_code != 200 or not isinstance(data, dict):
        said = (data or {}).get('error') if isinstance(data, dict) else ''
        if r.status_code == 404 and 'route' in str(said).lower():
            said = "MILLITOP TV needs its latest update before Live TV works here. Deploy MILLITOP, then try again."
        _CACHE['error'] = said or f'MILLITOP TV said no ({r.status_code}).'
        current_app.logger.warning('Live TV channels: MILLITOP answered %s: %s', r.status_code, said)
        return _CACHE
    channels = []
    for ch in data.get('channels') or []:
        if not isinstance(ch, dict) or not str(ch.get('url') or '').startswith(('http://', 'https://')):
            continue
        item = {'key': _key(ch), 'id': str(ch.get('id') or '')[:160], 'title': str(ch.get('title') or '')[:160],
                'group': str(ch.get('group') or '')[:120], 'logo': str(ch.get('logo') or '')[:600] if str(ch.get('logo') or '').startswith('https://') else '',
                'source': str(ch.get('source') or '')[:80], 'url': str(ch['url'])}
        channels.append(item)
    with _LOCK:
        _CACHE.update(at=time.time(), channels=channels, by_key={c['key']: c for c in channels}, sources=data.get('sources') or [],
                      hosts={(urlparse(c['url']).hostname or '').lower() for c in channels}, error='')
    return _CACHE


def public(ch: dict) -> dict:
    return {k: ch[k] for k in ('key', 'id', 'title', 'group', 'logo', 'source')}


def search(channels: list[dict], q: str, group: str = '', limit: int = 60) -> list[dict]:
    q = (q or '').strip().lower()
    words = [w for w in re.split(r'\s+', q) if w]
    out = []
    for ch in channels:
        if group and ch['group'] != group:
            continue
        hay = f"{ch['title']} {ch['group']}".lower()
        if all(w in hay for w in words):
            t = ch['title'].lower()
            out.append((0 if t == q else 1 if t.startswith(q) else 2 if q and q in t else 3, len(t), ch))
    out.sort(key=lambda x: (x[0], x[1]))
    return [c for _, _, c in out[:limit]]


# ---------------------------------------------------------------- "watch this game"
_ALIASES = {'espn+': ['espn'], 'prime video': ['primevideo', 'prime'], 'amazon prime video': ['primevideo', 'prime'],
            'paramount+': ['paramount', 'cbssportsnetwork'], 'peacock': ['peacock', 'nbc'], 'max': ['tnt', 'trutv'],
            'abc': ['abc'], 'fs1': ['fs1', 'foxsports1'], 'fs2': ['fs2', 'foxsports2'], 'cbssn': ['cbssportsnetwork', 'cbssn'],
            'nbcsn': ['nbcsports'], 'usa net': ['usanetwork'], 'usa network': ['usanetwork'], 'ion': ['ion', 'iontelevision'],
            'nba tv': ['nbatv'], 'nfl network': ['nflnetwork'], 'mlb network': ['mlbnetwork'], 'nhl network': ['nhlnetwork'],
            'big ten network': ['bigtennetwork', 'btn'], 'btn': ['btn', 'bigtennetwork'], 'secn': ['secnetwork'], 'sec network': ['secnetwork'],
            'acc network': ['accnetwork'], 'accn': ['accnetwork'], 'tsn': ['tsn'], 'cbc': ['cbc']}
_CUT_FRONT = re.compile(r'^(?:(?:us|usa|uk|ca|en|4k|hd|fhd|uhd|vip|live)[\s:|\-\]\[)(]+)+', re.I)
_CUT_BACK = re.compile(r'(?:[\s\-(\[]+(?:hd|fhd|uhd|sd|4k|hevc|h265|east|west|e|w|backup|\d{3,4}p))+[\s)\]]*$', re.I)


def _compact(text: str) -> str:
    return re.sub(r'[^a-z0-9+]', '', text.lower())


def broadcast_keys(name: str) -> list[str]:
    """'ESPN2' → ['espn2'], 'Prime Video' → ['primevideo', 'prime']: compact keys a channel title is matched on."""
    low = (name or '').strip().lower()
    keys = _ALIASES.get(low) or [_compact(low).replace('+', 'plus') if low.endswith('+') and len(low) > 5 else _compact(low).rstrip('+')]
    return [k for k in dict.fromkeys(keys) if k]


def match_broadcasts(channels: list[dict], names: list[str], limit: int = 24) -> list[dict]:
    """Every channel that carries one of the game's broadcasters, best first: exact name, then
    the name with a quality/region tag (ESPN 2 HD, US: ESPN2), then longer titles that start with it."""
    scored = []
    for ch in channels:
        front = _CUT_FRONT.sub('', ch['title'].strip())
        core = _compact(_CUT_BACK.sub('', front))
        spaced = re.sub(r'[^a-z0-9+]+', ' ', front.lower()).strip()
        whole = _compact(ch['title'])
        for order, name in enumerate(names):
            for k in broadcast_keys(name):
                if core == k:
                    rank = 0
                elif core.startswith(k) and (len(k) >= 4 or not core[len(k):len(k) + 1].isalpha()):
                    rank = 1
                elif len(k) < 4 and spaced.startswith(k + ' '):     # 'ABC (WABC) New York', 'ION Television'
                    rank = 1
                elif len(k) >= 5 and k in whole:
                    rank = 2
                else:
                    continue
                scored.append((order, rank, len(core), ch, name))
                break
            else:
                continue
            break
    scored.sort(key=lambda x: (x[1], x[0], x[2]))
    return [dict(public(ch), network=name) for _o, _r, _l, ch, name in scored[:limit]]


# ---------------------------------------------------------------- the stream relay
def _sign(url: str) -> str:
    secret = str(current_app.config.get('SECRET_KEY') or 'homehub').encode()
    return hmac.new(secret, f'tv|{url}'.encode(), hashlib.sha256).hexdigest()[:32]


def relay_url(url: str) -> str:
    return f'/api/tv/s?u={quote(url, safe="")}&s={_sign(url)}'


def _host_ok(url: str) -> bool:
    """Public addresses only, unless the household's own channel list uses that host (a tuner on the LAN)."""
    p = urlparse(url)
    if p.scheme not in ('http', 'https') or not p.hostname:
        return False
    host = p.hostname.lower()
    if host in _CACHE['hosts']:
        return True
    try:
        infos = socket.getaddrinfo(host, p.port or (443 if p.scheme == 'https' else 80), proto=socket.IPPROTO_TCP)
    except OSError:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified:
            return False
    return True


def rewrite_playlist(text: str, base: str) -> str:
    """Every address in an HLS playlist goes through the relay too."""
    out = []
    for line in text.splitlines():
        s = line.strip()
        if s and not s.startswith('#'):
            out.append(relay_url(urljoin(base, s)))
        elif 'URI="' in line:
            out.append(re.sub(r'URI="([^"]+)"', lambda m: f'URI="{relay_url(urljoin(base, m.group(1)))}"', line))
        else:
            out.append(line)
    return '\n'.join(out) + '\n'


def _variants(url: str) -> dict:
    """An Xtream .ts stream usually also exists as HLS, which browsers play more reliably."""
    m = re.match(r'^(.*/live/[^/]+/[^/]+/\d+)\.ts$', url)
    if m:
        return {'hls': relay_url(m.group(1) + '.m3u8'), 'ts': relay_url(url)}
    if re.search(r'\.m3u8?(\?|$)', url, re.I):
        return {'hls': relay_url(url), 'ts': ''}
    return {'hls': '', 'ts': relay_url(url)}


# ---------------------------------------------------------------- routes
def _signed_in():
    viewer = _viewer()
    return viewer, (None if viewer else (jsonify({'ok': False, 'error': 'Please sign in'}), 401))


def _pick_json(p: TvChannelPick) -> dict:
    return {'key': p.channel_key, 'title': p.title or '', 'logo': p.logo or '', 'group': p.group or ''}


@main_bp.route('/api/tv/channels')
def api_tv_channels():
    viewer, denied = _signed_in()
    if denied:
        return denied
    data = load_channels(viewer, refresh=request.args.get('refresh') == '1')
    q = sanitize_text(request.args.get('q') or '')[:80]
    group = sanitize_text(request.args.get('group') or '')[:120]
    found = search(data['channels'], q, group) if (q or group) else []
    groups: dict = {}
    for ch in data['channels']:
        if ch['group']:
            groups[ch['group']] = groups.get(ch['group'], 0) + 1
    picks = TvChannelPick.query.filter_by(member_name=viewer).order_by(TvChannelPick.at.desc()).all()
    return jsonify({'ok': True, 'count': len(data['channels']), 'error': data['error'] if not data['channels'] else '',
                    'results': [public(c) for c in found], 'groups': [{'name': g, 'count': n} for g, n in sorted(groups.items(), key=lambda kv: -kv[1])[:80]],
                    'favorites': [_pick_json(p) for p in picks if p.kind == 'fav'], 'recent': [_pick_json(p) for p in picks if p.kind == 'recent'][:12],
                    'sources': data['sources']})


@main_bp.route('/api/tv/match')
def api_tv_match():
    """Channels showing a game: /api/tv/match?n=ESPN2&n=ION (the broadcasters from the scoreboard)."""
    viewer, denied = _signed_in()
    if denied:
        return denied
    names = [sanitize_text(n)[:60] for n in request.args.getlist('n') if n and n.strip()][:6]
    data = load_channels(viewer)
    found = match_broadcasts(data['channels'], names) if names else []
    return jsonify({'ok': True, 'names': names, 'results': found, 'count': len(data['channels']),
                    'error': data['error'] if not data['channels'] else ''})


@main_bp.route('/api/tv/favorite', methods=['POST'])
def api_tv_favorite():
    viewer, denied = _signed_in()
    if denied:
        return denied
    data = request.get_json(silent=True) or {}
    key = re.sub(r'[^0-9a-f]', '', str(data.get('key') or ''))[:40]
    row = TvChannelPick.query.filter_by(member_name=viewer, kind='fav', channel_key=key).first()
    if row:
        db.session.delete(row)
        on = False
    else:
        ch = _CACHE['by_key'].get(key)
        if not ch:
            return jsonify({'ok': False, 'error': 'That channel is no longer in the list.'}), 404
        db.session.add(TvChannelPick(member_name=viewer, kind='fav', channel_key=key, title=ch['title'], logo=ch['logo'], group=ch['group']))
        on = True
    db.session.commit()
    return jsonify({'ok': True, 'favorite': on})


@main_bp.route('/api/tv/watch/<key>')
def api_tv_watch(key: str):
    viewer, denied = _signed_in()
    if denied:
        return denied
    key = re.sub(r'[^0-9a-f]', '', key)[:40]
    ch = load_channels(viewer)['by_key'].get(key)
    if not ch:
        return jsonify({'ok': False, 'error': 'That channel is no longer in the list. Search again.'}), 404
    row = TvChannelPick.query.filter_by(member_name=viewer, kind='recent', channel_key=key).first()
    if row:
        row.at = datetime.utcnow()
    else:
        db.session.add(TvChannelPick(member_name=viewer, kind='recent', channel_key=key, title=ch['title'], logo=ch['logo'], group=ch['group']))
    db.session.commit()
    open_id = ch['id'] if re.match(r'^(?:tvg|name):', ch['id']) else ''
    return jsonify({'ok': True, 'channel': public(ch), **_variants(ch['url']),
                    'open_url': f"/go/millitop?{'channel=' + quote(open_id, safe='') if open_id else 'open=livetv'}"})


@main_bp.route('/api/tv/s')
def api_tv_relay():
    viewer, denied = _signed_in()
    if denied:
        return ('', 401)
    url = request.args.get('u') or ''
    if len(url) > 4000 or not hmac.compare_digest(_sign(url), request.args.get('s') or '') or not _host_ok(url):
        return ('', 403)
    headers = {'User-Agent': 'MillitopTV/2.1 (homehub)', 'Accept': '*/*', 'Accept-Encoding': 'identity'}
    if request.headers.get('Range'):
        headers['Range'] = request.headers['Range']
    try:
        up = requests.get(url, headers=headers, stream=True, timeout=(8, 30), allow_redirects=True)
    except requests.RequestException:
        return ('', 502)
    if up.url != url and not _host_ok(up.url):
        up.close()
        return ('', 403)
    ctype = up.headers.get('Content-Type', '')
    if up.status_code == 200 and ('mpegurl' in ctype.lower() or re.search(r'\.m3u8?$', urlparse(up.url).path, re.I)):
        body = up.raw.read(MAX_PLAYLIST + 1, decode_content=True)
        up.close()
        text = body.decode('utf-8', 'replace')
        if text.lstrip().startswith('#EXTM3U'):
            resp = Response(rewrite_playlist(text, up.url), mimetype='application/vnd.apple.mpegurl')
            resp.headers['Cache-Control'] = 'no-store'
            return resp
        return Response(body, status=up.status_code, mimetype=ctype or 'application/octet-stream')
    keep = {k: up.headers[k] for k in ('Content-Type', 'Content-Length', 'Content-Range', 'Accept-Ranges') if k in up.headers}

    def body():
        try:
            yield from up.iter_content(CHUNK)
        finally:
            up.close()
    resp = Response(stream_with_context(body()), status=up.status_code, headers=keep)
    resp.headers['Cache-Control'] = 'no-store'
    return resp
