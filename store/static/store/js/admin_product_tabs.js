/*
 * Product page in /admin/: turns the very long form into tabs.
 * Nothing is removed or renamed - the same fields are just shown one group at a time,
 * and ONE Save button saves everything (also the fields on tabs you are not looking at).
 * If something goes wrong here the page simply stays as the normal long form.
 */
(function () {
  'use strict';

  function init() {
    var form = document.getElementById('product_form');
    if (!form || form.getAttribute('data-mc-tabs') === '1') return;

    var fieldsets = [].slice.call(form.querySelectorAll('fieldset.module'));
    function byTitle(re) {
      return fieldsets.filter(function (fs) {
        var h = fs.querySelector('.fieldset-heading, h2, h3');
        return h && re.test(h.textContent || '');
      });
    }
    var galleries = [].slice.call(form.querySelectorAll('.inline-group'));
    var variants = document.getElementById('productVariantsSection');

    var defs = [
      { id: 'basics',  label: 'Basics',             els: byTitle(/^\s*Basic Details/i) },
      { id: 'price',   label: 'Price & stock',      els: byTitle(/^\s*Price/i) },
      { id: 'media',   label: 'Photos & video',     els: byTitle(/^\s*Photos/i).concat(galleries) },
      { id: 'colours', label: 'Colours',            els: variants ? [variants] : [] },
      { id: 'offers',  label: 'Offers & filters',   els: byTitle(/Product Offer|Occasion/i) },
      { id: 'specs',   label: 'Specs & cross-sell', els: byTitle(/Jewellery Spec/i) }
    ].filter(function (d) { return d.els.length; });

    // Only continue when every fieldset is claimed by a tab: nothing may end up permanently hidden.
    var claimed = [];
    defs.forEach(function (d) { claimed = claimed.concat(d.els); });
    // (a fieldset that sits INSIDE a claimed block, e.g. the gallery table, is already covered by that block)
    var unclaimed = fieldsets.filter(function (fs) {
      return !claimed.some(function (el) { return el === fs || el.contains(fs); });
    });
    if (defs.length < 2) return;
    if (unclaimed.length) {
      defs.push({ id: 'more', label: 'More', els: unclaimed });
    }

    var bar = document.createElement('div');
    bar.className = 'mc-ptabs';
    bar.setAttribute('role', 'tablist');
    var buttons = {};
    defs.forEach(function (d) {
      var b = document.createElement('button');
      b.type = 'button';
      b.setAttribute('role', 'tab');
      b.textContent = d.label;
      b.addEventListener('click', function () { show(d.id); });
      bar.appendChild(b);
      buttons[d.id] = b;
    });

    var first = defs[0].els[0];
    first.parentNode.insertBefore(bar, first);
    form.setAttribute('data-mc-tabs', '1');

    function tabOf(node) {
      for (var i = 0; i < defs.length; i++) {
        for (var j = 0; j < defs[i].els.length; j++) {
          if (defs[i].els[j].contains(node)) return defs[i].id;
        }
      }
      return null;
    }

    function show(id) {
      defs.forEach(function (d) {
        var on = d.id === id;
        buttons[d.id].classList.toggle('on', on);
        buttons[d.id].setAttribute('aria-selected', on ? 'true' : 'false');
        d.els.forEach(function (el) { el.classList.toggle('mc-phide', !on); });
      });
      try { sessionStorage.setItem('mcProductTab:' + location.pathname, id); } catch (e) {}
    }

    // Mark tabs that contain a validation error, and open the first one.
    var firstErr = null;
    var pageHasErrors = !!form.querySelector('.errornote') || !!document.querySelector('.errornote');
    defs.forEach(function (d) {
      var has = pageHasErrors && d.els.some(function (el) { return el.querySelector('.errorlist'); });
      if (has) {
        buttons[d.id].classList.add('err');
        if (!firstErr) firstErr = d.id;
      }
    });

    // A browser refuses to submit when a required field is hidden: jump to that tab instead.
    var triedToSave = false;
    form.addEventListener('click', function (e) {
      var t = e.target;
      if (t && t.closest && t.closest('input[type=submit], button[type=submit]')) triedToSave = true;
    }, true);
    form.addEventListener('invalid', function (e) {
      if (!triedToSave) return;                  // ignore browser checks that run while the page is loading
      var id = tabOf(e.target);
      if (id) show(id);
    }, true);
    var userChose = false;
    bar.addEventListener('click', function () { userChose = true; });

    // Always open on "Basics". Only when you come back to the SAME existing product (e.g. after
    // "Save and continue editing") do we return to the tab you were on. A new product always starts on Basics.
    var start = firstErr;
    var isNewProduct = /\/add\/?$/.test(location.pathname);
    var cameFromSamePage = false;
    try { cameFromSamePage = !!document.referrer && new URL(document.referrer).pathname === location.pathname; } catch (e) {}
    if (!start && !isNewProduct && cameFromSamePage) {
      try { start = sessionStorage.getItem('mcProductTab:' + location.pathname); } catch (e) {}
    }
    var intended = start && buttons[start] ? start : defs[0].id;
    show(intended);
    window.addEventListener('load', function () {
      setTimeout(function () { if (!userChose && !triedToSave) show(intended); }, 50);
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
