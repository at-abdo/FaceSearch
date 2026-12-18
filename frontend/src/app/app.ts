import { Component, computed, effect, ElementRef, inject, OnDestroy, OnInit, signal, viewChild } from '@angular/core';
import { NgTemplateOutlet } from '@angular/common';
import { Api, Category, Item, Library, Photo, RecentFace, Ref, Sel, Status } from './api';
import { Icon } from './icon';
import { Lang, translate } from './i18n';

type Density = 's' | 'm' | 'l';
type Theme = 'auto' | 'light' | 'dark';
export type Page = 'search' | 'favorites' | 'categories' | 'about';

interface Toast {
  id: number;
  kind: 'ok' | 'err' | 'info';
  text: string;
  action?: { label: string; run: () => void };
}

const PAGE = 240;

interface CameraState {
  phase: 'starting' | 'live' | 'shot' | 'error';
  error?: string;
  /** captured photo (object URL) */
  shot?: string;
  busy?: boolean;
  /** number of cameras on this computer */
  devices: number;
}

function load<T>(key: string, fallback: T): T {
  try {
    const v = localStorage.getItem('fs.' + key);
    return v === null ? fallback : (JSON.parse(v) as T);
  } catch {
    return fallback;
  }
}
function save(key: string, value: unknown) {
  try {
    localStorage.setItem('fs.' + key, JSON.stringify(value));
  } catch {
    /* storage unavailable: preferences just aren't remembered */
  }
}

@Component({
  selector: 'app-root',
  imports: [Icon, NgTemplateOutlet],
  templateUrl: './app.html',
  host: {
    '(window:keydown)': 'onKey($event)',
    '(window:dragover)': 'onDragOver($event)',
    '(window:dragleave)': 'onDragLeave($event)',
    '(window:drop)': 'onDrop($event)',
    '(document:click)': 'addMenu.set(false)',
    '(window:resize)': 'addMenu.set(false)',
    '(window:hashchange)': 'readHash()',
  },
})
export class App implements OnInit, OnDestroy {
  protected readonly api = inject(Api);

  // ---------------------------------------------------------------- preferences
  readonly lang = signal<Lang>(load('lang', navigator.language?.toLowerCase().startsWith('fr') ? 'fr' : 'en'));
  readonly theme = signal<Theme>(load('theme', 'auto'));
  readonly density = signal<Density>(load('density', 'm'));
  readonly threshold = signal<number>(load('threshold', 0.4));

  // ---------------------------------------------------------------- pages
  readonly page = signal<Page>('search');
  /** open category (on the Categories page) */
  readonly openCat = signal<string | null>(null);

  // ---------------------------------------------------------------- server state
  readonly lib = signal<Library>({ items: {}, favorites: [], categories: [] });
  readonly appVersion = signal('');
  readonly dataDir = signal('');
  readonly refs = signal<Ref[]>([]);
  readonly folder = signal('');
  readonly folderInput = signal('');
  readonly editingPath = signal(false);
  readonly recursive = signal(true);
  readonly trashName = signal('Recycle Bin');
  readonly dialogsOk = signal(true);
  readonly status = signal<Status>({ phase: 'idle', version: 0 });
  readonly items = signal<Item[]>([]);

  // ---------------------------------------------------------------- UI state
  readonly excluded = signal<Set<number>>(new Set());
  readonly selected = signal<Set<number>>(new Set());
  readonly shownCount = signal(PAGE);
  readonly viewer = signal<number | null>(null); // index into visible()
  readonly confirm = signal<{ ids: number[] } | null>(null);
  readonly toasts = signal<Toast[]>([]);
  readonly addingRef = signal(false);
  readonly copying = signal(false);
  readonly deleting = signal(false);
  readonly dragOver = signal(false);
  readonly connected = signal(true);
  /** "add to category" picker, for these result/saved-photo ids */
  readonly catPicker = signal<{ ids: number[] } | null>(null);
  readonly newCatName = signal('');
  /** create / rename category dialog */
  readonly nameDialog = signal<{ mode: 'create' | 'rename'; id?: string; value: string } | null>(null);
  readonly catDelete = signal<Category | null>(null);
  readonly addMenu = signal(false);
  readonly menuPos = signal({ top: 0, left: 0 });
  readonly recentOpen = signal(false);
  readonly recentList = signal<RecentFace[]>([]);
  readonly camera = signal<CameraState | null>(null);
  private readonly video = viewChild<ElementRef<HTMLVideoElement>>('camVideo');
  private stream: MediaStream | null = null;
  private shotBlob: Blob | null = null;
  private camIndex = 0;
  private lastClicked = -1;
  private toastId = 0;
  private resultsVersion = -1;
  private lastResultsFetch = 0;
  private timer?: ReturnType<typeof setTimeout>;
  private dragDepth = 0;

