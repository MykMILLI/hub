"""How-to videos played inside Fitness (YouTube embeds, never a link out)."""
from __future__ import annotations

import re

from flask import jsonify, request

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
