"""Group voice/video calls (services/call_rooms.py) for signed-in pages, plus the keyed bridge the
MILLITOP TV app uses to get a person's Home Hub notifications and to take part in calls.

Pages (always as the signed-in person):
    GET  /api/calls/family                       who you can call
    POST /api/calls/rooms {invite:[...], kind}   start a call (video | voice); everyone invited rings
    POST /api/calls/rooms/<room>/join|heartbeat|leave|decline|invite|signal
    GET  /api/calls/signals                      (communication.py) invites + offer/answer/ice/end/decline/room-end

MILLITOP TV (x-hub-key, person = TV profile name, answered before the sign-in gate):
    POST /api/bridge/calls {name, action, ...}   action: poll | family | ice | create | join | heartbeat | leave |
                                                 decline | invite | signal | note_read
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timedelta

from flask import current_app, jsonify, request

from . import main_bp
from ..models import AppNotification, FamilyCallSignal, db
from ..security import sanitize_text
from ..services import call_rooms as rooms
from .communication import _all_member_names, _call_member, _webrtc_ice_servers

BRIDGE_PATH = '/api/bridge/calls'


def _family() -> list[str]:
    cfg = current_app.config.get('HOMEHUB_CONFIG', {}) or {}
    skip = {'administrator', 'admin'} - {str(cfg.get('admin_name') or '').lower()}
    return [n for n in _all_member_names() if n.lower() not in skip]


def ring_push(callee: str, caller: str, room_id: str, kind: str, others: list[str]) -> None:
    """Ring `callee`'s phones, computers and Mavae screens (works with no Home Hub page open)."""
    from ..services.web_push import dispatch_call_push_async
    icon = '📞' if kind == 'voice' else '📹'
    also = f' (with {", ".join(others)})' if others else ''
    dispatch_call_push_async(callee, {'title': f'{icon} {caller} is calling{also}', 'body': 'Tap to answer.',
                                      'tag': f'call-{room_id}', 'url': '/messages', 'kind': 'call', 'sticky': True})


def on_end(row, missed: list[str]) -> None:
    from ..services.notification_service import publish_notification
    from ..services.web_push import dispatch_call_push_async
    icon = '📞' if row.kind == 'voice' else '📹'
    for name in missed:
        dispatch_call_push_async(name, {'title': f'{icon} Missed call from {row.created_by}', 'body': 'Call back from Messages.',
                                        'tag': f'call-{row.room_id}', 'url': '/messages', 'kind': 'call-missed'})
        try:
            publish_notification(event_type='video_call', title=f'{icon} Missed call from {row.created_by}', message='Call back from Messages.',
                                 target_members=[name], created_by=row.created_by, payload={'url': '/messages'})
        except Exception as err:  # noqa: BLE001 - the call itself is over either way
            current_app.logger.info('Missed-call notice: %s', err)
    db.session.commit()


def act(me: str, action: str, room_id: str, data: dict):
    """One call action for `me`; shared by the page routes and the TV bridge."""
    rooms.sweep(on_end=on_end)
    if action == 'create':
        names = data.get('invite') if isinstance(data.get('invite'), list) else [data.get('invite')]
        return rooms.create(me, [sanitize_text(str(n or '')) for n in names][:12], str(data.get('kind') or 'video'), _family(), ring_push)
    if action == 'join':
        return rooms.join(me, room_id)
    if action == 'heartbeat':
        return rooms.heartbeat(me, room_id)
    if action == 'leave':
        return rooms.leave(me, room_id, on_end=on_end)
    if action == 'decline':
        return rooms.decline(me, room_id, str(data.get('reason') or ''), on_end=on_end)
    if action == 'invite':
        names = data.get('invite') if isinstance(data.get('invite'), list) else [data.get('invite')]
        return rooms.invite(me, room_id, [sanitize_text(str(n or '')) for n in names][:12], _family(), ring_push)
    if action == 'signal':
        rooms.signal(me, room_id, sanitize_text(str(data.get('to') or '')), str(data.get('type') or '').lower(),
                     data.get('payload') if isinstance(data.get('payload'), dict) else {})
        return {'sent': True}
    raise rooms.CallError('Unknown call action.')