  // ---------------------------------------------------------------- derived
  readonly scanning = computed(() => ['listing', 'scanning'].includes(this.status().phase));
  readonly hasSearched = computed(() => this.status().phase !== 'idle');
  readonly visible = computed(() => {
    const thr = this.threshold();
    const ex = this.excluded();
    return this.items().filter((it) => it.score >= thr && !ex.has(it.id));
  });
  readonly shown = computed(() => this.visible().slice(0, this.shownCount()));
  readonly removedCount = computed(() => {
    const ex = this.excluded();
    return this.items().filter((it) => ex.has(it.id)).length;
  });
  readonly selCount = computed(() => {
    const sel = this.selected();
    return this.visible().filter((it) => sel.has(it.id)).length;
  });
  readonly progress = computed(() => {
    const s = this.status();
    return s.todo ? Math.min(100, ((s.processed ?? 0) / s.todo) * 100) : s.phase === 'scanning' ? 100 : 0;
  });
  readonly searchBlocker = computed(() =>
    !this.refs().length ? this.t('Add a photo of the face first.') : !this.folder() ? this.t('Choose a folder to search.') : '',
  );
  readonly folderName = computed(() => {
    const f = this.folder();
    return f.split(/[\\/]/).filter(Boolean).pop() || f;
  });
  readonly favSet = computed(() => new Set(this.lib().favorites));
  readonly favPhotos = computed(() => this.photosFor(this.lib().favorites));
  readonly category = computed(() => this.lib().categories.find((c) => c.id === this.openCat()) ?? null);
  readonly catPhotos = computed(() => this.photosFor(this.category()?.keys ?? []));
  /** photos the viewer browses through: depends on the page */
  readonly viewerList = computed<Photo[]>(() => {
    const p = this.page();
    return p === 'favorites' ? this.favPhotos() : p === 'categories' ? this.catPhotos() : this.visible();
  });
  readonly current = computed(() => {
    const i = this.viewer();
    return i === null ? null : (this.viewerList()[i] ?? null);
  });
  readonly confirmItems = computed(() => {
    const c = this.confirm();
    if (!c) return [];
    const byId = new Map<number, Photo>([...this.items(), ...this.viewerList()].map((it) => [it.id, it]));
    return c.ids.map((id) => byId.get(id)).filter((x): x is Photo => !!x);
  });
  readonly navCounts = computed(() => ({ favorites: this.lib().favorites.length, categories: this.lib().categories.length }));

  constructor() {
    effect(() => save('lang', this.lang()));
    effect(() => save('density', this.density()));
    effect(() => save('threshold', this.threshold()));
    effect(() => {
      const th = this.theme();
      save('theme', th);
      if (th === 'auto') document.documentElement.removeAttribute('data-theme');
      else document.documentElement.setAttribute('data-theme', th);
    });
    effect(() => {
      document.documentElement.lang = this.lang();
    });
    // attach the camera stream once the <video> exists
    effect(() => {
      const v = this.video()?.nativeElement;
      if (v && this.camera()?.phase === 'live' && this.stream && v.srcObject !== this.stream) {
        v.srcObject = this.stream;
        v.play().catch(() => {});
      }
    });
  }

  // ---------------------------------------------------------------- lifecycle
  async ngOnInit() {
    this.readHash();
    try {
      const s = await this.api.state();
      this.refs.set(s.refs);
      this.folder.set(s.folder);
      this.folderInput.set(s.folder);
      this.recursive.set(s.recursive);
      this.trashName.set(s.trashName);
      this.dialogsOk.set(s.dialogs);
      this.appVersion.set(s.appVersion);
      this.dataDir.set(s.dataDir);
      this.status.set(s);
      await this.loadLibrary();
      if (s.phase !== 'idle') await this.fetchResults();
    } catch (e) {
      this.connected.set(false);
    }
    this.schedule(300);
  }

  ngOnDestroy() {
    clearTimeout(this.timer);
    this.stopStream();
  }

