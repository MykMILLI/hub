"""Mavae's hands in Home Hub: shopping lists, chores and to-dos, memos and
gold stars.

Mavae works out what someone wants and asks a follow-up when something is
missing (which list, who it's for, which kid). She never writes data here:
the reply carries a `do` plan that the signed-in person's browser carries
out through Home Hub's normal endpoints, so every permission check, history
entry and notification stays exactly as if they had tapped it themselves.
Each change comes back with an Undo.

Replies are written to sound like a person, not a command line: varied,
warm, short, and using the person's name now and then.
"""
from __future__ import annotations

import random
import re

from flask import current_app

from ..models import FamilyMember, ShoppingList
from ..permissions import can_access_app_module, is_extended_member, is_system_account

MAX_ITEMS = 12
MAX_STARS = 5

# Things people say as one item even though they contain "and".
_JOINED_ITEMS = (
    'mac and cheese', 'macaroni and cheese', 'salt and pepper', 'peanut butter and jelly', 'half and half',
    'chips and salsa', 'bread and butter', 'fish and chips', 'sweet and sour', 'rice and beans', 'pb and j',
)
_FILLER = re.compile(r"^(?:hey |hi |ok(?:ay)? |so |um+ |uh+ )?(?:mavae[,! ]+)?(?:please |pls |can you |could you |would you |will you |can u |i need you to |i want you to |go ahead and )*", re.I)
_NUMBER_WORDS = {'a': 1, 'an': 1, 'one': 1, 'another': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5}
_GENERIC_LIST_WORDS = {'', 'shopping', 'the shopping', 'grocery', 'groceries', 'the grocery', 'list', 'my', 'our', 'the', 'cart', 'shopping cart', 'store'}


def _rng() -> random.Random:
    return current_app.config.get('MAVAE_RANDOM') or random


def _pick(*options: str) -> str:
    return _rng().choice(options)


def _first(name: str) -> str:
    return (name or '').split(' ')[0]


def _join(words: list[str]) -> str:
    words = [w for w in words if w]
    if len(words) <= 1:
        return ''.join(words)
    if len(words) == 2:
        return f'{words[0]} and {words[1]}'
    return ', '.join(words[:-1]) + f', and {words[-1]}'


def _disp(item: str) -> str:
    """How an item reads mid-sentence: "milk", but "Cheerios" and "AA batteries" stay."""
    if len(item) > 1 and item[1:].islower():
        return item[0].lower() + item[1:]
    return item


def _cap(sentence: str) -> str:
    return sentence[:1].upper() + sentence[1:]


_COUNT_WORDS = {1: 'a star', 2: 'two stars', 3: 'three stars', 4: 'four stars', 5: 'five stars'}


def _clean_text(value: str, limit: int = 300) -> str:
    text = re.sub(r'\s+', ' ', str(value or '')).strip()
    return text[:limit]


def _strip_end(text: str) -> str:
    return re.sub(r'[\s.!?,;:]+$', '', text or '').strip()


# ----------------------------------------------------------------- context

def _shopping_lists(actor: str) -> list[dict]:
    if not can_access_app_module('shopping_list', actor):
        return []
    rows = ShoppingList.query.order_by(ShoppingList.created_at.asc(), ShoppingList.id.asc()).all()
    return [{'id': r.id, 'name': r.name} for r in rows]


def _people(actor: str) -> list[str]:
    """People Mavae can assign chores or address memos to. Extended family
    only see other extended family and the admins (like the Home screen)."""
    extended = is_extended_member(actor)
    out = []
    for m in FamilyMember.query.order_by(FamilyMember.added_at).all():
        if not m.name or is_system_account(m.name):
            continue
        if extended and (m.access_tier or 'immediate') != 'extended' and (m.role or '') != 'admin' and m.name != actor:
            continue
        out.append(m.name)
    return out


def _kids() -> list[str]:
    from . import gold_stars as gs
    return gs.children()


def _find_name(word: str, names: list[str]) -> str:
    w = (word or '').strip().lower().rstrip("'s")
    if not w:
        return ''
    for n in names:
        if n.lower() == w or _first(n).lower() == w:
            return n
    return ''


