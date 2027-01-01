import { Injectable, signal } from '@angular/core';

export interface Ref {
  id: string;
  name: string;
}

/** One person of the current search: must be in the photo ("with") or must not be ("without"). */
export interface Group {
  id: string;
  mode: 'with' | 'without';
  person: { id: string; name: string } | null;
  refs: Ref[];
}

/** A person saved by name. */
export interface Person {
  id: string;
  name: string;
  /** ids of the saved faces */
  samples: string[];
}

/** Someone found automatically in the folders. */
export interface Found {
  id: string;
  /** number of photos */
  count: number;
  person: { id: string; name: string } | null;
  faces: { id: number; box: number[] }[];
}

/** "Is this the same person?" Either a saved person (person) or another group (left), compared with `right`. */
export interface Question {
  a: string;
  b: string;
  person: { id: string; name: string; samples: string[] } | null;
  left: QuestionSide | null;
  right: QuestionSide;
}
export interface QuestionSide {
  /** number of photos */
  count: number;
  faces: { id: number; box: number[] }[];
}
export interface Questions {
  items: Question[];
  total: number;
  /** the last answer can be taken back */
  undo: boolean;
}

export interface People {
  saved: Person[];
  found: Found[];
  questions: Questions;
  groups?: Group[];
  id?: string;
  merged?: boolean;
}

export interface DupPhoto extends Photo {
  size: number;
}
export interface DupGroup {
  kind: 'exact' | 'similar';
  /** best copy first */
  photos: DupPhoto[];
}

export interface RecentFace {
  id: string;
  name: string;
  /** seconds since 1970 */
  time: number;
  /** already in the current search */
  used: boolean;
}

/** What the photo viewer and grids show (a search result, a saved photo...). */
export interface Photo {
  id: number;
  /** stable id of the file (for favorites / categories) */
  key: string;
  name: string;
  folder: string;
  /** Face box, as fractions of the image: x, y, w, h */
  box: number[];
  score?: number;
  faces?: number;
  exists?: boolean;
  /** seconds since 1970 */
  taken?: number;
  w?: number;
  h?: number;
  video?: boolean;
  /** video: length, best moment, and [moment, score] pairs (seconds) */
  dur?: number;
  t?: number | null;
  hits?: [number, number][];
  /** one box per person searched */
  boxes?: number[][];
}

export interface Item extends Photo {
  score: number;
  /** likeness with the people who must NOT be in the photo */
  avoid: number;
  taken: number;
}

/** A photo saved in favorites or a category (folder = full path). */
export interface LibItem extends Photo {
  added: number;
  exists: boolean;
}

export interface Category {
  id: string;
  name: string;
  created: number;
  keys: string[];
}

export interface Library {
  items: Record<string, LibItem>;
  favorites: string[];
  categories: Category[];
  /** set when a category was just created */
  id?: string;
  /** how many photos were added to a category */
  added?: number;
}

export type Phase = 'idle' | 'listing' | 'scanning' | 'grouping' | 'done' | 'error';

export interface Job {
  phase: Phase;
  total?: number;
  todo?: number;
  processed?: number;
  cached?: number;
  rate?: number;
  eta?: number;
  stopped?: boolean;
  error?: string;
  /** 0..1 while grouping */
  progress?: number;
  version: number;
}

/** New versions. auto: null until the user has answered the question. */
export interface Update {
  auto: boolean | null;
  available: string | null;
  url: string | null;
  checked: number;
}

/** The search job, plus the two other ones. Only one runs at a time (busy). */
export interface Status extends Job {
  busy: 'search' | 'people' | 'dups' | null;
  update: Update;
  /** new photos read in the background */
  watch: { on: boolean; active: boolean; todo: number; processed: number };
  people: Job;
  dups: Job;
  /** guests can reach their photos over the internet */
  event?: boolean;
}

/** Event photos for guests (events.py). */
export interface EventInfo {
  on: boolean;
  /** false: a test, on this computer only */
  online: boolean;
  name: string;
  folder: string;
  hours: number;
  /** how alike a face and the selfie must be, and its normal value */
  match: number;
  normal: number;
  /** the smallest face that counts (part of the photo's width), and the possible values */
  face: number;
  faces: number[];
  ends: number;
  link: string | null;
  /** page where the photographer allows the public address */
  approve: string | null;
  error: string | null;
  tailscale: boolean;
  photos: number;
  todo: number;
  videos: number;
  videosTodo: number;
  now: number;
  guests: number;
  selfies: number;
  downloads: number;
}

/** What the photographer sees of an open event. There is no selfie: it is never kept. */
export interface EventResults {
  photos: { id: number; name: string; faces: number; guests: number; video: boolean }[];
  names: Record<number, string>;
  /** face: null if they are in no photo */
  guests: { n: number; came: number; face: number | null; photos: number[] }[];
  refused: Partial<Record<'noface' | 'many' | 'small' | 'picture', number>>;
}

