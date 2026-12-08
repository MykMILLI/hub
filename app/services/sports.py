"""Live scores for the Fitness ticker, from ESPN's public scoreboards (no key needed).

Each person follows the teams they care about; women's leagues are listed first.
On game day a team shows up before tip-off with the start time and TV channel,
then live, then the final score (finals stay on the row for 18 hours).
"""
from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta, timezone

import requests

BASE = 'https://site.api.espn.com/apis/site/v2/sports'
TIMEOUT = 8
UA = {'User-Agent': 'HomeHub-Fitness/1', 'Accept': 'application/json'}

# key, ESPN path, label, emoji, women's?, college? (college scoreboards need a division filter)
LEAGUES = [
    ('wnba', 'basketball/wnba', 'WNBA', '🏀', True, False),
    ('nwsl', 'soccer/usa.nwsl', 'NWSL', '⚽', True, False),
    ('wcbb', 'basketball/womens-college-basketball', "NCAA Women's Basketball", '🏀', True, True),
    ('wcvb', 'volleyball/womens-college-volleyball', "NCAA Women's Volleyball", '🏐', True, True),
    ('softball', 'baseball/college-softball', 'NCAA Softball', '🥎', True, True),
    ('wsl', 'soccer/eng.w.1', "Women's Super League (England)", '⚽', True, False),
    ('uwcl', 'soccer/uefa.wchampions', "Women's Champions League", '⚽', True, False),
    ('wta', 'tennis/wta', 'WTA Tennis', '🎾', True, False),
    ('nfl', 'football/nfl', 'NFL', '🏈', False, False),
    ('nba', 'basketball/nba', 'NBA', '🏀', False, False),
    ('mlb', 'baseball/mlb', 'MLB', '⚾', False, False),
    ('nhl', 'hockey/nhl', 'NHL', '🏒', False, False),
    ('mls', 'soccer/usa.1', 'MLS', '⚽', False, False),
    ('atp', 'tennis/atp', 'ATP Tennis', '🎾', False, False),
    ('cfb', 'football/college-football', 'College Football', '🏈', False, True),
    ('mcbb', 'basketball/mens-college-basketball', "NCAA Men's Basketball", '🏀', False, True),
]
BY_KEY = {l[0]: l for l in LEAGUES}
TENNIS = {'wta', 'atp'}          # people follow players, not teams; matches come from each tournament
FINAL_HOURS = 18

_CACHE: dict = {}
_LOCK = threading.Lock()


def _get(url: str, params: dict | None, ttl: float, http=requests):
    key = url + '?' + '&'.join(f'{k}={v}' for k, v in sorted((params or {}).items()))
    with _LOCK:
        hit = _CACHE.get(key)
        if hit and hit[0] > time.time():
            return hit[1]
    try:
        r = http.get(url, params=params, headers=UA, timeout=TIMEOUT)
        data = r.json() if r.status_code == 200 else None
    except (requests.RequestException, ValueError):
        data = None
    with _LOCK:
        _CACHE[key] = (time.time() + (ttl if data is not None else 60), data)
        if len(_CACHE) > 400:
            _CACHE.pop(next(iter(_CACHE)))
    return data


def _logo(team: dict) -> str:
    if team.get('logo'):
        return str(team['logo'])
    logos = team.get('logos') or []
    return str(logos[0].get('href') or '') if logos else ''


def _href(v) -> str:
    """ESPN gives pictures either as {'href': url} or as the url itself (rankings' `flag`)."""
    if isinstance(v, dict):
        v = v.get('href')
    return str(v) if isinstance(v, str) and v.startswith('http') else ''


def players(league: str, http=requests) -> list[dict]:
    """Tennis: the ranked players (WTA / ATP singles rankings), best first."""
    data = _get(f'{BASE}/{BY_KEY[league][1]}/rankings', None, 12 * 3600, http) or {}
    out, seen = [], set()
    for ranking in (data.get('rankings') or [])[:1]:
        for r in ranking.get('ranks') or []:
            a = r.get('athlete') if isinstance(r, dict) else None
            if not isinstance(a, dict) or not a.get('id') or str(a['id']) in seen:
                continue
            seen.add(str(a['id']))
            pic = _href(a.get('headshot')) or _href(a.get('flag'))
            out.append({'id': str(a['id']), 'name': a.get('displayName') or '', 'abbr': a.get('shortname') or a.get('shortName') or a.get('lastName') or '',
                        'logo': pic, 'color': '', 'rank': r.get('current') or '', 'country': str(a.get('flagAltText') or '')})
    return out


