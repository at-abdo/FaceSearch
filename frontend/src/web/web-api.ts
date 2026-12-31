import { Injectable } from '@angular/core';
import { Api, AppState, Group, Item, Job, Library, LibItem, Options, People, Photo, Privacy, RefsResult, Sel, Status, Update } from '../app/api';
import type { Reading } from './engine.worker';
import { average, breathe, cluster, dot, duplicates, facesOf, KNOWN, likeness, match, MIN_FACE, MIN_SCORE } from './analysis';
import samples from './samples.json';
import { zip } from './zip';

const IMAGE = /\.(jpe?g|png|bmp|webp|gif|avif|heic|heif|jfif)$/i;
const NAME_DATE = /(?<!\d)((?:19|20)\d\d)[-_.]?(0[1-9]|1[0-2])[-_.]?(0[1-9]|[12]\d|3[01])(?!\d{3})/;
const MAX_PEOPLE = 4;

interface Shot {
  id: number;
  key: string;
  folder: string;
  /** the folder inside the chosen one */
  sub: string;
  file: File;
  url?: string;
  thumb?: string;
  faces?: string[];
  reading?: Reading;
}
interface Ref {
  id: string;
  name: string;
  feat: Float32Array;
  url: string;
  recent?: string;
}
type SearchGroup = Omit<Group, 'refs'> & { refs: Ref[] };
interface Saved {
  id: string;
  name: string;
  samples: Ref[];
}
interface FaceIn {
  shot: Shot;
  i: number;
  feat: Float32Array;
}
interface Cluster {
  id: string;
  faces: FaceIn[];
  center: Float32Array;
  person: string | null;
}
interface Answer {
  id: number;
  reading?: Reading;
  error?: string;
}

const newId = () => crypto.randomUUID().slice(0, 8);
const idle = (): Job => ({ phase: 'idle', version: 0 });
const count = (c: Cluster) => new Set(c.faces.map((f) => f.shot)).size;

/** Background workers that read the photos. The models are downloaded once, the first time they are needed. */
class Engine {
  private ready?: Promise<Worker[]>;
  private readonly waiting = new Map<number, { ok: (r?: Reading) => void; bad: (e: Error) => void }>();
  private next = 0;
  readonly size = Math.max(1, Math.min(3, Math.floor((navigator.hardwareConcurrency || 2) / 2)));

  constructor(private readonly progress: (percent: number | null) => void) {}

  private send(w: Worker, message: object) {
    return new Promise<Reading | undefined>((ok, bad) => {
      const id = this.next++;
      this.waiting.set(id, { ok, bad });
      w.postMessage({ ...message, id });
    });
  }

  private async start() {
    const files = ['models/face_detection_yunet_2023mar.onnx', 'models/face_recognition_sface_2021dec.onnx'];
    const total = 38_900_000;
    let done = 0;
    this.progress(0);
    try {
      const [det, rec] = await Promise.all(files.map(async (f) => {
        const res = await fetch(f);
        if (!res.ok || !res.body) throw new Error('The face models could not be downloaded. Check your internet connection and try again.');
        const parts: Uint8Array<ArrayBuffer>[] = [];
        const reader = res.body.getReader();
        for (let r = await reader.read(); !r.done; r = await reader.read()) {
          parts.push(r.value);
          done += r.value.length;
          this.progress(Math.min(99, Math.round((done / total) * 100)));
        }
        return new Blob(parts).arrayBuffer();
      }));
      const workers = Array.from({ length: this.size }, () => {
        const w = new Worker(new URL('./engine.worker', import.meta.url), { type: 'module' });
        w.onmessage = ({ data }: MessageEvent<Answer>) => {
          const p = this.waiting.get(data.id);
          this.waiting.delete(data.id);
          if (data.error) p?.bad(new Error(data.error));
          else p?.ok(data.reading);
        };
        w.onerror = () => {
          for (const p of this.waiting.values()) p.bad(new Error('This browser could not start the face search. Try a recent version of Chrome, Edge, Firefox or Safari.'));
          this.waiting.clear();
        };
        return w;
      });
      const base = new URL('ort/', document.baseURI).href;
      await Promise.all(workers.map((w) => this.send(w, { base, det, rec })));
      return workers;
    } catch (e) {
      this.ready = undefined; // try again next time
      if (e instanceof TypeError) throw new Error('The face models could not be downloaded. Check your internet connection and try again.');
      throw e;
    } finally {
      this.progress(null);
    }
  }

