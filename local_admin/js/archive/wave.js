// Розбір WAV (PCM16) для плеєра архіву: хвиля й орієнтовні межі слів. Без моделей — лише огинаюча.

// Пікові рівні для смужок хвилі; корінь — щоб тихе мовлення теж було видно.
export function wavPeaks(buffer, bars) {
  const view = new DataView(buffer);
  let offset = 12, bits = 16, channels = 1;
  while (offset + 8 <= view.byteLength) {
    const id = String.fromCharCode(...new Uint8Array(buffer, offset, 4)), size = view.getUint32(offset + 4, true);
    if (id === "fmt ") { channels = view.getUint16(offset + 10, true); bits = view.getUint16(offset + 22, true); }
    if (id === "data") {
      if (bits !== 16) return null;
      const samples = new Int16Array(buffer.slice(offset + 8, offset + 8 + Math.min(size, view.byteLength - offset - 8)));
      const step = Math.max(1, Math.floor(samples.length / channels / bars)), peaks = [];
      for (let b = 0; b < bars; b++) {
        let peak = 0;
        for (let i = b * step * channels; i < Math.min(samples.length, (b + 1) * step * channels); i += channels) peak = Math.max(peak, Math.abs(samples[i]));
        peaks.push(peak);
      }
      const top = Math.max(1, ...peaks);
      return peaks.map(p => Math.sqrt(p / top));
    }
    offset += 8 + size + (size % 2);
  }
  return null;
}

// Лише орієнтир для розмітки: RMS-паузи, без ASR.
export function wavSpeechGuide(buffer) {
  const view = new DataView(buffer);
  let channels = 0, rate = 0, format = 0, bits = 0;
  for (let offset = 12; offset + 8 <= view.byteLength;) {
    const id = String.fromCharCode(...new Uint8Array(buffer, offset, 4)), size = view.getUint32(offset + 4, true);
    const start = offset + 8, end = Math.min(view.byteLength, start + size);
    if (id === "fmt " && end - start >= 16) {
      format = view.getUint16(start, true); channels = view.getUint16(start + 2, true);
      rate = view.getUint32(start + 4, true); bits = view.getUint16(start + 14, true);
    }
    if (id === "data") {
      if (format !== 1 || bits !== 16 || !rate || !channels) return null;
      const frames = Math.floor((end - start) / (2 * channels)), step = Math.max(1, Math.round(rate * .02));
      const stride = Math.max(1, Math.floor(rate / 4000));
      const duration = frames / rate, levels = [];
      for (let frame = 0; frame < frames; frame += step) {
        let sum = 0, count = 0;
        for (let f = frame; f < Math.min(frames, frame + step); f += stride) {
          for (let c = 0; c < channels; c++) { const v = view.getInt16(start + (f * channels + c) * 2, true); sum += v * v; count++; }
        }
        levels.push(Math.sqrt(sum / Math.max(1, count)));
      }
      const sorted = [...levels].sort((a, b) => a - b), top = sorted.at(-1) || 0;
      if (!top) return { duration, spans: [] };
      const floor = sorted[Math.floor(sorted.length * .15)] || 0;
      const threshold = Math.min(top * .35, Math.max(top * .06, floor * 2));
      const spans = [];
      for (let i = 0; i < levels.length; i++) {
        if (levels[i] < threshold) continue;
        const a = Math.max(0, (i * step) / rate - .04), b = Math.min(duration, ((i + 1) * step) / rate + .04);
        const last = spans.at(-1);
        if (last && a - last[1] < .12) last[1] = b;
        else spans.push([a, b]);
      }
      return { duration, spans };
    }
    offset = start + size + (size % 2);
  }
  return null;
}

export const WORD = /[\p{L}\p{N}]+(?:[’'ʼ`-][\p{L}\p{N}]+)*/gu;

// Орієнтовний час кожного слова: озвучені проміжки діляться за «вагою» слів.
export function approximateWordCues(text, guide) {
  if (!guide?.spans?.length) return [];
  const words = [...text.matchAll(WORD)];
  const weights = words.map(m => /^\d+$/.test(m[0]) ? Math.max(1, m[0].length) :
    Math.max(.8, (m[0].match(/[аеєиіїоуюяaeiouy]/gi) || []).length + m[0].length * .12));
  const total = weights.reduce((a, b) => a + b, 0), voiced = guide.spans.reduce((sum, [a, b]) => sum + b - a, 0);
  let used = 0;
  const at = value => {
    for (const [a, b] of guide.spans) { if (value < b - a) return a + value; value -= b - a; }
    return guide.spans.at(-1)[1];
  };
  return words.map((m, i) => {
    const start = at(used / total * voiced); used += weights[i];
    return { start, end: at(used / total * voiced), from: m.index, to: m.index + m[0].length };
  });
}

// Шматки тексту для підсвітки: межі слів і позначок перевірки; кожен шматок — зі своїми видами.
export function highlightTokens(text, spans = []) {
  const words = [...text.matchAll(WORD)];
  const cuts = [...new Set([0, text.length, ...words.flatMap(m => [m.index, m.index + m[0].length]), ...spans.flatMap(s => [s.start, s.end])])]
    .sort((a, b) => a - b);
  const out = [];
  for (let i = 1; i < cuts.length; i++) {
    const a = cuts[i - 1], b = cuts[i];
    if (a < 0 || b > text.length || a === b) continue;
    out.push({ from: a, to: b, text: text.slice(a, b), kinds: spans.filter(s => s.start <= a && s.end >= b).map(s => s.kind) });
  }
  return out;
}