def teams(league: str, http=requests) -> list[dict]:
    spec = BY_KEY.get(league)
    if not spec:
        return []
    if league in TENNIS:
        return players(league, http)
    data = _get(f'{BASE}/{spec[1]}/teams', {'limit': 1000}, 6 * 3600, http) or {}
    out = []
    for sport in data.get('sports') or []:
        for lg in sport.get('leagues') or []:
            for t in lg.get('teams') or []:
                team = t.get('team') or t
                if team.get('id'):
                    out.append({'id': str(team['id']), 'name': team.get('displayName') or team.get('name') or '',
                                'abbr': team.get('abbreviation') or '', 'logo': _logo(team), 'color': team.get('color') or ''})
    out.sort(key=lambda x: x['name'])
    return out


def _game(event: dict, league: str) -> dict | None:
    comp = (event.get('competitions') or [{}])[0]
    status = (event.get('status') or comp.get('status') or {}).get('type') or {}
    sides = []
    for c in comp.get('competitors') or []:
        team = c.get('team') or {}
        score = c.get('score')
        if isinstance(score, dict):
            score = score.get('displayValue') or score.get('value')
        sides.append({'id': str(team.get('id') or ''), 'abbr': team.get('abbreviation') or team.get('shortDisplayName') or '',
                      'name': team.get('shortDisplayName') or team.get('displayName') or '', 'logo': _logo(team),
                      'home': c.get('homeAway') == 'home', 'score': '' if score in (None, '') else str(score).split('.')[0],
                      'winner': bool(c.get('winner'))})
    if len(sides) != 2:
        return None
    sides.sort(key=lambda s: s['home'])                  # away first, home second
    tv = []
    for b in (comp.get('broadcasts') or event.get('broadcasts') or []):
        names = b.get('names') or ([b.get('media', {}).get('shortName')] if isinstance(b.get('media'), dict) else [])
        tv += [n for n in names if n and n not in tv]
    return {'id': str(event.get('id') or ''), 'league': league, 'label': BY_KEY[league][2], 'emoji': BY_KEY[league][3],
            'state': status.get('state') or 'pre', 'detail': status.get('shortDetail') or status.get('detail') or '',
            'start': event.get('date') or comp.get('date') or '', 'tv': tv[:3], 'teams': sides}


def _sets(c: dict) -> str:
    """Games per set, e.g. '6 3 7' (a tiebreak shows as 7⁵)."""
    out = []
    for ls in c.get('linescores') or []:
        try:
            games = str(int(float(ls.get('value'))))
        except (TypeError, ValueError):
            continue
        tb = ls.get('tiebreak')
        if tb not in (None, ''):
            try:
                games += str(int(float(tb))).translate(str.maketrans('0123456789', '⁰¹²³⁴⁵⁶⁷⁸⁹'))
            except (TypeError, ValueError):
                pass
        out.append(games)
    return ' '.join(out)