  prepare() {
    return (this.ready ??= this.start());
  }

  async read(file: Blob, worker = 0) {
    const w = (await this.prepare())[worker];
    return (await this.send(w, { file }))!;
  }
}

/**
 * The web version: does in the browser what face_search.py does on a computer.
 * Everything is kept in memory: nothing is sent, and closing the page forgets it all.
 */
@Injectable()
export class WebApi extends Api {
  override readonly web = true;

  private readonly engine = new Engine((p) => this.loading.set(p));
  private readonly folders = new Map<string, Shot[]>();
  private readonly shots = new Map<number, Shot>();
  private readonly byKey = new Map<string, Shot>();
  private groups: SearchGroup[] = [this.newGroup('with')];
  private cleared: SearchGroup[] | null = null;
  private recents: (Ref & { time: number })[] = [];
  private persons: Saved[] = [];
  private clusters: Cluster[] = [];
  private copies: { kind: 'exact' | 'similar'; photos: Shot[] }[] = [];
  private readonly items = new Map<number, Item>();
  private lib: Library = { items: {}, favorites: [], categories: [] };
  private readonly jobs = { search: idle(), people: idle(), dups: idle() };
  private busy: Status['busy'] = null;
  private stopped = false;

  // ---------------------------------------------------------------- state
  private newGroup(mode: Group['mode']): SearchGroup {
    return { id: newId(), mode, person: null, refs: [] };
  }
  private groupsPublic(): Group[] {
    return this.groups.map((g) => ({ ...g, refs: g.refs.map(({ id, name }) => ({ id, name })) }));
  }
  private statusNow(): Status {
    return {
      ...this.jobs.search, busy: this.busy, people: { ...this.jobs.people }, dups: { ...this.jobs.dups },
      update: { auto: false, available: null, url: null, checked: 0 }, watch: { on: false, active: false, todo: 0, processed: 0 },
    };
  }
  override async state(): Promise<AppState> {
    return {
      ...this.statusNow(), groups: this.groupsPublic(), folders: [...this.folders.keys()], recursive: true, videos: false, heic: false,
      saved: this.peopleNow().saved, trashName: 'Trash', dialogs: true, platform: 'web', appVersion: '', welcomed: true,
    };
  }
  override async status() { return this.statusNow(); }
  override async results() {
    return { version: this.jobs.search.version, items: [...this.items.values()].sort((a, b) => b.score - a.score) };
  }
  override bye() {}
  override async ping() { return { ok: true }; }
  override async windowError() { return { ok: true }; }
  override async report() { return { text: '' }; }
  override async setOptions(_: Options) { return {}; }
  override async setAutoUpdate(): Promise<Update> { return this.statusNow().update; }
  override async checkUpdate(): Promise<Update> { return this.statusNow().update; }
  override async openData() { return { ok: true }; }
  override async reveal() { return { ok: true }; }
  override async openDir() { return { ok: true }; }
  override async play() { return { ok: true }; }
  override async delete() { return { deleted: [], failed: [] }; }
  override async privacy(): Promise<Privacy> {
    return { recent: this.recents.length, people: this.persons.length, faces: 0, answers: 0, folders: 0, size: 0, library: 0, categories: 0 };
  }
  override async eraseFaces() { return { left: [] }; }

