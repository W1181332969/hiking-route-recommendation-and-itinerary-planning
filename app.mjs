import { applyCampAlternative, capacity, equipment, isCalendarDate, modeLabel, recommend, sameItinerary } from './planner.mjs';
import { loadForecast, planDates, sunProtection } from './forecast.mjs';

const $ = (selector) => document.querySelector(selector);
const form = $('#preferences');
const dateInput = form.elements.date;
const dateError = $('#date-error');
const trip = $('#trip');
const output = $('#results');
const archive = $('#history');
const screens = { settings: 'intro-heading', candidates: 'results-heading', trip: 'trip-heading', saved: 'saved-heading' };
const storageKey = 'course-hiking-mvp-v1';
const emptyArchive = { saved: null, completed: {} };
let storageAvailable = true;
let database;
try {
  database = JSON.parse(localStorage.getItem(storageKey)) ?? emptyArchive;
} catch {
  database = emptyArchive;
  storageAvailable = false;
}
let suggestions = [];
let page = { screen: 'settings' };
let forecastRequest;

function persist() {
  try {
    localStorage.setItem(storageKey, JSON.stringify(database));
    return true;
  } catch {
    storageAvailable = false;
    return false;
  }
}

const esc = (input) => String(input).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
const minutes = (value) => `${Math.floor(value / 60) ? `${Math.floor(value / 60)} 小时 ` : ''}${value % 60 ? `${value % 60} 分` : ''}`.trim();
const localDate = (date) => {
  const offset = date.getTimezoneOffset() * 60000;
  return new Date(date.getTime() - offset).toISOString().slice(0, 10);
};
const ascentLabel = (value) => value === null ? '累计爬升待核实' : `累计爬升 ${value} 米`;
const brief = (day) => `${day.km} 公里 · ${ascentLabel(day.ascent)} · 约 ${minutes(day.minutes)}`;
const forecastKey = (plan) => [plan.route.id, plan.preferences.date, plan.preferences.days].join('/');

function weatherFor(plan) {
  if (plan.route.weatherPoint) return forecastRequest?.key === forecastKey(plan) ? forecastRequest : { rows: [] };
  const rows = (plan.route.demoForecast ?? (plan.route.dailyWeather ? [plan.route.dailyWeather] : [])).slice(0, plan.trail.length);
  return { rows, status: rows.length ? '模拟天气，仅用于课程演示。' : '这条模拟路线暂无天气资料。' };
}

async function refreshForecast(plan) {
  const request = { key: forecastKey(plan), rows: [], status: '正在查询武汉东湖参考点的天气预报…' };
  forecastRequest = request;
  try {
    request.rows = await loadForecast(plan.route.weatherPoint, planDates(plan.preferences), localDate(new Date()));
    request.status = request.rows.some(Boolean) ? '武汉东湖参考点预报，沿途天气可能不同。' : '所选日期暂无预报。服务最多提供未来 16 天的资料。';
  } catch {
    request.status = '天气查询失败。请检查网络后重试。';
  }
  if (forecastRequest !== request || page.screen !== 'trip' || forecastKey(page.plan) !== request.key) return;
  const content = $('#trip-view');
  const restoreRefreshFocus = document.activeElement?.id === 'refresh-weather';
  $('#trip-weather-signal').innerHTML = weatherSignal(page.plan);
  if (page.view !== 'itinerary') content.innerHTML = tripContent(page.plan, page.view);
  if (restoreRefreshFocus) $('#refresh-weather')?.focus({ preventScroll: true });
}

function renderCandidates(data) {
  $('#route-region').textContent = data.region;
  try {
    suggestions = recommend({
      mode: data.mode, region: data.region, date: data.date, days: Number(data.days),
      novice: data.experience === 'novice', limit: Number(data.limit), unit: data.unit,
    }, Object.keys(database.completed));
  } catch (error) {
    suggestions = [];
    output.innerHTML = `<p class="empty">${esc(error.message)}</p>`;
    return;
  }
  output.innerHTML = suggestions.length ? `<p class="subtext">找到 ${suggestions.length} 条符合每日上限的路线</p><div class="cards">${suggestions.map((plan, index) => `
    <article class="candidate"><div><h3>${esc(plan.route.name)}</h3><p>${plan.km} 公里 · ${ascentLabel(plan.ascent)} · 单日最长约 ${minutes(plan.maxMinutes)}</p>
    <p class="hint">${esc(plan.route.surface)}${plan.completed ? ' · 已走过，排序已调低' : ''}</p></div>
    <div class="candidate-actions"><button data-route="${index}" type="button">查看行程</button><button data-route="${index}" data-view="equipment" type="button">装备清单</button></div></article>`).join('')}</div>`
    : `<p class="empty">${data.region === '武汉东湖' && data.days !== '1' ? '武汉东湖目前收录了单日书香道。改为 1 天即可查看候选路线。' : '没有能同时满足天数、每日上限及逐晚过夜条件的路线。可以改选天数或徒步方式，或调整每日上限。'}</p>`;
}