def _names_in(text: str, names: list[str]) -> list[str]:
    found = []
    lowered = f' {text.lower()} '
    for n in names:
        for candidate in {n.lower(), _first(n).lower()}:
            if re.search(rf"(?<![a-z]){re.escape(candidate)}(?![a-z])", lowered):
                found.append(n)
                break
    return found


def context_for_ai(actor: str) -> dict:
    """What the AI is told about this person's Home Hub, so it can pick the
    right list or person (names only, no private data)."""
    from . import gold_stars as gs
    from . import mavae_family, mavae_home_facts
    try:
        today = mavae_home_facts.facts_for_ai(actor)
    except Exception:
        today = []
    try:
        speaker = mavae_family.about(actor)
    except Exception:
        speaker = {'name': actor, 'kind': 'adult', 'facts': []}
    return {
        'today': today,
        'speaker': speaker,
        'shopping_lists': [l['name'] for l in _shopping_lists(actor)],
        'people': _people(actor),
        'kids': _kids(),
        'can_give_stars': gs.can_give_stars(actor),
        'can_add_chores': can_access_app_module('chores', actor),
        'can_post_memos': True,
    }


# ------------------------------------------------------------------- items

def split_items(raw: str) -> list[str]:
    text = _strip_end(raw)
    text = re.sub(r'^(?:some|more|a few|a couple of|a|an)\s+', '', text, flags=re.I)
    if not text:
        return []
    protected = text
    for i, phrase in enumerate(_JOINED_ITEMS):
        protected = re.sub(re.escape(phrase), f'\x00{i}\x00', protected, flags=re.I)
    parts = re.split(r'\s*,\s*(?:and\s+|&\s+)?|\s+(?:and|&)\s+', protected)
    items = []
    for part in parts:
        part = re.sub(r'\x00(\d+)\x00', lambda m: _JOINED_ITEMS[int(m.group(1))], part)
        part = re.sub(r'^(?:some|more|a few|a couple of|a|an)\s+', '', part.strip(), flags=re.I)
        part = _strip_end(part)
        if part:
            items.append(part[:1].upper() + part[1:120])
    seen = set()
    unique = []
    for item in items:
        if item.lower() not in seen:
            seen.add(item.lower())
            unique.append(item)
    return unique[:MAX_ITEMS]


def _stem(word: str) -> str:
    """groceries/grocery, lists/list, boxes/box: compare the same word."""
    if word.endswith('ies') and len(word) > 4:
        return word[:-3] + 'y'
    if word.endswith('es') and word[:-2].endswith(('x', 'ch', 'sh')):
        return word[:-2]
    if word.endswith('s') and not word.endswith('ss') and len(word) > 3:
        return word[:-1]
    return word


def match_list(hint: str, lists: list[dict]) -> dict | None:
    h = re.sub(r'\b(?:the|my|our|list|lists|shopping|cart)\b', ' ', (hint or '').lower())
    h = re.sub(r'\s+', ' ', h).strip()
    if not h:
        return None
    for lst in lists:
        if lst['name'].lower() == h:
            return lst
    words = set(re.findall(r'[a-z0-9]+', h))
    best, best_score = None, 0
    for lst in lists:
        name = lst['name'].lower()
        name_words = set(re.findall(r'[a-z0-9]+', name))
        score = 0
        if {_stem(w) for w in words} & {_stem(w) for w in name_words}:
            score = 3
        if h in name or (len(name) > 2 and name in h):
            score = 3
        overlap = len(words & name_words)
        score = max(score, overlap * 2)
        if h.rstrip('s') and any(w.rstrip('s') == h.rstrip('s') for w in name_words):
            score = max(score, 3)
        if score > best_score:
            best, best_score = lst, score
    return best if best_score >= 2 else None


# ---------------------------------------------------------------- replies

def _reply(text: str, **extra) -> dict:
    out = {'ok': True, 'text': text, 'actions': [], 'choices': [], 'pending': None, 'do': None}
    out.update(extra)
    return out


