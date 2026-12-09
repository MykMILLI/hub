"""Group voice/video calls. Used by Family Hub pages, the Mavae pages (static/js/family_call.js) and the
MILLITOP TV app (through the keyed bridge in blueprints/call_rooms.py), always on behalf of one signed-in person.

A call is a room: the caller creates it and joins; everyone invited gets an `invite` signal and a push ring.
Whoever answers joins and sends an `offer` to each person already in the room (newcomer offers, so two
people never offer each other at once); the rest is offer/answer/ice between pairs, carried as
FamilyCallSignal rows (session_id = room id). Heartbeats every few seconds keep a person "in"; the room
ends when the last person leaves, and anyone invited who never answered gets a missed call.
"""
from __future__ import annotations

import json
import secrets
from datetime import datetime, timedelta

from ..models import FamilyCallRoom, FamilyCallSignal, db

INVITE_TTL = 60          # seconds an invite keeps ringing
STALE_AFTER = 25         # seconds without a heartbeat → dropped from the room
MAX_PEOPLE = 6           # everyone connects to everyone: past ~6 phones and home upload struggle
PAIR_TYPES = {'offer', 'answer', 'ice', 'end'}


class CallError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _j(raw, default):
    try:
        v = json.loads(raw or '')
        return v if isinstance(v, type(default)) else default
    except (TypeError, ValueError):
        return default


def _room(room_id: str) -> FamilyCallRoom:
    row = FamilyCallRoom.query.filter_by(room_id=str(room_id or '')[:64]).first()
    if not row:
        raise CallError('That call is over.', 404)
    return row


def people(row: FamilyCallRoom) -> list[str]:
    return [row.created_by] + [n for n in _j(row.invited_json, []) if n != row.created_by]


def _joined(row: FamilyCallRoom, now: datetime | None = None) -> dict[str, str]:
    """Who is in the room right now (heartbeat within STALE_AFTER)."""
    now = now or datetime.utcnow()
    out = {}
    for name, seen in _j(row.joined_json, {}).items():
        try:
            if now - datetime.fromisoformat(seen) <= timedelta(seconds=STALE_AFTER):
                out[name] = seen
        except (TypeError, ValueError):
            continue
    return out


def _signal(room_id: str, sender: str, recipient: str, kind: str, payload: dict | None = None) -> None:
    db.session.add(FamilyCallSignal(session_id=room_id, sender=sender, recipient=recipient, signal_type=kind,
                                    payload_json=json.dumps(payload or {})))


def state(row: FamilyCallRoom, me: str) -> dict:
    joined = _joined(row)
    return {'room': row.room_id, 'kind': row.kind or 'video', 'from': row.created_by, 'people': people(row),
            'joined': [n for n in joined if n != me], 'declined': _j(row.declined_json, []),
            'ended': bool(row.ended_at), 'max': MAX_PEOPLE}


def _ring(names: list[str], row: FamilyCallRoom, by: str, ring_push) -> None:
    payload = {'room': row.room_id, 'from': by, 'kind': row.kind or 'video', 'people': people(row)}
    for n in names:
        _signal(row.room_id, by, n, 'invite', payload)
    db.session.commit()
    for n in names:
        others = [p for p in people(row) if p not in (n, by)]
        ring_push(n, by, row.room_id, row.kind or 'video', others)


def create(me: str, invite: list[str], kind: str, family: list[str], ring_push) -> dict:
    names = []
    for n in invite or []:
        n = str(n or '').strip()
        if n and n != me and n in family and n not in names:
            names.append(n)
    if not names:
        raise CallError('Pick someone to call.')
    if len(names) + 1 > MAX_PEOPLE:
        raise CallError(f'Calls can have up to {MAX_PEOPLE} people.')
    now = datetime.utcnow()
    row = FamilyCallRoom(room_id=f'room_{secrets.token_urlsafe(16)}', created_by=me, kind='voice' if kind == 'voice' else 'video',
                         invited_json=json.dumps(names), joined_json=json.dumps({me: now.isoformat()}),
                         answered_json=json.dumps([me]), declined_json='[]', created_at=now)
    db.session.add(row)
    db.session.commit()
    _ring(names, row, me, ring_push)
    return state(row, me)


def _member_of(row: FamilyCallRoom, me: str) -> None:
    if me not in people(row):
        raise CallError('That call is between other people.', 403)


def join(me: str, room_id: str) -> dict:
    row = _room(room_id)
    _member_of(row, me)
    if row.ended_at:
        raise CallError('That call is over.', 410)
    joined = _joined(row)
    if me not in joined and len(joined) >= MAX_PEOPLE:
        raise CallError(f'That call already has {MAX_PEOPLE} people.', 409)
    joined[me] = datetime.utcnow().isoformat()
    row.joined_json = json.dumps(joined)
    answered = _j(row.answered_json, [])
    if me not in answered:
        row.answered_json = json.dumps(answered + [me])
    row.declined_json = json.dumps([n for n in _j(row.declined_json, []) if n != me])
    db.session.commit()
    return state(row, me)


