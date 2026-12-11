import { routes } from './routes.mjs';

export const modeLabel = (mode) => mode === 'heavy' ? '重装' : '轻装';
const round = (n) => Math.round(n * 100) / 100;
const overnight = (route, point, mode) => mode === 'heavy' ? route.nodes[point].camp : route.nodes[point].lodging;

function segmentSummary(route, from, to, preferences) {
  const spans = route.segments.slice(from, to);
  const km = round(spans.reduce((sum, span) => sum + span.km, 0));
  const ascent = spans.every((span) => Number.isFinite(span.ascent)) ? spans.reduce((sum, span) => sum + span.ascent, 0) : null;
  const rough = spans.some((span) => span.rough);
  const speed = preferences.novice ? 3 : 4.2;
  const load = preferences.mode === 'heavy' ? 1.18 : 1;
  const minutes = Math.ceil(((km / speed + (ascent ?? 0) / 500) * load * (rough ? 1.12 : 1) * 60 + 12) / 5) * 5;
  return { from, to, km, ascent, minutes, rough, start: route.nodes[from].name, end: route.nodes[to].name };
}

function meetsLimit(day, preferences) {
  return preferences.unit === 'hours' ? day.minutes <= preferences.limit * 60 : day.km <= preferences.limit;
}

function divide(route, preferences) {
  const terminal = route.nodes.length - 1;
  const candidates = [];
  function walk(from, trail) {
    const remaining = preferences.days - trail.length;
    if (remaining === 0) {
      if (from === terminal) candidates.push(trail);
      return;
    }
    for (let to = from + 1; to <= terminal - remaining + 1; to++) {
      if (remaining === 1 && to !== terminal) continue;
      const night = to === terminal ? null : overnight(route, to, preferences.mode);
      if (to < terminal && !night) continue;
      const day = segmentSummary(route, from, to, preferences);
      if (meetsLimit(day, preferences)) walk(to, [...trail, { ...day, night }]);
    }
  }
  walk(0, []);
  // Prefer a lower peak walking burden, then fewer total minutes.
  return candidates.sort((a, b) => cost(a) - cost(b))[0];
}

function cost(days) {
  return Math.max(...days.map((day) => day.minutes)) + days.reduce((sum, day) => sum + day.minutes, 0) / 100;
}

function alternatives(route, trail, preferences) {
  if (preferences.mode !== 'heavy') return trail;
  return trail.map((day, index) => {
    const tomorrow = trail[index + 1];
    if (!tomorrow) return day;
    const choices = [];
    for (let point = day.from + 1; point < tomorrow.to; point++) {
      if (point === day.to || !route.nodes[point].camp) continue;
      const today = segmentSummary(route, day.from, point, preferences);
      const next = segmentSummary(route, point, tomorrow.to, preferences);
      if (meetsLimit(today, preferences) && meetsLimit(next, preferences)) {
        choices.push({ status: point < day.to ? '进度落后' : '进度超前', name: route.nodes[point].camp, today, next });
      }
    }
    return { ...day, alternatives: choices };
  });
}

// FR-04: Recheck both days against the current itinerary before accepting a camp.
export function applyCampAlternative(plan, dayIndex, campPoint) {
  const { route, preferences, trail } = plan;
  if (preferences.mode !== 'heavy' || !Number.isInteger(dayIndex) || dayIndex < 0 || dayIndex >= trail.length - 1 || !Number.isInteger(campPoint)) {
    throw new RangeError('请选择有效的重装过夜日和备选营地。');
  }
  const current = alternatives(route, trail, preferences);
  const option = current[dayIndex].alternatives.find(({ today }) => today.to === campPoint);
  if (!option) throw new RangeError('这个营地已不符合当前行程条件。');

  const updatedTrail = [...trail];
  updatedTrail[dayIndex] = { ...option.today, night: option.name };
  updatedTrail[dayIndex + 1] = { ...option.next, night: trail[dayIndex + 1].night };
  return {
    ...plan,
    trail: alternatives(route, updatedTrail, preferences),
    maxMinutes: Math.max(...updatedTrail.map((day) => day.minutes)),
    score: cost(updatedTrail) + (plan.completed ? 15 : 0),
  };
}

