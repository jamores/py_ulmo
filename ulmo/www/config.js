/* Ulmo view settings page. ES5 only. */
(function () {
  'use strict';
  var cfg = Ulmo.load();
  var fields = [];
  var NAMES = ['TOP / LEFT', 'SECOND', 'THIRD', 'FOURTH'];
  var NAMES_GRID = ['TOP LEFT', 'TOP RIGHT', 'BOTTOM LEFT', 'BOTTOM RIGHT'];

  /* Segmented control bound to cfg[key] (numeric if `num`). */
  function segment(key, num) {
    var box = document.getElementById(key), btns = box.getElementsByTagName('button'), i;
    function mark() {
      for (i = 0; i < btns.length; i++) {
        btns[i].className = (btns[i].getAttribute('data-v') === String(cfg[key])) ? 'on' : '';
      }
    }
    box.addEventListener('click', function (ev) {
      var v = ev.target.getAttribute && ev.target.getAttribute('data-v');
      if (!v) { return; }
      cfg[key] = num ? +v : v;
      mark();
      if (key === 'l') { buildCells(); }
    }, false);
    mark();
  }

  function buildCells() {
    var box = document.getElementById('cells'), names = cfg.l === 4 ? NAMES_GRID : NAMES;
    var i, j, div, label, sel, opt;
    box.innerHTML = '';
    for (i = 0; i < cfg.l; i++) {
      div = document.createElement('div');
      div.className = 'cell-sel';
      label = document.createElement('label');
      label.appendChild(document.createTextNode(cfg.l === 1 ? 'VALUE' : names[i]));
      sel = document.createElement('select');
      sel.setAttribute('data-i', i);
      for (j = 0; j < fields.length; j++) {
        opt = document.createElement('option');
        opt.value = fields[j].key;
        opt.appendChild(document.createTextNode(
          fields[j].label + (fields[j].unit ? ' (' + fields[j].unit + ')' : '')));
        if (fields[j].key === cfg.c[i]) { opt.selected = true; }
        sel.appendChild(opt);
      }
      sel.addEventListener('change', function (ev) {
        cfg.c[+ev.target.getAttribute('data-i')] = ev.target.value;
      }, false);
      div.appendChild(label);
      div.appendChild(sel);
      box.appendChild(div);
    }
  }

  function leave(save) {
    var c = save ? cfg : Ulmo.load();
    if (save) { Ulmo.save(cfg); }
    window.location.href = '/#' + Ulmo.serialize(c);
  }

  function start() {
    segment('o', false);
    segment('l', true);
    segment('r', true);
    buildCells();
    document.getElementById('save').addEventListener('click', function () { leave(true); }, false);
    document.getElementById('cancel').addEventListener('click', function () { leave(false); }, false);
  }

  Ulmo.getJSON('/api/fields', function (list) {
    fields = list;
    start();
  }, function () {
    /* server unreachable: offer the keys already configured */
    for (var i = 0; i < cfg.c.length; i++) { fields.push({key: cfg.c[i], label: cfg.c[i].toUpperCase(), unit: ''}); }
    start();
  });
})();
