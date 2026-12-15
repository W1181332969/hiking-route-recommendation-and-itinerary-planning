import { dayPhotos, enablePhotoViewer } from './scenery.mjs';
import { estimateLabel, paginateCandidates } from './candidates.mjs';
import { capacity, equipment, isCalendarDate, modeLabel } from './equipment.mjs';
import { getCandidatePlan, getAccount, getSaved, listSaved, loadEndpointPairs, loadRegions, logIn, logOut, previewPlan, recommendRoutes, registerAccount, savePlan, updateSaved } from './api.mjs';
import { closeRouteMap, openComparisonMap, openRouteMap, printMap, routeMapMarkup } from './route-map.mjs';
import { loadForecast, planDates, sunProtection } from './forecast.mjs';

const $ = (selector) => document.querySelector(selector);
const form = $('#preferences');
const dateInput = form.elements.date;
const dateError = $('#date-error');
const trip = $('#trip');
enablePhotoViewer(trip);
const output = $('#results');
const archive = $('#history');
const screens = { settings: 'intro-heading', candidates: 'results-heading', trip: 'trip-heading', saved: 'saved-heading' };
let suggestions = [];
let candidatePage = 0;
let candidateDetailsRequest;
let displayedCandidates = [];
let savedEntries = [];
let page = { screen: 'settings' };
let account = null;
let registering = false;
let signingOut = false;
const accountForm = $('#account-form');
const accountDialog = $('#account-dialog');
let adminLogin = false;

function setAccount(value) {
  account = value;
  $('#open-login').hidden = Boolean(account);
  $('#logout').hidden = !account;
  $('#account-name').hidden = !account;
  $('#account-name').textContent = account ? account.username + (account.role === 'admin' ? ' · 管理员' : '') : '';
  $('#review-link').hidden = account?.role !== 'admin';
  $('#review-login').hidden = account?.role === 'admin';
  $('[data-screen="saved"]').hidden = !account;
  $('#login-gate').hidden = Boolean(account);
  form.hidden = !account;
}

function setAccountMode(register) {
  registering = register;
  $('#account-title').textContent = register ? '注册账号' : '登录';
  $('#account-submit').textContent = register ? '注册并登录' : '登录';
  $('#account-switch').textContent = register ? '已有账号，去登录' : '注册新账号';
  accountForm.elements.password.minLength = register ? 12 : 1;
  accountForm.elements.password.autocomplete = register ? 'new-password' : 'current-password';
  $('#account-error').textContent = register ? '用户名可用英文字母、数字和下划线，密码至少 12 个字符。' : '';
}

function openLogin(forReview = false) {
  if (accountDialog.open) return;
  adminLogin = forReview === true;
  accountForm.reset();
  setAccountMode(false);
  $('#account-switch').hidden = adminLogin;
  accountForm.elements.username.readOnly = adminLogin;
  if (adminLogin) {
    $('#account-title').textContent = '管理员登录';
    accountForm.elements.username.value = 'admin';
    $('#account-error').textContent = '请使用本站管理员密码。登录成功后将打开路况审核。';
  }
  accountDialog.showModal();
}

function clearAccount() {
  setAccount(null);
  savedEntries = [];
  archive.replaceChildren();
  $('#print-sheet').replaceChildren();
  $('#days-note').textContent = '';
  suggestions = [];
  displayedCandidates = [];
  forecastRequest = undefined;
  regions.clear();
  pairsRequest?.abort();
  availablePairs = [];
  output.replaceChildren();
  trip.replaceChildren();
  const settings = { screen: 'settings' };
  window.history.replaceState({ hikingApiPage: settings }, '');
  showPage(settings);
}

$('#open-login').addEventListener('click', openLogin);
$('#review-login').addEventListener('click', () => openLogin(true));
$('#planner-login').addEventListener('click', openLogin);
$('#account-switch').addEventListener('click', () => setAccountMode(!registering));
$('#close-login').addEventListener('click', () => accountDialog.close());
accountForm.addEventListener('submit', async (event) => {
  event.preventDefault();
  const submit = $('#account-submit');
  submit.disabled = true;
  try {
    const credentials = Object.fromEntries(new FormData(accountForm));
    const previous = account;
    const next = await (registering ? registerAccount(credentials) : logIn(credentials));
    if (previous && previous.id !== next.id) clearAccount();
    setAccount(next);
    accountForm.reset();
    accountDialog.close();
    $('#account-status').hidden = true;
    if (adminLogin && account.role === 'admin') window.location.assign('/review');
    else void initialize();
  } catch (error) {
    $('#account-error').textContent = error.message;
  } finally {
    submit.disabled = false;
  }
});
$('#logout').addEventListener('click', async () => {
  if (signingOut) return;
  signingOut = true;
  try {
    await logOut();
    clearAccount();
  } catch (error) {
    $('#account-status').hidden = false;
    $('#account-status').textContent = error.message;
  } finally {
    signingOut = false;
  }
});
window.addEventListener('hiking-session-expired', () => {
  if (!account || signingOut) return;
  clearAccount();
  openLogin();
});
let forecastRequest;
let screenRequest;
let busyPage;
let regions = new Map();
let pairsRequest;
let availablePairs = [];

const esc = (input) => String(input).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
const minutes = (value) => `${Math.floor(value / 60) ? `${Math.floor(value / 60)} 小时 ` : ''}${value % 60 ? `${value % 60} 分` : ''}`.trim();
const localDate = (date) => {
  const offset = date.getTimezoneOffset() * 60000;
  return new Date(date.getTime() - offset).toISOString().slice(0, 10);
};
const ascentLabel = (value) => value === null ? '累计爬升待核实' : `累计爬升 ${value} 米`;
const brief = (day) => `${day.km} 公里 · ${ascentLabel(day.ascent)} · 约 ${minutes(day.minutes)} · ${estimateLabel([day])}`;
const sourceLabel = { demo: '模拟数据', published: '官方公开里程', osm: 'OSM 路网轨迹' };
const roadLabels = { closure: '已核实封闭', construction: '施工', track_error: '轨迹偏差', other: '其他路况' };
const noticeMarkup = (notices = []) => notices.map((notice) =>
  `<p class="callout road-notice">${roadLabels[notice.kind]} · ${esc(notice.summary)}
    <br>有效日期 ${esc(notice.valid_from)} 至 ${esc(notice.valid_through)}
    ${notice.evidence_url ? ` · <a href="${esc(notice.evidence_url)}" target="_blank" rel="noopener noreferrer">核实来源</a>` : ''}</p>`).join('');
