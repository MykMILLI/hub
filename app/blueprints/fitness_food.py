"""Food logging for Fitness: tell Mavae, scan a barcode, search, favorites, or a meal photo.

What people eat here counts against their calorie and macro targets on the Fitness page
and goes into trainer reports. Kids can log food too; they never see calorie numbers.
"""
from __future__ import annotations

import base64
import json
import os
import uuid
from datetime import date, datetime, timedelta

import requests
from flask import current_app, jsonify, request, send_from_directory

from . import main_bp
from .. import db
from ..models import FoodEntry, FoodSaved
from ..security import sanitize_text
from ..services import food_db
from .fitness import _date, _minor, _num, _numbers, _profile, _whose

PHOTO_TYPES = {'.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png', '.webp': 'image/webp', '.heic': 'image/heic'}


# ---------------------------------------------------------------- helpers
def _clean_item(x: dict, source: str) -> dict | None:
    if not isinstance(x, dict) or not str(x.get('name') or '').strip():
        return None
    return food_db.item(sanitize_text(str(x['name'])).strip(), brand=sanitize_text(str(x.get('brand') or '')),
                        qty=_num(x.get('qty'), 0.01, 100) or 1, unit=sanitize_text(str(x.get('unit') or 'serving')),
                        grams=_num(x.get('grams'), 0, 5000), kcal=_num(x.get('kcal'), 0, 6000) or 0,
                        protein_g=_num(x.get('protein_g'), 0, 500) or 0, carbs_g=_num(x.get('carbs_g'), 0, 1000) or 0,
                        fat_g=_num(x.get('fat_g'), 0, 500) or 0, fiber_g=_num(x.get('fiber_g'), 0, 200),
                        sugar_g=_num(x.get('sugar_g'), 0, 500), sodium_mg=_num(x.get('sodium_mg'), 0, 20000),
                        barcode=sanitize_text(str(x.get('barcode') or '')), source=str(x.get('source') or source)[:16])


def _entry_json(e: FoodEntry) -> dict:
    return {'id': e.id, 'day': e.day.isoformat(), 'meal': e.meal, 'name': e.name, 'brand': e.brand or '', 'qty': e.qty, 'unit': e.unit or '',
            'grams': e.grams, 'kcal': round(e.kcal or 0), 'protein_g': round(e.protein_g or 0, 1), 'carbs_g': round(e.carbs_g or 0, 1),
            'fat_g': round(e.fat_g or 0, 1), 'fiber_g': e.fiber_g, 'sugar_g': e.sugar_g, 'sodium_mg': e.sodium_mg, 'source': e.source,
            'photo': f'/fitness/food-photo/{e.id}' if e.photo else ''}


def macro_targets(member: str) -> dict:
    row = _profile(member)
    if _minor(member, row):
        return {}
    n = _numbers(member, row)
    kcal, protein = n.get('target_kcal'), n.get('protein_g')
    if not kcal:
        return {}
    fat = round(kcal * 0.30 / 9)
    carbs = max(0, round((kcal - (protein or 0) * 4 - fat * 9) / 4))
    return {'kcal': kcal, 'protein_g': protein, 'carbs_g': carbs, 'fat_g': fat}


def day_totals(member: str, start: date, end: date) -> dict:
    """{date: totals} for days that have food logged in Home Hub."""
    out: dict = {}
    for e in FoodEntry.query.filter(FoodEntry.member_name == member, FoodEntry.day >= start, FoodEntry.day <= end).all():
        t = out.setdefault(e.day, {k: 0.0 for k in food_db.NUTRIENTS} | {'items': 0})
        for k in food_db.NUTRIENTS:
            t[k] += float(getattr(e, k) or 0)
        t['items'] += 1
    return out


def add_items(member: str, items: list[dict], meal: str, day: date, source: str, photo: str = '') -> list[FoodEntry]:
    rows = []
    for raw in items[:30]:
        x = _clean_item(raw, source)
        if not x:
            continue
        row = FoodEntry(member_name=member, day=day, meal=meal if meal in food_db.MEALS else 'snack', photo=photo or None,
                        **{k: x[k] for k in ('name', 'brand', 'qty', 'unit', 'grams', 'kcal', 'protein_g', 'carbs_g', 'fat_g',
                                             'fiber_g', 'sugar_g', 'sodium_mg', 'barcode', 'source')})
        db.session.add(row)
        rows.append(row)
    return rows


