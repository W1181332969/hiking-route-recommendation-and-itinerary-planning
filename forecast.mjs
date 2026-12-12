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

export async function loadForecast(point, dates, today) {
  const forecastDates = planDates({ date: today, days: 16 });
  if (!dates.some((date) => forecastDates.includes(date))) return [];
  const url = new URL('https://api.open-meteo.com/v1/forecast');
  url.search = new URLSearchParams({
    ...point,
    daily: 'weather_code,temperature_2m_min,temperature_2m_max,uv_index_max,rain_sum',
    forecast_days: '16',
  });
  const response = await fetch(url, { signal: AbortSignal.timeout(8000) });
  if (!response.ok) throw new Error('天气服务暂不可用');
  const { daily } = await response.json();
  if (!Array.isArray(daily?.time)) throw new Error('天气服务未返回逐日数据');
  return dates.map((date) => {
    const index = daily.time.indexOf(date);
    if (index < 0) return null;
    const code = daily.weather_code?.[index];
    const low = daily.temperature_2m_min?.[index];
    const high = daily.temperature_2m_max?.[index];
    const uv = daily.uv_index_max?.[index];
    const rainTotal = daily.rain_sum?.[index];
    if (![code, low, high, uv, rainTotal].some(Number.isFinite)) return null;
    return {
      condition: conditions[code] ?? '天气现象待确认',
      low, high, uv, rain: Number.isFinite(rainTotal) ? rainTotal > 0 : null,
      concern: attentionCodes.includes(code) ? '气象模型提示需留意的天气，请查出行地官方预警。' : '',
    };
  });
}
