"""Food for Home Hub Fitness: a built-in list of everyday foods, a small parser for
"2 eggs and a slice of toast", and lookups in the free Open Food Facts database
(search and barcodes). Mavae's model (via MILLITOP) does the clever parsing and
meal photos; everything here keeps working when she's offline.

Every item is a dict: name, brand, qty, unit, grams, kcal, protein_g, carbs_g,
fat_g, fiber_g, sugar_g, sodium_mg, barcode, source.
"""
from __future__ import annotations

import re
import time

import requests

OFF = 'https://world.openfoodfacts.org'
UA = {'User-Agent': 'HomeHub-Fitness/1 (family home server)', 'Accept': 'application/json'}
TIMEOUT = 8
NUTRIENTS = ('kcal', 'protein_g', 'carbs_g', 'fat_g', 'fiber_g', 'sugar_g', 'sodium_mg')

# name, other names, one serving, grams, kcal, protein, carbs, fat, fiber  (USDA-style averages)
COMMON = [
    ('Egg', 'eggs,large egg,boiled egg,fried egg,scrambled egg', '1 large', 50, 72, 6.3, 0.4, 4.8, 0),
    ('Egg white', 'egg whites', '1 large', 33, 17, 3.6, 0.2, 0.1, 0),
    ('Toast (white)', 'toast,white bread,bread,slice of bread', '1 slice', 28, 75, 2.6, 14, 1, 0.7),
    ('Whole wheat toast', 'wheat toast,whole wheat bread,wheat bread,brown bread', '1 slice', 32, 80, 4, 14, 1.1, 2),
    ('Bagel', 'plain bagel', '1 medium', 105, 280, 11, 55, 1.7, 2.4),
    ('English muffin', 'muffin english', '1 muffin', 57, 134, 4.4, 26, 1, 1.5),
    ('Oatmeal', 'oats,porridge,rolled oats', '1 cup cooked', 234, 166, 5.9, 28, 3.6, 4),
    ('Cereal', 'cheerios,corn flakes,breakfast cereal', '1 cup', 30, 110, 3, 24, 1, 2.5),
    ('Pancake', 'pancakes,hotcake', '1 medium', 40, 90, 2.5, 11, 3.8, 0.4),
    ('Waffle', 'waffles,frozen waffle', '1 waffle', 35, 98, 2.3, 15, 3.3, 0.6),
    ('Bacon', 'bacon strip,strips of bacon', '1 slice', 8, 43, 3, 0.1, 3.3, 0),
    ('Sausage link', 'sausage,breakfast sausage', '1 link', 23, 80, 4, 0.5, 7, 0),
    ('Greek yogurt', 'greek yoghurt,plain greek yogurt', '1 cup', 227, 146, 20, 8, 3.8, 0),
    ('Yogurt', 'yoghurt,flavored yogurt', '1 cup', 245, 210, 9, 34, 3.3, 0),
    ('Milk (2%)', 'milk,2% milk,glass of milk', '1 cup', 244, 122, 8, 12, 4.8, 0),
    ('Skim milk', 'nonfat milk,fat free milk', '1 cup', 245, 83, 8.3, 12, 0.2, 0),
    ('Almond milk', 'unsweetened almond milk', '1 cup', 240, 39, 1, 3.4, 2.5, 0.5),
    ('Cheese (cheddar)', 'cheese,cheddar,slice of cheese', '1 slice', 28, 113, 7, 0.4, 9.3, 0),
    ('Cottage cheese', '', '1 cup', 226, 206, 28, 8, 9, 0),
    ('Butter', '', '1 tbsp', 14, 102, 0.1, 0, 11.5, 0),
    ('Peanut butter', 'pb', '2 tbsp', 32, 190, 7, 7, 16, 2),
    ('Cream cheese', '', '1 tbsp', 14.5, 51, 0.9, 0.8, 5, 0),
    ('Banana', 'bananas', '1 medium', 118, 105, 1.3, 27, 0.4, 3.1),
    ('Apple', 'apples', '1 medium', 182, 95, 0.5, 25, 0.3, 4.4),
    ('Orange', 'oranges', '1 medium', 131, 62, 1.2, 15, 0.2, 3.1),
    ('Strawberries', 'strawberry', '1 cup', 152, 49, 1, 12, 0.5, 3),
    ('Blueberries', 'blueberry,berries', '1 cup', 148, 84, 1.1, 21, 0.5, 3.6),
    ('Grapes', 'grape', '1 cup', 151, 104, 1.1, 27, 0.2, 1.4),
    ('Avocado', 'avocados', '1/2 avocado', 100, 160, 2, 8.5, 14.7, 6.7),
    ('Chicken breast', 'chicken,grilled chicken,baked chicken', '4 oz cooked', 113, 187, 35, 0, 4, 0),
    ('Chicken thigh', 'thigh', '1 thigh', 116, 229, 28, 0, 12, 0),
    ('Ground beef (85%)', 'ground beef,hamburger meat,beef', '4 oz cooked', 113, 284, 28, 0, 18, 0),
    ('Steak', 'sirloin,ribeye,beef steak', '6 oz cooked', 170, 360, 48, 0, 18, 0),
    ('Salmon', 'salmon fillet', '4 oz cooked', 113, 233, 25, 0, 14, 0),
    ('Tuna (canned)', 'tuna,canned tuna', '1 can (5 oz)', 142, 179, 39, 0, 1.3, 0),
    ('Shrimp', 'prawns', '4 oz cooked', 113, 112, 27, 0, 0.3, 0),
    ('Turkey (deli)', 'turkey,deli turkey,turkey slices', '2 oz', 56, 60, 10, 2, 1, 0),
    ('Ham (deli)', 'ham', '2 oz', 56, 65, 10, 1, 2, 0),
    ('Tofu', 'firm tofu', '1/2 cup', 126, 181, 22, 3.5, 11, 2.9),
    ('Black beans', 'beans,pinto beans', '1/2 cup', 86, 114, 7.6, 20, 0.5, 7.5),
    ('Lentils', 'lentil', '1/2 cup cooked', 99, 115, 9, 20, 0.4, 7.8),
    ('White rice', 'rice,cooked rice', '1 cup cooked', 158, 205, 4.3, 45, 0.4, 0.6),
    ('Brown rice', '', '1 cup cooked', 195, 216, 5, 45, 1.8, 3.5),
    ('Pasta', 'spaghetti,noodles,penne', '1 cup cooked', 140, 220, 8, 43, 1.3, 2.5),
    ('Quinoa', '', '1 cup cooked', 185, 222, 8, 39, 3.6, 5.2),
    ('Potato (baked)', 'potato,baked potato', '1 medium', 173, 161, 4.3, 37, 0.2, 3.8),
    ('Sweet potato', 'yam', '1 medium', 130, 112, 2, 26, 0.1, 3.9),
    ('French fries', 'fries', '1 medium serving', 117, 365, 4, 48, 17, 4.4),
    ('Tortilla (flour)', 'tortilla,wrap', '1 medium', 45, 140, 3.7, 23, 3.5, 1.4),
    ('Broccoli', '', '1 cup', 91, 31, 2.5, 6, 0.3, 2.4),
    ('Salad (greens)', 'salad,lettuce,spinach,mixed greens', '2 cups', 85, 15, 1.5, 3, 0.2, 1.5),
    ('Carrots', 'carrot,baby carrots', '1 cup', 128, 52, 1.2, 12, 0.3, 3.6),
    ('Green beans', '', '1 cup', 125, 44, 2.4, 10, 0.4, 4),
    ('Corn', 'sweet corn', '1 cup', 145, 125, 4.7, 27, 1.9, 3),
    ('Olive oil', 'oil', '1 tbsp', 13.5, 119, 0, 0, 13.5, 0),
    ('Ranch dressing', 'dressing,salad dressing', '2 tbsp', 30, 129, 0.4, 1.8, 13.4, 0),
    ('Almonds', 'nuts,mixed nuts', '1 oz (23)', 28, 164, 6, 6, 14, 3.5),
    ('Protein shake', 'shake,protein powder,whey,scoop of protein,protein', '1 scoop', 32, 120, 24, 3, 1.5, 0),
    ('Protein bar', 'bar', '1 bar', 60, 210, 20, 22, 7, 3),
    ('Granola bar', 'granola', '1 bar', 24, 100, 2, 17, 3.5, 1),
    ('Pizza', 'pizza slice,slice of pizza', '1 slice', 107, 285, 12, 36, 10, 2.5),
    ('Hamburger', 'burger,cheeseburger', '1 burger', 200, 540, 30, 40, 28, 2),
    ('Hot dog', 'hotdog', '1 with bun', 98, 290, 10, 24, 17, 1),
    ('Burrito', 'chicken burrito', '1 burrito', 300, 640, 30, 75, 22, 8),
    ('Taco', 'tacos', '1 taco', 100, 210, 10, 18, 11, 2),
    ('Sandwich', 'sub,turkey sandwich', '1 sandwich', 200, 430, 24, 45, 16, 4),
    ('Chicken nuggets', 'nuggets', '6 pieces', 96, 280, 15, 17, 17, 1),
    ('Mac and cheese', 'macaroni and cheese', '1 cup', 200, 380, 14, 47, 15, 2),
    ('Soup', 'chicken noodle soup', '1 cup', 245, 90, 6, 11, 2.5, 1),
    ('Sushi roll', 'sushi,california roll', '6 pieces', 160, 255, 9, 38, 7, 3),
    ('Chips', 'potato chips,crisps', '1 oz', 28, 152, 2, 15, 10, 1.3),
    ('Popcorn', '', '3 cups popped', 24, 93, 3, 19, 1, 3.5),
    ('Cookie', 'cookies,chocolate chip cookie', '1 medium', 30, 148, 1.5, 20, 7, 0.6),
    ('Ice cream', '', '1/2 cup', 66, 137, 2.3, 16, 7, 0.5),
    ('Chocolate', 'chocolate bar,candy bar', '1 bar (1.5 oz)', 43, 230, 3, 25, 13, 1.5),
    ('Donut', 'doughnut', '1 glazed', 60, 250, 3, 31, 13, 0.8),
    ('Coffee (black)', 'coffee,black coffee,americano', '1 cup', 240, 2, 0.3, 0, 0, 0),
    ('Latte', 'cafe latte,latte with milk', '16 oz', 480, 190, 12, 18, 7, 0),
    ('Coffee creamer', 'creamer', '1 tbsp', 15, 35, 0, 5, 1.5, 0),
    ('Orange juice', 'juice,oj', '1 cup', 248, 112, 1.7, 26, 0.5, 0.5),
    ('Soda', 'coke,pepsi,cola,sprite', '1 can (12 oz)', 355, 150, 0, 39, 0, 0),
    ('Diet soda', 'diet coke,coke zero', '1 can (12 oz)', 355, 0, 0, 0, 0, 0),
    ('Sports drink', 'gatorade,powerade', '20 oz', 591, 140, 0, 36, 0, 0),
    ('Beer', '', '12 oz', 355, 153, 1.6, 13, 0, 0),
    ('Wine', 'glass of wine,red wine,white wine', '5 oz', 148, 123, 0.1, 4, 0, 0),
    ('Water', 'glass of water', '1 cup', 240, 0, 0, 0, 0, 0),
    ('Honey', '', '1 tbsp', 21, 64, 0, 17, 0, 0),
    ('Sugar', '', '1 tsp', 4, 16, 0, 4, 0, 0),
    ('Hummus', '', '2 tbsp', 30, 70, 2, 4, 5, 1),
    ('String cheese', 'mozzarella stick', '1 stick', 28, 80, 7, 1, 6, 0),
    ('Rice cake', 'rice cakes', '1 cake', 9, 35, 0.7, 7.3, 0.3, 0.4),
    ('Trail mix', '', '1/4 cup', 38, 175, 5, 17, 11, 2),
]

