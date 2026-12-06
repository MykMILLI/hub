"""Workout music from the family's Navidrome: each person signs in once, then Mavae builds
mixes for their workouts (saved to their own account), and they can search, play their
playlists and build their own, right from the Fitness page."""
from __future__ import annotations

import os
import re
from datetime import date

import requests
from flask import Response, current_app, jsonify, request, stream_with_context

from . import main_bp
from .. import db
from ..models import MemberMusic
from ..security import sanitize_text
from ..services import music_client as mc
from .fitness import _num, _plan, _plan_today, _viewer

DEFAULT_URL = 'http://192.168.1.36:4533'
CHUNK = 64 * 1024


def _cipher():
    from .communication import _chat_cipher
    return _chat_cipher()


def default_url() -> str:
    cfg = current_app.config.get('HOMEHUB_CONFIG', {}) or {}
    music = cfg.get('music') if isinstance(cfg.get('music'), dict) else {}
    last = MemberMusic.query.order_by(MemberMusic.updated_at.desc()).first()
    return str(os.environ.get('NAVIDROME_URL') or music.get('url') or (last.url if last else '') or DEFAULT_URL)


def client_for(member: str) -> mc.Client | None:
    row = MemberMusic.query.filter_by(member_name=member).first()
    if not row:
        return None
    try:
        password = _cipher().decrypt(row.password_enc.encode()).decode()
    except Exception:
        return None
    return mc.Client(row.url, row.username, password)


def _me():
    viewer = _viewer()
    if not viewer:
        return None, None, (jsonify({'ok': False, 'error': 'Please sign in'}), 401)
    c = client_for(viewer)
    if c is None:
        return viewer, None, (jsonify({'ok': False, 'error': 'Connect your Music account first.', 'need_link': True}), 400)
    return viewer, c, None


def _fail(err: Exception):
    return jsonify({'ok': False, 'error': str(err)}), 502


@main_bp.route('/api/music/status')
def api_music_status():
    viewer = _viewer()
    if not viewer:
        return jsonify({'ok': False, 'error': 'Please sign in'}), 401
    row = MemberMusic.query.filter_by(member_name=viewer).first()
    plan = _plan_today(_plan(viewer, 'training'))
    today = (plan or {}).get('today') or {}
    return jsonify({'ok': True, 'linked': bool(row), 'url': row.url if row else default_url(), 'username': row.username if row else '',
                    'suggest': {'title': today.get('title') or '', 'minutes': today.get('minutes') or 45,
                                'kind': mc.kind_from_text(f"{today.get('title', '')} {today.get('focus', '')}") if today else 'strength'}})


@main_bp.route('/api/music/link', methods=['POST'])
def api_music_link():
    viewer = _viewer()
    if not viewer:
        return jsonify({'ok': False, 'error': 'Please sign in'}), 401
    data = request.get_json(silent=True) or {}
    if data.get('action') == 'unlink':
        MemberMusic.query.filter_by(member_name=viewer).delete()
        db.session.commit()
        return jsonify({'ok': True, 'linked': False})
    username = sanitize_text(str(data.get('username') or '')).strip()[:150]
    password = str(data.get('password') or '')
    if not username or not password or len(password) > 300:
        return jsonify({'ok': False, 'error': 'Enter your Music username and password.'}), 400
    try:
        c = mc.Client(str(data.get('url') or default_url()), username, password)
        c.ping()
    except mc.MusicError as err:
        return jsonify({'ok': False, 'error': str(err)}), 400
    row = MemberMusic.query.filter_by(member_name=viewer).first() or MemberMusic(member_name=viewer)
    row.url, row.username, row.password_enc = c.url, username, _cipher().encrypt(password.encode()).decode()
    db.session.add(row)
    db.session.commit()
    return jsonify({'ok': True, 'linked': True, 'username': username, 'url': c.url})


