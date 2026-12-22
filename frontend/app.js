let unreadCount = 0;
document.addEventListener('visibilitychange', () => { if (!document.hidden && unreadCount > 0) { unreadCount = 0; document.title = 'MyChat — Корпоративный мессенджер'; } });
﻿let token = localStorage.getItem('chat_token') || '', currentUser = null, currentRoomId = null, currentRoomName = '', ws = null, pendingImageUrl = null, pendingReply = null, roomMessagesCache = [];
let soundEnabled = true, typingUsers = {}, typingTimers = {}, lastTypingSent = 0, reactionsState = {};

function formatMentions(htmlStr) {
  if (!htmlStr) return '';
  return htmlStr.replace(/(^|[\s>])@([a-zA-Z0-9_.-]{2,32})/g, '$1<span class="px-1 rounded bg-amber-400/25 text-amber-200 font-semibold">@$2</span>');
}
function saveDraft(roomId, html) {
  if (!roomId) return;
  const clean = (html || '').replace(/<br\s*\/?>/gi, '').trim();
  if (clean) localStorage.setItem('draft_room_' + roomId, html);
  else localStorage.removeItem('draft_room_' + roomId);
}
function loadDraft(roomId) {
  return roomId ? (localStorage.getItem('draft_room_' + roomId) || '') : '';
}
function parseJwt(t) { try { return JSON.parse(atob(t.split('.')[1])); } catch (e) { return null; } }
function getAvatarColor(name) {
  const n = (name || '').toLowerCase();
  if (n === 'admin') return '#dc2626';
  if (n.includes('mod')) return '#7c3aed';
  const colors = ['#0284c7', '#0891b2', '#059669', '#2563eb', '#0d9488'];
  let h = 0; for (let i = 0; i < name.length; i++) h = name.charCodeAt(i) + ((h << 5) - h);
  return colors[Math.abs(h) % colors.length];
}
function playPing() {
  if (!soundEnabled) return;
  try {
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    const osc = ctx.createOscillator(), gain = ctx.createGain();
    osc.type = 'sine'; osc.frequency.setValueAtTime(660, ctx.currentTime);
    gain.gain.setValueAtTime(0.06, ctx.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + 0.18);
    osc.connect(gain); gain.connect(ctx.destination);
    osc.start(); osc.stop(ctx.currentTime + 0.18);
  } catch (e) {}
}
function applyTheme(t) { document.body.classList.toggle('theme-light', t === 'light'); const b = document.getElementById('theme-btn'); if (b) b.textContent = t === 'light' ? '🌙' : '☀️'; }
function toggleTheme() { const next = document.body.classList.contains('theme-light') ? 'dark' : 'light'; localStorage.setItem('chat_theme', next); applyTheme(next); }
applyTheme(localStorage.getItem('chat_theme') || 'dark');
function toggleSound() { soundEnabled = !soundEnabled; document.getElementById('sound-btn').textContent = soundEnabled ? '🔔' : '🔕'; }
function openLightbox(src) {
  const lb = document.createElement('div'); lb.id = 'lightbox';
  lb.innerHTML = '<img src="' + src + '" />'; lb.onclick = () => lb.remove();
  document.body.appendChild(lb);
}
async function api(url, opts = {}) {
  const h = opts.headers || {};
  if (token) h['Authorization'] = 'Bearer ' + token;
  if (!(opts.body instanceof FormData) && !h['Content-Type']) h['Content-Type'] = 'application/json';
  const r = await fetch(url, { ...opts, headers: h });
  if (r.status === 401) { logout(); throw new Error('Требуется вход'); }
  if (!r.ok) { const e = await r.json().catch(() => ({ detail: 'Ошибка' })); throw new Error(e.detail || 'Ошибка'); }
  return r.json();
}
document.getElementById('login-form').onsubmit = async (e) => {
  e.preventDefault();
  const err = document.getElementById('login-error'); err.classList.add('hidden');document.getElementById('edit-user-modal').style.display='none';
  try {
    const d = await api('/api/login', { method: 'POST', body: JSON.stringify({ username: document.getElementById('login-username').value.trim(), password: document.getElementById('login-password').value }) });
    token = d.access_token; localStorage.setItem('chat_token', token); initApp();
  } catch (x) { err.textContent = x.message; err.classList.remove('hidden');document.getElementById('edit-user-modal').style.display='flex'; }
};
function logout() { localStorage.removeItem('chat_token'); token = ''; currentUser = null; currentRoomId = null; if (ws) { ws.close(); ws = null; } document.getElementById('messages-box').innerHTML = ''; document.getElementById('app-screen').classList.add('hidden');document.getElementById('edit-user-modal').style.display='none'; document.getElementById('login-screen').classList.remove('hidden');document.getElementById('edit-user-modal').style.display='flex'; }
async function initApp() {
  setTimeout(() => { const bb = document.getElementById('backup-btn'); if (bb && currentUser) bb.style.display = currentUser.role === 'admin' ? 'inline-flex' : 'none'; }, 100);
  const p = parseJwt(token); if (!p) return logout();
  currentUser = { username: p.sub, role: p.role || 'user' };
  document.getElementById('login-screen').classList.add('hidden');document.getElementById('edit-user-modal').style.display='none'; document.getElementById('app-screen').classList.remove('hidden');document.getElementById('edit-user-modal').style.display='flex';
  document.getElementById('current-username').textContent = currentUser.username; document.getElementById('user-badge').textContent = currentUser.role;
  
  await loadRooms();
}
function switchTab(t) {
  document.getElementById('chat-view').classList.toggle('hidden', t !== 'chat');
  document.getElementById('admin-view').classList.toggle('hidden', t === 'chat');
  if (t !== 'chat') loadUsers();
}
async function loadRooms() {
  const rooms = await api('/api/rooms'), list = document.getElementById('rooms-list'); list.innerHTML = '';
  rooms.forEach(r => {
    const d = document.createElement('div');
    d.className = 'flex items-center justify-between px-2.5 py-1.5 rounded-lg text-sm cursor-pointer ' + (r.id === currentRoomId ? 'bg-indigo-600 text-white font-medium' : 'text-slate-300 hover:bg-slate-800');
    d.innerHTML = '<span class="truncate flex-1" onclick="selectRoom(' + r.id + ', \'' + r.name.replace(/'/g, "\\'") + '\')">' + r.name + '</span>' + (currentUser.role === 'admin' ? '<button onclick="deleteRoom(' + r.id + ')" class="text-xs px-1 text-red-300 cursor-pointer">✕</button>' : '');
    list.appendChild(d);
  });
  if (!currentRoomId && rooms.length > 0) selectRoom(rooms[0].id, rooms[0].name);
}
async function createRoomPrompt() { const n = prompt('Название комнаты:'); if (n && n.trim()) { await api('/api/rooms', { method: 'POST', body: JSON.stringify({ name: n.trim() }) }); await loadRooms(); } }
async function deleteRoom(id) { if (confirm('Удалить комнату?')) { await api('/api/rooms/' + id, { method: 'DELETE' }); if (currentRoomId === id) currentRoomId = null; await loadRooms(); } }
async function selectRoom(id, name) {
  switchTab('chat'); currentRoomId = id; currentRoomName = name; typingUsers = {}; reactionsState = {}; renderTyping(); clearReply();
  document.getElementById('active-room-name').textContent = name;
  document.getElementById('search-input').value = '';
  await loadRooms();
  const msgs = await api('/api/rooms/' + id + '/messages'), box = document.getElementById('messages-box'); box.innerHTML = ''; roomMessagesCache = []; renderPinnedBar(null);
  msgs.forEach(appendMessage); box.scrollTop = box.scrollHeight; document.getElementById('editor').innerHTML = loadDraft(id); connectWs(id);
}
function renderTyping() {
  const bar = document.getElementById('typing-bar'), names = Object.keys(typingUsers);
  if (names.length === 0) { bar.innerHTML = ''; return; }
  const dots = '<span class="inline-flex items-center ml-1"><i class="typing-dot"></i><i class="typing-dot"></i><i class="typing-dot"></i></span>';
  bar.innerHTML = names.length === 1 ? (names[0] + ' набирает ответ ' + dots) : (names.join(' и ') + ' формулируют мысли ' + dots);
}
function connectWs(id) {
  if (ws) ws.close();
  const st = document.getElementById('ws-status'), ob = document.getElementById('online-badge');
  ws = new WebSocket((location.protocol === 'https:' ? 'wss:' : 'ws:') + '//' + location.host + '/ws/' + id + '/' + encodeURIComponent(currentUser.username) + '?token=' + encodeURIComponent(token));
  ws.onopen = () => { st.textContent = 'В сети'; st.className = 'text-xs px-2.5 py-1 rounded-full bg-emerald-500/10 text-emerald-400'; };
  ws.onclose = () => { st.textContent = 'Переподключение...'; st.className = 'text-xs px-2.5 py-1 rounded-full bg-amber-500/10 text-amber-400'; if (currentRoomId === id && token) setTimeout(() => { if (currentRoomId === id && token) connectWs(id); }, 3000); };
  ws.onmessage = (e) => {
    const data = JSON.parse(e.data);
    if (data.type === 'online') { ob.textContent = data.users.length + ' онлайн'; ob.title = 'В канале: ' + data.users.join(', '); return; }
    if (data.type === 'typing') {
      if (data.user === currentUser.username) return;
      typingUsers[data.user] = true; renderTyping();
      clearTimeout(typingTimers[data.user]);
      typingTimers[data.user] = setTimeout(() => { delete typingUsers[data.user]; renderTyping(); }, 2500);
      return;
    }
    if (data.type === 'pin') { renderPinnedBar(data.pinned); return; }
    if (data.type === 'reaction') { applyReaction(data.msg_id, data.emoji, data.user); return; }
    if (data.type === 'edit') {
      const el = document.getElementById('msg-text-' + data.msg_id);
      const badge = document.getElementById('msg-edited-' + data.msg_id);
      if (el) el.innerHTML = formatMentions(data.text);
      if (badge) { badge.classList.remove('hidden');document.getElementById('edit-user-modal').style.display='flex'; if (data.old_text) badge.title = 'Было: ' + data.old_text; }
      return;
    }
    if (data.type === 'error') { alert(data.detail || 'Действие запрещено'); return; }
    if (data.type === 'hide') {
      const row = document.getElementById('msg-row-' + data.msg_id), el = document.getElementById('msg-text-' + data.msg_id), dimBadge = document.getElementById('msg-dimmed-' + data.msg_id), editBadge = document.getElementById('msg-edited-' + data.msg_id);
      if (row) { row.classList.add('msg-dimmed'); row.querySelectorAll('img').forEach(im => im.remove()); row.querySelectorAll('.author-msg-btn').forEach(b => b.remove()); }
      if (el) el.innerHTML = data.text;
      if (editBadge) editBadge.classList.add('hidden');document.getElementById('edit-user-modal').style.display='none';
      if (dimBadge) { dimBadge.textContent = '(скрыто модератором)'; dimBadge.classList.remove('hidden');document.getElementById('edit-user-modal').style.display='flex'; }
      const cached = roomMessagesCache.find(x => x.id === data.msg_id);
      if (cached) { cached.text = data.text; cached.image_url = null; cached.old_text = null; cached.is_edited = false; cached.is_dimmed = true; cached.is_moderated = true; }
      if (pinnedMsgId === data.msg_id) renderPinnedBar(null);
      return;
    }
    if (data.type === 'dim') {
      const row = document.getElementById('msg-row-' + data.msg_id);
      const badge = document.getElementById('msg-dimmed-' + data.msg_id);
      if (row) row.classList.toggle('msg-dimmed', !!data.is_dimmed);
      if (badge) badge.classList.toggle('hidden', !data.is_dimmed);
      return;
    }
    delete typingUsers[data.user]; renderTyping();
    if (data.user !== currentUser.username) { const mentioned = (data.text || '').toLowerCase().includes('@' + currentUser.username.toLowerCase()); playPing(); if (mentioned) setTimeout(playPing, 160); if (document.hidden) { unreadCount++; document.title = (mentioned ? '[@] ' : '') + '(' + unreadCount + ') MyChat'; } }
    const b = document.getElementById('messages-box');
    const nearBottom = (b.scrollHeight - b.scrollTop - b.clientHeight) < 140;
    appendMessage(data);
    if (nearBottom || data.user === currentUser.username) b.scrollTop = b.scrollHeight;
  };
}
function sendReaction(msgId, emoji) {
  if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: 'react', msg_id: msgId, emoji: emoji }));
}
function applyReaction(msgId, emoji, user) {
  if (!reactionsState[msgId]) reactionsState[msgId] = {};
  if (!reactionsState[msgId][emoji]) reactionsState[msgId][emoji] = new Set();
  const set = reactionsState[msgId][emoji];
  if (set.has(user)) set.delete(user); else set.add(user);
  const wrap = document.getElementById('reacts-' + msgId);
  if (!wrap) return;
  ['👍', '❤️', '🔥', '😂'].forEach(em => {
    const btn = wrap.querySelector('[data-em="' + em + '"]');
    const cnt = reactionsState[msgId][em] ? reactionsState[msgId][em].size : 0;
    const active = reactionsState[msgId][em] && reactionsState[msgId][em].has(currentUser.username);
    btn.className = 'react-btn' + (active ? ' active' : '');
    btn.textContent = cnt > 0 ? (em + ' ' + cnt) : em;
  });
}
function editMsg(id) {
  const el = document.getElementById('msg-text-' + id);
  const next = prompt('Изменить сообщение:', el ? el.innerText : '');
  if (next !== null && next.trim() && ws && ws.readyState === WebSocket.OPEN) {
    ws.send(JSON.stringify({ type: 'edit', msg_id: id, text: next.trim() }));
  }
}
let pinnedMsgId = null;
function renderPinnedBar(p) {
  const bar = document.getElementById('pinned-bar'), u = document.getElementById('pinned-user'), t = document.getElementById('pinned-text'), ub = document.getElementById('unpin-btn');
  if (!bar) return;
  if (!p) { pinnedMsgId = null; bar.classList.add('hidden');document.getElementById('edit-user-modal').style.display='none'; return; }
  pinnedMsgId = p.id;
  const tmp = document.createElement('div'); tmp.innerHTML = p.text || '';
  u.textContent = p.user;
  t.textContent = tmp.innerText.trim() || '[Изображение]';
  bar.classList.remove('hidden');document.getElementById('edit-user-modal').style.display='flex';
  if (ub) ub.classList.toggle('hidden', currentUser.role !== 'admin' && currentUser.role !== 'moderator');
}
function pinMsg(id) { if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: 'pin', msg_id: id })); }
function scrollToPinned() {
  if (!pinnedMsgId) return;
  const el = document.getElementById('msg-row-' + pinnedMsgId);
  if (el) { el.scrollIntoView({ behavior: 'smooth', block: 'center' }); el.style.outline = '2px solid #6366f1'; setTimeout(() => el.style.outline = '', 1500); }
}
function hideMsg(id) { if (confirm('Скрыть содержание этого сообщения заглушкой?') && ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: 'hide', msg_id: id })); }
function dimMsg(id) {
  if (ws && ws.readyState === WebSocket.OPEN) {
    ws.send(JSON.stringify({ type: 'dim', msg_id: id }));
  }
}
function setReply(id, user) {
  const el = document.getElementById('msg-text-' + id);
  const txt = (el ? el.innerText : '').trim().slice(0, 120) || '[Изображение]';
  pendingReply = { user: user, text: txt };
  document.getElementById('reply-preview-user').textContent = user;
  document.getElementById('reply-preview-text').textContent = txt;
  document.getElementById('reply-preview-box').classList.remove('hidden');document.getElementById('edit-user-modal').style.display='flex';
  document.getElementById('editor').focus();
}
function clearReply() {
  pendingReply = null;
  const b = document.getElementById('reply-preview-box');
  if (b) b.classList.add('hidden');document.getElementById('edit-user-modal').style.display='none';
}
function exportHistory() {
  if (!roomMessagesCache.length) { alert('В этой комнате пока нет сообщений для сохранения'); return; }
  const lines = ['История канала: ' + currentRoomName, 'Дата выгрузки: ' + new Date().toLocaleString('ru-RU'), '='.repeat(45), ''];
  roomMessagesCache.forEach(m => {
    const tmp = document.createElement('div'); tmp.innerHTML = m.text || '';
    const cleanText = tmp.innerText.trim() || (m.image_url ? '[Изображение]' : '');
    const flags = m.is_moderated ? ' [скрыто модератором]' : ((m.is_edited ? ' [изменено]' : '') + (m.is_dimmed ? ' [отозвано]' : ''));
    if (m.reply_to_user) lines.push('  > В ответ ' + m.reply_to_user + ': ' + (m.reply_to_text || ''));
    lines.push('[' + (m.time || '--:--') + '] ' + m.user + flags + ': ' + cleanText);
  });
  const blob = new Blob([lines.join('\n')], { type: 'text/plain;charset=utf-8' });
  const a = document.createElement('a'); a.href = URL.createObjectURL(blob);
  a.download = 'chat_' + (currentRoomName || 'history').replace(/[^a-zA-Zа-яА-Я0-9_-]/g, '_') + '.txt';
  a.click();
}
function appendMessage(m) {
  roomMessagesCache.push(m);
  const box = document.getElementById('messages-box'), me = m.user === currentUser.username, item = document.createElement('div');
  if (m.id) item.id = 'msg-row-' + m.id;
  item.className = 'msg-anim msg-row flex items-start gap-3 ' + (me ? 'flex-row-reverse' : '') + (m.is_dimmed ? ' msg-dimmed' : '');
  const av = '<div class="avatar" style="background:' + getAvatarColor(m.user) + '">' + m.user.slice(0, 2) + '</div>';
  const img = m.image_url ? '<img src="' + m.image_url + '" onclick="openLightbox(this.src)" />' : '';
  const actions = m.id ? '<span class="msg-actions inline-flex items-center gap-1 ml-1">' +
    '<button type="button" onclick="setReply(' + m.id + ', \'' + m.user.replace(/'/g, "\\'") + '\')" title="Ответить на сообщение" class="text-xs text-slate-400 hover:text-white cursor-pointer px-1">'+renderLucideIcon('reply',13)+'</button>' +
    ((me && !m.is_moderated) ? '<button type="button" onclick="editMsg(' + m.id + ')" title="Изменить текст" class="author-msg-btn text-xs text-slate-400 hover:text-white cursor-pointer px-1">'+renderLucideIcon('pencil',13)+'</button>' +
    '<button type="button" onclick="dimMsg(' + m.id + ')" title="Затемнить / вернуть (сохраняет контекст диалога)" class="author-msg-btn text-xs text-slate-400 hover:text-white cursor-pointer px-1">'+renderLucideIcon('eye',13)+'</button>' : '') +
    ((currentUser.role === 'admin' || currentUser.role === 'moderator') ? (!m.is_moderated ? '<button type="button" onclick="pinMsg(' + m.id + ')" title="Закрепить вверху канала" class="author-msg-btn text-xs text-slate-400 hover:text-amber-300 cursor-pointer px-1">'+renderLucideIcon('pin',13)+'</button>' : '') + '<button type="button" onclick="hideMsg(' + m.id + ')" title="Скрыть содержание (Модерация)" class="text-xs text-amber-400 hover:text-amber-300 cursor-pointer px-1">'+renderLucideIcon('ban',13)+'</button>' : '') + '</span>' : '';
  const badges = '<span id="msg-edited-' + m.id + '" class="' + (m.is_edited ? '' : 'hidden ') + 'text-xs text-slate-400 cursor-help">(изменено)</span>' +
    '<span id="msg-dimmed-' + m.id + '" class="' + (m.is_dimmed ? '' : 'hidden ') + 'text-xs text-slate-400">' + (m.is_moderated ? '(скрыто модератором)' : '(отозвано)') + '</span>';
  const reacts = m.id ? '<div id="reacts-' + m.id + '" class="flex items-center gap-1 mt-1">' +
    ['👍', '❤️', '🔥', '😂'].map(em => '<button type="button" data-em="' + em + '" onclick="sendReaction(' + m.id + ', \'' + em + '\')" class="react-btn">' + em + '</button>').join('') + '</div>' : '';
  item.innerHTML = av + '<div class="flex flex-col ' + (me ? 'items-end' : 'items-start') + '"><div class="flex items-center gap-2 mb-1 px-1"><span class="text-xs font-semibold ' + (me ? 'text-indigo-400' : 'text-slate-300') + '">' + m.user + '</span><span class="text-xs text-slate-400">' + (m.time || '') + '</span>' + badges + actions + '</div>' +
    '<div class="msg-content px-3 py-2 rounded-xl text-sm max-w-2xl ' + (me ? 'bg-indigo-600 text-white' : 'bg-slate-800 text-slate-100 border border-slate-700') + '">' + (m.reply_to_user ? '<div class="reply-quote"><div class="font-semibold text-indigo-300">' + m.reply_to_user + '</div><div class="truncate opacity-80">' + (m.reply_to_text || '') + '</div></div>' : '') + '<div id="msg-text-' + m.id + '">' + formatMentions(m.text || '') + '</div>' + img + '</div>' + reacts + '</div>';
  box.appendChild(item);
  if (m.is_pinned && !m.is_moderated) renderPinnedBar({ id: m.id, user: m.user, text: m.text });
  if (m.id && m.reactions) {
    Object.entries(m.reactions).forEach(([em, users]) => {
      (users || []).forEach(u => applyReaction(m.id, em, u));
    });
  }
}
function filterMessages() {
  const q = document.getElementById('search-input').value.trim().toLowerCase();
  document.querySelectorAll('.msg-row').forEach(el => { el.classList.toggle('hidden', q && !el.textContent.toLowerCase().includes(q)); });
}
function insertEmoji(e) { const ed = document.getElementById('editor'); ed.focus(); document.execCommand('insertText', false, e); }
function toggleLargeText() { const s = window.getSelection().toString() || prompt('Крупный заголовок:'); if (s) document.execCommand('insertHTML', false, '<span class="text-lg font-bold">' + s.replace(/</g, '&lt;') + '</span>&nbsp;'); }
function formatDoc(c) { document.execCommand(c, false, null); document.getElementById('editor').focus(); }
function insertCode() { const c = window.getSelection().toString() || prompt('Код:'); if (c) document.execCommand('insertHTML', false, '<code>' + c.replace(/</g, '&lt;') + '</code>&nbsp;'); }
function insertLink() { const u = prompt('Ссылка:'); if (u) document.execCommand('insertHTML', false, '<a href="' + u + '" target="_blank">' + (window.getSelection().toString() || u) + '</a>&nbsp;'); }
async function uploadSelectedFile(file) {
  if (!file) return;
  const fd = new FormData(); fd.append('file', file, file.name || 'image.png');
  try {
    const res = await api('/api/upload', { method: 'POST', body: fd });
    pendingImageUrl = res.url || res.image_url || ('/uploads/' + res.filename);
    document.getElementById('pending-image-preview').src = pendingImageUrl;
    document.getElementById('pending-image-box').classList.remove('hidden');document.getElementById('edit-user-modal').style.display='flex';
  } catch (err) { alert('Ошибка загрузки: ' + err.message); }
}
document.getElementById('editor').onpaste = async (e) => {
  for (const it of (e.clipboardData || e.originalEvent.clipboardData).items) {
    if (it.type.indexOf('image') === 0) { e.preventDefault(); await uploadSelectedFile(it.getAsFile()); }
  }
};
function clearPendingImage() { pendingImageUrl = null; document.getElementById('pending-image-box').classList.add('hidden');document.getElementById('edit-user-modal').style.display='none'; document.getElementById('file-picker').value = ''; }
document.getElementById('editor').oninput = () => {
  saveDraft(currentRoomId, document.getElementById('editor').innerHTML);
  const now = Date.now();
  if (ws && ws.readyState === WebSocket.OPEN && now - lastTypingSent > 1200) { ws.send(JSON.stringify({ type: 'typing' })); lastTypingSent = now; }
};
document.getElementById('editor').onkeydown = (e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); sendMessage(); } };
function sendMessage() {
  if (!ws || ws.readyState !== WebSocket.OPEN) return;
  const ed = document.getElementById('editor'), html = ed.innerHTML.trim();
  if (!html && !pendingImageUrl) return;
  ws.send(JSON.stringify({ type: 'message', text: html, image_url: pendingImageUrl, reply_to_user: pendingReply ? pendingReply.user : null, reply_to_text: pendingReply ? pendingReply.text : null })); ed.innerHTML = ''; saveDraft(currentRoomId, ''); clearPendingImage(); clearReply();
}
async function loadUsers() {
  const isStaff = currentUser.role === 'admin' || currentUser.role === 'moderator';
  const bb = document.getElementById('backup-btn'); if (bb) { bb.classList.remove('hidden');document.getElementById('edit-user-modal').style.display='flex'; bb.style.display = currentUser.role === 'admin' ? 'inline-flex' : 'none'; }
  const cf=document.getElementById('create-user-form');if(cf)cf.classList.toggle('hidden',!isStaff);const roleSel = document.getElementById('new-user-role');
  if (roleSel && currentUser.role !== 'admin') roleSel.innerHTML = '<option value="user">user (Пользователь)</option>';
  const users = await api('/api/directory'), list = document.getElementById('users-list'); list.innerHTML = '';
  const roleLabels = { admin: 'админ', moderator: 'модератор', user: 'сотрудник' };
  users.forEach(u => {
    const canManage = isStaff && (currentUser.role === 'admin' || u.role === 'user');
    const stHtml = u.is_online
      ? '<span class="text-xs text-emerald-400 font-medium"> В сети</span>'
      : '<span class="text-xs text-slate-400">' + (u.last_seen ? 'Был(а): ' + u.last_seen : 'Ещё не заходил(а)') + '</span>';
    const r = document.createElement('div'); r.className = 'bg-slate-950 border border-slate-800 rounded-lg px-4 py-3 flex items-center justify-between gap-3';
    r.innerHTML = '<div class="flex items-center gap-3 min-w-0"><div class="avatar" style="background:' + getAvatarColor(u.username, u.role) + '">' + u.username.slice(0, 2) + '</div><div><div class="font-medium text-sm text-white">' + u.username + ' <span class="text-xs text-slate-400 font-normal">(' + (roleLabels[u.role] || u.role) + ')</span></div>' + stHtml + '</div></div>' +
      '<div class="flex items-center gap-2 shrink-0">' + (canManage ? '<button onclick="openEditUser(' + u.id + ', \'' + u.username + '\')" class="px-2.5 py-1 text-xs bg-slate-800 text-slate-200 rounded cursor-pointer">Редактировать</button>' : '') +
      (currentUser.role === 'admin' && u.username !== currentUser.username ? '<button onclick="deleteUser(' + u.id + ', \'' + u.username + '\')" class="px-2.5 py-1 text-xs bg-red-500/10 text-red-400 rounded cursor-pointer">Удалить</button>' : '') + '</div>';
    list.appendChild(r);
  });
}
document.getElementById('create-user-form').onsubmit = async (e) => {
  e.preventDefault();
  try {
    await api('/api/users', { method: 'POST', body: JSON.stringify({ username: document.getElementById('new-user-name').value.trim(), password: document.getElementById('new-user-pass').value, role: document.getElementById('new-user-role').value }) });
    document.getElementById('new-user-name').value = ''; document.getElementById('new-user-pass').value = ''; await loadUsers();
  } catch (err) { alert(err.message); }
};
async function changeUserPass(id, name) { const p = prompt('Новый пароль для ' + name + ' (минимум 4 символа):'); if (p !== null) { try { await api('/api/users/' + id + '/password', { method: 'PUT', body: JSON.stringify({ password: p.trim() }) }); alert('Пароль обновлен'); } catch (e) { alert('Ошибка: ' + e.message); } } }
async function deleteUser(id, name) { if (confirm('Удалить ' + name + '?')) { await api('/api/users/' + id, { method: 'DELETE' }); await loadUsers(); } }
if (token) initApp();





