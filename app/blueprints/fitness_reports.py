"""Fitness reports: everything a personal trainer wants at a glance (body, training, food,
vitals, goals), as a page you can print to PDF, a private link that expires, and an
optional weekly email to the trainer."""
from __future__ import annotations

import hashlib
import json
import secrets
import threading
import time
from collections import Counter
from datetime import date, datetime, timedelta
from statistics import mean

from flask import current_app, jsonify, render_template, request

from . import main_bp
from .. import db
from ..models import (FitnessDay, FitnessGoal, FitnessProfile, FitnessReportShare, FitnessWeight, FitnessWorkout, FoodEntry)
from ..security import sanitize_text
from ..services import fitness_math as fm
from ..services import fitness_measures as fmeas
from .fitness import _goal_json, _minor, _num, _numbers, _parq, _plan, _profile, _public_base, _viewer, _whose

PERIODS = (7, 14, 30, 60, 90)
KG_LB = 2.20462


def _cipher():
    from .communication import _chat_cipher
    return _chat_cipher()


def _avg(values):
    values = [v for v in values if v is not None]
    return round(mean(values), 1) if values else None


# ---------------------------------------------------------------- the report itself
def build_report(member: str, days: int = 30, *, include_food: bool = True, include_health: bool = True) -> dict:
    """Everything on the report, in metric (the page shows the person's own units)."""
    from .fitness_food import macro_targets
    end = date.today()
    start = end - timedelta(days=days - 1)
    row = _profile(member) or FitnessProfile(member_name=member)
    minor = _minor(member, row)
    nums = _numbers(member, row)
    age = fm.age_on(row.birth_date) if row.birth_date else None

    # body
    weights = {}
    for w in FitnessWeight.query.filter(FitnessWeight.member_name == member, FitnessWeight.day >= start, FitnessWeight.day <= end).order_by(FitnessWeight.day):
        if w.day not in weights or w.source == 'manual':
            weights[w.day] = (w.kg, w.body_fat)
    wseries = [{'day': d.isoformat(), 'kg': round(kg, 2), 'body_fat': bf} for d, (kg, bf) in sorted(weights.items())] if not minor else []
    body = {'weights': wseries}
    if len(wseries) >= 2:
        span_days = max(1, (date.fromisoformat(wseries[-1]['day']) - date.fromisoformat(wseries[0]['day'])).days)
        change = wseries[-1]['kg'] - wseries[0]['kg']
        body.update(start_kg=wseries[0]['kg'], end_kg=wseries[-1]['kg'], change_kg=round(change, 2), per_week_kg=round(change / span_days * 7, 2))
    elif wseries:
        body.update(start_kg=wseries[0]['kg'], end_kg=wseries[0]['kg'], change_kg=0, per_week_kg=None)
    fats = [w['body_fat'] for w in wseries if w.get('body_fat')]
    if fats:
        body.update(body_fat_start=fats[0], body_fat_end=fats[-1])
    comp_kinds = ['lean_mass_kg', 'muscle_mass_kg', 'body_water_kg', 'bone_mass_kg', 'visceral_fat', 'bmi', 'bmr_kcal']
    comp = fmeas.series(member, comp_kinds, start, end)
    body['composition'] = [] if minor else [
        {'kind': k, 'label': fmeas.MEASURES[k][0], 'unit': fmeas.MEASURES[k][1], 'start': v[0]['value'], 'end': v[-1]['value'],
         'change': round(v[-1]['value'] - v[0]['value'], 2), 'series': v} for k, v in comp.items() if v]

    # training
    workouts = (FitnessWorkout.query.filter(FitnessWorkout.member_name == member,
                                            FitnessWorkout.started_at >= datetime.combine(start, datetime.min.time()),
                                            FitnessWorkout.started_at < datetime.combine(end + timedelta(days=1), datetime.min.time()))
                .order_by(FitnessWorkout.started_at.desc()).all())
    wk_rows = []
    lifts: dict = {}
    for w in workouts:
        sets = json.loads(w.sets_json or '[]')
        for s in sets:
            name = (s.get('exercise') or '').strip()
            if name and s.get('weight_kg'):
                best = lifts.get(name)
                if not best or s['weight_kg'] > best['kg'] or (s['weight_kg'] == best['kg'] and (s.get('reps') or 0) > (best['reps'] or 0)):
                    lifts[name] = {'kg': s['weight_kg'], 'reps': s.get('reps'), 'day': w.started_at.date().isoformat()}
        wk_rows.append({'day': w.started_at.date().isoformat(), 'time': w.started_at.strftime('%H:%M'), 'title': w.title, 'kind': w.kind,
                        'source': w.source, 'minutes': w.duration_min, 'kcal': round(w.calories or 0), 'avg_hr': w.avg_hr, 'max_hr': w.max_hr,
                        'distance_m': w.distance_m, 'rpe': w.rpe, 'sets': len(sets), 'notes': w.notes or ''})
    weeks = max(1, days / 7)
    by_kind = Counter(w.kind for w in workouts)
    training = {
        'count': len(workouts), 'minutes': sum(w.duration_min or 0 for w in workouts), 'kcal': round(sum(w.calories or 0 for w in workouts)),
        'per_week': round(len(workouts) / weeks, 1), 'planned_per_week': row.days_per_week or 3,
        'kinds': [{'kind': k, 'count': n} for k, n in by_kind.most_common()], 'workouts': wk_rows,
        'best_lifts': [{'exercise': k} | v for k, v in sorted(lifts.items(), key=lambda kv: -kv[1]['kg'])][:12],
        'avg_rpe': _avg([w.rpe for w in workouts]),
    }
    plan = _plan(member, 'training')
    training['plan'] = {'title': plan.title, 'phase': plan.phase, 'weeks': plan.weeks,
                        'starts_on': plan.starts_on.isoformat() if plan.starts_on else None} if plan else None

    # daily activity and recovery
    day_rows = FitnessDay.query.filter(FitnessDay.member_name == member, FitnessDay.day >= start, FitnessDay.day <= end).order_by(FitnessDay.day).all()
    vit = fmeas.series(member, ['hrv_ms', 'spo2_pct', 'resp_rate', 'vo2max', 'bp_sys', 'bp_dia', 'glucose_mgdl', 'sleep_deep_min',
                                'sleep_rem_min', 'water_ml', 'floors', 'distance_m'], start, end)
    rhr = [(d.day, d.resting_hr) for d in day_rows if d.resting_hr]
    activity = {
        'days': [{'day': d.day.isoformat(), 'steps': d.steps, 'active_kcal': round(d.active_kcal) if d.active_kcal else None,
                  'active_min': d.active_min, 'resting_hr': d.resting_hr, 'sleep_min': d.sleep_min} for d in day_rows],
        'avg_steps': _avg([d.steps for d in day_rows]), 'avg_active_kcal': _avg([d.active_kcal for d in day_rows]),
        'avg_sleep_min': _avg([d.sleep_min for d in day_rows]), 'avg_resting_hr': _avg([d.resting_hr for d in day_rows]),
        'resting_hr_start': rhr[0][1] if rhr else None, 'resting_hr_end': rhr[-1][1] if rhr else None,
        'step_goal': row.step_goal or 8000,
        'vitals': {k: {'label': fmeas.MEASURES[k][0], 'unit': fmeas.MEASURES[k][1], 'avg': _avg([x['value'] for x in v]),
                       'latest': v[-1]['value'], 'series': v} for k, v in vit.items() if v},
    }

    # food
    food = None
    if include_food:
        entries = FoodEntry.query.filter(FoodEntry.member_name == member, FoodEntry.day >= start, FoodEntry.day <= end).all()
        per_day: dict = {}
        for e in entries:
            t = per_day.setdefault(e.day, {'kcal': 0.0, 'protein_g': 0.0, 'carbs_g': 0.0, 'fat_g': 0.0, 'fiber_g': 0.0, 'items': 0})
            for k in ('kcal', 'protein_g', 'carbs_g', 'fat_g', 'fiber_g'):
                t[k] += float(getattr(e, k) or 0)
            t['items'] += 1
        targets = macro_targets(member)
        logged = sorted(per_day.items())
        on_target = sum(1 for _, t in logged if targets.get('kcal') and abs(t['kcal'] - targets['kcal']) <= targets['kcal'] * 0.1)
        protein_hit = sum(1 for _, t in logged if targets.get('protein_g') and t['protein_g'] >= targets['protein_g'] * 0.9)
        top = Counter(e.name for e in entries).most_common(10)
        food = {
            'targets': targets, 'days_logged': len(logged), 'period_days': days,
            'avg': {k: _avg([t[k] for _, t in logged]) for k in ('kcal', 'protein_g', 'carbs_g', 'fat_g', 'fiber_g')},
            'on_target_days': on_target, 'protein_days': protein_hit,
            'daily': [{'day': d.isoformat()} | {k: round(v) for k, v in t.items()} for d, t in logged],
            'top_foods': [{'name': n, 'times': c} for n, c in top],
            'by_meal': {m: round(sum(e.kcal or 0 for e in entries if e.meal == m) / max(1, len(logged))) for m in ('breakfast', 'lunch', 'dinner', 'snack')},
            'minor': minor,
        }
        if minor:     # kids: what they eat, never calorie maths
            food.update(targets={}, avg={}, on_target_days=None, daily=[{'day': x['day'], 'items': x['items']} for x in food['daily']], by_meal={})

    goals = [_goal_json(g) for g in FitnessGoal.query.filter_by(member_name=member).order_by(FitnessGoal.done, FitnessGoal.id).all()]
    person = {
        'name': member, 'age': age, 'sex': row.sex, 'height_cm': row.height_cm, 'units': row.units or 'imperial', 'minor': minor,
        'goal': fm.GOAL_LABELS.get(row.goal or 'health', row.goal), 'goal_weight_kg': None if minor else row.goal_weight_kg,
        'goal_date': row.goal_date.isoformat() if row.goal_date else None, 'sport': row.sport or '', 'experience': row.experience,
        'days_per_week': row.days_per_week, 'session_minutes': row.session_minutes, 'equipment': row.equipment or '',
        'bmr': nums.get('bmr'), 'tdee': nums.get('tdee'), 'target_kcal': None if minor else nums.get('target_kcal'),
        'protein_g': None if minor else nums.get('protein_g'), 'diet': row.diet, 'allergies': row.allergies or '',
    }
    health = None
    if include_health:
        parq = _parq(row)
        health = {'injuries': row.injuries or '', 'conditions': row.conditions or '',
                  'screening_flags': sum(1 for v in parq.values() if v), 'screening_answered': bool(parq)}
    report = {'person': person, 'period': {'start': start.isoformat(), 'end': end.isoformat(), 'days': days}, 'body': body,
              'training': training, 'activity': activity, 'food': food, 'goals': goals, 'health': health,
              'generated_at': datetime.now().strftime('%b %d, %Y %I:%M %p').replace(' 0', ' ')}
    report['highlights'] = highlights(report)
    return report


