"""The extra readings Home Hub keeps from Health Connect and smart scales.

kind: (label, unit shown, low, high, how a day is summed up on the phone, group)
Values are stored metric; the page converts for imperial people where it matters.
"""
from __future__ import annotations

MEASURES: dict[str, tuple[str, str, float, float, str, str]] = {
    'body_water_kg':   ('Body water', 'kg', 5, 120, 'latest', 'body'),
    'lean_mass_kg':    ('Lean mass', 'kg', 10, 200, 'latest', 'body'),
    'bone_mass_kg':    ('Bone mass', 'kg', 0.5, 10, 'latest', 'body'),
    'muscle_mass_kg':  ('Muscle mass', 'kg', 5, 150, 'latest', 'body'),
    'visceral_fat':    ('Visceral fat', '', 1, 60, 'latest', 'body'),
    'bmi':             ('BMI', '', 10, 80, 'latest', 'body'),
    'height_cm':       ('Height', 'cm', 80, 250, 'latest', 'body'),
    'bmr_kcal':        ('Resting metabolism', 'kcal/day', 500, 5000, 'latest', 'body'),
    'resting_hr':      ('Resting heart rate', 'bpm', 25, 150, 'avg', 'heart'),
    'hrv_ms':          ('Heart rate variability', 'ms', 5, 300, 'avg', 'heart'),
    'spo2_pct':        ('Blood oxygen', '%', 70, 100, 'avg', 'heart'),
    'resp_rate':       ('Breathing rate', '/min', 4, 60, 'avg', 'heart'),
    'vo2max':          ('VO₂ max', 'ml/kg/min', 10, 95, 'latest', 'heart'),
    'bp_sys':          ('Blood pressure (top)', 'mmHg', 60, 250, 'avg', 'heart'),
    'bp_dia':          ('Blood pressure (bottom)', 'mmHg', 30, 160, 'avg', 'heart'),
    'glucose_mgdl':    ('Blood sugar', 'mg/dL', 20, 600, 'avg', 'heart'),
    'body_temp_c':     ('Body temperature', '°C', 30, 44, 'avg', 'heart'),
    'sleep_deep_min':  ('Deep sleep', 'min', 0, 900, 'sum', 'sleep'),
    'sleep_light_min': ('Light sleep', 'min', 0, 900, 'sum', 'sleep'),
    'sleep_rem_min':   ('REM sleep', 'min', 0, 900, 'sum', 'sleep'),
    'sleep_awake_min': ('Awake in bed', 'min', 0, 900, 'sum', 'sleep'),
    'water_ml':        ('Water', 'ml', 0, 15000, 'sum', 'day'),
    'floors':          ('Floors climbed', '', 0, 1000, 'sum', 'day'),
    'distance_m':      ('Distance', 'm', 0, 300000, 'sum', 'day'),
    'total_kcal':      ('Total calories burned', 'kcal', 0, 15000, 'sum', 'day'),
    'carbs_g':         ('Carbs (from other apps)', 'g', 0, 2000, 'sum', 'food'),
    'fat_g':           ('Fat (from other apps)', 'g', 0, 1000, 'sum', 'food'),
}


def clean(kind: str, value) -> float | None:
    """The value if it's a kind we keep and it's believable, else None."""
    spec = MEASURES.get(str(kind or ''))
    if not spec:
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if kind == 'spo2_pct' and 0 < v <= 1:
        v *= 100                      # some sources send a fraction
    return round(v, 2) if spec[2] <= v <= spec[3] else None


def latest(member: str, days: int = 30) -> dict:
    """{kind: {value, day, label, unit, group}} with the newest reading of each kind."""
    from datetime import date, timedelta
    from ..models import FitnessMeasure
    out: dict = {}
    rows = (FitnessMeasure.query.filter(FitnessMeasure.member_name == member, FitnessMeasure.day >= date.today() - timedelta(days=days))
            .order_by(FitnessMeasure.day.desc()).all())
    for r in rows:
        if r.kind in out or r.kind not in MEASURES:
            continue
        label, unit, *_rest, group = MEASURES[r.kind]
        out[r.kind] = {'value': r.value, 'day': r.day.isoformat(), 'label': label, 'unit': unit, 'group': group}
    return out


def series(member: str, kinds: list[str], start, end) -> dict:
    """{kind: [{day, value}]} between two dates, oldest first."""
    from ..models import FitnessMeasure
    out: dict = {k: [] for k in kinds}
    rows = (FitnessMeasure.query.filter(FitnessMeasure.member_name == member, FitnessMeasure.kind.in_(kinds),
                                        FitnessMeasure.day >= start, FitnessMeasure.day <= end).order_by(FitnessMeasure.day).all())
    for r in rows:
        out[r.kind].append({'day': r.day.isoformat(), 'value': r.value})
    return out