def _tennis(event: dict, league: str) -> list[dict]:
    """Singles matches of one tournament. A player's id is the competitor id (the same one the rankings use)."""
    out = []
    name = event.get('shortName') or event.get('name') or BY_KEY[league][2]
    for grouping in event.get('groupings') or []:
        if 'singles' not in str((grouping.get('grouping') or {}).get('slug') or ''):
            continue
        for comp in grouping.get('competitions') or []:
            status = (comp.get('status') or {}).get('type') or {}
            sides = []
            for c in sorted(comp.get('competitors') or [], key=lambda c: c.get('order') or 0):
                a = c.get('athlete') or {}
                if not c.get('id') or c.get('type', 'athlete') != 'athlete':
                    continue
                full = a.get('displayName') or a.get('fullName') or ''
                sides.append({'id': str(c['id']), 'abbr': a.get('shortName') or full.split(' ')[-1], 'name': full,
                              'logo': _href(a.get('flag')), 'home': c.get('homeAway') == 'home',
                              'score': _sets(c), 'winner': bool(c.get('winner'))})
            if len(sides) != 2:
                continue
            tv = []
            for b in comp.get('broadcasts') or []:
                tv += [n for n in (b.get('names') or []) if n and n not in tv]
            rnd = (comp.get('round') or {}).get('displayName') or ''
            out.append({'id': str(comp.get('id') or ''), 'league': league, 'label': f"{name[:24]}{' · ' + rnd if rnd else ''}",
                        'emoji': '🎾', 'state': status.get('state') or 'pre', 'detail': status.get('shortDetail') or status.get('detail') or '',
                        'start': comp.get('date') or comp.get('startDate') or event.get('date') or '', 'tv': tv[:3], 'teams': sides})
    return out


def scoreboard(league: str, day: datetime, http=requests) -> list[dict]:
    spec = BY_KEY.get(league)
    if not spec:
        return []
    if league in TENNIS:
        data = _get(f'{BASE}/{spec[1]}/scoreboard', {'dates': day.strftime('%Y%m%d')}, 45, http) or {}
        return [m for e in data.get('events') or [] for m in _tennis(e, league)]
    params = {'dates': day.strftime('%Y%m%d'), 'limit': 400}
    if spec[5]:
        params['groups'] = 50 if 'basketball' in spec[1] else 80 if 'football' in spec[1] else ''
        if not params['groups']:
            params.pop('groups')
    data = _get(f'{BASE}/{spec[1]}/scoreboard', params, 45, http) or {}
    return [g for g in (_game(e, league) for e in data.get('events') or []) if g]


def team_schedule(league: str, team_id: str, http=requests) -> list[dict]:
    """A team's season (for college teams a division scoreboard may leave out)."""
    spec = BY_KEY.get(league)
    if not spec or league in TENNIS:            # tennis players only show up in tournament scoreboards
        return []
    data = _get(f'{BASE}/{spec[1]}/teams/{team_id}/schedule', None, 1800, http) or {}
    return [g for g in (_game(e, league) for e in data.get('events') or []) if g]


def games_for(follows: list[dict], now: datetime | None = None, tz_offset_min: int = 0, http=requests) -> list[dict]:
    """Today's games (in the viewer's day) for the followed teams: upcoming, live, and recent finals."""
    now = now or datetime.now(timezone.utc)
    local = now - timedelta(minutes=tz_offset_min)
    day_start = (local.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(minutes=tz_offset_min))
    day_end = day_start + timedelta(days=1)
    by_league: dict[str, set] = {}
    for f in follows:
        by_league.setdefault(f['league'], set()).add(str(f['team_id']))
    found: dict[str, dict] = {}
    missing: list[tuple[str, str]] = []
    for league, ids in by_league.items():
        pool = scoreboard(league, local, http) + scoreboard(league, local - timedelta(days=1), http)
        seen_teams = set()
        for g in pool:
            if ids & {t['id'] for t in g['teams']}:
                found[g['id']] = g
                seen_teams |= {t['id'] for t in g['teams']}
        missing += [(league, tid) for tid in ids - seen_teams]   # e.g. an unranked college team
    if missing:                                   # no limit on follows, so look these up side by side
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=8) as pool:
            for games in pool.map(lambda lt: team_schedule(lt[0], lt[1], http), missing):
                for g in games:
                    found.setdefault(g['id'], g)
    out = []
    for g in found.values():
        try:
            start = datetime.fromisoformat(g['start'].replace('Z', '+00:00'))
        except ValueError:
            continue
        today = day_start <= start < day_end
        recent_final = g['state'] == 'post' and now - start < timedelta(hours=FINAL_HOURS + 4)
        if g['state'] == 'in' or today or recent_final:
            ids = by_league.get(g['league'], set())
            for t in g['teams']:
                t['mine'] = t['id'] in ids
            out.append(g)
    order = {'in': 0, 'pre': 1, 'post': 2}
    out.sort(key=lambda g: (order.get(g['state'], 3), g['start']))
    return out
