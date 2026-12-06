"""Talks to the family's self-hosted wger (each person uses their own API key).

wger's API changed between versions (workouts became routines in 2.4+), so writes
are best-effort: a workout is always saved in the Hub first, and copying it to
wger never blocks that. Reads (exercise search, weight history) fall back quietly.
"""
from __future__ import annotations

import logging
import re
import time
from datetime import date, datetime

import requests

LOGGER = logging.getLogger(__name__)
TIMEOUT = 8
_SEARCH_CACHE: dict[str, tuple[float, list]] = {}

# A small built-in library so search works even when wger is down.
BUILT_IN = [
    ('Squat', 'Legs', 'Quads, glutes'), ('Goblet squat', 'Legs', 'Quads, glutes, core'), ('Split squat', 'Legs', 'Quads, glutes'),
    ('Lunge', 'Legs', 'Quads, glutes'), ('Romanian deadlift', 'Legs', 'Hamstrings, glutes'), ('Deadlift', 'Back', 'Hamstrings, glutes, back'),
    ('Hip thrust', 'Legs', 'Glutes'), ('Step-up', 'Legs', 'Quads, glutes'), ('Calf raise', 'Calves', 'Calves'),
    ('Bench press', 'Chest', 'Chest, triceps'), ('Dumbbell bench press', 'Chest', 'Chest, triceps'), ('Push-up', 'Chest', 'Chest, triceps, core'),
    ('Incline dumbbell press', 'Chest', 'Upper chest, shoulders'), ('Overhead press', 'Shoulders', 'Shoulders, triceps'),
    ('Push press', 'Shoulders', 'Shoulders, legs'), ('Lateral raise', 'Shoulders', 'Side delts'), ('Pull-up', 'Back', 'Lats, biceps'),
    ('Lat pulldown', 'Back', 'Lats, biceps'), ('Seated cable row', 'Back', 'Mid back, biceps'), ('Dumbbell row', 'Back', 'Lats, mid back'),
    ('Face pull', 'Shoulders', 'Rear delts, upper back'), ('Biceps curl', 'Arms', 'Biceps'), ('Triceps pushdown', 'Arms', 'Triceps'),
    ('Plank', 'Abs', 'Core'), ('Side plank', 'Abs', 'Obliques'), ('Dead bug', 'Abs', 'Core'), ('Bird dog', 'Abs', 'Core, low back'),
    ('Kettlebell swing', 'Legs', 'Glutes, hamstrings'), ('Box jump', 'Legs', 'Power'), ('Burpee', 'Cardio', 'Full body'),
    ('Mountain climber', 'Cardio', 'Core, shoulders'), ('Jump rope', 'Cardio', 'Calves, conditioning'), ('Farmer carry', 'Full body', 'Grip, core'),
    ('Ladder drill', 'Agility', 'Footwork'), ('Cone shuttle run', 'Agility', 'Speed, change of direction'), ('Sprint', 'Cardio', 'Speed'),
    ('Bike intervals', 'Cardio', 'Conditioning'), ('Rowing machine', 'Cardio', 'Full body'), ('Glute bridge', 'Legs', 'Glutes'),
    ('Ball wall squat', 'Legs', 'Quads, stability'), ('Single-leg balance reach', 'Legs', 'Balance, glutes'), ('Foam rolling', 'Mobility', 'Recovery'),
]


def _base(url: str) -> str:
    url = (url or '').strip().rstrip('/')
    if not re.match(r'^https?://[^\s/]+', url):
        raise ValueError('The wger address must start with http:// or https://')
    return url


def _headers(key: str) -> dict:
    return {'Authorization': f'Token {key}', 'Accept': 'application/json', 'User-Agent': 'HomeHub-Fitness/1'}


def check(url: str, key: str) -> dict:
    """Is this address + key right? Returns {'ok', 'username'|'error'}."""
    try:
        r = requests.get(f'{_base(url)}/api/v2/userprofile/', headers=_headers(key), timeout=TIMEOUT)
    except ValueError as err:
        return {'ok': False, 'error': str(err)}
    except requests.RequestException:
        return {'ok': False, 'error': "I couldn't reach wger at that address. Is the server running?"}
    if r.status_code in (401, 403):
        return {'ok': False, 'error': 'wger said that API key is wrong. Copy it again from wger → Settings → API key.'}
    if r.status_code >= 400:
        return {'ok': False, 'error': f'wger answered with an error ({r.status_code}).'}
    try:
        data = r.json()
        row = (data.get('results') or [data])[0]
        name = (row.get('user') or {}).get('username') if isinstance(row.get('user'), dict) else row.get('username')
    except (ValueError, AttributeError, IndexError):
        name = None
    return {'ok': True, 'username': name or ''}