def _shopping_plan(actor: str, items: list[str], hint: str = '') -> dict:
    lists = _shopping_lists(actor)
    name = _first(actor)
    if not lists and can_access_app_module('shopping_list', actor):
        # No lists yet: Home Hub makes its "General" list on the first add.
        lists = [{'id': None, 'name': 'General'}]
    if not lists:
        return _reply(_pick(
            "I'd love to add that, but you don't have access to the shopping lists yet. Mykal or Rachel can turn that on for you.",
            "Hmm, the shopping lists aren't open to you yet. Mykal or Rachel can switch that on in Settings.",
        ))
    if not items:
        return _reply(_pick('Sure! What should I add?', 'Of course. What do you need?'),
                      pending={'kind': 'shopping.items', 'hint': hint})
    # A list they named always wins ("groceries" when there's a Groceries list);
    # generic words ("the shopping list") only count when they match a list.
    chosen = match_list(hint, lists) if hint else None
    if not chosen and len(lists) == 1:
        chosen = lists[0]
    things = _join([_disp(i) for i in items])
    if not chosen:
        lead = f"I couldn't find a list called “{_strip_end(hint)}”. " if hint and hint.lower().strip() not in _GENERIC_LIST_WORDS else ''
        return _reply(lead + _pick(
            f'Which list should {things} go on?',
            f'Happy to! Which list do you want {things} on?',
            f'Sure thing, {name}. Which list is this for?',
        ), choices=[l['name'] for l in lists][:8], pending={'kind': 'shopping.list', 'items': items})
    count = len(items)
    done = _pick(
        f'Done! {_cap(things)} {"is" if count == 1 else "are"} on {chosen["name"]}.',
        f'Got it, {things} added to {chosen["name"]}. Anything else while I’m at it?',
        f'{_cap(things)}, on the {chosen["name"]} list. One less thing to remember!',
        f'All set, {name}. I put {things} on {chosen["name"]}.',
    )
    return _reply(done, do={'kind': 'shopping.add', 'list_id': chosen['id'], 'list_name': chosen['name'], 'items': items},
                  actions=[{'label': f'Open {chosen["name"]}', 'url': '/shopping', 'open': False}])


def _chore_plan(actor: str, text: str, who: str = '', task_type: str = 'chore', asked: bool = False) -> dict:
    if not can_access_app_module('chores', actor):
        return _reply("I'd add that for you, but chores and to-dos aren't open to you yet. Mykal or Rachel can turn them on.")
    text = _strip_end(text)
    if not text:
        return _reply(_pick('Sure, what needs doing?', 'Okay! What should the chore be?'),
                      pending={'kind': 'chore.text', 'who': who, 'task_type': task_type})
    text = text[:1].upper() + text[1:200]
    people = _people(actor)
    me = actor
    assignees: list[str] = []
    up_for_grabs = False
    lowered = (who or '').lower().strip()
    if lowered in {'me', 'myself', 'just me', 'i', 'mine'}:
        assignees = [me]
    elif lowered in {'anyone', 'anybody', 'whoever', 'up for grabs', 'anyone (up for grabs)', 'nobody', 'no one'}:
        up_for_grabs = True
    elif lowered in {'everyone', 'everybody', 'all', 'the family', 'all of us'}:
        assignees = [p for p in people if p != me] or [me]
    elif who:
        assignees = [n for n in (_find_name(w, people) for w in re.split(r'\s*(?:,|and|&)\s*', who)) if n]
        if not assignees and not asked:
            return _reply(f"I don't know anyone called {who} here. Who should “{text}” go to?",
                          choices=people[:7] + ['Anyone (up for grabs)', 'Just me'],
                          pending={'kind': 'chore.who', 'text': text, 'task_type': task_type})
    if not assignees and not up_for_grabs:
        return _reply(_pick(
            f'Who should “{text}” go to?',
            f'Sure! Is “{text}” for someone in particular, or up for grabs?',
            f'Got it. Who’s on “{text}”?',
        ), choices=people[:7] + ['Anyone (up for grabs)', 'Just me'],
            pending={'kind': 'chore.who', 'text': text, 'task_type': task_type})
    kind_word = 'to-do' if task_type == 'todo' else 'chore'
    if up_for_grabs:
        done = _pick(f'Done. “{text}” is up for grabs, and I let the house know.',
                     f'Okay! Anyone can grab “{text}” now.')
    elif assignees == [me]:
        done = _pick(f'Added “{text}” to your {kind_word}s. You’ve got this!',
                     f'On your list: “{text}”. I’ll keep it handy for you.')
    else:
        names = _join([_first(a) for a in assignees])
        done = _pick(f'Done! “{text}” is on {names}’s list now.',
                     f'Okay, {names} {"has" if len(assignees) == 1 else "have"} a new {kind_word}: “{text}”. I’ll give {"them" if len(assignees) > 1 else _first(assignees[0])} a heads-up.',
                     f'Got it, I gave “{text}” to {names}.')
    return _reply(done, do={'kind': 'chore.add', 'description': text, 'task_type': task_type,
                            'assignees': assignees, 'up_for_grabs': up_for_grabs},
                  actions=[{'label': 'Open chores', 'url': '/chores', 'open': False}])


