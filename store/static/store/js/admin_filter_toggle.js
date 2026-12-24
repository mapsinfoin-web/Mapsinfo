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
    if (hidden === null) hidden = window.innerWidth < 1500 ? '1' : '0';   // small screens start with the table wide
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
  });
})();
