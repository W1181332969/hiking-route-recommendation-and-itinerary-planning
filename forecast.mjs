export function planDates({ date, days }) {
  const start = Date.parse(`${date}T00:00:00Z`);
  return Array.from({ length: days }, (_, index) => new Date(start + index * 86400000).toISOString().slice(0, 10));
}

export function sunProtection(uv) {
  if (!Number.isFinite(uv)) return '紫外线数据缺失，出发前查当地预报。';
  if (uv >= 8) return '防晒，尽量避开正午暴露，准备遮阳帽、墨镜和防晒用品。';
  if (uv >= 3) return '需要防晒，准备遮阳帽、墨镜和防晒用品。';
  return '指数较低，长时间暴露时仍注意遮阳。';
}

const conditions = {
  0: '晴', 1: '大致晴朗', 2: '多云', 3: '阴', 45: '雾', 48: '雾凇',
  51: '小毛毛雨', 53: '毛毛雨', 55: '强毛毛雨', 56: '冻毛毛雨', 57: '强冻毛毛雨',
  61: '小雨', 63: '中雨', 65: '强降雨', 66: '冻雨', 67: '强冻雨', 71: '小雪',
  73: '中雪', 75: '强降雪', 77: '雪粒', 80: '小阵雨', 81: '阵雨', 82: '强阵雨',
  85: '阵雪', 86: '强阵雪', 95: '雷暴', 96: '雷暴伴冰雹', 99: '雷暴伴强冰雹',
};
const attentionCodes = [56, 57, 65, 66, 67, 75, 82, 86, 95, 96, 99];

const number = (value) => Number.isFinite(value) ? value : null;
const time = (value) => typeof value === 'string' && /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/.test(value) ? value.slice(11, 16) : null;

export async function loadForecast(point, dates) {
  const url = new URL('https://api.open-meteo.com/v1/forecast');
  url.search = new URLSearchParams({
    latitude: point.latitude, longitude: point.longitude, timezone: point.timezone,
    current: 'temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m,wind_direction_10m,precipitation,surface_pressure',
    daily: 'weather_code,temperature_2m_min,temperature_2m_max,uv_index_max,rain_sum,precipitation_sum,precipitation_probability_max,wind_gusts_10m_max,sunrise,sunset',
    forecast_days: '16',
  });
  const response = await fetch(url, { signal: AbortSignal.timeout(8000) });
  if (!response.ok) throw new Error('天气服务暂不可用');
  const { daily, current } = await response.json();
  const now = time(current?.time) && Number.isFinite(current.temperature_2m) ? {
    time: current.time.slice(0, 16).replace('T', ' '),
    condition: conditions[current.weather_code] ?? '天气现象待确认',
    temperature: current.temperature_2m, feels: number(current.apparent_temperature),
    humidity: number(current.relative_humidity_2m), pressure: number(current.surface_pressure),
    wind: number(current.wind_speed_10m), rainfall: number(current.precipitation),
    interval: current.interval > 0 ? current.interval / 60 : null,
    direction: Number.isFinite(current.wind_direction_10m)
      ? ['北','东北','东','东南','南','西南','西','西北'][Math.round(current.wind_direction_10m / 45) % 8] : null,
  } : null;
  if (!now && !Array.isArray(daily?.time)) throw new Error('天气服务未返回有效数据');
  const rows = dates.map((date) => {
    const i = Array.isArray(daily?.time) ? daily.time.indexOf(date) : -1;
    if (i < 0) return null;
    const get = (field) => number(daily[field]?.[i]);
    const code = get('weather_code');
    const low = get('temperature_2m_min');
    const high = get('temperature_2m_max');
    const uv = get('uv_index_max');
    const rain = get('rain_sum');
    const precipitation = get('precipitation_sum');
    const probability = get('precipitation_probability_max');
    const gust = get('wind_gusts_10m_max');
    if (![code, low, high, uv, rain, precipitation, probability, gust].some(Number.isFinite)) return null;
    return {
      condition: conditions[code] ?? '天气现象待确认', low, high, uv,
      rain: rain === null ? null : rain > 0, precipitation, probability, gust,
      sunrise: time(daily.sunrise?.[i]), sunset: time(daily.sunset?.[i]),
      concern: attentionCodes.includes(code) ? `模型提示${conditions[code]}，请核对出行地官方预警。` : '',
    };
  });
  return { now, rows };
}
