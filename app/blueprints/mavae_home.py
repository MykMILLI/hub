"""Mavae Home: always-on family devices (Surface, tablet, laptop...) built on the Home Screen.

(The Mavae voice assistant itself lives in mavae.py.)

Pages
  /mavae                 the device screen (swipe between pages, morning/day/bedtime/night modes)
  /mavae/send            send a text or voice message to one or more devices (phone friendly)
API (module permission: home_screen)
  /api/mavae/config                       moodist / MILLITOP TV / camera settings for the screen
  /api/mavae/devices                      list devices (for choosing who to message)
  /api/mavae/devices/register             a screen registers itself (returns its key)
  /api/mavae/devices/<key>                rename / settings
  /api/mavae/devices/<key>/poll           new messages for that screen (also "last seen" and who is signed in)
  /api/mavae/me                           the signed-in person's own Mavae preferences (follow them to any device)
  /api/mavae/messages                     send (multipart: to, kind=message|memo, text, from, audio)
  /api/mavae/messages/<id>/read|played    mark as read / played
  /api/mavae/audio/<file>                 voice clip (signed-in only)
  /api/mavae/routines ...                 morning / bedtime checklists
"""
import json
import re
import os
import secrets
import time
from datetime import date, datetime, timedelta

from flask import current_app, jsonify, redirect, render_template, request, send_from_directory, session, url_for

from . import main_bp
from .. import db
from ..models import FamilyMember, MavaeDevice, MavaeMessage, MavaeNoticeDismissal, MavaeRoutineCheck, MavaeRoutineItem, MavaeUserPrefs
from ..permissions import is_admin_name, is_extended_member, is_system_account
from ..security import sanitize_text

AUDIO_TYPES = {
    'audio/webm': 'webm', 'audio/ogg': 'ogg', 'audio/mp4': 'm4a', 'audio/x-m4a': 'm4a',
    'audio/aac': 'aac', 'audio/mpeg': 'mp3', 'audio/wav': 'wav', 'audio/x-wav': 'wav',
}
MAX_AUDIO_BYTES = 6 * 1024 * 1024  # ~ a few minutes of speech
VIDEO_TYPES = {'video/webm': 'webm', 'video/mp4': 'mp4', 'video/quicktime': 'mov', 'video/x-matroska': 'mkv'}
MAX_VIDEO_SECONDS = 180                   # video messages: up to 3 minutes
MAX_VIDEO_BYTES = 40 * 1024 * 1024        # the page records ~0.8 Mbps, so 3 minutes is ~20 MB
DEFAULT_SCHEDULE = {'morning': '06:30', 'day': '09:00', 'bedtime': '19:00', 'night': '20:30'}
ONLINE_SECONDS = 90
PAGES = ('home', 'routines', 'album', 'cameras', 'sounds', 'messages')
# Personal preferences: these belong to the person, not the screen, so they
# follow whoever is signed in from device to device.
DEFAULT_PREFS = {
    'start_page': 'home',       # page to open on when they sign in
    'sound': 'white',           # favourite sleep sound
    'volume': 45,               # 0-100
    'sleep_timer': 0,           # minutes, 0 = all night
    'clock_24h': False,
    'auto_routines': True,      # jump to the routine page at morning / bedtime
    'chime': True,              # play a chime when a message arrives
    'morning_channel': '',      # MILLITOP TV channel to offer in the morning
    'layouts': {},              # their own card layout for each mode: {"bedtime": [{"id": "cameras", "w": 2, "h": 1}, ...]}
    'hidden_pages': [],         # Mavae screen pages they don't want (e.g. "cameras")
    'cam_autoplay': True,       # False: camera tiles wait for a tap before connecting
}
SCREEN_PAGES = ('now', 'homescreen', 'mavaeapp', 'house', 'routines', 'album', 'cameras', 'messages')
MODES = ('morning', 'day', 'bedtime', 'night')
CARD_IDS = ('clock', 'weather', 'agenda', 'tasks', 'kids', 'news', 'tv', 'memos', 'photo', 'stars', 'tonight', 'cameras', 'sounds')
DEVICE_COOKIE = 'mavae_device'
_CACHE: dict[str, tuple[float, object]] = {}

SEED_ROUTINES = {
    'morning': [
        ('🛏️', 'Make bed'), ('👕', 'Get dressed'), ('🥣', 'Eat breakfast'),
        ('🪥', 'Brush teeth'), ('💇', 'Brush hair'), ('👟', 'Shoes on'),
    ],
    'bedtime': [
        ('🧸', 'Clean up toys'), ('🛁', 'Bath time'), ('🩳', 'Pajamas on'),
        ('🪥', 'Brush teeth'), ('🚽', 'Potty'), ('📖', 'Story time'), ('😴', 'Lights out'),
    ],
}


def _actor() -> str:
    return sanitize_text(session.get('current_member') or '').strip()


def _cfg() -> dict:
    return current_app.config.get('HOMEHUB_CONFIG', {}) or {}


def _setting(env: str, key: str, default: str = '') -> str:
    return str(os.environ.get(env) or _cfg().get(key) or default).strip()


def _audio_dir() -> str:
    base = current_app.config.get('UPLOAD_FOLDER') or os.path.join(current_app.root_path, '..', 'uploads')
    path = os.path.abspath(os.path.join(base, 'mavae'))
    os.makedirs(path, exist_ok=True)
    return path


def _iso(value):
    return (value.isoformat() + 'Z') if value else ''


def _device_settings(device: MavaeDevice) -> dict:
    try:
        stored = json.loads(device.settings_json or '{}')
    except Exception:
        stored = {}
    schedule = dict(DEFAULT_SCHEDULE)
    schedule.update({k: v for k, v in (stored.get('schedule') or {}).items() if k in DEFAULT_SCHEDULE and _valid_hhmm(v)})
    return {
        'schedule': schedule,
        'camera_id': str(stored.get('camera_id') or ''),
        'night_camera': bool(stored.get('night_camera', False)),
        'start_page': str(stored.get('start_page') or 'home'),
        # Which cameras the Bedtime/Night screens show (empty = all) and which one is big ('' = all the same size).
        'scene_cameras': [str(c)[:64] for c in (stored.get('scene_cameras') or []) if str(c).strip()][:8],
        'big_camera': str(stored.get('big_camera') or '')[:64],
        'screen_lock': str(stored.get('screen_lock') or '')[:20],  # page the screen is locked on ('' = not locked)
    }


def _valid_hhmm(value) -> bool:
    try:
        datetime.strptime(str(value), '%H:%M')
        return True
    except ValueError:
        return False


def _clean_prefs(raw) -> dict:
    prefs = dict(DEFAULT_PREFS)
    if not isinstance(raw, dict):
        return prefs
    if raw.get('start_page') in PAGES:
        prefs['start_page'] = raw['start_page']
    if raw.get('sound') in ('white', 'pink', 'brown'):
        prefs['sound'] = raw['sound']
    for key, lo, hi in (('volume', 0, 100), ('sleep_timer', 0, 600)):
        try:
            prefs[key] = max(lo, min(hi, int(raw.get(key, prefs[key]))))
        except (TypeError, ValueError):
            pass
    for key in ('clock_24h', 'auto_routines', 'chime'):
        if key in raw:
            prefs[key] = bool(raw[key])
    if 'morning_channel' in raw:
        prefs['morning_channel'] = sanitize_text(str(raw.get('morning_channel') or '')).strip()[:80]
    layouts = {}
    for mode, cards in (raw.get('layouts') or {}).items() if isinstance(raw.get('layouts'), dict) else []:
        if mode not in MODES or not isinstance(cards, list):
            continue
        seen, out = set(), []
        for card in cards[:20]:
            if isinstance(card, dict) and card.get('id') in CARD_IDS and card['id'] not in seen:
                seen.add(card['id'])
                out.append({'id': card['id'], 'w': _span(card.get('w'), 3), 'h': _span(card.get('h'), 2)})
        layouts[mode] = out
    prefs['layouts'] = layouts
    hidden = raw.get('hidden_pages') if isinstance(raw.get('hidden_pages'), list) else []
    prefs['hidden_pages'] = [p for p in SCREEN_PAGES if p in hidden and p != 'now']
    if 'cam_autoplay' in raw:
        prefs['cam_autoplay'] = bool(raw['cam_autoplay'])
    return prefs