  private schedule(ms: number) {
    clearTimeout(this.timer);
    this.timer = setTimeout(() => this.tick(), ms);
  }

  /** Polls progress while scanning; otherwise a slow heartbeat so the server knows the window is open. */
  private async tick() {
    try {
      const s = await this.api.status();
      this.connected.set(true);
      this.status.set(s);
      // while scanning, refresh the live results at most about once a second
      if (s.version !== this.resultsVersion && (!this.scanning() || Date.now() - this.lastResultsFetch > 1000)) {
        await this.fetchResults();
      }
    } catch {
      this.connected.set(false);
    }
    this.schedule(this.scanning() ? 500 : 15000);
  }

  private async fetchResults() {
    this.lastResultsFetch = Date.now();
    const r = await this.api.results();
    this.resultsVersion = r.version;
    this.items.set(r.items);
  }

  // ---------------------------------------------------------------- pages
  go(page: Page, cat: string | null = null) {
    location.hash = page === 'search' ? '' : cat ? `/${page}/${cat}` : `/${page}`;
    this.readHash();
  }

  readHash() {
    const [, p, cat] = (location.hash.replace(/^#/, '') || '/search').split('/');
    const page: Page = (['search', 'favorites', 'categories', 'about'] as Page[]).includes(p as Page) ? (p as Page) : 'search';
    if (page !== this.page() || (cat ?? null) !== this.openCat()) this.viewer.set(null);
    this.page.set(page);
    this.openCat.set(page === 'categories' ? (cat ?? null) : null);
    this.addMenu.set(false);
    if (page === 'favorites' || page === 'categories') this.loadLibrary();
  }

  // ---------------------------------------------------------------- favorites & categories
  async loadLibrary() {
    try {
      this.lib.set(await this.api.library());
    } catch {
      /* keep the previous one */
    }
  }

  private photosFor(keys: string[]): Photo[] {
    const items = this.lib().items;
    return keys.map((k) => items[k]).filter((x) => !!x);
  }

  isFav(p: Photo) {
    return this.favSet().has(p.key);
  }

  async toggleFav(p: Photo, ev?: Event) {
    ev?.stopPropagation();
    const on = !this.isFav(p);
    try {
      this.lib.set(await this.api.favorite({ ids: [p.id] }, on));
      if (this.page() === 'favorites') this.fixViewer();
      this.toast(on ? 'ok' : 'info', on ? this.t('Added to favorites') : this.t('Removed from favorites'),
        on ? undefined : { label: this.t('Undo'), run: () => this.api.favorite({ ids: [p.id] }, true).then((l) => this.lib.set(l)) });
    } catch (e) {
      this.fail(e);
    }
  }

  async favoriteSelected() {
    const ids = this.selectedIds();
    if (!ids.length) return;
    try {
      this.lib.set(await this.api.favorite({ ids }, true));
      this.toast('ok', this.t('{n} added to favorites', { n: ids.length }), { label: this.t('Open'), run: () => this.go('favorites') });
    } catch (e) {
      this.fail(e);
    }
  }

  openCatPicker(ids: number[], ev?: Event) {
    ev?.stopPropagation();
    if (!ids.length) return;
    this.newCatName.set('');
    this.catPicker.set({ ids });
  }

  async addToCategory(cat: Category) {
    const pick = this.catPicker();
    if (!pick) return;
    try {
      const l = await this.api.addToCategory(cat.id, { ids: pick.ids });
      this.lib.set(l);
      this.catPicker.set(null);
      this.afterAdd(cat.id, cat.name, l.added ?? 0);
    } catch (e) {
      this.fail(e);
    }
  }

  async createCategoryFromPicker() {
    const pick = this.catPicker();
    const name = this.newCatName().trim();
    if (!pick || !name) return;
    try {
      const l = await this.api.createCategory(name, { ids: pick.ids });
      this.lib.set(l);
      this.catPicker.set(null);
      this.afterAdd(l.id!, name, l.added ?? 0);
    } catch (e) {
      this.fail(e);
    }
  }

  private afterAdd(id: string, name: string, added: number) {
    this.toast('ok', added ? this.t('{n} added to “{name}”', { n: added, name }) : this.t('Already in “{name}”', { name }),
      { label: this.t('Open'), run: () => this.go('categories', id) });
  }

  /** true when all the picked photos are already in this category */
  inCat(cat: Category, ids: number[]) {
    const keyOf = new Map<number, string>();
    for (const p of this.items()) keyOf.set(p.id, p.key);
    for (const p of Object.values(this.lib().items)) keyOf.set(p.id, p.key);
    const keys = new Set(cat.keys);
    return ids.length > 0 && ids.every((id) => keys.has(keyOf.get(id) ?? ''));
  }

  catCover(cat: Category) {
    return this.photosFor(cat.keys).filter((p) => p.exists).slice(0, 4);
  }

  async submitName() {
    const d = this.nameDialog();
    const name = d?.value.trim();
    if (!d || !name) return;
    try {
      if (d.mode === 'create') {
        const l = await this.api.createCategory(name);
        this.lib.set(l);
        this.nameDialog.set(null);
        this.go('categories', l.id!);
      } else {
        this.lib.set(await this.api.renameCategory(d.id!, name));
        this.nameDialog.set(null);
      }
    } catch (e) {
      this.fail(e);
    }
  }

  async confirmCatDelete() {
    const c = this.catDelete();
    if (!c) return;
    try {
      this.lib.set(await this.api.deleteCategory(c.id));
      this.catDelete.set(null);
      this.toast('info', this.t('Category “{name}” deleted. The photos were not touched.', { name: c.name }));
      if (this.openCat() === c.id) this.go('categories');
    } catch (e) {
      this.fail(e);
    }
  }

  async removeFromCat(p: Photo, ev?: Event) {
    ev?.stopPropagation();
    const cat = this.category();
    if (!cat) return;
    try {
      this.lib.set(await this.api.removeFromCategory(cat.id, [p.key]));
      this.fixViewer();
      this.toast('info', this.t('Removed from “{name}”', { name: cat.name }), {
        label: this.t('Undo'),
        run: () => this.api.addToCategory(cat.id, { keys: [p.key] }).then((l) => this.lib.set(l)),
      });
    } catch (e) {
      this.fail(e);
    }
  }

  openPhoto(index: number) {
    this.viewer.set(index);
  }

  // ---------------------------------------------------------------- i18n & formatting
  t(key: string, params?: Record<string, string | number>) {
    return translate(this.lang(), key, params);
  }
  trash() {
    return this.t(this.trashName());
  }
  fmtTime(sec?: number) {
    const s = Math.max(0, Math.round(sec ?? 0));
    return s >= 60 ? `${Math.floor(s / 60)} min ${String(s % 60).padStart(2, '0')} s` : `${s} s`;
  }
  num(n?: number) {
    return (n ?? 0).toLocaleString(this.lang());
  }
  level(score: number): 'strong' | 'good' | 'weak' {
    return score >= 0.55 ? 'strong' : score >= 0.42 ? 'good' : 'weak';
  }
  levelLabel(score: number) {
    const l = this.level(score);
    return this.t(l === 'strong' ? 'Strong match' : l === 'good' ? 'Good match' : 'Possible match');
  }
  /** Centre thumbnails on the matched face. */
  photosLabel(n: number) {
    return n === 1 ? this.t('1 photo') : this.t('{n} photos', { n: this.num(n) });
  }
  /** last two parts of a folder path */
  shortFolder(path: string) {
    const parts = (path || '').split(/[\\/]/).filter(Boolean);
    return parts.length > 2 ? '…/' + parts.slice(-2).join('/') : path;
  }
  facePos(it: Photo) {
    const [x, y, w, h] = it.box;
    return `${Math.round((x + w / 2) * 100)}% ${Math.round((y + h / 2) * 100)}%`;
  }

  // ---------------------------------------------------------------- toasts
  toast(kind: Toast['kind'], text: string, action?: Toast['action'], ms = 5000) {
    const id = ++this.toastId;
    this.toasts.update((ts) => [...ts.slice(-3), { id, kind, text, action }]);
    setTimeout(() => this.dismiss(id), ms);
  }
  dismiss(id: number) {
    this.toasts.update((ts) => ts.filter((t) => t.id !== id));
  }
  private fail(e: unknown) {
    this.toast('err', e instanceof Error ? e.message : this.t('Something went wrong'), undefined, 7000);
  }

  // ---------------------------------------------------------------- step 1: faces
  toggleAddMenu(ev: Event) {
    ev.stopPropagation();
    const open = !this.addMenu();
    if (open) {
      // the menu floats above everything (the sidebar would cut it off), placed under the + button
      const r = (ev.currentTarget as HTMLElement).getBoundingClientRect();
      this.menuPos.set({ top: r.bottom + 8, left: Math.max(8, Math.min(r.left, window.innerWidth - 284)) });
    }
    this.addMenu.set(open);
    if (open) this.loadRecent();
  }

  addFrom(source: 'device' | 'camera' | 'recent') {
    this.addMenu.set(false);
    if (source === 'device') this.pickRefs();
    else if (source === 'camera') this.openCamera();
    else {
      this.recentOpen.set(true);
      this.loadRecent();
    }
  }

  // ----- recent faces
  async loadRecent() {
    try {
      this.recentList.set((await this.api.recent()).recent);
    } catch {
      /* keep the previous list */
    }
  }

  async useRecent(r: RecentFace) {
    if (r.used) return;
    try {
      const res = await this.api.useRecent(r.id);
      this.refs.set(res.refs);
      // keep the order while the window is open (faces shouldn't jump under the mouse)
      const used = new Map(res.recent.map((x) => [x.id, x.used]));
      this.recentList.update((list) => list.map((x) => ({ ...x, used: used.get(x.id) ?? x.used })));
    } catch (e) {
      this.fail(e);
    }
  }

  async forgetRecent(r: RecentFace, ev: Event) {
    ev.stopPropagation();
    try {
      this.recentList.set((await this.api.forgetRecent(r.id)).recent);
    } catch (e) {
      this.fail(e);
    }
  }

  async clearRecent() {
    try {
      this.recentList.set((await this.api.clearRecent()).recent);
    } catch (e) {
      this.fail(e);
    }
  }

  ago(sec: number) {
    let v = (sec * 1000 - Date.now()) / 60000; // minutes (negative = past)
    if (Math.abs(v) < 1) return this.t('just now');
    const rtf = new Intl.RelativeTimeFormat(this.lang(), { numeric: 'auto' });
    const steps: [Intl.RelativeTimeFormatUnit, number][] = [['minute', 60], ['hour', 24], ['day', 30], ['month', 12], ['year', Infinity]];
    for (const [unit, size] of steps) {
      if (Math.abs(v) < size) return rtf.format(Math.round(v), unit);
      v /= size;
    }
    return '';
  }

  // ----- camera
  async openCamera(deviceId?: string) {
    this.stopStream();
    this.camera.set({ phase: 'starting', devices: this.camera()?.devices ?? 0 });
    if (!navigator.mediaDevices?.getUserMedia) {
      return this.camera.set({ phase: 'error', error: this.t('The camera could not start.'), devices: 0 });
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: deviceId ? { deviceId: { exact: deviceId }, width: { ideal: 1280 }, height: { ideal: 960 } }
                        : { facingMode: 'user', width: { ideal: 1280 }, height: { ideal: 960 } },
        audio: false,
      });
      if (!this.camera()) {          // closed while starting
        stream.getTracks().forEach((t) => t.stop());
        return;
      }
      this.stream = stream;
      const devices = (await navigator.mediaDevices.enumerateDevices()).filter((d) => d.kind === 'videoinput').length;
      this.camera.set({ phase: 'live', devices });
    } catch (e) {
      const name = (e as DOMException)?.name;
      const error =
        name === 'NotAllowedError' || name === 'SecurityError'
          ? this.t('Camera access was refused. Click “Allow” when the window asks, and check that Windows lets apps use the camera (Settings › Privacy › Camera).')
          : name === 'NotFoundError' || name === 'OverconstrainedError'
            ? this.t('No camera was found on this computer.')
            : name === 'NotReadableError'
              ? this.t('The camera is being used by another app. Close it and try again.')
              : this.t('The camera could not start.');
      if (this.camera()) this.camera.set({ phase: 'error', error, devices: 0 });
    }
  }

