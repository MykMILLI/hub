"""Fitness: the motivation ticker (built-in lines plus the family's own) and the details
behind every card on the dashboard (tap Sleep, Steps, a vital, a workout… to see more)."""
from __future__ import annotations

import json
import random
from datetime import date, datetime, timedelta
from statistics import mean

from flask import jsonify, request

from . import main_bp
from .. import db
from ..models import FitnessDay, FitnessGoal, FitnessQuote, FitnessWeight, FitnessWorkout, FoodEntry
from ..security import sanitize_text
from ..services import fitness_measures as fmeas
from .fitness import KID_QUOTES, QUOTES, _goal_json, _minor, _num, _numbers, _profile, _streak, _viewer, _whose

KG_LB = 2.20462
DISCLAIMER = 'General information from your own data, not medical advice. Ask your doctor about anything that worries you.'


# ---------------------------------------------------------------- the ticker
MESSAGE_DAYS = 14      # personal messages roll for two weeks
WIN_HOURS = 72         # family wins from the last three days


def _family_names() -> list[str]:
    from ..models import FamilyMember
    from ..permissions import is_system_account
    return [m.name for m in FamilyMember.query.order_by(FamilyMember.added_at).all()
            if not is_system_account(m.name) and (m.access_tier or 'immediate') != 'extended']


def _wins(member: str) -> list[dict]:
    from ..models import FitnessPost
    since = datetime.utcnow() - timedelta(hours=WIN_HOURS)
    posts = (FitnessPost.query.filter(FitnessPost.member_name != member, FitnessPost.created_at >= since,
                                      FitnessPost.visibility.in_(['family', 'public']))
             .order_by(FitnessPost.id.desc()).limit(12).all())
    icon = {'workout': '🏋️', 'pr': '🏆', 'goal': '🎯', 'streak': '🔥', 'weight': '📉', 'photo': '📸', 'note': '⭐'}
    return [{'type': 'win', 'text': p.title, 'by': p.member_name.split(' ')[0], 'icon': icon.get(p.kind, '⭐'), 'id': None} for p in posts]


