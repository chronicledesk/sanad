const app = document.getElementById('app');
const topbar = document.getElementById("top");
let me = null;

const api = async (p, o = {}) => {
  const r = await fetch(p, { credentials: 'same-origin', ...o });
  const d = await r.json().catch(() => null);
  if (!r.ok) throw new Error((d && (d.error || d.reason)) || ('خطأ ' + r.status));
  return d;
};
const post = (p, b) => api(p, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(b || {}) });
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const when = (iso) => {
  if (!iso) return '';
  const t = /[zZ]|[+-]\d\d:?\d\d$/.test(iso) ? iso : iso + 'Z';
  const d = new Date(t);
  if (isNaN(d)) return '';
  return d.toLocaleString('ar-EG', { day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit' });
};
const lines = (s) => esc(s).split('\n').map(l => l.trim()).filter(Boolean).map(l => `<p>${l}</p>`).join('');

function drawTop() {
  topbar.innerHTML = me
    ? `<span class="chip">${esc(me.name)}</span>
       <button class="ghost" id="out" style="margin-inline-start:8px;font-size:13px;padding:6px 12px">خروج</button>`
    : '';
  const out = document.getElementById('out');
  if (out) out.onclick = async () => {
    // the server deletes the session row; the screen only follows it
    try { await post('/api/logout'); } catch (e) {}
    me = null;
    drawTop();
    auth();
  };
}

// one control in one place: the way back, with every level on it and each one tappable
const crumb = (parts) => `<div class="row" style="gap:6px;margin-bottom:10px;font-size:13px">${
  parts.map((p, i) => i === parts.length - 1
    ? `<span class="muted">${esc(p.label)}</span>`
    : `<button class="ghost" style="font-size:13px;padding:5px 10px" onclick="${p.go}">${esc(p.label)}</button><span class="muted">›</span>`
  ).join('')}</div>`;

async function boot() {
  me = (await api('/api/me')).student;
  drawTop();
  if (!me) return auth();
  home();
}

function auth() {
  app.innerHTML = `
  <div class="card">
    <h1>ادخل أو اعمل حساب</h1>
    <p class="muted">مجاني، من غير كارت. ارفع كتابك الإنجليزي، وافهم كل صفحة بالمصري.</p>
    <div style="margin-top:12px"><input id="em" type="email" placeholder="الإيميل"></div>
    <div style="margin-top:8px"><input id="pw" type="password" placeholder="كلمة السر"></div>
    <div class="row" style="margin-top:12px">
      <button id="in">دخول</button>
      <button class="ghost" id="up">حساب جديد</button>
    </div>
    <div class="tiny" id="err" style="margin-top:8px"></div>
  </div>`;
  const go = async (signup) => {
    try {
      const body = { email: em.value.trim(), password: pw.value };
      await post(signup ? '/api/signup' : '/api/login', body);
      await boot();
    } catch (e) { document.getElementById('err').textContent = e.message; }
  };
  document.getElementById('in').onclick = () => go(false);
  document.getElementById('up').onclick = () => go(true);
}

async function books() {
  const d = await api('/api/books');
  app.innerHTML = `
  <div class="card">
    <h1>كتبك</h1>
    <p class="muted">الكتاب الإنجليزي بتاعك، وكل صفحة تشرحها مرة واحدة تفضل لكل الطلبة اللي عندهم نفس الكتاب.</p>
    <div class="row" style="margin-top:12px">
      <span class="fil"><input type="file" id="f" accept="application/pdf">
        <label for="f">اختار ملف PDF</label><span class="fname" id="fName"></span></span>
      <button id="send">ارفع الكتاب</button>
    </div>
    <div class="tiny" id="upMsg" style="margin-top:8px">أقصى حجم ٦٠ ميجا، PDF فقط في النسخة دي.</div>
  </div>
  <div class="card">
    ${d.books.length ? d.books.map(b => `
      <div class="row" style="justify-content:space-between;border-bottom:1px solid #eef1ee;padding:8px 0">
        <div><b>${esc(b.title)}</b><div class="tiny">${b.pages} صفحة · ${b.explained} صفحة مشروحة</div></div>
        <button class="ghost" onclick="openBook('${b.sha}')">افتح</button>
      </div>`).join('') : '<p class="muted">لسه مفيش كتب. ارفع أول كتاب.</p>'}
  </div>`;
  document.getElementById('f').onchange = (ev) => {
    const f = ev.target.files[0];
    document.getElementById('fName').textContent = f ? f.name : '';
  };
  document.getElementById('send').onclick = async () => {
    const f = document.getElementById('f').files[0];
    if (!f) return;
    const msg = document.getElementById('upMsg');
    msg.textContent = 'بنرفع الكتاب ونقرا صفحاته…';
    const fd = new FormData();
    fd.append('file', f);
    try {
      const r = await api('/api/books', { method: 'POST', body: fd });
      openBook(r.sha);
    } catch (e) { msg.textContent = e.message; }
  };
}


async function home() {
  const h = await api('/api/home');
  const tasks = (h.tasks || []).map((t) => `
    <div style="padding:10px 2px;border-bottom:1px solid #eef1ee;cursor:pointer;${t.done ? 'opacity:.55' : ''}"
         onclick="openPage('${t.sha}',${t.page},undefined,${t.q == null ? 'null' : t.q})">
      <div><span style="color:${t.done ? '#6b7a76' : '#0f6b60'};font-weight:700">${t.done ? '✓' : '•'}</span> ${esc(t.text)}</div>
      ${t.why ? `<div class="tiny" style="margin-inline-start:14px">${t.done ? 'خلصتها: ' : ''}${esc(t.why)}</div>` : ''}
    </div>`).join('');
  const progress = h.progress
    ? `<div class="tiny" style="margin-top:8px;color:#0f6b60;font-weight:700">${esc(h.progress.text)}</div>`
    : '';
  const books = (h.books || []).map(b => {
    const pct = b.pages ? Math.round((b.opened / b.pages) * 100) : 0;
    return `<div class="card">
      <div class="row" style="justify-content:space-between">
        <b>${esc(b.title)}</b>
        <button class="ghost" onclick="openBook('${b.sha}')">افتح</button>
      </div>
      <div class="muted">${b.pages} صفحة · فتحت ${b.opened} · ${b.explained} صفحة مشروحة</div>
      <div style="height:6px;background:#e9eee9;border-radius:99px;margin-top:8px">
        <div style="height:6px;width:${pct}%;background:#0f6b60;border-radius:99px"></div>
      </div>
    </div>`;
  }).join('');
  app.innerHTML = `
  <div class="card">
    <h1>النهاردة</h1>
    ${tasks ? `<div style="margin-top:6px">${tasks}</div>`
            : `<p class="muted">مفيش حاجة أقدر أقولها بصراحة من اللي عندي دلوقتي.</p>`}
    ${progress}
    ${(h.notes || []).map(n => `<p class="tiny">${esc(n)}</p>`).join('')}
  </div>
  <div class="card">
    <h2 style="margin-top:0">دوّر في اللي اتشرح</h2>
    <p class="tiny">اكتب مصطلح أو كلمة، وهتلاقيها في أي صفحة اتشرحت من كتبك. البحث ده مش بيكلف أي حاجة ومش بياخد وقت.</p>
    <div class="row" style="margin-top:8px">
      <input type="text" id="sq" placeholder="مثال: مفصل الورك" style="max-width:320px">
      <button id="sqBtn">دوّر</button>
    </div>
    <div id="sqOut" style="margin-top:10px"></div>
  </div>
  <div class="card">
    <h2 style="margin-top:0">كتبك</h2>
    <p class="tiny">الكتاب الإنجليزي بتاعك، وكل صفحة تشرحها مرة واحدة تفضل لكل الطلبة اللي عندهم نفس الكتاب.</p>
    <div class="row" style="margin-top:8px">
      <button class="ghost" onclick="myQuestions()">أسئلتي</button>
      <span class="fil"><input type="file" id="upFile" accept="application/pdf">
        <label for="upFile">اختار ملف PDF</label><span class="fname" id="upName"></span></span>
      <button id="upBtn">ارفع الكتاب</button>
    </div>
    <div class="tiny" id="upMsg" style="margin-top:6px">أقصى حجم ٦٠ ميجا، PDF فقط في النسخة دي.</div>
  </div>
  ${books}
  <div class="tiny" style="text-align:center;margin:18px 0">سـند</div>`;
  const runSearch = async () => {
    const q = (document.getElementById('sq').value || '').trim();
    const out = document.getElementById('sqOut');
    if (q.length < 2) { out.innerHTML = '<p class="tiny">اكتب حرفين على الأقل.</p>'; return; }
    out.innerHTML = '<p class="tiny">بدوّر...</p>';
    try {
      const r = await api('/api/search?q=' + encodeURIComponent(q));
      if (!r.count) { out.innerHTML = '<p class="tiny">مفيش نتيجة للكلمة دي في الصفحات المشروحة لحد دلوقتي.</p>'; return; }
      out.innerHTML = `<div class="tiny">${r.count} صفحة فيها "${esc(q)}"</div>` + r.results.map(x => `
        <div style="padding:10px 2px;border-bottom:1px solid #eef1ee;cursor:pointer"
             onclick="openPage('${x.sha}',${x.page})">
          <div><span style="color:#0f6b60;font-weight:700">صفحة ${x.page}</span>
            ${x.heading ? ` · ${esc(x.heading)}` : ''}
            <span class="tiny"> ${esc(x.title)}</span></div>
          <div class="tiny">...${esc(x.snippet)}...</div>
        </div>`).join('');
    } catch (e) {
      out.innerHTML = '<p class="tiny">مش عارف أدوّر دلوقتي، جرّب تاني.</p>';
    }
  };
  document.getElementById('sqBtn').onclick = runSearch;
  document.getElementById('sq').addEventListener('keydown', (ev) => { if (ev.key === 'Enter') runSearch(); });
  document.getElementById('upBtn').onclick = () => uploadFrom('upFile', 'upMsg');
  document.getElementById('upFile').onchange = (ev) => {
    const f = ev.target.files[0];
    document.getElementById('upName').textContent = f ? f.name : '';
  };
}

async function uploadFrom(inputId, msgId) {
  const f = document.getElementById(inputId).files[0];
  if (!f) return;
  const msg = document.getElementById(msgId);
  msg.textContent = 'بنرفع الكتاب ونقرا صفحاته…';
  const fd = new FormData();
  fd.append('file', f);
  try {
    const r = await api('/api/books', { method: 'POST', body: fd });
    openBook(r.sha);
  } catch (e) { msg.textContent = e.message; }
}


async function myQuestions(term, book) {
  const qs2 = [];
  if (term) qs2.push('q=' + encodeURIComponent(term));
  if (book) qs2.push('book=' + encodeURIComponent(book));
  const d = await api('/api/questions' + (qs2.length ? '?' + qs2.join('&') : ''));
  const qs = d.questions || [];
  // The list is for finding one question again, not for reading every answer on the way.
  // An answer used to sit open in the card, so thirty questions were thirty walls and the
  // only way to the one from last week was to read them all. The line the student scans is
  // the question itself, with its book, its page and its day above it; tapping the question
  // opens the answer under it (2026-12-19).
  const list = qs.map((q) => `
    <div class="card" style="margin-bottom:8px">
      <div class="row" style="justify-content:space-between">
        <span class="tiny">${esc(q.title || '')} · صفحة ${q.page} · ${esc(when(q.created_at))}</span>
        <button class="ghost" onclick="openPage('${q.sha}',${q.page})">افتح الصفحة</button>
      </div>
      <details class="ans" dir="rtl">
        <summary class="ask-q">${esc(q.question)}</summary>
        <div class="ask-a">${lines(q.answer)}</div>
      </details>
      ${q.attachment ? `<div class="tiny">معاه ملف: ${esc(q.attachment)}</div>` : ''}
    </div>`).join('');
  // He remembers «الكتاب الفلاني» as often as he remembers a word, so the books he has
  // asked in are one tap away. Only when there is more than one: a single chip is a
  // control that does nothing (2026-12-19).
  const bk = d.books || [];
  const cur = d.book || '';
  // One line that scrolls sideways, «كل الكتب» first, because in an RTL row the first item is
  // the rightmost and that is the chip that gets him out. A wrapped row dropped the selected
  // book onto a line of its own, which reads as a broken control and hides the way out (2026-12-19).
  const chips = bk.length > 1 ? `
    <div class="chiprow">
      ${[{ sha: '', title: 'كل الكتب', count: bk.reduce((a, x) => a + x.count, 0) }].concat(bk).map((b) => `
        <button class="ghost chip${cur === b.sha ? ' on' : ''}"${cur === b.sha ? ' id="chipOn"' : ''}
          onclick="myQuestions('${esc(term || '')}','${b.sha}')">${esc(b.title)} · ${b.count}</button>`).join('')}
    </div>` : '';
  const word = (n) => (n % 100 >= 3 && n % 100 <= 10) ? 'أسئلة' : 'سؤال';
  const count = qs.length
    ? `<div class="tiny" style="margin-top:8px">${qs.length} ${term ? 'نتيجة للكلمة «' + esc(term) + '»' : word(qs.length)}${(!term && qs.length >= 100) ? '، ودي أول 100. دوّر بكلمة توصل للأقدم.' : ''}</div>`
    : '';
  app.innerHTML = `
  <div class="row" style="margin-bottom:10px">
    <button class="ghost" onclick="home()">→ النهاردة</button>
    <button class="ghost" onclick="books()">كتبك</button>
  </div>
  <div class="card">
    <h1 style="margin-top:0">أسئلتي</h1>
    <p class="tiny">كل سؤال سألته، في أي كتاب، والرد اللي جالك. دور بالكلمة اللي فاكرها.</p>
    <div class="row" style="margin-top:8px">
      <input id="qs" type="text" placeholder="دور في أسئلتي…" value="${esc(term || '')}" style="flex:1">
      <button id="qgo">دوّر</button>
    </div>
    ${chips}
    ${count}
  </div>
  ${list || `<div class="card"><p class="muted">${term ? 'مفيش سؤال فيه الكلمة دي.' : 'لسه مسألتش حاجة. افتح صفحة واسأل، والسؤال هيفضل هنا.'}</p></div>`}`;
  const on = document.getElementById('chipOn');
  if (on) on.scrollIntoView({ block: 'nearest', inline: 'nearest' });
  const go = () => myQuestions(document.getElementById('qs').value.trim(), cur);
  document.getElementById('qgo').onclick = go;
  document.getElementById('qs').onkeydown = (e) => { if (e.key === 'Enter') go(); };
}

// A textbook is not a wall of numbers. Above sixty pages the grid is cut into blocks of
// twenty, each behind one line, and the block the student is working in is already open. Below
// that the flat grid stays, because a block line for a 24 page book is one click for nothing.
function pageBlocks(b, sha, done, doneEn, opened) {
  const cell = (p) => `
    <div class="pg ${done.has(p) ? 'on' : (doneEn.has(p) ? 'on' : '')}" onclick="openPage('${sha}',${p})">
      <b>${p}</b><span class="tiny">${opened.has(p) ? (done.has(p) ? 'قريتها' : 'فتحتها') : (done.has(p) ? 'مشروحة' : (doneEn.has(p) ? 'مشروحة EN' : 'لسه'))}</span>
    </div>`;
  const flat = (from, to) => Array.from({ length: to - from + 1 }, (_, i) => from + i).map(cell).join('');
  if (b.pages <= 60) return `<div class="pages">${flat(1, b.pages)}</div>`;
  const BLOCK = 20;
  const at = b.next_page || 1;
  let out = '';
  for (let start = 1; start <= b.pages; start += BLOCK) {
    const end = Math.min(start + BLOCK - 1, b.pages);
    const open = at >= start && at <= end;
    const explainedHere = Array.from({ length: end - start + 1 }, (_, i) => start + i).filter(p => done.has(p)).length;
    // dir on the details, not only on the text: the disclosure marker is positioned by the
    // element's own direction, so in an RTL line it sat at the far left (2026-12-19)
    out += `<details ${open ? 'open' : ''} dir="rtl" style="margin-bottom:8px">
      <summary style="cursor:pointer;padding:8px 2px;font-weight:700">صفحات <span dir="ltr">${start}-${end}</span>${
        explainedHere ? `<span class="tiny" style="font-weight:400"> · ${explainedHere} مشروحة</span>` : ''}${
        open ? '<span class="tiny" style="font-weight:400"> · اللي انت فيه</span>' : ''}</summary>
      <div class="pages" style="margin-top:10px">${flat(start, end)}</div>
    </details>`;
  }
  return out;
}

async function openBook(sha) {
  const b = await api('/api/books/' + sha);
  const done = new Set(b.explained);
  const doneEn = new Set(b.explained_en || []);
  const opened = new Set(b.opened || []);
  app.innerHTML = `
  ${crumb([{ label: 'كتبك', go: 'books()' }, { label: 'الصفحات' }])}
  <div class="card" style="margin-top:12px">
    <h1>${esc(b.title)}</h1>
    <div class="muted">${b.pages} صفحة · ${done.size} صفحة مشروحة${opened.size ? ` · فتحت ${opened.size}` : ''}</div>
    ${b.next_page ? `<div class="row" style="margin-top:12px">
      <button onclick="openPage('${sha}',${b.next_page})">${opened.size ? 'كمّل من صفحة ' + b.next_page : 'ابدأ من صفحة ' + b.next_page}</button>
      ${opened.size ? `<span class="tiny">${opened.size} صفحة فتحتها قبل كده</span>` : '<span class="tiny">أول صفحة في الكتاب</span>'}
    </div>` : '<div class="tiny" style="margin-top:10px">فتحت كل صفحات الكتاب</div>'}
    <div class="jump">
      <input id="jp" type="text" inputmode="numeric" placeholder="صفحة رقم">
      <button class="ghost" id="jgo">روح</button>
    </div>
    <div style="margin-top:14px">${pageBlocks(b, sha, done, doneEn, opened)}</div>
  </div>`;
  const go = () => {
    const n = parseInt((document.getElementById('jp').value || '').replace(/[^0-9]/g, ''), 10);
    if (n >= 1 && n <= b.pages) openPage(sha, n);
  };
  document.getElementById('jgo').onclick = go;
  document.getElementById('jp').onkeydown = (e) => { if (e.key === 'Enter') go(); };
}

function overviewSoFar(raw) {
  const i = raw.indexOf('"overview"');
  if (i < 0) return '';
  const q = raw.indexOf('"', i + 10);
  if (q < 0) return '';
  let out = '';
  for (let k = q + 1; k < raw.length; k++) {
    const ch = raw[k];
    if (ch === '\\') { k++; continue; }
    if (ch === '"') break;
    out += ch;
  }
  return out.replace(/\\n/g, ' ').trim();
}

async function streamExplain(sha, page, lang, focusQ) {
  const live = document.getElementById('live');
  const liveText = document.getElementById('liveText');
  try {
    const r = await fetch(`/api/books/${sha}/pages/${page}/explain/stream`, {
      method: 'POST', credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ lang }),
    });
    if (!r.ok || !r.body) return false;
    const reader = r.body.getReader();
    const dec = new TextDecoder();
    let buf = '', raw = '', payload = null, provider = '', failed = false;
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let idx;
      while ((idx = buf.indexOf('\n\n')) >= 0) {
        const chunk = buf.slice(0, idx).trim();
        buf = buf.slice(idx + 2);
        if (!chunk.startsWith('data:')) continue;
        let d;
        try { d = JSON.parse(chunk.slice(5).trim()); } catch (e) { continue; }
        if (d.cached) { render(sha, page, d.cached, d.provider, true, lang, focusQ); return true; }
        if (d.gist && live && liveText) {
          live.style.display = '';
          liveText.textContent = d.gist;
        }
        if (d.error) { failed = true; break; }
        if (d.t) {
          raw += d.t;
          const o = overviewSoFar(raw);
          if (o && live && liveText) {
            live.style.display = '';
            liveText.textContent = o;
          }
        }
        if (d.done) { payload = d.done; provider = d.provider; }
      }
      if (failed) break;
    }
    if (payload) { render(sha, page, payload, provider, false, lang, focusQ); return true; }
    return false;
  } catch (e) {
    return false;
  }
}

