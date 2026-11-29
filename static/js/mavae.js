// Mavae chat panel for Home Hub (see templates/_mavae.html).
(function () {
  var fab = document.getElementById('mavaeFab');
  var panel = document.getElementById('mavaePanel');
  var log = document.getElementById('mavaeLog');
  var form = document.getElementById('mavaeForm');
  var input = document.getElementById('mavaeInput');
  if (!fab || !panel) return;
  var history = [];
  var busy = false;

  function toggle(open) {
    var show = open === undefined ? !panel.classList.contains('open') : open;
    panel.classList.toggle('open', show);
    fab.setAttribute('aria-expanded', show ? 'true' : 'false');
    if (show) setTimeout(function () { input.focus(); }, 30);
  }

  function bubble(text, mine, actions) {
    var div = document.createElement('div');
    div.className = 'mavae-msg ' + (mine ? 'mavae-me' : 'mavae-her');
    div.textContent = text;
    if (actions && actions.length) {
      var row = document.createElement('div');
      row.className = 'mavae-actions';
      actions.forEach(function (action) {
        var a = document.createElement('a');
        a.href = action.url;
        a.textContent = action.label;
        row.appendChild(a);
      });
      div.appendChild(row);
    }
    log.appendChild(div);
    log.scrollTop = log.scrollHeight;
    return div;
  }

  function ask(text) {
    text = (text || '').trim();
    if (!text || busy) return;
    busy = true;
    bubble(text, true);
    var waiting = bubble('…', false);
    fetch('/api/mavae/chat', {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message: text, history: history.slice(-6), page: location.pathname })
    }).then(function (r) { return r.json().catch(function () { return {}; }); })
      .then(function (data) {
        waiting.remove();
        var answer = data.text || data.error || 'Sorry, something went wrong.';
        bubble(answer, false, data.actions);
        history.push({ role: 'user', text: text }, { role: 'assistant', text: answer });
        var go = (data.actions || []).filter(function (a) { return a.open; })[0];
        if (go) setTimeout(function () { location.href = go.url; }, 700);
      })
      .catch(function () { waiting.textContent = "I can't reach Home Hub right now."; })
      .then(function () { busy = false; });
  }

  fab.addEventListener('click', function () { toggle(); });
  document.getElementById('mavaeClose').addEventListener('click', function () { toggle(false); fab.focus(); });
  form.addEventListener('submit', function (e) { e.preventDefault(); var t = input.value; input.value = ''; ask(t); });
  log.addEventListener('click', function (e) {
    var chip = e.target.closest('[data-ask]');
    if (chip) ask(chip.getAttribute('data-ask'));
  });
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && panel.classList.contains('open')) { toggle(false); fab.focus(); }
  });
})();