function describeRegionDays() {
  const region = regions.get(form.elements.region.value);
  const max = region?.max_days?.[form.elements.mode.value] ?? 0;
  const routeCount = region?.route_count ?? 0;
  const catalogueCount = region?.catalog_count ?? 0;
  const count = [routeCount && `收录 ${routeCount} 条规划路线`, catalogueCount && `${catalogueCount} 条步道路段`].filter(Boolean).join('，');
  const coverage = max === 1 ? '当前徒步方式仅有 1 天资料。其他天数查不到路线时会尝试推荐可行天数。'
    : max > 1 ? `当前徒步方式收录 1 至 ${max} 天路线，具体结果还取决于每日上限和起终点。` : '';
  $('#days-note').textContent = [count && count + '。', coverage].filter(Boolean).join('');
}

const forecastKey = (plan) => [plan.route.id, plan.preferences.date, plan.preferences.days].join('/');

function weatherFor(plan) {
  if (plan.route.weatherPoint) return forecastRequest?.key === forecastKey(plan) ? forecastRequest : { rows: [] };
  return { rows: [], status: '这条路线暂无可用的天气参考点。' };
}

async function refreshForecast(plan) {
  const request = { key: forecastKey(plan), rows: [], status: '正在查询区域参考点的天气预报…' };
  forecastRequest = request;
  try {
    request.pending = loadForecast(plan.route.weatherPoint, planDates(plan.preferences));
    Object.assign(request, await request.pending);
    request.loadedAt = Date.now();
    request.status = request.rows.some(Boolean) ? '区域参考点的模型预报，山上天气可能不同。' : '所选日期暂无预报，当前天气仅供参考。预报范围含今天最多 16 天。';
  } catch {
    request.status = '天气查询失败。请检查网络后重试。';
  }
  if (forecastRequest !== request || page.screen !== 'trip' || forecastKey(page.plan) !== request.key) return;
  const content = $('#trip-view');
  const restoreRefreshFocus = document.activeElement?.id === 'refresh-weather';
  $('#trip-weather-signal').innerHTML = weatherSignal(page.plan);
  if (['weather', 'equipment'].includes(page.view)) content.innerHTML = tripContent(page.plan, page.view);
  if (restoreRefreshFocus) $('#refresh-weather')?.focus({ preventScroll: true });
}

async function renderCandidates(data, signal) {
  $('#route-region').textContent = regionLabel(regions.get(data.region)) ?? data.region;
  suggestions = [];
  output.textContent = '正在查询路线…';
  const endpoints = data.start_id && data.end_id ? { start: data.start_id, end: data.end_id } : undefined;
  const prefs = {
    mode: data.mode, region: data.region, date: data.date, days: page.catalogOnly ? 1 : Number(data.days),
    novice: data.experience === 'novice', limit: Number(data.limit), unit: data.unit,
  };
  let results;
  try {
    results = await recommendRoutes(prefs, signal, endpoints, page.catalogOnly, true);
    if (signal.aborted) return;
  } catch (error) {
    if (signal.aborted) return;
    output.innerHTML = `<p class="empty">${esc(error.message)}</p>
      <p><button type="button" data-candidates="retry">重新查询</button></p>`;
    return;
  }
  renderCandidateResults(results, prefs.days, endpoints);
}

function renderCandidateResults(results, requestedDays, endpoints, switching = false) {
  closeRouteMap();
  candidateDetailsRequest?.abort();
  const { plans, closedPlans, diagnostics, dayGroups } = results;
  const group = dayGroups.find(({ days }) => days === page.candidateDays)
    ?? dayGroups.reduce((nearest, candidate) => {
      if (!nearest || Math.abs(candidate.days - requestedDays) < Math.abs(nearest.days - requestedDays)) return candidate;
      return nearest;
    }, null);
  const visiblePlans = group?.plans ?? plans;
  const visibleClosed = group ? [] : closedPlans;
  suggestions = [...visiblePlans, ...visibleClosed];
  const allowCatalog = !endpoints && (group?.days ?? requestedDays) === 1
    && regions.get(page.fields.region)?.has_catalog_segments;
  const switcher = (group ? `
    <p class="callout" role="status">所选 ${requestedDays} 天暂无符合条件的路线。可以按以下天数查看方案，出发日期、起终点、徒步方式和每日上限沿用原设置。</p>
    ${diagnostics.closed ? `<p class="hint">原查询中有 ${diagnostics.closed} 条路线涉及已核实的封闭路段。</p>` : ''}
    <div id="candidate-day-options" class="detail-nav" role="group" aria-label="可行的行程天数">
      ${dayGroups.map(({ days, plans: options }) => `<button type="button" data-days="${days}"
        aria-pressed="${days === group.days}">${days} 天 · ${options.length} 条</button>`).join('')}
    </div>` : '') + (allowCatalog
    ? `<p><button type="button" data-candidates="catalog">${page.catalogOnly ? '返回规划路线' : '浏览步道路段'}</button></p>` : '');
  if (!suggestions.length) {
    const reasons = [
      diagnostics.insufficient_overnights && `${diagnostics.insufficient_overnights} 条缺少该徒步方式所需的已核对过夜点`,
      diagnostics.multi_day_only && `${diagnostics.multi_day_only} 条仅支持多日行程`,
      diagnostics.over_limit && `${diagnostics.over_limit} 条无法在所设每日上限内走完或分段`,
    ].filter(Boolean);
    const summary = diagnostics.candidates
      ? `没有符合条件的路线。检查了 ${diagnostics.candidates} 条候选。`
      : '当前区域或这组起终点暂无候选路线。';
    output.innerHTML = switcher + `<p class="empty">${summary}</p>`
      + (reasons.length ? `<ul class="subtext">${reasons.map((reason) => `<li>${reason}</li>`).join('')}</ul>` : '');
    return;
  }
  candidatePage = 0;
  const pair = endpoints ? suggestions[0].route.endpoint_pair : null;
  output.innerHTML = `
    ${switcher}
    <p class="subtext">${group ? `${group.days} 天 · ` : `${diagnostics.candidates} 条参与筛选 · `}${visiblePlans.length} 条可规划${visibleClosed.length ? ` · ${visibleClosed.length} 条因封闭仅供查看` : ''}</p>
    ${pair ? `<h2>${esc(pair.start_name)} → ${esc(pair.end_name)}</h2>` : ''}
    <div class="candidate-filters">
      <label>搜索路线<input type="search" id="candidate-search" placeholder="路线名或 OSM 编号"></label>
      ${suggestions.some((plan) => plan.roadNotices.length) ? `<label>路况<select id="candidate-notices">
        <option value="">全部路线</option><option value="marked">有已发布路况</option>
        ${visibleClosed.length ? '<option value="closed">已核实封闭</option>' : ''}
      </select></label>` : ''}
    </div>
    <p id="candidate-count" class="subtext" role="status"></p>
    <p id="candidate-action-note" class="hint" role="status" hidden></p>
    <p id="candidate-map-actions"><button type="button" data-candidates="map" aria-controls="candidate-map-view" aria-expanded="false">在地图上比较本页</button></p>
    <section id="candidate-map-view" hidden>
      <p class="subtext" id="candidate-map-note" role="status"></p>
      <div class="route-map" id="candidate-map" role="region" aria-label="候选路线地图" hidden></div>
    </section>
    <div class="cards" id="candidate-cards"></div>
    <div id="candidate-pages" class="actions" aria-label="候选路线分页"></div>`;
  $('#candidate-day-options')?.addEventListener('click', (event) => {
    const button = event.target.closest('button[data-days]');
    if (!button || button.getAttribute('aria-pressed') === 'true') return;
    page = { ...page, candidateDays: Number(button.dataset.days) };
    history.replaceState({ hikingApiPage: page }, '');
    renderCandidateResults(results, requestedDays, endpoints, true);
  });
  renderCandidatePage();
  if (pair && displayedCandidates.length) showCandidateMap(true, !switching);
  if (switching) $('[data-days][aria-pressed="true"]')?.focus({ preventScroll: true });
}

