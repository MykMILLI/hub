"""Home Hub's own exercise library.

It is filled once from the open wger.de exercise catalog (CC-BY-SA, credited in the
Fitness page) and then lives entirely in the Hub: searching never leaves the house,
and no wger server or account is needed. Until the library is loaded, a small
built-in list keeps exercise search working.
"""
from __future__ import annotations

import html
import logging
import os
import re
import threading
import time
from datetime import datetime

import requests

LOGGER = logging.getLogger(__name__)
CATALOG = 'https://wger.de/api/v2/exerciseinfo/'
ENGLISH = 2                      # wger's language id for English
TIMEOUT = 20
IMAGE_TYPES = {'image/jpeg': '.jpg', 'image/png': '.png', 'image/webp': '.webp', 'image/gif': '.gif', 'image/svg+xml': None}
MAX_IMAGE = 3 * 1024 * 1024
CREDIT = 'Exercise library from wger.de, shared under CC-BY-SA 4.0 by the wger community.'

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

# Progress of the one-time load (one Hub process, so memory is enough).
STATUS: dict = {'running': False, 'done': 0, 'total': 0, 'images': 0, 'error': '', 'finished_at': None}
_LOCK = threading.Lock()


# ---------------------------------------------------------------- parsing the catalog
def _plain(text: str, limit: int = 2000) -> str:
    text = re.sub(r'<\s*(br|/p|/li)\s*/?>', '\n', text or '', flags=re.I)
    text = html.unescape(re.sub(r'<[^>]+>', '', text))
    text = re.sub(r'[ \t]+', ' ', text)
    return re.sub(r'\n\s*\n+', '\n', text).strip()[:limit]


def _muscle(m: dict) -> str:
    return str(m.get('name_en') or m.get('name') or '').strip()


def parse_item(item: dict) -> dict | None:
    """One catalog entry -> our fields, or None when it has no English name."""
    translations = item.get('translations') or item.get('exercises') or []
    english = next((t for t in translations if t.get('language') == ENGLISH and str(t.get('name') or '').strip()), None)
    if not english:
        return None
    images = item.get('images') or []
    main = next((i for i in images if i.get('is_main')), images[0] if images else None)
    lic = item.get('license') or english.get('license') or {}
    return {
        'uuid': str(item.get('uuid') or item.get('id')),
        'name': str(english['name']).strip()[:150],
        'aliases': ', '.join(str(a.get('alias') or '').strip() for a in english.get('aliases') or [] if a.get('alias'))[:400],
        'category': str((item.get('category') or {}).get('name') or '')[:60],
        'muscles': ', '.join(filter(None, (_muscle(m) for m in item.get('muscles') or [])))[:200],
        'muscles_secondary': ', '.join(filter(None, (_muscle(m) for m in item.get('muscles_secondary') or [])))[:200],
        'equipment': ', '.join(str(e.get('name') or '') for e in item.get('equipment') or [] if e.get('name'))[:200],
        'description': _plain(english.get('description') or ''),
        'image_url': str((main or {}).get('image') or '')[:400],
        'video_url': next((str(v.get('video')) for v in sorted(item.get('videos') or [], key=lambda v: not v.get('is_main'))
                           if str(v.get('video') or '').startswith('https://')), '')[:400],
        'license': str((lic.get('short_name') if isinstance(lic, dict) else '') or 'CC-BY-SA 4.0')[:60],
        'author': str(english.get('license_author') or item.get('license_author') or '')[:200],
    }


# ---------------------------------------------------------------- loading it
def image_dir(app) -> str:
    base = app.config.get('UPLOAD_FOLDER') or os.path.join(app.root_path, '..', 'uploads')
    path = os.path.join(base, 'exercises')
    os.makedirs(path, exist_ok=True)
    return path


def _save_image(app, row, url: str, http) -> bool:
    if not url.startswith('https://'):
        return False
    try:
        r = http.get(url, timeout=TIMEOUT, stream=True)
        kind = (r.headers.get('Content-Type') or '').split(';')[0].strip().lower()
        ext = IMAGE_TYPES.get(kind)
        if r.status_code != 200 or not ext:
            return False
        data = r.raw.read(MAX_IMAGE + 1, decode_content=True)
        if len(data) > MAX_IMAGE:
            return False
    except (requests.RequestException, OSError, ValueError):
        return False
    name = f'{re.sub(r"[^a-zA-Z0-9-]", "", row.uuid)[:40] or row.id}{ext}'
    with open(os.path.join(image_dir(app), name), 'wb') as f:
        f.write(data)
    row.image_file = name
    return True


