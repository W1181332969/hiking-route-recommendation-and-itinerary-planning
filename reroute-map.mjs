import { findReplacementPlans, getRouteMap, reportRouteSection } from './api.mjs';

export const rerouteMarkup = `
  <section id="route-adjustment" class="route-adjustment" hidden aria-label="避让和路况反馈">
    <button type="button" id="pick-blocked-section" aria-expanded="false">避开路段</button>
    <div id="blocked-controls" hidden>
      <p class="hint">点地图上的路线，或按距起点的里程选择一段。选中后在地图上标红。</p>
      <label for="blocked-section">需要避开的路段</label>
      <select id="blocked-section"></select>
      <button type="button" id="run-reroute" disabled>重新规划</button>
      <p id="reroute-status" class="hint" role="status"></p>
      <div id="reroute-result" hidden>
        <label for="replacement-route">替代路线</label>
        <select id="replacement-route"></select>
        <p id="replacement-delta" class="hint" role="status"></p>
        <button type="button" id="accept-replacement">采用这条路线</button>
      </div>
      <details id="route-report" hidden>
        <summary>提交路况反馈</summary>
        <form id="route-report-form">
          <label for="route-report-kind">问题类型</label>
          <select id="route-report-kind" name="kind">
            <option value="closure">封路</option><option value="construction">施工</option>
            <option value="track_error">轨迹偏差</option><option value="other">其他路况</option>
          </select>
          <label for="route-report-note">情况说明（可选）</label>
          <textarea id="route-report-note" name="note" rows="2" maxlength="500" placeholder="例如：路段正施工，围挡位置靠近入口"></textarea>
          <button type="submit">提交反馈</button>
          <p id="route-report-status" class="hint" role="status"></p>
        </form>
      </details>
    </div>
  </section>`;

const coordinates = ({ latitude, longitude }) => [latitude, longitude];
const kmMark = (metres) => (metres / 1000).toFixed(3);

function newFeedbackId() {
  // getRandomValues is available when the demo runs over HTTP on a server IP.
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('');
  return [hex.slice(0, 8), hex.slice(8, 12), hex.slice(12, 16), hex.slice(16, 20), hex.slice(20)].join('-');
}

function selectableSections(data) {
  let walked = 0;
  const sections = [];
  for (const [segmentIndex, segment] of data.segments.entries()) {
    const points = segment.map((point) => L.latLng(coordinates(point)));
    let startEdge = 0;
    let startMetres = walked;
    for (let endEdge = 1; endEdge < points.length; endEdge++) {
      walked += points[endEdge - 1].distanceTo(points[endEdge]);
      if (walked - startMetres < 80 && endEdge < points.length - 1) continue;
      sections.push({
        segment_index: segmentIndex, start_edge: startEdge, end_edge: endEdge,
        track_version: data.track_version, label: `距起点 ${kmMark(startMetres)}–${kmMark(walked)} 公里`,
      });
      startEdge = endEdge;
      startMetres = walked;
    }
  }
  return sections;
}

function delta(amount, unit, precision = 0) {
  const rounded = Number(amount.toFixed(precision));
  if (!rounded) return '相同';
  return `${rounded > 0 ? '增加' : '减少'} ${Math.abs(rounded)} ${unit}`;
}

