/* "+ Add new..." in the Product type and Brand lists: show the small "new name" box only when that choice is picked. */
(function () {
  // The grid cell (label + box + help) that holds a field. Never returns the page, a form or a whole row.
  function cellOf(el) {
    var row = el.closest('.form-row');
    if (!row) return null;
    var cell = el;
    while (cell.parentElement && cell.parentElement !== row) cell = cell.parentElement;
    return cell.parentElement === row ? cell : null;
  }
  function setup(name) {
    var select = document.getElementById('id_' + name);
    var input = document.getElementById('id_' + name + '_new');
    if (!select || !input) return;
    var cell = cellOf(input);
    if (!cell) return;                          // unknown page layout: leave everything visible
    function sync(focus) {
      var show = select.value === '__new__';
      cell.style.display = show ? '' : 'none';
      if (show && focus) input.focus();
    }
    select.addEventListener('change', function () { sync(true); });
    sync(false);
  }
  function init() {
    try { setup('product_type'); setup('brand'); } catch (e) { /* never break the page */ }
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
})();