@main_bp.route('/api/music/search')
def api_music_search():
    viewer, c, denied = _me()
    if denied:
        return denied
    q = sanitize_text(request.args.get('q') or '').strip()[:100]
    if len(q) < 2:
        return jsonify({'ok': True, 'songs': [], 'albums': [], 'artists': []})
    try:
        return jsonify({'ok': True} | c.search(q))
    except mc.MusicError as err:
        return _fail(err)


@main_bp.route('/api/music/playlists')
def api_music_playlists():
    viewer, c, denied = _me()
    if denied:
        return denied
    try:
        return jsonify({'ok': True, 'playlists': c.playlists()})
    except mc.MusicError as err:
        return _fail(err)


@main_bp.route('/api/music/playlist/<pid>', methods=['GET', 'POST'])
def api_music_playlist(pid: str):
    viewer, c, denied = _me()
    if denied:
        return denied
    pid = re.sub(r'[^A-Za-z0-9_-]', '', pid)[:64]
    try:
        if request.method == 'POST':
            data = request.get_json(silent=True) or {}
            if data.get('delete'):
                c.delete_playlist(pid)
                return jsonify({'ok': True, 'deleted': True})
            ids = [re.sub(r'[^A-Za-z0-9_-]', '', str(i))[:64] for i in (data.get('song_ids') or [])][:500]
            c.save_playlist(sanitize_text(str(data.get('name') or ''))[:120], ids, pid)
        return jsonify({'ok': True} | c.playlist(pid))
    except mc.MusicError as err:
        return _fail(err)


@main_bp.route('/api/music/album/<aid>')
def api_music_album(aid: str):
    viewer, c, denied = _me()
    if denied:
        return denied
    try:
        return jsonify({'ok': True, 'songs': c.album_songs(re.sub(r'[^A-Za-z0-9_-]', '', aid)[:64])})
    except mc.MusicError as err:
        return _fail(err)


@main_bp.route('/api/music/playlists', methods=['POST'])
def api_music_playlist_new():
    viewer, c, denied = _me()
    if denied:
        return denied
    data = request.get_json(silent=True) or {}
    name = sanitize_text(str(data.get('name') or '')).strip()[:120]
    ids = [re.sub(r'[^A-Za-z0-9_-]', '', str(i))[:64] for i in (data.get('song_ids') or [])][:500]
    if not name or not ids:
        return jsonify({'ok': False, 'error': 'Give the playlist a name and add some songs.'}), 400
    try:
        pid = c.save_playlist(name, ids)
        return jsonify({'ok': True, 'id': pid, 'name': name})
    except mc.MusicError as err:
        return _fail(err)


def make_mix(member: str, c: mc.Client, *, kind: str, minutes: int, title: str, vibe: str, save: bool) -> dict:
    songs = mc.curate(c, kind=kind, minutes=minutes, vibe=vibe)
    if not songs:
        raise mc.MusicError('Your music library looks empty, so there was nothing to pick from.')
    name = f"{mc.CURATED} · {title or kind.title()}"
    pid = c.save_playlist(name, [s['id'] for s in songs]) if save else ''
    return {'name': name, 'id': pid, 'songs': songs, 'seconds': sum(s['seconds'] for s in songs), 'kind': kind}


@main_bp.route('/api/music/curate', methods=['POST'])
def api_music_curate():
    viewer, c, denied = _me()
    if denied:
        return denied
    data = request.get_json(silent=True) or {}
    title = sanitize_text(str(data.get('title') or '')).strip()[:80]
    vibe = sanitize_text(str(data.get('vibe') or '')).strip()[:120]
    kind = str(data.get('kind') or '') or mc.kind_from_text(f'{title} {vibe}')
    if kind not in mc.ENERGY:
        kind = mc.kind_from_text(kind)
    minutes = int(_num(data.get('minutes'), 5, 240) or 45)
    try:
        return jsonify({'ok': True} | make_mix(viewer, c, kind=kind, minutes=minutes, title=title or f'{kind.title()} · {date.today():%b %d}',
                                               vibe=vibe, save=bool(data.get('save'))))
    except mc.MusicError as err:
        return _fail(err)


