import { Injectable } from '@angular/core';

export interface Ref {
  id: string;
  name: string;
}

export interface Item {
  id: number;
  name: string;
  folder: string;
  score: number;
  faces: number;
  /** Face box of the best match, as fractions of the image: x, y, w, h */
  box: number[];
}

export type Phase = 'idle' | 'listing' | 'scanning' | 'done' | 'error';

export interface Status {
  phase: Phase;
  total?: number;
  todo?: number;
  processed?: number;
  cached?: number;
  rate?: number;
  eta?: number;
  stopped?: boolean;
  error?: string;
  version: number;
}

export interface AppState extends Status {
  refs: Ref[];
  folder: string;
  recursive: boolean;
  trashName: string;
  dialogs: boolean;
  platform: string;
}

export interface RefsResult {
  refs: Ref[];
  added: string[];
  noFace: string[];
}

/** Talks to the local Python server (127.0.0.1 only, token protected). */
@Injectable({ providedIn: 'root' })
export class Api {
  readonly token = new URLSearchParams(location.search).get('t') ?? '';

  private async req<T>(method: string, path: string, body?: unknown, headers: Record<string, string> = {}): Promise<T> {
    const raw = body instanceof Blob;
    const res = await fetch('/api/' + path, {
      method,
      headers: {
        'X-Token': this.token,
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
  ping() { return this.req<{ ok: boolean }>('POST', 'ping'); }

  pickRefs() { return this.req<RefsResult>('POST', 'refs/pick'); }
  uploadRef(file: File) {
    return this.req<RefsResult>('POST', 'refs/upload', file, { 'X-Filename': encodeURIComponent(file.name) });
  }
  deleteRef(id: string) { return this.req<{ refs: Ref[] }>('POST', `refs/${id}/delete`); }
  refFaceUrl(id: string) { return `/api/refs/${id}/face?t=${this.token}`; }

  pickFolder() { return this.req<{ folder: string }>('POST', 'folder/pick'); }
  setFolder(folder: string) { return this.req<{ folder: string }>('POST', 'folder', { folder }); }

  search(recursive: boolean) { return this.req<Status>('POST', 'search', { recursive }); }
  stop() { return this.req<{ ok: boolean }>('POST', 'search/stop'); }

  imageUrl(id: number, size: 'thumb' | 'full' = 'thumb') { return `/api/image/${id}?size=${size}&t=${this.token}`; }

  delete(ids: number[]) { return this.req<{ deleted: number[]; failed: number[] }>('POST', 'delete', { ids }); }
  copy(ids: number[], target: 'matched' | 'pick') {
    return this.req<{ dest?: string; count?: number; cancelled?: boolean }>('POST', 'copy', { ids, target });
  }
  reveal(id: number) { return this.req<{ ok: boolean }>('POST', 'reveal', { id }); }
  openDir(path: string) { return this.req<{ ok: boolean }>('POST', 'reveal', { path }); }
}