_NUMBERS = {'a': 1, 'an': 1, 'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5, 'six': 6, 'seven': 7, 'eight': 8,
            'nine': 9, 'ten': 10, 'half': 0.5, 'half a': 0.5, 'a half': 0.5, 'couple': 2, 'a couple of': 2, 'few': 3, 'some': 1, 'dozen': 12}
_UNITS = {
    'g': 1, 'gram': 1, 'grams': 1, 'kg': 1000, 'oz': 28.35, 'ounce': 28.35, 'ounces': 28.35, 'lb': 453.6, 'lbs': 453.6, 'pound': 453.6,
    'cup': None, 'cups': None, 'slice': None, 'slices': None, 'piece': None, 'pieces': None, 'tbsp': None, 'tablespoon': None,
    'tablespoons': None, 'tsp': None, 'teaspoon': None, 'teaspoons': None, 'scoop': None, 'scoops': None, 'serving': None,
    'servings': None, 'bowl': None, 'bowls': None, 'glass': None, 'glasses': None, 'can': None, 'cans': None, 'bar': None,
    'bars': None, 'handful': None, 'plate': None, 'strip': None, 'strips': None, 'link': None, 'links': None,
}


def _index():
    out = []
    for name, aliases, serving, grams, kcal, p, c, f, fib in COMMON:
        keys = [name.lower()] + [a.strip().lower() for a in aliases.split(',') if a.strip()]
        out.append((keys, dict(name=name, serving=serving, grams=grams, kcal=kcal, protein_g=p, carbs_g=c, fat_g=f, fiber_g=fib)))
    return out


