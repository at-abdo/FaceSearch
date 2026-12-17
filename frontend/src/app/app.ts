import { Component, computed, effect, inject, OnDestroy, OnInit, signal } from '@angular/core';
import { Api, Item, Ref, Status } from './api';
import { Icon } from './icon';
import { Lang, translate } from './i18n';

type Density = 's' | 'm' | 'l';
type Theme = 'auto' | 'light' | 'dark';

interface Toast {
  id: number;
  kind: 'ok' | 'err' | 'info';
  text: string;
  action?: { label: string; run: () => void };
}

const PAGE = 240;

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
  imports: [Icon],
  templateUrl: './app.html',
  host: {
    '(window:keydown)': 'onKey($event)',
    '(window:dragover)': 'onDragOver($event)',
    '(window:dragleave)': 'onDragLeave($event)',
    '(window:drop)': 'onDrop($event)',
  },
})
export class App implements OnInit, OnDestroy {
  protected readonly api = inject(Api);

  // ---------------------------------------------------------------- preferences
  readonly lang = signal<Lang>(load('lang', navigator.language?.toLowerCase().startsWith('fr') ? 'fr' : 'en'));
  readonly theme = signal<Theme>(load('theme', 'auto'));
  readonly density = signal<Density>(load('density', 'm'));
  readonly threshold = signal<number>(load('threshold', 0.4));

  // ---------------------------------------------------------------- server state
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
  readonly current = computed(() => {
    const i = this.viewer();
    return i === null ? null : (this.visible()[i] ?? null);
  });
  readonly confirmItems = computed(() => {
    const c = this.confirm();
    if (!c) return [];
    const byId = new Map(this.items().map((it) => [it.id, it]));
    return c.ids.map((id) => byId.get(id)).filter((x): x is Item => !!x);
  });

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
  }

  // ---------------------------------------------------------------- lifecycle
  async ngOnInit() {
    try {
      const s = await this.api.state();
      this.refs.set(s.refs);
      this.folder.set(s.folder);
      this.folderInput.set(s.folder);
      this.recursive.set(s.recursive);
      this.trashName.set(s.trashName);
      this.dialogsOk.set(s.dialogs);
      this.status.set(s);
      if (s.phase !== 'idle') await this.fetchResults();
    } catch (e) {
      this.connected.set(false);
    }
    this.schedule(300);
  }

  ngOnDestroy() {
    clearTimeout(this.timer);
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
  facePos(it: Item) {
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

  reveal(it: Item) {
    this.api.reveal(it.id).catch((e) => this.fail(e));
  }

  cardAction(ev: Event, kind: 'remove' | 'delete' | 'reveal', it: Item) {
    ev.stopPropagation();
    if (kind === 'remove') this.remove([it.id]);
    else if (kind === 'delete') this.askDelete([it.id]);
    else this.reveal(it);
  }

  // ---------------------------------------------------------------- viewer
  private fixViewer() {
    const i = this.viewer();
    if (i === null) return;
    const n = this.visible().length;
    this.viewer.set(n ? Math.min(i, n - 1) : null);
  }
  step(d: number) {
    const i = this.viewer();
    const n = this.visible().length;
    if (i === null || !n) return;
    this.viewer.set((i + d + n) % n);
  }

  // ---------------------------------------------------------------- keyboard
  onKey(ev: KeyboardEvent) {
    const tag = (ev.target as HTMLElement)?.tagName;
    if (tag === 'INPUT' || tag === 'TEXTAREA') return;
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
      else if (ev.key.toLowerCase() === 'r') this.remove([cur.id]);
      else return;
      ev.preventDefault();
      return;
    }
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
