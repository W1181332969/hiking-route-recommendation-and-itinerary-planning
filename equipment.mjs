import { planDates } from './forecast.mjs';

export const modeLabel = (mode) => mode === 'heavy' ? '重装' : '轻装';
export function isCalendarDate(value) {
  if (typeof value !== 'string' || !/^[0-9]{4}-[0-9]{2}-[0-9]{2}$/.test(value) || value.startsWith('0000-')) return false;
  const date = new Date(`${value}T00:00:00Z`);
  return Number.isFinite(date.getTime()) && date.toISOString().slice(0, 10) === value;
}
export function capacity(mode, days) {
  if (mode === 'light') return days === 1 ? [15, 25] : days <= 3 ? [22, 32] : [28, 38];
  return days === 1 ? [25, 38] : days <= 3 ? [42, 55] : [50, 65];
}

export function equipment(plan, forecastDays = []) {
  const { preferences, trail } = plan;
  const { mode, days } = preferences;
  const required = [
    ['饮水容器', '1 套', '按补给点与个人饮水需求安排'],
    ['徒步袜', `${Math.min(days, 3)} 双`, '含当日穿着，长线结合可用的洗晒条件'],
    ['速干衣', `${days > 1 ? 2 : 1} 件`, '含当日穿着'],
    ['离线地图与通信设备', '1 套', '记录行程与联系同伴'],
  ];
  const optional = [];
  const nights = trail.filter((day) => day.night);
  if (mode === 'heavy' && nights.length) {
    required.push(
      ['帐篷、睡袋和睡垫', '各 1 件或按小组分担', `行程有 ${nights.length} 晚露营，首晚安排在${nights[0].night}`],
      ['用餐和补给方案', '1 套', `按 ${nights.length} 晚露营及下一补给点安排食物和饮水`],
    );
    optional.push(['炊具与适配燃料', '按用餐方案', '需要热餐且营地允许用火时选择']);
  }
  if (mode === 'light' && nights.length) {
    required.push(['住宿预订与入住信息', '1 份', `行程有 ${nights.length} 晚住宿，首晚安排在${nights[0].night}`]);
  }
  if (forecastDays.some(Boolean)) {
    const dates = planDates(preferences);
    const firstMatch = (condition) => forecastDays.slice(0, dates.length).findIndex(condition);
    const on = (index) => `第 ${index + 1} 天（${dates[index]}）`;
    const rain = firstMatch((day) => day?.rain);
    const cold = firstMatch((day) => Number.isFinite(day?.low) && day.low <= 5);
    const sun = firstMatch((day) => Number.isFinite(day?.uv) && day.uv >= 3);
    if (rain >= 0) required.push(['防雨外层', '1 件', `${on(rain)}参考点预报有雨`]);
    if (cold >= 0) required.push(['行进抓绒与休息保暖层', '各 1 件', `${on(cold)}参考点预报最低 ${forecastDays[cold].low}°C，达到低温备装条件`]);
    if (sun >= 0) required.push(['防晒用品', '1 组', `${on(sun)}参考点预报最高紫外线指数 ${forecastDays[sun].uv}`]);
  }
  const roughDay = trail.findIndex((day) => day.rough);
  if (roughDay >= 0) optional.push(['登山杖', '1 对', `第 ${roughDay + 1} 天包含碎石或崎岖路面`]);
  optional.push(['备用上衣', '1 件', '按出汗量、天气和补给条件取舍']);
  return { required, optional };
}
