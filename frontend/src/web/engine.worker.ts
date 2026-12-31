/**
 * Reads photos in the background, like engine.py: finds the faces (YuNet) and describes each one with
 * 128 numbers (SFace). Photos come from the page and never leave the browser.
 */
import * as ort from 'onnxruntime-web/wasm';

export interface Reading {
  w: number;
  h: number;
  /** 128 numbers per face, one face after the other */
  embs: Float32Array;
  /** x, y, w, h as fractions of the photo */
  boxes: number[][];
  /** looks nearly equal for resized copies of a photo ('' if the photo is almost one colour) */
  hash: string;
  /** camera date (seconds since 1970), or 0 */
  taken: number;
  thumb: Blob;
  faces: Blob[];
}

const MAX_SIDE = 1280;
const THUMB = 360;
const SCORE = 0.8;
const NMS = 0.3;
/** where SFace expects the eyes, nose and mouth in a 112 × 112 picture */
const LANDMARKS = [[38.2946, 51.6963], [73.5318, 51.5014], [56.0252, 71.7366], [41.5493, 92.3655], [70.7299, 92.2041]];

let detector: ort.InferenceSession;
let recognizer: ort.InferenceSession;

/** The YuNet file only accepts 640 × 640. Its size is written as a number (3 bytes): put a name there, so any size works. */
function anySize(model: Uint8Array) {
  const m = model.slice();
  let n = 0;
  for (let i = 2; i < m.length - 2; i++) {
    if (m[i - 2] === 10 && m[i - 1] === 3 && m[i] === 8 && m[i + 1] === 0x80 && m[i + 2] === 5) {
      m.set([0x12, 1, 0x68 + n++], i);
    }
  }
  if (n !== 2) throw new Error('Unexpected face detection model.');
  return m;
}

async function init(base: string, det: ArrayBuffer, rec: ArrayBuffer) {
  ort.env.wasm.wasmPaths = base;
  ort.env.wasm.numThreads = 1; // several photos at the same time instead
  const options: ort.InferenceSession.SessionOptions = { executionProviders: ['wasm'], logSeverityLevel: 3 };
  detector = await ort.InferenceSession.create(anySize(new Uint8Array(det)), options);
  recognizer = await ort.InferenceSession.create(new Uint8Array(rec), options);
}

function canvas(w: number, h: number) {
  const c = new OffscreenCanvas(Math.max(1, Math.round(w)), Math.max(1, Math.round(h)));
  const g = c.getContext('2d', { willReadFrequently: true })!;
  g.imageSmoothingQuality = 'high';
  return { c, g };
}

interface Face {
  box: number[];
  points: number[][];
  score: number;
}

async function detect(px: Uint8ClampedArray, w: number, h: number): Promise<Face[]> {
  const W = Math.ceil(w / 32) * 32;
  const H = Math.ceil(h / 32) * 32;
  const input = new Float32Array(3 * W * H);
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const i = (y * w + x) * 4;
      const o = y * W + x;
      input[o] = px[i + 2];
      input[o + W * H] = px[i + 1];
      input[o + 2 * W * H] = px[i];
    }
  }
  const out = await detector.run({ [detector.inputNames[0]]: new ort.Tensor('float32', input, [1, 3, H, W]) });
  const data = (name: string) => out[name].data as Float32Array;
  const found: Face[] = [];
  for (const s of [8, 16, 32]) {
    const [cls, obj, bbox, kps] = ['cls_', 'obj_', 'bbox_', 'kps_'].map((k) => data(k + s));
    const cols = W / s;
    for (let i = 0; i < cls.length; i++) {
      const score = Math.sqrt(Math.min(1, Math.max(0, cls[i])) * Math.min(1, Math.max(0, obj[i])));
      if (score < SCORE) continue;
      const c = i % cols;
      const r = Math.floor(i / cols);
      const bw = Math.exp(bbox[i * 4 + 2]) * s;
      const bh = Math.exp(bbox[i * 4 + 3]) * s;
      const x = (c + bbox[i * 4]) * s - bw / 2;
      const y = (r + bbox[i * 4 + 1]) * s - bh / 2;
      const points = [0, 1, 2, 3, 4].map((k) => [(kps[i * 10 + 2 * k] + c) * s, (kps[i * 10 + 2 * k + 1] + r) * s]);
      found.push({ box: [x, y, bw, bh], points, score });
    }
  }
  found.sort((a, b) => b.score - a.score);
  const keep: Face[] = [];
  for (const f of found) if (keep.every((k) => overlap(k.box, f.box) <= NMS)) keep.push(f);
  return keep;
}

