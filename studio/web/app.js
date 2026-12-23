'use strict';
const ui = Object.fromEntries([...document.querySelectorAll('[id]')].map(el => [el.id, el]));
const node = (tag, text = '') => Object.assign(document.createElement(tag), {textContent:text});
const pressed = (el, on) => el.setAttribute('aria-pressed', String(on));
let items = new Map(), selected = null, stars = false, signature = null;
let ref = null, mask = null, uploading = false, online = false, pending = false;
let running = false, own = null, last = null, timer, notice, revision = 0;
function toast(message) {
  clearTimeout(notice);
  ui.toast.textContent = message;
  ui.toast.hidden = false;
  notice = setTimeout(() => ui.toast.hidden = true, 5200);
}
async function api(path, data) {
  const options = {cache:'no-store'};
  if (data !== undefined) {
    const raw = data instanceof Blob;
    options.method = 'POST';
    options.headers = {'X-Studio':'1','Content-Type':raw ? data.type || 'application/octet-stream' : 'application/json'};
    options.body = raw ? data : JSON.stringify(data);
  }
  const response = await fetch('/api/' + path, options);
  const text = await response.text();
  let value;
  try { value = text ? JSON.parse(text) : {}; }
  catch { throw Error('服务响应异常：' + response.status); }
  if (!response.ok || value.error) throw Error(value.error || '请求失败：' + response.status);
  return value;
}
function controls() {
  const locked = pending || running || uploading || !online;
  for (const el of [ui.create, ui.send, ui.upscale, ui.more]) el.disabled = locked;
  for (const el of [ui.pick, ui.stencil, ui.removeRef, ui.removeMask, ui.reuse]) el.disabled = uploading;
  ui.connection.textContent = online ? '本地已连接' : '正在重连';
  ui.connection.classList.toggle('online', online);
  ui.progress.hidden = !(pending || running || uploading);
  ui.status.textContent = running ? '正在创作…' : uploading ? '读取图片中…' : '提交中…';
  ui.stop.hidden = !running;
  ui.extend.disabled = !last || stars;
  ui.more.hidden = !last || stars || !ui.extend.checked;
}
function gallery() {
  const cards = [];
  for (const item of items.values()) {
    if (stars && !item.favorite) continue;
    const card = node('button');
    card.className = 'card';
    card.title = item.prompt;
    const img = new Image();
    img.loading = 'lazy'; img.alt = item.prompt; img.src = item.url;
    card.append(img, node('span', (item.favorite ? '♥  ' : '') + (item.prompt || '高清作品')));
    card.onclick = () => detail(item.id);
    cards.push(card);
  }
  ui.gallery.replaceChildren(...cards);
  ui.total.textContent = cards.length;
  ui.empty.hidden = !!cards.length;
  ui.empty.textContent = stars ? '还没有收藏。打开作品，点击收藏即可保留。' : '从一句描述开始，新作品会出现在这里。';
  pressed(ui.stars, stars);
  controls();
}
ui.stars.onclick = () => { stars = !stars; gallery(); };
function lineage(item) {
  const seen = new Set(), path = [];
  while (item && !seen.has(item.id)) {
    seen.add(item.id); path.unshift(item); item = items.get(item.parent);
  }
  return path;
}
function detail(id) {
  const item = items.get(id);
  if (!item) return;
  if (selected !== id) ui.change.value = '';
  selected = id;
  ui.full.src = ui.download.href = item.url;
  ui.full.alt = item.prompt || '高清作品';
  ui.favorite.textContent = item.favorite ? '♥ 已收藏' : '♡ 收藏';
  pressed(ui.favorite, item.favorite);
  const path = lineage(item);
  const root = path[0].parent || path[0].id;
  ui.history.replaceChildren(); ui.messages.replaceChildren();
  let active;
  for (const version of [...items.values()].reverse()) {
    const first = lineage(version)[0];
    if ((first.parent || first.id) !== root) continue;
    const btn = node('button'), img = new Image();
    img.loading = 'lazy'; img.src = version.url; img.alt = version.prompt || '高清作品';
    btn.title = img.alt; btn.append(img); btn.onclick = () => detail(version.id);
    pressed(btn, version.id === id);
    if (version.id === id) active = btn;
    ui.history.append(btn);
  }
  for (const version of path) {
    ui.messages.append(node('small', new Date(version.created * 1000).toLocaleString('zh-CN')), node('p', version.prompt || '高清放大'));
  }
  if (!ui.detail.open) {
    ui.detail.append(ui.feedback);
    ui.detail.showModal();
  }
  ui.history.scrollLeft = active.offsetLeft - ui.history.offsetLeft;
  ui.messages.scrollTop = ui.messages.scrollHeight;
}
ui.close.onclick = () => ui.detail.close();
ui.detail.onclose = () => { selected = null; document.body.append(ui.feedback); };
ui.favorite.onclick = async () => {
  const id = selected;
  ui.favorite.disabled = true;
  try { await api('favorite', {id, favorite:!items.get(id).favorite}); await refresh(); }
  catch (err) { toast(err.message); }
  finally { ui.favorite.disabled = false; }
};
function assets(image, stencil = null) {
  ref = image; mask = stencil;
  ui.assets.hidden = ui.amount.hidden = ui.original.hidden = ui.stencil.hidden = !ref;
  ui.ratio.hidden = !!ref;
  ui.maskPic.hidden = ui.removeMask.hidden = !mask;
  ui.pick.textContent = ref ? '更换参考图' : '＋ 参考图';
  ui.stencil.textContent = mask ? '更换蒙版' : '＋ 蒙版';
  if (ref) { ui.refPic.src = ref.url; ui.size.textContent = ref.size; }
  else ui.refPic.removeAttribute('src');
  if (mask) ui.maskPic.src = mask.url;
  else ui.maskPic.removeAttribute('src');
  ui.extend.checked = false;
  controls();
}
async function loadImage(source, isMask = false) {
  if (uploading) return;
  uploading = true; controls();
  const local = source instanceof Blob;
  const url = local ? URL.createObjectURL(source) : source.url;
  try {
    const img = new Image(); img.src = url;
    await img.decode();
    const size = `${img.naturalWidth} × ${img.naturalHeight}`;
    if (isMask && ref?.size !== size) throw Error(`蒙版尺寸为 ${size}，请上传 ${ref?.size} 的蒙版`);
    const file = local ? await api('upload', source) : source;
    if (isMask) assets(ref, file);
    else assets({...file, size});
    toast(isMask ? '蒙版已添加' : '参考图已添加');
  } catch (err) { toast(err.name === 'EncodingError' ? '无法读取这张图片' : err.message); }
  finally { if (local) URL.revokeObjectURL(url); uploading = false; controls(); }
}
for (const input of [ui.ref, ui.mask]) input.onchange = () => {
  if (input.files[0]) loadImage(input.files[0], input === ui.mask);
  input.value = '';
};
ui.pick.onclick = () => ui.ref.click();
ui.stencil.onclick = () => ui.mask.click();
ui.removeRef.onclick = () => assets(null);
ui.removeMask.onclick = () => assets(ref);
ui.reuse.onclick = () => {
  const item = items.get(selected);
  ui.detail.close(); window.scrollTo(0, 0); ui.prompt.value = item.prompt;
  loadImage(item);
};
for (const range of [ui.strength, ui.editStrength]) range.oninput = () => range.nextElementSibling.value = range.value + '%';
async function refresh() {
  clearTimeout(timer);
  const current = ++revision;
  try {
    const state = await api('state');
    if (current !== revision) return;
    online = true;
    const changed = JSON.stringify(state.items);
    if (changed !== signature) {
      signature = changed;
      items = new Map(state.items.map(item => [item.id, item]));
      gallery();
      if (selected) detail(selected);
    }
    const job = state.job;
    running = job?.status === 'running';
    if (own && job?.id !== own.id) { own = null; toast('任务已切换，请查看作品集'); }
    if (own && !running) {
      const finished = own; own = null;
      if (job.status === 'done') {
        if (finished.from && selected === finished.from && ui.detail.open) detail(job.result);
        if (!finished.from) {
          last = {...finished.request, count:1};
          if (stars) { stars = false; gallery(); }
        }
        toast('创作完成，已加入作品集');
      } else {
        ui.extend.checked = false;
        toast(job.status === 'cancelled' ? '已停止' : job.error || '创作失败');
      }
    }
  } catch (err) {
    if (current !== revision) return;
    if (online || signature === null) toast('无法同步作品：' + err.message);
    online = false;
  } finally {
    if (current === revision) {
      controls(); timer = setTimeout(refresh, running ? 1100 : 4500);
    }
  }
}
async function submit(request, from = null) {
  if (pending || running || uploading || !online) return;
  if (!request.prompt && !request.upscale) return toast(from ? '请填写修改要求' : '请描述想创作的画面');
  pending = true; controls();
  try {
    const result = await api('generate', request);
    own = {id:result.id, request, from}; running = true;
  } catch (err) { toast(err.message); ui.extend.checked = false; }
  finally { pending = false; controls(); refresh(); }
}
ui.create.onclick = () => submit({prompt:ui.prompt.value.trim(), ref:ref?.id ?? null, mask:mask?.id ?? null,
  strength:Number(ui.strength.value)/100, ratio:ui.ratio.value, count:Number(ui.count.value), upscale:false});
