import { planDates } from './forecast.mjs';
import { getRouteMap, getRouteMaps } from './api.mjs';
import { mountReroute, rerouteMarkup } from './reroute-map.mjs';

const colors = ['#186cc9', '#c84e26', '#117b64', '#8246b2', '#9c6614', '#087f99', '#a43c6c'];
const attribution = '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';
const coordinates = ({ latitude, longitude }) => [latitude, longitude];

let active;

export function routeMapMarkup(plan) {
  return `
    <h2>路线地图</h2>
    <p id="route-map-status" class="subtext" role="status">正在加载路线地图…</p>
    <div id="route-map-controls" hidden>
      <label class="map-picker">显示<select id="route-map-day">
        <option value="">全程</option>
        ${plan.trail.map((_, index) => `<option value="${index}">第 ${index + 1} 天</option>`).join('')}
      </select></label>
    </div>
    <div id="route-map" class="route-map" role="region" aria-label="徒步路线地图" hidden></div>
    <ul id="route-map-legend" class="map-legend" aria-label="路线图例"></ul>
    ${rerouteMarkup}`;
}

export function closeRouteMap() {
  active?.controller.abort();
  active?.map?.remove();
  active = undefined;
}

// Local Web Mercator images rendered from Geofabrik's Hubei OSM extract.
// [filename, south-west, north-east]. No remote tiles are stored or printed.
const regions = {
  '武汉东湖': ['east', [30.48,114.315], [30.621,114.495]],
  '十堰武当山': ['wudang', [32.38,110.975], [32.438,111.05]],
  '武汉江夏三山': ['jiangxia', [30.29,114.22], [30.399,114.388]],
  '武汉江夏梁子湖': ['liangzi', [30.25,114.367], [30.31,114.455]],
};

function createMap(element, plan, status) {
  const map = L.map(element, { scrollWheelZoom: false, maxZoom: 19, zoomAnimation: false, fadeAnimation: false });
  map.attributionControl.addAttribution(attribution);
  L.control.scale({ imperial: false }).addTo(map);
  const local = regions[plan.preferences.region];
  const note = document.createElement('span');
  status.append(note);
  const online = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 19 });
  if (local) {
    const [name, sw, ne] = local;
    const pane = map.createPane('regional');
    pane.style.zIndex = '190';
    pane.style.pointerEvents = 'none';
    const baseUrl = '/maps/' + name + '.webp';
    const base = L.imageOverlay(baseUrl, [sw, ne], {
      pane: 'regional', alt: plan.preferences.region + '简化底图',
    }).addTo(map);
    // Remain usable even when the tile provider stalls or only some tiles load.
    let retries = 0;
    let retryTimer;
    const baseNote = document.createElement('span');
    status.append(baseNote);
    base.on('load', () => { baseNote.textContent = ''; });
    base.on('remove', () => clearTimeout(retryTimer));
    base.on('error', () => {
      if (retries >= 2) {
        baseNote.textContent = ' 区域底图暂不可用，请换网络后重新打开地图。';
        return;
      }
      baseNote.textContent = ' 正在重试区域底图…';
      retries++;
      retryTimer = setTimeout(() => {
        if (map.hasLayer(base)) base.setUrl(baseUrl + '?retry=' + retries);
      }, retries === 1 ? 400 : 1600);
    });
    L.control.layers({}, { '在线详细底图': online }, { collapsed: false }).addTo(map);
    online.on('tileerror', () => { note.textContent = ' 部分在线地图未加载，下层为区域简图。'; });
    online.on('remove', () => { note.textContent = ' 正在查看区域简图。'; });
    online.on('add', () => { note.textContent = ''; });
  } else {
    online.on('tileerror', () => { note.textContent = ' 在线底图暂不可用。'; });
  }
  online.addTo(map);
  return map;
}

function showRegionOnly(element, plan, status, state) {
  const local = regions[plan.preferences.region];
  if (!local && !plan.route.weatherPoint) return;
  element.hidden = false;
  status.textContent += ' 仅显示区域位置，不代表实际走法。';
  const map = createMap(element, plan, status);
  state.map = map;
  if (local) map.fitBounds(local.slice(1), { animate: false });
  else map.setView(coordinates(plan.route.weatherPoint), 12);
}

function marker(layer, point, label, text) {
  const icon = L.divIcon({ className: 'route-map-pin', html: label, iconSize: [30, 30], iconAnchor: [15, 15] });
  const popup = document.createElement('span');
  popup.textContent = text;
  L.marker(coordinates(point), { icon, title: text, alt: text }).bindPopup(popup).addTo(layer);
}