  async switchCamera() {
    const cams = (await navigator.mediaDevices.enumerateDevices()).filter((d) => d.kind === 'videoinput');
    if (cams.length < 2) return;
    const current = this.stream?.getVideoTracks()[0]?.getSettings().deviceId;
    const i = Math.max(0, cams.findIndex((c) => c.deviceId === current));
    this.camIndex = (i + 1) % cams.length;
    this.openCamera(cams[this.camIndex].deviceId);
  }

  capture() {
    const v = this.video()?.nativeElement;
    const cam = this.camera();
    if (!v || !cam || cam.phase !== 'live' || !v.videoWidth) return;
    const c = document.createElement('canvas');
    c.width = v.videoWidth;
    c.height = v.videoHeight;
    c.getContext('2d')!.drawImage(v, 0, 0);
    c.toBlob(
      (blob) => {
        if (!blob || !this.camera()) return;
        this.shotBlob = blob;
        this.camera.set({ ...cam, phase: 'shot', shot: URL.createObjectURL(blob), error: undefined });
      },
      'image/jpeg',
      0.92,
    );
  }

  retake() {
    const cam = this.camera();
    if (!cam) return;
    if (cam.shot) URL.revokeObjectURL(cam.shot);
    this.shotBlob = null;
    this.camera.set({ ...cam, phase: 'live', shot: undefined, error: undefined });
  }

