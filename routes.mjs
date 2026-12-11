// Routes without a source are fictional fixtures for the course demonstration.
const toSegments = (rows) => rows.map(([km, ascent, rough]) => ({ km, ascent, rough }));
const nodes = (names, lodging, camps) => names.map((name, i) => ({ name, lodging: lodging[i] ?? null, camp: camps[i] ?? null }));
const demoDays = (rows) => rows.map(([condition, low, high, uv, rain, concern]) => ({ condition, low, high, uv, rain, concern }));

export const routes = [
  {
    id: 'qingxi', region: '青溪演示区', name: '青溪岭纵走', surface: '林道、山脊与局部碎石', snow: false,
    nodes: nodes(['青溪入口', '水杉口', '松湾', '白石坡', '云栖坪', '石桥', '竹溪', '青溪出口'],
      { 2: '松湾村', 4: '云栖坪镇', 6: '竹溪村' },
      { 1: '水杉口营地', 2: '松湾营地', 3: '白石坡营地', 4: '云栖坪营地', 5: '石桥营地', 6: '竹溪营地' }),
    segments: toSegments([[3.4, 100, false], [3.6, 150, false], [3.1, 190, true], [3.6, 180, true], [3.4, 170, false], [3.4, 180, false], [3.5, 100, false]]),
    demoForecast: demoDays([['多云', 7, 16, 7, false], ['强降雨', 4, 11, 2, true, '强降雨情景。真实出行需另查山洪与地质灾害预警。'], ['晴', 6, 16, 8, false]]),
  },
  {
    id: 'luoxia', region: '青溪演示区', name: '落霞谷步道', surface: '缓坡林道', snow: false,
    nodes: nodes(['溪口', '栈桥', '板栗村', '古道口', '谷口'],
      { 1: '栈桥村', 2: '板栗村', 3: '古道口镇' },
      { 1: '栈桥营地', 2: '板栗营地', 3: '古道口营地' }),
    segments: toSegments([[2.5, 60, false], [2.8, 80, false], [3.0, 70, false], [2.4, 50, false]]),
    demoForecast: demoDays([['晴', 11, 21, 6, false], ['阴', 12, 19, 3, false], ['小雨', 11, 16, 2, true], ['多云', 10, 19, 4, false]]),
  },
  {
    id: 'bamboo', region: '青溪演示区', name: '竹海驿道', surface: '乡村古道与缓坡林道', snow: false,
    nodes: nodes(['竹海入口', '长桥村', '黄溪村', '回湾镇', '青岩村', '茶岭村', '风林镇', '竹海南门'],
      { 1: '长桥村', 2: '黄溪村', 3: '回湾镇', 4: '青岩村', 5: '茶岭村', 6: '风林镇' },
      { 1: '长桥营地', 2: '黄溪营地', 3: '回湾营地', 4: '青岩营地', 5: '茶岭营地', 6: '风林营地' }),
    segments: toSegments([[2.8, 55, false], [2.7, 70, false], [2.4, 65, false], [2.9, 135, false], [3.1, 95, false], [2.6, 75, false], [2.3, 50, false]]),
    dailyWeather: null,
  },
  {
    id: 'xiaoxi', region: '青溪演示区', name: '小溪湾环线', surface: '平缓石板路与林道', snow: false,
    nodes: nodes(['小溪湾入口', '观溪台', '小溪湾出口'], {}, {}),
    segments: toSegments([[3.1, 45, false], [3.2, 65, false]]),
    demoForecast: demoDays([['多云', 13, 23, 5, false]]),
  },
  {
    id: 'shuxiang', region: '武汉东湖', name: '东湖绿道书香道', surface: '绿道人行道', snow: false,
    source: 'https://www.wuhan.gov.cn/sy/whyw/202406/t20240625_2420115.shtml',
    landmarks: ['放鹰台', '凌波门', '一棵树'],
    // A representative point for the East Lake area, not a GPS track.
    weatherPoint: { latitude: 30.539828, longitude: 114.405643, timezone: 'Asia/Shanghai' },
    nodes: nodes(['天鹅路双湖桥南端', '东湖南路风光村'], {}, {}),
    segments: toSegments([[3.45, null, false]]),
  },
];