def ticker(member: str, minor: bool) -> list[dict]:
    """What rolls across the top: messages for this person, the family's wins, built-in
    lines (reshuffled each day) and the family's own lines."""
    pool = KID_QUOTES if minor else QUOTES
    rng = random.Random(f'{date.today().isoformat()}|{member}')
    built = [{'type': 'quote', 'text': q, 'by': '', 'id': None} for q in rng.sample(pool, len(pool))]
    since = datetime.utcnow() - timedelta(days=MESSAGE_DAYS)
    messages = [{'type': 'message', 'text': q.text, 'by': q.member_name.split(' ')[0], 'id': q.id}
                for q in FitnessQuote.query.filter(db.func.lower(FitnessQuote.to_member) == member.lower(), FitnessQuote.created_at >= since)
                .order_by(FitnessQuote.id.desc()).limit(10)]
    own = [{'type': 'quote', 'text': q.text, 'by': q.author or q.member_name.split(' ')[0], 'id': q.id, 'mine': q.member_name.lower() == member.lower()}
           for q in FitnessQuote.query.filter(FitnessQuote.to_member.is_(None),
                                              (FitnessQuote.shared.is_(True)) | (FitnessQuote.member_name == member))
           .order_by(FitnessQuote.id.desc()).limit(200)]
    wins = _wins(member)
    # Messages and wins come round often; the quotes fill the rest of the loop.
    lines, i = [], 0
    for b in built:
        lines.append(b)
        if own and len(lines) % 3 == 2:
            lines.append(own[i % len(own)])
            i += 1
    lines += own[i:]
    special = messages + wins
    out = []
    for k, line in enumerate(lines):
        if special and k % 3 == 0:
            out.append(special[(k // 3) % len(special)])
        out.append(line)
    return out


@main_bp.route('/api/fitness/quotes', methods=['GET', 'POST'])
def api_fitness_quotes():
    viewer = _viewer()
    if not viewer:
        return jsonify({'ok': False, 'error': 'Please sign in'}), 401
    if request.method == 'POST':
        data = request.get_json(silent=True) or {}
        if data.get('delete'):
            FitnessQuote.query.filter_by(id=int(_num(data.get('delete'), 1, 1e12) or 0), member_name=viewer).delete()
        else:
            text = sanitize_text(str(data.get('text') or '')).strip().strip('"“”')[:300]
            if len(text) < 3:
                return jsonify({'ok': False, 'error': 'Write the message first.'}), 400
            to = str(data.get('to') or ('everyone' if data.get('shared', True) is not False else 'me'))
            to_member = None
            if to not in ('everyone', 'me'):
                to_member = next((n for n in _family_names() if n.lower() == to.lower() and n.lower() != viewer.lower()), None)
                if not to_member:
                    return jsonify({'ok': False, 'error': 'Pick someone in the family.'}), 400
            db.session.add(FitnessQuote(member_name=viewer, text=text, author=sanitize_text(str(data.get('author') or '')).strip()[:80] or None,
                                        shared=to == 'everyone', to_member=to_member))
        db.session.commit()
    mine = FitnessQuote.query.filter_by(member_name=viewer).order_by(FitnessQuote.id.desc()).all()
    return jsonify({'ok': True, 'mine': [{'id': q.id, 'text': q.text, 'by': q.author or '', 'shared': bool(q.shared), 'to': q.to_member or ''} for q in mine],
                    'family': [n for n in _family_names() if n.lower() != viewer.lower()],
                    'ticker': ticker(viewer, _minor(viewer, _profile(viewer)))})


# ---------------------------------------------------------------- details behind each card
def _days(start: date, end: date) -> list[date]:
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]


def _stats(values: list, fmt: str, *, best: str = 'max') -> list[list]:
    vals = [v for v in values if v is not None]
    if not vals:
        return []
    out = [['Average', round(mean(vals), 1), fmt], ['Latest', vals[-1], fmt]]
    out.append(['Best' if best else 'Highest', (max(vals) if best == 'max' else min(vals)), fmt])
    if len(vals) >= 6:
        half = len(vals) // 2
        out.append(['Change', round(mean(vals[half:]) - mean(vals[:half]), 1), fmt + '+'])
    return out


def _conv(kind: str, v, imperial: bool):
    """Metric value -> what this person reads (and the unit word)."""
    if v is None:
        return None, ''
    if kind.endswith('_kg'):
        return (round(v * KG_LB, 1), 'lb') if imperial else (round(v, 1), 'kg')
    if kind in ('distance_m',):
        return (round(v / 1609.34, 2), 'mi') if imperial else (round(v / 1000, 2), 'km')
    if kind == 'water_ml':
        return (round(v / 29.5735), 'oz') if imperial else (round(v), 'ml')
    if kind == 'body_temp_c':
        return (round(v * 9 / 5 + 32, 1), '°F') if imperial else (round(v, 1), '°C')
    spec = fmeas.MEASURES.get(kind)
    return round(v, 1), (spec[1] if spec else '')


ABOUT = {
    'steps': 'Every step your watch and phone counted. For most adults, more daily steps are linked with a healthier heart and longer life, with big benefits from about 7,000 a day and more up to around 10,000.',
    'active': 'Minutes you were really moving (workouts and brisk activity) and the calories that burned on top of your resting burn. Aim for at least 150 minutes a week, about 30 a day.',
    'resting_hr': 'Your heart rate at rest, usually measured while you sleep. Lower generally means a fitter heart. Most adults sit between 60 and 100 bpm; regular exercisers are often in the 50s. Watch the trend, not single days: a sudden jump can mean poor sleep, stress, alcohol or getting sick.',
    'sleep': 'How long you slept each night, and the stages when your watch tracks them. Adults need 7–9 hours. Deep sleep is when your body repairs muscle; REM helps memory and mood. Going to bed and waking at the same times matters almost as much as the total.',
    'protein': 'Protein you logged each day against your target. Protein protects muscle while you lose fat and helps you build it. Spread it over your meals: about a palm-sized serving each time.',
    'eaten': 'Calories you logged each day against your target. Steady days near the target beat perfect days followed by big swings.',
    'carbs': 'Carbohydrates you logged. They fuel hard workouts; whole-food carbs (fruit, oats, potatoes, rice, beans) also bring fiber.',
    'fat': 'Fat you logged. Healthy fats (olive oil, nuts, avocado, fish) matter for hormones and keeping you full.',
    'burn': 'Everything your body burned each day: resting burn (just keeping you alive) plus active calories from moving and workouts.',
    'week': 'Workouts by week, and how this week is going against your plan.',
    'streak': 'Days in a row with a workout or 20+ active minutes. Missing one day is fine: never miss two.',
    'weight': 'Every weigh-in, from the scale or typed in. Weight bounces day to day with water and food, so the trend over weeks is what counts. Losing 0.5–1% of your body weight a week keeps your muscle.',
}
MEASURE_ABOUT = {
    'hrv_ms': 'Heart rate variability: the tiny changes in time between heartbeats. Higher than your own normal usually means you are well recovered; a drop often means stress, poor sleep or getting sick. Compare with yourself, not other people.',
    'spo2_pct': 'Blood oxygen. 95–100% is normal. Watches can read low during sleep or when you move; if it is often under 92%, check with a doctor.',
    'resp_rate': 'Breaths per minute, usually measured during sleep. 12–20 is typical for adults; a rise above your normal can be an early sign of getting sick.',
    'vo2max': 'An estimate of how much oxygen your body can use: the best single number for cardio fitness. It goes up with regular running, cycling and intervals.',
    'lean_mass_kg': 'Everything that isn’t fat: muscle, bone, organs and water. Keeping it up while you lose weight means you are losing fat, not muscle.',
    'muscle_mass_kg': 'Your scale’s estimate of muscle. Strength training and enough protein grow it.',
    'body_water_kg': 'Water in your body (scale estimate). It moves with how much you drink, salt, carbs and training.',
    'bone_mass_kg': 'The scale’s estimate of bone mineral. It changes very slowly; strength training and calcium help keep it.',
    'visceral_fat': 'The scale’s rating of fat around your organs. Lower is better; most scales call 1–12 healthy. It drops with exercise and steady fat loss.',
    'bmi': 'Body mass index (weight for your height). A rough screen only: it can’t tell muscle from fat.',
    'bmr_kcal': 'Resting metabolism measured by your scale: the calories you burn doing nothing.',
    'bp_sys': 'Blood pressure. Under 120/80 is normal; 130/80 or higher on several readings is worth talking to your doctor about.',
    'glucose_mgdl': 'Blood sugar. Fasting 70–99 mg/dL is typical; ask your doctor what your targets should be.',
    'body_temp_c': 'Body temperature. Your normal is what matters; a rise can mean you are getting sick.',
    'water_ml': 'Water you logged in Samsung Health or another app. A good start is about 8 cups a day, more when you sweat.',
    'floors': 'Flights of stairs climbed.',
    'distance_m': 'Distance you walked, ran or rode, from your watch and phone.',
}


def _row_day(d: date) -> str:
    return d.strftime('%a %b %d').replace(' 0', ' ')


def detail(member: str, metric: str, days: int) -> dict | None:
    row = _profile(member)
    minor = _minor(member, row)
    imperial = (row.units if row else 'imperial') != 'metric'
    end = date.today()
    start = end - timedelta(days=days - 1)
    span = _days(start, end)
    day_rows = {d.day: d for d in FitnessDay.query.filter(FitnessDay.member_name == member, FitnessDay.day >= start, FitnessDay.day <= end)}
    out: dict = {'metric': metric, 'days': days, 'sections': [], 'goal': None, 'chart': 'bar', 'stack': None, 'disclaimer': DISCLAIMER}

    def series(fn):
        return [{'day': d.isoformat(), 'value': fn(d)} for d in span]

    if metric == 'steps':
        goal = (row.step_goal if row else None) or 8000
        s = series(lambda d: day_rows[d].steps if d in day_rows and day_rows[d].steps else None)
        vals = [x['value'] for x in s if x['value'] is not None]
        dist = fmeas.series(member, ['distance_m', 'floors'], start, end)
        out.update(title='Steps', icon='👣', unit='steps', series=s, goal=goal, about=ABOUT['steps'], stats=_stats([x['value'] for x in s], 'count'))
        rows = [['Days you hit your goal', f"{sum(1 for v in vals if v >= goal)} of {len(vals)}"], ['Daily goal', f'{goal:,} steps']]
        if vals:
            best_day = max((x for x in s if x['value']), key=lambda x: x['value'])
            rows.append(['Best day', f"{best_day['value']:,} on {_row_day(date.fromisoformat(best_day['day']))}"])
        if dist['distance_m']:
            v, u = _conv('distance_m', sum(x['value'] for x in dist['distance_m']), imperial)
            rows.append(['Distance in this period', f'{v} {u}'])
        if dist['floors']:
            rows.append(['Floors climbed', f"{round(sum(x['value'] for x in dist['floors'])):,}"])
        out['sections'].append({'title': 'Highlights', 'rows': rows})
    elif metric == 'active':
        s = series(lambda d: day_rows[d].active_min if d in day_rows and day_rows[d].active_min is not None else None)
        out.update(title='Active minutes', icon='⏱️', unit='min', series=s, goal=30, about=ABOUT['active'], stats=_stats([x['value'] for x in s], 'count'))
        week = [x['value'] or 0 for x in s[-7:]]
        kcal = [day_rows[d].active_kcal for d in span if d in day_rows and day_rows[d].active_kcal]
        out['sections'].append({'title': 'Highlights', 'rows': [['Last 7 days', f'{sum(week)} min (goal 150)'],
                                                                ['Days with 30+ minutes', f"{sum(1 for x in s if (x['value'] or 0) >= 30)} of {days}"],
                                                                ['Average active calories', f'{round(mean(kcal)):,} kcal a day' if kcal else '–']]})
    elif metric == 'resting_hr':
        s = series(lambda d: day_rows[d].resting_hr if d in day_rows and day_rows[d].resting_hr else None)
        out.update(title='Resting heart rate', icon='❤️', unit='bpm', series=s, chart='line', about=ABOUT['resting_hr'], stats=_stats([x['value'] for x in s], 'count', best='min'))
        hrv = fmeas.series(member, ['hrv_ms'], start, end)['hrv_ms']
        rows = []
        if hrv:
            rows.append(['Heart rate variability (average)', f"{round(mean(x['value'] for x in hrv))} ms"])
        hr_workouts = [w for w in FitnessWorkout.query.filter(FitnessWorkout.member_name == member, FitnessWorkout.avg_hr.isnot(None),
                                                              FitnessWorkout.started_at >= datetime.combine(start, datetime.min.time())).all()]
        if hr_workouts:
            rows.append(['Average heart rate in workouts', f"{round(mean(w.avg_hr for w in hr_workouts))} bpm ({len(hr_workouts)} workouts)"])
            mx = [w.max_hr for w in hr_workouts if w.max_hr]
            if mx:
                rows.append(['Highest in a workout', f'{max(mx)} bpm'])
        if rows:
            out['sections'].append({'title': 'More heart data', 'rows': rows})
    elif metric == 'sleep':
        stages = fmeas.series(member, ['sleep_deep_min', 'sleep_light_min', 'sleep_rem_min', 'sleep_awake_min'], start, end)
        by = {k: {x['day']: x['value'] for x in v} for k, v in stages.items()}
        s = series(lambda d: day_rows[d].sleep_min if d in day_rows and day_rows[d].sleep_min else None)
        out.update(title='Sleep', icon='😴', unit='min', fmt='duration', series=s, goal=420, about=ABOUT['sleep'], stats=_stats([x['value'] for x in s], 'duration'))
        if any(stages.values()):
            out['stack'] = {'labels': ['Deep', 'Light', 'REM', 'Awake'], 'colors': ['#6366f1', '#22d3ee', '#a78bfa', '#f59e0b'],
                            'series': [{'day': d.isoformat(), 'values': [by[k].get(d.isoformat()) or 0 for k in ('sleep_deep_min', 'sleep_light_min', 'sleep_rem_min', 'sleep_awake_min')]} for d in span]}
            avg = lambda k: round(mean(v for v in by[k].values())) if by[k] else None
            hm = lambda m: f'{int(m // 60)}h {int(m % 60)}m' if m is not None else '–'
            out['sections'].append({'title': 'Average night by stage', 'rows': [['🌙 Deep', hm(avg('sleep_deep_min'))], ['☁️ Light', hm(avg('sleep_light_min'))],
                                                                                ['💭 REM', hm(avg('sleep_rem_min'))], ['👀 Awake', hm(avg('sleep_awake_min'))]]})
        nights = [x for x in s if x['value']]
        if nights:
            out['sections'].append({'title': 'Nights', 'rows': [['Nights with 7+ hours', f"{sum(1 for x in nights if x['value'] >= 420)} of {len(nights)}"]]
                                    + [[_row_day(date.fromisoformat(x['day'])), f"{int(x['value'] // 60)}h {int(x['value'] % 60)}m"
                                        + (f" · deep {int(by['sleep_deep_min'].get(x['day'], 0))}m · REM {int(by['sleep_rem_min'].get(x['day'], 0))}m" if by.get('sleep_deep_min', {}).get(x['day']) else '')]
                                       for x in reversed(nights[-10:])]})
    elif metric in ('protein', 'eaten', 'carbs', 'fat'):
        if minor and metric != 'protein':
            return None
        from .fitness_food import day_totals, macro_targets
        key = {'protein': 'protein_g', 'eaten': 'kcal', 'carbs': 'carbs_g', 'fat': 'fat_g'}[metric]
        food = day_totals(member, start, end)
        targets = macro_targets(member)
        hc = {d: getattr(r, 'protein_g' if key == 'protein_g' else 'eaten_kcal', None) for d, r in day_rows.items()} if key in ('protein_g', 'kcal') else {}
        s = series(lambda d: round(food[d][key]) if d in food else (round(hc[d]) if hc.get(d) else None))
        unit = 'kcal' if key == 'kcal' else 'g'
        title = {'protein': 'Protein', 'eaten': 'Calories eaten', 'carbs': 'Carbs', 'fat': 'Fat'}[metric]
        goal = None if minor else targets.get(key)
        out.update(title=title, icon={'protein': '🥩', 'eaten': '🍽️', 'carbs': '🍞', 'fat': '🥑'}[metric], unit=unit, series=s, goal=goal,
                   about=ABOUT[metric], stats=_stats([x['value'] for x in s], 'count'))
        vals = [x['value'] for x in s if x['value'] is not None]
        rows = [['Days logged', f'{len(vals)} of {days}']]
        if goal and vals:
            near = sum(1 for v in vals if (v >= goal * 0.9 if metric == 'protein' else abs(v - goal) <= goal * 0.1))
            rows.append(['Days on target', f'{near} of {len(vals)}'])
        out['sections'].append({'title': 'Highlights', 'rows': rows})
        top: dict = {}
        for e in FoodEntry.query.filter(FoodEntry.member_name == member, FoodEntry.day >= start, FoodEntry.day <= end).all():
            top[e.name] = top.get(e.name, 0) + float(getattr(e, key) or 0)
        best = sorted(top.items(), key=lambda kv: -kv[1])[:6]
        if best and not (minor and key == 'kcal'):
            out['sections'].append({'title': f'Where your {title.lower()} came from', 'rows': [[n, f'{round(v):,} {unit}'] for n, v in best]})
    elif metric == 'burn':
        n = _numbers(member, row)
        bmr = n.get('bmr') or 0
        rest = {d: (day_rows[d].resting_kcal if d in day_rows and day_rows[d].resting_kcal else bmr) for d in span}
        act = {d: (day_rows[d].active_kcal if d in day_rows and day_rows[d].active_kcal else 0) for d in span}
        out.update(title='Calories burned', icon='🔥', unit='kcal', series=series(lambda d: round(rest[d] + act[d])), about=ABOUT['burn'],
                   stats=_stats([round(rest[d] + act[d]) for d in span], 'count'),
                   stack={'labels': ['Resting', 'Active'], 'colors': ['#22d3ee', '#fb923c'],
                          'series': [{'day': d.isoformat(), 'values': [round(rest[d]), round(act[d])]} for d in span]})
        out['sections'].append({'title': 'Your numbers', 'rows': [['Resting burn (BMR)', f"{bmr:,} kcal a day ({n.get('bmr_method') or 'estimate'})"],
                                                                  ['Daily burn (TDEE)', f"{(n.get('tdee') or 0):,} kcal"],
                                                                  ['Average active calories', f"{round(mean(act.values())):,} kcal"]]})
    elif metric in ('week', 'streak'):
        wk = FitnessWorkout.query.filter(FitnessWorkout.member_name == member,
                                         FitnessWorkout.started_at >= datetime.combine(start, datetime.min.time())).order_by(FitnessWorkout.started_at).all()
        per_day: dict = {}
        for w in wk:
            per_day[w.started_at.date()] = per_day.get(w.started_at.date(), 0) + (w.duration_min or 0)
        if metric == 'streak':
            active = {d for d in span if per_day.get(d) or (d in day_rows and (day_rows[d].active_min or 0) >= 20)}
            out.update(title='Streak', icon='⭐', unit='days', series=series(lambda d: 1 if d in active else 0), about=ABOUT['streak'],
                       stats=[['Current streak', _streak(member), 'count'], ['Active days', len(active), 'count']], fmt='onoff')
        else:
            goal = (row.days_per_week if row else None) or 3
            weeks: dict = {}
            for w in wk:
                monday = w.started_at.date() - timedelta(days=w.started_at.weekday())
                weeks.setdefault(monday, set()).add(w.started_at.date())
            out.update(title='Workouts', icon='🏆', unit='min', series=series(lambda d: per_day.get(d) or None), about=ABOUT['week'],
                       stats=[['Workouts', len(wk), 'count'], ['Minutes', sum(per_day.values()), 'count'], ['Weekly goal', goal, 'count']])
            out['sections'].append({'title': 'Days trained per week', 'rows': [[f'Week of {m.strftime("%b %d").replace(" 0", " ")}', f'{len(v)} of {goal} days']
                                                                               for m, v in sorted(weeks.items(), reverse=True)][:8]})
        kinds: dict = {}
        for w in wk:
            kinds[w.kind] = kinds.get(w.kind, 0) + 1
        if kinds:
            out['sections'].append({'title': 'What you did', 'rows': [[k.title(), f'{v} workouts'] for k, v in sorted(kinds.items(), key=lambda kv: -kv[1])]})
    elif metric == 'weight':
        if minor:
            return None
        rows = {}
        for w in FitnessWeight.query.filter(FitnessWeight.member_name == member, FitnessWeight.day >= start).order_by(FitnessWeight.day):
            if w.day not in rows or w.source == 'manual':
                rows[w.day] = (w.kg, w.body_fat)
        s = [{'day': d.isoformat(), 'value': _conv('weight_kg', kg, imperial)[0]} for d, (kg, _bf) in sorted(rows.items())]
        unit = 'lb' if imperial else 'kg'
        goal = _conv('weight_kg', row.goal_weight_kg, imperial)[0] if row and row.goal_weight_kg else None
        out.update(title='Weight', icon='⚖️', unit=unit, series=s, chart='line', goal=goal, about=ABOUT['weight'],
                   stats=_stats([x['value'] for x in s], 'count', best='min'))
        info = []
        if len(s) >= 2:
            span_d = max(1, (date.fromisoformat(s[-1]['day']) - date.fromisoformat(s[0]['day'])).days)
            rate = (s[-1]['value'] - s[0]['value']) / span_d * 7
            info.append(['Rate', f"{rate:+.1f} {unit} a week"])
            if goal and rate < 0 and s[-1]['value'] > goal:
                weeks_left = (s[-1]['value'] - goal) / -rate
                info.append(['At this pace you reach your goal', (date.today() + timedelta(weeks=weeks_left)).strftime('around %b %d, %Y').replace(' 0', ' ')])
        fats = [(d, bf) for d, (_kg, bf) in sorted(rows.items()) if bf]
        if fats:
            info.append(['Body fat', f"{fats[0][1]:.1f}% → {fats[-1][1]:.1f}%"])
        info.append(['Weigh-ins', str(len(s))])
        out['sections'].append({'title': 'Trend', 'rows': info})
    elif metric.startswith('m:'):
        kind = metric[2:]
        if kind not in fmeas.MEASURES or (minor and fmeas.MEASURES[kind][5] == 'body'):
            return None
        pts = fmeas.series(member, [kind] + (['bp_dia'] if kind == 'bp_sys' else []), start, end)
        label, unit = fmeas.MEASURES[kind][0], _conv(kind, 1, imperial)[1]
        s = [{'day': x['day'], 'value': _conv(kind, x['value'], imperial)[0]} for x in pts[kind]]
        dur = kind.startswith('sleep_')
        out.update(title=label, icon='📈', unit=unit, series=s, chart='line' if fmeas.MEASURES[kind][4] != 'sum' else 'bar', fmt='duration' if dur else None,
                   about=MEASURE_ABOUT.get(kind, ''), stats=_stats([x['value'] for x in s], 'duration' if dur else 'count'))
        if kind == 'bp_sys' and pts.get('bp_dia'):
            dia = {x['day']: x['value'] for x in pts['bp_dia']}
            out['sections'].append({'title': 'Readings', 'rows': [[_row_day(date.fromisoformat(x['day'])), f"{round(x['value'])}/{round(dia.get(x['day'], 0))} mmHg"]
                                                                  for x in reversed(pts[kind][-10:])]})
    elif metric.startswith('workout:'):
        w = FitnessWorkout.query.filter_by(id=int(_num(metric[8:], 1, 1e12) or 0), member_name=member).first()
        if not w:
            return None
        sets = json.loads(w.sets_json or '[]')
        rows = [['When', w.started_at.strftime('%A %b %d, %I:%M %p').replace(' 0', ' ')], ['Time', f'{w.duration_min} min'],
                ['Calories', f'{round(w.calories or 0):,} kcal']]
        if w.distance_m:
            v, u = _conv('distance_m', w.distance_m, imperial)
            rows.append(['Distance', f'{v} {u}'])
            if w.duration_min:
                pace = w.duration_min / v if v else 0
                rows.append(['Pace', f"{int(pace)}:{int((pace % 1) * 60):02d} per {u}"])
        if w.avg_hr:
            rows.append(['Heart rate', f"{w.avg_hr} bpm average" + (f', {w.max_hr} max' if w.max_hr else '')])
        if w.steps:
            rows.append(['Steps', f'{w.steps:,}'])
        if w.rpe:
            rows.append(['How hard it felt', f'{w.rpe}/10'])
        if w.notes:
            rows.append(['Notes', w.notes])
        rows.append(['From', {'watch': 'Galaxy Watch', 'manual': 'logged in Home Hub', 'coach': 'Coach Mavae plan'}.get(w.source, w.source)])
        out.update(title=w.title or 'Workout', icon='🏋️', unit='', series=[], stats=[], about='')
        out['sections'].append({'title': 'Workout', 'rows': rows})
        if sets:
            out['sections'].append({'title': 'Sets', 'rows': [[s.get('exercise') or 'Set', ' × '.join(filter(None, [
                f"{_conv('weight_kg', s['weight_kg'], imperial)[0]} {'lb' if imperial else 'kg'}" if s.get('weight_kg') else '', f"{s['reps']} reps" if s.get('reps') else '']))] for s in sets][:60]})
    elif metric.startswith('howto:'):
        from ..models import FitnessExercise
        from ..services import exercise_library
        name = metric[6:].strip()[:120]
        if not name:
            return None
        hit = next((h for h in exercise_library.search(name, 5) if h.get('id')), None)
        ex = db.session.get(FitnessExercise, hit['id']) if hit else None
        media = {'image': f'/fitness/exercise-image/{ex.id}' if ex and ex.image_file else '', 'video': (ex.video_url or '') if ex else ''}
        rows = []
        if ex:
            if ex.muscles:
                rows.append(['Main muscles', ex.muscles])
            if ex.muscles_secondary:
                rows.append(['Also works', ex.muscles_secondary])
            if ex.equipment:
                rows.append(['Equipment', ex.equipment])
            if ex.name.lower() != name.lower():
                rows.append(['Closest match in the library', ex.name])
        # Everything plays here (no links out): it has to work with a TV remote too.
        from ..services import exercise_howto
        from ..services import training as tr
        how = exercise_howto.howto(name) or (exercise_howto.howto(ex.name) if ex else None)
        cues = tr.cues_for(name)[1]
        media['frames'] = how['frames'] if how else []
        # A YouTube form video, played right here (found once, then saved for everyone).
        from ..permissions import is_admin_name
        from ..services import howto_video
        media['youtube'] = howto_video.video_for(name)
        media['youtube_name'] = name
        status = howto_video.key_status()
        media['youtube_admin'] = is_admin_name(_viewer())
        media['youtube_setup'] = not media['youtube'] and not status['configured'] and not status['piped'] and media['youtube_admin']
        steps = (how or {}).get('steps') or []
        credits = [c for c in [f"Exercise library from wger.de ({ex.license or 'CC-BY-SA 4.0'})" if ex and (ex.video_url or ex.image_file) else '',
                               how['credit'] if how else ''] if c]
        out.update(title=name, icon='🎥', unit='', series=[], stats=[], media=media, steps=steps, cues=cues,
                   about=(ex.description if ex and ex.description and not steps else '' if steps else
                          "No demo for this one yet. Follow the form cues, start light and move slowly until it feels natural, or ask Coach Mavae for a walkthrough."),
                   links=[],
                   say=' '.join([f'{name}.'] + [f'Step {i + 1}. {t}' for i, t in enumerate(steps[:6])] + (['Remember:'] + cues if cues else [])),
                   ask=f'How do I do {name} with good form? Any easier or harder versions?',
                   credit=' · '.join(credits),
                   disclaimer='Stop if anything hurts (sharp pain, not effort). Ask Coach Mavae for an easier version.')
        if rows:
            out['sections'].append({'title': 'About this exercise', 'rows': rows})
        return out
    elif metric.startswith('goal:'):
        g = FitnessGoal.query.filter_by(id=int(_num(metric[5:], 1, 1e12) or 0), member_name=member).first()
        if not g:
            return None
        gj = _goal_json(g)
        rows = [['Status', gj['status'] or ('Done ✅' if gj['done'] else 'In progress')], ['Progress', f"{round(gj['progress'] * 100)}%"]]
        for label, k in (('Started at', 'start'), ('Now', 'current'), ('Target', 'target')):
            if gj[k] is not None:
                rows.append([label, f"{gj[k]:g} {gj['unit'] or ''}".strip()])
        if gj['due']:
            rows.append(['Due', date.fromisoformat(gj['due']).strftime('%b %d, %Y').replace(' 0', ' ')])
        out.update(title=g.title, icon='🎯', unit='', series=[], stats=[], about='Ask Coach Mavae to adjust this goal or build a plan for it.')
        out['sections'].append({'title': 'Goal', 'rows': rows})
    else:
        return None
    out.setdefault('fmt', None)
    return out


@main_bp.route('/api/fitness/detail')
def api_fitness_detail():
    member, denied = _whose(request.args.get('member'))
    if denied:
        return denied
    days = int(_num(request.args.get('days'), 7, 365) or 30)
    data = detail(member, sanitize_text(request.args.get('metric') or '')[:160], days)
    if data is None:
        return jsonify({'ok': False, 'error': 'Nothing more to show for that yet.'}), 404
    return jsonify({'ok': True} | data)