  // ---------------------------------------------------------------- photos
  private addPhotos(folder: string, files: { file: File; sub: string }[]) {
    const list = this.folders.get(folder) ?? [];
    for (const { file, sub } of files) {
      const key = [folder, sub, file.name, file.size, file.lastModified].join('/');
      let shot = this.byKey.get(key);
      if (!shot) {
        shot = { id: this.byKey.size + 1, key, folder, sub, file };
        this.byKey.set(key, shot);
        this.shots.set(shot.id, shot);
      }
      if (!list.includes(shot)) list.push(shot);
    }
    this.folders.set(folder, list);
  }
  private foldersNow() { return { folders: [...this.folders.keys()] }; }
  override folderNote(f: string) { return this.folders.get(f)?.length ?? null; }

  private choose(folder: boolean) {
    return new Promise<File[]>((done) => {
      const input = document.createElement('input');
      input.type = 'file';
      input.multiple = true;
      if (folder) input.webkitdirectory = true;
      else input.accept = 'image/*';
      input.onchange = () => done([...(input.files ?? [])]);
      input.oncancel = () => done([]);
      input.click();
    });
  }
  private async pick(folder: boolean) {
    const files = (await this.choose(folder)).filter((f) => IMAGE.test(f.name) || f.type.startsWith('image/'));
    const roots = new Map<string, { file: File; sub: string }[]>();
    for (const file of files) {
      const path = file.webkitRelativePath.split('/').slice(0, -1);
      const root = path[0] ?? { en: 'My photos', fr: 'Mes photos', ar: 'صوري' }[this.lang] ?? 'My photos';
      roots.set(root, [...(roots.get(root) ?? []), { file, sub: path.slice(1).join('/') }]);
    }
    for (const [root, list] of roots) this.addPhotos(root, list);
    return this.foldersNow();
  }
  override pickFolder() { return this.pick(true); }
  override pickPhotos() { return this.pick(false); }
  override async addFolder() { return this.foldersNow(); }
  override async removeFolder(f: string) {
    this.folders.delete(f);
    return this.foldersNow();
  }

  /** Public-domain paintings, and one of the faces to look for. */
  override async useSamples() {
    const folder = { en: 'Sample paintings', fr: 'Tableaux d’exemple', ar: 'لوحات للتجربة' }[this.lang] ?? 'Sample paintings';
    const files = await Promise.all(samples.files.map(async ([url, name, sub]) => {
      const res = await fetch('samples/' + url);
      if (!res.ok) throw new Error('The sample paintings could not be downloaded. Check your internet connection and try again.');
      return { file: new File([await res.blob()], name, { type: 'image/jpeg', lastModified: 0 }), sub };
    }));
    this.folders.delete(folder);
    this.addPhotos(folder, files);
    const face = files.find((f) => f.file.name === samples.face)!.file;
    this.groups = [this.newGroup('with')];
    const r = await this.uploadRef(face, face.name, this.groups[0].id);
    return { groups: r.groups, ...this.foldersNow() };
  }

  private taken(s: Shot) {
    if (s.reading?.taken) return s.reading.taken;
    const m = NAME_DATE.exec(s.file.name);
    if (m && +m[1] >= 1990) return new Date(+m[1], +m[2] - 1, +m[3], 12).getTime() / 1000;
    return Math.floor(s.file.lastModified / 1000);
  }
  private photo(s: Shot, box: number[] = [0.25, 0.25, 0.5, 0.5]): Photo {
    return {
      id: s.id, key: s.key, name: s.file.name, folder: s.sub ? `${s.folder}/${s.sub}` : s.folder, box, exists: true, video: false,
      taken: this.taken(s), w: s.reading?.w, h: s.reading?.h,
    };
  }
  override imageUrl(id: number, size: 'thumb' | 'full' = 'thumb') {
    const s = this.shots.get(id);
    if (!s) return '';
    return (size === 'thumb' && s.thumb) || (s.url ??= URL.createObjectURL(s.file));
  }
  override mediaUrl() { return ''; }
  override cropUrl(id: number, box: number[]) {
    const s = this.shots.get(id);
    return s?.faces?.[s.reading!.boxes.findIndex((b) => b.join() === box.join())] ?? '';
  }

