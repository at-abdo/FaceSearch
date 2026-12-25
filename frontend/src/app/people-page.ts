import { NgTemplateOutlet } from '@angular/common';
import { Component, computed, effect, input, signal, TemplateRef, untracked } from '@angular/core';
import type { App } from './app';
import type { Found } from './api';
import { AskCard } from './ask-card';
import { Icon } from './icon';
import { JobPanel } from './job-panel';

/** Saved people, and everyone found automatically in the folders (grouped by face). */
@Component({
  selector: 'people-page',
  imports: [AskCard, Icon, JobPanel, NgTemplateOutlet],
  host: { class: 'main' },
  template: `
  @let a = app();
  @if (a.openCat()) {
    <header class="toolbar">
      <button class="icon-btn flip" (click)="a.go('people')" [attr.aria-label]="a.t('All people')" [title]="a.t('All people')">
        <app-icon name="left" [size]="20" />
      </button>
      <div class="title">
        <h2>{{ current()?.person?.name ?? a.t('Unnamed person') }}</h2>
        <span class="count">{{ a.num(a.pageList().length) }}</span>
      </div>
      <div class="spacer"></div>
      @if (a.pageList().length) {
        <button class="btn" (click)="a.startSlideshow(a.pageList())"><app-icon name="play" [size]="16" /> {{ a.t('Slideshow') }}</button>
      }
      @if (current(); as c) {
        <button class="btn primary" (click)="name(c)"><app-icon name="pencil" [size]="16" /> {{ c.person ? a.t('Change name') : a.t('Give a name') }}</button>
      }
    </header>
    <div class="scroller">
      @if (a.pageList().length) {
        <ng-container *ngTemplateOutlet="grid(); context: { $implicit: a.pageList(), cat: false }" />
      } @else if (loading()) {
        <div class="empty"><span class="spinner big"></span></div>
      } @else {
        <div class="empty"><h3>{{ a.t('This group no longer exists. Search for people again.') }}</h3></div>
      }
    </div>
  } @else {
    <header class="toolbar">
      <div class="title"><h2>{{ a.t('People') }}</h2></div>
      <div class="spacer"></div>
      <job-panel [app]="a" job="people" [label]="a.t('Find people in my photos')" />
    </header>
    <job-panel [app]="a" job="people" [progress]="true" />
    <div class="scroller">
      @if (a.status().busy !== 'people') { <ask-card [app]="a" /> }
      @if (a.saved().length) {
        <h3 class="section">{{ a.t('Saved people') }} <small>{{ a.t('Click someone to find all their photos.') }}</small></h3>
        <div class="people">
          @for (p of a.saved(); track p.id) {
            <div class="person">
              <button class="person-pick" (click)="a.searchPerson(p)" [title]="a.t('Find photos of {name}', { name: p.name })">
                <img [src]="a.api.personFaceUrl(p.samples[0])" alt="" />
                <b>{{ p.name }}</b>
                <span class="person-go"><app-icon name="search" [size]="13" /> {{ a.t('Search') }}</span>
              </button>
              <div class="person-tools">
                <button (click)="a.nameDialog.set({ mode: 'renamePerson', id: p.id, value: p.name })" [title]="a.t('Rename')" [attr.aria-label]="a.t('Rename')"><app-icon name="pencil" [size]="14" /></button>
                <button (click)="a.personDelete.set(p)" [title]="a.t('Delete')" [attr.aria-label]="a.t('Delete')"><app-icon name="trash" [size]="14" /></button>
              </div>
            </div>
          }
        </div>
      }
      @if (a.found().length) {
        <h3 class="section">{{ a.t('Found in your photos') }} <small>{{ a.t('Give the same name to two groups to join them.') }}</small></h3>
        <div class="cat-grid found">
          @for (f of a.found(); track f.id) {
            <article class="cat-card">
              <button class="cat-cover" [attr.data-n]="f.faces.length" (click)="a.go('people', f.id)" [attr.aria-label]="a.t('See the photos')">
                @for (x of f.faces; track $index) { <img [src]="a.api.cropUrl(x.id, x.box)" alt="" loading="lazy" /> }
              </button>
              <div class="cat-info">
                <b [class.muted]="!f.person">{{ f.person?.name ?? a.t('Who is this?') }}</b>
                <small>{{ a.photosLabel(f.count) }}</small>
                <div class="found-actions">
                  <button class="btn sm" (click)="name(f)"><app-icon name="pencil" [size]="14" /> {{ f.person ? a.t('Change name') : a.t('Give a name') }}</button>
                  <button class="icon-btn" (click)="hide(f)" [title]="a.t('Hide this group')" [attr.aria-label]="a.t('Hide this group')"><app-icon name="x" [size]="15" /></button>
                </div>
              </div>
            </article>
          }
        </div>
      } @else if (a.status().people.phase === 'done' && !a.status().busy) {
        <div class="empty compact"><h3>{{ a.t('Nobody was found in more than one photo') }}</h3>
          <p>{{ a.t('Choose other folders on the Search page, then try again.') }}</p></div>
      } @else if (!a.saved().length && a.status().busy !== 'people') {
        <div class="empty">
          <div class="hero-ico"><app-icon name="people" [size]="40" [stroke]="1.6" /></div>
          <h3>{{ a.t('See who is in your photos') }}</h3>
          <p>{{ a.t('Face Search reads your folders and puts the photos of each person together. You only give the names.') }}</p>
        </div>
      }
    </div>
  }`,
})
export class PeoplePage {
  readonly app = input.required<App>();
  readonly grid = input.required<TemplateRef<unknown>>();
  protected readonly loading = signal(false);
  protected readonly current = computed(() => this.app().found().find((f) => f.id === this.app().openCat()) ?? null);

  constructor() {
    effect(() => {
      this.app().status().people.version; // a new grouping is ready
      this.app().deletions();
      untracked(() => this.app().loadPeople());
    });
    effect(async () => {
      const a = this.app();
      const id = a.openCat();
      untracked(() => a.pageList.set([]));
      if (!id) return;
      this.loading.set(true);
      try {
        const r = await a.api.foundPhotos(id);
        if (a.openCat() === id) a.pageList.set(r.photos);
      } catch {
        /* the page says it no longer exists */
      } finally {
        this.loading.set(false);
      }
    });
  }

  protected name(f: Found) {
    this.app().nameDialog.set({ mode: 'found', id: f.id, value: f.person?.name ?? '' });
  }

  protected async hide(f: Found) {
    try {
      this.app().applyPeople(await this.app().api.hideFound(f.id));
    } catch (e) {
      this.app().fail(e);
    }
  }
}
