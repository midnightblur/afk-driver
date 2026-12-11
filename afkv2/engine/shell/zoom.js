/* Diagram viewer: each diagram figure gets a bar with zoom out, the zoom level (a click resets it to 100%),
 * zoom in and full screen. Ctrl + wheel over a figure zooms it too; Escape leaves full screen.
 * The zoom is the CSS zoom of each figure child but its title, so the figure scrolls at any level. A picture
 * whose width follows its holder (an SVG with max-width 100%) is first fixed at its drawn width, so the zoom
 * scales it. The bar moves no element of the page: a lavish note keeps its target. Each button shows its glyph
 * from data-afkv2-glyph by CSS, so the figure text that a note quotes holds none of the bar.
 * A drawn picture that would show at under READABLE of its natural width opens at its natural width instead, and
 * its holder scrolls: its text stays readable at first view. */
(function () {
  var STEP = 1.25, MIN = 0.25, MAX = 8, READABLE = 0.6;
  var BAR = 'afkv2-zoom-bar';
  var FULL = 'afkv2-zoom-full';
  var ZOOM_IN = 'afkv2-zoom-in';
  var figures = document.querySelectorAll('figure.afkv2-diagram');

  function parts(figure) {
    return [].filter.call(figure.children, function (el) {
      return el.tagName !== 'FIGCAPTION' && !el.classList.contains(BAR);
    });
  }

  function fixSvgs(figure) {
    [].forEach.call(figure.querySelectorAll('svg'), function (svg) {
      if (svg.hasAttribute('data-afkv2-fixed')) return;
      var width = svg.getBoundingClientRect().width || parseFloat(svg.style.maxWidth) || 0;
      if (!width) return;
      svg.setAttribute('data-afkv2-fixed', '1');
      svg.style.maxWidth = 'none';
      svg.style.width = width + 'px';
    });
  }

  function setZoom(figure, level) {
    level = Math.min(MAX, Math.max(MIN, level));
    if (level !== 1) fixSvgs(figure);
    figure.setAttribute('data-afkv2-zoom', String(level));
    figure.classList.toggle('afkv2-zoomed', level !== 1);
    parts(figure).forEach(function (el) { el.style.zoom = level === 1 ? '' : String(level); });
    figure.querySelector('.afkv2-zoom-level').setAttribute('data-afkv2-glyph', Math.round(level * 100) + '%');
  }

  function zoomOf(figure) { return parseFloat(figure.getAttribute('data-afkv2-zoom') || '1'); }

  function button(cls, text, label, act) {
    var b = document.createElement('button');
    b.type = 'button';
    b.className = 'afkv2-zoom-btn ' + cls;
    b.setAttribute('data-afkv2-glyph', text);
    b.title = label;
    b.setAttribute('aria-label', label);
    b.addEventListener('click', function (event) { event.preventDefault(); event.stopPropagation(); act(); });
    return b;
  }

  function full(figure, on) {
    figure.classList.toggle(FULL, on);
    var b = figure.querySelector('.afkv2-zoom-fs');
    b.setAttribute('data-afkv2-glyph', on ? '✕' : '⛶');
    b.title = on ? 'Leave full screen (Esc)' : 'Full screen';
    b.setAttribute('aria-label', b.title);
    document.documentElement.classList.toggle('afkv2-zoom-open', !!document.querySelector('.afkv2-zoom-full'));
  }

  [].forEach.call(figures, function (figure) {
    var bar = document.createElement('div');
    bar.className = BAR;
    bar.setAttribute('aria-label', 'Diagram view');
    bar.appendChild(button('afkv2-zoom-out', '−', 'Zoom out', function () { setZoom(figure, zoomOf(figure) / STEP); }));
    bar.appendChild(button('afkv2-zoom-level', '100%', 'Reset the zoom to 100%', function () { setZoom(figure, 1); }));
    bar.appendChild(button(ZOOM_IN, '+', 'Zoom in', function () { setZoom(figure, zoomOf(figure) * STEP); }));
    bar.appendChild(button('afkv2-zoom-fs', '⛶', 'Full screen', function () {
      full(figure, !figure.classList.contains(FULL));
    }));
    figure.classList.add('afkv2-zoomable');
    figure.insertBefore(bar, figure.firstChild);
    figure.addEventListener('wheel', function (event) {
      if (!event.ctrlKey) return;
      event.preventDefault();
      setZoom(figure, zoomOf(figure) * (event.deltaY < 0 ? STEP : 1 / STEP));
    }, { passive: false });
  });

  [].forEach.call(document.querySelectorAll('.afkv2-diagram-picture'), function (picture) {
    var natural = parseFloat(getComputedStyle(picture).getPropertyValue('--afkv2-diagram-width'));
    var shown = [].map.call(picture.querySelectorAll('svg'), function (svg) { return svg.getBoundingClientRect().width; })
      .filter(function (width) { return width > 0; })[0];
    if (!natural || !shown || shown / natural >= READABLE) return;
    [].forEach.call(picture.querySelectorAll('svg'), function (svg) {
      svg.setAttribute('data-afkv2-fixed', '1');
      svg.style.maxWidth = 'none';
      svg.style.width = natural + 'px';
    });
  });

  document.addEventListener('keydown', function (event) {
    if (event.key !== 'Escape') return;
    [].forEach.call(document.querySelectorAll('.afkv2-zoom-full'), function (figure) { full(figure, false); });
  });
})();
