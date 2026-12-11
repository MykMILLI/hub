// Mavae chat panel for Home Hub (see templates/_mavae.html).
//
// Home Hub plans what Mavae should do (/api/mavae/chat). When the reply carries
// a `do` plan, this page carries it out through Home Hub's normal endpoints as
// the signed-in person, so the usual permissions, history and notifications
// apply, and shows an Undo. Her voice comes from /api/mavae/speech (the same
// voice MILLITOP TV uses); if that's unavailable she uses the browser's voice.
(function () {
  var fab = document.getElementById('mavaeFab');
  var panel = document.getElementById('mavaePanel');
  var log = document.getElementById('mavaeLog');
  var form = document.getElementById('mavaeForm');
  var input = document.getElementById('mavaeInput');
  var voiceBtn = document.getElementById('mavaeVoice');
  var micBtn = document.getElementById('mavaeMic');
  if (!fab || !panel) return;
  var me = panel.getAttribute('data-member') || '';
  var history = [];
  // The saved conversation this panel is in (kept for 2 hours of quiet, across pages).
  var CONVO_KEY = 'mavae.conversation';
  var conversationId = null;
  var currentMood = null;
  try {
    var saved = JSON.parse(localStorage.getItem(CONVO_KEY) || 'null');
    if (saved && saved.id && Date.now() - saved.at < 2 * 3600 * 1000) conversationId = saved.id;
  } catch (_) {}
  function rememberConversation(id) {
    conversationId = id || null;
    try { if (id) localStorage.setItem(CONVO_KEY, JSON.stringify({ id: id, at: Date.now() })); else localStorage.removeItem(CONVO_KEY); } catch (_) {}
  }
  function surface() {
    if (location.pathname.indexOf('/mavae/app') === 0) return 'app';
    try { if (location.pathname === '/mavae' || localStorage.getItem('mavaeDeviceKey')) return 'device'; } catch (_) {}
    return 'hub';
  }
  var pending = null;
  var lastUndo = null; // undo steps for the last thing she did, if a correction says it was wrong
  var actingAs = me;   // who she answered as (a recognized voice can be one of the kids)
  var lastAsked = '';
  var busy = false;
  var audio = null;
  var voiceOn = true;
  try { voiceOn = localStorage.getItem('mavae.voice') !== 'off'; } catch (_) { /* private mode */ }

  // ------------------------------------------------------------------ panel
  function toggle(open) {
    var show = open === undefined ? !panel.classList.contains('open') : open;
    panel.classList.toggle('open', show);
    fab.setAttribute('aria-expanded', show ? 'true' : 'false');
    if (show) {
      greet();
      setTimeout(function () { input.focus(); }, 30);
    } else {
      stopSpeaking();
    }
  }

  var greeted = false;
  function greet() {
    if (greeted) return;
    greeted = true;
    var hello = document.getElementById('mavaeHello');
    if (!hello) return;
    var h = new Date().getHours();
    var part = h < 5 ? 'You’re up late' : h < 12 ? 'Good morning' : h < 17 ? 'Good afternoon' : 'Good evening';
    var first = (me || 'there').split(' ')[0];
    hello.firstChild.textContent = part + ', ' + first + '! What can I do for you? I can add things to your shopping lists, hand out chores, post memos, give the kids gold stars, or just chat.\n';
  }

  function bubble(text, mine) {
    var div = document.createElement('div');
    div.className = 'mavae-msg ' + (mine ? 'mavae-me' : 'mavae-her');
    div.textContent = text;
    log.appendChild(div);
    log.scrollTop = log.scrollHeight;
    return div;
  }

  function typing() {
    var div = document.createElement('div');
    div.className = 'mavae-msg mavae-her mavae-typing';
    div.setAttribute('aria-label', 'Mavae is typing');
    div.innerHTML = '<span></span><span></span><span></span>';
    log.appendChild(div);
    log.scrollTop = log.scrollHeight;
    return div;
  }

  function addRow(div) {
    var row = document.createElement('div');
    row.className = 'mavae-actions';
    div.appendChild(row);
    return row;
  }

  function addLinks(div, actions) {
    if (!actions || !actions.length) return;
    var row = addRow(div);
    actions.forEach(function (action) {
      var a = document.createElement('a');
      a.href = action.url;
      a.textContent = action.label;
      row.appendChild(a);
    });
  }

  // Where a web answer came from.
  function addSources(div, sources) {
    if (!sources || !sources.length) return;
    var row = addRow(div);
    sources.forEach(function (s, i) {
      var a = document.createElement('a');
      a.href = s.url; a.target = '_blank'; a.rel = 'noopener';
      a.textContent = (i + 1) + '. ' + (s.source || s.title || 'source');
      a.title = s.title || s.url;
      row.appendChild(a);
    });
  }

  function addChoices(div, choices) {
    if (!choices || !choices.length) return;
    var row = addRow(div);
    choices.forEach(function (label) {
      var b = document.createElement('button');
      b.type = 'button';
      b.className = 'mavae-chip';
      b.textContent = label;
      b.setAttribute('data-ask', label);
      row.appendChild(b);
    });
  }

  // ----------------------------------------------------------------- voice
  function paintVoice() {
    voiceBtn.setAttribute('aria-pressed', voiceOn ? 'true' : 'false');
    voiceBtn.title = voiceOn ? 'Mavae speaks her replies (tap to mute)' : 'Mavae is muted (tap to hear her)';
    var wave = voiceBtn.querySelector('.mavae-wave');
    if (wave) wave.style.display = voiceOn ? '' : 'none';
  }

  function forSpeech(text) {
    return String(text || '')
      .replace(/[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}\u{2B50}]/gu, '')
      .replace(/[“”]/g, '"')
      .replace(/\s+/g, ' ')
      .trim()
      .slice(0, 600);
  }

  var speechToken = 0;

  // Her face in the panel header: a plasma globe that follows what she is doing.
  var orb = null;
  try { var faceEl = document.getElementById('mavaeFace'); if (faceEl && window.MavaeOrb) orb = window.MavaeOrb.mount(faceEl, { state: 'idle' }); } catch (_) { orb = null; }
  function orbState(st) { if (orb) { try { orb.setState(st); } catch (_) {} } }
  var streamAbort = null;

  function stopSpeaking() {
    speechToken++;
    if (streamAbort) { try { streamAbort.abort(); } catch (_) {} streamAbort = null; }
    orbState('idle');
    if (audio) { try { audio.pause(); } catch (_) {} audio = null; }
    if (window.speechSynthesis) { try { window.speechSynthesis.cancel(); } catch (_) {} }
    fab.classList.remove('speaking');
  }

  // Backup voice when hers can't be reached: always a woman's voice. Browsers
  // load their voice list late, so wait for it instead of taking the default
  // (on Windows that's "Microsoft David", a man).
  var FEMALE = ['Microsoft Ava', 'Microsoft Emma', 'Microsoft Jenny', 'Microsoft Aria', 'Microsoft Michelle', 'Google US English',
    'Samantha', 'Ava', 'Allison', 'Susan', 'Microsoft Zira', 'Google UK English Female', 'Karen', 'Moira', 'Tessa', 'Fiona', 'Victoria'];
  var MALE = /\b(david|mark|guy|george|james|daniel|alex|fred|ryan|eric|christopher|andrew|brian|roger|steffan|tony|thomas|male)\b/i;

  function femaleVoice(voices) {
    var english = voices.filter(function (v) { return /^en/i.test(v.lang || ''); });
    for (var i = 0; i < FEMALE.length; i++) {
      var hit = english.filter(function (v) { return v.name.indexOf(FEMALE[i]) === 0 || v.name.indexOf(FEMALE[i] + ' ') >= 0; })
        .sort(function (a, b) { return (/natural|online|neural/i.test(b.name) ? 1 : 0) - (/natural|online|neural/i.test(a.name) ? 1 : 0); })[0];
      if (hit) return hit;
    }
    return english.filter(function (v) { return /female|woman/i.test(v.name) && !MALE.test(v.name); })[0] || null;
  }

  function voicesReady() {
    var synth = window.speechSynthesis;
    var now = synth.getVoices() || [];
    if (now.length) return Promise.resolve(now);
    return new Promise(function (resolve) {
      var done = false;
      var finish = function () { if (!done) { done = true; resolve(synth.getVoices() || []); } };
      synth.addEventListener('voiceschanged', finish, { once: true });
      setTimeout(finish, 1500);
    });
  }

  function browserVoice(text) {
    if (!window.speechSynthesis || !window.SpeechSynthesisUtterance) return;
    voicesReady().then(function (voices) {
      var pick = femaleVoice(voices);
      if (!pick) return; // no woman's voice on this device: stay quiet rather than sound like someone else
      var u = new SpeechSynthesisUtterance(text);
      u.voice = pick;
      u.lang = pick.lang;
      u.rate = 1.0;
      u.pitch = /natural|online|neural/i.test(pick.name) ? 1.0 : 1.1;
      u.onend = function () { fab.classList.remove('speaking'); };
      fab.classList.add('speaking');
      window.speechSynthesis.speak(u);
    });
  }

  // Her replies are spoken a sentence at a time: the first (short) sentence
  // starts playing as soon as it's ready while the next one is being made, so
  // she starts talking almost right away instead of after the whole reply.
  function sentences(text) {
    var raw = String(text || '').match(/[^.!?…]+(?:[.!?…]+["”’)\]]*|$)\s*/g) || [String(text || '')];
    var out = [];
    raw.forEach(function (p) {
      p = p.trim();
      if (!p) return;
      if (out.length && (out[out.length - 1].length < 18 || out.length >= 6)) out[out.length - 1] += ' ' + p;
      else out.push(p);
    });
    return out.length ? out : [String(text || '')];
  }

  function speechClip(text) {
    return fetch('/api/mavae/speech', {
      method: 'POST', credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text: forSpeech(text), mood: currentMood })
    }).then(function (r) {
      if (r.status !== 200) throw new Error('no voice');
      return r.blob();
    });
  }

  // Speaks parts in order. onPart(i) fires when part i starts playing,
  // onDone when everything has been said (or handed to the backup voice).
  function speakParts(parts, onPart, onDone) {
    stopSpeaking();
    var token = speechToken;
    var finished = false;
    function done() { if (!finished) { finished = true; fab.classList.remove('speaking'); onDone(); } }
    function fail(i) {
      if (token !== speechToken) return;
      onPart(parts.length - 1);
      browserVoice(forSpeech(parts.slice(i).join(' ')));
      done();
    }
    function play(i, clip) {
      clip.then(function (blob) {
        if (token !== speechToken) return;
        var following = i + 1 < parts.length ? speechClip(parts[i + 1]) : null;
        if (following) following.catch(function () {});
        var url = URL.createObjectURL(blob);
        audio = new Audio(url);
        audio.onplaying = function () { fab.classList.add('speaking'); onPart(i); };
        audio.onended = function () {
          URL.revokeObjectURL(url);
          if (token !== speechToken) return;
          if (following) play(i + 1, following); else done();
        };
        audio.onerror = function () { fail(i); };
        var started = audio.play();
        if (started && started.catch) started.catch(function () { fail(i); });
      }).catch(function () { fail(i); });
    }
    play(0, speechClip(parts[0]));
  }

  function speak(text) {
    if (!voiceOn || !forSpeech(text)) return;
    speakParts(sentences(text), function () {}, function () {});
  }

  // Shows a reply in a bubble. With her voice on, each sentence appears as
  // she starts saying it; `after` adds buttons once the words are all shown.
  function present(div, text, after) {
    after = after || function () {};
    if (!voiceOn || !forSpeech(text)) { div.textContent = text; after(); return; }
    var parts = sentences(text);
    div.textContent = '';
    var words = document.createElement('span');
    var dots = document.createElement('span');
    dots.className = 'mavae-typing';
    dots.innerHTML = '<span></span><span></span><span></span>';
    div.appendChild(words);
    div.appendChild(dots);
    var shown = 0;
    var completed = false;
    function reveal(upTo) {
      if (dots.parentNode) dots.remove();
      while (shown <= upTo && shown < parts.length) {
        words.textContent += (shown ? ' ' : '') + parts[shown];
        shown++;
      }
      log.scrollTop = log.scrollHeight;
    }
    function finish() { if (completed) return; completed = true; reveal(parts.length - 1); after(); }
    // Never leave the words waiting long if her voice is slow to start.
    var safety = setTimeout(finish, 3500);
    speakParts(parts, function (i) {
      if (i === 0) clearTimeout(safety);
      reveal(i);
      if (i === parts.length - 1) finish();
    }, function () { clearTimeout(safety); finish(); });
  }

  // ------------------------------------------------------------ doing things
  function call(method, url, body) {
    return fetch(url, {
      method: method, credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', 'X-Mavae': '1' },
      body: body === undefined ? undefined : JSON.stringify(body)
    }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (data) {
        if (!r.ok || data.ok === false) throw new Error(data.error || 'That didn’t go through.');
        return data;
      });
    });
  }

  function token() {
    return 'mavae-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 10);
  }

  // Each runner returns the undo steps for what it did.
  var runners = {
    'routine.check': function (plan) {
      var undo = [];
      return (plan.item_ids || []).reduce(function (chain, id) {
        return chain.then(function () {
          return call('POST', '/api/mavae/routines/check', { item_id: id, child: plan.child, day: plan.day, done: true }).then(function () {
            undo.push(['POST', '/api/mavae/routines/check', { item_id: id, child: plan.child, day: plan.day, done: false }]);
          });
        });
      }, Promise.resolve()).then(function () { return undo; }, function (err) { err.undo = undo; throw err; });
    },
    'shopping.add': function (plan) {
      var undo = [];
      return (plan.items || []).reduce(function (chain, item) {
        return chain.then(function () {
          return call('POST', '/api/shopping/items', { item: item, list_id: plan.list_id, creator: actingAs }).then(function (data) {
            if (data.item && data.item.id) undo.push(['DELETE', '/api/shopping/items/' + data.item.id + '?user=' + encodeURIComponent(actingAs)]);
          });
        });
      }, Promise.resolve()).then(function () { return undo; }, function (err) { err.undo = undo; throw err; });
    },
    'chore.add': function (plan) {
      return call('POST', '/api/chores', {
        description: plan.description, creator: actingAs, task_type: plan.task_type || 'chore',
        assignees: plan.assignees || [], tags: plan.up_for_grabs ? ['up-for-grabs'] : []
      }).then(function (data) {
        return data.item && data.item.id ? [['DELETE', '/api/chores/' + data.item.id + '?user=' + encodeURIComponent(actingAs)]] : [];
      });
    },
    'todo.add': function (plan) {
      var undo = [];
      return (plan.items || []).reduce(function (chain, text) {
        return chain.then(function () {
          return call('POST', '/api/chores', { description: text, creator: actingAs, task_type: 'todo', assignees: plan.assignees || [actingAs], tags: [] }).then(function (data) {
            if (data.item && data.item.id) undo.push(['DELETE', '/api/chores/' + data.item.id + '?user=' + encodeURIComponent(actingAs)]);
          });
        });
      }, Promise.resolve()).then(function () { return undo; }, function (err) { err.undo = undo; throw err; });
    },
    'agenda.add': function (plan) {
      var undo = [];
      return (plan.entries || []).reduce(function (chain, e) {
        return chain.then(function () {
          return call('POST', '/api/daily-agenda/entries', {
            member_name: plan.member || actingAs, date: e.date, start_time: e.start_time, end_time: e.end_time || '',
            location_name: e.location_name, location_address: e.location_address || '', details: e.details || ''
          }).then(function (data) {
            if (data.entry && data.entry.id) undo.push(['DELETE', '/api/daily-agenda/entries/' + data.entry.id]);
          });
        });
      }, Promise.resolve()).then(function () { return undo; }, function (err) { err.undo = undo; throw err; });
    },
    'memo.add': function (plan) {
      return call('POST', '/api/home-screen/memos', { text: plan.text, visibility: plan.visibility, for: plan['for'] || [] }).then(function (data) {
        return data.memo && data.memo.id ? [['POST', '/api/home-screen/memos/' + data.memo.id + '/done', {}]] : [];
      });
    },
    'reminder.add': function (plan) {
      var forWho = plan['for'] || [];
      return call('POST', '/api/calendar/events', {
        title: plan.title, event_type: 'reminder', start_date: plan.date, end_date: plan.date,
        start_time: plan.start_time, end_time: plan.end_time, is_all_day: false,
        visibility: forWho.length ? 'restricted' : 'family', invited_members: forWho, for_members: forWho,
        reminder_at: plan.reminder_at
      }).then(function (data) {
        return data.event && data.event.id ? [['DELETE', '/api/calendar/events/' + data.event.id]] : [];
      });
    },
    'star.give': function (plan) {
      var undo = [];
      var jobs = [];
      (plan.children || []).forEach(function (child) {
        for (var i = 0; i < Math.min(plan.count || 1, 5); i++) jobs.push(child);
      });
      return jobs.reduce(function (chain, child) {
        return chain.then(function () {
          return call('POST', '/api/gold-stars/awards', { child_name: child, note: plan.note || '', client_token: token() }).then(function (data) {
            if (data.award_id) undo.push(['POST', '/api/gold-stars/awards/' + data.award_id + '/void', { reason: 'Undone in Mavae right after it was given' }]);
          });
        });
      }, Promise.resolve()).then(function () { return undo; }, function (err) { err.undo = undo; throw err; });
    }
  };

  function runUndo(steps) {
    return steps.reduceRight(function (chain, step) {
      return chain.then(function () { return call(step[0], step[1], step[2]); });
    }, Promise.resolve());
  }

  function changed(kind) {
    try { window.dispatchEvent(new CustomEvent('mavae:changed', { detail: { kind: kind } })); } catch (_) {}
  }

  function tellUndo(said, did) {
    // She notes it for the trainers to look at; nothing changes until they approve.
    fetch('/api/mavae/feedback', {
      method: 'POST', credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ kind: 'undo', said: said, did: did })
    }).catch(function () {});
  }

  function perform(plan, doneText, div, undoFirst) {
    var run = runners[plan.kind];
    if (!run) { div.textContent = 'I’m not able to do that one yet.'; return; }
    var said = lastAsked;
    var before = undoFirst && undoFirst.length ? runUndo(undoFirst).then(function () { changed(plan.kind); }, function () {}) : Promise.resolve();
    before.then(function () { return run(plan); }).then(function (undo) {
      lastUndo = undo.length ? undo : null;
      changed(plan.kind);
      history.push({ role: 'assistant', text: doneText });
      present(div, doneText, function () { if (undo.length) addUndo(); });
      function addUndo() {
        var row = addRow(div);
        var b = document.createElement('button');
        b.type = 'button';
        b.className = 'mavae-chip';
        b.textContent = 'Undo';
        b.addEventListener('click', function () {
          b.disabled = true;
          runUndo(undo).then(function () {
            b.textContent = 'Undone';
            if (lastUndo === undo) lastUndo = null;
            tellUndo(said, doneText);
            present(bubble('', false), 'Okay, I took that back. No harm done!');
            changed(plan.kind);
          }).catch(function (err) {
            b.disabled = false;
            bubble('Hmm, I couldn’t undo that: ' + err.message, false);
          });
        });
        row.appendChild(b);
      }
    }).catch(function (err) {
      var sorry = 'Oh no, that didn’t go through. ' + (err.message || '') + ' Want to try again?';
      present(div, sorry);
      if (err.undo && err.undo.length) runUndo(err.undo).catch(function () {});
    });
  }

  // ------------------------------------------------------------ the chat
  function ask(text, speaker) {
    text = (text || '').trim();
    if (!text || busy) return;
    // An answer to something Mavae offered on this screen ("Ready for Good Morning America?")
    if (offered && Date.now() < offered.until) {
      if (/^(?:y|yes|yeah|yep|yup|sure|ok(?:ay)?|please|do it|go ahead|open it|let'?s go)\b/i.test(text)) {
        bubble(text, true); answerOffer(true); return;
      }
      if (/^(?:no|nope|nah|not now|later|maybe later|never ?mind)\b/i.test(text)) {
        bubble(text, true); answerOffer(false); return;
      }
    }
    busy = true;
    stopSpeaking();
    bubble(text, true);
    var waiting = typing();
    var sentPending = pending;
    pending = null;
    lastAsked = text;
    var payload = { message: text, history: history.slice(-8), page: location.pathname, pending: sentPending, speaker: speaker || null,
      conversation_id: conversationId, surface: surface() };
    var live = null;       // the bubble her words are appearing in as she speaks
    var streamedOk = false;
    function plainChat() {
      return fetch('/api/mavae/chat', {
        method: 'POST', credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload)
      }).then(function (r) { return r.json().catch(function () { return {}; }); });
    }
    var getData;
    if (window.MavaeStream && window.MavaeStream.ask && window.fetch && window.AbortController) {
      streamAbort = new AbortController();
      orbState('thinking');
      getData = window.MavaeStream.ask({
        url: '/api/mavae/chat/stream', body: payload, voice: voiceOn, speechUrl: '/api/mavae/speech', signal: streamAbort.signal,
        onReveal: function (t) {
          if (!t) return;
          if (!live) { waiting.remove(); live = bubble('', false); }
          live.textContent = t; streamedOk = true; log.scrollTop = log.scrollHeight;
        },
        onState: function (st) { orbState(st); if (st === 'speaking') fab.classList.add('speaking'); }
      }).then(function (out) { streamAbort = null; return out.data; },
        function (err) { streamAbort = null; if (streamedOk || (err && err.name === 'AbortError')) throw err; return plainChat(); });
    } else {
      getData = plainChat();
    }
    getData
      .then(function (data) {
        waiting.remove();
        orbState('idle'); fab.classList.remove('speaking');
        var answer = data.text || data.error || 'Sorry, I lost my train of thought. Could you say that again?';
        history.push({ role: 'user', text: text });
        currentMood = data.mood || null;
        if (data.conversation_id) rememberConversation(data.conversation_id);
        if (data.resume && data.resume.turns) showConversation(data.resume.turns, true);
        pending = data.pending || null;
        actingAs = data.as || me;
        // A correction ("no, I meant Costco") can mean the last thing she did was wrong.
        var undoFirst = data.undo_last && lastUndo ? lastUndo : null;
        if (undoFirst) lastUndo = null;
        if (data['do']) {
          var div = bubble('On it…', false);
          addLinks(div, data.actions);
          perform(data['do'], answer, div, undoFirst);
          return;
        }
        if (undoFirst) runUndo(undoFirst).then(function () { changed('undo'); }, function () {});
        var reply = live || bubble('', false);
        history.push({ role: 'assistant', text: answer });
        var extras = function () {
          addChoices(reply, data.choices);
          addLinks(reply, data.actions);
          addSources(reply, data.sources);
        };
        if (live) { if (reply.textContent !== answer) reply.textContent = answer; extras(); } // already shown and spoken, in step
        else present(reply, answer, extras);
        var go = (data.actions || []).filter(function (a) { return a.open; })[0];
        if (go) setTimeout(function () { location.href = go.url; }, 1200);
      })
      .catch(function (err) {
        waiting.remove();
        orbState('idle'); fab.classList.remove('speaking');
        if (err && err.name === 'AbortError') return;
        if (!live) bubble('I can’t reach Home Hub right now. Give me a moment and try again?', false);
      })
      .then(function () { busy = false; });
  }

  // ------------------------------------------------------------ listening
  var Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (Recognition && micBtn) {
    micBtn.hidden = false;
    var rec = null;
    micBtn.addEventListener('click', function () {
      if (earsReady()) { pushToTalk(); return; }
      if (rec) { rec.stop(); return; }
      stopSpeaking();
      rec = new Recognition();
      rec.lang = navigator.language || 'en-US';
      rec.interimResults = true;
      rec.maxAlternatives = 1;
      micBtn.classList.add('listening');
      micBtn.setAttribute('aria-label', 'Stop listening');
      var finalText = '';
      rec.onresult = function (e) {
        var interim = '';
        for (var i = e.resultIndex; i < e.results.length; i++) {
          if (e.results[i].isFinal) finalText += e.results[i][0].transcript;
          else interim += e.results[i][0].transcript;
        }
        input.value = (finalText + interim).trim();
      };
      rec.onerror = function () {};
      rec.onend = function () {
        micBtn.classList.remove('listening');
        micBtn.setAttribute('aria-label', 'Talk to Mavae');
        rec = null;
        var said = input.value.trim();
        if (said) { input.value = ''; ask(said); }
      };
      rec.start();
    });
  }

  // ------------------------------------------------------- "Hey Mavae"
  // When listening is on for this device, the microphone streams to Mavae's
  // ears on the family's own server. They answer {type:"wake"} when someone
  // says "Hey Mavae" and {type:"heard", text, speaker} with the request.
  var earBtn = document.getElementById('mavaeEar');
  var ears = null;
  var stopEarMic = null;
  var earPing = null;
  var earRetry = 1000;
  var listeningBubble = null;
  var listenOn = false;
  try { listenOn = localStorage.getItem('mavae.listen') === 'on'; } catch (_) {}
  if (document.body.dataset.mavaeEmbedded === 'true' && window.parent !== window) listenOn = false;
  // The Mavae app page (mavae_app.html, data-mavae-host="app") shows "Hey Mavae" in its own conversation;
  // this panel only does the listening there. Inside the Mavae Android app only that page listens
  // (its other tabs are Hub pages too, and two listeners would fight over the microphone).
  var host = document.body.dataset.mavaeHost || '';
  var inAndroidApp = /MavaeApp\//.test(navigator.userAgent);
  var earsAllowed = !(inAndroidApp && host !== 'app');
  var earsPaused = false;
  if (!earsAllowed) listenOn = false;

  function earsReady() { return !!(ears && ears.readyState === 1 && stopEarMic); }

  function chime() {
    try {
      var Ctx = window.AudioContext || window.webkitAudioContext;
      var ctx = new Ctx();
      [660, 880].forEach(function (hz, i) {
        var o = ctx.createOscillator();
        var g = ctx.createGain();
        o.frequency.value = hz;
        g.gain.setValueAtTime(0.0001, ctx.currentTime + i * 0.12);
        g.gain.exponentialRampToValueAtTime(0.15, ctx.currentTime + i * 0.12 + 0.02);
        g.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + i * 0.12 + 0.18);
        o.connect(g); g.connect(ctx.destination);
        o.start(ctx.currentTime + i * 0.12); o.stop(ctx.currentTime + i * 0.12 + 0.2);
      });
      setTimeout(function () { ctx.close(); }, 600);
    } catch (_) {}
  }

  function showListening(speaker) {
    toggle(true);
    stopSpeaking();
    fab.classList.add('awake');
    if (!listeningBubble) {
      listeningBubble = bubble(speaker ? 'Yes, ' + speaker.split(' ')[0] + '? I’m listening…' : 'I’m listening…', false);
      listeningBubble.classList.add('mavae-typing-note');
    }
  }

  function clearListening() {
    fab.classList.remove('awake');
    if (listeningBubble) { listeningBubble.remove(); listeningBubble = null; }
  }

  function pushToTalk() {
    if (!earsReady()) return;
    ears.send(JSON.stringify({ type: 'ptt' }));
    chime();
    showListening();
  }

  function paintEar() {
    earBtn.setAttribute('aria-pressed', listenOn ? 'true' : 'false');
    earBtn.title = listenOn ? 'Listening for “Hey Mavae” on this device (tap to stop)' : 'Listen for “Hey Mavae” on this device';
    fab.classList.toggle('ears-on', listenOn && earsReady());
  }

  function closeEars() {
    if (earPing) { clearInterval(earPing); earPing = null; }
    if (stopEarMic) { stopEarMic(); stopEarMic = null; }
    if (ears) { try { ears.onclose = null; ears.close(); } catch (_) {} ears = null; }
    clearListening();
    paintEar();
  }

  function openEars() {
    if (!listenOn || ears || earsPaused || !earsAllowed) return;
    // The Mavae app is your own device, signed in as you: wake for "Hey Mavae" even when your voice on this
    // microphone doesn't match your voice profile closely enough (shared screens keep the voices-only check).
    fetch('/api/mavae/ears/ticket', { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(host === 'app' ? { voices_only: false } : {}) })
      .then(function (r) { return r.json().catch(function () { return {}; }); })
      .then(function (data) {
        if (!data.ok || !data.url) throw new Error(data.error || 'no ticket');
        var socket = new WebSocket(data.url);
        socket.binaryType = 'arraybuffer';
        ears = socket;
        socket.onopen = function () {
          earRetry = 1000;
          MavaeMic.start(function (chunk) {
            if (socket.readyState !== 1) return;
            if (fab.classList.contains('speaking') || window.__mavaeSpeaking) return; // don't hear herself
            socket.send(chunk.buffer);
          }).then(function (stop) {
            stopEarMic = stop;
            paintEar();
            if (host === 'app') document.dispatchEvent(new CustomEvent('mavae:ears', { detail: { type: 'ready' } }));
          }).catch(function (err) {
            listenOn = false;
            try { localStorage.setItem('mavae.listen', 'off'); } catch (_) {}
            closeEars();
            if (host === 'app') document.dispatchEvent(new CustomEvent('mavae:ears', { detail: { type: 'error', message: err.message } }));
            else bubble('I can’t use the microphone here: ' + err.message, false);
          });
          earPing = setInterval(function () { if (socket.readyState === 1) socket.send('{"type":"ping"}'); }, 25000);
        };
        socket.onmessage = function (e) {
          if (typeof e.data !== 'string') return;
          var ev = {};
          try { ev = JSON.parse(e.data); } catch (_) { return; }
          if (host === 'app') {                       // the app page answers in its own conversation
            if (ev.type === 'wake') chime();
            document.dispatchEvent(new CustomEvent('mavae:ears', { detail: ev }));
            return;
          }
          if (ev.type === 'wake') { chime(); showListening(ev.speaker); }
          else if (ev.type === 'listening') { showListening(); }
          else if (ev.type === 'timeout') { clearListening(); }
          else if (ev.type === 'heard' && ev.text) { clearListening(); toggle(true); ask(ev.text, ev.speaker); }
        };
        socket.onclose = function () {
          if (host === 'app') document.dispatchEvent(new CustomEvent('mavae:ears', { detail: { type: 'unavailable', message: 'the connection closed' } }));
          closeEars();
          if (listenOn && !earsPaused) { setTimeout(openEars, earRetry); earRetry = Math.min(earRetry * 2, 30000); }
        };
      })
      .catch(function (err) {
        ears = null;
        if (host === 'app') document.dispatchEvent(new CustomEvent('mavae:ears', { detail: { type: 'unavailable', message: (err && err.message) || '' } }));
        if (listenOn) { setTimeout(openEars, earRetry); earRetry = Math.min(earRetry * 2, 30000); }
      });
  }

  earBtn.addEventListener('click', function () {
    listenOn = !listenOn;
    try { localStorage.setItem('mavae.listen', listenOn ? 'on' : 'off'); } catch (_) {}
    if (listenOn) {
      openEars();
      bubble('Okay! On this device, just say “Hey Mavae” whenever you need me.', false);
    } else {
      closeEars();
      bubble('Got it, I’ve stopped listening on this device.', false);
    }
    paintEar();
  });
  paintEar();
  if (listenOn) openEars();
  // For the Mavae app page: its own "Hey Mavae" switch, and a pause while its 🎙️ conversation has the microphone.
  window.Mavae = window.Mavae || {};
  window.Mavae.ears = {
    on: function () { return listenOn; },
    ready: function () { return earsReady(); },
    allowed: function () { return earsAllowed; },
    set: function (on) {
      if (!earsAllowed) return false;
      listenOn = !!on;
      try { localStorage.setItem('mavae.listen', listenOn ? 'on' : 'off'); } catch (_) {}
      if (listenOn) openEars(); else closeEars();
      paintEar();
      return listenOn;
    },
    pause: function (yes) {
      earsPaused = !!yes;
      if (earsPaused) closeEars(); else if (listenOn) { earRetry = 1000; openEars(); }
    },
  };

  // --------------------------------------------------------------- wiring
  paintVoice();
  voiceBtn.addEventListener('click', function () {
    voiceOn = !voiceOn;
    try { localStorage.setItem('mavae.voice', voiceOn ? 'on' : 'off'); } catch (_) {}
    if (!voiceOn) stopSpeaking();
    paintVoice();
  });
  fab.addEventListener('click', function () { toggle(); });
  document.getElementById('mavaeClose').addEventListener('click', function () { toggle(false); fab.focus(); });
  form.addEventListener('submit', function (e) { e.preventDefault(); var t = input.value; input.value = ''; fitInput(); ask(t); });
  // The message box grows with what is typed (long context is welcome);
  // Enter sends, Shift+Enter starts a new line.
  var counter = document.getElementById('mavaeCount');
  function fitInput() {
    if (input.tagName !== 'TEXTAREA') return;
    input.style.height = 'auto';
    input.style.height = Math.min(input.scrollHeight + 2, Math.round(window.innerHeight * 0.4)) + 'px';
    if (counter) {
      var n = input.value.length;
      counter.hidden = n < 2000;
      counter.textContent = n.toLocaleString() + ' / 12,000';
    }
  }
  input.addEventListener('input', fitInput);
  input.addEventListener('keydown', function (e) {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      if (form.requestSubmit) form.requestSubmit(); else form.dispatchEvent(new Event('submit', { cancelable: true }));
    }
  });
  var bigBtn = document.getElementById('mavaeBig');
  if (bigBtn) {
    try { if (localStorage.getItem('mavae.big') === 'on') { panel.classList.add('big'); bigBtn.setAttribute('aria-pressed', 'true'); } } catch (_) {}
    bigBtn.addEventListener('click', function () {
      var on = panel.classList.toggle('big');
      bigBtn.setAttribute('aria-pressed', on ? 'true' : 'false');
      try { localStorage.setItem('mavae.big', on ? 'on' : 'off'); } catch (_) {}
      input.focus();
    });
  }
  log.addEventListener('click', function (e) {
    var chip = e.target.closest('[data-ask]');
    if (!chip || chip.disabled) return;
    var row = chip.parentNode;
    if (row && row.querySelectorAll) {
      Array.prototype.forEach.call(row.querySelectorAll('[data-ask]'), function (b) { b.disabled = true; });
    }
    ask(chip.getAttribute('data-ask'));
  });
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && panel.classList.contains('open')) { toggle(false); fab.focus(); }
  });

  // ------------------------------------------------- past conversations
  // Shows a saved conversation in the panel (from "pick up where we left off", or the list).
  function showConversation(turns, keepLast) {
    log.innerHTML = '';
    history = [];
    turns.forEach(function (t) {
      var d = bubble(t.text, t.role === 'user');
      if (t.role !== 'user') { addLinks(d, t.actions); addSources(d, t.sources); }
      history.push({ role: t.role === 'user' ? 'user' : 'assistant', text: t.text });
    });
    if (keepLast) bubble(lastAsked, true);
  }
  function showConversationList() {
    toggle(true);
    log.innerHTML = '';
    var head = bubble('Your conversations with me (any device):', false);
    var row = addRow(head);
    var fresh = document.createElement('button');
    fresh.type = 'button'; fresh.className = 'mavae-chip'; fresh.textContent = '＋ New chat';
    fresh.addEventListener('click', newChat);
    row.appendChild(fresh);
    fetch('/api/mavae/conversations', { credentials: 'same-origin' }).then(function (r) { return r.json(); }).then(function (data) {
      var list = (data && data.conversations) || [];
      if (!list.length) { bubble('Nothing saved yet. Ask me anything and I’ll remember our chat.', false); return; }
      var box = addRow(bubble('', false));
      list.slice(0, 15).forEach(function (c) {
        var b = document.createElement('button');
        b.type = 'button'; b.className = 'mavae-chip'; b.style.textAlign = 'left';
        b.textContent = c.title + ' · ' + new Date(c.updated_at).toLocaleDateString([], { month: 'short', day: 'numeric' });
        b.addEventListener('click', function () {
          fetch('/api/mavae/conversations/' + c.id, { credentials: 'same-origin' }).then(function (r) { return r.json(); }).then(function (conv) {
            if (!conv.ok) return;
            rememberConversation(conv.id);
            showConversation(conv.turns || [], false);
            bubble('We’re back in “' + conv.title + '”. Go ahead!', false);
          });
        });
        box.appendChild(b);
      });
    }).catch(function () { bubble('I couldn’t open your conversations just now.', false); });
  }
  function newChat() {
    rememberConversation(null);
    history = [];
    log.innerHTML = '';
    bubble('Fresh start! What’s on your mind?', false);
    toggle(true);
  }
  var histBtn = document.getElementById('mavaeHistory');
  if (histBtn) histBtn.addEventListener('click', showConversationList);
  var newBtn = document.getElementById('mavaeNew');
  if (newBtn) newBtn.addEventListener('click', newChat);

  // ------------------------------------------------- offers from the page
  // A page can have Mavae ask a yes/no question out loud, e.g. the Mavae Screen in
  // the morning: window.Mavae.offer({ text, yes: { label, url, say }, no: { label, say } }).
  // The person can tap a button or just answer "yes" / "not now".
  var offered = null;
  function answerOffer(yes) {
    var o = offered;
    offered = null;
    if (!o) return;
    var choice = yes ? o.yes : o.no;
    var div = bubble('', false);
    present(div, (choice && choice.say) || (yes ? 'Okay!' : 'Okay, maybe later!'), function () {
      if (yes && o.yes && o.yes.url) setTimeout(function () { location.href = o.yes.url; }, 600);
      else setTimeout(function () { toggle(false); }, 1500);
    });
    if (o.row) Array.prototype.forEach.call(o.row.querySelectorAll('button'), function (b) { b.disabled = true; });
    if (typeof o.onAnswer === 'function') { try { o.onAnswer(yes); } catch (_) {} }
  }
  window.Mavae = window.Mavae || {};
  // For the Mavae app: carry out a plan (shopping, chores, memos, stars) as `as`.
  window.Mavae.run = function (plan, as) {
    if (as) actingAs = as;
    var run = runners[plan && plan.kind];
    return run ? run(plan).then(function (undo) { changed(plan.kind); return undo; }) : Promise.reject(new Error('I can’t do that one here yet.'));
  };
  window.Mavae.undo = function (steps) { return runUndo(steps || []); };
  // Workout cues (Fitness page): her voice, whether or not the chat panel's voice is on.
  window.Mavae.say = function (text) { if (forSpeech(text)) speakParts(sentences(text), function () {}, function () {}); };
  window.Mavae.hush = function () { stopSpeaking(); };
  window.Mavae.offer = function (opts) {
    if (!opts || !opts.text) return;
    toggle(true);
    stopSpeaking();
    offered = { yes: opts.yes || {}, no: opts.no || {}, onAnswer: opts.onAnswer, until: Date.now() + 3 * 60000, row: null };
    var div = bubble('', false);
    present(div, opts.text, function () {
      var row = document.createElement('div');
      row.className = 'mavae-actions';
      [[true, (opts.yes && opts.yes.label) || 'Yes'], [false, (opts.no && opts.no.label) || 'Not now']].forEach(function (c) {
        var b = document.createElement('button');
        b.type = 'button';
        b.className = 'mavae-chip';
        b.textContent = c[1];
        b.addEventListener('click', function () { if (offered) { bubble(c[1], true); answerOffer(c[0]); } });
        row.appendChild(b);
      });
      div.appendChild(row);
      if (offered) offered.row = row;
      log.scrollTop = log.scrollHeight;
    });
  };
})();
