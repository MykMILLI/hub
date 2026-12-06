"""Fitness social: follow family members, a feed of workouts, records and wins to cheer and
comment on, share cards (pictures) for Instagram or texts, and an opt-in public profile.

Privacy: posts are for the family unless the person makes one public. Kids' posts never
go public, and nothing about a child's weight is ever posted.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import uuid
from datetime import datetime, timedelta
from xml.sax.saxutils import escape as xml_escape

from flask import Response, current_app, jsonify, render_template, request, send_from_directory, url_for

from . import main_bp
from .. import db
from ..models import FamilyMember, FitnessCheer, FitnessComment, FitnessFollow, FitnessPost, FitnessProfile, FitnessWorkout
from ..security import sanitize_text
from ..services import share_card
from .fitness import _minor, _num, _profile, _public_base, _streak, _viewer, _whose

KINDS = {'workout', 'pr', 'goal', 'streak', 'weight', 'photo', 'note'}
CHEERS = ['🔥', '💪', '👏', '🎉', '❤️', '😮']
ICON = {'workout': '🏋️', 'pr': '🏆', 'goal': '🎯', 'streak': '🔥', 'weight': '📉', 'photo': '📸', 'note': '⭐'}
PHOTO_TYPES = {'.jpg', '.jpeg', '.png', '.webp', '.gif'}
KG_LB = 2.20462


def _photo_dir() -> str:
    base = current_app.config.get('UPLOAD_FOLDER') or os.path.join(current_app.root_path, '..', 'uploads')
    path = os.path.join(base, 'fitness_posts')
    os.makedirs(path, exist_ok=True)
    return path


def _family() -> list[str]:
    from ..permissions import is_system_account
    return [m.name for m in FamilyMember.query.order_by(FamilyMember.added_at).all()
            if not is_system_account(m.name) and (m.access_tier or 'immediate') != 'extended']


def _imperial(member: str) -> bool:
    row = _profile(member)
    return (row.units if row else 'imperial') != 'metric'


def _w(member: str, kg: float) -> str:
    return f'{kg * KG_LB:.0f} lb' if _imperial(member) else f'{kg:.1f} kg'


# ---------------------------------------------------------------- making posts (also called by other Fitness code)
def add_post(member: str, kind: str, title: str, body: str = '', data: dict | None = None, *, visibility: str = 'family',
             workout_id: int | None = None, photo: str | None = None, auto: bool = False) -> FitnessPost | None:
    row = _profile(member)
    if auto and row is not None and row.auto_share is False:
        return None
    minor = _minor(member, row)
    if minor and kind == 'weight':
        return None
    if minor and visibility == 'public':
        visibility = 'family'
    if workout_id and FitnessPost.query.filter_by(member_name=member, workout_id=workout_id, kind=kind).first():
        return None
    post = FitnessPost(member_name=member, kind=kind if kind in KINDS else 'note', title=sanitize_text(title)[:160],
                       body=sanitize_text(body or '')[:1000], data_json=json.dumps(data or {})[:4000],
                       visibility=visibility if visibility in {'family', 'public', 'private'} else 'family',
                       workout_id=workout_id, photo=photo)
    db.session.add(post)
    return post


def workout_stats(member: str, w: FitnessWorkout) -> list[tuple[str, str]]:
    out = [(f'{w.duration_min} min', 'time')]
    if w.distance_m:
        out.append((f'{w.distance_m / 1609.34:.1f} mi' if _imperial(member) else f'{w.distance_m / 1000:.1f} km', 'distance'))
    if w.calories:
        out.append((f'{round(w.calories):,}', 'calories'))
    if w.avg_hr:
        out.append((f'{w.avg_hr} bpm', 'avg heart rate'))
    sets = json.loads(w.sets_json or '[]')
    if sets and len(out) < 4:
        out.append((str(len(sets)), 'sets'))
    return out[:4]


def post_workout(member: str, w: FitnessWorkout) -> None:
    """After a workout is saved or synced: a feed post, plus one for each new personal record."""
    add_post(member, 'workout', w.title or 'Workout', w.notes or '', {'stats': workout_stats(member, w), 'kind': w.kind},
             workout_id=w.id, auto=True)
    for pr in new_records(member, w):
        add_post(member, 'pr', f"{pr['exercise']}: {_w(member, pr['kg'])} × {pr['reps']}", '',
                 {'stats': [(_w(member, pr['kg']), 'new best')] + ([(f"+{_w(member, pr['kg'] - pr['before'])}", 'vs last best')] if pr['before'] else [])},
                 workout_id=w.id, auto=True)


def new_records(member: str, w: FitnessWorkout) -> list[dict]:
    """Heaviest set per exercise in this workout that beats every earlier workout."""
    best_now: dict = {}
    for s in json.loads(w.sets_json or '[]'):
        name, kg = (s.get('exercise') or '').strip(), s.get('weight_kg')
        if name and kg and (name not in best_now or kg > best_now[name]['kg']):
            best_now[name] = {'kg': kg, 'reps': s.get('reps') or 1}
    if not best_now:
        return []
    before: dict = {}
    for old in FitnessWorkout.query.filter(FitnessWorkout.member_name == member, FitnessWorkout.id != w.id,
                                           FitnessWorkout.started_at < w.started_at, FitnessWorkout.sets_json.isnot(None)).all():
        for s in json.loads(old.sets_json or '[]'):
            name, kg = (s.get('exercise') or '').strip(), s.get('weight_kg')
            if name in best_now and kg:
                before[name] = max(before.get(name, 0), kg)
    out = []
    for name, b in best_now.items():
        if name in before and b['kg'] > before[name]:
            out.append({'exercise': name, 'kg': b['kg'], 'reps': b['reps'], 'before': before[name]})
    return out[:3]


# ---------------------------------------------------------------- reading the feed
def _can_see(viewer: str, p: FitnessPost) -> bool:
    if p.member_name.lower() == (viewer or '').lower():
        return True
    return p.visibility in {'family', 'public'} and bool(viewer)


def _post_json(p: FitnessPost, viewer: str | None, public: bool = False) -> dict:
    cheers = FitnessCheer.query.filter_by(post_id=p.id).all()
    counts: dict = {}
    for c in cheers:
        counts[c.emoji] = counts.get(c.emoji, 0) + 1
    data = json.loads(p.data_json or '{}')
    out = {'id': p.id, 'member': p.member_name, 'kind': p.kind, 'icon': ICON.get(p.kind, '⭐'), 'title': p.title, 'body': p.body or '',
           'stats': data.get('stats') or [], 'visibility': p.visibility, 'at': p.created_at.isoformat() + 'Z',
           'cheers': [{'emoji': e, 'n': n} for e, n in counts.items()], 'cheer_total': len(cheers)}
    if public:
        out['photo'] = url_for('main.fitness_public_photo', token=p.token) if p.photo and p.token else ''
        return out
    out.update(photo=f'/fitness/post-photo/{p.id}' if p.photo else '', mine=bool(viewer) and p.member_name.lower() == viewer.lower(),
               my_cheer=next((c.emoji for c in cheers if viewer and c.member_name.lower() == viewer.lower()), None),
               cheered_by=[c.member_name for c in cheers][:8],
               comments=[{'id': c.id, 'member': c.member_name, 'text': c.text, 'at': c.created_at.isoformat() + 'Z'}
                         for c in FitnessComment.query.filter_by(post_id=p.id).order_by(FitnessComment.id).limit(20)],
               share_url=f"{_public_base(request.args.get('origin'))}/s/{p.token}" if p.token else '',
               card=f'/fitness/card/{p.id}.png')
    return out


@main_bp.route('/api/fitness/feed', methods=['GET', 'POST'])
def api_fitness_feed():
    viewer = _viewer()
    if not viewer:
        return jsonify({'ok': False, 'error': 'Please sign in'}), 401
    if request.method == 'POST':
        member, denied = _whose(request.form.get('member') or (request.get_json(silent=True) or {}).get('member'))
        if denied:
            return denied
        data = request.form if (request.form or request.files) else (request.get_json(silent=True) or {})
        title = sanitize_text(str(data.get('title') or '')).strip()
        if not title:
            return jsonify({'ok': False, 'error': 'Write a title for your post.'}), 400
        photo = None
        f = request.files.get('photo')
        if f and f.filename:
            ext = os.path.splitext(f.filename)[1].lower()
            if ext not in PHOTO_TYPES:
                return jsonify({'ok': False, 'error': 'Photos only (jpg, png, webp or gif).'}), 400
            raw = f.read(15 * 1024 * 1024 + 1)
            if len(raw) > 15 * 1024 * 1024:
                return jsonify({'ok': False, 'error': 'That photo is too big (15 MB max).'}), 400
            photo = f'{uuid.uuid4().hex}{ext}'
            with open(os.path.join(_photo_dir(), photo), 'wb') as out:
                out.write(raw)
        kind = str(data.get('kind') or ('photo' if photo else 'note'))
        stats = []
        wid = int(_num(data.get('workout_id'), 1, 1e12) or 0) or None
        if wid:
            w = FitnessWorkout.query.filter_by(id=wid, member_name=member).first()
            if w:
                stats = workout_stats(member, w)
        post = add_post(member, kind, title, str(data.get('body') or ''), {'stats': stats}, visibility=str(data.get('visibility') or 'family'),
                        photo=photo)
        if post is None:
            return jsonify({'ok': False, 'error': "That can't be posted."}), 400
        if post.visibility == 'public':
            post.token = secrets.token_urlsafe(12)
        db.session.commit()
        return jsonify({'ok': True, 'post': _post_json(post, viewer)})

    scope = request.args.get('scope') or 'following'
    member = sanitize_text(request.args.get('member') or '')[:128]
    q = FitnessPost.query
    if scope == 'mine' or member:
        q = q.filter(FitnessPost.member_name == (member or viewer))
    elif scope == 'following':
        follows = [f.followee for f in FitnessFollow.query.filter_by(follower=viewer).all()]
        q = q.filter(FitnessPost.member_name.in_(follows + [viewer]))
    before = int(_num(request.args.get('before'), 1, 1e12) or 0)
    if before:
        q = q.filter(FitnessPost.id < before)
    posts = [p for p in q.order_by(FitnessPost.id.desc()).limit(60).all() if _can_see(viewer, p)][:20]
    following = {f.followee for f in FitnessFollow.query.filter_by(follower=viewer).all()}
    people = [{'name': n, 'following': n in following, 'me': n.lower() == viewer.lower()} for n in _family()]
    row = _profile(viewer)
    return jsonify({'ok': True, 'posts': [_post_json(p, viewer) for p in posts], 'people': people, 'cheers': CHEERS,
                    'settings': {'auto_share': row.auto_share is not False if row else True, 'public_on': bool(row and row.public_on),
                                 'public_slug': (row.public_slug if row else '') or '', 'public_bio': (row.public_bio if row else '') or '',
                                 'public_url': f"{_public_base(request.args.get('origin'))}/p/{row.public_slug}" if row and row.public_on and row.public_slug else '',
                                 'can_go_public': not _minor(viewer, row)}})


@main_bp.route('/api/fitness/feed/<int:pid>', methods=['POST'])
def api_fitness_post(pid: int):
    viewer = _viewer()
    p = db.session.get(FitnessPost, pid)
    if not viewer or not p or not _can_see(viewer, p):
        return jsonify({'ok': False, 'error': 'Not found'}), 404
    data = request.get_json(silent=True) or {}
    action = data.get('action')
    mine = p.member_name.lower() == viewer.lower()
    if action == 'cheer':
        emoji = data.get('emoji') if data.get('emoji') in CHEERS else '🔥'
        c = FitnessCheer.query.filter_by(post_id=p.id, member_name=viewer).first()
        if c and c.emoji == emoji:
            db.session.delete(c)                     # tapping the same cheer again takes it back
        elif c:
            c.emoji = emoji
        else:
            db.session.add(FitnessCheer(post_id=p.id, member_name=viewer, emoji=emoji))
    elif action == 'comment':
        text = sanitize_text(str(data.get('text') or '')).strip()[:500]
        if not text:
            return jsonify({'ok': False, 'error': 'Write something first.'}), 400
        db.session.add(FitnessComment(post_id=p.id, member_name=viewer, text=text))
    elif action == 'uncomment':
        FitnessComment.query.filter_by(id=int(_num(data.get('id'), 1, 1e12) or 0), post_id=p.id, member_name=viewer).delete()
    elif action == 'visibility' and mine:
        vis = data.get('visibility')
        if vis not in {'family', 'public', 'private'}:
            return jsonify({'ok': False, 'error': 'Unknown choice'}), 400
        if vis == 'public' and _minor(viewer, _profile(viewer)):
            return jsonify({'ok': False, 'error': "Kids' posts stay in the family."}), 403
        p.visibility = vis
        if vis == 'public' and not p.token:
            p.token = secrets.token_urlsafe(12)
        if vis != 'public':
            p.token = None                           # the old share link stops working
    elif action == 'delete' and mine:
        FitnessCheer.query.filter_by(post_id=p.id).delete()
        FitnessComment.query.filter_by(post_id=p.id).delete()
        if p.photo:
            try:
                os.remove(os.path.join(_photo_dir(), p.photo))
            except OSError:
                pass
        db.session.delete(p)
        db.session.commit()
        return jsonify({'ok': True, 'deleted': True})
    else:
        return jsonify({'ok': False, 'error': 'Not allowed'}), 403
    db.session.commit()
    return jsonify({'ok': True, 'post': _post_json(p, viewer)})


@main_bp.route('/api/fitness/follow', methods=['POST'])
def api_fitness_follow():
    viewer = _viewer()
    if not viewer:
        return jsonify({'ok': False, 'error': 'Please sign in'}), 401
    data = request.get_json(silent=True) or {}
    who = next((n for n in _family() if n.lower() == str(data.get('member') or '').lower()), None)
    if not who or who.lower() == viewer.lower():
        return jsonify({'ok': False, 'error': 'Pick someone in the family.'}), 400
    row = FitnessFollow.query.filter_by(follower=viewer, followee=who).first()
    if data.get('follow', True) and not row:
        db.session.add(FitnessFollow(follower=viewer, followee=who))
    elif not data.get('follow', True) and row:
        db.session.delete(row)
    db.session.commit()
    return jsonify({'ok': True, 'following': bool(data.get('follow', True))})


@main_bp.route('/api/fitness/social-settings', methods=['POST'])
def api_fitness_social_settings():
    viewer = _viewer()
    if not viewer:
        return jsonify({'ok': False, 'error': 'Please sign in'}), 401
    data = request.get_json(silent=True) or {}
    row = _profile(viewer, create=True)
    if 'auto_share' in data:
        row.auto_share = bool(data['auto_share'])
    if 'public_on' in data:
        if data['public_on'] and _minor(viewer, row):
            return jsonify({'ok': False, 'error': "Kids' fitness stays in the family."}), 403
        row.public_on = bool(data['public_on'])
        if row.public_on and not row.public_slug:
            base = re.sub(r'[^a-z0-9]+', '-', viewer.lower()).strip('-')[:24] or 'me'
            slug = base
            while FitnessProfile.query.filter(FitnessProfile.public_slug == slug, FitnessProfile.id != row.id).first():
                slug = f'{base}-{secrets.token_hex(2)}'
            row.public_slug = slug
    if 'public_slug' in data and data['public_slug']:
        slug = re.sub(r'[^a-z0-9-]+', '', str(data['public_slug']).lower())[:40].strip('-')
        if len(slug) < 3:
            return jsonify({'ok': False, 'error': 'Use at least 3 letters or numbers for your link.'}), 400
        if FitnessProfile.query.filter(FitnessProfile.public_slug == slug, FitnessProfile.id != row.id).first():
            return jsonify({'ok': False, 'error': 'That link name is taken.'}), 400
        row.public_slug = slug
    if 'public_bio' in data:
        row.public_bio = sanitize_text(str(data['public_bio'] or ''))[:300]
    db.session.commit()
    return jsonify({'ok': True, 'public_url': f"{_public_base(data.get('origin'))}/p/{row.public_slug}" if row.public_on and row.public_slug else ''})


# ---------------------------------------------------------------- pictures
def _card_png(p: FitnessPost) -> bytes:
    photo = None
    if p.photo:
        try:
            with open(os.path.join(_photo_dir(), p.photo), 'rb') as f:
                photo = f.read()
        except OSError:
            photo = None
    data = json.loads(p.data_json or '{}')
    stats = [tuple(s) for s in (data.get('stats') or []) if isinstance(s, (list, tuple)) and len(s) == 2]
    when = p.created_at.strftime('%A, %b %d').replace(' 0', ' ')
    return share_card.render(p.kind, p.title, stats, p.member_name.split(' ')[0], when, photo=photo)


@main_bp.route('/fitness/card/<int:pid>.png')
def fitness_card(pid: int):
    viewer = _viewer()
    p = db.session.get(FitnessPost, pid)
    if not viewer or not p or not _can_see(viewer, p):
        return ('', 404)
    resp = Response(_card_png(p), mimetype='image/png')
    resp.headers['Content-Disposition'] = f'inline; filename="homehub-{p.kind}-{p.id}.png"'
    return resp


@main_bp.route('/fitness/post-photo/<int:pid>')
def fitness_post_photo(pid: int):
    viewer = _viewer()
    p = db.session.get(FitnessPost, pid)
    if not viewer or not p or not p.photo or not _can_see(viewer, p):
        return ('', 404)
    return send_from_directory(_photo_dir(), p.photo, max_age=86400)


# ---------------------------------------------------------------- public pages (only what people made public)
def _public_post(token: str) -> FitnessPost | None:
    if not token or len(token) > 40:
        return None
    p = FitnessPost.query.filter_by(token=token, visibility='public').first()
    if not p or _minor(p.member_name, _profile(p.member_name)):
        return None
    return p


@main_bp.route('/s/<token>')
def fitness_shared_post(token: str):
    p = _public_post(token)
    if not p:
        return render_template('fitness_public.html', mode='missing'), 404
    base = _public_base()
    return render_template('fitness_public.html', mode='post', post=_post_json(p, None, public=True), base=base,
                           card=f'{base}/s/{token}/card.png', page=f'{base}/s/{token}', profile=_public_profile_link(p.member_name, base))


@main_bp.route('/s/<token>/card.png')
def fitness_shared_card(token: str):
    p = _public_post(token)
    if not p:
        return ('', 404)
    resp = Response(_card_png(p), mimetype='image/png')
    resp.headers['Cache-Control'] = 'public, max-age=3600'
    return resp


@main_bp.route('/s/<token>/photo')
def fitness_public_photo(token: str):
    p = _public_post(token)
    if not p or not p.photo:
        return ('', 404)
    return send_from_directory(_photo_dir(), p.photo, max_age=86400)


def _public_profile_link(member: str, base: str) -> str:
    row = _profile(member)
    return f'{base}/p/{row.public_slug}' if row and row.public_on and row.public_slug and not _minor(member, row) else ''


def _public_row(slug: str) -> FitnessProfile | None:
    if not slug or len(slug) > 40:
        return None
    row = FitnessProfile.query.filter_by(public_slug=slug.lower(), public_on=True).first()
    if not row or _minor(row.member_name, row):
        return None
    return row


@main_bp.route('/p/<slug>')
def fitness_public_profile(slug: str):
    row = _public_row(slug)
    if not row:
        return render_template('fitness_public.html', mode='missing'), 404
    member = row.member_name
    posts = FitnessPost.query.filter_by(member_name=member, visibility='public').order_by(FitnessPost.id.desc()).limit(30).all()
    month = datetime.utcnow() - timedelta(days=30)
    n_month = FitnessWorkout.query.filter(FitnessWorkout.member_name == member, FitnessWorkout.started_at >= month).count()
    base = _public_base()
    return render_template('fitness_public.html', mode='profile', name=member.split(' ')[0], bio=row.public_bio or '', base=base,
                           posts=[_post_json(p, None, public=True) | {'url': f'{base}/s/{p.token}'} for p in posts if p.token],
                           streak=_streak(member), month=n_month, page=f'{base}/p/{row.public_slug}', feed=f'{base}/p/{row.public_slug}/feed.xml')


@main_bp.route('/p/<slug>/feed.xml')
def fitness_public_feed(slug: str):
    """RSS, so friends outside the family can follow along in any feed reader."""
    row = _public_row(slug)
    if not row:
        return ('', 404)
    base = _public_base()
    posts = FitnessPost.query.filter_by(member_name=row.member_name, visibility='public').order_by(FitnessPost.id.desc()).limit(30).all()
    items = ''.join(
        f"<item><title>{xml_escape(p.title)}</title><link>{base}/s/{p.token}</link><guid>{base}/s/{p.token}</guid>"
        f"<pubDate>{p.created_at.strftime('%a, %d %b %Y %H:%M:%S +0000')}</pubDate><description>{xml_escape(p.body or '')}</description>"
        f"<enclosure url=\"{base}/s/{p.token}/card.png\" type=\"image/png\" length=\"0\"/></item>" for p in posts if p.token)
    name = xml_escape(row.member_name.split(' ')[0])
    xml = (f'<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>{name}\'s fitness</title>'
           f'<link>{base}/p/{row.public_slug}</link><description>Workouts, records and wins</description>{items}</channel></rss>')
    return Response(xml, mimetype='application/rss+xml')