async function openPage(sha, page, lang, focusQ) {
  lang = lang || 'ar';
  app.innerHTML = `${crumb([{ label: 'كتبك', go: 'books()' }, { label: 'الصفحات', go: `openBook('${sha}')` }, { label: 'الصفحة ' + page }])}
    <div class="card"><div class="row"><span class="chip">بنجهز الشرح…</span></div>
    <div class="tiny" id="st" style="margin-top:8px"></div></div>
    <div class="card" id="live" style="display:none"><p id="liveText"></p></div>`;
  if (await streamExplain(sha, page, lang, focusQ)) return;
  app.innerHTML = `${crumb([{ label: 'كتبك', go: 'books()' }, { label: 'الصفحات', go: `openBook('${sha}')` }, { label: 'الصفحة ' + page }])}
    <div class="card"><div class="row"><span class="chip">بنجهز الشرح…</span></div>
    <div class="tiny" id="st" style="margin-top:8px"></div></div>`;
  try {
    let r = await post(`/api/books/${sha}/pages/${page}/explain`, { lang });
    if (!r.ready) {
      const t0 = Date.now();
      while (!r.ready) {
        await new Promise(res => setTimeout(res, 2500));
        const j = await api('/api/jobs/' + r.job_id);
        const s = Math.round((Date.now() - t0) / 1000);
        const st = document.getElementById('st');
        if (st) st.textContent = `بيتكتب أول مرة، بياخد حوالي دقيقة (${s} ثانية)`;
        if (j.state === 'done') {
          r = await post(`/api/books/${sha}/pages/${page}/explain`, { lang });
        } else if (j.state === 'failed') {
          throw new Error(j.error && j.error.indexOf('unreadable') === 0
            ? 'الصفحة دي مش مقروءة: مفيش نص فيها ولا صورة واضحة. جرّب تصورها تاني بإضاءة أحسن، أو ارفع نسخة أوضح من الكتاب.'
            : 'الشرح فشل، جرّب تاني');
        }
      }
    }
    render(sha, page, r.payload, r.provider, r.cached, lang, focusQ);
  } catch (e) {
    app.innerHTML = `<div class="card"><div class="row">${esc(e.message)}</div></div>`;
  }
}

