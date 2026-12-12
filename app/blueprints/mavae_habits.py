"""Mavae's routines: what she has noticed each person asks about, offered at the right time.

GET  /api/mavae/habits                 what she has noticed about you
GET  /api/mavae/habits/offer           a routine to offer right now, or {offer: null}
POST /api/mavae/habits/<id>/forget     forget one (she won't learn it again)
POST /api/mavae/habits/forget          forget everything she has noticed about you
"""
from flask import current_app, jsonify, session

from . import main_bp


def _member():
    return (session.get('current_member') or '').strip()


def _zone():
    from ..services.mavae_home_facts import _zone as zone
    return zone()


@main_bp.route('/api/mavae/habits', methods=['GET'])
def api_mavae_habits():
    member = _member()
    if not member:
        return jsonify({'ok': False, 'error': 'Sign in first.'}), 401
    from ..services import mavae_habits
    habits = mavae_habits.refresh(member, _zone())
    return jsonify({'ok': True, 'habits': [mavae_habits.describe(h) for h in sorted(habits, key=lambda h: h.minute)]})


@main_bp.route('/api/mavae/habits/offer', methods=['GET'])
def api_mavae_habits_offer():
    member = _member()
    if not member:
        return jsonify({'ok': False, 'error': 'Sign in first.'}), 401
    from ..services import mavae_habits
    from ..services.mavae_home_facts import _is_child
    try:
        found = mavae_habits.offer(member, _zone(), is_child=_is_child(member))
    except Exception:
        current_app.logger.warning('Mavae routines: offer failed', exc_info=True)
        found = None
    return jsonify({'ok': True, 'offer': found})


@main_bp.route('/api/mavae/habits/<int:habit_id>/forget', methods=['POST'])
def api_mavae_habit_forget(habit_id):
    member = _member()
    if not member:
        return jsonify({'ok': False, 'error': 'Sign in first.'}), 401
    from ..services import mavae_habits
    return jsonify({'ok': True, 'forgot': mavae_habits.forget(member, habit_id)})


@main_bp.route('/api/mavae/habits/forget', methods=['POST'])
def api_mavae_habits_forget_all():
    member = _member()
    if not member:
        return jsonify({'ok': False, 'error': 'Sign in first.'}), 401
    from ..services import mavae_habits
    return jsonify({'ok': True, 'forgot': mavae_habits.forget(member)})
