"""Mavae the teacher and storyteller in Home Hub. Courses, lessons, quizzes,
assignments, report cards, stories and the book library all live in MILLITOP
(server/mavae-study.mjs); this module only says who is asking and passes the
request through with the shared bridge key.

Every person needs an email there. Family members without one (usually the
kids) get a stable Home Hub-only address, so their stories and progress are
still their own. On a shared screen a grown-up can let a child listen as
themselves (never the other way round)."""
from __future__ import annotations

import base64
import json
import re

import requests
from flask import Response, jsonify, render_template, request, session

from . import main_bp
from .mavae import _bridge, _who

# Actions the dashboard knows (mavae-study.mjs ACTIONS) and how long each may take:
# anything that asks the model to write can run for minutes.
_ACTIONS = {
    'library': 30, 'book.add_text': 120, 'course.create': 480, 'course.get': 30, 'course.enrol': 30,
    'course.rebuild': 30, 'lesson.plan': 60,
    'lesson.start': 300, 'lesson.ask': 180, 'lesson.check': 180, 'quiz.create': 300, 'quiz.get': 30,
    'quiz.submit': 180, 'assignment.create': 180, 'assignment.submit': 240, 'grades': 30,
    'report.card': 240, 'story.start': 300, 'story.next': 240, 'story.ask': 120, 'story.get': 30,
    'story.list': 30, 'book.read': 120, 'story.audio': 30, 'audio.prepare': 30, 'audio.ready': 30,
}
_VOICE = re.compile(r'^[a-z]{2}_[a-z]{2,20}$')
# Feelings a story line can carry (MILLITOP mavae-stories.mjs LINE_MOODS).
_MOODS = {'warm', 'gentle', 'calm', 'sleepy', 'excited', 'playful', 'happy', 'curious', 'sad', 'sympathetic',
          'scared', 'suspense', 'angry', 'proud', 'serious', 'teaching'}
_MAX_UPLOAD = 40 * 1024 * 1024
_HEADERS = {'User-Agent': 'HomeHub-Mavae/1'}


def _identity(name: str) -> dict:
    """{name, email, kind} for one family member as MILLITOP's study service sees them."""
    from ..models import FamilyMember
    from ..permissions import is_admin_name
    from ..services import gold_stars as gs
    row = FamilyMember.query.filter_by(name=name).first()
    email = (getattr(row, 'email', '') or '').strip().lower()
    if '@' not in email or email.endswith('.local'):
        slug = re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')[:40] or 'member'
        email = f"hub-{getattr(row, 'id', 0) or 0}-{slug}@homehub.invalid"
    kind = 'admin' if is_admin_name(name) else 'child' if gs.resolve_child(name) else 'adult'
    return {'name': name, 'email': email, 'kind': kind}


def _acting_as(member: str, listener) -> str:
    """Who the request is for: yourself, or (for a grown-up or the shared screen) one of the kids."""
    from ..permissions import is_admin_name, is_system_account
    from ..services import gold_stars as gs
    wanted = str(listener or '').strip()[:128]
    if not wanted or wanted == member:
        return member
    child = gs.resolve_child(wanted)
    if child and (is_admin_name(member) or is_system_account(member) or not gs.resolve_child(member)):
        return child
    return member


def _people() -> dict:
    """Everyone's study identity, for naming students."""
    from ..models import FamilyMember
    from ..permissions import is_system_account
    return {m.name: _identity(m.name) for m in FamilyMember.query.all() if m.name and not is_system_account(m.name)}


def _member_payload(member: str) -> dict:
    household = _who(member)
    return {'member': _identity(member), 'admin_emails': household['admin_emails']}


def _upstream_error(response) -> tuple[dict, int]:
    try:
        data = response.json()
    except ValueError:
        data = {}
    message = data.get('error') if isinstance(data, dict) else None
    return {'ok': False, 'error': message or 'Mavae couldn\'t finish that. Please try again.'}, response.status_code


@main_bp.route('/api/mavae/study', methods=['POST'])
def api_mavae_study():
    member = (session.get('current_member') or '').strip()
    if not member:
        return jsonify({'ok': False, 'error': 'Sign in first.'}), 401
    data = request.get_json(silent=True) or {}
    action = str(data.get('action') or '')
    if action not in _ACTIONS:
        return jsonify({'ok': False, 'error': 'Unknown study action.'}), 400
    args = data.get('args') if isinstance(data.get('args'), dict) else {}
    person = _acting_as(member, data.get('listener'))
    if action == 'course.create' and isinstance(args.get('students'), list):
        # The page names students; MILLITOP needs their study emails.
        people = _people()
        args = {**args, 'students': [{'email': people[n]['email'], 'name': n}
                                     for n in args['students'] if isinstance(n, str) and n in people][:30]}
    if action == 'grades' or action == 'report.card':
        target = args.get('student')
        if isinstance(target, str) and target:
            found = _people().get(target)
            args = {**args, 'email': found['email'] if found else target}
    url, key = _bridge()
    if not key:
        return jsonify({'ok': False, 'error': "Mavae isn't connected to MILLITOP yet."}), 503
    try:
        response = requests.post(f"{url}/api/hub/mavae/study",
                                 json={**_member_payload(person), 'action': action, 'args': args},
                                 headers={**_HEADERS, 'x-hub-key': key}, timeout=(10, _ACTIONS[action]))
    except requests.Timeout:
        return jsonify({'ok': False, 'error': 'Mavae is still working on that. Give her a minute and try again.'}), 504
    except requests.RequestException:
        return jsonify({'ok': False, 'error': "I can't reach Mavae right now."}), 502
    if response.status_code != 200:
        body, status = _upstream_error(response)
        return jsonify(body), status
    try:
        body = response.json()
    except ValueError:
        return jsonify({'ok': False, 'error': 'Mavae sent back something unexpected.'}), 502
    return jsonify({'ok': True, 'as': person, **(body if isinstance(body, dict) else {})})


