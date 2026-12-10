"""Mavae's memory of conversations, and the Mavae app.

Every exchange with Mavae is saved to a conversation for the person she was talking
with: the voice she recognized, else whoever is signed in. They can open it again
in the Mavae app (phone or tablet) or continue it on any Mavae Home device, or just
say "pick up where we left off".

Pages / API (module permission: home_screen)
  /mavae/app                              the Mavae app (installable)
  /mavae/app/manifest.webmanifest         makes it installable as "Mavae"
  /api/mavae/conversations                this person's conversations (newest first)
  /api/mavae/conversations/<id>           one conversation, every turn
  /api/mavae/conversations/<id>/delete    remove it from the list
"""
from __future__ import annotations

import json
import re
from datetime import datetime

from flask import Response, jsonify, render_template, request, session

from . import main_bp
from .. import db
from ..models import MavaeConversation, MavaeTurn
from ..security import sanitize_text

HISTORY_TURNS = 12
_RESUME = re.compile(
    r"\b(?:pick (?:it |things )?(?:back )?up|continue|go back to|get back to|resume)\b.*"
    r"\b(?:where we left off|left off|our (?:last|previous|earlier) (?:chat|conversation|talk)|what we were (?:talking|chatting) about)\b"
    r"|^\W*where were we\W*$",
    re.I,
)


def _member() -> str:
    return sanitize_text(session.get('current_member') or '').strip()


def _iso(value) -> str:
    return (value.isoformat() + 'Z') if value else ''


def _owned(conversation_id, who: str) -> MavaeConversation | None:
    try:
        row = db.session.get(MavaeConversation, int(conversation_id))
    except (TypeError, ValueError):
        return None
    return row if row and not row.archived and row.member_name == who else None


def open_conversation(who: str, conversation_id=None, surface=None) -> MavaeConversation | None:
    """The conversation this message belongs to: the one asked for (if it's theirs),
    else a new one. Nothing is saved until there is an exchange."""
    if not who:
        return None
    existing = _owned(conversation_id, who) if conversation_id else None
    if existing:
        return existing
    started = 'app' if surface == 'android' else surface if surface in ('app', 'device', 'hub') else 'hub'
    return MavaeConversation(member_name=who, title='', started_on=started)


def history_for(conversation: MavaeConversation) -> list[dict]:
    if not conversation.id:
        return []
    rows = (MavaeTurn.query.filter_by(conversation_id=conversation.id)
            .order_by(MavaeTurn.id.desc()).limit(HISTORY_TURNS).all())
    return [{'role': r.role, 'text': (r.text or '')[:4000]} for r in reversed(rows) if r.text]


def _title(message: str) -> str:
    text = re.sub(r'\s+', ' ', message).strip().rstrip('?.!')
    text = re.sub(r'^(?:hey |hi |ok(?:ay)? )?(?:mavae[,! ]+)?', '', text, flags=re.I)
    return (text[:1].upper() + text[1:])[:60] if text else 'Chat with Mavae'


def save_exchange(conversation: MavaeConversation, who: str, message: str, payload: dict) -> None:
    now = datetime.utcnow()
    if not conversation.id:
        conversation.title = _title(message)
        db.session.add(conversation)
        db.session.flush()
    answer = str(payload.get('text') or payload.get('error') or '')[:4000]
    db.session.add(MavaeTurn(conversation_id=conversation.id, role='user', text=message[:12000], speaker=who, created_at=now))
    db.session.add(MavaeTurn(
        conversation_id=conversation.id, role='assistant', text=answer, mood=str(payload.get('mood') or '')[:16],
        sources_json=json.dumps(payload.get('sources') or [])[:4000],
        actions_json=json.dumps(payload.get('actions') or [])[:2000], created_at=now,
    ))
    conversation.updated_at = now
    db.session.commit()


def _turns(conversation: MavaeConversation, limit: int = 200) -> list[dict]:
    rows = (MavaeTurn.query.filter_by(conversation_id=conversation.id)
            .order_by(MavaeTurn.id.desc()).limit(limit).all())
    out = []
    for r in reversed(rows):
        try:
            sources = json.loads(r.sources_json or '[]')
            actions = json.loads(r.actions_json or '[]')
        except ValueError:
            sources, actions = [], []
        out.append({'role': r.role, 'text': r.text or '', 'mood': r.mood or None, 'sources': sources,
                    'actions': actions, 'at': _iso(r.created_at)})
    return out