// FR-07 and FR-08: A change to any daily segment requires saving again before export.
export function sameItinerary(plan, saved) {
  return Boolean(plan && saved && plan.route.id === saved.route.id
    && JSON.stringify(plan.preferences) === JSON.stringify(saved.preferences)
    && plan.trail.length === saved.trail.length
    && plan.trail.every((day, index) => {
      const savedDay = saved.trail[index];
      return day.from === savedDay.from && day.to === savedDay.to && day.night === savedDay.night;
    }));
}

export function isCalendarDate(value) {
  if (typeof value !== 'string' || !/^[0-9]{4}-[0-9]{2}-[0-9]{2}$/.test(value) || value.startsWith('0000-')) return false;
  const date = new Date(`${value}T00:00:00Z`);
  return Number.isFinite(date.getTime()) && date.toISOString().slice(0, 10) === value;
}

export function recommend(preferences, completedIds = []) {
  const { days, mode, unit, limit, date, region } = preferences;
  if (!isCalendarDate(date)) throw new RangeError('请输入有效的出发日期。');
  if (!['light', 'heavy'].includes(mode) || !['hours', 'km'].includes(unit) || !Number.isInteger(days) || days < 1 || days > 7 || !Number.isFinite(limit) || limit <= 0 || !region) {
    throw new RangeError('请选择区域，填入 1–7 天及有效的每日上限。');
  }
  const suggestions = [];
  for (const route of routes) {
    if (route.region !== region) continue;
    const plan = divide(route, preferences);
    if (!plan) continue;
    const completed = completedIds.includes(route.id);
    suggestions.push({
      route, preferences, trail: alternatives(route, plan, preferences), completed,
      km: round(plan.reduce((sum, day) => sum + day.km, 0)),
      ascent: plan.every((day) => Number.isFinite(day.ascent)) ? plan.reduce((sum, day) => sum + day.ascent, 0) : null,
      maxMinutes: Math.max(...plan.map((day) => day.minutes)),
      score: cost(plan) + (completed ? 15 : 0),
    });
  }
  return suggestions.sort((a, b) => a.score - b.score || a.route.id.localeCompare(b.route.id));
}

export function capacity(mode, days) {
  if (mode === 'light') return days === 1 ? [15, 25] : days <= 3 ? [22, 32] : [28, 38];
  return days === 1 ? [25, 38] : days <= 3 ? [42, 55] : [50, 65];
}

export function equipment(plan, forecastDays = plan.route.demoForecast?.slice(0, plan.trail.length) ?? [plan.route.dailyWeather]) {
  const { preferences, trail } = plan;
  const { mode, days } = preferences;
  const required = [
    ['饮水容器', '1 套', '按补给点与个人饮水需求安排'],
    ['徒步袜', `${Math.min(days, 3)} 双`, '含当日穿着，长线结合可用的洗晒条件'],
    ['速干衣', `${days > 1 ? 2 : 1} 件`, '含当日穿着'],
    ['离线地图与通信设备', '1 套', '记录行程与联系同伴'],
  ];
  const optional = [];
  if (mode === 'heavy' && days > 1) {
    required.push(['帐篷、睡袋和睡垫', '各 1 件或按小组分担', '睡眠与避风雨'], ['用餐和补给方案', '1 套', '按夜数和下一补给点安排食物及饮水']);
    optional.push(['炊具与适配燃料', '按用餐方案', '需要热餐且营地允许用火时选择']);
  }
  if (forecastDays.some((day) => day?.rain)) required.push(['防雨外层', '1 件', '行程内有雨']);
  if (forecastDays.some((day) => Number.isFinite(day?.low) && day.low <= 5)) required.push(['行进抓绒与休息保暖层', '各 1 件', '行程内温度较低，停留时单独保暖']);
  if (forecastDays.some((day) => day?.uv >= 3)) required.push(['防晒用品', '1 组', '行程中最高紫外线指数达到 3，结合帽子、墨镜和防晒用品']);
  if (trail.some((day) => day.rough)) optional.push(['登山杖', '1 对', '有碎石或崎岖路段']);
  optional.push(['备用上衣', '1 件', '按出汗量、天气和补给条件取舍']);
  return { required, optional };
}