function updateLimitMax() {
  form.elements.limit.max = form.elements.unit.value === 'hours' ? '24' : '100';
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
  page = destination;
  if (page.screen === 'settings' && page.fields) restoreSettings(page.fields);
  if (page.screen === 'candidates') renderCandidates(page.fields);
  if (page.screen === 'trip') {
    $('#trip-back').textContent = page.fromArchive ? '← 返回我的行程' : '← 返回候选路线';
    if (page.plan.route.weatherPoint && forecastRequest?.key !== forecastKey(page.plan)) void refreshForecast(page.plan);
    renderPlan();
  }
  if (page.screen === 'saved') renderArchive();
  for (const name of Object.keys(screens)) $(`#${name}-screen`).hidden = name !== page.screen;
  window.scrollTo(0, 0);
  $(`#${screens[page.screen]}`).focus({ preventScroll: true });
}

function navigate(destination) {
  if (page.screen === 'settings') {
    window.history.replaceState({ hikingPage: { ...page, fields: Object.fromEntries(new FormData(form)) } }, '');
  }
  window.history.pushState({ hikingPage: destination }, '');
  showPage(destination);
}

function updatePlan(plan, view = page.view) {
  page = { ...page, plan, view };
  window.history.replaceState({ hikingPage: page }, '');
  renderPlan();
}

function dailyRows(plan) {
  const kind = plan.preferences.mode === 'heavy' ? '营地' : '住宿地点';
  return plan.trail.map((day, index) => {
    const passed = plan.route.nodes.slice(day.from + 1, day.to).map((n) => esc(n.name));
    const alternatives = day.alternatives?.length ? `<details><summary>查看进度落后或超前时的备选</summary><ul>${day.alternatives.map((option) => `<li><strong>${esc(option.status)} · ${esc(option.name)}</strong><br>调整后当天走 ${option.today.km} 公里，约 ${minutes(option.today.minutes)}。次日走 ${option.next.km} 公里，约 ${minutes(option.next.minutes)}。<br><button type="button" data-action="use-camp" data-day="${index}" data-camp="${option.today.to}">采用${esc(option.name)}</button></li>`).join('')}</ul></details>` : '';
    return `<li class="day"><div class="day-number">第 ${index + 1} 天</div><div><h4>${esc(day.start)} → ${esc(day.end)}</h4><p>${brief(day)}</p>${passed.length ? `<p class="hint">途经 ${passed.join('、')}</p>` : ''}
      ${day.night ? `<p class="overnight">${kind} · ${esc(day.night)}</p>` : ''}${alternatives || (day.alternatives ? '<p class="hint">这个分段暂无满足每日上限的备选营地。</p>' : '')}</div></li>`;
  }).join('');
}

function weatherSignal(plan) {
  const riskyDays = weatherFor(plan).rows.flatMap((day, index) => day?.concern ? [`第 ${index + 1} 天`] : []);
  if (!riskyDays.length) return '';
  const prefix = plan.route.weatherPoint ? '天气预报提示' : '模拟天气提示';
  return `<p class="callout">${prefix}：${riskyDays.join('、')}有需要留意的天气，详见「天气与风险」。</p>`;
}

