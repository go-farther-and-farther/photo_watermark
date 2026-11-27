const byId = (id) => document.getElementById(id);
const make = (tag, text, className) => {
  const element = document.createElement(tag);
  if (text) element.textContent = text;
  if (className) element.className = className;
  return element;
};

const sides = ['a', 'b'];
const comparison = {a: null, b: null};
const marked = new Set();
const view = {zoom: 1, x: 0, y: 0};
let activeSide = 'a';
let activeGroup;
let drag;

function scoreText(frame) {
  return frame.relative === null ? frame.decision : `${Math.round(frame.relative * 100)}% · ${frame.decision}`;
}

function updateTargets() {
  for (const side of sides) {
    byId(`target-${side}`).setAttribute('aria-pressed', String(side === activeSide));
  }
  for (const button of byId('shots').querySelectorAll('.shot-preview')) {
    const positions = sides.filter((side) => comparison[side]?.id === Number(button.dataset.frame));
    button.classList.toggle('in-comparison', positions.length > 0);
    button.querySelector('.positions').textContent = positions.join(' / ').toUpperCase();
  }
}

function showFrame(side, frame) {
  comparison[side] = frame;
  const image = byId(`image-${side}`);
  const status = byId(`status-${side}`);
  byId(`name-${side}`).textContent = frame?.name ?? '';
  byId(`score-${side}`).textContent = frame ? scoreText(frame) : '';
  image.hidden = true;
  status.hidden = false;
  status.textContent = frame ? '载入预览…' : '本组只有一张照片';
  image.onload = () => {
    image.hidden = false;
    status.hidden = true;
  };
  image.onerror = () => {
    status.textContent = '无法生成预览';
  };
  if (frame) {
    image.alt = frame.name;
    image.src = `/api/preview/${frame.id}`;
  } else {
    image.removeAttribute('src');
  }
}

function updateCandidates() {
  const count = activeGroup.frames.filter((frame) => marked.has(frame.id)).length;
  byId('candidate-count').textContent = `已标记 ${count} 张`;
  byId('copy').disabled = count === 0;
  byId('copy-status').hidden = true;
  byId('copy-fallback').hidden = true;
}

function makeShot(frame) {
  const shot = make('article', '', 'shot');
  const button = make('button', '', 'shot-preview');
  button.type = 'button';
  button.dataset.frame = frame.id;
  button.setAttribute('aria-label', `预览 ${frame.name}`);
  const image = make('img');
  image.alt = '';
  image.loading = 'lazy';
  image.draggable = false;
  image.addEventListener('error', () => image.replaceWith(make('span', '无预览', 'missing')));
  image.src = `/api/thumb/${frame.id}`;
  button.append(image, make('span', '', 'positions'));
  button.addEventListener('click', () => {
    if (comparison[activeSide]?.id !== frame.id) showFrame(activeSide, frame);
    updateTargets();
  });

  const details = make('div', '', 'shot-details');
  const name = make('strong', frame.name, 'shot-name');
  name.title = frame.name;
  const rating = make('span', scoreText(frame), 'rating');
  rating.classList.toggle('soft', ['糊', '软'].includes(frame.decision));
  const exposure = [frame.shutter === '-' ? '' : `${frame.shutter}s`,
    frame.fnum === '-' ? '' : `f/${frame.fnum}`,
    frame.iso === '-' ? '' : `ISO ${frame.iso}`].filter(Boolean).join(' · ');
  details.append(name, rating);
  if (exposure) details.append(make('small', exposure));

  const mark = make('label', '超分候选', 'mark');
  const checkbox = make('input');
  checkbox.type = 'checkbox';
  checkbox.checked = marked.has(frame.id);
  checkbox.setAttribute('aria-label', `标记 ${frame.name} 为超分候选`);
  checkbox.addEventListener('change', () => {
    if (checkbox.checked) marked.add(frame.id);
    else marked.delete(frame.id);
    updateCandidates();
  });
  mark.prepend(checkbox);
  shot.append(button, details, mark);
  return shot;
}

function selectGroup(group, selectedButton) {
  activeGroup = group;
  activeSide = 'a';
  for (const button of byId('groups').children) {
    button.setAttribute('aria-pressed', String(button === selectedButton));
  }
  byId('group-meta').textContent = `${group.frames.length} 张 · ${group.time === '-' ? '无拍摄时间' : group.time}`;
  const notes = byId('exposure-note');
  notes.textContent = group.notes.join(' · ');
  notes.hidden = group.notes.length === 0;
  byId('shots').replaceChildren(...group.frames.map(makeShot));
  const best = group.frames.reduce((current, frame) =>
    (frame.relative ?? -1) > (current.relative ?? -1) ? frame : current);
  showFrame('a', best);
  showFrame('b', group.frames.find((frame) => frame.id !== best.id) ?? null);
  updateTargets();
  updateCandidates();
  resetView();
}

