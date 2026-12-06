"""Mavae on Android: which messages become things she does on the phone."""
import pytest

from app.services.mavae_phone import parse


@pytest.mark.parametrize('text, expect', [
    ('Set an alarm for 6:30 am', {'action': 'alarm', 'hour': 6, 'minute': 30}),
    ('hey mavae, wake me up at 7 pm', {'action': 'alarm', 'hour': 19, 'minute': 0}),
    ('alarm 5:45 called gym', {'action': 'alarm', 'hour': 5, 'minute': 45, 'label': 'gym'}),
    ('set a timer for 10 minutes', {'action': 'timer', 'seconds': 600}),
    ('ten minute timer for pasta', {'action': 'timer', 'seconds': 600, 'label': 'pasta'}),
    ('timer 90 seconds', {'action': 'timer', 'seconds': 90}),
    ('set a timer for half an hour', {'action': 'timer', 'seconds': 1800}),
    ('Call Rachel', {'action': 'call', 'to': 'Rachel'}),
    ('dial 555 123 4567', {'action': 'call', 'to': '555 123 4567'}),
    ("text Rachel saying I'm on my way", {'action': 'sms', 'to': 'Rachel', 'message': "I'm on my way"}),
    ('send a text to Mom: running late', {'action': 'sms', 'to': 'Mom', 'message': 'running late'}),
    ('navigate to Costco', {'action': 'navigate', 'destination': 'Costco'}),
    ('take me home', {'action': 'navigate', 'destination': 'home'}),
    ('turn on the flashlight', {'action': 'torch', 'on': True}),
    ('flashlight off', {'action': 'torch', 'on': False}),
    ('volume up', {'action': 'volume', 'step': 1}),
    ('set the volume to 40%', {'action': 'volume', 'level': 40}),
    ('mute', {'action': 'volume', 'mute': True}),
    ('pause the music', {'action': 'media', 'key': 'pause'}),
    ('next song', {'action': 'media', 'key': 'next'}),
    ('turn on do not disturb', {'action': 'dnd', 'on': True}),
    ('turn off do not disturb', {'action': 'dnd', 'on': False}),
    ('find my phone', {'action': 'ring'}),
    ("what's my battery level", {'action': 'battery'}),
    ('turn off wifi', {'action': 'panel', 'panel': 'wifi'}),
    ('open Spotify', {'action': 'open_app', 'app': 'Spotify'}),
    ('could you please launch the camera', {'action': 'open_app', 'app': 'camera'}),
])
def test_phone_commands(text, expect):
    plan = parse(text)
    assert plan and plan['kind'] == 'phone' and plan['say'], text
    for k, v in expect.items():
        assert plan[k] == v, (text, k, plan)


@pytest.mark.parametrize('text', ['open the garage', 'turn on the kitchen light', 'what is the weather', 'add milk to the list',
                                  'call it a day?', 'open the chores page', 'tell me a joke', 'pause', 'how are you'])
def test_not_phone_commands(text):
    plan = parse(text)
    if text == 'pause':
        assert plan and plan['action'] == 'media'
    else:
        assert plan is None, (text, plan)