def _span(value, top: int) -> int:
    try:
        return max(1, min(top, int(value)))
    except (TypeError, ValueError):
        return 1


def _prefs_for(name: str) -> dict:
    if not name:
        return dict(DEFAULT_PREFS)
    row = MavaeUserPrefs.query.filter(db.func.lower(MavaeUserPrefs.member_name) == name.lower()).first()
    try:
        return _clean_prefs(json.loads(row.prefs_json or '{}') if row else {})
    except Exception:
        return dict(DEFAULT_PREFS)


def _me() -> dict:
    name = _actor()
    return {'name': name, 'prefs': _prefs_for(name), 'is_admin': bool(name and is_admin_name(name)),
            'extended': bool(name and is_extended_member(name))}


def _device_dict(device: MavaeDevice) -> dict:
    online = bool(device.last_seen_at and device.last_seen_at > datetime.utcnow() - timedelta(seconds=ONLINE_SECONDS))
    return {
        'key': device.device_key,
        'name': device.name,
        'room': device.room or '',
        'online': online,
        'signed_in': (device.current_member or '') if online else '',
        'last_seen': _iso(device.last_seen_at),
        'created': _iso(device.created_at),
        'last_member': device.current_member or '',
        'agent': device.agent or '',
        'fingerprint': (device.fingerprint or '')[:12],
        'settings': _device_settings(device),
    }


def _message_dict(msg: MavaeMessage) -> dict:
    return {
        'id': msg.id,
        'from': msg.from_name or '',
        'text': msg.text or '',
        'audio_url': f'/api/mavae/audio/{msg.audio_filename}' if msg.audio_filename else '',
        'video_url': f'/api/mavae/video/{msg.video_filename}' if msg.video_filename else '',
        'video_seconds': msg.video_seconds or 0,
        'kind': msg.kind or 'message',
        'to': msg.to_member or '',
        'memo_id': msg.memo_id,
        'created_at': _iso(msg.created_at),
        'read': bool(msg.read_at),
        'played': bool(msg.played_at),
    }


def _get_device(key: str) -> MavaeDevice | None:
    clean = sanitize_text(key or '').strip()
    if not clean:
        return None
    return MavaeDevice.query.filter_by(device_key=clean, retired_at=None).first()


def _deny_extended():
    if is_extended_member(_actor()):
        return jsonify({'ok': False, 'error': 'Mavae devices are for the household.'}), 403
    return None


# ------------------------------------------------------------------- pages

@main_bp.route('/mavae', methods=['GET'])
def mavae_screen():
    if is_extended_member(_actor()):
        return redirect(url_for('main.home_screen'))
    return render_template(
        'mavae.html',
        actor_name=_actor(),
        millitoptv_url=_setting('HOMEHUB_MILLITOPTV_URL', 'millitoptv_url', 'https://tvadmin.millitop.net/app'),
        moodist_url=_setting('HOMEHUB_MOODIST_URL', 'moodist_url', 'https://sleep.millitop.net'),
    )


@main_bp.route('/mavae/send', methods=['GET'])
def mavae_send_page():
    return render_template('mavae_send.html', actor_name=_actor())


@main_bp.route('/mavae/messages', methods=['GET'])
def mavae_messages_page():
    """Your Mavae messages on a phone (the Mavae Android app's Messages tab): what was sent to you on any
    Mavae device, what you sent, and sending a message, memo, voice or video, or calling."""
    return render_template('mavae_messages.html', actor_name=_actor())


@main_bp.route('/api/mavae/inbox', methods=['GET'])
def api_mavae_inbox():
    """The signed-in person's Mavae messages without a device: everything sent to them (once per send)
    and everything they sent, last 14 days. ?count=1 gives just the unread count (the app's badge)."""
    me = _actor()
    if not me or is_system_account(me):
        return jsonify({'ok': False, 'error': 'Please sign in'}), 401
    since = datetime.utcnow() - timedelta(days=14)
    rows = (MavaeMessage.query.filter(db.func.lower(MavaeMessage.to_member) == me.lower(), MavaeMessage.created_at >= since)
            .order_by(MavaeMessage.id.desc()).limit(150).all())
    seen, inbox = set(), []
    for m in rows:
        tag = m.batch or f'id{m.id}'
        if tag in seen:
            continue
        seen.add(tag)
        inbox.append(m)
    unread = sum(1 for m in inbox if not m.read_at)
    if request.args.get('count'):
        return jsonify({'ok': True, 'unread': unread})
    out = (MavaeMessage.query.filter(db.func.lower(MavaeMessage.from_name) == me.lower(), MavaeMessage.created_at >= since)
           .order_by(MavaeMessage.id.desc()).limit(200).all())
    names = {d.id: d.name for d in MavaeDevice.query.all()}
    batches: dict[str, dict] = {}
    for m in out:
        b = batches.get(m.batch or f'id{m.id}')
        if b is None:
            b = batches[m.batch or f'id{m.id}'] = {**_message_dict(m), 'sent': True, 'recipients': []}
        who = m.to_member or names.get(m.device_id) or ''
        if who and who not in b['recipients']:
            b['recipients'].append(who)
    sent = sorted(batches.values(), key=lambda x: x['created_at'], reverse=True)[:40]
    return jsonify({'ok': True, 'me': me, 'unread': unread, 'messages': [_message_dict(m) for m in inbox[:60]], 'sent': sent})


@main_bp.route('/api/mavae/config', methods=['GET'])
def api_mavae_config():
    return jsonify({
        'ok': True,
        'moodist_url': _setting('HOMEHUB_MOODIST_URL', 'moodist_url', 'https://sleep.millitop.net'),
        'millitoptv_url': _setting('HOMEHUB_MILLITOPTV_URL', 'millitoptv_url', 'https://tvadmin.millitop.net/app'),
        'default_schedule': DEFAULT_SCHEDULE,
        'member': _actor(),
        'is_admin': is_admin_name(_actor()),
    })


# ----------------------------------------------------------------- devices

@main_bp.route('/api/mavae/devices', methods=['GET'])
def api_mavae_devices():
    rows = MavaeDevice.query.filter_by(retired_at=None).order_by(MavaeDevice.name).all()
    return jsonify({'ok': True, 'devices': [_device_dict(d) for d in rows]})


@main_bp.route('/api/mavae/devices/register', methods=['POST'])
def api_mavae_register():
    denied = _deny_extended()
    if denied:
        return denied
    data = request.get_json(silent=True) or {}
    fingerprint = ''.join(ch for ch in str(data.get('fingerprint') or '') if ch in '0123456789abcdef')[:64]
    # The same screen, however its saved key got lost: its key, then its cookie, then its fingerprint.
    device = (_get_device(data.get('key')) or _get_device(request.cookies.get(DEVICE_COOKIE))
              or (_offline_twin(fingerprint) if len(fingerprint) >= 32 else None))
    if not device:
        count = MavaeDevice.query.count()
        name = sanitize_text(str(data.get('name') or '')).strip()[:80] or f'Mavae Home {count + 1}'
        device = MavaeDevice(device_key=secrets.token_urlsafe(24), name=name, registered_by=_actor(),
                             settings_json=json.dumps({'schedule': DEFAULT_SCHEDULE}))
        db.session.add(device)
    if len(fingerprint) >= 32:
        device.fingerprint = fingerprint
    agent = sanitize_text(str(data.get('agent') or '')).strip()[:120]
    if agent:
        device.agent = agent
    device.last_seen_at = datetime.utcnow()
    device.current_member = _actor()
    db.session.commit()
    resp = jsonify({'ok': True, 'device': _device_dict(device), 'me': _me()})
    resp.set_cookie(DEVICE_COOKIE, device.device_key, max_age=2 * 365 * 86400, httponly=True, samesite='Lax',
                    secure=request.is_secure)
    return resp