_INDEX = _index()


def _singular(word: str) -> str:
    return word[:-1] if word.endswith('s') and not word.endswith('ss') and len(word) > 3 else word


def find_common(text: str) -> dict | None:
    """Best built-in match for a food name, or None."""
    t = re.sub(r'[^a-z0-9% ]+', ' ', (text or '').lower()).strip()
    if not t:
        return None
    best, best_len = None, 0
    for keys, food in _INDEX:
        for k in keys:
            if t == k or _singular(t) == _singular(k):
                return food
            if re.search(rf'\b{re.escape(k)}\b', t) and len(k) > best_len:
                best, best_len = food, len(k)
    return best


def item(name: str, *, qty: float = 1, unit: str = 'serving', grams: float | None = None, kcal=0.0, protein_g=0.0, carbs_g=0.0,
         fat_g=0.0, fiber_g=None, sugar_g=None, sodium_mg=None, brand: str = '', barcode: str = '', source: str = 'manual') -> dict:
    r = lambda v, n=1: None if v is None else round(float(v), n)
    return {'name': str(name)[:150], 'brand': str(brand or '')[:100], 'qty': r(qty, 2), 'unit': str(unit or 'serving')[:30],
            'grams': r(grams), 'kcal': r(kcal, 0) or 0, 'protein_g': r(protein_g) or 0, 'carbs_g': r(carbs_g) or 0, 'fat_g': r(fat_g) or 0,
            'fiber_g': r(fiber_g), 'sugar_g': r(sugar_g), 'sodium_mg': r(sodium_mg, 0), 'barcode': str(barcode or '')[:32], 'source': source}