def _todo_plan(actor: str, items: list[str]) -> dict:
    """Meeting follow-ups (or anything they said) as to-dos on their own list, which shows in their daily agenda."""
    if not can_access_app_module('chores', actor):
        return _reply("I'd add those for you, but chores and to-dos aren't open to you yet. Mykal or Rachel can turn them on.")
    items = [_clean_text(i, 200) for i in items if _clean_text(i, 200)][:MAX_ITEMS]
    if not items:
        return _reply(_pick('Sure! Which to-dos should I add?', 'Of course. What should go on your list?'))
    items = [i[:1].upper() + i[1:] for i in items]
    things = _join([f'“{i}”' for i in items[:4]]) + (f' and {len(items) - 4} more' if len(items) > 4 else '')
    done = _pick(f'Done. {things} {"is" if len(items) == 1 else "are"} on your to-do list now.',
                 f'Added to your list: {things}. They’ll show up in your day.')
    return _reply(done, do={'kind': 'todo.add', 'items': items, 'assignees': [actor]},
                  actions=[{'label': 'Open my day', 'url': '/daily-agenda', 'open': False}])


_DATE_RX = re.compile(r'^\d{4}-\d{2}-\d{2}$')
_TIME_RX = re.compile(r'^([01]\d|2[0-3]):[0-5]\d$')


def _agenda_plan(actor: str, entries: list) -> dict:
    """Somewhere they need to be, at a day and time: it goes on their daily agenda, and Home Hub puts it on the
    family calendar from there, so the family knows where they are. Nothing is guessed: a missing day or time is asked for."""
    if not can_access_app_module('daily_agenda', actor):
        return _reply("I'd put that on your agenda, but the daily agenda isn't open to you yet. Mykal or Rachel can turn it on.")
    good: list[dict] = []
    missing: list[str] = []
    for raw in entries[:8] if isinstance(entries, list) else []:
        if not isinstance(raw, dict):
            continue
        title = _clean_text(raw.get('title') or raw.get('details') or '', 160)
        place = _clean_text(raw.get('place') or '', 300)
        date, start, end = str(raw.get('date') or '').strip(), str(raw.get('time') or '').strip(), str(raw.get('end') or '').strip()
        if not (title or place):
            continue
        if not (_DATE_RX.match(date) and _TIME_RX.match(start)):
            missing.append(title or place)
            continue
        if end and not (_TIME_RX.match(end) and end > start):
            end = ''
        good.append({'date': date, 'start_time': start, 'end_time': end or None, 'location_name': title or place,
                     'location_address': place if title else '', 'details': _clean_text(raw.get('details') or '', 300)})
    if not good:
        if missing:
            return _reply(_pick(f'What day and time should I put “{missing[0]}” on your agenda? I don’t want to guess.',
                                f'I need a day and a start time for “{missing[0]}” before I can add it.'))
        return _reply(_pick('Sure! Where do you need to be, and when?', 'Of course. What’s the place and the day and time?'))
    names = _join([f'“{g["location_name"]}”' for g in good[:3]]) + (f' and {len(good) - 3} more' if len(good) > 3 else '')
    done = _pick(f'Done. {names} {"is" if len(good) == 1 else "are"} on your agenda, and the family calendar shows where you’ll be.',
                 f'Added {names} to your day. The family can see it on the calendar.')
    if missing:
        done += f' I held back “{missing[0]}” because I need its day and time.'
    return _reply(done, do={'kind': 'agenda.add', 'member': actor, 'entries': good},
                  actions=[{'label': 'Open my day', 'url': '/daily-agenda', 'open': False}])


_AUDIENCE_EVERYONE = {'everyone', 'everybody', 'all', 'the whole family', 'whole family', 'everyone (with extended family)', 'all of us', 'the family and extended family'}
_AUDIENCE_HOUSE = {'the family', 'family', 'the house', 'household', 'the household', 'home', 'the household only', 'just the household', 'just the house', 'the kids and parents'}


