/* Shows a small picture right away when a photo is chosen in the "Product galleries" rows. */
(function () {
  function isGalleryInput(el) {
    return el && el.tagName === 'INPUT' && el.type === 'file' &&
      /-image$/.test(el.name || '') && el.closest('.inline-group');
  }
  function holder(input) {
    var h = input.parentNode.querySelector('.mc-gprev');
    if (!h) {
      h = document.createElement('div');
      h.className = 'mc-gprev';
      input.parentNode.appendChild(h);
    }
    return h;
  }
  function clear(input) {
    var h = input.parentNode.querySelector('.mc-gprev');
    if (h) {
      var old = h.querySelector('img');
      if (old && old.dataset.blob) { try { URL.revokeObjectURL(old.dataset.blob); } catch (e) {} }
      h.remove();
    }
  }
  document.addEventListener('change', function (e) {
    var input = e.target;
    if (!isGalleryInput(input)) return;
    clear(input);
    var f = input.files && input.files[0];
    if (!f || !/^image\//.test(f.type)) return;
    var url = URL.createObjectURL(f);
    var img = document.createElement('img');
    img.src = url;
    img.dataset.blob = url;
    img.alt = 'Preview of ' + f.name;
    img.className = 'mc-gprev-img';
    var cap = document.createElement('span');
    cap.className = 'mc-gprev-cap';
    cap.textContent = (f.size / (1024 * 1024)).toFixed(1) + ' MB';
    var h = holder(input);
    h.appendChild(img);
    h.appendChild(cap);
  });
})();
