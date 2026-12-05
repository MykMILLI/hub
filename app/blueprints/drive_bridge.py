"""Calendar bridge for MILLITOP Drive (through the MILLITOP dashboard).

Drive shows each person's Home Hub events next to their meetings and other calendars, and puts
scheduled video meetings on the calendar. The dashboard (which already shares the bridge key with
Home Hub) asks for one person at a time, by email; nothing here is open to the internet, and the
person's own visibility rules still decide what Drive may see.

These two paths are answered before Home Hub's sign-in gate runs (they carry the bridge key, not a
browser session), so a request without the right key is refused here.
"""
from __future__ import annotations

import hmac
import json
from datetime import date, timedelta

from flask import current_app, jsonify, request

from .. import models
from ..models import FamilyCalendarEvent, FamilyMember, db
from ..security import sanitize_text
from . import main_bp
from .family_calendar import _can_view_event, _expand_events, _normalize_time_text, _parse_date
from .mavae import _bridge

PATHS = {'/api/bridge/calendar/events', '/api/bridge/calendar/create'}


def _member_by_email(email: str):
    email = (email or '').strip().lower()
    if not email:
        return None
    return FamilyMember.query.filter(db.func.lower(FamilyMember.email) == email).first()


def _keyed() -> bool:
    key = _bridge()[1]
    given = request.headers.get('x-hub-key', '')
    return bool(key) and hmac.compare_digest(given.encode(), key.encode())


def _mine_to_see(event, member_name: str) -> bool:
    """Drive is a work calendar: private and restricted events belong to the people they name, even
    when the viewer is a Home Hub admin (who can see everything inside Home Hub itself)."""
    visibility = (getattr(event, 'visibility', None) or 'family').strip().lower()
    if visibility in {'private', 'restricted'}:
        try:
            invited = json.loads(event.invited_members_json or '[]')
        except Exception:
            invited = []
        return member_name == event.created_by or (isinstance(invited, list) and member_name in invited)
    return _can_view_event(event, member_name)


def events():
    data = request.get_json(silent=True) or {}
    member = _member_by_email(data.get('email'))
    if not member:
        return jsonify({'ok': True, 'found': False, 'events': []})
    try:
        start = _parse_date(data.get('start'))
        end = _parse_date(data.get('end'))
    except Exception:
        return jsonify({'ok': False, 'error': 'start and end (YYYY-MM-DD) are required'}), 400
    if end < start:
        start, end = end, start
    if end - start > timedelta(days=400):
        end = start + timedelta(days=400)
    rows = FamilyCalendarEvent.query.order_by(FamilyCalendarEvent.start_date.asc()).all()
    visible = [r for r in rows if _mine_to_see(r, member.name)]
    return jsonify({'ok': True, 'found': True, 'member': member.name, 'events': _expand_events(visible, start, end)})


def create():
    data = request.get_json(silent=True) or {}
    member = _member_by_email(data.get('email'))
    if not member:
        return jsonify({'ok': True, 'found': False})
    title = sanitize_text(data.get('title') or '').strip()[:160]
    if not title:
        return jsonify({'ok': False, 'error': 'Title is required'}), 400
    try:
        start_date = _parse_date(data.get('start_date'))
    except Exception:
        return jsonify({'ok': False, 'error': 'Valid start date is required'}), 400
    start_time = _normalize_time_text(data.get('start_time'))
    end_time = _normalize_time_text(data.get('end_time'))
    link = sanitize_text(data.get('link') or '').strip()[:300]
    notes = sanitize_text(data.get('notes') or '').strip()[:2000]
    description = '<p>' + notes + '</p>' if notes else ''
    if link:
        description += f'<p>Join: <a href="{link}" target="_blank" rel="noopener">{link}</a></p>'
    invited = []
    for raw in (data.get('invitees') or [])[:100]:
        other = _member_by_email(str(raw))
        if other and other.name != member.name and other.name not in invited:
            invited.append(other.name)
    row = FamilyCalendarEvent(
        event_type='event', title=title, description_html=description, color='#5e35b1',
        start_date=start_date, end_date=start_date, start_time=start_time, end_time=end_time,
        is_all_day=not start_time, visibility='restricted' if invited else 'private', is_recurring=False,
        recurrence_interval=1, created_by=member.name, invited_members_json=json.dumps(invited),
        for_members_json='[]')
    db.session.add(row)
    db.session.commit()
    return jsonify({'ok': True, 'found': True, 'id': row.id})


_VIEWS = {'/api/bridge/calendar/events': events, '/api/bridge/calendar/create': create}


def _answer_bridge_first():
    path = request.path or ''
    view = _VIEWS.get(path)
    if view is None:
        return None
    if request.method != 'POST':
        return jsonify({'ok': False, 'error': 'Use POST.'}), 405
    if not _keyed():
        return jsonify({'ok': False, 'error': 'Not allowed.'}), 401
    return view()


def init_app(app) -> None:
    funcs = app.before_request_funcs.setdefault(None, [])
    if _answer_bridge_first not in funcs:
        # In front of the sign-in gate, which would otherwise turn a keyed request away.
        funcs.insert(0, _answer_bridge_first)


# Registered when the blueprint module loads (see app/__init__.py).
@main_bp.record_once
def _register(state):
    init_app(state.app)