def _answer(fn):
    try:
        return jsonify({'ok': True, **fn()})
    except rooms.CallError as err:
        return jsonify({'ok': False, 'error': str(err)}), err.status


@main_bp.route('/api/calls/family', methods=['GET'])
def api_calls_family():
    me = _call_member()
    if not me:
        return jsonify({'ok': False, 'error': 'Please sign in'}), 401
    return jsonify({'ok': True, 'me': me, 'family': [n for n in _family() if n != me], 'max': rooms.MAX_PEOPLE})


@main_bp.route('/api/calls/rooms', methods=['POST'])
def api_calls_room_create():
    me = _call_member()
    if not me:
        return jsonify({'ok': False, 'error': 'Please sign in'}), 401
    return _answer(lambda: act(me, 'create', '', request.get_json(silent=True) or {}))


@main_bp.route('/api/calls/rooms/<room_id>/<action>', methods=['POST'])
def api_calls_room_action(room_id: str, action: str):
    me = _call_member()
    if not me:
        return jsonify({'ok': False, 'error': 'Please sign in'}), 401
    if action not in {'join', 'heartbeat', 'leave', 'decline', 'invite', 'signal'}:
        return jsonify({'ok': False, 'error': 'Unknown call action.'}), 404
    return _answer(lambda: act(me, action, room_id, request.get_json(silent=True) or {}))


def ringing_now(me: str) -> list[dict]:
    """Calls ringing for `me` right now: one entry per room, oldest first."""
    since = datetime.utcnow() - timedelta(seconds=rooms.INVITE_TTL)
    rows = (FamilyCallSignal.query.filter(FamilyCallSignal.recipient == me, FamilyCallSignal.signal_type == 'invite',
                                          FamilyCallSignal.session_id.like('room_%'), FamilyCallSignal.created_at >= since)
            .order_by(FamilyCallSignal.id.asc()).limit(20).all())
    out, seen = [], set()
    for r in rooms.pending_for(me, rows):
        if r.session_id in seen:
            continue
        seen.add(r.session_id)
        try:
            payload = json.loads(r.payload_json or '{}')
        except ValueError:
            payload = {}
        payload = payload if isinstance(payload, dict) else {}
        out.append({'room': r.session_id, 'from': r.sender, 'kind': 'voice' if payload.get('kind') == 'voice' else 'video',
                    'others': [n for n in payload.get('people') or [] if n not in (me, r.sender)][:6]})
    return out


@main_bp.route('/api/calls/ringing', methods=['GET'])
def api_calls_ringing():
    """Calls ringing for the signed-in person. The Mavae Android app asks in the background (with its
    Home Hub sign-in) so the phone rings even when the app is closed. `wait` (seconds, up to 25) holds
    the answer until something changes from `have` (the room the phone is ringing for, or nothing),
    so a sleeping phone only wakes when there's news."""
    me = _call_member()
    if not me:
        return jsonify({'ok': False, 'error': 'Please sign in'}), 401
    rooms.sweep(on_end=on_end)
    try:
        wait = max(0.0, min(25.0, float(request.args.get('wait') or 0)))
    except ValueError:
        wait = 0.0
    have = str(request.args.get('have') or '')
    end = time.monotonic() + wait
    while True:
        ringing = ringing_now(me)
        if (ringing[0]['room'] if ringing else '') != have or time.monotonic() >= end:
            return jsonify({'ok': True, 'me': me, 'ringing': ringing})
        db.session.rollback()                          # see rows other requests saved meanwhile
        time.sleep(1.5)


