// "Teach Mavae your voice" (templates/mavae_voice.html).
(function () {
  var root = document.getElementById('mavaeVoice');
  if (!root || !window.MavaeMic) return;
  var $ = function (id) { return document.getElementById(id); };
  var me = root.getAttribute('data-me');
  var admin = root.getAttribute('data-admin') === 'yes';

  var GROWNUP = [
    'Hey Mavae.',
    'Hey Mavae, what’s on the calendar today?',
    'Hey Mavae.',
    'Hey Mavae, add milk and eggs to the grocery list.',
    'I’d love to watch something fun tonight, maybe a movie with the whole family.',
    'Good morning, Mavae! How’s the weather looking today?'
  ];
  var KID = [
    'Hey Mavae!',
    'Hey Mavae, how many stars do I have?',
    'Hey Mavae!',
    'My favorite animal is a puppy, and I love to dance.',
    'Goodnight, Mavae! See you tomorrow.',
    'Can you put on my favorite show, please?'
  ];

  var phrases = GROWNUP;
  var takes = [];
  var step = 0;
  var stopMic = null;
  var recording = false;
  var current = [];
  var heardSpeech = false;
  var quietFor = 0;
  var startedAt = 0;

  function person() { return $('mvPerson').value; }
  function isKid() { var o = $('mvPerson').selectedOptions[0]; return o && o.getAttribute('data-kid') === 'yes'; }

  function api(path, body) {
    return fetch(path, {
      method: 'POST', credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body || {})
    }).then(function (r) { return r.json().catch(function () { return {}; }); });
  }

  function paint() {
    $('mvSteps').innerHTML = phrases.map(function (_, i) {
      return '<span class="' + (i < step ? 'done' : i === step ? 'now' : '') + '"></span>';
    }).join('');
    if (step >= phrases.length) {
      $('mvCount').textContent = 'All done!';
      $('mvPhrase').textContent = isKid() ? 'Great job! Mavae is learning your voice…' : 'Thanks! Mavae is learning your voice…';
      $('mvRecord').hidden = true;
      $('mvRedo').hidden = true;
      return;
    }
    $('mvCount').textContent = 'Phrase ' + (step + 1) + ' of ' + phrases.length + (isKid() ? ' (read it out loud!)' : '');
    $('mvPhrase').textContent = '“' + phrases[step] + '”';
    $('mvRecord').hidden = false;
    $('mvRecord').textContent = recording ? 'Done' : (step === 0 ? 'Start recording' : 'Record');
    $('mvRecord').classList.toggle('rec', recording);
    $('mvRedo').hidden = recording || step === 0;
  }

  function reset() {
    phrases = isKid() ? KID : GROWNUP;
    takes = [];
    step = 0;
    $('mvStatus').textContent = '';
    $('mvTip').textContent = isKid()
      ? 'Grown-up helper: read each phrase together, then let ' + person() + ' say it. Find a quiet spot!'
      : 'Find a quiet spot and talk the way you normally would, about an arm’s length from the device.';
    paint();
  }

  function finishTake() {
    if (!recording) return;
    recording = false;
    if (stopMic) { stopMic(); stopMic = null; }
    $('mvMeter').style.width = '0';
    var total = current.reduce(function (n, c) { return n + c.length; }, 0);
    if (!heardSpeech || total < 16000 * 0.6) {
      $('mvStatus').textContent = 'I didn’t catch that. Try again a little louder?';
      paint();
      return;
    }
    var take = new Int16Array(total);
    var at = 0;
    current.forEach(function (c) { take.set(c, at); at += c.length; });
    takes[step] = MavaeMic.toBase64(take);
    step += 1;
    $('mvStatus').textContent = step < phrases.length ? (isKid() ? 'Awesome!' : 'Got it.') : '';
    paint();
    if (step >= phrases.length) submit();
  }

  function record() {
    if (recording) { finishTake(); return; }
    current = [];
    heardSpeech = false;
    quietFor = 0;
    startedAt = Date.now();
    $('mvStatus').textContent = 'Listening…';
    MavaeMic.start(function (chunk) {
      if (!recording) return;
      current.push(chunk);
      var lvl = MavaeMic.level(chunk);
      $('mvMeter').style.width = Math.min(100, Math.round(lvl * 600)) + '%';
      if (lvl > 0.02) { heardSpeech = true; quietFor = 0; } else if (heardSpeech) { quietFor += chunk.length / 16000; }
      // Stop by itself after a pause, or after 9 seconds.
      if ((heardSpeech && quietFor > 1.2) || Date.now() - startedAt > 9000) finishTake();
    }).then(function (stop) {
      stopMic = stop;
      recording = true;
      paint();
    }).catch(function (err) {
      $('mvStatus').textContent = 'I can’t use the microphone: ' + err.message + ' Check the browser’s microphone permission for this site.';
    });
  }

  function submit() {
    $('mvStatus').textContent = 'Learning your voice…';
    api('/api/mavae/voice/enroll', { person: person(), samples: takes }).then(function (data) {
      if (data.ok) {
        $('mvStatus').textContent = isKid()
          ? 'Yay! Mavae knows your voice now, ' + person() + '! Try saying “Hey Mavae!”'
          : 'Done! Mavae knows your voice now. Try “Hey Mavae” on a device that’s listening.';
      } else {
        $('mvStatus').textContent = (data.error || 'Something went wrong.') + ' Let’s try again.';
        step = 0;
        takes = [];
      }
      paint();
      if (step === 0) $('mvRecord').hidden = false;
      loadVoices();
    });
  }

  function loadVoices() {
    api('/api/mavae/voice/list').then(function (data) {
      var list = $('mvVoices');
      if (!data.ok) { list.innerHTML = '<li>' + (data.error || 'Mavae’s ears aren’t set up yet.') + '</li>'; return; }
      var voices = data.voices || [];
      if (!voices.length) { list.innerHTML = '<li>No voices yet. You can be the first!</li>'; return; }
      list.innerHTML = '';
      voices.forEach(function (v) {
        var li = document.createElement('li');
        var label = document.createElement('span');
        label.textContent = v.person + (v.updated ? ' · learned ' + new Date(v.updated).toLocaleDateString() : '');
        li.appendChild(label);
        if (v.person === me || admin) {
          var b = document.createElement('button');
          b.type = 'button';
          b.className = 'mv-btn secondary';
          b.textContent = 'Forget';
          b.addEventListener('click', function () {
            if (!confirm('Have Mavae forget ' + v.person + '’s voice?')) return;
            api('/api/mavae/voice/forget', { person: v.person }).then(loadVoices);
          });
          li.appendChild(b);
        }
        list.appendChild(li);
      });
    });
  }

  $('mvRecord').addEventListener('click', record);
  $('mvRedo').addEventListener('click', function () { if (step > 0) { step -= 1; takes.length = step; paint(); } });
  $('mvPerson').addEventListener('change', reset);
  reset();
  loadVoices();
})();