def _mavae_food(payload: dict, timeout: int) -> dict | None:
    """Ask Mavae (MILLITOP's model) to read a food description or a meal photo."""
    from .mavae import _bridge
    url, key = _bridge()
    if not url or not key:
        return None
    try:
        r = requests.post(f'{url}/api/hub/mavae/food', json=payload, headers={'x-hub-key': key, 'User-Agent': 'HomeHub-Fitness/1'}, timeout=timeout)
        data = r.json() if r.content else {}
    except (requests.RequestException, ValueError):
        return None
    if r.status_code != 200 or not isinstance(data, dict):
        return {'error': (data or {}).get('error') if isinstance(data, dict) else None} if r.status_code >= 400 else None
    return data


def parse_text(member: str, text: str) -> dict:
    """{is_food, meal, items, by}: Mavae reads it; the built-in list is the fallback."""
    text = sanitize_text(text or '').strip()[:600]
    hour = datetime.now().hour
    reply = _mavae_food({'text': text, 'hour': hour, 'units': (_profile(member).units if _profile(member) else 'imperial')}, 60)
    if reply and isinstance(reply.get('items'), list) and 'error' not in reply:
        items = [x for x in (_clean_item(i, 'chat') for i in reply['items']) if x]
        meal = reply.get('meal') if reply.get('meal') in food_db.MEALS else food_db.guess_meal(text, hour)
        return {'is_food': bool(reply.get('is_food', bool(items))) and bool(items), 'meal': meal, 'items': items, 'by': 'mavae',
                'note': str(reply.get('note') or '')[:300]}
    items = food_db.quick_parse(text)
    for x in items:
        x['source'] = 'chat'
    return {'is_food': bool(items), 'meal': food_db.guess_meal(text, hour), 'items': items, 'by': 'quick', 'note': ''}


def chat_log(member: str, message: str) -> dict | None:
    """Mavae chat: "I had 2 eggs and toast" logs it. Returns her reply, or None when it isn't food."""
    import re
    if not re.search(r"\b(i\s+(?:just\s+)?(?:ate|had|drank|eaten)|log\s+(?:my\s+)?(?:food|breakfast|lunch|dinner|snack|meal)|"
                     r"for\s+(?:breakfast|lunch|dinner)\s+i|track\s+(?:my\s+)?(?:food|meal|calories))\b", message, re.I):
        return None
    # "I had a rough day" isn't food: with "had", only go on when it names a food or a meal.
    strong = re.search(r'\b(ate|eaten|drank|log|track|breakfast|lunch|dinner|snack|calories|cups?|slices?|bowls?|oz|grams?|plate|servings?)\b', message, re.I)
    if not strong and not food_db.quick_parse(message):
        return None
    parsed = parse_text(member, message)
    if not parsed['is_food']:
        return None
    rows = add_items(member, parsed['items'], parsed['meal'], date.today(), 'chat')
    db.session.commit()
    minor = _minor(member, _profile(member))
    names = ', '.join(r.name for r in rows)
    if minor:
        say = f"Yum! I wrote down {names} for {parsed['meal']}. 🥦 Keep eating lots of colors!"
    else:
        t = food_db.totals([_entry_json(r) for r in rows])
        today = day_totals(member, date.today(), date.today()).get(date.today(), {})
        goal = macro_targets(member)
        left = f" You're at {round(today.get('kcal', 0)):,}" + (f" of {goal['kcal']:,} kcal today." if goal.get('kcal') else ' kcal today.')
        say = f"Logged for {parsed['meal']}: {names} ({round(t['kcal'])} kcal, {round(t['protein_g'])} g protein).{left}"
    return {'ok': True, 'text': say, 'actions': [], 'choices': ['What should I eat next?', 'How am I doing today?'], 'pending': None, 'do': None,
            'logged_food': [r.id for r in rows]}


