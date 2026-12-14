/* The Argot: issue reader.
   Turns the plain list of page images on an issue page into a page-turning viewer:
   spreads on wide screens, single pages on phones, keyboard / swipe / buttons,
   a contents panel, a zoom view, and #p12-style links to any page. */
(function () {
  'use strict';
  var root = document.getElementById('reader');
  var dataEl = document.getElementById('issue-data');
  if (!root || !dataEl) return;

  var D = JSON.parse(dataEl.textContent);
  var N = D.pages.length;
  if (!N) return;
  var reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  var ratio = D.pages[0].w / D.pages[0].h;

  var icon = {
    prev: '<path d="M15 5l-7 7 7 7"/>',
    next: '<path d="M9 5l7 7-7 7"/>',
    grid: '<rect x="4" y="4" width="6" height="7"/><rect x="14" y="4" width="6" height="7"/><rect x="4" y="14" width="6" height="7"/><rect x="14" y="14" width="6" height="7"/>',
    zoom: '<circle cx="10.5" cy="10.5" r="6.5"/><path d="M15.5 15.5L20 20M10.5 7.5v6M7.5 10.5h6"/>',
    full: '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/>',
    close: '<path d="M6 6l12 12M18 6L6 18"/>',
    text: '<path d="M5 6h14M5 10h14M5 14h14M5 18h9"/>'
  };
  function svg(name) {
    return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + icon[name] + '</svg>';
  }
  function el(tag, attrs, html) {
    var e = document.createElement(tag);
    for (var k in attrs || {}) e.setAttribute(k, attrs[k]);
    if (html != null) e.innerHTML = html;
    return e;
  }
  function src(p, size) { return D.base + p.f + '-' + size + '.webp'; }
  function labelOf(n) {   // the page's printed name: its folio ("p. 4") or a label ("Cover")
    var l = (D.pages[n - 1] && D.pages[n - 1].label) || String(n);
    return /^\d+$/.test(l) ? 'p. ' + l : l;
  }

  // ---------- the physical book: slots in print order, paired into spreads ----------
  // 0 = an unprinted page in the physical copy (e.g. inside front cover), null = no page.
  var slots = [];
  for (var sn = 1; sn <= N; sn++) {
    slots.push(sn);
    if ((D.blankAfter || []).indexOf(sn) !== -1) slots.push(0);
  }
  var spreads = [], si = 0;
  if (D.firstAlone) { spreads.push([null, slots[0]]); si = 1; }
  for (; si < slots.length; si += 2) spreads.push([slots[si], si + 1 < slots.length ? slots[si + 1] : null]);
  var spreadOf = {};
  spreads.forEach(function (sp, k) { sp.forEach(function (n) { if (n) spreadOf[n] = k; }); });
  function pagesIn(k) { return spreads[k].filter(function (n) { return n; }); }
  function articleFor(n) {
    for (var i = 0; i < D.articles.length; i++) {
      var a = D.articles[i];
      if (n >= a.start && n <= a.end) return a;
    }
    return null;
  }

  // ---------- build the viewer ----------
  var stage = el('div', { 'class': 'reader-stage', tabindex: '0', 'aria-roledescription': 'page viewer',
    'aria-label': D.title + '. Use the left and right arrow keys to turn pages.' });
  var view = el('div', { 'class': 'reader-view' });
  var prevBtn = el('button', { 'class': 'reader-arrow reader-prev', type: 'button', 'aria-label': 'Previous page' }, svg('prev'));
  var nextBtn = el('button', { 'class': 'reader-arrow reader-next', type: 'button', 'aria-label': 'Next page' }, svg('next'));
  stage.append(view, prevBtn, nextBtn);

  var bar = el('div', { 'class': 'reader-bar' });
  var contentsBtn = el('button', { type: 'button', 'aria-haspopup': 'dialog' }, svg('grid') + '<span class="label">Contents</span>');
  var status = el('p', { 'class': 'reader-status', 'aria-live': 'polite' });
  var zoomBtn = el('button', { type: 'button', 'aria-haspopup': 'dialog' }, svg('zoom') + '<span class="label">Zoom</span>');
  var fullBtn = el('button', { type: 'button' }, svg('full') + '<span class="label">Full screen</span>');
  var textLink = el('a', { href: '#contents-title' }, svg('text') + '<span class="label">Text version</span>');
  var scrub = el('input', { 'class': 'reader-scrub', type: 'range', min: '1', max: String(N), value: '1', 'aria-label': 'Go to page' });
  bar.append(contentsBtn, status, zoomBtn);
  var canFull = root.requestFullscreen && document.fullscreenEnabled;
  if (canFull) bar.append(fullBtn);
  if (document.getElementById('contents-title')) bar.append(textLink);
  bar.append(scrub);

  // contents dialog
  var contents = el('dialog', { 'class': 'reader-dialog', 'aria-label': 'Contents' });
  var cbar = el('div', { 'class': 'dialog-bar' }, '<h2>Contents</h2>');
  var cclose = el('button', { type: 'button' }, svg('close') + 'Close');
  cbar.append(cclose);
  var cbody = el('div', { 'class': 'contents-body' });
  if (D.articles.length) {
    var list = el('ol', { 'class': 'contents-articles' });
    D.articles.forEach(function (a) {
      var li = el('li');
      var b = el('button', { type: 'button', 'data-page': a.start });
      b.append(el('span', {}, ''), el('span', {}, ''));
      b.firstChild.textContent = a.title + (a.subject && a.title.indexOf(a.subject) === -1 ? ' · ' + a.subject : '');
      b.lastChild.textContent = labelOf(a.start);
      li.append(b); list.append(li);
    });
    cbody.append(list);
  }
  var thumbs = el('ol', { 'class': 'thumbs' });
  D.pages.forEach(function (p) {
    var li = el('li');
    var b = el('button', { type: 'button', 'data-page': p.n, 'aria-label': p.alt });
    var img = el('img', { src: src(p, 'thumb'), width: 240, height: Math.round(240 * p.h / p.w), alt: '', loading: 'lazy', decoding: 'async' });
    b.append(img, document.createTextNode(p.label || String(p.n)));
    li.append(b); thumbs.append(li);
  });
  cbody.append(thumbs);
  contents.append(cbar, cbody);

  // zoom dialog
  var zoom = el('dialog', { 'class': 'reader-dialog', 'aria-label': 'Zoomed page' });
  var zbar = el('div', { 'class': 'dialog-bar' }, '<h2></h2>');
  var zclose = el('button', { type: 'button' }, svg('close') + 'Close');
  zbar.append(zclose);
  var zbody = el('div', { 'class': 'zoom-body' });
  zoom.append(zbar, zbody);

  var fallback = root.querySelector('.page-list');
  if (fallback) fallback.remove();
  root.append(stage, bar, contents, zoom);
  root.style.setProperty('--ratio', ratio.toFixed(4));
  root.setAttribute('data-ready', 'true');

  // ---------- state ----------
  var mode = 'single';
  var current = 1;   // first page of the current view

  // Fit the stage plus its control bar into one screen: subtract whatever sits above
  // the reader (capped, so a tall header can't squeeze the pages) and the bar itself.
  function setChrome() {
    if (document.fullscreenElement) return;
    var above = Math.min(root.getBoundingClientRect().top + window.scrollY, window.innerHeight * 0.22);
    root.style.setProperty('--chrome', Math.round(above + bar.offsetHeight + 12) + 'px');
  }
  function chooseMode() {
    setChrome();
    var chrome = parseFloat(getComputedStyle(root).getPropertyValue('--chrome')) || 150;
    var availH = Math.max(200, window.innerHeight - chrome);
    var availW = root.clientWidth;
    // spreads only when two pages fit side by side at a comfortable size
    return availW / availH > ratio * 1.55 && availW >= 700 ? 'spread' : 'single';
  }
  function viewOf(n) {
    n = Math.min(Math.max(1, n), N);
    if (mode === 'single') return [n];
    return pagesIn(spreadOf[n]);
  }
  function pagesLabel(v) {
    var ls = v.map(function (n) { return D.pages[n - 1].label || String(n); });
    if (ls.every(function (l) { return /^\d+$/.test(l); }))
      return ls.length > 1 ? 'Pages ' + ls[0] + '–' + ls[ls.length - 1] : 'Page ' + ls[0];
    return v.map(labelOf).join(' · ');
  }

  var trackTimer;
  function render(dir, from) {
    var v = viewOf(current);
    current = v[0];
    if (mode === 'spread') renderBook(spreadOf[current], dir, from);
    else renderSingle(v, dir);
    afterRender(v);
  }

  // ---------- spread mode: a book with page flips ----------
  var book = null, flipTimer = null, flipToken = 0;
  function pageImg(n, sizes) {
    var p = D.pages[n - 1];
    return el('img', {
      src: src(p, 'md'),
      srcset: src(p, 'md') + ' ' + D.widths.md + 'w, ' + src(p, 'lg') + ' ' + D.widths.lg + 'w',
      sizes: sizes, width: p.w, height: p.h, alt: p.alt, draggable: 'false'
    });
  }
  function face(n, sizes, cls) {   // contents of one side of a page: image, blank paper, or nothing
    var f = el('div', { 'class': cls });
    if (n) f.append(pageImg(n, sizes));
    else if (n === 0) f.classList.add('paper');
    else f.classList.add('none');
    return f;
  }
  function bookSize() {
    var h = stage.clientHeight - 32, w = stage.clientWidth - 2 * 56;   // leave room for the arrows
    var ph = Math.max(100, Math.min(h, w / 2 / ratio));
    return { pw: Math.round(ph * ratio), ph: Math.round(ph) };
  }
  function shift(k, pw) {            // centre a closed book (cover alone, or back cover alone)
    var sp = spreads[k];
    return sp[0] === null ? -pw / 2 : sp[1] === null ? pw / 2 : 0;
  }
  function edges(k) {                // page-edge stacks that grow and shrink as you read
    var before = 0, after = 0;
    for (var i = 0; i < k; i++) before++;
    for (var j = k + 1; j < spreads.length; j++) after++;
    var max = Math.max(1, spreads.length - 1);
    function stack(px, side) {
      var out = [];
      for (var i = 1; i <= px; i++) out.push((side * i) + 'px ' + (i * 0.5) + 'px 0 ' + (i % 2 ? '#e9e7e1' : '#d9d6ce'));
      out.push('0 1px 2px rgb(0 0 0 / .12)', '0 12px 32px rgb(0 0 0 / .16)');
      return out.join(', ');
    }
    return { left: stack(Math.round(5 * before / max), -1), right: stack(Math.round(5 * after / max), 1) };
  }
  function renderBook(k, dir, fromK) {
    var sz = bookSize(), sizes = sz.pw + 'px';
    var token = ++flipToken;
    clearTimeout(flipTimer);
    var sp = spreads[k];
    function settle() {
      if (token !== flipToken) return;
      var b = el('div', { 'class': 'book' });
      b.style.setProperty('--pw', sz.pw + 'px');
      b.style.setProperty('--ph', sz.ph + 'px');
      b.style.transform = 'translateX(' + shift(k, sz.pw) + 'px)';
      var L = face(sp[0], sizes, 'slot left'), R = face(sp[1], sizes, 'slot right');
      var e = edges(k);
      if (sp[0] !== null) L.style.boxShadow = e.left;
      if (sp[1] !== null) R.style.boxShadow = e.right;
      b.append(L, R);
      view.replaceChildren(b);
      book = b;
    }
    if (!dir || fromK == null || fromK === k || reduceMotion || !book) { settle(); return; }

    // flip: the turning leaf shows the old page on its front and the new page on its back
    var A = spreads[fromK], fwd = dir > 0;
    var staticL = fwd ? A[0] : sp[0], staticR = fwd ? sp[1] : A[1];
    var frontN = fwd ? A[1] : A[0], backN = fwd ? sp[0] : sp[1];
    var b = el('div', { 'class': 'book flipping' });
    b.style.setProperty('--pw', sz.pw + 'px');
    b.style.setProperty('--ph', sz.ph + 'px');
    b.style.transform = 'translateX(' + shift(fromK, sz.pw) + 'px)';
    var L = face(staticL, sizes, 'slot left'), R = face(staticR, sizes, 'slot right');
    var leaf = el('div', { 'class': 'leaf ' + (fwd ? 'right' : 'left') });
    leaf.append(face(frontN, sizes, 'side front'), face(backN, sizes, 'side back'));
    b.append(L, R, leaf);
    var imgs = Array.prototype.slice.call(b.querySelectorAll('img'));
    var ready = imgs.map(function (i) { return i.decode ? i.decode().catch(function () {}) : Promise.resolve(); });
    Promise.race([Promise.all(ready), new Promise(function (r) { setTimeout(r, 90); })]).then(function () {
      if (token !== flipToken) return;
      view.replaceChildren(b);
      book = b;
      void b.offsetWidth;
      b.style.transform = 'translateX(' + shift(k, sz.pw) + 'px)';
      leaf.classList.add('go');
      flipTimer = setTimeout(settle, 720);
    });
  }

  function renderSingle(v, dir) {
    book = null;
    var stageH = stage.clientHeight - 32;
    var displayW = Math.max(100, Math.round(stageH * ratio));
    var imgs = v.map(function (n) {
      var p = D.pages[n - 1];
      return el('img', {
        src: src(p, 'md'),
        srcset: src(p, 'md') + ' ' + D.widths.md + 'w, ' + src(p, 'lg') + ' ' + D.widths.lg + 'w',
        sizes: displayW + 'px', width: p.w, height: p.h, alt: p.alt, draggable: 'false'
      });
    });
    var swap = function () {
      view.replaceChildren.apply(view, imgs);
      view.classList.remove('turn-next', 'turn-prev');
      if (dir && !reduceMotion) { void view.offsetWidth; view.classList.add(dir > 0 ? 'turn-next' : 'turn-prev'); }
    };
    // swap once decoded (avoids a blank flash), but never wait long
    var ready = imgs.map(function (i) { return i.decode ? i.decode().catch(function () {}) : Promise.resolve(); });
    Promise.race([Promise.all(ready), new Promise(function (r) { setTimeout(r, 350); })]).then(swap);
  }

  function afterRender(v) {
    var displayW = Math.round((stage.clientHeight - 32) * ratio);
    var art = articleFor(v[v.length - 1]) || articleFor(v[0]);
    status.innerHTML = '';
    status.append(document.createTextNode(pagesLabel(v)));
    if (art) { var s = el('small'); s.textContent = art.title; status.append(s); }
    scrub.value = String(v[0]);
    prevBtn.disabled = v[0] <= 1;
    nextBtn.disabled = mode === 'spread' ? spreadOf[v[0]] >= spreads.length - 1 : v[v.length - 1] >= N;
    thumbs.querySelectorAll('[aria-current]').forEach(function (b) { b.removeAttribute('aria-current'); });
    v.forEach(function (n) { var b = thumbs.querySelector('[data-page="' + n + '"]'); if (b) b.setAttribute('aria-current', 'page'); });

    var hash = '#p' + v[0];
    if (location.hash !== hash) history.replaceState(null, '', hash);

    // warm the cache for the neighbouring views
    [v[v.length - 1] + 1, v[v.length - 1] + 2, v[0] - 1, v[0] - 2].forEach(function (n) {
      if (n >= 1 && n <= N) { var i = new Image(); i.sizes = displayW + 'px'; i.srcset = src(D.pages[n - 1], 'md') + ' ' + D.widths.md + 'w, ' + src(D.pages[n - 1], 'lg') + ' ' + D.widths.lg + 'w'; }
    });

    clearTimeout(trackTimer);
    trackTimer = setTimeout(function () {
      if (window.argotTrack) window.argotTrack(location.pathname + 'p' + v[0], D.title + ', ' + pagesLabel(v));
    }, 1500);
  }

  function go(n, dir) {
    var before = viewOf(current)[0];
    var fromK = spreadOf[before];
    current = viewOf(n)[0];
    if (current !== before || !view.firstChild) render(dir == null ? Math.sign(current - before) : dir, fromK);
  }
  function next() {
    if (mode === 'spread') { var k = spreadOf[current]; if (k < spreads.length - 1) go(pagesIn(k + 1)[0], 1); return; }
    var v = viewOf(current); if (v[v.length - 1] < N) go(v[v.length - 1] + 1, 1);
  }
  function prev() {
    if (mode === 'spread') { var k = spreadOf[current]; if (k > 0) go(pagesIn(k - 1)[0], -1); return; }
    var v = viewOf(current); if (v[0] > 1) go(v[0] - 1, -1);
  }

  // ---------- controls ----------
  prevBtn.addEventListener('click', prev);
  nextBtn.addEventListener('click', next);
  scrub.addEventListener('input', function () { go(+scrub.value); });

  document.addEventListener('keydown', function (e) {
    if (e.defaultPrevented || e.altKey || e.ctrlKey || e.metaKey) return;
    if (contents.open || zoom.open) return;
    var t = e.target;
    if (t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName))) return;
    var r = root.getBoundingClientRect();
    if (r.bottom < 0 || r.top > window.innerHeight) return;    // reader not on screen
    var k = e.key;
    if (k === 'ArrowRight' || k === 'PageDown') { next(); e.preventDefault(); }
    else if (k === 'ArrowLeft' || k === 'PageUp') { prev(); e.preventDefault(); }
    else if (k === 'Home') { go(1); e.preventDefault(); }
    else if (k === 'End') { go(N); e.preventDefault(); }
    else if (k === 'z' || k === 'Z') { openZoom(); e.preventDefault(); }
  });

  // swipe
  var sx = null, sy = 0, st = 0;
  stage.addEventListener('pointerdown', function (e) {
    if (e.pointerType === 'mouse') return;
    sx = e.clientX; sy = e.clientY; st = Date.now();
  });
  stage.addEventListener('pointerup', function (e) {
    if (sx == null) return;
    var dx = e.clientX - sx, dy = e.clientY - sy;
    sx = null;
    if (Math.abs(dx) > 40 && Math.abs(dx) > Math.abs(dy) * 1.3 && Date.now() - st < 800) {
      dx < 0 ? next() : prev();
      swiped = Date.now();
    }
  });
  stage.addEventListener('pointercancel', function () { sx = null; });
  var swiped = 0;

  // zoom
  function openZoom(focusPage) {
    var v = viewOf(current);
    zbody.className = 'zoom-body' + (v.length > 1 ? ' two' : '');
    zbody.replaceChildren.apply(zbody, v.map(function (n) {
      var p = D.pages[n - 1];
      return el('img', { src: src(p, 'lg'), width: p.w, height: p.h, alt: p.alt });
    }));
    zbar.querySelector('h2').textContent = pagesLabel(v);
    zoom.showModal();
    zoom.scrollTop = 0;
  }
  view.addEventListener('click', function (e) {
    if (Date.now() - swiped < 400) return;
    if (mode === 'spread') {
      var slot = e.target.closest('.slot, .leaf');
      if (!slot) return;
      if (slot.classList.contains('left') && !slot.classList.contains('none')) prev();
      else if (slot.classList.contains('right') && !slot.classList.contains('none')) next();
      return;
    }
    if (e.target.tagName === 'IMG') openZoom();
  });
  zoomBtn.addEventListener('click', function () { openZoom(); });
  zbody.addEventListener('click', function (e) {
    if (e.target.tagName !== 'IMG') return;
    var rect = e.target.getBoundingClientRect();
    var fx = (e.clientX - rect.left) / rect.width, fy = (e.clientY - rect.top) / rect.height;
    zbody.classList.toggle('zoomed');
    // keep the clicked point under the pointer
    var r2 = e.target.getBoundingClientRect();
    zoom.scrollLeft += (r2.left + fx * r2.width) - e.clientX;
    zoom.scrollTop += (r2.top + fy * r2.height) - e.clientY;
  });
  zclose.addEventListener('click', function () { zoom.close(); });

  // contents
  contentsBtn.addEventListener('click', function () {
    contents.showModal();
    var cur = thumbs.querySelector('[aria-current]');
    if (cur) cur.scrollIntoView({ block: 'center' });
  });
  cclose.addEventListener('click', function () { contents.close(); });
  contents.addEventListener('click', function (e) {
    var b = e.target.closest('[data-page]');
    if (!b) return;
    contents.close();
    go(+b.getAttribute('data-page'));
    stage.focus({ preventScroll: true });
  });
  [contents, zoom].forEach(function (d) {
    d.addEventListener('close', function () { (d === zoom ? zoomBtn : contentsBtn).focus({ preventScroll: true }); });
  });

  // full screen
  fullBtn.addEventListener('click', function () {
    if (document.fullscreenElement) document.exitFullscreen();
    else root.requestFullscreen().catch(function () {});
  });
  document.addEventListener('fullscreenchange', function () {
    fullBtn.querySelector('.label').textContent = document.fullscreenElement ? 'Exit full screen' : 'Full screen';
    relayout();
  });

  // links elsewhere on the page that point into the reader: <a href="#p12" data-goto="12">
  document.addEventListener('click', function (e) {
    var a = e.target.closest('a[data-goto]');
    if (!a) return;
    e.preventDefault();
    go(+a.getAttribute('data-goto'));
    root.scrollIntoView({ behavior: reduceMotion ? 'auto' : 'smooth', block: 'start' });
    stage.focus({ preventScroll: true });
  });
  window.addEventListener('hashchange', fromHash);
  function fromHash() {
    var m = /^#p(\d+)$/.exec(location.hash);
    if (m) go(+m[1]);
    return !!m;
  }

  // layout
  var raf;
  function relayout() {
    cancelAnimationFrame(raf);
    raf = requestAnimationFrame(function () {
      var m = chooseMode();
      if (m !== mode) { mode = m; root.setAttribute('data-mode', mode); }
      render(0);
    });
  }
  window.addEventListener('resize', relayout);

  mode = chooseMode();
  root.setAttribute('data-mode', mode);
  var m = /^#p(\d+)$/.exec(location.hash);
  current = viewOf(m ? +m[1] : 1)[0];
  render(0);
  if (m) root.scrollIntoView({ block: 'start' });
})();