@main_bp.route('/api/mavae/devices/<key>', methods=['PUT'])
def api_mavae_update_device(key: str):
    denied = _deny_extended()
    if denied:
        return denied
    device = _get_device(key)
    if not device:
        return jsonify({'ok': False, 'error': 'Device not found.'}), 404
    data = request.get_json(silent=True) or {}
    locked_now = _device_settings(device)['screen_lock']
    incoming_settings = data.get('settings') if isinstance(data.get('settings'), dict) else {}
    only_locking = set(data) <= {'settings'} and set(incoming_settings) == {'screen_lock'} and incoming_settings.get('screen_lock')
    if locked_now and not only_locking and not _grownup():
        return _needs_grownup('This screen is locked. A grown-up needs to unlock it.')
    if 'name' in data:
        name = sanitize_text(str(data.get('name') or '')).strip()[:80]
        if not name:
            return jsonify({'ok': False, 'error': 'Give the device a name.'}), 400
        device.name = name
    if 'room' in data:
        device.room = sanitize_text(str(data.get('room') or '')).strip()[:80]
    if isinstance(data.get('settings'), dict):
        current = _device_settings(device)
        incoming = data['settings']
        if isinstance(incoming.get('schedule'), dict):
            for k, v in incoming['schedule'].items():
                if k in DEFAULT_SCHEDULE and _valid_hhmm(v):
                    current['schedule'][k] = v
        if 'scene_cameras' in incoming and isinstance(incoming.get('scene_cameras'), list):
            current['scene_cameras'] = [sanitize_text(str(c)).strip()[:64] for c in incoming['scene_cameras'] if sanitize_text(str(c)).strip()][:8]
        if 'screen_lock' in incoming:
            page = str(incoming.get('screen_lock') or '')
            current['screen_lock'] = page if page in PAGES + ('now', 'homescreen', 'mavaeapp', 'house') else ''
        for k in ('camera_id', 'start_page', 'big_camera'):
            if k in incoming:
                current[k] = sanitize_text(str(incoming.get(k) or '')).strip()[:64]
        if 'night_camera' in incoming:
            current['night_camera'] = bool(incoming.get('night_camera'))
        device.settings_json = json.dumps(current)
    db.session.commit()
    return jsonify({'ok': True, 'device': _device_dict(device)})


@main_bp.route('/api/mavae/devices/<key>/retire', methods=['POST'])
def api_mavae_retire_device(key: str):
    if not is_admin_name(_actor()):
        return jsonify({'ok': False, 'error': 'Only admins can remove devices.'}), 403
    device = _get_device(key)
    if not device:
        return jsonify({'ok': False, 'error': 'Device not found.'}), 404
    device.retired_at = datetime.utcnow()
    db.session.commit()
    return jsonify({'ok': True})


def _online(device: MavaeDevice) -> bool:
    return bool(device.last_seen_at and device.last_seen_at > datetime.utcnow() - timedelta(seconds=ONLINE_SECONDS))


def _offline_twin(fingerprint: str) -> MavaeDevice | None:
    """An existing device with this fingerprint that isn't on right now. (Two identical
    tablets share a fingerprint; if the other one is on, this must be a different screen.)"""
    rows = MavaeDevice.query.filter_by(fingerprint=fingerprint, retired_at=None).order_by(MavaeDevice.last_seen_at.desc()).all()
    return next((d for d in rows if not _online(d)), None)


def _duplicate_groups(devices: list) -> list[list]:
    """Devices that are really the same screen: same fingerprint, or the same name with
    one of them gone quiet. Newest-seen first in each group."""
    groups, used = [], set()
    by = {}
    for d in devices:
        if d.fingerprint:
            by.setdefault(('fp', d.fingerprint), []).append(d)
        by.setdefault(('name', (d.name or '').strip().lower()), []).append(d)
    for (kind, _), members in by.items():
        members = [m for m in members if m.id not in used]
        if len(members) < 2:
            continue
        if kind == 'name' and len({m.fingerprint for m in members if m.fingerprint}) > 1:
            continue  # same name, but clearly different screens
        members.sort(key=lambda m: m.last_seen_at or datetime.min, reverse=True)
        # Screens that are on at the same time are different screens: only quiet ones fold in.
        online = [m for m in members if _online(m)]
        head = online[0] if online else members[0]
        group = [head] + [m for m in members if m is not head and m not in online]
        if len(group) < 2:
            continue
        used.update(m.id for m in group)
        groups.append(group)
    return groups


@main_bp.route('/api/mavae/devices/manage', methods=['GET'])
def api_mavae_devices_manage():
    """Every Mavae device, with duplicates and long-quiet ones pointed out (admins clean up)."""
    rows = MavaeDevice.query.filter_by(retired_at=None).order_by(MavaeDevice.last_seen_at.desc()).all()
    dup_of = {}
    for group in _duplicate_groups(rows):
        for d in group[1:]:
            dup_of[d.id] = group[0].device_key
    stale_before = datetime.utcnow() - timedelta(days=30)
    out = []
    for d in rows:
        item = _device_dict(d)
        item['duplicate_of'] = dup_of.get(d.id, '')
        item['stale'] = not d.last_seen_at or d.last_seen_at < stale_before
        item['messages'] = MavaeMessage.query.filter_by(device_id=d.id).count()
        out.append(item)
    return jsonify({'ok': True, 'devices': out, 'can_manage': is_admin_name(_actor()),
                    'duplicates': sum(1 for d in out if d['duplicate_of']), 'stale': sum(1 for d in out if d['stale'])})


def _merge_device(source: MavaeDevice, target: MavaeDevice) -> None:
    """Moves a duplicate's messages to the device being kept, then removes the duplicate."""
    MavaeMessage.query.filter_by(device_id=source.id).update({'device_id': target.id})
    if source.fingerprint and not target.fingerprint:
        target.fingerprint = source.fingerprint
    source.retired_at = datetime.utcnow()


@main_bp.route('/api/mavae/devices/<key>/merge', methods=['POST'])
def api_mavae_merge_device(key: str):
    if not is_admin_name(_actor()):
        return jsonify({'ok': False, 'error': 'Only admins can tidy up devices.'}), 403
    source, target = _get_device(key), _get_device((request.get_json(silent=True) or {}).get('into'))
    if not source or not target or source.id == target.id:
        return jsonify({'ok': False, 'error': 'Pick two different devices.'}), 400
    _merge_device(source, target)
    db.session.commit()
    return jsonify({'ok': True})


@main_bp.route('/api/mavae/devices/cleanup', methods=['POST'])
def api_mavae_devices_cleanup():
    """One tap: fold duplicates into the newest copy, and (optionally) remove screens quiet for 30+ days."""
    if not is_admin_name(_actor()):
        return jsonify({'ok': False, 'error': 'Only admins can tidy up devices.'}), 403
    data = request.get_json(silent=True) or {}
    keep = _get_device(data.get('keep'))   # never remove the screen doing the tidying
    rows = MavaeDevice.query.filter_by(retired_at=None).all()
    merged = removed = 0
    for group in _duplicate_groups(rows):
        survivor = keep if keep and keep in group else group[0]
        for d in group:
            if d.id != survivor.id:
                _merge_device(d, survivor)
                merged += 1
    if data.get('stale'):
        before = datetime.utcnow() - timedelta(days=30)
        for d in MavaeDevice.query.filter_by(retired_at=None).all():
            if (not d.last_seen_at or d.last_seen_at < before) and (not keep or d.id != keep.id):
                d.retired_at = datetime.utcnow()
                removed += 1
    db.session.commit()
    return jsonify({'ok': True, 'merged': merged, 'removed': removed})


def _unread_notifications(member: str, limit: int = 10) -> dict:
    """The signed-in person's unread Home Hub notifications (on the shared home sign-in:
    the ones for the whole household), for the envelope on the Mavae Screen."""
    from sqlalchemy import or_
    from ..models import AppNotification
    if not member:
        return {'unread': 0, 'items': []}
    dismissed = db.session.query(MavaeNoticeDismissal.notification_id).filter(MavaeNoticeDismissal.member_name == member)
    q = AppNotification.query.filter(AppNotification.is_read.is_(False), ~AppNotification.id.in_(dismissed),
                                     or_(AppNotification.target_member == member, AppNotification.target_member.is_(None)))
    total = q.count()
    rows = q.order_by(AppNotification.created_at.desc(), AppNotification.id.desc()).limit(limit).all()
    items = []
    for row in rows:
        try:
            url = (json.loads(row.payload_json or '{}') or {}).get('url') or ''
        except Exception:
            url = ''
        items.append({'id': row.id, 'title': row.title or '', 'message': (row.message or '')[:300], 'type': row.event_type,
                      'created_at': _iso(row.created_at), 'url': url if isinstance(url, str) and url.startswith('/') and not url.startswith('//') else ''})
    return {'unread': total, 'items': items}


