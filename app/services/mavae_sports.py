"""Real scores and schedules for Mavae, so "do the Cavs play tonight?" or "did the Browns win?" is
answered from the same live ESPN scoreboards as the Fitness ticker, not guessed by the model.

facts_for(message, member) returns a few plain sentences (or nothing when the message isn't about a
team or a game). They go into what Mavae knows about today, ahead of everything else.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from flask import current_app

from . import sports

# The big leagues people ask her about by team name.
LEAGUES = ('nfl', 'nba', 'mlb', 'nhl', 'wnba', 'mls', 'nwsl')

# Short names people say (and how speech recognition hears some of them) -> words in the team's full name.
NICKNAMES = {
    'cavs': 'cavaliers', 'calves': 'cavaliers', 'cav': 'cavaliers', 'sixers': '76ers', 'mavs': 'mavericks',
    'wolves': 'timberwolves', 't-wolves': 'timberwolves', 'blazers': 'trail blazers', 'dubs': 'warriors',
    'niners': '49ers', 'pats': 'patriots', 'bucs': 'buccaneers', 'jags': 'jaguars', 'phins': 'dolphins',
    'guards': 'guardians', 'jackets': 'blue jackets', 'caps': 'capitals', 'habs': 'canadiens', 'pens': 'penguins',
    'nats': 'nationals', 'cards': 'cardinals', 'o\'s': 'orioles', 'birds': 'orioles', 'grizz': 'grizzlies',
    'clips': 'clippers', 'lakers': 'lakers', 'knicks': 'knicks',
}

GAME_TALK = re.compile(r"\b(?:play(?:s|ing|ed)?|game|games|score|scores|win|won|winning|lose|lost|losing|beat|"
                       r"schedule|tip[- ]?off|kick[- ]?off|first pitch|puck drop|on tv|what channel|vs\.?|versus|match)\b", re.I)


def _teams() -> list[tuple[str, dict]]:
    out = []
    for league in LEAGUES:
        try:
            out += [(league, t) for t in sports.teams(league)]
        except Exception:
            current_app.logger.debug('Mavae sports: teams for %s skipped', league, exc_info=True)
    return out


def _words(text: str) -> str:
    text = ' ' + re.sub(r"[^a-z0-9' -]+", ' ', text.lower()) + ' '
    for short, full in NICKNAMES.items():
        text = re.sub(rf"(?<=\s){re.escape(short)}(?=\s)", full, text)
    return text


def teams_in(message: str, teams: list[tuple[str, dict]] | None = None) -> list[tuple[str, dict]]:
    """Teams named in the message, by full name, city + nickname, or nickname alone."""
    said = _words(message)
    found = []
    for league, team in (teams if teams is not None else _teams()):
        name = (team.get('name') or '').lower()
        if not name:
            continue
        nickname = name.split(' ')[-1]
        two = ' '.join(name.split(' ')[-2:])
        hit = f' {name} ' in said or f' {two} ' in said or (len(nickname) > 3 and f' {nickname} ' in said)
        if hit and all(t['id'] != team['id'] or l != league for l, t in found):
            found.append((league, team))
    return found[:3]


def _when(start: str, zone) -> tuple[datetime | None, str]:
    try:
        at = datetime.fromisoformat(start.replace('Z', '+00:00')).astimezone(zone)
    except (ValueError, AttributeError):
        return None, ''
    today = datetime.now(zone).date()
    day = 'today' if at.date() == today else 'tomorrow' if at.date() == today + timedelta(days=1) else \
        'yesterday' if at.date() == today - timedelta(days=1) else at.strftime('%A, %B ') + str(at.day)
    clock = at.strftime('%I:%M %p').lstrip('0').replace(':00 ', ' ')
    return at, f'{day} at {clock}'


def _line(game: dict, zone) -> str:
    away, home = game['teams'][0], game['teams'][1]
    _, when = _when(game.get('start', ''), zone)
    tv = f" on {', '.join(game['tv'])}" if game.get('tv') else ''
    if game.get('state') == 'in':
        return f"LIVE now: {away['name']} {away['score']}, {home['name']} {home['score']} ({game.get('detail', '')})."
    if game.get('state') == 'post':
        winner = next((t for t in game['teams'] if t.get('winner')), None)
        result = f" {winner['name']} won." if winner else ''
        return f"Final ({when}): {away['name']} {away['score']}, {home['name']} {home['score']}.{result}"
    return f"{away['name']} at {home['name']}, {when}{tv}."


def _schedule_facts(league: str, team: dict, zone) -> list[str]:
    games = sports.team_schedule(league, team['id'])
    now = datetime.now(timezone.utc)
    past, ahead = [], []
    for g in games:
        at, _ = _when(g.get('start', ''), timezone.utc)
        if not at:
            continue
        (past if g.get('state') == 'post' or (g.get('state') != 'in' and at < now - timedelta(hours=5)) else ahead).append((at, g))
    label = f"{team['name']} ({sports.BY_KEY[league][2]})"
    facts = []
    live = [g for _, g in ahead if g.get('state') == 'in']
    if live:
        facts.append(f'{label}: ' + _line(live[0], zone))
    upcoming = sorted((x for x in ahead if x[1].get('state') != 'in'), key=lambda x: x[0])
    if upcoming:
        facts.append(f'{label} next game: ' + _line(upcoming[0][1], zone))
    elif not live:
        facts.append(f'{label}: no upcoming games on the schedule right now (could be the off-season).')
    if past:
        facts.append(f'{label} last game: ' + _line(max(past, key=lambda x: x[0])[1], zone))
    return facts


def facts_for(message: str, member: str, zone=None) -> list[str]:
    """Live sports facts for this message, or [] when it isn't about a team or a game."""
    message = str(message or '')
    if not message.strip():
        return []
    named = teams_in(message)
    if not named:
        if not GAME_TALK.search(message):
            return []
        try:                                    # "did we win?" / "is there a game tonight?": their followed teams
            from ..models import SportsFollow
            follows = SportsFollow.query.filter_by(member_name=member).limit(6).all()
        except Exception:
            follows = []
        named = [(f.league, {'id': f.team_id, 'name': f.name or f.abbr or 'their team'}) for f in follows if f.league in sports.BY_KEY][:3]
        if not named:
            return []
    if zone is None:
        from .mavae_home_facts import _zone
        zone = _zone()
    facts = []
    for league, team in named:
        try:
            facts += _schedule_facts(league, team, zone)
        except Exception:
            current_app.logger.debug('Mavae sports: schedule for %s skipped', team.get('name'), exc_info=True)
    if facts:
        facts.insert(0, 'Live sports from Home Hub\'s scoreboard (ESPN), current as of right now; answer from these, '
                        'with times in the family\'s time zone:')
    return facts
