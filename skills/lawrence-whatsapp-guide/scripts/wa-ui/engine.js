// WhatsApp 模拟界面引擎：按 window.WA_DATA 渲染桌面端 / 手机端，并提供逐条回放（用于录制模拟视频）。
//
// URL hash 参数（可组合，如 #chat=group&play&from=3&speed=1.5）：
//   chat=<id>    桌面端打开哪个会话（默认 data.active）
//   play         回放模式：从 from 起逐条出现消息，对方消息前显示「正在输入…」，己方文字消息先在输入框里打字
//   from=<n>     回放起点（messages 数组下标，之前的消息直接显示）；默认 0
//   speed=<x>    回放速度倍率，默认 1
//   wait=<ms>    回放开始前的停顿，默认 1200
//   top / y=<px> 静态模式下的滚动位置（默认滚到底部）
// 回放中：空格 暂停/继续，R 重新开始。
(() => {
  const P = new URLSearchParams(location.hash.slice(1));
  // lang=hk 把界面自带的简体文案换成繁体(数据文件里的文字不管,由剧本自己写)
  const HK = {
    '输入消息': '輸入訊息', '发消息': '訊息', '搜索或开始新聊天': '搜尋或開始新對話',
    '未读': '未讀', '特别关注': '特別關注', '群组': '群組', '所有': '全部',
    '正在输入…': '正在輸入…', '消息和通话通知已关闭。': '訊息和通話通知已關閉。', '开启': '開啟',
    '你': '你',
  };
  const EN = {
    '输入消息': 'Type a message', '发消息': 'Message', '搜索或开始新聊天': 'Search or start new chat',
    '未读': 'Unread', '特别关注': 'Favourites', '群组': 'Groups', '所有': 'All',
    '正在输入…': 'typing...', '消息和通话通知已关闭。': 'Notifications are off.', '开启': 'Turn on',
    '你': 'You',
  };
  const lang = (P.get('lang') || '').toLowerCase();
  const tr = s => lang === 'en' ? (EN[s] ?? s) : (lang === 'hk' || lang === 'zh-hk' || lang === 'zh-hant' ? (HK[s] ?? s) : s);
  const esc = s => String(s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]);
  const fmt = s => esc(s)
    .replace(/@\{([^}]+)\}/g, '<span class="at">@$1</span>')
    .replace(/\*([^*\n]+)\*/g, '<b>$1</b>')
    .replace(/(^|[\s(>「（])_([^_\n]+)_(?=$|[\s.,!?;:)<」）。，])/g, '$1<i>$2</i>');
  const plain = s => s.replace(/@\{([^}]+)\}/g, '@$1').replace(/\*([^*\n]+)\*/g, '$1');
  const use = (id, w, h, cls = '') => `<svg class="${cls}" width="${w}" height="${h}"><use href="#${id}"/></svg>`;
  const avatar = (a, size, cls = 'ava') => !a ? '' : typeof a === 'string'
    ? `<svg class="${cls}" width="${size}" height="${size}"><use href="#av-${a}"/></svg>`
    : `<div class="${cls} tone-${a.tone}" style="width:${size}px;height:${size}px">${esc(a.text)}</div>`;
  const ticks = t => !t ? '' : `<svg class="tk${t === 'read' ? ' read' : ''}" width="${t === 'sent' ? 12 : 16}" height="11"><use href="#${t === 'sent' ? 'tick1' : 'tick2'}"/></svg>`;
  const WAVE = [3, 3, 3, 4, 5, 4, 7, 6, 9, 12, 16, 22, 18, 24, 20, 26, 22, 24, 19, 23, 21, 25, 18, 22, 17, 20, 15, 19, 16, 13, 11, 9, 6, 4, ...Array(19).fill(3)];

  // ───────── 消息渲染（桌面 / 手机共用） ─────────
  function bubble(m, i, prev, chat, D, L) {
    const out = m.from === 'me', p = out ? {} : D.people[m.from] || { name: m.from };
    const first = !prev || prev.from !== m.from;
    const group = chat.type === 'group' && !out;
    const nameRow = (q) => `<span>${esc(q.name)}</span>${L.phone && q.phone ? `<span class="ph">${esc(q.phone)}</span>` : ''}`;
    const tk = out ? (m.ticks !== undefined ? m.ticks : D.ticks ?? 'read') : null;
    const meta = `<span class="mt">${esc(m.time || '')}${ticks(tk)}</span>`;
    let body = group && (first || (m.doc && L.docName)) ? `<span class="snd" style="color:var(--c-${p.color || 'blue'})">${nameRow(p)}</span>` : '';
    if (m.quote) {
      const q = m.quote, qp = q.from === 'me' ? { name: tr('你'), color: 'self' } : D.people[q.from] || { name: q.from };
      body += `<div class="q" style="--qc:var(--c-${qp.color || 'blue'})"><span class="bar"></span><div class="qc"><div class="qn">${nameRow(qp)}</div><div class="qt">${fmt(q.text)}</div></div></div>`;
    }
    if (m.doc) {
      const d = m.doc;
      body += `<div class="doc">${use(d.icon === 'bin' ? 'bdoc' : 'wdoc', 26, 34, 'dic')}<div class="di"><div class="dn">${esc(d.name)}</div><div class="ds">${esc(L.docSub(d))}</div></div>${d.download ? `<span class="dl">${use('dli', 26, 26)}</span>` : ''}</div>`;
    }
    if (m.voice) {
      body += `<div class="voice"><div class="va">${avatar(m.voice.avatar || D.me?.avatar, 54)}<span class="mic">${use('i-mic', 16, 16)}</span></div><span class="play">${use('i-play', 18, 20)}</span><div class="tr"><div class="wave">${WAVE.map(h => `<i style="height:${h}px"></i>`).join('')}<span class="knob"></span></div><div class="bot"><span>${esc(m.voice.duration)}</span>${meta}</div></div></div>`;
    } else if (m.text != null) body += `<span class="t">${fmt(m.text)}</span>${meta}`;
    else body += meta.replace('class="mt"', 'class="mt blk"');
    const pa = group && first && L.pa ? avatar(p.avatar, L.pa, 'pa') : '';
    const fwd = m.fwd ? `<span class="fwd">${use('fwdi', 20, 20)}</span>` : '';
    const ann = m.annotate ? `<div class="wa-ann-row ${out ? 'out' : 'in'}"><div class="wa-ann"><span class="wa-num">${esc(m.annotate.num || '')}</span><span>${esc(m.annotate.label || '')}</span></div></div>` : '';
    const hiCls = m.annotate && m.annotate.outline !== false ? ' hi-box' : '';
    return `${ann}<div class="row ${out ? 'out' : 'in'}${first ? ' first' : ''}${chat.type === 'group' ? ' grp' : ''}" data-i="${i}">${pa}${out ? fwd : ''}<div class="b ${out ? 'out' : 'in'}${m.doc ? ' docb' : ''}${hiCls}">${body}</div>${out ? '' : fwd}</div>`;
  }

  function renderMsgs(chat, D, L) {
    let html = '', prev = null, open = false;
    chat.messages.forEach((m, i) => {
      if (m.day) {
        html += `${open ? '</div>' : ''}<div class="sec"><div class="day" data-i="${i}"><span>${esc(m.day)}</span></div>`;
        open = true; prev = null; return;
      }
      if (!open) { html += '<div class="sec">'; open = true; }
      html += bubble(m, i, prev, chat, D, L);
      prev = m;
    });
    return html + (open ? '</div>' : '');
  }

  // ───────── 回放 ─────────
  let paused = false;
  addEventListener('keydown', e => {
    if (e.code === 'Space') { paused = !paused; e.preventDefault(); }
    if (e.key === 'r' || e.key === 'R') location.reload();
  });
  const speed = +P.get('speed') || 1;
  const sleep = ms => new Promise(r => setTimeout(r, ms / speed));
  const hold = () => new Promise(r => { const t = () => paused ? setTimeout(t, 100) : r(); t(); });

  async function play(pane, chat, D, L) {
    const msgs = pane.querySelector('.msgs'), input = pane.querySelector('.composer input'), comp = pane.querySelector('.composer');
    const sub = pane.querySelector('.chat-head .sub'), subText = sub.textContent, subHidden = sub.hidden;
    const from = +P.get('from') || 0;
    const items = [...msgs.querySelectorAll('[data-i]')].filter(el => +el.dataset.i >= from);
    items.forEach(el => el.classList.add('pending'));
    document.body.classList.add('playing');
    msgs.scrollTop = msgs.scrollHeight;
    const reveal = el => {
      el.classList.remove('pending'); el.classList.add('pop');
      msgs.scrollTo({ top: msgs.scrollHeight, behavior: 'smooth' });
    };
    const typing = who => {
      sub.hidden = !who && subHidden;
      sub.classList.toggle('typing', !!who);
      sub.textContent = who ? (chat.type === 'group' ? `${who.short || who.name} ${tr('正在输入…')}` : tr('正在输入…')) : subText;
    };
    await sleep(+(P.get('wait') ?? 1200));
    for (const el of items) {
      await hold();
      const m = chat.messages[+el.dataset.i];
      if (m.day) { reveal(el); await sleep(500); continue; }
      if (m.from === 'me') {
        const type = m.type ?? (L.typeOut && m.text && !m.doc && !m.voice && m.text.length <= 120);
        if (type) {
          const s = plain(m.text), step = Math.min(70, 2200 / s.length);
          comp.classList.add('has-text');
          for (let k = 1; k <= s.length; k++) { await hold(); input.value = s.slice(0, k); input.scrollLeft = 1e9; await sleep(step); }
          await sleep(350);
          input.value = ''; comp.classList.remove('has-text');
        } else await sleep(m.typing ?? 500);
        const final = m.ticks !== undefined ? m.ticks : D.ticks ?? 'read', tk = el.querySelector('.tk');
        if (tk && final !== 'sent') tk.outerHTML = ticks('sent');
        reveal(el);
        if (tk && final !== 'sent') sleep(900).then(() => { el.querySelector('.tk').outerHTML = ticks(final); });
      } else {
        typing(D.people[m.from] || { name: m.from });
        await sleep(m.typing ?? Math.min(3200, 900 + (m.text || '').length * 8));
        typing(null);
        reveal(el);
      }
      await sleep(m.delay ?? 1100);
    }
    document.body.classList.remove('playing');
  }

  function initScroll(pane) {
    const m = pane.querySelector('.msgs'), d = pane.querySelector('.down'), y = P.get('y');
    if (d) {
      const sync = () => d.style.display = m.scrollHeight - m.scrollTop - m.clientHeight > 40 ? 'flex' : 'none';
      m.onscroll = sync;
      d.onclick = () => m.scrollTo({ top: m.scrollHeight, behavior: 'smooth' });
    }
    m.scrollTop = y != null ? +y : P.has('top') ? 0 : m.scrollHeight;
    m.dispatchEvent(new Event('scroll'));
  }

  // ───────── 桌面端（WhatsApp Web） ─────────
  function desktop(D) {
    const L = { pa: 28, docName: true, phone: false, typeOut: true, docSub: d => `${d.ext} • ${d.size}` };
    const preview = p => (p.sender ? `<span>${esc(p.sender)}:</span>` : '') + ticks(p.ticks)
      + (p.icon === 'doc' ? use('i-docline', 16, 18) : p.icon === 'group' ? use('grp', 22, 16) : '') + `<span class="pv">${esc(p.text || '')}</span>`;
    const item = it => `<div class="item"${it.open ? ` data-open="${it.open}"` : ''}>${avatar(it.avatar, 48)}<div class="mid"><div class="r1"><span class="nm">${esc(it.name)}</span><span class="tm">${esc(it.time || '')}</span></div><div class="r2">${preview(it.preview || {})}</div></div></div>`;
    const hb = (html, extra = '') => `<span class="hb"${extra}>${html}</span>`;
    const pane = c => `<main class="chat" data-chat="${c.id}" hidden>
      <div class="chat-head">${avatar(c.avatar, 40)}<div class="who"><div class="n">${esc(c.title)}</div><div class="sub"${c.subtitle ? '' : ' hidden'}>${esc(c.subtitle || '')}</div></div>
        <div class="hi${c.type === 'group' ? '' : ' solo'}">${c.type === 'group'
          ? hb(use('i-video', 26, 22) + use('i-caret', 12, 8)) + '<span class="vd"></span>' + hb(use('i-search', 22, 22)) + hb(use('i-dots', 20, 20), ' style="margin-left:6px"')
          : hb(use('i-video', 26, 22)) + hb(use('i-phone', 22, 22)) + hb(use('i-search', 22, 22)) + hb(use('i-dots', 20, 20))}</div>
      </div>
      <div class="body"><svg class="doodle"><rect width="100%" height="100%" fill="url(#dd)"/></svg>
        <div class="msgs">${renderMsgs(c, D, L)}</div>
        <span class="down">${use('i-down', 22, 22)}</span>
        <div class="composer"><span class="ci">${use('i-clip', 24, 24)}</span><span class="ci">${use('i-sticker', 24, 24)}</span><input placeholder="${tr('输入消息')}"><span class="ci mic">${use('i-mic', 24, 24)}</span><span class="ci send">${use('i-send', 24, 24)}</span></div>
      </div></main>`;
    const rail = ['chats', 'calls', 'status', 'channels', 'communities'].map((n, k) => `<div class="ic${k ? '' : ' active'}">${use('i-' + n, n === 'communities' ? 26 : 24, 24)}</div>`).join('');
    document.body.insertAdjacentHTML('beforeend', `<div class="app">
      <nav class="rail">${rail}<div class="div"></div><div class="ic">${use('i-metaai', 26, 26)}</div><div class="spacer"></div><div class="ic">${use('i-media', 24, 24)}</div>${avatar(D.me?.avatar, 28, 'me')}</nav>
      <aside class="side">
        <div class="side-head"><h1>WhatsApp</h1><div class="acts"><span class="dots">${use('i-dots', 20, 20)}</span><span class="newchat">${use('i-newchat', 22, 22)}</span></div></div>
        <div class="search">${use('i-search', 18, 18)}${tr('搜索或开始新聊天')}</div>
        <div class="chips"><span class="chip on">${tr('所有')}</span><span class="chip">${tr('未读')}</span><span class="chip">${tr('特别关注')}</span><span class="chip">${tr('群组')}</span><span class="chip plus">${use('i-plus', 16, 16)}</span></div>
        ${D.banner === false ? '' : `<div class="banner">${use('i-belloff', 30, 30, 'bell')}<span>${tr('消息和通话通知已关闭。')}<b>${tr('开启')}</b></span><span class="x">${use('i-close', 18, 18)}</span></div>`}
        <div class="list">${D.list.map(item).join('')}</div>
      </aside>
      ${D.chats.map(pane).join('')}
    </div>`);
    const open = id => {
      document.querySelectorAll('.chat').forEach(c => c.hidden = c.dataset.chat !== id);
      document.querySelectorAll('.item').forEach(i => i.classList.toggle('sel', i.dataset.open === id));
      const pane = document.querySelector(`.chat[data-chat="${id}"]`);
      initScroll(pane);
      return pane;
    };
    document.querySelectorAll('[data-open]').forEach(i => i.onclick = () => open(i.dataset.open));
    const id = P.get('chat') || D.active || D.chats[0].id, current = open(id);
    if (P.has('play')) play(current, D.chats.find(c => c.id === id), D, L);
  }

  // ───────── 手机端（Android） ─────────
  function mobile(D) {
    const c = D.chat, st = D.status || {};
    const L = { pa: 28, docName: false, phone: true, typeOut: false, docSub: d => `${d.size} · ${d.ext}` };
    document.body.insertAdjacentHTML('beforeend', `<div class="stage"><div class="phone chat">
      <div class="status"><div class="sl"><span>${esc(st.time || '下午3:43')}</span>${st.net ? `<span class="net">| ${esc(st.net)}</span>` : ''}${use('i-belloff', 17, 17)}${use('i-alarm', 17, 17)}</div>
        <div class="sr">${use('i-bt', 16, 16)}${use('i-signal', 18, 15)}${use('i-signal', 18, 15)}${use('i-wifi', 18, 15)}<span class="bat"><i style="width:${st.battery ?? 81}%"></i><b>${st.battery ?? 81}</b></span></div></div>
      <div class="chat-head">${use('i-back', 24, 24, 'back')}${avatar(c.avatar, 36)}<div class="who"><div class="n">${esc(c.title)}</div><div class="sub"${c.subtitle ? '' : ' hidden'}>${esc(c.subtitle || '')}</div></div>
        <span class="hb">${use('i-video', 26, 22)}${use('i-caret', 12, 8)}</span><span class="hb">${use('i-dots', 22, 22)}</span></div>
      <div class="body"><svg class="doodle"><rect width="100%" height="100%" fill="url(#dd)"/></svg>
        <div class="msgs">${renderMsgs(c, D, L)}</div>
        <div class="bar-row"><div class="composer">${use('i-sticker', 24, 24, 'ci')}<input placeholder="${tr('发消息')}">${use('i-clip', 24, 24, 'ci')}${use('i-camera', 24, 24, 'ci cam')}</div><span class="micbtn">${use('i-mic', 24, 24, 'mic')}${use('i-send', 22, 22, 'send')}</span></div>
      </div>
      <div class="navbar"></div>
    </div></div>`);
    const phone = document.querySelector('.phone');
    const fit = () => phone.style.setProperty('--k', Math.min(1, innerWidth / 412, innerHeight / 915));
    addEventListener('resize', fit); fit();
    initScroll(phone);
    if (P.has('play')) play(phone, c, D, L);
  }

  window.WA = { desktop, mobile };
})();
