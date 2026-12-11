/* Ulmo shared helpers: view configuration and XHR. ES5 only (old Kindle browsers). */
var Ulmo = (function () {
  'use strict';
  var STORE_KEY = 'ulmo_cfg';
  var DEFAULT = {o: 'a', l: 2, c: ['speed', 'course', 'sats', 'time'], r: 1};
  var MAX_CELLS = 4;

  function copy(cfg) {
    return {o: cfg.o, l: cfg.l, c: cfg.c.slice(0), r: cfg.r};
  }

  /* "o=l&l=4&c=speed,course&r=1" -> partial cfg (invalid items ignored) */
  function parse(str) {
    var cfg = {}, parts = (str || '').replace(/^#/, '').split('&'), i, kv, v;
    for (i = 0; i < parts.length; i++) {
      kv = parts[i].split('=');
      v = decodeURIComponent(kv[1] || '');
      if (kv[0] === 'o' && /^[apl]$/.test(v)) { cfg.o = v; }
      else if (kv[0] === 'l' && /^[1-4]$/.test(v)) { cfg.l = +v; }
      else if (kv[0] === 'c' && /^[a-z0-9_,]+$/.test(v)) { cfg.c = v.split(','); }
      else if (kv[0] === 'r' && /^[1-5]$/.test(v)) { cfg.r = +v; }
    }
    return cfg;
  }

  function serialize(cfg) {
    return 'o=' + cfg.o + '&l=' + cfg.l + '&c=' + cfg.c.join(',') + '&r=' + cfg.r;
  }

  function merge(base, over) {
    var cfg = copy(base), k;
    for (k in over) { if (over.hasOwnProperty(k)) { cfg[k] = over[k]; } }
    return cfg;
  }

  /* Effective cfg: defaults < localStorage < URL hash. */
  function load() {
    var stored = '';
    try { stored = window.localStorage.getItem(STORE_KEY) || ''; } catch (e) { /* no storage */ }
    var cfg = merge(merge(DEFAULT, parse(stored)), parse(window.location.hash));
    while (cfg.c.length < MAX_CELLS) { cfg.c.push(DEFAULT.c[cfg.c.length]); }
    return cfg;
  }

  function save(cfg) {
    try { window.localStorage.setItem(STORE_KEY, serialize(cfg)); } catch (e) { /* no storage */ }
  }

  /* GET url as JSON; ok(obj) or fail() */
  function getJSON(url, ok, fail) {
    var xhr = new XMLHttpRequest(), done = false;
    function finish(good, obj) {
      if (done) { return; }
      done = true;
      if (good) { ok(obj); } else { fail(); }
    }
    xhr.onreadystatechange = function () {
      if (xhr.readyState !== 4) { return; }
      if (xhr.status === 200) {
        try { finish(true, JSON.parse(xhr.responseText)); } catch (e) { finish(false); }
      } else { finish(false); }
    };
    xhr.open('GET', url, true);
    xhr.send(null);
    /* manual timeout: xhr.timeout is missing in old WebKit */
    setTimeout(function () {
      if (!done) { finish(false); xhr.abort(); }
    }, 4000);
  }

  return {
    DEFAULT: DEFAULT, MAX_CELLS: MAX_CELLS,
    parse: parse, serialize: serialize, load: load, save: save, getJSON: getJSON
  };
})();
