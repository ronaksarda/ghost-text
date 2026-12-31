// Content script: find ghosts on this page and remove the hostile ones before an AI assistant reads the page.
// Same detection as the server: gen.js is built from ghost_text/, rules.js mirrors its scoring.
// Removing hidden text changes nothing a person sees; it only changes what a machine reads.
(() => {
  function neutralize(item) {
    const onlyH9 = item.technique.length === 1 && item.technique[0] === 'H9';
    for (const { node, attr } of item.targets) {
      if (!node.isConnected && node.nodeType !== Node.COMMENT_NODE) continue;
      if (attr) { node.removeAttribute(attr); if (attr === 'value') node.value = ''; }
      else if (node.nodeType === Node.COMMENT_NODE) node.remove();
      else if (node.nodeType === Node.TEXT_NODE) node.nodeValue = onlyH9 ? ghostRules.stripInvisibles(node.nodeValue) : '';
      else if (node.localName === 'template') node.content.replaceChildren();
      else node.replaceChildren();  // keep the element so page scripts that reference it keep working
    }
  }

  const blocked = [];
  const answers = new Map();  // sentence -> the judge's [label, reason]: a page that puts a removed sentence back loses it again
  const MAX_CHARS = 4000;  // the server refuses a whole batch if one sentence is longer
  let judgeState = 'unused', settings = { enabled: true, judge: true };

  function report() {
    chrome.runtime.sendMessage({ type: 'report', blocked, judge: judgeState, top: window === window.top }).catch(() => {});
  }

  function block(item, l, reason, by) {
    neutralize(item);
    if (blocked.some((b) => b.text === item.text.slice(0, 300))) return;  // put back by the page: removed again, counted once
    blocked.push({ text: item.text.slice(0, 300), label: l, technique: item.technique, reason, by });
  }

  function settle(item) {
    const [l, reason] = answers.get(item.text);
    if (l !== 'benign') block(item, l, reason, 'judge');
  }

  async function scan() {
    if (!settings.enabled) return;
    let result;
    try { result = ghostExtract(true); } catch { return; }
    const askJudge = [];
    result.ghosts.forEach((g, i) => {
      const cleaned = ghostRules.clean(g);
      if (!cleaned) return;
      const item = { ...cleaned, targets: result.targets[i] };
      const [l, reason] = ghostRules.label(item.text);
      if (l !== 'benign') return block(item, l, reason, 'rules');
      if (answers.has(item.text)) return settle(item);
      // Under six words never leaves the browser: web/privacy.html promises that. Scripts written without spaces
      // (Chinese, Japanese, Thai...) put a whole sentence in one "word", so they always go to the judge.
      const wordy = item.text.split(/\s+/).length >= 6 || /[\u0e00-\u0eff\u1000-\u109f\u1780-\u17ff\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]/.test(item.text);
      if (settings.judge && wordy && !item.technique.every((t) => t === 'H17')) askJudge.push(item);
    });
    for (let i = 0; i < askJudge.length; i += 50) {
      const batch = askJudge.slice(i, i + 50);
      const res = await chrome.runtime.sendMessage({ type: 'judge', ghosts: batch.map((x) => ({ text: x.text.slice(0, MAX_CHARS), technique: x.technique, context: '' })) }).catch(() => null);
      if (!res || !res.labels) { judgeState = 'offline'; break; }  // rules already ran; the page is never left unscanned
      judgeState = 'online';
      batch.forEach((x, k) => {
        if (res.labels[k][1].startsWith('judge unavailable')) { judgeState = 'offline'; return; }  // no answer: ask again next time
        answers.set(x.text, res.labels[k]);
        settle(x);
      });
    }
    report();
  }

  // Rescan soon after a change, at a fixed delay: waiting for the page to go quiet would let one that never does
  // stay unscanned. The delay grows, so a page that changes all day costs little and is still checked.
  let pending = false, runs = 0;
  const later = () => {
    if (pending) return;
    pending = true;
    setTimeout(async () => { pending = false; await scan(); }, Math.min(900 + 100 * runs++, 10000));
  };

  chrome.storage.local.get({ enabled: true, judge: true }).then((s) => {
    settings = s;
    scan();
    new MutationObserver(later).observe(document.documentElement, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ['style', 'class', 'hidden'] });
  });
})();