@main_bp.route('/api/mavae/devices/<key>/poll', methods=['GET'])
def api_mavae_poll(key: str):
    device = _get_device(key)
    if not device:
        return jsonify({'ok': False, 'error': 'Device not found.', 'code': 'unknown_device'}), 404
    device.last_seen_at = datetime.utcnow()
    device.current_member = _actor()
    db.session.commit()
    rows, sent = _messages_for(device, _actor())
    notes = _unread_notifications(_actor())
    return jsonify({
        'ok': True,
        'device': _device_dict(device),
        'me': _me(),
        'notifications': notes,
        'messages': [_message_dict(m) for m in rows],
        'sent': [_message_dict(m) for m in sent],
        'unread': sum(1 for m in rows if not m.read_at),
    })


def _messages_for(device: MavaeDevice, member: str) -> tuple[list, list]:
    """What this screen shows: messages to this device, plus everything sent to the
    signed-in person (so their messages follow them to any Mavae device), and what they sent."""
    from sqlalchemy import or_
    since = datetime.utcnow() - timedelta(days=14)
    personal = member and not is_system_account(member)
    cond = MavaeMessage.device_id == device.id
    if personal:
        cond = or_(cond, db.func.lower(MavaeMessage.to_member) == member.lower())
    rows = (MavaeMessage.query.filter(cond, MavaeMessage.created_at >= since)
            .order_by(MavaeMessage.id.desc()).limit(60).all())
    # A message to a person is stored once per device they were on; show it once.
    seen, unique = set(), []
    for m in rows:
        tag = (m.batch, m.to_member) if m.to_member and m.batch else ('id', m.id)
        if tag in seen:
            continue
        seen.add(tag)
        unique.append(m)
    sent = []
    if personal:
        out = (MavaeMessage.query.filter(db.func.lower(MavaeMessage.from_name) == member.lower(), MavaeMessage.created_at >= since)
               .order_by(MavaeMessage.id.desc()).limit(60).all())
        batches = set()
        for m in out:
            if m.batch in batches:
                continue
            batches.add(m.batch)
            sent.append(m)
    return unique[:30], sent[:20]


@main_bp.route('/api/mavae/notifications/<int:note_id>/clear', methods=['POST'])
def api_mavae_note_clear(note_id: int):
    """Clear one notification from your bell. Yours: marked read. Household-wide: hidden for you only."""
    from ..models import AppNotification
    member = _actor()
    row = db.session.get(AppNotification, note_id)
    if not member or not row or (row.target_member and row.target_member != member):
        return jsonify({'ok': False, 'error': 'Not found.'}), 404
    _clear_note(row, member)
    db.session.commit()
    return jsonify({'ok': True})


def _clear_note(row, member: str) -> None:
    if row.target_member:
        row.is_read, row.read_at = True, datetime.utcnow()
    elif not MavaeNoticeDismissal.query.filter_by(member_name=member, notification_id=row.id).first():
        db.session.add(MavaeNoticeDismissal(member_name=member, notification_id=row.id))


@main_bp.route('/api/mavae/notifications/clear-all', methods=['POST'])
def api_mavae_notes_clear_all():
    """Start fresh: clear every notification on your bell and mark this screen's messages read."""
    from sqlalchemy import or_
    from ..models import AppNotification
    member = _actor()
    if not member:
        return jsonify({'ok': False, 'error': 'Please sign in.'}), 401
    dismissed = db.session.query(MavaeNoticeDismissal.notification_id).filter(MavaeNoticeDismissal.member_name == member)
    rows = AppNotification.query.filter(AppNotification.is_read.is_(False), ~AppNotification.id.in_(dismissed),
                                        or_(AppNotification.target_member == member, AppNotification.target_member.is_(None))).all()
    for row in rows:
        _clear_note(row, member)
    device = _get_device((request.get_json(silent=True) or {}).get('device'))
    read = 0
    if device:
        msgs, _sent = _messages_for(device, member)
        for m in msgs:
            if not m.read_at:
                m.read_at = datetime.utcnow()
                read += 1
    db.session.commit()
    return jsonify({'ok': True, 'cleared': len(rows), 'messages_read': read})


@main_bp.route('/api/mavae/me', methods=['GET'])
def api_mavae_me():
    return jsonify({'ok': True, 'me': _me()})


@main_bp.route('/api/mavae/me', methods=['PUT'])
def api_mavae_me_update():
    name = _actor()
    if not name:
        return jsonify({'ok': False, 'error': 'Please sign in.'}), 401
    data = request.get_json(silent=True) or {}
    merged = _prefs_for(name)
    merged.update({k: v for k, v in (data.get('prefs') or {}).items() if k in DEFAULT_PREFS})
    prefs = _clean_prefs(merged)
    row = MavaeUserPrefs.query.filter(db.func.lower(MavaeUserPrefs.member_name) == name.lower()).first()
    if not row:
        row = MavaeUserPrefs(member_name=name)
        db.session.add(row)
    row.prefs_json = json.dumps(prefs)
    db.session.commit()
    return jsonify({'ok': True, 'me': _me()})


# ------------------------------------------------------- weather & news

def _cached(key: str, seconds: int, make):
    hit = _CACHE.get(key)
    if hit and hit[0] > time.time():
        return hit[1]
    value = make()
    if value is not None:
        _CACHE[key] = (time.time() + seconds, value)
    elif hit:
        return hit[1]  # keep showing the last good answer
    return value


@main_bp.route('/api/mavae/weather', methods=['GET'])
def api_mavae_weather():
    """Weather for the house: the signed-in person's saved location, else anyone's in the household."""
    from ..services.weather_service import WeatherService
    rows = FamilyMember.query.filter(FamilyMember.weather_latitude.isnot(None), FamilyMember.weather_longitude.isnot(None)).all()
    me = next((r for r in rows if r.name == _actor()), None)
    row = me or next((r for r in rows if not is_extended_member(r.name)), None) or (rows[0] if rows else None)
    cfg = _cfg().get('weather') if isinstance(_cfg().get('weather'), dict) else {}
    def _num(value):
        try:
            return float(value)
        except (TypeError, ValueError):
            return None  # the config default is '' when no location is set
    lat = _num(row.weather_latitude if row else cfg.get('latitude'))
    lon = _num(row.weather_longitude if row else cfg.get('longitude'))
    name = (row.weather_location_name if row else (cfg.get('label') or cfg.get('location_name'))) or ''
    if lat is None or lon is None:
        return jsonify({'ok': False, 'error': 'Set a weather location in Home Hub (Weather page) first.'}), 404

    def fetch():
        data = WeatherService.fetch_weather(float(lat), float(lon), name)
        if not data:
            return None
        return {
            'location': data.location_name or name, 'temp': round(data.temperature), 'feels_like': round(data.apparent_temperature),
            'description': data.description, 'code': data.weather_code, 'humidity': data.humidity, 'wind': round(data.wind_speed),
            'narrative': data.narrative,
            'days': [{'date': d.date, 'high': round(d.max_temp), 'low': round(d.min_temp), 'code': d.weather_code,
                      'description': d.description, 'rain': d.precipitation_probability} for d in data.daily_forecast[:5]],
        }
    weather = _cached(f'weather:{float(lat):.2f},{float(lon):.2f}', 600, fetch)
    if not weather:
        return jsonify({'ok': False, 'error': "Couldn't get the weather right now."}), 502
    return jsonify({'ok': True, 'weather': weather})


def _news_cfg() -> dict:
    cfg = dict(_cfg())
    if os.environ.get('HOMEHUB_NEWS_FEEDS'):
        cfg['news_feeds'] = os.environ['HOMEHUB_NEWS_FEEDS']   # extra outlets for the Top news desk
    return cfg


