import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { mkdtemp, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import test from 'node:test';

import { chromium } from 'playwright';

function startServer(database) {
  const backend = fileURLToPath(new URL('../../backend/', import.meta.url));
  const python = process.env.HIKING_PYTHON ?? join(
    backend, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python',
  );
  const child = spawn(python, ['-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', '0'], {
    cwd: backend, env: { ...process.env, HIKING_DB_PATH: database, HIKING_ADMIN_PASSWORD: '' },
  });
  const url = new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error('本地测试后端未启动')), 25000);
    let log = '';
    child.once('error', reject);
    child.once('exit', () => reject(new Error(log || '本地测试后端已退出')));
    child.stderr.on('data', (data) => {
      log += data.toString();
      const address = log.match(/Uvicorn running on (http:\/\/127\.0\.0\.1:\d+)/);
      if (address) resolve(address[1]);
    });
    child.once('exit', () => clearTimeout(timer));
  });
  return { child, url };
}

test('HTTP demo recovers startup, compares maps, and submits and reviews feedback', { timeout: 75000 }, async () => {
  const folder = await mkdtemp(join(tmpdir(), 'hiking-smoke-'));
  const { child, url } = startServer(join(folder, 'hiking.sqlite'));
  let browser;
  try {
    const local = new URL(await url);
    const address = 'http://hiking-demo.test';
    browser = await chromium.launch({
      executablePath: process.env.HIKING_CHROMIUM,
      args: process.env.HIKING_CHROMIUM ? ['--no-sandbox', '--disable-dev-shm-usage'] : [],
    });
    const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
    page.setDefaultTimeout(12000);
    await page.route(address + '/**', async (route) => {
      const target = new URL(route.request().url());
      target.host = local.host;
      const headers = await route.request().allHeaders();
      headers.host = new URL(address).host;
      await route.fulfill({ response: await route.fetch({ url: target.href, headers }) });
    });
    await page.route('https://tile.openstreetmap.org/**', (request) => request.abort());
    await page.route('https://api.open-meteo.com/**', (request) => request.abort());
    await page.route('**/api/regions', (request) => request.fulfill({ status: 404, json: { detail: 'Not Found' } }));
    await page.goto(address);
    await page.getByRole('button', { name: '登录后开始规划' }).waitFor();
    assert.equal(await page.locator('#preferences').isVisible(), false);
    assert.equal(await page.getByRole('button', { name: '我的行程' }).isVisible(), false);
    await page.getByRole('button', { name: '登录后开始规划' }).click();
    await page.getByRole('button', { name: '注册新账号' }).click();
    await page.getByLabel('用户名').fill('demo_hiker');
    await page.getByLabel('密码', { exact: true }).fill('browser-hiker-password');
    await page.getByRole('button', { name: '注册并登录' }).click();
    await page.getByText('demo_hiker', { exact: true }).waitFor();
    await page.getByText('当前地址没有可用的地区接口', { exact: false }).waitFor();
    await page.unroute('**/api/regions');
    await page.getByRole('button', { name: '重新加载地区' }).click();

    const region = page.getByRole('combobox', { name: '候选区域', exact: true });
    const start = page.getByRole('combobox', { name: '起点', exact: true });
    const end = page.getByRole('combobox', { name: '终点', exact: true });
    async function pick(control, name) {
      await control.fill(name);
      await page.getByRole('option', { name, exact: true }).click();
      assert.equal(await control.inputValue(), name);
    }
    await page.getByRole('button', { name: '展开或收起候选区域' }).click();
    await page.getByRole('option', { name: '武汉东湖' }).click();
    await start.waitFor();
    assert.equal(await page.locator('.place select:visible').count(), 0);
    assert.equal(await page.locator('.place input:visible').count(), 3);
    assert.ok(await end.isDisabled());
    await region.fill('不存在的区域');
    await page.getByText('未找到匹配项，请换个关键词').waitFor();
    await region.press('Escape');
    assert.equal(await region.inputValue(), '武汉东湖');
    await page.locator('input[name="days"]').fill('1');
    await page.locator('select[name="unit"]').selectOption('km');
    await page.locator('input[name="limit"]').fill('8');
    await page.getByRole('button', { name: '推荐路线' }).click();
    await page.getByText('条参与筛选', { exact: false }).waitFor();
    const cards = page.locator('#candidate-cards article');
    assert.doesNotMatch(await page.locator('#candidate-cards').innerText(), /自动提取的步道路段/);

    await page.route('**/maps/east.webp', route => route.fulfill({ status: 503, body: 'unavailable' }), { times: 1 });
    const maps = [];
    page.on('request', (request) => {
      if (/\/api\/routes\/(maps\?|.+\/map$)/.test(request.url())) maps.push(request.url());
    });
    await page.getByRole('button', { name: '浏览步道路段' }).click();
    await page.getByText('找到 86 条候选', { exact: false }).waitFor();
    assert.equal(await cards.count(), 12);
    await page.getByRole('button', { name: '在地图上比较本页' }).click();
    await page.locator('#candidate-map .leaflet-overlay-pane path').first().waitFor();
    await page.waitForFunction(() => document.querySelector('#candidate-map img.leaflet-image-layer')?.naturalWidth > 1000);
    assert.equal(maps.length, 1);
    assert.match(maps[0], /\/api\/routes\/maps\?/);
    await page.getByRole('button', { name: '收起对比地图' }).click();
    assert.equal(await page.locator('#candidate-map-view').isVisible(), false);
    await page.route('**/api/routes/maps?*', route => route.fulfill({ status: 503, body: 'unavailable' }), { times: 1 });
    await page.getByRole('button', { name: '在地图上比较本页' }).click();
    await page.locator('#candidate-map .leaflet-overlay-pane path').first().waitFor();
    await page.getByRole('button', { name: '下一页' }).click();
    await page.getByText('第 2 / 8 页', { exact: false }).waitFor();
    await page.getByRole('button', { name: '返回规划路线' }).click();
    await page.getByRole('button', { name: '浏览步道路段' }).waitFor();

    await page.getByRole('button', { name: '修改出行条件', exact: false }).click();
    await region.fill('武当');
    await page.getByRole('option', { name: '十堰武当山' }).click();
    assert.equal(await region.inputValue(), '十堰武当山');
    await page.locator('input[name="days"]').fill('3');
    await start.fill('南岩登山');
    await start.press('Enter');
    assert.equal(await start.inputValue(), '南岩登山口');
    assert.equal(await page.locator('[name=start_id]').inputValue(), 'nanyan-trail');
    assert.equal(await page.locator('input[name="days"]').inputValue(), '3');
    await end.fill('金顶');
    await end.press('ArrowDown');
    await end.press('Enter');
    assert.equal(await end.inputValue(), '金顶入口');
    await page.getByRole('button', { name: '推荐路线' }).click();
    await page.getByText('所选 3 天暂无符合条件的路线', { exact: false }).waitFor();
    await page.locator('#candidate-map .leaflet-overlay-pane path').first().waitFor();
    assert.ok(await page.locator('#candidate-map .leaflet-overlay-pane path').count() >= 2);

    await page.getByRole('button', { name: '修改出行条件', exact: false }).click();
    await page.waitForFunction(() => document.querySelector('#end-id-input')?.value === '金顶入口');
    assert.equal(await start.inputValue(), '南岩登山口');

    await pick(region, '武汉东湖');
    await pick(start, '白马道绿道接驳点');
    await pick(end, '东湖之眼附近步道');
    await page.locator('input[name="days"]').fill('7');
    await page.locator('select[name="unit"]').selectOption('hours');
    await page.locator('input[name="limit"]').fill('5');
    await page.getByRole('button', { name: '推荐路线' }).click();
    const dayChoices = page.getByRole('group', { name: '可行的行程天数' });
    await dayChoices.getByRole('button', { name: '2 天 · 3 条', exact: true }).click();
    assert.equal(await dayChoices.getByRole('button', { name: '2 天 · 3 条', exact: true }).getAttribute('aria-pressed'), 'true');
    await page.getByRole('button', { name: '查看行程' }).first().click();
    await page.locator('#trip .tag').filter({ hasText: '2 天' }).waitFor();
    await page.getByRole('button', { name: '← 返回候选路线' }).click();
    await dayChoices.getByRole('button', { name: '2 天 · 3 条', exact: true, pressed: true }).waitFor();
    await page.getByRole('button', { name: '修改出行条件', exact: false }).click();
    await page.waitForFunction(() => document.querySelector('#end-id-input')?.value === '东湖之眼附近步道');
    await page.locator('input[name="days"]').fill('3');
    await page.getByRole('button', { name: '推荐路线' }).click();
    await page.getByText('找到 3 条候选', { exact: false }).waitFor();
    assert.equal(await dayChoices.count(), 0);

    await page.getByRole('button', { name: '修改出行条件', exact: false }).click();
    await page.locator('input[name="days"]').fill('1');
    await page.locator('select[name="unit"]').selectOption('km');
    await page.locator('input[name="limit"]').fill('8');
    await start.click();
    await page.getByRole('option', { name: '不限起点' }).click();
    assert.ok(await end.isDisabled());
    assert.equal(await end.inputValue(), '');
    await pick(region, '武汉江夏三山');
    await pick(start, '八分山东侧步道岔口');
    await pick(end, '八分山山顶附近步道');
    await page.getByRole('button', { name: '推荐路线' }).click();
    await page.getByText('找到 3 条候选', { exact: false }).waitFor();
    await page.getByRole('button', { name: '查看行程' }).first().click();
    await page.getByRole('button', { name: '天气与风险', exact: true }).click();
    await page.getByText('天气查询失败', { exact: false }).waitFor();
    assert.equal(await page.getByText('模拟天气', { exact: false }).count(), 0);

    await page.getByRole('button', { name: '保存行程', exact: true }).click();
    await page.getByRole('button', { name: '已保存', exact: true }).waitFor();
    await page.getByRole('button', { name: '路线地图', exact: true }).click();
    await page.waitForFunction(() => document.querySelector('#route-map img.leaflet-image-layer')?.naturalWidth > 1000);
    await page.getByRole('button', { name: '避开路段', exact: true }).click();
    const routeLine = page.locator('#route-map path.leaflet-interactive').first();
    await routeLine.evaluate((line) => {
      const point = line.getPointAtLength(line.getTotalLength() * 0.45).matrixTransform(line.getScreenCTM());
      line.dispatchEvent(new MouseEvent('click', {
        bubbles: true, clientX: point.x, clientY: point.y,
      }));
    });
    await page.getByText('已标记距起点', { exact: false }).waitFor();
    await page.getByLabel('需要避开的路段').selectOption('14');
    await page.getByRole('button', { name: '重新规划', exact: true }).click();
    await page.getByText('找到 1 条满足原出行条件', { exact: false }).waitFor();
    await page.getByText('绿色为替代路线', { exact: false }).waitFor();
    assert.equal(await page.locator('#route-map path[stroke="#ac241e"]').count(), 1);
    assert.equal(await page.locator('#route-map path[stroke="#137959"]').count(), 1);

    await page.getByText('提交路况反馈', { exact: true }).click();
    await page.getByLabel('情况说明（可选）').fill('测试路段施工');
    assert.deepEqual(await page.evaluate(() => [isSecureContext, typeof crypto.randomUUID]), [false, 'undefined']);
    await page.getByRole('button', { name: '提交反馈', exact: true }).click();
    await page.getByText('反馈已保存，待核实', { exact: false }).waitFor();

    await page.getByRole('button', { name: '采用这条路线', exact: true }).click();
    await page.getByText('已替换路线并更新行程存档', { exact: false }).waitFor();
    await page.reload();
    await page.getByRole('heading', { name: /备选 1/ }).waitFor();
    await page.getByRole('button', { name: '我的行程', exact: true }).click();
    await page.locator('#history').getByText(/备选 1/).waitFor();

    await page.getByRole('button', { name: '徒步行程规划', exact: false }).click();
    await pick(region, '武汉东湖');
    await page.locator('input[name="days"]').fill('2');
    await page.locator('select[name="unit"]').selectOption('km');
    await page.locator('input[name="limit"]').fill('8');
    await page.getByRole('button', { name: '推荐路线' }).click();
    await page.getByRole('button', { name: '装备清单', exact: true }).first().click();
    await page.getByText('住宿预订与入住信息', { exact: false }).waitFor();
    await page.getByText('首晚安排在', { exact: false }).waitFor();

    await page.getByRole('button', { name: '徒步行程规划', exact: false }).click();
    await pick(region, '武汉江夏梁子湖');
    await page.locator('[name="mode"][value="heavy"]').check();
    await page.locator('input[name="days"]').fill('2');
    await page.getByRole('button', { name: '推荐路线' }).click();
    await page.getByRole('button', { name: '装备清单', exact: true }).first().click();
    await page.getByText('帐篷、睡袋和睡垫', { exact: false }).waitFor();
    await page.getByText(/露营.*橙一营地/).waitFor();

    await page.getByRole('button', { name: '保存行程', exact: true }).click();
    await page.evaluate(() => { window.print = () => { document.body.dataset.printed = 'yes'; }; });
    await page.locator('[data-action="print"]').click();
    await page.waitForSelector('body[data-printed="yes"]');
    const sheet = page.locator('#print-sheet');
    assert.deepEqual(await sheet.locator('h2').allTextContents(), ['逐日行程', '路线地图', '装备清单', '天气与风险']);
    assert.equal(await sheet.locator('img').evaluate(el => el.naturalWidth), 1600);
    assert.match(await sheet.textContent(), /天气查询失败/);
    await page.goto(address);
    await page.getByRole('button', { name: '我的行程' }).click();
    await page.locator('.saved-row').first().waitFor();
    assert.equal(await page.locator('.saved-row').count(), 2);
    await page.locator('.saved-row strong').first().evaluate(el => { el.textContent = '超长行程名称'.repeat(22); });
    for (const width of [360, 1000]) {
      await page.setViewportSize({ width, height: 840 });
      const layout = await page.locator('.saved-row').evaluateAll(rows => rows.map(row => {
        const [view, finish] = Array.from(row.querySelectorAll('button'), b => b.getBoundingClientRect());
        return [view.x, finish.x, view.y === finish.y, row.scrollWidth <= row.clientWidth];
      }));
      assert.deepEqual(layout[0], layout[1]);
      assert.deepEqual(layout[0].slice(2), [true, true]);
    }

    await page.locator('.saved-row').first().getByRole('button', { name: '标记完成' }).click();
    await page.getByText('已标记完成，之后的推荐', { exact: false }).waitFor();
    assert.equal(await page.locator('.saved-row').count(), 1);
    await page.getByRole('button', { name: '已完成（1）', exact: true }).click();
    await page.locator('.saved-row').first().waitFor();
    assert.equal(await page.locator('.saved-row').count(), 1);
    assert.equal(await page.getByRole('button', { name: '标记完成' }).count(), 0);

    await page.goto(address + '/review');
    await page.getByText('只有管理员可以审核路况。', { exact: false }).waitFor();
    await page.getByRole('link', { name: '返回徒步规划' }).click();
    await page.locator('#review-login').click();
    assert.equal(await page.locator('input[name=username]').inputValue(), 'admin');
    await page.locator('#close-login').click();
    await page.route('**/api/auth/logout', route => route.fulfill({ status: 502, body: 'Bad Gateway' }), { times: 1 });
    await page.getByRole('button', { name: '退出' }).click();
    await page.getByRole('button', { name: '登录 / 注册' }).click();
    await page.getByLabel('用户名').fill('admin');
    await page.getByLabel('密码', { exact: true }).fill('123456');
    await page.getByRole('button', { name: '登录', exact: true }).click();
    await page.getByRole('link', { name: '路况审核' }).click();
    await page.getByText('测试路段施工').waitFor();
    await page.getByLabel('核实说明或驳回、撤销原因').fill('已核对公告');
    assert.equal(await page.getByLabel('核实来源链接（选填）').getAttribute('required'), null);
    const expiry = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' })
      .format(new Date(Date.now() + 86400000));
    await page.getByLabel('有效期截至（含当天）').fill(expiry);
    await page.getByRole('button', { name: '确认审核' }).click();
    await page.getByText('已发布。当前没有反馈。').waitFor();
    await page.locator('#review-access select').selectOption('approved');
    assert.equal(await page.getByRole('button', { name: '读取反馈' }).count(), 0);
    await page.getByText('处理记录').waitFor();
    await page.getByRole('link', { name: '返回徒步规划' }).click();
    await pick(region, '武汉江夏三山');
    await pick(start, '八分山东侧步道岔口');
    await pick(end, '八分山山顶附近步道');
    await page.getByRole('button', { name: '推荐路线' }).click();
    await page.locator('#candidate-notices').selectOption('closed', { timeout: 4500 }).catch(async (error) => {
      throw new Error(await page.locator('#results').innerText(), { cause: error });
    });
    const marked = page.locator('article.candidate').filter({ hasText: '已核对公告' }).first();
    await marked.getByRole('button', { name: '查看封闭位置' }).click();
    assert.equal(await page.getByRole('button', { name: '保存行程', exact: true }).count(), 0);
    await page.locator('#route-map path.published-road-notice').first().waitFor();
    await page.getByRole('link', { name: '路况审核' }).click();
    await page.locator('#review-access select').selectOption('approved');
    await page.getByText('处理记录').waitFor();
    await page.getByLabel('核实说明或驳回、撤销原因').fill('公告已更正');
    await page.getByRole('button', { name: '确认审核' }).click();
    await page.getByText('已撤销。当前没有反馈。').waitFor();
  } finally {
    await browser?.close();
    if (child.exitCode === null && child.pid) {
      const exited = new Promise((resolve) => child.once('exit', resolve));
      child.kill();
      await exited;
    }
    await rm(folder, { force: true, recursive: true });
  }
});
