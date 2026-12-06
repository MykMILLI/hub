/* Fitness → 📄 Report: opens the trainer report (print to PDF, share a private link, weekly email). */
(() => {
  const F = window.FitnessPage; if (!F) return;
  document.addEventListener('fitness:action', (e) => {
    if (e.detail.what !== 'report') return;
    const m = F.member(), viewer = F.data()?.viewer;
    const q = new URLSearchParams();
    if (m && m !== viewer) q.set('member', m);
    if (e.detail.el?.dataset.share) q.set('share', '1');
    location.href = `/fitness/report${q.toString() ? `?${q}` : ''}`;
  });
})();