  async useShot() {
    const cam = this.camera();
    if (!cam || !this.shotBlob) return;
    this.camera.set({ ...cam, busy: true, error: undefined });
    const stamp = new Date().toLocaleString(this.lang(), { dateStyle: 'short', timeStyle: 'short' });
    try {
      const r = await this.api.uploadPhoto(this.shotBlob, `${this.t('Camera photo')} ${stamp}.jpg`);
      this.refs.set(r.refs);
      if (r.noFace.length) {
        this.camera.set({ ...cam, busy: false, error: this.t('No face found in this photo. Try again, closer to the camera.') });
        return;
      }
      this.closeCamera();
      this.toast('ok', this.t('Face added'));
    } catch (e) {
      this.camera.set({ ...cam, busy: false });
      this.fail(e);
    }
  }

  closeCamera() {
    const cam = this.camera();
    if (cam?.shot) URL.revokeObjectURL(cam.shot);
    this.shotBlob = null;
    this.camera.set(null);
    this.stopStream();
  }

  private stopStream() {
    this.stream?.getTracks().forEach((t) => t.stop());
    this.stream = null;
  }

  async pickRefs() {
    if (!this.dialogsOk()) return document.getElementById('ref-file')?.click();
    this.addingRef.set(true);
    try {
      this.applyRefs(await this.api.pickRefs());
    } catch (e) {
      this.fail(e);
    } finally {
      this.addingRef.set(false);
    }
  }

