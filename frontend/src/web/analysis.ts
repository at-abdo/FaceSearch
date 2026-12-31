/** The matching rules of analysis.py, with the same numbers. Change both together. */
import type { Reading } from './engine.worker';

const MORE_REFS = 0.02;
const EDGE = 0.52;
const MERGE = 0.6;
const LOOK_BITS = 14;
export const MIN_SCORE = 0.2;
export const MIN_FACE = 0.018;
export const KNOWN = 0.5;

/** a few milliseconds for the page, during long calculations */
export const breathe = () => new Promise<void>((r) => setTimeout(r));

export function dot(a: Float32Array, b: Float32Array) {
  let s = 0;
  for (let i = 0; i < 128; i++) s += a[i] * b[i];
  return s;
}

export function average(list: Float32Array[]) {
  const c = new Float32Array(128);
  for (const e of list) for (let i = 0; i < 128; i++) c[i] += e[i];
  const len = Math.hypot(...c) + 1e-9;
  return c.map((x) => x / len);
}

export function facesOf(r: Reading) {
  return r.boxes.map((_, i) => r.embs.subarray(i * 128, i * 128 + 128));
}

export function likeness(face: Float32Array, refs: Float32Array[]) {
  return Math.max(...refs.map((r) => dot(face, r))) - MORE_REFS * Math.log2(refs.length);
}

/** Every person needs a different face; the score is that of the least certain person. */
function assign(sims: number[][]): { score: number; faces: number[] } | null {
  const k = sims.length;
  if (sims[0].length < k) return null;
  const top = sims.map((row) => row.map((_, i) => i).sort((a, b) => row[b] - row[a]).slice(0, k));
  let best: { score: number; faces: number[] } | null = null;
  const go = (g: number, faces: number[], score: number) => {
    if (g === k) {
      if (!best || score > best.score) best = { score, faces };
      return;
    }
    for (const f of top[g]) if (!faces.includes(f)) go(g + 1, [...faces, f], Math.min(score, sims[g][f]));
  };
  go(0, [], Infinity);
  return best;
}

export function match(r: Reading, wanted: Float32Array[][], unwanted: Float32Array[][]) {
  const faces = facesOf(r);
  if (!faces.length) return null;
  const best = assign(wanted.map((refs) => faces.map((f) => likeness(f, refs))));
  if (!best) return null;
  return {
    score: best.score,
    boxes: best.faces.map((f) => r.boxes[f]),
    avoid: Math.max(0, ...unwanted.map((refs) => Math.max(...faces.map((f) => likeness(f, refs))))),
  };
}

/** Group faces by person ("Chinese whispers"). Lists of indices, biggest first. */
export async function cluster(embs: Float32Array[], progress: (f: number) => void) {
  const n = embs.length;
  const links: Map<number, number>[] = embs.map(() => new Map());
  let last = performance.now();
  for (let i = 0; i < n; i++) {
    const near: [number, number][] = [];
    for (let j = 0; j < n; j++) {
      if (j === i) continue;
      const s = dot(embs[i], embs[j]);
      if (s >= EDGE) near.push([j, s]);
    }
    near.sort((a, b) => b[1] - a[1]);
    for (const [j, s] of near.slice(0, 24)) {
      links[i].set(j, s);
      links[j].set(i, s);
    }
    if (performance.now() - last > 30) {
      progress(i / n);
      await breathe();
      last = performance.now();
    }
  }
  const label = embs.map((_, i) => i);
  const order = label.filter((i) => links[i].size);
  let seed = 1;
  const random = () => (seed = (seed * 48271) % 2147483647) / 2147483647; // always the same order
  for (let round = 0; round < 20; round++) {
    for (let i = order.length - 1; i > 0; i--) {
      const j = Math.floor(random() * (i + 1));
      [order[i], order[j]] = [order[j], order[i]];
    }
    let changed = false;
    for (const i of order) {
      const votes = new Map<number, number>();
      for (const [j, v] of links[i]) votes.set(label[j], (votes.get(label[j]) ?? 0) + v);
      const [next] = [...votes].reduce((a, b) => (b[1] > a[1] || (b[1] === a[1] && b[0] < a[0]) ? b : a));
      if (next !== label[i]) {
        label[i] = next;
        changed = true;
      }
    }
    if (!changed) break;
  }
  const groups = new Map<number, number[]>();
  label.forEach((l, i) => groups.set(l, [...(groups.get(l) ?? []), i]));
  const merged: { ids: number[]; center: Float32Array }[] = [];
  for (const ids of [...groups.values()].filter((g) => g.length > 1).sort((a, b) => b.length - a.length)) {
    const center = average(ids.map((i) => embs[i]));
    const same = merged.map((m) => ({ m, s: dot(m.center, center) })).sort((a, b) => b.s - a.s)[0];
    if (same && same.s >= MERGE) {
      same.m.ids.push(...ids);
      same.m.center = average(same.m.ids.map((i) => embs[i]));
    } else merged.push({ ids, center });
  }
  return merged.map((m) => m.ids).sort((a, b) => b.length - a.length);
}

