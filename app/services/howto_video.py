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

import requests

from .. import db
from ..models import FitnessHowtoVideo, FitnessSecret

SEARCH = 'https://www.googleapis.com/youtube/v3/search'
KEY_NAME = 'youtube_api_key'
RETRY_MISS = timedelta(days=7)
YT = re.compile(r'(?:youtube(?:-nocookie)?\.com/(?:watch\?(?:.*&)?v=|embed/|shorts/|live/)|youtu\.be/)([A-Za-z0-9_-]{11})')
KEY_SHAPE = re.compile(r'^[A-Za-z0-9_-]{30,60}$')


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
    return {'configured': bool(api_key()), 'from_env': bool((os.environ.get('YOUTUBE_API_KEY') or '').strip())}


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
    key = api_key()
    if not key:
        return None
    found = search(name, key, http)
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