function showCandidateMap(expanded, scroll = true) {
  closeRouteMap();
  const panel = $('#candidate-map-view');
  const button = $('[data-candidates="map"]');
  panel.hidden = !expanded;
  button.textContent = expanded ? '收起对比地图' : '在地图上比较本页';
  button.setAttribute('aria-expanded', String(expanded));
  if (expanded) {
    void openComparisonMap(displayedCandidates, (index) => viewCandidate(index, 'map'));
    if (scroll) panel.scrollIntoView({ block: 'nearest' });
  }
}

function renderCandidatePage() {
  candidateDetailsRequest?.abort();
  $('#candidate-action-note').hidden = true;
  showCandidateMap(false);
  const noticeFilter = $('#candidate-notices')?.value;
  const selection = paginateCandidates(suggestions, $('#candidate-search').value, candidatePage,
    (plan) => noticeFilter === 'closed' ? plan.closed : noticeFilter !== 'marked' || plan.roadNotices.length);
  const { totalPages, count } = selection;
  candidatePage = selection.index;
  displayedCandidates = selection.entries;
  $('#candidate-count').textContent = `找到 ${count} 条候选 · 第 ${candidatePage + 1} / ${totalPages} 页`;
  $('#candidate-map-actions').hidden = !displayedCandidates.length;
  $('#candidate-cards').innerHTML = displayedCandidates.map(({ plan, index }) => `
    <article class="candidate"><div><h3>${esc(plan.route.name)}</h3><p>${plan.km} 公里 · ${ascentLabel(plan.ascent)} · 单日最长约 ${minutes(plan.maxMinutes)} · ${estimateLabel(plan.trail)}${plan.timeLimitUnconfirmed ? ' · 是否符合时间上限待核对' : ''}</p>
    <p class="hint">${esc(plan.route.surface)} · ${plan.route.is_catalog_segment ? '路网候选，通行状态待核对' : sourceLabel[plan.route.sourceKind]}${plan.completed ? (plan.route.endpoint_pair ? ' · 已走过' : ' · 已走过，排序已调低') : ''}</p></div>
    <div class="candidate-actions">${plan.closed ? '' : `<button data-route="${index}" type="button">查看行程</button>`}<button data-route="${index}" data-view="map" type="button">${plan.closed ? '查看封闭位置' : '路线地图'}</button>${plan.closed ? '' : `<button data-route="${index}" data-view="equipment" type="button">装备清单</button>`}</div>
    ${noticeMarkup(plan.roadNotices)}</article>`).join('') || '<p class="empty">没有匹配此搜索条件的路线。</p>';
  $('#candidate-pages').innerHTML = totalPages > 1 ? `
    <button type="button" data-candidates="previous" ${candidatePage === 0 ? 'disabled' : ''}>上一页</button>
    <button type="button" data-candidates="next" ${candidatePage + 1 === totalPages ? 'disabled' : ''}>下一页</button>` : '';
}

function updateLimitMax() {
  form.elements.limit.max = form.elements.unit.value === 'hours' ? '24' : '100';
}

// Only the underlying select submits an ID. The visible input holds the label or a search term.
function addPlaceSearch(place) {
  const select = place.querySelector('select');
  const label = place.querySelector('label');
  const slot = document.createElement('div');
  slot.className = 'search-slot';
  const input = document.createElement('input');
  input.type = 'text';
  input.id = select.id + '-input';
  input.autocomplete = 'off';
  input.spellcheck = false;
  input.setAttribute('role', 'combobox');
  input.setAttribute('aria-autocomplete', 'list');
  input.setAttribute('aria-describedby', select.getAttribute('aria-describedby'));
  label.htmlFor = input.id;
  select.hidden = true;
  select.required = false;

  const toggle = document.createElement('button');
  toggle.type = 'button';
  toggle.className = 'place-toggle';
  toggle.tabIndex = -1;
  toggle.setAttribute('aria-label', '展开或收起' + label.textContent);
  const list = document.createElement('div');
  list.id = select.id + '-matches';
  list.className = 'matches';
  list.setAttribute('role', 'listbox');
  list.setAttribute('aria-label', label.textContent);
  input.setAttribute('aria-controls', list.id);
  toggle.setAttribute('aria-controls', list.id);
  slot.append(input, toggle, list);
  place.insertBefore(slot, select);

  let active;
  function expand(open) {
    list.hidden = !open;
    input.setAttribute('aria-expanded', String(open));
    toggle.setAttribute('aria-expanded', String(open));
    input.removeAttribute('aria-activedescendant');
    active = null;
  }
  function restore() {
    expand(false);
    input.disabled = toggle.disabled = select.disabled;
    input.required = select.name !== 'start_id';
    input.value = select.value ? select.selectedOptions[0].text : '';
    input.placeholder = select.value ? '搜索' + label.textContent : select.options[0]?.text ?? '';
    input.setCustomValidity('');
  }
  function commit(option) {
    const changed = select.value !== option.value;
    select.value = option.value;
    restore();
    if (changed) select.dispatchEvent(new Event('change', { bubbles: true }));
  }
  function render(query = '') {
    const keyword = query.trim().toLowerCase();
    const fragment = document.createDocumentFragment();
    for (const option of select.options) {
      if (!option.value && input.required) continue;
      if (!option.text.toLowerCase().includes(keyword)) continue;
      const row = document.createElement('div');
      row.id = list.id + '-' + option.index;
      row.setAttribute('role', 'option');
      row.setAttribute('aria-selected', String(option.selected));
      row.textContent = option.text;
      row.onclick = () => commit(option);
      fragment.append(row);
    }
    list.replaceChildren(fragment);
    if (!list.childElementCount) list.textContent = '未找到匹配项，请换个关键词';
    expand(true);
    const box = input.getBoundingClientRect();
    const viewport = window.visualViewport;
    const above = box.top - (viewport?.offsetTop ?? 0);
    const below = (viewport?.height ?? window.innerHeight) - above - box.height;
    list.classList.toggle('above', below < list.offsetHeight + 8 && above > below);
    list.scrollTop = 0;
  }
  function open() {
    render();
    input.select();
  }
  input.addEventListener('focus', open);
  input.addEventListener('click', () => {
    if (list.hidden) open();
    else if (!input.validity.customError) input.select();
  });
  input.addEventListener('input', () => {
    render(input.value);
    input.setCustomValidity('请从下拉列表中选择' + label.textContent);
  });
  input.addEventListener('blur', () => {
    if (input.validity.customError && input.value.trim()) {
      const exact = Array.from(select.options).find(o => o.text === input.value.trim());
      if (exact) return commit(exact);
      expand(false);
    } else restore();
  });
  // Keep focus on the input while the user selects a row or clicks the arrow.
  slot.addEventListener('mousedown', event => {
    if (event.target !== input) event.preventDefault();
  });
  toggle.addEventListener('click', () => {
    if (!list.hidden) return restore();
    input.focus();
    if (list.hidden) open();
  });
  input.addEventListener('keydown', event => {
    if (event.isComposing) return;
    if (event.key === 'Escape') {
      event.preventDefault();
      restore();
    } else if (event.key === 'Enter' && !list.hidden) {
      event.preventDefault();
      const selected = active ?? (list.childElementCount === 1 ? list.firstElementChild : null);
      if (selected) selected.click();
      else if (!input.validity.customError) restore();
      else input.reportValidity();
    } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      if (list.hidden) render();
      const down = event.key === 'ArrowDown';
      active?.classList.remove('highlight');
      active = down ? active?.nextElementSibling ?? list.firstElementChild
        : active?.previousElementSibling ?? list.lastElementChild;
      if (!active) return;
      active.classList.add('highlight');
      input.setAttribute('aria-activedescendant', active.id);
      active.scrollIntoView({ block: 'nearest' });
    }
  });
  select.addEventListener('change', restore);
  select.addEventListener('restore', restore);
  new MutationObserver(restore).observe(select, {
    attributes: true, attributeFilter: ['disabled'], childList: true, subtree: true,
  });
  restore();
}