def _scaled(food: dict, qty: float, unit: str | None) -> dict:
    """A built-in food, scaled for "6 oz" or "2 slices"."""
    factor = qty
    grams_per_unit = _UNITS.get(unit or '')
    if grams_per_unit:                       # weight given: scale by grams
        factor = qty * grams_per_unit / food['grams']
    return item(food['name'], qty=qty, unit=unit or food['serving'], grams=food['grams'] * factor,
                kcal=food['kcal'] * factor, protein_g=food['protein_g'] * factor, carbs_g=food['carbs_g'] * factor,
                fat_g=food['fat_g'] * factor, fiber_g=food['fiber_g'] * factor, source='quick')


MEALS = ('breakfast', 'lunch', 'dinner', 'snack')


def guess_meal(text: str, hour: int) -> str:
    t = (text or '').lower()
    for m in MEALS:
        if m in t or (m == 'snack' and 'snacks' in t):
            return m
    return 'breakfast' if hour < 11 else 'lunch' if hour < 15 else 'snack' if hour < 17 else 'dinner'


def quick_parse(text: str) -> list[dict]:
    """ "2 eggs, a slice of toast and a coffee" -> items from the built-in list (no model needed)."""
    t = (text or '').lower()
    t = re.sub(r"\b(i|i've|i just|just|had|ate|eaten|drank|for (breakfast|lunch|dinner|a snack|snack)|log|please|today|this morning|tonight)\b", ' ', t)
    out = []
    for chunk in re.split(r',|\band\b|\bwith\b|\+|&|;|\bplus\b', t):
        chunk = re.sub(r'\s+', ' ', chunk).strip(' .!')
        if not chunk:
            continue
        m = re.match(r'^(\d+(?:\.\d+)?|\d+/\d+|a couple of|half a|a half|an|a|one|two|three|four|five|six|seven|eight|nine|ten|half|couple|few|some|dozen)?\s*'
                     r'(g|grams?|kg|oz|ounces?|lbs?|pounds?|cups?|slices?|pieces?|tbsp|tablespoons?|tsp|teaspoons?|scoops?|servings?|bowls?|'
                     r'glass(?:es)?|cans?|bars?|handful|plate|strips?|links?)?\s*(?:of\s+)?(.+)$', chunk)
        if not m:
            continue
        raw_q, unit, name = m.group(1), m.group(2), m.group(3)
        if raw_q and '/' in raw_q:
            a, b = raw_q.split('/')
            qty = float(a) / float(b) if float(b) else 1
        elif raw_q:
            qty = float(raw_q) if raw_q[0].isdigit() else _NUMBERS.get(raw_q, 1)
        else:
            qty = 1
        food = find_common(name)
        if food:
            out.append(_scaled(food, qty, unit))
    return out