async function downloadBackup() {
  const btn = document.getElementById('backup-btn');
  if (btn) { btn.disabled = true; btn.textContent = '⏳ Выгрузка...'; }
  try {
    const data = await api('/api/admin/backup');
    const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = 'mychat_backup_' + new Date().toISOString().slice(0, 10) + '.json';
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(a.href);
    const t = document.createElement('div');
    t.style.cssText = 'position:fixed;bottom:20px;right:20px;z-index:9999;background:#059669;color:#fff;padding:12px 18px;border-radius:12px;box-shadow:0 10px 25px rgba(0,0,0,0.4);font-size:14px;font-weight:600;';
    t.textContent = '✅ Резервная копия БД скачана в папку Загрузки (' + (data.messages || []).length + ' сообщ.)';
    document.body.appendChild(t);
    setTimeout(() => t.remove(), 4500);
    if (btn) {
      btn.textContent = '✅ Скачано (' + (data.messages || []).length + ' сообщ.)';
      setTimeout(() => { btn.textContent = '💾 Резервная копия БД'; btn.disabled = false; }, 3500);
    }
  } catch (e) {
    if (btn) { btn.textContent = '💾 Резервная копия БД'; btn.disabled = false; }
    alert('Ошибка выгрузки: ' + e.message);
  }
}

function openEditUser(id,name){document.getElementById('edit-user-id').value=id;document.getElementById('edit-user-name').value=name;const sel=document.getElementById('edit-user-role');sel.innerHTML=currentUser.role==='admin'?'<option value=user>user (Пользователь)</option><option value=moderator>moderator (Модератор)</option><option value=admin>admin (Админ)</option>':'<option value=user>user (Пользователь)</option>';document.getElementById('edit-user-pass').value='';document.getElementById('edit-user-modal').classList.remove('hidden');document.getElementById('edit-user-modal').style.display='flex';}
function closeEditUser(){document.getElementById('edit-user-modal').classList.add('hidden');document.getElementById('edit-user-modal').style.display='none';}
document.getElementById('edit-user-form').onsubmit=async(e)=>{e.preventDefault();const id=document.getElementById('edit-user-id').value;try{await api('/api/users/'+id,{method:'PUT',body:JSON.stringify({username:document.getElementById('edit-user-name').value.trim(),role:document.getElementById('edit-user-role').value,password:document.getElementById('edit-user-pass').value})});closeEditUser();await loadUsers();}catch(err){alert(err.message);}};