def _news_desks() -> list[dict]:
    """Every desk, fetched in parallel and cached 15 minutes (a feed that's down keeps its last good items)."""
    from concurrent.futures import ThreadPoolExecutor
    from ..services import news
    cfg, log = _news_cfg(), current_app.logger      # the threads below have no app context

    def desk(key):
        def fetch():
            groups = []
            with ThreadPoolExecutor(max_workers=6) as pool:
                futures = [pool.submit(_read_feed, url, name, key) for name, url in news.desk_feeds(key, cfg)]
                for f in futures:
                    try:
                        groups.append(f.result()[:8])
                    except Exception as error:  # a feed being down shouldn't break the screen
                        log.info('Mavae news (%s): %s', key, error)
            return news.mix(groups) or None
        return _cached(f'news:{key}', 900, fetch) or []

    with ThreadPoolExecutor(max_workers=4) as pool:
        lists = list(pool.map(desk, [d[0] for d in news.DESKS]))
    return [{'key': k, 'label': label, 'emoji': emoji, 'items': items} for (k, label, emoji, _f), items in zip(news.DESKS, lists)]


def _read_feed(url: str, name: str = '', desk: str = 'news') -> list[dict]:
    from ..services import news
    return news.fetch_feed(url, name or url, desk)


@main_bp.route('/api/mavae/news', methods=['GET'])
def api_mavae_news():
    """Four desks that take turns on the home screen: news, pop culture, tech, kitchen & home."""
    desks = _news_desks()
    return jsonify({'ok': True, 'desks': desks, 'headlines': desks[0]['items'][:10]})


@main_bp.route('/api/mavae/news/read', methods=['GET'])
def api_mavae_news_read():
    """A story's text for reading on the home screen. Only stories from the desks can be opened."""
    from ..services import news
    want = re.sub(r'[^a-f0-9]', '', request.args.get('id', ''))[:16]
    item = next((i for d in _news_desks() for i in d['items'] if i['id'] == want), None)
    if not item:
        return jsonify({'ok': False, 'error': 'That story has rolled off the list.'}), 404

    def fetch():
        try:
            return news.read_article(item['link'])
        except Exception as error:  # noqa: BLE001
            current_app.logger.info('Mavae news reader: %s', error)
            return {'blocks': []}
    article = _cached(f'news-read:{want}', 1800, fetch) or {'blocks': []}
    return jsonify({'ok': True, 'item': item, **article, 'image': article.get('image') or item['image'],
                    'author': article.get('author') or item['author']})


@main_bp.route('/api/mavae/news/check', methods=['GET'])
def api_mavae_news_check():
    """For an admin after a deploy: which feeds answer, and how many stories each gave."""
    from ..services import news
    if not is_admin_name(_actor()):
        return jsonify({'ok': False, 'error': 'Only a Home Hub admin can see this.'}), 403
    cfg, out = _news_cfg(), []
    for key, label, _e, _f in news.DESKS:
        for name, url in news.desk_feeds(key, cfg):
            try:
                items = _read_feed(url, name, key)
                out.append({'desk': label, 'outlet': name, 'url': url, 'ok': bool(items), 'stories': len(items),
                            'with_pictures': sum(1 for i in items if i['image'])})
            except Exception as error:  # noqa: BLE001
                out.append({'desk': label, 'outlet': name, 'url': url, 'ok': False, 'error': str(error)[:200]})
    return jsonify({'ok': True, 'feeds': out})


@main_bp.route('/api/mavae/tv/usual', methods=['GET'])
def api_mavae_tv_usual():
    """What the signed-in person usually watches on MILLITOP TV at this time of day.
    Mavae learns it from MILLITOP's watch journal (nothing to set up)."""
    from urllib.parse import quote
    import requests
    from .mavae import _bridge, _who
    name = _actor()
    if not name:
        return jsonify({'ok': False, 'error': 'Please sign in.'}), 401
    url, key = _bridge()
    if not key:
        return jsonify({'ok': True, 'channel': None, 'reason': 'not_connected'})
    def hour(value, default):
        try:
            return max(0, min(24, int(value)))
        except (TypeError, ValueError):
            return default
    window = {
        'tz': sanitize_text(str(request.args.get('tz') or 'UTC'))[:64],
        'from_hour': hour(request.args.get('from'), 5),
        'to_hour': hour(request.args.get('to'), 10),
        'days': 45,
    }
    try:
        resp = requests.post(f"{url}/api/hub/tv/usual", json={'window': window, **_who(name)},
                             headers={'x-hub-key': key, 'User-Agent': 'HomeHub-Mavae/1'}, timeout=6)
        data = resp.json() if resp.content else {}
    except (requests.RequestException, ValueError) as error:
        current_app.logger.info('Mavae usual channel: %s', error)
        return jsonify({'ok': True, 'channel': None, 'reason': 'unreachable'})
    channel = data.get('channel') if isinstance(data, dict) and resp.status_code < 400 else None
    if not isinstance(channel, dict) or not channel.get('id'):
        return jsonify({'ok': True, 'channel': None, 'reason': 'learning', 'open_url': '/go/millitop?open=livetv'})
    cid = str(channel.get('id'))[:160]
    return jsonify({'ok': True, 'matched': data.get('matched'), 'channel': {
        'id': cid, 'title': sanitize_text(str(channel.get('title') or ''))[:120],
        'mornings': int(channel.get('mornings') or 0), 'minutes': int(channel.get('minutes') or 0)},
        'open_url': f"/go/millitop?channel={quote(cid, safe='')}"})


# ------------------------------------------------- house controller (Home Assistant)
# Goes through MILLITOP's Home Assistant bridge, the same one Mavae's voice uses: one
# access token, one set of rules (kids: lights, switches, fans, TVs; grown-ups: also
# climate, blinds, scenes; locks and alarms: admins, after an "are you sure").

def _house_member() -> dict:
    """Who is using the controller. On the shared home sign-in, a kid's reach until a
    parent unlocks it (PIN or recognized voice); then that parent's reach."""
    from ..services import gold_stars as gs
    from ..services import mavae_family
    from .mavae import _who
    name = _actor()
    if is_system_account(name):
        parent = gs.shared_screen_parent()
        if not parent:
            return {'name': 'Family screen', 'kind': 'child', 'is_admin': False}
        name = parent
    who = _who(name)['member']
    try:
        kind = mavae_family.about(name).get('kind', 'adult')
    except Exception:
        kind = 'adult'
    if is_extended_member(name):
        kind = 'extended family'
    return {**who, 'kind': kind, 'is_admin': bool(who.get('is_admin'))}


def _house_call(path: str, body: dict, timeout: int = 12):
    import requests
    from .mavae import _bridge
    url, key = _bridge()
    if not key:
        return {'connected': False, 'error': "Home Hub's MILLITOP bridge key is missing or invalid. Ask an administrator to set up the bridge."}, 503
    try:
        resp = requests.post(f"{url}{path}", json=body, headers={'x-hub-key': key, 'User-Agent': 'HomeHub-Mavae/1'}, timeout=timeout)
        if resp.status_code in (401, 403):
            return {'connected': False, 'error': "MILLITOP rejected the bridge connection. Ask an administrator to check the bridge key."}, resp.status_code
        if resp.status_code == 404:
            return {'connected': False, 'error': "The MILLITOP dashboard does not have the house bridge endpoint. Update the dashboard."}, 502
        data = resp.json() if resp.content else {}
    except requests.RequestException:
        current_app.logger.warning("Mavae house: MILLITOP bridge could not be reached.")
        return {'connected': False, 'error': "Couldn't reach the MILLITOP house bridge. Check that the dashboard is running and reachable."}, 503
    except ValueError:
        current_app.logger.warning("Mavae house: MILLITOP bridge returned invalid JSON.")
        return {'connected': False, 'error': "The MILLITOP house bridge returned an invalid response."}, 502
    if not isinstance(data, dict):
        return {'connected': False, 'error': "The MILLITOP house bridge returned an invalid response."}, 502
    return data, resp.status_code