def _memo_plan(actor: str, text: str, who: str = '', asked: bool = False) -> dict:
    text = _strip_end(text)
    if not text:
        return _reply(_pick('Of course. What should the memo say?', 'Sure! What do you want it to say?'),
                      pending={'kind': 'memo.text', 'who': who})
    text = text[:1].upper() + text[1:500]
    people = _people(actor)
    extended = is_extended_member(actor)
    lowered = (who or '').lower().strip()
    visibility, recipients = None, []
    if lowered in _AUDIENCE_EVERYONE:
        visibility = 'everyone'
    elif lowered in _AUDIENCE_HOUSE:
        visibility = 'everyone' if extended else 'family'
    elif who:
        recipients = [n for n in (_find_name(w, people) for w in re.split(r'\s*(?:,|and|&)\s*', who)) if n]
        if recipients:
            visibility = 'restricted'
    if not visibility:
        choices = ['Everyone'] if extended else ['The household', 'Everyone (with extended family)']
        lead = f"I don't see {who} here. " if who and not asked else ''
        return _reply(lead + _pick('Who’s this memo for?', 'Happy to post that. Who should see it?',
                                   'Sure! Is it for the whole house, or someone in particular?'),
                      choices=choices + [p for p in people if p != actor][:6],
                      pending={'kind': 'memo.who', 'text': text})
    audience = {'everyone': 'everyone', 'family': 'the household'}.get(visibility) or _join([_first(r) for r in recipients])
    done = _pick(f'Posted! Everyone in {audience} will see it on the Home screen.' if visibility == 'family' else f'Posted for {audience}. They’ll get a heads-up.',
                 f'Done — your memo is up for {audience}.',
                 f'It’s on the board for {audience}. I’ll let you know when people have seen it.' if visibility != 'restricted' else f'Done. I left it for {audience}.')
    return _reply(done, do={'kind': 'memo.add', 'text': text, 'visibility': visibility, 'for': recipients},
                  actions=[{'label': 'Open Home screen', 'url': '/home-screen', 'open': False}])


def _star_plan(actor: str, who: str = '', note: str = '', count: int = 1, asked: bool = False) -> dict:
    from . import gold_stars as gs
    kids = _kids()
    name = _first(actor)
    if gs.resolve_child(actor):
        return _reply(_pick(
            f"Ooh, I wish I could, {name}! Stars come from a grown-up. When one gives you a star, tap your button on the star chart to stick it on!",
            f"Stars have to come from a grown-up, {name}. Go show Mom or Dad what you did, and then you can stick it on the chart yourself!",
        ))
    if not gs.can_give_stars(actor):
        return _reply(_pick(
            "I’d love to, but giving stars is up to Mykal and Rachel, or a grown-up they’ve picked. Want me to post a memo so they know?",
            "That’s a sweet idea! Only Mykal, Rachel, or someone they’ve allowed can give stars, though. I can leave them a memo about it if you like.",
        ), choices=['Leave them a memo'], pending={'kind': 'star.memo', 'who': who, 'note': note})
    count = max(1, min(int(count or 1), MAX_STARS))
    lowered = (who or '').lower().strip()
    if lowered in _NUMBER_WORDS or lowered in {'a gold', 'some', 'gold'}:
        who, lowered = '', ''
    if lowered in {'the kids', 'kids', 'both', 'both kids', 'both of them', 'all the kids', 'everyone', 'everybody', 'all of them', 'the children'}:
        chosen = list(kids)
    else:
        chosen = [n for n in (_find_name(w, kids) for w in re.split(r'\s*(?:,|and|&)\s*', who or '')) if n]
    if not chosen:
        lead = f"I don't see {who} on the star chart. " if who and not asked else ''
        return _reply(lead + _pick('Who earned it?', 'Love that! Which kiddo is the star for?', 'Yay! Who’s getting the star?'),
                      choices=kids + (['Both kids'] if len(kids) == 2 else ['All the kids'] if len(kids) > 2 else []),
                      pending={'kind': 'star.who', 'note': note, 'count': count})
    kid_names = _join(chosen)
    stars = _COUNT_WORDS.get(count, f'{count} stars') + (' each' if len(chosen) > 1 else '')
    reason = f' for {_strip_end(note)}' if note else ''
    sticker = 'They' if len(chosen) > 1 else chosen[0]
    it = 'it' if count == 1 else 'them'
    if note and len(chosen) == 1:
        cheer = _pick(f' Great job, {_first(chosen[0])}!', f' Way to go, {_first(chosen[0])}!', f' So proud of you, {_first(chosen[0])}!')
    elif len(chosen) > 1:
        from .mavae_family import kids_word
        cheer = _pick(f' Great job, {kids_word()}!', ' Way to go, you two!')
    else:
        cheer = ''
    done = _pick(
        f'Yay! {kid_names} just got {stars}{reason}. {sticker} can stick {it} on the chart whenever {"they’re" if len(chosen) > 1 else "they’re"} ready. ⭐',
        f'Done! {_cap(stars)} for {kid_names}{reason}. That’s going to make {"their" if len(chosen) > 1 else _first(chosen[0]) + "’s"} day.',
        f'{kid_names} earned {stars}{reason}! {_cap(it)}’s waiting on the star chart for {"them" if len(chosen) > 1 else _first(chosen[0])} to stick on.'.replace('Them’s waiting', 'They’re waiting'),
    )
    return _reply(done + cheer, do={'kind': 'star.give', 'children': chosen, 'note': _strip_end(note)[:140], 'count': count},
                  actions=[{'label': 'Open star chart', 'url': '/home-screen', 'open': False}])


