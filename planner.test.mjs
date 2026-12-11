import assert from 'node:assert/strict';
import { test } from 'node:test';
import { applyCampAlternative, capacity, equipment, recommend, sameItinerary } from './planner.mjs';

const sample = {
  days: 3, mode: 'light', limit: 15, unit: 'km', region: '青溪演示区',
  date: '2026-12-01', novice: true,
};
const findRoute = (list, id) => list.find((plan) => plan.route.id === id);

for (const days of [1, 3, 7]) {
  test(`${days} 天行程连续，并有 ${days - 1} 晚对应住宿`, () => {
    const options = recommend({ ...sample, days });
    assert(options.length > 0);
    for (const { trail } of options) {
      assert.equal(trail.length, days);
      assert.equal(trail.filter((day) => day.night).length, days - 1);
      assert(trail.every((day, i) => (i === 0 || trail[i - 1].end === day.start) && day.km <= sample.limit));
    }
  });
}

test('重装能给出早到或晚到备选，次日接续且不超限', () => {
  const plan = findRoute(recommend({ ...sample, mode: 'heavy' }), 'qingxi');
  assert.equal(plan.trail.filter((day) => day.night).length, 2);
  const backups = plan.trail.flatMap((day) => day.alternatives ?? []);
  assert.deepEqual(new Set(backups.map((option) => option.status)), new Set(['进度落后', '进度超前']));
  assert(backups.every((option) => option.today.end === option.next.start && option.today.km <= sample.limit && option.next.km <= sample.limit));
});

test('TC-04A 采用备选只改变相邻两日，并保留原行程', () => {
  const plan = findRoute(recommend({ ...sample, mode: 'heavy' }), 'qingxi');
  const options = plan.trail[0].alternatives;
  assert(options.length > 0);
  for (const option of options) {
    const updated = applyCampAlternative(plan, 0, option.today.to);
    assert.equal(updated.trail[0].night, option.name);
    assert.equal(updated.trail[0].end, updated.trail[1].start);
    assert.equal(updated.trail[1].end, plan.trail[1].end);
    assert.equal(updated.trail[1].night, plan.trail[1].night);
    assert.deepEqual(updated.trail[2], plan.trail[2]);
    assert.equal(updated.km, plan.km);
    assert.equal(updated.ascent, plan.ascent);
    assert(updated.trail.every((day) => day.km <= sample.limit));
    assert.notEqual(plan.trail[0].night, option.name);
    assert(!updated.trail[0].alternatives.some(({ today }) => today.to === option.today.to));
  }
});

test('TC-04B 拒绝无效营地、末日以及轻装切换', () => {
  const heavy = findRoute(recommend({ ...sample, mode: 'heavy' }), 'qingxi');
  const light = recommend(sample)[0];
  assert.throws(() => applyCampAlternative(heavy, 0, heavy.trail[1].to), RangeError);
  assert.throws(() => applyCampAlternative(heavy, 2, 1), RangeError);
  assert.throws(() => applyCampAlternative(light, 0, 1), RangeError);
});

test('TC-07A 改营地后行程与旧快照不同，保存后可重读', () => {
  const plan = findRoute(recommend({ ...sample, mode: 'heavy' }), 'qingxi');
  const saved = JSON.parse(JSON.stringify(plan));
  assert(sameItinerary(plan, saved));
  const adjusted = applyCampAlternative(plan, 0, plan.trail[0].alternatives[0].today.to);
  assert(!sameItinerary(adjusted, saved));
  assert(sameItinerary(adjusted, JSON.parse(JSON.stringify(adjusted))));
});

test('无匹配返回空列表，拒绝超过 7 天的输入', () => {
  assert.deepEqual(recommend({ ...sample, unit: 'hours', limit: 0.5 }), []);
  assert.throws(() => recommend({ ...sample, days: 8 }), RangeError);
});

test('拒绝不存在的出发日期，接受实际的闰日', () => {
  for (const date of ['', '2026-02-29', '2026-04-31', '2026-13-01']) {
    assert.throws(() => recommend({ ...sample, date }), /有效的出发日期/);
  }
  assert(recommend({ ...sample, date: '2028-02-29' }).length > 0);
});

test('完成历史调低路线评分优先级，容量独立于装备', () => {
  const light = recommend(sample)[0];
  const heavy = findRoute(recommend({ ...sample, mode: 'heavy' }), 'qingxi');
  const seen = findRoute(recommend(sample, [light.route.id]), light.route.id);
  assert(seen.completed && seen.score > light.score);
  assert.deepEqual(capacity('heavy', 3), [42, 55]);
  assert(equipment(heavy).required.some(([name]) => name.includes('帐篷')));
  assert(equipment(heavy).required.some(([name]) => name.includes('防晒')));
  assert(equipment(heavy).optional.some(([name]) => name === '登山杖'));
  assert(!equipment(light).required.some(([name]) => name.includes('帐篷')));
});
