let allMenus = [];
let parsedIndexMap = new Map();
const parsedCache = new Map();
let currentCount = 0;
const PAGE_SIZE = 20;

let defaultMenuIndex = 0;
let selectedMenuIndex = 0;
let selectedDateStr = null;
let viewMode = localStorage.getItem('ryousyoku_view_mode') === 'image' ? 'image' : 'text';

const MEAL_LABELS = [
  { key: 'breakfast', label: '朝食' },
  { key: 'lunch', label: '昼食' },
  { key: 'dinner', label: '夕食' },
];
const WEEKDAYS = ['日', '月', '火', '水', '木', '金', '土'];

function getTodayJST() {
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Asia/Tokyo',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).formatToParts(new Date());
  const map = Object.fromEntries(parts.map((p) => [p.type, p.value]));
  return `${map.year}-${map.month}-${map.day}`;
}

function parseIsoDate(dateStr) {
  const [y, m, d] = dateStr.split('-').map(Number);
  return { y, m, d, weekday: WEEKDAYS[new Date(Date.UTC(y, m - 1, d)).getUTCDay()] };
}

function hideLoading() {
  const overlay = document.getElementById('loading-overlay');
  if (overlay) {
    overlay.classList.add('hidden');
  }
}

async function initMenuPage() {
  try {
    const [menusRes, parsedRes] = await Promise.all([
      fetch('data/menus.json'),
      fetch('data/parsed/index.json').catch(() => null),
    ]);
    allMenus = await menusRes.json();

    if (parsedRes && parsedRes.ok) {
      const parsedIndex = await parsedRes.json();
      for (const entry of parsedIndex.menus || []) {
        parsedIndexMap.set(entry.filename, entry);
      }
    }
  } catch (err) {
    console.error('献立一覧の取得に失敗しました:', err);
    hideLoading();
    return;
  }

  if (allMenus.length === 0) {
    hideLoading();
    return;
  }

  // 現在の時刻に基づいて、「今週の献立」を決定する
  const now = new Date();
  defaultMenuIndex = 0;

  for (let i = 0; i < allMenus.length; i++) {
    const filename = allMenus[i].filename;
    const match = filename.match(/^(\d{4})(\d{2})(\d{2})-(\d{4})(\d{2})(\d{2})\.pdf$/);
    if (match) {
      const startDate = new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3]), 0, 0, 0);
      const endDate = new Date(Number(match[4]), Number(match[5]) - 1, Number(match[6]), 23, 59, 59);
      if (now >= startDate && now <= endDate) {
        defaultMenuIndex = i;
        break;
      }
    }
  }

  selectedMenuIndex = defaultMenuIndex;
  setupControls();
  await renderSelectedMenu();

  const listElement = document.getElementById('menu-list');
  listElement.innerHTML = '';
  document.getElementById('load-more-btn').addEventListener('click', renderMoreMenus);
  renderMoreMenus();
}

function setupControls() {
  const textBtn = document.getElementById('mode-btn-text');
  const imageBtn = document.getElementById('mode-btn-image');
  const backBtn = document.getElementById('back-to-latest-btn');

  textBtn.addEventListener('click', () => setViewMode('text'));
  imageBtn.addEventListener('click', () => setViewMode('image'));
  backBtn.addEventListener('click', async () => {
    selectedMenuIndex = defaultMenuIndex;
    selectedDateStr = null;
    await renderSelectedMenu();
  });
}

async function setViewMode(mode) {
  viewMode = mode === 'image' ? 'image' : 'text';
  localStorage.setItem('ryousyoku_view_mode', viewMode);
  await renderSelectedMenu();
}

async function fetchStructuredMenu(filename) {
  if (parsedCache.has(filename)) {
    return parsedCache.get(filename);
  }
  const entry = parsedIndexMap.get(filename);
  if (!entry || entry.status !== 'ready' || !entry.path) {
    return null;
  }
  try {
    const res = await fetch(`data/parsed/${entry.path}`);
    if (!res.ok) return null;
    const data = await res.json();
    parsedCache.set(filename, data);
    return data;
  } catch {
    return null;
  }
}

