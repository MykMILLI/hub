"""The scores row under the Fitness ticker: each person follows their teams (women's leagues
listed first) and sees today's games: start time and channel before, live score during,
the final after."""
from __future__ import annotations

import re

from flask import jsonify, request

from . import main_bp
from .. import db
from ..models import SportsFollow
from ..security import sanitize_text
from ..services import sports as sp
from .fitness import _num, _viewer


def _me():
    viewer = _viewer()
    return viewer, (None if viewer else (jsonify({'ok': False, 'error': 'Please sign in'}), 401))


def _follows(member: str) -> list[dict]:
    return [{'league': f.league, 'team_id': f.team_id, 'name': f.name or '', 'abbr': f.abbr or '', 'logo': f.logo or '',
             'league_label': sp.BY_KEY[f.league][2] if f.league in sp.BY_KEY else f.league}
            for f in SportsFollow.query.filter_by(member_name=member).order_by(SportsFollow.id).all()]


@main_bp.route('/api/sports/leagues')
def api_sports_leagues():
    viewer, denied = _me()
    if denied:
        return denied
    return jsonify({'ok': True, 'leagues': [{'key': k, 'label': label, 'emoji': e, 'women': w, 'players': k in sp.TENNIS} for k, _p, label, e, w, _c in sp.LEAGUES],
                    'follows': _follows(viewer)})


@main_bp.route('/api/sports/teams')
def api_sports_teams():
    viewer, denied = _me()
    if denied:
        return denied
    league = str(request.args.get('league') or '')
    if league not in sp.BY_KEY:
        return jsonify({'ok': False, 'error': 'Pick a league.'}), 400
    mine = {f.team_id for f in SportsFollow.query.filter_by(member_name=viewer, league=league)}
    teams = sp.teams(league)
    q = sanitize_text(request.args.get('q') or '').strip().lower()[:60]
    if q:
        teams = [t for t in teams if q in t['name'].lower() or q == t['abbr'].lower()]
    if league in sp.TENNIS and not q:
        teams = teams[:100]                      # top 100; search finds the rest of the ranked players
    return jsonify({'ok': True, 'league': league, 'teams': [t | {'following': t['id'] in mine} for t in teams[:400]],
                    'error': '' if teams or q else f"Couldn't load that league's {'players' if league in sp.TENNIS else 'teams'} right now."})


@main_bp.route('/api/sports/follow', methods=['POST'])
def api_sports_follow():
    viewer, denied = _me()
    if denied:
        return denied
    data = request.get_json(silent=True) or {}
    league = str(data.get('league') or '')
    team_id = re.sub(r'[^A-Za-z0-9_-]', '', str(data.get('team_id') or ''))[:30]
    if league not in sp.BY_KEY or not team_id:
        return jsonify({'ok': False, 'error': 'Pick a team.'}), 400
    row = SportsFollow.query.filter_by(member_name=viewer, league=league, team_id=team_id).first()
    if data.get('follow', True):
        if not row:
            if SportsFollow.query.filter_by(member_name=viewer).count() >= 40:
                return jsonify({'ok': False, 'error': 'That’s 40 teams already. Unfollow one first.'}), 400
            logo = str(data.get('logo') or '')
            db.session.add(SportsFollow(member_name=viewer, league=league, team_id=team_id, name=sanitize_text(str(data.get('name') or ''))[:120],
                                        abbr=sanitize_text(str(data.get('abbr') or ''))[:12], logo=logo[:400] if logo.startswith('https://') else ''))
    elif row:
        db.session.delete(row)
    db.session.commit()
    return jsonify({'ok': True, 'follows': _follows(viewer)})


@main_bp.route('/api/sports/scores')
def api_sports_scores():
    viewer, denied = _me()
    if denied:
        return denied
    follows = _follows(viewer)
    tz = int(_num(request.args.get('tz'), -900, 900) or 0)     # the browser's getTimezoneOffset()
    games = sp.games_for(follows, tz_offset_min=tz) if follows else []
    return jsonify({'ok': True, 'follows': follows, 'games': games})
