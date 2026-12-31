import { Component, computed, effect, ElementRef, inject, OnDestroy, OnInit, signal, viewChild } from '@angular/core';
import { NgTemplateOutlet } from '@angular/common';
import { Api, Category, Found, Group, Item, Library, Options, People, Person, Photo, Question, Questions, RecentFace, Sel, Status, Update } from './api';
import { DupsPage } from './dups-page';
import { PeoplePage } from './people-page';
import { PrivacyPage } from './privacy-page';
import { EventPage } from './event-page';
import { ReportDialog } from './report-dialog';
import { Slideshow } from './slideshow';
import { Icon } from './icon';
import { Lang, locale, translate } from './i18n';

type Density = 's' | 'm' | 'l';
type Theme = 'auto' | 'light' | 'dark';
export type Page = 'search' | 'people' | 'favorites' | 'categories' | 'duplicates' | 'event' | 'settings' | 'privacy' | 'about';
const PAGES: Page[] = ['search', 'people', 'favorites', 'categories', 'duplicates', 'event', 'settings', 'privacy', 'about'];
type Sort = 'score' | 'new' | 'old';

/** The "type a name" dialog is shared by categories and people. */
interface NameDialog {
  mode: 'create' | 'rename' | 'person' | 'found' | 'renamePerson';
  id?: string;
  value: string;
}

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
  imports: [Icon, NgTemplateOutlet, PeoplePage, DupsPage, EventPage, PrivacyPage, ReportDialog, Slideshow],
  templateUrl: './app.html',
  host: {
    '(window:keydown)': 'onKey($event)',
    '(window:dragover)': 'onDragOver($event)',
    '(window:dragleave)': 'onDragLeave($event)',
    '(window:drop)': 'onDrop($event)',
    '(document:click)': 'addMenu.set(null); exportMenu.set(false)',
    '(window:resize)': 'addMenu.set(null)',
    '(window:hashchange)': 'readHash()',
    '(window:pagehide)': 'api.bye()',
  },
})
export class App implements OnInit, OnDestroy {
  readonly api = inject(Api);
  readonly self = this;

  // ---------------------------------------------------------------- preferences
  readonly lang = signal<Lang>(load('lang', (['fr', 'ar'] as Lang[]).find((l) => navigator.language?.toLowerCase().startsWith(l)) ?? 'en'));
  readonly theme = signal<Theme>(load('theme', 'auto'));
  readonly density = signal<Density>(load('density', 'm'));
  readonly threshold = signal<number>(load('threshold', 0.4));

  // ---------------------------------------------------------------- pages
  readonly page = signal<Page>('search');
  /** open category (Categories page) or group of photos (People page) */
  readonly openCat = signal<string | null>(null);

  // ---------------------------------------------------------------- server state
  readonly lib = signal<Library>({ items: {}, favorites: [], categories: [] });
  readonly appVersion = signal('');
  readonly mac = signal(false);
  /** people of the current search */
  readonly groups = signal<Group[]>([]);
  /** people saved by name */
  readonly saved = signal<Person[]>([]);
  readonly folders = signal<string[]>([]);
  readonly videos = signal(true);
  readonly folderInput = signal('');
  readonly editingPath = signal(false);
  readonly recursive = signal(true);
  readonly trashName = signal('Recycle Bin');
  readonly dialogsOk = signal(true);
  readonly status = signal<Status>({ phase: 'idle', version: 0, busy: null, update: { auto: false, available: null, url: null, checked: 0 }, watch: { on: true, active: false, todo: 0, processed: 0 }, people: { phase: 'idle', version: 0 }, dups: { phase: 'idle', version: 0 } });
  readonly items = signal<Item[]>([]);
  /** first launch: step of the welcome screen (1 face, 2 folder, 3 search), or null */
  readonly welcome = signal<1 | 2 | 3 | null>(null);
  /** saved people of the search whose faces are all shown */
  readonly allFaces = signal<Set<string>>(new Set());
  /** photos shown by the People / Duplicates pages, for the viewer */
  readonly pageList = signal<Photo[]>([]);
  /** changes whenever photos were deleted, so pages can refresh */
  readonly deletions = signal(0);

