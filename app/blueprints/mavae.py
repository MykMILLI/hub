"""Mavae in Home Hub. One assistant for both apps: conversation and
questions go to MILLITOP's Mavae through the dashboard (shared bridge key);
shopping lists, chores, memos and gold stars are handled here
(services/mavae_actions.py), and the person's own browser carries out the
change so Home Hub's normal permissions apply. Her voice comes from the
dashboard too, so she sounds the same in Home Hub and MILLITOP TV."""
from __future__ import annotations

import os
import re

import requests
from flask import Response, current_app, jsonify, request, session

from . import main_bp

_SAFE_PATH = re.compile(r'^/[A-Za-z0-9/_-]{0,80}$')


def _bridge() -> tuple[str, str]:
    cfg = current_app.config.get('HOMEHUB_CONFIG', {}) or {}
    millitop = cfg.get('millitop') if isinstance(cfg.get('millitop'), dict) else {}
    url = str(os.environ.get('MILLITOP_API_URL') or millitop.get('api_url') or 'https://tvadmin.millitop.net').strip().rstrip('/')
    key = str(os.environ.get('MILLITOP_BRIDGE_KEY') or millitop.get('bridge_key') or '').strip()
    return url, key


def _clean_actions(raw) -> list[dict]:
    actions = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        url = str(item.get('url') or '')
        label = str(item.get('label') or '').strip()[:60]
        if not label or not _SAFE_PATH.match(url) or url.startswith('//'):
            continue
        actions.append({'label': label, 'url': url, 'open': bool(item.get('open'))})
    return actions[:3]


@main_bp.route('/api/mavae/chat', methods=['POST'])
def api_mavae_chat():
    member = (session.get('current_member') or '').strip()
    if not member:
        return jsonify({'ok': False, 'error': 'Sign in to talk to Mavae.'}), 401
    data = request.get_json(silent=True) or {}
    message = str(data.get('message') or '').strip()[:800]
    if not message:
        return jsonify({'ok': False, 'error': 'Ask me something.'}), 400
    history = []
    for item in (data.get('history') if isinstance(data.get('history'), list) else [])[-6:]:
        if isinstance(item, dict) and isinstance(item.get('text'), str):
            role = 'assistant' if item.get('role') == 'assistant' else 'user'
            history.append({'role': role, 'text': item['text'][:800]})
    page = str(data.get('page') or '/')
    page = page if _SAFE_PATH.match(page) else '/'
    pending = data.get('pending') if isinstance(data.get('pending'), dict) else None

    from ..services import mavae_actions
    try:
        planned = mavae_actions.handle(message, member, pending)
    except Exception:
        current_app.logger.exception('Mavae action planning failed')
        planned = None
    if planned:
        return jsonify(planned)

    url, key = _bridge()
    if not key:
        return jsonify({'ok': True, 'text': "I'm not set up in Home Hub yet. Ask your admin to add the MILLITOP bridge key.", 'actions': []})
    try:
        response = requests.post(
            f"{url}/api/hub/mavae",
            json={'message': message, 'history': history, 'page': page, 'member': {'name': member},
                  'home': _safe_context(mavae_actions, member)},
            headers={'x-hub-key': key, 'User-Agent': 'HomeHub-Mavae/1'},
            timeout=55,
        )
        reply = response.json() if response.content else {}
    except (requests.RequestException, ValueError):
        return jsonify({'ok': True, 'text': "I can't reach MILLITOP right now. Try again in a moment.", 'actions': []})
    if response.status_code >= 400 or not isinstance(reply, dict):
        error = reply.get('error') if isinstance(reply, dict) else None
        return jsonify({'ok': True, 'text': error or "I couldn't answer that right now. Try again in a moment.", 'actions': []})
    intent = reply.get('intent') if isinstance(reply.get('intent'), dict) else None
    if intent:
        try:
            planned = mavae_actions.handle_intent(intent, member)
        except Exception:
            current_app.logger.exception('Mavae intent failed')
            planned = None
        if planned:
            return jsonify(planned)
    return jsonify({
        'ok': True,
        'text': str(reply.get('text') or '')[:1500],
        'actions': _clean_actions(reply.get('actions')),
        'choices': [], 'pending': None, 'do': None,
    })


def _safe_context(actions_module, member: str) -> dict:
    try:
        return actions_module.context_for_ai(member)
    except Exception:
        return {}


@main_bp.route('/api/mavae/speech', methods=['POST'])
def api_mavae_speech():
    """Mavae's voice: the dashboard turns her reply into speech with the same
    voice MILLITOP TV uses. Returns audio, or 204 when the voice isn't set up
    (the page then stays quiet or uses the browser's own voice)."""
    if not (session.get('current_member') or '').strip():
        return jsonify({'ok': False, 'error': 'Sign in first.'}), 401
    text = str((request.get_json(silent=True) or {}).get('text') or '').strip()[:600]
    if not text:
        return Response(status=204)
    url, key = _bridge()
    if not key:
        return Response(status=204)
    try:
        upstream = requests.post(
            f"{url}/api/hub/mavae/speech",
            json={'text': text},
            headers={'x-hub-key': key, 'User-Agent': 'HomeHub-Mavae/1'},
            timeout=30,
        )
    except requests.RequestException:
        return Response(status=204)
    ctype = upstream.headers.get('Content-Type', '')
    if upstream.status_code != 200 or not ctype.startswith('audio/'):
        return Response(status=204)
    return Response(upstream.content, mimetype=ctype.split(';')[0], headers={'Cache-Control': 'no-store'})