def heartbeat(me: str, room_id: str, on_end=None) -> dict:
    row = _room(room_id)
    _member_of(row, me)
    if row.ended_at:
        return state(row, me)
    joined = _joined(row)
    joined[me] = datetime.utcnow().isoformat()
    row.joined_json = json.dumps(joined)
    db.session.commit()
    return state(row, me)


def leave(me: str, room_id: str, on_end=None) -> dict:
    row = _room(room_id)
    _member_of(row, me)
    joined = _joined(row)
    joined.pop(me, None)
    row.joined_json = json.dumps(joined)
    for other in joined:
        _signal(row.room_id, me, other, 'end', {'left': True})
    if not joined and not row.ended_at:
        _end(row, me, on_end)
    db.session.commit()
    return state(row, me)


def _end(row: FamilyCallRoom, by: str, on_end) -> None:
    """Nobody's left: stop the ringing everywhere; whoever never answered (or declined) missed it."""
    row.ended_at = datetime.utcnow()
    answered, declined = set(_j(row.answered_json, [])), set(_j(row.declined_json, []))
    missed = [n for n in people(row) if n not in answered and n not in declined]
    for n in people(row):
        if n not in answered:
            _signal(row.room_id, by, n, 'room-end', {})
    db.session.commit()
    if on_end:
        on_end(row, missed)


def decline(me: str, room_id: str, reason: str = '', on_end=None) -> dict:
    row = _room(room_id)
    _member_of(row, me)
    declined = _j(row.declined_json, [])
    if me not in declined:
        row.declined_json = json.dumps(declined + [me])
    joined = _joined(row)
    for other in joined:
        if other != me:
            _signal(row.room_id, me, other, 'decline', {'reason': 'busy' if reason == 'busy' else ''})
    # Everyone asked said no: the caller is alone, so the call is over.
    answered = set(_j(row.answered_json, []))
    waiting = [n for n in _j(row.invited_json, []) if n not in answered and n not in _j(row.declined_json, [])]
    if not waiting and set(joined) <= {row.created_by} and not row.ended_at:
        _end(row, me, on_end)
    db.session.commit()
    return state(row, me)


def invite(me: str, room_id: str, names: list[str], family: list[str], ring_push) -> dict:
    row = _room(room_id)
    _member_of(row, me)
    if row.ended_at:
        raise CallError('That call is over.', 410)
    current = people(row)
    new = [n for n in dict.fromkeys(str(x or '').strip() for x in names or []) if n and n in family and n not in current]
    if not new:
        raise CallError('They\'re already in this call.')
    if len(current) + len(new) > MAX_PEOPLE:
        raise CallError(f'Calls can have up to {MAX_PEOPLE} people.')
    row.invited_json = json.dumps(_j(row.invited_json, []) + new)
    row.declined_json = json.dumps([n for n in _j(row.declined_json, []) if n not in new])
    db.session.commit()
    _ring(new, row, me, ring_push)
    return state(row, me)


def signal(me: str, room_id: str, to: str, kind: str, payload: dict) -> None:
    if kind not in PAIR_TYPES:
        raise CallError('Unknown signal.')
    row = _room(room_id)
    _member_of(row, me)
    if to not in people(row) or to == me:
        raise CallError('They aren\'t in this call.', 403)
    _signal(row.room_id, me, to, kind, payload if isinstance(payload, dict) else {})
    db.session.commit()


def pending_for(me: str, signals: list[FamilyCallSignal], now: datetime | None = None) -> list[FamilyCallSignal]:
    """Drop invites that stopped mattering: too old, the room is over, or you already answered / said no."""
    now = now or datetime.utcnow()
    rooms = {r.room_id: r for r in FamilyCallRoom.query.filter(
        FamilyCallRoom.room_id.in_({s.session_id for s in signals if s.signal_type == 'invite'})).all()} if signals else {}
    out = []
    for s in signals:
        if s.signal_type == 'invite':
            r = rooms.get(s.session_id)
            if (not r or r.ended_at or (now - (s.created_at or now)).total_seconds() > INVITE_TTL
                    or me in _joined(r) or me in _j(r.declined_json, [])):
                continue
        out.append(s)
    return out


def sweep(now: datetime | None = None, on_end=None) -> None:
    """Rooms everyone dropped out of without saying goodbye (closed tab, lost Wi-Fi) end after a short while."""
    now = now or datetime.utcnow()
    for row in FamilyCallRoom.query.filter(FamilyCallRoom.ended_at.is_(None),
                                           FamilyCallRoom.created_at < now - timedelta(seconds=INVITE_TTL + STALE_AFTER)).limit(50).all():
        if not _joined(row, now):
            _end(row, row.created_by, on_end)