async function renderSelectedMenu() {
  const menu = allMenus[selectedMenuIndex];
  if (!menu) return;

  const baseName = menu.filename.replace('.pdf', '');
  const pngPath = `images/${baseName}.png`;
  const pdfPath = `files/${menu.filename}`;

  const headingEl = document.getElementById('latest-heading');
  const backBtn = document.getElementById('back-to-latest-btn');
  const periodEl = document.getElementById('latest-period');
  const pdfLinkEl = document.getElementById('latest-pdf-link');
  const textBtn = document.getElementById('mode-btn-text');
  const imageBtn = document.getElementById('mode-btn-image');
  const structuredView = document.getElementById('structured-menu-view');
  const imageView = document.getElementById('image-menu-view');
  const imageEl = document.getElementById('latest-image');

  const isDefault = selectedMenuIndex === defaultMenuIndex;
  headingEl.textContent = isDefault ? '今週の献立' : '選択中の献立';
  backBtn.hidden = isDefault;
  periodEl.textContent = menu.period;
  pdfLinkEl.href = pdfPath;

  const isText = viewMode === 'text';
  textBtn.classList.toggle('active', isText);
  textBtn.setAttribute('aria-selected', String(isText));
  imageBtn.classList.toggle('active', !isText);
  imageBtn.setAttribute('aria-selected', String(!isText));

  structuredView.hidden = !isText;
  imageView.hidden = isText;

  // 画像ソースは常に更新（モーダルや切替時にすぐ使えるように）
  imageEl.setAttribute('data-pdf', pdfPath);
  if (imageEl.getAttribute('src') !== pngPath) {
    imageEl.onload = hideLoading;
    imageEl.onerror = hideLoading;
    imageEl.src = pngPath;
  }

  if (!isText) {
    if (imageEl.complete) hideLoading();
    return;
  }

  const data = await fetchStructuredMenu(menu.filename);
  renderStructuredView(structuredView, data);
  hideLoading();
}

