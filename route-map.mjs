import { getRouteMap } from './api.mjs';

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
    <ul id="route-map-legend" class="map-legend" aria-label="路线图例"></ul>`;
}

export function closeRouteMap() {
  active?.controller.abort();
  active?.map?.remove();
  active = undefined;
}

function marker(layer, point, label, text) {
  const icon = L.divIcon({ className: 'route-map-pin', html: label, iconSize: [30, 30], iconAnchor: [15, 15] });
  const popup = document.createElement('span');
  popup.textContent = text;
  L.marker(coordinates(point), { icon, title: text, alt: text }).bindPopup(popup).addTo(layer);
}

function drawRoute(map, legend, plan, data, selection) {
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
    const tracks = data.segments.slice(day.from, day.to).filter((segment) => segment.length >= 2);
    for (const track of tracks) {
      const line = L.polyline(track.map(coordinates), { color, weight: 5, opacity: 0.92 }).addTo(overlay);
      bounds.extend(line.getBounds());
    }
    if (tracks.length) {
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

export async function openRouteMap(plan, savedId) {
  closeRouteMap();
  const status = document.querySelector('#route-map-status');
  const element = document.querySelector('#route-map');
  const picker = document.querySelector('#route-map-day');
  const controller = new AbortController();
  const state = { controller };
  active = state;
  try {
    const data = await getRouteMap(plan.route.id, savedId, controller.signal);
    if (active !== state) return;
    const hasTrack = data.segments.some((segment) => segment.length >= 2);
    if (!hasTrack && !data.nodes.some(({ point }) => point)) {
      status.textContent = plan.route.sourceKind === 'demo'
        ? '算法演示路线没有真实坐标，请在逐日行程中查看节点。'
        : '这条路线目前只有公开里程和路线说明，尚无可显示的轨迹坐标。';
      return;
    }

    element.hidden = false;
    const map = L.map(element, { scrollWheelZoom: false, maxZoom: 19, zoomAnimation: false, fadeAnimation: false });
    state.map = map;
    status.textContent = hasTrack ? '按天着色。点击标记可查看起点、过夜点和终点。' : '仅显示已核对的路线节点。';
    map.attributionControl.addAttribution(attribution);
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 19 })
      .on('tileerror', () => {
        if (active === state) status.textContent = '地图底图暂不可用，仍可查看本地路线轨迹和节点。';
      }).addTo(map);
    document.querySelector('#route-map-controls').hidden = !hasTrack;
    const legend = document.querySelector('#route-map-legend');
    let overlay = drawRoute(map, legend, plan, data, picker.value);
    picker.addEventListener('change', () => {
      overlay.remove();
      overlay = drawRoute(map, legend, plan, data, picker.value);
    }, { signal: controller.signal });
  } catch (error) {
    if (active === state) {
      closeRouteMap();
      element.hidden = true;
      status.textContent = `地图暂不可用。${error.message}`;
    }
  }
}