  async uploadRefs(files: FileList | File[] | null) {
    const list = Array.from(files ?? []).filter((f) => f.type.startsWith('image/'));
    if (!list.length) return;
    this.addingRef.set(true);
    const noFace: string[] = [];
    try {
      for (const f of list) {
        const r = await this.api.uploadRef(f);
        this.refs.set(r.refs);
        noFace.push(...r.noFace);
      }
      if (noFace.length) this.toast('err', this.t('No face found in: {names}', { names: noFace.join(', ') }), undefined, 7000);
    } catch (e) {
      this.fail(e);
    } finally {
      this.addingRef.set(false);
    }
  }

  private applyRefs(r: { refs: Ref[]; noFace: string[] }) {
    this.refs.set(r.refs);
    if (r.noFace.length) this.toast('err', this.t('No face found in: {names}', { names: r.noFace.join(', ') }), undefined, 7000);
  }

  async removeRef(id: string) {
    try {
      this.refs.set((await this.api.deleteRef(id)).refs);
    } catch (e) {
      this.fail(e);
    }
  }

  onFileInput(ev: Event) {
    const input = ev.target as HTMLInputElement;
    this.uploadRefs(input.files);
    input.value = '';
  }

  onDragOver(ev: DragEvent) {
    if (!ev.dataTransfer?.types.includes('Files')) return;
    ev.preventDefault();
    ev.dataTransfer.dropEffect = 'copy';
    this.dragOver.set(true);
  }
  onDragLeave(ev: DragEvent) {
    if (!ev.relatedTarget) this.dragOver.set(false);
  }
  onDrop(ev: DragEvent) {
    if (!ev.dataTransfer?.types.includes('Files')) return;
    ev.preventDefault();
    this.dragOver.set(false);
    this.uploadRefs(ev.dataTransfer.files);
  }

  // ---------------------------------------------------------------- step 2: folder
  async pickFolder() {
    if (!this.dialogsOk()) return this.editingPath.set(true);
    try {
      const r = await this.api.pickFolder();
      this.folder.set(r.folder);
      this.folderInput.set(r.folder);
    } catch (e) {
      this.fail(e);
    }
  }

