"""Mavae in Home Hub: questions go to MILLITOP's Mavae (one assistant for
both apps) through the dashboard, with a shared bridge key. This round she
explains Home Hub and MILLITOP TV and opens pages; she changes no data."""
from __future__ import annotations

import os
import re

import requests
from flask import current_app, jsonify, request, session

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

    url, key = _bridge()
    if not key:
        return jsonify({'ok': True, 'text': "I'm not set up in Home Hub yet. Ask your admin to add the MILLITOP bridge key.", 'actions': []})
    try:
        response = requests.post(
            f"{url}/api/hub/mavae",
            json={'message': message, 'history': history, 'page': page, 'member': {'name': member}},
            headers={'x-hub-key': key, 'User-Agent': 'HomeHub-Mavae/1'},
            timeout=55,
        )
        reply = response.json() if response.content else {}
    except (requests.RequestException, ValueError):
        return jsonify({'ok': True, 'text': "I can't reach MILLITOP right now. Try again in a moment.", 'actions': []})
    if response.status_code >= 400 or not isinstance(reply, dict):
        error = reply.get('error') if isinstance(reply, dict) else None
        return jsonify({'ok': True, 'text': error or "I couldn't answer that right now. Try again in a moment.", 'actions': []})
    return jsonify({
        'ok': True,
        'text': str(reply.get('text') or '')[:1500],
        'actions': _clean_actions(reply.get('actions')),
    })
