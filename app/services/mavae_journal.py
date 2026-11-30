"""Mavae's journal (Home Hub side).

What people do in Home Hub (shopping, chores, memos, stars, calendar,
reminders, meals) is sent to MILLITOP's dashboard, which keeps one journal
per household together with what the family watches in MILLITOP TV. Mavae
uses it to notice routines and suggest them for approval.

Only the action, who did it, a short title and when are sent. Never
messages, money, photos, cameras, passwords or PINs. Sending happens in the
background in small batches, so it never slows Home Hub down; if MILLITOP
can't be reached the entries wait (up to 500) and are tried again.
"""
from __future__ import annotations

import collections
import re
import threading
import time
from datetime import datetime, timezone

import requests
from flask import request, session

# (method, Flask rule) -> journal kind
RULES: dict[tuple[str, str], str] = {
    ('POST', '/api/shopping/items'): 'shopping.add',
    ('PUT', '/api/shopping/<int:item_id>'): 'shopping.update',
    ('DELETE', '/api/shopping/items/<int:item_id>'): 'shopping.remove',
    ('POST', '/api/chores'): 'chore.add',
    ('POST', '/api/chores/<int:chore_id>/claim'): 'chore.claim',
    ('POST', '/api/chores/<int:chore_id>/done'): 'chore.done',
    ('PUT', '/api/chores/<int:chore_id>'): 'chore.update',
    ('POST', '/api/home-screen/memos'): 'memo.add',
    ('POST', '/api/home-screen/memos/<int:memo_id>/ack'): 'memo.ack',
    ('POST', '/api/home-screen/memos/<int:memo_id>/done'): 'memo.done',
    ('POST', '/api/gold-stars/awards'): 'star.give',
    ('POST', '/api/gold-stars/poster/add'): 'star.poster',
    ('POST', '/api/gold-stars/requests'): 'star.reward',
    ('POST', '/api/calendar/events'): 'calendar.add',
    ('PUT', '/api/calendar/events/<int:event_id>'): 'calendar.update',
    ('DELETE', '/api/calendar/events/<int:event_id>'): 'calendar.remove',
    ('POST', '/api/reminders'): 'reminder.add',
    ('POST', '/api/meal-planner/entries'): 'meal.add',
}
TITLE_FIELDS = ('name', 'title', 'item', 'text', 'content', 'reason', 'description', 'note')
FOR_FIELDS = ('kid', 'kid_name', 'member', 'member_name', 'assigned_to', 'assignee', 'recipient', 'for')
SECRET = re.compile(r'pass|pin|token|secret|card|key', re.I)

_queue: collections.deque = collections.deque(maxlen=500)
_lock = threading.Lock()
_who_cache: dict = {'until': 0.0, 'value': None}
_started = False


def _clip(value, limit: int) -> str:
    text = re.sub(r'\s+', ' ', str(value or '')).strip()
    return text[:limit].strip()


def build_event(method: str, rule: str, body, view_args: dict | None, member: str, via_mavae: bool = False) -> dict | None:
    kind = RULES.get((method.upper(), rule or ''))
    if not kind:
        return None
    body = body if isinstance(body, dict) else {}
    title = ''
    for field in TITLE_FIELDS:
        if isinstance(body.get(field), str) and body[field].strip():
            title = _clip(body[field], 200)
            break
    details: dict = {}
    for field in FOR_FIELDS:
        value = body.get(field)
        if isinstance(value, str) and value.strip():
            details['for'] = _clip(value, 80)
            break
    for key, value in (view_args or {}).items():
        if isinstance(value, int) and not SECRET.search(key):
            details[key] = value
    if isinstance(body.get('list_id'), int):
        details['list_id'] = body['list_id']
    if via_mavae:
        details['via'] = 'mavae'
    return {
        'kind': kind,
        'who': _clip(member, 80) or None,
        'title': title or None,
        'at': datetime.now(timezone.utc).isoformat(),
        'details': details,
    }


def _household_hint() -> dict | None:
    """Admin emails tell MILLITOP which household this Home Hub is (cached 10 min)."""
    now = time.time()
    if _who_cache['value'] is not None and _who_cache['until'] > now:
        return _who_cache['value']
    try:
        from ..blueprints.mavae import _who
        who = _who(session.get('current_member') or '')
        value = {'admin_emails': who.get('admin_emails') or []}
    except Exception:
        value = {'admin_emails': []}
    _who_cache.update(until=now + 600, value=value)
    return value


def after_request(response):
    """Queues a journal entry for successful actions Home Hub cares about."""
    try:
        if response.status_code >= 400 or request.method not in ('POST', 'PUT', 'PATCH', 'DELETE'):
            return response
        rule = request.url_rule.rule if request.url_rule else ''
        if (request.method, rule) not in RULES:
            return response
        event = build_event(request.method, rule, request.get_json(silent=True), request.view_args,
                            session.get('current_member') or '', request.headers.get('X-Mavae') == '1')
        if event:
            hint = _household_hint()
            with _lock:
                _queue.append((event, hint))
    except Exception:
        pass  # the journal must never break a request
    return response


def flush(url: str, key: str, post=requests.post, logger=None) -> int:
    """Sends what is waiting. Returns how many entries MILLITOP saved."""
    if not url or not key:
        return 0
    with _lock:
        batch = [_queue.popleft() for _ in range(min(len(_queue), 50))]
    if not batch:
        return 0
    hint = batch[-1][1] or {'admin_emails': []}
    try:
        reply = post(f'{url}/api/hub/journal', json={**hint, 'events': [e for e, _ in batch]},
                     headers={'x-hub-key': key, 'User-Agent': 'HomeHub-Journal/1'}, timeout=8)
        if reply.status_code == 200:
            return int((reply.json() or {}).get('saved') or 0)
        if logger:
            logger.warning("Mavae's journal: MILLITOP answered %s; %d entries %s.", reply.status_code, len(batch),
                           'dropped' if reply.status_code in (400, 404) else 'will be retried')
        if reply.status_code in (400, 404):
            return 0  # not linked / not accepted: retrying would not help
    except requests.RequestException as error:
        if logger:
            logger.info("Mavae's journal: MILLITOP not reachable (%s); will retry.", type(error).__name__)
    with _lock:
        for item in reversed(batch):
            _queue.appendleft(item)
    return 0


def install(app) -> None:
    """Hooks into every request and starts the background sender (not in tests)."""
    global _started
    app.after_request(after_request)
    if app.config.get('TESTING') or _started:
        return
    _started = True

    def loop():
        from ..blueprints.mavae import _bridge
        while True:
            time.sleep(15)
            try:
                with app.app_context():
                    url, key = _bridge()
                    while flush(url, key, logger=app.logger) >= 50:
                        pass
            except Exception as error:  # keep the thread alive
                app.logger.warning("Mavae's journal sender: %s", error)

    threading.Thread(target=loop, name='mavae-journal', daemon=True).start()