export interface Copy {
  file: File;
  reading: Reading;
}

/** Copies of the same photo, the best one first. "exact": same bytes. "similar": resized or recompressed. */
export async function duplicates<T extends Copy>(photos: T[], progress: (f: number) => void) {
  const quality = (a: T, b: T) => b.reading.w * b.reading.h - a.reading.w * a.reading.h || b.file.size - a.file.size || a.file.name.length - b.file.name.length;
  const by = <K>(list: T[], key: (p: T) => K) => {
    const m = new Map<K, T[]>();
    for (const p of list) m.set(key(p), [...(m.get(key(p)) ?? []), p]);
    return [...m.values()].filter((g) => g.length > 1);
  };
  const exact = new Map<T, T[]>();
  const extra = new Set<T>();
  for (const g of by(photos, (p) => p.file.size)) {
    const sums = new Map<T, string>();
    for (const p of g) sums.set(p, new Uint8Array(await crypto.subtle.digest('SHA-256', await p.file.arrayBuffer())).join());
    for (const same of by(g, (p) => sums.get(p))) {
      same.sort(quality);
      exact.set(same[0], same);
      same.slice(1).forEach((p) => extra.add(p));
    }
  }
  const rest = photos.filter((p) => p.reading.hash && !extra.has(p)).sort(quality);
  const taken = new Set<T>();
  const groups: { kind: 'exact' | 'similar'; photos: T[] }[] = [];
  let last = performance.now();
  for (const [i, a] of rest.entries()) {
    if (taken.has(a)) continue;
    const near = rest.slice(i + 1).filter((b) => {
      if (taken.has(b) || Math.abs((b.reading.w / b.reading.h) / (a.reading.w / a.reading.h) - 1) >= 0.03) return false;
      let bits = 0;
      for (let k = 0; k < 256 && bits <= LOOK_BITS; k++) if (a.reading.hash[k] !== b.reading.hash[k]) bits++;
      return bits <= LOOK_BITS;
    });
    if (near.length) {
      near.forEach((b) => taken.add(b));
      const all = [a, ...near].flatMap((p) => {
        const same = exact.get(p) ?? [p];
        exact.delete(p);
        return same;
      });
      groups.push({ kind: 'similar', photos: all.sort(quality) });
    }
    if (performance.now() - last > 30) {
      progress(i / rest.length);
      await breathe();
      last = performance.now();
    }
  }
  const wasted = (g: { photos: T[] }) => g.photos.slice(1).reduce((n, p) => n + p.file.size, 0);
  const same = [...exact.values()].map((photos) => ({ kind: 'exact' as const, photos }));
  return [...same.sort((a, b) => wasted(b) - wasted(a)), ...groups.sort((a, b) => wasted(b) - wasted(a))];
}