function drawRoadNotices(layer, notices, selection = '') {
  let count = 0;
  for (const notice of notices) {
    if (selection && (selection < notice.valid_from || selection > notice.valid_through)) continue;
    if (!notice.geometry?.length) continue;
    const points = notice.geometry.map(coordinates);
    const popup = document.createElement('p');
    popup.textContent = (notice.kind === 'closure' ? '已核实封闭：' : '已核实路况：') + notice.summary;
    L.polyline(points, { color: notice.kind === 'closure' ? '#af2520' : '#a45110',
      weight: 8, dashArray: '6 5', className: 'published-road-notice' }).bindPopup(popup).addTo(layer);
    marker(layer, notice.geometry[Math.floor(points.length / 2)], '警', popup.textContent);
    count++;
  }
  return count;
}

function drawRoute(map, legend, plan, data, selection, onSectionClick) {
  const overlay = L.layerGroup().addTo(map);
  const bounds = L.latLngBounds();
  const first = selection === '' ? 0 : Number(selection);
  const end = selection === '' ? plan.trail.length : first + 1;
  const start = data.nodes[plan.trail[first].from];
  legend.replaceChildren();
  if (start?.point) {
    marker(overlay, start.point, '起', start.name);
    bounds.extend(coordinates(start.point));
  }
  for (let index = first; index < end; index++) {
    const day = plan.trail[index];
    const color = colors[index];
    let hasTrack = false;
    for (let segmentIndex = day.from; segmentIndex < day.to; segmentIndex++) {
      const track = data.segments[segmentIndex] ?? [];
      if (track.length < 2) continue;
      hasTrack = true;
      const line = L.polyline(track.map(coordinates), { color, weight: 5, opacity: 0.92 }).addTo(overlay);
      if (onSectionClick) line.on('click', (event) => onSectionClick(segmentIndex, event));
      bounds.extend(line.getBounds());
    }
    if (hasTrack) {
      const row = document.createElement('li');
      const sample = document.createElement('span');
      sample.style.backgroundColor = color;
      row.append(sample, `第 ${index + 1} 天 · ${day.km.toFixed(2)} 公里`);
      legend.append(row);
    }
    const destination = data.nodes[day.to];
    if (destination?.point) {
      marker(overlay, destination.point, day.night ? '宿' : '终', day.night ? `${destination.name} · ${day.night}` : destination.name);
      bounds.extend(coordinates(destination.point));
    }
  }
  const warningCount = drawRoadNotices(overlay, plan.roadNotices ?? [],
    selection === '' ? '' : planDates(plan.preferences)[first]);
  if (warningCount) {
    const item = document.createElement('li');
    item.textContent = '虚线和「警」为已核实的受影响路段';
    legend.append(item);
  }
  if (!bounds.isValid()) {
    for (const { point, name } of data.nodes) {
      if (point) {
        marker(overlay, point, '点', name);
        bounds.extend(coordinates(point));
      }
    }
  }
  if (bounds.isValid()) map.fitBounds(bounds, { padding: [28, 28], maxZoom: 16, animate: false });
  return overlay;
}

export async function openRouteMap(plan, saved, onAdopt) {
  closeRouteMap();
  const status = document.querySelector('#route-map-status');
  const element = document.querySelector('#route-map');
  const picker = document.querySelector('#route-map-day');
  const controller = new AbortController();
  const state = { controller };
  active = state;
  try {
    const data = await getRouteMap(plan.route.id, saved?.id, controller.signal);
    if (active !== state) return;
    const hasTrack = data.segments.some((segment) => segment.length >= 2);
    if (!hasTrack && !data.nodes.some(({ point }) => point)) {
      status.textContent = plan.route.sourceKind === 'demo'
        ? '算法演示路线没有真实坐标，请在逐日行程中查看节点。'
        : '这条路线目前只有公开里程和路线说明，尚无可显示的轨迹坐标。';
      showRegionOnly(element, plan, status, state);
      return;
    }

    element.hidden = false;
    status.textContent = hasTrack ? '按天着色。点击标记可查看起点、过夜点和终点。' : '仅显示已核对的路线节点。';
    const map = createMap(element, plan, status);
    state.map = map;
    document.querySelector('#route-map-controls').hidden = !hasTrack;
    const legend = document.querySelector('#route-map-legend');
    const onSectionClick = plan.closed ? undefined : mountReroute(map, plan, saved, data, controller.signal, onAdopt);
    let overlay = drawRoute(map, legend, plan, data, picker.value, onSectionClick);
    picker.addEventListener('change', () => {
      overlay.remove();
      overlay = drawRoute(map, legend, plan, data, picker.value, onSectionClick);
    }, { signal: controller.signal });
  } catch (error) {
    if (active === state) {
      if (error.status === 503 && !state.map) {
        status.textContent = error.message;
        showRegionOnly(element, plan, status, state);
        return;
      }
      closeRouteMap();
      element.hidden = true;
      status.textContent = `地图暂不可用。${error.message}`;
    }
  }
}