function edit(upscale) {
  const item = items.get(selected);
  submit({prompt:upscale ? item.prompt || '高清放大' : ui.change.value.trim(), ref:item.id, mask:null,
    strength:Number(ui.editStrength.value)/100, ratio:ui.ratio.value, count:1, upscale}, item.id);
}
ui.send.onclick = () => edit(false);
ui.upscale.onclick = () => edit(true);
ui.stop.onclick = async () => {
  ui.stop.disabled = true; ui.extend.checked = false;
  try { await api('stop', {}); await refresh(); }
  catch (err) { toast(err.message); }
  finally { ui.stop.disabled = false; }
};
// 仅响应主动向下滚动或上滑手势；不使用可见性观察、布局事件或轮询发起续图。
ui.extend.checked = false;
ui.extend.onchange = () => {
  controls();
  if (ui.extend.checked) toast('在页面底部继续下滑，每次沿用上次创作设置生成 1 张');
};
ui.more.onclick = () => { if (last) submit(last); };
function next(event) {
  if (!event.isTrusted || !ui.extend.checked || ui.more.hidden || ui.more.disabled || !last) return;
  if (ui.detail.open || document.hidden || event.target.closest('textarea,select,input')) return;
  if (window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 8) submit(last);
}
let wheelTime = 0, startY = null;
window.addEventListener('wheel', event => {
  const gap = event.timeStamp - wheelTime; wheelTime = event.timeStamp;
  if (gap > 300 && event.deltaY > 0 && !event.ctrlKey) next(event);
}, {passive:true});
window.addEventListener('touchstart', e => { startY = e.touches[0].clientY; }, {passive:true});
window.addEventListener('touchend', e => {
  if (startY !== null && startY - e.changedTouches[0].clientY > 55) next(e);
  startY = null;
}, {passive:true});
controls(); refresh();