  // ---------------------------------------------------------------- jobs
  private start(kind: 'search' | 'people' | 'dups', work: (job: Job) => Promise<void>) {
    if (this.busy) throw new Error('A search is already running.');
    if (!this.folders.size) throw new Error('Choose a folder to search.');
    this.busy = kind;
    this.stopped = false;
    const job: Job = { phase: 'listing', total: 0, todo: 0, processed: 0, cached: 0, version: this.jobs[kind].version + 1 };
    this.jobs[kind] = job;
    work(job).then(() => {
      job.phase = 'done';
      job.stopped = this.stopped;
    }, (e) => {
      job.phase = 'error';
      job.error = e.message;
    }).finally(() => {
      job.version++;
      this.busy = null;
    });
    return this.statusNow();
  }

  /** Read every photo of the folders (only once each) and call found() for each. */
  private async index(job: Job, found: (s: Shot) => void) {
    await this.engine.prepare();
    const all = [...this.folders.values()].flat();
    const todo = all.filter((s) => !s.reading);
    Object.assign(job, { phase: 'scanning', total: all.length, todo: todo.length, cached: all.length - todo.length });
    all.filter((s) => s.reading).forEach(found);
    const begin = performance.now();
    await Promise.all(Array.from({ length: this.engine.size }, async (_, worker) => {
      for (let s = todo.shift(); s && !this.stopped; s = todo.shift()) {
        try {
          const r = await this.engine.read(s.file, worker);
          s.reading = r;
          s.thumb = URL.createObjectURL(r.thumb);
          s.faces = r.faces.map((f) => URL.createObjectURL(f));
          found(s);
        } catch {
          /* not a photo this browser can open */
        }
        job.processed!++;
        job.rate = Math.round((job.processed! / (performance.now() - begin)) * 10000) / 10;
        job.eta = Math.round(todo.length / Math.max(job.rate, 0.1));
      }
    }));
  }

  override async search() {
    if (this.groups.some((g) => !g.refs.length)) {
      throw new Error(this.groups.length === 1 ? 'Add a photo of the face first.' : 'Add a photo for each person first.');
    }
    const refs = (mode: Group['mode']) => this.groups.filter((g) => g.mode === mode).map((g) => g.refs.map((r) => r.feat));
    const [wanted, unwanted] = [refs('with'), refs('without')];
    const status = this.start('search', (job) => this.index(job, (s) => {
      const m = match(s.reading!, wanted, unwanted);
      if (!m || m.score < MIN_SCORE) return;
      const p = this.photo(s, m.boxes[0]);
      this.items.set(s.id, {
        ...p, folder: this.folders.size > 1 ? p.folder : s.sub, score: m.score, avoid: m.avoid, boxes: m.boxes,
        faces: s.reading!.boxes.length, taken: p.taken ?? 0,
      });
      job.version++;
    }));
    this.items.clear();
    return status;
  }
  override async stop() {
    this.stopped = true;
    return { ok: true };
  }

  override async scanPeople() {
    return this.start('people', async (job) => {
      const faces: FaceIn[] = [];
      await this.index(job, (shot) => facesOf(shot.reading!).forEach((feat, i) => {
        if (shot.reading!.boxes[i][2] >= MIN_FACE) faces.push({ shot, i, feat });
      }));
      Object.assign(job, { phase: 'grouping', progress: 0 });
      await breathe();
      const groups = await cluster(faces.map((f) => f.feat), (p) => (job.progress = p));
      this.clusters = groups.map((g) => {
        const list = g.map((i) => faces[i]);
        return { id: newId(), faces: list, center: average(list.map((f) => f.feat)), person: null };
      });
    });
  }
  override async scanDups() {
    return this.start('dups', async (job) => {
      const shots: Shot[] = [];
      await this.index(job, (s) => shots.push(s));
      if (this.stopped) return;
      Object.assign(job, { phase: 'grouping', progress: 0 });
      const groups = await duplicates(shots.map((s) => ({ s, file: s.file, reading: s.reading! })), (p) => (job.progress = p));
      this.copies = groups.map((g) => ({ kind: g.kind, photos: g.photos.map((p) => p.s) }));
    });
  }
  override async dups() {
    return { groups: this.copies.map((g) => ({ kind: g.kind, photos: g.photos.map((s) => ({ ...this.photo(s), size: s.file.size })) })) };
  }