@main_bp.route('/api/mavae/house', methods=['GET'])
def api_mavae_house():
    if not _actor():
        return jsonify({'ok': False, 'error': 'Please sign in.'}), 401
    member = _house_member()
    data, status = _house_call('/api/hub/home/devices', {'member': member})
    if status >= 400 or data.get('ok') is False:
        return jsonify({'ok': False, 'connected': False, 'error': data.get('error') or 'Home Assistant did not answer.', 'devices': []})
    if data.get('connected') is not True:
        return jsonify({'ok': True, 'connected': False, 'error': data.get('error') or 'The house bridge returned an invalid response.', 'devices': []})
    return jsonify({'ok': True, 'connected': True, 'error': data.get('error', ''),
                    'devices': data.get('devices') or [], 'as': member.get('name'), 'grownup': member.get('kind') != 'child'})


@main_bp.route('/api/mavae/house/action', methods=['POST'])
def api_mavae_house_action():
    if not _actor():
        return jsonify({'ok': False, 'error': 'Please sign in.'}), 401
    if is_extended_member(_actor()):
        return jsonify({'ok': False, 'error': 'The house controls are for the household.'}), 403
    data = request.get_json(silent=True) or {}
    body = {'member': _house_member(), 'entity_id': str(data.get('entity_id') or '')[:120],
            'action': str(data.get('action') or '')[:20], 'value': data.get('value'), 'confirm': data.get('confirm') is True}
    out, status = _house_call('/api/hub/home/action', body)
    if status >= 400 or out.get('error') or out.get('connected') is False or out.get('ok') is not True:
        return jsonify({'ok': False, 'error': out.get('error') or 'That did not work.', 'confirm': bool(out.get('confirm'))}), (409 if out.get('confirm') else 403 if status in (401, 403) else 503 if status >= 500 or out.get('connected') is False else 400)
    return jsonify({'ok': True, **out})


# ---------------------------------------------------------------- messages

def _resolve_targets(to_raw, exclude_device: MavaeDevice | None = None) -> list:
    if isinstance(to_raw, list):
        keys = [str(k) for k in to_raw]
    else:
        keys = [k for k in str(to_raw or '').split(',')]
    keys = [k.strip() for k in keys if k and k.strip()]
    if 'all' in keys:
        targets = MavaeDevice.query.filter_by(retired_at=None).order_by(MavaeDevice.name).all()
        return [d for d in targets if not exclude_device or d.id != exclude_device.id]
    seen, out = set(), []
    for d in (_get_device(k) for k in keys):
        if d and d.id not in seen:
            seen.add(d.id)
            out.append(d)
    return out


def deliver_memo_to_devices(note, to_raw, from_name: str) -> list:
    """Pop a Home Screen memo up on the chosen Mavae devices. The caller commits."""
    if is_extended_member(_actor()):
        return []
    targets = _resolve_targets(to_raw)
    batch = secrets.token_hex(8)
    for device in targets:
        db.session.add(MavaeMessage(device_id=device.id, batch=batch, from_name=from_name, kind='memo',
                                    memo_id=note.id, text=(note.content or note.title or '')[:500]))
    _push_to_devices(targets, 'memo', from_name, (note.content or note.title or '')[:300], False)
    return [d.name for d in targets]


def _push_to_devices(targets, kind: str, from_name: str, text: str, voice: bool, video: bool = False) -> None:
    """A notification on each device, even when its Mavae Screen isn't open."""
    try:
        from ..services.web_push import dispatch_mavae_push_async
        what = '🎥 Video message' if video else '🎤 Voice message' if voice else '💬 Message'
        title = {'memo': f'📌 Memo from {from_name}', 'message': f'{what} from {from_name}'}[kind]
        body = text or ('Tap to watch.' if video else 'Tap to listen.' if voice else '')
        dispatch_mavae_push_async([d.device_key for d in targets], {
            'title': title, 'body': body, 'url': '/mavae', 'tag': f'mavae-{kind}-{secrets.token_hex(4)}',
            'kind': 'mavae', 'sticky': True,
        })
    except Exception as error:
        current_app.logger.info('Mavae push: %s', error)


@main_bp.route('/api/mavae/messages', methods=['POST'])
def api_mavae_send():
    denied = _deny_extended()
    if denied:
        return denied
    actor = _actor()
    form = request.form
    text = sanitize_text(str(form.get('text') or '')).strip()[:500]
    from_name = sanitize_text(str(form.get('from') or '')).strip()[:128]
    if from_name:
        row = FamilyMember.query.filter(db.func.lower(FamilyMember.name) == from_name.lower()).first()
        from_name = row.name if row and not is_system_account(row.name) else ''
    from_device = _get_device(form.get('from_device'))
    if not from_name:
        from_name = from_device.name if from_device else actor
    kind = 'memo' if form.get('kind') == 'memo' else 'message'
    raw_to = [k.strip() for k in str(form.get('to') or '').split(',') if k.strip()]
    people = []
    for k in raw_to:
        if k.startswith('person:'):
            row = FamilyMember.query.filter(db.func.lower(FamilyMember.name) == k[7:].strip().lower()).first()
            if row and not is_system_account(row.name) and row.name not in people:
                people.append(row.name)
    targets = _resolve_targets(','.join(k for k in raw_to if not k.startswith('person:')), exclude_device=from_device)
    if not targets and not people:
        return jsonify({'ok': False, 'error': 'Choose who or which device(s) to send to.'}), 400

    audio_name = None
    upload = request.files.get('audio')
    if upload and upload.filename is not None:
        mime = (upload.mimetype or '').split(';')[0].strip().lower()
        ext = AUDIO_TYPES.get(mime)
        if not ext:
            return jsonify({'ok': False, 'error': 'That recording format is not supported.'}), 400
        blob = upload.read(MAX_AUDIO_BYTES + 1)
        if len(blob) > MAX_AUDIO_BYTES:
            return jsonify({'ok': False, 'error': 'That recording is too long.'}), 400
        if len(blob) < 200:
            return jsonify({'ok': False, 'error': 'The recording was empty. Try again.'}), 400
        audio_name = f'{datetime.utcnow():%Y%m%d}-{secrets.token_hex(10)}.{ext}'
        with open(os.path.join(_audio_dir(), audio_name), 'wb') as fh:
            fh.write(blob)
    video_name, video_seconds = None, None
    clip = request.files.get('video')
    if clip and clip.filename is not None:
        mime = (clip.mimetype or '').split(';')[0].strip().lower()
        ext = VIDEO_TYPES.get(mime)
        if not ext:
            return jsonify({'ok': False, 'error': 'That video format is not supported.'}), 400
        try:
            video_seconds = max(0, min(MAX_VIDEO_SECONDS, int(float(form.get('video_seconds') or 0))))
        except (TypeError, ValueError):
            video_seconds = 0
        if float(form.get('video_seconds') or 0) > MAX_VIDEO_SECONDS + 3:
            return jsonify({'ok': False, 'error': 'Video messages can be up to 3 minutes.'}), 400
        blob = clip.read(MAX_VIDEO_BYTES + 1)
        if len(blob) > MAX_VIDEO_BYTES:
            return jsonify({'ok': False, 'error': 'That video is too big (3 minutes at most).'}), 400
        if len(blob) < 1000:
            return jsonify({'ok': False, 'error': 'The video was empty. Try again.'}), 400
        video_name = f'v{datetime.utcnow():%Y%m%d}-{secrets.token_hex(10)}.{ext}'
        with open(os.path.join(_audio_dir(), video_name), 'wb') as fh:
            fh.write(blob)
    if not text and not audio_name and not video_name:
        return jsonify({'ok': False, 'error': 'Type a message or record one.'}), 400
    if kind == 'memo' and not text:
        return jsonify({'ok': False, 'error': 'A memo needs some words (it also goes on the memo board).'}), 400

    memo_id = None
    if kind == 'memo':
        # A memo also goes on the Home Screen memo board, so people can mark it "Got it".
        from .home_screen import create_memo
        memo_id = create_memo(actor, from_name if not from_device or from_name != from_device.name else actor, text).id
    batch = secrets.token_hex(8)
    common = dict(batch=batch, from_name=from_name, from_device_id=from_device.id if from_device else None,
                  text=text, audio_filename=audio_name, video_filename=video_name, video_seconds=video_seconds,
                  kind=kind, memo_id=memo_id)
    for device in targets:
        db.session.add(MavaeMessage(device_id=device.id, **common))
    # To a person: it pops up on the Mavae devices they're signed in on now, and waits in
    # their messages on every device they sign in on later.
    pushed = list(targets)
    recent = datetime.utcnow() - timedelta(seconds=ONLINE_SECONDS)
    for person in people:
        on = [d for d in MavaeDevice.query.filter_by(retired_at=None).all()
              if (d.current_member or '').lower() == person.lower() and d.last_seen_at and d.last_seen_at > recent
              and not (from_device and d.id == from_device.id)]
        for device in on or [None]:
            db.session.add(MavaeMessage(device_id=device.id if device else 0, to_member=person, **common))
        pushed += [d for d in on if d not in pushed]
    db.session.commit()
    if pushed:
        _push_to_devices(pushed, kind, from_name, text, bool(audio_name), bool(video_name))
    return jsonify({'ok': True, 'sent_to': people + [d.name for d in targets]})