document.querySelectorAll('.place').forEach(addPlaceSearch);

function fillOptions(select, choices, selected) {
  select.replaceChildren(...choices.map(([id, name]) => new Option(name, id)));
  if (choices.some(([id]) => id === selected)) select.value = selected;
}

function chooseDestination(preferred) {
  const options = availablePairs.filter((pair) => pair.start_id === form.elements.start_id.value);
  const end = form.elements.end_id;
  fillOptions(end, [['', '请选择终点'], ...options.map((pair) => [pair.end_id, pair.end_name])], preferred);
  end.disabled = !options.length;
  describeEndpoints();
}

function describeEndpoints() {
  const { start_id: start, end_id: end } = form.elements;
  const pair = availablePairs.find((item) => item.start_id === start.value && item.end_id === end.value);
  const status = $('#endpoint-note');
  if (pair) {
    status.textContent = `该方向收录 ${pair.options} 条方案，查询时按天数、过夜条件和每日上限筛选。`;
  } else if (start.value) {
    const destinations = availablePairs.filter((item) => item.start_id === start.value).length;
    status.textContent = `这个起点有 ${destinations} 个可达终点，请选一个查看备选。`;
  } else {
    const starts = new Set(availablePairs.map((item) => item.start_id)).size;
    status.textContent = `区域收录 ${starts} 个起点、${availablePairs.length} 组有方向的起终点组合。也可按整个区域搜索。`;
  }
}

function regionLabel(region) {
  if (region) return region.demo_only ? `${region.name}（模拟）` : region.name;
}

async function syncEndpoints(startId, endId) {
  pairsRequest?.abort();
  pairsRequest = undefined;
  const region = form.elements.region.value;
  describeRegionDays();
  const supported = Boolean(regions.get(region)?.has_endpoint_pairs);
  const status = $('#endpoint-note');
  const retry = $('#retry-endpoints');
  const start = form.elements.start_id;
  const end = form.elements.end_id;
  $('#endpoint-options').hidden = !supported;
  start.disabled = end.disabled = true;
  availablePairs = [];
  fillOptions(start, [['', '不限起点']]);
  fillOptions(end, [['', '请先选择起点']]);
  status.textContent = '';
  retry.hidden = true;
  if (!supported) return;

  status.textContent = '正在读取可用的起终点…';
  const request = new AbortController();
  pairsRequest = request;
  try {
    const result = await loadEndpointPairs(region, request.signal);
    if (request.signal.aborted) return;
    availablePairs = result;
    const starts = new Map(availablePairs.map((pair) => [pair.start_id, pair.start_name]));
    fillOptions(start, [['', '不限起点'], ...starts], startId);
    chooseDestination(endId);
    start.disabled = !starts.size;
    if (!starts.size) status.textContent = '这个区域暂时没有可选的起终点。';
  } catch (error) {
    if (!request.signal.aborted) {
      status.textContent = error.message;
      retry.hidden = false;
    }
  } finally {
    if (pairsRequest === request) pairsRequest = undefined;
  }
}

function restoreSettings(fields) {
  for (const name of ['mode', 'region', 'date', 'days', 'experience', 'limit', 'unit']) {
    if (typeof fields[name] !== 'string') continue;
    const control = form.elements.namedItem(name);
    if (!control.options || Array.from(control.options).some((option) => option.value === fields[name])) {
      control.value = fields[name];
    }
  }
  updateLimitMax();
  showDateError('');
  form.elements.region.dispatchEvent(new Event('restore'));
  void syncEndpoints(fields.start_id, fields.end_id);
}

function showDateError(message) {
  dateError.textContent = message;
  if (message) dateInput.setAttribute('aria-invalid', 'true');
  else dateInput.removeAttribute('aria-invalid');
}

function validateDate() {
  const today = localDate(new Date());
  dateInput.min = today;
  const value = dateInput.value;
  if (dateInput.validity.badInput || (value && !isCalendarDate(value))) return '请输入有效的出发日期。';
  if (!value) return '请选择出发日期。';
  if (value < today) return '出发日期不能早于今天。';
  return '';
}

function showPage(destination) {
  if (destination.screen !== 'settings' && (!account || destination.owner !== account.id)) {
    destination = { screen: 'settings', fields: Object.fromEntries(new FormData(form)) };
  }
  closeRouteMap();
  screenRequest?.abort();
  screenRequest = new AbortController();
  page = destination;
  if (page.screen === 'settings' && page.fields) restoreSettings(page.fields);
  if (page.screen === 'candidates') void renderCandidates(page.fields, screenRequest.signal);
  if (page.screen === 'trip') {
    $('#trip-back').textContent = page.fromArchive ? '← 返回我的行程' : '← 返回候选路线';
    if (page.plan.route.weatherPoint && (forecastRequest?.key !== forecastKey(page.plan)
      || !forecastRequest.loadedAt || Date.now() - forecastRequest.loadedAt > 900000)) {
      void refreshForecast(page.plan);
    }
    renderPlan();
  }
  if (page.screen === 'saved') void refreshArchive(screenRequest.signal);
  for (const name of Object.keys(screens)) $(`#${name}-screen`).hidden = name !== page.screen;
  window.scrollTo(0, 0);
  if (page.screen === 'trip' && page.view === 'map') openTripMap();
  $(`#${screens[page.screen]}`).focus({ preventScroll: true });
}