function overlap(a: number[], b: number[]) {
  const w = Math.min(a[0] + a[2], b[0] + b[2]) - Math.max(a[0], b[0]);
  const h = Math.min(a[1] + a[3], b[1] + b[3]) - Math.max(a[1], b[1]);
  if (w <= 0 || h <= 0) return 0;
  return (w * h) / (a[2] * a[3] + b[2] * b[3] - w * h);
}

/** Turn and resize the face so that the eyes, nose and mouth are where SFace expects them. */
function align(px: Uint8ClampedArray, w: number, h: number, points: number[][]) {
  const mean = (p: number[][], k: number) => p.reduce((n, q) => n + q[k], 0) / p.length;
  const [sx, sy, dx, dy] = [mean(points, 0), mean(points, 1), mean(LANDMARKS, 0), mean(LANDMARKS, 1)];
  let a = 0, b = 0, n = 0;
  points.forEach((p, i) => {
    const [x, y, u, v] = [p[0] - sx, p[1] - sy, LANDMARKS[i][0] - dx, LANDMARKS[i][1] - dy];
    a += x * u + y * v;
    b += x * v - y * u;
    n += x * x + y * y;
  });
  a /= n;
  b /= n;
  const k = a * a + b * b;
  const out = new Float32Array(3 * 112 * 112);
  for (let v = 0; v < 112; v++) {
    for (let u = 0; u < 112; u++) {
      const x = (a * (u - dx) + b * (v - dy)) / k + sx;
      const y = (-b * (u - dx) + a * (v - dy)) / k + sy;
      const x0 = Math.floor(x), y0 = Math.floor(y);
      for (const [xi, yi, t] of [[x0, y0, (1 - x + x0) * (1 - y + y0)], [x0 + 1, y0, (x - x0) * (1 - y + y0)],
        [x0, y0 + 1, (1 - x + x0) * (y - y0)], [x0 + 1, y0 + 1, (x - x0) * (y - y0)]]) {
        if (xi < 0 || yi < 0 || xi >= w || yi >= h) continue;
        const i = (yi * w + xi) * 4;
        const o = v * 112 + u;
        out[o] += px[i] * t;
        out[o + 12544] += px[i + 1] * t;
        out[o + 25088] += px[i + 2] * t;
      }
    }
  }
  return out;
}

async function describe(face: Float32Array) {
  const out = await recognizer.run({ [recognizer.inputNames[0]]: new ort.Tensor('float32', face, [1, 3, 112, 112]) });
  const v = Float32Array.from(out[recognizer.outputNames[0]].data as Float32Array);
  const len = Math.hypot(...v) + 1e-9;
  return v.map((x) => x / len);
}

/** 256-bit "difference hash", as look_hash() in engine.py */
function lookHash(px: Uint8ClampedArray, w: number, h: number) {
  const g = new Float64Array(17 * 16);
  const n = new Float64Array(17 * 16);
  for (let y = 0; y < h; y++) {
    const r = Math.min(15, Math.floor((y * 16) / h));
    for (let x = 0; x < w; x++) {
      const i = (y * w + x) * 4;
      const c = r * 17 + Math.min(16, Math.floor((x * 17) / w));
      g[c] += px[i] * 0.299 + px[i + 1] * 0.587 + px[i + 2] * 0.114;
      n[c]++;
    }
  }
  for (let i = 0; i < g.length; i++) g[i] = Math.round(g[i] / Math.max(1, n[i]));
  const avg = g.reduce((a, b) => a + b, 0) / g.length;
  if (Math.sqrt(g.reduce((a, b) => a + (b - avg) ** 2, 0) / g.length) < 6) return '';
  let bits = '';
  for (let r = 0; r < 16; r++) for (let c = 0; c < 16; c++) bits += g[r * 17 + c + 1] > g[r * 17 + c] ? '1' : '0';
  return bits;
}

