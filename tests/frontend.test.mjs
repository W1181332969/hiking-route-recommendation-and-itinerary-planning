import assert from 'node:assert/strict';
import test from 'node:test';

import { dayView, getRouteMaps, planView, recommendRoutes } from '../api.mjs';
import { estimateLabel, paginateCandidates } from '../candidates.mjs';
import { loadForecast } from '../forecast.mjs';
import { equipment, isCalendarDate } from '../equipment.mjs';

const day = {
  start_index: 0, end_index: 2, start: '入口', end: '出口', distance_meters: 3250,
  ascent_meters: null, estimated_minutes: 75, rough: true, night: null, estimate_basis: 'partial_elevation',
};
const route = {
  id: 'sample-route', name: '示例', source_kind: 'osm', source_url: 'https://example.org',
  weather_point: { latitude: 30, longitude: 114, timezone: 'Asia/Shanghai' }, demo_forecast: [],
};
const plan = {
  route, preferences: { days: 1, mode: 'light' }, days: [day], alternatives: [[]],
  total_distance_meters: 3250, estimated_without_full_ascent: true, peak_minutes: 75,
  completed_before: false, time_limit_unconfirmed: true,
};

test('equipment follows planned overnight stops and cites the forecast day and readings', () => {
  const days = [{ rough: false, night: '乐游苑' }, { rough: true, night: null }];
  const preferences = { mode: 'light', date: '2028-02-29', days: 2 };
  const forecasts = [null, { rain: true, low: 4, uv: 5 }];
  const light = equipment({ preferences, trail: days }, forecasts);
  assert.match(light.required.find(([name]) => name === '住宿预订与入住信息')[2], /乐游苑/);
  assert.match(light.required.find(([name]) => name === '防雨外层')[2], /第 2 天（2028-03-01）/);
  assert.match(light.required.find(([name]) => name === '行进抓绒与休息保暖层')[2], /4°C/);
  assert.match(light.required.find(([name]) => name === '防晒用品')[2], /指数 5/);
  assert.match(light.optional.find(([name]) => name === '登山杖')[2], /第 2 天/);
  assert.ok(!light.required.some(([name]) => name.includes('帐篷')));
  const heavy = { ...preferences, mode: 'heavy' };
  assert.ok(equipment({ preferences: heavy, trail: [{ night: '营地'}, { night: null }] })
    .required.some(([name]) => name.includes('帐篷')));
  assert.ok(!equipment({ preferences: { ...heavy, days: 1 }, trail: [{ night: null }] })
    .required.some(([name]) => name.includes('帐篷')));
});

test('day mapping preserves missing ascent and converts metres to kilometres', () => {
  assert.deepEqual(dayView(day), {
    from: 0, to: 2, start: '入口', end: '出口', km: 3.25, ascent: null, minutes: 75,
    rough: true, night: null, estimateBasis: 'partial_elevation',
  });
});

test('plan mapping preserves the route source and time uncertainty', () => {
  const view = planView(plan);
  assert.equal(view.route.source, 'https://example.org');
  assert.equal(view.route.weatherPoint, route.weather_point);
  assert.equal(view.ascent, null);
  assert.equal(view.timeLimitUnconfirmed, true);
});

test('heavy route alternatives preserve arrival directions and are attached to the correct day', () => {
  const view = planView({
    ...plan, preferences: { days: 2, mode: 'heavy' }, days: [day, day],
    alternatives: [[{ node_index: 1, name: '营地', today: day, tomorrow: day }], []],
  });
  assert.equal(view.trail[0].alternatives[0].status, '进度落后');
  assert.equal(view.trail[1].alternatives, undefined);
});

test('filter retains the original candidate index across pagination', () => {
  const candidates = Array.from({ length: 26 }, (_, index) => ({ route: { name: `步道 ${index}` } }));
  assert.equal(paginateCandidates(candidates, '', 1).entries[0].index, 12);
  const filtered = paginateCandidates(candidates, ' 步道 25 ', 9);
  assert.deepEqual(filtered.entries.map(({index}) => index), [25]);
  assert.equal(filtered.index, 0);
});

test('an empty filter result produces a safe empty page', () => {
  assert.deepEqual(paginateCandidates([plan], '缺失路线', -1), {
    index: 0, totalPages: 1, count: 0, entries: [],
  });
});

test('calendar dates handle leap years and reject invalid dates', () => {
  assert.equal(isCalendarDate('2028-02-29'), true);
  for (const date of ['2026-02-29', '2028-04-31', '2028-2-9', 'invalid']) {
    assert.equal(isCalendarDate(date), false);
  }
});

