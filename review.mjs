import { getAccount } from './api.mjs';

const access = document.querySelector('#review-access');
const reports = document.querySelector('#reports');
const status = document.querySelector('#review-status');
const back = document.querySelector('#review-prev');
const forward = document.querySelector('#review-next');
const pageSize = 30;
const kinds = { closure: '封路', construction: '施工', track_error: '轨迹偏差', other: '其他' };
const states = { pending: '待核实', approved: '已发布', rejected: '已驳回', revoked: '已撤销' };
const actions = { approve: '发布', reject: '驳回', revoke: '撤销' };
const stamp = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai', dateStyle: 'medium', timeStyle: 'short',
});
let offset = 0;
let currentList;

function element(tag, text) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  return node;
}

async function request(path, { body, signal }) {
  const response = await fetch('/api/route-feedback/review' + path, {
    method: body ? 'POST' : 'GET',
    headers: body ? { 'Content-Type': 'application/json' } : undefined,
    body: body && JSON.stringify(body), cache: 'no-store',
    signal: signal ? AbortSignal.any([signal, AbortSignal.timeout(8000)]) : AbortSignal.timeout(8000),
  });
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : '请检查审核表单。');
  return data;
}

function field(label, input) {
  const wrapper = element('label', label);
  wrapper.append(input);
  return wrapper;
}

function reviewForm(report) {
  const form = element('form');
  const decision = element('select');
  const available = report.status === 'pending' ? ['approve', 'reject'] : ['revoke'];
  decision.replaceChildren(...available.map((action) => new Option(actions[action], action)));
  const reason = element('textarea');
  reason.required = true;
  reason.maxLength = 500;
  reason.rows = 2;
  reason.placeholder = "例如：景区工作人员确认该路段临时施工，建议绕行";
  const evidence = element('input');
  evidence.type = 'url';
  evidence.placeholder = '例如：https://…（选填）';
  const end = element('input');
  end.type = 'date';
  end.min = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' }).format(new Date());
  const evidenceField = field('核实来源链接（选填）', evidence);
  const endField = field('有效期截至（含当天）', end);
  endField.append(element('small', '请选择公告或现场核实给出的截止日期。'));
  const save = element('button', '确认审核');
  save.type = 'submit';
  const message = element('p');
  message.setAttribute('role', 'status');
  function updateFields() {
    const approval = decision.value === 'approve';
    evidenceField.hidden = endField.hidden = !approval;
    end.required = approval;
    reason.placeholder = approval ? "例如：联系景区确认临时施工，建议绕行" : "例如：经核对，所报路段可正常通行";
  }
  decision.addEventListener('change', updateFields);
  updateFields();
  form.append(field('审核决定', decision), field('核实说明或驳回、撤销原因', reason), evidenceField, endField, save, message);
  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    save.disabled = true;
    const body = { revision: report.revision, action: decision.value, reason: reason.value.trim() };
    if (decision.value === 'approve') {
      if (evidence.value.trim()) body.evidence_url = evidence.value.trim();
      body.valid_through = end.value;
    }
    try {
      await request('/' + report.id, { body });
      await load('已' + actions[body.action] + '。');
    } catch (error) {
      message.textContent = error.message;
    } finally {
      save.disabled = false;
    }
  });
  return form;
}

function reportCard(report) {
  const card = element('article');
  card.className = 'panel';
  const first = report.geometry[0];
  const last = report.geometry.at(-1);
  card.append(
    element('h2', report.route_name),
    element('p', [kinds[report.kind], report.expired ? '已到期' : states[report.status], stamp.format(new Date(report.created_at))].join(' · ')),
    element('p', report.note || '提交人未填写补充说明。'),
    element('p', '反馈编号 ' + report.id),
  );
  if (first && last) {
    const pointText = (point) => [point.latitude.toFixed(6), point.longitude.toFixed(6)].join(', ');
    card.append(element('p', '路段坐标 ' + pointText(first) + ' → ' + pointText(last)));
    const link = element('a', '在地图上定位该路段');
    link.href = 'https://www.openstreetmap.org/?mlat=' + first.latitude + '&mlon=' + first.longitude + '#map=17/' + first.latitude + '/' + first.longitude;
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    card.append(link);
  }
  if (report.valid_through) card.append(element('p', '有效期 ' + report.valid_from + ' 至 ' + report.valid_through));
  if (report.audit.length) {
    const history = element('ul');
    for (const event of report.audit) {
      const item = element('li', stamp.format(new Date(event.reviewed_at)) + ' · ' + actions[event.action] + ' · ' + event.reason);
      if (event.evidence_url) {
        const link = element('a', '核实来源');
        link.href = event.evidence_url;
        link.rel = 'noopener noreferrer';
        link.target = '_blank';
        item.append(' ', link);
      }
      history.append(item);
    }
    card.append(element('h3', '处理记录'), history);
  }
  if (report.status === 'pending' || report.status === 'approved') card.append(reviewForm(report));
  return card;
}

async function load(confirmation = '') {
  currentList?.abort();
  const controller = new AbortController();
  currentList = controller;
  reports.replaceChildren();
  back.hidden = forward.hidden = true;
  status.textContent = '正在读取反馈…';
  try {
    const rows = await request('?' + new URLSearchParams({
      status: access.elements.status.value, offset,
    }), { signal: controller.signal });
    if (controller.signal.aborted) return;
    reports.replaceChildren(...rows.map((report) => reportCard(report)));
    back.hidden = offset === 0;
    forward.hidden = rows.length < pageSize;
    status.textContent = confirmation + (rows.length ? '当前页 ' + rows.length + ' 条。' : '当前没有反馈。');
  } catch (error) {
    if (!controller.signal.aborted) status.textContent = error.message;
  }
}

access.elements.status.addEventListener('change', () => {
  offset = 0;
  void load();
});
back.addEventListener('click', () => { offset -= pageSize; void load(); });
forward.addEventListener('click', () => { offset += pageSize; void load(); });

async function initializeReview() {
  try {
    const account = await getAccount();
    if (!account) {
      status.textContent = '请先登录管理员账号。';
      document.querySelector('#review-login').hidden = false;
      return;
    }
    if (account.role !== 'admin') {
      status.textContent = '只有管理员可以审核路况。请切换到管理员账号。';
      document.querySelector('#review-login').hidden = false;
      return;
    }
    document.querySelector('#review-account').textContent = account.username + ' · 管理员';
    access.hidden = false;
    await load();
  } catch (error) {
    status.textContent = error.message;
  }
}

void initializeReview();