function navigate(destination) {
  if (destination.screen !== 'settings') destination = { ...destination, owner: account?.id };
  if (page.screen === 'settings') {
    window.history.replaceState({ hikingApiPage: { ...page, fields: Object.fromEntries(new FormData(form)) } }, '');
  }
  window.history.pushState({ hikingApiPage: destination }, '');
  showPage(destination);
}

function updatePlan(plan, changes = {}) {
  page = { ...page, plan, ...changes };
  if (page.saved) page.owner = account?.id;
  window.history.replaceState({ hikingApiPage: page }, '');
  if (plan.route.weatherPoint && (forecastRequest?.key !== forecastKey(plan)
    || Date.now() - forecastRequest.loadedAt > 900000)) void refreshForecast(plan);
  renderPlan();
  if (page.view === 'map') openTripMap();
}

function openTripMap() {
  const current = page;
  void openRouteMap(current.plan, current.saved, async (alternative, section) => {
    if (page !== current || busyPage === current) return;
    busyPage = current;
    try {
      const saved = current.saved
        ? await updateSaved(current.saved, { replacement: { route_id: alternative.route.id, section } })
        : undefined;
      if (page !== current) return;
      updatePlan(saved?.plan ?? alternative, { saved, campChanges: [] });
      $('#action-note').textContent = saved ? '已替换路线并更新行程存档。' : '已采用替代路线，可以保存行程。';
      $('#trip-heading').focus({ preventScroll: true });
    } finally {
      if (busyPage === current) busyPage = undefined;
    }
  });
}

function dailyRows(plan) {
  const kind = plan.preferences.mode === 'heavy' ? '营地' : '住宿地点';
  return plan.trail.map((day, index) => {
    const passed = plan.route.nodes.slice(day.from + 1, day.to).map((n) => esc(n.name));
    const alternatives = day.alternatives?.length ? `<details><summary>查看进度落后或超前时的备选</summary><ul>${day.alternatives.map((option) => `<li><strong>${esc(option.status)} · ${esc(option.name)}</strong><br>调整后当天走 ${option.today.km} 公里，约 ${minutes(option.today.minutes)}。次日走 ${option.next.km} 公里，约 ${minutes(option.next.minutes)}。<br><button type="button" data-action="use-camp" data-day="${index}" data-camp="${option.today.to}">采用${esc(option.name)}</button></li>`).join('')}</ul></details>` : '';
    return `<li class="day"><div class="day-number">第 ${index + 1} 天</div><div><h4>${esc(day.start)} → ${esc(day.end)}</h4><p>${brief(day)}</p>${passed.length ? `<p class="hint">途经 ${passed.join('、')}</p>` : ''}
      ${day.night ? `<p class="overnight">${kind} · ${esc(day.night)}</p>` : ''}${alternatives || (day.alternatives ? '<p class="hint">这个分段暂无满足每日上限的备选营地。</p>' : '')}
      ${dayPhotos(plan.preferences.region, day)}</div></li>`;
  }).join('');
}

function weatherSignal(plan) {
  const riskyDays = weatherFor(plan).rows.flatMap((day, index) => day?.concern ? [`第 ${index + 1} 天`] : []);
  if (!riskyDays.length) return '';
  return `<p class="callout">天气预报提示 ${riskyDays.join('、')}有需要留意的天气，详见「天气与风险」。</p>`;
}

function measure(value, unit) {
  return Number.isFinite(value) ? value + unit : '暂无';
}

function currentWeather(now, region) {
  if (!now) return '';
  const metrics = [
    ['体感', measure(now.feels, '°C')], ['相对湿度', measure(now.humidity, '%')],
    ['风向与风速', (now.direction ? now.direction + '风 ' : '') + measure(now.wind, ' km/h')],
    ['地面气压', measure(now.pressure, ' hPa')],
    [now.interval ? `近 ${now.interval} 分钟降水` : '降水量', measure(now.rainfall, ' mm')],
  ];
  return `<section class="weather-now"><h3>${esc(region)} · 当前天气</h3>
    <div class="weather-reading"><strong>${now.temperature}°C</strong> ${esc(now.condition)}</div>
    <div class="hint">模型估算 · 当地时间 ${esc(now.time)}</div>
    <dl>${metrics.map(([key, value]) => `<div><dt>${esc(key)}</dt><dd>${esc(value)}</dd></div>`).join('')}</dl></section>`;
}

function dailyMetrics(day) {
  return `降水概率最高 ${measure(day.probability, '%')} · 降水量 ${measure(day.precipitation, ' mm')} · 最大阵风 ${measure(day.gust, ' km/h')}`;
}

function weatherContent(plan) {
  const { rows, status, now } = weatherFor(plan);
  const isLive = Boolean(plan.route.weatherPoint);
  const temperature = (value) => Number.isFinite(value) ? `${value}°C` : '待确认';
  return `<h2>天气与风险</h2>
    <p class="subtext" role="status">${esc(status ?? '暂无天气资料。')}${isLive ? ' 数据来源 <a href="https://open-meteo.com/en/license" target="_blank" rel="noopener noreferrer">Open-Meteo · CC BY 4.0</a>。' : ''}</p>
    ${isLive ? '<button type="button" id="refresh-weather" data-action="refresh-weather">更新预报</button>' : ''}
    ${currentWeather(now, plan.preferences.region)}
    <h3 class="daily-heading">行程逐日预报</h3>
    <ul class="weather-days">${planDates(plan.preferences).map((date, index) => {
      const day = rows[index];
      const uv = Number.isFinite(day?.uv) ? day.uv : '暂无数据';
      return `<li><h3>第 ${index + 1} 天 · ${date}</h3>
        ${day ? `<p>${esc(day.condition ?? '天气现象待确认')} · 最低 ${temperature(day.low)} · 最高 ${temperature(day.high)}</p>
          <p>${dailyMetrics(day)}</p><p>日出 ${day.sunrise ?? '暂无'} · 日落 ${day.sunset ?? '暂无'}</p>` : '<p>这一天暂无天气资料。</p>'}
        <p><strong>最高紫外线指数 ${uv}</strong> · ${sunProtection(day?.uv)}</p>
        ${day?.concern ? `<p class="callout">${esc(day.concern)}</p>` : ''}</li>`;
    }).join('')}</ul>
    <h3>官方预警</h3>
    <p class="subtext">网页未自动核验官方预警。沙尘暴、暴雨和雷电查气象预警，泥石流和滑坡查地质灾害风险预警。临近出发时按目的地和日期核查。</p>
    <div class="warning-links"><a href="https://app.gjzwfw.gov.cn/jmopen/webapp/html5/zhyjssxx/index.html" target="_blank" rel="noopener noreferrer">中国气象局灾害预警</a><a href="https://www.nmc.cn/publish/geohazard.html?y=0" target="_blank" rel="noopener noreferrer">中央气象台地质灾害风险预警</a></div>`;
}