# ---------------------------------------------------------------- MILLITOP TV bridge
def signals_for(me: str, after_id: int) -> list[dict]:
    rows = (FamilyCallSignal.query.filter(FamilyCallSignal.recipient == me, FamilyCallSignal.id > after_id,
                                          FamilyCallSignal.session_id.like('room_%'))
            .order_by(FamilyCallSignal.id.asc()).limit(200).all())
    keep = {r.id for r in rooms.pending_for(me, rows)}
    out = []
    for r in rows:
        if r.id not in keep:
            continue
        try:
            payload = json.loads(r.payload_json or '{}')
        except ValueError:
            payload = {}
        out.append({'id': r.id, 'session_id': r.session_id, 'sender': r.sender, 'signal_type': r.signal_type,
                    'payload': payload if isinstance(payload, dict) else {}})
    return out


def notes_for(me: str, after_id: int | None) -> tuple[list[dict], int]:
    """New Home Hub notifications for `me` (theirs or everyone's). A first look (after_id None) only starts the count,
    so a TV that was off doesn't pop up yesterday's news."""
    q = AppNotification.query.filter((AppNotification.target_member == me) | (AppNotification.target_member.is_(None)))
    latest = q.order_by(AppNotification.id.desc()).first()
    top = latest.id if latest else 0
    if after_id is None:
        return [], top
    recent = datetime.utcnow() - timedelta(minutes=30)
    rows = q.filter(AppNotification.id > after_id, AppNotification.created_at >= recent, AppNotification.is_read.is_(False)) \
        .order_by(AppNotification.id.asc()).limit(20).all()
    def url(n):
        try:
            u = (json.loads(n.payload_json or '{}') or {}).get('url')
        except (ValueError, AttributeError):
            u = None
        return u if isinstance(u, str) and u.startswith('/') and not u.startswith('//') else ''
    return [{'id': n.id, 'title': n.title, 'message': n.message or '', 'event_type': n.event_type, 'url': url(n),
             'created_by': n.created_by or '', 'created_at': n.created_at.isoformat() if n.created_at else ''} for n in rows], top


def bridge_answer():
    from .sports_bridge import _member
    data = request.get_json(silent=True) or {}
    me = _member(data.get('name'))
    if not me:
        return jsonify({'ok': True, 'found': False})
    action = str(data.get('action') or 'poll')
    if action == 'poll':
        try:
            after_sig = max(0, int(data.get('after_signal') or 0))
            after_note = None if data.get('after_note') is None else max(0, int(data.get('after_note')))
        except (TypeError, ValueError):
            after_sig, after_note = 0, None
        rooms.sweep(on_end=on_end)
        notes, top = notes_for(me, after_note)
        return jsonify({'ok': True, 'found': True, 'member': me, 'signals': signals_for(me, after_sig),
                        'notes': notes, 'note_cursor': max([top] + [n['id'] for n in notes])})
    if action == 'family':
        return jsonify({'ok': True, 'found': True, 'member': me, 'family': [n for n in _family() if n != me], 'max': rooms.MAX_PEOPLE})
    if action == 'ice':
        return jsonify({'ok': True, 'found': True, 'ice_servers': _webrtc_ice_servers()})
    if action == 'note_read':
        row = AppNotification.query.get(int(data.get('id') or 0))
        if row and row.target_member == me:
            row.is_read, row.read_at = True, datetime.utcnow()
            db.session.commit()
        return jsonify({'ok': True, 'found': True})
    resp = _answer(lambda: act(me, action, str(data.get('room') or ''), data))
    return resp


def _bridge_first():
    if (request.path or '') != BRIDGE_PATH:
        return None
    from .drive_bridge import _keyed
    if request.method != 'POST':
        return jsonify({'ok': False, 'error': 'Use POST.'}), 405
    if not _keyed():
        return jsonify({'ok': False, 'error': 'Not allowed.'}), 401
    return bridge_answer()


@main_bp.record_once
def _register(state):
    funcs = state.app.before_request_funcs.setdefault(None, [])
    if _bridge_first not in funcs:
        funcs.insert(0, _bridge_first)