export async function openComparisonMap(candidates, onView) {
  closeRouteMap();
  const status = document.querySelector('#candidate-map-note');
  const element = document.querySelector('#candidate-map');
  const controller = new AbortController();
  const state = { controller };
  active = state;
  element.hidden = true;
  status.textContent = '正在加载本页候选轨迹…';
  try {
    const tracks = await getRouteMaps(candidates.map(({ plan }) => plan.route.id), controller.signal);
    if (active !== state) return;
    const available = candidates.map((candidate) => ({ ...candidate, data: tracks[candidate.plan.route.id] }))
      .filter(({ data }) => data?.segments.some((segment) => segment.length >= 2));
    if (!available.length) {
      status.textContent = '本页候选暂无可用的轨迹坐标。';
      if (candidates.length) showRegionOnly(element, candidates[0].plan, status, state);
      return;
    }
    const count = `${available.length} / ${candidates.length} 条有可显示的轨迹`;
    status.textContent = `${count}。点击地图上的路线可打开详情。`;
    element.hidden = false;
    const map = createMap(element, candidates[0].plan, status);
    state.map = map;
    const bounds = L.latLngBounds();
    const legend = document.createElement('div');
    legend.className = 'comparison-legend';
    element.after(legend);
    controller.signal.addEventListener('abort', () => legend.remove(), { once: true });
    available.forEach(({ plan, index, data }, order) => {
      const color = colors[order % colors.length];
      const segments = data.segments.filter((segment) => segment.length >= 2);
      const line = L.polyline(segments.map((segment) => segment.map(coordinates)),
        { color: plan.closed ? '#902f2c' : color, weight: 5, dashArray: plan.closed ? '8 5' : undefined }).addTo(map);
      const popup = document.createElement('div');
      const text = document.createElement('p');
      text.textContent = `${plan.route.name} · ${plan.km.toFixed(2)} 公里${plan.closed ? ' · 已核实封闭' : ''}`;
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = '查看此路线';
      button.addEventListener('click', () => onView(index));
      popup.append(text, button);
      line.bindTooltip(text.cloneNode(true)).bindPopup(popup);
      const key = document.createElement('button');
      key.type = 'button';
      key.textContent = text.textContent;
      key.style.borderLeft = '5px solid ' + color;
      key.onclick = () => {
        map.fitBounds(line.getBounds(), { padding: [32, 32], maxZoom: 16, animate: false });
        line.bringToFront().openPopup();
        element.scrollIntoView({ block: 'nearest' });
      };
      legend.append(key);
      bounds.extend(line.getBounds());
    });
    const notices = new Map(available.flatMap(({ plan }) => (plan.roadNotices ?? []).map((notice) => [notice.id, notice])));
    drawRoadNotices(map, notices.values());
    const first = available[0];
    const pair = first.plan.route.endpoint_pair;
    if (pair && available.every(({ plan }) =>
      plan.route.endpoint_pair?.start_id === pair.start_id && plan.route.endpoint_pair?.end_id === pair.end_id)) {
      const start = first.data.nodes[0];
      const end = first.data.nodes.at(-1);
      if (start?.point) marker(map, start.point, '起', pair.start_name);
      if (end?.point) marker(map, end.point, '终', pair.end_name);
    }
    map.fitBounds(bounds, { padding: [24, 24], maxZoom: 16, animate: false });
  } catch (error) {
    if (active !== state) return;
    if (error.status === 503 && !state.map && candidates.length) {
      status.textContent = error.message;
      showRegionOnly(element, candidates[0].plan, status, state);
      return;
    }
    closeRouteMap();
    element.hidden = true;
    status.textContent = `地图暂不可用。${error.message}`;
  }
}

