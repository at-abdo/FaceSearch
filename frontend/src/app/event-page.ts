import { Component, computed, effect, input, OnDestroy, signal, untracked } from '@angular/core';
import qrcode from 'qrcode-generator';
import type { App } from './app';
import type { EventInfo } from './api';
import { Icon } from './icon';

/** Event photos: guests scan a QR code, take a selfie, and see only their photos (see events.py). */
@Component({
  selector: 'event-page',
  imports: [Icon],
  host: { class: 'main' },
  template: `
  @let a = app();
  <header class="toolbar">
    <div class="title"><h2>{{ a.t('Event') }}</h2></div>
    @if (info()?.on) {
      <span class="ev-state" [class.live]="info()!.online && !!info()!.link">{{ !info()!.online ? a.t('Test on this computer') : info()!.link ? a.t('Online') : a.t('Connecting…') }}</span>
      <span class="spacer"></span>
      <button class="btn danger" (click)="stop()" [disabled]="busy()"><app-icon name="stop" [size]="16" /> {{ a.t('Close the event') }}</button>
    }
  </header>
  <div class="scroller settings">
    @if (info(); as e) {
    <div class="about-grid">
      @if (!e.on) {
        <section class="about-card">
          <h3><app-icon name="camera" [size]="18" /> {{ a.t('Give each guest their own photos') }}</h3>
          <p>{{ a.t('Guests scan a QR code, take a selfie, and see only the photos they are in.') }}
            <a href="https://github.com/at-abdo/Lqani/blob/main/docs/EVENT-GUIDE.md" target="_blank" rel="noopener noreferrer">{{ a.t('Read the guide') }}</a></p>
          <label class="ev-field">{{ a.t('Name of the event') }}
            <input type="text" maxlength="60" [value]="name()" (input)="name.set($any($event.target).value)" [placeholder]="a.t('For example: Sara and Omar’s wedding')" /></label>
          <div class="ev-field">{{ a.t('Folder with the photos of the event') }}
            <button class="btn" (click)="pick()"><app-icon name="folder" [size]="16" /> <bdi>{{ folder() || a.t('Choose a folder') }}</bdi></button></div>
          <label class="ev-field">{{ a.t('Closes by itself after') }}
            <select [value]="hours()" (change)="hours.set(+$any($event.target).value)">
              @for (h of [4, 12, 24, 72, 168]; track h) { <option [value]="h" [selected]="h === hours()">{{ h < 72 ? a.t('{n} hours', { n: h }) : a.t('{n} days', { n: h / 24 }) }}</option> }
            </select></label>
          <div class="ev-actions">
            <button class="btn primary" (click)="start(true)" [disabled]="busy() || !ready() || !e.tailscale"><app-icon name="globe" [size]="16" /> {{ a.t('Open to the guests') }}</button>
            <button class="btn" (click)="start(false)" [disabled]="busy() || !ready()">{{ a.t('Test on this computer') }}</button>
          </div>
          <p class="about-small">{{ a.t('While the event is open, guests can receive their photos over the internet. Tell them about it, and only open it with their agreement.') }}</p>
        </section>
        @if (!e.tailscale) {
          <section class="about-card">
            <h3><app-icon name="globe" [size]="18" /> {{ a.t('Before the first event') }}</h3>
            <p>{{ a.t('Guests need a secure address to reach this computer. Lqani uses Tailscale for that: it passes the photos on, but it can’t read them.') }}</p>
            <ol>
              <li>{{ a.t('Install Tailscale from its website, and create an account.') }}</li>
              <li>{{ a.t('Sign in to Tailscale on this computer.') }}</li>
              <li>{{ a.t('Come back here and open the event. The first time, Tailscale asks you to agree.') }}</li>
            </ol>
            <a class="btn about-btn" href="https://tailscale.com/download" target="_blank" rel="noopener noreferrer"><app-icon name="external" [size]="16" /> {{ a.t('Go to the Tailscale website') }}</a>
          </section>
        }
      } @else {
        <section class="about-card ev-qr">
          @if (e.link) {
            <div class="ev-print">
              <h3>{{ e.name }}</h3>
              <svg [attr.viewBox]="'0 0 ' + qr().size + ' ' + qr().size" role="img" [attr.aria-label]="a.t('QR code for the guests')"><rect width="100%" height="100%" fill="#fff" /><path [attr.d]="qr().path" fill="#000" /></svg>
              <p>{{ a.t('Scan, take a selfie, and find your photos') }}</p>
            </div>
            <div class="ev-actions">
              <button class="btn primary" (click)="print()">{{ a.t('Print the QR code') }}</button>
              <button class="btn" (click)="copy(e.link)"><app-icon name="copy" [size]="16" /> {{ a.t('Copy the link') }}</button>
              <a class="btn" [href]="e.link" target="_blank" rel="noopener noreferrer"><app-icon name="external" [size]="16" /> {{ a.t('Open the guest page') }}</a>
            </div>
            @if (!e.online) { <p class="about-small">{{ a.t('This is a test: this link works only on this computer.') }}</p> }
          } @else if (e.error) {
            <h3><app-icon name="alert" [size]="18" /> {{ a.t('Guests can’t connect') }}</h3>
            <p role="alert"><bdi>{{ e.error }}</bdi></p>
          } @else if (e.approve) {
            <h3>{{ a.t('Tailscale needs your agreement') }}</h3>
            <p>{{ a.t('Open this page, sign in, and allow Funnel. You only do it once.') }}</p>
            <a class="btn primary about-btn" [href]="e.approve" target="_blank" rel="noopener noreferrer">{{ a.t('Open the Tailscale page') }}</a>
          } @else { <span class="spinner"></span> <p>{{ a.t('Getting the secure address…') }}</p> }
        </section>
        <section class="about-card">
          <h3><app-icon name="people" [size]="18" /> {{ a.t('Right now') }}</h3>
          <dl class="ev-count">
            <div><dt>{{ a.t('Guests connected') }}</dt><dd>{{ a.num(e.now) }}</dd></div>
            <div><dt>{{ a.t('Selfies taken') }}</dt><dd>{{ a.num(e.selfies) }}</dd></div>
            <div><dt>{{ a.t('Photos saved by guests') }}</dt><dd>{{ a.num(e.downloads) }}</dd></div>
            <div><dt>{{ a.t('Photos ready') }}</dt><dd>{{ a.num(e.photos) }}</dd></div>
          </dl>
          @if (e.todo) { <p role="status">{{ a.t('{n} photos still to read', { n: e.todo }) }}</p> }
          <p>{{ a.t('Add photos to the folder at any time: guests see theirs after a moment.') }}</p>
          <p class="ev-folder"><bdi>{{ e.folder }}</bdi></p>
          <p><b>{{ a.t('Closes on {d}', { d: when() }) }}</b></p>
          <p class="about-small">{{ a.t('Keep Lqani open, and this computer on and connected to the internet.') }}</p>
        </section>
      }
      <section class="about-card">
        <h3><app-icon name="shield" [size]="18" /> {{ a.t('How guests are protected') }}</h3>
        <ul>
          <li>{{ a.t('Photos stay on this computer. A guest receives only the photos where their face is recognized.') }}</li>
          <li>{{ a.t('The connection is encrypted from the phone to this computer.') }}</li>
          <li>{{ a.t('Selfies are never saved. Face data of guests stays in memory, and is erased when they leave or the event closes.') }}</li>
          <li>{{ a.t('Photos are sent without their hidden details, such as the place.') }}</li>
          <li>{{ a.t('Guests can’t reach the rest of Lqani or your other files.') }}</li>
        </ul>
        <p><b>{{ a.t('What it can’t prevent') }}</b> {{ a.t('Someone with the QR code who shows a picture of another person could see that person’s photos. Face recognition also makes mistakes, for example between close relatives.') }}</p>
        <a class="btn about-btn" href="https://github.com/at-abdo/Lqani/blob/main/docs/EVENT-SECURITY.md" target="_blank" rel="noopener noreferrer">{{ a.t('See how each point is tested') }}</a>
        @if (e.on || e.name) { <button class="btn about-btn" (click)="renew()" [disabled]="busy()">{{ a.t('Replace the QR code') }}</button>
          <p class="about-small">{{ a.t('The old code stops working at once, and guests must scan the new one.') }}</p> }
      </section>
    </div>
    } @else { <span class="spinner"></span> }
  </div>`,
})
export class EventPage implements OnDestroy {
  readonly app = input.required<App>();
  protected readonly info = signal<EventInfo | null>(null);
  protected readonly busy = signal(false);
  protected readonly name = signal('');
  protected readonly folder = signal('');
  protected readonly hours = signal(24);
  protected readonly ready = computed(() => !!this.name().trim() && !!this.folder());
  protected readonly when = computed(() => new Date(this.info()!.ends * 1000).toLocaleString(this.app().api.lang, { dateStyle: 'medium', timeStyle: 'short' }));
  private readonly link = computed(() => this.info()?.link ?? '');
  protected readonly qr = computed(() => {
    const code = qrcode(0, 'M');
    code.addData(this.link());
    code.make();
    const n = code.getModuleCount();
    let path = '';
    for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) if (code.isDark(y, x)) path += `M${x + 4} ${y + 4}h1v1h-1z`;
    return { path, size: n + 8 };
  });
  private readonly timer = setInterval(() => this.load(), 2000);

  constructor() {
    effect(() => {
      this.app();
      untracked(() => this.load(true));
    });
  }
  ngOnDestroy() { clearInterval(this.timer); }

  private async load(first = false) {
    if (this.busy()) return;
    try {
      const e = await this.app().api.event();
      if (this.busy()) return;
      this.info.set(e);
      if (first) {
        this.name.set(e.name);
        this.folder.set(e.folder || this.app().folders()[0] || '');
        this.hours.set(e.hours);
      }
    } catch (e) {
      if (first) this.app().fail(e);
    }
  }
  private async run(work: () => Promise<EventInfo>) {
    this.busy.set(true);
    try {
      this.info.set(await work());
    } catch (e) {
      this.app().fail(e);
    } finally {
      this.busy.set(false);
    }
  }
  protected async pick() {
    try {
      const { folder } = await this.app().api.pickEventFolder();
      if (folder) this.folder.set(folder);
    } catch (e) {
      this.app().fail(e);
    }
  }
  protected start(online: boolean) { this.run(() => this.app().api.startEvent({ name: this.name(), folder: this.folder(), hours: this.hours(), online })); }
  protected stop() { this.run(() => this.app().api.stopEvent()); }
  protected renew() { this.run(() => this.app().api.renewEvent()); }
  protected print() { window.print(); }
  protected copy(link: string) {
    navigator.clipboard.writeText(link).then(() => this.app().toast('ok', this.app().t('Link copied')), (e) => this.app().fail(e));
  }
}
