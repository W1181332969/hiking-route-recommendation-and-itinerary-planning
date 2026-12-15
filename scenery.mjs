// Local display copies. Match the region AND the exact endpoint, never a similar name.
const winter = 'https://wlt.hubei.gov.cn/bmdt/mtjj/202510/t20251031_5801975.shtml';
const nanyan = ['nanyan', '南岩宫雪景', '湖北省文化和旅游厅 · 汪琼摄', winter];
const summit = ['summit', '金顶云海', '湖北省文化和旅游厅 · 徐欣摄', winter];
const wheel = ['wheel', '磨山秋色与东湖之眼', '武汉市人民政府',
  'https://www.wuhan.gov.cn/sy/whyw/202411/t20241129_2491496.shtml'];
const forest = ['forest', '马鞍山森林公园秋色', '武汉市人民政府',
  'https://www.wuhan.gov.cn/zjwh/whly/202612/t20261201_2887377.shtml'];
const photos = {
  '十堰武当山': {
    '南岩宫步道口': nanyan,
    '南岩登山口': nanyan,
    '南岩乌鸦岭车站附近步道': nanyan,
    '金顶入口': summit,
  },
  '武汉东湖': {
    '青王路落雁景区站附近': ['luoyan', '落雁景区湖畔红杉', '武汉市文化和旅游局 · 武汉市人民政府',
      'https://www.wuhan.gov.cn/sy/whyw/202312/t20231220_2324815.shtml'],
    '森林公园西门驿站附近': forest,
    '马鞍山森林公园西门驿站附近': forest,
    '东湖听涛大门附近': ['tingtao', '听涛景区碧潭观鱼', '武汉市人民政府',
      'https://www.wuhan.gov.cn/sy/tswh/202511/t20251124_2682162.shtml'],
    '东湖之眼附近步道': wheel,
    '磨山景区环线': wheel,
    '鲁磨路磨山站附近': wheel,
  },
};

export function dayPhotos(region, day) {
  const places = Object.hasOwn(photos, region) ? photos[region] : {};
  const pair = [day.start, day.end].map(name => Object.hasOwn(places, name) ? places[name] : null);
  if (!pair.some(Boolean)) return '';
  return '<div class="scenes">' + pair.map((photo, i) => {
    const role = i ? '终点' : '起点';
    if (!photo || (i && photo === pair[0])) {
      return '<div class="scene-missing">' + role + '暂无独立实景图</div>';
    }
    const [file, title, credit, source] = photo;
    return `<figure class="scene">
      <button type="button" class="scene-open" aria-label="放大查看${role}附近的${title}">
        <img width="960" height="540" loading="lazy" decoding="async" src="scenery/${file}.jpg" alt="${title}">
        <span>${role}附近</span>
      </button>
      <figcaption><strong>${title}</strong><a target="_blank" rel="noopener noreferrer" href="${source}">${credit} ↗</a></figcaption>
    </figure>`;
  }).join('') + '</div>';
}

export function enablePhotoViewer(root) {
  root.addEventListener('error', event => {
    if (!event.target.matches('.scene-open img')) return;
    const button = event.target.parentElement;
    button.disabled = true;
    button.textContent = '照片暂时无法加载';
  }, true);
  root.addEventListener('click', event => {
    const button = event.target.closest('.scene-open');
    if (!button) return;
    const viewer = document.createElement('dialog');
    viewer.className = 'scene-viewer';
    viewer.setAttribute('aria-label', button.querySelector('img').alt);
    const image = button.querySelector('img').cloneNode();
    image.loading = 'eager';
    const close = document.createElement('button');
    close.textContent = '关闭';
    close.type = 'button';
    close.addEventListener('click', () => viewer.close());
    viewer.append(image, button.nextElementSibling.cloneNode(true), close);
    viewer.addEventListener('click', e => {
      if (e.target === viewer) viewer.close();
    });
    viewer.addEventListener('close', () => viewer.remove(), { once: true });
    document.body.append(viewer);
    viewer.showModal();
  });
}
