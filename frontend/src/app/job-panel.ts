import { Component, computed, input } from '@angular/core';
import type { App } from './app';
import { Icon } from './icon';

/** Folders + start button, or the progress card, of the People and Duplicates jobs. */
@Component({
  selector: 'job-panel',
  imports: [Icon],
  template: `
  @let a = app();
  @let s = a.status()[job()];
  @if (progress()) {
    @if (running()) {
      <div class="progress-card">
        <div class="progress-top">
          <span class="pulse"></span>
          <strong>{{ s.phase === 'listing' ? a.t('Looking for photos…')
            : s.phase === 'grouping' ? a.t(job() === 'people' ? 'Grouping the faces…' : 'Comparing the photos…')
            : a.t('Scanning {a} of {b} new photos', { a: a.num(s.processed), b: a.num(s.todo) }) }}</strong>
        </div>
        <div class="bar"><div class="fill" [style.width.%]="percent()" [class.indeterminate]="s.phase === 'listing'"></div></div>
        @if (s.phase === 'scanning' && s.eta) {
          <div class="progress-sub"><span>{{ a.t('about {t} left', { t: a.fmtTime(s.eta) }) }}</span>
            @if (s.cached) { <span>{{ a.t('{n} already known', { n: a.num(s.cached) }) }}</span> }</div>
        }
      </div>
    }
    @if (s.phase === 'error') { <div class="notice err"><app-icon name="alert" [size]="16" /> {{ a.t(s.error ?? '') }}</div> }
    @if (s.phase === 'done' && s.stopped && !running()) {
      <div class="notice"><app-icon name="info" [size]="16" /> {{ a.t(job() === 'people' ? 'Stopped — showing the people found so far.' : 'Stopped before the end. Start again to finish.') }}</div>
    }
  } @else if (running()) {
    <button class="btn stop" (click)="a.stop()"><app-icon name="stop" [size]="16" /> {{ a.t('Stop') }}</button>
  } @else {
    <button class="chip" (click)="a.folders().length ? a.go('search') : a.pickFolder()" [title]="a.folders().join('\\n')">
      <app-icon name="folder" [size]="15" />
      {{ !a.folders().length ? a.t('Choose a folder') : a.folders().length === 1 ? a.baseName(a.folders()[0]) : a.t('{n} folders', { n: a.folders().length }) }}
    </button>
    <button class="btn primary" (click)="start()" [disabled]="!a.folders().length || !!a.status().busy">
      <app-icon name="scan" [size]="16" /> {{ label() }}
    </button>
  }`,
  host: { '[class.job-start]': '!progress()' },
})
export class JobPanel {
  readonly app = input.required<App>();
  readonly job = input.required<'people' | 'dups'>();
  readonly label = input('');
  readonly progress = input(false);
  protected readonly running = computed(() => this.app().status().busy === this.job());
  protected readonly percent = computed(() => {
    const s = this.app().status()[this.job()];
    if (s.phase === 'grouping') return (s.progress ?? 0) * 100;
    return s.todo ? ((s.processed ?? 0) / s.todo) * 100 : 100;
  });

  protected async start() {
    const a = this.app();
    try {
      a.follow(await (this.job() === 'people' ? a.api.scanPeople() : a.api.scanDups()));
    } catch (e) {
      a.fail(e);
    }
  }
}
