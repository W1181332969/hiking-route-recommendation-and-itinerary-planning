export function newRequestId() {
  // getRandomValues is available when the demo runs over HTTP on a server IP.
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('');
  return [hex.slice(0, 8), hex.slice(8, 12), hex.slice(12, 16), hex.slice(16, 20), hex.slice(20)].join('-');
}

class RequestError extends Error {
  constructor(message, retryable = false, status = 0) {
    super(message);
    this.retryable = retryable;
    this.status = status;
  }
}

function actionName(path, method) {
  if (path === '/auth/logout') return '退出登录';
  if (path === '/auth/login') return '登录';
  if (path === '/auth/register') return '注册';
  if (path.endsWith('/map') || path.startsWith('/routes/maps?')) return '读取地图';
  if (path.startsWith('/itineraries') && method !== 'GET') return '保存行程';
  return '请求';
}

// Only replay reads or writes that are safe to repeat after a lost acknowledgement.
async function withRetry(action, signal) {
  for (let attempt = 0; ; attempt++) {
    signal?.throwIfAborted();
    try {
      return await action();
    } catch (error) {
      if (!error.retryable || attempt >= (error.status === 503 ? 2 : 1)) throw error;
      await new Promise(resolve => setTimeout(resolve, attempt === 0 ? 400 : 1600));
    }
  }
}

