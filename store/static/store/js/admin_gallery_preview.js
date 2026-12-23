/* Thumbnails for every photo / video upload box in the admin:
   - a small picture of the file you just chose (before saving)
   - a small picture of the file that is already saved ("Currently: ...") */
(function () {
  var VIDEO_URL = /\.(mp4|webm|mov|m4v|ogv)(\?|#|$)/i;

  function wantsVideo(input) {
    return /video/i.test(input.name || '') || /video/i.test(input.accept || '');
  }
  function visible(el) {
    if (!el || el.disabled) return false;
    var cs = window.getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity) === 0) return false;
    return el.offsetWidth > 0 && el.offsetHeight > 0;
  }
  function makeHolder(extraClass) {
    var h = document.createElement('div');
    h.className = 'mc-gprev ' + (extraClass || '');
    return h;
  }
  function addMedia(holder, url, isVideo, label) {
    var m;
    if (isVideo) {
      m = document.createElement('video');
      m.src = url + (url.indexOf('#') < 0 ? '#t=0.5' : '');
      m.muted = true; m.preload = 'metadata'; m.controls = true; m.setAttribute('playsinline', '');
      m.className = 'mc-gprev-img mc-gprev-video';
    } else {
      m = document.createElement('img');
      m.src = url; m.alt = label || 'Preview'; m.className = 'mc-gprev-img';
      m.addEventListener('error', function () { if (holder.parentNode) holder.remove(); });
    }
    holder.appendChild(m);
    return m;
  }
  function addCaption(holder, text) {
    var cap = document.createElement('span');
    cap.className = 'mc-gprev-cap';
    cap.textContent = text;
    holder.appendChild(cap);
  }
  function clearNew(input) {
    var h = input.nextElementSibling;
    while (h && !(h.classList && h.classList.contains('mc-gprev-new'))) {
      if (h.tagName === 'INPUT') { h = null; break; }
      h = h.nextElementSibling;
    }
    if (h) {
      var m = h.querySelector('[data-blob]');
      if (m) { try { URL.revokeObjectURL(m.getAttribute('data-blob')); } catch (e) {} }
      h.remove();
    }
  }

  document.addEventListener('change', function (e) {
    var input = e.target;
    if (!input || input.tagName !== 'INPUT' || input.type !== 'file') return;
    if (!visible(input)) return;              // the product page has its own drag-and-drop boxes
    clearNew(input);
    var f = input.files && input.files[0];
    if (!f) return;
    var isVideo = /^video\//.test(f.type) || (!f.type && VIDEO_URL.test(f.name));
    var isImage = /^image\//.test(f.type);
    if (!isVideo && !isImage) return;
    var url = URL.createObjectURL(f);
    var h = makeHolder('mc-gprev-new');
    var m = addMedia(h, url, isVideo, 'Preview of ' + f.name);
    m.setAttribute('data-blob', url);
    addCaption(h, 'New: ' + f.name + ' (' + (f.size / (1024 * 1024)).toFixed(1) + ' MB)');
    input.insertAdjacentElement('afterend', h);
  });

  function showSaved() {
    var boxes = document.querySelectorAll('.file-upload');
    Array.prototype.forEach.call(boxes, function (box) {
      if (box.querySelector('.mc-gprev')) return;
      var a = box.querySelector('a[href]');
      if (!a) return;
      var input = box.querySelector('input[type=file]');
      var url = a.getAttribute('href');
      var isVideo = VIDEO_URL.test(url) || (input && wantsVideo(input));
      var h = makeHolder('mc-gprev-saved');
      addMedia(h, url, isVideo, 'Saved file');
      addCaption(h, 'Saved');
      box.insertBefore(h, box.firstChild);
    });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', showSaved);
  else showSaved();
  // rows added with "Add another ..." have no saved files, so nothing more is needed for them
})();