def _mark(msg_id: int, field: str):
    msg = db.session.get(MavaeMessage, msg_id)
    if not msg:
        return jsonify({'ok': False, 'error': 'Message not found.'}), 404
    copies = [msg]
    if msg.to_member and msg.batch:   # a message to a person: read on one screen = read everywhere
        copies = MavaeMessage.query.filter_by(batch=msg.batch, to_member=msg.to_member).all()
    for copy in copies:
        if getattr(copy, field) is None:
            setattr(copy, field, datetime.utcnow())
    db.session.commit()
    return jsonify({'ok': True})


@main_bp.route('/api/mavae/messages/<int:msg_id>/read', methods=['POST'])
def api_mavae_read(msg_id: int):
    return _mark(msg_id, 'read_at')


@main_bp.route('/api/mavae/messages/<int:msg_id>/played', methods=['POST'])
def api_mavae_played(msg_id: int):
    return _mark(msg_id, 'played_at')


@main_bp.route('/api/mavae/audio/<path:filename>', methods=['GET'])
def api_mavae_audio(filename: str):
    safe = os.path.basename(filename)
    if safe != filename or not MavaeMessage.query.filter_by(audio_filename=safe).first():
        return jsonify({'ok': False, 'error': 'Not found'}), 404
    resp = send_from_directory(_audio_dir(), safe, conditional=True)
    resp.headers['Cache-Control'] = 'private, max-age=86400'
    resp.headers['X-Content-Type-Options'] = 'nosniff'
    return resp


@main_bp.route('/api/mavae/video/<path:filename>', methods=['GET'])
def api_mavae_video(filename: str):
    """A video message, with seeking. Only people signed in to Home Hub reach this (Mavae screens are)."""
    safe = os.path.basename(filename)
    if safe != filename or not MavaeMessage.query.filter_by(video_filename=safe).first():
        return jsonify({'ok': False, 'error': 'Not found'}), 404
    resp = send_from_directory(_audio_dir(), safe, conditional=True)
    resp.headers['Cache-Control'] = 'private, max-age=86400'
    resp.headers['X-Content-Type-Options'] = 'nosniff'
    return resp


# ---------------------------------------------------------------- routines

def _seed_routines() -> None:
    if MavaeRoutineItem.query.first():
        return
    for routine, items in SEED_ROUTINES.items():
        for i, (emoji, title) in enumerate(items):
            db.session.add(MavaeRoutineItem(routine=routine, title=title, emoji=emoji, sort_order=i, created_by='Home Hub'))
    db.session.commit()


def _children() -> list[str]:
    try:
        from ..services import gold_stars as gs
        return gs.children()
    except Exception:
        return []


def _parse_day(value) -> date:
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError):
        return date.today()


# ---- grown-up mode: a parent's PIN unlocks for a few minutes (the same mode as the
# star chart's parent mode). A grown-up's recognized voice also counts, briefly.

def _grownup() -> str:
    """Name of the grown-up who unlocked this device (PIN, or a recognized grown-up voice), else ''."""
    from .gold_stars import _parent_mode
    by, _ = _parent_mode()
    if by:
        return by
    voice_by = session.get('mavae_grownup_voice')
    until = session.get('mavae_grownup_voice_until')
    try:
        if voice_by and until and datetime.fromisoformat(until) > datetime.utcnow():
            return voice_by
    except ValueError:
        pass
    return ''


def note_grownup_voice(name: str, seconds: int = 90) -> None:
    """Mavae heard (and recognized) a grown-up's voice: they may confirm routine steps."""
    session['mavae_grownup_voice'] = name
    session['mavae_grownup_voice_until'] = (datetime.utcnow() + timedelta(seconds=seconds)).isoformat()


def _needs_grownup(message: str):
    return jsonify({'ok': False, 'code': 'needs_grownup', 'error': message,
                    'parents': _parents_with_pin()}), 403


def _parents_with_pin() -> list[str]:
    from ..services import gold_stars as gs
    try:
        return gs.parents_with_pin()
    except Exception:
        return []


@main_bp.route('/api/mavae/grownup', methods=['GET'])
def api_mavae_grownup():
    from .gold_stars import _parent_mode
    by, until = _parent_mode()
    return jsonify({'ok': True, 'grownup': _grownup(), 'until': _iso(until) if by else '', 'parents': _parents_with_pin()})


@main_bp.route('/api/mavae/grownup/unlock', methods=['POST'])
def api_mavae_grownup_unlock():
    from ..services import gold_stars as gs
    from .gold_stars import _PIN_LOCK_SECONDS, _PIN_MAX_FAILS
    locked_until = session.get('poster_pin_locked_until')
    if locked_until and datetime.fromisoformat(locked_until) > datetime.utcnow():
        return jsonify({'ok': False, 'error': 'Too many wrong PINs. Try again in a few minutes.'}), 429
    data = request.get_json(silent=True) or {}
    try:
        parent = gs.verify_parent_pin(data.get('parent'), data.get('pin'))
    except gs.GoldStarError as err:
        fails = int(session.get('poster_pin_fails') or 0) + 1
        session['poster_pin_fails'] = fails
        if fails >= _PIN_MAX_FAILS:
            session['poster_pin_fails'] = 0
            session['poster_pin_locked_until'] = (datetime.utcnow() + timedelta(seconds=_PIN_LOCK_SECONDS)).isoformat()
        return jsonify({'ok': False, 'error': err.message}), err.status
    session['poster_pin_fails'] = 0
    session['poster_parent'] = parent
    until = datetime.utcnow() + timedelta(seconds=gs.PARENT_MODE_SECONDS)
    session['poster_parent_until'] = until.isoformat()
    return jsonify({'ok': True, 'grownup': parent, 'until': _iso(until)})


@main_bp.route('/api/mavae/grownup/lock', methods=['POST'])
def api_mavae_grownup_lock():
    for key in ('poster_parent', 'poster_parent_until', 'mavae_grownup_voice', 'mavae_grownup_voice_until'):
        session.pop(key, None)
    return jsonify({'ok': True})


# ---- routine rules (household-wide, so kids can't just use another screen)

def routines_locked() -> bool:
    from ..services import gold_stars as gs
    return gs.get_setting('mavae_routines_locked', '0') == '1'


def star_routines() -> set[str]:
    from ..services import gold_stars as gs
    raw = gs.get_setting('mavae_routine_stars', 'morning')
    return {r for r in raw.split(',') if r in ('morning', 'bedtime')}


def routine_progress(routine: str, child: str, day: date) -> tuple[list, list]:
    """(steps for this child, ids of the ones done)."""
    items = [i for i in MavaeRoutineItem.query.filter_by(routine=routine, active=True)
             .order_by(MavaeRoutineItem.sort_order, MavaeRoutineItem.id).all() if not i.child_name or i.child_name == child]
    done = {c.item_id for c in MavaeRoutineCheck.query.filter(
        MavaeRoutineCheck.day == day, MavaeRoutineCheck.child_name == child,
        MavaeRoutineCheck.item_id.in_([i.id for i in items] or [0])).all()}
    return items, [i.id for i in items if i.id in done]