function tripContent(plan, view) {
  const { preferences, route } = plan;
  if (view === 'weather') return weatherContent(plan);
  if (view === 'map') return routeMapMarkup(plan);
  if (view === 'itinerary') return `
    ${preferences.novice ? '<p class="callout">新手提示：爬升和碎石路段会增加用时。估时包含休息。</p>' : ''}
    ${plan.ascent === null ? '<p class="hint">累计爬升资料不完整，估时依据见逐日路线。</p>' : ''}
    ${route.sourceKind === 'osm' ? `<p class="hint">${route.is_catalog_segment
      ? '此路段由公开路网自动提取。现场通行和路况尚未核对。'
      : preferences.days > 1 ? '里程与爬升按地图资料估算。住宿接驳与房况请在出发前确认。'
      : '里程与爬升按公开路网和地形资料估算。出发前请查看景区开放公告。'}</p>` : ''}
    <h2 id="itinerary-heading" tabindex="-1">逐日路线</h2><p class="hint" id="itinerary-note" role="status"></p><ol class="timeline">${dailyRows(plan)}</ol>
    ${route.landmarks ? `<p class="subtext">沿途地标 ${route.landmarks.map(esc).join('、')}</p>` : ''}`;

  const [minimum, maximum] = capacity(preferences.mode, preferences.days);
  const { rows, status } = weatherFor(plan);
  const gear = equipment(plan, rows);
  const gearRows = (items) => items.map(([name, amount, why]) => `<li><strong>${esc(name)} · ${esc(amount)}</strong><span>${esc(why)}</span></li>`).join('');
  return `<h2>装备推荐清单</h2>
    <div class="capacity"><div><h3>建议背包容量</h3><p>按${modeLabel(preferences.mode)}、${preferences.days} 天查经验区间，实际容量按装备体积调整。</p></div><strong>${minimum}–${maximum} <small>升</small></strong></div>
    <p class="subtext">${esc(status ?? '暂无天气资料。')}${rows.filter(Boolean).length < plan.trail.length ? ' 天气相关装备仍需按实际预报补充。' : ''}</p>
    <div class="gear"><div><h3>必需品</h3><ul>${gearRows(gear.required)}</ul></div><div><h3>非必需品</h3><ul>${gearRows(gear.optional)}</ul></div></div>`;
}

function renderPlan() {
  closeRouteMap();
  const { plan, view } = page;
  const { preferences, route } = plan;
  const saved = Boolean(page.saved && !page.campChanges.length);
  trip.innerHTML = `
    <div class="section-head"><h1 class="screen-title" id="trip-heading" tabindex="-1">${esc(route.name)}</h1><span class="tag">${modeLabel(preferences.mode)} · ${preferences.days} 天</span></div>
    <p class="subtext">${esc(preferences.date)} 出发 · ${plan.km} 公里 · ${ascentLabel(plan.ascent)}${route.source ? ` · <a href="${esc(route.source)}" target="_blank" rel="noopener noreferrer">路线来源</a>` : ' · 模拟路线'}</p>
    <div id="trip-weather-signal" role="status">${weatherSignal(plan)}</div>
    ${noticeMarkup(plan.roadNotices)}
    ${plan.closed ? '<p class="field-error">所选日期路线有已核实封闭，仅供查看位置。</p>' : ''}
    <div class="detail-nav" role="group" aria-label="路线详情" ${plan.closed ? 'hidden' : ''}>
      <button type="button" id="view-itinerary" data-action="view" data-view="itinerary" aria-pressed="${view === 'itinerary'}">逐日行程</button>
      <button type="button" id="view-map" data-action="view" data-view="map" aria-pressed="${view === 'map'}">路线地图</button>
      <button type="button" id="view-equipment" data-action="view" data-view="equipment" aria-pressed="${view === 'equipment'}">装备清单</button>
      <button type="button" id="view-weather" data-action="view" data-view="weather" aria-pressed="${view === 'weather'}">天气与风险</button>
    </div>
    <div id="trip-view">${tripContent(plan, view)}</div>
    ${plan.closed ? '' : `<div class="actions"><button class="primary" type="button" id="save-trip" data-action="save" ${saved ? 'disabled' : ''}>${saved ? '已保存' : '保存行程'}</button><button type="button" data-action="print" ${saved ? '' : 'disabled'}>打印／另存为 PDF</button></div><p class="hint" id="action-note" role="status">${saved ? '已保存，可在「我的行程」中查看。' : '保存后可从本账号查看和打印。'}</p>`}`;
}

async function refreshArchive(signal) {
  savedEntries = [];
  archive.textContent = '正在读取行程…';
  try {
    const entries = await listSaved(signal);
    if (signal.aborted) return;
    savedEntries = entries;
    renderArchive();
  } catch (error) {
    if (!signal.aborted) archive.textContent = error.message;
  }
}

function renderArchive() {
  const completed = page.completed === true;
  const entries = savedEntries.filter((entry) => entry.completed === completed);
  const pendingCount = savedEntries.filter((entry) => !entry.completed).length;
  const tabs = `<nav class="detail-nav" aria-label="行程状态">
    <button type="button" data-archive="pending" aria-pressed="${!completed}">未完成（${pendingCount}）</button>
    <button type="button" data-archive="completed" aria-pressed="${completed}">已完成（${savedEntries.length - pendingCount}）</button>
    </nav>`;
  archive.innerHTML = tabs + (entries.length ? entries.map((entry) =>
    `<div class="saved-row"><div><strong>${esc(entry.plan.route.name)}</strong><div class="hint">${esc(entry.plan.preferences.date)} 出发 · ${entry.plan.preferences.days} 天 · ${modeLabel(entry.plan.preferences.mode)}</div>
      ${noticeMarkup(entry.plan.roadNotices)}</div>
      <div class="actions"><button type="button" data-action="open" data-id="${esc(entry.id)}">查看</button>
      ${completed ? '' : `<button type="button" data-action="complete" data-id="${esc(entry.id)}">标记完成</button>`}</div>
    </div>`).join('') : `<p class="subtext">暂无${completed ? '已' : '未'}完成的行程。</p>`);
  archive.insertAdjacentHTML('beforeend', '<p class="hint" id="archive-note" role="status"></p>');
}