function showWorkspace(scan) {
  if (!scan.groups.length) {
    byId('loading-text').textContent = '目录里没有可查看的 RAW、JPEG 或 PNG 照片。';
    byId('scan-progress').hidden = true;
    return;
  }
  byId('loading').hidden = true;
  byId('workspace').hidden = false;
  byId('group-count').textContent = `${scan.groups.length} 组 · ${scan.total} 张`;
  const groupList = byId('groups');
  for (const group of scan.groups) {
    const button = make('button', '', 'group');
    button.type = 'button';
    button.append(make('strong', group.frames.length === 1 ? '单张' : `连拍 ${group.id}`),
      make('span', `${group.frames.length} 张`, 'group-size'),
      make('small', group.time === '-' ? group.frames[0].name : group.time));
    button.addEventListener('click', () => selectGroup(group, button));
    groupList.append(button);
  }
  const first = scan.groups.findIndex((group) => group.frames.length > 1);
  groupList.children[Math.max(first, 0)].click();
}

async function loadScan() {
  try {
    const response = await fetch('/api/scan');
    if (!response.ok) throw new Error('工作台连接已断开。');
    const scan = await response.json();
    byId('folder').textContent = scan.folder;
    if (scan.state === 'error') throw new Error(`无法扫描照片。${scan.error}`);
    if (scan.state === 'ready') {
      showWorkspace(scan);
      return;
    }
    if (scan.total) {
      byId('scan-progress').max = scan.total;
      byId('scan-progress').value = scan.done;
      byId('loading-text').textContent = `正在分析锐度 · ${scan.done} / ${scan.total}`;
    }
    setTimeout(loadScan, 300);
  } catch (error) {
    byId('loading-text').textContent = error.message;
    byId('scan-progress').hidden = true;
  }
}

function paintView() {
  const limit = (view.zoom - 1) / 2;
  view.x = Math.max(-limit, Math.min(limit, view.x));
  view.y = Math.max(-limit, Math.min(limit, view.y));
  for (const side of sides) {
    byId(`area-${side}`).classList.toggle('pannable', view.zoom > 1);
    byId(`image-${side}`).style.transform = `translate(${view.x * 100}%, ${view.y * 100}%) scale(${view.zoom})`;
  }
  byId('zoom-value').value = `${Math.round(view.zoom * 100)}%`;
  byId('zoom-out').disabled = view.zoom === 1;
  byId('zoom-in').disabled = view.zoom === 4;
}

function zoomBy(factor) {
  view.zoom = Math.max(1, Math.min(4, view.zoom * factor));
  paintView();
}

function resetView() {
  Object.assign(view, {zoom: 1, x: 0, y: 0});
  paintView();
}

for (const side of sides) {
  byId(`target-${side}`).addEventListener('click', () => {
    activeSide = side;
    updateTargets();
  });
  const area = byId(`area-${side}`);
  area.addEventListener('wheel', (event) => {
    if (!comparison[side] || event.deltaY === 0) return;
    event.preventDefault();
    zoomBy(event.deltaY < 0 ? 1.2 : 1 / 1.2);
  }, {passive: false});
  area.addEventListener('pointerdown', (event) => {
    if (view.zoom === 1 || !comparison[side] || event.button !== 0 || drag) return;
    drag = {id: event.pointerId, x: event.clientX, y: event.clientY};
    area.setPointerCapture(event.pointerId);
  });
  area.addEventListener('pointermove', (event) => {
    if (event.pointerId !== drag?.id) return;
    view.x += (event.clientX - drag.x) / area.clientWidth;
    view.y += (event.clientY - drag.y) / area.clientHeight;
    drag.x = event.clientX;
    drag.y = event.clientY;
    paintView();
  });
  area.addEventListener('lostpointercapture', () => { drag = null; });
}

byId('zoom-out').addEventListener('click', () => zoomBy(1 / 1.2));
byId('zoom-in').addEventListener('click', () => zoomBy(1.2));
byId('reset-zoom').addEventListener('click', resetView);
byId('copy').addEventListener('click', async () => {
  const text = activeGroup.frames.filter((frame) => marked.has(frame.id))
    .map((frame) => `"${frame.path}"`).join(' ');
  const status = byId('copy-status');
  try {
    await navigator.clipboard.writeText(text);
    status.textContent = '路径已复制，可粘贴到超分窗口的选图对话框。';
  } catch {
    const fallback = byId('copy-fallback');
    fallback.value = text;
    fallback.hidden = false;
    fallback.select();
    status.textContent = '请按 Ctrl+C 复制选中的路径。';
  }
  status.hidden = false;
});

loadScan();
