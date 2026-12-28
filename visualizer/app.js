const state = { data: null, view: 'overview', query: '', filter: 'all' };
const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => [...document.querySelectorAll(selector)];

async function loadCase() {
  const response = await fetch('data/case.json');
  if (!response.ok) throw new Error(`case.json ${response.status}`);
  state.data = await response.json();
  renderAll();
}

function renderAll() {
  const { book, world, system } = state.data;
  $('#overview-chars').textContent = `${book.structuredChars.toLocaleString('en-US')} 字`;
  $('#world-count').textContent = world.length;
  $('#event-count').textContent = system.events;
  $('#commit-count').textContent = system.formalCommits.length;
  $('#chapter-total').textContent = book.structuredChapterCount;
  renderWorld(); renderChapters(); renderTimeline();
}

function renderWorld() {
  $('#world-grid').innerHTML = state.data.world.map((item) => `
    <article class="world-card"><span class="kind">${escapeHtml(item.kind)}</span><h3>${escapeHtml(item.name)}</h3><p>${escapeHtml(item.detail)}</p></article>
  `).join('');
}

function visibleChapters() {
  const all = state.data.chapters;
  let list = all;
  if (state.filter === 'early') list = all.slice(0, 10);
  if (state.filter === 'late') list = all.slice(-10);
  const query = state.query.trim().toLowerCase();
  if (query) list = list.filter((chapter) => `${chapter.number} ${chapter.title} ${chapter.excerpt}`.toLowerCase().includes(query));
  return list;
}

function renderChapters() {
  const list = visibleChapters();
  if (!list.length) { $('#chapter-list').innerHTML = '<div class="empty">没有匹配的章节。换一个标题或正文关键词试试。</div>'; return; }
  $('#chapter-list').innerHTML = list.map((chapter) => `
    <a class="chapter-row" href="${chapter.file}" target="_blank" rel="noopener">
      <span class="chapter-no">${String(chapter.number).padStart(2, '0')}</span>
      <span><strong class="chapter-title">${escapeHtml(chapter.title)}</strong><span class="chapter-excerpt">${escapeHtml(chapter.excerpt)}</span></span>
      <span class="chapter-chars">${Number(chapter.chars).toLocaleString('en-US')} 字</span>
      <span class="chapter-chars">结构化正文</span><span class="chapter-open">↗</span>
    </a>
  `).join('');
}

function renderTimeline() {
  $('#timeline-list').innerHTML = state.data.timeline.map((item, index) => `
    <article class="timeline-item"><span class="timeline-stage">0${index + 1} / ${escapeHtml(item.stage).toUpperCase()}</span><h3>${escapeHtml(item.label)}</h3><p>事件状态：${escapeHtml(item.event)}</p></article>
  `).join('');
}

function switchView(view) {
  state.view = view;
  $$('.view').forEach((node) => node.classList.toggle('active-view', node.id === view));
  $$('.nav-item').forEach((node) => node.classList.toggle('active', node.dataset.view === view));
  const labels = { overview: '项目总览', world: '世界书', chapters: '章节索引', timeline: 'Genesis 时间线' };
  $('#page-title').textContent = labels[view];
  window.scrollTo({ top: 0, behavior: 'smooth' });
}

function escapeHtml(value) {
  return String(value).replace(/[&<>'"]/g, (char) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;' }[char]));
}

document.addEventListener('click', (event) => {
  const nav = event.target.closest('[data-view]');
  if (nav) switchView(nav.dataset.view);
  const jump = event.target.closest('[data-jump]');
  if (jump) switchView(jump.dataset.jump);
  const filter = event.target.closest('[data-filter]');
  if (filter) { state.filter = filter.dataset.filter; $$('.filter-pill').forEach((node) => node.classList.toggle('active', node === filter)); renderChapters(); }
});

$('#chapter-search').addEventListener('input', (event) => { state.query = event.target.value; renderChapters(); });
$('#about-btn').addEventListener('click', () => $('#about-dialog').showModal());
$('#close-dialog').addEventListener('click', () => $('#about-dialog').close());
$('#about-dialog').addEventListener('click', (event) => { if (event.target === $('#about-dialog')) $('#about-dialog').close(); });

loadCase().catch((error) => {
  $('#sync-label').textContent = '数据加载失败，请使用本地 HTTP 服务';
  console.error(error);
});
