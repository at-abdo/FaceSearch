import { Component, computed, effect, input, signal, untracked } from '@angular/core';
import type { App } from './app';
import type { DupGroup, DupPhoto } from './api';
import { Icon } from './icon';
import { JobPanel } from './job-panel';

const PAGE = 60;

/** Copies of the same photo. One copy of each group always stays. */
@Component({
  selector: 'dups-page',
  imports: [Icon, JobPanel],
  host: { class: 'main' },
  template: `
  @let a = app();
  <header class="toolbar">
    <div class="title"><h2>{{ a.t('Duplicates') }}</h2>@if (groups().length) { <span class="count">{{ a.num(groups().length) }}</span> }</div>
    <div class="spacer"></div>
    <job-panel [app]="a" job="dups" [label]="a.t('Find duplicates')" />
  </header>
  <job-panel [app]="a" job="dups" [progress]="true" />
  <div class="scroller" (scroll)="more($event)">
    @if (groups().length) {
      <div class="dup-help">
        <p>{{ a.api.web ? a.t('The best copy comes first. The app for your computer can also delete the others.')
              : a.t('Tick the copies to delete. The best copy comes first, and one copy of each photo always stays.') }}</p>
        @if (!a.api.web) { <button class="btn" (click)="pickExact()"><app-icon name="check" [size]="16" /> {{ a.t('Tick all identical copies') }}</button> }
        @if (count()) { <button class="link" (click)="picked.set(emptySet())">{{ a.t('Clear selection') }}</button> }
      </div>
      @for (g of groups().slice(0, shown()); track g.photos[0].id) {
        <section class="dup">
          <h3><span class="dup-kind" [class.exact]="g.kind === 'exact'">{{ a.t(g.kind === 'exact' ? 'Identical files' : 'Same photo, other size or quality') }}</span></h3>
          <div class="dup-row">
            @for (p of g.photos; track p.id; let first = $first) {
              <article class="dup-card" [class.del]="picked().has(p.id)">
                <button class="dup-img" (click)="view(g, p)" [attr.aria-label]="a.t('See the photo')">
                  <img [src]="a.thumbUrl(p)" alt="" loading="lazy" />
                  @if (first) { <span class="badge strong">{{ a.t('Best copy') }}</span> }
                </button>
                <div class="meta">
                  <span class="name" [title]="p.name">{{ p.name }}</span>
                  <span class="sub" [title]="p.folder">{{ a.shortFolder(p.folder) }}</span>
                  <span class="sub"><bdi>{{ a.size(p.size) }}</bdi>@if (p.w) { · <bdi>{{ p.w }} × {{ p.h }}</bdi> }@if (p.taken) { · {{ a.date(p.taken) }} }</span>
                </div>
                @if (!a.api.web) { <label class="dup-check"><input type="checkbox" [checked]="picked().has(p.id)" (change)="toggle(g, p, $any($event.target))" /> {{ a.t('Delete this copy') }}</label> }
              </article>
            }
          </div>
        </section>
      }
    } @else if (a.status().dups.phase === 'done' && !a.status().dups.stopped && !a.status().busy) {
      <div class="empty"><div class="hero-ico"><app-icon name="check" [size]="40" [stroke]="1.8" /></div>
        <h3>{{ a.t('No duplicates') }}</h3><p>{{ a.t('Every photo in these folders is there only once.') }}</p></div>
    } @else if (a.status().busy !== 'dups') {
      <div class="empty"><div class="hero-ico"><app-icon name="copy" [size]="40" [stroke]="1.6" /></div>
        <h3>{{ a.t('Free up space') }}</h3>
        <p>{{ a.t('Find photos you have several times: exact copies, and copies sent by WhatsApp or saved in a smaller size.') }}</p></div>
    }
  </div>
  @if (count()) {
    <div class="selbar">
      <strong>{{ a.t('{n} selected', { n: count() }) }} · <bdi>{{ a.size(bytes()) }}</bdi></strong>
      <button class="btn danger" (click)="a.askDelete(ids())"><app-icon name="trash" [size]="16" /> {{ a.t('Delete') }}</button>
    </div>
  }`,
})
export class DupsPage {
  readonly app = input.required<App>();
  protected readonly groups = signal<DupGroup[]>([]);
  protected readonly picked = signal<Set<number>>(new Set());
  protected readonly shown = signal(PAGE);
  private readonly pickedPhotos = computed(() => {
    const s = this.picked();
    return this.groups().flatMap((g) => g.photos.filter((p) => s.has(p.id)));
  });
  protected readonly ids = computed(() => this.pickedPhotos().map((p) => p.id));
  protected readonly count = computed(() => this.pickedPhotos().length);
  protected readonly bytes = computed(() => this.pickedPhotos().reduce((n, p) => n + p.size, 0));

  constructor() {
    effect(() => {
      this.app().status().dups.version;
      this.app().deletions();
      untracked(() => this.reload());
    });
  }

  private async reload() {
    try {
      const { groups } = await this.app().api.dups();
      this.groups.set(groups);
      this.app().pageList.set(groups.flatMap((g) => g.photos)); // for the viewer and the delete dialog
      const alive = new Set(groups.flatMap((g) => g.photos.map((p) => p.id)));
      this.picked.update((s) => new Set([...s].filter((id) => alive.has(id))));
    } catch (e) {
      this.app().fail(e);
    }
  }

  protected emptySet() {
    return new Set<number>();
  }

  protected toggle(g: DupGroup, p: DupPhoto, box: HTMLInputElement) {
    const s = new Set(this.picked());
    if (s.has(p.id)) s.delete(p.id);
    else s.add(p.id);
    if (g.photos.every((x) => s.has(x.id))) {
      box.checked = false;
      this.app().toast('info', this.app().t('Keep at least one copy of this photo.'));
      return;
    }
    this.picked.set(s);
  }

  protected pickExact() {
    const s = new Set(this.picked());
    for (const g of this.groups()) {
      if (g.kind !== 'exact') continue;
      g.photos.forEach((p, i) => (i ? s.add(p.id) : s.delete(p.id)));
    }
    this.picked.set(s);
  }

  protected view(g: DupGroup, p: DupPhoto) {
    const list = this.app().pageList();
    this.app().openPhoto(list.findIndex((x) => x.id === p.id));
  }

  protected more(ev: Event) {
    const el = ev.target as HTMLElement;
    if (el.scrollTop + el.clientHeight > el.scrollHeight - 900 && this.shown() < this.groups().length) this.shown.update((n) => n + PAGE);
  }
}