def chat_mix(member: str, message: str) -> dict | None:
    """Mavae chat: "make me a leg day playlist" builds and saves a mix in their Music account."""
    if not re.search(r'\b(playlist|mix|music|songs)\b', message, re.I) or not re.search(r'\b(make|build|create|give|put together|curate|need)\b', message, re.I):
        return None
    if not re.search(r'\b(workout|gym|run|running|lift|leg|arm|upper|lower|hiit|cardio|yoga|stretch|bike|cycling|walk|training|practice|pump)', message, re.I):
        return None
    c = client_for(member)
    if c is None:
        return {'ok': True, 'text': 'I can make that! First connect your Music account: Fitness → 🎵 Workout music → sign in once. Then just ask again.',
                'actions': [], 'choices': [], 'pending': None, 'do': None}
    m = re.search(r'(\d{2,3})\s*(?:min|minute)', message, re.I)
    minutes = int(m.group(1)) if m else 45
    kind = mc.kind_from_text(message)
    title = re.sub(r'\s+', ' ', re.sub(r'(?i)\b(make|build|create|give|me|a|an|please|playlist|mix|for|my|curate|put together|some|music|songs)\b', ' ', message)).strip(' .!?')[:40] or kind.title()
    try:
        mix = make_mix(member, c, kind=kind, minutes=minutes, title=title.title(), vibe='', save=True)
    except mc.MusicError as err:
        return {'ok': True, 'text': f"I couldn't make the mix: {err}", 'actions': [], 'choices': [], 'pending': None, 'do': None}
    return {'ok': True, 'text': f"Done! “{mix['name']}” is in your Music: {len(mix['songs'])} songs, {mix['seconds'] // 60} minutes, built for {kind}. "
                                f"Play it from Fitness → 🎵 Workout music, or in MILLITOP TV.",
            'actions': [], 'choices': ['Make it more upbeat', 'Make a cool-down mix'], 'pending': None, 'do': None}


# ---------------------------------------------------------------- audio and pictures (proxied so the password stays on the server)
@main_bp.route('/api/music/stream/<sid>')
def api_music_stream(sid: str):
    viewer, c, denied = _me()
    if denied:
        return denied
    url, params = c.url_for('stream', id=re.sub(r'[^A-Za-z0-9_-]', '', sid)[:64], estimateContentLength='true')
    headers = {'Range': request.headers['Range']} if request.headers.get('Range') else {}
    try:
        upstream = requests.get(url, params=params, headers=headers, stream=True, timeout=(8, 60))
    except requests.RequestException:
        return ('', 502)
    if upstream.status_code >= 400 or 'json' in (upstream.headers.get('Content-Type') or '') or 'xml' in (upstream.headers.get('Content-Type') or ''):
        upstream.close()
        return ('', 404)
    keep = {k: upstream.headers[k] for k in ('Content-Type', 'Content-Length', 'Content-Range', 'Accept-Ranges') if k in upstream.headers}
    keep.setdefault('Accept-Ranges', 'bytes')

    def body():
        try:
            yield from upstream.iter_content(CHUNK)
        finally:
            upstream.close()
    resp = Response(stream_with_context(body()), status=upstream.status_code, headers=keep)
    resp.headers['Cache-Control'] = 'private, max-age=3600'
    return resp


@main_bp.route('/api/music/cover/<cid>')
def api_music_cover(cid: str):
    viewer, c, denied = _me()
    if denied:
        return ('', 404)
    size = int(_num(request.args.get('size'), 32, 1000) or 300)
    url, params = c.url_for('getCoverArt', id=re.sub(r'[^A-Za-z0-9_-]', '', cid)[:64], size=size)
    try:
        r = requests.get(url, params=params, timeout=10)
    except requests.RequestException:
        return ('', 404)
    if r.status_code != 200 or not (r.headers.get('Content-Type') or '').startswith('image/'):
        return ('', 404)
    resp = Response(r.content, mimetype=r.headers.get('Content-Type'))
    resp.headers['Cache-Control'] = 'private, max-age=604800'
    return resp