function weatherContent(plan) {
  const { rows, status } = weatherFor(plan);
  const isLive = Boolean(plan.route.weatherPoint);
  const temperature = (value) => Number.isFinite(value) ? `${value}°C` : '待确认';
  return `<h2>天气与风险</h2>
    <p class="subtext" role="status">${esc(status ?? '暂无天气资料。')}${isLive ? ' 数据来源 <a href="https://open-meteo.com/en/license" target="_blank" rel="noopener noreferrer">Open-Meteo · CC BY 4.0</a>。' : ''}</p>
    ${isLive ? '<button type="button" id="refresh-weather" data-action="refresh-weather">更新预报</button>' : ''}
    <ul class="weather-days">${planDates(plan.preferences).map((date, index) => {
      const day = rows[index];
      const uv = Number.isFinite(day?.uv) ? day.uv : '暂无数据';
      return `<li><h3>第 ${index + 1} 天 · ${date}</h3>
        ${day ? `<p>${esc(day.condition ?? '天气现象待确认')} · 最低 ${temperature(day.low)} · 最高 ${temperature(day.high)}</p>` : '<p>这一天暂无天气资料。</p>'}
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
  if (view === 'itinerary') return `
    ${preferences.novice ? '<p class="callout">新手提示：爬升和碎石路段会增加用时。估时包含休息。</p>' : ''}
    ${plan.ascent === null ? '<p class="hint">累计爬升待核实，用时先按里程估算。</p>' : ''}
    <h2 id="itinerary-heading" tabindex="-1">逐日路线</h2><p class="hint" id="itinerary-note" role="status"></p><ol class="timeline">${dailyRows(plan)}</ol>
    ${route.landmarks ? `<p class="subtext">沿途地标 ${route.landmarks.map(esc).join('、')}</p>` : ''}`;

  const [minimum, maximum] = capacity(preferences.mode, preferences.days);
  const { rows, status } = weatherFor(plan);
  const gear = equipment(plan, rows);
  const gearRows = (items) => items.map(([name, amount, why]) => `<li><strong>${esc(name)} · ${esc(amount)}</strong><span>${esc(why)}</span></li>`).join('');
  return `<h2>装备推荐清单</h2>
    <div class="capacity"><div><h3>建议背包容量</h3><p>按${modeLabel(preferences.mode)}、${preferences.days} 天估算</p></div><strong>${minimum}–${maximum} <small>升</small></strong></div>
    <p class="subtext">${esc(status ?? '暂无天气资料。')}${rows.filter(Boolean).length < plan.trail.length ? ' 天气相关装备仍需按实际预报补充。' : ''}</p>
    <div class="gear"><div><h3>必需品</h3><ul>${gearRows(gear.required)}</ul></div><div><h3>非必需品</h3><ul>${gearRows(gear.optional)}</ul></div></div>`;
}

function renderPlan() {
  const { plan, view } = page;
  const { preferences, route } = plan;
  const saved = sameItinerary(plan, database.saved);
  trip.innerHTML = `
    <div class="section-head"><h1 class="screen-title" id="trip-heading" tabindex="-1">${esc(route.name)}</h1><span class="tag">${modeLabel(preferences.mode)} · ${preferences.days} 天</span></div>
    <p class="subtext">${esc(preferences.date)} 出发 · ${plan.km} 公里 · ${ascentLabel(plan.ascent)}${route.source ? ` · <a href="${esc(route.source)}" target="_blank" rel="noopener noreferrer">路线来源</a>` : ' · 模拟路线'}</p>
    <div id="trip-weather-signal" role="status">${weatherSignal(plan)}</div>
    <div class="detail-nav" role="group" aria-label="路线详情">
      <button type="button" id="view-itinerary" data-action="view" data-view="itinerary" aria-pressed="${view === 'itinerary'}">逐日行程</button>
      <button type="button" id="view-equipment" data-action="view" data-view="equipment" aria-pressed="${view === 'equipment'}">装备清单</button>
      <button type="button" id="view-weather" data-action="view" data-view="weather" aria-pressed="${view === 'weather'}">天气与风险</button>
    </div>
    <div id="trip-view">${tripContent(plan, view)}</div>
    <div class="actions"><button class="primary" type="button" id="save-trip" data-action="save">${saved ? '已保存' : '保存行程'}</button><button type="button" data-action="print" ${saved ? '' : 'disabled'}>打印／另存为 PDF</button></div><p class="hint" id="action-note" role="status">${storageAvailable ? (saved ? '行程保存在当前浏览器。' : '保存后可导出一页摘要。') : '浏览器存储不可用，本次打开期间仍可查看行程。'}</p>`;
}

function renderArchive() {
  const rows = Object.values(database.completed).sort((a, b) => b.date.localeCompare(a.date));
  archive.innerHTML = `${database.saved ? `<div class="saved-row"><strong>${esc(database.saved.route.name)} · ${database.saved.preferences.days} 天</strong><div class="actions"><button type="button" data-action="open">查看</button><button type="button" data-action="complete" ${database.completed[database.saved.route.id] ? 'disabled' : ''}>标记完成</button></div></div>` : '<p class="subtext">保存路线后，行程会显示在这里。</p>'}
      <h3>已完成路线</h3>${rows.length ? `<ul class="history">${rows.map((row) => `<li>${esc(row.name)}<span>${esc(row.date)}</span></li>`).join('')}</ul>` : '<p class="subtext">暂无完成记录。</p>'}<p class="hint" id="archive-note" role="status"></p>`;
}