async function preparePrint(plan, savedId) {
  if (plan.route.weatherPoint && Date.now() - weatherFor(plan).loadedAt > 900000) void refreshForecast(plan);
  const [map] = await Promise.all([
    printMap(plan, savedId, screenRequest.signal),
    weatherFor(plan).pending?.catch(() => {}),
  ]);
  const { preferences, route, trail } = plan;
  const [min, max] = capacity(preferences.mode, preferences.days);
  const { rows, now, status } = weatherFor(plan);
  const gear = equipment(plan, rows);
  const dates = planDates(preferences);
  const gearList = (list) => list.map(([item, amount]) => esc(item + '（' + amount + '）')).join('、') || '无';
  const backups = trail.flatMap((day, index) => day.alternatives?.map((option) =>
    `第 ${index + 1} 天${esc(option.status)}时可选${esc(option.name)}`) ?? []);
  const sheet = document.createElement('article');
  sheet.innerHTML = `
    <header><h1>${esc(route.name)}</h1>
    <p>${esc(preferences.region)}　·　${dates[0]} 出发　·　${modeLabel(preferences.mode)} ${preferences.days} 天　·　${plan.km} 公里　·　${ascentLabel(plan.ascent)}</p></header>
    ${noticeMarkup(plan.roadNotices)}
    <h2>逐日行程</h2><table><thead><tr><th>行程日期</th><th>起点与终点</th><th>里程 / 爬升 / 用时</th><th>过夜地点</th></tr></thead>
    <tbody>${trail.map((day, i) => `<tr><td>第 ${i+1} 天<br>${dates[i].slice(5)}</td>
      <td>${esc(day.start)} → ${esc(day.end)}</td>
      <td>${day.km} 公里 / ${day.ascent ?? '待核实'}${day.ascent === null ? '' : ' 米'}<br>约 ${minutes(day.minutes)} · ${estimateLabel([day])}</td>
      <td>${day.night ? esc(day.night) : '结束行程'}</td></tr>`).join('')}</tbody></table>
    ${backups.length ? `<p>营地备选　${backups.join('；')}</p>` : ''}
    <figure><h2>路线地图</h2>${map}</figure>
    <h2>装备清单</h2>
    <p><strong>建议背包容量　${min}–${max} 升</strong></p>
    <p><strong>必需品　</strong>${gearList(gear.required)}</p>
    <p><strong>非必需品　</strong>${gearList(gear.optional)}</p>
    <h2>天气与风险</h2>
    ${now ? `<p>当前天气（当地 ${esc(now.time)} · 模型估算）　${esc(now.condition)} ${now.temperature}°C · 体感 ${measure(now.feels, '°C')} · 湿度 ${measure(now.humidity, '%')} · 风速 ${measure(now.wind, ' km/h')}</p>` : ''}
    ${dates.map((date, i) => {
      const day = rows[i];
      return `<p><strong>${date.slice(5)}　</strong>${day ?
        `${esc(day.condition)} · ${measure(day.low,'°C')} 至 ${measure(day.high,'°C')} · ${dailyMetrics(day)}<br>最高紫外线指数 ${day.uv ?? '暂无'} · ${sunProtection(day.uv)} ${esc(day.concern)}` : '无该日预报，请临行前核实天气并补充装备。'}</p>`;
    }).join('')}
    ${(plan.roadNotices ?? []).map(n => `<p>已核实路况　${esc(n.summary)}（${esc(n.valid_from)} 至 ${esc(n.valid_through)}）</p>`).join('')}
    <p>${esc(status)} 沙尘暴、雷暴及泥石流等风险需另查官方预警。</p>
    <footer>生成于 ${localDate(new Date())}　·　地图仅供行程参考　·　天气 <a href="https://open-meteo.com/">Open-Meteo</a> (CC BY 4.0)</footer>`;
  await sheet.querySelector('img')?.decode();
  return () => {
    $('#print-sheet').replaceChildren(sheet);
    $('#action-note').textContent = '已整理四个模块，请在打印窗口选择“另存为 PDF”。';
    window.print();
  };
}

dateInput.min = localDate(new Date());
dateInput.value = dateInput.min;
dateInput.addEventListener('invalid', (event) => {
  event.preventDefault();
  showDateError(validateDate());
  dateInput.focus();
});
dateInput.addEventListener('input', () => {
  if (dateError.textContent) showDateError(validateDate());
});
form.elements.unit.addEventListener('change', () => {
  updateLimitMax();
  form.elements.limit.value = form.elements.unit.value === 'hours' ? '5' : '10';
});
$('#retry-endpoints').addEventListener('click', () => void syncEndpoints());
form.elements.region.addEventListener('change', () => void syncEndpoints());
form.addEventListener('change', (event) => {
  if (event.target.name === 'mode') describeRegionDays();
});
form.elements.start_id.addEventListener('change', () => {
  chooseDestination(form.elements.end_id.value);
});
form.elements.end_id.addEventListener('change', describeEndpoints);
form.addEventListener('submit', (event) => {
  event.preventDefault();
  const message = validateDate();
  showDateError(message);
  if (message) {
    dateInput.focus();
    return;
  }
  if (!account) {
    openLogin();
    return;
  }
  if (form.elements.start_id.value && !form.elements.end_id.value) {
    describeEndpoints();
    $('#end-id-input').focus();
    return;
  }
  navigate({ screen: 'candidates', fields: Object.fromEntries(new FormData(form)) });
});
document.querySelectorAll('[data-screen]').forEach((button) => {
  button.addEventListener('click', async () => {
    if (button.dataset.screen === 'saved') {
      if (!account) {
        openLogin();
        return;
      }
    }
    if (button.dataset.screen !== page.screen) navigate({ screen: button.dataset.screen, completed: false });
  });
});
document.querySelectorAll('[data-back]').forEach((button) => {
  button.addEventListener('click', () => window.history.back());
});
async function viewCandidate(index, view = 'itinerary') {
  const candidate = suggestions[index];
  if (!candidate) return;
  const origin = page;
  let plan = candidate;
  if (candidate.compact) {
    candidateDetailsRequest?.abort();
    const controller = new AbortController();
    candidateDetailsRequest = controller;
    const signal = AbortSignal.any([controller.signal, screenRequest.signal]);
    const status = $('#candidate-action-note');
    status.textContent = '正在加载这条路线的行程…';
    status.hidden = false;
    try {
      plan = await getCandidatePlan(candidate, signal);
      if (signal.aborted || page !== origin) return;
    } catch (error) {
      if (!signal.aborted && page === origin) status.textContent = error.message;
      return;
    }
  }
  navigate({ screen: 'trip', plan, campChanges: [], view: plan.closed ? 'map' : view });
}

function changeCandidateFilter(event) {
  if (!['candidate-search', 'candidate-notices'].includes(event.target.id)) return;
  candidatePage = 0;
  renderCandidatePage();
}

