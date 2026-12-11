"""The Mavae Android app's walkie-talkie, and the one feed the app's background service listens to.

Walkie-talkie (push to talk):
    POST /api/talk                      multipart: audio (m4a/aac/ogg/webm, up to 60 s), to (names, comma separated), seconds
    GET  /api/talk/clip/<id>            the clip (its sender or the person it was sent to)
    POST /api/talk/clip/<id>/heard      played on the phone
    GET  /api/talk/recent               the last clips to and from you (the app's talk screen)

Phone events (the app's "Ready for calls" service, with the app's Home Hub sign-in):
    GET  /api/phone/events?wait=25&have=<room>&note=<id>&talk=<id>&msg=<id>
        -> {ringing: [...], notes: [...], note_top, talk: [...], talk_top, msgs: [...], msg_top, app: {build, version}}
    Holds the answer (up to `wait` seconds) until something is new: a call starts or stops ringing, a Home Hub
    notice arrives (messages, memos...), or someone talks to you. A first look (note/talk missing) only starts
    the counts, so a phone that was off doesn't replay yesterday.
"""
from __future__ import annotations

import os
import time
import uuid
from datetime import datetime, timedelta

from flask import current_app, jsonify, request, send_file

from . import main_bp
from ..models import TalkClip, db
from ..security import sanitize_text
from .call_rooms import _family, notes_for, on_end, ringing_now
from .communication import _call_member
from ..services import call_rooms as rooms

MAX_TALK_SECONDS = 60
MAX_TALK_BYTES = 4 * 1024 * 1024
KEEP_HOURS = 24
AUDIO = {'.m4a': 'audio/mp4', '.aac': 'audio/aac', '.mp4': 'audio/mp4', '.ogg': 'audio/ogg', '.webm': 'audio/webm', '.3gp': 'audio/3gpp'}


def _talk_dir() -> str:
    base = current_app.config.get('UPLOAD_FOLDER') or os.path.join(current_app.root_path, '..', 'uploads')
    path = os.path.join(base, 'talk')
    os.makedirs(path, exist_ok=True)
    return path


def _clip_json(c: TalkClip) -> dict:
    return {'id': c.id, 'from': c.sender, 'to': c.recipient, 'seconds': round(c.seconds or 0, 1),
            'at': c.created_at.isoformat() + 'Z' if c.created_at else '', 'heard': bool(c.heard_at),
            'url': f'/api/talk/clip/{c.id}'}


def _tidy() -> None:
    """Clips are for the moment: they go after a day."""
    old = TalkClip.query.filter(TalkClip.created_at < datetime.utcnow() - timedelta(hours=KEEP_HOURS)).all()
    if not old:
        return
    names = {c.file_name for c in old}
    for c in old:
        db.session.delete(c)
    db.session.flush()
    still = {c.file_name for c in TalkClip.query.filter(TalkClip.file_name.in_(names)).all()}
    for n in names - still:
        try:
            os.remove(os.path.join(_talk_dir(), n))
        except OSError:
            pass
    db.session.commit()


@main_bp.route('/api/talk', methods=['POST'])
def api_talk_send():
    me = _call_member()
    if not me:
        return jsonify({'ok': False, 'error': 'Please sign in'}), 401
    family = _family()
    raw = request.form.get('to') or ''
    to = []
    for n in raw.split(','):
        n = sanitize_text(n).strip()
        if n and n != me and n in family and n not in to:
            to.append(n)
    if not to:
        return jsonify({'ok': False, 'error': 'Pick who to talk to.'}), 400
    f = request.files.get('audio')
    ext = os.path.splitext((f.filename if f else '') or '')[1].lower()
    if not f or ext not in AUDIO:
        return jsonify({'ok': False, 'error': 'No recording came through.'}), 400
    data = f.read(MAX_TALK_BYTES + 1)
    if len(data) > MAX_TALK_BYTES:
        return jsonify({'ok': False, 'error': 'That recording is too long (one minute at most).'}), 400
    if len(data) < 200:
        return jsonify({'ok': False, 'error': 'That was too short to hear anything.'}), 400
    try:
        seconds = max(0.0, min(float(request.form.get('seconds') or 0), MAX_TALK_SECONDS))
    except ValueError:
        seconds = 0.0
    name = f'{uuid.uuid4().hex}{ext}'
    with open(os.path.join(_talk_dir(), name), 'wb') as out:
        out.write(data)
    rows = [TalkClip(sender=me, recipient=n, file_name=name, seconds=seconds) for n in to]
    db.session.add_all(rows)
    db.session.commit()
    try:
        _tidy()
    except Exception:  # noqa: BLE001 - tidying never stops a message
        db.session.rollback()
    return jsonify({'ok': True, 'sent': to, 'seconds': seconds})


@main_bp.route('/api/talk/clip/<int:clip_id>', methods=['GET'])
def api_talk_clip(clip_id: int):
    me = _call_member()
    c = db.session.get(TalkClip, clip_id)
    if not me or not c or me not in (c.sender, c.recipient):
        return jsonify({'ok': False, 'error': 'Not found'}), 404
    path = os.path.join(_talk_dir(), c.file_name)
    if not os.path.exists(path):
        return jsonify({'ok': False, 'error': 'That clip is gone.'}), 404
    return send_file(path, mimetype=AUDIO.get(os.path.splitext(c.file_name)[1], 'audio/mp4'), max_age=0)


