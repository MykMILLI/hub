"""How-to videos played inside Fitness (YouTube embeds, never a link out)."""
from __future__ import annotations

import re

import requests

from flask import Response, abort, jsonify, request, stream_with_context

from . import main_bp
from ..permissions import is_admin_name
from ..services import howto_video as hv
from .fitness import _viewer


def _name() -> str:
    raw = request.args.get('name') if request.method == 'GET' else (request.get_json(silent=True) or {}).get('name')
    return re.sub(r'\s+', ' ', str(raw or '')).strip()[:120]


@main_bp.route('/api/fitness/howto-video', methods=['GET', 'POST'])
def api_fitness_howto_video():
    viewer = _viewer()
    if not viewer:
        return jsonify({'ok': False, 'error': 'Please sign in'}), 401
    name = _name()
    if not name:
        return jsonify({'ok': False, 'error': 'Which exercise?'}), 400
    if request.method == 'GET':
        return jsonify({'ok': True, 'video': hv.video_for(name), 'can_search': hv.key_status()['configured'], 'admin': is_admin_name(viewer)})
    data = request.get_json(silent=True) or {}
    try:
        video = hv.choose(name, viewer, url=str(data['url'])[:300] if data.get('url') is not None else None,
                          another=bool(data.get('another')), clear=bool(data.get('clear')))
    except ValueError as err:
        return jsonify({'ok': False, 'error': str(err)}), 400
    if data.get('clear'):
        video = hv.video_for(name)            # search again straight away
    return jsonify({'ok': True, 'video': video})


@main_bp.route('/api/fitness/youtube-key', methods=['GET', 'POST'])
def api_fitness_youtube_key():
    viewer = _viewer()
    if not viewer or not is_admin_name(viewer):
        return jsonify({'ok': False, 'error': 'Only a Home Hub admin can change this.'}), 403
    if request.method == 'POST':
        data = request.get_json(silent=True) or {}
        if 'key' in data:
            key = str(data.get('key') or '').strip()
            if key and not hv.KEY_SHAPE.match(key):
                return jsonify({'ok': False, 'error': 'That doesn\'t look like a YouTube API key.'}), 400
            hv.set_key(key, viewer)
        if 'piped' in data:
            try:
                hv.set_piped(str(data.get('piped') or '')[:200], viewer)
            except ValueError as err:
                return jsonify({'ok': False, 'error': str(err)}), 400
    return jsonify({'ok': True, **hv.key_status()})          # never the key itself (the Piped address isn't secret)


@main_bp.route('/api/fitness/howto-video/play')
def api_fitness_howto_video_play():
    """How to play a video: through Piped when it's set up and answering, else YouTube's own player."""
    if not _viewer():
        return jsonify({'ok': False, 'error': 'Please sign in'}), 401
    vid = re.sub(r'[^A-Za-z0-9_-]', '', request.args.get('id', ''))[:11]
    return jsonify({'ok': True, 'id': vid, 'piped': hv.piped_stream(vid)})


@main_bp.route('/fitness/howto-stream/<vid>')
def fitness_howto_stream(vid):
    """Passes a Piped video (or its picture) from the containers on mfin-225 to the browser, seeking included."""
    if not _viewer():
        abort(401)
    url = hv.stream_upstream(re.sub(r'[^A-Za-z0-9_-]', '', vid)[:11], poster=request.args.get('poster') == '1')
    if not url:
        abort(404)
    headers = {'User-Agent': 'HomeHub-Fitness/1'}
    if request.headers.get('Range'):
        headers['Range'] = request.headers['Range'][:100]
    try:
        up = requests.get(url, headers=headers, stream=True, timeout=(5, 30))
    except requests.RequestException:
        abort(502)
    if up.status_code not in (200, 206):
        up.close()
        abort(502)
    keep = {k: up.headers[k] for k in ('Content-Type', 'Content-Length', 'Content-Range', 'Accept-Ranges') if k in up.headers}

    def body():
        try:
            yield from up.iter_content(64 * 1024)
        finally:
            up.close()
    resp = Response(stream_with_context(body()), status=up.status_code, headers=keep, direct_passthrough=True)
    resp.headers['Cache-Control'] = 'private, max-age=3600'
    return resp