// Draw the saved full route independently of the user's current tab, zoom and day.
export async function printMap(plan, savedId, signal) {
  const local = regions[plan.preferences.region];
  const loadImage = async () => {
    if (!local) return null;
    const result = await fetch('/maps/' + local[0] + '.webp', { signal: AbortSignal.timeout(7000) });
    if (!result.ok) return null;
    return createImageBitmap(await result.blob());
  };
  const [data, image] = await Promise.all([
    getRouteMap(plan.route.id, savedId, signal).catch(() => null),
    loadImage().catch(() => null),
  ]);
  const project = (coords) => L.CRS.EPSG3857.latLngToPoint(L.latLng(coords), 16);
  const points = data?.segments.flat().map((p) => project(coordinates(p))) ?? [];
  const hasTrack = Boolean(data?.segments.some((s) => s.length > 1));
  const extent = L.bounds(points);
  for (const node of data?.nodes ?? []) if (node.point) extent.extend(project(coordinates(node.point)));
  if (!extent.isValid() && image) {
    extent.extend(project(local[1]));
    extent.extend(project(local[2]));
  }
  if (!extent.isValid()) return '<p>暂无地图数据，请参照逐日行程中的地名。</p>';
  const canvas = document.createElement('canvas');
  const w = canvas.width = 1600;
  const h = canvas.height = 460;
  const ctx = canvas.getContext('2d');
  const size = extent.getSize();
  const scale = Math.min((w - 110) / Math.max(size.x, 1), (h - 92) / Math.max(size.y, 1), 5);
  const center = extent.getCenter();
  if (image) {
    // Shift the print window within the local atlas when that still fits every stop.
    const sw = project(local[1]);
    const ne = project(local[2]);
    const margin = 42 / scale;
    function clampCenter(key, length, lower, upper) {
      const half = length / (2 * scale);
      if (upper - lower < 2 * half) return;
      const target = Math.max(lower + half, Math.min(upper - half, center[key]));
      center[key] = Math.max(extent.max[key] - half + margin, Math.min(extent.min[key] + half - margin, target));
    }
    clampCenter('x', w, sw.x, ne.x);
    clampCenter('y', h, ne.y, sw.y);
  }
  const xy = (latlng) => {
    const offset = project(latlng).subtract(center).multiplyBy(scale);
    return [w / 2 + offset.x, h / 2 + offset.y];
  };
  ctx.fillStyle = '#f4f3e9';
  ctx.fillRect(0, 0, w, h);
  if (image) {
    const [left, bottom] = xy(local[1]);
    const [right, top] = xy(local[2]);
    ctx.drawImage(image, left, top, right - left, bottom - top);
    image.close();
  }
  ctx.lineJoin = ctx.lineCap = 'round';
  const legend = [];
  if (data) {
    plan.trail.forEach((day, i) => {
      const segments = data.segments.slice(day.from, day.to).filter((segment) => segment.length > 1);
      if (!segments.length) return;
      ctx.beginPath();
      for (const segment of segments) {
        ctx.moveTo(...xy(coordinates(segment[0])));
        for (const p of segment.slice(1)) ctx.lineTo(...xy(coordinates(p)));
      }
      ctx.strokeStyle = '#fff';
      ctx.lineWidth = 15;
      ctx.stroke();
      ctx.strokeStyle = colors[i];
      ctx.lineWidth = 9;
      ctx.stroke();
      legend.push(`<b style="color:${colors[i]}">━ 第 ${i+1} 天</b>`);
    });
    ctx.font = 'bold 25px sans-serif';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    const stops = [plan.trail[0].from, ...plan.trail.map(day => day.to)];
    stops.forEach((index, i) => {
      const node = data.nodes[index];
      if (!node?.point) return;
      const [x, y] = xy(coordinates(node.point));
      ctx.beginPath();
      ctx.arc(x, y, 23, 0, 2 * Math.PI);
      ctx.fillStyle = '#185c47';
      ctx.fill();
      ctx.lineWidth = 3;
      ctx.strokeStyle = '#fff';
      ctx.stroke();
      ctx.fillStyle = '#fff';
      ctx.fillText(!i ? '起' : i === plan.trail.length ? '终' : String(i), x, y);
    });
  }
  const caption = !data ? '轨迹读取失败，仅显示区域位置' : !hasTrack ? '无轨迹坐标，仅供区域定位'
    : [image ? '' : '底图缺失', '上北', ...legend, plan.trail.length > 1 ? '数字为过夜顺序' : ''].filter(Boolean).join('　');
  return `<img alt="全程路线地图" src="${canvas.toDataURL()}"><figcaption>${caption}　© OpenStreetMap contributors · ODbL</figcaption>`;
}