# ----------------------------------------------------------------- parsing

_RE_STAR = [
    re.compile(r"^(?:give|award|send)\s+(?P<who>.+?)\s+(?P<count>a|an|one|another|two|three|four|five|\d)?\s*(?:more\s+)?(?:gold\s+)?stars?\b(?:\s+(?:for|because(?: of)?|since)\s+(?P<note>.+))?$", re.I),
    re.compile(r"^(?:give|award)\s+(?P<count>a|an|one|another|two|three|four|five|\d)\s+(?:gold\s+)?stars?\s+to\s+(?P<who>.+?)(?:\s+(?:for|because(?: of)?)\s+(?P<note>.+))?$", re.I),
    re.compile(r"^(?P<who>[a-z][a-z' ]{0,30}?)\s+(?:earned|deserves|gets|should get|needs)\s+(?P<count>a|an|one|another|two|three|\d)?\s*(?:gold\s+)?stars?\b(?:\s+(?:for|because(?: of)?|today for)\s+(?P<note>.+))?$", re.I),
]
_RE_MEMO = [
    re.compile(r"^(?:post|leave|write|add|put up|stick up|stick|put|make|send)\s+(?:a\s+|an\s+)?(?:memo|note)(?:\s+(?:for|to)\s+(?P<who>everyone|everybody|the family|the household|the house|the whole family|[a-z]+(?:\s+(?:and|&)\s+[a-z]+)?))?(?:\s*(?:saying|that says|that|reading|:|-|,)\s*|\s+)(?P<text>.+)$", re.I),
    re.compile(r"^memo(?:\s+(?:for|to)\s+(?P<who>[a-z]+))?\s*[:,-]\s*(?P<text>.+)$", re.I),
    re.compile(r"^(?:let|tell)\s+(?P<who>everyone|everybody|the family|the house|the household)\s+(?:know\s+)?(?:that\s+)?(?P<text>.+)$", re.I),
]
_RE_CHORE = [
    re.compile(r"^(?:add|create|make|put|set up)\s+(?:a\s+|an\s+|new\s+)*(?P<type>chore|to-?do|todo|task)(?:\s+for\s+(?P<who>[a-z]+(?:\s+(?:and|&)\s+[a-z]+)?|me|anyone|everyone))?(?:\s*(?:to|:|-|,|that says|called|saying)\s*|\s+)(?P<text>.+)$", re.I),
    re.compile(r"^(?:add|put)\s+(?P<text>.+?)\s+(?:to|on)\s+(?:the\s+|my\s+|our\s+)?(?P<type>chore|to-?do|todo|task)s?(?:\s+list)?(?:\s+for\s+(?P<who>[a-z]+(?:\s+(?:and|&)\s+[a-z]+)?|me|anyone|everyone))?$", re.I),
    re.compile(r"^(?:add|put)\s+(?P<text>.+?)\s+(?:to|on)\s+(?P<who>[a-z]+)['’]s\s+(?P<type>chore|to-?do|todo|task)s?(?:\s+list)?$", re.I),
    re.compile(r"^(?P<type>remind)\s+(?P<who>me|[a-z]+)\s+to\s+(?P<text>.+)$", re.I),
    re.compile(r"^(?:have|ask|tell|get)\s+(?P<who>[a-z]+)\s+to\s+(?P<text>.+)$", re.I),
    re.compile(r"^have\s+(?P<who>[a-z]+)\s+(?P<text>.+)$", re.I),
]
_RE_SHOP = [
    re.compile(r"^(?:add|put|throw|stick|toss|pop)\s+(?P<items>.+?)\s+(?:to|on|onto|in|into)\s+(?:the\s+|my\s+|our\s+|a\s+)?(?P<list>.*?)\s*(?:shopping\s+)?(?:list|cart)\b.*$", re.I),
    re.compile(r"^(?:add|put)\s+(?P<items>.+?)\s+(?:to|on|for)\s+(?:the\s+)?(?P<list>shopping|groceries|grocery|costco|target|walmart|sam'?s(?: club)?|aldi|kroger|publix|the store)$", re.I),
    re.compile(r"^(?:we(?:'re| are)|i'?m|im)\s+(?:all\s+)?(?:out of|low on|running low on|running out of|almost out of)\s+(?P<items>.+)$", re.I),
    re.compile(r"^(?:we|i)\s+need\s+(?:to\s+(?:buy|get|pick up)\s+)?(?:some\s+|more\s+)?(?P<items>.+?)(?:\s+(?:from|at)\s+(?P<list>.+))?$", re.I),
    re.compile(r"^(?:buy|get|pick up|grab)\s+(?:some\s+|more\s+)?(?P<items>.+?)(?:\s+(?:from|at)\s+(?P<list>.+))?$", re.I),
    re.compile(r"^(?:add|put)\s+(?P<items>.+?)\s+to\s+(?:the\s+)?(?P<list>[a-z' ]{2,40}?)$", re.I),
]
_NOT_ITEMS = re.compile(r"\b(?:to (?:go|do|talk|know|leave|be|have|watch|see|find|make|call|fix|clean)|a minute|a break|help|a hug|sleep|to sleep|you|a ride|a vacation|a nap|time)\b", re.I)