@main_bp.route('/api/mavae/study/upload', methods=['POST'])
def api_mavae_study_upload():
    """An EPUB, PDF or text file for the library (sent as the raw request body)."""
    member = (session.get('current_member') or '').strip()
    if not member:
        return jsonify({'ok': False, 'error': 'Sign in first.'}), 401
    if (request.content_length or 0) > _MAX_UPLOAD:
        return jsonify({'ok': False, 'error': 'That file is too large (40 MB at most).'}), 413
    data = request.get_data(cache=False)
    if not data:
        return jsonify({'ok': False, 'error': 'No file was sent.'}), 400
    if len(data) > _MAX_UPLOAD:
        return jsonify({'ok': False, 'error': 'That file is too large (40 MB at most).'}), 413
    person = _acting_as(member, request.args.get('listener'))
    payload = _member_payload(person)
    header = base64.b64encode(json.dumps({**payload['member'], 'admin_emails': payload['admin_emails']}).encode()).decode()
    url, key = _bridge()
    if not key:
        return jsonify({'ok': False, 'error': "Mavae isn't connected to MILLITOP yet."}), 503
    params = {'name': str(request.args.get('name') or 'book')[:300]}
    if request.args.get('audience') in ('kids', 'adults'):
        params['audience'] = request.args['audience']
    try:
        response = requests.post(f"{url}/api/hub/mavae/study/upload", params=params, data=data,
                                 headers={**_HEADERS, 'x-hub-key': key, 'x-mavae-member': header,
                                          'Content-Type': 'application/octet-stream'}, timeout=(10, 180))
    except requests.RequestException:
        return jsonify({'ok': False, 'error': "I can't reach Mavae right now."}), 502
    if response.status_code != 200:
        body, status = _upstream_error(response)
        return jsonify(body), status
    return jsonify({'ok': True, **response.json()})


@main_bp.route('/api/mavae/study/speech', methods=['POST'])
def api_mavae_study_speech():
    """One line of a story or lesson in Mavae's (or a character's) expressive voice, with the
    line's feeling (204 when her voice isn't available; the page never uses another voice)."""
    if not (session.get('current_member') or '').strip():
        return jsonify({'ok': False, 'error': 'Sign in first.'}), 401
    body = request.get_json(silent=True) or {}
    text = str(body.get('text') or '').strip()[:600]
    voice = str(body.get('voice') or '').strip()
    mood = str(body.get('mood') or '').strip().lower()
    url, key = _bridge()
    if not text or not key:
        return Response(status=204)
    payload = {'text': text, 'style': 'story', **({'voice': voice} if _VOICE.match(voice) else {}),
               **({'mood': mood} if mood in _MOODS else {})}
    try:
        upstream = requests.post(f"{url}/api/hub/mavae/speech", json=payload,
                                 headers={**_HEADERS, 'x-hub-key': key}, timeout=(10, 150))
    except requests.RequestException:
        return Response(status=204)
    ctype = upstream.headers.get('Content-Type', '')
    if upstream.status_code != 200 or not ctype.startswith('audio/'):
        return Response(status=204)
    return Response(upstream.content, mimetype=ctype.split(';')[0], headers={'Cache-Control': 'no-store'})


@main_bp.route('/mavae/stories', methods=['GET'])
@main_bp.route('/mavae/stories/<any(story, books, learn):tab>', methods=['GET'])
def mavae_stories_page(tab: str = ''):
    """Kids' corner: stories, read-alouds and learning with Mavae."""
    from ..permissions import is_admin_name, is_system_account
    from ..services import gold_stars as gs
    member = (session.get('current_member') or '').strip()
    grown_up = is_admin_name(member) or is_system_account(member) or not gs.resolve_child(member)
    kids = gs.children() if grown_up else [gs.resolve_child(member)]
    return render_template('mavae_stories.html', actor=member, grown_up=grown_up, kids=kids,
                           listener=request.args.get('listener') or '', start=tab or request.args.get('start') or '')