function printSummary(plan) {
  const [min, max] = capacity(plan.preferences.mode, plan.preferences.days);
  const { rows } = weatherFor(plan);
  const gear = equipment(plan, rows);
  const backups = plan.trail.flatMap((day, index) => day.alternatives?.map((option) => `第 ${index + 1} 天 ${option.status}可查看${option.name}`) ?? []);
  $('#print-sheet').innerHTML = `<p>课程演示 · ${plan.route.source ? `<a href="${esc(plan.route.source)}">路线资料</a>` : '模拟路线资料'}</p><h1>${esc(plan.route.name)}行程摘要</h1><p>${esc(plan.preferences.date)} 出发 · ${modeLabel(plan.preferences.mode)} ${plan.preferences.days} 天 · ${plan.km} 公里</p><table><thead><tr><th>日期</th><th>起点与终点</th><th>行程</th><th>过夜位置</th></tr></thead><tbody>${plan.trail.map((day, index) => `<tr><td>第 ${index + 1} 天</td><td>${esc(day.start)} → ${esc(day.end)}</td><td>${brief(day)}</td><td>${day.night ? esc(day.night) : '—'}</td></tr>`).join('')}</tbody></table><h2>出行准备</h2><p>建议背包容量 ${min}–${max} 升</p><p>必需品：${gear.required.map(([item, amount]) => esc(`${item}（${amount}）`)).join('、')}</p>${backups.length ? `<p>营地备选：${esc(backups.slice(0, 3).join('；'))}。完整方案见程序。</p>` : ''}<p>生成日期 ${localDate(new Date())} · 完整行程、天气与风险见程序。${plan.route.weatherPoint && rows.some(Boolean) ? ' 装备参考 <a href="https://open-meteo.com/en/license">Open-Meteo · CC BY 4.0</a>。' : ''}</p>`;
  window.print();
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
form.addEventListener('submit', (event) => {
  event.preventDefault();
  const message = validateDate();
  showDateError(message);
  if (message) {
    dateInput.focus();
    return;
  }
  navigate({ screen: 'candidates', fields: Object.fromEntries(new FormData(form)) });
});
document.querySelectorAll('[data-screen]').forEach((button) => {
  button.addEventListener('click', () => {
    if (button.dataset.screen !== page.screen) navigate({ screen: button.dataset.screen });
  });
});
document.querySelectorAll('[data-back]').forEach((button) => {
  button.addEventListener('click', () => window.history.back());
});
output.addEventListener('click', (event) => {
  const button = event.target.closest('button[data-route]');
  if (!button) return;
  navigate({ screen: 'trip', plan: suggestions[Number(button.dataset.route)], view: button.dataset.view ?? 'itinerary' });
});
trip.addEventListener('click', (event) => {
  const button = event.target.closest('button');
  const action = button?.dataset.action;
  if (action === 'view' && button.dataset.view !== page.view) {
    updatePlan(page.plan, button.dataset.view);
    $(`#view-${page.view}`).focus({ preventScroll: true });
  }
  if (action === 'refresh-weather' && page.plan.route.weatherPoint) {
    void refreshForecast(page.plan);
    $('#trip-weather-signal').innerHTML = weatherSignal(page.plan);
    $('#trip-view').innerHTML = tripContent(page.plan, page.view);
    $('#refresh-weather').focus({ preventScroll: true });
  }
  if (action === 'use-camp') {
    try {
      updatePlan(applyCampAlternative(page.plan, Number(button.dataset.day), Number(button.dataset.camp)));
      $('#itinerary-heading').focus({ preventScroll: true });
      $('#itinerary-note').textContent = '已调整当天过夜点和次日出发点。保存后可导出更新后的摘要。';
    } catch (error) {
      $('#itinerary-note').textContent = error.message;
    }
  }
  if (action === 'save') {
    database.saved = page.plan;
    const persisted = persist();
    renderPlan();
    $('#save-trip').focus({ preventScroll: true });
    $('#action-note').textContent = persisted ? '已保存，现可导出摘要。' : '已保存在本次页面中，重新打开后这条行程可能丢失。';
  }
  if (action === 'print' && sameItinerary(page.plan, database.saved)) printSummary(database.saved);
});
archive.addEventListener('click', (event) => {
  const action = event.target.closest('button')?.dataset.action;
  if (!database.saved) return;
  if (action === 'open') navigate({ screen: 'trip', plan: database.saved, view: 'itinerary', fromArchive: true });
  if (action === 'complete') {
    const { id, name } = database.saved.route;
    database.completed[id] ??= { name, date: localDate(new Date()) };
    const persisted = persist();
    renderArchive();
    $('#archive-note').textContent = persisted ? '已记录。下次推荐会降低这条路线的排序优先级。' : '完成记录已写入本次页面，浏览器存储不可用。';
  }
});
window.addEventListener('popstate', (event) => showPage(event.state?.hikingPage ?? { screen: 'settings' }));
if (window.history.state?.hikingPage) showPage(window.history.state.hikingPage);
else {
  const priorSubmission = new URLSearchParams(window.location.search);
  if (priorSubmission.has('date')) restoreSettings(Object.fromEntries(priorSubmission));
  window.history.replaceState({ hikingPage: page }, '');
}
form.querySelector('button[type="submit"]').disabled = false;
