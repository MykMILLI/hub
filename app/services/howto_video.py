"""YouTube form videos for exercise how-tos, played inside Home Hub (regular youtube.com embed).

The first time an exercise's how-to opens, YouTube's search API (key set by an admin, stored
encrypted, or YOUTUBE_API_KEY) finds embeddable, safe-search form videos; the pick and the
runners-up are saved so later opens and "Another video" cost nothing. Anyone can paste their own
YouTube link instead. No key: only pasted links play.
"""
from __future__ import annotations

import html
import json
import os
import re
from datetime import datetime, timedelta
from urllib.parse import urlparse

import requests

from .. import db
from ..models import FitnessHowtoVideo, FitnessSecret

SEARCH = 'https://www.googleapis.com/youtube/v3/search'
KEY_NAME = 'youtube_api_key'
RETRY_MISS = timedelta(days=7)
YT = re.compile(r'(?:youtube(?:-nocookie)?\.com/(?:watch\?(?:.*&)?v=|embed/|shorts/|live/)|youtu\.be/)([A-Za-z0-9_-]{11})')
KEY_SHAPE = re.compile(r'^[A-Za-z0-9_-]{30,60}$')
PIPED_NAME = 'piped_api'
_STREAMS: dict[str, tuple[float, dict | None]] = {}


def name_key(name: str) -> str:
    return re.sub(r'[^a-z0-9]+', ' ', (name or '').lower()).strip()[:150]


def video_id(url: str) -> str:
    url = (url or '').strip()
    if re.fullmatch(r'[A-Za-z0-9_-]{11}', url):
        return url
    m = YT.search(url)
    return m.group(1) if m else ''


def _cipher():
    from ..blueprints.communication import _chat_cipher
    return _chat_cipher()


def api_key() -> str:
    env = (os.environ.get('YOUTUBE_API_KEY') or '').strip()
    if env:
        return env
    row = FitnessSecret.query.filter_by(key=KEY_NAME).first()
    if not row or not row.value_enc:
        return ''
    try:
        return _cipher().decrypt(row.value_enc.encode()).decode()
    except Exception:  # noqa: BLE001 - a rotated cipher key just means "not set"
        return ''


def key_status() -> dict:
    return {'configured': bool(api_key()), 'from_env': bool((os.environ.get('YOUTUBE_API_KEY') or '').strip()),
            'piped': piped_api(), 'piped_from_env': bool((os.environ.get('PIPED_API_URL') or '').strip())}


def set_key(value: str, who: str) -> None:
    row = FitnessSecret.query.filter_by(key=KEY_NAME).first()
    if not value:
        if row:
            db.session.delete(row)
    else:
        if not row:
            row = FitnessSecret(key=KEY_NAME)
            db.session.add(row)
        row.value_enc = _cipher().encrypt(value.encode()).decode()
        row.updated_by = who
    db.session.commit()


# ---------------------------------------------------------------- Piped (an alternative YouTube front end)
def piped_api() -> str:
    """The Piped API address (PIPED_API_URL, else set by an admin). Best self-hosted at home: YouTube blocks most public ones."""
    env = (os.environ.get('PIPED_API_URL') or '').strip().rstrip('/')
    if env:
        return env
    row = FitnessSecret.query.filter_by(key=PIPED_NAME).first()
    if not row or not row.value_enc:
        return ''
    try:
        return _cipher().decrypt(row.value_enc.encode()).decode()
    except Exception:  # noqa: BLE001
        return ''


def set_piped(url: str, who: str) -> None:
    url = (url or '').strip().rstrip('/')
    if url and not re.match(r'^https?://[A-Za-z0-9.-]+(:\d+)?(/[A-Za-z0-9._~/-]*)?$', url):
        raise ValueError('Use the Piped API address, e.g. https://pipedapi.example.com')
    row = FitnessSecret.query.filter_by(key=PIPED_NAME).first()
    if not url:
        if row:
            db.session.delete(row)
    else:
        if not row:
            row = FitnessSecret(key=PIPED_NAME)
            db.session.add(row)
        row.value_enc = _cipher().encrypt(url.encode()).decode()
        row.updated_by = who
    db.session.commit()
    _STREAMS.clear()


def piped_search(name: str, api: str, http=requests) -> list[dict] | None:
    try:
        r = http.get(f'{api}/search', params={'q': f'{name} exercise how to proper form', 'filter': 'videos'}, timeout=8)
        if r.status_code != 200:
            return None
        items = r.json().get('items') or []
    except Exception:  # noqa: BLE001
        return None
    out = []
    for it in items:
        vid = video_id('https://www.youtube.com' + str(it.get('url') or ''))
        if vid and not it.get('isShort'):
            out.append({'id': vid, 'title': str(it.get('title') or '')[:200], 'channel': str(it.get('uploaderName') or '')[:120]})
    return out[:6]


def _internal(url: str) -> bool:
    """A Piped address only Home Hub can reach (the containers on mfin-225), so Home Hub passes the video on."""
    host = urlparse(url).hostname or ''
    return not url.startswith('https://') or '.' not in host


def stream_upstream(vid: str, poster: bool = False) -> str:
    """The Piped address behind /fitness/howto-stream/<vid> (never sent to a browser)."""
    _piped_raw(vid)
    hit = _STREAMS.get(f'{piped_api()}|{vid}')
    raw = (hit[1] or {}) if hit else {}
    return raw.get('poster' if poster else 'src', '') if raw else ''


