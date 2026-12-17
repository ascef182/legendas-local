// Contas da onda do áudio. Sem DOM, para dar para testar com `node --test tests/js`.

// Para cada coluna de pixels da janela [startS, endS], o maior pico (0 a 1) que cai nela.
export function peakColumns(peaks, stepS, startS, endS, widthPx) {
  const columns = new Array(widthPx).fill(0);
  const span = endS - startS;
  for (let c = 0; c < widthPx; c++) {
    const t0 = startS + (span * c) / widthPx;
    const t1 = startS + (span * (c + 1)) / widthPx;
    const first = Math.max(0, Math.floor(t0 / stepS + 1e-9));
    const last = Math.min(peaks.length, Math.max(first + 1, Math.ceil(t1 / stepS - 1e-9)));
    let max = 0;
    for (let i = first; i < last; i++) {
      if (peaks[i] > max) max = peaks[i];
    }
    columns[c] = max;
  }
  return columns;
}

// O tempo (em segundos) sob a coluna x de uma faixa que mostra [startS, endS] em widthPx pixels.
export function timeAtX(x, widthPx, startS, endS) {
  return startS + ((endS - startS) * x) / widthPx;
}

// A janela de `spanS` segundos em volta de `centerS`, sem sair do filme (0 a durationS).
export function zoomWindow(centerS, spanS, durationS) {
  if (durationS <= spanS) return { start: 0, end: durationS };
  const start = Math.min(Math.max(centerS - spanS / 2, 0), durationS - spanS);
  return { start, end: start + spanS };
}