def _shrink(raw: bytes, mime: str) -> tuple[bytes, str]:
    """A phone photo, made small enough for Mavae to look at quickly (1280 px JPEG)."""
    try:
        import io
        from PIL import Image, ImageOps
        img = ImageOps.exif_transpose(Image.open(io.BytesIO(raw)))
        img.thumbnail((1280, 1280))
        out = io.BytesIO()
        img.convert('RGB').save(out, 'JPEG', quality=82)
        return out.getvalue(), 'image/jpeg'
    except Exception:
        return raw, mime


def _photo_dir() -> str:
    base = current_app.config.get('UPLOAD_FOLDER') or os.path.join(current_app.root_path, '..', 'uploads')
    path = os.path.join(base, 'food')
    os.makedirs(path, exist_ok=True)
    return path


# ---------------------------------------------------------------- routes
@main_bp.route('/api/fitness/food', methods=['GET', 'POST'])
def api_fitness_food():
    data = request.get_json(silent=True) or {}
    member, denied = _whose(data.get('member') or request.args.get('member'))
    if denied:
        return denied
    day = _date(data.get('day') or request.args.get('day')) or date.today()
    if request.method == 'POST':
        items = data.get('items') if isinstance(data.get('items'), list) else []
        rows = add_items(member, items, str(data.get('meal') or food_db.guess_meal('', datetime.now().hour)), day,
                         str(data.get('source') or 'manual'), str(data.get('photo') or ''))
        if not rows:
            return jsonify({'ok': False, 'error': 'Nothing to log. Pick a food first.'}), 400
        if data.get('save_as'):
            db.session.add(FoodSaved(member_name=member, name=sanitize_text(str(data['save_as']))[:150],
                                     items_json=json.dumps([_clean_item(i, 'saved') for i in items if _clean_item(i, 'saved')])))
        db.session.commit()
    entries = FoodEntry.query.filter_by(member_name=member, day=day).order_by(FoodEntry.created_at).all()
    recent, seen = [], set()
    for e in FoodEntry.query.filter(FoodEntry.member_name == member, FoodEntry.day >= date.today() - timedelta(days=30)).order_by(FoodEntry.id.desc()).limit(200):
        key = (e.name.lower(), e.unit or '')
        if key not in seen:
            seen.add(key)
            recent.append({k: v for k, v in _entry_json(e).items() if k not in ('id', 'day', 'meal', 'photo')})
        if len(recent) >= 12:
            break
    saved = [{'id': s.id, 'name': s.name, 'items': json.loads(s.items_json or '[]')}
             for s in FoodSaved.query.filter_by(member_name=member).order_by(FoodSaved.uses.desc(), FoodSaved.id.desc()).limit(20)]
    rows = [_entry_json(e) for e in entries]
    minor = _minor(member, _profile(member))
    return jsonify({'ok': True, 'member': member, 'day': day.isoformat(), 'minor': minor, 'entries': rows,
                    'totals': food_db.totals(rows), 'targets': macro_targets(member), 'recent': recent, 'saved': saved})


@main_bp.route('/api/fitness/food/<int:fid>', methods=['POST'])
def api_fitness_food_edit(fid: int):
    e = db.session.get(FoodEntry, fid)
    member, denied = _whose(e.member_name if e else None)
    if denied or not e:
        return denied or (jsonify({'ok': False, 'error': 'Not found'}), 404)
    data = request.get_json(silent=True) or {}
    if data.get('delete'):
        db.session.delete(e)
    else:
        qty = _num(data.get('qty'), 0.01, 100)
        if qty and e.qty:
            f = qty / e.qty
            for k in ('grams', 'kcal', 'protein_g', 'carbs_g', 'fat_g', 'fiber_g', 'sugar_g', 'sodium_mg'):
                if getattr(e, k) is not None:
                    setattr(e, k, getattr(e, k) * f)
            e.qty = qty
        if data.get('meal') in food_db.MEALS:
            e.meal = data['meal']
    db.session.commit()
    return jsonify({'ok': True})


@main_bp.route('/api/fitness/food/search')
def api_fitness_food_search():
    member, denied = _whose(None)
    if denied:
        return denied
    return jsonify({'ok': True, 'foods': food_db.search(request.args.get('q', ''))})


@main_bp.route('/api/fitness/food/barcode/<code>')
def api_fitness_food_barcode(code: str):
    member, denied = _whose(None)
    if denied:
        return denied
    found = food_db.barcode(code)
    if not found:
        return jsonify({'ok': False, 'error': "That barcode isn't in the food database yet. Search for it by name instead."}), 404
    return jsonify({'ok': True, 'food': found})