def highlights(r: dict) -> list[str]:
    """The few lines a trainer reads first."""
    imp = r['person']['units'] != 'metric'
    w = lambda kg: f'{abs(kg) * KG_LB:.1f} lb' if imp else f'{abs(kg):.1f} kg'
    out = []
    b, t, a, f = r['body'], r['training'], r['activity'], r['food']
    if b.get('change_kg') is not None and len(b.get('weights') or []) >= 2:
        verb = 'Down' if b['change_kg'] < 0 else 'Up' if b['change_kg'] > 0 else 'Holding at'
        rate = f" ({w(b['per_week_kg'])}/week)" if b.get('per_week_kg') else ''
        out.append(f"{verb} {w(b['change_kg'])} over {r['period']['days']} days{rate}." if b['change_kg'] else f"Weight steady at {w(b['end_kg'])}.")
    if b.get('body_fat_start') and b.get('body_fat_end') and b['body_fat_start'] != b['body_fat_end']:
        out.append(f"Body fat {b['body_fat_start']:.1f}% → {b['body_fat_end']:.1f}%.")
    for c in b.get('composition') or []:
        if c['kind'] in ('lean_mass_kg', 'muscle_mass_kg') and c['change']:
            out.append(f"{c['label']} {'+' if c['change'] > 0 else '−'}{w(c['change'])}.")
    out.append(f"{t['count']} workouts ({t['per_week']}/week, plan: {t['planned_per_week']}), {t['minutes']:,} minutes"
               + (f", average effort {t['avg_rpe']}/10." if t.get('avg_rpe') else '.'))
    if a.get('avg_steps'):
        out.append(f"Averaging {round(a['avg_steps']):,} steps a day (goal {a['step_goal']:,}).")
    if a.get('resting_hr_start') and a.get('resting_hr_end') and a['resting_hr_start'] != a['resting_hr_end']:
        out.append(f"Resting heart rate {a['resting_hr_start']} → {a['resting_hr_end']} bpm.")
    if a.get('avg_sleep_min'):
        out.append(f"Sleeping {int(a['avg_sleep_min'] // 60)}h {int(a['avg_sleep_min'] % 60)}m a night on average.")
    if f and f.get('days_logged') and not f.get('minor'):
        tg = f.get('targets') or {}
        line = f"Food logged {f['days_logged']} of {f['period_days']} days"
        if f['avg'].get('kcal') and tg.get('kcal'):
            line += f", averaging {round(f['avg']['kcal']):,} kcal (target {tg['kcal']:,}) and {round(f['avg']['protein_g'] or 0)} g protein (target {tg.get('protein_g') or '–'})"
        out.append(line + '.')
    return out


