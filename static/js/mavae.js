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
  var pending = null;
  var lastUndo = null; // undo steps for the last thing she did, if a correction says it was wrong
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

  function stopSpeaking() {
    if (audio) { try { audio.pause(); } catch (_) {} audio = null; }
    if (window.speechSynthesis) { try { window.speechSynthesis.cancel(); } catch (_) {} }
    fab.classList.remove('speaking');
  }

  function browserVoice(text) {
    if (!window.speechSynthesis || !window.SpeechSynthesisUtterance) return;
    var u = new SpeechSynthesisUtterance(text);
    var voices = window.speechSynthesis.getVoices() || [];
    var preferred = ['Microsoft Aria', 'Microsoft Jenny', 'Google US English', 'Samantha', 'Microsoft Zira'];
    var pick = null;
    preferred.some(function (name) { pick = voices.filter(function (v) { return v.name.indexOf(name) === 0; })[0]; return !!pick; });
    if (pick) u.voice = pick;
    u.rate = 1.0;
    u.pitch = 1.05;
    u.onend = function () { fab.classList.remove('speaking'); };
    fab.classList.add('speaking');
    window.speechSynthesis.speak(u);
  }

  function speak(text) {
    if (!voiceOn) return;
    var say = forSpeech(text);
    if (!say) return;
    stopSpeaking();
    fetch('/api/mavae/speech', {
      method: 'POST', credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text: say })
    }).then(function (r) {
      if (r.status !== 200) throw new Error('no voice');
      return r.blob();
    }).then(function (blob) {
      if (!voiceOn) return;
      var url = URL.createObjectURL(blob);
      audio = new Audio(url);
      fab.classList.add('speaking');
      audio.onended = function () { fab.classList.remove('speaking'); URL.revokeObjectURL(url); };
      return audio.play();
    }).catch(function () { browserVoice(say); });
  }

  // ------------------------------------------------------------ doing things
  function call(method, url, body) {
    return fetch(url, {
      method: method, credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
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
    'shopping.add': function (plan) {
      var undo = [];
      return (plan.items || []).reduce(function (chain, item) {
        return chain.then(function () {
          return call('POST', '/api/shopping/items', { item: item, list_id: plan.list_id, creator: me }).then(function (data) {
            if (data.item && data.item.id) undo.push(['DELETE', '/api/shopping/items/' + data.item.id + '?user=' + encodeURIComponent(me)]);
          });
        });
      }, Promise.resolve()).then(function () { return undo; }, function (err) { err.undo = undo; throw err; });
    },
    'chore.add': function (plan) {
      return call('POST', '/api/chores', {
        description: plan.description, creator: me, task_type: plan.task_type || 'chore',
        assignees: plan.assignees || [], tags: plan.up_for_grabs ? ['up-for-grabs'] : []
      }).then(function (data) {
        return data.item && data.item.id ? [['DELETE', '/api/chores/' + data.item.id + '?user=' + encodeURIComponent(me)]] : [];
      });
    },
    'memo.add': function (plan) {
      return call('POST', '/api/home-screen/memos', { text: plan.text, visibility: plan.visibility, for: plan['for'] || [] }).then(function (data) {
        return data.memo && data.memo.id ? [['POST', '/api/home-screen/memos/' + data.memo.id + '/done', {}]] : [];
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
      div.textContent = doneText;
      speak(doneText);
      changed(plan.kind);
      history.push({ role: 'assistant', text: doneText });
      if (undo.length) {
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
            var note = 'Okay, I took that back. No harm done!';
            bubble(note, false);
            speak(note);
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
      div.textContent = sorry;
      speak(sorry);
      if (err.undo && err.undo.length) runUndo(err.undo).catch(function () {});
    });
  }

  // ------------------------------------------------------------ the chat
  function ask(text) {
    text = (text || '').trim();
    if (!text || busy) return;
    busy = true;
    stopSpeaking();
    bubble(text, true);
    var waiting = typing();
    var sentPending = pending;
    pending = null;
    lastAsked = text;
    fetch('/api/mavae/chat', {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message: text, history: history.slice(-8), page: location.pathname, pending: sentPending })
    }).then(function (r) { return r.json().catch(function () { return {}; }); })
      .then(function (data) {
        waiting.remove();
        var answer = data.text || data.error || 'Sorry, I lost my train of thought. Could you say that again?';
        history.push({ role: 'user', text: text });
        pending = data.pending || null;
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
        var reply = bubble(answer, false);
        addChoices(reply, data.choices);
        addLinks(reply, data.actions);
        history.push({ role: 'assistant', text: answer });
        speak(answer);
        var go = (data.actions || []).filter(function (a) { return a.open; })[0];
        if (go) setTimeout(function () { location.href = go.url; }, 1200);
      })
      .catch(function () {
        waiting.remove();
        bubble('I can’t reach Home Hub right now. Give me a moment and try again?', false);
      })
      .then(function () { busy = false; });
  }

  // ------------------------------------------------------------ listening
  var Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (Recognition && micBtn) {
    micBtn.hidden = false;
    var rec = null;
    micBtn.addEventListener('click', function () {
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
  form.addEventListener('submit', function (e) { e.preventDefault(); var t = input.value; input.value = ''; ask(t); });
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
})();