  // ---------------------------------------------------------------- faces to look for
  private group(id: string) {
    const g = id ? this.groups.find((x) => x.id === id) : this.groups[0];
    if (!g) throw new Error('This person is no longer in the search.');
    return g;
  }
  private groupsOut() { return { groups: this.groupsPublic() }; }

  override async uploadRef(blob: Blob, name: string, g: string): Promise<RefsResult> {
    await this.engine.prepare();
    const r = await this.engine.read(blob).catch(() => null);
    if (!r?.boxes.length) return { ...this.groupsOut(), added: [], noFace: [name] };
    const area = r.boxes.map((b) => b[2] * b[3]);
    const i = area.indexOf(Math.max(...area));
    const feat = facesOf(r)[i];
    let known = this.recents.find((x) => dot(x.feat, feat) > 0.9999);
    if (!known) {
      known = { id: newId(), name, feat, url: URL.createObjectURL(r.faces[i]), time: Date.now() / 1000 };
      this.recents = [known, ...this.recents];
    }
    this.addRecent(known.id, g);
    return { ...this.groupsOut(), added: [name], noFace: [] };
  }
  private addRecent(id: string, g: string) {
    const group = this.group(g);
    const r = this.recents.find((x) => x.id === id);
    if (r && !group.refs.some((x) => x.recent === id)) group.refs.push({ id: newId(), name: r.name, feat: r.feat, url: r.url, recent: id });
  }
  override async deleteRef(id: string) {
    for (const g of this.groups) {
      g.refs = g.refs.filter((r) => r.id !== id);
      if (!g.refs.length) g.person = null;
    }
    return this.groupsOut();
  }
  override refFaceUrl(id: string) { return this.groups.flatMap((g) => g.refs).find((r) => r.id === id)?.url ?? ''; }

  override async addGroup(mode: Group['mode']) {
    if (this.groups.length >= MAX_PEOPLE) throw new Error('You can combine up to 4 people.');
    this.groups.push(this.newGroup(mode));
    return this.groupsOut();
  }
  override async deleteGroup(id: string) {
    this.groups = this.groups.filter((g) => g.id !== id);
    if (!this.groups.length) this.groups = [this.newGroup('with')];
    if (!this.groups.some((g) => g.mode === 'with')) this.groups[0].mode = 'with';
    return this.groupsOut();
  }
  override async clearGroups() {
    this.cleared = this.groups;
    this.groups = [this.newGroup('with')];
    return this.groupsOut();
  }
  override async restoreGroups() {
    if (this.cleared && !this.groups.some((g) => g.refs.length)) this.groups = this.cleared;
    this.cleared = null;
    return this.groupsOut();
  }
  override async setGroupMode(id: string, mode: Group['mode']) {
    const g = this.group(id);
    if (mode === 'without' && !this.groups.some((x) => x !== g && x.mode === 'with')) throw new Error('At least one person must be in the photo.');
    g.mode = mode;
    return this.groupsOut();
  }
  private fill(g: SearchGroup, id: string) {
    const p = this.person(id);
    g.person = { id: p.id, name: p.name };
    g.refs = p.samples.map((s) => ({ ...s, id: newId(), name: p.name }));
  }
  override async setGroupPerson(id: string, person: string) {
    this.fill(this.group(id), person);
    return this.groupsOut();
  }

  override async recent(g: string) {
    const used = new Set(this.group(g).refs.map((r) => r.recent));
    return { recent: this.recents.map(({ id, name, time }) => ({ id, name, time, used: used.has(id) })) };
  }
  override async useRecent(id: string, g: string) {
    this.addRecent(id, g);
    return { ...this.groupsOut(), ...(await this.recent(g)) };
  }
  override async forgetRecent(id: string, g: string) {
    this.recents = this.recents.filter((r) => r.id !== id);
    return this.recent(g);
  }
  override async clearRecent() {
    this.recents = [];
    return { recent: [] };
  }
  override recentFaceUrl(id: string) { return this.recents.find((r) => r.id === id)?.url ?? ''; }