function renderStructuredView(container, data) {
  container.replaceChildren();

  if (!data || !Array.isArray(data.days) || data.days.length === 0) {
    const box = document.createElement('div');
    box.className = 'menu-unavailable';
    const msg = document.createElement('p');
    msg.textContent = 'この週の文字データはまだ準備されていません。';
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'switch-image-btn';
    btn.textContent = '画像で確認する';
    btn.addEventListener('click', () => setViewMode('image'));
    box.append(msg, btn);
    container.appendChild(box);
    return;
  }

  const today = getTodayJST();
  if (!selectedDateStr || !data.days.some((d) => d.date === selectedDateStr)) {
    const todayMatch = data.days.find((d) => d.date === today);
    selectedDateStr = todayMatch ? todayMatch.date : data.days[0].date;
  }

  // 曜日・日付ピル
  const selector = document.createElement('div');
  selector.className = 'day-selector';
  for (const day of data.days) {
    const { d, weekday } = parseIsoDate(day.date);
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'day-pill' + (day.date === selectedDateStr ? ' active' : '');
    btn.addEventListener('click', () => {
      selectedDateStr = day.date;
      renderStructuredView(container, data);
    });

    const wdSpan = document.createElement('span');
    wdSpan.className = 'day-pill-weekday';
    wdSpan.textContent = weekday;

    const numSpan = document.createElement('span');
    numSpan.className = 'day-pill-num';
    numSpan.textContent = String(d);

    btn.append(wdSpan, numSpan);
    selector.appendChild(btn);
  }
  container.appendChild(selector);

  // 選択中の日付見出し
  const activeDay = data.days.find((d) => d.date === selectedDateStr) || data.days[0];
  const parsedDate = parseIsoDate(activeDay.date);
  const dateHeading = document.createElement('h3');
  dateHeading.className = 'selected-date-label';
  dateHeading.textContent = `${parsedDate.m}月${parsedDate.d}日 ${parsedDate.weekday}曜日`;
  container.appendChild(dateHeading);

  // 朝・昼・夕カード
  for (const { key, label } of MEAL_LABELS) {
    const meal = activeDay.meals?.[key];
    const section = document.createElement('div');
    section.className = 'meal-section';

    const title = document.createElement('div');
    title.className = 'meal-title';
    title.textContent = label;
    section.appendChild(title);

    if (!meal || meal.status !== 'listed') {
      const empty = document.createElement('p');
      empty.className = 'meal-status-empty';
      empty.textContent = meal?.status === 'not_served' ? '提供なし' : '献立の記載がありません';
      section.appendChild(empty);
      container.appendChild(section);
      continue;
    }

    const options = meal.options || [];
    if (options.length > 1) {
      const grid = document.createElement('div');
      grid.className = 'meal-options-grid';
      for (const opt of options) {
        const card = document.createElement('div');
        card.className = 'meal-option-card';

        const idSpan = document.createElement('span');
        idSpan.className = 'meal-option-id';
        idSpan.textContent = opt.id;

        const itemsSpan = document.createElement('span');
        itemsSpan.className = 'meal-option-items';
        itemsSpan.textContent = (opt.items || []).join('・');

        card.append(idSpan, itemsSpan);
        grid.appendChild(card);
      }
      section.appendChild(grid);
    } else if (options.length === 1) {
      const dishList = document.createElement('p');
      dishList.className = 'dish-list';
      dishList.textContent = (options[0].items || []).join('・');
      section.appendChild(dishList);
    }

    if (Array.isArray(meal.common_items) && meal.common_items.length > 0) {
      const commonLabel = document.createElement('div');
      commonLabel.className = 'common-label';
      commonLabel.textContent = '共通の料理';
      const commonList = document.createElement('p');
      commonList.className = 'dish-list';
      commonList.textContent = meal.common_items.join('・');
      section.append(commonLabel, commonList);
    }

    if (Array.isArray(meal.notes)) {
      for (const note of meal.notes) {
        const noteEl = document.createElement('div');
        noteEl.className = 'meal-note';
        noteEl.textContent = note;
        section.appendChild(noteEl);
      }
    }

    container.appendChild(section);
  }

  if (Array.isArray(data.notices) && data.notices.length > 0) {
    const noticesEl = document.createElement('div');
    noticesEl.className = 'menu-notices';
    for (const notice of data.notices) {
      const p = document.createElement('p');
      p.textContent = notice;
      noticesEl.appendChild(p);
    }
    container.appendChild(noticesEl);
  }
}

function renderMoreMenus() {
  const listElement = document.getElementById('menu-list');
  const loadMoreBtn = document.getElementById('load-more-btn');

  const nextCount = Math.min(currentCount + PAGE_SIZE, allMenus.length);

  for (let i = currentCount; i < nextCount; i++) {
    const menu = allMenus[i];
    const li = document.createElement('li');
    const a = document.createElement('a');
    a.href = '#latest';
    a.textContent = menu.period;

    a.addEventListener('click', async (e) => {
      e.preventDefault();
      selectedMenuIndex = i;
      selectedDateStr = null;
      await renderSelectedMenu();
      document.getElementById('latest').scrollIntoView({ behavior: 'smooth' });
    });

    li.appendChild(a);
    listElement.appendChild(li);
  }

  currentCount = nextCount;
  loadMoreBtn.style.display = currentCount >= allMenus.length ? 'none' : 'block';
}

function openModal(imageSrc, pdfUrl) {
  const modal = document.getElementById('image-modal');
  const modalImage = document.getElementById('modal-image');
  const downloadBtn = document.getElementById('modal-download-btn');

  modalImage.src = imageSrc;
  downloadBtn.href = pdfUrl;
  modal.classList.add('active');
}

function setupModal() {
  const latestImage = document.getElementById('latest-image');
  const modal = document.getElementById('image-modal');
  const modalClose = document.getElementById('modal-close');

  latestImage.addEventListener('click', () => {
    const latestPdfPath = latestImage.getAttribute('data-pdf') || '';
    openModal(latestImage.src, latestPdfPath);
  });

  modalClose.addEventListener('click', () => {
    modal.classList.remove('active');
  });

  modal.addEventListener('click', (event) => {
    if (event.target === modal) {
      modal.classList.remove('active');
    }
  });
}

initMenuPage();
setupModal();