def _count(value) -> int:
    if not value:
        return 1
    value = str(value).lower()
    if value.isdigit():
        return int(value)
    return _NUMBER_WORDS.get(value, 1)


def _task_type(word: str) -> str:
    word = (word or '').lower()
    return 'chore' if word == 'chore' else 'todo'


def _resolve_pending(message: str, actor: str, pending: dict) -> dict | None:
    kind = str(pending.get('kind') or '')
    text = _strip_end(message)
    lowered = text.lower()
    if lowered in {'never mind', 'nevermind', 'cancel', 'stop', 'forget it', 'no', 'nope', 'no thanks'}:
        return _reply(_pick('No problem, I won’t add anything.', 'Okay, forget I asked!', 'All good, nothing changed.'))
    if kind == 'shopping.list':
        lists = _shopping_lists(actor)
        chosen = next((l for l in lists if l['name'].lower() == lowered), None) or match_list(text, lists)
        if chosen:
            return _shopping_plan(actor, [str(i) for i in pending.get('items') or []][:MAX_ITEMS], chosen['name'])
        return None
    if kind == 'shopping.items':
        return _shopping_plan(actor, split_items(text), str(pending.get('hint') or ''))
    if kind == 'chore.who':
        return _chore_plan(actor, str(pending.get('text') or ''), text, str(pending.get('task_type') or 'chore'), asked=True)
    if kind == 'chore.text':
        return _chore_plan(actor, text, str(pending.get('who') or ''), str(pending.get('task_type') or 'chore'))
    if kind == 'memo.who':
        return _memo_plan(actor, str(pending.get('text') or ''), text, asked=True)
    if kind == 'memo.text':
        return _memo_plan(actor, text, str(pending.get('who') or ''))
    if kind == 'star.who':
        return _star_plan(actor, text, str(pending.get('note') or ''), int(pending.get('count') or 1), asked=True)
    if kind == 'star.memo' and lowered.startswith('leave'):
        who = str(pending.get('who') or 'the kids')
        reason = str(pending.get('note') or '')
        return _memo_plan(actor, f'Could {who} get a gold star{" for " + reason if reason else ""}? (from {_first(actor)})', 'the household')
    return None


