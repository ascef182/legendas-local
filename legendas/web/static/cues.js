// Acha a legenda que está no ar no instante t. As legendas vêm em ordem de início (busca binária).
export function findCueIndex(cues, t) {
  let low = 0;
  let high = cues.length - 1;
  let found = -1;
  while (low <= high) {
    const mid = (low + high) >> 1;
    if (cues[mid].start <= t) {
      found = mid;
      low = mid + 1;
    } else {
      high = mid - 1;
    }
  }
  return found !== -1 && t < cues[found].end ? found : -1;
}
