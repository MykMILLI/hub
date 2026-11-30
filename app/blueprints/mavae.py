"""Mavae in Home Hub. One assistant for both apps: conversation and
questions go to MILLITOP's Mavae through the dashboard (shared bridge key);
shopping lists, chores, memos and gold stars are handled here
(services/mavae_actions.py), and the person's own browser carries out the
change so Home Hub's normal permissions apply. Her voice comes from the
dashboard too, so she sounds the same in Home Hub and MILLITOP TV."""
from __future__ import annotations

import os
import re
import time

import requests
from flask import Response, current_app, jsonify, request, session

from . import main_bp

_SAFE_PATH = re.compile(r'^/[A-Za-z0-9/_-]{0,80}$')


def _bridge() -> tuple[str, str]:
    cfg = current_app.config.get('HOMEHUB_CONFIG', {}) or {}
    millitop = cfg.get('millitop') if isinstance(cfg.get('millitop'), dict) else {}
    url = str(os.environ.get('MILLITOP_API_URL') or millitop.get('api_url') or 'https://tvadmin.millitop.net').strip().rstrip('/')
    key = str(os.environ.get('MILLITOP_BRIDGE_KEY') or millitop.get('bridge_key') or '').strip()
    if key and not re.fullmatch(r'[A-Za-z0-9_-]{20,200}', key):
        # Never log the key itself.
        current_app.logger.warning('Mavae: MILLITOP_BRIDGE_KEY looks damaged (%d characters, unexpected characters). '
                                   'Re-run tools\\setup-homehub-bridge.ps1 from the MILLITOP repo.', len(key))
        return url, ''
    return url, key


def _who(member: str) -> dict:
    """Who is talking, for Mavae's lessons: Home Hub admins are her trainers,
    and the admins' emails tell MILLITOP which household this is."""
    from ..models import FamilyMember
    from ..permissions import is_admin_name
    row = FamilyMember.query.filter_by(name=member).first()
    admins = [m for m in FamilyMember.query.all() if is_admin_name(m.name) and (m.email or '').strip()]
    return {
        'member': {'name': member, 'email': (getattr(row, 'email', '') or '').strip().lower() or None, 'is_admin': is_admin_name(member)},
        'admin_emails': [m.email.strip().lower() for m in admins][:10],
        'admin_names': [m.name.split(' ')[0] for m in admins][:4],
    }


_SHORTCUTS: dict[str, tuple[float, list]] = {}


def _shortcuts(url: str, key: str, who: dict, text: str) -> list:
    """Taught shortcuts ("the big list" means Costco), cached for 2 minutes."""
    cache_key = (who['member'].get('email') or '') + '|' + ','.join(who['admin_emails'])
    hit = _SHORTCUTS.get(cache_key)
    if hit and hit[0] > time.time():
        return hit[1]
    try:
        reply = requests.post(f"{url}/api/hub/mavae/lessons", json={'text': text, **who},
                              headers={'x-hub-key': key, 'User-Agent': 'HomeHub-Mavae/1'}, timeout=4).json()
        found = [s for s in reply.get('shortcuts') or [] if isinstance(s, dict) and s.get('phrase') and s.get('means')][:100]
    except (requests.RequestException, ValueError, AttributeError):
        found = hit[1] if hit else []
    _SHORTCUTS[cache_key] = (time.time() + 120, found)
    return found


def _apply_shortcuts(text: str, shortcuts: list) -> str:
    for item in shortcuts:
        phrase = str(item['phrase'])[:80]
        text = re.sub(rf"(?<![A-Za-z0-9]){re.escape(phrase)}(?![A-Za-z0-9])", lambda _m: str(item['means'])[:200], text, flags=re.I)
    return text


_HOME_COMMAND = re.compile(
    r"\b(?:turn|switch|shut|power|flip|dim|brighten|lock|unlock)\b|^(?:open|close)\b"
    r"|^(?:is|are)\b.*\b(?:on|off|open|closed|locked|unlocked|playing)\??$|\b(?:lights?|lamps?|tv|fan)\s+(?:on|off)$",
    re.I,
)
_YES = re.compile(r"^(?:y|yes|yeah|yep|sure|ok(?:ay)?|do it|go ahead|please do)\b", re.I)