def handle(message: str, actor: str, pending: dict | None = None) -> dict | None:
    """Returns Mavae's reply when the message is something she can do in
    Home Hub, or None to let the AI answer it."""
    raw = _clean_text(message, 400)
    if not raw or not actor:
        return None
    # Things she simply knows about the house (who reads at bedtime…).
    from . import mavae_family, mavae_home_facts
    known = mavae_home_facts.handle(raw, actor, pending) or mavae_family.handle(raw, actor)
    if known:
        return known
    from . import mavae_routines
    routine = mavae_routines.handle(raw, actor)
    if routine:
        return routine
    if isinstance(pending, dict) and pending.get('kind'):
        answered = _resolve_pending(raw, actor, pending)
        if answered:
            return answered
    text = _FILLER.sub('', raw).strip()
    text = _strip_end(text)
    if not text:
        return None

    for rx in _RE_STAR:
        m = rx.match(text)
        if m:
            return _star_plan(actor, m.group('who') or '', m.group('note') or '', _count(m.groupdict().get('count')))
    for rx in _RE_MEMO:
        m = rx.match(text)
        if m:
            return _memo_plan(actor, m.group('text') or '', m.groupdict().get('who') or '')
    people = _people(actor)
    for rx in _RE_CHORE:
        m = rx.match(text)
        if not m:
            continue
        groups = m.groupdict()
        who = groups.get('who') or ''
        kind = groups.get('type') or 'chore'
        if rx in _RE_CHORE[-2:] and not _find_name(who, people):
            continue  # "have fun to..." etc.: not a person
        if kind.lower() == 'remind' and who.lower() != 'me' and not _find_name(who, people):
            continue
        return _chore_plan(actor, groups.get('text') or '', who, _task_type(kind))
    for i, rx in enumerate(_RE_SHOP):
        m = rx.match(text)
        if not m:
            continue
        groups = m.groupdict()
        items_raw = groups.get('items') or ''
        if i >= 2 and _NOT_ITEMS.search(items_raw):
            continue
        if i == 5:
            lists = _shopping_lists(actor)
            if not match_list(groups.get('list') or '', lists):
                continue  # "add Avery to the call" etc.
        if i in (3, 4) and not groups.get('list') and len(items_raw.split()) > 5:
            continue
        return _shopping_plan(actor, split_items(items_raw), groups.get('list') or '')
    return None


def handle_intent(intent: dict, actor: str) -> dict | None:
    """Runs an action the AI recognised in free-form speech through the same
    checks and follow-up questions as a typed request."""
    if not isinstance(intent, dict):
        return None
    tool = str(intent.get('tool') or '')
    if tool == 'shopping.add':
        items = intent.get('items') if isinstance(intent.get('items'), list) else split_items(str(intent.get('items') or ''))
        items = [_clean_text(i, 120) for i in items if _clean_text(i, 120)][:MAX_ITEMS]
        return _shopping_plan(actor, [i[:1].upper() + i[1:] for i in items], _clean_text(intent.get('list') or '', 60))
    if tool == 'chore.add':
        return _chore_plan(actor, _clean_text(intent.get('text') or '', 200), _clean_text(intent.get('who') or '', 80),
                           'todo' if str(intent.get('type') or '') == 'todo' else 'chore')
    if tool == 'todo.add':
        raw = intent.get('items')
        return _todo_plan(actor, raw if isinstance(raw, list) else split_items(str(raw or '')))
    if tool == 'agenda.add':
        entries = intent.get('entries')
        if not isinstance(entries, list):
            entries = [intent]
        return _agenda_plan(actor, entries)
    if tool == 'memo.add':
        return _memo_plan(actor, _clean_text(intent.get('text') or '', 500), _clean_text(intent.get('who') or '', 80))
    if tool == 'star.give':
        try:
            count = int(intent.get('count') or 1)
        except (TypeError, ValueError):
            count = 1
        return _star_plan(actor, _clean_text(intent.get('who') or '', 80), _clean_text(intent.get('note') or '', 140), count)
    return None