test('estimate labels distinguish missing and complete elevation', () => {
  assert.equal(estimateLabel([{ estimateBasis: 'distance_only' }]), '仅按里程估算');
  assert.equal(estimateLabel([{ estimateBasis: 'elevation' }]), '按里程和爬升估算');
  assert.equal(estimateLabel([{ estimateBasis: 'public_reference' }]), '含公开用时参考');
});

test('normal recommendations omit catalogue mode and multiple maps use one request', async (t) => {
  const paths = [];
  t.mock.method(globalThis, 'fetch', async (path) => {
    paths.push(path);
    return new Response(path.includes('/maps?') ? '{}' : '[]');
  });
  await recommendRoutes({ days: 1 });
  await recommendRoutes({ days: 1 }, undefined, undefined, true);
  await getRouteMaps(['a', 'b']);
  assert.deepEqual(paths, [
    '/api/recommendations', '/api/recommendations?catalog_only=true', '/api/routes/maps?ids=a&ids=b',
  ]);
});

test('current weather is separate from the plan, preserving zero, missing and out-of-window dates', async t => {
  t.mock.method(globalThis, 'fetch', async url => {
    assert.equal(url.searchParams.get('timezone'), 'Asia/Shanghai');
    assert.match(url.searchParams.get('current'), /relative_humidity_2m/);
    return Response.json({
      current: { time: '2026-11-05T12:15', temperature_2m: 0, wind_direction_10m: 360, weather_code: 0 },
      daily: { time: ['2026-11-05', '2026-11-06'], weather_code: [1, 95], uv_index_max: [8, 0],
        precipitation_probability_max: [34, 92], sunrise: ['2026-11-05T06:18', '2026-11-06T06:19'] },
    });
  });
  const { rows, now } = await loadForecast(route.weather_point, ['2026-11-06','2026-11-30']);
  assert.equal(now.temperature, 0);
  assert.equal(now.direction, '北');
  assert.equal(now.humidity, null);
  assert.equal(rows[0].probability, 92);
  assert.equal(rows[0].uv, 0);
  assert.equal(rows[0].sunrise, '06:19');
  assert.match(rows[0].concern, /雷暴/);
  assert.equal(rows[1], null);
});

test('logout and save recover once from proxy failures and reuse the save id', async t => {
  const { logOut, savePlan } = await import('../api.mjs');
  const attempts = [];
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    attempts.push([url, options.body]);
    if (attempts.length % 2) return new Response('Bad Gateway', { status: 502 });
    if (url === '/api/auth/logout') return new Response(null, { status: 204 });
    return Response.json({ id: 'ok', plan });
  });
  assert.equal((await savePlan(planView(plan), [], null)).id, 'ok');
  assert.ok(JSON.parse(attempts[0][1]).request_id);
  assert.deepEqual(attempts[0], attempts[1]);
  assert.equal(await logOut(), null);
  assert.equal(attempts.length, 4);
});

test('a rejected write reports its real operation and is not retried', async t => {
  const { logOut, savePlan } = await import('../api.mjs');
  const requests = t.mock.method(globalThis, 'fetch', async () => new Response('Forbidden', { status: 403 }));
  await assert.rejects(logOut(), /退出登录失败.*403/);
  await assert.rejects(savePlan(planView(plan), [], null), /保存行程失败.*403/);
  assert.equal(requests.mock.callCount(), 2);
});

test('map requests tolerate two 503 responses, then stop and respect cancellation', async t => {
  const { getRouteMap } = await import('../api.mjs');
  let calls = 0;
  t.mock.method(globalThis, 'fetch', async () => {
    calls++;
    if (calls === 3) return Response.json({ segments: [] });
    return new Response('Service unavailable', {status: 503});
  });
  assert.deepEqual(await getRouteMap('abc'), { segments: [] });
  assert.equal(calls, 3);
  await assert.rejects(getRouteMaps(['abc']), /读取地图.*HTTP 503/);
  assert.equal(calls, 6);
  const c = new AbortController();
  c.abort();
  await assert.rejects(getRouteMap('abc', null, c.signal), {name:'AbortError'});
  assert.equal(calls, 6);
});

test('a server-directed pause is respected and a failed logout never reports success', async t => {
  const { logOut } = await import('../api.mjs');
  const calls = t.mock.method(globalThis, 'fetch', async () =>
    new Response('Unavailable', { status: 503, headers: { 'Retry-After': '60' } }));
  await assert.rejects(logOut(), /503.*尚未确认退出/);
  assert.equal(calls.mock.callCount(), 1);
});