@main_bp.route('/api/talk/clip/<int:clip_id>/heard', methods=['POST'])
def api_talk_heard(clip_id: int):
    me = _call_member()
    c = db.session.get(TalkClip, clip_id)
    if not me or not c or c.recipient != me:
        return jsonify({'ok': False, 'error': 'Not found'}), 404
    if not c.heard_at:
        c.heard_at = datetime.utcnow()
        db.session.commit()
    return jsonify({'ok': True})


@main_bp.route('/api/talk/recent', methods=['GET'])
def api_talk_recent():
    me = _call_member()
    if not me:
        return jsonify({'ok': False, 'error': 'Please sign in'}), 401
    rows = (TalkClip.query.filter((TalkClip.recipient == me) | (TalkClip.sender == me))
            .order_by(TalkClip.id.desc()).limit(60).all())
    out, seen = [], set()
    for c in rows:                                     # one send to three people is one line for the sender
        key = (c.sender, c.file_name) if c.sender == me else c.id
        if key in seen:
            continue
        seen.add(key)
        item = _clip_json(c)
        if c.sender == me:
            item['to'] = ', '.join(sorted({x.recipient for x in rows if x.file_name == c.file_name}))
        out.append(item)
    return jsonify({'ok': True, 'me': me, 'family': [n for n in _family() if n != me], 'clips': out[:20]})


def _talk_new(me: str, after_id: int | None) -> tuple[list[dict], int]:
    latest = TalkClip.query.filter(TalkClip.recipient == me).order_by(TalkClip.id.desc()).first()
    top = latest.id if latest else 0
    if after_id is None:
        return [], top
    recent = datetime.utcnow() - timedelta(minutes=10)
    rows = (TalkClip.query.filter(TalkClip.recipient == me, TalkClip.id > after_id, TalkClip.heard_at.is_(None),
                                  TalkClip.created_at >= recent).order_by(TalkClip.id.asc()).limit(10).all())
    return [_clip_json(c) for c in rows], max([top] + [c.id for c in rows])


def _mavae_new(me: str, after_id: int | None) -> tuple[list[dict], int]:
    """New Mavae messages to `me` (the app's Messages tab), once per send."""
    from ..models import MavaeMessage
    q = MavaeMessage.query.filter(db.func.lower(MavaeMessage.to_member) == me.lower())
    latest = q.order_by(MavaeMessage.id.desc()).first()
    top = latest.id if latest else 0
    if after_id is None:
        return [], top
    recent = datetime.utcnow() - timedelta(minutes=10)
    rows = q.filter(MavaeMessage.id > after_id, MavaeMessage.read_at.is_(None), MavaeMessage.created_at >= recent) \
        .order_by(MavaeMessage.id.asc()).limit(20).all()
    out, seen = [], set()
    for m in rows:
        if (m.batch or m.id) in seen:
            continue
        seen.add(m.batch or m.id)
        out.append({'id': m.id, 'from': m.from_name or '', 'text': (m.text or '')[:300], 'kind': m.kind or 'message',
                    'voice': bool(m.audio_filename), 'video': bool(m.video_filename)})
    return out, max([top] + [m.id for m in rows])


def _int_or_none(v):
    try:
        return int(v) if v not in (None, '') else None
    except ValueError:
        return None


@main_bp.route('/api/phone/events', methods=['GET'])
def api_phone_events():
    me = _call_member()
    if not me:
        return jsonify({'ok': False, 'error': 'Please sign in'}), 401
    rooms.sweep(on_end=on_end)
    try:
        wait = max(0.0, min(25.0, float(request.args.get('wait') or 0)))
    except ValueError:
        wait = 0.0
    have = str(request.args.get('have') or '')
    note_after = _int_or_none(request.args.get('note'))
    talk_after = _int_or_none(request.args.get('talk'))
    msg_after = _int_or_none(request.args.get('msg'))
    end = time.monotonic() + wait
    from .mavae_android import _apk_info
    app_info = {k: v for k, v in _apk_info().items() if k in ('available', 'build', 'version')}
    while True:
        ringing = ringing_now(me)
        notes, note_top = notes_for(me, note_after)
        talk, talk_top = _talk_new(me, talk_after)
        msgs, msg_top = _mavae_new(me, msg_after)
        changed = (ringing[0]['room'] if ringing else '') != have or notes or talk or msgs \
            or note_after is None or talk_after is None or msg_after is None
        if changed or time.monotonic() >= end:
            return jsonify({'ok': True, 'me': me, 'ringing': ringing, 'notes': notes, 'note_top': note_top,
                            'talk': talk, 'talk_top': talk_top, 'msgs': msgs, 'msg_top': msg_top, 'app': app_info})
        db.session.rollback()                          # see what other requests saved meanwhile
        time.sleep(1.5)
