"""Game Day scores for MILLITOP TV (home-screen ticker and the Live TV sports schedule).

The MILLITOP dashboard asks for one family member at a time, by the TV profile's name, with
the bridge key Home Hub already shares with it; the same teams that person follows in Fitness
come back, with today's games (start time and channel, live score, final). Picking teams from
the TV changes the same list.

    POST /api/bridge/sports  {name, action: 'scores'|'leagues'|'teams'|'follow', tz?, league?, q?, team_id?, follow?, ...}

Answered before Home Hub's sign-in gate (it carries the bridge key, not a browser session).
"""
from __future__ import annotations

import re

from flask import jsonify, request

from ..models import FamilyMember, SportsFollow, db
from ..security import sanitize_text
from ..services import sports as sp
from . import main_bp
from .drive_bridge import _keyed

PATH = '/api/bridge/sports'


def _member(name: str) -> str | None:
    """The family member a TV profile belongs to: same name, or the same first name."""
    name = re.sub(r'\s+', ' ', str(name or '')).strip()
    if not name:
        return None
    rows = FamilyMember.query.all()
    exact = next((m for m in rows if m.name.lower() == name.lower()), None)
    if exact:
        return exact.name
    first = name.split(' ')[0].lower()
    hits = [m for m in rows if m.name.split(' ')[0].lower() == first]
    return hits[0].name if len(hits) == 1 else None


def _follows(member: str) -> list[dict]:
    return [{'league': f.league, 'team_id': f.team_id, 'name': f.name or '', 'abbr': f.abbr or '', 'logo': f.logo or '',
             'league_label': sp.BY_KEY[f.league][2] if f.league in sp.BY_KEY else f.league}
            for f in SportsFollow.query.filter_by(member_name=member).order_by(SportsFollow.id).all()]


def answer():
    data = request.get_json(silent=True) or {}
    member = _member(data.get('name'))
    if not member:
        return jsonify({'ok': True, 'found': False, 'follows': [], 'games': []})
    action = str(data.get('action') or 'scores')
    if action == 'leagues':
        return jsonify({'ok': True, 'found': True, 'member': member, 'follows': _follows(member),
                        'leagues': [{'key': k, 'label': label, 'emoji': e, 'women': w, 'players': k in sp.TENNIS} for k, _p, label, e, w, _c in sp.LEAGUES]})
    if action == 'teams':
        league = str(data.get('league') or '')
        if league not in sp.BY_KEY:
            return jsonify({'ok': False, 'error': 'Pick a league.'}), 400
        mine = {f.team_id for f in SportsFollow.query.filter_by(member_name=member, league=league)}
        q = sanitize_text(str(data.get('q') or '')).strip().lower()[:60]
        teams = [t for t in sp.teams(league) if not q or q in t['name'].lower() or q == t['abbr'].lower()]
        return jsonify({'ok': True, 'found': True, 'teams': [t | {'following': t['id'] in mine} for t in teams[:400]]})
    if action == 'follow':
        league = str(data.get('league') or '')
        team_id = re.sub(r'[^A-Za-z0-9_-]', '', str(data.get('team_id') or ''))[:30]
        if league not in sp.BY_KEY or not team_id:
            return jsonify({'ok': False, 'error': 'Pick a team.'}), 400
        row = SportsFollow.query.filter_by(member_name=member, league=league, team_id=team_id).first()
        if data.get('follow', True):
            if not row and SportsFollow.query.filter_by(member_name=member).count() < 40:
                logo = str(data.get('logo') or '')
                db.session.add(SportsFollow(member_name=member, league=league, team_id=team_id, name=sanitize_text(str(data.get('team_name') or ''))[:120],
                                            abbr=sanitize_text(str(data.get('abbr') or ''))[:12], logo=logo[:400] if logo.startswith('https://') else ''))
        elif row:
            db.session.delete(row)
        db.session.commit()
        return jsonify({'ok': True, 'found': True, 'follows': _follows(member)})
    follows = _follows(member)
    try:
        tz = max(-900, min(900, int(data.get('tz') or 0)))
    except (TypeError, ValueError):
        tz = 0
    return jsonify({'ok': True, 'found': True, 'member': member, 'follows': follows,
                    'games': sp.games_for(follows, tz_offset_min=tz) if follows else []})


def _answer_bridge_first():
    if (request.path or '') != PATH:
        return None
    if request.method != 'POST':
        return jsonify({'ok': False, 'error': 'Use POST.'}), 405
    if not _keyed():
        return jsonify({'ok': False, 'error': 'Not allowed.'}), 401
    return answer()


@main_bp.record_once
def _register(state):
    funcs = state.app.before_request_funcs.setdefault(None, [])
    if _answer_bridge_first not in funcs:
        funcs.insert(0, _answer_bridge_first)