  // ---------------------------------------------------------------- people
  private person(id: string) {
    const p = this.persons.find((x) => x.id === id);
    if (!p) throw new Error('This person is no longer saved.');
    return p;
  }
  /** Big, typical faces, each from a different photo. */
  private best(c: Cluster, n: number) {
    const value = (f: FaceIn) => dot(f.feat, c.center) * Math.sqrt(Math.min(1, f.shot.reading!.boxes[f.i][2] / 0.15));
    const used = new Set<Shot>();
    return [...c.faces].sort((a, b) => value(b) - value(a)).filter((f) => !used.has(f.shot) && used.add(f.shot)).slice(0, n);
  }
  private recognise() {
    const first = new Map<string, Cluster>();
    for (const c of [...this.clusters].sort((a, b) => b.faces.length - a.faces.length)) {
      if (!this.persons.some((p) => p.id === c.person)) c.person = null;
      const near = this.persons.map((p) => ({ p, s: likeness(c.center, p.samples.map((x) => x.feat)) })).sort((a, b) => b.s - a.s)[0];
      if (!c.person && near?.s >= KNOWN) c.person = near.p.id;
      const same = c.person && first.get(c.person);
      if (same) {
        same.faces = [...same.faces, ...c.faces];
        same.center = average(same.faces.map((f) => f.feat));
        this.clusters = this.clusters.filter((x) => x !== c);
      } else if (c.person) first.set(c.person, c);
    }
    this.clusters.sort((a, b) => b.faces.length - a.faces.length);
  }
  private peopleNow(): People {
    this.recognise();
    return {
      saved: this.persons.map((p) => ({ id: p.id, name: p.name, samples: p.samples.map((s) => s.id) })).sort((a, b) => a.name.localeCompare(b.name)),
      found: this.clusters.filter((c) => count(c) > 1).map((c) => ({
        id: c.id, count: count(c), person: c.person ? { id: c.person, name: this.person(c.person).name } : null,
        faces: this.best(c, 4).map((f) => ({ id: f.shot.id, box: f.shot.reading!.boxes[f.i] })),
      })),
      questions: { items: [], total: 0, undo: false },
      groups: this.groupsPublic(),
    };
  }
  override async people() { return this.peopleNow(); }
  override async savePerson(name: string, from: { group?: string; found?: string }) {
    const c = this.clusters.find((x) => x.id === from.found);
    const faces: Ref[] = c
      ? this.best(c, 8).map((f) => ({ id: '', name, feat: f.feat, url: f.shot.faces![f.i] }))
      : this.group(from.group ?? '').refs;
    if (!faces.length) throw new Error('Add a photo of the face first.');
    let p = this.persons.find((x) => x.name.toLowerCase() === name.toLowerCase());
    const merged = !!p;
    if (!p) this.persons.push((p = { id: newId(), name, samples: [] }));
    for (const f of faces) {
      if (p.samples.length < 24 && !p.samples.some((s) => dot(s.feat, f.feat) >= 0.97)) p.samples.push({ ...f, id: newId() });
    }
    if (c) c.person = p.id;
    else this.group(from.group ?? '').person = { id: p.id, name: p.name };
    return { ...this.peopleNow(), id: p.id, merged };
  }
  override async renamePerson(id: string, name: string) {
    const p = this.person(id);
    if (this.persons.some((x) => x !== p && x.name.toLowerCase() === name.toLowerCase())) throw new Error('Someone with this name is already saved.');
    p.name = name;
    return this.peopleNow();
  }
  override async deletePerson(id: string) {
    this.persons = this.persons.filter((p) => p.id !== id);
    return this.peopleNow();
  }
  override async usePerson(id: string) {
    const g = this.newGroup('with');
    this.fill(g, id);
    this.groups = [g];
    return this.peopleNow();
  }
  override async foundPhotos(id: string) {
    const c = this.clusters.find((x) => x.id === id);
    if (!c) throw new Error('This group no longer exists. Search for people again.');
    const seen = new Map<Shot, number>();
    for (const f of c.faces) if (!seen.has(f.shot)) seen.set(f.shot, f.i);
    return { photos: [...seen].map(([s, i]) => this.photo(s, s.reading!.boxes[i])).sort((a, b) => (b.taken ?? 0) - (a.taken ?? 0)) };
  }
  override async hideFound(id: string) {
    this.clusters = this.clusters.filter((c) => c.id !== id);
    return this.peopleNow();
  }
  override async answer() { return this.peopleNow(); }
  override async undoAnswer() { return this.peopleNow(); }
  override personFaceUrl(sample: string) { return this.persons.flatMap((p) => p.samples).find((s) => s.id === sample)?.url ?? ''; }