def maybe_resume(who: str, message: str, current_id=None) -> dict | None:
    """"Pick up where we left off": brings back their last conversation."""
    if not who or not message or not _RESUME.search(message):
        return None
    q = MavaeConversation.query.filter_by(member_name=who, archived=False)
    try:
        if current_id:
            q = q.filter(MavaeConversation.id != int(current_id))
    except (TypeError, ValueError):
        pass
    for conversation in q.order_by(MavaeConversation.updated_at.desc()).limit(5).all():
        turns = _turns(conversation, 40)
        if not turns:
            continue
        last = next((t['text'] for t in reversed(turns) if t['role'] == 'assistant' and t['text']), '')
        first = who.split(' ')[0]
        text = (f"Sure, {first}! We were talking about “{conversation.title}”."
                + (f" Last thing I said was: {last[:220]}" if last else '') + " Where do you want to go from here?")
        return {'ok': True, 'text': text, 'actions': [], 'choices': [], 'pending': None, 'do': None, 'mood': 'warm',
                'conversation_id': conversation.id, 'conversation_title': conversation.title,
                'resume': {'id': conversation.id, 'title': conversation.title, 'turns': turns}}
    return {'ok': True, 'text': "Hmm, I don't have an earlier conversation with you saved yet. What's on your mind?",
            'actions': [], 'choices': [], 'pending': None, 'do': None, 'mood': 'warm'}


# ------------------------------------------------------------------ API

@main_bp.route('/api/mavae/conversations', methods=['GET'])
def api_mavae_conversations():
    who = _member()
    if not who:
        return jsonify({'ok': False, 'error': 'Please sign in.'}), 401
    q = MavaeConversation.query.filter_by(member_name=who, archived=False)
    term = sanitize_text(request.args.get('q') or '').strip()[:80]
    if term:
        q = q.filter(MavaeConversation.title.ilike(f'%{term}%'))
    rows = q.order_by(MavaeConversation.updated_at.desc()).limit(60).all()
    items = []
    for row in rows:
        last = MavaeTurn.query.filter_by(conversation_id=row.id, role='assistant').order_by(MavaeTurn.id.desc()).first()
        if not last:
            continue
        items.append({'id': row.id, 'title': row.title or 'Chat with Mavae', 'updated_at': _iso(row.updated_at),
                      'started_on': row.started_on or 'hub', 'preview': (last.text or '')[:140]})
    return jsonify({'ok': True, 'member': who, 'conversations': items})


@main_bp.route('/api/mavae/conversations/<int:conversation_id>', methods=['GET'])
def api_mavae_conversation(conversation_id: int):
    who = _member()
    row = _owned(conversation_id, who)
    if not row:
        return jsonify({'ok': False, 'error': 'Not found.'}), 404
    return jsonify({'ok': True, 'id': row.id, 'title': row.title, 'turns': _turns(row)})


@main_bp.route('/api/mavae/conversations/<int:conversation_id>/delete', methods=['POST'])
def api_mavae_conversation_delete(conversation_id: int):
    row = _owned(conversation_id, _member())
    if not row:
        return jsonify({'ok': False, 'error': 'Not found.'}), 404
    row.archived = True
    db.session.commit()
    return jsonify({'ok': True})


# ------------------------------------------------------------------ the app

@main_bp.route('/mavae/app', methods=['GET'])
def mavae_app_page():
    return render_template('mavae_app.html', actor_name=_member())


@main_bp.route('/mavae/app/manifest.webmanifest', methods=['GET'])
def mavae_app_manifest():
    manifest = {
        'name': 'Mavae', 'short_name': 'Mavae', 'id': '/mavae/app', 'start_url': '/mavae/app', 'scope': '/',
        'display': 'standalone', 'background_color': '#0b0716', 'theme_color': '#0b0716',
        'description': "Talk to Mavae, the family's assistant, anywhere.",
        'icons': [
            {'src': '/static/icons/mavae-192.png', 'type': 'image/png', 'sizes': '192x192', 'purpose': 'any maskable'},
            {'src': '/static/icons/mavae-512.png', 'type': 'image/png', 'sizes': '512x512', 'purpose': 'any maskable'},
        ],
    }
    return Response(json.dumps(manifest), mimetype='application/manifest+json')