# ---------------------------------------------------------------- pages
@main_bp.route('/fitness/report')
def fitness_report_page():
    member, denied = _whose(request.args.get('member'))
    if denied:
        return ('Not allowed', 403)
    days = int(_num(request.args.get('days'), 7, 365) or 30)
    return render_template('fitness_report.html', r=build_report(member, days), shared=False, periods=PERIODS, member=member,
                           report_json=None)


@main_bp.route('/r/<token>')
def fitness_report_shared(token: str):
    share = _share_for(token)
    if not share:
        return render_template('fitness_report.html', r=None, shared=True, periods=PERIODS, member='', report_json=None), 404
    share.views = (share.views or 0) + 1
    share.last_viewed = datetime.utcnow()
    db.session.commit()
    resp = current_app.make_response(render_template(
        'fitness_report.html', r=build_report(share.member_name, share.days or 30, include_food=share.include_food, include_health=share.include_health),
        shared=True, periods=PERIODS, member=share.member_name, label=share.label or '', report_json=None))
    resp.headers['Cache-Control'] = 'no-store'
    resp.headers['Referrer-Policy'] = 'no-referrer'
    resp.headers['X-Robots-Tag'] = 'noindex'
    return resp


def _share_for(token: str) -> FitnessReportShare | None:
    if not token or len(token) > 100:
        return None
    s = FitnessReportShare.query.filter_by(token_hash=hashlib.sha256(token.encode()).hexdigest()).first()
    if not s or s.revoked or (s.expires_at and s.expires_at < datetime.utcnow()):
        return None
    return s


