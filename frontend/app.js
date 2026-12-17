let token = localStorage.getItem('chat_token') || '', currentUser = null, currentRoomId = null, ws = null, pendingImageUrl = null;
function parseJwt(t) { try { return JSON.parse(atob(t.split('.')[1])); } catch (e) { return null; } }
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
  const err = document.getElementById('login-error'); err.classList.add('hidden');
  try {
    const d = await api('/api/login', { method: 'POST', body: JSON.stringify({ username: document.getElementById('login-username').value.trim(), password: document.getElementById('login-password').value }) });
    token = d.access_token; localStorage.setItem('chat_token', token); initApp();
  } catch (x) { err.textContent = x.message; err.classList.remove('hidden'); }
};
function logout() { localStorage.removeItem('chat_token'); token = ''; if (ws) ws.close(); document.getElementById('app-screen').classList.add('hidden'); document.getElementById('login-screen').classList.remove('hidden'); }
async function initApp() {
  const p = parseJwt(token); if (!p) return logout();
  currentUser = { username: p.sub, role: p.role || 'user' };
  document.getElementById('login-screen').classList.add('hidden'); document.getElementById('app-screen').classList.remove('hidden');
  document.getElementById('current-username').textContent = currentUser.username; document.getElementById('user-badge').textContent = currentUser.role;
  document.getElementById('nav-admin-btn').classList.toggle('hidden', currentUser.role !== 'admin');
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
    d.innerHTML = '<span class="truncate flex-1" onclick="selectRoom(' + r.id + ', \'' + r.name.replace(/'/g, "\\'") + '\')"># ' + r.name + '</span>' + (currentUser.role === 'admin' ? '<button onclick="deleteRoom(' + r.id + ')" class="text-xs px-1 text-red-300 cursor-pointer">✕</button>' : '');
    list.appendChild(d);
  });
  if (!currentRoomId && rooms.length > 0) selectRoom(rooms[0].id, rooms[0].name);
}
async function createRoomPrompt() { const n = prompt('Название комнаты:'); if (n && n.trim()) { await api('/api/rooms', { method: 'POST', body: JSON.stringify({ name: n.trim() }) }); await loadRooms(); } }
async function deleteRoom(id) { if (confirm('Удалить комнату?')) { await api('/api/rooms/' + id, { method: 'DELETE' }); if (currentRoomId === id) currentRoomId = null; await loadRooms(); } }
async function selectRoom(id, name) {
  switchTab('chat'); currentRoomId = id; document.getElementById('active-room-name').textContent = name; await loadRooms();
  const msgs = await api('/api/rooms/' + id + '/messages'), box = document.getElementById('messages-box'); box.innerHTML = '';
  msgs.forEach(appendMessage); box.scrollTop = box.scrollHeight; connectWs(id);
}
function connectWs(id) {
  if (ws) ws.close();
  const st = document.getElementById('ws-status');
  ws = new WebSocket((location.protocol === 'https:' ? 'wss:' : 'ws:') + '//' + location.host + '/ws/' + id + '/' + encodeURIComponent(currentUser.username));
  ws.onopen = () => { st.textContent = 'В сети'; st.className = 'text-xs px-2.5 py-1 rounded-full bg-emerald-500/10 text-emerald-400'; };
  ws.onclose = () => { st.textContent = 'Отключен'; st.className = 'text-xs px-2.5 py-1 rounded-full bg-slate-800 text-slate-400'; };
  ws.onmessage = (e) => { appendMessage(JSON.parse(e.data)); const b = document.getElementById('messages-box'); b.scrollTop = b.scrollHeight; };
}
function getAvatarColor(name) {
  const colors = ['#4f46e5', '#0891b2', '#059669', '#d97706', '#dc2626', '#7c3aed', '#db2777'];
  let h = 0; for (let i = 0; i < name.length; i++) h = name.charCodeAt(i) + ((h << 5) - h);
  return colors[Math.abs(h) % colors.length];
}
function openLightbox(src) {
  const lb = document.createElement('div'); lb.id = 'lightbox';
  lb.innerHTML = '<img src="' + src + '" />'; lb.onclick = () => lb.remove();
  document.body.appendChild(lb);
}
function appendMessage(m) {
  const box = document.getElementById('messages-box'), me = m.user === currentUser.username, item = document.createElement('div');
  item.className = 'msg-anim flex items-start gap-3 ' + (me ? 'flex-row-reverse' : '');
  const av = '<div class="avatar" style="background:' + getAvatarColor(m.user) + '">' + m.user.slice(0, 2) + '</div>';
  const img = m.image_url ? '<img src="' + m.image_url + '" onclick="openLightbox(this.src)" />' : '';
  item.innerHTML = av + '<div class="flex flex-col ' + (me ? 'items-end' : 'items-start') + '"><div class="flex items-center gap-2 mb-1 px-1"><span class="text-xs font-semibold ' + (me ? 'text-indigo-400' : 'text-slate-300') + '">' + m.user + '</span><span class="text-xs text-slate-400">' + (m.time || '') + '</span></div>' +
    '<div class="msg-content px-3 py-2 rounded-xl text-sm max-w-2xl ' + (me ? 'bg-indigo-600 text-white' : 'bg-slate-800 text-slate-100 border border-slate-700') + '"><div>' + (m.text || '') + '</div>' + img + '</div></div>';
  box.appendChild(item);
}
function formatDoc(c) { document.execCommand(c, false, null); document.getElementById('editor').focus(); }
function insertCode() { const c = window.getSelection().toString() || prompt('Код:'); if (c) document.execCommand('insertHTML', false, '<code>' + c.replace(/</g, '&lt;') + '</code>&nbsp;'); }
function insertLink() { const u = prompt('Ссылка:'); if (u) document.execCommand('insertHTML', false, '<a href="' + u + '" target="_blank">' + (window.getSelection().toString() || u) + '</a>&nbsp;'); }
document.getElementById('editor').onpaste = async (e) => {
  for (const it of (e.clipboardData || e.originalEvent.clipboardData).items) {
    if (it.type.indexOf('image') === 0) {
      e.preventDefault(); const fd = new FormData(); fd.append('file', it.getAsFile(), 'paste.png');
      try {
        const res = await api('/api/upload', { method: 'POST', body: fd });
        pendingImageUrl = res.url || res.image_url || ('/uploads/' + res.filename);
        document.getElementById('pending-image-preview').src = pendingImageUrl; document.getElementById('pending-image-box').classList.remove('hidden');
      } catch (err) { alert('Ошибка: ' + err.message); }
    }
  }
};
function clearPendingImage() { pendingImageUrl = null; document.getElementById('pending-image-box').classList.add('hidden'); }
document.getElementById('editor').onkeydown = (e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); sendMessage(); } };
function sendMessage() {
  if (!ws || ws.readyState !== WebSocket.OPEN) return;
  const ed = document.getElementById('editor'), html = ed.innerHTML.trim();
  if (!html && !pendingImageUrl) return;
  ws.send(JSON.stringify({ text: html, image_url: pendingImageUrl })); ed.innerHTML = ''; clearPendingImage();
}
async function loadUsers() {
  const users = await api('/api/users'), list = document.getElementById('users-list'); list.innerHTML = '';
  users.forEach(u => {
    const r = document.createElement('div'); r.className = 'bg-slate-950 border border-slate-800 rounded-lg px-4 py-3 flex items-center justify-between';
    r.innerHTML = '<div class="flex items-center gap-3"><span class="font-medium text-sm text-white">' + u.username + '</span><span class="text-xs px-2 py-0.5 rounded bg-slate-800 text-slate-300">' + u.role + '</span></div>' +
      '<div class="flex items-center gap-2"><button onclick="changeUserPass(' + u.id + ', \'' + u.username + '\')" class="px-2.5 py-1 text-xs bg-slate-800 text-slate-200 rounded cursor-pointer">Сменить пароль</button>' +
      (u.username !== currentUser.username ? '<button onclick="deleteUser(' + u.id + ', \'' + u.username + '\')" class="px-2.5 py-1 text-xs bg-red-500/10 text-red-400 rounded cursor-pointer">Удалить</button>' : '') + '</div>';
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
async function changeUserPass(id, name) { const p = prompt('Новый пароль для ' + name + ':'); if (p) { await api('/api/users/' + id + '/password', { method: 'PUT', body: JSON.stringify({ password: p }) }); alert('Пароль обновлен'); } }
async function deleteUser(id, name) { if (confirm('Удалить ' + name + '?')) { await api('/api/users/' + id, { method: 'DELETE' }); await loadUsers(); } }
if (token) initApp();