/** Date written by the camera in a JPEG file, or 0 */
async function cameraDate(file: Blob) {
  try {
    const v = new DataView(await file.slice(0, 131072).arrayBuffer());
    if (v.getUint16(0) !== 0xffd8) return 0;
    for (let p = 2; v.getUint8(p) === 0xff; p += 2 + v.getUint16(p + 2)) {
      if (v.getUint16(p) !== 0xffe1 || v.getUint32(p + 4) !== 0x45786966) continue;
      const t = p + 10;
      const le = v.getUint16(t) === 0x4949;
      const find = (dir: number, tag: number) => {
        for (let i = 0, n = v.getUint16(dir, le); i < n; i++) {
          if (v.getUint16(dir + 2 + i * 12, le) === tag) return v.getUint32(dir + 10 + i * 12, le);
        }
        return 0;
      };
      const main = t + v.getUint32(t + 4, le);
      const exif = find(main, 0x8769);
      const at = (exif && (find(t + exif, 0x9003) || find(t + exif, 0x9004))) || find(main, 0x0132);
      if (!at) return 0;
      let s = '';
      for (let i = 0; i < 19; i++) s += String.fromCharCode(v.getUint8(t + at + i));
      const m = /^(\d{4}):(\d\d):(\d\d) (\d\d):(\d\d):(\d\d)$/.exec(s);
      return m && +m[1] >= 1970 ? new Date(+m[1], +m[2] - 1, +m[3], +m[4], +m[5], +m[6]).getTime() / 1000 : 0;
    }
  } catch {
    /* no date */
  }
  return 0;
}

const jpeg = (c: OffscreenCanvas, quality: number) => c.convertToBlob({ type: 'image/jpeg', quality });

async function read(file: Blob): Promise<Reading> {
  const im = await createImageBitmap(file);
  const { width: fw, height: fh } = im;
  const k = Math.min(1, MAX_SIDE / Math.max(fw, fh));
  const { c, g } = canvas(fw * k, fh * k);
  g.fillStyle = '#000';
  g.fillRect(0, 0, c.width, c.height);
  g.drawImage(im, 0, 0, c.width, c.height);
  im.close();
  const [w, h] = [c.width, c.height];
  const px = g.getImageData(0, 0, w, h).data;

  const found = await detect(px, w, h);
  const embs = new Float32Array(found.length * 128);
  const boxes: number[][] = [];
  const faces: Blob[] = [];
  for (const [i, f] of found.entries()) {
    embs.set(await describe(align(px, w, h, f.points)), i * 128);
    const [x, y] = [Math.max(0, f.box[0]), Math.max(0, f.box[1])];
    const [bw, bh] = [Math.min(f.box[2], w - x), Math.min(f.box[3], h - y)];
    boxes.push([x / w, y / h, bw / w, bh / h].map((v) => Math.round(v * 1e4) / 1e4));
    const side = Math.max(bw, bh) * 1.6;
    const size = Math.min(200, side);
    const crop = canvas(size, size);
    crop.g.drawImage(c, x + bw / 2 - side / 2, y + bh / 2 - side / 2, side, side, 0, 0, crop.c.width, crop.c.height);
    faces.push(await jpeg(crop.c, 0.88));
  }
  const s = Math.min(1, THUMB / Math.min(w, h));
  const small = canvas(w * s, h * s);
  small.g.drawImage(c, 0, 0, small.c.width, small.c.height);
  return { w: fw, h: fh, embs, boxes, hash: lookHash(px, w, h), taken: await cameraDate(file), thumb: await jpeg(small.c, 0.8), faces };
}

addEventListener('message', async ({ data }) => {
  try {
    if (data.det) {
      await init(data.base, data.det, data.rec);
      postMessage({ id: data.id });
    } else {
      postMessage({ id: data.id, reading: await read(data.file) });
    }
  } catch (e) {
    postMessage({ id: data.id, error: e instanceof Error ? e.message : String(e) });
  }
});
