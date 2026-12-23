/* "+ Add new..." in the Product type and Brand lists: show the small "new name" box only when that choice is picked. */
(function () {
  function rowOf(box) {                       // the whole grid cell (label + box + help) holding the "new" field
    var wrap = box;
    while (wrap.parentElement && !wrap.parentElement.classList.contains('form-row')) wrap = wrap.parentElement;
    return wrap;
  }
  function setup(name) {
    var select = document.getElementById('id_' + name);
    var holder = document.querySelector('.field-' + name + '_new');
    if (!select || !holder) return;
    var cell = rowOf(holder);
    var input = document.getElementById('id_' + name + '_new');
    function sync(focus) {
      var show = select.value === '__new__' || (input && input.value && select.value === '__new__');
      cell.style.display = show ? '' : 'none';
      if (show && focus && input) input.focus();
    }
    select.addEventListener('change', function () { sync(true); });
    sync(false);
  }
  function init() { setup('product_type'); setup('brand'); }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
})();
