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
    cwd: backend, env: { ...process.env, HIKING_DB_PATH: database },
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

test('region startup recovers and route categories request maps in batches', { timeout: 60000 }, async () => {
  const folder = await mkdtemp(join(tmpdir(), 'hiking-smoke-'));
  const { child, url } = startServer(join(folder, 'hiking.sqlite'));
  let browser;
  try {
    const address = await url;
    browser = await chromium.launch({
      executablePath: process.env.HIKING_CHROMIUM,
      args: process.env.HIKING_CHROMIUM ? ['--no-sandbox', '--disable-dev-shm-usage'] : [],
    });
    const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
    page.setDefaultTimeout(12000);
    await page.route('https://tile.openstreetmap.org/**', (request) => request.abort());
    await page.route('https://api.open-meteo.com/**', (request) => request.abort());
    await page.route('**/api/regions', (request) => request.fulfill({ status: 404, json: { detail: 'Not Found' } }));
    await page.goto(address);
    await page.getByText('当前地址没有可用的地区接口', { exact: false }).waitFor();
    await page.unroute('**/api/regions');
    await page.getByRole('button', { name: '重新加载地区' }).click();

    const region = page.locator('select[name="region"]');
    await region.selectOption('武汉东湖');
    await page.locator('input[name="days"]').fill('1');
    await page.locator('select[name="unit"]').selectOption('km');
    await page.locator('input[name="limit"]').fill('8');
    await page.getByRole('button', { name: '推荐路线' }).click();
    await page.getByText('仅按里程估算', { exact: false }).first().waitFor();
    const cards = page.locator('#candidate-cards article');
    assert.doesNotMatch(await page.locator('#candidate-cards').innerText(), /自动提取的步道路段/);

    const maps = [];
    page.on('request', (request) => {
      if (/\/api\/routes\/(maps\?|.+\/map$)/.test(request.url())) maps.push(request.url());
    });
    await page.getByRole('button', { name: '浏览步道路段' }).click();
    await page.getByText('找到 86 条候选', { exact: false }).waitFor();
    assert.equal(await cards.count(), 12);
    await page.getByRole('button', { name: '在地图上比较本页' }).click();
    await page.locator('#candidate-map .leaflet-overlay-pane path').first().waitFor();
    assert.equal(maps.length, 1);
    assert.match(maps[0], /\/api\/routes\/maps\?/);
    await page.getByRole('button', { name: '下一页' }).click();
    await page.getByText('第 2 / 8 页', { exact: false }).waitFor();
    await page.getByRole('button', { name: '返回规划路线' }).click();
    await page.getByRole('button', { name: '浏览步道路段' }).waitFor();

    await page.getByRole('button', { name: '修改出行条件', exact: false }).click();
    await region.selectOption('十堰武当山');
    const start = page.getByLabel('起点', { exact: true });
    const end = page.getByLabel('终点', { exact: true });
    await page.locator('input[name="days"]').fill('3');
    await start.selectOption('nanyan-trail');
    assert.equal(await page.locator('input[name="days"]').inputValue(), '1');
    await end.selectOption('golden-gate');
    await page.getByRole('button', { name: '推荐路线' }).click();
    await page.locator('#candidate-map .leaflet-overlay-pane path').first().waitFor();
    assert.equal(await page.locator('#candidate-map .leaflet-overlay-pane path').count(), 2);

    await page.getByRole('button', { name: '修改出行条件', exact: false }).click();
    await region.selectOption('武汉江夏三山');
    await start.selectOption('bafen-east');
    await end.selectOption('bafen-ridge');
    await page.getByRole('button', { name: '推荐路线' }).click();
    await page.getByText('找到 3 条候选', { exact: false }).waitFor();
    await page.getByRole('button', { name: '查看行程' }).first().click();
    await page.getByRole('button', { name: '天气与风险', exact: true }).click();
    await page.getByText('天气查询失败', { exact: false }).waitFor();
    assert.equal(await page.getByText('模拟天气', { exact: false }).count(), 0);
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