function render(sha, page, p, provider, cached, lang, focusQ) {
  lang = lang || 'ar';
  const terms = (p.terms || []).map(t => `<span class="chip">${esc(t.ar)} = ${esc(t.en)}</span>`).join(' ');
  const quiz = (p.quiz || []).map((q, i) => `
    <div class="sec" id="qs${i}" style="${focusQ === i ? 'background:#fdf3e4;border-radius:12px;padding:10px' : ''}">
      <div class="row" style="justify-content:space-between">
      <b>سؤال ${i + 1}</b>${focusQ === i ? '<span class="badge">السؤال اللي غلطت فيه</span>' : `<span class="badge">${esc(q.kind || '')}</span>`}</div>
      <p>${esc(q.q)}</p>
      <div class="row" style="margin-top:6px">
        <input id="qa${i}" type="text" placeholder="اكتب إجابتك…" style="flex:1">
        <button class="ghost" data-qi="${i}">صحّح لي</button>
      </div>
      <div class="tiny" id="qg${i}" style="margin-top:6px"></div>
      <p class="muted" id="qm${i}" style="display:none"><b>الإجابة النموذجية:</b> ${esc(q.answer)}</p>
    </div>`).join('');
  app.innerHTML = `
  ${crumb([{ label: 'كتبك', go: 'books()' }, { label: 'الصفحات', go: `openBook('${sha}')` }, { label: 'الصفحة ' + page }])}
  <div class="card">
    <div class="row" style="justify-content:space-between">
      <h1 style="margin:0">${esc(p.title || 'صفحة ' + page)}</h1>
    </div>
    <div class="row" style="margin-top:8px">
      <button class="${lang === 'ar' ? '' : 'ghost'}" onclick="openPage('${sha}',${page},'ar')">عربي</button>
      <button class="${lang === 'en' ? '' : 'ghost'}" onclick="openPage('${sha}',${page},'en')">English</button>
    </div>
    <p class="tiny">صفحة ${page} · ${cached ? 'من الشرح المحفوظ' : 'اتشرحت دلوقتي'}</p>
    <p dir="${lang === 'en' ? 'ltr' : 'rtl'}" style="text-align:${lang === 'en' ? 'left' : 'right'}">${esc(p.overview || '')}</p>
  </div>
  <div dir="${lang === 'en' ? 'ltr' : 'rtl'}" style="text-align:${lang === 'en' ? 'left' : 'right'}">
  ${(p.sections || []).map(s => `<div class="card"><h2>${esc(s.heading || '')}</h2>${lines(s.body || '')}</div>`).join('')}
  ${(p.key_points || []).length ? `<div class="card"><h2>${lang === 'en' ? 'Key points' : 'أهم النقط'}</h2><ul>${p.key_points.map(k => `<li>${esc(k)}</li>`).join('')}</ul></div>` : ''}
  ${terms ? `<div class="card"><h2>${lang === 'en' ? 'Terms' : 'المصطلحات'}</h2><div class="row">${terms}</div></div>` : ''}
  ${quiz ? `<div class="card"><h2>${lang === 'en' ? 'Test yourself' : 'اختبر نفسك'}<span class="tiny" id="qcount"></span></h2>${quiz}</div>` : ''}
  ${p.closing ? `<div class="card"><p>${esc(p.closing)}</p></div>` : ''}
  </div>
  <div class="card">
    <h2 style="margin-top:0">اسأل عن الصفحة</h2>
    <p class="tiny">اكتب سؤالك، ولو محتاج ارفق ملف (PDF أو Word أو PowerPoint أو صورة من موبايلك) والرد يبقى من الصفحة ومن الملف.</p>
    <div class="row" style="margin-top:8px">
      <input id="q" type="text" placeholder="اكتب سؤالك…" style="flex:1">
      <button id="sendQ">اسأل</button>
    </div>
    <div class="row" style="margin-top:8px">
      <span class="fil"><input type="file" id="att" accept=".pdf,.docx,.pptx,.txt,.md,.csv,.jpg,.jpeg,.png,.webp,.bmp,.tif,.tiff,image/*">
        <label for="att">ارفق ملف</label><span class="fname" id="attName"></span></span>
      <span class="tiny">أقصى ٢٥ ميجا، وأول ٨ صفحات من الملف، والصورة بتتقرأ بالـ OCR</span>
    </div>
    <div class="tiny" id="qhint" style="margin-top:6px"></div>
    <div id="thread"></div>
  </div>`;
  // what he already answered here, so the page remembers him instead of starting blank
  api(`/api/books/${sha}/pages/${page}/attempts`).then(d => {
    const rows = d.attempts || [];
    rows.forEach(a => {
      const g = document.getElementById('qg' + a.q);
      if (!g) return;
      const stamp = a.at ? ' · ' + when(a.at) : '';
      if (a.correct) {
        g.innerHTML = '<span style="color:#0f6b60;font-weight:700">إجابتك قبل كده: صح ✓</span>' + esc(stamp);
      } else {
        g.innerHTML = '<span style="color:#a33;font-weight:700">إجابتك قبل كده: غلط</span> — ' + esc(a.answer || '') + esc(stamp);
        const m = document.getElementById('qm' + a.q);
        if (m) m.style.display = 'block';
      }
    });
    const c = document.getElementById('qcount');
    if (c && rows.length) c.textContent = ' · جاوبت ' + rows.length + ' من ' + (p.quiz || []).length;
  }).catch(() => {});
  document.querySelectorAll('button[data-qi]').forEach((btn) => {
    btn.onclick = async () => {
      const i = btn.getAttribute('data-qi');
      const input = document.getElementById('qa' + i);
      const out = document.getElementById('qg' + i);
      const ans = (input.value || '').trim();
      if (ans.length < 2) { out.textContent = 'اكتب إجابتك الأول'; return; }
      out.textContent = 'بنصحح…';
      btn.disabled = true;
      try {
        const r = await post(`/api/books/${sha}/pages/${page}/quiz/${i}/answer`, { answer: ans });
        out.innerHTML = (r.correct ? 'صح، ' : 'غلط، ') + esc(r.why || '');
        document.getElementById('qm' + i).style.display = '';
        if (!r.correct) {
          // a wrong answer with no way back is a closed door
          const again = document.createElement('button');
          again.className = 'ghost';
          again.style.marginInlineStart = '8px';
          again.textContent = 'جرّب تاني';
          again.onclick = () => { input.value = ''; input.focus(); again.remove(); };
          out.appendChild(again);
        }
        if (r.correct) {
          out.innerHTML += ' <b>ظبطتها، وهتتشال من خطة النهاردة.</b> '
            + '<button class="ghost" onclick="home()">→ النهاردة</button>';
        }
      } catch (e) {
        out.textContent = e.message;
      } finally {
        btn.disabled = false;
      }
    };
  });
  if (focusQ != null) {
    const qEl = document.getElementById('qs' + focusQ);
    if (qEl) qEl.scrollIntoView({ block: 'center' });
  }
  let attText = null, attName = '';
  document.getElementById('att').onchange = async (ev) => {
    const f = ev.target.files[0];
    if (!f) return;
    const hint = document.getElementById('qhint');
    hint.textContent = 'بنقرا الملف…';
    document.getElementById('attName').textContent = f.name;
    const fd = new FormData(); fd.append('file', f);
    try {
      const r = await api('/api/attach', { method: 'POST', body: fd });
      attText = r.text; attName = r.name;
      hint.textContent = 'اتقرأ: ' + r.name + (r.note ? ' — ' + r.note : '');
    } catch (e) { hint.textContent = e.message; }
  };
  const send = async () => {
    const q = document.getElementById('q').value.trim();
    if (q.length < 3) return;
    const hint = document.getElementById('qhint');
    const thread = document.getElementById('thread');
    const box = document.createElement('div');
    box.innerHTML = `<div class="ask-q">${esc(q)}</div>
      <div class="ask-a"><span class="ans"></span><span class="cur">▌</span>
      <div class="tiny from"></div></div>`;
    thread.prepend(box);
    const ansEl = box.querySelector('.ans');
    const curEl = box.querySelector('.cur');
    const fromEl = box.querySelector('.from');
    document.getElementById('q').value = '';
    hint.textContent = 'بيجاوب دلوقتي…';
    const t0 = performance.now();
    try {
      const res = await fetch(`/api/books/${sha}/pages/${page}/ask/stream`, {
        method: 'POST', credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ q, attachment_text: attText, attachment_name: attName })
      });
      if (!res.ok) {
        const d = await res.json().catch(() => null);
        throw new Error((d && d.error) || ('خطأ ' + res.status));
      }
      const reader = res.body.getReader();
      const dec = new TextDecoder();
      let buf = '', text = '';
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        let i;
        while ((i = buf.indexOf('\n\n')) >= 0) {
          const chunk = buf.slice(0, i).trim();
          buf = buf.slice(i + 2);
          if (!chunk.startsWith('data:')) continue;
          const d = JSON.parse(chunk.slice(5).trim());
          if (d.error) throw new Error(d.error);
          if (d.t) {
            text += d.t;
            ansEl.innerHTML = lines(text);
            hint.textContent = 'بيجاوب… ' + Math.round((performance.now() - t0) / 1000) + ' ثانية';
          }
          if (d.done) {
            curEl.textContent = '';
            if (d.pointer) fromEl.textContent = 'من: ' + d.pointer;
            hint.textContent = 'خلص في ' + d.seconds + ' ثانية';
          }
        }
      }
    } catch (e) {
      curEl.textContent = '';
      if (!ansEl.textContent.trim()) box.remove();
      hint.textContent = e.message;
    }
  };
  document.getElementById('sendQ').onclick = send;
  document.getElementById('q').onkeydown = (e) => { if (e.key === 'Enter') send(); };
  loadHistory(sha, page);
}

async function loadHistory(sha, page) {
  try {
    const r = await api(`/api/books/${sha}/pages/${page}/questions`);
    const list = (r.questions || []).slice().reverse();
    if (!list.length) return;
    const thread = document.getElementById('thread');
    if (!thread) return;
    thread.innerHTML = list.map(q =>
      `<div class="ask-q">${esc(q.question)}</div><div class="ask-a">${lines(q.answer)}` +
      (q.pointer ? `<div class="tiny">من: ${esc(q.pointer)}</div>` : '') +
      `<div class="tiny">${esc(when(q.created_at))}</div></div>`
    ).join('');
  } catch (e) { /* history is a nicety, never blocks the page */ }
}

boot();