export interface AppState extends Status {
  groups: Group[];
  folders: string[];
  recursive: boolean;
  videos: boolean;
  heic: boolean;
  saved: Person[];
  trashName: string;
  dialogs: boolean;
  platform: string;
  appVersion: string;
  /** false the very first time */
  welcomed: boolean;
}

/** What is stored on this computer: numbers for the Privacy page. */
export interface Privacy {
  recent: number;
  people: number;
  faces: number;
  answers: number;
  folders: number;
  size: number;
  library: number;
  categories: number;
}

export interface Options {
  recursive?: boolean;
  videos?: boolean;
  watch?: boolean;
  welcomed?: boolean;
}

export interface RefsResult {
  groups: Group[];
  added: string[];
  noFace: string[];
}

/** Photos to act on: search-result ids and/or saved-photo keys. */
export interface Sel {
  ids?: number[];
  keys?: string[];
}

/** Talks to the local Python server (127.0.0.1 only, token protected). */
@Injectable({ providedIn: 'root' })
export class Api {
  /** language of the native file dialogs */
  lang = 'en';
  readonly token = new URLSearchParams(location.search).get('t') ?? '';
  /** true in the web version (see src/web), which can't use the folders of the computer */
  readonly web: boolean = false;
  /** web version: percent of the face models downloaded, or null */
  readonly loading = signal<number | null>(null);