export function mountReroute(map, plan, saved, data, signal, onAdopt) {
  if (!data.track_version) return undefined;
  const sections = selectableSections(data);
  const get = (id) => document.getElementById(id);
  const listen = (element, type, handler) => element.addEventListener(type, handler, { signal });
  const toggle = get('pick-blocked-section');
  const controls = get('blocked-controls');
  const selector = get('blocked-section');
  const run = get('run-reroute');
  const status = get('reroute-status');
  const result = get('reroute-result');
  const alternatives = get('replacement-route');
  const comparison = get('replacement-delta');
  const adopt = get('accept-replacement');
  const report = get('route-report');
  const reportForm = get('route-report-form');
  const reportStatus = get('route-report-status');
  const reportSubmit = reportForm.querySelector('button[type="submit"]');
  const highlight = L.layerGroup().addTo(map);
  const detour = L.layerGroup().addTo(map);
  let section;
  let plans = [];
  let selectedPlan;
  let mapReady = false;
  let reportAttempt;

  get('route-adjustment').hidden = false;
  if (saved?.completed || plan.preferences.days !== 1 || !plan.route.endpoint_pair) {
    run.hidden = true;
    toggle.textContent = '标记路段以提交反馈';
  }
  selector.replaceChildren(new Option('请选择路段', ''), ...sections.map((item, index) => new Option(item.label, index)));

  function select(index) {
    section = index === '' ? undefined : sections[Number(index)];
    selector.value = index;
    selectedPlan = undefined;
    plans = [];
    result.hidden = true;
    run.disabled = !section;
    report.hidden = !section;
    reportSubmit.disabled = false;
    reportStatus.textContent = '';
    reportAttempt = undefined;
    highlight.clearLayers();
    detour.clearLayers();
    status.textContent = '';
    if (!section) return;
    const { segment_index, start_edge, end_edge, label } = section;
    const points = data.segments[segment_index].slice(start_edge, end_edge + 1);
    L.polyline(points.map(coordinates), { color: '#ac241e', weight: 8, interactive: false }).addTo(highlight);
    status.textContent = `已标记${label}。`;
  }

  function sectionPayload() {
    const { label, ...payload } = section;
    return payload;
  }

  async function compare() {
    const candidate = plans[Number(alternatives.value)];
    selectedPlan = candidate;
    mapReady = false;
    adopt.disabled = true;
    if (!candidate) return;
    const ascent = plan.ascent === null || candidate.ascent === null
      ? '资料不足' : delta(candidate.ascent - plan.ascent, '米');
    const summary = `里程${delta(candidate.km - plan.km, '公里', 2)} · 爬升${ascent} · 预计用时${delta(candidate.maxMinutes - plan.maxMinutes, '分钟')}`;
    comparison.textContent = summary;
    detour.clearLayers();
    try {
      const track = await getRouteMap(candidate.route.id, undefined, signal);
      if (signal.aborted || selectedPlan !== candidate) return;
      const line = L.polyline(track.segments.map((segment) => segment.map(coordinates)), {
        color: '#137959', weight: 7, opacity: 0.82, interactive: false,
      }).addTo(detour);
      highlight.eachLayer((layer) => layer.bringToFront());
      const bounds = line.getBounds();
      for (const segment of data.segments) {
        for (const point of segment) bounds.extend(coordinates(point));
      }
      map.fitBounds(bounds, {
        padding: [24, 24], maxZoom: 16, animate: false,
      });
      comparison.textContent = `蓝色为原路线，绿色为替代路线，红色为避让路段。 ${summary}。`;
      mapReady = true;
      adopt.disabled = false;
    } catch (error) {
      if (!signal.aborted && selectedPlan === candidate) comparison.textContent = `${summary}。替代轨迹加载失败，请重试规划。`;
    }
  }

  listen(toggle, 'click', () => {
    controls.hidden = !controls.hidden;
    toggle.setAttribute('aria-expanded', String(!controls.hidden));
    if (controls.hidden) select('');
    else selector.focus();
  });
  listen(selector, 'change', () => select(selector.value));
  listen(alternatives, 'change', () => void compare());
  listen(run, 'click', async () => {
    const selection = section;
    run.disabled = true;
    selectedPlan = undefined;
    result.hidden = true;
    detour.clearLayers();
    status.textContent = '正在查找避开所选路段的路线…';
    try {
      const matches = await findReplacementPlans(plan, saved, sectionPayload(), signal);
      if (signal.aborted || selection !== section) return;
      plans = matches;
      status.textContent = plans.length ? `找到 ${plans.length} 条满足原出行条件的替代路线。`
        : '现有步行方案中，没有符合原出行条件且避开该路段的路线。';
      if (!plans.length) return;
      alternatives.replaceChildren(...plans.map((item, index) => new Option(item.route.name, index)));
      result.hidden = false;
      await compare();
    } catch (error) {
      if (!signal.aborted && selection === section) status.textContent = error.message;
    } finally {
      if (!signal.aborted && selection === section) run.disabled = false;
    }
  });
  listen(adopt, 'click', async () => {
    if (!mapReady || !selectedPlan || !section) return;
    const candidate = selectedPlan;
    const selection = section;
    adopt.disabled = selector.disabled = run.disabled = alternatives.disabled = toggle.disabled = true;
    try {
      await onAdopt(candidate, sectionPayload());
    } catch (error) {
      if (!signal.aborted) status.textContent = error.message;
    } finally {
      if (!signal.aborted && section === selection) {
        adopt.disabled = selector.disabled = run.disabled = alternatives.disabled = toggle.disabled = false;
      }
    }
  });
  listen(reportForm, 'submit', async (event) => {
    event.preventDefault();
    if (!section || reportSubmit.disabled) return;
    const selection = section;
    const form = new FormData(reportForm);
    const fields = { kind: form.get('kind'), note: form.get('note').trim() };
    const fingerprint = JSON.stringify(fields);
    reportSubmit.disabled = true;
    reportStatus.textContent = '正在保存反馈…';
    try {
      if (reportAttempt?.fingerprint !== fingerprint) {
        reportAttempt = { fingerprint, id: newFeedbackId() };
      }
      const receipt = await reportRouteSection(plan, saved, sectionPayload(), {
        ...fields, request_id: reportAttempt.id,
      }, signal);
      if (!signal.aborted && section === selection) {
        const state = { pending: '待核实', approved: '已发布', rejected: '已驳回', revoked: '已撤销' }[receipt.status];
        reportStatus.textContent = `反馈已保存，${state}。编号 ${receipt.id}`;
      }
    } catch (error) {
      if (!signal.aborted && section === selection) {
        reportSubmit.disabled = false;
        reportStatus.textContent = error.message;
      }
    }
  });

  return (segmentIndex, event) => {
    if (controls.hidden || selector.disabled) return;
    const track = data.segments[segmentIndex].map((point) => map.latLngToLayerPoint(coordinates(point)));
    let closest = 0;
    let distance = Infinity;
    for (let edge = 0; edge + 1 < track.length; edge++) {
      const gap = L.LineUtil.pointToSegmentDistance(event.layerPoint, track[edge], track[edge + 1]);
      if (gap < distance) {
        closest = edge;
        distance = gap;
      }
    }
    const index = sections.findIndex((item) =>
      item.segment_index === segmentIndex && item.start_edge <= closest && closest < item.end_edge);
    if (index !== -1) select(String(index));
  };
}