@main_bp.route('/api/fitness/food/parse', methods=['POST'])
def api_fitness_food_parse():
    data = request.get_json(silent=True) or {}
    member, denied = _whose(data.get('member'))
    if denied:
        return denied
    parsed = parse_text(member, str(data.get('text') or ''))
    if not parsed['items']:
        return jsonify({'ok': False, 'error': "I couldn't find any food in that. Try something like “2 eggs and a slice of toast”."}), 400
    return jsonify({'ok': True} | parsed)


@main_bp.route('/api/fitness/food/photo', methods=['POST'])
def api_fitness_food_photo():
    member, denied = _whose(request.form.get('member'))
    if denied:
        return denied
    f = request.files.get('photo')
    ext = os.path.splitext((f.filename if f else '') or '')[1].lower() or '.jpg'
    if not f or ext not in PHOTO_TYPES:
        return jsonify({'ok': False, 'error': 'Take or pick a photo of your meal (jpg, png or webp).'}), 400
    raw = f.read(12 * 1024 * 1024 + 1)
    if len(raw) > 12 * 1024 * 1024:
        return jsonify({'ok': False, 'error': 'That photo is too big (12 MB max).'}), 400
    name = f'{uuid.uuid4().hex}{ext}'
    with open(os.path.join(_photo_dir(), name), 'wb') as out:
        out.write(raw)
    small, mime = _shrink(raw, PHOTO_TYPES[ext])
    reply = _mavae_food({'image': base64.b64encode(small).decode(), 'mime': mime, 'hour': datetime.now().hour,
                         'note': sanitize_text(request.form.get('note') or '')[:200]}, 150)
    if not reply or 'error' in reply or not isinstance(reply.get('items'), list):
        why = (reply or {}).get('error') or "Mavae couldn't look at photos right now."
        return jsonify({'ok': False, 'error': f'{why} The photo is saved: add the foods by search below.', 'photo': name}), 502
    items = [x for x in (_clean_item(i, 'photo') for i in reply['items']) if x]
    return jsonify({'ok': True, 'items': items, 'meal': reply.get('meal') if reply.get('meal') in food_db.MEALS else food_db.guess_meal('', datetime.now().hour),
                    'note': str(reply.get('note') or '')[:300], 'photo': name})


@main_bp.route('/fitness/food-photo/<int:fid>')
def fitness_food_photo(fid: int):
    e = db.session.get(FoodEntry, fid)
    member, denied = _whose(e.member_name if e else None)
    if denied or not e or not e.photo:
        return ('', 404)
    return send_from_directory(_photo_dir(), e.photo, max_age=86400)


@main_bp.route('/api/fitness/food/saved', methods=['POST'])
def api_fitness_food_saved():
    data = request.get_json(silent=True) or {}
    member, denied = _whose(data.get('member'))
    if denied:
        return denied
    if data.get('delete'):
        FoodSaved.query.filter_by(id=int(_num(data.get('id'), 1, 1e12) or 0), member_name=member).delete()
        db.session.commit()
        return jsonify({'ok': True})
    if data.get('log'):
        s = FoodSaved.query.filter_by(id=int(_num(data.get('id'), 1, 1e12) or 0), member_name=member).first()
        if not s:
            return jsonify({'ok': False, 'error': 'Not found'}), 404
        add_items(member, json.loads(s.items_json or '[]'), str(data.get('meal') or food_db.guess_meal('', datetime.now().hour)),
                  _date(data.get('day')) or date.today(), 'saved')
        s.uses = (s.uses or 0) + 1
        db.session.commit()
        return jsonify({'ok': True})
    items = [x for x in (_clean_item(i, 'saved') for i in (data.get('items') or [])[:30]) if x]
    name = sanitize_text(str(data.get('name') or '')).strip()[:150]
    if not name or not items:
        return jsonify({'ok': False, 'error': 'Give it a name and at least one food.'}), 400
    db.session.add(FoodSaved(member_name=member, name=name, items_json=json.dumps(items)))
    db.session.commit()
    return jsonify({'ok': True})
