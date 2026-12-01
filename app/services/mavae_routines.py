"""Mavae and the kids' morning and bedtime routines.

"Avery brushed her teeth", "Harley finished his morning routine", "Is Avery done
with her routine?", "I made my bed!"

Who is speaking matters (Mavae's voice training): a grown-up's recognized voice
can check steps off, even when the routines are locked; a child's voice gets a
"great job, show a grown-up" instead, so kids can't tick things off before they
do them. When the last step of a star routine is checked, the child's star is
released automatically (see mavae_home.set_routine_steps).

Like Mavae's other actions she doesn't change anything here herself: the reply
carries a `do` plan that the browser carries out through the normal endpoint,
which applies the same lock rules as tapping.
"""
from __future__ import annotations

import re
from datetime import date, datetime

_QUESTION = re.compile(r"^(?:is|are|has|have|did|does|how(?:'s| is| far| many)?|what(?:'s| is)?|where)\b|\?$", re.I)
_NEGATIVE = re.compile(r"\b(?:not|never|n't|needs? to|has to|have to|should|remind|tell|ask|going to|gonna|will|wants? to|forgot)\b", re.I)
_DONE_WORDS = re.compile(r"\b(?:finished|finish|is done|are done|all done|done with|done|completed|complete|did|has done|checked off|check off|tick off|mark(?:ed)?|ready)\b", re.I)
_ALL_STEPS = re.compile(r"\b(?:routine|everything|all (?:of )?(?:her|his|their|my|the)? ?(?:steps|it|them)|whole thing|all steps)\b", re.I)
_SELF = re.compile(r"^(?:i|i'm|im|i am|i've|ive|i have|me)\b", re.I)
_STOP = {'the', 'and', 'her', 'his', 'their', 'my', 'your', 'with', 'for', 'off', 'on', 'up', 'out', 'time', 'get', 'got'}


def _stem(word: str) -> str:
    w = word.lower().strip("'’.,!?")
    for suffix in ('ing', 'ed', 'es', 's'):
        if len(w) > len(suffix) + 2 and w.endswith(suffix):
            w = w[: -len(suffix)]
            break
    if len(w) > 3 and w[-1] == w[-2]:  # "brushed" -> "brush", "tapped" -> "tap"
        w = w[:-1]
    return w


def _words(text: str) -> set[str]:
    return {_stem(w) for w in re.findall(r"[a-z']+", text.lower()) if len(w) >= 3 and w not in _STOP}


def _routine_for(text: str) -> str:
    low = text.lower()
    if re.search(r"\b(?:bed ?time|night|tonight|pajamas|pyjamas|evening)\b", low):
        return 'bedtime'
    if re.search(r"\bmorning\b", low):
        return 'morning'
    return 'morning' if datetime.now().hour < 14 else 'bedtime'


def _first(name: str) -> str:
    return (name or '').split(' ')[0]


def _join(words: list[str]) -> str:
    words = [w for w in words if w]
    if len(words) <= 1:
        return ''.join(words)
    return ', '.join(words[:-1]) + f' and {words[-1]}'


def handle(raw: str, actor: str) -> dict | None:
    from . import gold_stars as gs
    from ..blueprints import mavae_home as mh
    from ..permissions import is_extended_member
    from .mavae_actions import _FILLER, _reply

    text = _FILLER.sub('', raw or '').strip()
    if not text or not actor:
        return None
    kids = gs.children()
    if not kids:
        return None
    speaker_is_kid = bool(gs.resolve_child(actor))
    child = ''
    if speaker_is_kid and _SELF.match(text):
        child = gs.resolve_child(actor)
    if not child:
        for word in re.findall(r"[A-Za-z']+", text):
            found = gs.resolve_child(re.sub(r"['’]s$", '', word))
            if found:
                child = found
                break
    if not child:
        return None

    routine = _routine_for(text)
    today = date.today()
    items, done_ids = mh.routine_progress(routine, child, today)
    if not items:
        return None
    wants_all = bool(_ALL_STEPS.search(text))
    said = _words(text) - _words(child)
    scored = [(len(said & _words(i.title)), i) for i in items]
    best = max((s for s, _ in scored), default=0)
    matched = [i for s, i in scored if best and s == best]
    if not wants_all and not matched:
        return None  # not about the routine (e.g. "Avery has soccer at 5")
    left = [i for i in items if i.id not in done_ids]
    name = _first(child)
    label = 'morning' if routine == 'morning' else 'bedtime'

    # "Is Avery done with her routine?" / "Did Harley brush his teeth?"
    if _QUESTION.search(text):
        if wants_all or not matched:
            if not left:
                return _reply(f"Yes! {name} finished the whole {label} routine. ⭐")
            return _reply(f"{name} has done {len(done_ids)} of {len(items)} {label} steps. Still to do: {_join([i.title.lower() for i in left])}.")
        step = matched[0]
        if step.id in done_ids:
            return _reply(f"Yes, {name}'s “{step.title}” is checked off.")
        return _reply(f"Not yet. “{step.title}” is still on {name}'s {label} list.")

    if _NEGATIVE.search(text) or not (_DONE_WORDS.search(text) or matched):
        return None
    targets = left if wants_all else [i for i in matched if i.id not in done_ids]
    if not targets:
        return _reply(_pick_done(name, wants_all, label, matched))

    if is_extended_member(actor):
        return _reply(f"That's sweet of you to keep track! Only {name}'s family at home can check off {label} steps.")
    if speaker_is_kid:
        if child != gs.resolve_child(actor):
            return _reply(f"Nice of you to help! A grown-up checks off {name}'s steps, though.")
        if mh.routines_locked():
            return _reply(f"Way to go, {name}! Show a grown-up, and when they tell me or tap it off, it counts. "
                          f"{'Finish them all and you get a star! ⭐' if routine in mh.star_routines() else ''}".strip())
    elif mh.routines_locked() and not mh._grownup():
        return _reply(f"The routines are locked, so I need to hear a grown-up's voice to check that off. "
                      f"You can also tap 🔒 on the Mavae Screen and use your PIN.")

    remaining = [i for i in left if i not in targets]
    star = routine in mh.star_routines()
    if not remaining:
        done_text = (f"That's the whole {label} routine for {name}! {'A gold star is on its way. ⭐' if star else 'Great job!'}")
    else:
        what = _join([t.title.lower() for t in targets])
        done_text = f"Checked off {what} for {name}! {len(remaining)} to go."
    return _reply(done_text, do={'kind': 'routine.check', 'child': child, 'item_ids': [t.id for t in targets],
                                 'day': today.isoformat(), 'routine': routine})


def _pick_done(name: str, wants_all: bool, label: str, matched: list) -> str:
    if wants_all:
        return f"{name} already finished the {label} routine! ⭐"
    return f"“{matched[0].title}” is already checked off for {name}."