  async applyFolder() {
    const v = this.folderInput().trim();
    if (!v) return;
    try {
      const r = await this.api.setFolder(v);
      this.folder.set(r.folder);
      this.folderInput.set(r.folder);
      this.editingPath.set(false);
    } catch (e) {
      this.fail(e);
    }
  }

  // ---------------------------------------------------------------- step 3: search
  async search() {
    if (this.searchBlocker() || this.scanning()) return;
    try {
      this.excluded.set(new Set());
      this.selected.set(new Set());
      this.shownCount.set(PAGE);
      this.items.set([]);
      this.status.set(await this.api.search(this.recursive()));
      this.schedule(200);
    } catch (e) {
      this.fail(e);
    }
  }

  async stop() {
    try {
      await this.api.stop();
    } catch (e) {
      this.fail(e);
    }
  }

  setThreshold(ev: Event) {
    this.threshold.set(+(ev.target as HTMLInputElement).value);
    this.shownCount.set(PAGE);
  }

  onScroll(ev: Event) {
    const el = ev.target as HTMLElement;
    if (el.scrollTop + el.clientHeight > el.scrollHeight - 900 && this.shownCount() < this.visible().length) {
      this.shownCount.update((n) => n + PAGE);
    }
  }

  // ---------------------------------------------------------------- selection
  isSel(id: number) {
    return this.selected().has(id);
  }

  onCardClick(ev: MouseEvent, index: number) {
    const it = this.visible()[index];
    if (ev.shiftKey && this.lastClicked >= 0) {
      const [a, b] = [Math.min(this.lastClicked, index), Math.max(this.lastClicked, index)];
      this.selected.update((s) => {
        const n = new Set(s);
        this.visible().slice(a, b + 1).forEach((x) => n.add(x.id));
        return n;
      });
    } else if (ev.ctrlKey || ev.metaKey || this.selCount() > 0) {
      this.toggle(it.id);
    } else {
      this.viewer.set(index);
    }
    this.lastClicked = index;
  }

  toggleSel(ev: Event, index: number) {
    ev.stopPropagation();
    const it = this.visible()[index];
    if ((ev as MouseEvent).shiftKey && this.lastClicked >= 0) return this.onCardClick(ev as MouseEvent, index);
    this.toggle(it.id);
    this.lastClicked = index;
  }

  private toggle(id: number) {
    this.selected.update((s) => {
      const n = new Set(s);
      if (n.has(id)) n.delete(id);
      else n.add(id);
      return n;
    });
  }

  selectAll() {
    this.selected.set(new Set(this.visible().map((it) => it.id)));
  }
  clearSel() {
    this.selected.set(new Set());
  }
  selectedIdsPublic() {
    return this.selectedIds();
  }
  private selectedIds() {
    const sel = this.selected();
    return this.visible().filter((it) => sel.has(it.id)).map((it) => it.id);
  }

  // ---------------------------------------------------------------- remove / delete / copy
  remove(ids: number[]) {
    if (!ids.length) return;
    this.excluded.update((s) => new Set([...s, ...ids]));
    this.selected.update((s) => {
      const n = new Set(s);
      ids.forEach((id) => n.delete(id));
      return n;
    });
    this.fixViewer();
    this.toast('info', this.t('Removed {n} from results', { n: ids.length }), {
      label: this.t('Undo'),
      run: () =>
        this.excluded.update((s) => {
          const n = new Set(s);
          ids.forEach((id) => n.delete(id));
          return n;
        }),
    });
  }
  removeSelected() {
    this.remove(this.selectedIds());
  }
  restoreRemoved() {
    this.excluded.set(new Set());
  }

  askDelete(ids: number[]) {
    if (ids.length) this.confirm.set({ ids });
  }
  deleteSelected() {
    this.askDelete(this.selectedIds());
  }

  async confirmDelete() {
    const c = this.confirm();
    if (!c) return;
    this.deleting.set(true);
    try {
      const r = await this.api.delete(c.ids);
      const gone = new Set(r.deleted);
      this.items.update((list) => list.filter((it) => !gone.has(it.id)));
      this.selected.update((s) => new Set([...s].filter((id) => !gone.has(id))));
      this.fixViewer();
      if (r.deleted.length) await this.loadLibrary();
      if (r.deleted.length) this.toast('ok', this.t('Moved {n} photo(s) to the {trash}', { n: r.deleted.length, trash: this.trash() }));
      if (r.failed.length) this.toast('err', this.t('{n} photo(s) could not be deleted', { n: r.failed.length }), undefined, 7000);
    } catch (e) {
      this.fail(e);
    } finally {
      this.deleting.set(false);
      this.confirm.set(null);
    }
  }