def piped_stream(vid: str, http=requests) -> dict | None:
    """How the page plays `vid` through Piped: a direct link, or Home Hub's relay when Piped is internal; None → YouTube's player."""
    raw = _piped_raw(vid, http)
    if not raw or not raw.get('src'):
        return None if not raw or not raw.get('hls') or _internal(raw['hls']) else {'hls': raw['hls'], 'poster': raw.get('poster', '')}
    out = dict(raw)
    if _internal(raw['src']):
        out['src'] = f'/fitness/howto-stream/{vid}'
        out['poster'] = f'/fitness/howto-stream/{vid}?poster=1' if raw.get('poster') else ''
    return out


def _piped_raw(vid: str, http=requests) -> dict | None:
    """Piped's own answer for `vid`: a muxed (picture + sound) stream up to 720p. Cached 1 h (5 min when it failed)."""
    import time
    api = piped_api()
    if not api or not re.fullmatch(r'[A-Za-z0-9_-]{11}', vid or ''):
        return None
    hit = _STREAMS.get(f'{api}|{vid}')
    if hit and hit[0] > time.time():
        return hit[1]
    out = None
    try:
        r = http.get(f'{api}/streams/{vid}', timeout=10)
        data = r.json() if r.status_code == 200 else {}
        both = [s for s in data.get('videoStreams') or [] if not s.get('videoOnly') and str(s.get('url', '')).startswith(('https://', 'http://'))]
        q = lambda s: int(re.sub(r'\D', '', str(s.get('quality') or '0')) or 0)
        both = sorted((s for s in both if q(s) <= 720), key=q, reverse=True)
        mp4 = [s for s in both if 'mp4' in str(s.get('mimeType') or s.get('format') or '').lower()] or both
        if mp4:
            out = {'src': mp4[0]['url'], 'poster': str(data.get('thumbnailUrl') or ''), 'quality': mp4[0].get('quality') or ''}
        elif str(data.get('hls') or '').startswith(('https://', 'http://')):
            out = {'hls': data['hls'], 'poster': str(data.get('thumbnailUrl') or '')}
    except Exception:  # noqa: BLE001 - Piped down or blocked: YouTube's player instead
        out = None
    _STREAMS[f'{api}|{vid}'] = (time.time() + (3600 if out else 300), out)
    return out


def search(name: str, key: str, http=requests) -> list[dict] | None:
    """Embeddable, safe-search form videos for `name`, best first; None when YouTube didn't answer."""
    try:
        r = http.get(SEARCH, params={'part': 'snippet', 'type': 'video', 'videoEmbeddable': 'true', 'safeSearch': 'strict',
                                     'maxResults': 6, 'relevanceLanguage': 'en', 'q': f'{name} exercise how to proper form', 'key': key},
                     timeout=6)
        if r.status_code != 200:
            return None
        items = r.json().get('items') or []
    except Exception:  # noqa: BLE001
        return None
    out = []
    for it in items:
        vid = (it.get('id') or {}).get('videoId') or ''
        sn = it.get('snippet') or {}
        if re.fullmatch(r'[A-Za-z0-9_-]{11}', vid):
            out.append({'id': vid, 'title': html.unescape(sn.get('title') or '')[:200], 'channel': html.unescape(sn.get('channelTitle') or '')[:120]})
    return out


def _public(row: FitnessHowtoVideo | None) -> dict | None:
    if not row or not row.video_id:
        return None
    return {'id': row.video_id, 'title': row.title or '', 'channel': row.channel or '', 'source': row.source or 'auto',
            'more': len(json.loads(row.candidates_json or '[]'))}


def video_for(name: str, search_now: bool = True, http=requests, now: datetime | None = None) -> dict | None:
    k = name_key(name)
    if not k:
        return None
    row = FitnessHowtoVideo.query.filter_by(name_key=k).first()
    if row and row.video_id:
        return _public(row)
    now = now or datetime.utcnow()
    if not search_now or (row and row.checked_at and now - row.checked_at < RETRY_MISS):
        return None
    key, piped = api_key(), piped_api()
    if not key and not piped:
        return None
    found = search(name, key, http) if key else piped_search(name, piped, http)
    if found is None:               # quota or network trouble: try again next time
        return None
    if not row:
        row = FitnessHowtoVideo(name_key=k)
        db.session.add(row)
    first = found[0] if found else {'id': '', 'title': '', 'channel': ''}
    row.video_id, row.title, row.channel, row.source = first['id'], first['title'], first['channel'], 'auto'
    row.candidates_json = json.dumps(found[1:])
    row.checked_at = now
    db.session.commit()
    return _public(row)


def choose(name: str, who: str, url: str | None = None, another: bool = False, clear: bool = False) -> dict | None:
    """Paste a link, move to the next search result, or forget the video (searches again next time)."""
    k = name_key(name)
    row = FitnessHowtoVideo.query.filter_by(name_key=k).first()
    if clear:
        if row:
            db.session.delete(row)
            db.session.commit()
        return None
    if url is not None:
        vid = video_id(url)
        if not vid:
            raise ValueError('That doesn\'t look like a YouTube link.')
        if not row:
            row = FitnessHowtoVideo(name_key=k)
            db.session.add(row)
        rest = [c for c in json.loads(row.candidates_json or '[]') if c.get('id') != vid]
        row.video_id, row.title, row.channel, row.source, row.chosen_by = vid, '', '', 'picked', who
        row.candidates_json = json.dumps(rest)
    elif another and row:
        rest = json.loads(row.candidates_json or '[]')
        if not rest:
            raise ValueError('No other videos found for this one. Paste a YouTube link instead.')
        nxt = rest.pop(0)
        if row.video_id and row.source == 'auto':
            rest.append({'id': row.video_id, 'title': row.title, 'channel': row.channel})   # cycles round
        row.video_id, row.title, row.channel, row.source, row.chosen_by = nxt['id'], nxt.get('title', ''), nxt.get('channel', ''), 'auto', who
        row.candidates_json = json.dumps(rest)
    db.session.commit()
    return _public(row)
