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
