/* Ulmo data view: full-screen cells, values polled from /api/data. ES5 only. */
(function () {
  'use strict';
  var cfg = Ulmo.load();
  var meta = {};      /* key -> {label, unit} from /api/fields */
  var cells = [];     /* {key, el, val, span, text, w, h} */
  var view = document.getElementById('view');
  var link = document.getElementById('link');
  var fails = 0;

  /* Cell rectangles [x, y, w, h] as fractions of the view box. */
  function geometry(n, wide) {
    var out = [], i, f = 1 / n;
    if (n === 4) { return [[0, 0, 0.5, 0.5], [0.5, 0, 0.5, 0.5], [0, 0.5, 0.5, 0.5], [0.5, 0.5, 0.5, 0.5]]; }
    for (i = 0; i < n; i++) { out.push(wide ? [i * f, 0, f, 1] : [0, i * f, 1, f]); }
    return out;
  }

  function setTransform(el, value) {
    el.style.webkitTransform = value;
    el.style.transform = value;
  }

  /* Largest font that fits the cell's current text: estimate, measure once, rescale.
     Runs only when the text changes, so a steady display costs no reflows. */
  function fitFont(c) {
    var maxH = c.h * 0.9, maxW = c.w * 0.94;
    var size = Math.min(maxH, maxW / (Math.max(c.text.length, 2) * 0.6));
    c.val.style.fontSize = size + 'px';
    var measured = c.span.offsetWidth;
    if (measured > 0) { size = Math.min(maxH, size * maxW / measured); }
    c.val.style.fontSize = Math.floor(size) + 'px';
  }

  function layout() {
    var W = window.innerWidth, H = window.innerHeight;
    var rotate = (cfg.o === 'p' && W > H) || (cfg.o === 'l' && H > W);
    var bw = rotate ? H : W, bh = rotate ? W : H;
    var rects = geometry(cfg.l, bw > bh), i, r, c, x, y, w, h, lblSize, m;

    view.style.width = bw + 'px';
    view.style.height = bh + 'px';
    view.style.left = ((W - bw) / 2) + 'px';
    view.style.top = ((H - bh) / 2) + 'px';
    setTransform(view, rotate ? 'rotate(90deg)' : '');

    for (i = 0; i < cells.length; i++) { view.removeChild(cells[i].el); }
    cells = [];
    for (i = 0; i < rects.length; i++) {
      r = rects[i];
      x = Math.round(r[0] * bw); y = Math.round(r[1] * bh);
      w = Math.round((r[0] + r[2]) * bw) - x; h = Math.round((r[1] + r[3]) * bh) - y;
      lblSize = Math.max(12, Math.round(Math.min(w, h) * 0.07));
      m = meta[cfg.c[i]] || {label: cfg.c[i].toUpperCase(), unit: ''};

      c = {key: cfg.c[i], el: document.createElement('div'), val: document.createElement('div'),
           span: document.createElement('span'), text: null, w: w, h: h - lblSize * 1.4};
      c.el.className = 'cell stale';
      c.el.style.cssText = 'left:' + x + 'px;top:' + y + 'px;width:' + w + 'px;height:' + h + 'px;' +
        'border-left-width:' + (x > 0 ? 2 : 0) + 'px;border-top-width:' + (y > 0 ? 2 : 0) + 'px';
      c.el.innerHTML = '<div class="lbl" style="font-size:' + lblSize + 'px"></div>';
      c.el.firstChild.appendChild(document.createTextNode(m.label));
      if (m.unit) {
        c.el.firstChild.appendChild(document.createElement('span')).appendChild(document.createTextNode(m.unit));
      }
      c.val.className = 'val';
      c.val.style.top = (lblSize * 1.4) + 'px';
      c.val.style.height = c.h + 'px';
      c.val.style.lineHeight = c.h + 'px';
      c.val.appendChild(c.span);
      c.el.appendChild(c.val);
      view.insertBefore(c.el, link);
      cells.push(c);
      show(c, '---', false);
    }
  }

  /* Update one cell; touches the DOM only when something changed (e-ink). */
  function show(c, text, fresh) {
    if (text !== c.text) {
      c.span.textContent = text;
      c.text = text;
      fitFont(c);
    }
    var cls = fresh ? 'cell' : 'cell stale';
    if (c.el.className !== cls) { c.el.className = cls; }
  }

  function render(values) {
    var i, v;
    for (i = 0; i < cells.length; i++) {
      v = values ? values[cells[i].key] : null;
      if (v && v[0] !== null) { show(cells[i], v[0], v[1]); }
      else { show(cells[i], '---', false); }
    }
  }

  function setLink(up) {
    var d = up ? 'none' : 'block';
    if (link.style.display !== d) { link.style.display = d; }
  }

  function poll() {
    Ulmo.getJSON('/api/data', function (data) {
      fails = 0;
      setLink(true);
      render(data.v);
      setTimeout(poll, cfg.r * 1000);
    }, function () {
      fails++;
      setLink(false);
      if (fails === 1) { render(null); }
      setTimeout(poll, Math.min(cfg.r * 1000 * Math.pow(2, fails), 10000));
    });
  }

  function start() {
    var resizeTimer = null;
    Ulmo.save(cfg);  /* a bookmarked hash becomes this device's config */
    if (window.location.hash !== '#' + Ulmo.serialize(cfg)) {
      window.location.replace('#' + Ulmo.serialize(cfg));
    }
    layout();
    poll();
    window.addEventListener('resize', function () {
      clearTimeout(resizeTimer);
      resizeTimer = setTimeout(layout, 200);
    }, false);
    document.addEventListener('click', function () {
      window.location.href = '/config#' + Ulmo.serialize(cfg);
    }, false);
  }

  Ulmo.getJSON('/api/fields', function (list) {
    for (var i = 0; i < list.length; i++) { meta[list[i].key] = list[i]; }
    start();
  }, start);
})();
