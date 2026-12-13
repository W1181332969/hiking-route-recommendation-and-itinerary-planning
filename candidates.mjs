const PAGE_SIZE = 12;

export function paginateCandidates(suggestions, search, page, matchesRoad = () => true) {
  const keyword = search.trim().toLowerCase();
  const matching = suggestions.map((plan, index) => ({ plan, index }))
    .filter(({ plan }) => matchesRoad(plan) && plan.route.name.toLowerCase().includes(keyword));
  const totalPages = Math.max(1, Math.ceil(matching.length / PAGE_SIZE));
  const index = Math.min(Math.max(page, 0), totalPages - 1);
  const start = index * PAGE_SIZE;
  return { index, totalPages, count: matching.length, entries: matching.slice(start, start + PAGE_SIZE) };
}

const estimateLabels = {
  distance_only: '仅按里程估算',
  partial_elevation: '含已知爬升，资料不完整',
  public_reference: '含公开用时参考',
  elevation: '按里程和爬升估算',
  legacy: '历史估时',
};

export function estimateLabel(trail) {
  const methods = trail.map((day) => day.estimateBasis);
  const types = [...new Set(methods.filter(Boolean))];
  if (types.length === 1) return estimateLabels[types[0]] ?? estimateLabels.legacy;
  if (types.some((type) => type === 'distance_only' || type === 'partial_elevation')) {
    return '部分路段爬升资料不完整';
  }
  if (types.includes('public_reference')) return estimateLabels.public_reference;
  return estimateLabels.legacy;
}
