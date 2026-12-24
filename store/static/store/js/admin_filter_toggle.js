/* "Hide / Show filters" button on every list page: gives the table the full width. The choice is remembered. */
(function () {
  'use strict';
  function ready(fn) { if (document.readyState !== 'loading') fn(); else document.addEventListener('DOMContentLoaded', fn); }
  ready(function () {
    var list = document.getElementById('changelist');
    var filter = document.getElementById('changelist-filter');
    if (!list || !filter) return;
    var KEY = 'mc-hide-filters', hidden = null;
    try { hidden = localStorage.getItem(KEY); } catch (e) { hidden = null; }
    if (hidden === null) hidden = '0';
    var btn = document.createElement('button');
    btn.type = 'button'; btn.className = 'mc-filter-toggle';
    function paint() {
      var off = filter.classList.contains('mc-filter-off');
      btn.textContent = off ? 'Show filters' : 'Hide filters';
      btn.setAttribute('aria-pressed', off ? 'true' : 'false');
    }
    // The filter bar leaves the table's layout: it sits in front of the list, and the list becomes a plain full-width list.
    var host = list.parentNode;
    host.insertBefore(filter, list);
    filter.appendChild(btn);                       // the button sits in the same row as the filters
    list.classList.remove('filtered');
    if (hidden === '1') filter.classList.add('mc-filter-off');
    btn.addEventListener('click', function () {
      filter.classList.toggle('mc-filter-off');
      try { localStorage.setItem(KEY, filter.classList.contains('mc-filter-off') ? '1' : '0'); } catch (e) { /* private window: ignore */ }
      paint();
    });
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
