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
from flask import Response, current_app, jsonify, render_template, request, session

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
    everyone = FamilyMember.query.all()
    admins = [m for m in everyone if is_admin_name(m.name) and (m.email or '').strip()]
    # After the admins, the rest of the household's emails: any one of them that is in the
    # MILLITOP household lets MILLITOP find it (e.g. when someone signed in with a PIN).
    others = [m for m in everyone if m not in admins and (m.email or '').strip() and (m.access_tier or 'immediate') != 'extended']
    emails = []
    for m in admins + others:
        e = m.email.strip().lower()
        if '@' in e and e not in emails and not e.endswith('.local'):
            emails.append(e)
    return {
        'member': {'name': member, 'email': (getattr(row, 'email', '') or '').strip().lower() or None, 'is_admin': is_admin_name(member)},
        'admin_emails': emails[:10],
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
        response = requests.post(
            f"{url}/api/hub/home/command",
            json={'text': text, 'confirm': confirm, 'member': {**who['member'], 'kind': kind}},
            headers={'x-hub-key': key, 'User-Agent': 'HomeHub-Mavae/1'}, timeout=20,
        )
        if response.status_code >= 400:
            current_app.logger.warning('Mavae house command: MILLITOP returned HTTP %s.', response.status_code)
            return {'ok': True, 'text': "I couldn't connect to the house bridge. Check the House tab for details.", 'actions': [],
                    'choices': [], 'pending': None, 'do': None}
        reply = response.json()
    except (requests.RequestException, ValueError):
        return {'ok': True, 'text': "I couldn't reach the house controls just now. Try again in a moment?", 'actions': [],
                'choices': [], 'pending': None, 'do': None}
    if isinstance(reply, dict) and reply.get('handled') is False:
        return None
    if not isinstance(reply, dict) or not reply.get('text'):
        current_app.logger.warning('Mavae house command: MILLITOP returned an invalid response.')
        return {'ok': True, 'text': "The house bridge gave me an invalid response. Check the House tab for details.", 'actions': [],
                'choices': [], 'pending': None, 'do': None}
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


def _rank(name: str) -> int:
    """How much someone may do: child 0, extended family 1, grown-up 2, admin 3."""
    from ..permissions import is_admin_name, is_extended_member
    from ..services import gold_stars as gs
    if gs.resolve_child(name):
        return 0
    if is_admin_name(name):
        return 3
    return 1 if is_extended_member(name) else 2


def _speaking(member: str, spoken_by) -> str:
    """Who Mavae answers as. A recognized voice can only make her more careful,
    never give more access than the signed-in account (Avery's voice on Mykal's
    tablet acts as Avery; Mykal's voice on Avery's tablet still acts as Avery)."""
    from ..models import FamilyMember
    name = str(spoken_by or '').strip()[:64]
    if not name or name == member:
        return member
    row = FamilyMember.query.filter_by(name=name).first()
    if row is None:
        return member
    return row.name if _rank(row.name) <= _rank(member) else member


def _ears_call(path: str, member: str, body: dict, timeout: int = 30):
    url, key = _bridge()
    if not key:
        return {'ok': False, 'error': "Mavae isn't connected to MILLITOP yet."}, 503
    try:
        response = requests.post(f"{url}{path}", json={**body, **_who(member)},
                                 headers={'x-hub-key': key, 'User-Agent': 'HomeHub-Mavae/1'}, timeout=timeout)
        data = response.json()
    except (requests.RequestException, ValueError):
        return {'ok': False, 'error': "I can't reach Mavae's ears right now."}, 502
    return (data if isinstance(data, dict) else {'ok': False}), response.status_code


@main_bp.route('/mavae/voice', methods=['GET'])
def mavae_voice_page():
    from ..models import FamilyMember
    from ..permissions import is_admin_name, is_system_account
    from ..services import gold_stars as gs
    member = (session.get('current_member') or '').strip()
    if not member:
        return jsonify({'ok': False, 'error': 'Sign in first.'}), 401
    admin = is_admin_name(member)
    people = [
        {'name': m.name, 'kid': bool(gs.resolve_child(m.name))}
        for m in FamilyMember.query.order_by(FamilyMember.added_at).all()
        if m.name and not is_system_account(m.name) and (admin or m.name == member)
    ]
    return render_template('mavae_voice.html', actor=member, is_admin=admin, people=people)


def _may_manage_voice(member: str, person: str) -> bool:
    from ..permissions import is_admin_name
    return bool(person) and (person == member or is_admin_name(member))


@main_bp.route('/api/mavae/voice/enroll', methods=['POST'])
def api_mavae_voice_enroll():
    member = (session.get('current_member') or '').strip()
    data = request.get_json(silent=True) or {}
    person = str(data.get('person') or '').strip()[:64]
    if not member or not _may_manage_voice(member, person):
        return jsonify({'ok': False, 'error': 'You can record your own voice (Mykal or Rachel can record for the kids).'}), 403
    samples = [s for s in (data.get('samples') if isinstance(data.get('samples'), list) else []) if isinstance(s, str)][:12]
    if len(samples) < 3 or sum(len(s) for s in samples) > 6_000_000:
        return jsonify({'ok': False, 'error': 'Please record all the phrases.'}), 400
    body, status = _ears_call('/api/hub/ears/enroll', member, {'person': person, 'samples': samples}, timeout=150)
    return jsonify(body), status


@main_bp.route('/api/mavae/voice/list', methods=['POST'])
def api_mavae_voice_list():
    member = (session.get('current_member') or '').strip()
    if not member:
        return jsonify({'ok': False, 'error': 'Sign in first.'}), 401
    body, status = _ears_call('/api/hub/ears/voices', member, {})
    return jsonify(body), status


@main_bp.route('/api/mavae/voice/forget', methods=['POST'])
def api_mavae_voice_forget():
    member = (session.get('current_member') or '').strip()
    person = str((request.get_json(silent=True) or {}).get('person') or '').strip()[:64]
    if not member or not _may_manage_voice(member, person):
        return jsonify({'ok': False, 'error': 'Not allowed.'}), 403
    body, status = _ears_call('/api/hub/ears/forget', member, {'person': person})
    return jsonify(body), status


_ME_CACHE: dict = {}


# Not /api/mavae/me: that address is the Mavae home screen's personal settings (mavae_home.py).
@main_bp.route('/api/mavae/avatar', methods=['GET'])
def api_mavae_avatar():
    """Who is signed in, for the Mavae app's picture. It is the same picture they use in
    MILLITOP TV when they have one there, else their Home Hub picture, else their initial."""
    member = (session.get('current_member') or '').strip()
    if not member:
        return jsonify({'ok': False, 'error': 'Sign in first.'}), 401
    from ..models import FamilyMember
    row = FamilyMember.query.filter_by(name=member).first()
    hit = _ME_CACHE.get(member)
    if hit and time.time() - hit[0] < 300:
        avatar = hit[1]
    else:
        body, status = _ears_call('/api/hub/avatar', member, {}, timeout=6)
        got = str(body.get('avatar') or '') if status == 200 else ''
        avatar = got if got.startswith('data:image/png;base64,') and len(got) < 800000 else ''
        _ME_CACHE[member] = (time.time(), avatar)
    own = str(getattr(row, 'avatar', '') or '')
    if not avatar and own.startswith('data:image/') and len(own) <= 500000:
        avatar = own
    return jsonify({'ok': True, 'name': member, 'avatar': avatar, 'one_click': bool(session.get('supabase_email'))})


@main_bp.route('/api/mavae/ears/ticket', methods=['POST'])
def api_mavae_ears_ticket():
    """A one-time ticket for this page to stream its microphone to Mavae's ears."""
    member = (session.get('current_member') or '').strip()
    if not member:
        return jsonify({'ok': False, 'error': 'Sign in first.'}), 401
    data = request.get_json(silent=True) or {}
    # A Hub page is always someone's signed-in session, so "Hey Mavae" wakes her even when the voice on this
    # microphone doesn't match a voice profile closely enough (a short wake phrase through a laptop or phone mic
    # often scores just under the bar, and she then ignored it without a word). Her answer still goes to the
    # recognized voice when there is one, else to whoever is signed in. A page can still ask for voices_only.
    body, status = _ears_call('/api/hub/ears/ticket', member, {
        'name_only': data.get('name_only') is True, 'voices_only': data.get('voices_only') is True}, timeout=10)
    if status == 200 and body.get('ticket'):
        url, _ = _bridge()
        ws = re.sub(r'^http', 'ws', url)
        return jsonify({'ok': True, 'url': f"{ws}{body.get('path') or '/api/mavae/ears'}?ticket={body['ticket']}"})
    return jsonify(body), status


@main_bp.route('/api/mavae/chat', methods=['POST'])
def api_mavae_chat():
    """Mavae's chat, with memory: every exchange is saved to a conversation for the
    person she was talking with (a recognized voice, else whoever is signed in), so it
    can be picked up again in the Mavae app or on any Mavae Home device."""
    from . import mavae_conversations as convo
    member = (session.get('current_member') or '').strip()
    if not member:
        return _mavae_chat_core()
    data = request.get_json(silent=True) or {}
    who = _speaking(member, data.get('speaker'))
    message = str(data.get('message') or '').strip()[:12000]
    resumed = convo.maybe_resume(who, message, data.get('conversation_id'))
    if resumed:
        return jsonify(resumed)
    conversation = convo.open_conversation(who, data.get('conversation_id'), data.get('surface'))
    if conversation is not None and not data.get('history'):
        data['history'] = convo.history_for(conversation)  # the saved conversation is her memory
    response = _mavae_chat_core()
    payload = response.get_json(silent=True) if hasattr(response, 'get_json') else None
    if conversation is None or not isinstance(payload, dict) or not message:
        return response
    convo.save_exchange(conversation, who, message, payload)
    payload['conversation_id'] = conversation.id
    payload['conversation_title'] = conversation.title
    return jsonify(payload)


def _mavae_chat_core(stream_ctx=None):
    """stream_ctx: when given, stop right before asking MILLITOP and hand back what is needed to stream it."""
    member = (session.get('current_member') or '').strip()
    if not member:
        return jsonify({'ok': False, 'error': 'Sign in to talk to Mavae.'}), 401
    data = request.get_json(silent=True) or {}
    member = _speaking(member, data.get('speaker'))
    # Mavae recognized a grown-up's voice: for a minute or two they may confirm the kids'
    # routine steps on this device, even when the routines are locked.
    spoken_by = str(data.get('speaker') or '').strip()
    if spoken_by and spoken_by == member and _rank(member) >= 2:
        from .mavae_home import note_grownup_voice
        note_grownup_voice(member)
    message = str(data.get('message') or '').strip()[:12000]
    if not message:
        return jsonify({'ok': False, 'error': 'Ask me something.'}), 400
    history = []
    for item in (data.get('history') if isinstance(data.get('history'), list) else [])[-12:]:
        if isinstance(item, dict) and isinstance(item.get('text'), str):
            role = 'assistant' if item.get('role') == 'assistant' else 'user'
            history.append({'role': role, 'text': item['text'][:4000]})
    page = str(data.get('page') or '/')
    page = page if _SAFE_PATH.match(page) else '/'
    pending = data.get('pending') if isinstance(data.get('pending'), dict) else None

    from ..services import mavae_actions
    if data.get('surface') == 'android':
        # Mavae installed on a phone: alarms, timers, calls, texts, directions, apps... done on that phone.
        from ..services import mavae_phone
        phone = mavae_phone.parse(message)
        if phone:
            return jsonify({'ok': True, 'text': phone['say'], 'do': phone, 'as': member, 'actions': [], 'choices': [], 'pending': None})
    try:
        # "I had 2 eggs and toast": Mavae logs it in Fitness → Food.
        from .fitness_food import chat_log
        food = chat_log(member, message)
    except Exception:
        current_app.logger.exception('Mavae food logging failed')
        food = None
    if food:
        food['as'] = member
        return jsonify(food)
    try:
        # "Make me a leg day playlist": Mavae builds it from their Music library and saves it there.
        from .music import chat_mix
        mix = chat_mix(member, message)
    except Exception:
        current_app.logger.exception('Mavae workout mix failed')
        mix = None
    if mix:
        mix['as'] = member
        return jsonify(mix)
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
        planned['as'] = member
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
    if stream_ctx is not None:
        stream_ctx.update(message=message, history=history, page=page, url=url, key=key, who=who, member=member,
                          surface='app' if data.get('surface') in ('app', 'android') else 'voice', home=_context_for(mavae_actions, member, message))
        return None
    try:
        response = requests.post(
            f"{url}/api/hub/mavae",
            json={'message': message, 'history': history, 'page': page, **who,
                  'surface': 'app' if data.get('surface') in ('app', 'android') else 'voice',
                  'home': _context_for(mavae_actions, member, message)},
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
    return jsonify(_finish_reply(reply, member, url, key, who))


def _finish_reply(reply: dict, member: str, url: str, key: str, who: dict) -> dict:
    """Turn MILLITOP's answer into Home Hub's reply: carry out intents, learn from corrections, clean it up."""
    from ..services import mavae_actions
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
            return (planned)
        return ({'ok': True, 'text': said or 'Thanks for telling me!', 'actions': [], 'choices': [], 'pending': None,
                        'do': None, 'undo_last': undo_last})
    intent = reply.get('intent') if isinstance(reply.get('intent'), dict) else None
    if intent:
        try:
            planned = mavae_actions.handle_intent(intent, member)
        except Exception:
            current_app.logger.exception('Mavae intent failed')
            planned = None
        if planned:
            return (planned)
    return ({
        'ok': True,
        'text': str(reply.get('text') or '')[:1500],
        'actions': _clean_actions(reply.get('actions')),
        'choices': [], 'pending': None, 'do': None,
        'mood': reply.get('mood') if reply.get('mood') in _MOODS else None,
        'sources': _clean_sources(reply.get('sources')),
    })


_MOODS = {'warm', 'excited', 'playful', 'calm', 'gentle', 'sympathetic', 'serious'}


def _clean_sources(raw) -> list[dict]:
    out = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        url = str(item.get('url') or '')
        if not re.match(r'^https?://[^\s]{3,500}$', url):
            continue
        out.append({'title': str(item.get('title') or '')[:160], 'url': url, 'source': str(item.get('source') or '')[:80]})
    return out[:5]


def _safe_context(actions_module, member: str) -> dict:
    try:
        return actions_module.context_for_ai(member)
    except Exception:
        return {}


def _context_for(actions_module, member: str, message: str) -> dict:
    """What Mavae knows about today, plus live scores when the message is about a team or a game."""
    home = _safe_context(actions_module, member)
    try:
        from ..services import mavae_sports
        games = mavae_sports.facts_for(message, member)
    except Exception:
        current_app.logger.debug('Mavae sports facts skipped', exc_info=True)
        games = []
    if games:
        home = dict(home or {})
        home['today'] = (games + list(home.get('today') or []))[:10]   # scores first: MILLITOP keeps 10
    return home


@main_bp.route('/api/mavae/chat/stream', methods=['POST'])
def api_mavae_chat_stream():
    """Same as /api/mavae/chat, but the answer arrives as server-sent events while she writes it:
    {type: 'delta', text} then {type: 'done', ...the usual reply}. Instant answers (lists, chores,
    sums) come back as a single 'done'."""
    import json
    from flask import stream_with_context
    from . import mavae_conversations as convo
    member = (session.get('current_member') or '').strip()
    if not member:
        return jsonify({'ok': False, 'error': 'Sign in to talk to Mavae.'}), 401
    data = request.get_json(silent=True) or {}
    who_name = _speaking(member, data.get('speaker'))
    message = str(data.get('message') or '').strip()[:12000]
    headers = {'Cache-Control': 'no-cache, no-transform', 'X-Accel-Buffering': 'no'}

    def sse(obj):
        return f"data: {json.dumps(obj)}\n\n"

    def only(payload):
        return Response(sse({'type': 'done', **payload}), mimetype='text/event-stream', headers=headers)

    resumed = convo.maybe_resume(who_name, message, data.get('conversation_id'))
    if resumed:
        return only(resumed)
    conversation = convo.open_conversation(who_name, data.get('conversation_id'), data.get('surface'))
    if conversation is not None and not data.get('history'):
        data['history'] = convo.history_for(conversation)

    def remember(payload):
        if conversation is not None and isinstance(payload, dict) and message:
            convo.save_exchange(conversation, who_name, message, payload)
            payload['conversation_id'] = conversation.id
            payload['conversation_title'] = conversation.title
        return payload

    ctx: dict = {}
    early = _mavae_chat_core(stream_ctx=ctx)
    if early is not None:
        response, status = (early if isinstance(early, tuple) else (early, 200))
        if status >= 400:
            return early
        return only(remember(response.get_json(silent=True) or {}))

    def generate():
        final = None
        try:
            with requests.post(f"{ctx['url']}/api/hub/mavae/stream",
                               json={'message': ctx['message'], 'history': ctx['history'], 'page': ctx['page'], **ctx['who'],
                                     'surface': ctx['surface'], 'home': ctx['home']},
                               headers={'x-hub-key': ctx['key'], 'User-Agent': 'HomeHub-Mavae/1'},
                               stream=True, timeout=(5, 70)) as upstream:
                if upstream.status_code != 200:
                    raise requests.RequestException(f"status {upstream.status_code}")
                for line in upstream.iter_lines(chunk_size=None, decode_unicode=True):
                    if not line or not line.startswith('data: '):
                        continue
                    try:
                        event = json.loads(line[6:])
                    except ValueError:
                        continue
                    if event.get('type') == 'delta':
                        yield sse({'type': 'delta', 'text': str(event.get('text') or '')[:2000]})
                    elif event.get('type') == 'done':
                        final = {k: v for k, v in event.items() if k != 'type'}
        except requests.RequestException as error:
            current_app.logger.warning('Mavae stream: MILLITOP at %s failed: %s', ctx['url'], error)
        if final is None:
            payload = {'ok': True, 'text': "Sorry, I'm thinking slowly right now. Could you ask me again in a moment?", 'actions': []}
        else:
            try:
                payload = _finish_reply(final, ctx['member'], ctx['url'], ctx['key'], ctx['who'])
            except Exception:
                current_app.logger.exception('Mavae stream: finishing the reply failed')
                payload = {'ok': True, 'text': str(final.get('text') or '')[:1500], 'actions': []}
        yield sse({'type': 'done', **remember(payload)})

    return Response(stream_with_context(generate()), mimetype='text/event-stream', headers=headers)


@main_bp.route('/api/mavae/drive/connect', methods=['POST'])
def api_mavae_drive_connect():
    """Connect Mavae to this person's Drive by signing in to Drive once. 'link' returns the Drive sign-in
    link to open; 'status' says whether it has been linked yet (the page polls it)."""
    member = (session.get('current_member') or '').strip()
    if not member:
        return jsonify({'ok': False, 'error': 'Sign in first.'}), 401
    data = request.get_json(silent=True) or {}
    url, key = _bridge()
    if not key:
        return jsonify({'ok': False, 'error': "Mavae isn't connected to MILLITOP yet."}), 503
    try:
        response = requests.post(f"{url}/api/hub/mavae/drive",
                                 json={'action': 'status' if data.get('action') == 'status' else 'link', **_who(_speaking(member, None))},
                                 headers={'x-hub-key': key, 'User-Agent': 'HomeHub-Mavae/1'}, timeout=15)
        reply = response.json()
    except (requests.RequestException, ValueError):
        return jsonify({'ok': False, 'error': "I can't reach Drive right now."}), 502
    if response.status_code != 200 or not isinstance(reply, dict):
        return jsonify({'ok': False, 'error': str(reply.get('error') if isinstance(reply, dict) else '') or "I couldn't start that just now."}), 502
    link = str(reply.get('link') or '')
    # MILLITOP's own words say why a link could not be made (not set up, whose Drive, ...); pass them on.
    message = str(reply.get('text') or '')[:300] if reply.get('linked') is not True else ''
    return jsonify({'ok': True, 'available': reply.get('available') is not False, 'linked': reply.get('linked') is True,
                    'link': link if re.match(r'^https://[^\s]{4,600}$', link) else None,
                    'message': message if message not in ('linked', 'waiting') else ''})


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
    body = request.get_json(silent=True) or {}
    text = str(body.get('text') or '').strip()[:600]
    mood = str(body.get('mood') or '').strip().lower()
    fast = body.get('fast') is True   # live conversation: answer instantly, skip the slow GPU voice
    if not text:
        return Response(status=204)
    url, key = _bridge()
    if not key:
        return Response(status=204)
    try:
        upstream = requests.post(
            f"{url}/api/hub/mavae/speech",
            json={'text': text, **({'mood': mood} if mood in _MOODS else {}), **({'fast': True} if fast else {})},
            headers={'x-hub-key': key, 'User-Agent': 'HomeHub-Mavae/1'},
            # Her expressive voice can take a while on a long sentence; the dashboard
            # falls back to her usual voice after 45 s, so wait a little longer than that.
            timeout=(10, 20 if fast else 60),
        )
    except requests.RequestException:
        return Response(status=204)
    ctype = upstream.headers.get('Content-Type', '')
    if upstream.status_code != 200 or not ctype.startswith('audio/'):
        return Response(status=204)
    return Response(upstream.content, mimetype=ctype.split(';')[0], headers={'Cache-Control': 'no-store'})
