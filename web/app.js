/* ============================================================
   Windows AI助手 - 前端逻辑（原生 JS，无第三方依赖）
   ============================================================ */
(function () {
  'use strict';

  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.from(document.querySelectorAll(sel));
  const desktop = !!(window.itexeDesktop && window.chrome && window.chrome.webview);
  const nativePost = (type, extra) => { if (desktop) window.chrome.webview.postMessage({ type, ...(extra || {}) }); };
  const webTokenMeta = document.querySelector('meta[name="itexe-web-token"]');
  const webToken = webTokenMeta ? String(webTokenMeta.getAttribute('content') || '') : '';
  const authHeaders = (extra) => Object.assign(webToken ? { 'X-ITEXE-Token': webToken } : {}, extra || {});

  const state = {
    status: null,
    config: null,
    modules: [],
    activeCat: '全部',
    checkRunning: {},
    checkLast: {},
    checkSummary: null,
    checkCollapsed: false,
    reportFormat: 'md',
    sshTransfer: null,
    fixes: [],
    lastFixesJson: '',
    lastFixRevision: '',
    fixStatusMap: {},
    devices: [],
    groups: [],
    activeDeviceId: 'local',
    lastDevicesJson: '',
    deviceSearch: '',
    deviceGroupFilter: 'all',
    groupPickDeviceId: '',
    groupRenameId: '',
    attachedFiles: [],
    attaching: 0,
    busy: false,
    rpTab: 'fixes',
    hideThinking: false,
    deviceRefreshing: null,
    prefs: {},
    chatRequestId: '',
    lastChatDevice: '',
    cmdHistory: [],
    cmdHistPos: 0,
    cmdRunning: false,
    cmdRequestId: '',
    auditEntries: [],
    auditTotal: 0,
    auditHasMore: false,
    auditAutoTimer: null,
    opsQuery: '',
    opsStatus: 'all',
    maintBusy: false,
    remoteCmdConfirmed: new Set(),
  };
  let remoteCmdResolver = null;

  const SUGGESTIONS = ['电脑突然没声音了', '触摸板突然用不了', '连不上网 / 打不开网页', 'C 盘快满了怎么清理', '电脑最近很卡'];
  let activeRequests = 0;
  let chatHistorySeq = 0;
  const syncWorkState = () => nativePost('busy', { busy: state.busy || activeRequests > 0 });

  /* ------------------------------------------------------------ 基础工具 */
  function esc(s) {
    return String(s === null || s === undefined ? '' : s).replace(/[&<>"']/g, (c) => (
      { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]
    ));
  }

  async function api(path, opts) {
    opts = opts || {};
    const init = { method: opts.method || 'GET', headers: authHeaders() };
    if (opts.body !== undefined) {
      init.headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(opts.body);
    }
    const tracksWork = init.method === 'POST' && /^\/api\/(checks\/|fixes\/|command$|config\/test$|attachment\/parse$)/.test(path);
    if (tracksWork) { activeRequests += 1; syncWorkState(); }
    try {
      const res = await fetch(path, init);
      let data = null;
      try { data = await res.json(); } catch (e) { data = null; }
      if (!res.ok) {
        const err = new Error((data && (data.error || data.message)) || ('HTTP ' + res.status));
        if (data && data.kind) err.kind = data.kind;
        if (data && data.code) err.code = data.code;
        if (data && data.requires_confirm) err.requires_confirm = true;
        err.data = data || null;
        throw err;
      }
      return data;
    } finally {
      if (tracksWork) { activeRequests -= 1; syncWorkState(); }
    }
  }

  function saveUi(patch) {
    Object.assign(state.prefs, patch);
    api('/api/ui-state', { method: 'PUT', body: patch }).catch(() => {});
  }

  /* ------------------------------------------------------------
     统一设计规范运行时辅助（与 app/design_tokens.json 保持同步）
     ------------------------------------------------------------ */
  const MOTION_MS = { fast: 150, base: 180, slow: 200 };
  const reducedMotionQuery = (window.matchMedia) ? window.matchMedia('(prefers-reduced-motion: reduce)') : null;
  function prefersReducedMotion() { return !!(reducedMotionQuery && reducedMotionQuery.matches); }
  function motionMs(kind) { return prefersReducedMotion() ? 0 : (MOTION_MS[kind] || MOTION_MS.base); }
  function ico(name, cls) {
    return '<svg class="ico' + (cls ? ' ' + cls : '') + '" aria-hidden="true"><use href="#i-' + esc(name) + '"/></svg>';
  }
  function docIcon(name) {
    const ext = String(name || '').toLowerCase().match(/\.[a-z0-9]+$/);
    const e = ext ? ext[0] : '';
    const kind = e === '.pdf' ? 'pdf' : (e === '.docx' || e === '.doc' ? 'doc' : (e === '.xlsx' || e === '.xls' || e === '.csv' ? 'sheet' : (e === '.pptx' || e === '.ppt' ? 'slide' : 'file')));
    return '<span class="doc-ico">' + ico(kind) + '</span>';
  }
  function reasonHeadHtml(text) {
    return ico('brain') + '<span>' + esc(text) + '</span>';
  }
  function setReasonHead(el, text) {
    if (!el) return;
    el.innerHTML = reasonHeadHtml(text);
  }
  function animateTabPanel(el) {
    if (!el || el.classList.contains('hidden') || prefersReducedMotion()) return;
    el.classList.remove('ds-tab-enter');
    void el.offsetWidth;
    el.classList.add('ds-tab-enter');
    const done = () => el.classList.remove('ds-tab-enter');
    el.addEventListener('animationend', done, { once: true });
    setTimeout(done, motionMs('base') + 80);
  }

  /* 统一滚动跟随：所有页面只在“位于底部”时自动跟随，用户上滚 / 拖动滚动条 / 触摸后暂停并保持阅读位置 */
  const scrollFollowState = new WeakMap();
  function scrollGap(el) { return el ? (el.scrollHeight - el.scrollTop - el.clientHeight) : 0; }
  function scrollAtBottom(el, threshold) {
    if (!el) return true;
    const limit = (threshold === undefined || threshold === null) ? 48 : threshold;
    return scrollGap(el) <= limit;
  }
  function bindScrollFollow(el, threshold) {
    if (!el) return null;
    const th = (threshold === undefined || threshold === null) ? 48 : threshold;
    let st = scrollFollowState.get(el);
    if (st) { st.threshold = th; return st; }
    st = { pinned: true, userScrolling: false, threshold: th, frame: 0 };
    scrollFollowState.set(el, st);
    const atBottom = () => scrollAtBottom(el, st.threshold);
    const canScroll = () => el.scrollHeight > el.clientHeight + 1;
    el.addEventListener('scroll', () => {
      const bottom = atBottom();
      if (st.userScrolling && !bottom) { st.pinned = false; return; }
      if (bottom) st.pinned = true;
    }, { passive: true });
    el.addEventListener('wheel', (e) => {
      if (e.deltaY < 0) { if (canScroll()) st.pinned = false; }
      else if (e.deltaY > 0 && atBottom()) st.pinned = true;
    }, { passive: true });
    el.addEventListener('pointerdown', (e) => {
      if (e.pointerType === 'touch' || e.target === el) st.userScrolling = true;
    }, true);
    const endUserScroll = () => { st.userScrolling = false; };
    window.addEventListener('pointerup', endUserScroll, true);
    window.addEventListener('pointercancel', endUserScroll, true);
    el.addEventListener('touchstart', () => { st.userScrolling = true; }, { passive: true });
    el.addEventListener('touchend', endUserScroll, { passive: true });
    el.addEventListener('touchcancel', endUserScroll, { passive: true });
    el.addEventListener('keydown', (e) => {
      if (e.key === 'ArrowUp' || e.key === 'PageUp' || e.key === 'Home') {
        if (canScroll()) st.pinned = false;
      } else if (e.key === 'ArrowDown' || e.key === 'PageDown' || e.key === 'End') {
        if (atBottom()) st.pinned = true;
      }
    });
    return st;
  }
  function scrollFollowPinned(el) {
    const st = scrollFollowState.get(el);
    return st ? st.pinned : true;
  }
  function setScrollFollowPinned(el, pinned) {
    if (!el) return;
    const st = bindScrollFollow(el);
    if (st) { st.pinned = !!pinned; st.userScrolling = false; }
  }
  function resetScrollFollow(el) {
    if (!el) return;
    const st = bindScrollFollow(el);
    if (st) { st.pinned = true; st.userScrolling = false; }
  }
  function scrollFollowStick(el, force, threshold) {
    if (!el) return;
    const st = bindScrollFollow(el, threshold);
    if (!st) return;
    if (force === true) { st.pinned = true; st.userScrolling = false; }
    if (!st.pinned) return;
    if (st.frame) return;
    st.frame = requestAnimationFrame(() => {
      st.frame = 0;
      if (!st.pinned) return;
      el.scrollTop = el.scrollHeight;
    });
  }

  /* ------------------------------------------------------------ 界面主题（默认 / 黑夜主题 / 护眼 / 墨水） */
  const THEME_LABELS = { default: '默认', night: '黑夜主题', eye: '护眼', ink: '墨水' };
  const THEME_NAMES = { default: '默认主题', night: '黑夜主题', eye: '护眼主题', ink: '墨水主题' };
  let currentTheme = 'default';
  let themeTransitionTimer = 0;

  function themeNormalize(name) {
    const t = String(name || '').trim().toLowerCase();
    return Object.prototype.hasOwnProperty.call(THEME_LABELS, t) ? t : 'default';
  }

  function themeApply(name, persist) {
    const t = themeNormalize(name);
    const root = document.documentElement;
    const changing = root.getAttribute('data-theme') !== t;
    if (changing && !prefersReducedMotion()) {
      root.classList.add('ds-theme-transition');
      clearTimeout(themeTransitionTimer);
      themeTransitionTimer = setTimeout(() => root.classList.remove('ds-theme-transition'), motionMs('slow') + 20);
    }
    currentTheme = t;
    root.setAttribute('data-theme', t);
    root.setAttribute('data-theme-name', t);
    const label = $('#themeLabel');
    if (label) label.textContent = THEME_LABELS[t];
    $$('#themeMenu .theme-item').forEach((b) => {
      const on = b.getAttribute('data-theme') === t;
      b.classList.toggle('active', on);
      b.setAttribute('aria-checked', on ? 'true' : 'false');
    });
    const btn = $('#btnTheme');
    if (btn) {
      btn.title = '切换界面主题（当前：' + THEME_NAMES[t] + '）';
      btn.setAttribute('aria-expanded', 'false');
    }
    try { localStorage.setItem('itexe_theme', t); } catch (e) { /* ignore */ }
    if (persist) saveUi({ theme: t });
  }

  function themeMenuClose() {
    const menu = $('#themeMenu');
    if (menu) menu.classList.add('hidden');
    const btn = $('#btnTheme');
    if (btn) btn.setAttribute('aria-expanded', 'false');
  }

  function themeMenuToggle() {
    const menu = $('#themeMenu');
    if (!menu) return;
    const show = menu.classList.contains('hidden');
    menu.classList.toggle('hidden', !show);
    const btn = $('#btnTheme');
    if (btn) btn.setAttribute('aria-expanded', show ? 'true' : 'false');
  }

  /* 界面密度（v3.0.58 第 13 项）：舒适（默认）/ 紧凑，与主题菜单同处切换并持久化 */
  const DENSITY_LABELS = { comfortable: '舒适密度', compact: '紧凑密度' };

  function densityNormalize(name) {
    const d = String(name || '').trim().toLowerCase();
    return Object.prototype.hasOwnProperty.call(DENSITY_LABELS, d) ? d : 'comfortable';
  }

  function densityApply(name, persist) {
    const d = densityNormalize(name);
    document.documentElement.setAttribute('data-density', d);
    $$('#themeMenu .density-item').forEach((b) => {
      const on = b.getAttribute('data-density') === d;
      b.classList.toggle('active', on);
      b.setAttribute('aria-checked', on ? 'true' : 'false');
    });
    try { localStorage.setItem('itexe_density', d); } catch (e) { /* ignore */ }
    if (persist) saveUi({ density: d });
  }

  const originalImages = new Map();
  let previewUrl = '';
  let previewSource = '';
  let previewGeneration = 0;
  let thumbnailQueue = Promise.resolve();

  function originalImageUrl(blob) {
    const url = URL.createObjectURL(blob);
    originalImages.set(url, blob);
    return url;
  }

  async function previewImage(src, thumbnail) {
    closeImagePreview();
    previewSource = src;
    const generation = previewGeneration;
    const blob = originalImages.get(src);
    const img = $('#imagePreview img');
    img.src = thumbnail || src;
    $('#imagePreview').classList.remove('hidden');
    if (!blob) return;
    // The modal displays a viewport-sized image, so decode only the pixels it can show.
    const url = await thumbnailUrl(blob, src, Math.max(1, window.innerWidth - 72), Math.max(1, window.innerHeight - 72));
    if (generation !== previewGeneration) {
      if (url !== src) releaseImageUrl(url);
      return;
    }
    if (url !== src) previewUrl = url;
    img.src = url;
    $('#showOriginalImage').classList.toggle('hidden', url === src);
  }

  function closeImagePreview() {
    previewGeneration += 1;
    previewSource = '';
    $('#imagePreview').classList.add('hidden');
    $('#showOriginalImage').classList.add('hidden');
    $('#imagePreview img').removeAttribute('src');
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    previewUrl = '';
  }

  function showOriginalImage() {
    const blob = originalImages.get(previewSource);
    if (!blob) return;
    previewGeneration += 1;
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    previewUrl = URL.createObjectURL(blob);
    $('#imagePreview img').src = previewUrl;
    $('#showOriginalImage').classList.add('hidden');
  }

  function releaseImageUrl(url) {
    if (url && url.startsWith('blob:')) {
      originalImages.delete(url);
      URL.revokeObjectURL(url);
    }
  }

  function imageBlob(data) {
    const header = /^data:(image\/[^;,]+);base64,/i.exec(data);
    if (!header) return null;
    try {
      const payload = data.slice(header[0].length);
      const bytes = typeof Uint8Array.fromBase64 === 'function'
        ? Uint8Array.fromBase64(payload) : Uint8Array.from(atob(payload), c => c.charCodeAt(0));
      return new Blob([bytes], { type: header[1] });
    } catch (e) { return null; }
  }

  async function staticPngSize(blob) {
    // APNG's animation control chunk precedes the first image data chunk.
    // Leave animated and unusual PNGs intact.
    const view = new DataView(await blob.slice(0, 65536).arrayBuffer());
    if (view.byteLength < 33 || view.getUint32(0) !== 0x89504e47 || view.getUint32(4) !== 0x0d0a1a0a) return null;
    for (let offset = 8; offset + 12 <= view.byteLength;) {
      const length = view.getUint32(offset);
      const type = view.getUint32(offset + 4);
      if (type === 0x6163544c) return null;
      if (type === 0x49444154) return { width: view.getUint32(16), height: view.getUint32(20) };
      offset += 12 + length;
    }
    return null;
  }

  async function makeThumbnail(blob, source, maxWidth, maxHeight) {
    let bitmap = null;
    let canvas = null;
    try {
      const type = blob.type.toLowerCase();
      let size;
      if (type === 'image/png') {
        size = await staticPngSize(blob);
        if (!size) return source;
      } else if (type === 'image/jpeg' || type === 'image/bmp') {
        bitmap = await createImageBitmap(blob);
        size = bitmap;
      } else return source;
      const scale = Math.min(1, maxWidth / size.width, maxHeight / size.height);
      if (!(scale < 1) || scale <= 0) return source;
      const width = Math.max(1, Math.round(size.width * scale));
      const height = Math.max(1, Math.round(size.height * scale));
      if (!bitmap) bitmap = await createImageBitmap(blob, { resizeWidth: width, resizeHeight: height, resizeQuality: 'high' });
      canvas = document.createElement('canvas');
      canvas.width = width;
      canvas.height = height;
      const context = canvas.getContext('2d', { willReadFrequently: true });
      context.imageSmoothingQuality = 'high';
      context.drawImage(bitmap, 0, 0, width, height);
      bitmap.close();
      bitmap = null;
      const thumbnail = await new Promise(resolve => canvas.toBlob(resolve, type === 'image/jpeg' ? 'image/jpeg' : 'image/png', 0.95));
      return thumbnail ? URL.createObjectURL(thumbnail) : source;
    } catch (e) { return source; }
    finally {
      if (bitmap) bitmap.close();
      if (canvas) canvas.width = canvas.height = 0;
    }
  }

  function thumbnailUrl(blob, source, maxWidth, maxHeight) {
    // Large decodes are serialized so several attachments cannot allocate full bitmaps together.
    const pixelRatio = Math.min(2, Math.max(1, window.devicePixelRatio || 1));
    const next = thumbnailQueue.then(() => makeThumbnail(blob, source, Math.ceil(maxWidth * pixelRatio), Math.ceil(maxHeight * pixelRatio)));
    thumbnailQueue = next.then(() => {}, () => {});
    return next;
  }

  let toastTimer = null;
  function toast(msg, ms, kind) {
    const el = $('#toast');
    if (!el) return;
    el.textContent = msg;
    if (kind) el.setAttribute('data-kind', kind); else el.removeAttribute('data-kind');
    el.classList.remove('hidden');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.add('hidden'), ms || 2800);
  }
  function toastOk(msg, ms) { toast(msg, ms, 'success'); }
  function toastErr(msg, ms) { toast(msg, ms, 'error'); }

  /* 开发者信息弹窗（双击绿底 AI 图标弹出；v3.0.57 同时显示版本号） */
  function devInfoSetVersion(ver) {
    const el = $('#devInfoVersion');
    if (!el) return;
    const v = String(ver || '').trim().replace(/^v/i, '');
    if (v) el.textContent = 'v' + v;
  }
  function showDeveloperInfo() {
    const modal = $('#devInfoModal');
    if (modal) modal.classList.remove('hidden');
    const cur = state.status && state.status.version;
    if (cur) devInfoSetVersion(cur);
    else {
      api('/api/meta').then((r) => { if (r && r.version) devInfoSetVersion(r.version); }).catch(() => {});
    }
  }
  function closeDeveloperInfo() {
    const modal = $('#devInfoModal');
    if (modal) modal.classList.add('hidden');
  }

  function fmtTime(s) {
    if (!s) return '—';
    return String(s).length >= 16 ? String(s).slice(5, 16) : String(s);
  }

  /* ============================================================
     Markdown 渲染（先转义 HTML，再解析，确保安全）
     ============================================================ */
  function inlineMd(text) {
    let s = esc(text);
    const codes = [];
    s = s.replace(/`([^`]+)`/g, (m, c) => { codes.push(c); return '\u0001' + (codes.length - 1) + '\u0001'; });
    s = s.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
    s = s.replace(/(^|[^*\w])\*([^*\n]+)\*(?!\*)/g, '$1<em>$2</em>');
    s = s.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
    s = s.replace(/\u0001(\d+)\u0001/g, (m, i) => '<code>' + codes[+i] + '</code>');
    return s;
  }

  function isTableSep(ln) {
    return /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$/.test(ln);
  }

  function splitRow(ln) {
    let t = ln.trim();
    if (t.startsWith('|')) t = t.slice(1);
    if (t.endsWith('|')) t = t.slice(0, -1);
    return t.split('|').map((c) => c.trim());
  }

  function isBlockStart(lines, i) {
    const ln = lines[i];
    if (/^\s*```/.test(ln)) return true;
    if (/^#{1,6}\s+/.test(ln)) return true;
    if (/^\s*>\s?/.test(ln)) return true;
    if (/^\s*([-*+]|\d+[.)])\s+/.test(ln)) return true;
    if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(ln)) return true;
    if (ln.includes('|') && i + 1 < lines.length && isTableSep(lines[i + 1])) return true;
    return false;
  }

  function mdToHtml(md) {
    if (!md) return '';
    const lines = String(md).replace(/\r\n/g, '\n').split('\n');
    const out = [];
    let i = 0;
    while (i < lines.length) {
      const line = lines[i];

      // 代码块（附「复制」按钮，复制命令更顺手）
      if (/^\s*```/.test(line)) {
        const buf = [];
        const lang = String(line || '').replace(/^\s*```/, '').trim();
        i++;
        while (i < lines.length && !/^\s*```/.test(lines[i])) { buf.push(lines[i]); i++; }
        i++;
        out.push('<div class="code-wrap"><button type="button" class="code-copy" data-copy-code title="复制代码块内容">复制</button>' +
          '<pre><code' + (lang ? ' class="lang-' + esc(lang) + '"' : '') + '>' + esc(buf.join('\n')) + '</code></pre></div>');
        continue;
      }

      // 表格
      if (line.includes('|') && i + 1 < lines.length && isTableSep(lines[i + 1])) {
        const headers = splitRow(line);
        i += 2;
        const rows = [];
        while (i < lines.length && lines[i].trim() !== '' && lines[i].includes('|')) {
          rows.push(splitRow(lines[i]));
          i++;
        }
        let html = '<div class="md-table-wrap"><table><thead><tr>' +
          headers.map((h) => '<th>' + inlineMd(h) + '</th>').join('') +
          '</tr></thead><tbody>';
        for (const r of rows) {
          html += '<tr>' + headers.map((_, ci) => '<td>' + inlineMd(r[ci] !== undefined ? r[ci] : '') + '</td>').join('') + '</tr>';
        }
        html += '</tbody></table></div>';
        out.push(html);
        continue;
      }

      // 标题
      const hm = line.match(/^(#{1,6})\s+(.*)$/);
      if (hm) {
        const lvl = hm[1].length;
        out.push('<h' + lvl + '>' + inlineMd(hm[2]) + '</h' + lvl + '>');
        i++;
        continue;
      }

      // 分隔线
      if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) { out.push('<hr>'); i++; continue; }

      // 引用
      if (/^\s*>\s?/.test(line)) {
        const buf = [];
        while (i < lines.length && /^\s*>\s?/.test(lines[i])) { buf.push(lines[i].replace(/^\s*>\s?/, '')); i++; }
        out.push('<blockquote>' + buf.map(inlineMd).join('<br>') + '</blockquote>');
        continue;
      }

      // 列表
      if (/^\s*([-*+]|\d+[.)])\s+/.test(line)) {
        const ordered = /^\s*\d+[.)]\s+/.test(line);
        const items = [];
        while (i < lines.length && /^\s*([-*+]|\d+[.)])\s+/.test(lines[i])) {
          items.push(lines[i].replace(/^\s*([-*+]|\d+[.)])\s+/, ''));
          i++;
        }
        const tag = ordered ? 'ol' : 'ul';
        out.push('<' + tag + '>' + items.map((t) => '<li>' + inlineMd(t) + '</li>').join('') + '</' + tag + '>');
        continue;
      }

      // 空行
      if (!line.trim()) { i++; continue; }

      // 段落
      const buf = [line];
      i++;
      while (i < lines.length && lines[i].trim() !== '' && !isBlockStart(lines, i)) { buf.push(lines[i]); i++; }
      out.push('<p>' + buf.map(inlineMd).join('<br>') + '</p>');
    }
    return out.join('\n');
  }

  /* ============================================================
     状态 / 配置渲染
     ============================================================ */
  function shortOs(osStr) {
    const m = String(osStr || '').match(/Windows-(\d+)/);
    if (m) return 'Windows ' + m[1];
    const c = compactOs(osStr);
    return c || 'Windows';
  }

  // 远程协助端返回的系统名如 "Microsoft Windows 11 家庭版 中文版（10.0.26200）" → 去掉前缀与括号版本
  function compactOs(osStr) {
    return String(osStr || '').replace(/^Microsoft\s+/i, '').replace(/[（(].*$/, '').trim();
  }

  function applyStatus(st) {
    state.status = st;
    if (st && st.version) devInfoSetVersion(st.version);
    renderDevices();
    updateTopbarDevice();
  }

  /* ============================================================
     设备选择（本机 / 远程其他电脑）
     ============================================================ */
  function localDeviceInfo() {
    const st = state.status || {};
    return {
      id: 'local', local: true, hostname: st.hostname || '本机', os: shortOs(st.os || ''),
      user: st.user || '', elevated: !!st.is_admin, online: true, busy: false,
    };
  }

  function activeDevice() {
    if (state.activeDeviceId === 'local') return null;
    return state.devices.find((d) => d.id === state.activeDeviceId) || null;
  }

  function activeDeviceIdForApi() {
    return activeDevice() ? state.activeDeviceId : 'local';
  }

  function deviceStateKey(d) {
    if (!d) return 'online';
    if (d.busy) return 'busy';
    if (d.disconnected) return 'disconnected';
    if (d.online === false) {
      if (d.error_kind === 'auth') return 'auth';
      if (d.error_kind === 'pair_denied') return 'pair_denied';
      return 'offline';
    }
    return 'online';
  }

  function deviceCodeHint(d) {
    if (!d) return '';
    if (d.code_type === 'mac') return '此配对码是对应的MAC地址' + (d.code_mac ? '（' + d.code_mac + '）' : '');
    if (d.code_type === 'random') return '此配对码是随机生成';
    return '';
  }

  // v3.0.58 第 1 项：设备卡片传输加密状态（取最近一次成功连接的协商协议）
  function deviceTransportLabel(d) {
    const t = String((d && d.transport) || '').toLowerCase();
    if (t === 'v4') return '加密 v4';
    if (t === 'v3') return '加密 v3';
    if (t === 'v2') return '未加密 v2';
    return '';
  }

  function deviceMatches(d, q) {
    const s = String(q || '').trim().toLowerCase();
    if (!s) return true;
    const ctype = (d && d.code_type) || '';
    const mac = String(d.code_mac || '');
    const parts = [
      d.name, d.host, d.port, d.hostname, d.os, d.user, d.group_name, mac, mac.replace(/:/g, ''), d.id,
      d.transport, deviceTransportLabel(d),
      deviceCodeHint(d), ctype, ctype === 'mac' ? 'mac' : '', ctype === 'random' ? '随机' : '',
    ];
    const hay = parts.filter((x) => x !== undefined && x !== null && x !== '').join(' ').toLowerCase();
    return s.split(/\s+/).every((tok) => hay.indexOf(tok) >= 0);
  }

  function filteredRemoteDevices() {
    return state.devices.filter((d) => {
      if (state.deviceGroupFilter !== 'all' && String(d.group_id || '') !== state.deviceGroupFilter) return false;
      return deviceMatches(d, state.deviceSearch);
    });
  }

  function localDeviceVisible() {
    if (state.deviceGroupFilter !== 'all') return false;
    const local = localDeviceInfo();
    return deviceMatches({
      id: 'local', name: '本机自助', host: local.hostname, hostname: local.hostname,
      os: local.os, user: local.user,
    }, state.deviceSearch);
  }

  function syncGroupFilterSelect() {
    const sel = $('#deviceGroupFilter');
    if (!sel) return;
    const counts = {};
    state.devices.forEach((d) => {
      const gid = String(d.group_id || '');
      counts[gid] = (counts[gid] || 0) + 1;
    });
    const opts = [['all', '全部分组'], ['', '未分组 (' + (counts[''] || 0) + ')']];
    (state.groups || []).forEach((g) => {
      const gid = String(g.id || '');
      opts.push([gid, String(g.name || '') + ' (' + (counts[gid] || 0) + ')']);
    });
    if (state.deviceGroupFilter !== 'all' && !opts.some((o) => o[0] === state.deviceGroupFilter)) {
      state.deviceGroupFilter = 'all';
    }
    sel.innerHTML = opts.map((o) => '<option value="' + esc(o[0]) + '">' + esc(o[1]) + '</option>').join('');
    sel.value = state.deviceGroupFilter;
  }

  function renderDevices() {
    const box = $('#deviceList');
    if (!box) return;
    syncGroupFilterSelect();
    const local = localDeviceInfo();
    const activeId = state.activeDeviceId;
    const showLocal = localDeviceVisible();
    const visible = filteredRemoteDevices();
    let html = '';
    if (showLocal) {
      html +=
        '<div class="device-card' + (activeId === 'local' ? ' active' : '') + '" data-device="local" title="本机自助：排查和修复当前这台电脑">' +
          '<div class="device-row"><span class="dot green"></span><strong>本机自助</strong><span class="device-tag online">当前本机</span></div>' +
          '<div class="device-host">' + esc(local.hostname) + '</div>' +
          '<div class="device-meta">' + esc(local.os) + ' · ' + (local.elevated ? '管理员' : '标准用户') + '</div>' +
        '</div>';
    }
    for (const d of visible) {
      const key = deviceStateKey(d);
      const dotCls = { online: 'green', busy: 'blue', offline: 'red', auth: 'red', pair_denied: 'red', disconnected: 'amber' }[key] || 'gray';
      const stateText = { online: '在线', busy: '执行中…', offline: '离线', auth: '配对码已变更', pair_denied: '对方已移除信任', disconnected: '已断开' }[key] || '离线';
      const hint = {
        offline: '协助端未运行或网络不可达',
        auth: '点「重连」更新配对信息',
        pair_denied: '对方在客户端「信任管理」中移除了本机信任 · 需对方恢复允许后点「重连」',
        disconnected: '已停止连接 · 点「重连」恢复',
      }[key] || '';
      const reconnectable = (key === 'offline' || key === 'auth' || key === 'pair_denied' || key === 'disconnected');
      const codeHint = deviceCodeHint(d);
      const meta = compactOs(d.os) + ' · ' + (d.elevated ? '管理员' : '标准用户');
      const groupTag = d.group_name
        ? '<span class="device-group-tag" title="分组：' + esc(d.group_name) + '">分组：' + esc(d.group_name) + '</span>'
        : '';
      const transportLabel = deviceTransportLabel(d);
      const transportTag = transportLabel
        ? '<span class="device-tag transport ' + (d.transport === 'v2' ? 'plain' : 'secure') + '" title="最近一次成功连接协商的传输协议">' + esc(transportLabel) + '</span>'
        : '';
      html +=
        '<div class="device-card remote state-' + key + (activeId === d.id ? ' active' : '') + '" data-device="' + esc(d.id) + '">' +
          '<div class="device-row"><span class="dot ' + dotCls + '"></span><strong title="' + esc(d.name) + '">' + esc(d.name) + '</strong><span class="device-badges">' + groupTag + transportTag + '<span class="device-tag ' + key + '">' + stateText + '</span></span></div>' +
          '<div class="device-host" title="局域网直连">' + esc(d.host) + ':' + esc(String(d.port)) + '</div>' +
          '<div class="device-meta" title="' + esc(meta) + '">' + esc(meta) + '</div>' +
          (codeHint ? '<div class="device-code-hint' + (d.code_type === 'mac' ? ' mac' : '') + '" title="配对码来源">' + esc(codeHint) + '</div>' : '') +
          (hint ? '<div class="device-hint ' + key + '">' + hint + '</div>' : '') +
          '<div class="device-actions">' +
            (reconnectable
              ? '<button class="d-act" data-act="reconnect" data-id="' + esc(d.id) + '" title="用已保存的连接信息重新连接这台设备">重连</button>'
              : '<button class="d-act" data-act="disconnect" data-id="' + esc(d.id) + '" title="断开连接（不再自动探测该设备，可随时点「重连」恢复）">断开</button>') +
            '<button class="d-act" data-act="group" data-id="' + esc(d.id) + '" title="把设备加入 / 移出分组">分组</button>' +
            '<button class="d-act" data-act="remove" data-id="' + esc(d.id) + '" title="从设备列表中删除这台设备的记录（不影响对方协助端）">删除</button>' +
          '</div>' +
        '</div>';
    }
    const filtering = !!state.deviceSearch.trim() || state.deviceGroupFilter !== 'all';
    if (!showLocal && !visible.length) {
      html += '<div class="device-empty">' + (filtering ? '没有匹配的设备' : '暂无远程设备') + '</div>';
    }
    box.innerHTML = html;
    const total = (showLocal ? 1 : 0) + visible.length;
    $('#deviceCount').textContent = (filtering ? '匹配 ' + total + ' 台' : total + ' 台');
  }

  function updateTopbarDevice() {
    const dev = activeDevice();
    const st = state.status || {};
    const dot = $('#topDot');
    const ts = $('#topState');
    if (!dev) {
      $('#topHost').textContent = (st.hostname || '本机') + ' · 本机';
      $('#topHost').title = '当前排查对象：本机';
      $('#topOs').textContent = shortOs(st.os) + ' · ' + (st.is_admin ? '管理员' : '标准用户');
      $('#topOs').style.color = '';
      if (dot) dot.className = 'dot green';
      if (ts) { ts.className = 'top-state hidden'; ts.textContent = ''; }
    } else {
      const key = deviceStateKey(dev);
      const suffix = (key === 'offline' || key === 'auth' || key === 'pair_denied')
        ? (key === 'pair_denied' ? ' · 对方已移除信任' : ' · 离线')
        : (key === 'disconnected' ? ' · 已断开' : '');
      $('#topHost').textContent = dev.name + ' · 远程';
      $('#topHost').title = '当前排查对象：远程电脑 ' + dev.host + ':' + dev.port;
      const osEl = $('#topOs');
      osEl.textContent = compactOs(dev.os) + ' · ' + (dev.elevated ? '管理员' : '标准用户') + suffix;
      osEl.style.color = (key === 'offline' || key === 'auth' || key === 'pair_denied') ? 'var(--red-text)' : (key === 'disconnected' ? 'var(--amber-text)' : '');
      if (dot) dot.className = 'dot ' + ({ online: 'green', busy: 'blue', offline: 'red', auth: 'red', pair_denied: 'red', disconnected: 'amber' }[key] || 'gray');
      if (ts) {
        const labels = { online: '在线', busy: '执行中…', offline: '离线 · 重连', auth: '配对码已变更 · 更新', pair_denied: '对方已移除信任 · 重连', disconnected: '已断开 · 重连' };
        ts.textContent = labels[key] || '';
        ts.className = 'top-state state-' + key + ((key === 'offline' || key === 'auth' || key === 'pair_denied' || key === 'disconnected') ? ' clickable' : '');
      }
    }
    const hint = $('#cmdTargetHint');
    if (hint) {
      hint.textContent = dev
        ? ('执行目标：远程电脑 ' + dev.name + '（' + dev.host + ':' + dev.port + '）· 权限：' + (dev.elevated ? '管理员' : '标准用户') + ' · 命令将在对方电脑上执行')
        : ('执行目标：本机 ' + (st.hostname || '') + ' · 权限：' + (st.is_admin ? '管理员' : '标准用户（勾选管理员将弹出 UAC）'));
    }
    const wrap = $('#cmdElevateWrap');
    if (wrap) wrap.classList.toggle('hidden', !!dev);
    const elev = $('#cmdElevate');
    if (elev && dev) elev.checked = false;
  }

  // v3.0.54：每台主机独立的 AI 诊断会话与对话历史——切换主机时重新加载该主机自己的对话
  async function loadChatHistory(deviceId) {
    const did = deviceId || 'local';
    const seq = ++chatHistorySeq;
    try {
      const r = await api('/api/chat/history?limit=200&device_id=' + encodeURIComponent(did));
      if (seq !== chatHistorySeq || state.activeDeviceId !== did || state.busy) return;
      const msgs = r && Array.isArray(r.messages) ? r.messages : [];
      if (msgs.length) restoreChatHistory(r);
      else renderWelcome();
    } catch (e) {
      if (seq !== chatHistorySeq || state.activeDeviceId !== did || state.busy) return;
      renderWelcome();
    }
  }

  function setActiveDevice(id, opts) {
    opts = opts || {};
    if (id !== 'local' && !state.devices.find((d) => d.id === id)) id = 'local';
    if (state.activeDeviceId === id) {
      if (opts.reload && !state.busy) { state.lastChatDevice = id; loadChatHistory(id); }
      return true;
    }
    if (state.busy && !opts.force) {
      toast('当前正在诊断中，请先停止生成或等待完成后再切换主机');
      return false;
    }
    state.activeDeviceId = id;
    try { localStorage.setItem('itexe_active_device', id); } catch (e) { /* ignore */ }
    saveUi({ active_device: id });
    state.lastChatDevice = id;
    renderDevices();
    updateTopbarDevice();
    // 立即清空上一台主机的对话视图，再异步加载新主机的独立历史，避免短暂显示或误用上一台主机内容
    renderWelcome();
    loadChatHistory(id);
    loadCheckSummary();
    return true;
  }

  async function refreshDevices(ping) {
    while (state.deviceRefreshing) await state.deviceRefreshing;
    let release;
    state.deviceRefreshing = new Promise(resolve => { release = resolve; });
    try {
      const r = await api('/api/devices' + (ping ? '?ping=1' : ''));
      const list = (r && r.devices) || [];
      const groups = (r && r.groups) || [];
      const js = JSON.stringify({ devices: list.map(({ last_online_at, ...visible }) => visible), groups: groups });
      if (js === state.lastDevicesJson) { state.devices = list; return; }
      const prev = {};
      state.devices.forEach((d) => { prev[d.id] = d.online; });
      state.devices = list;
      state.groups = groups;
      const liveIds = new Set(list.map((d) => String(d.id || '')));
      Array.from(state.remoteCmdConfirmed).forEach((id) => { if (!liveIds.has(id)) state.remoteCmdConfirmed.delete(id); });
      state.lastDevicesJson = js;
      if (state.activeDeviceId !== 'local' && !list.find((d) => d.id === state.activeDeviceId)) {
        state.activeDeviceId = 'local';
        try { localStorage.setItem('itexe_active_device', 'local'); } catch (e) { /* ignore */ }
        saveUi({ active_device: 'local' });
        state.lastChatDevice = 'local';
        toast('远程设备已不在列表中，已切回本机');
        renderWelcome();
        loadChatHistory('local');
        loadCheckSummary();
      }
      list.forEach((d) => {
        if (d.disconnected) return;
        if (prev[d.id] === false && d.online === true) toast('远程设备「' + d.name + '」已重新上线');
        if (prev[d.id] === true && d.online === false) toast('远程设备「' + d.name + '」已离线，请确认对方协助端仍在运行（可点「重连」重试）', 4200);
      });
      renderDevices();
      updateTopbarDevice();
    } catch (e) { /* 忽略轮询错误 */ }
    finally { state.deviceRefreshing = null; release(); }
  }

  async function reconnectDevice(id) {
    const dev = state.devices.find((d) => d.id === id);
    if (!dev) return;
    toast('正在重连「' + dev.name + '」…', 1600);
    try {
      const r = await api('/api/devices/' + encodeURIComponent(id) + '/reconnect', { method: 'POST', body: {} });
      resetRemoteCmdConfirm(id);
      state.lastDevicesJson = '';
      await refreshDevices(false);
      const switched = setActiveDevice(id, { reload: true });
      toast('已重新连接「' + ((r.device && r.device.name) || dev.name) + '」' +
        (switched ? '，后续排查与修复都将在对方电脑上执行' : ''), 3600);
    } catch (err) {
      state.lastDevicesJson = '';
      await refreshDevices(true);
      const msg = (err && err.message) || String(err);
      if (err && err.kind === 'auth') {
        toast('重连失败：对方协助端的配对码已变更，请点「＋ 连接其他电脑」粘贴对方窗口里的新连接信息', 4600);
      } else if (err && err.kind === 'pair_denied') {
        toast('重连失败：对方已在客户端移除了对本机的信任（' + dev.name + '），需对方在「信任管理」中恢复允许后重试', 4800);
      } else {
        toast('重连失败：' + msg, 4600);
      }
    }
  }

  function requireOnlineDevice() {
    const dev = activeDevice();
    if (!dev) return true;
    if (dev.disconnected) {
      toast('远程设备「' + dev.name + '」已断开连接：请点「重连」恢复连接', 4200);
      return false;
    }
    if (dev.online === false) {
      if (dev.error_kind === 'auth') {
        toast('远程设备「' + dev.name + '」的配对码已变更：请点「重连」或「连接其他电脑」更新配对信息', 4400);
      } else if (dev.error_kind === 'pair_denied') {
        toast('对方已在客户端移除了对本机的信任（' + dev.name + '）：需对方在「信任管理」中恢复允许后点「重连」', 4800);
      } else {
        toast('远程设备「' + dev.name + '」当前离线：请确认对方电脑上的协助脚本仍在运行，或点「重连」重试', 4200);
      }
      return false;
    }
    return true;
  }

  function modelProfileName(p) {
    return String((p && p.name) || '').trim() || String((p && p.model) || '').trim() || '未命名模型';
  }

  function modelProfileLabel(p) {
    let label = modelProfileName(p);
    const raw = String((p && p.base_url) || '').trim();
    let host = '';
    if (raw) {
      try {
        const u = new URL(/^[a-z][a-z0-9+.-]*:\/\//i.test(raw) ? raw : ('http://' + raw));
        host = u.host;
      } catch (e) { host = ''; }
    }
    if (host && host.toLowerCase() !== label.toLowerCase() && !label.toLowerCase().includes(host.toLowerCase())) {
      label += ' — ' + host;
    }
    return label.length > 44 ? (label.slice(0, 43) + '…') : label;
  }

  function activeModelProfile(cfg) {
    const c = cfg || {};
    const models = Array.isArray(c.models) ? c.models : [];
    return models.find((m) => m && m.id === c.active_model_id) || null;
  }

  function modelProfileSub(p) {
    const name = modelProfileName(p);
    const model = String((p && p.model) || '').trim();
    const raw = String((p && p.base_url) || '').trim();
    let host = '';
    if (raw) {
      try { host = new URL(/^[a-z][a-z0-9+.-]*:\/\//i.test(raw) ? raw : ('http://' + raw)).host; } catch (e) { host = ''; }
    }
    const bits = [];
    [model, host].forEach((b) => { if (b && b !== name && bits.indexOf(b) < 0) bits.push(b); });
    const sub = bits.join('  ·  ');
    return sub.length > 56 ? (sub.slice(0, 55) + '…') : sub;
  }

  function renderModelMenu() {
    const box = $('#modelMenu');
    if (!box) return;
    const models = (state.config && Array.isArray(state.config.models)) ? state.config.models : [];
    const activeId = (state.config && state.config.active_model_id) || '';
    let html = '<div class="model-menu-title">切换模型</div>';
    html += models.map((p) => {
      const active = p.id === activeId;
      const sub = modelProfileSub(p);
      return '<button type="button" role="option" aria-selected="' + (active ? 'true' : 'false') +
        '" class="model-menu-item' + (active ? ' active' : '') + '" data-model-id="' + esc(p.id) + '">' +
        '<span class="model-check">' + (active ? '✓' : '') + '</span>' +
        '<span class="model-item-text"><span class="model-item-title">' + esc(modelProfileName(p)) + '</span>' +
        (sub ? '<span class="model-item-sub">' + esc(sub) + '</span>' : '') + '</span></button>';
    }).join('');
    if (models.length) html += '<div class="model-menu-sep"></div>';
    html += '<button type="button" class="model-menu-item model-menu-manage" data-model-action="manage">' +
      '<span class="model-item-text"><span class="model-item-title">管理模型…</span></span></button>';
    box.innerHTML = html;
  }

  function closeModelMenu() {
    const box = $('#modelMenu');
    if (box) box.classList.add('hidden');
    const pill = $('#modelPill');
    if (pill) pill.setAttribute('aria-expanded', 'false');
  }

  function toggleModelMenu() {
    const box = $('#modelMenu');
    if (!box) return;
    renderModelMenu();
    const open = !box.classList.toggle('hidden');
    const pill = $('#modelPill');
    if (pill) pill.setAttribute('aria-expanded', open ? 'true' : 'false');
  }

  async function activateModel(id) {
    closeModelMenu();
    const activeId = (state.config && state.config.active_model_id) || '';
    if (!id || id === activeId) return;
    try {
      const r = await api('/api/config', { method: 'PUT', body: { active_model_id: id } });
      applyConfig(r.config);
      await refreshStatus();
      const active = activeModelProfile(r.config);
      toast('已切换模型：' + modelProfileName(active || {}), 2600);
    } catch (e) {
      toast('切换模型失败：' + (e.message || e), 4200);
    }
  }

  function applyConfig(cfg) {
    state.config = cfg || { llm: {}, models: [], active_model_id: '' };
    const llm = state.config.llm || {};
    const active = activeModelProfile(state.config);
    const pill = $('#modelPill');
    const configured = !!(llm.base_url || '').trim();
    if (configured) {
      pill.textContent = active ? modelProfileName(active) : (llm.model || '未设置模型名');
      pill.title = '点击选择已添加的模型';
      pill.classList.remove('warn');
    } else {
      pill.textContent = '未配置模型接口';
      pill.title = '点击打开模型设置';
      pill.classList.add('warn');
    }
    renderModelMenu();
  }

  async function refreshStatus() {
    try {
      const st = await api('/api/status');
      applyStatus(st);
      if (state.config && state.config.llm) {
        // 同步 base_url_configured，用于发送前校验
        state.config.llm._configured = !!st.base_url_configured;
      }
    } catch (e) { /* ignore */ }
  }

  /* ============================================================
     左栏：一键体检
     ============================================================ */
  function checkScoreClass(score) {
    const n = Number(score || 0);
    return n >= 85 ? 'good' : (n >= 65 ? 'mid' : 'low');
  }

  function updateCheckOverall() {
    const el = $('#checkOverall');
    if (!el) return;
    const sum = state.checkSummary && state.checkSummary.overall;
    if (sum && sum.checked) {
      el.textContent = '已检 ' + sum.checked + '/' + sum.total + ' · 均分 ' + sum.avg_score +
        (sum.issue_count ? (' · 关注 ' + sum.issue_count + ' 项') : ' · 正常');
    } else {
      el.textContent = '只读检查';
    }
  }

  async function loadCheckSummary() {
    try {
      const r = await api('/api/checks/summary?device_id=' + encodeURIComponent(activeDeviceIdForApi()));
      if (!r || !Array.isArray(r.items)) return;
      const map = {};
      r.items.forEach((it) => { if (it && it.id && it.ran) map[it.id] = it; });
      state.checkLast = map;
      state.checkSummary = { overall: r.overall || null, items: r.items };
      renderCheckList();
    } catch (e) { /* 忽略体检摘要读取失败 */ }
  }

  function setCheckCollapsed(collapsed, persist) {
    state.checkCollapsed = !!collapsed;
    if (persist !== false) saveUi({ check_collapsed: state.checkCollapsed });
    renderCheckList();
  }

  function renderCheckList() {
    const list = $('#checkList');
    if (!list) return;
    list.innerHTML = '';
    list.classList.toggle('collapsed', !!state.checkCollapsed);
    const toggle = $('#btnCheckToggle');
    if (toggle) {
      toggle.textContent = state.checkCollapsed ? '展开' : '收起';
      toggle.title = state.checkCollapsed ? '展开体检模块列表' : '收起为体检摘要列表（仅显示名称、健康度与问题数）';
    }
    const mods = state.modules.filter((m) => state.activeCat === '全部' || m.category === state.activeCat);
    for (const m of mods) {
      const btn = document.createElement('button');
      btn.type = 'button';
      const last = state.checkLast && state.checkLast[m.id];
      btn.className = 'check-item' + (state.checkRunning[m.id] ? ' running' : '') + (state.checkCollapsed ? ' summary-only' : '');
      btn.dataset.id = m.id;
      let badge = '';
      if (state.checkRunning[m.id]) {
        badge = '<span class="check-badge running">检测中…</span>';
      } else if (last) {
        const sc = Number(last.score || 0);
        badge = '<span class="check-badge ' + checkScoreClass(sc) + '">' + sc + ' 分' +
          (Number(last.issue_count || 0) ? (' · ' + Number(last.issue_count) + ' 项') : '') + '</span>';
      } else if (state.checkCollapsed) {
        badge = '<span class="check-badge muted">未检测</span>';
      }
      btn.innerHTML = '<span class="check-ico"><svg class="ico"><use href="#i-' + esc(m.icon) + '"/></svg></span>' +
        '<span class="check-text"><span class="check-name">' + esc(m.name) + '</span>' +
        '<div class="check-desc">' + esc(m.desc) + '</div></span>' + badge;
      btn.addEventListener('click', () => runCheck(m.id));
      list.appendChild(btn);
    }
    updateCheckOverall();
  }

  async function runCheck(id) {
    if (state.checkRunning[id]) return;
    const meta = state.modules.find((m) => m.id === id);
    if (!meta) return;
    if (!requireOnlineDevice()) return;
    const dev = activeDevice();
    const where = dev ? ('远程电脑「' + dev.name + '」') : '本机';
    chatHistorySeq++;  // 丢弃尚未返回的历史加载，避免体检卡片被历史恢复覆盖
    switchTab('chat');
    state.checkRunning[id] = true;
    renderCheckList();
    let succeeded = false;

    const card = document.createElement('div');
    card.className = 'check-card loading';
    card.dataset.kind = 'check';
    card.innerHTML = '<span class="spinner"></span><span>正在检测「' + esc(meta.name) + '」，只读采集' + esc(where) + '数据，请稍候…</span>';
    feedAppend(card);

    try {
      const r = await api('/api/checks/' + encodeURIComponent(id) + '/run', {
        method: 'POST', body: { device_id: activeDeviceIdForApi() },
      });
      if (r && r.ok && r.result) {
        card.className = 'check-card';
        card.innerHTML = renderCheckCardHtml(r.result, r.summary_card);
        const sc = r.summary_card || {};
        state.checkLast[id] = {
          id: id, name: meta.name, score: Number(r.result.score || sc.score || 0),
          issue_count: Number(sc.issue_count || 0), summary: sc.summary || r.result.summary || '',
          generated_at: r.result.generated_at || '', level: sc.level || checkScoreClass(r.result.score),
        };
        succeeded = true;
      } else {
        throw new Error((r && r.error) || '检测失败');
      }
    } catch (e) {
      card.className = 'check-card';
      card.innerHTML = '<div class="error-box"><strong>「' + esc(meta.name) + '」检测失败</strong>' + esc(e.message || e) + '</div>';
    } finally {
      state.checkRunning[id] = false;
      renderCheckList();
      if (succeeded) loadCheckSummary();
      scrollFeed();
    }
  }

  function levelIcon(level) {
    if (level === 'ok') return 'check';
    if (level === 'warn') return 'alert';
    if (level === 'error') return 'x';
    return 'info';
  }

  function findIcon(moduleId) {
    const m = state.modules.find((x) => x.id === moduleId);
    return m ? m.icon : 'heart';
  }

  function renderCheckCardHtml(res, summaryCard) {
    const score = Number(res.score || 0);
    const scoreCls = checkScoreClass(score);
    const findings = res.findings || [];
    const errors = findings.filter((f) => f.level === 'error');
    const warns = findings.filter((f) => f.level === 'warn');
    const infos = findings.filter((f) => f.level === 'info');
    const oks = findings.filter((f) => f.level === 'ok');
    const keyFindings = (summaryCard && Array.isArray(summaryCard.key_findings) && summaryCard.key_findings.length)
      ? summaryCard.key_findings : errors.concat(warns).slice(0, 3);
    const findingHtml = (f) =>
      '<div class="finding ' + esc(f.level) + '">' +
        '<svg class="ico"><use href="#i-' + levelIcon(f.level) + '"/></svg>' +
        '<div><div class="f-title">' + esc(f.title) + '</div>' +
        (f.detail ? '<div class="f-detail">' + esc(f.detail) + '</div>' : '') +
        '</div></div>';
    const keyHtml = keyFindings.map(findingHtml).join('');
    const allHtml = findings.map(findingHtml).join('');
    const ev = res.evidence || [];
    const rows = ev.map((e) => '<tr><td>' + esc(e.item) + '</td><td>' + esc(e.value) + '</td></tr>').join('');
    const time = (res.generated_at || '').slice(11, 16);
    const devChip = (res.device && res.device.remote)
      ? '<span class="dev-chip">远程 · ' + esc(res.device.name) + '</span>' : '';
    const countChip = (cls, label, n) =>
      '<span class="check-count ' + cls + (n ? '' : ' zero') + '">' + label + ' ' + n + '</span>';
    return '<div class="check-head">' +
        '<div class="check-title"><span class="type-tag tag-check">体检摘要</span>' +
        '<svg class="ico"><use href="#i-' + esc(findIcon(res.module)) + '"/></svg>' + esc(res.name) + devChip + '</div>' +
        '<div class="check-meta"><span class="score ' + scoreCls + '">健康度 ' + score + '</span>' +
        (time ? '<span class="muted small">' + esc(time) + '</span>' : '') + '</div>' +
      '</div>' +
      '<div class="check-summary">' + esc(res.summary || '') + '</div>' +
      '<div class="check-counts">' + countChip('error', '严重', errors.length) + countChip('warn', '注意', warns.length) +
        countChip('info', '提示', infos.length) + countChip('ok', '正常', oks.length) + '</div>' +
      (keyHtml ? '<div class="findings findings-key">' + keyHtml + '</div>' : '') +
      '<details class="ev-details check-details"><summary>查看完整结果（发现 ' + findings.length + ' 项 · 实测证据 ' + ev.length + ' 项）</summary>' +
        (allHtml ? '<div class="findings findings-all">' + allHtml + '</div>' : '') +
        (rows ? '<div class="md-table-wrap"><table class="ev-table"><thead><tr><th>项目</th><th>实测结果</th></tr></thead><tbody>' +
        rows + '</tbody></table></div>' : '') +
      '</details>' +
      '<div class="check-foot"><button class="link-btn" data-copy-check="' + esc(res.module || '') + '">复制摘要</button>' +
        '<button class="link-btn" data-recheck="' + esc(res.module) + '">重新检测</button></div>';
  }

  /* ============================================================
     对话 Feed
     ============================================================ */
  let scrollFrame = 0;
  let feedPinned = true;
  let feedUserScrolling = false;
  function feedAtBottom() {
    const feed = $('#feed');
    return !feed || (feed.scrollHeight - feed.scrollTop - feed.clientHeight) <= 72;
  }
  function scrollFeed(force) {
    if (force === true) feedPinned = true;
    if (!feedPinned) return;
    if (scrollFrame) return;
    scrollFrame = requestAnimationFrame(() => {
      scrollFrame = 0;
      const feed = $('#feed');
      if (!feed || !feedPinned) return;
      feed.scrollTop = feed.scrollHeight;
    });
  }
  function initFeedScrollFollow() {
    const feed = $('#feed');
    if (!feed) return;
    const canScroll = () => feed.scrollHeight > feed.clientHeight + 1;
    // v3.0.52：用户上滚 / 拖动滚动条 / 触摸滑动查看历史后暂停自动跟随，避免流式输出与手动滚动互相拉扯造成跳动。
    // 只有用户主动操作（滚轮、按下滚动条、触摸、键盘）才视为离开底部；自动贴底或内容增长触发的 scroll 事件
    // 只要仍不在底部不会误将跟随状态关掉（重新回到底部时恢复跟随）。
    // v3.0.58 设计规范增补：与 SSH 终端 / AI 输出 / 思考过程共用相同底部跟随语义（位于底部才跟随，上滚后保持阅读位置）。
    feed.addEventListener('scroll', () => {
      const atBottom = feedAtBottom();
      if (feedUserScrolling && !atBottom) { feedPinned = false; return; }
      if (atBottom) feedPinned = true;
    }, { passive: true });
    feed.addEventListener('wheel', (e) => {
      if (e.deltaY < 0) {
        if (canScroll()) feedPinned = false;
      } else if (e.deltaY > 0 && feedAtBottom()) {
        feedPinned = true;
      }
    }, { passive: true });
    feed.addEventListener('pointerdown', (e) => {
      // 鼠标按下滚动条（目标为 #feed 本身）或触摸开始：后续离开底部的滚动视为用户滚动
      if (e.pointerType === 'touch' || e.target === feed) feedUserScrolling = true;
    }, true);
    const endUserScroll = () => { feedUserScrolling = false; };
    window.addEventListener('pointerup', endUserScroll, true);
    window.addEventListener('pointercancel', endUserScroll, true);
    feed.addEventListener('touchstart', () => { feedUserScrolling = true; }, { passive: true });
    feed.addEventListener('touchend', endUserScroll, { passive: true });
    feed.addEventListener('touchcancel', endUserScroll, { passive: true });
    feed.addEventListener('keydown', (e) => {
      if (e.key === 'ArrowUp' || e.key === 'PageUp' || e.key === 'Home') {
        if (canScroll()) feedPinned = false;
      } else if (e.key === 'ArrowDown' || e.key === 'PageDown' || e.key === 'End') {
        if (feedAtBottom()) feedPinned = true;
      }
    });
  }

  function feedAppend(el) {
    const feed = $('#feed');
    const welcome = feed.querySelector('.welcome');
    if (welcome) welcome.remove();
    feed.appendChild(el);
    scrollFeed();
  }

  function renderWelcome() {
    const feed = $('#feed');
    feedPinned = true;
    feedUserScrolling = false;
    closeImagePreview();
    const urls = new Set();
    feed.querySelectorAll('img').forEach(img => {
      urls.add(img.src);
      urls.add(img.dataset.original);
    });
    urls.forEach(releaseImageUrl);
    feed.innerHTML =
      '<div class="welcome">' +
        '<div class="welcome-logo"><svg class="ico"><use href="#i-tool"/></svg></div>' +
        '<h1>有什么电脑问题，直接告诉我</h1>' +
        '<p>我会先用只读探测采集本机真实证据，再给出结论和可审批的修复方案；任何修改都需要你点击「批准并执行」。</p>' +
        '<div class="welcome-sugs">' + SUGGESTIONS.map((s) =>
          '<button class="sug" data-sug="' + esc(s) + '">' + esc(s) + '</button>').join('') + '</div>' +
        '<div class="welcome-tips">' +
          '<span><svg class="ico"><use href="#i-shield"/></svg> 默认只读检查</span>' +
          '<span><svg class="ico"><use href="#i-file"/></svg> 支持添加 / Ctrl+V 粘贴图片与文档</span>' +
          '<span><svg class="ico"><use href="#i-clock"/></svg> 执行前保存快照，可按方案还原</span>' +
          '<span><svg class="ico"><use href="#i-wifi"/></svg> 支持连接其他电脑远程排障</span>' +
        '</div>' +
      '</div>';
    feed.querySelectorAll('.sug').forEach((b) => b.addEventListener('click', () => {
      $('#input').value = b.dataset.sug;
      autoResize();
      sendChat();
    }));
  }

  function appendHistoryAssistant(text) {
    const el = document.createElement('div');
    el.className = 'msg assistant';
    el.innerHTML =
      '<div class="msg-head">' +
        '<div class="avatar"><svg class="ico"><use href="#i-tool"/></svg></div>' +
        '<span class="msg-role">Windows AI助手</span>' +
      '</div>' +
      '<div class="md"></div>';
    const body = el.querySelector('.md');
    body.innerHTML = mdToHtml(text || '');
    feedAppend(el);
  }

  function restoreChatHistory(payload) {
    const data = payload || {};
    const messages = (Array.isArray(data.messages) ? data.messages : []).filter((m) =>
      m && (m.role === 'user' || m.role === 'assistant') && String(m.text || '').trim());
    if (!messages.length) return;
    const feed = $('#feed');
    feed.innerHTML = '';
    const total = Number(data.total || messages.length);
    const banner = document.createElement('div');
    banner.className = 'restore-banner';
    banner.textContent = '已恢复上次对话（共 ' + total + ' 条消息' + (data.truncated ? '，仅展示最近部分' : '') +
      '）· 点击顶部「AI诊断」旁的「新会话」可清空当前对话并重新开始';
    feed.appendChild(banner);
    messages.forEach((m) => {
      const text = String(m.text || '').trim();
      if (m.role === 'user') addUserMessage(text, []);
      else appendHistoryAssistant(text);
    });
    scrollFeed(true);
  }

  function showRecoveryNotices(notes) {
    const items = (Array.isArray(notes) ? notes : []).filter((n) => n && typeof n === 'object');
    if (!items.length) return;
    const feed = $('#feed');
    if (!feed) return;
    const lines = items.slice(-5).map((n) => {
      const stamp = String(n.time || '');
      const kind = String(n.kind || 'corrupt');
      const file = String(n.file || '');
      const detail = String(n.detail || '');
      if (kind === 'interrupted') return '· ' + stamp + ' 执行中断恢复：' + (detail || file);
      return '· ' + stamp + ' 数据文件 ' + file + ' 损坏已隔离：' + (detail || '已另存为 .corrupt 备份，原记录从空白恢复');
    });
    if (items.length > 5) lines.unshift('… 另有 ' + (items.length - 5) + ' 条更早的恢复提示');
    const box = document.createElement('div');
    box.className = 'recovery-banner';
    const head = document.createElement('div');
    head.className = 'recovery-head';
    const title = document.createElement('strong');
    title.innerHTML = ico('alert') + ' <span>数据恢复提示（' + items.length + ' 条）</span>';
    const close = document.createElement('button');
    close.type = 'button';
    close.className = 'ghost-btn small';
    close.textContent = '我知道了';
    close.addEventListener('click', async () => {
      box.remove();
      try { await api('/api/recovery/clear', { method: 'POST', body: {} }); } catch (e) { /* ignore */ }
    });
    head.appendChild(title);
    head.appendChild(close);
    const body = document.createElement('div');
    body.className = 'recovery-body';
    body.textContent = lines.join('\n');
    box.appendChild(head);
    box.appendChild(body);
    feed.insertBefore(box, feed.firstChild);
    toast('检测到数据恢复提示（' + items.length + ' 条）：部分数据已隔离或重置，详见 data_recovery.json', 6000);
  }

  function addUserMessage(text, files) {
    const el = document.createElement('div');
    el.className = 'msg user';
    el.dataset.kind = 'user';
    const roleHead = document.createElement('div');
    roleHead.className = 'user-head';
    roleHead.innerHTML = '<span class="type-tag tag-user">你</span>';
    el.appendChild(roleHead);
    const bubble = document.createElement('div');
    bubble.className = 'user-bubble';
    bubble.dataset.kind = 'user';
    if (text) bubble.textContent = text;
    const imgs = (files || []).filter((f) => f && f.kind === 'image' && f.url);
    const docs = (files || []).filter((f) => f && f.kind === 'document');
    if (imgs.length) {
      const wrap = document.createElement('div');
      wrap.className = 'user-images';
      imgs.forEach((f) => {
        const im = document.createElement('img');
        im.src = f.thumbUrl || f.url;
        im.dataset.original = f.url;
        im.decoding = 'async';
        im.alt = f.name || '图片';
        wrap.appendChild(im);
      });
      bubble.appendChild(wrap);
    }
    if (docs.length) {
      const list = document.createElement('div');
      list.className = 'user-docs';
      docs.forEach((f) => {
        const chip = document.createElement('span');
        chip.className = 'user-doc-chip';
        chip.innerHTML = ico('file') + ' <span>' + esc(f.name || '文档') + '</span>';
        list.appendChild(chip);
      });
      bubble.appendChild(list);
    }
    el.appendChild(bubble);
    feedAppend(el);
  }

  function addAssistantShell() {
    const el = document.createElement('div');
    el.className = 'msg assistant';
    el.dataset.kind = 'assistant';
    el.innerHTML =
      '<div class="msg-head">' +
        '<div class="avatar"><svg class="ico"><use href="#i-tool"/></svg></div>' +
        '<span class="msg-role">Windows AI助手</span>' +
        '<span class="msg-model">' + esc(((state.config || {}).llm || {}).model || '') + '</span>' +
      '</div>' +
      '<div class="tool-steps" data-kind="tool-steps"></div>' +
      '<div class="evidence-list" data-kind="evidence-list"></div>' +
      '<div class="proposal-list" data-kind="proposal-list"></div>' +
      '<div class="reason-box" style="display:none">' +
        '<div class="reason-head">' + reasonHeadHtml('思考过程（展开）') + '</div>' +
        '<div class="reason-body"></div>' +
      '</div>' +
      '<div class="pre-list"></div>' +
      '<div class="answer-head" style="display:none"><span class="type-tag tag-answer">助手回答</span></div>' +
      '<div class="md" data-kind="assistant-answer"></div>' +
      '<div class="answer-actions" data-kind="answer-actions"></div>' +
      '<div class="stream-text" style="display:none"></div>' +
      '<div class="thinking"><span class="spinner"></span><span class="thinking-text">正在分析…</span></div>';
    feedAppend(el);
    const shell = {
      el: el,
      steps: el.querySelector('.tool-steps'),
      evidence: el.querySelector('.evidence-list'),
      proposals: el.querySelector('.proposal-list'),
      reasonBox: el.querySelector('.reason-box'),
      reasonHead: el.querySelector('.reason-head'),
      reasonBody: el.querySelector('.reason-body'),
      pre: el.querySelector('.pre-list'),
      answerHead: el.querySelector('.answer-head'),
      body: el.querySelector('.md'),
      actions: el.querySelector('.answer-actions'),
      stream: el.querySelector('.stream-text'),
      thinking: el.querySelector('.thinking'),
      thinkingText: el.querySelector('.thinking-text'),
    };
    bindScrollFollow(shell.reasonBody, 32);
    return shell;
  }

  function addToolChip(shell, label) {
    const chip = document.createElement('span');
    chip.className = 'tool-chip running';
    chip.dataset.kind = 'tool';
    chip.innerHTML = '<span class="spinner"></span><span class="tc-label">' + esc(label) + '</span><span class="tc-sum">查询中…</span>';
    shell.steps.appendChild(chip);
    scrollFeed();
  }

  function renderAnswerActions(container, actions, scope) {
    if (!container) return;
    container.innerHTML = '';
    const list = Array.isArray(actions) ? actions : [];
    list.forEach((act, idx) => {
      if (!act || !act.type) return;
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'ans-btn ans-' + String(act.type || '').replace(/_/g, '-');
      btn.dataset.ansType = String(act.type || '');
      btn.dataset.ansPayload = JSON.stringify({
        type: act.type || '', text: act.text || '', path: act.path || '', data: act.data || '',
        name: act.name || '', module: act.module || '', target: act.target || '', kind: act.kind || '',
        title: act.title || '', label: act.label || '',
      });
      btn.dataset.ansId = String(act.id || (scope + '-' + idx));
      let html = '<span class="ans-label">' + esc(act.label || act.type) + '</span>';
      if (act.type === 'copy_command' && act.title) {
        html += '<span class="ans-sub">' + esc(String(act.title).replace(/\s+/g, ' ').slice(0, 34)) + '</span>';
      } else if (act.type === 'quick_tool' && act.name) {
        html += '<span class="ans-sub">' + esc(String(act.name).slice(0, 30)) + '</span>';
      } else if ((act.type === 'open_path' || act.type === 'view_image') && (act.title || act.name)) {
        html += '<span class="ans-sub">' + esc(String(act.title || act.name).replace(/^.*[\\/]/, '').slice(0, 28)) + '</span>';
      } else if (act.type === 'recheck' && act.name) {
        html += '<span class="ans-sub">' + esc(String(act.name).slice(0, 24)) + '</span>';
      }
      btn.innerHTML = html;
      btn.title = act.title || act.label || '';
      container.appendChild(btn);
    });
  }

  function addEvidenceCard(shell, ev) {
    const holder = shell.evidence;
    if (!holder || !ev) return;
    const card = document.createElement('div');
    card.className = 'evidence-card' + (ev.ok ? '' : ' fail');
    card.dataset.kind = 'evidence';
    const items = Array.isArray(ev.items) ? ev.items : [];
    const rows = items.map((it) => '<tr><td>' + esc(it.item || '') + '</td><td>' + esc(it.value || '') + '</td></tr>').join('');
    card.innerHTML = '<div class="evidence-head"><span class="type-tag tag-evidence">证据卡片</span>' +
      '<span class="evidence-title">' + esc(ev.title || '工具实测') + '</span>' +
      '<span class="evidence-state ' + (ev.ok ? 'ok' : 'fail') + '">' + (ev.ok ? '已完成' : '未通过') + '</span></div>' +
      (ev.summary ? '<div class="evidence-summary">' + esc(ev.summary) + '</div>' : '') +
      (rows ? '<div class="md-table-wrap"><table class="ev-table"><thead><tr><th>项目</th><th>实测结果</th></tr></thead><tbody>' + rows + '</tbody></table></div>' : '') +
      (Array.isArray(ev.actions) && ev.actions.length ? '<div class="answer-actions evidence-actions"></div>' : '');
    if (Array.isArray(ev.actions) && ev.actions.length) renderAnswerActions(card.querySelector('.evidence-actions'), ev.actions, 'evidence');
    holder.appendChild(card);
    scrollFeed();
  }

  async function handleAnswerAction(payloadText) {
    let act = {};
    try { act = JSON.parse(payloadText || '{}'); } catch (e) { return; }
    const type = act.type;
    if (type === 'copy_command') {
      copyText(act.text || '', act.label === '复制修改命令' ? '修改命令已复制' : '命令已复制');
    } else if (type === 'open_path') {
      if (!act.path) return;
      try {
        await api('/api/open-path', { method: 'POST', body: { path: act.path } });
        toast('已打开：' + act.path, 2200);
      } catch (e) { toast('打开路径失败：' + (e.message || e), 3200); }
    } else if (type === 'view_image') {
      if (act.data) { previewImage(act.data); return; }
      if (!act.path) return;
      if (desktop) { nativePost('open-image', { path: act.path }); return; }
      try {
        await api('/api/open-path', { method: 'POST', body: { path: act.path } });
        toast('已打开图片：' + act.path, 2200);
      } catch (e) { toast('打开图片失败：' + (e.message || e), 3200); }
    } else if (type === 'recheck') {
      if (act.module) runCheck(act.module);
    } else if (type === 'quick_tool') {
      if (!act.target) return;
      try {
        const r = await api('/api/quick-tools/add', { method: 'POST', body: { name: act.name || '', target: act.target, kind: act.kind || '' } });
        toolsState.items = Array.isArray(r && r.tools) ? r.tools : toolsState.items;
        toolsState.page = toolsPageCount();
        if (toolsState.loaded) toolsRender();
        toast('已创建快捷工具：' + ((r && r.tool && r.tool.name) || act.name || act.target), 2600);
      } catch (e) { toast('创建快捷工具失败：' + (e.message || e), 3400); }
    }
  }

  function finishToolChip(shell, label, ok, summary, blocked) {
    const chips = Array.from(shell.steps.querySelectorAll('.tool-chip.running'));
    let chip = null;
    for (let i = chips.length - 1; i >= 0; i--) {
      const lbl = chips[i].querySelector('.tc-label');
      if (lbl && lbl.textContent === label) { chip = chips[i]; break; }
    }
    if (!chip && chips.length) chip = chips[chips.length - 1];
    if (!chip) return;
    chip.classList.remove('running');
    chip.classList.add(blocked ? 'blocked' : (ok ? 'ok' : 'fail'));
    const sp = chip.querySelector('.spinner');
    if (sp) sp.remove();
    if (!chip.querySelector('.tc-ico')) {
      const ico = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
      ico.setAttribute('class', 'ico tc-ico');
      ico.innerHTML = '<use href="#i-' + (blocked ? 'alert' : (ok ? 'check' : 'x')) + '"/>';
      chip.prepend(ico);
    }
    const sum = chip.querySelector('.tc-sum');
    if (sum) sum.textContent = summary || (blocked ? '只读保护已拦截' : (ok ? '完成' : '失败'));
    scrollFeed();
  }

  function addProposalChip(shell, fix) {
    const chip = document.createElement('div');
    chip.className = 'proposal-chip';
    chip.dataset.kind = 'proposal';
    chip.dataset.fixId = fix.id;
    chip.innerHTML = '<span class="pc-tag">待确认</span>' +
      '<span class="pc-text">已生成修改方案 · ' + esc(fix.title) + '</span>' +
      '<svg class="ico"><use href="#i-arrow"/></svg>';
    chip.addEventListener('click', () => {
      openRightPanel();
      switchRpTab('fixes');
      refreshFixes(true);
      highlightFix(fix.id);
    });
    shell.proposals.appendChild(chip);
    scrollFeed();
  }

  function highlightFix(id) {
    const el = document.querySelector('.fix-card[data-id="' + (window.CSS && CSS.escape ? CSS.escape(id) : id) + '"]');
    if (el) {
      el.scrollIntoView({ behavior: prefersReducedMotion() ? 'auto' : 'smooth', block: 'center' });
      el.classList.add('flash');
      setTimeout(() => el.classList.remove('flash'), 1500);
    }
  }

  /* ============================================================
     发送对话（POST SSE）
     ============================================================ */
  function setBusyUI(busy) {
    syncWorkState();
    const btn = $('#btnSend');
    btn.disabled = false;
    btn.classList.toggle('is-stop', !!busy);
    btn.innerHTML = busy
      ? '停止生成'
      : '开始排查 <svg class="ico"><use href="#i-arrow"/></svg>';
  }

  async function stopChat() {
    if (!state.busy) return;
    try {
      await api('/api/chat/stop', { method: 'POST', body: { request_id: state.chatRequestId || '' } });
      toast('正在停止生成…');
    } catch (e) {
      toast('停止失败：' + (e.message || e));
    }
  }

  function attachRetryButton(box) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'link-btn retry-chat-btn';
    btn.textContent = '重试上一条';
    btn.addEventListener('click', () => { if (!state.busy) sendChat(true); });
    box.appendChild(document.createElement('br'));
    box.appendChild(btn);
  }

  async function sendChat(isRetry) {
    const retry = isRetry === true;
    const input = $('#input');
    if (state.busy) return;
    const text = retry ? '' : input.value.trim();
    if (!retry && state.attaching > 0) { toast('附件正在读取，请稍候…'); return; }
    const files = retry ? [] : state.attachedFiles.slice();
    const documents = files.filter((f) => f.kind === 'document').map((f) => ({
      kind: 'document', name: f.name, ext: f.ext || '', size: f.size || 0,
      text: f.text || '', chars: f.chars || 0, truncated: !!f.truncated, note: f.note || '',
      pages: f.pages || 0, sheets: f.sheets || 0, slides: f.slides || 0,
    }));
    if (!retry && !text && !files.length) { input.focus(); return; }

    const configured = state.status && state.status.base_url_configured;
    if (!configured) {
      toast('请先在「模型设置」中配置模型接口地址');
      openSettings();
      return;
    }
    if (!retry && !requireOnlineDevice()) return;
    if (retry && !state.lastChatDevice && !requireOnlineDevice()) return;

    const deviceId = retry ? (state.lastChatDevice || activeDeviceIdForApi()) : activeDeviceIdForApi();
    chatHistorySeq++;  // 丢弃尚未返回的历史加载，避免覆盖正在开始的实时对话
    state.chatRequestId = 'chat-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 10);
    state.busy = true;
    setBusyUI(true);
    if (!retry) {
      input.value = '';
      autoResize();
      state.attachedFiles = [];
      renderAttachStrip();
      addUserMessage(text, files);
      scrollFeed(true);
      state.lastChatDevice = deviceId;
    }
    const shell = addAssistantShell();
    let gotFinal = false;
    let gotError = false;
    let gotCancelled = false;
    let streamRaw = '';
    let streamVisible = false;
    let reasonDone = false;
    const imageTasks = [];

    function resetStream() {
      shell.stream.style.display = 'none';
      shell.stream.textContent = '';
      streamRaw = '';
      streamVisible = false;
    }
    function collapseReason() {
      if (shell.reasonBox.style.display === 'none') return;
      reasonDone = true;
      shell.reasonBox.classList.remove('open');
      setReasonHead(shell.reasonHead, '思考过程（' + shell.reasonBody.textContent.length + ' 字） （展开）');
    }
    shell.reasonHead.addEventListener('click', () => {
      const n = shell.reasonBody.textContent.length;
      const label = reasonDone ? ('思考过程（' + n + ' 字）') : ('深度思考中…（' + n + ' 字）');
      if (shell.reasonBox.classList.contains('open')) {
        shell.reasonBox.classList.remove('open');
        setReasonHead(shell.reasonHead, label + ' （展开）');
      } else {
        shell.reasonBox.classList.add('open');
        setReasonHead(shell.reasonHead, label + ' （收起）');
        scrollFollowStick(shell.reasonBody, true, 32);
      }
    });

    try {
      const images = retry ? [] : await Promise.all(files.filter(f => f.kind === 'image').map(f => readAsDataURL(f.file)));
      const chatBody = retry
        ? { retry: true, device_id: deviceId, request_id: state.chatRequestId }
        : { text: text, images: images, documents: documents, device_id: deviceId, request_id: state.chatRequestId };
      const resp = await fetch('/api/chat', {
        method: 'POST',
        headers: authHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify(chatBody),
      });
      if (!resp.ok || !resp.body) {
        let msg = '请求失败（HTTP ' + resp.status + '）';
        try { const j = await resp.json(); if (j && j.error) msg = j.error; } catch (e) { /* ignore */ }
        throw new Error(msg);
      }

      const reader = resp.body.getReader();
      const decoder = new TextDecoder('utf-8');
      let buf = '';

      const handleEvent = (ev) => {
        if (ev.type === 'status') {
          shell.thinkingText.textContent = ev.text || '正在分析…';
        } else if (ev.type === 'reasoning_delta') {
          const t = ev.text || '';
          if (t) {
            shell.reasonBox.style.display = '';
            if (!shell.reasonBox.classList.contains('open')) shell.reasonBox.classList.add('open');
            shell.reasonBody.textContent += t;
            const n = shell.reasonBody.textContent.length;
            setReasonHead(shell.reasonHead, '深度思考中…（' + n + ' 字） （收起）');
            scrollFollowStick(shell.reasonBody, false, 32);
            shell.thinkingText.textContent = state.hideThinking ? '深度思考中（思考过程已隐藏）…' : '深度思考中…（已输出 ' + n + ' 字）';
          }
        } else if (ev.type === 'assistant_delta') {
          const t = ev.text || '';
          if (t) {
            collapseReason();
            streamRaw += t;
            if (!streamVisible) { shell.stream.style.display = ''; streamVisible = true; }
            shell.stream.textContent = streamRaw;
            shell.thinkingText.textContent = '正在生成回答…';
          }
        } else if (ev.type === 'tool_start') {
          collapseReason();
          if (streamVisible) {
            const pre = document.createElement('div');
            pre.className = 'preamble-text';
            pre.textContent = streamRaw.trim();
            if (pre.textContent) shell.pre.appendChild(pre);
            resetStream();
          }
          shell.thinkingText.textContent = '正在查询：' + (ev.label || ev.name) + '…';
          addToolChip(shell, ev.label || ev.name || '工具');
        } else if (ev.type === 'tool_end') {
          finishToolChip(shell, ev.label || ev.name || '工具', !!ev.ok, ev.summary, !!ev.blocked);
          if (ev.evidence) addEvidenceCard(shell, ev.evidence);
          shell.thinkingText.textContent = '正在分析证据…';
        } else if (ev.type === 'proposal') {
          addProposalChip(shell, ev.fix);
          refreshFixes(true);
        } else if (ev.type === 'image') {
          if (ev.data) {
            const card = document.createElement('div');
            card.className = 'image-card';
            card.dataset.kind = ev.source === 'screenshot' ? 'screenshot' : 'image';
            const cap = document.createElement('div');
            cap.className = 'image-cap';
            const kindLabel = ev.source === 'screenshot' ? '截图' : '图片';
            cap.innerHTML = '<span class="type-tag tag-image">' + kindLabel + '</span> ' +
              ico(ev.source === 'screenshot' ? 'monitor' : 'image') + ' ' +
              esc((ev.source === 'screenshot' ? '屏幕截屏' : '读取图片')
                + ' · ' + (ev.device || '本机') + (ev.name ? ' · ' + ev.name : '') + (ev.path ? ' · ' + ev.path : ''));
            const img = document.createElement('img');
            const blob = imageBlob(ev.data);
            const source = blob ? originalImageUrl(blob) : ev.data;
            img.dataset.original = source;
            img.decoding = 'async';
            img.alt = ev.name || '图片';
            img.addEventListener('click', () => previewImage(img.dataset.original, img.src));
            if (blob) {
              imageTasks.push(thumbnailUrl(blob, source, 600, 360).then(url => {
                img.src = url;
                scrollFeed();
              }));
            } else img.src = source;
            card.appendChild(cap);
            card.appendChild(img);
            const imagePath = ev.path;
            const imgActions = document.createElement('div');
            imgActions.className = 'image-actions';
            const viewBtn = document.createElement('button');
            viewBtn.type = 'button';
            viewBtn.className = 'link-btn';
            viewBtn.textContent = '查看原图';
            viewBtn.addEventListener('click', () => previewImage(img.dataset.original, img.src));
            imgActions.appendChild(viewBtn);
            if (imagePath) {
              const copyBtn = document.createElement('button');
              copyBtn.type = 'button'; copyBtn.className = 'link-btn'; copyBtn.textContent = '复制路径';
              copyBtn.addEventListener('click', () => copyText(imagePath, '路径已复制'));
              imgActions.appendChild(copyBtn);
              if (desktop) {
                for (const [label, type] of [['打开图片', 'open-image']]) {
                  const btn = document.createElement('button'); btn.className = 'link-btn'; btn.textContent = label;
                  btn.addEventListener('click', () => nativePost(type, { path: imagePath }));
                  imgActions.appendChild(btn);
                }
              }
            }
            card.appendChild(imgActions);
            shell.el.insertBefore(card, shell.thinking);
            scrollFeed();
          }
        } else if (ev.type === 'final') {
          collapseReason();
          resetStream();
          shell.body.innerHTML = mdToHtml(ev.content || '');
          if (shell.answerHead) shell.answerHead.style.display = '';
          renderAnswerActions(shell.actions, ev.actions || [], 'answer');
          gotFinal = true;
        } else if (ev.type === 'cancelled') {
          gotCancelled = true;
          gotFinal = true;
          collapseReason();
          if (ev.content) {
            resetStream();
            shell.body.innerHTML = mdToHtml(ev.content);
            if (shell.answerHead) shell.answerHead.style.display = '';
          }
          const note = document.createElement('div');
          note.className = 'stream-cancelled';
          note.textContent = '已停止生成' + (ev.partial ? '（保留以上已输出内容）' : '');
          shell.el.insertBefore(note, shell.thinking);
        } else if (ev.type === 'error') {
          gotError = true;
          collapseReason();
          const boxEl = document.createElement('div');
          boxEl.className = 'error-box';
          boxEl.innerHTML = '<strong>排查中断</strong>' + esc(ev.message || '未知错误');
          attachRetryButton(boxEl);
          shell.el.insertBefore(boxEl, shell.thinking);
        }
        scrollFeed();
      };

      let pending = null, deltaFrame = 0;
      const flushDelta = () => {
        if (deltaFrame) cancelAnimationFrame(deltaFrame);
        deltaFrame = 0;
        if (pending) { const event = pending; pending = null; handleEvent(event); }
      };
      const handleBlock = (raw) => {
        const line = raw.replace(/\r/g, '').split('\n').filter(x => x.startsWith('data:')).map(x => x.slice(5).trim()).join('');
        if (!line) return;
        let ev;
        try { ev = JSON.parse(line); } catch (e) { return; }
        if (!ev || !ev.type) return;
        if (ev.type === 'reasoning_delta' || ev.type === 'assistant_delta') {
          if (pending && pending.type !== ev.type) flushDelta();
          if (pending) pending.text += ev.text || '';
          else pending = { ...ev, text: ev.text || '' };
          if (!deltaFrame) deltaFrame = requestAnimationFrame(flushDelta);
        } else {
          flushDelta();
          handleEvent(ev);
        }
      };

      while (true) {
        const chunk = await reader.read();
        if (chunk.done) break;
        buf += decoder.decode(chunk.value, { stream: true });
        let idx;
        while ((idx = buf.indexOf('\n\n')) >= 0) {
          const raw = buf.slice(0, idx);
          buf = buf.slice(idx + 2);
          if (raw.trim()) handleBlock(raw);
        }
      }
      if (buf.trim()) handleBlock(buf);
      flushDelta();

      if (!gotFinal && !gotError && !gotCancelled) {
        const box = document.createElement('div');
        box.className = 'error-box';
        box.innerHTML = '<strong>连接中断</strong>未能收到完整回复，请重试。';
        attachRetryButton(box);
        shell.el.appendChild(box);
      }
    } catch (e) {
      const box = document.createElement('div');
      box.className = 'error-box';
      box.innerHTML = '<strong>排查请求失败</strong>' + esc(e.message || String(e));
      attachRetryButton(box);
      shell.el.appendChild(box);
    } finally {
      await Promise.all(imageTasks);
      if (shell.thinking.parentNode) shell.thinking.remove();
      state.chatRequestId = '';
      state.busy = false;
      setBusyUI(false);
      refreshFixes(true);
      scrollFeed();
      input.focus();
    }
  }

  /* ============================================================
     右栏：修改确认与还原 / 操作记录
     ============================================================ */
  const STATUS_META = {
    pending: { text: '待确认', cls: 'amber' },
    running: { text: '执行中', cls: 'blue' },
    done: { text: '已执行成功', cls: 'green' },
    failed: { text: '执行失败', cls: 'red' },
    skipped: { text: '已跳过', cls: 'gray' },
  };

  function fixBadge(f) {
    if (f.status === 'pending') return STATUS_META.pending;
    if (f.status === 'running') return STATUS_META.running;
    if (f.rollback_status === 'running') return { text: '还原中', cls: 'blue' };
    if (f.rollback_status === 'done') return { text: '已还原', cls: 'green' };
    if (f.rollback_status === 'failed') return { text: '还原失败', cls: 'red' };
    return STATUS_META[f.status] || { text: f.status || '未知', cls: 'gray' };
  }

  async function refreshFixes(force) {
    try {
      // v3.0.58：优先携带上次 revision 条件轮询，未变化时服务端只返回 unchanged 小响应
      const path = (!force && state.lastFixRevision)
        ? '/api/fixes?since=' + encodeURIComponent(state.lastFixRevision)
        : '/api/fixes';
      const r = await api(path);
      if (r && r.revision) state.lastFixRevision = r.revision;
      if (!force && r && r.unchanged) return;
      const fixes = (r && r.fixes) || [];
      const js = JSON.stringify(fixes);
      if (!force && js === state.lastFixesJson) return;
      const prev = state.fixStatusMap || {};
      const map = {};
      fixes.forEach((f) => { map[f.id] = f.status + '|' + (f.rollback_status || ''); });
      // 状态变化提示（非首次加载）
      if (state.lastFixesJson) {
        for (const f of fixes) {
          const before = prev[f.id];
          if (!before || before === map[f.id]) continue;
          if (f.status === 'done') toast('「' + f.title + '」执行完成');
          else if (f.status === 'failed') toast('「' + f.title + '」执行失败，详情见操作记录', 4200);
          else if (f.rollback_status === 'done') toast('「' + f.title + '」已还原');
          else if (f.rollback_status === 'failed') toast('「' + f.title + '」还原失败，详情见操作记录', 4200);
        }
      }
      state.fixes = fixes;
      state.lastFixesJson = js;
      state.fixStatusMap = map;
      renderFixesPanel();
      renderOpsPanel();
      updateFixBadges();
    } catch (e) { /* 忽略轮询错误 */ }
  }

  function updateFixBadges() {
    const pending = state.fixes.filter((f) => f.status === 'pending').length;
    const b1 = $('#pendingBadge');
    const b2 = $('#pendingBadge2');
    b1.textContent = String(pending);
    b2.textContent = String(pending);
    b2.classList.toggle('zero', pending === 0);
    document.title = pending ? '(' + pending + ') Windows AI助手' : 'Windows AI助手';
  }

  function renderFixesPanel() {
    const box = $('#rpFixes');
    const visible = state.fixes.filter((f) => f.status === 'pending' || f.status === 'running' || f.rollback_status === 'running');
    if (!visible.length) {
      box.innerHTML = '<div class="rp-empty">' +
        '<div>暂无待确认的修改方案</div>' +
        '<div>当 AI 判断需要改动系统时，会在这里生成方案，<br>由你决定「批准并执行」或「跳过」。</div></div>';
      return;
    }
    box.innerHTML = visible.map(fixCardHtml).join('');
  }

  function fixCardHtml(f) {
    const running = f.status === 'running';
    const badge = running
      ? '<span class="badge blue"><span class="spinner" style="width:10px;height:10px;border-width:1.5px;margin-right:4px"></span>执行中</span>'
      : '<span class="badge amber">待确认</span>';
    const lint = (f.lint_violations && f.lint_violations.length)
      ? '<div class="lint-box"><strong>高风险操作提醒（继续批准需二次确认）：</strong>' + esc(f.lint_violations.join('；')) + '</div>'
      : '';
    const remoteFix = f.device_id && f.device_id !== 'local';
    const devLine = remoteFix
      ? '<div class="fix-dev">执行目标：远程电脑 · ' + esc(f.device_name || f.device_id) + '</div>'
      : '';
    const runningText = remoteFix
      ? ('正在远程电脑「' + esc(f.device_name || '') + '」上执行修改，请保持对方协助端在线；完成后自动刷新结果…')
      : '正在执行修改，如弹出「用户账户控制」请点击「是」；完成后自动刷新结果…';
    return '<div class="fix-card" data-id="' + esc(f.id) + '">' +
      '<div class="fix-head"><div class="fix-title">' + esc(f.title) + '</div>' + badge + '</div>' +
      devLine +
      (f.problem ? '<p class="fix-text">' + esc(f.problem) + '</p>' : '') +
      (f.solution ? '<p class="fix-text">' + esc(f.solution) + '</p>' : '') +
      lint +
      '<details class="fix-details"><summary>查看修改指令</summary>' +
        '<pre class="code">' + esc(f.commands || '') + '</pre>' +
        (f.rollback_commands ? '<div class="fix-label">可自动还原命令</div><pre class="code">' + esc(f.rollback_commands) + '</pre>' : '') +
      '</details>' +
      '<div class="rollback-note"><strong>还原说明：</strong>' + esc(f.rollback_instructions || '—') + '</div>' +
      (running
        ? '<div class="fix-running"><span class="spinner"></span><span>' + runningText + '</span></div>'
        : '<div class="fix-actions">' +
            '<button class="approve-btn" data-action="approve" data-id="' + esc(f.id) + '">批准并执行</button>' +
            '<button class="skip-btn" data-action="skip" data-id="' + esc(f.id) + '">跳过</button>' +
          '</div>' +
          '<div class="fix-hint">' + (remoteFix
            ? '批准前将在本管理端保存执行前快照（方案、机器信息与设备状态清单，不含注册表/文件本体），并在对方电脑上执行'
            : '批准前将保存执行前快照（方案、机器信息与设备状态清单，不含注册表/文件本体）') + '</div>') +
    '</div>';
  }

  function opDurationText(f) {
    if (!f || !f.approved_at || !f.finished_at) return '';
    const a = Date.parse(String(f.approved_at).replace(' ', 'T'));
    const b = Date.parse(String(f.finished_at).replace(' ', 'T'));
    if (!Number.isFinite(a) || !Number.isFinite(b) || b < a) return '';
    const ms = b - a;
    return ms >= 1000 ? ((ms / 1000).toFixed(1) + ' 秒') : (ms + ' ms');
  }

  function opDetailText(f) {
    const lines = ['[' + fixBadge(f).text + '] ' + (f.title || '未命名方案')];
    const dev = (f.device_id && f.device_id !== 'local') ? ('远程 · ' + (f.device_name || f.device_id)) : '本机';
    lines.push('执行设备：' + dev);
    lines.push('生成时间：' + (f.created_at || '-'));
    if (f.approved_at) lines.push('批准时间：' + f.approved_at);
    if (f.finished_at) lines.push('结束时间：' + f.finished_at);
    const dur = opDurationText(f);
    if (dur) lines.push('耗时：' + dur);
    if (f.exit_code !== undefined && f.exit_code !== null) {
      lines.push('退出码：' + f.exit_code + (f.elevated ? '（已提权）' : '（标准用户）'));
    }
    if (f.problem) lines.push('', '故障说明：' + f.problem);
    if (f.solution) lines.push('', '修复思路：' + f.solution);
    if (f.commands) lines.push('', '修改指令：', String(f.commands));
    if ((f.stdout || '').trim()) lines.push('', '执行输出：', String(f.stdout));
    if ((f.stderr || '').trim()) lines.push('', '错误输出：', String(f.stderr));
    if (f.backup_path) lines.push('', '执行前快照：' + f.backup_path + '（方案、机器信息与设备状态清单，不含注册表/文件本体）');
    if (f.rollback_instructions) lines.push('', '还原说明：' + f.rollback_instructions);
    if (f.rollback_status) {
      let rs = f.rollback_status === 'done' ? '已还原' : (f.rollback_status === 'failed' ? '还原失败' : '还原中');
      if (f.rollback_exit_code !== undefined && f.rollback_exit_code !== null) rs += '（退出码 ' + f.rollback_exit_code + '）';
      lines.push('', '还原状态：' + rs);
    }
    return lines.join('\n');
  }

  async function copyText(text, okMsg) {
    const value = String(text || '');
    if (!value) { toast('没有可复制的内容', 2200); return; }
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(value);
        toast(okMsg || '已复制到剪贴板');
        return;
      }
    } catch (e) { /* fall through */ }
    try {
      const ta = document.createElement('textarea');
      ta.value = value;
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      document.execCommand('copy');
      ta.remove();
      toast(okMsg || '已复制到剪贴板');
    } catch (e) { toast('复制失败：' + (e.message || e), 3200); }
  }

  function opsFiltered() {
    const q = String(state.opsQuery || '').trim().toLowerCase();
    const tokens = q ? q.split(/\s+/) : [];
    return state.fixes
      .filter((f) => f.status !== 'pending')
      .filter((f) => {
        if (state.opsStatus !== 'all' && fixBadge(f).text !== state.opsStatus) return false;
        if (!tokens.length) return true;
        const hay = [f.title, f.problem, f.solution, f.commands, f.device_name, f.device_id, f.id,
          f.rollback_instructions, f.rollback_commands].map((x) => String(x || '')).join(' ').toLowerCase();
        return tokens.every((t) => hay.indexOf(t) >= 0);
      })
      .sort((a, b) => {
        const ta = a.finished_at || a.approved_at || a.created_at || '';
        const tb = b.finished_at || b.approved_at || b.created_at || '';
        return tb.localeCompare(ta);
      });
  }

  function renderOpsPanel() {
    const box = $('#rpOps');
    if (!box) return;
    const allOps = state.fixes.filter((f) => f.status !== 'pending');
    if (!allOps.length) {
      box.innerHTML = '<div class="rp-empty">' +
        '<div>暂无操作记录</div><div>批准执行、跳过或还原的记录会显示在这里。</div></div>';
      return;
    }
    const ops = opsFiltered();
    const statusOptions = [['all', '全部状态'], ['已执行成功', '已执行成功'], ['执行失败', '执行失败'],
      ['已跳过', '已跳过'], ['已还原', '已还原'], ['还原失败', '还原失败']];
    const tools = '<div class="ops-tools">' +
      '<input id="opsSearch" class="ops-search" type="text" placeholder="搜索标题 / 指令 / 设备…" value="' + esc(state.opsQuery) + '">' +
      '<select id="opsStatus" class="ops-status">' +
        statusOptions.map((o) => '<option value="' + esc(o[0]) + '"' + (state.opsStatus === o[0] ? ' selected' : '') + '>' + esc(o[1]) + '</option>').join('') +
      '</select>' +
      '<button class="ghost-btn small" type="button" data-action="ops-filter">筛选</button>' +
      '<button class="ghost-btn small" type="button" data-action="ops-export">导出</button>' +
      '<button class="ghost-btn small" type="button" data-action="clear-history">清空</button>' +
    '</div>';
    const meta = '<div class="ops-count">显示 ' + ops.length + ' / ' + allOps.length + ' 条 · 自动保留最近 200 条 / 90 天</div>';
    box.innerHTML = tools + meta +
      (ops.length ? ops.map(opCardHtml).join('') : '<div class="rp-empty">没有符合条件的操作记录</div>');
  }

  function exportOpsRecords() {
    const ops = opsFiltered();
    if (!ops.length) { toast('当前没有可导出的操作记录', 2400); return; }
    const lines = ['# 操作记录导出（' + ops.length + ' 条）', '', '- 导出时间：' + new Date().toLocaleString(), ''];
    ops.forEach((f, i) => {
      lines.push('## ' + (i + 1) + '. [' + fixBadge(f).text + '] ' + (f.title || '未命名方案'), '');
      lines.push('```text', opDetailText(f), '```', '', '---', '');
    });
    const blob = new Blob([lines.join('\n')], { type: 'text/markdown;charset=utf-8' });
    const now = new Date();
    const p = (n) => String(n).padStart(2, '0');
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = '操作记录_' + now.getFullYear() + p(now.getMonth() + 1) + p(now.getDate()) + '_' + p(now.getHours()) + p(now.getMinutes()) + '.md';
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 3000);
    toast('已导出 ' + ops.length + ' 条操作记录');
  }

  function opCardHtml(f) {
    const b = fixBadge(f);
    const parts = [];
    if (f.problem) parts.push('<div class="op-section"><div class="op-section-title">故障说明</div><div class="fix-text">' + esc(f.problem) + '</div></div>');
    if (f.solution) parts.push('<div class="op-section"><div class="op-section-title">修复思路</div><div class="fix-text">' + esc(f.solution) + '</div></div>');
    parts.push('<div class="op-section"><div class="op-section-title">修改指令</div><pre class="code">' + esc(f.commands || '') + '</pre></div>');
    if (f.status === 'done' || f.status === 'failed' || f.status === 'running') {
      const code = (f.exit_code === null || f.exit_code === undefined) ? '—' : String(f.exit_code);
      parts.push('<div class="op-section"><div class="op-section-title">执行结果 · 退出码 ' + esc(code) + (f.elevated ? ' · 已提权' : ' · 标准用户') + '</div>' +
        ((f.stdout || '').trim() ? '<pre class="out">' + esc(f.stdout) + '</pre>' : '<div class="op-meta-line">（无输出）</div>') +
        ((f.stderr || '').trim() ? '<pre class="out err">' + esc(f.stderr) + '</pre>' : '') + '</div>');
    }
    if (f.backup_path) {
      parts.push('<div class="op-meta-line">执行前快照：<code>' + esc(f.backup_path) + '</code>（方案、机器信息与设备状态清单，不含注册表/文件本体）</div>');
    }
    if (f.rollback_instructions) parts.push('<div class="op-section"><div class="op-section-title">还原说明</div><div class="fix-text">' + esc(f.rollback_instructions) + '</div></div>');
    if (f.rollback_status) {
      const rs = f.rollback_status === 'done' ? '已还原' : (f.rollback_status === 'failed' ? '还原失败' : '还原中');
      const rc = (f.rollback_exit_code === null || f.rollback_exit_code === undefined) ? '' : (' · 退出码 ' + f.rollback_exit_code);
      parts.push('<div class="op-section"><div class="op-section-title">还原结果 · ' + esc(rs + rc) + '</div>' +
        ((f.rollback_stdout || '').trim() ? '<pre class="out">' + esc(f.rollback_stdout) + '</pre>' : '') +
        ((f.rollback_stderr || '').trim() ? '<pre class="out err">' + esc(f.rollback_stderr) + '</pre>' : '') + '</div>');
    }
    const canRollback = (f.status === 'done' || f.status === 'failed') &&
      !!((f.rollback_commands || '').trim()) &&
      f.rollback_status !== 'done' && f.rollback_status !== 'running';
    const time = f.finished_at || f.approved_at || f.created_at || '';
    const remoteFix = f.device_id && f.device_id !== 'local';
    const devLine = '<div class="op-dev">执行设备：' + (remoteFix ? ('远程 · ' + esc(f.device_name || f.device_id)) : '本机') + '</div>';
    const dur = opDurationText(f);
    const metrics = [];
    if (dur) metrics.push('耗时 ' + dur);
    if (f.exit_code !== undefined && f.exit_code !== null) metrics.push('退出码 ' + f.exit_code);
    if (f.status === 'done' || f.status === 'failed' || f.status === 'running') metrics.push(f.elevated ? '已提权' : '标准用户');
    const metricLine = metrics.length ? '<div class="op-metrics">' + esc(metrics.join(' · ')) + '</div>' : '';
    const actionTools = '<div class="op-tools">' +
      '<button class="link-btn" type="button" data-action="copy-detail" data-id="' + esc(f.id) + '">复制详情</button>' +
      '<button class="link-btn" type="button" data-action="copy-cmd" data-id="' + esc(f.id) + '">复制指令</button>' +
      (f.backup_path ? '<button class="link-btn" type="button" data-action="open-backup" data-id="' + esc(f.id) + '">打开快照文件夹</button>' : '') +
    '</div>';
    return '<div class="op-card" data-id="' + esc(f.id) + '">' +
      '<div class="op-head"><span class="op-time">' + esc(fmtTime(time)) + '</span><span class="badge ' + b.cls + '">' + esc(b.text) + '</span></div>' +
      '<div class="op-title">' + esc(f.title) + '</div>' +
      devLine +
      metricLine +
      '<details class="op-details"><summary>查看详情（指令、输出、还原说明）</summary>' + parts.join('') + '</details>' +
      actionTools +
      (canRollback
        ? '<button class="rollback-btn" data-action="rollback" data-id="' + esc(f.id) + '"><svg class="ico"><use href="#i-refresh"/></svg> 一键还原</button>'
        : '') +
    '</div>';
  }

  async function onRightPanelClick(e) {
    const btn = e.target.closest('button[data-action]');
    if (!btn) return;
    const id = btn.dataset.id;
    const action = btn.dataset.action;
    if (action === 'ops-filter') {
      const q = $('#opsSearch');
      const st = $('#opsStatus');
      state.opsQuery = q ? q.value : '';
      state.opsStatus = st ? st.value : 'all';
      renderOpsPanel();
      return;
    }
    if (action === 'ops-export') { exportOpsRecords(); return; }
    if (action === 'copy-detail' || action === 'copy-cmd') {
      const fix = state.fixes.find((x) => x.id === id);
      if (!fix) { toast('找不到对应的操作记录', 2400); return; }
      if (action === 'copy-cmd') copyText(fix.commands || '', '已复制修改指令');
      else copyText(opDetailText(fix), '已复制操作记录详情');
      return;
    }
    if (action === 'open-backup') {
      try {
        const r = await api('/api/fixes/' + encodeURIComponent(id) + '/open-backup', { method: 'POST', body: {} });
        toast('已打开快照文件夹：' + ((r && r.path) || ''), 3200);
      } catch (err) {
        toast('打开快照文件夹失败：' + ((err && err.message) || err), 4200);
      }
      return;
    }
    if (action === 'clear-history' && !id) {
      if (!confirm('确定清空全部操作记录吗？待确认的方案和已保存的执行前快照会保留。')) return;
      btn.disabled = true;
      try {
        const r = await api('/api/fixes/history', { method: 'DELETE' });
        toast('已清空 ' + ((r && r.removed) || 0) + ' 条操作记录');
        await refreshFixes(true);
      } catch (err) {
        toast('清空失败：' + ((err && err.message) || err), 4200);
        btn.disabled = false;
      }
      return;
    }
    btn.disabled = true;
    try {
      if (action === 'clear-history') {
        if (!confirm('确定清空全部操作记录吗？待确认的方案和已保存的执行前快照会保留。')) {
          btn.disabled = false;
          return;
        }
        const r = await api('/api/fixes/history', { method: 'DELETE' });
        toast('已清空 ' + ((r && r.removed) || 0) + ' 条操作记录');
        await refreshFixes(true);
        return;
      }
      if (action === 'approve') {
        const fix = state.fixes.find((x) => x.id === id);
        const isRemoteFix = fix && fix.device_id && fix.device_id !== 'local';
        const askApprove = (riskList) => {
          const risks = riskList || [];
          if (risks.length) {
            const lines = ['检测到高风险操作，继续批准需要二次确认：', ''].concat(risks.map((x) => '· ' + x));
            if (isRemoteFix) lines.push('', '该方案将在远程电脑「' + (fix.device_name || fix.device_id) + '」上执行修改（对方协助端需保持在线）。');
            lines.push('', '批准前仍会保存执行前快照，确认批准并执行？');
            return confirm(lines.join('\n'));
          }
          if (isRemoteFix) {
            return confirm('该方案将在远程电脑「' + (fix.device_name || fix.device_id) + '」上执行修改（对方协助端需保持在线），确认批准并执行？');
          }
          return true;
        };
        const risks = (fix && fix.lint_violations) || [];
        if (!askApprove(risks)) { btn.disabled = false; return; }
        try {
          await api('/api/fixes/' + encodeURIComponent(id) + '/approve', { method: 'POST', body: { force: risks.length > 0 } });
        } catch (err) {
          if (!(err && err.requires_confirm)) throw err;
          const serverRisk = (err.data && err.data.risk) || [];
          if (!askApprove(serverRisk)) { btn.disabled = false; return; }
          await api('/api/fixes/' + encodeURIComponent(id) + '/approve', { method: 'POST', body: { force: true } });
        }
        toast(isRemoteFix
          ? '已批准，正在远程电脑上执行（请保持对方协助端在线）'
          : '已批准执行；如弹出「用户账户控制」请点击「是」', 4200);
      } else if (action === 'skip') {
        await api('/api/fixes/' + encodeURIComponent(id) + '/skip', { method: 'POST', body: {} });
        toast('已跳过该方案');
      } else if (action === 'rollback') {
        await api('/api/fixes/' + encodeURIComponent(id) + '/rollback', { method: 'POST', body: {} });
        toast('已开始还原，请稍候…');
      }
      await refreshFixes(true);
    } catch (err) {
      toast('操作失败：' + (err.message || err), 4500);
      btn.disabled = false;
    }
  }

  function switchRpTab(tab) {
    state.rpTab = tab;
    $$('#rpTabs .rp-tab').forEach((b) => b.classList.toggle('active', b.dataset.rp === tab));
    $('#rpFixes').classList.toggle('hidden', tab !== 'fixes');
    $('#rpOps').classList.toggle('hidden', tab !== 'ops');
    animateTabPanel($(tab === 'ops' ? '#rpOps' : '#rpFixes'));
  }

  function setRightPanel(closed, persist = true) {
    $('#app').classList.toggle('rp-closed', closed);
    if (persist) saveUi({ right_closed: closed });
  }
  function setLeftPanel(closed, persist = true) {
    $('#app').classList.toggle('left-closed', closed);
    $('#btnExpandSidebar').hidden = !closed;
    if (persist) saveUi({ left_closed: closed });
  }
  function openRightPanel() {
    if (window.innerWidth < 1140) setLeftPanel(true, false);
    setRightPanel(false);
  }
  function toggleRightPanel() {
    const app = $('#app');
    if (app.classList.contains('rp-closed')) openRightPanel(); else setRightPanel(true);
    if (!app.classList.contains('rp-closed')) refreshFixes(true);
  }

  /* ============================================================
     模型设置弹窗（支持添加并切换多个模型配置）
     ============================================================ */
  let settingsModels = [];
  let settingsCurrentId = '';

  function newModelId() {
    return 'model-' + Date.now() + '-' + Math.random().toString(36).slice(2, 6);
  }

  function normalizeClientProfile(p) {
    const src = (p && typeof p === 'object') ? p : {};
    return {
      id: src.id || newModelId(),
      name: src.name || '',
      base_url: src.base_url || '',
      api_key: src.api_key || '',
      model: src.model || '',
      temperature: (src.temperature === undefined || src.temperature === null) ? 0.2 : src.temperature,
      max_tokens: src.max_tokens || 3072,
      timeout: src.timeout || 120,
      context_window: src.context_window || 128000,
      reasoning_effort: src.reasoning_effort || '',
      max_rounds: (src.max_rounds === undefined || src.max_rounds === null) ? 0 : src.max_rounds,
      user_agent: src.user_agent || '',
    };
  }

  function settingsLlm() {
    const temp = parseFloat($('#cfgTemp').value);
    const maxTokens = parseInt($('#cfgMaxTokens').value, 10);
    const timeout = parseInt($('#cfgTimeout').value, 10);
    const context = parseInt($('#cfgContext').value, 10);
    const rounds = parseInt($('#cfgMaxRounds').value, 10);
    return {
      base_url: $('#cfgBaseUrl').value.trim(),
      api_key: $('#cfgApiKey').value.trim(),
      model: $('#cfgModel').value.trim(),
      temperature: Number.isFinite(temp) ? temp : 0.2,
      max_tokens: Number.isFinite(maxTokens) ? maxTokens : 3072,
      timeout: Number.isFinite(timeout) ? timeout : 120,
      context_window: Number.isFinite(context) ? context : 128000,
      reasoning_effort: $('#cfgEffort').value || '',
      max_rounds: Number.isFinite(rounds) ? Math.max(0, rounds) : 0,
      user_agent: $('#cfgUserAgent').value.trim(),
    };
  }

  function fillSettingsFields(p) {
    const src = normalizeClientProfile(p);
    $('#cfgBaseUrl').value = src.base_url;
    $('#cfgApiKey').value = src.api_key;
    $('#cfgModel').value = src.model || '';
    $('#cfgUserAgent').value = src.user_agent;
    $('#cfgTemp').value = src.temperature;
    $('#cfgMaxTokens').value = src.max_tokens;
    $('#cfgTimeout').value = src.timeout;
    $('#cfgContext').value = src.context_window;
    $('#cfgEffort').value = src.reasoning_effort || '';
    $('#cfgMaxRounds').value = src.max_rounds;
  }

  function captureSettingsProfile() {
    const cur = settingsModels.find((m) => m && m.id === settingsCurrentId);
    if (cur) Object.assign(cur, settingsLlm());
  }

  function renderSettingsModelPicker(selectId) {
    const sel = $('#cfgModelSelect');
    if (!sel) return;
    sel.innerHTML = settingsModels.map((m) => (
      '<option value="' + esc(m.id) + '">' + esc(modelProfileLabel(m)) + '</option>'
    )).join('');
    if (selectId) sel.value = selectId;
    if (!sel.value && settingsModels.length) sel.value = settingsModels[0].id;
  }

  function onSettingsModelSelected() {
    const sel = $('#cfgModelSelect');
    const id = sel ? sel.value : '';
    if (!id || id === settingsCurrentId) return;
    captureSettingsProfile();
    settingsCurrentId = id;
    const cur = settingsModels.find((m) => m && m.id === id) || settingsModels[0];
    fillSettingsFields(cur);
    const tr = $('#cfgTestResult');
    tr.textContent = '已切换到模型配置：' + modelProfileLabel(cur) + '；点击「保存配置」后生效';
    tr.className = 'cfg-test-result muted';
  }

  function addSettingsModel() {
    captureSettingsProfile();
    const next = normalizeClientProfile({
      id: newModelId(), name: '', base_url: '', api_key: '', model: '', user_agent: '',
      temperature: 0.2, max_tokens: 3072, timeout: 120, context_window: 128000,
      reasoning_effort: '', max_rounds: 0,
    });
    settingsModels.push(next);
    settingsCurrentId = next.id;
    renderSettingsModelPicker(next.id);
    fillSettingsFields(next);
    const tr = $('#cfgTestResult');
    tr.textContent = '已新增空白模型配置：请填写接口地址、API Key、模型名称与 User-Agent（生成参数已重置为默认值）';
    tr.className = 'cfg-test-result muted';
    const urlInput = $('#cfgBaseUrl');
    if (urlInput) { urlInput.focus(); urlInput.select(); }
  }

  function deleteSettingsModel() {
    if (settingsModels.length <= 1) {
      toast('至少保留一个模型配置', 2400);
      return;
    }
    captureSettingsProfile();
    const index = Math.max(0, settingsModels.findIndex((m) => m && m.id === settingsCurrentId));
    settingsModels.splice(index, 1);
    const next = settingsModels[Math.min(index, settingsModels.length - 1)];
    settingsCurrentId = next.id;
    renderSettingsModelPicker(next.id);
    fillSettingsFields(next);
    const tr = $('#cfgTestResult');
    tr.textContent = '已移除模型配置；点击「保存配置」后生效';
    tr.className = 'cfg-test-result muted';
  }

  function openSettings() {
    closeModelMenu();
    const cfg = state.config || {};
    const llm = cfg.llm || {};
    const rawModels = (Array.isArray(cfg.models) && cfg.models.length)
      ? cfg.models
      : [Object.assign({ id: cfg.active_model_id || 'default', name: '' }, llm)];
    settingsModels = rawModels.map(normalizeClientProfile);
    let activeId = cfg.active_model_id || settingsModels[0].id;
    if (!settingsModels.some((m) => m.id === activeId)) activeId = settingsModels[0].id;
    settingsCurrentId = activeId;
    renderSettingsModelPicker(activeId);
    fillSettingsFields(settingsModels.find((m) => m.id === activeId) || settingsModels[0]);
    const tr = $('#cfgTestResult');
    tr.textContent = '';
    tr.className = 'cfg-test-result';
    $('#settingsModal').classList.remove('hidden');
    setTimeout(() => $('#cfgBaseUrl').focus(), 60);
  }

  function closeSettings() { $('#settingsModal').classList.add('hidden'); }

  function settingsForm() {
    captureSettingsProfile();
    return {
      models: settingsModels.map((m) => Object.assign({}, m)),
      active_model_id: settingsCurrentId,
      llm: settingsLlm(),
    };
  }

  async function saveSettings() {
    try {
      const r = await api('/api/config', { method: 'PUT', body: settingsForm() });
      applyConfig(r.config);
      closeSettings();
      const active = activeModelProfile(r.config);
      toast('模型配置已保存，当前使用：' + modelProfileName(active || {}), 2800);
      await refreshStatus();
    } catch (e) {
      toast('保存失败：' + (e.message || e), 4200);
    }
  }

  async function testLLM() {
    const el = $('#cfgTestResult');
    el.className = 'cfg-test-result muted';
    el.textContent = '正在连接模型接口…';
    try {
      const r = await api('/api/config/test', { method: 'POST', body: { llm: settingsLlm(), model_id: settingsCurrentId } });
      if (r && r.ok) {
        el.className = 'cfg-test-result ok';
        el.textContent = '连接成功，模型回复：' + (r.reply || 'OK');
      } else {
        el.className = 'cfg-test-result err';
        el.textContent = (r && r.error) || '连接失败';
      }
    } catch (e) {
      el.className = 'cfg-test-result err';
      el.textContent = e.message || String(e);
    }
  }

  /* ============================================================
     运行数据维护（占用统计 / 分类清理 / 保留策略）
     ============================================================ */
  function fmtBytes(n) {
    const v = Number(n) || 0;
    if (v < 1024) return v + ' B';
    if (v < 1024 * 1024) return (v / 1024).toFixed(1) + ' KB';
    if (v < 1024 * 1024 * 1024) return (v / 1024 / 1024).toFixed(1) + ' MB';
    return (v / 1024 / 1024 / 1024).toFixed(2) + ' GB';
  }

  const MAINT_FIELDS = [
    ['maintKeepDays', 'backup_keep_days', 90],
    ['maintKeepLatest', 'backup_keep_latest', 50],
    ['maintShotDays', 'screenshot_keep_days', 30],
    ['maintShotLatest', 'screenshot_keep_latest', 300],
    ['maintHostDays', 'hostinfo_keep_days', 180],
    ['maintHostLatest', 'hostinfo_keep_latest', 200],
  ];

  function fillMaintenancePolicy(policy) {
    const p = policy || {};
    MAINT_FIELDS.forEach(([id, key, def]) => {
      const el = document.getElementById(id);
      if (el) el.value = (p[key] === undefined || p[key] === null) ? String(def) : String(p[key]);
    });
  }

  function readMaintenanceInputs() {
    const out = {};
    MAINT_FIELDS.forEach(([id, key, def]) => {
      const el = document.getElementById(id);
      const n = el ? parseInt(el.value, 10) : NaN;
      out[key] = Number.isFinite(n) ? Math.max(0, n) : def;
    });
    return out;
  }

  function setMaintBusy(busy) {
    $$('#maintenanceModal .maint-clean').forEach((b) => { b.disabled = !!busy; });
    const save = $('#btnSavePolicy');
    if (save) save.disabled = !!busy;
  }

  function renderMaintenance(s) {
    const box = $('#maintStats');
    if (!box) return;
    const d = s || {};
    const total = d.total || {};
    const records = d.records || {};
    const backups = d.backups || {};
    const dataBackups = d.data_backups || {};
    const tmp = d.tmp || {};
    const shots = d.screenshots || {};
    const hostinfo = d.hostinfo || {};
    const logs = d.logs || {};
    const rows = [
      ['总占用', fmtBytes(total.bytes) + ' · ' + (total.files || 0) + ' 个文件'],
      ['主体数据（会话/报告/方案/设备等）', fmtBytes(records.bytes) + ' · ' + (records.files || 0) + ' 个文件'],
      ['备份占用', fmtBytes(backups.bytes) + ' · ' + (backups.count || 0) + ' 个目录 / ' + (backups.files || 0) + ' 个文件' + (backups.protected ? '（保护 ' + backups.protected + ' 个）' : '') + (Object.keys(dataBackups).length ? ' · 数据备份 ' + (dataBackups.count || 0) + ' 份 / ' + fmtBytes(dataBackups.bytes) : '')],
      ['临时文件 data/tmp', fmtBytes(tmp.bytes) + ' · ' + (tmp.files || 0) + ' 个文件'],
      ['截图目录', fmtBytes(shots.bytes) + ' · ' + (shots.files || 0) + ' 个文件'],
      ['主机信息报告', fmtBytes(hostinfo.bytes) + ' · ' + (hostinfo.files || 0) + ' 个文件'],
      ['运行日志', fmtBytes(logs.bytes) + ' · ' + ((logs.files || []).length) + ' 个文件'],
    ];
    box.innerHTML = rows.map((r, i) => '<div class="maint-stat' + (i === rows.length - 1 ? ' maint-wide' : '') + '"><span class="maint-k">' + esc(r[0]) + '</span><b>' + esc(r[1]) + '</b></div>').join('');
    const detail = $('#maintRecordsDetail');
    if (detail) {
      const hist = records.history || {};
      const rep = records.report || {};
      const fx = records.fixes || {};
      detail.textContent = Object.keys(records).length
        ? '主体数据明细：会话历史 ' + fmtBytes(hist.bytes) + '（' + (hist.messages || 0) + ' 条消息） · 导出报告 ' + fmtBytes(rep.bytes) + '（' + (rep.entries || 0) + ' 条记录） · 修改方案 ' + fmtBytes(fx.bytes) + '（' + (fx.count || 0) + ' 个）'
        : '';
    }
  }

  async function refreshMaintenance() {
    try {
      const r = await api('/api/maintenance');
      renderMaintenance((r && r.stats) || r);
      if (r && r.policy) fillMaintenancePolicy(r.policy);
    } catch (e) {
      const el = $('#maintResult');
      if (el) { el.className = 'cfg-test-result err'; el.textContent = '读取运行数据失败：' + (e.message || e); }
    }
  }

  function openMaintenance() {
    $('#maintResult').textContent = '';
    $('#maintResult').className = 'cfg-test-result muted';
    $('#maintenanceModal').classList.remove('hidden');
    setMaintBusy(false);
    refreshMaintenance();
  }

  function closeMaintenance() { $('#maintenanceModal').classList.add('hidden'); }

  async function openDataDir() {
    const el = $('#maintResult');
    el.className = 'cfg-test-result muted';
    el.textContent = '正在打开数据目录…';
    try {
      const r = await api('/api/maintenance/open-data-dir', { method: 'POST', body: {} });
      el.className = 'cfg-test-result ok';
      el.textContent = '已打开数据目录：' + ((r && r.path) || 'data');
    } catch (e) {
      el.className = 'cfg-test-result err';
      el.textContent = '打开数据目录失败：' + (e.message || e);
    }
  }

  async function saveMaintenancePolicy() {
    const el = $('#maintResult');
    const pol = readMaintenanceInputs();
    el.className = 'cfg-test-result muted';
    el.textContent = '正在保存保留策略…';
    try {
      const r = await api('/api/maintenance/policy', { method: 'POST', body: pol });
      fillMaintenancePolicy((r && r.policy) || pol);
      el.className = 'cfg-test-result ok';
      el.textContent = '保留策略已保存：后续预览、清理与下次启动自动清理均按此策略执行。';
      refreshMaintenance();
    } catch (e) {
      el.className = 'cfg-test-result err';
      el.textContent = '保存保留策略失败：' + (e.message || e);
    }
  }

  async function runMaintenanceCleanup(targets) {
    if (state.maintBusy) return;
    const el = $('#maintResult');
    const pol = readMaintenanceInputs();
    const body = { targets: targets.slice() };
    if (targets.indexOf('backups') >= 0) {
      body.keep_days = pol.backup_keep_days;
      body.keep_latest = pol.backup_keep_latest;
    }
    if (targets.indexOf('screenshots') >= 0) {
      body.screenshots_days = pol.screenshot_keep_days;
      body.screenshots_latest = pol.screenshot_keep_latest;
    }
    if (targets.indexOf('hostinfo') >= 0) {
      body.hostinfo_days = pol.hostinfo_keep_days;
      body.hostinfo_latest = pol.hostinfo_keep_latest;
    }
    state.maintBusy = true;
    setMaintBusy(true);
    try {
      el.className = 'cfg-test-result muted';
      el.textContent = '正在统计将清理的内容…';
      const pv = await api('/api/maintenance/preview', { method: 'POST', body });
      const acts = (pv && pv.preview && pv.preview.actions) || {};
      const lines = [];
      if (acts.backups) {
        lines.push('旧备份：清理 ' + (acts.backups.removed || 0) + ' 个（释放 ' + fmtBytes(acts.backups.freed) + '）；保留最近 ' +
          pol.backup_keep_days + ' 天且至少最近 ' + pol.backup_keep_latest + ' 个，待确认/执行中/还原中方案的执行前快照始终保留');
      }
      if (acts.tmp) lines.push('临时文件 data/tmp：清理 ' + (acts.tmp.removed || 0) + ' 个（释放 ' + fmtBytes(acts.tmp.freed) + '）');
      if (acts.screenshots) {
        lines.push('旧截图：清理 ' + (acts.screenshots.removed || 0) + ' 张（释放 ' + fmtBytes(acts.screenshots.freed) + '）；保留最近 ' +
          pol.screenshot_keep_days + ' 天且至少最近 ' + pol.screenshot_keep_latest + ' 张');
      }
      if (acts.hostinfo) {
        lines.push('主机信息报告：清理 ' + (acts.hostinfo.removed || 0) + ' 个（释放 ' + fmtBytes(acts.hostinfo.freed) + '）；保留最近 ' +
          pol.hostinfo_keep_days + ' 天且至少最近 ' + pol.hostinfo_keep_latest + ' 个');
      }
      if (acts.logs) {
        const n = acts.logs.rotated || 0;
        const names = (acts.logs.files || []).join('、');
        lines.push(n
          ? ('运行日志：轮转 ' + n + ' 个超过 2 MB 的日志' + (names ? '（' + names + '）' : '') + '，重命名为 .1～.3 历史文件，保留最近 3 个历史文件，不删除日志内容')
          : '运行日志：当前没有超过 2 MB 的日志，无需轮转（不会删除日志内容）');
      }
      const ok = confirm('将对以下运行数据执行清理：\n\n' + lines.map((x) => '· ' + x).join('\n') +
        '\n\n清理只影响上述运行数据，不会改动会话历史、导出报告、修改方案和操作记录。\n\n是否继续？');
      if (!ok) {
        el.className = 'cfg-test-result muted';
        el.textContent = '已取消清理';
        return;
      }
      el.textContent = '正在清理…';
      const r = await api('/api/maintenance/cleanup', { method: 'POST', body });
      const actions = (r && r.result && r.result.actions) || {};
      const parts = [];
      if (actions.backups) parts.push('清理旧备份 ' + (actions.backups.removed || 0) + ' 个（释放 ' + fmtBytes(actions.backups.freed) + '）');
      if (actions.tmp) parts.push('临时文件 ' + (actions.tmp.removed || 0) + ' 个');
      if (actions.screenshots) parts.push('旧截图 ' + (actions.screenshots.removed || 0) + ' 张');
      if (actions.hostinfo) parts.push('主机信息 ' + (actions.hostinfo.removed || 0) + ' 个');
      if (actions.logs) parts.push('日志轮转 ' + (actions.logs.rotated || 0) + ' 个');
      el.className = 'cfg-test-result ok';
      el.textContent = '清理完成：' + (parts.join('；') || '无需清理');
      if (r && r.result && r.result.stats) renderMaintenance(r.result.stats);
    } catch (e) {
      el.className = 'cfg-test-result err';
      el.textContent = '清理失败：' + (e.message || e);
    } finally {
      state.maintBusy = false;
      setMaintBusy(false);
    }
  }

  /* ============================================================
     数据备份与还原（v3.0.58 第 3 项）
     ============================================================ */
  const backupState = { items: [], selected: '', busy: false, keep: 20, auto: null };
  const BACKUP_LABEL_TEXT = { manual: '手动', auto: '自动', import: '导入', 'pre-restore': '还原前' };

  function backupLabelChip(label) {
    const raw = String(label || '').trim().toLowerCase();
    if (!raw) return '';
    return BACKUP_LABEL_TEXT[raw] || raw.slice(0, 12);
  }

  function backupChipKind(label) {
    const raw = String(label || '').trim().toLowerCase();
    if (raw === 'manual') return ' success';
    if (raw === 'auto') return ' info';
    if (raw === 'import') return ' warning';
    return ' neutral';
  }

  function backupAutoText(auto) {
    const a = auto || {};
    const hours = Number(a.interval_hours === undefined ? 24 : a.interval_hours);
    if (!Number.isFinite(hours) || hours <= 0) return '自动备份：已关闭（间隔为 0）';
    if (a.enabled === false) return '自动备份：已关闭';
    const hoursText = Math.abs(hours - Math.round(hours)) < 0.001 ? String(Math.round(hours)) : String(hours);
    const remain = Number(a.hours_remaining || 0);
    const when = remain <= 0 ? '即将执行' : '下次约 ' + remain + ' 小时后';
    const last = a.last_backup_at ? ' · 上次 ' + a.last_backup_at : '';
    return '自动备份：已开启 · 每 ' + hoursText + ' 小时（' + when + last + '）';
  }

  function backupItemLine(b) {
    const parts = [];
    if (b.created_at) parts.push('创建 ' + b.created_at);
    parts.push((b.files || 0) + ' 个文件');
    parts.push(fmtBytes(b.bytes || 0));
    return parts.join(' · ');
  }

  function visibleDataBackups() {
    const items = backupState.items;
    const kw = String(($('#dataBackupSearch') && $('#dataBackupSearch').value) || '').trim().toLowerCase();
    const filter = String(($('#dataBackupFilter') && $('#dataBackupFilter').value) || 'all');
    return items.filter((b) => {
      const label = String(b.label || '').toLowerCase();
      if (filter === 'manual' && label !== 'manual') return false;
      if (filter === 'auto' && label !== 'auto') return false;
      if (filter === 'import' && label !== 'import') return false;
      if (filter === 'pre-restore' && label !== 'pre-restore') return false;
      if (filter === 'invalid' && b.valid !== false) return false;
      if (kw) {
        const hay = [b.name, b.label, b.created_at, b.modified_at].map((v) => String(v || '')).join(' ').toLowerCase();
        if (hay.indexOf(kw) < 0) return false;
      }
      return true;
    });
  }

  function renderDataBackups() {
    const box = $('#dataBackupList');
    if (!box) return;
    const items = backupState.items;
    const shown = visibleDataBackups();
    if (backupState.selected && !shown.some((b) => b.name === backupState.selected)) backupState.selected = '';
    if (!backupState.selected && shown.length && shown[0].valid !== false) backupState.selected = String(shown[0].name || '');
    if (!items.length) {
      box.innerHTML = '<div class="audit-empty"><div class="empty-glyph">备</div><strong>暂无数据备份</strong>' +
        '<span>点击「立即备份」创建第一份，或点击「导入备份…」导入外部 ZIP。</span></div>';
    } else if (!shown.length) {
      box.innerHTML = '<div class="audit-empty"><div class="empty-glyph">备</div><strong>没有匹配的数据备份</strong>' +
        '<span>请调整搜索关键词或筛选条件。</span></div>';
    } else {
      box.innerHTML = shown.map((b) => {
        const name = String(b.name || '');
        const sel = name === backupState.selected;
        const chip = backupLabelChip(b.label);
        const chips = (b.valid === false ? '<span class="status-chip danger">校验失败</span>' : '') +
          (chip ? '<span class="status-chip' + backupChipKind(b.label) + '">' + esc(chip) + '</span>' : '');
        return '<button type="button" class="data-backup-item' + (sel ? ' selected' : '') + (b.valid === false ? ' invalid' : '') +
          '" data-backup="' + esc(name) + '" title="' + esc(name) + '">' +
          '<span class="data-backup-main"><span class="data-backup-name">' + esc(name) + '</span>' +
          '<span class="data-backup-meta">' + esc(backupItemLine(b)) + '</span></span>' +
          (chips ? '<span class="data-backup-chips">' + chips + '</span>' : '') + '</button>';
      }).join('');
    }
    const chosen = shown.find((b) => b.name === backupState.selected);
    const restoreBtn = $('#btnDataBackupRestore');
    if (restoreBtn) restoreBtn.disabled = backupState.busy || !chosen || chosen.valid === false;
    const exportBtn = $('#btnDataBackupExport');
    if (exportBtn) exportBtn.disabled = backupState.busy || !chosen;
    const deleteBtn = $('#btnDataBackupDelete');
    if (deleteBtn) deleteBtn.disabled = backupState.busy || !chosen;
    const createBtn = $('#btnDataBackupCreate');
    if (createBtn) createBtn.disabled = backupState.busy;
    const list = $('#dataBackupCount');
    if (list) list.textContent = '共 ' + items.length + ' 份数据备份' +
      (shown.length !== items.length ? '（当前显示 ' + shown.length + ' 份）' : '') +
      '（保留最近 ' + backupState.keep + ' 份，目录：data/data_backups）';
    const autoInfo = $('#dataBackupAutoInfo');
    if (autoInfo) autoInfo.textContent = backupState.auto ? backupAutoText(backupState.auto) : '';
  }

  function fillDataBackupPolicy(policy) {
    const p = policy || {};
    const auto = $('#dataBackupAuto');
    const interval = $('#dataBackupInterval');
    if (auto) auto.checked = (p.data_backup_enabled === undefined ? 1 : Number(p.data_backup_enabled)) === 1;
    if (interval) interval.value = String(p.data_backup_interval_hours === undefined ? 24 : p.data_backup_interval_hours);
  }

  async function refreshDataBackups() {
    const r = await api('/api/data/backups');
    backupState.items = (r && Array.isArray(r.backups)) ? r.backups : [];
    backupState.keep = (r && typeof r.keep === 'number') ? r.keep : 20;
    backupState.auto = (r && r.auto) || null;
    renderDataBackups();
  }

  async function openDataBackups() {
    $('#dataBackupModal').classList.remove('hidden');
    const el = $('#dataBackupResult');
    if (el) { el.className = 'cfg-test-result muted'; el.textContent = '正在读取数据备份列表…'; }
    if ($('#dataBackupSearch')) $('#dataBackupSearch').value = '';
    if ($('#dataBackupFilter')) $('#dataBackupFilter').value = 'all';
    try {
      const [listed, maint] = await Promise.all([
        api('/api/data/backups'),
        api('/api/maintenance').catch(() => null),
      ]);
      backupState.items = (listed && Array.isArray(listed.backups)) ? listed.backups : [];
      backupState.keep = (listed && typeof listed.keep === 'number') ? listed.keep : 20;
      backupState.auto = (listed && listed.auto) || null;
      if (maint && maint.policy) fillDataBackupPolicy(maint.policy);
      renderDataBackups();
      if (el) { el.className = 'cfg-test-result muted'; el.textContent = backupState.items.length ? '' : '暂无数据备份，点击「立即备份」创建。'; }
    } catch (e) {
      if (el) { el.className = 'cfg-test-result err'; el.textContent = '读取数据备份列表失败：' + (e.message || e); }
    }
  }

  function closeDataBackups() { $('#dataBackupModal').classList.add('hidden'); }

  async function createDataBackup() {
    if (backupState.busy) return;
    const el = $('#dataBackupResult');
    backupState.busy = true;
    renderDataBackups();
    if (el) { el.className = 'cfg-test-result muted'; el.textContent = '正在创建数据备份…'; }
    try {
      const r = await api('/api/data/backup', { method: 'POST', body: { label: 'manual' } });
      const info = (r && r.backup) || {};
      backupState.items = (r && Array.isArray(r.backups)) ? r.backups : backupState.items;
      backupState.keep = (r && typeof r.keep === 'number') ? r.keep : backupState.keep;
      backupState.auto = (r && r.auto) || backupState.auto;
      backupState.selected = String(info.name || backupState.selected || '');
      backupState.busy = false;
      renderDataBackups();
      if (el) {
        el.className = 'cfg-test-result ok';
        el.textContent = '已创建数据备份：' + (info.name || '') + '（' + (info.files || 0) + ' 个文件，' + fmtBytes(info.bytes || 0) + '）';
      }
      toastOk('已创建数据备份', 2000);
    } catch (e) {
      backupState.busy = false;
      renderDataBackups();
      if (el) { el.className = 'cfg-test-result err'; el.textContent = '创建数据备份失败：' + (e.message || e); }
    }
  }

  async function restoreSelectedDataBackup() {
    if (backupState.busy) return;
    const el = $('#dataBackupResult');
    const chosen = backupState.items.find((b) => b.name === backupState.selected);
    if (!chosen) { if (el) { el.className = 'cfg-test-result err'; el.textContent = '请先选择要还原的数据备份'; } return; }
    if (chosen.valid === false) { if (el) { el.className = 'cfg-test-result err'; el.textContent = '所选备份清单校验失败，无法还原'; } return; }
    backupState.busy = true;
    renderDataBackups();
    if (el) { el.className = 'cfg-test-result muted'; el.textContent = '正在分析还原差异…'; }
    let pv = null;
    try {
      const pr = await api('/api/data/restore/preview', { method: 'POST', body: { name: chosen.name } });
      pv = (pr && pr.preview) || {};
    } catch (e) {
      backupState.busy = false;
      renderDataBackups();
      if (el) { el.className = 'cfg-test-result err'; el.textContent = '读取还原差异失败：' + (e.message || e); }
      return;
    }
    backupState.busy = false;
    renderDataBackups();
    const diffLines = []
      .concat((pv.modified || []).slice(0, 5).map((x) => '  · 更新 ' + (x.path || '')))
      .concat((pv.added || []).slice(0, 5).map((x) => '  · 新增 ' + (x.path || '')));
    const ok = confirm('将使用数据备份「' + chosen.name + '」（创建时间 ' + (chosen.created_at || '-') + '，' + (chosen.files || 0) +
      ' 个文件）还原当前数据目录。\n\n差异预览：将更新 ' + (pv.modified_count || 0) + ' 个文件、新增 ' + (pv.added_count || 0) +
      ' 个文件、保持不变 ' + (pv.unchanged || 0) + ' 个；当前另有 ' + (pv.untouched_count || 0) +
      ' 个不在备份中的文件不会被删除。\n' + (diffLines.length ? '\n' + diffLines.join('\n') + '\n' : '') +
      '\n还原前会自动创建一份 pre-restore 安全备份；是否确认还原？');
    if (!ok) { if (el) { el.className = 'cfg-test-result muted'; el.textContent = '已取消还原'; } return; }
    backupState.busy = true;
    renderDataBackups();
    if (el) { el.className = 'cfg-test-result muted'; el.textContent = '正在校验并还原数据备份…'; }
    try {
      const r = await api('/api/data/restore', { method: 'POST', body: { name: chosen.name, confirm: true, safety_backup: true } });
      const res = (r && r.result) || {};
      const integ = res.audit_integrity || {};
      backupState.busy = false;
      await refreshDataBackups();
      if (el) {
        el.className = 'cfg-test-result ok';
        el.textContent = '还原完成：' + (res.restored || 0) + ' 个文件；安全备份 ' + (res.safety_backup || '无') +
          '；审计链校验 ' + (integ.ok ? '通过' : '需检查') + '（' + (integ.checked || 0) + ' 条）';
      }
      refreshFixes(true);
      refreshDevices(false);
    } catch (e) {
      backupState.busy = false;
      renderDataBackups();
      if (el) { el.className = 'cfg-test-result err'; el.textContent = '还原数据备份失败：' + (e.message || e); }
    }
  }

  function exportSelectedDataBackup() {
    if (backupState.busy) return;
    const el = $('#dataBackupResult');
    const chosen = backupState.items.find((b) => b.name === backupState.selected);
    if (!chosen) { if (el) { el.className = 'cfg-test-result err'; el.textContent = '请先在列表中选择要导出的数据备份'; } return; }
    const name = String(chosen.name || '');
    const a = document.createElement('a');
    a.href = '/api/data/backup/download?name=' + encodeURIComponent(name);
    a.download = name || 'data-backup.zip';
    document.body.appendChild(a);
    a.click();
    a.remove();
    if (el) { el.className = 'cfg-test-result ok'; el.textContent = '已开始导出数据备份：' + name + '（由浏览器保存到下载位置）'; }
    toastOk('已开始导出数据备份', 2000);
  }

  function importDataBackupsFromFile(file) {
    if (!file || backupState.busy) return;
    const el = $('#dataBackupResult');
    if (file.size > 20 * 1024 * 1024) {
      if (el) { el.className = 'cfg-test-result err'; el.textContent = 'Web 端上传备份上限 20 MB，较大的备份请使用桌面端「导入备份…」'; }
      return;
    }
    backupState.busy = true;
    renderDataBackups();
    if (el) { el.className = 'cfg-test-result muted'; el.textContent = '正在读取并上传备份文件…'; }
    const reader = new FileReader();
    reader.onload = async () => {
      try {
        const r = await api('/api/data/backup/upload', { method: 'POST', body: {
          filename: file.name || 'backup.zip', data: String(reader.result || ''), label: 'import',
        } });
        const info = (r && r.backup) || {};
        backupState.items = (r && Array.isArray(r.backups)) ? r.backups : backupState.items;
        backupState.keep = (r && typeof r.keep === 'number') ? r.keep : backupState.keep;
        backupState.auto = (r && r.auto) || backupState.auto;
        backupState.selected = String(info.name || backupState.selected || '');
        backupState.busy = false;
        renderDataBackups();
        if (el) {
          el.className = 'cfg-test-result ok';
          el.textContent = '已导入数据备份：' + (info.name || '') + '（' + (info.files || 0) + ' 个文件，' + fmtBytes(info.bytes || 0) + '）';
        }
        toastOk('已导入数据备份', 2000);
      } catch (e) {
        backupState.busy = false;
        renderDataBackups();
        if (el) { el.className = 'cfg-test-result err'; el.textContent = '导入数据备份失败：' + (e.message || e); }
      }
    };
    reader.onerror = () => {
      backupState.busy = false;
      renderDataBackups();
      if (el) { el.className = 'cfg-test-result err'; el.textContent = '读取本地备份文件失败'; }
    };
    reader.readAsDataURL(file);
  }

  async function deleteSelectedDataBackup() {
    if (backupState.busy) return;
    const el = $('#dataBackupResult');
    const chosen = backupState.items.find((b) => b.name === backupState.selected);
    if (!chosen) { if (el) { el.className = 'cfg-test-result err'; el.textContent = '请先在列表中选择要删除的数据备份'; } return; }
    const ok = confirm('将永久删除数据备份「' + chosen.name + '」（' + (chosen.files || 0) + ' 个文件，' + fmtBytes(chosen.bytes || 0) +
      '）。\n\n删除后无法恢复；如需保留请先使用「导出所选…」保存到其他位置。\n是否确认删除？');
    if (!ok) { if (el) { el.className = 'cfg-test-result muted'; el.textContent = '已取消删除'; } return; }
    backupState.busy = true;
    renderDataBackups();
    if (el) { el.className = 'cfg-test-result muted'; el.textContent = '正在删除数据备份…'; }
    try {
      const r = await api('/api/data/backups/delete', { method: 'POST', body: { name: chosen.name } });
      backupState.items = (r && Array.isArray(r.backups)) ? r.backups : backupState.items;
      backupState.keep = (r && typeof r.keep === 'number') ? r.keep : backupState.keep;
      backupState.auto = (r && r.auto) || backupState.auto;
      backupState.busy = false;
      if (backupState.selected === chosen.name) backupState.selected = '';
      renderDataBackups();
      if (el) { el.className = 'cfg-test-result ok'; el.textContent = '已删除数据备份：' + chosen.name; }
      toastOk('已删除数据备份', 2000);
    } catch (e) {
      backupState.busy = false;
      renderDataBackups();
      if (el) { el.className = 'cfg-test-result err'; el.textContent = '删除数据备份失败：' + (e.message || e); }
    }
  }

  async function saveDataBackupPolicy() {
    const el = $('#dataBackupResult');
    const auto = $('#dataBackupAuto');
    const intervalEl = $('#dataBackupInterval');
    let hours = parseInt((intervalEl && intervalEl.value) || '24', 10);
    if (!Number.isFinite(hours)) hours = 24;
    hours = Math.max(0, Math.min(720, hours));
    try {
      const r = await api('/api/maintenance/policy', { method: 'POST', body: {
        data_backup_enabled: auto && auto.checked ? 1 : 0,
        data_backup_interval_hours: hours,
      } });
      const pol = (r && r.policy) || {};
      fillDataBackupPolicy(pol);
      try { await refreshDataBackups(); } catch (e) { /* 忽略刷新失败 */ }
      if (el) {
        el.className = 'cfg-test-result ok';
        el.textContent = '自动备份设置已保存：' + (Number(pol.data_backup_enabled) === 1
          ? '每 ' + pol.data_backup_interval_hours + ' 小时自动备份一次' : '已关闭自动备份');
      }
    } catch (e) {
      if (el) { el.className = 'cfg-test-result err'; el.textContent = '保存自动备份设置失败：' + (e.message || e); }
    }
  }

  const AUDIT_EVENT_LABELS = {
    remote_call: '远程调用', pair_request: '配对请求', pair_result: '配对结果',
    pair_allow: '配对允许', pair_deny: '配对拒绝', pair_required: '未配对访问',
    auth_fail: '认证失败', auth_lock: '认证锁定', connected: '客户端连接',
    trust_revoke: '移除信任', trust_restore: '恢复信任', trust_revoke_all: '全部移除信任',
    transport_fallback: '传输协议回退',
  };

  function auditItemClass(item) {
    const ev = String((item && item.event) || '');
    if (item && item.ok === false) return 'fail';
    if (['error', 'denied', 'timeout'].indexOf(String((item && item.result) || '')) >= 0) return 'fail';
    if (['auth_fail', 'auth_lock', 'pair_require', 'pair_denied', 'pair_required', 'pair_deny'].indexOf(ev) >= 0) return 'warn';
    if ((item && item.ok === true) || String((item && item.result) || '') === 'allowed') return 'ok';
    return '';
  }

  function renderAuditEntries(entries, total, hasMore) {
    const list = $('#auditList');
    const count = $('#auditCount');
    if (!list) return;
    const items = Array.isArray(entries) ? entries : [];
    const totalN = (typeof total === 'number') ? total : items.length;
    if (count) {
      let text = '共 ' + totalN + ' 条记录';
      if (items.length < totalN) text += '，已加载 ' + items.length + ' 条';
      if (hasMore) text += '（每次加载 200 条）';
      count.textContent = text;
    }
    const more = $('#btnAuditMore');
    if (more) more.classList.toggle('hidden', !hasMore);
    if (!items.length) {
      list.innerHTML = '<div class="audit-empty">暂无符合条件的审计记录。</div>';
      return;
    }
    list.innerHTML = items.map((item) => {
      const ev = String((item && item.event) || '');
      const label = AUDIT_EVENT_LABELS[ev] || ev || '未知事件';
      const tagCls = auditItemClass(item);
      const parts = [];
      const did = String((item && item.device_id) || '');
      const dname = String((item && item.device_name) || '');
      if (dname || did) parts.push('设备：' + (dname && did && dname !== did ? dname + '（' + did + '）' : (dname || did)));
      if (item && item.host) parts.push('地址：' + item.host + (item.port ? ':' + item.port : ''));
      if (item && item.method) parts.push('方法：' + item.method);
      if (item && item.kind) parts.push('类型：' + item.kind);
      if (item && typeof item.ok === 'boolean') parts.push('结果：' + (item.ok ? '成功' : '失败'));
      if (item && item.result) parts.push('结果：' + item.result);
      if (item && item.error) parts.push('错误：' + item.error);
      if (item && item.summary) parts.push('摘要：' + item.summary);
      if (item && item.duration_ms) parts.push('耗时：' + item.duration_ms + ' ms');
      return '<div class="audit-item ' + tagCls + '"><div class="audit-head"><span class="audit-tag">' + esc(label) +
        '</span><span class="audit-time">' + esc((item && item.time) || '-') + '</span></div>' +
        (parts.length ? '<div class="audit-meta">' + esc(parts.join(' · ')) + '</div>' : '') + '</div>';
    }).join('');
  }

  function fillAuditDevices() {
    const sel = $('#auditDevice');
    if (!sel) return;
    const cur = sel.value || '';
    const opts = ['<option value="">全部设备</option>'];
    (state.devices || []).forEach((d) => {
      const id = String((d && d.id) || '');
      if (!id || id === 'local') return;
      const label = String((d && (d.name || d.host)) || id);
      opts.push('<option value="' + esc(id) + '">' + esc(label) + '（' + esc(id) + '）</option>');
    });
    sel.innerHTML = opts.join('');
    sel.value = cur;
    if (sel.value !== cur) sel.value = '';
  }

  function auditRangeSince() {
    const el = $('#auditRange');
    const raw = el ? String(el.value || '') : '';
    if (!raw) return '';
    const days = parseFloat(raw);
    if (!Number.isFinite(days) || days <= 0) return '';
    const d = new Date(Date.now() - days * 86400 * 1000);
    const p = (n) => String(n).padStart(2, '0');
    return d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate()) + ' ' +
      p(d.getHours()) + ':' + p(d.getMinutes()) + ':' + p(d.getSeconds());
  }

  function auditQueryString(extra) {
    const dev = ($('#auditDevice') && $('#auditDevice').value) || '';
    const ev = ($('#auditEvent') && $('#auditEvent').value) || '';
    const since = auditRangeSince();
    const qs = ['limit=200', 'offset=' + encodeURIComponent(String((extra && extra.offset) || 0))];
    if (dev) qs.push('device_id=' + encodeURIComponent(dev));
    if (ev) qs.push('event=' + encodeURIComponent(ev));
    if (since) qs.push('since=' + encodeURIComponent(since));
    if (extra && extra.format) qs.push('format=' + encodeURIComponent(extra.format));
    return qs.join('&');
  }

  async function refreshAudit(append) {
    const count = $('#auditCount');
    const isAppend = append === true;
    if (count && !isAppend) count.textContent = '正在读取审计日志…';
    try {
      const offset = isAppend ? state.auditEntries.length : 0;
      const r = await api('/api/remote/audit?' + auditQueryString({ offset: offset }));
      const entries = (r && r.entries) || [];
      state.auditEntries = isAppend ? state.auditEntries.concat(entries) : entries;
      state.auditTotal = (r && typeof r.total === 'number') ? r.total : state.auditEntries.length;
      state.auditHasMore = !!(r && r.has_more);
      if (r && r.integrity && typeof r.integrity === 'object') state.auditIntegrity = r.integrity;
      renderAuditEntries(state.auditEntries, state.auditTotal, state.auditHasMore);
      renderAuditSecurityInfo();
    } catch (e) {
      if (count) count.textContent = '读取审计日志失败：' + (e.message || e);
    }
  }

  function renderAuditSecurityInfo() {
    const el = $('#auditSecurityInfo');
    if (!el) return;
    const sec = state.auditSecurity || {};
    const integ = state.auditIntegrity || {};
    const parts = [];
    if (Object.keys(integ).length) {
      let it = '审计链' + (integ.ok ? '校验通过' : '发现异常') + '（HMAC ' + (integ.checked || 0) + ' 条';
      if (integ.unverified) it += '，待验证 ' + integ.unverified + ' 条';
      it += '）';
      parts.push(it);
    }
    if (Object.keys(sec).length) {
      parts.push('AES-GCM：' + (sec.aes_gcm_backend || '-') + (sec.allow_legacy_v2 ? ' · 允许回退 v2' : ' · 已禁用 v2'));
    }
    el.textContent = parts.join(' · ');
  }

  async function refreshAuditSecurity() {
    try {
      const sec = await api('/api/remote/security');
      state.auditSecurity = sec || {};
      const allow = $('#auditAllowV2');
      if (allow) allow.checked = !!(sec && sec.allow_legacy_v2);
      const auto = $('#auditAuto');
      if (sec && sec.allow_legacy_v2 === undefined && auto) { /* keep */ }
      renderAuditSecurityInfo();
    } catch (e) { /* 忽略：旧服务端可能没有该接口 */ }
  }

  async function toggleAuditAllowV2() {
    const allow = $('#auditAllowV2');
    const count = $('#auditCount');
    if (!allow) return;
    allow.disabled = true;
    try {
      const r = await api('/api/remote/security', { method: 'POST', body: { allow_legacy_v2: !!allow.checked } });
      state.auditSecurity = r || {};
      allow.checked = !!(r && r.allow_legacy_v2);
      renderAuditSecurityInfo();
      if (count) {
        count.textContent = '远程传输设置已保存：' + (r && r.allow_legacy_v2
          ? '允许回退 v2（签名 + 防重放，无传输加密）' : '已禁用回退 v2（最低仅接受 v3/v4 加密传输）');
      }
    } catch (e) {
      allow.checked = !allow.checked;
      if (count) count.textContent = '保存远程传输设置失败：' + (e.message || e);
    } finally {
      allow.disabled = false;
    }
  }

  async function exportAuditAnchor() {
    const count = $('#auditCount');
    const btn = $('#btnAuditAnchor');
    if (btn) btn.disabled = true;
    try {
      const r = await api('/api/remote/audit/anchor', { method: 'POST', body: { label: 'manual' } });
      const anchor = (r && r.anchor) || {};
      const head = String(anchor.head || '');
      if (count) {
        count.textContent = '已导出审计锚点：' + (anchor.name || '') + '（链头 ' + head.slice(0, 16) +
          (head.length > 16 ? '…' : '') + '，共 ' + (anchor.checked || 0) + ' 条记录）';
      }
      toast('已导出审计锚点：' + (anchor.name || ''), 2600);
    } catch (e) {
      if (count) count.textContent = '导出审计锚点失败：' + (e.message || e);
      toast('导出审计锚点失败：' + (e.message || e), 3200);
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  function resetAuditAndRefresh() {
    state.auditEntries = [];
    state.auditTotal = 0;
    state.auditHasMore = false;
    refreshAudit(false);
  }

  function syncAuditAutoTimer() {
    if (state.auditAutoTimer) {
      clearInterval(state.auditAutoTimer);
      state.auditAutoTimer = null;
    }
    const autoEl = $('#auditAuto');
    const modal = $('#auditModal');
    if (autoEl && autoEl.checked && modal && !modal.classList.contains('hidden')) {
      state.auditAutoTimer = setInterval(() => {
        if (!document.hidden && modal && !modal.classList.contains('hidden')) refreshAudit(false);
      }, 5000);
    }
  }

  function openAuditModal() {
    fillAuditDevices();
    $('#auditModal').classList.remove('hidden');
    resetAuditAndRefresh();
    refreshAuditSecurity();
    syncAuditAutoTimer();
  }

  function closeAuditModal() {
    $('#auditModal').classList.add('hidden');
    if (state.auditAutoTimer) {
      clearInterval(state.auditAutoTimer);
      state.auditAutoTimer = null;
    }
  }

  async function exportAuditCsv() {
    try {
      const res = await fetch('/api/remote/audit?' + auditQueryString({ format: 'csv' }), { headers: authHeaders() });
      if (!res.ok) throw new Error('HTTP ' + res.status);
      const blob = await res.blob();
      const now = new Date();
      const p = (n) => String(n).padStart(2, '0');
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = '远程审计日志_' + now.getFullYear() + p(now.getMonth() + 1) + p(now.getDate()) + '_' + p(now.getHours()) + p(now.getMinutes()) + '.csv';
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 3000);
      toast('已导出审计日志 CSV（' + state.auditEntries.length + ' 条当前筛选记录）');
    } catch (e) {
      toast('导出审计日志失败：' + (e.message || e), 4200);
    }
  }

  async function clearAuditLog() {
    const count = $('#auditCount');
    const shown = state.auditEntries.length;
    const total = state.auditTotal || shown;
    if (!confirm('确定清空全部远程审计记录吗？\n（含自动轮转出的 .1～.3 历史文件；当前筛选共 ' + total + ' 条、已加载 ' + shown + ' 条，' +
      '清空后无法恢复，不影响修改方案、操作记录和已导出的报告）')) return;
    try {
      const r = await api('/api/remote/audit', { method: 'DELETE' });
      state.auditEntries = [];
      state.auditTotal = 0;
      state.auditHasMore = false;
      renderAuditEntries([], 0, false);
      if (count) count.textContent = '已清空 ' + ((r && r.removed) || 0) + ' 条审计记录（含轮转文件）';
      toast('已清空 ' + ((r && r.removed) || 0) + ' 条远程审计记录');
    } catch (e) {
      if (count) count.textContent = '清空失败：' + (e.message || e);
    }
  }

  /* ============================================================
     连接其他电脑（远程协助）
     ============================================================ */
  function showConnError(msg) {
    const box = $('#connError');
    box.textContent = msg || '';
    box.classList.toggle('hidden', !msg);
  }

  function openConnectModal() {
    showConnError('');
    $('#connAddr').value = '';
    $('#connCode').value = '';
    $('#connName').value = '';
    const btn = $('#btnDoConnect');
    btn.disabled = false;
    btn.textContent = '连接';
    $('#connectModal').classList.remove('hidden');
    setTimeout(() => $('#connAddr').focus(), 60);
  }

  function closeConnectModal() { $('#connectModal').classList.add('hidden'); }

  // 解析从协助端窗口整段复制/粘贴的连接信息
  function parseAgentText(text) {
    const s = String(text || '');
    const res = { addr: '', code: '' };
    const ma = s.match(/(\d{1,3}(?:\.\d{1,3}){3})\s*[:：]\s*(\d{2,5})/);
    if (ma) res.addr = ma[1] + ':' + ma[2];
    else {
      const ma2 = s.match(/(\d{1,3}(?:\.\d{1,3}){3})/);
      if (ma2) res.addr = ma2[1];
    }
    const mc = s.match(/配\s*对\s*码\s*[:：]?\s*([0-9A-Za-z][0-9A-Za-z-]{5,23})/);
    if (mc) res.code = mc[1].replace(/[^0-9A-Za-z-]/g, '').toUpperCase();
    else {
      const mc2 = s.match(/\b([0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4})\b/);
      if (mc2) res.code = mc2[1].toUpperCase();
    }
    return res;
  }

  function handleConnPaste(e) {
    const cd = e.clipboardData || window.clipboardData;
    const text = cd ? (cd.getData('text') || '') : '';
    if (!text) return;
    const parsed = parseAgentText(text);
    const targetId = e.target && e.target.id;
    if (parsed.addr && parsed.code) {
      e.preventDefault();
      $('#connAddr').value = parsed.addr;
      $('#connCode').value = parsed.code;
      showConnError('');
      $('#btnDoConnect').focus();
    } else if (targetId === 'connAddr' && parsed.addr) {
      e.preventDefault();
      $('#connAddr').value = parsed.addr;
    } else if (targetId === 'connCode' && parsed.code) {
      e.preventDefault();
      $('#connCode').value = parsed.code;
    }
  }

  async function doConnect() {
    showConnError('');
    const addr = $('#connAddr').value.trim();
    const code = $('#connCode').value.trim();
    const name = $('#connName').value.trim();
    if (!addr) { showConnError('请填写对方窗口里的连接地址（IP:端口）'); $('#connAddr').focus(); return; }
    if (!code) { showConnError('请填写对方窗口里的配对码'); $('#connCode').focus(); return; }
    const btn = $('#btnDoConnect');
    btn.disabled = true;
    btn.textContent = '连接中…';
    try {
      const r = await api('/api/devices', { method: 'POST', body: { host: addr, code: code, name: name } });
      const dev = r.device;
      resetRemoteCmdConfirm(dev && dev.id);
      closeConnectModal();
      await refreshDevices(true);
      const switched = setActiveDevice(dev.id);
      toast('已连接远程设备「' + dev.name + '」' +
        (switched ? '，后续排查与修复都将在对方电脑上执行' : '，但当前正在诊断中，请先停止生成或等待完成后再切换主机'), 4000);
    } catch (e) {
      showConnError(e.message || String(e));
      btn.disabled = false;
      btn.textContent = '连接';
    }
  }

  async function downloadAgentZip() {
    if (desktop) { nativePost('save-agent-script'); return; }
    try {
      const res = await fetch('/api/remote/script');
      if (!res.ok) throw new Error('HTTP ' + res.status);
      const blob = await res.blob();
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = 'Windows AI助手-协助脚本.zip';
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 3000);
      toast('协助脚本包已下载：发给需要帮助的人，对方解压后双击「启动协助.cmd」', 4200);
    } catch (e) {
      toast('下载协助脚本失败：' + (e.message || e), 4200);
    }
  }

  async function onDeviceListClick(e) {
    const actBtn = e.target.closest('button[data-act]');
    if (actBtn) {
      e.stopPropagation();
      const id = actBtn.dataset.id;
      const act = actBtn.dataset.act;
      const dev = state.devices.find((d) => d.id === id);
      if (!dev) return;
      if (state.busy && (act === 'disconnect' || act === 'remove' || act === 'reconnect')) {
        toast('当前正在诊断中，请先停止生成或等待完成后再操作主机');
        return;
      }
      if (act === 'disconnect') {
        try {
          await api('/api/devices/' + encodeURIComponent(id) + '/disconnect', { method: 'POST', body: {} });
        } catch (err) {
          toast('断开失败：' + ((err && err.message) || err));
          return;
        }
        resetRemoteCmdConfirm(id);
        if (state.activeDeviceId === id) setActiveDevice('local');
        state.lastDevicesJson = '';
        await refreshDevices(false);
        toast('已断开与「' + dev.name + '」的连接（不再自动探测该设备；点「重连」即可恢复）', 3800);
      } else if (act === 'reconnect') {
        await reconnectDevice(id);
      } else if (act === 'group') {
        openGroupModal(id);
      } else if (act === 'remove') {
        if (!confirm('从设备列表中删除设备「' + dev.name + '」的记录？（仅删除本机保存的连接信息，不会卸载或关闭对方电脑上的协助端）')) return;
        try {
          await api('/api/devices/' + encodeURIComponent(id), { method: 'DELETE' });
        } catch (err) {
          toast('移除失败：' + (err.message || err));
          return;
        }
        resetRemoteCmdConfirm(id);
        if (state.activeDeviceId === id) setActiveDevice('local');
        state.lastDevicesJson = '';
        await refreshDevices(false);
        toast('已删除设备「' + dev.name + '」的记录（对方协助端不受影响）');
      }
      return;
    }
    const card = e.target.closest('.device-card');
    if (!card) return;
    const id = card.dataset.device;
    if (id === state.activeDeviceId) return;
    if (id !== 'local' && !state.devices.find((d) => d.id === id)) return;
    if (!setActiveDevice(id)) return;
    const dev = activeDevice();
    if (dev) {
      if (dev.disconnected) toast('已选择远程设备「' + dev.name + '」，但它已断开连接：点击「重连」恢复连接', 4000);
      else if (dev.online === false) toast('已选择远程设备「' + dev.name + '」，但它当前离线：请确认对方协助端仍在运行，或点击「重连」', 4000);
      else toast('已切换到远程设备「' + dev.name + '」：后续体检、AI诊断与修复都将在对方电脑上执行', 3600);
    } else {
      toast('已切换回本机（' + ((state.status || {}).hostname || '') + '）', 2600);
    }
  }

  /* ============================================================
     设备分组管理弹窗（新建 / 重命名 / 删除 / 为设备选择分组）
     ============================================================ */
  function showGroupError(msg) {
    const box = $('#groupError');
    if (!box) return;
    box.textContent = msg || '';
    box.classList.toggle('hidden', !msg);
  }

  function resetGroupRename() {
    state.groupRenameId = '';
    const inp = $('#groupNewName');
    if (inp) inp.value = '';
    const btn = $('#btnCreateGroup');
    if (btn) btn.textContent = '新建分组';
    const cancel = $('#btnCancelGroupRename');
    if (cancel) cancel.classList.add('hidden');
    showGroupError('');
  }

  function openGroupModal(deviceId) {
    state.groupPickDeviceId = deviceId || '';
    state.groupRenameId = '';
    const inp = $('#groupNewName');
    if (inp) inp.value = '';
    const btn = $('#btnCreateGroup');
    if (btn) btn.textContent = '新建分组';
    const cancel = $('#btnCancelGroupRename');
    if (cancel) cancel.classList.add('hidden');
    showGroupError('');
    const dev = deviceId ? state.devices.find((d) => d.id === deviceId) : null;
    $('#groupModalTitle').textContent = dev ? ('设备分组 · ' + dev.name) : '设备分组管理';
    renderGroupList();
    $('#groupModal').classList.remove('hidden');
    setTimeout(() => { const el = $('#groupNewName'); if (el) el.focus(); }, 60);
  }

  function closeGroupModal() {
    $('#groupModal').classList.add('hidden');
    state.groupPickDeviceId = '';
    state.groupRenameId = '';
  }

  function renderGroupList() {
    const box = $('#groupList');
    if (!box) return;
    const dev = state.groupPickDeviceId ? state.devices.find((d) => d.id === state.groupPickDeviceId) : null;
    const curGid = dev ? String(dev.group_id || '') : null;
    const counts = {};
    state.devices.forEach((d) => {
      const gid = String(d.group_id || '');
      counts[gid] = (counts[gid] || 0) + 1;
    });
    let html = '';
    if (dev) {
      html += '<div class="group-list-title">把设备「' + esc(dev.name) + '」加入分组：</div>' +
        '<div class="group-row' + (curGid === '' ? ' current' : '') + '">' +
          '<button class="group-pick" data-gid="">' + (curGid === '' ? '✓ ' : '') + '未分组</button>' +
          '<span class="group-count">' + (counts[''] || 0) + ' 台</span>' +
        '</div>';
    } else {
      html += '<div class="group-list-title">全部分组</div>';
    }
    (state.groups || []).forEach((g) => {
      const gid = String(g.id || '');
      const nameHtml = dev
        ? '<button class="group-pick" data-gid="' + esc(gid) + '">' + (curGid === gid ? '✓ ' : '') + esc(g.name) + '</button>'
        : '<span class="group-name">' + esc(g.name) + '</span>';
      html += '<div class="group-row' + (curGid === gid ? ' current' : '') + '">' + nameHtml +
        '<span class="group-count">' + (counts[gid] || 0) + ' 台</span>' +
        '<button class="g-act" data-gact="rename" data-gid="' + esc(gid) + '">重命名</button>' +
        '<button class="g-act danger" data-gact="delete" data-gid="' + esc(gid) + '">删除</button>' +
        '</div>';
    });
    if (!(state.groups || []).length && !dev) {
      html += '<div class="group-empty">还没有分组：在上方输入分组名称，点「新建分组」创建第一个分组。</div>';
    }
    box.innerHTML = html;
  }

  async function reloadDevicesAndGroups() {
    state.lastDevicesJson = '';
    await refreshDevices(false);
    renderGroupList();
  }

  async function submitGroupForm() {
    showGroupError('');
    const inp = $('#groupNewName');
    const name = inp ? inp.value.trim() : '';
    if (!name) { showGroupError('请填写分组名称'); if (inp) inp.focus(); return; }
    const renaming = !!state.groupRenameId;
    try {
      if (renaming) {
        await api('/api/groups/' + encodeURIComponent(state.groupRenameId) + '/rename', { method: 'POST', body: { name: name } });
        toast('已将分组重命名为「' + name + '」');
      } else {
        await api('/api/groups', { method: 'POST', body: { name: name } });
        toast('已创建分组「' + name + '」');
      }
    } catch (e) {
      showGroupError((e && e.message) || String(e));
      return;
    }
    resetGroupRename();
    await reloadDevicesAndGroups();
    if (inp) setTimeout(() => inp.focus(), 30);
  }

  async function onGroupListClick(e) {
    const pick = e.target.closest('button.group-pick');
    if (pick) {
      const gid = pick.dataset.gid || '';
      const devId = state.groupPickDeviceId;
      if (!devId) return;
      try {
        await api('/api/devices/' + encodeURIComponent(devId) + '/group', { method: 'POST', body: { group_id: gid } });
      } catch (err) {
        showGroupError((err && err.message) || String(err));
        return;
      }
      const dev = state.devices.find((d) => d.id === devId);
      const g = (state.groups || []).find((x) => String(x.id) === gid);
      toast('已将设备「' + (dev ? dev.name : '') + '」移到' + (g ? '「' + g.name + '」' : '「未分组」'));
      await reloadDevicesAndGroups();
      return;
    }
    const act = e.target.closest('button[data-gact]');
    if (!act) return;
    const gid = String(act.dataset.gid || '');
    const g = (state.groups || []).find((x) => String(x.id) === gid);
    if (!g) return;
    if (act.dataset.gact === 'rename') {
      state.groupRenameId = gid;
      const inp = $('#groupNewName');
      if (inp) { inp.value = g.name; inp.focus(); inp.select(); }
      const btn = $('#btnCreateGroup');
      if (btn) btn.textContent = '保存重命名';
      const cancel = $('#btnCancelGroupRename');
      if (cancel) cancel.classList.remove('hidden');
      showGroupError('');
      return;
    }
    if (act.dataset.gact === 'delete') {
      if (!confirm('删除分组「' + g.name + '」？组内设备会移到「未分组」，不会删除设备记录。')) return;
      try {
        await api('/api/groups/' + encodeURIComponent(gid), { method: 'DELETE' });
      } catch (err) {
        showGroupError((err && err.message) || String(err));
        return;
      }
      if (state.groupRenameId === gid) resetGroupRename();
      if (state.deviceGroupFilter === gid) state.deviceGroupFilter = 'all';
      toast('已删除分组「' + g.name + '」（组内设备已移到「未分组」）');
      await reloadDevicesAndGroups();
    }
  }

  /* ============================================================
     命令行 / 报告 / 新会话 / 截图
     ============================================================ */
  const CMD_PLACEHOLDER = '（输出将显示在这里）';

  function resetRemoteCmdConfirm(id) {
    if (id) state.remoteCmdConfirmed.delete(String(id));
    else state.remoteCmdConfirmed.clear();
  }

  function confirmRemoteCommand(detail) {
    return new Promise((resolve) => {
      const mask = $('#remoteCmdConfirmModal');
      if (!mask) { resolve({ ok: window.confirm(detail), dontAsk: false }); return; }
      $('#remoteCmdConfirmDetail').textContent = detail;
      $('#remoteCmdDontAsk').checked = false;
      remoteCmdResolver = resolve;
      mask.classList.remove('hidden');
      const cancel = $('#btnRemoteCmdCancel');
      if (cancel) cancel.focus();
    });
  }

  function finishRemoteCmd(ok) {
    const mask = $('#remoteCmdConfirmModal');
    if (!mask || mask.classList.contains('hidden')) return;
    const dontAsk = !!ok && $('#remoteCmdDontAsk').checked;
    mask.classList.add('hidden');
    const resolve = remoteCmdResolver;
    remoteCmdResolver = null;
    if (resolve) resolve({ ok: !!ok, dontAsk: dontAsk });
  }

  function cmdOutputRaw() {
    const out = $('#cmdOutput');
    const t = out ? String(out.textContent || '').trim() : '';
    return t === CMD_PLACEHOLDER ? '' : t;
  }

  function cmdSetOutput(text) {
    const out = $('#cmdOutput');
    if (out) out.textContent = text;
  }

  function cmdHistoryStep(delta) {
    const hist = state.cmdHistory || [];
    if (!hist.length) return;
    let pos = Number.isInteger(state.cmdHistPos) ? state.cmdHistPos : hist.length;
    pos = Math.max(0, Math.min(hist.length, pos + delta));
    state.cmdHistPos = pos;
    const input = $('#cmdInput');
    if (input) {
      input.value = pos < hist.length ? hist[pos] : '';
      try { input.setSelectionRange(input.value.length, input.value.length); } catch (e) { /* ignore */ }
    }
  }

  function cmdRemember(text) {
    const hist = (state.cmdHistory || []).filter((h) => h !== text);
    hist.push(text);
    state.cmdHistory = hist.slice(-50);
    state.cmdHistPos = state.cmdHistory.length;
    saveUi({ cmd_history: state.cmdHistory });
  }

  function cmdCopyOutput() {
    const t = cmdOutputRaw();
    if (!t) { toast('暂无可复制的命令输出', 2200); return; }
    copyText(t, '已复制命令输出');
  }

  function cmdSaveOutput() {
    const t = cmdOutputRaw();
    if (!t) { toast('暂无可保存的命令输出', 2200); return; }
    const blob = new Blob([t], { type: 'text/plain;charset=utf-8' });
    const now = new Date();
    const p = (n) => String(n).padStart(2, '0');
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = '命令输出_' + now.getFullYear() + p(now.getMonth() + 1) + p(now.getDate()) + '_' +
      p(now.getHours()) + p(now.getMinutes()) + p(now.getSeconds()) + '.txt';
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 3000);
    toast('已保存命令输出');
  }

  function cmdClearOutput() {
    if (state.cmdRunning) { toast('命令正在执行中，请先停止或等待完成后再清空输出', 2400); return; }
    cmdSetOutput(CMD_PLACEHOLDER);
  }

  async function stopCommand() {
    if (!state.cmdRunning) return;
    const stopBtn = $('#cmdStop');
    if (stopBtn) { stopBtn.disabled = true; stopBtn.textContent = '正在停止…'; }
    try {
      await api('/api/command/stop', { method: 'POST', body: { request_id: state.cmdRequestId || '' } });
      toast('正在取消命令执行（本机会终止 PowerShell 进程树；远程需等待对方返回）…', 2800);
    } catch (e) {
      if (stopBtn) { stopBtn.disabled = false; stopBtn.textContent = '停止'; }
      toast('取消失败：' + (e.message || e), 3200);
    }
  }

  async function runCommand() {
    if (state.cmdRunning) { toast('命令正在执行中，请等待或点击「停止」', 2400); return; }
    const input = $('#cmdInput');
    const cmd = input.value.trim();
    if (!cmd) return;
    if (!requireOnlineDevice()) return;
    const dev = activeDevice();
    const st = state.status || {};
    const tag = dev ? ('[' + dev.name + '] ') : '';
    const elevate = !dev && $('#cmdElevate').checked;
    const targetName = dev
      ? ('远程电脑「' + dev.name + '」（' + dev.host + ':' + dev.port + '）')
      : ('本机「' + (st.hostname || '') + '」');
    const priv = dev
      ? ('权限：' + (dev.elevated ? '管理员（远程设备当前权限）' : '标准用户（远程设备当前权限）'))
      : ('权限：' + (elevate ? '管理员（执行时弹出 UAC 确认）' : '标准用户'));
    const targetDesc = '执行目标：' + targetName + ' · ' + priv;
    const previewCmd = cmd.length > 300 ? (cmd.slice(0, 300) + '…') : cmd;
    if (dev) {
      const key = String(dev.id || '');
      if (!state.remoteCmdConfirmed.has(key)) {
        const res = await confirmRemoteCommand('即将在远程电脑上执行命令，请确认目标设备与权限：\n\n' + targetDesc + '\n命令：' + previewCmd + '\n\n确定执行吗？');
        if (!res.ok) { cmdSetOutput('PS> ' + tag + cmd + '\n\n已取消执行'); return; }
        if (res.dontAsk && key) state.remoteCmdConfirmed.add(key);
      }
    }
    cmdRemember(cmd);
    const out = $('#cmdOutput');
    const runBtn = $('#cmdRun');
    const stopBtn = $('#cmdStop');
    const requestId = 'cmd-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 8);
    state.cmdRunning = true;
    state.cmdRequestId = requestId;
    runBtn.disabled = true;
    runBtn.textContent = '执行中…';
    if (stopBtn) { stopBtn.classList.remove('hidden'); stopBtn.disabled = false; stopBtn.textContent = '停止'; }
    let header = 'PS> ' + tag + cmd + '\n' + targetDesc;
    out.textContent = header + '\n\n正在执行…';
    const t0 = performance.now();
    const invoke = (force) => api('/api/command', {
      method: 'POST',
      body: { command: cmd, elevate: elevate, device_id: activeDeviceIdForApi(), request_id: requestId, force: !!force },
    });
    try {
      let r;
      try {
        r = await invoke(false);
      } catch (err) {
        if (err && err.requires_confirm) {
          const risk = (err.data && err.data.risk) || [];
          const ok = confirm('检测到高风险命令，需确认后才会执行：\n\n' + risk.map((x) => '· ' + x).join('\n') +
            '\n\n' + targetDesc + '\n命令：' + previewCmd + '\n\n确定强制继续执行吗？');
          if (!ok) {
            out.textContent = 'PS> ' + tag + cmd + '\n\n已取消执行（高风险命令未确认）';
            return;
          }
          header = 'PS> ' + tag + cmd + '\n' + targetDesc + '\n风险提示：' + risk.join('；');
          out.textContent = header + '\n\n正在执行…';
          r = await invoke(true);
        } else {
          throw err;
        }
      }
      let text = '';
      if (r.stdout) text += String(r.stdout).trimEnd();
      if (r.stderr) text += (text ? '\n\n[stderr]\n' : '[stderr]\n') + String(r.stderr).trimEnd();
      const ms = Math.round(performance.now() - t0);
      if (r.cancelled) {
        out.textContent = header + '\n状态：已取消 · 耗时 ' + ms + 'ms\n──────────────────────────────\n' + (text || '（已取消，无输出）');
      } else {
        if (!text) text = '（无输出）';
        const flags = [];
        if (r.elevated) flags.push('管理员权限');
        if (r.timed_out) flags.push('已超时');
        out.textContent = header + '\n退出码：' + r.exit_code + (flags.length ? ' · ' + flags.join(' · ') : '') +
          ' · 耗时 ' + ms + 'ms\n──────────────────────────────\n' + text;
      }
      if (dev) refreshDevices(true);
    } catch (e) {
      out.textContent = header + '\n\n执行失败：' + (e.message || e);
    } finally {
      state.cmdRunning = false;
      state.cmdRequestId = '';
      runBtn.disabled = false;
      runBtn.textContent = '执行';
      if (stopBtn) stopBtn.classList.add('hidden');
    }
  }

  /* ============================================================
     SSH 终端（OpenSSH + ConPTY，服务端维护 VT 屏幕，前端按快照绘制）
     ============================================================ */
  const SSH_KEYS = {
    Enter: '\r', Backspace: '\x7f', Tab: '\t', Escape: '\x1b',
    ArrowUp: '\x1b[A', ArrowDown: '\x1b[B', ArrowRight: '\x1b[C', ArrowLeft: '\x1b[D',
    Home: '\x1b[H', End: '\x1b[F', PageUp: '\x1b[5~', PageDown: '\x1b[6~',
    Delete: '\x1b[3~', Insert: '\x1b[2~',
    F1: '\x1bOP', F2: '\x1bOQ', F3: '\x1bOR', F4: '\x1bOS', F5: '\x1b[15~', F6: '\x1b[17~',
    F7: '\x1b[18~', F8: '\x1b[19~', F9: '\x1b[20~', F10: '\x1b[21~', F11: '\x1b[23~', F12: '\x1b[24~',
  };
  const SSH_CTRL = {
    ' ': '\x00', '@': '\x00', '[': '\x1b', '\\': '\x1c', ']': '\x1d', '^': '\x1e', '_': '\x1f', '/': '\x1f', '?': '\x7f',
    '-': '\x1f', '2': '\x00', '3': '\x1b', '4': '\x1c', '5': '\x1d', '6': '\x1e', '7': '\x1f', '8': '\x7f',
  };
  const SSH_IDLE_STATUS = '未连接';
  const SSH_LOG_HINT = '文件名：主机IP-时间戳.log（如 192.168.1.20-20261225-093000.log）';

  const ssh = {
    id: '', cursor: 0, alive: false, status: '', token: 0,
    saved: [], configHosts: [], hostGroups: [], keys: [], info: null, logDir: '', logPath: '',
    settings: null, lineHeight: 18,
    screen: null, history: [], follow: true, renderQueued: false, lastHtml: '', pendingHtml: '',
    inputQueue: [], inputRunning: false, resizeTimer: null, lastCols: 0, lastRows: 0,
    composing: false, hostEditingId: '',
    sideCollapsed: false,
    treeInfo: {}, collapsed: {}, connHost: '', lastLabel: '',
    // v3.0.55：按主机保存独立的 SSH 会话与 AI 执行输出；切换主机只切换视图，不关闭上一台主机的会话
    activeKey: '', hosts: {},
    pwdResolve: null, textResolve: null, confirmResolve: null,
  };

  function sshHostKey(kind, item) {
    const it = item || {};
    if (kind === 'saved') return 'saved:' + String(it.id || (it.host || '') + ':' + (it.port || 22) + ':' + (it.user || ''));
    return 'config:' + String(it.alias || it.label || it.host || '') + ':' + String(it.user || '') + ':' + String(it.port || 22);
  }

  function sshFieldsFromItem(item, kind) {
    const it = item || {};
    const knd = kind === 'config' ? 'config' : 'saved';
    let auth = String(it.auth || '');
    if (!auth && knd === 'config') auth = it.identity_file ? 'key' : 'agent';
    if (['password', 'key', 'agent'].indexOf(auth) < 0) auth = 'password';
    return {
      host: String(it.host || it.alias || ''),
      port: String(it.port || 22),
      user: String(it.user || ''),
      auth: auth,
      key_path: (auth === 'key' && (it.key_path || it.identity_file)) ? String(it.key_path || it.identity_file || '') : '',
      password: (knd !== 'config' && auth === 'password') ? String(it.password || '') : '',
      trust_new: knd !== 'config' ? (typeof it.trust_new === 'boolean' ? it.trust_new : !!((ssh.settings || {}).trust_new !== false)) : !!((ssh.settings || {}).trust_new !== false),
      save_log: knd === 'config' ? !!(ssh.settings && ssh.settings.default_save_log) : !!it.save_log,
      log_dir: knd === 'config' ? '' : String(it.log_dir || ''),
      connection_id: knd === 'saved' ? String(it.id || '') : '',
    };
  }

  function sshTargetTextOf(fields) {
    const f = fields || {};
    const host = String(f.host || '');
    const user = String(f.user || '');
    const port = String(f.port || '22') || '22';
    return (user ? user + '@' : '') + host + (port !== '22' ? ':' + port : '');
  }

  function sshNewAiState() {
    const logEl = document.createElement('div');
    logEl.className = 'ssh-ai-log-inner';
    return {
      running: false, requestId: '', result: null, panelVisible: false,
      statusText: '', statusTone: '', logEl: logEl,
    };
  }

  function sshCreateHostState(key, kind, item) {
    const it = item || {};
    const knd = kind === 'config' ? 'config' : 'saved';
    const fields = sshFieldsFromItem(it, knd);
    const label = knd === 'config'
      ? String(it.label || it.alias || it.host || '')
      : String(it.name || it.host || sshTargetTextOf(fields));
    return {
      key: key, kind: knd, label: label, fields: fields,
      id: '', alive: false, connecting: false, logPath: '', savedLog: '', ended: false, endStatus: '',
      ai: sshNewAiState(),
    };
  }

  function sshActiveHost() {
    return ssh.hosts[ssh.activeKey] || null;
  }

  function sshActiveAi() {
    const hs = sshActiveHost();
    return hs ? hs.ai : null;
  }

  function sshLogHint(text, tone) {
    const el = $('#sshLogHint');
    if (!el) return;
    el.textContent = text || SSH_LOG_HINT;
    el.classList.toggle('ok', tone === 'ok');
    el.classList.toggle('warn', tone === 'warn');
  }

  function sshCells(text) {
    let n = 0;
    for (const ch of String(text || '')) {
      const cp = ch.codePointAt(0);
      if ((cp >= 0x300 && cp <= 0x36f) || cp === 0x200b || cp === 0xfeff) continue;
      n += ((cp >= 0x1100 && cp <= 0x115f) || (cp >= 0x2e80 && cp <= 0xa4cf) || (cp >= 0xac00 && cp <= 0xd7a3) ||
        (cp >= 0xf900 && cp <= 0xfaff) || (cp >= 0xfe30 && cp <= 0xfe6f) || (cp >= 0xff00 && cp <= 0xff60) ||
        (cp >= 0xffe0 && cp <= 0xffe6) || (cp >= 0x1f300 && cp <= 0x1faff)) ? 2 : 1;
    }
    return n;
  }

  function sshSetStatus(text, level) {
    const el = $('#sshStatus');
    const dot = $('#sshDot');
    if (el) {
      el.textContent = text || '';
      el.classList.toggle('err', level === 'err');
      el.classList.toggle('ok', level === 'ok');
    }
    if (dot) dot.className = 'ssh-dot' + (level ? ' ' + level : '');
  }

  function sshCurrentTarget() {
    const host = String(($('#sshHost') || {}).value || '').trim();
    const user = String(($('#sshUser') || {}).value || '').trim();
    const port = String(($('#sshPort') || {}).value || '22').trim() || '22';
    return (user ? user + '@' : '') + host + (port !== '22' ? ':' + port : '');
  }

  function sshCurrentFields() {
    const auth = String(($('#sshAuth') || {}).value || 'password');
    return {
      host: String(($('#sshHost') || {}).value || '').trim(),
      port: String(($('#sshPort') || {}).value || '22').trim() || '22',
      user: String(($('#sshUser') || {}).value || '').trim(),
      auth: auth,
      key_path: auth === 'key' ? String(($('#sshKeyPath') || {}).value || '').trim() : '',
      trust_new: !!($('#sshTrustNew') && $('#sshTrustNew').checked),
      save_log: !!($('#sshSaveLog') && $('#sshSaveLog').checked),
      log_dir: String(($('#sshLogDir') || {}).value || '').trim(),
    };
  }

  function sshAuthChanged() {
    const auth = String(($('#sshAuth') || {}).value || 'password');
    const pw = $('#sshPasswordField');
    const key = $('#sshKeyField');
    if (pw) pw.classList.toggle('hidden', auth !== 'password');
    if (key) key.classList.toggle('hidden', auth !== 'key');
    if (auth === 'key' && ssh.keys.length && !String(($('#sshKeyPath') || {}).value || '').trim()) {
      $('#sshKeyPath').value = ssh.keys[0].path || '';
    }
  }

  function sshSyncButtons() {
    const alive = !!(ssh.id && ssh.alive);
    const cbtn = $('#btnSshConnect');
    if (cbtn) { cbtn.disabled = alive; cbtn.textContent = alive ? '已连接' : '连接'; }
    // v3.0.50：工具栏已移除「断开」按钮（切换主机或在终端输入 exit 即可断开），上传/下载按钮随连接状态启用
    const ubtn = $('#btnSshUpload');
    const dlbtn = $('#btnSshDownload');
    if (ubtn) ubtn.disabled = !alive;
    if (dlbtn) dlbtn.disabled = !alive;
    const ai = sshActiveAi();
    const aiRunning = !!(ai && ai.running);
    const runBtn = $('#btnSshAiRun');
    const stopBtn = $('#btnSshAiStop');
    if (runBtn) runBtn.disabled = !alive || aiRunning;
    if (stopBtn) stopBtn.disabled = !aiRunning;
    sshAiSyncExport();
  }

  function sshApplySettings() {
    const s = ssh.settings || {};
    let size = Number(s.font_size);
    if (!Number.isFinite(size)) size = 13;
    size = Math.max(10, Math.min(20, Math.round(size)));
    ssh.fontSize = size;
    ssh.lineHeight = size + 5;
    try {
      document.documentElement.style.setProperty('--ssh-font-size', size + 'px');
      document.documentElement.style.setProperty('--ssh-line-height', (size + 5) + 'px');
    } catch (e) { /* ignore */ }
    const dirEl = $('#sshLogDir');
    if (dirEl) {
      const def = String(s.default_log_dir || '').trim();
      dirEl.placeholder = def ? ('留空使用默认：' + def) : '留空使用默认日志目录';
    }
    const hDirEl = $('#sshHostLogDir');
    if (hDirEl) {
      const def = String(s.default_log_dir || '').trim();
      hDirEl.placeholder = def ? ('留空使用默认：' + def) : '留空使用默认日志目录';
    }
  }

  function sshApplyDefaultsToForm() {
    if (ssh.id && ssh.alive) return;
    const s = ssh.settings || {};
    const trustEl = $('#sshTrustNew');
    const logEl = $('#sshSaveLog');
    const dirEl = $('#sshLogDir');
    if (trustEl && typeof s.trust_new === 'boolean') trustEl.checked = !!s.trust_new;
    if (logEl) logEl.checked = !!s.default_save_log;
    if (dirEl && !String(dirEl.value || '').trim() && s.default_log_dir) dirEl.value = String(s.default_log_dir);
  }

  function sshFillInfo(info) {
    ssh.info = info || {};
    ssh.saved = Array.isArray(info && info.saved) ? info.saved : [];
    ssh.configHosts = Array.isArray(info && info.config_hosts) ? info.config_hosts : [];
    ssh.hostGroups = Array.isArray(info && info.host_groups)
      ? info.host_groups.map((g) => String(g || '').trim()).filter(Boolean) : [];
    ssh.keys = Array.isArray(info && info.keys) ? info.keys : [];
    ssh.logDir = String((info && info.log_dir) || '');
    if (info && info.settings && typeof info.settings === 'object') ssh.settings = info.settings;
    sshApplySettings();
    const hint = $('#sshKeysHint');
    if (hint) {
      hint.innerHTML = ssh.keys.map((k, i) => '<button type="button" class="ssh-key-chip" data-key-idx="' + i +
        '" title="' + esc(k.path || '') + '">' + esc(k.name || k.path || '') + '</button>').join('');
    }
    sshAuthChanged();
    sshSyncButtons();
    sshRenderHostTree();
    if (!$('#sshHostsModal') || $('#sshHostsModal').classList.contains('hidden') === false) sshHostsRender();
    if (!(ssh.info && ssh.info.available) && !(ssh.id && ssh.alive)) {
      sshSetStatus('未检测到 OpenSSH 客户端（ssh.exe），请先在 Windows「可选功能」中安装 OpenSSH 客户端', 'err');
    }
  }

  async function sshRefreshInfo() {
    try {
      const info = await api('/api/ssh/status');
      sshFillInfo(info);
      return info;
    } catch (e) {
      return null;
    }
  }

  /* ---------- v3.0.30 左侧分组主机列表 + 右键菜单 + 密码 / 分组弹窗 ---------- */
  function sshHostTarget(c) {
    const user = String((c && c.user) || '');
    const host = String((c && (c.host || c.alias)) || '');
    const port = Number((c && c.port) || 22) || 22;
    return (user ? user + '@' : '') + host + (port !== 22 ? ':' + port : '');
  }

  function sshApplyFieldsToInputs(fields) {
    const f = fields || {};
    const hostEl = $('#sshHost');
    const portEl = $('#sshPort');
    const userEl = $('#sshUser');
    const authEl = $('#sshAuth');
    const keyEl = $('#sshKeyPath');
    const pwEl = $('#sshPassword');
    const trustEl = $('#sshTrustNew');
    const saveEl = $('#sshSaveLog');
    const dirEl = $('#sshLogDir');
    if (hostEl) hostEl.value = f.host || '';
    if (portEl) portEl.value = String(f.port || '22');
    if (userEl) userEl.value = f.user || '';
    if (authEl) authEl.value = f.auth || 'password';
    if (keyEl) keyEl.value = f.key_path || '';
    if (pwEl) pwEl.value = f.password || '';
    if (trustEl) trustEl.checked = f.trust_new !== false;
    if (saveEl) saveEl.checked = !!f.save_log;
    if (dirEl) dirEl.value = f.log_dir || '';
    sshAuthChanged();
  }

  function sshSyncActiveToHost() {
    const hs = sshActiveHost();
    if (!hs) return;
    hs.id = ssh.id;
    hs.alive = !!ssh.alive && !!ssh.id;
    hs.logPath = ssh.logPath || '';
  }

  function sshHostStatusFor(hs) {
    if (!hs) return SSH_IDLE_STATUS;
    if (hs.alive && hs.id) return '已恢复 SSH 会话 ' + sshTargetTextOf(hs.fields) + '…';
    if (hs.endStatus) return hs.endStatus;
    if (hs.ended && hs.savedLog) return '已断开 SSH 会话 · 日志已保存：' + hs.savedLog;
    return SSH_IDLE_STATUS;
  }

  function sshSwitchHost(key) {
    const hs = ssh.hosts[key];
    if (!hs) return;
    if (ssh.activeKey === key) {
      sshSyncActiveToHost();
      sshSyncButtons();
      return;
    }
    sshSyncActiveToHost();
    ssh.token += 1; // 停止上一台主机的读取循环，但不关闭服务端 SSH 会话
    ssh.activeKey = key;
    ssh.id = hs.id || '';
    ssh.alive = !!(hs.alive && hs.id);
    ssh.cursor = 0;
    ssh.screen = null;
    ssh.history = [];
    ssh.follow = true;
    setScrollFollowPinned($('#sshScreen'), true);
    ssh.lastHtml = '';
    ssh.pendingHtml = '';
    ssh.inputQueue = [];
    ssh.logPath = hs.logPath || '';
    ssh.lastLabel = hs.label || '';
    ssh.connHost = hs.fields.host || '';
    if (ssh.resizeTimer) { clearTimeout(ssh.resizeTimer); ssh.resizeTimer = null; }
    sshApplyFieldsToInputs(hs.fields);
    sshResetView();
    sshAiRestoreForActive();
    sshRenderHostTree();
    sshSyncButtons();
    if (ssh.alive && ssh.id) {
      sshSetStatus(sshHostStatusFor(hs), 'warn');
      const token = ssh.token;
      sshPollLoop(token);
      sshScheduleResize();
    } else {
      sshSetStatus(sshHostStatusFor(hs), hs.endStatus && hs.endStatus.indexOf('断开') >= 0 ? 'warn' : '');
      if (hs.savedLog) sshLogHint('已保存终端日志：' + hs.savedLog, 'ok');
      else sshLogHint('', '');
    }
  }

  function sshGroupNames() {
    const groups = [];
    (ssh.hostGroups || []).forEach((g) => { const s = String(g || '').trim(); if (s && groups.indexOf(s) < 0) groups.push(s); });
    (ssh.saved || []).forEach((c) => { const s = String((c && c.group) || '').trim(); if (s && groups.indexOf(s) < 0) groups.push(s); });
    return groups;
  }

  function sshRenderHostTree() {
    const box = $('#sshHostTree');
    if (!box) return;
    const groups = sshGroupNames();
    const savedBy = {};
    (ssh.saved || []).forEach((c) => {
      const g = String((c && c.group) || '').trim();
      (savedBy[g] = savedBy[g] || []).push(c);
    });
    const hasUngrouped = (savedBy[''] || []).length > 0;
    const info = {};
    const html = [];
    const caret = (key) => '<span class="ssh-grp-caret' + (ssh.collapsed[key] ? '' : ' open') + '"></span>';
    const hostHtml = (iid, title, sub, note, hostKey) => {
      const hs = hostKey ? ssh.hosts[hostKey] : null;
      const connected = !!(hs && hs.alive && hs.id);
      const cls = [];
      if (hostKey && hostKey === ssh.activeKey) cls.push('active');
      if (connected) cls.push('connected');
      const badges = [];
      if (connected) {
        badges.push('<span class="ssh-tree-badge connected">已连接</span>');
        if (hs.ai && hs.ai.running) badges.push('<span class="ssh-tree-badge ai-busy">AI执行中</span>');
      }
      return '<div class="ssh-tree-host' + (cls.length ? ' ' + cls.join(' ') : '') + '" data-node="' + esc(iid) +
        '" title="' + esc(title + ' · ' + sub) + '">' +
        '<div class="ssh-tree-host-head"><strong>' + esc(title) + '</strong>' +
        (badges.length ? '<span class="ssh-tree-badges">' + badges.join('') + '</span>' : '') + '</div>' +
        '<span>' + esc(sub) + '</span>' +
        (note ? '<em>' + esc(note) + '</em>' : '') + '</div>';
    };
    const addSaved = (c) => {
      const iid = 'saved:' + String((c && c.id) || '');
      info[iid] = { kind: 'saved', item: c };
      html.push(hostHtml(iid, String((c && (c.name || sshHostTarget(c))) || ''), sshHostTarget(c),
        String((c && c.note) || ''), sshHostKey('saved', c)));
    };
    const groupHtml = (key, kind, name, label, count, cls) => {
      info[key] = { kind: kind, name: name || '' };
      html.push('<div class="ssh-tree-group' + (cls ? ' ' + cls : '') + '" data-toggle="' + esc(key) + '">' +
        caret(key) + '<span class="ssh-grp-name">' + esc(label) + '</span><span class="ssh-grp-count">' + count + '</span></div>');
    };
    if (!groups.length && hasUngrouped) {
      (savedBy[''] || []).forEach(addSaved);
    } else {
      groups.forEach((g) => {
        const key = 'grp:' + g;
        const hosts = savedBy[g] || [];
        groupHtml(key, 'group', g, g, hosts.length, '');
        if (!ssh.collapsed[key]) hosts.forEach(addSaved);
      });
      if (hasUngrouped) {
        const key = 'grp-none';
        const hosts = savedBy[''] || [];
        groupHtml(key, 'group_none', '', '未分组', hosts.length, '');
        if (!ssh.collapsed[key]) hosts.forEach(addSaved);
      }
    }
    if ((ssh.configHosts || []).length) {
      const key = 'grp-config';
      groupHtml(key, 'group_cfg', '', '~/.ssh/config（本机）', ssh.configHosts.length, 'cfg');
      if (!ssh.collapsed[key]) {
        ssh.configHosts.forEach((c, idx) => {
          const iid = 'config:' + idx;
          info[iid] = { kind: 'config', item: c };
          const label = String((c && (c.label || c.alias || c.host)) || '');
          const sub = String((c && c.subtitle) || sshHostTarget(c));
          html.push(hostHtml(iid, label, sub, '', sshHostKey('config', c)));
        });
      }
    }
    ssh.treeInfo = info;
    box.innerHTML = html.length ? html.join('') :
      '<div class="ssh-tree-empty">还没有主机。\n右键此处可添加主机或新建分组，\n也可点击右上角「主机管理」新增。</div>';
  }

  function sshHideMenus() {
    ['#sshTermMenu', '#sshHostMenu', '#notesMenu'].forEach((sel) => { const el = $(sel); if (el) el.classList.add('hidden'); });
    const toolsMenuEl = $('#toolsMenu');
    if (toolsMenuEl) toolsMenuEl.classList.add('hidden');
  }

  function sshCtxIcon(symbolId) {
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('class', 'ssh-ctx-ico');
    svg.setAttribute('aria-hidden', 'true');
    const use = document.createElementNS('http://www.w3.org/2000/svg', 'use');
    use.setAttribute('href', '#' + symbolId);
    svg.appendChild(use);
    return svg;
  }

  function sshShowMenu(sel, x, y, items) {
    const el = $(sel);
    if (!el) return;
    el.innerHTML = '';
    items.forEach((it) => {
      if (!it) return;
      if (it === 'sep') {
        const sp = document.createElement('div');
        sp.className = 'ssh-ctx-sep';
        el.appendChild(sp);
        return;
      }
      const b = document.createElement('button');
      b.type = 'button';
      b.setAttribute('role', 'menuitem');
      if (it.danger) b.classList.add('danger');
      if (it.icon) b.appendChild(sshCtxIcon(it.icon));
      const label = document.createElement('span');
      label.className = 'ssh-ctx-label';
      label.textContent = it.label;
      b.appendChild(label);
      if (it.disabled) b.disabled = true;
      b.addEventListener('click', (ev) => {
        ev.stopPropagation();
        sshHideMenus();
        if (!it.disabled && it.action) it.action();
      });
      el.appendChild(b);
    });
    el.classList.remove('hidden');
    const vw = window.innerWidth || 1200;
    const vh = window.innerHeight || 800;
    const r = el.getBoundingClientRect();
    el.style.left = Math.max(6, Math.min(x, vw - r.width - 8)) + 'px';
    el.style.top = Math.max(6, Math.min(y, vh - r.height - 8)) + 'px';
  }

  function sshShowTermMenuAt(x, y) {
    const hasSel = !!sshSelectionText();
    const alive = !!(ssh.id && ssh.alive);
    sshShowMenu('#sshTermMenu', x, y, [
      { label: '复制选中', icon: 'i-copy', disabled: !hasSel, action: () => { const t = sshSelectionText(); if (t) sshCopyText(t, '已复制选中内容'); } },
      { label: '复制全部输出', icon: 'i-copy', action: sshCopyOutput },
      { label: '粘贴', icon: 'i-clipboard', disabled: !alive, action: () => sshPasteClipboard(false) },
      { label: '粘贴并回车', icon: 'i-clipboard', disabled: !alive, action: () => sshPasteClipboard(true) },
      'sep',
      { label: '上传文件到主机…', icon: 'i-upload', disabled: !alive, action: sshPickUpload },
      { label: '从主机下载文件…', icon: 'i-download', disabled: !alive, action: sshPickDownload },
      'sep',
      { label: '导出终端输出…', icon: 'i-download', action: sshExportOutput },
      { label: '清屏', icon: 'i-eraser', action: sshClearView },
    ]);
  }

  function sshShowHostMenuAt(x, y, iid) {
    const node = ssh.treeInfo[iid || ''] || null;
    const items = [];
    if (!node) {
      items.push({ label: '添加主机', icon: 'i-plus', action: () => sshHostsOpenNew('') });
      items.push({ label: '新建分组', icon: 'i-folder-plus', action: () => sshGroupAction('create') });
    } else if (node.kind === 'group') {
      const g = node.name || '';
      items.push({ label: '在此分组添加主机', icon: 'i-folder-plus', action: () => sshHostsOpenNew(g) });
      items.push({ label: '重命名分组', icon: 'i-pencil', action: () => sshGroupAction('rename', g) });
      items.push('sep');
      items.push({ label: '删除分组', icon: 'i-trash', danger: true, action: () => sshGroupAction('delete', g) });
    } else if (node.kind === 'group_none') {
      items.push({ label: '添加主机', icon: 'i-plus', action: () => sshHostsOpenNew('') });
      items.push({ label: '新建分组', icon: 'i-folder-plus', action: () => sshGroupAction('create') });
    } else if (node.kind === 'group_cfg') {
      items.push({ label: '添加主机', icon: 'i-plus', action: () => sshHostsOpenNew('') });
    } else if (node.kind === 'saved') {
      const item = node.item || {};
      items.push({ label: '连接', icon: 'i-link', action: () => sshConnectHost(item, 'saved') });
      items.push({ label: '编辑主机', icon: 'i-pencil', action: () => sshHostsOpenEdit(String(item.id || '')) });
      items.push('sep');
      items.push({ label: '删除主机', icon: 'i-trash', danger: true, action: () => sshDeleteHostById(String(item.id || ''), String(item.name || item.host || '')) });
    } else {
      items.push({ label: '连接', icon: 'i-link', action: () => sshConnectHost(node.item, 'config') });
    }
    sshShowMenu('#sshHostMenu', x, y, items);
  }

  function sshAskPassword(name, target) {
    return new Promise((resolve) => {
      const modal = $('#sshPwdModal');
      const input = $('#sshPwdInput');
      if (!modal || !input) { resolve(null); return; }
      ssh.pwdResolve = resolve;
      $('#sshPwdTitle').textContent = '连接 ' + (name || target);
      $('#sshPwdSub').textContent = '目标：' + target + ' · 密码仅本次连接使用，不保存；留空可在终端中手动输入';
      input.value = '';
      modal.classList.remove('hidden');
      setTimeout(() => { try { input.focus(); } catch (e) { /* ignore */ } }, 10);
    });
  }

  function sshClosePassword(ok) {
    const modal = $('#sshPwdModal');
    const input = $('#sshPwdInput');
    if (modal) modal.classList.add('hidden');
    const resolve = ssh.pwdResolve;
    ssh.pwdResolve = null;
    if (resolve) resolve(ok ? String((input && input.value) || '') : null);
  }

  function sshAskText(title, sub, initial) {
    return new Promise((resolve) => {
      const modal = $('#sshTextModal');
      const input = $('#sshTextInput');
      if (!modal || !input) { resolve(null); return; }
      ssh.textResolve = resolve;
      $('#sshTextTitle').textContent = title || '';
      $('#sshTextSub').textContent = sub || '';
      input.value = String(initial || '');
      modal.classList.remove('hidden');
      setTimeout(() => { try { input.focus(); input.select(); } catch (e) { /* ignore */ } }, 10);
    });
  }

  function sshCloseText(ok) {
    const modal = $('#sshTextModal');
    const input = $('#sshTextInput');
    if (modal) modal.classList.add('hidden');
    const resolve = ssh.textResolve;
    ssh.textResolve = null;
    if (resolve) resolve(ok ? String((input && input.value) || '') : null);
  }

  function sshAskConfirm(title, sub) {
    return new Promise((resolve) => {
      const modal = $('#sshConfirmModal');
      if (!modal) { resolve(false); return; }
      ssh.confirmResolve = resolve;
      $('#sshConfirmTitle').textContent = title || '';
      $('#sshConfirmSub').textContent = sub || '';
      modal.classList.remove('hidden');
    });
  }

  function sshCloseConfirm(ok) {
    const modal = $('#sshConfirmModal');
    if (modal) modal.classList.add('hidden');
    const resolve = ssh.confirmResolve;
    ssh.confirmResolve = null;
    if (resolve) resolve(!!ok);
  }

  async function sshGroupAction(action, oldName) {
    let name = '';
    if (action === 'create') {
      const entered = await sshAskText('新建 SSH 主机分组', '分组名称（将在左侧主机列表中归类显示）：', '');
      if (entered === null || !String(entered).trim()) return;
      name = String(entered).trim();
    } else if (action === 'rename') {
      const entered = await sshAskText('重命名 SSH 主机分组', '输入新的分组名称（组内已保存主机会同步更新分组）：', oldName);
      if (entered === null || !String(entered).trim()) return;
      name = String(entered).trim();
    } else if (action === 'delete') {
      const ok = await sshAskConfirm('删除 SSH 主机分组',
        '确定删除分组「' + oldName + '」？组内已保存的主机会保留并改为未分组，不会删除主机记录。');
      if (!ok) return;
    }
    try {
      const body = action === 'rename'
        ? { action: action, old_name: oldName, new_name: name }
        : { action: action, name: action === 'create' ? name : oldName };
      const r = await api('/api/ssh/groups', { method: 'POST', body: body });
      ssh.hostGroups = Array.isArray(r && r.groups) ? r.groups : ssh.hostGroups;
      if (r && Array.isArray(r.saved)) ssh.saved = r.saved;
      if (ssh.info) { ssh.info.host_groups = ssh.hostGroups; ssh.info.saved = ssh.saved; }
      if (action === 'delete') delete ssh.collapsed['grp:' + oldName];
      if (action === 'rename' && ssh.collapsed['grp:' + oldName]) {
        delete ssh.collapsed['grp:' + oldName];
        ssh.collapsed['grp:' + name] = true;
      }
      sshRenderHostTree();
      if (!$('#sshHostsModal').classList.contains('hidden')) sshHostsRender();
      const msg = action === 'create' ? ('已新建分组「' + name + '」')
        : (action === 'rename' ? ('已将分组重命名为「' + name + '」') : ('已删除分组「' + oldName + '」'));
      sshSetStatus(msg, 'ok');
      toast(msg, 2400);
    } catch (e) {
      sshSetStatus('分组操作失败：' + (e.message || e), 'err');
      toast('分组操作失败：' + (e.message || e), 3400);
    }
  }

  function sshDropHostById(id) {
    if (!id) return;
    const delKey = 'saved:' + id;
    const delHs = ssh.hosts[delKey];
    if (!delHs) return;
    if (delHs.ai && delHs.ai.running && delHs.id) {
      api('/api/ssh/ai/stop', { method: 'POST', body: { request_id: delHs.ai.requestId, id: delHs.id } }).catch(() => {});
      delHs.ai.running = false; delHs.ai.requestId = '';
    }
    if (delHs.id) api('/api/ssh/close', { method: 'POST', body: { id: delHs.id } }).catch(() => {});
    if (ssh.activeKey === delKey) {
      ssh.token += 1;
      ssh.activeKey = '';
      ssh.id = ''; ssh.alive = false; ssh.cursor = 0; ssh.logPath = '';
      ssh.screen = null; ssh.history = []; ssh.inputQueue = [];
      if (ssh.resizeTimer) { clearTimeout(ssh.resizeTimer); ssh.resizeTimer = null; }
      sshResetView();
      sshAiRestoreForActive();
      sshSetStatus(SSH_IDLE_STATUS, '');
    }
    delete ssh.hosts[delKey];
  }

  async function sshDeleteHostById(id, name) {
    if (!id) return;
    const ok = await sshAskConfirm('删除主机',
      '确定删除预设主机「' + (name || id) + '」？不会删除远程主机上的任何数据或文件。');
    if (!ok) return;
    try {
      const r = await api('/api/ssh/connections/delete', { method: 'POST', body: { id: id } });
      ssh.saved = (r && r.saved) || [];
      if (ssh.info) ssh.info.saved = ssh.saved;
      sshDropHostById(id);
      sshRenderHostTree();
      sshSyncButtons();
      if (!$('#sshHostsModal').classList.contains('hidden')) {
        if (ssh.hostEditingId === id) sshHostFormFill((ssh.saved || [])[0] || null);
        else sshHostsRender();
      }
      sshSetStatus('已删除主机「' + (name || id) + '」', 'ok');
      toast('已删除主机「' + (name || id) + '」', 2400);
    } catch (e) { toast('删除主机失败：' + (e.message || e), 3400); }
  }

  async function sshConnectHost(item, kind, hostKey) {
    if (!item) return;
    const k = kind === 'config' ? 'config' : 'saved';
    const key = hostKey || sshHostKey(k, item);
    let hs = ssh.hosts[key];
    if (!hs) {
      hs = sshCreateHostState(key, k, item);
      ssh.hosts[key] = hs;
    }
    // 该主机已有存活的 SSH 会话：只切换视图，不重新连接、更不关闭其他主机的会话
    if (hs.id && hs.alive) {
      if (ssh.activeKey !== key) sshSwitchHost(key);
      else { sshSyncActiveToHost(); sshSyncButtons(); }
      sshSetStatus('已连接 ' + sshTargetTextOf(hs.fields) + (hs.logPath ? (' · 正在记录日志：' + hs.logPath) : ''), 'ok');
      return;
    }
    if (hs.connecting) {
      if (ssh.activeKey !== key) sshSwitchHost(key);
      sshSetStatus('正在连接「' + hs.label + '」…', 'warn');
      return;
    }
    // 未连接 / 已断开：按最新主机记录刷新配置（不覆盖存活或连接中会话的现场），再决定是否询问本次密码
    {
      const fresh = sshFieldsFromItem(item, k);
      hs.fields = Object.assign({}, hs.fields, fresh, {
        password: fresh.password || (hs.fields && hs.fields.password) || '',
      });
      hs.kind = k;
      hs.label = k === 'config'
        ? String(item.label || item.alias || item.host || hs.label || '')
        : String(item.name || item.host || hs.label || '');
    }
    const fields = hs.fields;
    if (fields.auth === 'password' && !String(fields.password || '')) {
      const pw = await sshAskPassword(hs.label, sshTargetTextOf(fields));
      if (pw === null) { sshSetStatus('已取消连接「' + hs.label + '」', 'warn'); return; }
      fields.password = pw;
    }
    hs.id = '';
    hs.alive = false;
    hs.ended = false;
    hs.savedLog = '';
    hs.endStatus = '';
    if (ssh.activeKey !== key) sshSwitchHost(key);
    else sshApplyFieldsToInputs(fields);
    ssh.lastLabel = hs.label;
    sshSetStatus('正在连接「' + hs.label + '」…', 'warn');
    await sshConnect();
  }

  function sshFillFieldsFromItem(item, kind) {
    if (!item) return;
    $('#sshHost').value = item.host || item.alias || '';
    $('#sshPort').value = String(item.port || 22);
    $('#sshUser').value = item.user || '';
    let auth = item.auth || '';
    if (!auth && kind === 'config') auth = item.identity_file ? 'key' : 'agent';
    if (['password', 'key', 'agent'].indexOf(auth) < 0) auth = 'password';
    $('#sshAuth').value = auth;
    $('#sshKeyPath').value = (auth === 'key' && (item.key_path || item.identity_file)) ? (item.key_path || item.identity_file || '') : '';
    if (kind !== 'config' && typeof item.trust_new === 'boolean') $('#sshTrustNew').checked = item.trust_new;
    const saveLogEl = $('#sshSaveLog');
    if (saveLogEl) saveLogEl.checked = kind === 'config' ? !!(ssh.settings && ssh.settings.default_save_log) : !!item.save_log;
    const dirEl = $('#sshLogDir');
    if (dirEl) dirEl.value = kind === 'config' ? '' : String(item.log_dir || '');
    // v3.0.50：已保存密码认证主机回填保存的密码（点击主机直接连接，不再弹窗询问）；~/.ssh/config 主机不带密码
    $('#sshPassword').value = (kind !== 'config' && auth === 'password') ? String(item.password || '') : '';
    sshAuthChanged();
  }

  function sshCalcSize() {
    const el = $('#sshScreen');
    const w = el && el.clientWidth ? el.clientWidth : 820;
    const h = el && el.clientHeight ? el.clientHeight : 440;
    let cw = 7.8;
    const probe = $('#sshMeasure');
    if (probe) {
      const pw = probe.getBoundingClientRect().width;
      if (pw > 20) cw = pw / 10;
    }
    const lh = ssh.lineHeight || 18;
    const cols = Math.max(20, Math.min(240, Math.floor((w - 22) / Math.max(5, cw))));
    const rows = Math.max(5, Math.min(80, Math.floor((h - 18) / Math.max(10, lh))));
    return { cols: cols, rows: rows };
  }

  function sshScheduleResize() {
    if (ssh.resizeTimer) clearTimeout(ssh.resizeTimer);
    ssh.resizeTimer = setTimeout(() => { ssh.resizeTimer = null; sshPushResize(); }, 180);
  }

  function sshPushResize() {
    if (!ssh.id || !ssh.alive) return;
    const sz = sshCalcSize();
    if (sz.cols === ssh.lastCols && sz.rows === ssh.lastRows) return;
    ssh.lastCols = sz.cols;
    ssh.lastRows = sz.rows;
    api('/api/ssh/resize', { method: 'POST', body: { id: ssh.id, cols: sz.cols, rows: sz.rows } }).catch(() => {});
  }

  function sshRunsLineHtml(runs) {
    let html = '';
    let col = 0;
    (runs || []).forEach((r) => {
      if (!r) return;
      const start = Number(r[0]) || 0;
      const text = String(r[1] === undefined || r[1] === null ? '' : r[1]);
      const fg = String(r[2] || '#dbe7f3');
      const bg = String(r[3] || '#0b1220');
      const flags = Number(r[4] || 0);
      if (start > col) html += ' '.repeat(Math.min(240, start - col));
      const cls = [];
      if (flags & 1) cls.push('run-bold');
      if (flags & 4) cls.push('run-italic');
      if (flags & 8) cls.push('run-underline');
      if (flags & 32) cls.push('run-strike');
      let style = 'color:' + esc(fg) + ';';
      if (bg && bg.toLowerCase() !== '#0b1220') style += 'background:' + esc(bg) + ';';
      html += '<span' + (cls.length ? ' class="' + cls.join(' ') + '"' : '') + ' style="' + style + '">' +
        esc(text || ' ') + '</span>';
      col = start + sshCells(text);
    });
    return html;
  }

  function sshScheduleRender() {
    if (ssh.renderQueued) return;
    ssh.renderQueued = true;
    const run = () => { ssh.renderQueued = false; sshRender(); };
    if (window.requestAnimationFrame) requestAnimationFrame(run);
    else setTimeout(run, 16);
  }

  function sshResetView() {
    ssh.screen = null;
    ssh.history = [];
    ssh.cursor = 0;
    ssh.lastHtml = '';
    sshRender(true);
  }

  function sshRender(force) {
    const linesEl = $('#sshLines');
    const screenEl = $('#sshScreen');
    const curEl = $('#sshCursor');
    if (!linesEl || !screenEl) return;
    const scr = ssh.screen;
    if (!scr) {
      // v3.0.35：空终端保持纯终端画面，不再显示未连接提示文字
      if (force || linesEl.innerHTML) {
        linesEl.innerHTML = '';
        ssh.lastHtml = '';
      }
      if (curEl) curEl.classList.add('hidden');
      return;
    }
    const all = ssh.history.concat(scr.lines || []);
    const start = Math.max(0, all.length - 420);
    const html = [];
    for (let i = start; i < all.length; i++) {
      const ln = all[i];
      const runs = Array.isArray(ln) ? ln : ((ln && ln.runs) || []);
      html.push('<div class="ssh-line">' + sshRunsLineHtml(runs) + '</div>');
    }
    const htmlStr = html.join('') || '<div class="ssh-line"></div>';
    // 输出没有变化时不重写 DOM；有选区时暂停重写（保留选中的文本便于复制），选区清除后自动补绘
    if (force || htmlStr !== ssh.lastHtml) {
      if (!force && sshSelectionText()) {
        ssh.pendingHtml = htmlStr;
      } else {
        ssh.pendingHtml = '';
        linesEl.innerHTML = htmlStr;
        ssh.lastHtml = htmlStr;
      }
    }
    const pos = scr.cursor || [0, 0];
    const row = (ssh.history.length + Number(pos[0] || 0)) - start;
    const col = Number(pos[1] || 0);
    const visible = scr.cursor_visible !== false;
    if (curEl) {
      if (visible && row >= 0 && row <= (all.length - start)) {
        curEl.classList.remove('hidden');
        curEl.style.left = 'calc(' + col + 'ch + 10px)';
        curEl.style.top = 'calc(' + row + ' * var(--ssh-line-height, 18px) + 8px)';
      } else {
        curEl.classList.add('hidden');
      }
    }
    screenEl.classList.toggle('focused', document.activeElement === $('#sshInput'));
    bindScrollFollow(screenEl, 24);
    if (ssh.follow) scrollFollowStick(screenEl, false, 24);
  }

  function sshApply(d) {
    if (d.reset && d.screen) {
      const scr = d.screen;
      ssh.history = Array.isArray(scr.history) ? scr.history.slice() : [];
      const copy = Object.assign({}, scr);
      delete copy.history;
      delete copy.history_total;
      ssh.screen = copy;
    } else {
      if (Array.isArray(d.scroll) && d.scroll.length) {
        ssh.history = ssh.history.concat(d.scroll);
        if (ssh.history.length > 600) ssh.history = ssh.history.slice(-600);
      }
      if (d.screen) ssh.screen = d.screen;
    }
    const st = String(d.status || '');
    const code = d.exit_code;
    const err = String(d.error || '');
    if (d.log_path) ssh.logPath = String(d.log_path);
    const logSuffix = ssh.logPath ? (' · 正在记录日志：' + ssh.logPath) : '';
    const savedSuffix = ssh.logPath ? (' · 日志已保存：' + ssh.logPath) : '';
    const hs = sshActiveHost();
    const prevAlive = ssh.alive;
    if (st === 'running') {
      if (d.alive) {
        ssh.alive = true;
        if (hs) { hs.ended = false; hs.endStatus = ''; hs.savedLog = ''; }
        sshSetStatus('已连接 ' + sshCurrentTarget() + logSuffix + (d.cols ? '  ·  ' + d.cols + '×' + d.rows : ''), 'ok');
      }
    } else if (st === 'exited') {
      ssh.alive = false;
      const endText = '连接已断开 ' + sshCurrentTarget() +
        (code !== null && code !== undefined ? '（退出码 ' + code + '）' : '') + (err ? ' · ' + err : '') + savedSuffix;
      sshSetStatus(endText, 'warn');
      if (hs) {
        hs.id = ''; hs.alive = false; hs.ended = true; hs.endStatus = endText;
        hs.savedLog = ssh.logPath || ''; hs.logPath = ''; hs.screen = null; hs.history = [];
      }
      ssh.id = '';
      if (ssh.logPath) sshLogHint('已保存终端日志：' + ssh.logPath, 'ok');
    } else if (st === 'closed') {
      ssh.alive = false;
      const endText = 'SSH 会话已关闭' + (err ? ' · ' + err : '') + savedSuffix;
      sshSetStatus(endText, '');
      if (hs) {
        hs.id = ''; hs.alive = false; hs.ended = true; hs.endStatus = endText;
        hs.savedLog = ssh.logPath || ''; hs.logPath = ''; hs.screen = null; hs.history = [];
      }
      ssh.id = '';
      if (ssh.logPath) sshLogHint('已保存终端日志：' + ssh.logPath, 'ok');
    } else if (err) {
      sshSetStatus(err, 'err');
    }
    if (hs && st === 'running') {
      hs.logPath = ssh.logPath || '';
      hs.screen = ssh.screen; hs.history = ssh.history; hs.cursor = ssh.cursor;
    }
    if (st !== 'running' || !prevAlive) sshRenderHostTreeIfVisible();
    sshScheduleRender();
  }

  function sshRenderHostTreeIfVisible() {
    try { sshRenderHostTree(); } catch (e) { /* ignore */ }
  }

  async function sshPollLoop(token) {
    while (ssh.id && token === ssh.token) {
      let data = null;
      try {
        const res = await fetch('/api/ssh/read?id=' + encodeURIComponent(ssh.id) + '&cursor=' +
          encodeURIComponent(String(ssh.cursor || 0)) + '&wait=1', { headers: authHeaders() });
        try { data = await res.json(); } catch (e) { data = null; }
        if (token !== ssh.token || !ssh.id) return;
        if (!data) { sshSetStatus('读取终端输出失败（HTTP ' + res.status + '）', 'err'); break; }
      } catch (e) {
        if (token !== ssh.token) return;
        sshSetStatus('读取终端输出中断：' + (e.message || e), 'err');
        break;
      }
      if (!data.ok) {
        ssh.alive = false;
        sshSetStatus(data.error || 'SSH 会话已关闭', 'warn');
        sshSyncActiveToHost();
        sshRenderHostTreeIfVisible();
        sshSyncButtons();
        return;
      }
      const nextCursor = Number(data.cursor || ssh.cursor || 0);
      // 清屏请求与长轮询并发时，丢弃晚到的旧游标响应，避免旧画面回填
      if (nextCursor < Number(ssh.cursor || 0)) continue;
      ssh.cursor = nextCursor;
      sshApply(data);
      if (data.status !== 'running' || !data.alive) {
        ssh.alive = false;
        sshSyncActiveToHost();
        sshSyncButtons();
        return;
      }
    }
  }

  function sshFocusInput() {
    try { $('#sshInput').focus({ preventScroll: true }); } catch (e) {
      try { $('#sshInput').focus(); } catch (e2) { /* ignore */ }
    }
  }

  async function sshConnect() {
    if (ssh.id && ssh.alive) return;
    const connectKey = ssh.activeKey;
    const connectHs = connectKey ? ssh.hosts[connectKey] : null;
    const fields = sshCurrentFields();
    if (!fields.host) {
      toast('请先在左侧主机列表点击主机，或右键 /「主机管理」添加主机', 3200);
      sshSetStatus(SSH_IDLE_STATUS, 'warn');
      try { $('#sshHostTree').focus(); } catch (e) { /* ignore */ }
      return;
    }
    const sz = sshCalcSize();
    const payload = Object.assign({}, fields, {
      password: fields.auth === 'password' ? String(($('#sshPassword') || {}).value || '') : '',
      cols: sz.cols, rows: sz.rows,
    });
    const match = ssh.saved.find((c) => c.host === fields.host && Number(c.port || 22) === Number(fields.port || 22) &&
      String(c.user || '') === fields.user);
    if (match) payload.connection_id = match.id;
    ssh.connHost = fields.host;
    if (connectHs) connectHs.connecting = true;
    sshSetStatus('正在连接 ' + sshCurrentTarget() + '…', 'warn');
    try {
      const r = await api('/api/ssh/open', { method: 'POST', body: payload });
      const sess = (r && r.session) || {};
      const sid = String(sess.id || '');
      const aliveNow = !!sess.alive;
      const logPathNow = String(sess.log_path || '');
      const hs = connectKey ? ssh.hosts[connectKey] : null;
      if (hs) {
        hs.fields.password = '';
        hs.connecting = false;
        hs.id = sid; hs.alive = aliveNow; hs.logPath = logPathNow;
        hs.ended = false; hs.savedLog = ''; hs.endStatus = '';
        hs.screen = null; hs.history = []; hs.cursor = 0;
      }
      if (connectKey !== ssh.activeKey) {
        // 连接期间用户已切换到其他主机：会话保留在后台，切回该主机时再接管画面
        sshRenderHostTreeIfVisible();
        return;
      }
      const pwEl = $('#sshPassword');
      if (pwEl) pwEl.value = '';
      ssh.token += 1;
      ssh.id = sid;
      ssh.cursor = 0;
      ssh.screen = null;
      ssh.history = [];
      ssh.follow = true;
      setScrollFollowPinned($('#sshScreen'), true);
      ssh.pendingHtml = '';
      ssh.alive = aliveNow;
      ssh.lastCols = Number(sess.cols || sz.cols);
      ssh.lastRows = Number(sess.rows || sz.rows);
      ssh.logPath = logPathNow;
      if (ssh.logPath) {
        sshLogHint('正在记录终端日志：' + ssh.logPath, 'ok');
        toast('终端日志将保存到：' + ssh.logPath, 3400);
      } else {
        sshLogHint('', '');
      }
      sshRender(true);
      sshSetStatus('已连接 ' + sshCurrentTarget() + (ssh.logPath ? (' · 正在记录日志：' + ssh.logPath) : ''), 'ok');
      sshRenderHostTreeIfVisible();
      sshSyncButtons();
      const token = ssh.token;
      sshPollLoop(token);
      sshScheduleResize();
      setTimeout(() => { try { sshFocusInput(); } catch (e) { /* ignore */ } }, 30);
    } catch (e) {
      const hsErr = connectKey ? ssh.hosts[connectKey] : null;
      if (hsErr) {
        hsErr.fields.password = '';
        hsErr.connecting = false;
        hsErr.endStatus = '连接失败：' + (e.message || e);
      }
      if (connectKey === ssh.activeKey) {
        const pwEl = $('#sshPassword');
        if (pwEl) pwEl.value = '';
        ssh.logPath = '';
        sshLogHint('', '');
        sshSetStatus('连接失败：' + (e.message || e), 'err');
        toast('SSH 连接失败：' + (e.message || e), 4200);
      } else {
        sshRenderHostTreeIfVisible();
      }
    } finally {
      if (connectHs) connectHs.connecting = false;
      sshSyncButtons();
    }
  }

  function sshDisconnect(silent) {
    const id = ssh.id;
    const hs = sshActiveHost();
    const ai = hs ? hs.ai : null;
    ssh.token += 1;
    ssh.id = '';
    ssh.alive = false;
    ssh.cursor = 0;
    ssh.inputQueue = [];
    if (ai && ai.running) {
      api('/api/ssh/ai/stop', { method: 'POST', body: { request_id: ai.requestId, id: id } }).catch(() => {});
      ai.requestId = '';
      ai.running = false;
      if (ssh.activeKey) {
        sshSyncActiveAiUi();
      }
    }
    if (ssh.resizeTimer) { clearTimeout(ssh.resizeTimer); ssh.resizeTimer = null; }
    if (id) api('/api/ssh/close', { method: 'POST', body: { id: id } }).catch(() => {});
    const savedLog = ssh.logPath;
    if (savedLog) {
      sshLogHint('已保存终端日志：' + savedLog, 'ok');
    } else if (!silent) {
      sshLogHint('', '');
    }
    ssh.logPath = '';
    const endText = silent ? SSH_IDLE_STATUS : ('已断开 SSH 会话' + (savedLog ? (' · 日志已保存：' + savedLog) : ''));
    if (hs) {
      hs.id = ''; hs.alive = false; hs.connecting = false; hs.logPath = '';
      hs.ended = !!savedLog; hs.savedLog = savedLog || '';
      hs.endStatus = savedLog ? ('连接已断开 ' + sshCurrentTarget() + ' · 日志已保存：' + savedLog) : '';
      hs.screen = null; hs.history = [];
    }
    if (silent) {
      sshResetView();
      sshSetStatus(endText, '');
    } else {
      sshSetStatus(endText, '');
    }
    sshRenderHostTreeIfVisible();
    sshSyncButtons();
  }

  async function sshReconnect() {
    const fields = sshCurrentFields();
    if (!fields.host) { toast('请先在左侧主机列表点击主机再重连', 2800); return; }
    const label = ssh.lastLabel || sshCurrentTarget();
    if (fields.auth === 'password' && !String(($('#sshPassword') || {}).value || '')) {
      const match = (ssh.saved || []).find((c) => c.host === fields.host && Number(c.port || 22) === Number(fields.port || 22) &&
        String(c.user || '') === fields.user);
      const savedPw = match && (match.auth || 'password') === 'password' ? String(match.password || '') : '';
      if (savedPw) {
        $('#sshPassword').value = savedPw;
      } else {
        const pw = await sshAskPassword(label, sshCurrentTarget());
        if (pw === null) { sshSetStatus('已取消重连', 'warn'); return; }
        $('#sshPassword').value = pw;
      }
    }
    if (ssh.id) sshDisconnect(true);
    sshSetStatus('正在连接 ' + sshCurrentTarget() + '…', 'warn');
    await sshConnect();
  }

  function sshSend(data) {
    if (!data) return;
    if (!ssh.id || !ssh.alive) { sshSetStatus('SSH 会话未连接，输入未发送', 'warn'); return; }
    ssh.inputQueue.push(String(data));
    sshPumpInput();
  }

  async function sshPumpInput() {
    if (ssh.inputRunning) return;
    ssh.inputRunning = true;
    try {
      while (ssh.inputQueue.length && ssh.id && ssh.alive) {
        const key = ssh.activeKey;
        const token = ssh.token;
        const sid = ssh.id;
        const chunk = ssh.inputQueue.shift();
        await api('/api/ssh/input', { method: 'POST', body: { id: sid, data: chunk } });
        if (key !== ssh.activeKey || token !== ssh.token) { ssh.inputQueue = []; break; }
      }
    } catch (e) {
      sshSetStatus('发送输入失败：' + (e.message || e), 'err');
    } finally {
      ssh.inputRunning = false;
      if (ssh.inputQueue.length && ssh.id && ssh.alive) sshPumpInput();
    }
  }

  function sshSelectionText() {
    try {
      const sel = window.getSelection ? window.getSelection() : null;
      if (!sel || sel.isCollapsed || !sel.rangeCount) return '';
      const screen = $('#sshScreen');
      const node = sel.anchorNode;
      if (!screen || !node || !screen.contains(node)) return '';
      return String(sel.toString() || '');
    } catch (e) { return ''; }
  }

  function sshCopyText(text, doneMsg) {
    const done = () => toast(doneMsg || '已复制终端输出到剪贴板', 2200);
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done).catch(() => sshLegacyCopy(text, done));
    } else {
      sshLegacyCopy(text, done);
    }
  }

  function sshCopySelectionOrAll() {
    const sel = sshSelectionText();
    if (sel) { sshCopyText(sel, '已复制选中内容'); return true; }
    return false;
  }

  function sshCopyOutput() {
    sshCopyText(sshPlainLines().join('\n'), '已复制终端输出到剪贴板');
  }

  function sshExportOutput() {
    const lines = sshPlainLines();
    const text = '\ufeff' + lines.join('\r\n') + (lines.length ? '\r\n' : '');
    const rawHost = String(ssh.connHost || ($('#sshHost') || {}).value || 'terminal').trim();
    const host = rawHost.replace(/[^A-Za-z0-9._-]+/g, '_') || 'terminal';
    const d = new Date();
    const p = (n) => String(n).padStart(2, '0');
    const ts = d.getFullYear() + p(d.getMonth() + 1) + p(d.getDate()) + '-' + p(d.getHours()) + p(d.getMinutes()) + p(d.getSeconds());
    const filename = 'ssh-' + host + '-' + ts + '.txt';
    try {
      const blob = new Blob([text], { type: 'text/plain;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url; a.download = filename; a.style.display = 'none';
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => { try { URL.revokeObjectURL(url); } catch (e) { /* ignore */ } }, 4000);
      toast('已导出终端输出：' + filename, 3200);
    } catch (e) {
      toast('导出失败：' + (e.message || e), 3200);
    }
  }

  /* ---- SSH 文件传输（上传到主机 / 从主机下载） ---- */
  const SSH_UPLOAD_MAX_BYTES = 20 * 1024 * 1024;

  function sshTriggerDownload(blob, name) {
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url; a.download = name || 'download.bin'; a.style.display = 'none';
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => { try { URL.revokeObjectURL(url); } catch (e) { /* ignore */ } }, 4000);
  }

  function sshPickUpload() {
    if (!ssh.id || !ssh.alive) {
      sshSetStatus('SSH 未连接，无法上传文件', 'warn');
      toast('请先连接 SSH 主机后再上传文件', 2800);
      return;
    }
    const input = $('#sshUploadInput');
    if (!input) return;
    input.value = '';
    input.click();
  }

  async function sshUploadFiles(files, via) {
    files = Array.from(files || []);
    if (!files.length) return;
    if (!ssh.id || !ssh.alive) { toast('请先连接 SSH 主机后再上传文件', 2800); return; }
    const total = files.reduce((n, f) => n + Number(f.size || 0), 0);
    if (total > SSH_UPLOAD_MAX_BYTES) {
      sshSetStatus('上传文件过大（Web 端单次上限 20MB，大文件请使用桌面客户端上传）', 'warn');
      toast('Web 端单次上传文件总大小不能超过 20MB（大文件请使用桌面客户端上传）', 4200);
      return;
    }
    let dir = '.';
    if (via === 'drop') {
      // v3.0.50：把本地文件拖入终端直接上传到主机家目录（不弹目录输入框）
      dir = '.';
    } else {
      const remoteDir = await sshAskText('上传文件到主机', '目标主机目录（留空上传到家目录，可填 /tmp 等绝对路径）', '.');
      if (remoteDir === null) return;
      dir = String(remoteDir || '').trim() || '.';
    }
    try {
      sshSetStatus('正在读取 ' + files.length + ' 个文件…', 'warn');
      const payload = [];
      for (const f of files) payload.push({ name: f.name || 'upload.bin', data: await readAsDataURL(f) });
      const r = await api('/api/ssh/upload', { method: 'POST', body: { id: ssh.id, remote_dir: dir, files: payload } });
      const tr = (r && r.transfer) || {};
      toast('开始上传 ' + files.length + ' 个文件到 ' + dir + '…', 2600);
      const info = await sshWaitTransfer(tr.id, 'upload');
      if (info) {
        const msg = info.message || ('已上传 ' + files.length + ' 个文件到 ' + dir);
        sshSetStatus(msg, 'ok');
        toast(msg, 3000);
        if (tr.id) api('/api/ssh/transfer/release', { method: 'POST', body: { id: tr.id } }).catch(() => {});
      }
    } catch (e) {
      sshSetStatus('上传失败：' + (e.message || e), 'err');
      toast('上传失败：' + (e.message || e), 3800);
    }
  }

  async function sshUploadPicked(input) {
    const files = Array.from((input && input.files) || []);
    if (!files.length) return;
    await sshUploadFiles(files, 'pick');
  }

  async function sshUploadDropped(files) {
    await sshUploadFiles(files, 'drop');
  }

  function sshFmtBytes(n) {
    let v = Number(n || 0);
    if (!isFinite(v) || v < 0) v = 0;
    if (v < 1024) return Math.round(v) + ' B';
    const units = ['KB', 'MB', 'GB', 'TB'];
    for (const u of units) {
      v /= 1024;
      if (v < 1024 || u === 'TB') return v.toFixed(1) + ' ' + u;
    }
    return v.toFixed(1) + ' TB';
  }

  function sshFmtEta(sec) {
    if (sec === null || sec === undefined || !isFinite(Number(sec))) return '';
    const s = Math.max(0, Math.round(Number(sec)));
    if (s >= 3600) {
      return Math.floor(s / 3600) + ':' + String(Math.floor((s % 3600) / 60)).padStart(2, '0') + ':' + String(s % 60).padStart(2, '0');
    }
    return String(Math.floor(s / 60)).padStart(2, '0') + ':' + String(s % 60).padStart(2, '0');
  }

  function sshShowTransferBar(info, opts) {
    opts = opts || {};
    const bar = $('#sshTransferBar');
    const fill = $('#sshProgressFill');
    const text = $('#sshProgressText');
    const cancelBtn = $('#btnSshCancelTransfer');
    const resumeBtn = $('#btnSshResumeTransfer');
    const p = (info && info.progress) || {};
    const pct = Math.max(0, Math.min(100, Number(p.percent || 0)));
    if (!bar) return;
    bar.classList.remove('hidden');
    bar.classList.toggle('done', opts.state === 'done');
    bar.classList.toggle('fail', opts.state === 'error' || opts.state === 'cancelled');
    if (fill) fill.style.width = pct + '%';
    if (text) text.textContent = opts.text || '';
    if (cancelBtn) cancelBtn.classList.toggle('hidden', !opts.cancelling);
    if (resumeBtn) {
      const canResume = !!opts.resume && !!(info && info.id);
      resumeBtn.classList.toggle('hidden', !canResume);
      if (canResume) resumeBtn.dataset.tid = String(info.id);
    }
  }

  function sshHideTransferResume() {
    const resumeBtn = $('#btnSshResumeTransfer');
    if (resumeBtn) { resumeBtn.classList.add('hidden'); resumeBtn.dataset.tid = ''; }
  }

  function sshProgressLine(info) {
    const p = (info && info.progress) || {};
    const verb = (info && info.direction) === 'download' ? '下载' : '上传';
    const pct = Math.max(0, Math.min(100, Math.round(Number(p.percent || 0))));
    const bits = ['正在' + verb + ' ' + pct + '%'];
    if (Number(p.total || 0) > 0) bits.push(sshFmtBytes(p.transferred) + ' / ' + sshFmtBytes(p.total));
    if (Number(p.speed || 0) > 0) bits.push(sshFmtBytes(p.speed) + '/s');
    if (p.eta !== null && p.eta !== undefined) bits.push('剩余 ' + sshFmtEta(p.eta));
    if (p.files_total) bits.push('文件 ' + Number(p.files_done || 0) + '/' + Number(p.files_total));
    if (p.current) bits.push(String(p.current));
    if (p.resumed_from || p.resumed_files) {
      bits.push('续传自 ' + (p.resumed_files ? (p.resumed_files + ' 个已完成文件') : sshFmtBytes(p.resumed_from)));
    }
    return bits.join(' · ');
  }

  async function sshCancelActiveTransfer() {
    const tr = state.sshTransfer;
    if (!tr || !tr.id) return;
    try {
      await api('/api/ssh/transfer/cancel', { method: 'POST', body: { id: tr.id } });
      toast('已取消文件传输（可点击「续传」继续）', 3000);
    } catch (e) { toast('取消传输失败：' + (e.message || e), 3200); }
  }

  async function sshWaitTransfer(tid, direction) {
    const verb = direction === 'upload' ? '上传' : '下载';
    if (!tid) throw new Error(verb + '任务创建失败');
    let info = null;
    state.sshTransfer = { id: tid, direction: direction };
    sshHideTransferResume();
    const deadline = Date.now() + 30 * 60 * 1000;
    while (Date.now() < deadline) {
      const r = await api('/api/ssh/transfer/status?id=' + encodeURIComponent(tid));
      info = (r && r.transfer) || null;
      if (!info) throw new Error(verb + '任务不存在');
      if (info.state !== 'running') break;
      const line = sshProgressLine(info);
      sshSetStatus(line, 'warn');
      sshShowTransferBar(info, { text: line, cancelling: true });
      await new Promise((resolve) => setTimeout(resolve, 220));
    }
    state.sshTransfer = null;
    if (!info || info.state === 'running') {
      sshShowTransferBar(info, { text: verb + '超时', state: 'error' });
      throw new Error(verb + '超时');
    }
    if (info.state !== 'done') {
      const msg = info.error || info.message || (verb + '失败');
      const canResume = !!(info.resumable || (info.progress && info.progress.resumable));
      sshSetStatus(verb + '失败：' + msg + (canResume ? '（可点击「续传」继续）' : ''), 'err');
      toast(verb + '失败：' + msg + (canResume ? '，可点击「续传」继续' : ''), 4200);
      const p = info.progress || {};
      sshShowTransferBar(info, {
        text: verb + '已中断 ' + Math.round(Number(p.percent || 0)) + '%：' + msg,
        state: info.state === 'cancelled' ? 'cancelled' : 'error',
        resume: canResume, cancelling: false,
      });
      if (!canResume) api('/api/ssh/transfer/release', { method: 'POST', body: { id: tid } }).catch(() => {});
      return null;
    }
    const doneLine = (info.progress && info.progress.total) ? ('已完成 ' + sshFmtBytes(info.progress.total)) : '已完成';
    sshShowTransferBar(info, { text: verb + '完成 · ' + doneLine, state: 'done' });
    setTimeout(() => { const bar = $('#sshTransferBar'); if (bar) bar.classList.add('hidden'); }, 1600);
    return info;
  }

  async function sshSaveDownloaded(tid, info) {
    const files = (info && info.files) || [];
    let url = '';
    let fallback = '';
    if (files.length === 1) {
      url = '/api/ssh/transfer/file?id=' + encodeURIComponent(tid) + '&name=' + encodeURIComponent(String(files[0].name || ''));
      fallback = String(files[0].name || '').split('/').pop() || 'download.bin';
    } else {
      url = '/api/ssh/transfer/archive?id=' + encodeURIComponent(tid);
      fallback = 'ssh-download.zip';
    }
    const res = await fetch(url, { headers: authHeaders() });
    if (!res.ok) {
      let msg = 'HTTP ' + res.status;
      try { const j = await res.json(); msg = (j && j.error) || msg; } catch (e2) { /* ignore */ }
      throw new Error(msg);
    }
    const blob = await res.blob();
    let name = fallback;
    try {
      const cd = res.headers.get('Content-Disposition') || '';
      const m = /filename\*=UTF-8''([^;]+)/i.exec(cd);
      if (m) name = decodeURIComponent(m[1]);
    } catch (e3) { /* ignore */ }
    sshTriggerDownload(blob, name);
    const msg = files.length === 1 ? ('已下载：' + name) : ('已下载 ' + files.length + ' 个文件（压缩包）：' + name);
    sshSetStatus(msg, 'ok');
    toast(msg, 3200);
  }

  async function sshResumeTransfer() {
    const btn = $('#btnSshResumeTransfer');
    const tid = String((btn && btn.dataset.tid) || '');
    if (!tid) return;
    try {
      sshSetStatus('正在续传上次中断的传输…', 'warn');
      const r = await api('/api/ssh/transfer/resume', { method: 'POST', body: { id: tid } });
      const tr = (r && r.transfer) || {};
      if (!tr.id) throw new Error('续传任务创建失败');
      api('/api/ssh/transfer/release', { method: 'POST', body: { id: tid } }).catch(() => {});
      const resumed = await sshWaitTransfer(tr.id, tr.direction || 'upload');
      if (!resumed) return;
      if ((tr.direction || 'upload') === 'download') {
        await sshSaveDownloaded(tr.id, resumed);
      } else {
        const msg = resumed.message || '续传完成';
        sshSetStatus(msg, 'ok');
        toast(msg, 3000);
      }
      api('/api/ssh/transfer/release', { method: 'POST', body: { id: tr.id } }).catch(() => {});
    } catch (e) {
      sshSetStatus('续传失败：' + (e.message || e), 'err');
      toast('续传失败：' + (e.message || e), 3600);
    }
  }

  async function sshPickDownload() {
    if (!ssh.id || !ssh.alive) {
      sshSetStatus('SSH 未连接，无法下载文件', 'warn');
      toast('请先连接 SSH 主机后再下载文件', 2800);
      return;
    }
    const remotePath = await sshAskText('从主机下载文件', '远端文件或目录路径（例如 /etc/hosts 或 /var/log）', '');
    if (remotePath === null) return;
    const rp = String(remotePath || '').trim();
    if (!rp) { toast('请填写远端文件或目录路径', 2600); return; }
    let tid = '';
    try {
      sshSetStatus('正在从主机下载 ' + rp + '…', 'warn');
      const r = await api('/api/ssh/download', { method: 'POST', body: { id: ssh.id, remote_path: rp } });
      const tr = (r && r.transfer) || {};
      tid = String(tr.id || '');
      const info = await sshWaitTransfer(tid, 'download');
      if (!info) return;
      await sshSaveDownloaded(tid, info);
      if (tid) api('/api/ssh/transfer/release', { method: 'POST', body: { id: tid } }).catch(() => {});
    } catch (e) {
      sshSetStatus('下载失败：' + (e.message || e), 'err');
      toast('下载失败：' + (e.message || e), 3800);
    }
  }

  function sshPasteText(text, enter) {
    const t = String(text === null || text === undefined ? '' : text);
    if (!t) {
      sshSetStatus('剪贴板中没有可粘贴的文本', 'warn');
      toast('剪贴板中没有可粘贴的文本', 2400);
      return false;
    }
    if (!ssh.id || !ssh.alive) {
      sshSetStatus('SSH 会话未连接，无法粘贴', 'warn');
      return false;
    }
    sshSend(t.replace(/\r\n?/g, '\r') + (enter ? '\r' : ''));
    sshSetStatus(enter ? '已粘贴剪贴板内容并回车' : '已粘贴剪贴板内容到终端', 'ok');
    return true;
  }

  async function sshPasteClipboard(enter) {
    let text = null;
    try {
      if (navigator.clipboard && navigator.clipboard.readText) text = await navigator.clipboard.readText();
    } catch (e) { text = null; }
    if (text === null || text === undefined) {
      sshSetStatus('无法读取剪贴板，请按 Ctrl+V 粘贴剪贴板内容', 'warn');
      toast('请按 Ctrl+V 粘贴剪贴板内容', 2600);
      sshFocusInput();
      return;
    }
    sshPasteText(text, enter);
  }

  function sshDocPaste(e) {
    const panel = $('#panelSsh');
    if (!panel || panel.classList.contains('hidden')) return;
    const t = e.target;
    if (t && t.closest && t.closest('#sshHostsModal, #sshSettingsModal, #sshPwdModal, #sshTextModal, #sshConfirmModal')) return;
    if (t && t.id === 'sshAiInput') return;
    const cd = e.clipboardData || window.clipboardData;
    const text = cd ? cd.getData('text') : '';
    if (!text) return;
    e.preventDefault();
    sshPasteText(text, false);
  }

  function sshOnSelectionChange() {
    if (!ssh.pendingHtml) return;
    if (sshSelectionText()) return;
    ssh.pendingHtml = '';
    sshScheduleRender();
  }

  function sshOnKeyDown(e) {
    if (!ssh.id || !ssh.alive) return;
    if (e.isComposing || ssh.composing || e.keyCode === 229) return;
    const key = e.key;
    const ctrl = e.ctrlKey && !e.altKey && !e.metaKey;
    const alt = e.altKey && !e.ctrlKey && !e.metaKey;
    if (ctrl && e.shiftKey && (key === 'C' || key === 'c')) {
      e.preventDefault();
      if (!sshCopySelectionOrAll()) sshCopyOutput();
      return;
    }
    if (ctrl && !e.shiftKey && (key === 'c' || key === 'C') && sshSelectionText()) {
      e.preventDefault();
      sshCopySelectionOrAll();
      return;
    }
    if (ctrl && !e.shiftKey && (key === 'v' || key === 'V')) return;
    if (ctrl && !e.shiftKey && key === 'Insert') {
      e.preventDefault();
      if (!sshCopySelectionOrAll()) sshCopyOutput();
      return;
    }
    if (ctrl && e.shiftKey && (key === 'Insert' || key === 'V' || key === 'v')) return;
    if (alt) {
      if (key && key.length === 1) { e.preventDefault(); sshSend('\x1b' + key); }
      return;
    }
    if (ctrl) {
      const k = key && key.length === 1 ? key.toLowerCase() : '';
      if (k && Object.prototype.hasOwnProperty.call(SSH_CTRL, k)) { e.preventDefault(); sshSend(SSH_CTRL[k]); return; }
      if (k >= 'a' && k <= 'z') { e.preventDefault(); sshSend(String.fromCharCode(k.charCodeAt(0) - 96)); return; }
      if (SSH_KEYS[key]) {
        e.preventDefault();
        const map = { ArrowUp: '\x1b[1;5A', ArrowDown: '\x1b[1;5B', ArrowRight: '\x1b[1;5C', ArrowLeft: '\x1b[1;5D' };
        sshSend(map[key] || SSH_KEYS[key]);
      }
      return;
    }
    if (key && Object.prototype.hasOwnProperty.call(SSH_KEYS, key)) {
      e.preventDefault();
      sshSend(SSH_KEYS[key]);
    }
  }

  // v3.0.50：终端画面 / 页面空闲焦点下的快捷键同样转发给终端（拖选文本后焦点可能离开隐藏输入框），
  // 并拦截浏览器默认行为（Ctrl+U 查看源代码、Ctrl+A 全选页面等）。
  function sshDocKeyDown(e) {
    if (e.defaultPrevented) return;
    if (e.target && e.target.id === 'sshInput') return;
    const panel = $('#panelSsh');
    if (!panel || panel.classList.contains('hidden')) return;
    if (ssh.pwdResolve || ssh.textResolve || ssh.confirmResolve) return;
    const hostsModal = $('#sshHostsModal');
    const settingsModal = $('#sshSettingsModal');
    if ((hostsModal && !hostsModal.classList.contains('hidden')) || (settingsModal && !settingsModal.classList.contains('hidden'))) return;
    if (!ssh.id || !ssh.alive) return;
    const ae = document.activeElement;
    const screenEl = $('#sshScreen');
    if (ae && ae !== document.body && ae !== screenEl && ae !== $('#sshInput')) return;
    if (!(e.ctrlKey || e.metaKey || e.altKey)) return;
    sshOnKeyDown(e);
  }

  function sshKeyCopyEvent(e) {
    if (!(e.ctrlKey || e.metaKey) || e.shiftKey || e.altKey) return;
    const k = String(e.key || '').toLowerCase();
    if (k !== 'c' && k !== 'insert') return;
    if (!$('#panelSsh') || $('#panelSsh').classList.contains('hidden')) return;
    const sel = sshSelectionText();
    if (!sel) return;
    e.preventDefault();
    sshCopyText(sel, '已复制选中内容');
  }

  function sshOnInput() {
    if (ssh.composing) return;
    const el = $('#sshInput');
    if (!el) return;
    const v = String(el.value || '');
    el.value = '';
    if (!v) return;
    if (!ssh.id || !ssh.alive) return;
    sshSend(v.replace(/\r\n?/g, '\r'));
  }

  function sshPlainLines() {
    const toText = (runs) => {
      let text = '';
      let col = 0;
      (runs || []).forEach((r) => {
        if (!r) return;
        const s = Number(r[0]) || 0;
        const t = String(r[1] === undefined || r[1] === null ? '' : r[1]);
        if (s > col) text += ' '.repeat(s - col);
        text += t;
        col = s + sshCells(t);
      });
      return text.replace(/\s+$/, '');
    };
    const out = [];
    ssh.history.forEach((ln) => out.push(toText(Array.isArray(ln) ? ln : ((ln && ln.runs) || []))));
    const scr = ssh.screen;
    if (scr) (scr.lines || []).forEach((ln) => out.push(toText((ln && ln.runs) || [])));
    while (out.length && !out[out.length - 1]) out.pop();
    return out;
  }

  function sshLegacyCopy(text, done) {
    try {
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.style.position = 'fixed';
      ta.style.left = '-9999px';
      document.body.appendChild(ta);
      ta.select();
      document.execCommand('copy');
      ta.remove();
      done();
    } catch (e) {
      toast('复制失败，请使用 Ctrl+Shift+C 或手动选择', 2800);
    }
  }

  function sshBlankScreen() {
    const old = ssh.screen || {};
    const cols = Math.max(20, Number(old.cols || ssh.lastCols || 100));
    const rows = Math.max(5, Number(old.rows || ssh.lastRows || 30));
    const lines = [];
    for (let i = 0; i < rows; i++) lines.push({ runs: [] });
    return {
      cols: cols, rows: rows, cursor: [0, 0], cursor_visible: true,
      title: String(old.title || ''), alt: false, lines: lines,
    };
  }

  function sshClearViewLocal() {
    ssh.history = [];
    ssh.screen = sshBlankScreen();
    ssh.lastHtml = '';
    ssh.pendingHtml = '';
    ssh.follow = true;
    setScrollFollowPinned($('#sshScreen'), true);
    sshRender(true);
    try { $('#sshScreen').scrollTop = 0; } catch (e) { /* ignore */ }
  }

  async function sshClearView() {
    // v3.0.39：类似执行 clear 的清屏——清空屏幕与回滚历史，由服务端快照在首行保留当前提示符，并保持会话连接
    const sid = ssh.id;
    if (!sid || !ssh.alive) {
      sshClearViewLocal();
      return;
    }
    try {
      const d = await api('/api/ssh/clear', { method: 'POST', body: { id: sid } });
      if (sid !== ssh.id) return;
      if (d && d.ok) {
        ssh.cursor = Number(d.cursor || ssh.cursor || 0);
        ssh.follow = true;
        setScrollFollowPinned($('#sshScreen'), true);
        sshApply(d);
        try { $('#sshScreen').scrollTop = 0; } catch (e) { /* ignore */ }
      } else {
        toast('清屏失败：' + ((d && d.error) || '未知错误'), 2800);
      }
    } catch (e) {
      if (sid !== ssh.id) return;
      toast('清屏失败：' + (e.message || e), 3000);
      sshClearViewLocal();
    }
  }

  /* ---------- AI 助手（v3.0.55：SSH 会话级独立输出；样式参考 AI 诊断的助手消息：头像标题 / 排查步骤标签 / 可折叠思考 / 过程说明 / Markdown 回答） ---------- */
  function sshAiShow(show) {
    const hs = sshActiveHost();
    if (hs) hs.ai.panelVisible = !!show;
    const panel = $('#sshAiPanel');
    if (panel) panel.classList.toggle('hidden', !show);
    sshAiSyncLayout();
    if (show) sshAiScrollActive();
  }

  /* v3.0.57：SSH 终端与 AI 执行窗口之间的上下拖动分隔条（高度记忆到 localStorage） */
  const SSH_AI_HEIGHT_STORE = 'itexe_ssh_ai_height';
  function sshAiHeightBounds() {
    const main = document.querySelector('.ssh-main');
    const panel = $('#sshAiPanel');
    if (!main || !panel) return { min: 90, max: 320 };
    const toolbar = main.querySelector('.ssh-toolbar');
    const bar = main.querySelector('.ssh-ai-bar');
    const chrome = (toolbar ? toolbar.offsetHeight + 8 : 36) + (bar ? bar.offsetHeight + 9 : 42) + 24 + 12;
    const max = Math.max(110, main.clientHeight - chrome - 150);
    return { min: 90, max: Math.max(90, max) };
  }
  function sshAiApplyHeight() {
    const panel = $('#sshAiPanel');
    if (!panel) return;
    let h = 0;
    try { h = parseInt(localStorage.getItem(SSH_AI_HEIGHT_STORE) || '', 10); } catch (e) { h = 0; }
    if (!(h > 0)) { panel.style.height = ''; panel.style.maxHeight = ''; panel.classList.remove('ssh-ai-resized'); return; }
    const b = sshAiHeightBounds();
    h = Math.max(b.min, Math.min(b.max, h));
    panel.style.height = h + 'px';
    panel.style.maxHeight = 'none';
    panel.classList.add('ssh-ai-resized');
  }
  function sshAiSyncLayout() {
    const panel = $('#sshAiPanel');
    const splitter = $('#sshAiSplitter');
    const shown = !!(panel && !panel.classList.contains('hidden'));
    if (splitter) splitter.classList.toggle('hidden', !shown);
    if (shown) sshAiApplyHeight();
  }
  function sshAiBindSplitter() {
    const splitter = $('#sshAiSplitter');
    const panel = $('#sshAiPanel');
    if (!splitter || !panel) return;
    let drag = null;
    splitter.addEventListener('mousedown', (e) => {
      if (e.button !== 0) return;
      e.preventDefault();
      const rect = panel.getBoundingClientRect();
      const b = sshAiHeightBounds();
      const cur = Math.max(b.min, Math.min(b.max, Math.round(rect.height || 220)));
      drag = { startY: e.clientY, startH: cur, cur };
      splitter.classList.add('dragging');
      try { document.body.style.userSelect = 'none'; } catch (err) { /* ignore */ }
    });
    document.addEventListener('mousemove', (e) => {
      if (!drag) return;
      const b = sshAiHeightBounds();
      const h = Math.max(b.min, Math.min(b.max, Math.round(drag.startH - (e.clientY - drag.startY))));
      drag.cur = h;
      panel.style.height = h + 'px';
      panel.style.maxHeight = 'none';
      panel.classList.add('ssh-ai-resized');
    });
    const finishDrag = () => {
      if (!drag) return;
      const cur = drag.cur;
      drag = null;
      splitter.classList.remove('dragging');
      try { document.body.style.userSelect = ''; } catch (err) { /* ignore */ }
      try { localStorage.setItem(SSH_AI_HEIGHT_STORE, String(cur)); } catch (err) { /* ignore */ }
    };
    document.addEventListener('mouseup', finishDrag);
    splitter.addEventListener('dblclick', () => {
      panel.style.height = '';
      panel.style.maxHeight = '';
      panel.classList.remove('ssh-ai-resized');
      try { localStorage.removeItem(SSH_AI_HEIGHT_STORE); } catch (err) { /* ignore */ }
    });
    window.addEventListener('resize', () => {
      if (panel && !panel.classList.contains('hidden')) sshAiApplyHeight();
    });
  }

  function sshAiStatusDom(text, tone) {
    const el = $('#sshAiStatus');
    if (!el) return;
    el.textContent = text || '';
    el.classList.toggle('err', tone === 'err');
    el.classList.toggle('ok', tone === 'ok');
  }

  function sshAiStatusFor(hostKey, text, tone) {
    const hs = ssh.hosts[hostKey];
    if (!hs) return;
    hs.ai.statusText = String(text || '');
    hs.ai.statusTone = String(tone || '');
    if (hostKey === ssh.activeKey) sshAiStatusDom(hs.ai.statusText, hs.ai.statusTone);
  }

  function sshAiEl(tag, cls, text) {
    const el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text !== undefined && text !== null) el.textContent = String(text);
    return el;
  }

  function sshAiScrollActive(force) {
    const log = $('#sshAiLog');
    if (!log) return;
    bindScrollFollow(log, 32);
    scrollFollowStick(log, force === true, 32);
  }

  function sshAiScrollFor(hostKey) {
    if (hostKey === ssh.activeKey) sshAiScrollActive(false);
  }

  function sshAiRestoreForActive() {
    const hs = sshActiveHost();
    const log = $('#sshAiLog');
    const panel = $('#sshAiPanel');
    if (!hs) {
      if (log) log.innerHTML = '';
      if (panel) panel.classList.add('hidden');
      sshAiSyncLayout();
      return;
    }
    const ai = hs.ai;
    if (log) {
      log.innerHTML = '';
      log.appendChild(ai.logEl);
      resetScrollFollow(log);
    }
    const hasContent = !!(ai.logEl && ai.logEl.childNodes.length > 0);
    const show = !!(ai.panelVisible || ai.running || ai.result || hasContent);
    if (show) ai.panelVisible = true;
    if (panel) panel.classList.toggle('hidden', !show);
    sshAiSyncLayout();
    sshAiStatusDom(ai.statusText || '', ai.statusTone || '');
    sshAiSyncExport();
    if (show) sshAiScrollActive(true);
  }

  function sshSyncActiveAiUi() {
    const hs = sshActiveHost();
    if (!hs) {
      sshAiStatusDom('', '');
      sshAiSyncExport();
      sshAiSyncLayout();
      return;
    }
    sshAiStatusDom(hs.ai.statusText || '', hs.ai.statusTone || '');
    const panel = $('#sshAiPanel');
    if (panel) panel.classList.toggle('hidden', !hs.ai.panelVisible);
    sshAiSyncLayout();
    sshAiSyncExport();
  }

  function sshAiTimeText() {
    const d = new Date();
    const p = (n) => String(n).padStart(2, '0');
    return d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate()) + ' ' +
      p(d.getHours()) + ':' + p(d.getMinutes()) + ':' + p(d.getSeconds());
  }

  function sshAiFence(text, lang) {
    const v = String(text === undefined || text === null ? '' : text);
    const fence = v.indexOf('```') >= 0 ? '````' : '```';
    return fence + lang + '\r\n' + v + '\r\n' + fence;
  }

  function sshAiMarkdown(r) {
    const res = r || {};
    const lines = ['# SSH AI 执行结果', ''];
    lines.push('- 任务：' + String(res.task || '').replace(/\s+/g, ' ').trim());
    if (res.host) lines.push('- 主机：' + res.host);
    if (res.time) lines.push('- 时间：' + res.time);
    lines.push('- 状态：' + (res.cancelled ? '已停止' : (res.error ? '失败' : '完成')));
    if (Number(res.duration_ms) > 0) lines.push('- 耗时：' + (Number(res.duration_ms) / 1000).toFixed(2) + 's');
    let out = lines.join('\r\n');
    const steps = Array.isArray(res.steps) ? res.steps : [];
    steps.forEach((raw, i) => {
      const s = raw || {};
      const cmd = String(s.command || s.tool || '');
      const ms = Number(s.duration_ms) || 0;
      const ok = !!s.ok, blocked = !!s.blocked, timedOut = !!s.timed_out;
      const st = blocked ? '已拦截' : (ok ? '成功' : ('失败' + (timedOut ? '·超时' : '')));
      const head = '## 步骤 ' + (i + 1) + ' · ' + st + (ms > 0 ? '（' + (ms / 1000).toFixed(2) + 's）' : '');
      const output = String(s.output || s.error || '');
      out += '\r\n\r\n' + head + '\r\n\r\n命令：\r\n\r\n' + sshAiFence('$ ' + cmd, 'powershell') + '\r\n';
      if (output) out += '\r\n输出：\r\n\r\n' + sshAiFence(output, 'text') + '\r\n';
    });
    if (res.cancelled) out += '\r\n\r\n## 状态\r\n\r\n已停止：任务已取消\r\n';
    else if (res.error) out += '\r\n\r\n## 错误\r\n\r\n' + String(res.error) + '\r\n';
    else {
      const ans = String(res.answer || '');
      out += '\r\n\r\n## AI 回答\r\n\r\n' + (ans.trim() ? ans : '（模型未返回文字回答，请查看上方命令输出）') + '\r\n';
    }
    return out.replace(/\r\n/g, '\n').replace(/\n/g, '\r\n');
  }

  function sshAiSyncExport() {
    const btn = $('#btnSshAiExport');
    if (!btn) return;
    const ai = sshActiveAi();
    btn.disabled = !(ai && ai.result && !ai.running);
  }

  function sshAiExport() {
    const hs = sshActiveHost();
    const res = hs && hs.ai ? hs.ai.result : null;
    if (!res) { toast('暂无 AI 执行结果可导出', 2400); return; }
    const md = sshAiMarkdown(res);
    const rawHost = String(res.host || ssh.connHost || 'ssh').trim();
    const host = rawHost.replace(/[^A-Za-z0-9._-]+/g, '_').replace(/^[_.]+|[_.]+$/g, '').slice(0, 24) || 'ssh';
    const d = new Date();
    const p = (n) => String(n).padStart(2, '0');
    const ts = d.getFullYear() + p(d.getMonth() + 1) + p(d.getDate()) + '-' + p(d.getHours()) + p(d.getMinutes()) + p(d.getSeconds());
    const filename = 'AI执行结果-' + host + '-' + ts + '.md';
    try {
      const blob = new Blob(['\ufeff' + md], { type: 'text/markdown;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url; a.download = filename; a.style.display = 'none';
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => { try { URL.revokeObjectURL(url); } catch (e) { /* ignore */ } }, 4000);
      toast('已导出 AI 执行结果：' + filename, 3000);
    } catch (e) {
      toast('导出失败：' + (e.message || e), 3200);
    }
  }

  function sshAiAppendHead(log) {
    if (!log) return null;
    const model = String(((state.config || {}).llm || {}).model || '');
    const head = sshAiEl('div', 'ai-block ai-head msg-head');
    const av = sshAiEl('div', 'avatar');
    av.innerHTML = '<svg class="ico"><use href="#i-tool"/></svg>';
    head.appendChild(av);
    head.appendChild(sshAiEl('span', 'msg-role', 'Windows AI助手'));
    if (model) head.appendChild(sshAiEl('span', 'msg-model', model));
    log.appendChild(head);
    return head;
  }

  function sshAiAppendNotice(log, text, kind) {
    if (!log) return null;
    const cls = kind === 'stopped' ? 'ai-block ai-notice ai-stopped' : 'ai-block ai-notice ai-error';
    const div = sshAiEl('div', cls, text);
    log.appendChild(div);
    return div;
  }

  function sshAiAppendPreamble(log, text) {
    const value = String(text || '').trim();
    if (!log || !value) return null;
    const div = sshAiEl('div', 'ai-block ai-preamble');
    div.appendChild(sshAiEl('span', 'ai-preamble-text', value));
    log.appendChild(div);
    return div;
  }

  function sshAiAppendUser(log, text) {
    if (!log) return null;
    const block = sshAiEl('div', 'ai-block ai-user');
    block.appendChild(sshAiEl('span', 'ai-user-text', text));
    log.appendChild(block);
    return block;
  }

  function sshAiAppendStep(log, step, index, running) {
    if (!log) return null;
    let box = log.querySelector('.ai-steps');
    if (!box) {
      box = sshAiEl('div', 'ai-steps');
      log.appendChild(box);
    }
    const s = step || {};
    const isRunning = !!running || !!s.running;
    const ok = !!s.ok;
    const blocked = !!s.blocked;
    const tone = isRunning ? 'run' : (blocked ? 'warn' : (ok ? 'ok' : 'err'));
    const status = isRunning ? '执行中' : (blocked ? '已拦截' : (ok ? '成功' : ('失败' + (s.timed_out ? '·超时' : ''))));
    const block = sshAiEl('div', 'ai-block ai-step ai-step-' + tone);
    const head = sshAiEl('div', 'ai-step-head');
    if (isRunning) {
      head.appendChild(sshAiEl('span', 'spinner ai-step-spin'));
    } else {
      head.appendChild(sshAiEl('span', 'ai-step-mark ai-step-mark-' + tone, blocked ? '!' : (ok ? '✓' : '✕')));
    }
    head.appendChild(sshAiEl('span', 'ai-step-name', '步骤 ' + index));
    head.appendChild(sshAiEl('span', 'ai-badge ai-badge-' + tone, status));
    if (!isRunning && s.duration_ms) head.appendChild(sshAiEl('span', 'ai-step-dur', (Number(s.duration_ms) / 1000).toFixed(2) + 's'));
    block.appendChild(head);
    const cmdText = s.command ? String(s.command) : String(s.tool || '');
    const cmd = sshAiEl('pre', 'ai-cmd');
    cmd.appendChild(sshAiEl('code', '', '$ ' + cmdText));
    block.appendChild(cmd);
    const out = String(s.output || s.error || '');
    const clipped = out.length > 900 ? (out.slice(0, 900) + '…') : out;
    if (isRunning) {
      const pre = sshAiEl('pre', 'ai-out' + (out ? '' : ' hidden'));
      pre.appendChild(sshAiEl('code', '', out));
      block.appendChild(pre);
    } else if (clipped) {
      const pre = sshAiEl('pre', 'ai-out' + ((ok || blocked) ? '' : ' ai-out-err'));
      pre.appendChild(sshAiEl('code', '', clipped));
      block.appendChild(pre);
    }
    box.appendChild(block);
    return block;
  }

  function sshAiAnswerPlaceholder(ui) {
    if (!ui || !ui.answerBody) return;
    ui.answerBody.innerHTML = '<p class="ai-answer-empty">（模型未返回文字回答，请查看上方命令输出）</p>';
  }

  function sshAiReasonHeader(ui) {
    if (!ui.reasonHead) return;
    const n = String(ui.reasonRaw || '').length;
    const arrow = ui.reasonOpen ? '（收起）' : '（展开）';
    setReasonHead(ui.reasonHead, ui.reasonDone
      ? ('思考过程（' + n + ' 字） ' + arrow)
      : ('深度思考中…（' + n + ' 字） ' + arrow));
  }

  function sshAiReasonEnsure(ui) {
    if (ui.reasonBlock) return ui;
    const log = ui.log;
    if (!log) return ui;
    const block = sshAiEl('div', 'ai-block ai-reason open');
    const head = sshAiEl('div', 'ai-reason-head');
    head.innerHTML = reasonHeadHtml('深度思考中…（0 字） （收起）');
    const body = sshAiEl('div', 'ai-reason-body');
    block.appendChild(head);
    block.appendChild(body);
    log.appendChild(block);
    ui.reasonBlock = block; ui.reasonHead = head; ui.reasonBody = body;
    ui.reasonRaw = ''; ui.reasonOpen = true; ui.reasonDone = false;
    bindScrollFollow(body, 32);
    head.addEventListener('click', () => {
      if (!ui.reasonBlock) return;
      ui.reasonOpen = !ui.reasonOpen;
      ui.reasonBlock.classList.toggle('open', ui.reasonOpen);
      sshAiReasonHeader(ui);
      if (ui.reasonOpen) scrollFollowStick(ui.reasonBody, true, 32);
    });
    return ui;
  }

  function sshAiReasonAppend(ui, text) {
    const t = String(text || '');
    if (!t) return;
    sshAiReasonEnsure(ui);
    if (!ui.reasonBlock) return;
    ui.reasonDone = false;
    ui.reasonRaw = String(ui.reasonRaw || '') + t;
    ui.reasonBody.textContent = ui.reasonRaw;
    if (!ui.reasonOpen) { ui.reasonOpen = true; ui.reasonBlock.classList.add('open'); }
    sshAiReasonHeader(ui);
    scrollFollowStick(ui.reasonBody, false, 32);
    sshAiScrollFor(ui.hostKey);
  }

  function sshAiReasonFinish(ui, collapse) {
    if (!ui.reasonBlock) return;
    ui.reasonDone = true;
    if (collapse !== false) {
      ui.reasonOpen = false;
      ui.reasonBlock.classList.remove('open');
    }
    sshAiReasonHeader(ui);
  }

  function sshAiAnswerEnsure(ui) {
    if (ui.answerBlock) return ui;
    const log = ui.log;
    if (!log) return ui;
    const block = sshAiEl('div', 'ai-block ai-answer');
    const body = sshAiEl('div', 'ai-answer-body ai-md md ai-streaming');
    block.appendChild(body);
    log.appendChild(block);
    ui.answerBlock = block; ui.answerHead = null; ui.answerBody = body; ui.answerRaw = '';
    return ui;
  }

  function sshAiAnswerAppend(ui, text) {
    const t = String(text || '');
    if (!t) return;
    sshAiAnswerEnsure(ui);
    if (!ui.answerBody) return;
    if (ui.reasonBlock && !ui.reasonDone) sshAiReasonFinish(ui, true);
    ui.answerRaw = String(ui.answerRaw || '') + t;
    ui.answerBody.classList.add('ai-streaming');
    ui.answerBody.textContent = ui.answerRaw;
    sshAiScrollFor(ui.hostKey);
  }

  function sshAiAnswerReset(ui) {
    if (!ui.answerBlock) return;
    const raw = String(ui.answerRaw || '').trim();
    if (raw) sshAiAppendPreamble(ui.log, raw);
    try { if (ui.answerBlock.parentNode) ui.answerBlock.parentNode.removeChild(ui.answerBlock); } catch (e) { /* ignore */ }
    ui.answerBlock = null; ui.answerHead = null; ui.answerBody = null; ui.answerRaw = '';
  }

  function sshAiAnswerFinish(ui, answer) {
    const value = String(answer === undefined || answer === null ? (ui.answerRaw || '') : answer);
    sshAiAnswerEnsure(ui);
    if (!ui.answerBody) return;
    ui.answerBody.classList.remove('ai-streaming');
    ui.answerBody.innerHTML = value.trim() ? mdToHtml(value) : '';
    if (!value.trim()) sshAiAnswerPlaceholder(ui);
    ui.answerRaw = value;
    sshAiScrollFor(ui.hostKey);
  }

  function sshAiSetRunningFor(hostKey, running) {
    const hs = ssh.hosts[hostKey];
    if (!hs) return;
    hs.ai.running = !!running;
    if (hostKey === ssh.activeKey) {
      sshSyncButtons();
      sshAiSyncExport();
    }
  }

  function sshAiCollectSteps(ui, fallback) {
    if (Array.isArray(fallback) && fallback.length) return fallback;
    const keys = Object.keys(ui.completedSteps || {}).map((k) => Number(k)).sort((a, b) => a - b);
    return keys.map((k) => ui.completedSteps[k]).filter(Boolean);
  }

  async function sshAiRun() {
    const input = $('#sshAiInput');
    const text = String((input && input.value) || '').trim();
    const hs = sshActiveHost();
    if (!hs || !ssh.id || !ssh.alive) { toast('SSH 未连接：请先在左侧主机列表点击主机连接，再点击「AI执行」', 3000); return; }
    if (!text) { toast('请输入要交给模型的任务', 2600); return; }
    const ai = hs.ai;
    if (ai.running) { toast('模型任务正在执行，请等待完成或先点击「停止」', 2800); return; }
    const cfg = ssh.settings || {};
    if (cfg.ai_exec_enabled === false) {
      toast('已在「设置」中关闭「允许模型在 SSH 会话中执行命令」，请先开启', 3200);
      return;
    }
    if (input) input.value = '';
    const hostKey = ssh.activeKey;
    const log = ai.logEl;
    log.innerHTML = '';
    resetScrollFollow(log);
    ai.result = null;
    ai.panelVisible = true;
    ai.statusText = '模型正在处理…（会在当前终端会话中执行命令）';
    ai.statusTone = '';
    sshAiShow(true);
    sshAiAppendUser(log, text);
    sshAiAppendHead(log);
    sshAiAppendStepInit(log);
    sshAiStatusFor(hostKey, ai.statusText, '');
    sshAiSyncExport();
    const startedAt = Date.now();
    const result = { task: text, host: sshTargetTextOf(hs.fields), steps: [], answer: '', error: '', cancelled: false, duration_ms: 0, time: '' };
    const ui = {
      hostKey: hostKey, log: log,
      reasonBlock: null, reasonHead: null, reasonBody: null, reasonRaw: '', reasonOpen: false, reasonDone: false,
      answerBlock: null, answerHead: null, answerBody: null, answerRaw: '',
      runningSteps: {}, completedSteps: {},
    };
    ai.requestId = 'ssh-ai-' + Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
    const reqId = ai.requestId;
    sshAiSetRunningFor(hostKey, true);
    let doneHandled = false;

    const applyResult = (raw) => {
      if (doneHandled || ai.requestId !== reqId) return;
      doneHandled = true;
      const res = raw || {};
      const steps = sshAiCollectSteps(ui, res.steps);
      steps.forEach((st, i) => {
        const idx = i + 1;
        if (!ui.completedSteps[idx]) sshAiAppendStep(log, st, idx);
        ui.completedSteps[idx] = ui.completedSteps[idx] || st;
      });
      result.steps = steps;
      sshAiReasonFinish(ui, true);
      if (res.cancelled) {
        result.cancelled = true;
        sshAiAppendNotice(log, '已停止：任务已取消', 'stopped');
        sshAiStatusFor(hostKey, '已停止', 'err');
      } else if (res.ok) {
        result.answer = String(res.answer === undefined || res.answer === null ? (ui.answerRaw || '') : res.answer);
        sshAiAnswerFinish(ui, result.answer);
        sshAiStatusFor(hostKey, '完成' + (steps.length ? '（' + steps.length + ' 步）' : ''), 'ok');
      } else {
        const errText = String(res.error || '模型未返回结果');
        result.error = errText;
        sshAiAppendNotice(log, '失败：' + errText, 'error');
        sshAiStatusFor(hostKey, '失败', 'err');
      }
      result.duration_ms = Math.max(0, Date.now() - startedAt);
      result.time = sshAiTimeText();
      ai.result = result;
      if (hostKey === ssh.activeKey) sshAiSyncExport();
      sshAiScrollFor(hostKey);
    };

    const handleEvent = (ev) => {
      if (!ev || !ev.type || ai.requestId !== reqId) return;
      if (ev.type === 'reasoning') {
        sshAiReasonAppend(ui, String(ev.text || ''));
        sshAiStatusFor(hostKey, '模型思考中…（已输出 ' + String(ui.reasonRaw || '').length + ' 字）', '');
        return;
      }
      if (ev.type === 'delta') {
        sshAiAnswerAppend(ui, String(ev.text || ''));
        sshAiStatusFor(hostKey, '正在生成回答…', '');
        return;
      }
      if (ev.type === 'answer_reset') { sshAiAnswerReset(ui); return; }
      if (ev.type === 'step_start') {
        sshAiReasonFinish(ui, true);
        const idx = Number(ev.index) || (Object.keys(ui.runningSteps).length + 1);
        const card = sshAiAppendStep(log, { tool: ev.tool, command: ev.command, running: true, output: '' }, idx, true);
        ui.runningSteps[idx] = card;
        sshAiStatusFor(hostKey, '正在执行步骤 ' + idx + '…', '');
        sshAiScrollFor(hostKey);
        return;
      }
      if (ev.type === 'step_output') {
        const idx = Number(ev.index) || 0;
        const card = ui.runningSteps[idx];
        if (card) {
          const pre = card.querySelector('pre.ai-out');
          if (pre) {
            const out = String(ev.output || '');
            pre.querySelector('code').textContent = out.length > 1200 ? ('…' + out.slice(-1200)) : out;
            pre.classList.toggle('hidden', !out);
          }
          sshAiScrollFor(hostKey);
        }
        return;
      }
      if (ev.type === 'step') {
        const idx = Number(ev.index) || 0;
        const st = ev.step || {};
        const old = ui.runningSteps[idx];
        const fresh = sshAiAppendStep(log, st, idx);
        if (old && old.parentNode) {
          try { old.parentNode.replaceChild(fresh, old); } catch (e) { /* ignore */ }
        }
        ui.completedSteps[idx] = st;
        delete ui.runningSteps[idx];
        sshAiStatusFor(hostKey, '已完成步骤 ' + idx + '，模型继续处理…', '');
        sshAiScrollFor(hostKey);
        return;
      }
      if (ev.type === 'done') { applyResult(ev.result || {}); return; }
      if (ev.type === 'error') {
        applyResult({ ok: false, error: ev.error || '模型执行失败', cancelled: false, answer: '' });
      }
    };

    try {
      const resp = await fetch('/api/ssh/ai/stream', {
        method: 'POST',
        headers: authHeaders({ 'Content-Type': 'application/json' }),
        body: JSON.stringify({ id: ssh.id, text: text, request_id: reqId }),
      });
      if (!resp.ok || !resp.body) {
        let msg = '请求失败（HTTP ' + resp.status + '）';
        try { const j = await resp.json(); if (j && j.error) msg = j.error; } catch (e) { /* ignore */ }
        throw new Error(msg);
      }
      const reader = resp.body.getReader();
      const decoder = new TextDecoder('utf-8');
      let buf = '';
      let pending = null;
      let frame = 0;
      const flushDelta = () => {
        if (frame) cancelAnimationFrame(frame);
        frame = 0;
        if (pending) { const p = pending; pending = null; handleEvent(p); }
      };
      const handleBlock = (raw) => {
        const line = raw.replace(/\r/g, '').split('\n').filter((x) => x.startsWith('data:'))
          .map((x) => x.slice(5).trim()).join('');
        if (!line) return;
        let ev;
        try { ev = JSON.parse(line); } catch (e) { return; }
        if (!ev || !ev.type) return;
        if (ev.type === 'reasoning' || ev.type === 'delta') {
          if (pending && pending.type !== ev.type) flushDelta();
          if (pending) pending.text += ev.text || '';
          else pending = { type: ev.type, text: ev.text || '' };
          if (!frame) frame = requestAnimationFrame(flushDelta);
        } else {
          flushDelta();
          handleEvent(ev);
        }
      };
      while (true) {
        const chunk = await reader.read();
        if (chunk.done) break;
        buf += decoder.decode(chunk.value, { stream: true });
        let idx;
        while ((idx = buf.indexOf('\n\n')) >= 0) {
          const raw = buf.slice(0, idx);
          buf = buf.slice(idx + 2);
          if (raw.trim()) handleBlock(raw);
        }
      }
      if (buf.trim()) handleBlock(buf);
      flushDelta();
      if (!doneHandled && ai.requestId === reqId) {
        applyResult({ ok: false, error: '连接中断：未收到完整结果', cancelled: false,
          steps: sshAiCollectSteps(ui, []), answer: '' });
      }
    } catch (e) {
      if (!doneHandled && ai.requestId === reqId) {
        result.error = String(e && e.message ? e.message : e);
        result.duration_ms = Math.max(0, Date.now() - startedAt);
        result.time = sshAiTimeText();
        result.steps = sshAiCollectSteps(ui, []);
        sshAiReasonFinish(ui, true);
        sshAiAppendNotice(log, '失败：' + result.error, 'error');
        sshAiStatusFor(hostKey, '失败', 'err');
        ai.result = result;
        sshAiSyncExport();
        doneHandled = true;
      }
    } finally {
      if (reqId === ai.requestId) {
        ai.requestId = '';
        sshAiSetRunningFor(hostKey, false);
        if (hostKey === ssh.activeKey) {
          sshAiStatusFor(hostKey, ai.statusText, ai.statusTone);
          try { if (input) input.focus(); } catch (e2) { /* ignore */ }
        }
      }
    }
  }

  function sshAiAppendStepInit(log) {
    if (!log) return null;
    const box = sshAiEl('div', 'ai-steps');
    log.appendChild(box);
    return box;
  }

  async function sshAiStop() {
    const hs = sshActiveHost();
    const ai = hs ? hs.ai : null;
    if (!ai || !ai.running) return;
    sshAiStatusFor(ssh.activeKey, '正在停止…', '');
    try {
      await api('/api/ssh/ai/stop', { method: 'POST', body: { request_id: ai.requestId, id: ssh.id } });
    } catch (e) { toast('停止失败：' + (e.message || e), 2800); }
  }

  /* ---------- 笔记（v3.0.43 体验优化：自动保存 + 版本历史、回收站、标签/最近/全文搜索、Markdown 导入导出、图片管理、大纲、快捷键与拖拽） ---------- */
  const NOTES_RICH_PREFIX = '<!-- itexe-notes-rich:v1 -->';
  const NOTES_FONT_SIZES = [12, 14, 16, 18, 20, 24, 28];
  const NOTES_DEFAULT_SIZE = 14;
  const NOTES_AUTO_SAVE_MS = 4000;
  const NOTES_MAX_IMAGE_SIDE = 1600;
  const notesState = {
    folders: [], items: [], formats: [{ ext: '.md', label: 'Markdown' }], root: '',
    dir: '', path: '', dirty: false, collapsed: {}, inputResolve: null,
    lastColor: '#c0392b', lastBg: '#fff3a3', range: null,
    allTags: [], recent: [], tags: [], searchQuery: '', tagFilter: '', searchActive: false,
    searchResults: [], searchTotal: 0, selectedImg: null, saving: false, saveAgain: false,
    editVersion: 0, autoSavedAt: '', autoTimer: 0, draftTimer: 0, searchTimer: 0, linkifyTimer: 0,
    composing: false, historyPath: '', historyVersions: [], historyActiveId: '', trashItems: [],
    sideCollapsed: false,
  };

  function notesNormalizeFontSize(value) {
    const s = String(value === undefined || value === null ? '' : value).trim().toLowerCase();
    const m = /^(\d+(?:\.\d+)?)\s*(px|pt)?$/.exec(s);
    if (!m) return '';
    let num = parseFloat(m[1]);
    if (!isFinite(num)) return '';
    if ((m[2] || 'px') === 'pt') num = num * 4 / 3;
    const px = Math.round(num);
    if (px < 8 || px > 72) return '';
    return String(px);
  }

  function notesBaseName(path) {
    const s = String(path || '');
    const i = s.lastIndexOf('/');
    return i >= 0 ? s.slice(i + 1) : s;
  }

  function notesReplaceDirPrefix(value, oldDir, newDir) {
    const s = String(value || '');
    if (!s || !oldDir || !newDir) return s;
    if (s === oldDir) return newDir;
    if (s.indexOf(oldDir + '/') === 0) return newDir + s.slice(oldDir.length);
    return s;
  }

  function notesStem(path) {
    const name = notesBaseName(path);
    const i = name.lastIndexOf('.');
    return i > 0 ? name.slice(0, i) : name;
  }

  function notesHexColor(value) {
    const s = String(value || '').trim().toLowerCase();
    if (/^#[0-9a-f]{6}$/.test(s)) return s;
    if (/^#[0-9a-f]{3}$/.test(s)) return '#' + s[1] + s[1] + s[2] + s[2] + s[3] + s[3];
    const m = /^rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)/.exec(s);
    if (m) {
      const h = (n) => Math.max(0, Math.min(255, Number(n))).toString(16).padStart(2, '0');
      return '#' + h(m[1]) + h(m[2]) + h(m[3]);
    }
    return '';
  }

  function notesNowTime() {
    const d = new Date();
    const p = (n) => String(n).padStart(2, '0');
    return p(d.getHours()) + ':' + p(d.getMinutes()) + ':' + p(d.getSeconds());
  }

  function notesFormatSize(n) {
    const v = Number(n || 0);
    if (v < 1024) return v + ' B';
    if (v < 1024 * 1024) return (v / 1024).toFixed(v < 10240 ? 1 : 0) + ' KB';
    return (v / 1024 / 1024).toFixed(1) + ' MB';
  }

  function notesDecodeEntities(s) {
    const ta = document.createElement('textarea');
    ta.innerHTML = String(s || '');
    return ta.value;
  }

  function notesReadableText(content) {
    const html = notesHtmlFromContent(content || '');
    return notesDecodeEntities(html
      .replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi, ' ')
      .replace(/<style\b[^>]*>[\s\S]*?<\/style>/gi, ' ')
      .replace(/<img\b[^>]*>/gi, ' ')
      .replace(/<br\s*\/?>/gi, '\n')
      .replace(/<\/(p|div|li|blockquote|h[1-6]|pre|tr)>/gi, '\n')
      .replace(/<[^>]+>/g, ''))
      .replace(/\u00a0/g, ' ')
      .split('\n').map((ln) => ln.replace(/[ \t]+$/g, '')).join('\n').replace(/\n{3,}/g, '\n\n').trim();
  }

  function notesUpdateTitle() {
    const title = $('#notesTitle');
    const dirty = $('#notesDirty');
    const tagsBox = $('#notesTags');
    if (title) title.textContent = notesState.path ? notesBaseName(notesState.path) : '';
    if (dirty) {
      if (notesState.dirty) dirty.textContent = '● 未保存';
      else if (notesState.path) dirty.textContent = '已保存' + (notesState.autoSavedAt ? ' · 自动保存 ' + notesState.autoSavedAt : '');
      else dirty.textContent = '';
    }
    if (tagsBox) {
      tagsBox.innerHTML = (notesState.tags || []).map((t) => '<span class="notes-tag-chip">#' + esc(String(t)) + '</span>').join('');
    }
    const noNote = !notesState.path;
    ['btnNotesSave', 'btnNotesExport', 'btnNotesBold', 'btnNotesCode', 'btnNotesSize', 'btnNotesExportMd', 'btnNotesTag'].forEach((id) => {
      const b = $('#' + id);
      if (b) b.disabled = noNote;
    });
    ['notesColor', 'notesBg'].forEach((id) => {
      const el = $('#' + id);
      if (el) el.disabled = noNote;
    });
  }

  function notesFindItem(path) {
    return (notesState.items || []).find((n) => n && n.path === path) || null;
  }

  function notesRenderFilterBar() {
    const bar = $('#notesFilterBar');
    if (!bar) return;
    const tags = notesState.allTags || [];
    const active = notesState.tagFilter;
    if (!tags.length && !active && !notesState.searchActive) {
      bar.classList.add('hidden');
      bar.innerHTML = '';
      return;
    }
    const bits = [];
    bits.push('<span class="notes-filter-label">标签</span>');
    bits.push('<button type="button" class="notes-filter-chip' + (!active ? ' active' : '') + '" data-notes-tag="">全部</button>');
    tags.forEach((t) => {
      const on = active && String(active).toLowerCase() === String(t).toLowerCase();
      bits.push('<button type="button" class="notes-filter-chip' + (on ? ' active' : '') + '" data-notes-tag="' + esc(String(t)) + '">#' + esc(String(t)) + '</button>');
    });
    if (active) bits.push('<button type="button" class="notes-filter-clear" data-notes-clear-search="1">清除筛选</button>');
    if (notesState.searchActive) bits.push('<span class="notes-filter-label">共 ' + Number(notesState.searchTotal || 0) + ' 条结果</span>');
    bar.innerHTML = bits.join('');
    bar.classList.remove('hidden');
  }

  function notesRenderRecent() {
    const box = $('#notesRecent');
    if (!box) return;
    if (notesState.searchActive || notesState.searchQuery || notesState.tagFilter) {
      box.classList.add('hidden');
      box.innerHTML = '';
      return;
    }
    const recent = (notesState.recent || []).map((p) => notesFindItem(p)).filter(Boolean).slice(0, 5);
    if (!recent.length) {
      box.classList.add('hidden');
      box.innerHTML = '';
      return;
    }
    box.innerHTML = '<div class="notes-recent-title">最近打开</div>' + recent.map((n) =>
      '<button type="button" class="notes-recent-item" data-recent-path="' + esc(String(n.path)) + '" title="' + esc(String(n.path)) + '">' + ico('file') + ' <span>' + esc(String(n.name || n.path)) + '</span></button>'
    ).join('');
    box.classList.remove('hidden');
  }

  function notesRenderTree() {
    const box = $('#notesTree');
    if (!box) return;
    if (notesState.searchActive) {
      const results = notesState.searchResults || [];
      if (!results.length) {
        box.innerHTML = '<div class="notes-search-empty">没有找到匹配的笔记<br>可尝试更换关键词或清除标签筛选</div>';
        return;
      }
      box.innerHTML = results.map((n) => {
        const path = String(n.path || '');
        const active = path === notesState.path ? ' active' : '';
        const tagBits = (n.tags || []).map((t) => '#' + String(t)).join(' ');
        const metaBits = [n.dir ? String(n.dir) : '', tagBits].filter(Boolean).join(' · ') || '根目录';
        const snippet = String(n.snippet || '').trim() || '（空笔记）';
        return '<div class="notes-tree-note notes-search-hit' + active + '" data-path="' + esc(path) + '" title="' + esc(path) + '">' +
          '<span class="notes-hit-name">' + ico('file') + ' ' + esc(String(n.name || path)) + '</span>' +
          '<span class="notes-hit-snippet">' + esc(snippet) + '</span>' +
          '<span class="notes-hit-meta">' + esc(metaBits) + '</span></div>';
      }).join('');
      return;
    }
    const folders = (notesState.folders || []).slice().sort((a, b) => String(a).toLowerCase() < String(b).toLowerCase() ? -1 : 1);
    const children = {};
    folders.forEach((f) => {
      const i = f.lastIndexOf('/');
      const parent = i >= 0 ? f.slice(0, i) : '';
      if (!children[parent]) children[parent] = [];
      children[parent].push(f);
    });
    const notesByDir = {};
    (notesState.items || []).forEach((n) => {
      const d = String((n && n.dir) || '');
      if (!notesByDir[d]) notesByDir[d] = [];
      notesByDir[d].push(n);
    });
    Object.keys(notesByDir).forEach((k) => {
      notesByDir[k].sort((a, b) => String(a.name || '').toLowerCase() < String(b.name || '').toLowerCase() ? -1 : 1);
    });
    const html = [];
    function addNote(n, depth) {
      const path = String(n.path || '');
      const cls = 'notes-tree-note' + (path === notesState.path ? ' active' : '');
      const tagBits = (n.tags || []).map((t) => '#' + String(t)).join(' ');
      const tip = path + (tagBits ? '  ' + tagBits : '');
      const suffix = tagBits ? ' <span class="notes-grp-count">' + esc(tagBits) + '</span>' : '';
      html.push('<div class="' + cls + '" data-path="' + esc(path) + '" style="padding-left:' + (12 + depth * 14) + 'px" title="' + esc(tip) + '"><span class="notes-tree-label" style="overflow:hidden;text-overflow:ellipsis">' + ico('file') + ' ' + esc(String(n.name || path)) + '</span>' + suffix + '</div>');
    }
    function addDir(dir, label, depth) {
      const open = !notesState.collapsed[dir];
      const cnt = (notesByDir[dir] || []).length;
      const activeCls = (!notesState.path && notesState.dir === dir) ? ' active' : '';
      html.push('<div class="notes-tree-group' + activeCls + '" data-toggle="' + esc(dir) + '" data-dir="' + esc(dir) + '" style="padding-left:' + (8 + depth * 14) + 'px" title="' + esc(dir) + '">' +
        '<span class="notes-grp-caret' + (open ? ' open' : '') + '"></span>' +
        '<span class="notes-grp-name">' + esc(label) + '</span><span class="notes-grp-count">' + cnt + '</span></div>');
      if (!open) return;
      (children[dir] || []).forEach((sub) => addDir(sub, sub.slice(sub.lastIndexOf('/') + 1), depth + 1));
      (notesByDir[dir] || []).forEach((n) => addNote(n, depth + 1));
    }
    (children[''] || []).forEach((sub) => addDir(sub, sub.slice(sub.lastIndexOf('/') + 1), 0));
    (notesByDir[''] || []).forEach((n) => addNote(n, 0));
    box.innerHTML = html.join('');
  }

  function notesApplyTree(tree) {
    if (!tree) return;
    notesState.root = String(tree.root || '');
    notesState.folders = Array.isArray(tree.folders) ? tree.folders.slice() : [];
    notesState.items = Array.isArray(tree.notes) ? tree.notes.slice() : [];
    if (Array.isArray(tree.formats) && tree.formats.length) notesState.formats = tree.formats.slice();
    notesState.allTags = Array.isArray(tree.all_tags) ? tree.all_tags.slice() : [];
    notesState.recent = Array.isArray(tree.recent) ? tree.recent.slice() : [];
    if (notesState.dir && notesState.folders.indexOf(notesState.dir) < 0) notesState.dir = '';
    if (notesState.path) {
      const cur = notesFindItem(notesState.path);
      if (cur && Array.isArray(cur.tags)) notesState.tags = cur.tags.slice();
    }
    notesRenderFilterBar();
    notesRenderRecent();
    notesRenderTree();
    notesUpdateTitle();
  }

  async function notesRefresh() {
    const r = await api('/api/notes');
    notesApplyTree(r);
    return r;
  }

  function notesAfterTreeChange(tree) {
    if (tree) notesApplyTree(tree);
    if (notesState.searchActive || notesState.searchQuery || notesState.tagFilter) notesRunSearch(true);
    else notesRenderTree();
  }

  /* ---- 搜索 / 标签 / 最近打开 ---- */
  function notesScheduleSearch() {
    if (notesState.searchTimer) clearTimeout(notesState.searchTimer);
    notesState.searchTimer = setTimeout(() => { notesState.searchTimer = 0; notesRunSearch(); }, 180);
  }

  async function notesRunSearch(silent) {
    const input = $('#notesSearch');
    const q = String((input && input.value) || '').trim();
    notesState.searchQuery = q;
    const tag = String(notesState.tagFilter || '').trim();
    const active = !!q || !!tag;
    if (!active) {
      notesState.searchActive = false;
      notesState.searchResults = [];
      notesState.searchTotal = 0;
      try {
        await notesRefresh();
      } catch (e) {
        if (!silent) toast('刷新笔记列表失败：' + (e.message || e), 3000);
      }
      return;
    }
    try {
      const r = await api('/api/notes/search?q=' + encodeURIComponent(q) + '&tag=' + encodeURIComponent(tag));
      notesState.searchActive = true;
      notesState.searchResults = Array.isArray(r.results) ? r.results : [];
      notesState.searchTotal = Number(r.total || notesState.searchResults.length);
      notesRenderFilterBar();
      notesRenderRecent();
      notesRenderTree();
      notesUpdateTitle();
    } catch (e) {
      if (!silent) toast('搜索笔记失败：' + (e.message || e), 3200);
    }
  }

  async function notesClearSearch() {
    const input = $('#notesSearch');
    if (input) input.value = '';
    notesState.tagFilter = '';
    notesState.searchQuery = '';
    notesState.searchActive = false;
    notesState.searchResults = [];
    notesState.searchTotal = 0;
    try { await notesRefresh(); } catch (e) { toast('刷新笔记列表失败：' + (e.message || e), 3000); }
  }

  function notesSelectTag(tag) {
    const next = String(tag || '').trim();
    const cur = String(notesState.tagFilter || '').trim();
    notesState.tagFilter = (next && cur && next.toLowerCase() === cur.toLowerCase()) ? '' : next;
    notesRunSearch();
  }

  function notesOpenTagFilterMenu() {
    const btn = $('#btnNotesFilterTag');
    const tags = notesState.allTags || [];
    if (!tags.length && !notesState.tagFilter) {
      toast('还没有标签：打开一篇笔记后点击「标签」即可添加', 3000);
      return;
    }
    const items = [];
    items.push({ label: '全部标签', icon: 'i-folder', action: () => { notesState.tagFilter = ''; notesRunSearch(); } });
    tags.forEach((t) => {
      const on = notesState.tagFilter && String(t).toLowerCase() === String(notesState.tagFilter).toLowerCase();
      items.push({ label: (on ? '✓ ' : '#') + String(t), icon: 'i-tag', action: () => notesSelectTag(t) });
    });
    const r = btn ? btn.getBoundingClientRect() : { left: 20, bottom: 80 };
    sshShowMenu('#notesMenu', Math.round(r.left), Math.round(r.bottom + 4), items);
  }

  async function notesEditTags() {
    if (!notesState.path) { toast('请先新建或打开一篇笔记', 2600); return; }
    const value = await notesOpenInput('编辑标签', '多个标签用逗号或顿号分隔（最多 12 个，每个不超过 20 字）', (notesState.tags || []).join(', '));
    if (value === null) return;
    try {
      const r = await api('/api/notes/tags', { method: 'POST', body: { path: notesState.path, tags: String(value) } });
      notesState.tags = Array.isArray(r.tags) ? r.tags.slice() : [];
      notesAfterTreeChange(r.tree);
      notesUpdateTitle();
      toast((notesState.tags.length ? '标签已保存：' + notesState.tags.map((t) => '#' + t).join(' ') : '已清空标签'), 2400);
    } catch (e) { toast('保存标签失败：' + (e.message || e), 3200); }
  }

  /* ---- 富文本 HTML（三端统一子集：p / pre>code / b / span style(color,background-color,font-size) / br / img data URI） ---- */
  function notesPlainToHtml(text) {
    const s = String(text === undefined || text === null ? '' : text).replace(/\r\n?/g, '\n');
    if (!s) return '';
    return s.split('\n').map((ln) => '<p>' + (ln ? esc(ln) : '<br>') + '</p>').join('');
  }

  function notesHtmlFromContent(content) {
    const s = String(content === undefined || content === null ? '' : content).replace(/\r\n?/g, '\n');
    const t = s.replace(/^\s+/, '');
    if (t.indexOf(NOTES_RICH_PREFIX) === 0) return t.slice(NOTES_RICH_PREFIX.length).replace(/^\n+/, '');
    return notesPlainToHtml(s);
  }

  function notesSerializeEditor() {
    const root = $('#notesEditor');
    if (!root) return '';
    const blocks = [];
    let cur = [];
    const flushPara = () => {
      if (cur.length) { blocks.push({ code: false, html: cur.join('') }); cur = []; }
    };
    const wrapRun = (html, st) => {
      if (!html) return '';
      let out = html;
      const color = notesHexColor(st.color);
      const bg = notesHexColor(st.bg);
      const size = notesNormalizeFontSize(st.size);
      const style = (color ? 'color:' + color + ';' : '') + (bg ? 'background-color:' + bg + ';' : '')
        + (size && size !== String(NOTES_DEFAULT_SIZE) ? 'font-size:' + size + 'px;' : '');
      if (style) out = '<span style="' + style + '">' + out + '</span>';
      if (st.bold) out = '<b>' + out + '</b>';
      if (st.href) out = '<a href="' + esc(st.href) + '">' + out + '</a>';
      return out;
    };
    const pushText = (text, st) => {
      if (!text) return;
      const parts = String(text).replace(/\u00a0/g, ' ').split('\n');
      parts.forEach((part, idx) => {
        if (idx > 0) cur.push('<br>');
        if (part) cur.push(wrapRun(esc(part), st));
      });
    };
    const pushImage = (node, st) => {
      const src = String((node && node.getAttribute ? node.getAttribute('src') : node) || '');
      if (!/^data:image\/(png|jpe?g|gif|webp|bmp);base64,/i.test(src)) return;
      const width = node && node.getAttribute ? String(node.getAttribute('data-width') || '') : '';
      const align = node && node.getAttribute ? String(node.getAttribute('data-align') || '') : '';
      let tag = '<img src="' + src.replace(/"/g, '&quot;') + '"';
      if (/^(25|50|75|100)$/.test(width)) tag += ' data-width="' + width + '"';
      if (/^(left|center|right)$/.test(align)) tag += ' data-align="' + align + '"';
      tag += '>';
      cur.push(wrapRun(tag, st));
    };
    const walk = (node, st) => {
      if (!node) return;
      if (node.nodeType === 3) { pushText(node.nodeValue || '', st); return; }
      if (node.nodeType !== 1) return;
      const tag = String(node.tagName || '').toLowerCase();
      if (tag === 'br') { cur.push('<br>'); return; }
      if (tag === 'img') { pushImage(node, st); return; }
      if (tag === 'pre') {
        flushPara();
        const raw = (node.innerText !== undefined ? node.innerText : node.textContent) || '';
        const text = String(raw).replace(/\u00a0/g, ' ').replace(/\r\n?/g, '\n').replace(/\n+$/, '');
        blocks.push({ code: true, html: text });
        return;
      }
      if (tag === 'p' || tag === 'div' || tag === 'li' || tag === 'blockquote' || /^h[1-6]$/.test(tag)) {
        if (tag === 'div' && node.querySelector && node.querySelector('div,p,pre')) {
          Array.from(node.childNodes).forEach((ch) => walk(ch, st));
          flushPara();
          return;
        }
        flushPara();
        const st2 = Object.assign({}, st);
        Array.from(node.childNodes).forEach((ch) => walk(ch, st2));
        flushPara();
        return;
      }
      const st2 = Object.assign({}, st);
      if (tag === 'b' || tag === 'strong') st2.bold = true;
      if (tag === 'a') {
        const rawHref = String((node.getAttribute ? (node.getAttribute('href') || node.getAttribute('data-url')) : '') || '').trim();
        const abs = /^https?:\/\//i.test(rawHref) ? rawHref : (/^www\./i.test(rawHref) ? ('http://' + rawHref) : '');
        if (abs) st2.href = abs;
      }
      if (tag === 'span' || tag === 'font') {
        const colorAttr = node.getAttribute ? node.getAttribute('color') : '';
        if (colorAttr) st2.color = colorAttr;
        const style = (node.getAttribute ? node.getAttribute('style') : '') || '';
        const cm = /(?:^|;)\s*color\s*:\s*([^;]+)/i.exec(style);
        const bm = /(?:^|;)\s*background(?:-color)?\s*:\s*([^;]+)/i.exec(style);
        const fm = /(?:^|;)\s*font-size\s*:\s*([^;]+)/i.exec(style);
        const fw = /(?:^|;)\s*font-weight\s*:\s*([^;]+)/i.exec(style);
        if (cm) st2.color = cm[1].trim();
        if (bm) st2.bg = bm[1].trim();
        if (fm) {
          const sz = notesNormalizeFontSize(fm[1]);
          if (sz) st2.size = sz;
        }
        if (fw && (String(fw[1]).trim() === 'bold' || parseInt(fw[1], 10) >= 600)) st2.bold = true;
      }
      Array.from(node.childNodes).forEach((ch) => walk(ch, st2));
    };
    const baseState = () => ({ bold: false, color: '', bg: '', size: '', href: '' });
    Array.from(root.childNodes).forEach((ch) => {
      const tag = ch.nodeType === 1 ? String(ch.tagName || '').toLowerCase() : '';
      if (tag === 'pre' || tag === 'p' || tag === 'div') walk(ch, baseState());
      else {
        walk(ch, baseState());
        flushPara();
      }
    });
    flushPara();
    while (blocks.length && !blocks[0].code && !blocks[0].html) blocks.shift();
    while (blocks.length && !blocks[blocks.length - 1].code && !blocks[blocks.length - 1].html) blocks.pop();
    const out = [];
    for (let i = 0; i < blocks.length; i++) {
      const b = blocks[i];
      if (b.code) {
        const lines = [b.html];
        while (i + 1 < blocks.length && blocks[i + 1].code) { i++; lines.push(blocks[i].html); }
        out.push('<pre><code>' + esc(lines.join('\n')) + '</code></pre>');
      } else {
        out.push('<p>' + (b.html || '<br>') + '</p>');
      }
    }
    return out.join('');
  }

  function notesEditorContent() {
    return NOTES_RICH_PREFIX + '\n' + notesSerializeEditor();
  }

  function notesNormalizeEditorDom() {
    const ed = $('#notesEditor');
    if (!ed) return;
    ed.querySelectorAll('pre').forEach((pre) => {
      if (!String(pre.textContent || '')) pre.innerHTML = '<code><br></code>';
    });
  }

  function notesHideImageBar() {
    const bar = $('#notesImgBar');
    if (bar) bar.classList.add('hidden');
    const ed = $('#notesEditor');
    if (ed) ed.querySelectorAll('img.notes-img-selected').forEach((im) => im.classList.remove('notes-img-selected'));
    notesState.selectedImg = null;
  }

  function notesSetEditor(content, dirty) {
    const ed = $('#notesEditor');
    if (ed) ed.innerHTML = notesHtmlFromContent(content);
    notesNormalizeEditorDom();
    notesState.range = null;
    notesState.dirty = !!dirty;
    notesState.selectedImg = null;
    notesHideImageBar();
    notesUpdateTitle();
    notesUpdateToolbarState();
    notesLinkifyEditor(true);
  }

  function notesClearCurrent() {
    notesState.path = '';
    notesState.tags = [];
    notesSetEditor('', false);
    notesRenderTree();
    notesRenderRecent();
  }

  /* ---- 自动保存 / 手动保存 ---- */
  function notesClearAutoTimer() {
    if (notesState.autoTimer) { clearTimeout(notesState.autoTimer); notesState.autoTimer = 0; }
  }

  /* v3.0.58 第 7 项：未保存草稿（本地服务 data/notes/.meta/drafts），用于崩溃/意外关闭后的草稿恢复 */
  function notesClearDraftTimer() {
    if (notesState.draftTimer) { clearTimeout(notesState.draftTimer); notesState.draftTimer = 0; }
  }

  function notesScheduleDraftSave(delay) {
    notesClearDraftTimer();
    if (!notesState.path || !notesState.dirty) return;
    notesState.draftTimer = setTimeout(() => {
      notesState.draftTimer = 0;
      if (!notesState.path || !notesState.dirty) return;
      if (notesState.composing) { notesScheduleDraftSave(1200); return; }
      if (notesState.saving) { notesScheduleDraftSave(800); return; }
      const path = notesState.path;
      const content = notesEditorContent();
      api('/api/notes/draft', { method: 'POST', body: { path: path, content: content } }).catch(() => {});
    }, typeof delay === 'number' ? delay : 1500);
  }

  function notesDiscardDraft(path) {
    if (!path) return;
    api('/api/notes/draft/discard', { method: 'POST', body: { path: path } }).catch(() => {});
  }

  function notesScheduleAutoSave(delay) {
    notesClearAutoTimer();
    if (!notesState.path || !notesState.dirty) return;
    notesState.autoTimer = setTimeout(() => {
      notesState.autoTimer = 0;
      if (!notesState.path || !notesState.dirty) return;
      if (notesState.composing) { notesScheduleAutoSave(1500); return; }
      if (notesState.saving) { notesScheduleAutoSave(1000); return; }
      notesSave(true, true);
    }, typeof delay === 'number' ? delay : NOTES_AUTO_SAVE_MS);
  }

  function notesMarkDirty() {
    if (!notesState.path) return;
    notesState.editVersion += 1;
    if (!notesState.dirty) {
      notesState.dirty = true;
      notesState.autoSavedAt = '';
      notesUpdateTitle();
    }
    notesScheduleAutoSave();
    notesScheduleDraftSave();
  }

  function notesHandleEditorInput() {
    if (!notesState.path) return;
    notesMarkDirty();
    notesUpdateToolbarState();
  }

  async function notesSave(silent, auto) {
    if (!notesState.path) {
      if (!silent) toast('请先新建或打开一篇笔记', 2600);
      return false;
    }
    if (notesState.saving) {
      notesState.saveAgain = true;
      return false;
    }
    notesClearAutoTimer();
    notesClearDraftTimer();
    notesLinkifyEditor(true);
    const content = notesEditorContent();
    const version = notesState.editVersion;
    notesState.saving = true;
    try {
      const r = await api('/api/notes/save', { method: 'POST', body: { path: notesState.path, content: content } });
      notesState.saving = false;
      if (notesState.editVersion === version) {
        notesState.dirty = false;
        notesState.autoSavedAt = auto ? notesNowTime() : '';
      } else {
        notesState.dirty = true;
        notesScheduleAutoSave();
      }
      notesAfterTreeChange(r && r.tree);
      notesUpdateTitle();
      if (!silent) toast('笔记已保存：' + notesBaseName(notesState.path), 2200);
      if (notesState.saveAgain) {
        notesState.saveAgain = false;
        if (notesState.dirty) notesScheduleAutoSave(80);
      }
      return true;
    } catch (e) {
      notesState.saving = false;
      notesState.autoSavedAt = '';
      notesUpdateTitle();
      toast((auto ? '自动保存失败：' : '保存笔记失败：') + (e.message || e), 3200);
      if (auto && notesState.dirty) notesScheduleAutoSave(6000);
      if (notesState.dirty) notesScheduleDraftSave(1200);
      return false;
    }
  }

  async function notesEnsureSaved() {
    if (!notesState.dirty || !notesState.path) return true;
    const save = window.confirm('当前笔记有未保存的修改，是否先保存？\n点击「确定」保存并继续；点击「取消」不保存并继续。');
    if (save) return await notesSave(true);
    const dropPath = notesState.path;
    notesState.dirty = false;
    notesClearAutoTimer();
    notesClearDraftTimer();
    notesDiscardDraft(dropPath);
    notesUpdateTitle();
    return true;
  }

  function notesOpenInput(title, sub, initial) {
    return new Promise((resolve) => {
      const modal = $('#notesInputModal');
      const input = $('#notesInput');
      if (!modal || !input) { resolve(null); return; }
      notesState.inputResolve = resolve;
      $('#notesInputTitle').textContent = title || '';
      const subEl = $('#notesInputSub');
      if (subEl) {
        subEl.textContent = sub || '';
        subEl.classList.toggle('hidden', !sub);
      }
      input.value = String(initial || '');
      modal.classList.remove('hidden');
      setTimeout(() => { try { input.focus(); input.select(); } catch (e) { /* ignore */ } }, 10);
    });
  }

  function notesCloseInput(ok) {
    const modal = $('#notesInputModal');
    const input = $('#notesInput');
    if (modal) modal.classList.add('hidden');
    const resolve = notesState.inputResolve;
    notesState.inputResolve = null;
    if (resolve) resolve(ok ? String((input && input.value) || '') : null);
  }

  async function notesOpenFile(path) {
    path = String(path || '');
    if (!path || path === notesState.path) return;
    if (!(await notesEnsureSaved())) return;
    try {
      const r = await api('/api/notes/read?path=' + encodeURIComponent(path));
      const realPath = String(r.path || path);
      let content = r.content || '';
      let restoredDraft = false;
      try {
        const d = await api('/api/notes/draft?path=' + encodeURIComponent(realPath));
        const draft = d && d.draft;
        if (draft && typeof draft.content === 'string' && draft.content !== content) {
          if (window.confirm('检测到这篇笔记有未保存的草稿（' + (draft.updated_at || '未知时间') + '），是否恢复草稿内容？\n点击「确定」恢复草稿；点击「取消」丢弃草稿并使用磁盘内容。')) {
            content = draft.content;
            restoredDraft = true;
          } else {
            notesDiscardDraft(realPath);
          }
        }
      } catch (e) { /* 读取草稿失败时直接使用磁盘内容 */ }
      notesState.dir = String(r.dir || '');
      notesState.path = realPath;
      notesState.tags = Array.isArray(r.tags) ? r.tags.slice() : [];
      notesState.autoSavedAt = '';
      notesSetEditor(content, restoredDraft);
      if (restoredDraft) toast('已恢复未保存草稿：' + notesBaseName(realPath), 2800);
      notesState.recent = [notesState.path].concat((notesState.recent || []).filter((p) => p !== notesState.path)).slice(0, 12);
      notesRenderRecent();
      notesRenderTree();
      notesUpdateTitle();
      try { $('#notesEditor').focus(); } catch (e) { /* ignore */ }
    } catch (e) { toast('打开笔记失败：' + (e.message || e), 3200); }
  }

  async function notesNewFolder(parentDir) {
    const dir = parentDir === undefined || parentDir === null ? '' : String(parentDir || '');
    const name = await notesOpenInput('新建目录', '', '');
    if (name === null) return;
    if (!String(name).trim()) { toast('目录名称不能为空', 2400); return; }
    try {
      const r = await api('/api/notes/mkdir', { method: 'POST', body: { dir: dir, name: String(name).trim() } });
      notesState.dir = String((r && r.dir) || '');
      notesAfterTreeChange(r && r.tree);
      toast('已新建目录：' + notesState.dir, 2400);
    } catch (e) { toast('新建目录失败：' + (e.message || e), 3200); }
  }

  async function notesRenameFolder(dir) {
    const target = String(dir || '');
    if (!target) { toast('根目录不能重命名', 2600); return; }
    const oldName = notesBaseName(target);
    const name = await notesOpenInput('重命名目录', '', oldName);
    if (name === null) return;
    const clean = String(name).trim();
    if (!clean) { toast('目录名称不能为空', 2400); return; }
    if (clean === oldName) return;
    try {
      const r = await api('/api/notes/rename-dir', { method: 'POST', body: { dir: target, new_name: clean } });
      const newDir = String((r && r.dir) || target);
      notesState.dir = notesReplaceDirPrefix(notesState.dir, target, newDir);
      notesState.path = notesReplaceDirPrefix(notesState.path, target, newDir);
      const collapsed = {};
      Object.keys(notesState.collapsed || {}).forEach((k) => {
        collapsed[notesReplaceDirPrefix(k, target, newDir)] = true;
      });
      notesState.collapsed = collapsed;
      notesAfterTreeChange(r && r.tree);
      notesUpdateTitle();
      toast('已重命名目录：' + notesBaseName(newDir), 2400);
    } catch (e) { toast('重命名目录失败：' + (e.message || e), 3200); }
  }

  async function notesDeleteFolder(dir) {
    dir = String(dir || '');
    if (!dir) { toast('根目录不能删除', 2600); return; }
    if (!window.confirm('确定删除目录「' + dir + '」吗？\n仅空目录可删除。')) return;
    try {
      const r = await api('/api/notes/delete-dir', { method: 'POST', body: { dir: dir } });
      const parent = dir.indexOf('/') >= 0 ? dir.slice(0, dir.lastIndexOf('/')) : '';
      if (notesState.dir === dir || notesState.dir.indexOf(dir + '/') === 0) notesState.dir = parent;
      notesAfterTreeChange(r && r.tree);
      notesUpdateTitle();
      toast('已删除目录：' + dir, 2400);
    } catch (e) { toast('删除目录失败：' + (e.message || e), 3200); }
  }

  async function notesNewFile(dir) {
    const targetDir = dir === undefined || dir === null ? '' : String(dir || '');
    if (!(await notesEnsureSaved())) return;
    const name = await notesOpenInput('新建笔记', '名称中带扩展名时按该格式保存（如 笔记.txt），否则默认 .md', '新建笔记');
    if (name === null) return;
    if (!String(name).trim()) { toast('笔记名称不能为空', 2400); return; }
    try {
      const r = await api('/api/notes/create', { method: 'POST', body: { dir: targetDir, name: String(name).trim(), ext: '.md' } });
      notesState.dir = String(r.dir || targetDir);
      notesState.path = String(r.path || '');
      notesState.tags = Array.isArray(r.tags) ? r.tags.slice() : [];
      notesState.autoSavedAt = '';
      notesSetEditor(r.content || '', false);
      notesAfterTreeChange(r && r.tree);
      notesUpdateTitle();
      try { $('#notesEditor').focus(); } catch (e) { /* ignore */ }
      toast('已新建笔记：' + notesState.path, 2400);
    } catch (e) { toast('新建笔记失败：' + (e.message || e), 3200); }
  }

  async function notesRename(path) {
    const target = String(path || notesState.path || '');
    if (!target) { toast('请先在左侧选择要重命名的笔记', 2600); return; }
    if (target === notesState.path && notesState.dirty && !(await notesSave(true))) return;
    const oldName = notesBaseName(target);
    const name = await notesOpenInput('重命名笔记', '', oldName);
    if (name === null || !String(name).trim()) return;
    try {
      const r = await api('/api/notes/rename', { method: 'POST', body: { path: target, new_name: String(name).trim() } });
      if (target === notesState.path) {
        notesState.path = String(r.path || notesState.path);
        notesState.dir = String(r.dir || notesState.dir);
        notesState.tags = Array.isArray(r.tags) ? r.tags.slice() : notesState.tags;
      }
      notesAfterTreeChange(r && r.tree);
      notesUpdateTitle();
      toast('已重命名为：' + notesBaseName(r.path || target), 2400);
    } catch (e) { toast('重命名失败：' + (e.message || e), 3200); }
  }

  async function notesDeleteFile(path) {
    const target = String(path || notesState.path || '');
    if (!target) { toast('请先在左侧选择要删除的笔记', 2600); return; }
    const name = notesBaseName(target);
    if (!window.confirm('确定删除笔记「' + name + '」吗？\n删除后会移入回收站，可在「回收站」中恢复。')) return;
    try {
      const r = await api('/api/notes/delete', { method: 'POST', body: { path: target } });
      if (target === notesState.path) {
        notesState.path = '';
        notesState.tags = [];
        notesSetEditor('', false);
      }
      notesAfterTreeChange(r && r.tree);
      notesUpdateTitle();
      toast('已移入回收站：' + name, 2600);
    } catch (e) { toast('删除笔记失败：' + (e.message || e), 3200); }
  }

  function notesDownloadBlob(blob, filename) {
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = String(filename || 'download.bin');
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => { try { URL.revokeObjectURL(a.href); } catch (e3) { /* ignore */ } }, 1500);
  }

  async function notesExport(path) {
    const target = String(path || notesState.path || '');
    if (!target) { toast('请先新建或打开要导出的笔记', 2600); return; }
    if (target === notesState.path && notesState.dirty && !(await notesSave(true))) return;
    try {
      const r = await api('/api/notes/export-html?path=' + encodeURIComponent(target));
      if (!r || !r.ok) throw new Error((r && r.error) || '导出失败');
      notesDownloadBlob(new Blob([String(r.content || '')], { type: 'text/html;charset=utf-8' }), String(r.name || (notesStem(target) + '.html')));
      toast('笔记已导出：' + String(r.name || (notesStem(target) + '.html')), 2600);
    } catch (e) { toast('导出笔记失败：' + (e.message || e), 3200); }
  }

  async function notesExportMarkdown(path) {
    const target = String(path || notesState.path || '');
    if (!target) { toast('请先新建或打开要导出的笔记', 2600); return; }
    if (target === notesState.path && notesState.dirty && !(await notesSave(true))) return;
    try {
      const r = await api('/api/notes/export-markdown?path=' + encodeURIComponent(target));
      if (!r || !r.ok) throw new Error((r && r.error) || '导出失败');
      const name = String(r.name || (notesStem(target) + '.md'));
      notesDownloadBlob(new Blob([String(r.content || '')], { type: 'text/markdown;charset=utf-8' }), name);
      toast('Markdown 已导出：' + name, 2600);
    } catch (e) { toast('导出 Markdown 失败：' + (e.message || e), 3200); }
  }

  async function notesImportMarkdownFiles(files) {
    const list = Array.from(files || []);
    if (!list.length) return;
    let imported = 0;
    let lastPath = '';
    for (let i = 0; i < list.length; i++) {
      const f = list[i];
      try {
        const text = await f.text();
        const r = await api('/api/notes/import', { method: 'POST', body: { dir: notesState.dir || '', name: f.name || '导入笔记.md', content: text } });
        imported += 1;
        lastPath = String(r.path || '');
        if (i === list.length - 1) {
          notesState.path = lastPath;
          notesState.dir = String(r.dir || notesState.dir || '');
          notesState.tags = Array.isArray(r.tags) ? r.tags.slice() : [];
          notesState.autoSavedAt = '';
          notesSetEditor(r.content || '', false);
          notesAfterTreeChange(r && r.tree);
          notesUpdateTitle();
        }
      } catch (e) { toast('导入「' + (f.name || '文件') + '」失败：' + (e.message || e), 3400); }
    }
    if (imported) {
      toast('已导入 ' + imported + ' 篇 Markdown 笔记' + (lastPath ? '：' + notesBaseName(lastPath) : ''), 2800);
      try { $('#notesEditor').focus(); } catch (e) { /* ignore */ }
    }
  }

  async function notesBackup() {
    try {
      const res = await fetch('/api/notes/backup', { headers: authHeaders() });
      if (!res.ok) {
        let msg = 'HTTP ' + res.status;
        try { const j = await res.json(); msg = (j && j.error) || msg; } catch (e) { /* ignore */ }
        throw new Error(msg);
      }
      const blob = await res.blob();
      let name = 'notes-backup.zip';
      try {
        const cd = res.headers.get('Content-Disposition') || '';
        const m = /filename\*=UTF-8''([^;]+)/i.exec(cd);
        if (m) name = decodeURIComponent(m[1]);
      } catch (e2) { /* ignore */ }
      notesDownloadBlob(blob, name);
      toast('全部笔记已备份：' + name, 2800);
    } catch (e) { toast('备份笔记失败：' + (e.message || e), 3200); }
  }

  async function notesOpenDir() {
    try {
      const r = await api('/api/notes/open-dir', { method: 'POST', body: {} });
      if (!r || !r.ok) throw new Error((r && r.error) || '未知错误');
      toast('已打开目录', 2200);
    } catch (e) { toast('打开目录失败：' + (e.message || e), 3200); }
  }

  /* ---- 版本历史 ---- */
  function notesRenderHistoryList() {
    const box = $('#notesHistoryList');
    if (!box) return;
    const versions = notesState.historyVersions || [];
    if (!versions.length) {
      box.innerHTML = '<div class="notes-empty-state">暂无历史版本<br>保存修改前后会自动保留旧内容快照</div>';
      return;
    }
    box.innerHTML = versions.map((v) => {
      const on = String(v.id) === String(notesState.historyActiveId);
      return '<div class="notes-history-item' + (on ? ' active' : '') + '" data-history-id="' + esc(String(v.id)) + '">' +
        '<span class="notes-history-time">' + esc(String(v.time || '')) + '</span>' +
        '<span class="notes-history-size">' + esc(notesFormatSize(v.size)) + '</span>' +
        '<div style="margin-top:6px"><button type="button" class="ghost-btn small" data-history-restore="' + esc(String(v.id)) + '">恢复此版本</button></div></div>';
    }).join('');
  }

  async function notesPreviewHistory(id) {
    notesState.historyActiveId = String(id || '');
    notesRenderHistoryList();
    const prev = $('#notesHistoryPreview');
    const title = $('#notesHistoryPreviewTitle');
    if (prev) prev.textContent = '正在读取历史版本…';
    try {
      const r = await api('/api/notes/history/read?path=' + encodeURIComponent(notesState.historyPath) + '&id=' + encodeURIComponent(notesState.historyActiveId));
      const v = (notesState.historyVersions || []).find((x) => String(x.id) === notesState.historyActiveId) || {};
      const text = notesReadableText(r.content || '');
      if (title) title.textContent = '版本预览 · ' + String(v.time || r.time || '') + ' · ' + notesFormatSize(v.size || 0);
      if (prev) prev.textContent = text || '（该版本没有可显示的文本内容）';
    } catch (e) {
      if (title) title.textContent = '版本预览';
      if (prev) prev.textContent = '读取历史版本失败：' + (e.message || e);
    }
  }

  async function notesOpenHistory(path) {
    const target = String(path || notesState.path || '');
    if (!target) { toast('请先新建或打开一篇笔记', 2600); return; }
    if (target === notesState.path && notesState.dirty && !(await notesSave(true))) return;
    try {
      const r = await api('/api/notes/history?path=' + encodeURIComponent(target));
      notesState.historyPath = target;
      notesState.historyVersions = Array.isArray(r.versions) ? r.versions.slice() : [];
      notesState.historyActiveId = notesState.historyVersions.length ? String(notesState.historyVersions[0].id) : '';
      const title = $('#notesHistoryTitle');
      if (title) title.textContent = '版本历史 · ' + notesBaseName(target);
      const hint = $('#notesHistoryHint');
      if (hint) hint.textContent = notesState.historyVersions.length ? ('共 ' + notesState.historyVersions.length + ' 个历史版本（最多保留 30 个）') : '暂无历史版本';
      const prev = $('#notesHistoryPreview');
      if (prev) prev.textContent = notesState.historyVersions.length ? '' : '保存修改后，旧内容会自动保留在这里，可随时恢复。';
      notesRenderHistoryList();
      const modal = $('#notesHistoryModal');
      if (modal) modal.classList.remove('hidden');
      if (notesState.historyActiveId) notesPreviewHistory(notesState.historyActiveId);
    } catch (e) { toast('读取版本历史失败：' + (e.message || e), 3200); }
  }

  function notesCloseHistory() {
    const modal = $('#notesHistoryModal');
    if (modal) modal.classList.add('hidden');
  }

  async function notesRestoreHistory(id) {
    const target = notesState.historyPath || notesState.path;
    if (!target || !id) return;
    if (!window.confirm('确定恢复到该历史版本吗？\n当前内容会先保存为一个新的历史版本，可随时再次恢复。')) return;
    try {
      const r = await api('/api/notes/history/restore', { method: 'POST', body: { path: target, id: String(id) } });
      notesCloseHistory();
      if (target === notesState.path) {
        notesState.tags = Array.isArray(r.tags) ? r.tags.slice() : notesState.tags;
        notesState.autoSavedAt = '';
        notesSetEditor(r.content || '', false);
        notesState.dirty = false;
        notesUpdateTitle();
      }
      notesAfterTreeChange(r && r.tree);
      toast('已恢复历史版本' + (r.restored_time ? '（' + r.restored_time + '）' : ''), 2800);
      if (target === notesState.path) { try { $('#notesEditor').focus(); } catch (e) { /* ignore */ } }
    } catch (e) { toast('恢复历史版本失败：' + (e.message || e), 3200); }
  }

  /* ---- 回收站 ---- */
  function notesRenderTrash(items) {
    notesState.trashItems = Array.isArray(items) ? items.slice() : [];
    const box = $('#notesTrashList');
    const emptyBtn = $('#btnNotesTrashEmpty');
    if (emptyBtn) emptyBtn.disabled = !notesState.trashItems.length;
    if (!box) return;
    if (!notesState.trashItems.length) {
      box.innerHTML = '<div class="notes-empty-state">回收站是空的<br>删除的笔记会先保存在这里，可随时恢复。</div>';
      return;
    }
    box.innerHTML = notesState.trashItems.map((it) => {
      const tags = (it.tags || []).map((t) => '#' + String(t)).join(' ');
      const metaBits = [it.path || '', String(it.deleted || ''), notesFormatSize(it.size), tags].filter(Boolean).join(' · ');
      return '<div class="notes-trash-item" data-trash-id="' + esc(String(it.id)) + '">' +
        '<div class="notes-trash-main"><div class="notes-trash-name">' + ico('file') + ' ' + esc(String(it.name || it.path || '')) + '</div>' +
        '<div class="notes-trash-meta">' + esc(metaBits) + '</div>' +
        '<div class="notes-trash-preview">' + esc(String(it.preview || '（无文本预览）')) + '</div></div>' +
        '<div class="notes-trash-actions"><button type="button" class="ghost-btn small" data-trash-restore="' + esc(String(it.id)) + '">恢复</button>' +
        '<button type="button" class="ghost-btn small notes-trash-empty" data-trash-purge="' + esc(String(it.id)) + '">彻底删除</button></div></div>';
    }).join('');
  }

  async function notesOpenTrash() {
    try {
      const r = await api('/api/notes/trash');
      notesRenderTrash(r.items || []);
      const modal = $('#notesTrashModal');
      if (modal) modal.classList.remove('hidden');
    } catch (e) { toast('打开回收站失败：' + (e.message || e), 3200); }
  }

  function notesCloseTrash() {
    const modal = $('#notesTrashModal');
    if (modal) modal.classList.add('hidden');
  }

  async function notesRestoreTrash(id) {
    if (!id) return;
    try {
      const r = await api('/api/notes/trash/restore', { method: 'POST', body: { id: String(id) } });
      notesAfterTreeChange(r && r.tree);
      if (r && r.path) {
        notesState.recent = [String(r.path)].concat((notesState.recent || []).filter((p) => p !== r.path)).slice(0, 12);
        notesRenderRecent();
      }
      toast('已恢复笔记：' + String((r && r.path) || ''), 2800);
      notesOpenTrash();
    } catch (e) { toast('恢复笔记失败：' + (e.message || e), 3200); }
  }

  async function notesPurgeTrash(id) {
    if (!id) return;
    if (!window.confirm('彻底删除后无法恢复，确定删除这个回收站条目吗？')) return;
    try {
      await api('/api/notes/trash/purge', { method: 'POST', body: { id: String(id) } });
      toast('已彻底删除', 2200);
      notesOpenTrash();
    } catch (e) { toast('彻底删除失败：' + (e.message || e), 3200); }
  }

  async function notesEmptyTrash() {
    if (!notesState.trashItems.length) return;
    if (!window.confirm('确定清空回收站吗？\n回收站中的全部笔记将被彻底删除，无法恢复。')) return;
    try {
      const r = await api('/api/notes/trash/empty', { method: 'POST', body: {} });
      toast('回收站已清空（' + Number((r && r.removed) || 0) + ' 项）', 2400);
      notesOpenTrash();
    } catch (e) { toast('清空回收站失败：' + (e.message || e), 3200); }
  }

  /* ---- 格式工具栏：加粗 / 代码块 / 文字颜色 / 背景色 / 字号 ---- */
  function notesCaptureRange() {
    try {
      const ed = $('#notesEditor');
      const sel = window.getSelection();
      if (!ed || !sel || !sel.rangeCount) return;
      const r = sel.getRangeAt(0);
      if (ed.contains(r.commonAncestorContainer)) notesState.range = r.cloneRange();
    } catch (e) { /* ignore */ }
  }

  function notesRestoreRange() {
    try {
      const ed = $('#notesEditor');
      const r = notesState.range;
      const sel = window.getSelection();
      if (!ed || !r || !sel) return;
      if (!ed.contains(r.commonAncestorContainer)) return;
      sel.removeAllRanges();
      sel.addRange(r);
    } catch (e) { /* ignore */ }
  }

  function notesFocusEditor() {
    const ed = $('#notesEditor');
    if (ed) { try { ed.focus(); notesRestoreRange(); } catch (e) { /* ignore */ } }
    return ed;
  }

  function notesExec(cmd, val) {
    const ed = notesFocusEditor();
    if (!ed || !notesState.path) return false;
    try {
      document.execCommand('styleWithCSS', false, true);
      document.execCommand(cmd, false, val === undefined || val === null ? null : val);
    } catch (e) { /* ignore */ }
    notesMarkDirty();
    notesScheduleLinkify();
    notesUpdateToolbarState();
    return true;
  }

  function notesBold() { return notesExec('bold'); }

  function notesApplyColor(hex) {
    const c = notesHexColor(hex);
    if (!c) return false;
    notesState.lastColor = c;
    return notesExec('foreColor', c);
  }

  function notesApplyBg(hex) {
    const c = notesHexColor(hex);
    if (!c) return false;
    notesState.lastBg = c;
    let supported = false;
    try { supported = !!(document.queryCommandSupported && document.queryCommandSupported('hiliteColor')); } catch (e) { supported = false; }
    return notesExec(supported ? 'hiliteColor' : 'backColor', c);
  }

  function notesCloseSizeMenu() {
    const menu = $('#notesSizeMenu');
    if (menu) menu.classList.add('hidden');
    const btn = $('#btnNotesSize');
    if (btn) btn.setAttribute('aria-expanded', 'false');
  }

  function notesToggleSizeMenu() {
    const menu = $('#notesSizeMenu');
    if (!menu || !notesState.path) return false;
    notesCaptureRange();
    const open = menu.classList.contains('hidden');
    menu.classList.toggle('hidden', !open);
    const btn = $('#btnNotesSize');
    if (btn) btn.setAttribute('aria-expanded', open ? 'true' : 'false');
    return open;
  }

  function notesApplyFontSize(size) {
    const ed = notesFocusEditor();
    if (!ed || !notesState.path) return false;
    const px = notesNormalizeFontSize(size);
    if (!px) return false;
    notesCloseSizeMenu();
    try {
      const sel = window.getSelection();
      let range = null;
      if (sel && sel.rangeCount && ed.contains(sel.getRangeAt(0).commonAncestorContainer)) range = sel.getRangeAt(0);
      if ((!range || range.collapsed) && notesState.range && ed.contains(notesState.range.commonAncestorContainer)) range = notesState.range;
      if (!range || range.collapsed) { toast('请先选中要调整字号的文字', 2400); return false; }
      if (sel) { sel.removeAllRanges(); sel.addRange(range); }
      document.execCommand('styleWithCSS', false, false);
      document.execCommand('fontSize', false, '7');
      const fonts = Array.from(ed.querySelectorAll('font[size="7"]'));
      fonts.forEach((f) => {
        const span = document.createElement('span');
        span.style.fontSize = px + 'px';
        while (f.firstChild) span.appendChild(f.firstChild);
        if (f.parentNode) f.parentNode.replaceChild(span, f);
      });
      notesState.range = null;
      notesMarkDirty();
      notesScheduleLinkify();
      notesUpdateToolbarState();
      return true;
    } catch (e) { return false; }
  }

  function notesInPre(node) {
    const ed = $('#notesEditor');
    let n = node && (node.nodeType === 1 ? node : node.parentNode);
    while (n && n !== ed) {
      if (n.nodeType === 1 && String(n.tagName || '').toLowerCase() === 'pre') return n;
      n = n.parentNode;
    }
    return null;
  }

  function notesMakePreBlock(text) {
    const pre = document.createElement('pre');
    const code = document.createElement('code');
    if (text) code.textContent = text;
    else code.appendChild(document.createElement('br'));
    pre.appendChild(code);
    return pre;
  }

  function notesMakeEmptyParagraph() {
    const p = document.createElement('p');
    p.appendChild(document.createElement('br'));
    return p;
  }

  function notesExitPreBlock(pre) {
    const ed = $('#notesEditor');
    const raw = String(pre.innerText !== undefined ? pre.innerText : (pre.textContent || ''))
      .replace(/\u00a0/g, ' ').replace(/\r\n?/g, '\n').replace(/\n+$/, '');
    const lines = raw.split('\n');
    const frag = document.createDocumentFragment();
    lines.forEach((ln) => {
      const p = document.createElement('p');
      if (ln) p.textContent = ln; else p.appendChild(document.createElement('br'));
      frag.appendChild(p);
    });
    if (!lines.length) frag.appendChild(notesMakeEmptyParagraph());
    if (pre.parentNode) pre.parentNode.replaceChild(frag, pre);
    else ed.appendChild(frag);
  }

  function notesSetCaretInPre(pre) {
    const code = (pre && pre.querySelector && pre.querySelector('code')) || pre;
    if (!code) return;
    const range = document.createRange();
    range.selectNodeContents(code);
    range.collapse(false);
    const sel = window.getSelection();
    if (sel) { sel.removeAllRanges(); sel.addRange(range); }
    notesState.range = range.cloneRange();
  }

  function notesCodeBlock() {
    const ed = notesFocusEditor();
    if (!ed || !notesState.path) return false;
    const sel = window.getSelection();
    let range = null;
    try {
      if (sel && sel.rangeCount && ed.contains(sel.getRangeAt(0).commonAncestorContainer)) range = sel.getRangeAt(0);
      if ((!range || !ed.contains(range.commonAncestorContainer)) && notesState.range
          && ed.contains(notesState.range.commonAncestorContainer)) range = notesState.range;
    } catch (e) { range = null; }
    if (!range || !ed.contains(range.commonAncestorContainer)) {
      range = document.createRange();
      range.selectNodeContents(ed);
      range.collapse(false);
    }
    const pre = notesInPre(range.startContainer);
    if (pre) {
      notesExitPreBlock(pre);
      notesState.range = null;
      notesMarkDirty();
      notesScheduleLinkify();
      notesUpdateToolbarState();
      try { ed.focus(); } catch (e1) { /* ignore */ }
      return true;
    }
    if (!range.collapsed) {
      // 选区文本转为代码块
      try {
        ed.focus();
        if (sel) { sel.removeAllRanges(); sel.addRange(range); }
        document.execCommand('styleWithCSS', false, false);
        document.execCommand('formatBlock', false, 'pre');
      } catch (e2) { /* ignore */ }
      let created = null;
      try {
        const cur = window.getSelection();
        created = notesInPre(cur && cur.anchorNode);
      } catch (e3) { created = null; }
      if (created) notesSetCaretInPre(created);
      notesState.range = null;
      notesMarkDirty();
      notesScheduleLinkify();
      notesUpdateToolbarState();
      return true;
    }
    // 光标处新增可填写的代码块区域（空 <pre> 自带浅色底区域，可直接输入）
    let block = null;
    try {
      let node = range.startContainer;
      if (node && node.nodeType === 3) node = node.parentNode;
      while (node && node !== ed) {
        if (node.nodeType === 1) {
          const t = String(node.tagName || '').toLowerCase();
          if (t === 'p' || t === 'div' || t === 'pre') { block = node; break; }
        }
        node = node.parentNode;
      }
    } catch (e4) { block = null; }
    const newPre = notesMakePreBlock('');
    const trailing = notesMakeEmptyParagraph();
    try {
      if (block && block.parentNode) {
        const tag = String(block.tagName || '').toLowerCase();
        const emptyP = tag === 'p' && !String(block.textContent || '').replace(/\u00a0/g, '').trim();
        if (emptyP) {
          block.parentNode.insertBefore(newPre, block);
          block.parentNode.insertBefore(trailing, newPre.nextSibling);
          block.parentNode.removeChild(block);
        } else {
          block.parentNode.insertBefore(trailing, block.nextSibling);
          block.parentNode.insertBefore(newPre, trailing);
        }
      } else {
        ed.appendChild(newPre);
        ed.appendChild(trailing);
      }
    } catch (e5) {
      ed.appendChild(newPre);
      ed.appendChild(trailing);
    }
    try { ed.focus(); } catch (e6) { /* ignore */ }
    notesSetCaretInPre(newPre);
    notesMarkDirty();
    notesScheduleLinkify();
    notesUpdateToolbarState();
    return true;
  }

  /* ---- 图片：插入 / 粘贴 / 拖拽 / 缩放与对齐 ---- */
  function notesInsertImageDataUrl(dataUrl) {
    const ed = notesFocusEditor();
    if (!ed || !notesState.path) return false;
    const url = String(dataUrl || '');
    if (!/^data:image\/(png|jpe?g|gif|webp|bmp);base64,/i.test(url)) {
      toast('粘贴图片失败：图片格式不支持', 2800);
      return false;
    }
    try {
      const sel = window.getSelection();
      let range = null;
      if (sel && sel.rangeCount && ed.contains(sel.getRangeAt(0).commonAncestorContainer)) range = sel.getRangeAt(0).cloneRange();
      if ((!range || !ed.contains(range.commonAncestorContainer)) && notesState.range
          && ed.contains(notesState.range.commonAncestorContainer)) range = notesState.range.cloneRange();
      if (!range) { range = document.createRange(); range.selectNodeContents(ed); range.collapse(false); }
      range.deleteContents();
      const img = document.createElement('img');
      img.src = url;
      range.insertNode(img);
      const after = document.createRange();
      after.setStartAfter(img);
      after.collapse(true);
      if (sel) { sel.removeAllRanges(); sel.addRange(after); }
      notesState.range = after.cloneRange();
      notesState.selectedImg = null;
      notesHideImageBar();
      notesMarkDirty();
      notesScheduleLinkify();
      return true;
    } catch (e) {
      toast('粘贴图片失败：' + (e.message || e), 2800);
      return false;
    }
  }

  function notesImageFileToPngDataUrl(file, done) {
    const reader = new FileReader();
    let finished = false;
    const finish = (url) => { if (finished) return; finished = true; try { done(url || ''); } catch (e) { /* ignore */ } };
    reader.onload = () => {
      const raw = String(reader.result || '');
      if (!raw) { finish(''); return; }
      try {
        const img = new Image();
        img.onload = () => {
          try {
            const w = img.naturalWidth || img.width;
            const h = img.naturalHeight || img.height;
            if (!w || !h) { finish(raw); return; }
            const maxSide = NOTES_MAX_IMAGE_SIDE;
            const scale = Math.min(1, maxSide / Math.max(w, h));
            const needsResize = scale < 1;
            const type = String(file.type || '').toLowerCase();
            const isPng = /^image\/png$/.test(type) || /^data:image\/png/i.test(raw);
            const isGif = /^image\/gif$/.test(type) || /^data:image\/gif/i.test(raw);
            // 尺寸未超限且原图已是 PNG / GIF 且体积适中时保留原始字节（截图清晰、GIF 不丢动画）
            if (!needsResize && (isPng || isGif) && raw.length <= 3 * 1024 * 1024) { finish(raw); return; }
            const cv = document.createElement('canvas');
            cv.width = Math.max(1, Math.round(w * scale));
            cv.height = Math.max(1, Math.round(h * scale));
            const ctx = cv.getContext('2d');
            if (!ctx) { finish(raw); return; }
            const useJpeg = /jpe?g/.test(type) || (!isPng && !isGif && /webp|bmp/.test(type));
            if (useJpeg) {
              ctx.fillStyle = '#ffffff';
              ctx.fillRect(0, 0, cv.width, cv.height);
            }
            ctx.drawImage(img, 0, 0, cv.width, cv.height);
            const out = useJpeg ? cv.toDataURL('image/jpeg', 0.86) : cv.toDataURL('image/png');
            finish(/^data:image\/(png|jpeg);base64,/i.test(out) ? out : raw);
          } catch (err) { finish(raw); }
        };
        img.onerror = () => finish(raw);
        img.src = raw;
      } catch (err) { finish(raw); }
    };
    reader.onerror = () => finish('');
    reader.readAsDataURL(file);
  }

  function notesIsImageFile(f) {
    if (!f) return false;
    if (/^image\//i.test(f.type || '')) return true;
    return /\.(png|jpe?g|gif|webp|bmp)$/i.test(String(f.name || ''));
  }

  function notesInsertImageFiles(files, done) {
    const list = Array.from(files || []).filter(notesIsImageFile);
    if (!list.length) { if (done) { try { done(0); } catch (e) { /* ignore */ } } return; }
    let idx = 0;
    let count = 0;
    const next = () => {
      if (idx >= list.length) { if (done) { try { done(count); } catch (e) { /* ignore */ } } return; }
      const f = list[idx++];
      notesImageFileToPngDataUrl(f, (url) => {
        if (!url) { toast('插入图片失败：无法读取「' + (f.name || '图片') + '」', 2800); next(); return; }
        if (notesInsertImageDataUrl(url)) count += 1;
        next();
      });
    };
    next();
  }

  function notesHandlePaste(e) {
    const ed = $('#notesEditor');
    if (!ed) return;
    if (!notesState.path) {
      e.preventDefault();
      toast('请先新建或打开一篇笔记', 2400);
      return;
    }
    const cd = e.clipboardData || window.clipboardData;
    if (!cd) return;
    let imageFile = null;
    try {
      const items = cd.items || [];
      for (let i = 0; i < items.length; i++) {
        const it = items[i];
        if (it && it.kind === 'file') {
          const f = it.getAsFile();
          if (notesIsImageFile(f)) { imageFile = f; break; }
        }
      }
      if (!imageFile && cd.files) {
        for (let i = 0; i < cd.files.length; i++) {
          if (notesIsImageFile(cd.files[i])) { imageFile = cd.files[i]; break; }
        }
      }
    } catch (err) { imageFile = null; }
    if (imageFile) {
      e.preventDefault();
      notesCaptureRange();
      notesImageFileToPngDataUrl(imageFile, (url) => {
        if (!url) { toast('粘贴图片失败：无法读取剪贴板图片', 2800); return; }
        notesInsertImageDataUrl(url);
      });
      return;
    }
    let htmlData = '';
    try { htmlData = cd.getData ? cd.getData('text/html') : ''; } catch (err) { htmlData = ''; }
    if (htmlData) {
      const m = /<img[^>]+src=["'](data:image\/[a-z0-9.+-]+;base64,[^"']+)["']/i.exec(htmlData);
      if (m) {
        e.preventDefault();
        notesCaptureRange();
        const ok = notesInsertImageDataUrl(m[1].replace(/&amp;/g, '&'));
        if (!ok) toast('粘贴图片失败：图片格式不支持或已损坏', 2800);
        return;
      }
    }
    const text = cd.getData ? cd.getData('text/plain') : '';
    e.preventDefault();
    if (text) {
      let inserted = false;
      try {
        notesFocusEditor();
        inserted = document.execCommand('insertText', false, text);
      } catch (err) { inserted = false; }
      if (!inserted) {
        try {
          notesRestoreRange();
          const sel = window.getSelection();
          const range = sel && sel.rangeCount ? sel.getRangeAt(0) : null;
          if (range) {
            range.deleteContents();
            const lines = String(text).replace(/\r\n?/g, '\n').split('\n');
            const frag = document.createDocumentFragment();
            lines.forEach((ln, idx) => {
              if (idx > 0) frag.appendChild(document.createElement('br'));
              if (ln) frag.appendChild(document.createTextNode(ln));
            });
            const last = frag.lastChild;
            range.insertNode(frag);
            if (last) { range.setStartAfter(last); range.collapse(true); sel.removeAllRanges(); sel.addRange(range); }
          }
        } catch (err2) { /* ignore */ }
      }
    }
    notesMarkDirty();
  }

  async function notesInsertPlainText(text) {
    if (!notesState.path) { toast('请先新建或打开一篇笔记', 2400); return; }
    const s = String(text === undefined || text === null ? '' : text);
    if (!s) return;
    notesFocusEditor();
    try {
      if (!document.execCommand('insertText', false, s)) {
        const sel = window.getSelection();
        if (sel && sel.rangeCount) {
          const range = sel.getRangeAt(0);
          range.deleteContents();
          range.insertNode(document.createTextNode(s));
          range.collapse(false);
        }
      }
    } catch (e) { /* ignore */ }
    notesMarkDirty();
    notesScheduleLinkify();
  }

  async function notesPastePlainText() {
    if (!notesState.path) { toast('请先新建或打开一篇笔记', 2400); return false; }
    notesCaptureRange();
    try {
      if (!navigator.clipboard || !navigator.clipboard.readText) throw new Error('浏览器不支持读取剪贴板');
      const text = await navigator.clipboard.readText();
      if (!text) { toast('剪贴板中没有可粘贴的文字', 2400); return false; }
      await notesInsertPlainText(text);
      return true;
    } catch (e) {
      toast('无法以纯文本粘贴：请按 Ctrl+Shift+V 或检查剪贴板权限', 3000);
      return false;
    }
  }

  async function notesPasteImageFromClipboard() {
    if (!notesState.path) { toast('请先新建或打开一篇笔记', 2400); return false; }
    notesCaptureRange();
    try {
      if (!navigator.clipboard || !navigator.clipboard.read) throw new Error('浏览器不支持读取剪贴板图片');
      const items = await navigator.clipboard.read();
      for (let i = 0; i < items.length; i++) {
        const types = items[i].types || [];
        for (let j = 0; j < types.length; j++) {
          if (/^image\//i.test(types[j])) {
            const blob = await items[i].getType(types[j]);
            const file = new File([blob], 'clipboard.' + (types[j].split('/')[1] || 'png'), { type: types[j] });
            notesImageFileToPngDataUrl(file, (url) => {
              if (!url) { toast('粘贴图片失败：无法读取剪贴板图片', 2800); return; }
              notesInsertImageDataUrl(url);
            });
            return true;
          }
        }
      }
      toast('剪贴板中没有图片，可直接按 Ctrl+V 粘贴文字或截图', 2800);
      return false;
    } catch (e) {
      toast('无法直接读取剪贴板图片：请按 Ctrl+V 粘贴，或点击「插图」选择本地图片', 3200);
      return false;
    }
  }

  async function notesPasteFromMenu() {
    if (!notesState.path) { toast('请先新建或打开一篇笔记', 2400); return; }
    notesCaptureRange();
    try {
      if (navigator.clipboard && navigator.clipboard.read) {
        const items = await navigator.clipboard.read();
        for (let i = 0; i < items.length; i++) {
          const types = items[i].types || [];
          for (let j = 0; j < Math.min(2, types.length); j++) {
            const type = types[j];
            const blob = await items[i].getType(type);
            if (/^image\//i.test(type)) {
              const file = new File([blob], 'clipboard.png', { type: type });
              notesImageFileToPngDataUrl(file, (url) => { if (url) notesInsertImageDataUrl(url); });
              return;
            }
            if (/^text\/plain$/i.test(type) || /^text\/html$/i.test(type)) {
              if (/^text\/plain$/i.test(type)) {
                const text = await blob.text();
                await notesInsertPlainText(text);
                return;
              }
            }
          }
        }
      }
      if (navigator.clipboard && navigator.clipboard.readText) {
        const text = await navigator.clipboard.readText();
        if (text) { await notesInsertPlainText(text); return; }
      }
      toast('剪贴板为空或无法访问，请直接按 Ctrl+V 粘贴', 2800);
    } catch (e) {
      toast('无法读取剪贴板，请直接按 Ctrl+V 粘贴', 2800);
    }
  }

  function notesShowImageBar(img) {
    if (!img) { notesHideImageBar(); return; }
    const ed = $('#notesEditor');
    if (ed) ed.querySelectorAll('img.notes-img-selected').forEach((im) => { if (im !== img) im.classList.remove('notes-img-selected'); });
    img.classList.add('notes-img-selected');
    notesState.selectedImg = img;
    const bar = $('#notesImgBar');
    if (bar) bar.classList.remove('hidden');
    notesSyncImageBar();
  }

  function notesSyncImageBar() {
    const bar = $('#notesImgBar');
    const img = notesState.selectedImg;
    if (!bar || !img) return;
    const w = String(img.getAttribute('data-width') || '');
    const a = String(img.getAttribute('data-align') || '');
    bar.querySelectorAll('[data-img-width]').forEach((b) => b.classList.toggle('active', b.getAttribute('data-img-width') === w));
    bar.querySelectorAll('[data-img-align]').forEach((b) => b.classList.toggle('active', b.getAttribute('data-img-align') === a));
  }

  function notesApplyImageAttr(kind, value) {
    const img = notesState.selectedImg;
    if (!img) return;
    const ed = $('#notesEditor');
    if (!ed || !ed.contains(img)) { notesHideImageBar(); return; }
    if (kind === 'width') {
      if (value === '100' || !value) img.removeAttribute('data-width');
      else img.setAttribute('data-width', value);
    } else if (kind === 'align') {
      if (value === 'left' || !value) img.removeAttribute('data-align');
      else img.setAttribute('data-align', value);
    }
    notesSyncImageBar();
    notesMarkDirty();
  }

  function notesDeleteSelectedImage() {
    const img = notesState.selectedImg;
    if (!img) return;
    const ed = $('#notesEditor');
    if (img.parentNode) img.parentNode.removeChild(img);
    notesHideImageBar();
    notesMarkDirty();
    notesScheduleLinkify();
    if (ed) { try { ed.focus(); } catch (e) { /* ignore */ } }
  }

  function notesCodeTab(shift) {
    const ed = $('#notesEditor');
    const sel = window.getSelection();
    if (!ed || !sel || !sel.rangeCount) return false;
    const range = sel.getRangeAt(0);
    if (!ed.contains(range.commonAncestorContainer)) return false;
    const pre = notesInPre(range.startContainer);
    if (!pre) return false;
    try {
      if (range.collapsed) {
        if (shift) {
          // 删除光标前最多两个缩进空格
          const before = range.cloneRange();
          let removed = 0;
          for (let i = 0; i < 2; i++) {
            const test = range.cloneRange();
            if (test.startOffset <= 0) break;
            test.setStart(test.startContainer, test.startOffset - 1);
            if (test.toString() !== ' ') break;
            range.setStart(test.startContainer, test.startOffset);
            removed += 1;
          }
          if (removed) { range.deleteContents(); range.collapse(true); sel.removeAllRanges(); sel.addRange(range); notesMarkDirty(); }
          return true;
        }
        document.execCommand('insertText', false, '  ');
        notesMarkDirty();
        return true;
      }
      const raw = range.toString();
      const lines = raw.split('\n');
      const changed = lines.map((ln) => shift ? ln.replace(/^ {1,2}/, '') : '  ' + ln).join('\n');
      range.deleteContents();
      range.insertNode(document.createTextNode(changed));
      range.collapse(false);
      sel.removeAllRanges();
      sel.addRange(range);
      notesMarkDirty();
      return true;
    } catch (e) { return false; }
  }

  /* ---- 网址识别 / 链接跳转 / 侧栏收起 / 管理菜单（v3.0.44 移除大纲栏） ---- */
  const NOTES_URL_RE = /(https?:\/\/[^\s<>"']+|www\.[^\s<>"']+)/gi;

  function notesOpenUrl(url) {
    const raw = String(url || '').trim();
    if (!raw) return;
    api('/api/open-url', { method: 'POST', body: { url: raw } }).then((r) => {
      if (r && r.ok) toast('已打开网址：' + (r.url || raw), 2200);
    }).catch((e) => toast('打开网址失败：' + (e.message || e), 3200));
  }

  function notesTrimUrlTail(raw) {
    let url = String(raw || '');
    let tail = '';
    while (url && /[.,;:!?，。；：！？）)\]]/.test(url.slice(-1))) {
      tail = url.slice(-1) + tail;
      url = url.slice(0, -1);
    }
    return { url: url, tail: tail };
  }

  function notesLinkifyEditor(silent) {
    const ed = $('#notesEditor');
    if (!ed || !notesState.path || notesState.composing) return false;
    const walker = document.createTreeWalker(ed, NodeFilter.SHOW_TEXT, null, false);
    const targets = [];
    let node;
    while ((node = walker.nextNode())) {
      const parent = node.parentElement;
      if (!parent) continue;
      if (parent.closest('a')) continue;
      if (parent.closest('pre')) continue;
      const val = String(node.nodeValue || '');
      if (!/(https?:\/\/|www\.)/i.test(val)) continue;
      NOTES_URL_RE.lastIndex = 0;
      if (!NOTES_URL_RE.test(val)) continue;
      targets.push(node);
    }
    if (!targets.length) return false;
    let changed = false;
    targets.forEach((tn) => {
      const text = String(tn.nodeValue || '');
      const frag = document.createDocumentFragment();
      let last = 0;
      let m;
      NOTES_URL_RE.lastIndex = 0;
      while ((m = NOTES_URL_RE.exec(text))) {
        const tr = notesTrimUrlTail(m[0]);
        if (!tr.url) continue;
        if (m.index > last) frag.appendChild(document.createTextNode(text.slice(last, m.index)));
        const a = document.createElement('a');
        const href = /^https?:\/\//i.test(tr.url) ? tr.url : ('http://' + tr.url);
        a.setAttribute('href', href);
        a.setAttribute('data-url', href);
        a.className = 'notes-link';
        a.setAttribute('title', '打开网址：' + href);
        a.textContent = tr.url;
        frag.appendChild(a);
        if (tr.tail) frag.appendChild(document.createTextNode(tr.tail));
        last = m.index + m[0].length;
        changed = true;
      }
      if (!changed) return;
      if (last < text.length) frag.appendChild(document.createTextNode(text.slice(last)));
      if (tn.parentNode) tn.parentNode.replaceChild(frag, tn);
    });
    if (changed && !silent) notesMarkDirty();
    return changed;
  }

  function notesScheduleLinkify() {
    if (notesState.linkifyTimer) clearTimeout(notesState.linkifyTimer);
    notesState.linkifyTimer = setTimeout(() => { notesState.linkifyTimer = 0; notesLinkifyEditor(false); }, 400);
  }

  function notesSetSideCollapsed(collapsed) {
    notesState.sideCollapsed = !!collapsed;
    const ws = $('#notesWorkspace');
    if (ws) ws.classList.toggle('notes-side-collapsed', notesState.sideCollapsed);
    const btn = $('#btnNotesToggleSide');
    if (btn) {
      btn.title = notesState.sideCollapsed ? '展开左侧目录栏' : '收起左侧目录栏，让编辑区域更大';
      btn.setAttribute('aria-label', notesState.sideCollapsed ? '展开左侧目录栏' : '收起左侧目录栏');
      btn.setAttribute('aria-expanded', notesState.sideCollapsed ? 'false' : 'true');
      btn.classList.toggle('active', notesState.sideCollapsed);
    }
    try { localStorage.setItem('itexe_notes_side_collapsed', notesState.sideCollapsed ? '1' : '0'); } catch (e) { /* ignore */ }
  }

  function notesToggleSide() {
    notesSetSideCollapsed(!notesState.sideCollapsed);
  }

  function notesManageMenuClose() {
    const menu = $('#notesManageMenu');
    if (menu) menu.classList.add('hidden');
    const btn = $('#btnNotesManage');
    if (btn) btn.setAttribute('aria-expanded', 'false');
  }

  function notesManageMenuToggle() {
    const menu = $('#notesManageMenu');
    if (!menu) return;
    const show = menu.classList.contains('hidden');
    menu.classList.toggle('hidden', !show);
    const btn = $('#btnNotesManage');
    if (btn) btn.setAttribute('aria-expanded', show ? 'true' : 'false');
  }

  function notesUpdateToolbarState() {
    const ed = $('#notesEditor');
    const boldBtn = $('#btnNotesBold');
    const codeBtn = $('#btnNotesCode');
    if (!ed || !boldBtn || !codeBtn) return;
    let bold = false;
    let code = false;
    try {
      const sel = window.getSelection();
      if (sel && sel.rangeCount && ed.contains(sel.getRangeAt(0).commonAncestorContainer)) {
        code = !!notesInPre(sel.getRangeAt(0).startContainer);
        if (!sel.getRangeAt(0).collapsed) {
          try { bold = document.queryCommandState('bold'); } catch (e) { bold = false; }
          if (!bold) {
            let n = sel.getRangeAt(0).startContainer;
            if (n && n.nodeType === 3) n = n.parentNode;
            bold = !!(n && n.closest && n.closest('b,strong'));
          }
        }
      }
    } catch (e2) { /* ignore */ }
    boldBtn.classList.toggle('active', !!bold);
    boldBtn.setAttribute('aria-pressed', bold ? 'true' : 'false');
    codeBtn.classList.toggle('active', !!code);
    codeBtn.setAttribute('aria-pressed', code ? 'true' : 'false');
  }

  function notesOnSelectionChange() {
    notesCaptureRange();
    notesUpdateToolbarState();
  }

  // v3.0.45：全选笔记正文（右键菜单「全选」与 Ctrl+A 共用，避免浏览器把整页 UI 一起选中）
  function notesEditorSelectAll() {
    const ed = notesFocusEditor();
    if (!ed) return false;
    try {
      const r = document.createRange();
      r.selectNodeContents(ed);
      const sel = window.getSelection();
      if (sel) { sel.removeAllRanges(); sel.addRange(r); }
      return true;
    } catch (e) { return false; }
  }

  function notesEditorContextMenuAt(x, y) {
    const items = [
      { label: '剪切', icon: 'i-cut', action: () => { notesFocusEditor(); try { document.execCommand('cut'); notesMarkDirty(); } catch (e) { /* ignore */ } } },
      { label: '复制', icon: 'i-copy', action: () => { notesFocusEditor(); try { document.execCommand('copy'); } catch (e) { /* ignore */ } } },
      { label: '粘贴', icon: 'i-paste', action: () => { notesPasteFromMenu(); } },
      { label: '粘贴为纯文本', icon: 'i-paste', action: () => { notesPastePlainText(); } },
      { label: '粘贴图片', icon: 'i-image', action: () => { notesPasteImageFromClipboard(); } },
      { label: '插入图片…', icon: 'i-image', action: () => { const inp = $('#notesImageFileInput'); if (inp) inp.click(); } },
      'sep',
      { label: '全选', icon: 'i-select', action: () => { notesEditorSelectAll(); } },
    ];
    sshShowMenu('#notesMenu', x, y, items);
  }

  function notesTreeMenuAt(x, y, target) {
    const items = [];
    if (!target) {
      items.push({ label: '新建笔记', icon: 'i-plus', action: () => notesNewFile('') });
      items.push({ label: '新建目录', icon: 'i-folder-plus', action: () => notesNewFolder('') });
    } else if (target.classList.contains('notes-tree-group')) {
      const d = target.getAttribute('data-dir') || '';
      items.push({ label: '在此新建笔记', icon: 'i-plus', action: () => notesNewFile(d) });
      items.push({ label: '新建目录', icon: 'i-folder-plus', action: () => notesNewFolder(d) });
      items.push({ label: '重命名目录', icon: 'i-pencil', action: () => notesRenameFolder(d) });
      items.push('sep');
      items.push({ label: '删除目录', icon: 'i-trash', danger: true, action: () => notesDeleteFolder(d) });
    } else if (target.classList.contains('notes-tree-note')) {
      const path = target.getAttribute('data-path') || '';
      items.push({ label: '打开', icon: 'i-link', action: () => notesOpenFile(path) });
      items.push({ label: '重命名', icon: 'i-pencil', action: () => notesRename(path) });
      items.push({ label: '导出', icon: 'i-download', action: () => notesExport(path) });
      items.push('sep');
      items.push({ label: '删除笔记', icon: 'i-trash', danger: true, action: () => notesDeleteFile(path) });
    }
    sshShowMenu('#notesMenu', x, y, items);
  }

  async function openNotesView() {
    switchTab('notes');
    try {
      const r = await notesRefresh();
      if (notesState.path && !(r.notes || []).some((n) => n.path === notesState.path)) notesClearCurrent();
      if (notesState.searchQuery || notesState.tagFilter) notesRunSearch(true);
      notesRenderTree();
      notesUpdateTitle();
    } catch (e) { toast('读取笔记列表失败：' + (e.message || e), 3200); }
  }

  /* ---------- SSH 设置弹窗 ---------- */
  function sshSettingsRefresh() {
    if (ssh.settings) return Promise.resolve(ssh.settings);
    return api('/api/ssh/settings').then((r) => {
      ssh.settings = (r && r.settings) || {};
      sshApplySettings();
      return ssh.settings;
    }).catch(() => (ssh.settings || {}));
  }

  function sshSettingsFill() {
    const s = ssh.settings || {};
    const put = (id, val) => {
      const el = $(id);
      if (!el) return;
      if (el.type === 'checkbox') el.checked = !!val;
      else el.value = (val === undefined || val === null) ? '' : String(val);
    };
    put('#sshSetFontSize', s.font_size || 13);
    put('#sshSetDefaultSaveLog', !!s.default_save_log);
    put('#sshSetDefaultLogDir', s.default_log_dir || '');
    put('#sshSetTrustNew', s.trust_new !== false);
    put('#sshSetAiExec', s.ai_exec_enabled !== false);
    put('#sshSetAiRounds', s.ai_max_rounds || 12);
    const tip = $('#sshSettingsTip');
    if (tip) tip.textContent = '默认日志目录：' + (ssh.logDir || 'data\\ssh_logs') + '（留空则使用该目录）';
  }

  function openSshSettings() {
    const modal = $('#sshSettingsModal');
    if (!modal) return;
    sshSettingsRefresh().then(() => {
      sshSettingsFill();
      modal.classList.remove('hidden');
    });
  }

  function closeSshSettings() {
    const modal = $('#sshSettingsModal');
    if (modal) modal.classList.add('hidden');
  }

  async function openSshLogDir() {
    const raw = String(($('#sshSetDefaultLogDir') || {}).value || '').trim();
    try {
      const r = await api('/api/ssh/open-log-dir', { method: 'POST', body: { log_dir: raw } });
      if (r && r.ok) {
        const tip = $('#sshSettingsTip');
        if (tip) tip.textContent = '已打开日志目录：' + String(r.path || raw || 'data\\ssh_logs');
        toast('已打开日志目录：' + String(r.path || raw || 'data\\ssh_logs'), 2800);
      } else {
        toast('打开日志目录失败：' + ((r && r.error) || '未知错误'), 3000);
      }
    } catch (e) { toast('打开日志目录失败：' + (e.message || e), 3200); }
  }

  async function saveSshSettings() {
    const num = (id, def) => {
      const v = parseInt(String(($(id) || {}).value || '').trim(), 10);
      return Number.isFinite(v) ? v : def;
    };
    const payload = {
      font_size: num('#sshSetFontSize', 13),
      default_save_log: !!($('#sshSetDefaultSaveLog') && $('#sshSetDefaultSaveLog').checked),
      default_log_dir: String(($('#sshSetDefaultLogDir') || {}).value || '').trim(),
      trust_new: !!($('#sshSetTrustNew') && $('#sshSetTrustNew').checked),
      ai_exec_enabled: !!($('#sshSetAiExec') && $('#sshSetAiExec').checked),
      ai_max_rounds: num('#sshSetAiRounds', 12),
    };
    try {
      const r = await api('/api/ssh/settings', { method: 'POST', body: payload });
      ssh.settings = (r && r.settings) || payload;
      sshApplySettings();
      if (ssh.info) ssh.info.settings = ssh.settings;
      closeSshSettings();
      sshScheduleResize();
      toast('SSH 终端设置已保存', 2600);
    } catch (e) { toast('保存 SSH 设置失败：' + (e.message || e), 3200); }
  }

  /* ---------- SSH 主机管理（预设主机：点击连接） ---------- */
  function sshHostsRefresh() {
    return api('/api/ssh/status').then((info) => {
      sshFillInfo(info);
      return ssh.saved || [];
    }).catch(() => ssh.saved || []);
  }

  function sshHostsRender() {
    const list = $('#sshHostsList');
    if (!list) return;
    const rows = ssh.saved || [];
    if (!rows.length) {
      list.innerHTML = '<div class="ssh-hosts-empty">还没有预设主机。请在右侧填写主机信息后点击「保存主机」，保存后即可在此直接点击「连接」。</div>';
      return;
    }
    list.innerHTML = rows.map((c) => {
      const target = (c.user ? c.user + '@' : '') + (c.host || '') + ((c.port && Number(c.port) !== 22) ? ':' + c.port : '');
      const meta = [c.group ? '分组：' + c.group : '', c.note || ''].filter(Boolean).join(' · ');
      const sel = c.id && c.id === ssh.hostEditingId ? ' selected' : '';
      return '<div class="ssh-host-item' + sel + '" data-id="' + esc(c.id || '') + '">' +
        '<div class="ssh-host-main"><strong>' + esc(c.name || target) + '</strong><span>' + esc(target) + '</span>' +
        (meta ? '<em>' + esc(meta) + '</em>' : '') + '</div>' +
        '<div class="ssh-host-item-actions"><button type="button" class="dark-btn" data-host-act="connect">连接</button>' +
        '<button type="button" data-host-act="edit">编辑</button></div></div>';
    }).join('');
  }

  function sshHostFormFill(item) {
    const c = item || {};
    const put = (id, val) => {
      const el = $(id);
      if (!el) return;
      if (el.type === 'checkbox') el.checked = !!val;
      else el.value = (val === undefined || val === null) ? '' : String(val);
    };
    ssh.hostEditingId = c.id || '';
    put('#sshHostName', c.name || '');
    put('#sshHostGroup', c.group || '');
    put('#sshHostPort', c.port || 22);
    put('#sshHostAddr', c.host || '');
    put('#sshHostUser', c.user || '');
    put('#sshHostAuth', c.auth || 'password');
    put('#sshHostKey', c.key_path || '');
    put('#sshHostPassword', c.password || '');
    put('#sshHostNote', c.note || '');
    put('#sshHostLogDir', c.log_dir || '');
    put('#sshHostTrust', c.trust_new !== false);
    put('#sshHostSaveLog', !!c.save_log);
    sshHostAuthChanged();
    sshHostsRender();
  }

  function sshHostAuthChanged() {
    const auth = String(($('#sshHostAuth') || {}).value || 'password');
    const field = $('#sshHostPasswordField');
    if (field) field.classList.toggle('hidden', auth !== 'password');
  }

  function sshHostsOpenInto(item, presetGroup) {
    const modal = $('#sshHostsModal');
    if (!modal) return;
    sshHostsRefresh().then(() => {
      modal.classList.remove('hidden');
      if (item && item.id) {
        const found = (ssh.saved || []).find((c) => c.id === item.id) || item;
        sshHostFormFill(found);
      } else if (item === null || presetGroup !== undefined) {
        sshHostFormFill(null);
        if (presetGroup) $('#sshHostGroup').value = presetGroup;
        try { $('#sshHostName').focus(); } catch (e) { /* ignore */ }
      } else {
        const first = (ssh.saved || [])[0];
        sshHostFormFill(first || null);
      }
    });
  }

  function sshHostsOpen() { sshHostsOpenInto(undefined, undefined); }

  function sshHostsOpenNew(presetGroup) { sshHostsOpenInto(null, presetGroup || ''); }

  function sshHostsOpenEdit(id) { sshHostsOpenInto({ id: id }, undefined); }

  function sshHostsClose() {
    const modal = $('#sshHostsModal');
    if (modal) modal.classList.add('hidden');
  }

  function sshHostFormCollect() {
    const auth = String(($('#sshHostAuth') || {}).value || 'password');
    return {
      id: ssh.hostEditingId || '',
      name: String(($('#sshHostName') || {}).value || '').trim(),
      group: String(($('#sshHostGroup') || {}).value || '').trim(),
      note: String(($('#sshHostNote') || {}).value || '').trim(),
      host: String(($('#sshHostAddr') || {}).value || '').trim(),
      port: String(($('#sshHostPort') || {}).value || '22').trim() || '22',
      user: String(($('#sshHostUser') || {}).value || '').trim(),
      auth: auth,
      key_path: auth === 'key' ? String(($('#sshHostKey') || {}).value || '').trim() : '',
      password: auth === 'password' ? String(($('#sshHostPassword') || {}).value || '') : '',
      trust_new: !!($('#sshHostTrust') && $('#sshHostTrust').checked),
      save_log: !!($('#sshHostSaveLog') && $('#sshHostSaveLog').checked),
      log_dir: String(($('#sshHostLogDir') || {}).value || '').trim(),
    };
  }

  function sshHostsAfterChange(r) {
    const saved = (r && r.saved) || ssh.saved || [];
    ssh.saved = saved;
    if (r && Array.isArray(r.groups)) {
      ssh.hostGroups = r.groups.map((g) => String(g || '').trim()).filter(Boolean);
    }
    if (ssh.info) { ssh.info.saved = saved; ssh.info.host_groups = ssh.hostGroups; }
    sshRenderHostTree();
    sshHostsRender();
  }

  async function sshHostSave(connectAfter) {
    const payload = sshHostFormCollect();
    if (!payload.host) { toast('请填写主机地址（IP 或域名）', 2800); return; }
    if (!payload.name) payload.name = (payload.user ? payload.user + '@' : '') + payload.host;
    try {
      const r = await api('/api/ssh/connections/save', { method: 'POST', body: payload });
      sshHostsAfterChange(r);
      const savedEntry = (r && r.connection) || null;
      if (savedEntry && savedEntry.id) ssh.hostEditingId = savedEntry.id;
      if (connectAfter) {
        const item = savedEntry || (ssh.saved || []).find((c) => c.id === payload.id);
        if (item) {
          sshHostsClose();
          await sshConnectHost(item, 'saved');
          return;
        }
      }
      toast(payload.password ? '主机已保存（密码已加密保存）' : '主机已保存', 2600);
      sshHostsRender();
    } catch (e) { toast('保存主机失败：' + (e.message || e), 3400); }
  }

  async function sshHostDeleteSelected() {
    const cid = ssh.hostEditingId || '';
    if (!cid) { toast('请先在左侧选择要删除的主机', 2600); return; }
    try {
      const r = await api('/api/ssh/connections/delete', { method: 'POST', body: { id: cid } });
      sshDropHostById(cid);
      sshHostsAfterChange(r);
      sshHostFormFill((ssh.saved || [])[0] || null);
      sshSyncButtons();
      toast('已删除主机', 2400);
    } catch (e) { toast('删除失败：' + (e.message || e), 3200); }
  }

  function sshHostConnectItem(item) {
    if (!item) return;
    sshHostsClose();
    return sshConnectHost(item, 'saved');
  }

  // v3.0.33：SSH 终端改为内嵌主界面页签（位于「命令行」之后）；进入页签时刷新状态并聚焦
  // v3.0.34：左侧主机栏支持收起 / 展开，收起后终端与 AI 结果区占满主区，便于查看长输出。
  function sshSetSideCollapsed(collapsed) {
    ssh.sideCollapsed = !!collapsed;
    const ws = $('#sshWorkspace');
    if (ws) ws.classList.toggle('ssh-side-collapsed', ssh.sideCollapsed);
    const btn = $('#btnSshToggleSide');
    if (btn) {
      // v3.0.35：紧凑「☰」侧栏图标按钮（与主界面侧栏收起按钮一致），选中态表示主机栏已收起
      btn.title = ssh.sideCollapsed ? '展开左侧主机栏（点击直接连接主机）' : '收起左侧主机栏，让终端区域更大';
      btn.setAttribute('aria-label', ssh.sideCollapsed ? '展开左侧主机栏' : '收起左侧主机栏');
      btn.setAttribute('aria-expanded', ssh.sideCollapsed ? 'false' : 'true');
      btn.classList.toggle('active', ssh.sideCollapsed);
    }
    try { sshScheduleResize(); } catch (e) { /* ignore */ }
  }

  function sshToggleSide() {
    sshSetSideCollapsed(!ssh.sideCollapsed);
  }

  function enterSshTerminal() {
    const dev = activeDevice();
    const hostEl = $('#sshHost');
    if (dev && dev.host && hostEl && !String(hostEl.value || '').trim()) {
      hostEl.value = dev.host;
      const userEl = $('#sshUser');
      if (userEl && !String(userEl.value || '').trim() && dev.user) userEl.value = dev.user;
    }
    sshRefreshInfo().then(() => {
      if (!ssh.id || !ssh.alive) {
        sshApplyDefaultsToForm();
        sshScheduleResize();
      }
    });
    sshScheduleRender();
    setTimeout(() => {
      try {
        if (ssh.id && ssh.alive) sshFocusInput();
        else $('#sshHostTree').focus();
      } catch (e) { /* ignore */ }
    }, 30);
  }

  function openSshTerminal() {
    switchTab('ssh');
  }

  // 关闭全部主机的 SSH 会话并切回「对话排查」页签（保留为退出/清理入口；切换页签本身不会断开会话）
  function sshCloseAllHostSessions() {
    Object.keys(ssh.hosts).forEach((key) => {
      const hs = ssh.hosts[key];
      if (!hs) return;
      if (hs.ai && hs.ai.running) {
        api('/api/ssh/ai/stop', { method: 'POST', body: { request_id: hs.ai.requestId, id: hs.id } }).catch(() => {});
        hs.ai.requestId = '';
        hs.ai.running = false;
        hs.ai.statusText = '已停止';
        hs.ai.statusTone = 'err';
      }
      if (hs.id) api('/api/ssh/close', { method: 'POST', body: { id: hs.id } }).catch(() => {});
      if (hs.savedLog || hs.logPath) hs.savedLog = hs.savedLog || hs.logPath;
      hs.id = ''; hs.alive = false; hs.connecting = false; hs.logPath = ''; hs.screen = null; hs.history = [];
    });
    ssh.token += 1;
    ssh.id = ''; ssh.alive = false; ssh.cursor = 0; ssh.logPath = ''; ssh.screen = null; ssh.history = []; ssh.inputQueue = [];
    if (ssh.resizeTimer) { clearTimeout(ssh.resizeTimer); ssh.resizeTimer = null; }
    sshResetView();
    sshSetStatus(SSH_IDLE_STATUS, '');
    sshSyncActiveAiUi();
    sshRenderHostTreeIfVisible();
    sshSyncButtons();
  }

  function closeSshTerminal() {
    closeSshSettings();
    sshHostsClose();
    sshHideMenus();
    sshClosePassword(false);
    sshCloseText(false);
    sshCloseConfirm(false);
    sshCloseAllHostSessions();
    switchTab('chat');
  }

  function reportRangeSince() {
    const el = $('#reportRange');
    const raw = el ? String(el.value || '') : '';
    if (!raw) return '';
    const days = parseFloat(raw);
    if (!Number.isFinite(days) || days <= 0) return '';
    const d = new Date(Date.now() - days * 86400 * 1000);
    const p = (n) => String(n).padStart(2, '0');
    return d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate()) + ' ' +
      p(d.getHours()) + ':' + p(d.getMinutes()) + ':' + p(d.getSeconds());
  }

  async function refreshReportSummary() {
    const box = $('#reportSummary');
    if (!box) return;
    box.textContent = '正在统计累计记录…';
    try {
      const since = reportRangeSince();
      const reportDev = activeDevice();
      const qs = 'since=' + encodeURIComponent(since) +
        '&device_id=' + encodeURIComponent(activeDeviceIdForApi());
      const [r, sessionSum] = await Promise.all([
        api('/api/report/summary?' + qs),
        api('/api/report/summary?' + qs + '&scope=session'),
      ]);
      const devs = (r && r.devices) || [];
      const lines = [
        (reportDev ? ('当前主机「' + reportDev.name + '」当前会话（本次诊断）：') : '当前会话（本次诊断）：') +
          ((sessionSum && sessionSum.entries_total) || 0) + ' 条排查/体检记录、' +
          ((sessionSum && sessionSum.fixes_total) || 0) + ' 个修改方案',
        '所选范围：' + (r.entries_total || 0) + ' 条排查/体检记录、' + (r.fixes_total || 0) + ' 个修改方案、' + devs.length + ' 台设备',
      ];
      devs.slice(0, 8).forEach((d) => {
        const bits = [];
        if ((d.user || 0) || (d.assistant || 0)) bits.push('问答 ' + (d.user || 0) + '/' + (d.assistant || 0));
        if (d.check) bits.push('体检 ' + d.check);
        if (d.fix) bits.push('方案 ' + d.fix);
        lines.push('· ' + (d.label || '未命名') + (d.remote ? '（远程）' : '（本机）') + '：' +
          (bits.join('、') || '暂无明细') + ' · 最近 ' + (d.last || '-'));
      });
      if (devs.length > 8) lines.push('… 另有 ' + (devs.length - 8) + ' 台设备');
      box.textContent = lines.join('\n');
    } catch (e) {
      box.textContent = '读取报告统计失败：' + (e.message || e);
    }
  }

  function openReportModal() {
    $('#reportModal').classList.remove('hidden');
    refreshReportSummary();
  }

  function reportFilenamePart(value, fallback) {
    const s = String(value == null ? '' : value).trim().replace(/[\\/:*?"<>|\r\n\t]+/g, '_')
      .replace(/\s+/g, '_').replace(/_+/g, '_').replace(/^[._ ]+|[._ ]+$/g, '').slice(0, 60);
    return s || fallback;
  }

  function reportExportFilename(scope, dev) {
    const now = new Date();
    const p = (n) => String(n).padStart(2, '0');
    if (scope === 'session') {
      const st = state.status || {};
      const host = dev ? (dev.hostname || dev.name || dev.host || '远程主机') : (st.hostname || '本机');
      const ip = dev ? (dev.host || '') : (st.local_ip || '127.0.0.1');
      const ts = now.getFullYear() + p(now.getMonth() + 1) + p(now.getDate()) + p(now.getHours()) + p(now.getMinutes()) + p(now.getSeconds());
      return 'AI诊断_' + reportFilenamePart(host, '本机') + '_' + reportFilenamePart(ip, 'IP') + '_' + ts + '.md';
    }
    const tag = scope === 'current' ? '当前设备_' : '';
    return '排障报告_' + tag + now.getFullYear() + p(now.getMonth() + 1) + p(now.getDate()) + '_' + p(now.getHours()) + p(now.getMinutes()) + '.md';
  }

  function reportFormatValue() {
    const el = $('#reportFormat');
    const v = String((el && el.value) || state.reportFormat || 'md').toLowerCase();
    state.reportFormat = (v === 'html' || v === 'pdf') ? v : 'md';
    return state.reportFormat;
  }

  async function downloadReport(scope) {
    const since = reportRangeSince();
    const dev = activeDevice();
    const fmt = reportFormatValue();
    $('#reportModal').classList.add('hidden');
    if (desktop && fmt === 'md') {
      nativePost('save-report', {
        scope: scope || 'all', device_id: activeDeviceIdForApi(), since: since,
        device_label: dev ? (dev.name || dev.host || '') : '本机',
      });
      return;
    }
    try {
      let url = '/api/report?download=1&scope=' + encodeURIComponent(scope || 'all') +
        '&device_id=' + encodeURIComponent(activeDeviceIdForApi()) + '&format=' + encodeURIComponent(fmt);
      if (since) url += '&since=' + encodeURIComponent(since);
      const res = await fetch(url, { headers: authHeaders() });
      if (!res.ok) {
        let detail = 'HTTP ' + res.status;
        try { const j = await res.json(); if (j && j.error) detail = j.error; } catch (e) { /* ignore */ }
        throw new Error(detail);
      }
      const blob = await res.blob();
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = reportExportFilename(scope || 'all', dev);
      if (fmt !== 'md') a.download = a.download.replace(/\.md$/i, '.' + fmt);
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 3000);
      const fmtLabel = fmt === 'md' ? 'Markdown 文件' : (fmt === 'html' ? 'HTML 网页' : 'PDF 文档');
      toast('报告已导出（' + fmtLabel + '，首页为诊断摘要，可在浏览器下载目录打开）');
    } catch (e) {
      toast('导出报告失败：' + (e.message || e), 4200);
    }
  }

  async function exitApp() {
    if (!confirm('确定退出「Windows AI助手」吗？本地服务将关闭，正在进行的排查/修复会中断。')) return;
    if (desktop) { nativePost('exit'); return; }
    try {
      await api('/api/shutdown', { method: 'POST', body: { confirm: 'exit' } });
    } catch (e) { /* 服务可能已关闭 */ }
    document.body.innerHTML =
      '<div style="display:flex;height:100vh;align-items:center;justify-content:center;flex-direction:column;gap:10px;' +
      'font-family:inherit;color:var(--color-text-muted);font-size:15px;background:var(--color-surface-1)">' +
      '<div class="bye-logo">' + ico('tool', 'ico-lg') + '</div><div>Windows AI助手已退出，可关闭本页面。</div></div>';
    try { window.close(); } catch (e) { /* 浏览器可能拒绝关闭非脚本打开的页面 */ }
  }

  async function clearChat() {
    if (state.busy) { toast('当前正在排查中，请稍候再开启新会话'); return; }
    const did = activeDeviceIdForApi();
    const dev = activeDevice();
    const who = dev ? ('远程电脑「' + dev.name + '」') : '本机';
    if (!confirm('确定开启新会话并清空 ' + who + ' 当前的 AI 诊断对话吗？（累计的导出报告记录、修改方案和操作记录都会保留）')) return;
    chatHistorySeq++;
    try {
      await api('/api/chat/reset', { method: 'POST', body: { device_id: did } });
      state.lastChatDevice = did;
      renderWelcome();
      toast('已开启' + who + '的新会话（累计报告记录已保留）');
    } catch (e) {
      toast('开启新会话失败：' + (e.message || e));
    }
  }

  async function clearReportRecords(scope, withRange) {
    const useScope = (scope === 'current' || scope === 'all') ? scope : 'all';
    const since = (useScope === 'current' || withRange) ? reportRangeSince() : '';
    const dev = activeDevice();
    const body = { since: since };
    if (useScope === 'current') {
      body.device_id = activeDeviceIdForApi();
      body.device = dev ? (dev.name || dev.host || '') : '本机';
    }
    let count = 0;
    try {
      const sum = await api('/api/report/summary?since=' + encodeURIComponent(since));
      if (useScope === 'current') {
        const did = activeDeviceIdForApi();
        const devs = (sum && sum.devices) || [];
        let row = devs.find((d) => String(d.id || '') === String(did));
        if (!row) {
          const label = dev ? (dev.name || dev.host || '') : '本机';
          row = devs.find((d) => d.label === label && (did === 'local' ? !d.remote : d.remote));
        }
        count = row ? Number(row.entries || 0) : 0;
      } else {
        count = Number((sum && sum.entries_total) || 0);
      }
    } catch (e) { count = 0; }
    if (count <= 0) { toast('所选范围暂无可清理的报告记录', 2600); return; }
    const scopeBits = [];
    if (useScope === 'current') scopeBits.push('设备「' + (dev ? (dev.name || dev.host) : '本机') + '」');
    if (since) scopeBits.push(since.slice(0, 10) + ' 起');
    const scopeDesc = scopeBits.join('、') || '全部累计';
    if (!confirm('确定清空' + scopeDesc + '的 ' + count + ' 条导出报告记录吗？\n（当前对话、修改方案和操作记录都会保留；已导出到文件的报告不受影响）')) return;
    try {
      const r = await api('/api/report/clear', { method: 'POST', body: body });
      $('#reportModal').classList.add('hidden');
      toast('已清空 ' + ((r && r.removed) || 0) + ' 条导出报告记录');
      refreshReportSummary();
    } catch (e) {
      toast('清理报告记录失败：' + (e.message || e));
    }
  }

  /* ---------- 常用工具（v3.0.44 内嵌主界面：程序 / 文件 / 文件夹 / CMD 命令快捷方式；v3.0.45 圆角方卡 + 右键编辑；v3.0.49 拖拽排序 + 翻页） ---------- */
  const TOOLS_PAGE_FALLBACK = 12;
  const toolsState = { items: [], loaded: false, busy: false, page: 1, dragId: '' };
  const toolsEditState = { id: '' };
  let toolsSuppressClickUntil = 0;
  let toolsLastPageSize = 0;

  function toolsPageSize() {
    const drop = $('#toolsDrop');
    const grid = $('#toolsGrid');
    if (!drop || !grid) return TOOLS_PAGE_FALLBACK;
    if (!drop.clientWidth || !drop.clientHeight) return TOOLS_PAGE_FALLBACK;
    const ds = getComputedStyle(drop);
    const gs = getComputedStyle(grid);
    const gapX = parseFloat(gs.columnGap) || 14;
    const gapY = parseFloat(gs.rowGap) || gapX;
    const card = 124;
    const padX = (parseFloat(ds.paddingLeft) || 0) + (parseFloat(ds.paddingRight) || 0);
    const padY = (parseFloat(ds.paddingTop) || 0) + (parseFloat(ds.paddingBottom) || 0);
    const availW = drop.clientWidth - padX;
    const availH = drop.clientHeight - padY;
    if (availW < card || availH < card) return TOOLS_PAGE_FALLBACK;
    const cols = Math.max(1, Math.floor((availW + gapX) / (card + gapX)));
    const rows = Math.max(1, Math.floor((availH + gapY) / (card + gapY)));
    return Math.max(1, cols * rows);
  }

  function toolsPageCount() {
    return Math.max(1, Math.ceil((toolsState.items || []).length / toolsPageSize()));
  }

  function toolsPageClamp() {
    const total = toolsPageCount();
    const page = Number.parseInt(toolsState.page, 10);
    toolsState.page = Math.min(Math.max(1, Number.isFinite(page) ? page : 1), total);
    return toolsState.page;
  }

  function toolsSetPage(page) {
    const total = toolsPageCount();
    const n = Number.parseInt(page, 10);
    if (!Number.isFinite(n) || n < 1 || n > total) {
      toast('请输入 1 - ' + total + ' 之间的页码', 2200);
      return false;
    }
    toolsState.page = n;
    toolsRender();
    const drop = $('#toolsDrop');
    if (drop) { try { drop.scrollTop = 0; } catch (e) { /* ignore */ } }
    return true;
  }

  function toolsDefaultIconSvg() {
    return '<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><use href="#i-wrench"/></svg>';
  }

  function toolsRender() {
    const grid = $('#toolsGrid');
    const empty = $('#toolsEmpty');
    if (!grid || !empty) return;
    const all = toolsState.items || [];
    const pageSize = toolsPageSize();
    toolsLastPageSize = pageSize;
    const page = toolsPageClamp();
    const totalPages = toolsPageCount();
    const start = (page - 1) * pageSize;
    const items = all.slice(start, start + pageSize);
    empty.classList.toggle('hidden', all.length > 0);
    grid.classList.toggle('empty', all.length === 0);
    grid.innerHTML = items.map((it) => {
      const icon = it.icon && /^data:image\//i.test(it.icon)
        ? '<img src="' + esc(it.icon) + '" alt="">'
        : toolsDefaultIconSvg();
      const id = esc(it.id || '');
      const missing = it.exists === false;
      const name = String(it.name || '未命名工具');
      const kindText = it.kind === 'command' ? '命令' : '目标';
      return '<div class="tool-card' + (missing ? ' missing' : '') + '" draggable="true" data-tool-id="' + id + '" role="button" tabindex="0"' +
        ' aria-label="' + esc(name) + '" title="' + esc(kindText + '：' + (it.target || '') + (missing ? '（路径不存在）' : '')) + '">' +
        '<div class="tool-icon">' + icon + '</div>' +
        '<strong class="tool-name">' + esc(name) + '</strong>' +
        '</div>';
    }).join('');
    const pager = $('#toolsPager');
    if (pager) {
      // 有工具时常驻分页条（仅一页时按钮禁用），保证翻页条高度不挤压卡片区导致页容量抖动
      pager.classList.toggle('hidden', all.length === 0);
      const prev = $('#btnToolsPrev');
      const next = $('#btnToolsNext');
      const nums = $('#toolsPageNums');
      const jump = $('#toolsPageInput');
      if (prev) prev.disabled = page <= 1;
      if (next) next.disabled = page >= totalPages;
      if (nums) {
        let html = '';
        for (let i = 1; i <= totalPages; i += 1) {
          html += '<button type="button" class="tools-page-num' + (i === page ? ' active' : '') + '" data-page="' + i + '">' + i + '</button>';
        }
        nums.innerHTML = html;
      }
      if (jump) {
        jump.max = String(totalPages);
        jump.disabled = totalPages <= 1;
        if (document.activeElement !== jump) jump.value = String(page);
      }
    }
  }

  function toolsApplyOrder(ids) {
    const map = new Map((toolsState.items || []).map((it) => [it.id, it]));
    const next = ids.map((id) => map.get(id)).filter(Boolean);
    if (next.length === (toolsState.items || []).length) toolsState.items = next;
  }

  async function toolsSaveOrder(ids, prevItems, prevPage) {
    toolsApplyOrder(ids);
    toolsRender();
    try {
      const r = await api('/api/quick-tools/reorder', { method: 'POST', body: { ids: ids } });
      if (r && Array.isArray(r.tools)) toolsState.items = r.tools;
      toolsRender();
      return true;
    } catch (e) {
      toolsState.items = prevItems;
      toolsState.page = prevPage;
      toolsRender();
      toast('调整顺序失败：' + (e.message || e), 3200);
      return false;
    }
  }

  function toolsReorderByDrag(dragId, targetId) {
    if (!dragId || !targetId || dragId === targetId) return Promise.resolve(false);
    const items = toolsState.items || [];
    const ids = items.map((it) => it.id);
    const from = ids.indexOf(dragId);
    const to = ids.indexOf(targetId);
    if (from < 0 || to < 0) return Promise.resolve(false);
    const prevItems = items.slice();
    const prevPage = toolsState.page;
    ids.splice(from, 1);
    ids.splice(to, 0, dragId);
    toolsState.page = Math.floor(ids.indexOf(dragId) / toolsPageSize()) + 1;
    return toolsSaveOrder(ids, prevItems, prevPage);
  }

  function toolsShiftTool(id, delta) {
    const items = toolsState.items || [];
    const ids = items.map((it) => it.id);
    const from = ids.indexOf(id);
    const to = from + delta;
    if (from < 0 || to < 0 || to >= ids.length) return Promise.resolve(false);
    const prevItems = items.slice();
    const prevPage = toolsState.page;
    const tmp = ids[from];
    ids[from] = ids[to];
    ids[to] = tmp;
    toolsState.page = Math.floor(to / toolsPageSize()) + 1;
    return toolsSaveOrder(ids, prevItems, prevPage);
  }

  function toolsCardMenu(id, x, y) {
    if (!id) return;
    const items = [
      { label: '打开', icon: 'i-port', action: () => toolsLaunch(id) },
      { label: '编辑…', icon: 'i-pencil', action: () => toolsEditOpen(id) },
      'sep',
      { label: '删除', icon: 'i-trash', danger: true, action: () => toolsDelete(id) },
    ];
    sshShowMenu('#toolsMenu', x, y, items);
  }

  function toolsEditOpen(id) {
    const it = (toolsState.items || []).find((x) => x.id === id);
    const modal = $('#toolEditModal');
    if (!it || !modal) return;
    toolsEditState.id = id;
    const nameEl = $('#toolEditName');
    const kindEl = $('#toolEditKind');
    const targetEl = $('#toolEditTarget');
    if (nameEl) nameEl.value = String(it.name || '');
    if (kindEl) kindEl.value = (it.kind === 'path' || it.kind === 'command') ? it.kind : 'auto';
    if (targetEl) targetEl.value = String(it.target || '');
    modal.classList.remove('hidden');
    setTimeout(() => { try { if (nameEl) { nameEl.focus(); nameEl.select(); } } catch (e) { /* ignore */ } }, 30);
  }

  function toolsEditClose() {
    const modal = $('#toolEditModal');
    if (modal) modal.classList.add('hidden');
    toolsEditState.id = '';
  }

  async function toolsEditSave() {
    const id = toolsEditState.id;
    if (!id) return false;
    const nameEl = $('#toolEditName');
    const kindEl = $('#toolEditKind');
    const targetEl = $('#toolEditTarget');
    const target = String((targetEl && targetEl.value) || '').trim();
    if (!target) { toast('请填写工具路径或 CMD 命令', 2600); if (targetEl) targetEl.focus(); return false; }
    if (toolsState.busy) return false;
    toolsState.busy = true;
    try {
      const r = await api('/api/quick-tools/update', {
        method: 'POST',
        body: {
          id: id,
          name: String((nameEl && nameEl.value) || '').trim(),
          target: target,
          kind: String((kindEl && kindEl.value) || 'auto'),
        },
      });
      toolsState.items = Array.isArray(r && r.tools) ? r.tools : toolsState.items;
      toolsRender();
      toolsEditClose();
      toast('已更新常用工具：' + ((r && r.tool && r.tool.name) || target), 2400);
      return true;
    } catch (e) {
      toast('保存失败：' + (e.message || e), 3400);
      return false;
    } finally {
      toolsState.busy = false;
    }
  }

  async function toolsRefresh() {
    try {
      const r = await api('/api/quick-tools');
      toolsState.items = Array.isArray(r && r.tools) ? r.tools : [];
      toolsState.loaded = true;
      toolsRender();
    } catch (e) {
      toast('读取常用工具失败：' + (e.message || e), 3200);
    }
  }

  function openToolsView() {
    return toolsRefresh();
  }

  function toolsFormToggle(show) {
    const form = $('#toolsForm');
    const btn = $('#btnToolsToggleForm');
    if (!form) return;
    const next = typeof show === 'boolean' ? show : form.classList.contains('hidden');
    form.classList.toggle('hidden', !next);
    if (btn) btn.setAttribute('aria-expanded', next ? 'true' : 'false');
    if (next) setTimeout(() => { try { $('#toolTarget').focus(); } catch (e) { /* ignore */ } }, 30);
  }

  function toolsFormReset() {
    const name = $('#toolName');
    const target = $('#toolTarget');
    const kind = $('#toolKind');
    if (name) name.value = '';
    if (target) target.value = '';
    if (kind) kind.value = 'auto';
  }

  async function toolsAdd() {
    const nameEl = $('#toolName');
    const targetEl = $('#toolTarget');
    const kindEl = $('#toolKind');
    const target = String((targetEl && targetEl.value) || '').trim();
    if (!target) { toast('请填写工具路径或 CMD 命令', 2600); if (targetEl) targetEl.focus(); return false; }
    if (toolsState.busy) return false;
    toolsState.busy = true;
    try {
      const r = await api('/api/quick-tools/add', { method: 'POST', body: { name: String((nameEl && nameEl.value) || '').trim(), target: target, kind: String((kindEl && kindEl.value) || 'auto') } });
      toolsState.items = Array.isArray(r && r.tools) ? r.tools : toolsState.items;
      toolsState.page = toolsPageCount();
      toolsRender();
      toolsFormReset();
      toolsFormToggle(false);
      toast('已添加常用工具：' + ((r && r.tool && r.tool.name) || target), 2400);
      return true;
    } catch (e) {
      toast('添加失败：' + (e.message || e), 3400);
      return false;
    } finally {
      toolsState.busy = false;
    }
  }

  async function toolsUploadFiles(files) {
    const list = Array.from(files || []);
    if (!list.length) return 0;
    let okCount = 0;
    for (const file of list) {
      try {
        const dataUrl = await readAsDataURL(file);
        const r = await api('/api/quick-tools/upload', { method: 'POST', body: { filename: file.name || 'tool.exe', data: dataUrl, name: '' } });
        toolsState.items = Array.isArray(r && r.tools) ? r.tools : toolsState.items;
        toolsState.page = toolsPageCount();
        toolsRender();
        okCount += 1;
      } catch (e) {
        toast('添加文件失败（' + (file.name || '文件') + '）：' + (e.message || e), 3600);
      }
    }
    if (okCount > 0) toast('已添加 ' + okCount + ' 个常用工具', 2400);
    return okCount;
  }

  async function toolsLaunch(id) {
    if (!id) return;
    try {
      const r = await api('/api/quick-tools/launch', { method: 'POST', body: { id: id } });
      const it = (toolsState.items || []).find((x) => x.id === id);
      toast('已打开：' + ((it && it.name) || (r && r.target) || '工具'), 2000);
    } catch (e) {
      toast('打开失败：' + (e.message || e), 3400);
    }
  }

  async function toolsDelete(id) {
    if (!id) return;
    const it = (toolsState.items || []).find((x) => x.id === id);
    if (!window.confirm('确定删除常用工具「' + ((it && it.name) || id) + '」吗？')) return;
    try {
      const r = await api('/api/quick-tools/delete', { method: 'POST', body: { id: id } });
      toolsState.items = Array.isArray(r && r.tools) ? r.tools : toolsState.items.filter((x) => x.id !== id);
      toolsRender();
      toast('已删除常用工具', 2000);
    } catch (e) {
      toast('删除失败：' + (e.message || e), 3200);
    }
  }

  function switchTab(tab) {
    if (tab === 'ssh') enterSshTerminal();
    $$('#mainTabs .tab').forEach((b) => b.classList.toggle('active', b.dataset.tab === tab));
    $('#panelChat').classList.toggle('hidden', tab !== 'chat');
    $('#panelCmd').classList.toggle('hidden', tab !== 'cmd');
    const sshPanel = $('#panelSsh');
    if (sshPanel) sshPanel.classList.toggle('hidden', tab !== 'ssh');
    const notesPanel = $('#panelNotes');
    if (notesPanel) notesPanel.classList.toggle('hidden', tab !== 'notes');
    const toolsPanel = $('#panelTools');
    if (toolsPanel) toolsPanel.classList.toggle('hidden', tab !== 'tools');
    const notesBtn = $('#btnNotes');
    if (notesBtn) notesBtn.classList.toggle('active', tab === 'notes');
    const toolsBtn = $('#btnQuickTools');
    if (toolsBtn) toolsBtn.classList.toggle('active', tab === 'tools');
    const activePanel = {
      chat: '#panelChat', cmd: '#panelCmd', ssh: '#panelSsh', notes: '#panelNotes', tools: '#panelTools',
    }[tab];
    animateTabPanel(activePanel ? $(activePanel) : null);
    if (tab === 'tools') openToolsView();
    if (tab === 'cmd') setTimeout(() => $('#cmdInput').focus(), 50);
  }

  function autoResize() {
    const ta = $('#input');
    ta.style.height = 'auto';
    ta.style.height = Math.min(ta.scrollHeight, 160) + 'px';
  }

  const IMAGE_EXTS = ['.png', '.jpg', '.jpeg', '.bmp', '.gif', '.webp'];
  const LEGACY_OFFICE_EXTS = ['.doc', '.xls', '.ppt'];
  const DOC_EXTS = ['.pdf', '.docx', '.xlsx', '.pptx', '.rtf', '.txt', '.text', '.md', '.markdown', '.rst', '.adoc',
    '.tex', '.nfo', '.log', '.csv', '.tsv', '.json', '.jsonl', '.ndjson', '.xml', '.xaml', '.html', '.htm',
    '.yaml', '.yml', '.toml', '.ini', '.cfg', '.conf', '.properties', '.env', '.srt', '.vtt', '.reg', '.inf',
    '.bat', '.cmd', '.ps1', '.psm1', '.sh', '.bash', '.zsh', '.py', '.pyw', '.js', '.mjs', '.cjs', '.jsx',
    '.ts', '.tsx', '.vue', '.css', '.scss', '.less', '.java', '.kt', '.kts', '.c', '.h', '.cpp', '.hpp',
    '.cs', '.go', '.rs', '.php', '.rb', '.pl', '.lua', '.r', '.swift', '.dart', '.sql', '.gradle', '.groovy',
    '.proto', '.graphql', '.gql', '.diff', '.patch'];
  const MAX_ATTACH = 4;

  function fileExt(name) {
    const s = String(name || '').toLowerCase();
    const i = s.lastIndexOf('.');
    return i >= 0 ? s.slice(i) : '';
  }

  function fmtSize(n) {
    n = Number(n) || 0;
    if (n >= 1048576) return (n / 1048576).toFixed(1) + ' MB';
    if (n >= 1024) return (n / 1024).toFixed(1) + ' KB';
    return n + ' B';
  }

  function renderAttachStrip() {
    const strip = $('#attachStrip');
    if (!state.attachedFiles.length) {
      strip.classList.add('hidden');
      strip.innerHTML = '';
      return;
    }
    strip.classList.remove('hidden');
    strip.innerHTML = state.attachedFiles.map((f, i) => {
      if (f.kind === 'image') {
        return '<div class="thumb" title="' + esc(f.name || '图片') + '"><img src="' + esc(f.thumbUrl || f.url) + '" alt="' +
          esc(f.name || '图片') + '"><button data-idx="' + i + '" title="移除">×</button></div>';
      }
      return '<div class="thumb doc-thumb" title="' + esc(f.name || '文档') + '（' + esc(fmtSize(f.size)) + '）">' +
        docIcon(f.name || '文档') + '<span class="doc-name">' + esc(f.name || '文档') + '</span>' +
        '<button data-idx="' + i + '" title="移除">×</button></div>';
    }).join('');
  }

  function readAsDataURL(file) {
    return new Promise((resolve, reject) => {
      const fr = new FileReader();
      fr.onload = () => resolve(String(fr.result));
      fr.onerror = () => reject(new Error('读取文件失败'));
      fr.readAsDataURL(file);
    });
  }

  async function readFile(file, fromPaste) {
    if (!file) return;
    const fallbackName = fromPaste ? '剪贴板截图.png' : '未命名文件';
    const name = file.name || fallbackName;
    const ext = fileExt(name);
    const ftype = String(file.type || '').toLowerCase();
    const isImage = IMAGE_EXTS.includes(ext) || (ftype.startsWith('image/') && ftype !== 'image/svg+xml');
    if (isImage) {
      if (file.size > 8 * 1024 * 1024) { toast('图片过大（限 8MB）'); return; }
      if (state.attachedFiles.length + state.attaching >= MAX_ATTACH) { toast('最多附加 ' + MAX_ATTACH + ' 个文件'); return; }
      state.attaching += 1;
      try {
        const types = { '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png', '.gif': 'image/gif', '.bmp': 'image/bmp', '.webp': 'image/webp' };
        const image = ftype.startsWith('image/') ? file : file.slice(0, file.size, types[ext] || 'image/png');
        const url = originalImageUrl(image);
        const thumbUrl = await thumbnailUrl(image, url, 180, 130);
        state.attachedFiles.push({ kind: 'image', name: name, size: file.size || 0, file: image, url, thumbUrl });
        renderAttachStrip();
        $('#input').focus();
      } catch (e) {
        toast('读取图片失败：' + (e.message || e));
      } finally {
        state.attaching -= 1;
      }
      return;
    }
    if (LEGACY_OFFICE_EXTS.includes(ext)) {
      toast('暂不支持旧版 Office 二进制格式（' + ext + '），请另存为 .docx / .xlsx / .pptx 或 PDF 后再添加', 3600);
      return;
    }
    if (!DOC_EXTS.includes(ext)) {
      toast('不支持的文件类型（' + (ext || '无扩展名') + '）：支持图片、PDF（扫描版自动 OCR）、Word(.docx)、Excel(.xlsx)、PPT(.pptx)、RTF 及文本/代码/配置/日志等格式', 4200);
      return;
    }
    if (file.size > 20 * 1024 * 1024) { toast('文档过大（限 20MB）'); return; }
    if (file.size <= 0) { toast('文件为空（0 字节）：' + name); return; }
    if (state.attachedFiles.length + state.attaching >= MAX_ATTACH) { toast('最多附加 ' + MAX_ATTACH + ' 个文件'); return; }
    state.attaching += 1;
    try {
      const dataUrl = await readAsDataURL(file);
      const r = await api('/api/attachment/parse', { method: 'POST', body: { name: name, data: dataUrl } });
      if (state.attachedFiles.length >= MAX_ATTACH) { toast('最多附加 ' + MAX_ATTACH + ' 个文件'); return; }
      const doc = Object.assign({ kind: 'document' }, r.document || {});
      doc.kind = 'document';
      doc.name = doc.name || name;
      state.attachedFiles.push(doc);
      renderAttachStrip();
      toast('已添加文档：' + doc.name, 1800);
      $('#input').focus();
    } catch (e) {
      toast('读取文档失败：' + (e.message || e), 3600);
    } finally {
      state.attaching -= 1;
    }
  }

  /* ============================================================
     事件绑定
     ============================================================ */
  function bindEvents() {
    $('#btnCollapseSidebar').addEventListener('click', () => setLeftPanel(true));
    $('#btnExpandSidebar').addEventListener('click', () => {
      if (window.innerWidth < 1140) setRightPanel(true, false);
      setLeftPanel(false);
    });
    for (const [id, side, initial] of [['leftGrip', 'left', 264], ['rightGrip', 'right', 336]]) {
      const grip = $('#' + id);
      grip.addEventListener('pointerdown', (e) => {
        e.preventDefault();
        const start = e.clientX;
        const width = parseInt(getComputedStyle(document.documentElement).getPropertyValue('--' + side + '-width'), 10) || initial;
        grip.setPointerCapture(e.pointerId);
        let current = width;
        const move = (event) => {
          const other = side === 'left' ? $('#app').classList.contains('rp-closed') : $('#app').classList.contains('left-closed');
          const remaining = other ? 0 : parseInt(getComputedStyle(document.documentElement).getPropertyValue('--' + (side === 'left' ? 'right' : 'left') + '-width'), 10);
          current = Math.max(210, Math.min(540, window.innerWidth - remaining - 430, width + (event.clientX - start) * (side === 'left' ? 1 : -1)));
          document.documentElement.style.setProperty('--' + side + '-width', current + 'px');
        };
        const finish = () => {
          grip.removeEventListener('pointermove', move);
          grip.removeEventListener('pointerup', finish);
          grip.removeEventListener('pointercancel', finish);
          saveUi({ [side + '_width']: Math.round(current) });
        };
        grip.addEventListener('pointermove', move);
        grip.addEventListener('pointerup', finish);
        grip.addEventListener('pointercancel', finish);
      });
    }
    window.addEventListener('resize', () => {
      if (window.innerWidth < 1140 && !$('#app').classList.contains('left-closed')) setRightPanel(true, false);
    });
    $('#hideThinking').addEventListener('change', (e) => {
      state.hideThinking = e.target.checked;
      document.body.classList.toggle('hide-thinking-active', state.hideThinking);
      saveUi({ hide_thinking: state.hideThinking });
    });
    $('#closeImagePreview').addEventListener('click', closeImagePreview);
    $('#showOriginalImage').addEventListener('click', showOriginalImage);
    $('#imagePreview').addEventListener('click', e => { if (e.target.id === 'imagePreview') closeImagePreview(); });
    if (desktop) {
      $('#connectOptionExe').classList.remove('hidden');
      $('#btnDownloadAgentExe').addEventListener('click', () => nativePost('save-agent'));
      window.chrome.webview.addEventListener('message', async (e) => {
        const msg = e.data || {};
        if (msg.type === 'notice' || msg.type === 'native-error') toast(msg.message || '', 4000);
        if (msg.type === 'file') {
          try {
            const binary = atob(msg.data);
            const bytes = new Uint8Array(binary.length);
            for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
            await readFile(new File([bytes], msg.name), true);
          } catch (err) { toast('读取剪贴板文件失败：' + err.message); }
        }
      });
    }
    // 主标签页
    $$('#mainTabs .tab').forEach((b) => b.addEventListener('click', () => switchTab(b.dataset.tab)));

    // 体检分类
    $$('#checkFilters .chip').forEach((c) => c.addEventListener('click', () => {
      state.activeCat = c.dataset.cat;
      $$('#checkFilters .chip').forEach((x) => x.classList.toggle('active', x === c));
      renderCheckList();
    }));
    const checkToggle = $('#btnCheckToggle');
    if (checkToggle) checkToggle.addEventListener('click', () => setCheckCollapsed(!state.checkCollapsed));

    initFeedScrollFollow();

    // feed 内代理点击（重新检测 / 复制摘要 / 代码块复制 / 回答内联操作 / 查看大图）
    $('#feed').addEventListener('click', (e) => {
      const re = e.target.closest('[data-recheck]');
      if (re) { runCheck(re.dataset.recheck); return; }
      const cp = e.target.closest('[data-copy-check]');
      if (cp) {
        const card = cp.closest('.check-card');
        const title = card && card.querySelector('.check-title') ? card.querySelector('.check-title').textContent.trim() : '';
        const sum = card && card.querySelector('.check-summary') ? card.querySelector('.check-summary').textContent.trim() : '';
        const score = card && card.querySelector('.score') ? card.querySelector('.score').textContent.trim() : '';
        copyText(title + ' · ' + score + '：' + sum, '体检摘要已复制');
        return;
      }
      const codeCopy = e.target.closest('[data-copy-code]');
      if (codeCopy) {
        const wrap = codeCopy.closest('.code-wrap');
        const code = wrap && wrap.querySelector('pre code');
        if (code) copyText(code.textContent || '', '命令已复制');
        return;
      }
      const ans = e.target.closest('[data-ans-type]');
      if (ans) { handleAnswerAction(ans.dataset.ansPayload || '{}'); return; }
      const img = e.target.closest('.user-images img');
      if (img) previewImage(img.dataset.original || img.src, img.src);
    });

    // 输入框
    const input = $('#input');
    input.addEventListener('input', autoResize);
    input.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
        e.preventDefault();
        sendChat();
      }
    });
    $('#btnSend').addEventListener('click', () => { if (state.busy) stopChat(); else sendChat(); });

    // 粘贴上传：剪贴板图片、复制的文件（图片/文档）
    document.addEventListener('paste', (e) => {
      if ($('#panelChat').classList.contains('hidden')) return;
      const cd = e.clipboardData;
      if (!cd) return;
      const files = [];
      if (cd.files && cd.files.length) {
        Array.from(cd.files).forEach((f) => files.push(f));
      } else if (cd.items) {
        for (const it of cd.items) {
          if (it.kind === 'file') {
            const f = it.getAsFile();
            if (f) files.push(f);
          }
        }
      }
      if (!files.length) { if (desktop) nativePost('paste-files'); return; }
      e.preventDefault();
      files.forEach((f) => readFile(f, true));
    });
    $('#fileInput').addEventListener('change', (e) => {
      Array.from(e.target.files || []).forEach((f) => readFile(f, false));
      e.target.value = '';
    });
    $('#attachStrip').addEventListener('click', (e) => {
      const b = e.target.closest('button[data-idx]');
      if (b) {
        const [removed] = state.attachedFiles.splice(Number(b.dataset.idx), 1);
        if (removed) {
          releaseImageUrl(removed.url);
          if (removed.thumbUrl !== removed.url) releaseImageUrl(removed.thumbUrl);
        }
        renderAttachStrip();
      }
    });

    // 顶栏按钮
    $('#modelPill').addEventListener('click', (e) => { e.stopPropagation(); toggleModelMenu(); });
    $('#modelMenu').addEventListener('click', (e) => {
      const btn = e.target.closest('button');
      if (!btn) return;
      e.stopPropagation();
      if (btn.dataset.modelAction === 'manage') { closeModelMenu(); openSettings(); return; }
      if (btn.dataset.modelId) activateModel(btn.dataset.modelId);
    });
    document.addEventListener('click', (e) => {
      if (!e.target.closest('.model-picker')) closeModelMenu();
      if (!e.target.closest || !e.target.closest('.theme-picker')) themeMenuClose();
      if (!e.target.closest || !e.target.closest('#notesManageWrap')) notesManageMenuClose();
    });
    // 主题按钮（在模型选择按钮左侧）与常用工具按钮（在笔记右侧）
    $('#btnTheme').addEventListener('click', (e) => { e.stopPropagation(); themeMenuToggle(); });
    $('#themeMenu').addEventListener('click', (e) => {
      const densityItem = e.target.closest ? e.target.closest('.density-item') : null;
      if (densityItem) {
        e.stopPropagation();
        densityApply(densityItem.getAttribute('data-density') || 'comfortable', true);
        toastOk('已切换界面密度：' + DENSITY_LABELS[densityNormalize(document.documentElement.getAttribute('data-density'))], 2000);
        return;
      }
      const item = e.target.closest ? e.target.closest('.theme-item') : null;
      if (!item) return;
      e.stopPropagation();
      themeApply(item.getAttribute('data-theme') || 'default', true);
      themeMenuClose();
      toast('已切换主题：' + THEME_NAMES[currentTheme], 2000);
    });
    $('#btnQuickTools').addEventListener('click', () => { switchTab('tools'); });
    // 常用工具页
    $('#btnToolsToggleForm').addEventListener('click', () => toolsFormToggle());
    $('#btnToolsCancel').addEventListener('click', () => { toolsFormReset(); toolsFormToggle(false); });
    $('#btnToolsAdd').addEventListener('click', toolsAdd);
    $('#toolTarget').addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); toolsAdd(); } });
    $('#btnToolsPickFile').addEventListener('click', () => { const inp = $('#toolsFileInput'); if (inp) { inp.value = ''; inp.click(); } });
    $('#toolsFileInput').addEventListener('change', (e) => {
      const files = e.target && e.target.files ? Array.from(e.target.files) : [];
      toolsUploadFiles(files).finally(() => { try { e.target.value = ''; } catch (err) { /* ignore */ } });
    });
    $('#btnToolsPrev').addEventListener('click', () => toolsSetPage(toolsPageClamp() - 1));
    $('#btnToolsNext').addEventListener('click', () => toolsSetPage(toolsPageClamp() + 1));
    $('#toolsPageNums').addEventListener('click', (e) => {
      const b = e.target.closest ? e.target.closest('.tools-page-num') : null;
      if (b) toolsSetPage(Number(b.getAttribute('data-page') || '0'));
    });
    $('#toolsPageInput').addEventListener('keydown', (e) => {
      if (e.key === 'Enter') { e.preventDefault(); toolsSetPage($('#toolsPageInput').value); }
    });
    $('#btnToolsPageGo').addEventListener('click', () => { toolsSetPage($('#toolsPageInput').value); });
    $('#toolsGrid').addEventListener('dragstart', (e) => {
      const card = e.target.closest ? e.target.closest('.tool-card') : null;
      if (!card) return;
      toolsState.dragId = card.getAttribute('data-tool-id') || '';
      card.classList.add('dragging');
      try {
        e.dataTransfer.effectAllowed = 'move';
        e.dataTransfer.setData('text/plain', toolsState.dragId);
      } catch (err) { /* ignore */ }
    });
    $('#toolsGrid').addEventListener('dragend', () => {
      toolsState.dragId = '';
      toolsSuppressClickUntil = Date.now() + 180;
      $$('#toolsGrid .tool-card').forEach((c) => c.classList.remove('dragging', 'drag-over'));
    });
    $('#toolsGrid').addEventListener('click', (e) => {
      if (Date.now() < toolsSuppressClickUntil) return;
      const card = e.target.closest ? e.target.closest('.tool-card') : null;
      if (card) toolsLaunch(card.getAttribute('data-tool-id') || '');
    });
    $('#toolsGrid').addEventListener('keydown', (e) => {
      if (e.key !== 'Enter' && e.key !== ' ') return;
      const card = e.target.closest ? e.target.closest('.tool-card') : null;
      if (!card) return;
      e.preventDefault();
      toolsLaunch(card.getAttribute('data-tool-id') || '');
    });
    // v3.0.45：卡片只保留图标与名称，打开 / 编辑 / 删除收进右键菜单
    $('#toolsGrid').addEventListener('contextmenu', (e) => {
      const card = e.target.closest ? e.target.closest('.tool-card') : null;
      if (!card) return;
      e.preventDefault();
      e.stopPropagation();
      toolsCardMenu(card.getAttribute('data-tool-id') || '', e.clientX, e.clientY);
    });
    $('#btnToolEditClose').addEventListener('click', toolsEditClose);
    $('#btnToolEditCancel').addEventListener('click', toolsEditClose);
    $('#btnToolEditSave').addEventListener('click', toolsEditSave);
    $('#toolEditTarget').addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); toolsEditSave(); } });
    $('#toolEditModal').addEventListener('click', (e) => { if (e.target === $('#toolEditModal')) toolsEditClose(); });
    const toolsDropEl = $('#toolsDrop');
    if (toolsDropEl) {
      let dragDepth = 0;
      const hasFiles = (e) => !!(e.dataTransfer && Array.from(e.dataTransfer.types || []).indexOf('Files') >= 0);
      const clearDragOver = () => $$('#toolsGrid .tool-card').forEach((c) => c.classList.remove('drag-over'));
      toolsDropEl.addEventListener('dragenter', (e) => {
        if (toolsState.dragId) return;
        if (!hasFiles(e)) return;
        e.preventDefault();
        dragDepth += 1;
        toolsDropEl.classList.add('dragover');
      });
      toolsDropEl.addEventListener('dragover', (e) => {
        if (toolsState.dragId) {
          e.preventDefault();
          try { e.dataTransfer.dropEffect = 'move'; } catch (err) { /* ignore */ }
          const over = e.target.closest ? e.target.closest('.tool-card') : null;
          $$('#toolsGrid .tool-card').forEach((c) => c.classList.toggle('drag-over', !!over && c === over && c.getAttribute('data-tool-id') !== toolsState.dragId));
          return;
        }
        if (!hasFiles(e)) return;
        e.preventDefault();
        try { e.dataTransfer.dropEffect = 'copy'; } catch (err) { /* ignore */ }
        toolsDropEl.classList.add('dragover');
      });
      toolsDropEl.addEventListener('dragleave', (e) => {
        if (toolsState.dragId) return;
        dragDepth = Math.max(0, dragDepth - 1);
        if (!dragDepth) toolsDropEl.classList.remove('dragover');
      });
      toolsDropEl.addEventListener('drop', (e) => {
        if (toolsState.dragId) {
          e.preventDefault();
          const dragId = toolsState.dragId;
          toolsState.dragId = '';
          const target = e.target.closest ? e.target.closest('.tool-card') : null;
          const targetId = target ? (target.getAttribute('data-tool-id') || '') : '';
          clearDragOver();
          if (targetId && targetId !== dragId) toolsReorderByDrag(dragId, targetId);
          return;
        }
        if (!hasFiles(e)) return;
        e.preventDefault();
        dragDepth = 0;
        toolsDropEl.classList.remove('dragover');
        const files = Array.from((e.dataTransfer && e.dataTransfer.files) || []);
        toolsUploadFiles(files);
      });
      if (typeof ResizeObserver !== 'undefined') {
        const toolsResizeObs = new ResizeObserver(() => {
          const panel = $('#panelTools');
          if (!panel || panel.classList.contains('hidden')) return;
          const size = toolsPageSize();
          const oldSize = toolsLastPageSize || size;
          if (size === oldSize) return;
          const first = (Math.max(1, parseInt(toolsState.page, 10) || 1) - 1) * oldSize;
          toolsState.page = Math.floor(first / size) + 1;
          toolsRender();
        });
        toolsResizeObs.observe(toolsDropEl);
      }
    }
    // 笔记（v3.0.43 内嵌主界面；v3.0.44 单行工具栏 + 管理菜单 + 侧栏收起 + 网址跳转，移除大纲栏）
    $('#btnNotes').addEventListener('click', openNotesView);
    $('#btnNotesToggleSide').addEventListener('click', notesToggleSide);
    $('#btnNotesManage').addEventListener('click', (e) => { e.stopPropagation(); notesManageMenuToggle(); });
    $('#notesManageMenu').addEventListener('click', (e) => {
      const item = e.target.closest ? e.target.closest('.notes-manage-item') : null;
      if (item) notesManageMenuClose();
    });
    $('#btnNotesSave').addEventListener('click', () => notesSave(false));
    $('#btnNotesExport').addEventListener('click', () => notesExport());
    $('#btnNotesOpenDir').addEventListener('click', notesOpenDir);
    $('#btnNotesBold').addEventListener('click', notesBold);
    $('#btnNotesCode').addEventListener('click', notesCodeBlock);
    $('#btnNotesSize').addEventListener('click', (e) => { e.stopPropagation(); notesToggleSizeMenu(); });
    $('#notesSizeMenu').addEventListener('click', (e) => {
      const item = e.target.closest('.notes-size-item');
      if (!item) return;
      e.stopPropagation();
      notesApplyFontSize(item.dataset.size);
    });
    ['btnNotesBold', 'btnNotesCode', 'btnNotesSave', 'btnNotesExport', 'btnNotesSize'].forEach((id) => {
      const b = $('#' + id);
      if (b) b.addEventListener('mousedown', (e) => e.preventDefault());
    });
    $('#notesSizeMenu').addEventListener('mousedown', (e) => e.preventDefault());
    document.querySelectorAll('.notes-color-wrap').forEach((el) => el.addEventListener('mousedown', () => notesCaptureRange()));
    $('#notesColor').addEventListener('input', () => notesApplyColor($('#notesColor').value));
    $('#notesBg').addEventListener('input', () => notesApplyBg($('#notesBg').value));
    document.addEventListener('selectionchange', notesOnSelectionChange);
    // 笔记快捷操作（导入 / 导出 MD / 标签 / 筛标签 / 历史 / 回收站 / 备份 / 插图）
    $('#btnNotesExportMd').addEventListener('click', () => notesExportMarkdown());
    $('#btnNotesImport').addEventListener('click', () => { const inp = $('#notesImportFileInput'); if (inp) { inp.value = ''; inp.click(); } });
    $('#notesImportFileInput').addEventListener('change', (e) => {
      const files = e.target && e.target.files ? Array.from(e.target.files) : [];
      notesImportMarkdownFiles(files).finally(() => { try { e.target.value = ''; } catch (err) { /* ignore */ } });
    });
    $('#btnNotesTag').addEventListener('click', notesEditTags);
    $('#btnNotesFilterTag').addEventListener('click', (e) => { e.stopPropagation(); notesOpenTagFilterMenu(); notesManageMenuClose(); });
    $('#btnNotesHistory').addEventListener('click', () => notesOpenHistory());
    $('#btnNotesTrash').addEventListener('click', notesOpenTrash);
    $('#btnNotesBackup').addEventListener('click', notesBackup);
    $('#btnNotesInsertImage').addEventListener('click', () => { const inp = $('#notesImageFileInput'); if (inp) { inp.value = ''; inp.click(); } });
    $('#notesImageFileInput').addEventListener('change', (e) => {
      const files = e.target && e.target.files ? Array.from(e.target.files) : [];
      if (!files.length) return;
      notesCaptureRange();
      notesInsertImageFiles(files, (count) => {
        if (count > 0) toast('已插入 ' + count + ' 张图片（最长边限制 ' + NOTES_MAX_IMAGE_SIDE + ' 像素）', 2400);
        else toast('未插入图片：请选择 PNG / JPG / GIF / WebP / BMP 图片', 2800);
        try { e.target.value = ''; } catch (err) { /* ignore */ }
      });
    });
    const notesSearchEl = $('#notesSearch');
    if (notesSearchEl) {
      notesSearchEl.addEventListener('input', notesScheduleSearch);
      notesSearchEl.addEventListener('keydown', (e) => {
        if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); notesClearSearch(); }
        else if (e.key === 'Enter') { e.preventDefault(); if (notesState.searchTimer) { clearTimeout(notesState.searchTimer); notesState.searchTimer = 0; } notesRunSearch(); }
      });
    }
    const notesFilterBarEl = $('#notesFilterBar');
    if (notesFilterBarEl) {
      notesFilterBarEl.addEventListener('click', (e) => {
        if (!e.target.closest) return;
        const clear = e.target.closest('[data-notes-clear-search]');
        if (clear) { e.preventDefault(); notesClearSearch(); return; }
        const chip = e.target.closest('[data-notes-tag]');
        if (!chip) return;
        const tag = chip.getAttribute('data-notes-tag') || '';
        if (!tag) {
          notesState.tagFilter = '';
          notesRunSearch();
        } else {
          notesSelectTag(tag);
        }
      });
    }
    const notesRecentEl = $('#notesRecent');
    if (notesRecentEl) {
      notesRecentEl.addEventListener('click', (e) => {
        const item = e.target.closest ? e.target.closest('[data-recent-path]') : null;
        if (item) notesOpenFile(item.getAttribute('data-recent-path') || '');
      });
    }
    const notesImgBarEl = $('#notesImgBar');
    if (notesImgBarEl) {
      notesImgBarEl.addEventListener('mousedown', (e) => e.preventDefault());
      notesImgBarEl.addEventListener('click', (e) => {
        const w = e.target.closest ? e.target.closest('[data-img-width]') : null;
        if (w) { notesApplyImageAttr('width', w.getAttribute('data-img-width') || ''); return; }
        const a = e.target.closest ? e.target.closest('[data-img-align]') : null;
        if (a) { notesApplyImageAttr('align', a.getAttribute('data-img-align') || ''); return; }
        if (e.target.closest && e.target.closest('#btnNotesImgDelete')) notesDeleteSelectedImage();
      });
    }
    // 版本历史弹窗
    $('#btnNotesHistoryClose').addEventListener('click', notesCloseHistory);
    $('#btnNotesHistoryClose2').addEventListener('click', notesCloseHistory);
    $('#notesHistoryModal').addEventListener('click', (e) => { if (e.target === $('#notesHistoryModal')) notesCloseHistory(); });
    $('#notesHistoryList').addEventListener('click', (e) => {
      const restore = e.target.closest ? e.target.closest('[data-history-restore]') : null;
      if (restore) { e.preventDefault(); e.stopPropagation(); notesRestoreHistory(restore.getAttribute('data-history-restore') || ''); return; }
      const item = e.target.closest ? e.target.closest('[data-history-id]') : null;
      if (item) notesPreviewHistory(item.getAttribute('data-history-id') || '');
    });
    // 回收站弹窗
    $('#btnNotesTrashClose').addEventListener('click', notesCloseTrash);
    $('#btnNotesTrashCloseX').addEventListener('click', notesCloseTrash);
    $('#btnNotesTrashEmpty').addEventListener('click', notesEmptyTrash);
    $('#notesTrashModal').addEventListener('click', (e) => { if (e.target === $('#notesTrashModal')) notesCloseTrash(); });
    $('#notesTrashList').addEventListener('click', (e) => {
      const restore = e.target.closest ? e.target.closest('[data-trash-restore]') : null;
      if (restore) { e.preventDefault(); notesRestoreTrash(restore.getAttribute('data-trash-restore') || ''); return; }
      const purge = e.target.closest ? e.target.closest('[data-trash-purge]') : null;
      if (purge) { e.preventDefault(); notesPurgeTrash(purge.getAttribute('data-trash-purge') || ''); }
    });
    // 开发者信息弹窗（双击绿底 AI 图标）
    document.addEventListener('dblclick', (e) => {
      if (e.target && e.target.closest && e.target.closest('.brand-logo, .welcome-logo')) {
        e.preventDefault();
        showDeveloperInfo();
      }
    });
    $('#btnDevInfoClose').addEventListener('click', closeDeveloperInfo);
    $('#btnDevInfoOk').addEventListener('click', closeDeveloperInfo);
    $('#devInfoModal').addEventListener('click', (e) => { if (e.target === $('#devInfoModal')) closeDeveloperInfo(); });
    document.addEventListener('click', (e) => {
      if (!e.target.closest || !e.target.closest('#notesSizeWrap')) notesCloseSizeMenu();
    });
    const notesTreeEl = $('#notesTree');
    if (notesTreeEl) {
      notesTreeEl.addEventListener('click', (e) => {
        const grp = e.target.closest('.notes-tree-group');
        if (grp) {
          const d = grp.getAttribute('data-dir') || '';
          notesState.dir = d;
          if (notesState.collapsed[d]) delete notesState.collapsed[d];
          else notesState.collapsed[d] = true;
          notesRenderTree();
          return;
        }
        const note = e.target.closest('.notes-tree-note');
        if (note) notesOpenFile(note.getAttribute('data-path') || '');
      });
      notesTreeEl.addEventListener('contextmenu', (e) => {
        e.preventDefault();
        e.stopPropagation();
        const target = e.target.closest('.notes-tree-group, .notes-tree-note');
        if (target && target.classList.contains('notes-tree-group')) notesState.dir = target.getAttribute('data-dir') || '';
        notesTreeMenuAt(e.clientX, e.clientY, target);
      });
    }
    const notesEditorEl = $('#notesEditor');
    if (notesEditorEl) {
      notesEditorEl.addEventListener('input', notesHandleEditorInput);
      notesEditorEl.addEventListener('paste', notesHandlePaste);
      notesEditorEl.addEventListener('compositionstart', () => { notesState.composing = true; });
      notesEditorEl.addEventListener('compositionend', () => { notesState.composing = false; notesHandleEditorInput(); });
      notesEditorEl.addEventListener('click', (e) => {
        const linkEl = e.target && e.target.closest ? e.target.closest('a.notes-link') : null;
        if (linkEl) {
          e.preventDefault();
          e.stopPropagation();
          notesOpenUrl(linkEl.getAttribute('data-url') || linkEl.getAttribute('href') || linkEl.textContent || '');
          return;
        }
        // 刚输入或粘贴的网址第一次点击时先识别为链接，再直接打开
        if (!notesState.composing) {
          notesLinkifyEditor(false);
          try {
            const caret = document.caretRangeFromPoint ? document.caretRangeFromPoint(e.clientX, e.clientY) : null;
            const cn = caret && caret.startContainer;
            const anchor = cn && (cn.nodeType === 1 ? cn : cn.parentElement) && (cn.nodeType === 1 ? cn : cn.parentElement).closest ? (cn.nodeType === 1 ? cn : cn.parentElement).closest('a.notes-link') : null;
            if (anchor) {
              e.preventDefault();
              notesOpenUrl(anchor.getAttribute('data-url') || anchor.getAttribute('href') || anchor.textContent || '');
              return;
            }
          } catch (err) { /* ignore */ }
        }
        if (e.target && e.target.tagName && String(e.target.tagName).toLowerCase() === 'img') notesShowImageBar(e.target);
        else notesHideImageBar();
        notesUpdateToolbarState();
      });
      notesEditorEl.addEventListener('blur', () => { notesLinkifyEditor(false); });
      notesEditorEl.addEventListener('keyup', notesUpdateToolbarState);
      notesEditorEl.addEventListener('mouseup', notesUpdateToolbarState);
      notesEditorEl.addEventListener('contextmenu', (e) => {
        e.preventDefault();
        e.stopPropagation();
        notesCaptureRange();
        notesEditorContextMenuAt(e.clientX, e.clientY);
      });
      notesEditorEl.addEventListener('dragover', (e) => {
        if (!e.dataTransfer) return;
        const types = Array.from(e.dataTransfer.types || []);
        if (types.indexOf('Files') >= 0) {
          e.preventDefault();
          try { e.dataTransfer.dropEffect = 'copy'; } catch (err) { /* ignore */ }
        }
      });
      notesEditorEl.addEventListener('drop', (e) => {
        if (!e.dataTransfer) return;
        const files = Array.from(e.dataTransfer.files || []);
        if (!files.length) return;
        e.preventDefault();
        e.stopPropagation();
        let range = null;
        try {
          if (document.caretRangeFromPoint) range = document.caretRangeFromPoint(e.clientX, e.clientY);
        } catch (err) { range = null; }
        if (range && notesEditorEl.contains(range.startContainer)) {
          const sel = window.getSelection();
          if (sel) { sel.removeAllRanges(); sel.addRange(range); }
        }
        notesCaptureRange();
        const imageFiles = files.filter(notesIsImageFile);
        if (!imageFiles.length) { toast('仅支持拖入图片文件（PNG / JPG / GIF / WebP / BMP）', 2800); return; }
        notesInsertImageFiles(imageFiles, (count) => {
          if (count > 0) toast('已插入 ' + count + ' 张图片（最长边限制 ' + NOTES_MAX_IMAGE_SIDE + ' 像素）', 2400);
        });
      });
      notesEditorEl.addEventListener('keydown', (e) => {
        if ((e.ctrlKey || e.metaKey) && !e.altKey && (e.key === 'b' || e.key === 'B')) {
          e.preventDefault();
          e.stopPropagation();
          notesBold();
          return;
        }
        // v3.0.45：Ctrl+A 全选笔记正文（Ctrl+C / X / V / Z / Y 由浏览器 contenteditable 原生处理）
        if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && (e.key === 'a' || e.key === 'A')) {
          e.preventDefault();
          e.stopPropagation();
          notesCaptureRange();
          notesEditorSelectAll();
          notesUpdateToolbarState();
          return;
        }
        if ((e.ctrlKey || e.metaKey) && e.shiftKey && !e.altKey && (e.key === 'v' || e.key === 'V')) {
          e.preventDefault();
          e.stopPropagation();
          notesPastePlainText();
          return;
        }
        if (e.key === 'Tab' && !e.ctrlKey && !e.altKey && !e.metaKey) {
          const sel = window.getSelection();
          if (sel && sel.rangeCount && notesInPre(sel.getRangeAt(0).startContainer)) {
            e.preventDefault();
            notesCodeTab(!!e.shiftKey);
          }
        }
      });
      try { document.execCommand('defaultParagraphSeparator', false, 'p'); } catch (e) { /* ignore */ }
    }
    document.addEventListener('visibilitychange', () => {
      if (document.hidden && notesState.dirty && notesState.path && !notesState.saving) notesSave(true, true);
    });
    $('#btnNotesInputCancel').addEventListener('click', () => notesCloseInput(false));
    $('#btnNotesInputClose').addEventListener('click', () => notesCloseInput(false));
    $('#btnNotesInputOk').addEventListener('click', () => notesCloseInput(true));
    $('#notesInput').addEventListener('keydown', (e) => {
      if (e.key === 'Enter') { e.preventDefault(); e.stopPropagation(); notesCloseInput(true); }
      else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); notesCloseInput(false); }
    });
    $('#notesInputModal').addEventListener('click', (e) => { if (e.target === $('#notesInputModal')) notesCloseInput(false); });
    document.addEventListener('keydown', (e) => {
      if ((e.ctrlKey || e.metaKey) && !e.altKey && (e.key === 's' || e.key === 'S')) {
        const panel = $('#panelNotes');
        if (!panel || panel.classList.contains('hidden')) return;
        const inputModal = $('#notesInputModal');
        if (inputModal && !inputModal.classList.contains('hidden')) return;
        e.preventDefault();
        e.stopImmediatePropagation();
        notesSave(false);
      }
    }, true);
    // 远程命令确认（含「本次连接不再提示」）
    $('#btnRemoteCmdOk').addEventListener('click', () => finishRemoteCmd(true));
    $('#btnRemoteCmdCancel').addEventListener('click', () => finishRemoteCmd(false));
    $('#btnCloseRemoteCmdConfirm').addEventListener('click', () => finishRemoteCmd(false));
    // SSH 终端：左侧分组主机列表 / 工具栏 / 右键菜单 / 键盘与粘贴 / 尺寸自适应（主界面页签内嵌）
    $('#sshAuth').addEventListener('change', sshAuthChanged);
    $('#sshKeysHint').addEventListener('click', (e) => {
      const chip = e.target.closest('[data-key-idx]');
      if (!chip) return;
      const k = ssh.keys[Number(chip.dataset.keyIdx)];
      if (k) { $('#sshKeyPath').value = k.path || ''; $('#sshAuth').value = 'key'; sshAuthChanged(); }
    });
    const sshHostTreeEl = $('#sshHostTree');
    if (sshHostTreeEl) {
      sshHostTreeEl.addEventListener('click', (e) => {
        const grp = e.target.closest('[data-toggle]');
        if (grp) {
          const key = grp.getAttribute('data-toggle');
          if (ssh.collapsed[key]) delete ssh.collapsed[key];
          else ssh.collapsed[key] = true;
          sshRenderHostTree();
          return;
        }
        const host = e.target.closest('[data-node]');
        if (!host) return;
        const node = ssh.treeInfo[host.getAttribute('data-node') || ''];
        if (node && (node.kind === 'saved' || node.kind === 'config')) sshConnectHost(node.item, node.kind);
      });
      sshHostTreeEl.addEventListener('contextmenu', (e) => {
        e.preventDefault();
        const host = e.target.closest('[data-node]');
        const grp = e.target.closest('[data-toggle]');
        const iid = host ? (host.getAttribute('data-node') || '') : (grp ? (grp.getAttribute('data-toggle') || '') : '');
        sshShowHostMenuAt(e.clientX, e.clientY, iid);
      });
    }
    $('#btnSshToggleSide').addEventListener('click', sshToggleSide);
    // v3.0.50：工具栏移除「清屏」「重连」「断开」按钮（清屏保留在终端右键菜单；切换主机或在终端输入 exit 即可断开）
    $('#btnSshExport').addEventListener('click', sshExportOutput);
    $('#btnSshUpload').addEventListener('click', sshPickUpload);
    $('#btnSshDownload').addEventListener('click', sshPickDownload);
    const sshCancelBtn = $('#btnSshCancelTransfer');
    if (sshCancelBtn) sshCancelBtn.addEventListener('click', sshCancelActiveTransfer);
    const sshResumeBtn = $('#btnSshResumeTransfer');
    if (sshResumeBtn) sshResumeBtn.addEventListener('click', sshResumeTransfer);
    const sshUploadInputEl = $('#sshUploadInput');
    if (sshUploadInputEl) sshUploadInputEl.addEventListener('change', () => { sshUploadPicked(sshUploadInputEl); });
    // AI 助手
    $('#btnSshAiRun').addEventListener('click', sshAiRun);
    $('#btnSshAiStop').addEventListener('click', sshAiStop);
    $('#btnSshAiExport').addEventListener('click', sshAiExport);
    sshAiBindSplitter();
    $('#sshAiInput').addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); sshAiRun(); } });
    // 设置弹窗
    $('#btnSshSettings').addEventListener('click', openSshSettings);
    $('#btnCloseSshSettings').addEventListener('click', closeSshSettings);
    $('#btnCancelSshSettings').addEventListener('click', closeSshSettings);
    $('#btnSaveSshSettings').addEventListener('click', saveSshSettings);
    $('#btnSshOpenLogDir').addEventListener('click', openSshLogDir);
    $('#sshSettingsModal').addEventListener('click', (e) => { if (e.target === $('#sshSettingsModal')) closeSshSettings(); });
    // 主机管理弹窗
    $('#btnSshHosts').addEventListener('click', sshHostsOpen);
    $('#btnCloseSshHosts').addEventListener('click', sshHostsClose);
    $('#sshHostsModal').addEventListener('click', (e) => { if (e.target === $('#sshHostsModal')) sshHostsClose(); });
    $('#btnSshHostNew').addEventListener('click', () => { sshHostFormFill(null); try { $('#sshHostName').focus(); } catch (e) { /* ignore */ } });
    $('#btnSshHostDelete').addEventListener('click', sshHostDeleteSelected);
    $('#btnSshHostSave').addEventListener('click', () => sshHostSave(false));
    $('#btnSshHostConnect').addEventListener('click', () => sshHostSave(true));
    $('#sshHostAuth').addEventListener('change', sshHostAuthChanged);
    $('#sshHostsList').addEventListener('click', (e) => {
      const itemEl = e.target.closest('.ssh-host-item');
      if (!itemEl) return;
      const item = (ssh.saved || []).find((c) => c.id === itemEl.getAttribute('data-id'));
      if (!item) return;
      const actBtn = e.target.closest('[data-host-act]');
      const act = actBtn ? actBtn.getAttribute('data-host-act') : 'edit';
      if (act === 'connect') sshHostConnectItem(item);
      else sshHostFormFill(item);
    });
    // 密码 / 分组输入 / 删除确认弹窗
    $('#btnSshPwdCancel').addEventListener('click', () => sshClosePassword(false));
    $('#btnSshPwdOk').addEventListener('click', () => sshClosePassword(true));
    $('#sshPwdInput').addEventListener('keydown', (e) => {
      if (e.key === 'Enter') { e.preventDefault(); sshClosePassword(true); }
      else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); sshClosePassword(false); }
    });
    $('#sshPwdModal').addEventListener('click', (e) => { if (e.target === $('#sshPwdModal')) sshClosePassword(false); });
    $('#btnSshTextCancel').addEventListener('click', () => sshCloseText(false));
    $('#btnSshTextOk').addEventListener('click', () => sshCloseText(true));
    $('#sshTextInput').addEventListener('keydown', (e) => {
      if (e.key === 'Enter') { e.preventDefault(); sshCloseText(true); }
      else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); sshCloseText(false); }
    });
    $('#sshTextModal').addEventListener('click', (e) => { if (e.target === $('#sshTextModal')) sshCloseText(false); });
    $('#btnSshConfirmCancel').addEventListener('click', () => sshCloseConfirm(false));
    $('#btnSshConfirmOk').addEventListener('click', () => sshCloseConfirm(true));
    $('#sshConfirmModal').addEventListener('click', (e) => { if (e.target === $('#sshConfirmModal')) sshCloseConfirm(false); });
    // 右键菜单（终端 / 主机列表）：点击空白或按 Esc 关闭
    document.addEventListener('click', (e) => {
      if (!e.target.closest || !e.target.closest('.ssh-ctx-menu')) sshHideMenus();
    });
    document.addEventListener('contextmenu', (e) => {
      if (!e.target || !e.target.closest) return;
      if (e.target.closest('#sshScreen')) {
        e.preventDefault();
        sshShowTermMenuAt(e.clientX, e.clientY);
      } else if (!e.target.closest('#sshHostTree') && !e.target.closest('.ssh-ctx-menu')) {
        sshHideMenus();
      }
    });
    document.addEventListener('keydown', (e) => {
      if (e.key !== 'Escape') return;
      const toolEditModal = $('#toolEditModal');
      if (toolEditModal && !toolEditModal.classList.contains('hidden')) {
        e.preventDefault(); e.stopImmediatePropagation(); toolsEditClose(); return;
      }
      const notesInput = $('#notesInputModal');
      if (notesInput && !notesInput.classList.contains('hidden')) {
        e.preventDefault(); e.stopImmediatePropagation(); notesCloseInput(false); return;
      }
      const notesMenu = $('#notesMenu');
      if (notesMenu && !notesMenu.classList.contains('hidden')) {
        e.preventDefault(); e.stopImmediatePropagation(); sshHideMenus(); return;
      }
      const notesHistory = $('#notesHistoryModal');
      if (notesHistory && !notesHistory.classList.contains('hidden')) {
        e.preventDefault(); e.stopImmediatePropagation(); notesCloseHistory(); return;
      }
      const notesTrashModal = $('#notesTrashModal');
      if (notesTrashModal && !notesTrashModal.classList.contains('hidden')) {
        e.preventDefault(); e.stopImmediatePropagation(); notesCloseTrash(); return;
      }
      const sshPanel = $('#panelSsh');
      if (!sshPanel || sshPanel.classList.contains('hidden')) return;
      const menuOpen = ['#sshTermMenu', '#sshHostMenu'].some((sel) => {
        const m = $(sel);
        return m && !m.classList.contains('hidden');
      });
      const overlayOpen = !!(menuOpen || ssh.pwdResolve || ssh.textResolve || ssh.confirmResolve ||
        !$('#sshHostsModal').classList.contains('hidden') || !$('#sshSettingsModal').classList.contains('hidden'));
      if (!overlayOpen) return; // 无浮层时不拦截 Esc（保持当前 SSH 页签与会话）
      e.preventDefault();
      e.stopImmediatePropagation();
      sshHideMenus();
      if (ssh.pwdResolve) { sshClosePassword(false); return; }
      if (ssh.textResolve) { sshCloseText(false); return; }
      if (ssh.confirmResolve) { sshCloseConfirm(false); return; }
      if (!$('#sshHostsModal').classList.contains('hidden')) { sshHostsClose(); return; }
      if (!$('#sshSettingsModal').classList.contains('hidden')) closeSshSettings();
    });
    // 选中复制：Ctrl+C 复制终端内选中文本；选区存在时暂停重绘，选区清除后自动刷新
    document.addEventListener('keydown', sshKeyCopyEvent);
    document.addEventListener('keydown', sshDocKeyDown);
    document.addEventListener('selectionchange', sshOnSelectionChange);
    document.addEventListener('paste', sshDocPaste);
    const sshScreenEl = $('#sshScreen');
    if (sshScreenEl) {
      sshScreenEl.addEventListener('click', () => {
        // 鼠标拖选文本后不抢焦点，保持选中状态；普通单击才聚焦终端输入
        if (sshSelectionText()) return;
        sshFocusInput();
      });
      bindScrollFollow(sshScreenEl, 24);
      sshScreenEl.addEventListener('scroll', () => {
        // 统一跟随控制器：上滚 / 拖动滚动条后暂停自动贴底，回到底部时自动恢复
        ssh.follow = scrollFollowPinned(sshScreenEl) && scrollAtBottom(sshScreenEl, 24);
      }, { passive: true });
      // v3.0.50：把本地文件拖入终端画面直接上传到当前 SSH 主机家目录
      const sshDropAllowed = (e) => {
        const dt = e.dataTransfer;
        if (!dt) return false;
        try {
          if (dt.types && Array.prototype.indexOf.call(dt.types, 'Files') >= 0) return true;
        } catch (e2) { /* ignore */ }
        return !!(dt.files && dt.files.length);
      };
      sshScreenEl.addEventListener('dragenter', (e) => {
        if (!sshDropAllowed(e)) return;
        e.preventDefault();
        sshScreenEl.classList.add('dragover');
      });
      sshScreenEl.addEventListener('dragover', (e) => {
        if (!sshDropAllowed(e)) return;
        e.preventDefault();
        try { e.dataTransfer.dropEffect = 'copy'; } catch (e2) { /* ignore */ }
        sshScreenEl.classList.add('dragover');
      });
      sshScreenEl.addEventListener('dragleave', (e) => {
        if (e.relatedTarget && sshScreenEl.contains(e.relatedTarget)) return;
        sshScreenEl.classList.remove('dragover');
      });
      sshScreenEl.addEventListener('drop', (e) => {
        sshScreenEl.classList.remove('dragover');
        const dt = e.dataTransfer;
        if (!dt) return;
        const files = Array.from(dt.files || []);
        if (!files.length) return;
        e.preventDefault();
        sshUploadDropped(files);
      });
      if (window.ResizeObserver) {
        try {
          const ro = new ResizeObserver(() => {
            if ($('#panelSsh') && !$('#panelSsh').classList.contains('hidden')) sshScheduleResize();
          });
          ro.observe(sshScreenEl);
        } catch (e) { /* ignore */ }
      }
    }
    const sshInputEl = $('#sshInput');
    if (sshInputEl) {
      sshInputEl.addEventListener('keydown', sshOnKeyDown);
      sshInputEl.addEventListener('input', sshOnInput);
      sshInputEl.addEventListener('compositionstart', () => { ssh.composing = true; });
      sshInputEl.addEventListener('compositionend', () => { ssh.composing = false; sshOnInput(); });
      sshInputEl.addEventListener('focus', () => { if (sshScreenEl) sshScreenEl.classList.add('focused'); });
      sshInputEl.addEventListener('blur', () => { if (sshScreenEl) sshScreenEl.classList.remove('focused'); });
    }
    window.addEventListener('resize', () => {
      if ($('#panelSsh') && !$('#panelSsh').classList.contains('hidden')) sshScheduleResize();
    });
    $('#reportSession').addEventListener('click', () => downloadReport('session'));
    $('#reportCurrent').addEventListener('click', () => downloadReport('current'));
    $('#reportAll').addEventListener('click', () => downloadReport('all'));
    $('#reportRange').addEventListener('change', refreshReportSummary);
    $('#closeReportModal').addEventListener('click', () => $('#reportModal').classList.add('hidden'));
    $('#btnClearReportModal').addEventListener('click', () => clearReportRecords('all', true));
    $('#btnClearReportCurrent').addEventListener('click', () => clearReportRecords('current', true));
    $('#btnClearReport').addEventListener('click', () => clearReportRecords('all', false));
    $('#btnMaintAudit').addEventListener('click', openAuditModal);
    $('#btnCloseAudit').addEventListener('click', closeAuditModal);
    $('#btnCloseAudit2').addEventListener('click', closeAuditModal);
    $('#btnAuditRefresh').addEventListener('click', () => resetAuditAndRefresh());
    $('#btnAuditMore').addEventListener('click', () => { if (state.auditHasMore) refreshAudit(true); });
    $('#btnAuditExport').addEventListener('click', exportAuditCsv);
    $('#btnAuditClear').addEventListener('click', clearAuditLog);
    $('#auditEvent').addEventListener('change', () => resetAuditAndRefresh());
    $('#auditDevice').addEventListener('change', () => resetAuditAndRefresh());
    $('#auditRange').addEventListener('change', () => resetAuditAndRefresh());
    $('#auditAuto').addEventListener('change', syncAuditAutoTimer);
    $('#auditModal').addEventListener('click', (e) => { if (e.target === $('#auditModal')) closeAuditModal(); });
    $('#btnExit').addEventListener('click', exitApp);
    $('#btnSettings').addEventListener('click', openSettings);
    $('#btnClear').addEventListener('click', clearChat);
    $('#btnReport').addEventListener('click', openReportModal);
    $('#btnFixes').addEventListener('click', toggleRightPanel);
    $('#btnCloseRP').addEventListener('click', () => setRightPanel(true));
    $('#btnRefreshFixes').addEventListener('click', () => refreshFixes(true));

    // 连接其他电脑 / 获取协助脚本
    $('#btnConnectColleague').addEventListener('click', openConnectModal);
    $('#btnAgentScript').addEventListener('click', openConnectModal);
    $('#btnCloseConnect').addEventListener('click', closeConnectModal);
    $('#btnCancelConnect').addEventListener('click', closeConnectModal);
    $('#connectModal').addEventListener('click', (e) => { if (e.target === $('#connectModal')) closeConnectModal(); });
    $('#btnDoConnect').addEventListener('click', doConnect);
    $('#btnDownloadAgent').addEventListener('click', downloadAgentZip);
    ['connAddr', 'connCode'].forEach((id) => {
      const el = document.getElementById(id);
      el.addEventListener('paste', handleConnPaste);
      el.addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); doConnect(); } });
    });
    $('#connName').addEventListener('keydown', (e) => { if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); doConnect(); } });
    $('#deviceList').addEventListener('click', onDeviceListClick);
    // 设备搜索 / 分组筛选 / 分组管理
    $('#deviceSearch').addEventListener('input', (e) => {
      state.deviceSearch = e.target.value || '';
      renderDevices();
    });
    $('#deviceGroupFilter').addEventListener('change', (e) => {
      state.deviceGroupFilter = e.target.value;
      renderDevices();
    });
    $('#btnManageGroups').addEventListener('click', () => openGroupModal(''));
    $('#btnCloseGroups').addEventListener('click', closeGroupModal);
    $('#btnCloseGroups2').addEventListener('click', closeGroupModal);
    $('#groupModal').addEventListener('click', (e) => { if (e.target === $('#groupModal')) closeGroupModal(); });
    $('#btnCreateGroup').addEventListener('click', submitGroupForm);
    $('#btnCancelGroupRename').addEventListener('click', resetGroupRename);
    $('#groupNewName').addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); submitGroupForm(); }
    });
    $('#groupList').addEventListener('click', onGroupListClick);
  const topStateEl = $('#topState');
  if (topStateEl) {
    topStateEl.addEventListener('click', () => {
      const d = activeDevice();
      if (d && (d.disconnected || d.online === false)) reconnectDevice(d.id);
    });
  }

    // 右栏 tabs 与操作
    $$('#rpTabs .rp-tab').forEach((b) => b.addEventListener('click', () => switchRpTab(b.dataset.rp)));
    $('#rpFixes').addEventListener('click', onRightPanelClick);
    $('#rpOps').addEventListener('click', onRightPanelClick);
    $('#rpOps').addEventListener('input', (e) => {
      if (e.target && e.target.id === 'opsSearch') state.opsQuery = e.target.value;
    });
    $('#rpOps').addEventListener('change', (e) => {
      if (e.target && e.target.id === 'opsStatus') {
        state.opsStatus = e.target.value;
        renderOpsPanel();
      }
    });
    $('#rpOps').addEventListener('keydown', (e) => {
      if (e.target && e.target.id === 'opsSearch' && e.key === 'Enter' && !e.isComposing) {
        e.preventDefault();
        state.opsQuery = e.target.value;
        renderOpsPanel();
      }
    });

    // 命令行
    $('#cmdRun').addEventListener('click', runCommand);
    $('#cmdStop').addEventListener('click', stopCommand);
    $('#cmdCopy').addEventListener('click', cmdCopyOutput);
    $('#cmdSave').addEventListener('click', cmdSaveOutput);
    $('#cmdClear').addEventListener('click', cmdClearOutput);
    $('#cmdInput').addEventListener('keydown', (e) => {
      if (e.isComposing) return;
      if (e.key === 'Enter') { e.preventDefault(); runCommand(); }
      else if (e.key === 'ArrowUp') { e.preventDefault(); cmdHistoryStep(-1); }
      else if (e.key === 'ArrowDown') { e.preventDefault(); cmdHistoryStep(1); }
    });

    // 设置弹窗
    $('#btnCloseSettings').addEventListener('click', closeSettings);
    $('#btnCancelSettings').addEventListener('click', closeSettings);
    $('#btnSaveSettings').addEventListener('click', saveSettings);
    $('#btnTestLLM').addEventListener('click', testLLM);
  $('#btnOpenMaintenance').addEventListener('click', openMaintenance);
  $('#btnCloseMaintenance').addEventListener('click', closeMaintenance);
  $('#btnCloseMaintenance2').addEventListener('click', closeMaintenance);
  $('#maintenanceModal').addEventListener('click', (e) => { if (e.target === $('#maintenanceModal')) closeMaintenance(); });
  $('#btnOpenDataDir').addEventListener('click', openDataDir);
  $('#btnMaintBackups').addEventListener('click', openDataBackups);
  $('#btnCloseDataBackup').addEventListener('click', closeDataBackups);
  $('#btnCloseDataBackup2').addEventListener('click', closeDataBackups);
  $('#dataBackupModal').addEventListener('click', (e) => { if (e.target === $('#dataBackupModal')) closeDataBackups(); });
  $('#btnDataBackupRefresh').addEventListener('click', () => { refreshDataBackups().catch((e) => toast('刷新数据备份列表失败：' + (e.message || e), 3000)); });
  $('#btnDataBackupCreate').addEventListener('click', createDataBackup);
  $('#btnDataBackupRestore').addEventListener('click', restoreSelectedDataBackup);
  $('#btnDataBackupAutoSave').addEventListener('click', saveDataBackupPolicy);
  $('#btnDataBackupExport').addEventListener('click', exportSelectedDataBackup);
  $('#btnDataBackupDelete').addEventListener('click', deleteSelectedDataBackup);
  $('#btnDataBackupImport').addEventListener('click', () => { const f = $('#dataBackupFile'); if (f) { f.value = ''; f.click(); } });
  $('#dataBackupFile').addEventListener('change', (e) => {
    const f = e.target && e.target.files && e.target.files[0];
    if (f) importDataBackupsFromFile(f);
  });
  $('#dataBackupSearch').addEventListener('input', renderDataBackups);
  $('#dataBackupFilter').addEventListener('change', renderDataBackups);
  $('#dataBackupList').addEventListener('click', (e) => {
    const item = e.target.closest('[data-backup]');
    if (!item) return;
    backupState.selected = String(item.dataset.backup || '');
    renderDataBackups();
  });
  $('#btnAuditAnchor').addEventListener('click', exportAuditAnchor);
  $('#auditAllowV2').addEventListener('change', toggleAuditAllowV2);
  $('#btnClosePalette').addEventListener('click', closePalette);
  $('#commandPaletteModal').addEventListener('click', (e) => { if (e.target === $('#commandPaletteModal')) closePalette(); });
  $('#paletteInput').addEventListener('input', () => {
    if (paletteState.timer) clearTimeout(paletteState.timer);
    paletteState.timer = setTimeout(() => { paletteState.timer = 0; paletteSearch(); }, 160);
  });
  $('#paletteInput').addEventListener('keydown', (e) => {
    if (e.isComposing) return;
    if (e.key === 'ArrowDown') { e.preventDefault(); paletteMove(1); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); paletteMove(-1); }
    else if (e.key === 'Enter') { e.preventDefault(); paletteActivate(); }
    else if (e.key === 'Escape') { e.preventDefault(); closePalette(); }
  });
  $('#paletteResults').addEventListener('click', (e) => {
    const item = e.target.closest('.palette-item');
    if (!item) return;
    const idx = parseInt(item.dataset.idx || '-1', 10);
    if (idx >= 0 && idx < paletteState.items.length) paletteRun(paletteState.items[idx]);
  });
  $('#paletteResults').addEventListener('mousemove', (e) => {
    const item = e.target.closest('.palette-item');
    if (!item) return;
    const idx = parseInt(item.dataset.idx || '-1', 10);
    if (idx >= 0 && idx !== paletteState.active) { paletteState.active = idx; paletteHighlight(); }
  });
  document.addEventListener('keydown', (e) => {
    if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && String(e.key || '').toLowerCase() === 'k') {
      if (e.isComposing) return;
      const tag = String((document.activeElement && document.activeElement.tagName) || '').toUpperCase();
      const editing = tag === 'INPUT' || tag === 'TEXTAREA' || (document.activeElement && document.activeElement.isContentEditable);
      if (editing && !paletteOpen()) return;  // 编辑文本时不抢占 Ctrl+K
      e.preventDefault();
      if (paletteOpen()) closePalette(); else openPalette();
    }
  });
  $('#btnSavePolicy').addEventListener('click', saveMaintenancePolicy);
  $$('#maintenanceModal .maint-clean').forEach((b) => {
    b.addEventListener('click', () => {
      const targets = String(b.dataset.targets || '').split(',').filter(Boolean);
      if (targets.length) runMaintenanceCleanup(targets);
    });
  });
    $('#cfgModelSelect').addEventListener('change', onSettingsModelSelected);
    $('#btnAddModel').addEventListener('click', addSettingsModel);
    $('#btnDeleteModel').addEventListener('click', deleteSettingsModel);
    $('#settingsModal').addEventListener('click', (e) => { if (e.target === $('#settingsModal')) closeSettings(); });
    document.addEventListener('keydown', (e) => {
      if (e.key !== 'Escape') return;
      if (!$('#remoteCmdConfirmModal').classList.contains('hidden')) { finishRemoteCmd(false); return; }
      closeModelMenu();
      // v3.0.51：按弹窗叠加顺序从最上层开始关闭（命令面板 → 远程审计 → 数据备份 → 数据维护 → 模型设置）
      if (paletteOpen()) { closePalette(); return; }
      if (!$('#auditModal').classList.contains('hidden')) { closeAuditModal(); return; }
      if (!$('#dataBackupModal').classList.contains('hidden')) { closeDataBackups(); return; }
      if (!$('#maintenanceModal').classList.contains('hidden')) { closeMaintenance(); return; }
      if (!$('#settingsModal').classList.contains('hidden')) { closeSettings(); return; }
      if (!$('#connectModal').classList.contains('hidden')) closeConnectModal();
      if (!$('#groupModal').classList.contains('hidden')) closeGroupModal();
      if (!$('#imagePreview').classList.contains('hidden')) closeImagePreview();
      if (!$('#devInfoModal').classList.contains('hidden')) closeDeveloperInfo();
      themeMenuClose();
      notesManageMenuClose();
      notesCloseSizeMenu();
      $('#reportModal').classList.add('hidden');
    });
  }

  /* ============================================================
     全局搜索 / 命令面板（Ctrl+K，v3.0.58 第 7 项）
     聚合搜索：笔记 / 设备 / 操作记录 / 常用工具
     ============================================================ */
  const paletteState = { items: [], active: -1, seq: 0, timer: 0 };

  function paletteOpen() {
    const m = $('#commandPaletteModal');
    return !!m && !m.classList.contains('hidden');
  }

  function openPalette() {
    const m = $('#commandPaletteModal');
    if (!m) return;
    m.classList.remove('hidden');
    paletteState.items = [];
    paletteState.active = -1;
    const input = $('#paletteInput');
    if (input) { input.value = ''; setTimeout(() => { try { input.focus(); } catch (e) { /* ignore */ } }, 10); }
    renderPalette(null, '');
  }

  function closePalette() {
    const m = $('#commandPaletteModal');
    if (m) m.classList.add('hidden');
    if (paletteState.timer) { clearTimeout(paletteState.timer); paletteState.timer = 0; }
  }

  function renderPalette(groups, query) {
    const box = $('#paletteResults');
    if (!box) return;
    const q = String(query || '').trim();
    if (!q) {
      paletteState.items = [];
      paletteState.active = -1;
      box.innerHTML = '<div class="palette-empty">输入关键词，同时搜索 <b>笔记</b>、<b>设备</b>、<b>操作记录</b> 与 <b>常用工具</b>。<br>' +
        '快捷键：<b>↑ ↓</b> 选择 · <b>Enter</b> 打开 · <b>Esc</b> 关闭 · <b>Ctrl+K</b> 打开 / 关闭本面板</div>';
      return;
    }
    const list = Array.isArray(groups) ? groups : [];
    paletteState.items = [];
    const html = [];
    list.forEach((g) => {
      const items = (g && Array.isArray(g.items)) ? g.items : [];
      if (!items.length) return;
      html.push('<div class="palette-group"><div class="palette-group-title">' + esc(g.label || g.kind || '') +
        '<span>' + (g.total > items.length ? '共 ' + g.total + ' 条，显示前 ' + items.length + ' 条' : '') + '</span></div>');
      items.forEach((it) => {
        const idx = paletteState.items.length;
        paletteState.items.push(it);
        html.push('<button type="button" class="palette-item" data-idx="' + idx + '">' +
          '<span class="palette-title">' + esc(it.title || '') + '</span>' +
          (it.subtitle ? '<span class="palette-sub">' + esc(it.subtitle) + '</span>' : '') +
          (it.detail ? '<span class="palette-detail">' + esc(it.detail) + '</span>' : '') + '</button>');
      });
      html.push('</div>');
    });
    if (!html.length) {
      box.innerHTML = '<div class="palette-empty">没有找到与「' + esc(q) + '」匹配的笔记、设备、操作记录或常用工具。</div>';
      return;
    }
    box.innerHTML = html.join('');
    paletteState.active = 0;
    paletteHighlight();
  }

  function paletteHighlight() {
    const box = $('#paletteResults');
    if (!box) return;
    const nodes = box.querySelectorAll('.palette-item');
    nodes.forEach((el, i) => {
      const on = i === paletteState.active;
      el.classList.toggle('selected', on);
      if (on) { try { el.scrollIntoView({ block: 'nearest' }); } catch (e) { /* ignore */ } }
    });
  }

  function paletteMove(delta) {
    const n = paletteState.items.length;
    if (!n) return;
    paletteState.active = (paletteState.active + delta + n) % n;
    paletteHighlight();
  }

  function paletteSearch() {
    const input = $('#paletteInput');
    const q = input ? String(input.value || '').trim() : '';
    const seq = ++paletteState.seq;
    if (!q) { renderPalette(null, ''); return; }
    api('/api/search?q=' + encodeURIComponent(q) + '&limit=8').then((r) => {
      if (seq !== paletteState.seq || !paletteOpen()) return;
      renderPalette((r && r.groups) || [], q);
    }).catch((e) => {
      if (seq !== paletteState.seq) return;
      const box = $('#paletteResults');
      if (box) box.innerHTML = '<div class="palette-empty">搜索失败：' + esc(e.message || e) + '</div>';
    });
  }

  function paletteRun(item) {
    if (!item) return;
    const kind = String(item.kind || '');
    if (kind === 'note') {
      closePalette();
      switchTab('notes');
      notesOpenFile(item.path || item.id);
    } else if (kind === 'device') {
      closePalette();
      setActiveDevice(item.id || 'local', { reload: true });
    } else if (kind === 'fix') {
      closePalette();
      openRightPanel();
      switchRpTab('ops');
      state.opsQuery = '';
      state.opsStatus = 'all';
      renderOpsPanel();
      const target = Array.from(document.querySelectorAll('#rpOps .op-card')).find((el) => el.dataset.id === item.id);
      if (target) {
        try { target.scrollIntoView({ block: 'center' }); } catch (e) { /* ignore */ }
        target.classList.add('palette-target');
        setTimeout(() => { try { target.classList.remove('palette-target'); } catch (e) { /* ignore */ } }, 1600);
      }
    } else if (kind === 'tool') {
      closePalette();
      switchTab('tools');
      toolsLaunch(item.id);
    }
  }

  function paletteActivate() {
    if (paletteState.active < 0 || paletteState.active >= paletteState.items.length) return;
    paletteRun(paletteState.items[paletteState.active]);
  }

  /* ============================================================
     初始化
     ============================================================ */
  async function init() {
    try { themeApply(localStorage.getItem('itexe_theme') || 'default', false); } catch (e) { themeApply('default', false); }
    try { densityApply(localStorage.getItem('itexe_density') || 'comfortable', false); } catch (e) { densityApply('comfortable', false); }
    bindEvents();
    renderWelcome();
    try {
      const [st, cfg, mods, prefs] = await Promise.all([api('/api/status'), api('/api/config'), api('/api/checks'), api('/api/ui-state')]);
      applyStatus(st);
      applyConfig(cfg);
      state.modules = (mods && mods.modules) || [];
      state.prefs = prefs || {};
      state.checkCollapsed = !!state.prefs.check_collapsed;
      renderCheckList();
      themeApply(state.prefs.theme || localStorage.getItem('itexe_theme') || 'default', false);
      densityApply(state.prefs.density || localStorage.getItem('itexe_density') || 'comfortable', false);
      try { notesSetSideCollapsed(localStorage.getItem('itexe_notes_side_collapsed') === '1'); } catch (e) { notesSetSideCollapsed(false); }
      state.cmdHistory = Array.isArray(state.prefs.cmd_history)
        ? state.prefs.cmd_history.filter((x) => typeof x === 'string' && x.trim()).slice(-50) : [];
      state.cmdHistPos = state.cmdHistory.length;
      state.activeDeviceId = state.prefs.active_device || localStorage.getItem('itexe_active_device') || 'local';
      state.hideThinking = !!state.prefs.hide_thinking;
      $('#hideThinking').checked = state.hideThinking;
      document.body.classList.toggle('hide-thinking-active', state.hideThinking);
      for (const side of ['left', 'right']) {
        const width = state.prefs[side + '_width'];
        if (Number.isInteger(width) && width >= 210 && width <= 540) document.documentElement.style.setProperty('--' + side + '-width', width + 'px');
      }
      setLeftPanel(!!state.prefs.left_closed, false);
      setRightPanel(!!state.prefs.right_closed || window.innerWidth < 1140, false);
    } catch (e) {
      toast('初始化失败：' + (e.message || e), 5000);
    }
    // Render saved device data before waiting for any remote network probes.
    await Promise.all([refreshDevices(false), refreshFixes(true)]);
    loadCheckSummary();
    try {
      const [, recovery] = await Promise.all([
        loadChatHistory(activeDeviceIdForApi()),
        api('/api/recovery').catch(() => null),
      ]);
      if (recovery && Array.isArray(recovery.notes) && recovery.notes.length) {
        showRecoveryNotices(recovery.notes);
      }
    } catch (e) { /* ignore startup restore errors */ }
    nativePost('ready');
    refreshDevices(true);
    setInterval(() => { if (!document.hidden) refreshFixes(); }, 2500);
    setInterval(() => { if (!document.hidden && state.devices.length && !state.deviceRefreshing) refreshDevices(true); }, 5000);
    document.addEventListener('visibilitychange', () => {
      if (!document.hidden) { refreshFixes(); refreshDevices(true); }
    });
    autoResize();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