# ---------------------------------------------------------------- Open Food Facts
_CACHE: dict[str, tuple[float, object]] = {}


def _cached(key: str, ttl: float, fn):
    hit = _CACHE.get(key)
    if hit and hit[0] > time.time():
        return hit[1]
    value = fn()
    _CACHE[key] = (time.time() + ttl, value)
    if len(_CACHE) > 500:
        _CACHE.pop(next(iter(_CACHE)))
    return value


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def from_off(product: dict) -> dict | None:
    """An Open Food Facts product -> one serving (or 100 g when there's no serving size)."""
    if not isinstance(product, dict):
        return None
    name = (product.get('product_name_en') or product.get('product_name') or product.get('generic_name') or '').strip()
    if not name:
        return None
    n = product.get('nutriments') or {}
    serving_g = _num(product.get('serving_quantity'))
    per = 'serving' if serving_g and _num(n.get('energy-kcal_serving')) is not None else '100g'
    g = lambda key: _num(n.get(f'{key}_{per}'))
    kcal = g('energy-kcal')
    if kcal is None and _num(n.get(f'energy_{per}')) is not None:
        kcal = _num(n.get(f'energy_{per}')) / 4.184          # kJ -> kcal
    if kcal is None:
        return None
    sodium = g('sodium')
    return item(name, brand=(product.get('brands') or '').split(',')[0].strip(), qty=1,
                unit=(product.get('serving_size') or '1 serving') if per == 'serving' else '100 g',
                grams=serving_g if per == 'serving' else 100, kcal=kcal, protein_g=g('proteins') or 0,
                carbs_g=g('carbohydrates') or 0, fat_g=g('fat') or 0, fiber_g=g('fiber'), sugar_g=g('sugars'),
                sodium_mg=sodium * 1000 if sodium is not None else None, barcode=str(product.get('code') or ''), source='openfoodfacts')


def barcode(code: str, http=requests) -> dict | None:
    code = re.sub(r'\D', '', code or '')[:14]
    if len(code) < 6:
        return None

    def fetch():
        try:
            r = http.get(f'{OFF}/api/v2/product/{code}.json', headers=UA, timeout=TIMEOUT,
                         params={'fields': 'code,product_name,product_name_en,generic_name,brands,serving_size,serving_quantity,nutriments'})
            data = r.json() if r.status_code == 200 else {}
        except (requests.RequestException, ValueError):
            return None
        return from_off(data.get('product')) if data.get('status') in (1, '1', 'success_with_warnings', 'success') or data.get('product') else None
    found = _cached(f'bc:{code}', 86400, fetch)
    if found:
        found = dict(found, barcode=code)
    return found


def search(term: str, http=requests, limit: int = 12) -> list[dict]:
    """Built-in foods first (instant), then Open Food Facts (brands and packaged food)."""
    term = (term or '').strip()[:80]
    if len(term) < 2:
        return []
    low = term.lower()
    out = []
    for keys, food in _INDEX:
        if any(low in k for k in keys):
            out.append(_scaled(food, 1, None))
    out.sort(key=lambda x: (not x['name'].lower().startswith(low), len(x['name'])))

    def fetch():
        try:
            r = http.get(f'{OFF}/cgi/search.pl', headers=UA, timeout=TIMEOUT,
                         params={'search_terms': term, 'search_simple': 1, 'action': 'process', 'json': 1, 'page_size': 15,
                                 'fields': 'code,product_name,product_name_en,brands,serving_size,serving_quantity,nutriments'})
            products = (r.json() or {}).get('products') or [] if r.status_code == 200 else []
        except (requests.RequestException, ValueError, AttributeError):
            return []
        return [p for p in (from_off(x) for x in products) if p]
    out += _cached(f's:{low}', 3600, fetch)
    return out[:limit]


def totals(items: list[dict]) -> dict:
    t = {k: 0.0 for k in NUTRIENTS}
    for x in items:
        for k in NUTRIENTS:
            t[k] += float(x.get(k) or 0)
    return {k: round(v, 1) for k, v in t.items()}
