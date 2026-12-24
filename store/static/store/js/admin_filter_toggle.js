/* "Hide / Show filters" button on every list page: gives the table the full width. The choice is remembered. */
(function () {
  'use strict';
  function ready(fn) { if (document.readyState !== 'loading') fn(); else document.addEventListener('DOMContentLoaded', fn); }
  ready(function () {
    var list = document.getElementById('changelist');
    var filter = document.getElementById('changelist-filter');
    var holder = document.getElementById('toolbar') || (list && list.querySelector('.changelist-form-container'));
    if (!list || !filter || !holder) return;
    var KEY = 'mc-hide-filters', hidden = null;
    try { hidden = localStorage.getItem(KEY); } catch (e) { hidden = null; }
    if (hidden === null) hidden = '0';
    var btn = document.createElement('button');
    btn.type = 'button'; btn.className = 'mc-filter-toggle';
    function paint() {
      var off = list.classList.contains('mc-nofilter');
      btn.textContent = off ? 'Show filters' : 'Hide filters';
      btn.setAttribute('aria-pressed', off ? 'true' : 'false');
    }
    if (hidden === '1') list.classList.add('mc-nofilter');
    btn.addEventListener('click', function () {
      list.classList.toggle('mc-nofilter');
      try { localStorage.setItem(KEY, list.classList.contains('mc-nofilter') ? '1' : '0'); } catch (e) { /* private window: ignore */ }
      paint();
    });
    holder.parentNode.insertBefore(btn, holder);
    paint();

    // filter drop-downs: all closed at first, one open at a time, closes on outside click / Esc, and shows what is chosen
    var groups = filter.querySelectorAll('details');
    groups.forEach(function (d) {
      d.removeAttribute('open');
      var sum = d.querySelector('summary'); if (!sum) return;
      var pick = d.querySelector('li.selected a');
      var allLink = d.querySelector('li:first-child a');
      if (pick && pick !== allLink) {
        sum.classList.add('mc-active');
        var label = (sum.getAttribute('data-base') || sum.textContent).replace(/^[\s\u2193]+/, '').trim();
        sum.setAttribute('data-base', label);
        sum.textContent = label + ': ' + pick.textContent.trim();
      }
      d.addEventListener('toggle', function () {
        if (!d.open) return;
        groups.forEach(function (o) { if (o !== d) o.removeAttribute('open'); });
      });
    });
    document.addEventListener('click', function (e) { if (!filter.contains(e.target)) groups.forEach(function (o) { o.removeAttribute('open'); }); });
    document.addEventListener('keydown', function (e) { if (e.key === 'Escape') groups.forEach(function (o) { o.removeAttribute('open'); }); });
  });
})();
