import { Component, computed, effect, input, OnDestroy, signal, untracked } from '@angular/core';
import qrcode from 'qrcode-generator';
import type { App } from './app';
import type { EventInfo, EventResults } from './api';
import { Icon } from './icon';

/** Event photos: guests scan a QR code, take a selfie, and see only their photos (see events.py). */
@Component({
  selector: 'event-page',
  imports: [Icon],
  host: { class: 'main', '(document:keydown.escape)': 'big.set(null)', '(document:keydown.arrowLeft)': 'move(-1)', '(document:keydown.arrowRight)': 'move(1)' },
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
          @if (e.videosTodo) { <p role="status">{{ a.t('Videos still to read: {n}. It can take several minutes.', { n: e.videosTodo }) }}</p> }
          @if (e.todo) { <p role="status">{{ a.t('{n} photos still to read', { n: e.todo }) }}</p> }
          <p>{{ a.t('Add photos to the folder at any time: guests see theirs after a moment.') }}</p>
          <p class="ev-folder"><bdi>{{ e.folder }}</bdi></p>
          <p><b>{{ a.t('Closes on {d}', { d: when() }) }}</b></p>
          <p class="about-small">{{ a.t('Keep Lqani open, and this computer on and connected to the internet.') }}</p>
        </section>
      }
      <section class="about-card">
        <h3><app-icon name="settings" [size]="18" /> {{ a.t('How strict the matching is') }}</h3>
        <label class="ev-field">{{ a.t('Likeness with the selfie') }}: {{ a.num(match()) }}%
          <span class="ev-range"><small>{{ a.t('Loose') }}</small>
            <input type="range" min="45" max="70" step="1" [value]="match()" (input)="match.set(+$any($event.target).value)" (change)="tune()" />
            <small>{{ a.t('Strict') }}</small></span></label>
        <p class="about-small">{{ a.t('A guest received photos of someone else? Move it towards “Strict”. Photos are missing? Move it towards “Loose”.') }}</p>
        <label class="ev-field">{{ a.t('Faces to look at') }}
          <select (change)="tune(+$any($event.target).value)">
            @for (f of e.faces; track f; let i = $index) { <option [value]="f" [selected]="f === e.face">{{ a.t(sizes[i]) }}</option> }
          </select></label>
        <p class="about-small">{{ a.t('Small and distant faces are confused more easily. Without them, guests see fewer wrong photos, but not the photos where they are far away.') }}</p>
        @if (e.on) { <p class="about-small">{{ a.t('Changes apply at once, also to the guests already here. Their page follows within half a minute.') }}</p> }
        @if (match() !== percent(e.normal) || e.face !== e.faces[0]) { <button class="link small" (click)="match.set(percent(e.normal)); tune(e.faces[0])">{{ a.t('Back to the normal setting') }}</button> }
      </section>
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
    @if (e.on && results(); as r) {
      <section class="about-card ev-wide">
        <h3><app-icon name="people" [size]="18" /> {{ a.t('What each guest received') }}</h3>
        <p class="about-small">{{ a.t('Selfies are never kept. The face you see here is cut out of your own photo that looks the most like the guest. A guest who finishes, or does nothing for 45 minutes, leaves this list.') }}</p>
        @for (g of r.guests; track g.n) {
          <div class="ev-guest">
            @if (g.face !== null) { <img class="ev-face" [src]="a.api.eventFaceUrl(g.n, g.face)" alt="" /> }
            @else { <span class="ev-face"><app-icon name="user" [size]="24" /></span> }
            <div class="ev-who"><b>{{ a.t('Guest {n}', { n: g.n }) }}</b> <small>{{ time(g.came) }}</small>
              <span>{{ g.photos.length ? a.t('Photos found: {n}', { n: g.photos.length }) : a.t('No photo found') }}</span></div>
            <div class="ev-strip">
              @for (id of g.photos; track id) { <button (click)="show(g.photos, id)" [attr.aria-label]="nameOf(id)"><img [src]="a.api.eventPhotoUrl(id)" alt="" loading="lazy" /></button> }
            </div>
          </div>
        } @empty { <p>{{ a.t('No guest at the moment.') }}</p> }
        @if (failed().length) {
          <p class="ev-failed"><b>{{ a.t('Selfies without a result:') }}</b>
            @for (f of failed(); track f.text) { <span>{{ a.t(f.text) }}: {{ a.num(f.n) }}</span> }</p>
        }
      </section>
      <section class="about-card ev-wide">
        <h3><app-icon name="image" [size]="18" /> {{ a.t('Photos ready') }} ({{ a.num(e.photos) }}) @if (e.videos) { · {{ a.t('Videos') }} ({{ a.num(e.videos) }}) }</h3>
        <p class="about-small">{{ a.t('The number on a photo says how many of the guests above received it. A photo without a face can’t be found by anyone.') }}</p>
        @if (e.videos || e.videosTodo) { <p class="about-small">{{ a.t('Guests don’t receive whole videos: they receive pictures from them, at the moments when they appear.') }}</p> }
        <div class="ev-grid">
          @for (p of r.photos; track p.id) {
            <button (click)="show(all(), p.id)" [title]="p.name">
              <img [src]="a.api.eventPhotoUrl(p.id)" [alt]="p.name" loading="lazy" />
              @if (p.video) { <i><app-icon name="play" [size]="14" /></i> }
              @if (p.guests) { <em><app-icon name="user" [size]="12" /> {{ a.num(p.guests) }}</em> }
              @else if (!p.faces) { <em class="none">{{ a.t('No face') }}</em> }
            </button>
          }
        </div>
      </section>
    }
    } @else { <span class="spinner"></span> }
  </div>
  @if (big(); as b) {
    <div class="viewer" role="dialog" aria-modal="true" [attr.aria-label]="nameOf(b.ids[b.at])" (click)="big.set(null)">
      <div class="viewer-top" (click)="$event.stopPropagation()"><div class="viewer-title"><strong>{{ nameOf(b.ids[b.at]) }}</strong></div><span class="spacer"></span>
        <button class="btn" (click)="big.set(null)"><app-icon name="x" [size]="16" /> {{ a.t('Close') }}</button></div>
      <div class="viewer-stage" dir="ltr">
        <button class="btn" (click)="$event.stopPropagation(); move(-1)" [attr.aria-label]="a.t('Previous')"><app-icon name="left" /></button>
        <div class="viewer-img" (click)="$event.stopPropagation()"><img [src]="a.api.eventPhotoUrl(b.ids[b.at], 'full')" [alt]="nameOf(b.ids[b.at])" /></div>
        <button class="btn" (click)="$event.stopPropagation(); move(1)" [attr.aria-label]="a.t('Next')"><app-icon name="right" /></button>
      </div>
    </div>
  }`,
})
export class EventPage implements OnDestroy {
  readonly app = input.required<App>();
  protected readonly info = signal<EventInfo | null>(null);
  protected readonly results = signal<EventResults | null>(null);
  protected readonly big = signal<{ ids: number[]; at: number } | null>(null);
  protected readonly all = computed(() => this.results()?.photos.map((p) => p.id) ?? []);
  protected readonly failed = computed(() => ([['noface', 'no face found'], ['small', 'face too small'], ['many', 'several people'], ['picture', 'unreadable picture']] as const)
    .map(([k, text]) => ({ text, n: this.results()?.refused[k] ?? 0 })).filter((f) => f.n));
  protected readonly busy = signal(false);
  protected readonly name = signal('');
  protected readonly folder = signal('');
  protected readonly hours = signal(24);
  protected readonly match = signal(55);
  protected readonly sizes = ['All faces', 'Not the very small faces', 'Medium and big faces', 'Big faces only'];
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
      if (!e.on) this.results.set(null);
      else {
        const r = await this.app().api.eventResults();
        if (JSON.stringify(r) !== JSON.stringify(this.results())) this.results.set(r);
      }
      if (first) {
        this.name.set(e.name);
        this.folder.set(e.folder || this.app().folders()[0] || '');
        this.hours.set(e.hours);
        this.match.set(this.percent(e.match));
      }
    } catch (e) {
      if (first) this.app().fail(e);
    }
  }
  protected nameOf(id: number) { return this.results()?.names[id] ?? ''; }
  protected time(s: number) { return new Date(s * 1000).toLocaleTimeString(this.app().api.lang, { timeStyle: 'short' }); }
  protected show(ids: number[], id: number) { this.big.set({ ids, at: ids.indexOf(id) }); }
  protected move(by: number) {
    const b = this.big();
    if (b) this.big.set({ ids: b.ids, at: (b.at + by + b.ids.length) % b.ids.length });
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
  protected percent(x: number) { return Math.round(x * 100); }
  protected async tune(face = this.info()!.face) {
    await this.run(() => this.app().api.tuneEvent(this.match() / 100, face));
    this.load();
  }
  protected start(online: boolean) { this.run(() => this.app().api.startEvent({ name: this.name(), folder: this.folder(), hours: this.hours(), online })); }
  protected stop() { this.run(() => this.app().api.stopEvent()); }
  protected renew() { this.run(() => this.app().api.renewEvent()); }
  protected print() { window.print(); }
  protected copy(link: string) {
    navigator.clipboard.writeText(link).then(() => this.app().toast('ok', this.app().t('Link copied')), (e) => this.app().fail(e));
  }
}