async function request(path, { method = 'GET', body, signal, notFoundMessage, timeout = 8000 } = {}) {
  const operation = actionName(path, method);
  const controller = new AbortController();
  const cancel = () => controller.abort();
  if (signal?.aborted) cancel();
  else signal?.addEventListener('abort', cancel, { once: true });

  let timedOut = false;
  const timer = setTimeout(() => {
    timedOut = true;
    cancel();
  }, timeout);
  try {
    const response = await fetch('/api' + path, {
      method,
      signal: controller.signal,
      headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    if (!response.ok) {
      if (response.status === 404 && notFoundMessage) throw new Error(notFoundMessage);
      const detail = (await response.json().catch(() => null))?.detail;
      if (response.status === 401 && path === '/auth/logout') return null;
      if (response.status === 401 && !path.startsWith('/auth/')) globalThis.window?.dispatchEvent(new Event('hiking-session-expired'));
      if (response.status === 409 && path.startsWith('/itineraries/')) throw new Error('行程已在另一处更新，请从「我的行程」重新打开。');
      if (response.status === 503) {
        const hint = path === '/auth/logout' ? '尚未确认退出，请稍后再试。'
          : path === '/itineraries' && method === 'POST' ? '请先到「我的行程」核对保存结果。' : '';
        const message = operation + '暂不可用（HTTP 503）。' + hint + '可换用手机热点重试。';
        throw new RequestError(message, !response.headers.has('Retry-After'), 503);
      }
      const fallback = response.status === 401 ? '登录已过期，请重新登录。'
        : response.status === 403 ? '请从本站首页登录后重试。'
        : response.status === 422 ? '请刷新页面后重新提交。'
        : '请检查网络或稍后重试。';
      const message = typeof detail === 'string' ? detail : operation + '失败（HTTP ' + response.status + '）。' + fallback;
      throw new RequestError(message, response.status === 408 || response.status >= 500);
    }
    return response.status === 204 ? null : await response.json();
  } catch (error) {
    if (timedOut) throw new RequestError(operation + '超时，请稍后重试。', true);
    if (error instanceof TypeError) throw new RequestError(operation + '时无法连接服务器，请检查网络。', true);
    if (error instanceof SyntaxError && operation !== '请求') throw new RequestError(operation + '时服务器返回了异常内容，请刷新后重试。', true);
    throw error;
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener('abort', cancel);
  }
}

export const getAccount = () => request('/auth/me');
export const logIn = (credentials) => request('/auth/login', { method: 'POST', body: credentials });
export const registerAccount = (credentials) => request('/auth/register', { method: 'POST', body: credentials });
export const logOut = () => withRetry(() => request('/auth/logout', { method: 'POST', body: {} }));

export function dayView(day) {
  return {
    from: day.start_index, to: day.end_index, start: day.start, end: day.end,
    km: day.distance_meters / 1000, ascent: day.ascent_meters, minutes: day.estimated_minutes,
    rough: day.rough, night: day.night, estimateBasis: day.estimate_basis,
  };
}

export function planView(plan) {
  const route = {
    ...plan.route, source: plan.route.source_url, sourceKind: plan.route.source_kind,
    weatherPoint: plan.route.weather_point,
  };
  const trail = plan.days.map(dayView);
  if (plan.preferences.mode === 'heavy') {
    trail.slice(0, -1).forEach((day, index) => {
      day.alternatives = plan.alternatives[index].map((option) => ({
        status: option.node_index < day.to ? '进度落后' : '进度超前',
        name: option.name, today: dayView(option.today), next: dayView(option.tomorrow),
      }));
    });
  }
  return {
    closed: plan.closed ?? false, route, preferences: plan.preferences, trail, km: plan.total_distance_meters / 1000,
    roadNotices: plan.road_notices ?? [],
    ascent: plan.estimated_without_full_ascent ? null : trail.reduce((total, day) => total + day.ascent, 0),
    maxMinutes: plan.peak_minutes, completed: plan.completed_before, timeLimitUnconfirmed: plan.time_limit_unconfirmed,
  };
}


function candidateView(candidate, preferences, notices, closed = false) {
  if (Array.isArray(candidate.days)) return { ...planView(candidate), closed };
  return {
    compact: true, closed, preferences,
    route: { ...candidate.route, sourceKind: candidate.route.source_kind, weatherPoint: candidate.route.weather_point },
    trail: candidate.estimate_bases.map(estimateBasis => ({ estimateBasis })),
    km: candidate.total_distance_meters / 1000, ascent: candidate.ascent_meters,
    maxMinutes: candidate.peak_minutes, completed: candidate.completed_before,
    timeLimitUnconfirmed: candidate.time_limit_unconfirmed,
    roadNotices: candidate.notice_ids.map(id => notices[id]).filter(Boolean),
  };
}

export async function getCandidatePlan(candidate, signal) {
  const data = await request('/plans/preview?include_closed=true', {
    method: 'POST', body: { route_id: candidate.route.id, preferences: candidate.preferences }, signal,
  });
  return planView(data);
}

const savedView = (entry) => ({ ...entry, plan: planView(entry.plan) });
const pathFor = (id) => '/itineraries/' + encodeURIComponent(id);
const submit = (path, body) => request(path, { method: 'POST', body });

export async function recommendRoutes(preferences, signal, endpoints, catalogOnly = false, explain = false) {
  const params = new URLSearchParams();
  if (endpoints) {
    params.set('start_id', endpoints.start);
    params.set('end_id', endpoints.end);
  } else if (catalogOnly) {
    params.set('catalog_only', 'true');
  }
  if (explain) {
    params.set('explain', 'true');
    params.set('compact', 'true');
    if (!catalogOnly) params.set('alternative_days', 'true');
    if (!endpoints && !catalogOnly && preferences.days === 1) params.set('all_pairs', 'true');
  }
  const path = params.size ? '/recommendations?' + params : '/recommendations';
  const result = await request(path, { method: 'POST', body: preferences, signal, timeout: explain ? 15000 : 8000 });
  if (!explain) return result.map(planView);
  const notices = result.notice_catalog ?? {};
  return {
    plans: result.plans.map(plan => candidateView(plan, preferences, notices)),
    diagnostics: result.diagnostics,
    dayGroups: (result.alternative_day_groups ?? []).map(({ days, plans }) => ({
      days, plans: plans.map(plan => candidateView(plan, { ...preferences, days }, notices)),
    })),
    closedPlans: (result.closed_plans ?? []).map(plan => candidateView(plan, preferences, notices, true)),
  };
}

export async function loadRegions() {
  const message = '当前地址没有可用的地区接口。请拉取最新版并重启 FastAPI，再通过它的地址打开。';
  try {
    const result = await request('/regions', { notFoundMessage: message });
    if (!Array.isArray(result)) throw new Error(message);
    return result;
  } catch (error) {
    if (error instanceof SyntaxError) throw new Error(message);
    throw error;
  }
}

export function loadEndpointPairs(region, signal) {
  return request('/endpoint-pairs?' + new URLSearchParams({ region }), { signal });
}

export async function previewPlan(plan, campChanges, saved) {
  const data = saved
    ? await submit(pathFor(saved.id) + '/preview', { revision: saved.revision, camp_changes: campChanges })
    : await submit('/plans/preview', { route_id: plan.route.id, preferences: plan.preferences, camp_changes: campChanges });
  return planView(data);
}

export async function findReplacementPlans(plan, saved, section, signal) {
  const path = saved ? pathFor(saved.id) + '/reroute' : '/plans/reroute';
  const body = saved ? { revision: saved.revision, section }
    : { route_id: plan.route.id, preferences: plan.preferences, section };
  return (await request(path, { method: 'POST', body, signal })).map(planView);
}

export function reportRouteSection(plan, saved, section, report, signal) {
  return request('/route-feedback', {
    method: 'POST', signal,
    body: { ...report, route_id: plan.route.id, itinerary_id: saved?.id, section },
  });
}

const pendingSaves = new WeakMap();
export async function savePlan(plan, campChanges, saved) {
  if (saved) return updateSaved(saved, { camp_changes: campChanges });
  const requestId = pendingSaves.get(plan) ?? newRequestId();
  pendingSaves.set(plan, requestId);
  const body = {
    request_id: requestId, route_id: plan.route.id, preferences: plan.preferences, camp_changes: campChanges,
  };
  const result = savedView(await withRetry(() => submit('/itineraries', body)));
  pendingSaves.delete(plan);
  return result;
}

export async function updateSaved(saved, fields) {
  return savedView(await request(pathFor(saved.id), {
    method: 'PATCH', body: { revision: saved.revision, ...fields },
  }));
}

export async function getSaved(id) {
  return savedView(await request(pathFor(id)));
}

export async function listSaved(signal) {
  return (await request('/itineraries', { signal })).map(savedView);
}

export function getRouteMap(routeId, savedId, signal) {
  const path = savedId ? pathFor(savedId) : '/routes/' + encodeURIComponent(routeId);
  return withRetry(() => request(path + '/map', { signal }), signal);
}

export function getRouteMaps(routeIds, signal) {
  const params = new URLSearchParams();
  for (const id of routeIds) params.append('ids', id);
  return withRetry(() => request('/routes/maps?' + params, { signal }), signal);
}