# ---------------------------------------------------------------- share links and weekly email
def _share_json(s: FitnessReportShare) -> dict:
    return {'id': s.id, 'label': s.label or '', 'email': s.email or '', 'days': s.days, 'weekly': bool(s.weekly),
            'include_food': bool(s.include_food), 'include_health': bool(s.include_health),
            'expires_at': s.expires_at.isoformat() + 'Z' if s.expires_at else None, 'views': s.views or 0,
            'last_viewed': s.last_viewed.isoformat() + 'Z' if s.last_viewed else None,
            'last_sent': s.last_sent.isoformat() + 'Z' if s.last_sent else None,
            'active': not s.revoked and (not s.expires_at or s.expires_at > datetime.utcnow())}


def _link(s: FitnessReportShare) -> str:
    try:
        token = _cipher().decrypt(s.token_enc.encode()).decode()
    except Exception:
        return ''
    return f"{(s.base_url or '').rstrip('/')}/r/{token}"


def send_report_email(s: FitnessReportShare) -> bool:
    from ..services.notification_service import send_html_email
    link = _link(s)
    if not link or not s.email:
        return False
    r = build_report(s.member_name, s.days or 30, include_food=s.include_food, include_health=s.include_health)
    first = s.member_name.split(' ')[0]
    lines = '\n'.join(f'• {h}' for h in r['highlights'])
    text = (f"Hi{(' ' + s.label) if s.label else ''},\n\nHere is {first}'s fitness report for the last {r['period']['days']} days.\n\n"
            f"{lines}\n\nFull report (training, food, body and vitals): {link}\n\nSent from {first}'s Home Hub. Reply to {first} to stop these emails.")
    html = (f"<p>Hi{(' ' + s.label) if s.label else ''},</p><p>Here is <b>{first}</b>'s fitness report for the last {r['period']['days']} days.</p>"
            f"<ul>{''.join(f'<li>{h}</li>' for h in r['highlights'])}</ul>"
            f"<p><a href=\"{link}\" style=\"background:#65a30d;color:#fff;padding:10px 16px;border-radius:8px;text-decoration:none;font-weight:bold\">Open the full report</a></p>"
            f"<p style=\"color:#64748b;font-size:12px\">Sent from {first}'s Home Hub.</p>")
    ok = send_html_email(s.email, f"{first}'s weekly fitness report", text, html)
    if ok:
        s.last_sent = datetime.utcnow()
    return ok