def register_user(url: str, admin_key: str, username: str, email: str, password: str) -> dict:
    """Creates a wger account with the family admin's key (that wger user needs
    "can add users via the API": `python3 manage.py add-user-rest <admin>` in the wger
    container). Returns {'ok', 'token'} or {'ok': False, 'error', 'taken'}."""
    try:
        r = requests.post(f'{_base(url)}/api/v2/register/', json={'username': username, 'email': email, 'password': password},
                          headers=_headers(admin_key), timeout=TIMEOUT)
    except ValueError as err:
        return {'ok': False, 'error': str(err)}
    except requests.RequestException:
        return {'ok': False, 'error': "Couldn't reach wger."}
    try:
        data = r.json()
    except ValueError:
        data = {}
    if r.status_code in (200, 201):
        token = data.get('token') if isinstance(data, dict) else None
        if not token:   # some versions don't hand back the key: sign in once to get it
            token = login_token(url, username, password)
        return {'ok': bool(token), 'token': token, 'error': '' if token else 'wger made the account but gave no key.'}
    if r.status_code == 403:
        return {'ok': False, 'error': 'wger won\'t let this key add people. Run tools\\setup-wger-family.ps1 (it turns on "can add users via the API").'}
    text = str(data).lower()
    taken = 'username' in text and ('exist' in text or 'taken' in text or 'unique' in text)
    return {'ok': False, 'taken': taken, 'error': 'That wger username is taken.' if taken else f'wger said no ({r.status_code}): {str(data)[:160]}'}


def login_token(url: str, username: str, password: str) -> str | None:
    try:
        r = requests.post(f'{_base(url)}/api/v2/login/', json={'username': username, 'password': password}, timeout=TIMEOUT)
        return (r.json() or {}).get('token') if r.ok else None
    except (requests.RequestException, ValueError, AttributeError):
        return None


def search_exercises(term: str, url: str | None = None, key: str | None = None, limit: int = 12) -> list[dict]:
    term = (term or '').strip()[:60]
    if len(term) < 2:
        return []
    found: list[dict] = []
    if url:
        cache_key = f'{url}|{term.lower()}'
        hit = _SEARCH_CACHE.get(cache_key)
        if hit and hit[0] > time.time():
            return hit[1]
        try:
            r = requests.get(f'{_base(url)}/api/v2/exercise/search/', params={'term': term, 'language': 'en'},
                             headers=_headers(key) if key else {'Accept': 'application/json'}, timeout=TIMEOUT)
            if r.ok:
                for s in (r.json().get('suggestions') or [])[:limit]:
                    data = s.get('data') or {}
                    found.append({'id': data.get('base_id') or data.get('id'), 'name': data.get('name') or s.get('value'),
                                  'category': data.get('category') or '', 'muscles': '', 'image': data.get('image') or ''})
        except (requests.RequestException, ValueError, AttributeError):
            LOGGER.info('wger exercise search failed; using the built-in list')
        if found:
            _SEARCH_CACHE[cache_key] = (time.time() + 3600, found)
            return found
    words = term.lower().split()
    for name, cat, muscles in BUILT_IN:
        hay = f'{name} {cat} {muscles}'.lower()
        if all(w in hay for w in words):
            found.append({'id': None, 'name': name, 'category': cat, 'muscles': muscles})
    return found[:limit]


def _post(url: str, key: str, path: str, body: dict) -> dict | None:
    try:
        r = requests.post(f'{_base(url)}{path}', json=body, headers=_headers(key), timeout=TIMEOUT)
    except (requests.RequestException, ValueError):
        return None
    if r.status_code >= 400:
        LOGGER.info('wger %s refused: %s %s', path, r.status_code, r.text[:200])
        return None
    try:
        return r.json()
    except ValueError:
        return {}


def push_workout(url: str, key: str, *, started: datetime, minutes: int, notes: str, rpe: int | None, sets: list[dict]) -> int | None:
    """Copies a logged workout to wger as a session with its sets. Returns the session id (or None)."""
    end = started.timestamp() + minutes * 60
    impression = '1' if (rpe or 7) >= 9 else '3' if (rpe or 7) <= 4 else '2'   # wger: 1 bad, 2 neutral, 3 good
    session = _post(url, key, '/api/v2/workoutsession/', {
        'date': started.date().isoformat(), 'notes': (notes or '')[:400], 'impression': impression,
        'time_start': started.strftime('%H:%M'), 'time_end': datetime.fromtimestamp(end).strftime('%H:%M'),
    })
    session_id = (session or {}).get('id')
    for s in sets:
        if not s.get('wger_id') or not s.get('reps'):
            continue
        body = {'exercise': s['wger_id'], 'repetitions': s['reps'], 'weight': round(s.get('weight_kg') or 0, 2),
                'date': started.isoformat()}
        if session_id:
            body['session'] = session_id
        if _post(url, key, '/api/v2/workoutlog/', body) is None:
            # older wger (before 2.4) named the field differently
            body['exercise_base'] = body.pop('exercise')
            body['date'] = started.date().isoformat()
            _post(url, key, '/api/v2/workoutlog/', body)
    return session_id


def push_weight(url: str, key: str, day: date, kg: float) -> bool:
    return _post(url, key, '/api/v2/weightentry/', {'date': day.isoformat(), 'weight': round(kg, 2)}) is not None


def pull_weights(url: str, key: str, limit: int = 120) -> list[tuple[date, float]]:
    try:
        r = requests.get(f'{_base(url)}/api/v2/weightentry/', params={'ordering': '-date', 'limit': limit},
                         headers=_headers(key), timeout=TIMEOUT)
        rows = (r.json().get('results') or []) if r.ok else []
    except (requests.RequestException, ValueError, AttributeError):
        return []
    out = []
    for row in rows:
        try:
            out.append((date.fromisoformat(str(row['date'])[:10]), float(row['weight'])))
        except (KeyError, TypeError, ValueError):
            continue
    return out
