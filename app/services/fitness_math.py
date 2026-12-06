"""Calorie and nutrition maths for the Fitness page and Coach Mavae.

Plain, well-known formulas, so the numbers can be explained to the person:
- Resting burn (BMR): Mifflin-St Jeor; Katch-McArdle when body fat % is known.
- Daily burn (TDEE): BMR x activity factor, or BMR + the watch's real average
  active calories once there are two weeks of them.
- Fat loss: a deficit worth about 0.7% of body weight a week (capped at 750 kcal
  a day), never below the larger of BMR and 1,200 (women) / 1,500 (men) kcal.
- Protein from goal weight; Precision Nutrition style hand portions per meal.
- Kids (under 18) get no calorie target and no weight goals: just moving and playing.
"""
from __future__ import annotations

from datetime import date, datetime

KCAL_PER_KG_FAT = 7700
ACTIVITY = {'sedentary': 1.2, 'light': 1.375, 'moderate': 1.55, 'very': 1.725}
GOAL_LABELS = {
    'lose_fat': 'Lose weight', 'gain_muscle': 'Build muscle', 'recomp': 'Tone up',
    'sport': 'Train for a sport', 'endurance': 'Endurance', 'health': 'Feel better',
}
KID_GOALS = {'sport', 'endurance', 'health'}
# Metabolic equivalents (MET) for estimating a workout's calories when the watch didn't send them.
METS = {'strength': 5.0, 'hiit': 8.0, 'running': 9.8, 'cycling': 7.5, 'walking': 3.5, 'swimming': 7.0,
        'yoga': 2.5, 'mobility': 2.5, 'sport': 7.0, 'soccer': 7.0, 'basketball': 6.5, 'cardio': 7.0,
        'hiking': 6.0, 'other': 5.0}


def age_on(birth: date | None, today: date | None = None) -> int | None:
    if not birth:
        return None
    today = today or date.today()
    return today.year - birth.year - ((today.month, today.day) < (birth.month, birth.day))


def is_minor(birth: date | None, is_child_role: bool = False) -> bool:
    if is_child_role:
        return True
    a = age_on(birth)
    return a is not None and a < 18


def bmr(sex: str | None, weight_kg: float | None, height_cm: float | None, age: int | None,
        body_fat: float | None = None) -> tuple[float | None, str]:
    """Resting burn per day, and the formula used."""
    if weight_kg and body_fat and 3 <= body_fat <= 60:
        lean = weight_kg * (1 - body_fat / 100)
        return 370 + 21.6 * lean, 'Katch-McArdle'
    if not (weight_kg and height_cm and age and sex in {'male', 'female'}):
        return None, ''
    base = 10 * weight_kg + 6.25 * height_cm - 5 * age
    return base + (5 if sex == 'male' else -161), 'Mifflin-St Jeor'


def calorie_floor(sex: str | None, bmr_kcal: float) -> float:
    return max(bmr_kcal, 1500 if sex == 'male' else 1200)


def targets(p: dict, *, minor: bool = False, avg_active_kcal: float | None = None) -> dict:
    """Everything the dashboard and the coach need, from a profile dict
    (sex, weight_kg, height_cm, birth_date, body_fat, activity_level, goal, goal_weight_kg, parq, meals_per_day)."""
    age = age_on(p.get('birth_date'))
    b, method = bmr(p.get('sex'), p.get('weight_kg'), p.get('height_cm'), age, p.get('body_fat'))
    out = {'bmr': None, 'bmr_method': method, 'tdee': None, 'target_kcal': None, 'protein_g': None,
           'deficit': 0, 'hands': '', 'explain': '', 'age': age, 'minor': minor}
    if b is None:
        out['explain'] = 'Add your birthday, sex, height and weight so I can work out your numbers.'
        return out
    if avg_active_kcal is not None and avg_active_kcal > 0:
        tdee = b + avg_active_kcal
        how = 'resting burn plus your watch’s real average active calories'
    else:
        tdee = b * ACTIVITY.get(p.get('activity_level') or 'light', 1.375)
        how = 'resting burn times how active you are'
    out.update(bmr=round(b), tdee=round(tdee))
    if minor:
        out['explain'] = (f'Resting burn ({method}) is {round(b)} kcal a day. Growing bodies need plenty of fuel, so there’s '
                          'no calorie target here: eat when hungry, lots of colors, and keep moving and playing.')
        return out

    goal = p.get('goal') or 'health'
    weight = p.get('weight_kg')
    cautious = any(bool(v) for v in (p.get('parq') or {}).values())
    parts = [f'Resting burn uses the {method} formula. Your daily burn is about {round(tdee):,} kcal ({how}).']
    if goal == 'lose_fat':
        deficit = max(300, min(750 if not cautious else 500, 0.007 * weight * KCAL_PER_KG_FAT / 7))
        target = tdee - deficit
        floor = calorie_floor(p.get('sex'), b)
        if target < floor:
            target = floor
            parts.append(f'Your target is held at {round(floor):,} kcal: I never go below your resting burn or the safe minimum.')
        deficit = tdee - target
        per_week_kg = deficit * 7 / KCAL_PER_KG_FAT
        parts.append(f'A {round(deficit)} kcal daily deficit loses about {per_week_kg * 2.20462:.1f} lb a week, '
                     f'under 1% of your body weight, so you keep your muscle.')
        out['deficit'] = round(deficit)
    elif goal == 'gain_muscle':
        target = tdee + 250
        parts.append('A small 250 kcal surplus builds muscle with little fat gain.')
    elif goal == 'recomp':
        target = tdee - 200
        parts.append('A small 200 kcal deficit with hard training slowly swaps fat for muscle.')
    else:
        target = tdee
        parts.append('You eat about what you burn, fueled for training.')
    ref = p.get('goal_weight_kg') or weight
    if goal in {'lose_fat', 'gain_muscle', 'recomp'} and ref and weight:
        ref = min(ref, weight) if goal != 'gain_muscle' else max(ref, weight)
        per_kg = 1.76
    else:
        ref, per_kg = weight, 1.4
    protein = round(per_kg * ref) if ref else None
    if protein:
        parts.append(f'Protein is {protein} g a day ({per_kg * 0.4536:.1f} g per lb of {"goal " if p.get("goal_weight_kg") else ""}weight) to protect and build muscle.')
    if cautious:
        parts.append('Because of your safety answers, plans stay gentle until your doctor says go.')
    out.update(target_kcal=round(target), protein_g=protein, hands=hand_portions(p.get('sex'), goal), explain=' '.join(parts))
    return out


def hand_portions(sex: str | None, goal: str | None) -> str:
    """Per meal, Precision Nutrition style: palm = protein, fist = veggies, cupped hand = carbs, thumb = fats."""
    n = 2 if sex == 'male' else 1
    protein, veg, carbs, fats = n, n, n, n
    if goal == 'lose_fat' and n == 2:
        carbs = 1
    if goal == 'gain_muscle':
        carbs += 1
    return ' '.join(['🤚' * protein, '✊' * veg, '🫳' * carbs, '👍' * fats])


def resting_so_far(bmr_kcal: float | None, now: datetime | None = None) -> float:
    if not bmr_kcal:
        return 0.0
    now = now or datetime.now()
    return bmr_kcal * (now.hour * 60 + now.minute) / 1440


def workout_kcal(kind: str | None, minutes: float, weight_kg: float | None) -> float:
    """Active calories (above resting) for a workout the watch didn't measure."""
    met = METS.get((kind or 'other').lower(), 5.0)
    return max(0.0, (met - 1) * (weight_kg or 75) * (minutes / 60))