  private async req<T>(method: string, path: string, body?: unknown, headers: Record<string, string> = {}): Promise<T> {
    const raw = body instanceof Blob;
    const res = await fetch('/api/' + path, {
      method,
      headers: {
        'X-Token': this.token,
        'X-Lang': this.lang,
        ...(body !== undefined && !raw ? { 'Content-Type': 'application/json' } : {}),
        ...headers,
      },
      body: body === undefined ? undefined : raw ? (body as Blob) : JSON.stringify(body),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || `Error ${res.status}`);
    return data as T;
  }

  state() { return this.req<AppState>('GET', 'state'); }
  status() { return this.req<Status>('GET', 'status'); }
  results() { return this.req<{ version: number; items: Item[] }>('GET', 'results'); }
  event() { return this.req<EventInfo>('GET', 'event'); }
  pickEventFolder() { return this.req<{ folder: string | null }>('POST', 'event/folder'); }
  startEvent(e: { name: string; folder: string; hours: number; online: boolean }) { return this.req<EventInfo>('POST', 'event/start', e); }
  tuneEvent(match: number, face: number) { return this.req<EventInfo>('POST', 'event/tune', { match, face }); }
  stopEvent() { return this.req<EventInfo>('POST', 'event/stop'); }
  eventResults() { return this.req<EventResults>('GET', 'event/results'); }
  eventPhotoUrl(id: number, size: 'thumb' | 'full' = 'thumb') { return `/api/event/photo/${id}?size=${size}&t=${this.token}`; }
  /** face: number of the photo it is cut from */
  eventFaceUrl(n: number, face: number) { return `/api/event/face/${n}?from=${face}&t=${this.token}`; }
  renewEvent() { return this.req<EventInfo>('POST', 'event/renew'); }
  privacy() { return this.req<Privacy>('GET', 'privacy'); }
  /** left: folders where some face data may remain */
  eraseFaces() { return this.req<{ left: string[] }>('POST', 'privacy/erase'); }
  openData() { return this.req<{ ok: boolean }>('POST', 'privacy/open'); }
  report() { return this.req<{ text: string }>('GET', 'report'); }
  windowError(message: string, stack: string) { return this.req<{ ok: boolean }>('POST', 'report', { message, stack }); }
  /** the window is closing (sent even while the page goes away) */
  bye() { navigator.sendBeacon(`/api/bye?t=${this.token}`); }
  ping() { return this.req<{ ok: boolean }>('POST', 'ping'); }

  pickRefs(g: string) { return this.req<RefsResult>('POST', `refs/pick?g=${g}`); }
  uploadRef(blob: Blob, name: string, g: string) {
    return this.req<RefsResult>('POST', `refs/upload?g=${g}`, blob, { 'X-Filename': encodeURIComponent(name) });
  }
  deleteRef(id: string) { return this.req<{ groups: Group[] }>('POST', `refs/${id}/delete`); }
  refFaceUrl(id: string) { return `/api/refs/${id}/face?t=${this.token}`; }

  addGroup(mode: Group['mode']) { return this.req<{ groups: Group[] }>('POST', 'groups', { mode }); }
  deleteGroup(id: string) { return this.req<{ groups: Group[] }>('POST', `groups/${id}/delete`); }
  clearGroups() { return this.req<{ groups: Group[] }>('POST', 'groups/clear'); }
  restoreGroups() { return this.req<{ groups: Group[] }>('POST', 'groups/restore'); }
  setGroupMode(id: string, mode: Group['mode']) { return this.req<{ groups: Group[] }>('POST', `groups/${id}/mode`, { mode }); }
  setGroupPerson(id: string, person: string) { return this.req<{ groups: Group[] }>('POST', `groups/${id}/person`, { person }); }

  recent(g: string) { return this.req<{ recent: RecentFace[] }>('GET', `recent?g=${g}`); }
  useRecent(id: string, g: string) { return this.req<{ groups: Group[]; recent: RecentFace[] }>('POST', `recent/${id}/use?g=${g}`); }
  forgetRecent(id: string, g: string) { return this.req<{ recent: RecentFace[] }>('POST', `recent/${id}/delete?g=${g}`); }
  clearRecent() { return this.req<{ recent: RecentFace[] }>('POST', 'recent/clear'); }
  recentFaceUrl(id: string) { return `/api/recent/${id}/face?t=${this.token}`; }

  people() { return this.req<People>('GET', 'people'); }
  /** from: a search group, or someone found automatically */
  savePerson(name: string, from: { group?: string; found?: string }) { return this.req<People>('POST', 'people', { name, ...from }); }
  renamePerson(id: string, name: string) { return this.req<People>('POST', `people/${id}/rename`, { name }); }
  deletePerson(id: string) { return this.req<People>('POST', `people/${id}/delete`); }
  /** makes this person the only one searched */
  usePerson(id: string) { return this.req<People>('POST', `people/${id}/use`); }
  scanPeople() { return this.req<Status>('POST', 'people/scan'); }
  foundPhotos(id: string) { return this.req<{ photos: Photo[] }>('GET', `people/found/${id}`); }
  hideFound(id: string) { return this.req<People>('POST', `people/found/${id}/hide`); }
  answer(q: Question, said: 'yes' | 'no' | 'skip') { return this.req<People>('POST', 'people/answer', { a: q.a, b: q.b, said }); }
  undoAnswer() { return this.req<People>('POST', 'people/undo'); }
  personFaceUrl(sample: string) { return `/api/people/face/${sample}?t=${this.token}`; }
  cropUrl(id: number, box: number[]) { return `/api/crop/${id}?b=${box.join(',')}&t=${this.token}`; }

  scanDups() { return this.req<Status>('POST', 'dups/scan'); }
  dups() { return this.req<{ groups: DupGroup[] }>('GET', 'dups'); }

  library() { return this.req<Library>('GET', 'library'); }
  favorite(sel: Sel, on: boolean) { return this.req<Library>('POST', 'library/favorite', { ...sel, on }); }
  createCategory(name: string, sel: Sel = {}) { return this.req<Library>('POST', 'library/categories', { name, ...sel }); }
  renameCategory(id: string, name: string) { return this.req<Library>('POST', `library/categories/${id}/rename`, { name }); }
  deleteCategory(id: string) { return this.req<Library>('POST', `library/categories/${id}/delete`); }
  addToCategory(id: string, sel: Sel) { return this.req<Library>('POST', `library/categories/${id}/add`, sel); }
  removeFromCategory(id: string, keys: string[]) { return this.req<Library>('POST', `library/categories/${id}/remove`, { keys }); }

  exportAlbum(keys: string[], format: 'zip' | 'pdf', name: string) {
    return this.req<{ dest?: string; dir?: string; count?: number; skipped?: number; cancelled?: boolean }>(
      'POST', 'library/export', { keys, format, name });
  }

  pickFolder() { return this.req<{ folders: string[] }>('POST', 'folders/pick'); }
  /** web version: single photos instead of a folder, and the sample paintings */
  async pickPhotos() { return { folders: [] as string[] }; }
  async useSamples() { return { groups: [] as Group[], folders: [] as string[] }; }
  /** web version: number of photos in this folder */
  folderNote(_: string): number | null { return null; }
  addFolder(folder: string) { return this.req<{ folders: string[] }>('POST', 'folders', { folder }); }
  removeFolder(folder: string) { return this.req<{ folders: string[] }>('POST', 'folders/remove', { folder }); }
  setAutoUpdate(auto: boolean) { return this.req<Update>('POST', 'updates', { auto }); }
  checkUpdate() { return this.req<Update>('POST', 'updates/check'); }
  setOptions(o: Options) { return this.req<unknown>('POST', 'options', o); }

  search() { return this.req<Status>('POST', 'search', {}); }
  stop() { return this.req<{ ok: boolean }>('POST', 'search/stop'); }

  imageUrl(id: number, size: 'thumb' | 'full' = 'thumb', at?: number | null) {
    return `/api/image/${id}?size=${size}${at != null ? '&at=' + at : ''}&t=${this.token}`;
  }
  mediaUrl(id: number) { return `/api/media/${id}?t=${this.token}`; }
  play(id: number) { return this.req<{ ok: boolean }>('POST', 'play', { id }); }

  delete(ids: number[]) { return this.req<{ deleted: number[]; failed: number[] }>('POST', 'delete', { ids }); }
  copy(ids: number[], target: 'matched' | 'pick') {
    return this.req<{ dest?: string; count?: number; cancelled?: boolean }>('POST', 'copy', { ids, target });
  }
  reveal(id: number) { return this.req<{ ok: boolean }>('POST', 'reveal', { id }); }
  openDir(path: string) { return this.req<{ ok: boolean }>('POST', 'reveal', { path }); }
}