def set_routine_steps(child: str, item_ids: list[int], day: date, done: bool, by: str) -> dict:
    """Checks (or unchecks) steps. When the last step of a star routine is checked, Mavae
    releases the day's star. Callers decide whether the person may do this."""
    routine = None
    for item_id in item_ids:
        item = db.session.get(MavaeRoutineItem, int(item_id))
        if not item or (item.child_name and item.child_name != child):
            continue
        routine = item.routine
        existing = MavaeRoutineCheck.query.filter_by(item_id=item.id, child_name=child, day=day).first()
        if done and not existing:
            db.session.add(MavaeRoutineCheck(item_id=item.id, child_name=child, day=day, checked_by=by))
        elif not done and existing:
            db.session.delete(existing)
        try:
            db.session.commit()
        except Exception:
            db.session.rollback()  # double tap
    result = {'routine': routine, 'star': False, 'all_done': False}
    if routine:
        items, done_ids = routine_progress(routine, child, day)
        result['all_done'] = bool(items) and len(done_ids) == len(items)
        if result['all_done'] and done and routine in star_routines() and day == date.today():
            from ..services import gold_stars as gs
            _, new = gs.award_routine_star(child, routine, day, by)
            result['star'] = new
    return result


@main_bp.route('/api/mavae/routines', methods=['GET'])
def api_mavae_routines():
    _seed_routines()
    routine = 'bedtime' if request.args.get('routine') == 'bedtime' else 'morning'
    day = _parse_day(request.args.get('day'))
    items = (MavaeRoutineItem.query.filter_by(routine=routine, active=True)
             .order_by(MavaeRoutineItem.sort_order, MavaeRoutineItem.id).all())
    kids = _children()
    checks = MavaeRoutineCheck.query.filter(MavaeRoutineCheck.day == day,
                                            MavaeRoutineCheck.item_id.in_([i.id for i in items] or [0])).all()
    done = {k: [] for k in kids}
    for c in checks:
        done.setdefault(c.child_name, []).append(c.item_id)
    return jsonify({
        'ok': True,
        'routine': routine,
        'day': day.isoformat(),
        'children': kids,
        'items': [{'id': i.id, 'title': i.title, 'emoji': i.emoji, 'child': i.child_name or ''} for i in items],
        'done': done,
        'can_edit': not is_extended_member(_actor()),
        'locked': routines_locked(),
        'star': routine in star_routines(),
        'grownup': _grownup(),
    })


@main_bp.route('/api/mavae/routines/check', methods=['POST'])
def api_mavae_routine_check():
    data = request.get_json(silent=True) or {}
    item = db.session.get(MavaeRoutineItem, int(data.get('item_id') or 0))
    child = sanitize_text(str(data.get('child') or '')).strip()
    if not item or child not in _children():
        return jsonify({'ok': False, 'error': 'Not found.'}), 404
    grownup = _grownup()
    if routines_locked() and not grownup:
        return _needs_grownup('A grown-up checks these off. Show a grown-up, or ask them to tell Mavae.')
    day = _parse_day(data.get('day'))
    result = set_routine_steps(child, [item.id], day, bool(data.get('done', True)), grownup or _actor())
    return jsonify({'ok': True, **result})


@main_bp.route('/api/mavae/routines/settings', methods=['POST'])
def api_mavae_routine_settings():
    """Lock the routines (anyone can), unlock them or change which routines earn a star (a grown-up)."""
    from ..services import gold_stars as gs
    denied = _deny_extended()
    if denied:
        return denied
    data = request.get_json(silent=True) or {}
    loosening = ('locked' in data and not data.get('locked')) or 'star_routines' in data
    if loosening and not _grownup():
        return _needs_grownup('A grown-up needs to unlock this first.')
    who = _grownup() or _actor()
    if 'locked' in data:
        gs.set_setting('mavae_routines_locked', '1' if data.get('locked') else '0', who)
    if 'star_routines' in data and isinstance(data.get('star_routines'), list):
        chosen = [r for r in data['star_routines'] if r in ('morning', 'bedtime')]
        gs.set_setting('mavae_routine_stars', ','.join(chosen), who)
    db.session.commit()  # set_setting only stages the change
    return jsonify({'ok': True, 'locked': routines_locked(), 'star_routines': sorted(star_routines())})


@main_bp.route('/api/mavae/routines/items', methods=['POST'])
def api_mavae_routine_add():
    denied = _deny_extended()
    if denied:
        return denied
    if routines_locked() and not _grownup():
        return _needs_grownup('A grown-up needs to unlock the routines to change the steps.')
    data = request.get_json(silent=True) or {}
    routine = 'bedtime' if data.get('routine') == 'bedtime' else 'morning'
    title = sanitize_text(str(data.get('title') or '')).strip()[:60]
    if not title:
        return jsonify({'ok': False, 'error': 'Give the step a name.'}), 400
    emoji = sanitize_text(str(data.get('emoji') or '⭐')).strip()[:16] or '⭐'
    child = sanitize_text(str(data.get('child') or '')).strip()
    if child and child not in _children():
        child = ''
    last = MavaeRoutineItem.query.filter_by(routine=routine).order_by(MavaeRoutineItem.sort_order.desc()).first()
    item = MavaeRoutineItem(routine=routine, title=title, emoji=emoji, child_name=child or None,
                            sort_order=(last.sort_order + 1) if last else 0, created_by=_actor())
    db.session.add(item)
    db.session.commit()
    return jsonify({'ok': True, 'id': item.id})


def _step_fields(data: dict, item: MavaeRoutineItem | None = None):
    title = sanitize_text(str(data.get('title') if 'title' in data else (item.title if item else ''))).strip()[:60]
    if not title:
        return None, 'Give the step a name.'
    emoji = sanitize_text(str(data.get('emoji') if 'emoji' in data else (item.emoji if item else '⭐'))).strip()[:16] or '⭐'
    child = sanitize_text(str(data.get('child') if 'child' in data else (item.child_name if item else '') or '')).strip()
    return {'title': title, 'emoji': emoji, 'child_name': child if child in _children() else None}, ''


@main_bp.route('/api/mavae/routines/items/<int:item_id>', methods=['POST'])
def api_mavae_routine_edit(item_id: int):
    """Change a step's picture, words or who it's for."""
    denied = _deny_extended()
    if denied:
        return denied
    if routines_locked() and not _grownup():
        return _needs_grownup('A grown-up needs to unlock the routines to change the steps.')
    item = db.session.get(MavaeRoutineItem, item_id)
    if not item or not item.active:
        return jsonify({'ok': False, 'error': 'Not found.'}), 404
    fields, error = _step_fields(request.get_json(silent=True) or {}, item)
    if error:
        return jsonify({'ok': False, 'error': error}), 400
    for k, v in fields.items():
        setattr(item, k, v)
    db.session.commit()
    return jsonify({'ok': True, 'id': item.id})


@main_bp.route('/api/mavae/routines/reorder', methods=['POST'])
def api_mavae_routine_reorder():
    """Put a routine's steps in the order given (ids). Steps not listed keep their place after them."""
    denied = _deny_extended()
    if denied:
        return denied
    if routines_locked() and not _grownup():
        return _needs_grownup('A grown-up needs to unlock the routines to change the steps.')
    data = request.get_json(silent=True) or {}
    routine = 'bedtime' if data.get('routine') == 'bedtime' else 'morning'
    items = MavaeRoutineItem.query.filter_by(routine=routine, active=True).order_by(MavaeRoutineItem.sort_order, MavaeRoutineItem.id).all()
    by_id = {i.id: i for i in items}
    wanted = []
    for raw in data.get('ids') or []:
        try:
            item = by_id.get(int(raw))
        except (TypeError, ValueError):
            continue
        if item and item not in wanted:
            wanted.append(item)
    ordered = wanted + [i for i in items if i not in wanted]
    for n, item in enumerate(ordered):
        item.sort_order = n
    db.session.commit()
    return jsonify({'ok': True, 'ids': [i.id for i in ordered]})


@main_bp.route('/api/mavae/routines/items/<int:item_id>/remove', methods=['POST'])
def api_mavae_routine_remove(item_id: int):
    denied = _deny_extended()
    if denied:
        return denied
    if routines_locked() and not _grownup():
        return _needs_grownup('A grown-up needs to unlock the routines to change the steps.')
    item = db.session.get(MavaeRoutineItem, item_id)
    if not item:
        return jsonify({'ok': False, 'error': 'Not found.'}), 404
    item.active = False
    db.session.commit()
    return jsonify({'ok': True})
