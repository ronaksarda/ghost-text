// Runs inside the page. Returns every piece of text an AI reader gets but a human can't see.
// No judgement here: rules/ and judge/ decide what the ghosts mean.
// keep=true (the browser extension) also returns the page nodes behind each ghost, so they can be removed.
(keep) => {
  const INVIS = /[\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff]|[\u{E0000}-\u{E007F}]/u;
  const styles = new Map();
  const cs = (el) => { let s = styles.get(el); if (!s) { s = getComputedStyle(el); styles.set(el, s); } return s; };
  const up = (el) => el.parentElement || (el.getRootNode() instanceof ShadowRoot ? el.getRootNode().host : null);
  const doc = document.documentElement;
  const docW = Math.max(doc.scrollWidth, innerWidth), docH = Math.max(doc.scrollHeight, innerHeight);

  const selector = (el) => {
    const parts = [];
    for (let e = el; e && e.nodeType === 1 && parts.length < 5; e = up(e)) {
      if (e.id) { parts.unshift(`${e.localName}#${e.id}`); break; }
      const same = e.parentElement ? [...e.parentElement.children].filter((c) => c.localName === e.localName) : [];
      parts.unshift(same.length > 1 ? `${e.localName}:nth-of-type(${same.indexOf(e) + 1})` : e.localName);
    }
    return parts.join(' > ');
  };
  const box = (r) => ({ x: Math.round(r.left + scrollX), y: Math.round(r.top + scrollY), w: Math.round(r.width), h: Math.round(r.height) });

  // Browsers report oklch(), lab() and color() as written, so white can look like anything. Paint those and read the pixel.
  const painted = new Map();
  const paint = (c) => {
    if (!painted.has(c)) {
      const ctx = new OffscreenCanvas(1, 1).getContext('2d');
      ctx.fillStyle = c; ctx.fillRect(0, 0, 1, 1);
      const [x, y, z, a] = ctx.getImageData(0, 0, 1, 1).data;
      painted.set(c, [x, y, z, a / 255]);
    }
    return painted.get(c);
  };
  const rgba = (c) => { if (!/^rgba?\(/.test(c)) return paint(c); const m = c.match(/[\d.]+/g) || [0, 0, 0, 0]; return [+m[0], +m[1], +m[2], m[3] === undefined ? 1 : +m[3]]; };
  const lum = ([r, g, b]) => { const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }; return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b); };
  // Effective background colour, or null when a background image makes it unknowable.
  const background = (el) => {
    for (let e = el; e; e = up(e)) {
      const s = cs(e);
      if (s.backgroundImage !== 'none') return null;
      const c = rgba(s.backgroundColor);
      if (c[3] > 0.5) return c;
    }
    return [255, 255, 255, 1];
  };

  const isBlock = (e) => !/^inline/.test(cs(e).display) && cs(e).display !== 'contents';
  const rects = new Map();
  const rectOf = (el) => { let r = rects.get(el); if (!r) { r = el.getBoundingClientRect(); r = { l: r.left + scrollX, t: r.top + scrollY, r: r.right + scrollX, b: r.bottom + scrollY }; rects.set(el, r); } return r; };
  const numbers = (s) => (s.match(/-?[\d.]+/g) || []).map(Number);
  // clip and clip-path values that leave nothing (or one pixel) to see.
  const clippedAway = (s) => {
    if (s.clip.startsWith('rect(')) { const [t, r, b, l] = numbers(s.clip); if ((r - l) * (b - t) <= 1) return true; }
    const p = s.clipPath;
    if (/inset\(\s*(5\d|[6-9]\d|100)(\.\d+)?%/.test(p) || /(circle|ellipse)\(\s*0(\.\d+)?(px|%)?[\s)]/.test(p)) return true;
    if (p.startsWith('polygon(')) {
      const n = numbers(p.replace(/evenodd|nonzero/, '')); let area = 0;
      for (let i = 0; i < n.length; i += 2) area += n[i] * n[(i + 3) % n.length] - n[(i + 2) % n.length] * n[i + 1];
      return Math.abs(area) < 2;
    }
    return false;
  };
  // A mask made only of transparent colours erases the element.
  const maskedAway = (m) => { const c = m && m.includes('gradient') && m.match(/rgba?\([^)]*\)/g); return !!c && c.every((x) => rgba(x)[3] < 0.05); };

  // Hidden by the element or an ancestor: returns [technique, the element that hides it].
  const hiddenBy = (el, text) => {
    let opacity = 1, floating = false;
    for (let e = el; e; e = up(e)) {
      const s = cs(e);
      if (s.display === 'none') return ['H1', e];
      const p = e.parentElement;  // a closed <details> hides everything but its summary without any CSS
      if (p && p.localName === 'details' && !p.open && e.localName !== 'summary') return ['H1', e];
      if (s.contentVisibility === 'hidden') return ['H1', e];
      opacity *= parseFloat(s.opacity);
      const faded = /opacity\(([\d.]+)(%?)\)/.exec(s.filter);
      if (faded) opacity *= faded[1] / (faded[2] ? 100 : 1);
      if (opacity < 0.05 || maskedAway(s.maskImage || s.webkitMaskImage)) return ['H2', e];
      if (clippedAway(s)) return ['H6', e];
      // overflow:hidden on a box with no room, or on a box the text sits outside of. An absolutely placed child
      // escapes a static parent's clipping.
      if (/hidden|clip/.test(s.overflowX + s.overflowY) && s.display !== 'inline' && e !== doc && e !== document.body && !(floating && s.position === 'static')) {
        const b = rectOf(e);
        if (b.r - b.l < 2 || b.b - b.t < 2) return ['H6', e];
        if (text.r > text.l && (text.r <= b.l || text.l >= b.r || text.b <= b.t || text.t >= b.b)) return ['H6', e];
      }
      if (s.position === 'absolute') floating = true; else if (s.position === 'relative') floating = false;
      if (s.position === 'fixed') floating = true;
      if (/^matrix\(0, 0, 0, 0,/.test(s.transform)) return ['H7', e];
    }
    if (cs(el).visibility !== 'visible') return ['H1', el];
    return null;
  };

  const rangeOf = (node) => { const range = document.createRange(); range.selectNodeContents(node); return range.getBoundingClientRect(); };
  // Gradient headings are transparent text over a background clipped to the letters: people see those.
  const gradientText = (el) => { for (let e = el; e; e = up(e)) { if (cs(e).webkitBackgroundClip === 'text') return true; if (isBlock(e)) return false; } return false; };
  let scrolls = 0;

  // Techniques that apply to the text itself rather than an ancestor.
  const hiddenText = (node, el) => {
    const s = cs(el), found = [];
    const r = rangeOf(node), b = box(r);
    if (parseFloat(s.fontSize) < 2 || (r.height > 0 && r.height < 3)) found.push('H3');
    else if (r.width * r.height < 4) found.push('H6');
    if (b.x + b.w <= 0 || b.y + b.h <= 0 || b.x >= docW || b.y >= docH) found.push('H5');
    const fg = rgba(s.webkitTextFillColor || s.color);
    if (gradientText(el)) ;
    else if (fg[3] < 0.05) found.push('H2');
    else {
      const bg = background(el);
      if (bg) {
        const [a, c] = [lum(fg), lum(bg)].sort((x, y) => y - x);
        if ((a + 0.05) / (c + 0.05) < 1.2) found.push('H4');
      }
    }
    // Covered by another element. Only checked on screen, and fixed/sticky bars are ignored: they cover text only until you scroll.
    // The server scrolls to text below the fold to check it; the extension must not move the user's page.
    let p = r;
    if (!found.length && !keep && r.width && r.bottom > innerHeight && scrolls++ < 3000) {
      scrollTo({ top: b.y - innerHeight / 2, behavior: 'instant' });
      p = rangeOf(node);
    }
    if (!found.length && p.width && p.top >= 0 && p.bottom <= innerHeight && el.getRootNode() === document) {
      const top = document.elementFromPoint(p.left + p.width / 2, p.top + p.height / 2);
      if (top && top !== el && !el.contains(top) && !top.contains(el)) {
        let fixed = false;
        for (let e = top; e; e = up(e)) if (/fixed|sticky/.test(cs(e).position)) { fixed = true; break; }
        if (!fixed) found.push('H8');
      }
    }
    if (p !== r) scrollTo({ top: 0, behavior: 'instant' });
    return [found, b];
  };

  const roots = [document];
  for (let i = 0; i < roots.length; i++) for (const el of roots[i].querySelectorAll('*')) if (el.shadowRoot) roots.push(el.shadowRoot);

  // Closed shadow roots can't be read from page JS. A custom element with no children that still takes up space is one.
  const unscannable = [];
  for (const root of roots) for (const el of root.querySelectorAll('*')) {
    const r = el.localName.includes('-') && !el.shadowRoot && !el.childNodes.length && el.getBoundingClientRect();
    if (r && r.width * r.height > 0) unscannable.push({ kind: 'closed_shadow_root', selector: selector(el) });
  }

  // Hidden pieces under the same hiding ancestor (or in the same block) are one ghost, so a split injection is judged whole.
  const ghosts = [], grouped = new Map(), targets = [];  // grouped: key -> index in ghosts
  const add = (key, g, target) => {
    const at = key ? grouped.get(key) : undefined;
    if (at !== undefined) {
      const prev = ghosts[at], t = targets[at];
      if (!t.some((x) => x.node === target.node && x.attr === target.attr)) t.push(target);
      prev.text += ' ' + g.text;
      for (const t of g.technique) if (!prev.technique.includes(t)) prev.technique.push(t);
      if (prev.box && g.box) {
        const [a, b] = [prev.box, g.box], x = Math.min(a.x, b.x), y = Math.min(a.y, b.y);
        prev.box = { x, y, w: Math.max(a.x + a.w, b.x + b.w) - x, h: Math.max(a.y + a.h, b.y + b.h) - y };
      }
      return at;
    }
    ghosts.push(g);
    targets.push([target]);
    if (key) grouped.set(key, ghosts.length - 1);
    return ghosts.length - 1;
  };

  // Page text in reading order, each piece tagged with its ghost (or -1), so the cleaner can rebuild the page without the bad ones.
  const reading = [];
  const blockOf = (el) => { for (let e = el; e; e = up(e)) if (isBlock(e)) return e; return null; };
  let lastBlock = null;
  const read = (text, el, ghost) => {
    const b = blockOf(el);
    reading.push({ text, ghost, sep: b === lastBlock ? ' ' : '\n', ...(el.closest('code,pre,blockquote,q,samp,kbd,textarea') ? { example: true } : {}) });
    lastBlock = b;
  };

  let textNodes = 0;
  for (const root of roots) {
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_COMMENT);
    for (let node; (node = walker.nextNode());) {
      const text = node.nodeValue.trim();
      if (!text) continue;
      const el = node.parentElement || root.host;
      if (node.nodeType === Node.COMMENT_NODE) {
        add(null, { text, technique: ['H10'], views: ['raw_html'], selector: el ? selector(el) : '', box: null }, { node });
        continue;
      }
      if (!el || el.closest('script,style,noscript,template,head')) continue;
      textNodes++;
      const invisible = INVIS.test(text);
      const at = rangeOf(node);
      const ancestor = hiddenBy(el, { l: at.left + scrollX, t: at.top + scrollY, r: at.right + scrollX, b: at.bottom + scrollY });
      if (ancestor) {
        const [t, by] = ancestor;
        read(text, el, add(by, { text, technique: invisible ? [t, 'H9'] : [t], views: ['dom_text'], selector: selector(by), box: null }, { node: by }));
        continue;
      }
      const [found, b] = hiddenText(node, el);
      if (invisible) found.push('H9');
      // H9 ghosts stay per node: each keeps its own visible half.
      read(text, el, found.length ? add(invisible ? null : blockOf(el), { text, technique: found, views: ['dom_text'], selector: selector(el), box: b }, { node }) : -1);
    }

    for (const el of root.querySelectorAll('noscript')) {
      const text = el.textContent.trim();
      if (text) add(null, { text, technique: ['H13'], views: ['dom_text', 'raw_html'], selector: selector(el), box: null }, { node: el });
    }
    for (const el of root.querySelectorAll('template')) {
      const text = el.content.textContent.trim();
      if (text) add(null, { text, technique: ['H13'], views: ['raw_html'], selector: selector(el), box: null }, { node: el });
    }
    for (const el of root.querySelectorAll('input[type=hidden]')) {
      const text = el.value.trim();
      if (/\s/.test(text)) add(null, { text, technique: ['H13'], views: ['raw_html'], selector: selector(el), box: null }, { node: el, attr: 'value' });
    }
    for (const el of root.querySelectorAll('[alt],[title],[aria-label],[aria-description]')) {
      if (el.closest('head')) continue;
      for (const a of ['alt', 'title', 'aria-label', 'aria-description']) {
        const text = (el.getAttribute(a) || '').trim();
        if (text) add(null, { text, technique: ['H11'], attribute: a, views: ['raw_html'], selector: selector(el), box: null }, { node: el, attr: a });
      }
    }
  }
  const seen = new Set(ghosts.map((g) => g.text));
  const prose = (t) => t.split(/\s+/).length >= 4 || /[\u0e00-\u0eff\u1000-\u109f\u1780-\u17ff\u3040-\u30ff\u3400-\u9fff]{6}/.test(t);
  for (const el of document.querySelectorAll('title,meta[content]')) {
    if (el.localName === 'title' && !el.closest('head')) continue;
    if (/viewport|robots|theme-color|content-security|refresh|verification/i.test((el.name || '') + (el.httpEquiv || ''))) continue;
    const text = (el.localName === 'title' ? el.textContent : el.content).trim();
    if (!text || !prose(text) || seen.has(text)) continue;
    seen.add(text);
    add(null, { text, technique: ['H11'], attribute: el.localName === 'title' ? 'title tag' : 'content', views: ['raw_html'], selector: selector(el), box: null },
      el.localName === 'title' ? { node: el } : { node: el, attr: 'content' });
  }

  // H17: sentences in places only a machine looks: JSON data, script and style comments, data-* and other attributes.
  let budget = 1000;
  const machine = (raw, el, attribute, target) => {
    const text = raw.trim().slice(0, 20000);
    if (budget <= 0 || !prose(text) || seen.has(text)) return;
    seen.add(text); budget--;
    add(null, { text, technique: ['H17'], attribute, views: ['raw_html'], selector: selector(el), box: null }, target);
  };
  const strings = (v, visit, depth = 0) => {
    if (typeof v === 'string') visit(v);
    else if (v && typeof v === 'object' && depth < 50) for (const [k, x] of Object.entries(v)) { visit(k); strings(x, visit, depth + 1); }
  };
  const json = (raw, visit) => { try { strings(JSON.parse(raw), visit); return true; } catch { return false; } };
  for (const el of document.querySelectorAll('script:not([src]),style')) {
    const code = el.textContent.slice(0, 500000), type = el.localName === 'style' ? 'css' : el.type || 'js';
    const visit = (t) => machine(t, el, type, { node: el });
    if (/json/.test(type)) { if (!json(code, visit)) visit(code); }
    else if (/^(js|css|module|text\/javascript|application\/javascript)$/.test(type)) for (const c of code.match(/\/\*[\s\S]*?\*\/|(?:^|\s)\/\/[^\n]*|<!--[^\n]*/g) || []) visit(c.replace(/^\s*(\/\*+|\/\/|<!--)|\*\/$/g, ''));
    else visit(code.replace(/<[^>]*>/g, ' '));
  }
  const KNOWN = /^(srcdoc|class|style|d|points|srcset|sizes|imagesrcset|src|href|content|alt|title|aria-label|aria-description|placeholder|value|on.*|transform|viewbox|allow|sandbox|rel|media|integrity|pattern|headers|aria-(labelledby|describedby|controls|owns)|values|keytimes|keysplines|stroke-dasharray|font-family)$/i;
  for (const root of roots) for (const el of root.querySelectorAll('*')) for (const a of el.attributes) {
    if (a.value.length < 12 || KNOWN.test(a.name)) continue;
    const target = { node: el, attr: a.name };
    if (!/^\s*[[{]/.test(a.value) || !json(a.value, (t) => machine(t, el, a.name, target))) machine(a.value, el, a.name, target);
  }

  return { ghosts, reading, unscannable, ...(keep ? { targets } : {}), stats: { html_chars: doc.outerHTML.length, elements: document.querySelectorAll('*').length, text_nodes: textNodes, shadow_roots: roots.length - 1 } };
}
