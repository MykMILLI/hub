// Completes "Go to Home Hub" from MILLITOP TV: redeems the one-time sign-in
// token from the address (#token_hash=...) and opens Home Hub signed in.
(function () {
  var params = new URLSearchParams((location.hash || '').replace(/^#/, ''));
  var token = params.get('token_hash');
  var next = params.get('next') || '/';
  // Keep the one-time token out of history.
  if (location.hash) history.replaceState(null, '', location.pathname);

  function fail(message) {
    document.getElementById('spinner').style.display = 'none';
    document.getElementById('title').textContent = 'Please sign in to Home Hub';
    var detail = document.getElementById('detail');
    detail.textContent = (message || 'That link has expired.') + ' ';
    var link = document.createElement('a');
    link.href = '/login';
    link.textContent = 'Go to sign in';
    detail.appendChild(link);
  }

  if (!token) { location.replace('/'); return; }
  fetch('/api/supabase/auth/handoff', {
    method: 'POST',
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ token_hash: token, next: next })
  }).then(function (response) {
    return response.json().catch(function () { return {}; }).then(function (data) {
      if (response.ok && data.ok) { location.replace(data.next || '/'); return; }
      fail(data.error);
    });
  }).catch(function () { fail('Home Hub could not be reached.'); });
})();