  async copy(target: 'matched' | 'pick') {
    const ids = this.visible().map((it) => it.id);
    if (!ids.length || this.copying()) return;
    this.copying.set(true);
    try {
      const r = await this.api.copy(ids, target);
      if (!r.cancelled && r.dest) {
        const dest = r.dest;
        this.toast('ok', `${this.t('Copied {n} photos', { n: r.count ?? 0 })} → ${dest}`, {
          label: this.t('Open folder'),
          run: () => this.api.openDir(dest),
        }, 9000);
      }
    } catch (e) {
      this.fail(e);
    } finally {
      this.copying.set(false);
    }
  }

  reveal(it: Photo) {
    this.api.reveal(it.id).catch((e) => this.fail(e));
  }

  cardAction(ev: Event, kind: 'remove' | 'delete' | 'reveal' | 'fav' | 'cat', it: Photo) {
    ev.stopPropagation();
    if (kind === 'remove') this.remove([it.id]);
    else if (kind === 'delete') this.askDelete([it.id]);
    else if (kind === 'fav') this.toggleFav(it);
    else if (kind === 'cat') this.openCatPicker([it.id]);
    else this.reveal(it);
  }

  // ---------------------------------------------------------------- viewer
  private fixViewer() {
    const i = this.viewer();
    if (i === null) return;
    const n = this.viewerList().length;
    this.viewer.set(n ? Math.min(i, n - 1) : null);
  }
  step(d: number) {
    const i = this.viewer();
    const n = this.viewerList().length;
    if (i === null || !n) return;
    this.viewer.set((i + d + n) % n);
  }

  // ---------------------------------------------------------------- keyboard
  onKey(ev: KeyboardEvent) {
    const tag = (ev.target as HTMLElement)?.tagName;
    if (tag === 'INPUT' || tag === 'TEXTAREA') return;
    if (this.camera()) {
      if (ev.key === 'Escape') this.closeCamera();
      else if ((ev.key === ' ' || ev.key === 'Enter') && this.camera()?.phase === 'live') { ev.preventDefault(); this.capture(); }
      return;
    }
    if (this.recentOpen()) {
      if (ev.key === 'Escape') this.recentOpen.set(false);
      return;
    }
    if (this.addMenu() && ev.key === 'Escape') return this.addMenu.set(false);
    if (this.catPicker() || this.nameDialog() || this.catDelete()) {
      if (ev.key === 'Escape') {
        this.catPicker.set(null);
        this.nameDialog.set(null);
        this.catDelete.set(null);
      }
      return;
    }
    if (this.confirm()) {
      if (ev.key === 'Escape') this.confirm.set(null);
      if (ev.key === 'Enter') this.confirmDelete();
      return;
    }
    const cur = this.current();
    if (cur) {
      if (ev.key === 'Escape') this.viewer.set(null);
      else if (ev.key === 'ArrowRight') this.step(1);
      else if (ev.key === 'ArrowLeft') this.step(-1);
      else if (ev.key === 'Delete') this.askDelete([cur.id]);
      else if (ev.key.toLowerCase() === 'r' && this.page() === 'search') this.remove([cur.id]);
      else if (ev.key.toLowerCase() === 'f') this.toggleFav(cur);
      else return;
      ev.preventDefault();
      return;
    }
    if (this.page() !== 'search') return;
    if (ev.key === 'Escape' && this.selCount()) this.clearSel();
    else if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 'a' && this.visible().length) this.selectAll();
    else if (ev.key === 'Delete' && this.selCount()) this.deleteSelected();
    else return;
    ev.preventDefault();
  }

  // ---------------------------------------------------------------- prefs
  cycleTheme() {
    this.theme.update((t) => (t === 'auto' ? 'light' : t === 'light' ? 'dark' : 'auto'));
  }
  themeIcon() {
    const t = this.theme();
    return t === 'auto' ? 'auto' : t === 'light' ? 'sun' : 'moon';
  }
}