@main_bp.route('/api/fitness/reports', methods=['GET', 'POST'])
def api_fitness_reports():
    data = request.get_json(silent=True) or {}
    member, denied = _whose(data.get('member') or request.args.get('member'))
    if denied:
        return denied
    extra = {}
    if request.method == 'POST':
        action = data.get('action')
        share = FitnessReportShare.query.filter_by(id=int(_num(data.get('id'), 1, 1e12) or 0), member_name=member).first() if data.get('id') else None
        if action == 'create':
            token = secrets.token_urlsafe(24)
            email = sanitize_text(str(data.get('email') or '')).strip()[:200]
            if email and ('@' not in email or ' ' in email):
                return jsonify({'ok': False, 'error': 'That email address doesn\'t look right.'}), 400
            expires = int(_num(data.get('expires_days'), 0, 3650) or 0)
            share = FitnessReportShare(member_name=member, token_hash=hashlib.sha256(token.encode()).hexdigest(),
                                       token_enc=_cipher().encrypt(token.encode()).decode(),
                                       label=sanitize_text(str(data.get('label') or '')).strip()[:120], email=email or None,
                                       days=int(_num(data.get('days'), 7, 365) or 30), include_food=data.get('include_food', True) is not False,
                                       include_health=data.get('include_health', True) is not False, weekly=bool(data.get('weekly')) and bool(email),
                                       base_url=_public_base(data.get('origin')), created_by=_viewer(),
                                       expires_at=datetime.utcnow() + timedelta(days=expires) if expires else None)
            db.session.add(share)
            db.session.commit()
            extra = {'link': f"{share.base_url}/r/{token}", 'share': _share_json(share)}
            if share.email and data.get('send_now'):
                extra['sent'] = send_report_email(share)
                db.session.commit()
        elif share and action == 'revoke':
            share.revoked = True
            db.session.commit()
        elif share and action == 'send':
            if not send_report_email(share):
                return jsonify({'ok': False, 'error': "The email didn't go out. Check that email (SMTP) is set up in Settings."}), 400
            db.session.commit()
            extra = {'sent': True}
        elif share and action == 'weekly':
            share.weekly = bool(data.get('on')) and bool(share.email)
            db.session.commit()
        elif share and action == 'link':
            extra = {'link': _link(share)}
        elif action:
            return jsonify({'ok': False, 'error': 'Unknown action'}), 400
    shares = FitnessReportShare.query.filter_by(member_name=member).order_by(FitnessReportShare.id.desc()).limit(30).all()
    return jsonify({'ok': True, 'member': member, 'shares': [_share_json(s) for s in shares]} | extra)


def send_due_reports(app) -> int:
    """Weekly emails that are due (run by the background loop)."""
    sent = 0
    with app.app_context():
        week_ago = datetime.utcnow() - timedelta(days=7)
        for s in FitnessReportShare.query.filter_by(weekly=True, revoked=False).all():
            if s.expires_at and s.expires_at < datetime.utcnow():
                continue
            if s.last_sent and s.last_sent > week_ago:
                continue
            try:
                if send_report_email(s):
                    sent += 1
            except Exception:
                app.logger.warning('weekly fitness report failed', exc_info=True)
        db.session.commit()
    return sent


_started = False


def start_weekly_reports(app) -> None:
    global _started
    if _started or app.config.get('TESTING'):
        return
    _started = True

    def loop():
        time.sleep(120)
        while True:
            try:
                send_due_reports(app)
            except Exception as err:
                print(f'[FITNESS REPORTS] {err}')
            time.sleep(3600)
    threading.Thread(target=loop, name='fitness-weekly-reports', daemon=True).start()


@main_bp.record_once
def _start(state):
    start_weekly_reports(state.app)