def load_catalog(app, http=requests, images: bool = True) -> dict:
    """Fetches the whole catalog and stores it. Safe to run again (updates in place)."""
    from .. import db
    from ..models import FitnessExercise

    with _LOCK:
        if STATUS['running']:
            return dict(STATUS)
        STATUS.update(running=True, done=0, total=0, images=0, error='', finished_at=None)
    try:
        url, params = CATALOG, {'limit': 100, 'offset': 0, 'language': ENGLISH}
        with app.app_context():
            known = {e.uuid: e for e in FitnessExercise.query.all()}
            pending_images = []
            while url:
                r = http.get(url, params=params, timeout=TIMEOUT, headers={'Accept': 'application/json', 'User-Agent': 'HomeHub-Fitness/1'})
                if r.status_code != 200:
                    raise RuntimeError(f'wger.de answered {r.status_code}')
                page = r.json()
                STATUS['total'] = int(page.get('count') or 0)
                for item in page.get('results') or []:
                    data = parse_item(item)
                    if not data:
                        continue
                    row = known.get(data['uuid'])
                    if row is None:
                        row = FitnessExercise(uuid=data['uuid'], name=data['name'])
                        db.session.add(row)
                        known[data['uuid']] = row
                    for k, v in data.items():
                        setattr(row, k, v)
                    row.updated_at = datetime.utcnow()
                    if images and data['image_url'] and not row.image_file:
                        pending_images.append(row)
                    STATUS['done'] += 1
                db.session.commit()
                url, params = page.get('next'), None
            for row in pending_images:
                if _save_image(app, row, row.image_url, http):
                    STATUS['images'] += 1
                    if STATUS['images'] % 25 == 0:
                        db.session.commit()
            db.session.commit()
    except Exception as err:   # network, JSON, database: report it, keep what was saved
        LOGGER.warning('Loading the exercise library failed: %s', err)
        STATUS['error'] = "Couldn't finish loading the exercise library from wger.de. It will try again next time."
    finally:
        STATUS.update(running=False, finished_at=time.time())
    return dict(STATUS)


def start_loading(app) -> bool:
    """Loads the catalog in the background. Returns False if it is already running."""
    if STATUS['running']:
        return False
    if app.config.get('TESTING'):
        return False
    threading.Thread(target=load_catalog, args=(app,), daemon=True).start()
    return True


# ---------------------------------------------------------------- using it
def as_json(row) -> dict:
    return {'id': row.id, 'name': row.name, 'category': row.category or '', 'muscles': row.muscles or '',
            'equipment': row.equipment or '', 'image': f'/fitness/exercise-image/{row.id}' if row.image_file else '',
            'video': row.video_url or ''}


def search(term: str, limit: int = 12) -> list[dict]:
    from ..models import FitnessExercise

    term = (term or '').strip()[:60]
    if len(term) < 2:
        return []
    words = [w for w in re.split(r'\s+', term.lower()) if w]
    found: list[dict] = []
    q = FitnessExercise.query
    for w in words:
        like = f'%{w}%'
        q = q.filter(FitnessExercise.name.ilike(like) | FitnessExercise.aliases.ilike(like) | FitnessExercise.category.ilike(like)
                     | FitnessExercise.muscles.ilike(like) | FitnessExercise.equipment.ilike(like))
    rows = q.limit(200).all()
    low = term.lower()
    rows.sort(key=lambda e: (not e.name.lower().startswith(low), low not in e.name.lower(), len(e.name)))
    found = [as_json(e) for e in rows[:limit]]
    if len(found) < limit:
        have = {f['name'].lower() for f in found}
        for name, cat, muscles in BUILT_IN:
            hay = f'{name} {cat} {muscles}'.lower()
            if all(w in hay for w in words) and name.lower() not in have:
                found.append({'id': None, 'name': name, 'category': cat, 'muscles': muscles, 'equipment': '', 'image': ''})
    return found[:limit]