  // ---------------------------------------------------------------- sort & dates
  readonly sort = signal<Sort>('score');
  /** 'all', 'custom' or a year */
  readonly period = signal<string>('all');
  readonly from = signal('');
  readonly to = signal('');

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
  readonly nameDialog = signal<NameDialog | null>(null);
  readonly personDelete = signal<Person | null>(null);
  /** choose a saved person for this search group */
  readonly personPicker = signal<string | null>(null);
  readonly slideshow = signal<{ photos: Photo[]; start: number } | null>(null);
  readonly exporting = signal(false);
  readonly exportMenu = signal(false);
  readonly videoFailed = signal(false);
  readonly catDelete = signal<Category | null>(null);
  readonly reportOpen = signal(false);
  /** "Erase all face data": the question, the work, how many times it was done, and what may be left */
  readonly eraseAsk = signal(false);
  readonly erasing = signal(false);
  readonly erased = signal(0);
  readonly eraseLeft = signal<string[]>([]);
  /** search group whose + menu is open */
  readonly addMenu = signal<string | null>(null);
  /** search group that new faces go to */
  readonly addTo = signal('');
  readonly menuPos = signal({ top: 0, left: 0 });
  readonly recentOpen = signal(false);
  readonly recentList = signal<RecentFace[]>([]);
  readonly camera = signal<CameraState | null>(null);
  private readonly video = viewChild<ElementRef<HTMLVideoElement>>('camVideo');
  private readonly player = viewChild<ElementRef<HTMLVideoElement>>('player');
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
  readonly scanning = computed(() => this.status().busy === 'search');
  /** another job (people, duplicates) is using the engine */
  readonly otherBusy = computed(() => !!this.status().busy && !this.scanning());
  readonly hasSearched = computed(() => this.status().phase !== 'idle');
  /** results that match, before the date filter */
  private readonly matching = computed(() => {
    const thr = this.threshold();
    const ex = this.excluded();
    return this.items().filter((it) => it.score >= thr && it.avoid < thr && !ex.has(it.id));
  });
  readonly years = computed(() => {
    const n = new Map<number, number>();
    for (const it of this.matching()) {
      if (it.taken) n.set(new Date(it.taken * 1000).getFullYear(), (n.get(new Date(it.taken * 1000).getFullYear()) ?? 0) + 1);
    }
    return [...n].sort((a, b) => b[0] - a[0]).map(([year, count]) => ({ year: String(year), count }));
  });
  readonly visible = computed(() => {
    let list = this.matching();
    const p = this.period();
    if (p === 'custom') {
      const from = this.from() ? new Date(this.from() + 'T00:00:00').getTime() / 1000 : -Infinity;
      const to = this.to() ? new Date(this.to() + 'T23:59:59').getTime() / 1000 : Infinity;
      list = list.filter((it) => it.taken >= from && it.taken <= to);
    } else if (p !== 'all') {
      list = list.filter((it) => String(new Date(it.taken * 1000).getFullYear()) === p);
    }
    const s = this.sort();
    return s === 'score' ? list : [...list].sort((a, b) => (s === 'new' ? b.taken - a.taken : a.taken - b.taken));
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
  readonly manyFaces = computed(() => this.groups().length > 1 || this.groups().some((g) => g.refs.length > 1));
  readonly checkingUpdate = signal(false);
  readonly updateMsg = signal('');
  readonly updateLater = signal(load('updateLater', ''));
  /** the small notice in the corner: the one-time question, or a new version */
  readonly updateCard = computed(() => {
    const u = this.status().update;
    if (u.available && u.available !== this.updateLater() && this.page() !== 'about') return 'new';
    return u.auto === null && !this.scanning() && !this.welcome() ? 'ask' : null;
  });
  readonly facesReady = computed(() => this.groups().length > 0 && this.groups().every((g) => g.refs.length > 0));
  readonly searchBlocker = computed(() =>
    !this.facesReady()
      ? this.t(this.groups().length > 1 ? 'Add a photo for each person first.' : 'Add a photo of the face first.')
      : !this.folders().length ? this.t('Choose a folder to search.') : '',
  );
  readonly favSet = computed(() => new Set(this.lib().favorites));
  readonly favPhotos = computed(() => this.photosFor(this.lib().favorites));
  readonly category = computed(() => this.lib().categories.find((c) => c.id === this.openCat()) ?? null);
  readonly catPhotos = computed(() => this.photosFor(this.category()?.keys ?? []));
  /** photos the viewer browses through: depends on the page */
  readonly viewerList = computed<Photo[]>(() => {
    const p = this.page();
    return p === 'favorites' ? this.favPhotos() : p === 'categories' ? this.catPhotos()
      : p === 'search' ? this.visible() : this.pageList();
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
    effect(() => {
      save('lang', this.lang());
      this.api.lang = this.lang();
    });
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
      document.documentElement.dir = this.lang() === 'ar' ? 'rtl' : 'ltr';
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
      await this.loadState();
    } catch (e) {
      this.connected.set(false);
    }
    this.schedule(300);
  }

  private async loadState() {
    const s = await this.api.state();
    this.groups.set(s.groups);
    this.saved.set(s.saved);
    this.folders.set(s.folders);
    this.recursive.set(s.recursive);
    this.videos.set(s.videos);
    this.trashName.set(s.trashName);
    this.dialogsOk.set(s.dialogs);
    this.appVersion.set(s.appVersion);
    this.mac.set(s.platform === 'darwin');
    this.status.set(s);
    if (!s.welcomed) this.welcome.set(1);
    await this.loadLibrary();
    if (s.phase !== 'idle') await this.fetchResults();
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
    this.schedule(this.status().busy ? 500 : this.status().watch.active ? 3000 : 15000);
  }

  /** A job was just started: follow it closely. */
  follow(s: Status) {
    this.status.set(s);
    this.schedule(200);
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
    const page: Page = PAGES.includes(p as Page) ? (p as Page) : 'search';
    if (page !== this.page() || (cat ?? null) !== this.openCat()) this.viewer.set(null);
    this.page.set(page);
    this.openCat.set(page === 'categories' || page === 'people' ? (cat ?? null) : null);
    this.addMenu.set(null);
    this.exportMenu.set(false);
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

  nameTitle(d: NameDialog) {
    return this.t({ create: 'New category', rename: 'Rename category', person: 'Save this person', found: 'Who is this?',
      renamePerson: 'Rename this person' }[d.mode]);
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
      } else if (d.mode === 'rename') {
        this.lib.set(await this.api.renameCategory(d.id!, name));
        this.nameDialog.set(null);
      } else {
        const r = d.mode === 'renamePerson' ? await this.api.renamePerson(d.id!, name)
          : await this.api.savePerson(name, d.mode === 'person' ? { group: d.id } : { found: d.id });
        this.nameDialog.set(null);
        this.applyPeople(r);
        if (r.groups) this.groups.set(r.groups);
        if (d.mode !== 'renamePerson') this.toast('ok', this.t(r.merged ? 'Photos added to {name}' : '{name} is saved', { name }));
      }
    } catch (e) {
      this.fail(e);
    }
  }

  // ---------------------------------------------------------------- people
  /** people found automatically (People page) */
  readonly found = signal<Found[]>([]);

  readonly questions = signal<Questions>({ items: [], total: 0, undo: false });
  readonly answering = signal(false);

  applyPeople(r: People) {
    this.saved.set(r.saved);
    this.found.set(r.found);
    this.questions.set(r.questions);
  }

  async answer(q: Question, said: 'yes' | 'no' | 'skip') {
    if (this.answering()) return;
    this.answering.set(true);
    try {
      const r = await this.api.answer(q, said);
      this.applyPeople(r);
      if (r.groups) this.groups.set(r.groups);
    } catch (e) {
      this.fail(e);
      await this.loadPeople(); // the question may be out of date
    } finally {
      this.answering.set(false);
    }
  }
  async undoAnswer() {
    try {
      const r = await this.api.undoAnswer();
      this.applyPeople(r);
      if (r.groups) this.groups.set(r.groups);
    } catch (e) {
      this.fail(e);
    }
  }

  async loadPeople() {
    try {
      const r = await this.api.people();
      this.applyPeople(r);
    } catch (e) {
      this.fail(e);
    }
  }

  /** Click on a saved person: search for them right away. */
  async searchPerson(p: Person) {
    if (this.status().busy) return this.toast('info', this.t('A search is already running.'));
    try {
      const r = await this.api.usePerson(p.id);
      this.groups.set(r.groups!);
      this.go('search');
      if (this.folders().length) await this.search();
    } catch (e) {
      this.fail(e);
    }
  }

  async confirmPersonDelete() {
    const p = this.personDelete();
    if (!p) return;
    try {
      const r = await this.api.deletePerson(p.id);
      this.applyPeople(r);
      this.personDelete.set(null);
    } catch (e) {
      this.fail(e);
    }
  }

  async addGroup() {
    try {
      this.groups.set((await this.api.addGroup('with')).groups);
    } catch (e) {
      this.fail(e);
    }
  }
  async removeGroup(g: Group) {
    try {
      this.groups.set((await this.api.deleteGroup(g.id)).groups);
    } catch (e) {
      this.fail(e);
    }
  }
  async clearFaces() {
    this.addMenu.set(null);
    try {
      this.groups.set((await this.api.clearGroups()).groups);
      this.toast('info', this.t('All faces cleared'), { label: this.t('Undo'), run: () => this.restoreFaces() }, 8000);
    } catch (e) {
      this.fail(e);
    }
  }
  private async restoreFaces() {
    try {
      this.groups.set((await this.api.restoreGroups()).groups);
    } catch (e) {
      this.fail(e);
    }
  }
  async setMode(g: Group, mode: Group['mode']) {
    if (g.mode === mode) return;
    try {
      this.groups.set((await this.api.setGroupMode(g.id, mode)).groups);
    } catch (e) {
      this.fail(e);
    }
  }
  async pickPerson(p: Person) {
    const g = this.personPicker();
    if (!g) return;
    try {
      this.groups.set((await this.api.setGroupPerson(g, p.id)).groups);
      this.personPicker.set(null);
    } catch (e) {
      this.fail(e);
    }
  }

  // ---------------------------------------------------------------- slideshow & export
  startSlideshow(list: Photo[], start = 0) {
    const cur = list[start];
    const photos = list.filter((p) => p.exists !== false && !p.video);
    if (!photos.length) return this.toast('info', this.t('There are no photos to show.'));
    this.viewer.set(null);
    this.slideshow.set({ photos, start: Math.max(0, photos.indexOf(cur)) });
  }

  async exportAlbum(format: 'zip' | 'pdf') {
    this.exportMenu.set(false);
    const cat = this.category();
    const list = this.page() === 'favorites' ? this.favPhotos() : this.catPhotos();
    if (!list.length || this.exporting()) return;
    this.exporting.set(true);
    try {
      const r = await this.api.exportAlbum(list.map((p) => p.key), format, cat?.name ?? this.t('Favorites'));
      if (this.api.web) this.toast('ok', this.t('{n} photos downloaded', { n: r.count ?? 0 }));
      else if (!r.cancelled && r.dest) {
        const dir = r.dir!;
        this.toast('ok', `${this.t('Album saved ({n} photos)', { n: r.count ?? 0 })} → ${r.dest}`,
          { label: this.t('Open folder'), run: () => this.api.openDir(dir) }, 9000);
        if (r.skipped) this.toast('info', this.t(format === 'pdf' ? '{n} file(s) left out (videos and missing files can’t go in a PDF).' : '{n} missing file(s) left out.', { n: r.skipped }), undefined, 9000);
      }
    } catch (e) {
      this.fail(e);
    } finally {
      this.exporting.set(false);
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
    this.videoFailed.set(false);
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
    return (n ?? 0).toLocaleString(locale(this.lang()));
  }
  level(score: number): 'strong' | 'good' | 'weak' {
    return score >= 0.55 ? 'strong' : score >= 0.42 ? 'good' : 'weak';
  }
  levelLabel(score: number) {
    const l = this.level(score);
    return this.t(l === 'strong' ? 'Strong match' : l === 'good' ? 'Good match' : 'Possible match');
  }
  photosLabel(n: number) {
    if (this.lang() === 'ar' && n >= 2 && n <= 10) return n === 2 ? 'صورتان' : `${n} صور`;
    return n === 1 ? this.t('1 photo') : this.t('{n} photos', { n: this.num(n) });
  }
  /** last two parts of a folder path */
  shortFolder(path: string) {
    const parts = (path || '').split(/[\\/]/).filter(Boolean);
    return parts.length > 2 ? '…/' + parts.slice(-2).join('/') : path;
  }
  date(sec?: number) {
    return sec ? new Date(sec * 1000).toLocaleDateString(locale(this.lang()), { dateStyle: 'medium' }) : '';
  }
  size(bytes: number) {
    const mb = bytes / 1048576;
    const f = (v: number, d: number) => v.toLocaleString(locale(this.lang()), { maximumFractionDigits: d });
    return mb >= 1024 ? this.t('{n} GB', { n: f(mb / 1024, 1) }) : mb >= 1 ? this.t('{n} MB', { n: f(mb, 1) }) : this.t('{n} KB', { n: f(bytes / 1024, 0) });
  }
  /** 75 -> 1:15 */
  clock(sec?: number | null) {
    const s = Math.floor(sec ?? 0);
    const mm = Math.floor(s / 60) % 60;
    const h = Math.floor(s / 3600);
    return `${h ? h + ':' + String(mm).padStart(2, '0') : mm}:${String(s % 60).padStart(2, '0')}`;
  }
  /** Video moments where the person appears, joined into [start, end] ranges. */
  moments(p: Photo): [number, number][] {
    const gap = Math.max(1, (p.dur ?? 0) / 240) * 1.6;
    const out: [number, number][] = [];
    for (const [t, score] of p.hits ?? []) {
      if (score < this.threshold()) continue;
      const last = out[out.length - 1];
      if (last && t - last[1] <= gap) last[1] = t;
      else out.push([t, t]);
    }
    return out;
  }
  seek(t: number) {
    const v = this.player()?.nativeElement;
    if (!v) return;
    v.currentTime = t;
    v.play().catch(() => {});
  }
  onVideoReady(p: Photo) {
    const v = this.player()?.nativeElement;
    if (v && p.t) v.currentTime = p.t;
  }
  playOutside(p: Photo) {
    this.api.play(p.id).catch((e) => this.fail(e));
  }
  thumbUrl(p: Photo) {
    return this.api.imageUrl(p.id, 'thumb', p.video ? p.t : null);
  }
  /** Centre thumbnails on the matched face. */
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
  fail(e: unknown) {
    const text = e instanceof Error ? e.message : 'Something went wrong';
    this.toast('err', this.t(text), text.startsWith('Unexpected error')
      ? { label: this.t('Report a problem'), run: () => this.reportOpen.set(true) } : undefined, 9000);
  }

  // ---------------------------------------------------------------- step 1: faces
  toggleAddMenu(ev: Event, g: Group) {
    ev.stopPropagation();
    const open = this.addMenu() !== g.id;
    if (open) {
      // the menu floats above everything (the sidebar would cut it off), placed under the + button
      const r = (ev.currentTarget as HTMLElement).getBoundingClientRect();
      const left = this.lang() === 'ar' ? r.right - 268 : r.left;
      this.menuPos.set({
        top: Math.max(8, Math.min(r.bottom + 8, window.innerHeight - 260)),
        left: Math.max(8, Math.min(left, window.innerWidth - 284)),
      });
      this.addTo.set(g.id);
      this.loadRecent();
    }
    this.addMenu.set(open ? g.id : null);
  }

  addFrom(source: 'device' | 'camera' | 'recent' | 'people') {
    this.addMenu.set(null);
    if (source === 'device') this.pickRefs();
    else if (source === 'camera') this.openCamera();
    else if (source === 'people') this.personPicker.set(this.addTo());
    else {
      this.recentOpen.set(true);
      this.loadRecent();
    }
  }

  /** where dropped / picked photos go: the person chosen last, else the first one without a photo */
  private target() {
    const gs = this.groups();
    return gs.find((g) => g.id === this.addTo())?.id ?? (gs.find((g) => !g.refs.length) ?? gs[0])?.id ?? '';
  }

  // ----- recent faces
  async loadRecent() {
    try {
      this.recentList.set((await this.api.recent(this.target())).recent);
    } catch {
      /* keep the previous list */
    }
  }

  async useRecent(r: RecentFace) {
    if (r.used) return;
    try {
      const res = await this.api.useRecent(r.id, this.target());
      this.groups.set(res.groups);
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
      this.recentList.set((await this.api.forgetRecent(r.id, this.target())).recent);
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
    const rtf = new Intl.RelativeTimeFormat(locale(this.lang()), { numeric: 'auto' });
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
          ? this.mac() ? this.t('Camera access was refused. Click “Allow” when the window asks, and check that your browser can use the camera (System Settings › Privacy & Security › Camera).')
          : this.t('Camera access was refused. Click “Allow” when the window asks, and check that Windows lets apps use the camera (Settings › Privacy › Camera).')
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
    const stamp = new Date().toLocaleString(locale(this.lang()), { dateStyle: 'short', timeStyle: 'short' });
    try {
      const r = await this.api.uploadRef(this.shotBlob, `${this.t('Camera photo')} ${stamp}.jpg`, this.target());
      this.groups.set(r.groups);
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
    if (!this.dialogsOk() || this.api.web) return document.getElementById('ref-file')?.click();
    this.addingRef.set(true);
    try {
      this.applyRefs(await this.api.pickRefs(this.target()));
    } catch (e) {
      this.fail(e);
    } finally {
      this.addingRef.set(false);
    }
  }

  async uploadRefs(files: FileList | File[] | null) {
    const list = Array.from(files ?? []).filter((f) => f.type.startsWith('image/') || /\.(heic|heif)$/i.test(f.name));
    if (!list.length) return;
    this.addingRef.set(true);
    const noFace: string[] = [];
    try {
      for (const f of list) {
        const r = await this.api.uploadRef(f, f.name, this.target());
        this.groups.set(r.groups);
        noFace.push(...r.noFace);
      }
      if (noFace.length) this.toast('err', this.t('No face found in: {names}', { names: noFace.join(', ') }), undefined, 7000);
    } catch (e) {
      this.fail(e);
    } finally {
      this.addingRef.set(false);
    }
  }

  private applyRefs(r: { groups: Group[]; noFace: string[] }) {
    this.groups.set(r.groups);
    if (r.noFace.length) this.toast('err', this.t('No face found in: {names}', { names: r.noFace.join(', ') }), undefined, 7000);
  }

  async removeRef(id: string) {
    try {
      this.groups.set((await this.api.deleteRef(id)).groups);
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
      this.folders.set((await this.api.pickFolder()).folders);
    } catch (e) {
      this.fail(e);
    }
  }

  /** web version */
  async pickPhotos() {
    try {
      this.folders.set((await this.api.pickPhotos()).folders);
    } catch (e) {
      this.fail(e);
    }
  }
  /** web version: search the sample paintings for Van Gogh */
  async trySamples() {
    if (this.addingRef() || this.status().busy) return;
    this.addingRef.set(true);
    try {
      const r = await this.api.useSamples();
      this.groups.set(r.groups);
      this.folders.set(r.folders);
      await this.search();
    } catch (e) {
      this.fail(e);
    } finally {
      this.addingRef.set(false);
    }
  }

  async applyFolder() {
    const v = this.folderInput().trim();
    if (!v) return;
    try {
      this.folders.set((await this.api.addFolder(v)).folders);
      this.folderInput.set('');
      this.editingPath.set(false);
    } catch (e) {
      this.fail(e);
    }
  }

  async removeFolder(f: string) {
    try {
      this.folders.set((await this.api.removeFolder(f)).folders);
    } catch (e) {
      this.fail(e);
    }
  }
  baseName(f: string) {
    return f.split(/[\\/]/).filter(Boolean).pop() || f;
  }
  setOption(o: Options) {
    if (o.recursive !== undefined) this.recursive.set(o.recursive);
    if (o.videos !== undefined) this.videos.set(o.videos);
    if (o.watch !== undefined) this.status.update((s) => ({ ...s, watch: { ...s.watch, on: !!o.watch, active: !!o.watch && s.watch.active } }));
    this.api.setOptions(o).catch((e) => this.fail(e));
  }

  // ---------------------------------------------------------------- privacy
  async eraseFaces() {
    if (this.erasing()) return;
    this.erasing.set(true);
    try {
      const { left } = await this.api.eraseFaces();
      this.eraseLeft.set(left);
      this.items.set([]);
      this.excluded.set(new Set());
      this.selected.set(new Set());
      this.recentList.set([]);
      await this.loadState();
      this.applyPeople(await this.api.people());
      this.erased.update((n) => n + 1);
      if (!left.length) this.toast('ok', this.t('All face data is erased.'), undefined, 7000);
    } catch (e) {
      this.fail(e);
    } finally {
      this.erasing.set(false);
      this.eraseAsk.set(false);
    }
  }

  // ---------------------------------------------------------------- welcome screen
  closeWelcome(search = false) {
    this.welcome.set(null);
    this.setOption({ welcomed: true });
    if (search) {
      this.go('search');
      this.search();
    }
  }
  toggleFaces(id: string) {
    this.allFaces.update((s) => {
      const n = new Set(s);
      if (!n.delete(id)) n.add(id);
      return n;
    });
  }
  shownRefs(g: Group) {
    return g.person && !this.allFaces().has(g.id) && g.refs.length > 8 ? g.refs.slice(0, 7) : g.refs;
  }

  // ---------------------------------------------------------------- new versions
  private setUpdate(update: Update) {
    this.status.update((s) => ({ ...s, update }));
  }
  async setAutoUpdate(on: boolean) {
    try {
      this.setUpdate(await this.api.setAutoUpdate(on));
    } catch (e) {
      this.fail(e);
    }
  }
  async checkUpdate() {
    this.checkingUpdate.set(true);
    this.updateMsg.set('');
    try {
      const u = await this.api.checkUpdate();
      this.setUpdate(u);
      if (!u.available) this.updateMsg.set('You have the latest version.');
    } catch (e) {
      this.fail(e);
    } finally {
      this.checkingUpdate.set(false);
    }
  }
  laterUpdate(v: string) {
    this.updateLater.set(v);
    save('updateLater', v);
  }

  // ---------------------------------------------------------------- step 3: search
  async search() {
    if (this.searchBlocker() || this.status().busy) return;
    try {
      this.excluded.set(new Set());
      this.selected.set(new Set());
      this.shownCount.set(PAGE);
      const s = await this.api.search();
      this.items.set([]);
      this.period.set('all');
      this.follow(s);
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

  setPeriod(v: string) {
    this.period.set(v);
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
      this.openPhoto(index);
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
    if (ids.length && !this.api.web) this.confirm.set({ ids });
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
      this.pageList.update((list) => list.filter((p) => !gone.has(p.id)));
      this.fixViewer();
      if (r.deleted.length) await this.loadLibrary();
      if (r.deleted.length) this.deletions.update((n) => n + 1);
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
    const sel = this.api.web ? this.selectedIds() : [];
    const ids = sel.length ? sel : this.visible().map((it) => it.id);
    if (!ids.length || this.copying()) return;
    this.copying.set(true);
    try {
      const r = await this.api.copy(ids, target);
      if (this.api.web) this.toast('ok', this.t('{n} photos downloaded', { n: r.count ?? 0 }));
      else if (!r.cancelled && r.dest) {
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
    this.videoFailed.set(false);
    this.viewer.set((i + d + n) % n);
  }

  // ---------------------------------------------------------------- keyboard
  onKey(ev: KeyboardEvent) {
    const tag = (ev.target as HTMLElement)?.tagName;
    if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
    if (this.slideshow()) return; // has its own keys
    if (this.camera()) {
      if (ev.key === 'Escape') this.closeCamera();
      else if ((ev.key === ' ' || ev.key === 'Enter') && this.camera()?.phase === 'live') { ev.preventDefault(); this.capture(); }
      return;
    }
    if (this.recentOpen()) {
      if (ev.key === 'Escape') this.recentOpen.set(false);
      return;
    }
    if (this.welcome() || this.reportOpen()) return;
    if (this.eraseAsk()) {
      if (ev.key === 'Escape' && !this.erasing()) this.eraseAsk.set(false);
      return;
    }
    if (this.addMenu() && ev.key === 'Escape') return this.addMenu.set(null);
    if (this.catPicker() || this.nameDialog() || this.catDelete() || this.personDelete() || this.personPicker()) {
      if (ev.key === 'Escape') {
        this.catPicker.set(null);
        this.nameDialog.set(null);
        this.catDelete.set(null);
        this.personDelete.set(null);
        this.personPicker.set(null);
      }
      return;
    }
    if (this.confirm()) {
      if (ev.key === 'Escape') this.confirm.set(null);
      if (ev.key === 'Enter') this.confirmDelete();
      return;
    }
    const del = ev.key === 'Delete' || (this.mac() && ev.key === 'Backspace'); // the ⌫ key of a Mac
    const cur = this.current();
    if (cur) {
      if (tag === 'VIDEO' && ev.key !== 'Escape') return; // the player's own keys
      if (ev.key === 'Escape') this.viewer.set(null);
      else if (ev.key === 'ArrowRight') this.step(1);
      else if (ev.key === 'ArrowLeft') this.step(-1);
      else if (del) this.askDelete([cur.id]);
      else if (ev.key.toLowerCase() === 'r' && this.page() === 'search') this.remove([cur.id]);
      else if (ev.key.toLowerCase() === 'f') this.toggleFav(cur);
      else return;
      ev.preventDefault();
      return;
    }
    if (this.page() !== 'search') return;
    if (ev.key === 'Escape' && this.selCount()) this.clearSel();
    else if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 'a' && this.visible().length) this.selectAll();
    else if (del && this.selCount()) this.deleteSelected();
    else return;
    ev.preventDefault();
  }

  // ---------------------------------------------------------------- prefs
  readonly langs: [Lang, string][] = [['en', 'English'], ['fr', 'Français'], ['ar', 'العربية']];
  readonly themes: [Theme, string][] = [['auto', 'Auto'], ['light', 'Light'], ['dark', 'Dark']];
  openRecent() {
    this.addTo.set('');
    this.recentOpen.set(true);
    this.loadRecent();
  }
  cycleTheme() {
    this.theme.update((t) => (t === 'auto' ? 'light' : t === 'light' ? 'dark' : 'auto'));
  }
  themeIcon() {
    const t = this.theme();
    return t === 'auto' ? 'auto' : t === 'light' ? 'sun' : 'moon';
  }
}
