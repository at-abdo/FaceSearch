import { Component, computed, effect, ElementRef, inject, input, OnDestroy, OnInit, output, signal } from '@angular/core';
import type { App } from './app';
import type { Photo } from './api';
import { Icon } from './icon';

/** Full-screen slideshow. Space: pause, arrows: browse, Esc: close. */
@Component({
  selector: 'slide-show',
  imports: [Icon],
  host: {
    class: 'slides', dir: 'ltr', role: 'dialog', 'aria-modal': 'true',
    '(window:keydown)': 'onKey($event)', '(document:fullscreenchange)': 'onFullscreen()',
    '(mousemove)': 'wake()', '[class.idle]': 'idle()',
  },
  template: `
  @let a = app();
  @for (p of [photo()]; track p.id) { <img class="slide" [src]="a.api.imageUrl(p.id, 'full')" [alt]="p.name" (error)="failed()" /> }
  <div class="slide-bar">
    <button class="nav" (click)="step(-1)" [attr.aria-label]="a.t('Previous')"><app-icon name="left" [size]="22" /></button>
    <button class="nav" (click)="playing.set(!playing())" [attr.aria-label]="a.t(playing() ? 'Pause' : 'Play')"><app-icon [name]="playing() ? 'pause' : 'play'" [size]="22" /></button>
    <button class="nav" (click)="step(1)" [attr.aria-label]="a.t('Next')"><app-icon name="right" [size]="22" /></button>
    <span class="slide-pos">{{ index() + 1 }} / {{ photos().length }}</span>
    <div class="seg dark" role="group" [attr.aria-label]="a.t('Speed')">
      @for (s of [3, 5, 8]; track s) { <button [class.on]="seconds() === s" (click)="seconds.set(s)">{{ s }} s</button> }
    </div>
    <button class="nav" (click)="closed.emit()" [attr.aria-label]="a.t('Close')"><app-icon name="x" [size]="22" /></button>
  </div>`,
})
export class Slideshow implements OnInit, OnDestroy {
  readonly app = input.required<App>();
  readonly photos = input.required<Photo[]>();
  readonly start = input(0);
  readonly closed = output<void>();
  protected readonly index = signal(0);
  protected readonly playing = signal(true);
  protected readonly seconds = signal(5);
  protected readonly idle = signal(false);
  protected readonly photo = computed(() => this.photos()[this.index()] ?? this.photos()[0]);
  private readonly el = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;
  private idleTimer?: ReturnType<typeof setTimeout>;
  private wasFull = false;
  private errors = 0;

  constructor() {
    effect((onCleanup) => {
      const i = this.index();
      const n = this.photos().length;
      if (n > 1) new Image().src = this.app().api.imageUrl(this.photos()[(i + 1) % n].id, 'full'); // ready in advance
      if (!this.playing() || n < 2) return;
      const timer = setTimeout(() => this.index.set((i + 1) % n), this.seconds() * 1000);
      onCleanup(() => clearTimeout(timer));
    });
  }

  ngOnInit() {
    this.index.set(this.start());
    this.el.requestFullscreen?.().catch(() => {}); // still fills the window without it
    this.wake();
  }

  ngOnDestroy() {
    clearTimeout(this.idleTimer);
    if (document.fullscreenElement === this.el) document.exitFullscreen().catch(() => {});
  }

  protected step(d: number) {
    const n = this.photos().length;
    this.index.update((i) => (i + d + n) % n);
  }

  /** Unreadable photo: go on, but don't loop forever if none can be read. */
  protected failed() {
    if (++this.errors >= this.photos().length) this.closed.emit();
    else this.step(1);
  }

  protected wake() {
    this.idle.set(false);
    clearTimeout(this.idleTimer);
    this.idleTimer = setTimeout(() => this.idle.set(true), 2500);
  }

  protected onFullscreen() {
    if (document.fullscreenElement === this.el) this.wasFull = true;
    else if (this.wasFull) this.closed.emit(); // Esc leaves full screen: close too
  }

  protected onKey(ev: KeyboardEvent) {
    if (ev.key === 'Escape') this.closed.emit();
    else if (ev.key === 'ArrowRight') this.step(1);
    else if (ev.key === 'ArrowLeft') this.step(-1);
    else if (ev.key === ' ') this.playing.set(!this.playing());
    else return;
    ev.preventDefault();
    this.wake();
  }
}
