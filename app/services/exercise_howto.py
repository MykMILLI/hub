"""In-app exercise how-tos, so nobody is sent off to YouTube (and it works with a TV remote).

Steps and start/finish photos come from free-exercise-db (public domain, 880 exercises,
app/data/free_exercise_db.json). The photos are fetched from its GitHub repository the first
time they're needed and cached on disk, then served by Home Hub at /fitness/howto-image/<id>/<n>.
"""
from __future__ import annotations

import json
import os
import re
import threading
from functools import lru_cache

import requests

DATA = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'data', 'free_exercise_db.json')
IMAGE_BASE = 'https://raw.githubusercontent.com/yuhonas/free-exercise-db/main/exercises/'
# Words that make it a different exercise: if the name has one, the match must have it too.
VARIANT = {'wall', 'incline', 'decline', 'knee', 'single', 'one', 'side', 'reverse', 'sumo', 'jump', 'split', 'front', 'overhead',
           'seated', 'lying', 'close', 'wide', 'diamond', 'pike', 'box', 'goblet', 'romanian', 'bulgarian', 'hanging', 'kettlebell', 'band', 'face', 'apart'}
STOP = {'the', 'a', 'an', 'with', 'on', 'of', 'and', 'to', 'for', 'your', 'hands', 'feet', 'bench', 'under', 'table', 'chair', 'exercise'}
_LOCK = threading.Lock()


def _norm(text: str) -> str:
    t = (text or '').lower().replace('pushup', 'push-up').replace('push up', 'push-up').replace('pullup', 'pull-up').replace('pull up', 'pull-up')
    t = re.sub(r'\([^)]*\)', ' ', t)
    t = re.sub(r'[^a-z0-9 -]', ' ', t)
    return re.sub(r'\s+', ' ', t).strip()


def _tokens(text: str) -> set[str]:
    out = set()
    for w in re.split(r'[\s-]+', _norm(text)):
        if not w or w in STOP:
            continue
        w = {'single': 'one', 'biceps': 'bicep', 'triceps': 'tricep'}.get(w, w)
        out.add(w[:-1] if len(w) >= 3 and w.endswith('s') and not w.endswith('ss') else w)
    return out


@lru_cache(maxsize=1)
def _db() -> tuple[list[dict], dict[str, dict]]:
    try:
        with open(DATA, encoding='utf-8') as fh:
            rows = json.load(fh)
    except (OSError, ValueError):
        return [], {}
    for r in rows:
        r['_tokens'] = _tokens(r['name'])
    return rows, {r['id']: r for r in rows}


def find(name: str) -> dict | None:
    """The closest exercise by name: exact first, then the best word overlap (at least half)."""
    rows, _ = _db()
    n = _norm(name)
    want = _tokens(name)
    if not want:
        return None
    best, score = None, 0.0
    for r in rows:
        if _norm(r['name']) == n:
            return r
        common = len(want & r['_tokens'])
        if not common or (want & VARIANT) - r['_tokens']:
            continue
        if common / len(r['_tokens']) < 0.6:               # most of the match's name must be what was asked for
            continue
        s = common / len(want | r['_tokens']) + (0.2 if want <= r['_tokens'] else 0)
        if s > score:
            best, score = r, s
    return best if score >= 0.5 else None


def by_id(ex_id: str) -> dict | None:
    return _db()[1].get(ex_id)


def howto(name: str) -> dict | None:
    r = find(name)
    if not r:
        return None
    return {'id': r['id'], 'name': r['name'], 'steps': list(r['steps'])[:10], 'level': r.get('level') or '',
            'equipment': r.get('equipment') or '', 'muscles': r.get('muscles') or [],
            'frames': [f"/fitness/howto-image/{r['id']}/{i}" for i in range(min(2, len(r.get('images') or [])))],
            'credit': 'Steps and photos: free-exercise-db (public domain)'}


def image_path(cache_dir: str, ex_id: str, n: int, http=requests) -> str | None:
    """The cached photo for exercise `ex_id`, downloading it once."""
    r = by_id(ex_id)
    if not r or not (0 <= n < len(r.get('images') or [])):
        return None
    rel = r['images'][n]
    if not re.fullmatch(r'[A-Za-z0-9_()\-.,\']+/\d\.jpg', rel):
        return None
    safe = re.sub(r'[^A-Za-z0-9_.-]', '_', rel.replace('/', '__'))
    path = os.path.join(cache_dir, safe)
    if os.path.exists(path):
        return path
    with _LOCK:
        if os.path.exists(path):
            return path
        try:
            resp = http.get(IMAGE_BASE + rel, timeout=15, headers={'User-Agent': 'HomeHub-Fitness/1'})
        except requests.RequestException:
            return None
        if resp.status_code != 200 or not resp.content or len(resp.content) > 3_000_000 or resp.content[:3] != b'\xff\xd8\xff':
            return None
        os.makedirs(cache_dir, exist_ok=True)
        tmp = path + '.part'
        with open(tmp, 'wb') as fh:
            fh.write(resp.content)
        os.replace(tmp, path)
    return path