  // ---------------------------------------------------------------- favorites and categories
  private remember(sel: Sel) {
    const keys = [...(sel.keys ?? [])];
    for (const id of sel.ids ?? []) {
      const s = this.shots.get(id);
      if (!s) continue;
      this.lib.items[s.key] ??= { ...this.photo(s, this.items.get(id)?.box), added: Date.now() / 1000, exists: true } as LibItem;
      keys.push(s.key);
    }
    return [...new Set(keys)];
  }
  private libraryNow(more: Partial<Library> = {}): Library {
    return { items: { ...this.lib.items }, favorites: [...this.lib.favorites], categories: this.lib.categories.map((c) => ({ ...c })), ...more };
  }
  private categoryOf(id: string) {
    const c = this.lib.categories.find((x) => x.id === id);
    if (!c) throw new Error('This category no longer exists.');
    return c;
  }
  private freeName(name: string, id = '') {
    if (this.lib.categories.some((c) => c.id !== id && c.name.toLowerCase() === name.toLowerCase())) {
      throw new Error('A category with this name already exists.');
    }
  }
  override async library() { return this.libraryNow(); }
  override async favorite(sel: Sel, on: boolean) {
    const keys = this.remember(sel);
    const rest = this.lib.favorites.filter((k) => !keys.includes(k));
    this.lib.favorites = on ? [...keys, ...rest] : rest;
    return this.libraryNow();
  }
  override async createCategory(name: string, sel: Sel = {}) {
    this.freeName(name);
    const keys = this.remember(sel);
    const id = newId();
    this.lib.categories.push({ id, name, created: Date.now() / 1000, keys });
    return this.libraryNow({ id, added: keys.length });
  }
  override async renameCategory(id: string, name: string) {
    this.freeName(name, id);
    this.categoryOf(id).name = name;
    return this.libraryNow();
  }
  override async deleteCategory(id: string) {
    this.lib.categories = this.lib.categories.filter((c) => c.id !== id);
    return this.libraryNow();
  }
  override async addToCategory(id: string, sel: Sel) {
    const c = this.categoryOf(id);
    const added = this.remember(sel).filter((k) => !c.keys.includes(k));
    c.keys = [...added, ...c.keys];
    return this.libraryNow({ added: added.length });
  }
  override async removeFromCategory(id: string, keys: string[]) {
    const c = this.categoryOf(id);
    c.keys = c.keys.filter((k) => !keys.includes(k));
    return this.libraryNow();
  }

  // ---------------------------------------------------------------- downloads
  private async download(shots: Shot[], name: string) {
    const url = URL.createObjectURL(await zip(shots.map((s) => s.file)));
    const a = document.createElement('a');
    a.href = url;
    a.download = `${name.replace(/[\\/:*?"<>|]/g, '_')}.zip`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 60_000);
    return { dest: a.download, dir: '', count: shots.length };
  }
  override copy(ids: number[]) { return this.download(ids.map((i) => this.shots.get(i)!), 'Lqani'); }
  override exportAlbum(keys: string[], _: 'zip' | 'pdf', name: string) {
    return this.download(keys.map((k) => this.byKey.get(k)!), name);
  }
}