output.addEventListener('input', (event) => {
  if (event.target.id === 'candidate-search') changeCandidateFilter(event);
});
output.addEventListener('change', (event) => {
  if (event.target.id === 'candidate-notices') changeCandidateFilter(event);
});

output.addEventListener('click', (event) => {
  const button = event.target.closest('button');
  if (!button) return;
  if (button.dataset.route !== undefined) {
    viewCandidate(Number(button.dataset.route), button.dataset.view);
    return;
  }
  if (['catalog', 'retry'].includes(button.dataset.candidates)) {
    closeRouteMap();
    screenRequest?.abort();
    screenRequest = new AbortController();
    if (button.dataset.candidates === 'catalog') page = { ...page, catalogOnly: !page.catalogOnly };
    history.replaceState({ hikingApiPage: page }, '');
    void renderCandidates(page.fields, screenRequest.signal);
  } else if (button.dataset.candidates === 'map') {
    showCandidateMap($('#candidate-map-view').hidden);
    button.scrollIntoView({ block: 'nearest' });
  } else if (button.dataset.candidates) {
    candidatePage += button.dataset.candidates === 'next' ? 1 : -1;
    renderCandidatePage();
    $('#candidate-count').scrollIntoView({ block: 'nearest' });
  }
});
async function performAction(button, statusSelector, action) {
  const current = page;
  if (busyPage === current) return;
  busyPage = current;
  button.disabled = true;
  const status = $(statusSelector);
  if (status) status.textContent = '处理中…';
  try {
    const handleResult = await action();
    if (page === current) handleResult();
  } catch (error) {
    if (page === current && status) status.textContent = error.message;
  } finally {
    if (busyPage === current) busyPage = undefined;
    if (button.isConnected && page === current) button.disabled = false;
  }
}

trip.addEventListener('click', (event) => {
  const button = event.target.closest('button');
  if (busyPage === page) return;
  const action = button?.dataset.action;
  if (action === 'view' && button.dataset.view !== page.view) {
    updatePlan(page.plan, { view: button.dataset.view });
    $(`#view-${page.view}`).focus({ preventScroll: true });
  }
  if (action === 'refresh-weather' && page.plan.route.weatherPoint) {
    void refreshForecast(page.plan);
    $('#trip-weather-signal').innerHTML = weatherSignal(page.plan);
    $('#trip-view').innerHTML = tripContent(page.plan, page.view);
    $('#refresh-weather').focus({ preventScroll: true });
  }
  if (action === 'use-camp') {
    void performAction(button, '#itinerary-note', async () => {
      const campChanges = [...page.campChanges, {
        day_index: Number(button.dataset.day), node_index: Number(button.dataset.camp),
      }];
      const preview = await previewPlan(page.plan, campChanges, page.saved);
      return () => {
        updatePlan(preview, { campChanges });
        $('#itinerary-heading').focus({ preventScroll: true });
        $('#itinerary-note').textContent = '已调整当天过夜点和次日出发点。保存后可导出更新后的摘要。';
      };
    });
  }
  if (action === 'save') {
    if (!account) {
      openLogin();
      return;
    }
    void performAction(button, '#action-note', async () => {
      const saved = await savePlan(page.plan, page.campChanges, page.saved);
      return () => {
        updatePlan(saved.plan, { saved, campChanges: [] });
        $('#action-note').textContent = '已保存到服务器，可在「我的行程」中查看或导出 PDF。';
        $('button[data-action="print"]').focus({ preventScroll: true });
      };
    });
  }
  if (action === 'print' && page.saved && !page.campChanges.length) {
    void performAction(button, '#action-note', () => preparePrint(page.plan, page.saved.id));
  }
});

archive.addEventListener('click', (event) => {
  const tab = event.target.closest('button[data-archive]');
  if (tab) {
    const completed = tab.dataset.archive === 'completed';
    if (completed !== page.completed) navigate({ screen: 'saved', completed });
    return;
  }
  const button = event.target.closest('button[data-id]');
  if (!button) return;
  const entry = savedEntries.find(({ id }) => id === button.dataset.id);
  if (!entry) return;
  if (button.dataset.action === 'open') {
    void performAction(button, '#archive-note', async () => {
      const saved = await getSaved(entry.id);
      return () => navigate({ screen: 'trip', plan: saved.plan, saved, campChanges: [], view: 'itinerary', fromArchive: true });
    });
  }
  if (button.dataset.action === 'complete') {
    void performAction(button, '#archive-note', async () => {
      const saved = await updateSaved(entry, { completed: true });
      return () => {
        savedEntries = savedEntries.map((previous) => previous.id === saved.id ? saved : previous);
        renderArchive();
        $('#archive-note').textContent = '已标记完成，之后的推荐会降低这条路线的排序优先级。';
      };
    });
  }
});
window.addEventListener('popstate', (event) => showPage(event.state?.hikingApiPage ?? { screen: 'settings' }));
async function initialize() {
  const openingPage = page;
  const region = form.elements.region;
  const submit = form.querySelector('button[type="submit"]');
  const retry = $('#retry-regions');
  const note = $('#region-note');
  retry.hidden = true;
  $('#startup-help').hidden = true;
  region.disabled = submit.disabled = true;
  fillOptions(region, [['', '正在读取地区…']]);
  note.textContent = '';
  try {
    const result = await loadRegions();
    if (!result.length) {
      region.options[0].textContent = '暂无地区';
      note.textContent = '暂无地区数据，请导入路线后重试。';
      retry.hidden = false;
      return;
    }
    regions = new Map(result.map((item) => [item.name, item]));
    fillOptions(region, result.map((item) => [item.name, regionLabel(item)]));
    region.disabled = submit.disabled = false;
    if (page !== openingPage) {
      if (page.screen === 'settings') restoreSettings(page.fields ?? {});
      return;
    }
    if (window.history.state?.hikingApiPage) showPage(window.history.state.hikingApiPage);
    else {
      const priorSubmission = new URLSearchParams(window.location.search);
      if (priorSubmission.has('date')) restoreSettings(Object.fromEntries(priorSubmission));
      else void syncEndpoints();
      window.history.replaceState({ hikingApiPage: page }, '');
    }
  } catch (error) {
    region.options[0].textContent = '地区未加载';
    note.textContent = error.message;
    retry.hidden = false;
  }
}
$('#retry-regions').addEventListener('click', () => void initialize());
getAccount().then((value) => {
  setAccount(value);
  const url = new URL(window.location.href);
  if (url.searchParams.get('login') === 'review') {
    url.searchParams.delete('login');
    window.history.replaceState(window.history.state, '', url);
    if (value?.role === 'admin') return window.location.replace('/review');
    openLogin(true);
  }
  if (value) void initialize();
}).catch((error) => {
  setAccount(null);
  $('#account-status').hidden = false;
  $('#account-status').textContent = error.message;
}).finally(() => {
  $('#planner-login').disabled = false;
});