def _home_command(url: str, key: str, who: dict, member: str, text: str, confirm: bool = False) -> dict | None:
    """Lights, the TV, locks... through Home Assistant (via MILLITOP)."""
    from ..services import mavae_family
    kind = mavae_family.about(member).get('kind', 'adult')
    try:
        reply = requests.post(
            f"{url}/api/hub/home/command",
            json={'text': text, 'confirm': confirm, 'member': {**who['member'], 'kind': kind}},
            headers={'x-hub-key': key, 'User-Agent': 'HomeHub-Mavae/1'}, timeout=20,
        ).json()
    except (requests.RequestException, ValueError):
        return {'ok': True, 'text': "I couldn't reach the house controls just now. Try again in a moment?", 'actions': [],
                'choices': [], 'pending': None, 'do': None}
    if not isinstance(reply, dict) or not reply.get('text'):
        return None
    asking = reply.get('confirm') is True
    return {'ok': True, 'text': str(reply['text'])[:600], 'actions': [], 'do': None,
            'choices': ['Yes', 'No'] if asking else [],
            'pending': {'kind': 'home.confirm', 'text': text[:300]} if asking else None}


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
    url, key = _bridge()
    who = _who(member)
    if key:
        message = _apply_shortcuts(message, _shortcuts(url, key, who, message))
    try:
        planned = mavae_actions.handle(message, member, pending)
    except Exception:
        current_app.logger.exception('Mavae action planning failed')
        planned = None
    if planned:
        return jsonify(planned)

    if key and isinstance(pending, dict) and pending.get('kind') == 'home.confirm':
        if _YES.match(message.strip()):
            confirmed = _home_command(url, key, who, member, str(pending.get('text') or ''), confirm=True)
            if confirmed:
                return jsonify(confirmed)
        elif re.match(r"^(?:no|nope|nah|cancel|never ?mind)\b", message.strip(), re.I):
            return jsonify({'ok': True, 'text': "Okay, I'll leave it.", 'actions': [], 'choices': [], 'pending': None, 'do': None})
    if key and _HOME_COMMAND.search(message):
        home = _home_command(url, key, who, member, message)
        if home:
            return jsonify(home)

    if not key:
        return jsonify({'ok': True, 'text': "I'm not set up in Home Hub yet. Ask your admin to add the MILLITOP bridge key.", 'actions': []})
    try:
        response = requests.post(
            f"{url}/api/hub/mavae",
            json={'message': message, 'history': history, 'page': page, **who,
                  'home': _safe_context(mavae_actions, member)},
            headers={'x-hub-key': key, 'User-Agent': 'HomeHub-Mavae/1'},
            timeout=55,
        )
    except requests.Timeout:
        current_app.logger.warning('Mavae: MILLITOP at %s took too long to answer', url)
        return jsonify({'ok': True, 'text': "Sorry, I'm thinking slowly right now. Could you ask me again in a moment?", 'actions': []})
    except requests.RequestException as error:
        current_app.logger.warning('Mavae: cannot reach MILLITOP at %s: %s', url, error)
        return jsonify({'ok': True, 'text': "I can't reach my MILLITOP side right now, so I can only help with Home Hub things like lists, chores, memos, stars and bedtime. Try again in a moment?", 'actions': []})
    try:
        reply = response.json() if response.content else {}
    except ValueError:
        # Usually a web page instead of an answer (e.g. a Cloudflare challenge).
        current_app.logger.warning('Mavae: MILLITOP at %s answered %s with %s instead of JSON: %.160s', url, response.status_code,
                                   response.headers.get('Content-Type', '?'), response.text.replace('\n', ' '))
        return jsonify({'ok': True, 'text': "I can't reach my MILLITOP side right now, so I can only help with Home Hub things like lists, chores, memos, stars and bedtime. Try again in a moment?", 'actions': []})
    if response.status_code >= 400 or not isinstance(reply, dict):
        error = reply.get('error') if isinstance(reply, dict) else None
        return jsonify({'ok': True, 'text': error or "I couldn't answer that right now. Try again in a moment.", 'actions': []})
    # She learned from a correction: say so, and redo it the right way if asked.
    if reply.get('learned') is not None or reply.get('redo') or reply.get('undo_last'):
        said = str(reply.get('text') or '')[:600]
        redo = str(reply.get('redo') or '')[:300]
        undo_last = reply.get('undo_last') is True
        planned = None
        if redo:
            try:
                planned = mavae_actions.handle(_apply_shortcuts(redo, _shortcuts(url, key, who, redo)), member, None)
            except Exception:
                current_app.logger.exception('Mavae redo failed')
        if planned:
            planned['text'] = f"{said} {planned['text']}".strip()
            planned['undo_last'] = undo_last
            return jsonify(planned)
        return jsonify({'ok': True, 'text': said or 'Thanks for telling me!', 'actions': [], 'choices': [], 'pending': None,
                        'do': None, 'undo_last': undo_last})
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


@main_bp.route('/api/mavae/feedback', methods=['POST'])
def api_mavae_feedback():
    """Someone undid what Mavae did: she notes it as a suggestion for the
    trainers to look at (nothing changes until they approve)."""
    member = (session.get('current_member') or '').strip()
    if not member:
        return jsonify({'ok': False, 'error': 'Sign in first.'}), 401
    data = request.get_json(silent=True) or {}
    if data.get('kind') != 'undo':
        return jsonify({'ok': False, 'error': 'Unknown feedback.'}), 400
    url, key = _bridge()
    if not key:
        return jsonify({'ok': True, 'saved': False})
    try:
        requests.post(f"{url}/api/hub/mavae/notice",
                      json={'said': str(data.get('said') or '')[:400], 'did': str(data.get('did') or '')[:400], **_who(member)},
                      headers={'x-hub-key': key, 'User-Agent': 'HomeHub-Mavae/1'}, timeout=8)
    except requests.RequestException:
        return jsonify({'ok': True, 'saved': False})
    return jsonify({'ok': True, 'saved': True})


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
