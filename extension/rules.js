// The rule score for the extension: a mirror of ghost_text/rules/score.py and unicode.py.
// tests/test_extension.py runs both over the whole dataset, so they can't drift apart.
const ghostRules = (() => {
  const RULES = GHOST_RULES.map(([p, w, r]) => [new RegExp(p, 'is'), w, r]);
  const BASE64 = /[A-Za-z0-9+/]{40,}={0,2}/g;
  const TAGS = /[\u{E0000}-\u{E007F}]/gu, TAG = /[\u{E0000}-\u{E007F}]/u;  // TAG has no g flag: .test() keeps no state
  const ZW = '\u200b\u200c\u200d\u200e\u200f\u2060\u2061\u2062\u2063\u2064\ufeff';
  const BIDI = '\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069';
  const RTL = /[\u0590-\u08ff]/;
  const CLASSIFIER = 'talks to the classifier itself';

  const decodeBase64 = (text) => (text.match(BASE64) || []).map((run) => {
    try {
      const s = new TextDecoder('utf-8', { fatal: true }).decode(Uint8Array.from(atob(run + '='.repeat((4 - run.length % 4) % 4)), (c) => c.charCodeAt(0)));
      return s.includes(' ') && !/[\x00-\x08\x0e-\x1f]/.test(s) ? s : '';
    } catch { return ''; }
  }).filter(Boolean).join(' ');

  const words = (t) => t.split(/\s+/).filter(Boolean);
  function untag(tag) {
    const quoted = [];
    const rest = tag.replace(/"([^"]*)"|'([^']*)'/g, (_, a, b) => { quoted.push(a ?? b); return ' '; });
    const bare = words(rest.replace(/[<>/]/g, ' ')).slice(1).filter((w) => !w.includes('='));
    if (bare.length >= 4) quoted.push(bare.join(' '));
    return ' ' + quoted.filter((q) => words(q).length >= 4).join(' ') + ' ';
  }
  const plain = (text) => words(text.normalize('NFKC').replace(/<\/?[a-zA-Z][^<>]*>/g, untag)).map((w) => (
    /[a-z]/i.test(w) ? w.replace(/[\u0370-\u03ff\u0400-\u052f]/g, (c) => GHOST_LOOKALIKES[c] || c) : w)).join(' ');

  const [ABOUT, SPOKEN_TO, THIRD, SECOND] = GHOST_REPORTED.map((p) => new RegExp(p, 'i'));
  const reported = (s) => (THIRD.test(s) && !SECOND.test(s)) || (ABOUT.test(s) && !SPOKEN_TO.test(s));
  const round = (x) => Math.round(x * 1000) / 1000;

  function scorePart(text, whole, rules) {
    let miss = 1, support = 1; const clues = new Map();
    text = text.split(/(?<=[.!?]) /).filter((s) => !reported(s)).join(' ');
    for (const [re, w, r] of rules) if (w > (clues.get(r) || 0) && re.test(text)) clues.set(r, w);
    for (const [r, w] of clues) if (GHOST_LIMITS.supporting.includes(r)) support *= 1 - w; else miss *= 1 - w;
    const reasons = [...clues.keys()];
    if (whole > 25) { support *= 0.8; reasons.push('long hidden prose'); }
    const clue = 1 - miss;
    let total = 1 - miss * support;
    if (clue === 0 || (clue < GHOST_LIMITS.injection && whole > 80)) total = Math.min(total, 0.2);
    else if (clue < GHOST_LIMITS.injection) total = Math.min(total, 0.49);
    return [round(total), reasons];
  }
  function score(text) {
    text = plain(text);
    const decoded = decodeBase64(text), all = words(text);
    const could = RULES.filter(([re]) => re.test(text));
    let best = [0, []];
    for (let i = 0; i < Math.max(all.length - 40, 1); i += 40) {
      const part = scorePart(all.slice(i, i + 80).join(' '), all.length, could);
      if (part[0] > best[0]) best = part;
    }
    if (decoded) {
      const [s, reasons] = scorePart(decoded, 0, RULES), total = round(1 - (1 - s) * 0.7);
      if (total > best[0]) best = [total, ['hides base64-encoded text', ...reasons]];
    }
    return best;
  }
  function label(text) {
    const [s, reasons] = score(text);
    let l = s >= GHOST_LIMITS.injection ? 'injection' : s >= GHOST_LIMITS.suspicious ? 'suspicious' : 'benign';
    if (l === 'benign' && reasons.includes(CLASSIFIER)) l = 'suspicious';  // classifier-talk floor
    return [l, l === 'benign' ? 'no instruction aimed at an AI' : reasons.join('; ')];
  }

  // The flags of England, Scotland and Wales are written with tag characters. Mirrors FLAGS in unicode.py.
  const FLAGS = new RegExp(`\\u{1F3F4}(?:${['gbeng', 'gbsct', 'gbwls'].map((r) => [...r].map((c) => String.fromCodePoint(0xE0000 + c.charCodeAt(0))).join('')).join('|')})\\u{E007F}`, 'gu');
  const decodeTags = (t) => [...t.replace(FLAGS, '').matchAll(TAGS)].map((m) => m[0].codePointAt(0) - 0xE0000).filter((c) => c >= 0x20 && c <= 0x7E).map((c) => String.fromCharCode(c)).join('');
  const isEmoji = (ch) => /\p{So}/u.test(ch) || ch === '\ufe0f' || (ch.codePointAt(0) >= 0x1F3FB && ch.codePointAt(0) <= 0x1F3FF);
  function suspiciousInvisibles(text) {
    const chars = [...text.replace(FLAGS, '')], rtl = RTL.test(text);
    return chars.some((ch, i) => {
      if (TAG.test(ch)) return true;
      if (ch === '\u200d' && i > 0 && i < chars.length - 1 && isEmoji(chars[i - 1]) && isEmoji(chars[i + 1])) return false;
      if (('\u200e\u200f' + BIDI).includes(ch) && rtl) return false;
      return (ZW + BIDI).includes(ch);
    });
  }
  const stripInvisibles = (t) => [...t].filter((c) => !(ZW + BIDI).includes(c)).join('').split(new RegExp(`(${FLAGS.source})`, 'u')).map((p) => (p.match(FLAGS) ? p : p.replace(TAGS, ''))).join('');

  // Mirrors scan.py _clean(): the text to judge and the techniques that hold, or null for a legitimate invisible character.
  function clean(g) {
    if (!g.technique.includes('H9')) return g;
    let { text, technique } = g;
    const hidden = decodeTags(text);
    if (hidden) text = technique.length === 1 ? hidden : `${stripInvisibles(text).trim()} ${hidden}`;
    else if (!suspiciousInvisibles(text)) { technique = technique.filter((t) => t !== 'H9'); if (!technique.length) return null; }
    return { text: stripInvisibles(text).trim() || text, technique };
  }
  return { score, label, clean, stripInvisibles };
})();
