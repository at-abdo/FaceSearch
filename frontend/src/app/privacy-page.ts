import { Component, computed, effect, input, signal, untracked } from '@angular/core';
import type { App } from './app';
import type { Privacy } from './api';
import { Icon } from './icon';

/** What is stored, what leaves the computer, and "Erase all face data". */
@Component({
  selector: 'privacy-page',
  imports: [Icon],
  host: { class: 'main' },
  template: `
  @let a = app();
  <header class="toolbar">
    <button class="icon-btn flip" (click)="a.go('settings')" [attr.aria-label]="a.t('Settings')" [title]="a.t('Settings')"><app-icon name="left" [size]="20" /></button>
    <div class="title"><h2>{{ a.t('Privacy') }}</h2></div>
  </header>
  <div class="scroller settings">
    <div class="about-grid">
      <section class="about-card wide">
        <h3><app-icon name="folder" [size]="18" /> {{ a.t('Stored on this computer') }}</h3>
        @if (info(); as p) {
          <dl class="stored">
            <div><dt>{{ a.t('Saved people') }} <b>{{ a.num(p.people) }}</b></dt><dd>{{ a.t('The names you gave, with a few small pictures of each face.') }}</dd></div>
            <div><dt>{{ a.t('Recent faces') }} <b>{{ a.num(p.recent) }}</b></dt><dd>{{ a.t('Small pictures of the last faces you searched for.') }}</dd></div>
            <div><dt>{{ a.t('Your answers') }} <b>{{ a.num(p.answers) }}</b></dt><dd>{{ a.t('What you answered to “Is this the same person?”. Only numbers that describe the faces, no pictures.') }}</dd></div>
            <div><dt>{{ a.t('Folders already read') }} <b>{{ a.num(p.folders) }}</b>@if (p.size) { <small><bdi>{{ a.size(p.size) }}</bdi></small> }</dt><dd>{{ a.t('One hidden file in each folder, with numbers that describe the faces. It makes the next searches fast.') }}</dd></div>
            <div><dt>{{ a.t('Favorites and categories') }} <b>{{ a.num(p.library) }}</b></dt><dd>{{ a.t('Only the list of photos, and where the face is in them. The photos are not copied.') }}</dd></div>
            <div><dt>{{ a.t('Settings') }}</dt><dd>{{ a.t('Your language, theme, folders and other choices.') }}</dd></div>
          </dl>
        } @else { <span class="spinner"></span> }
        <button class="btn about-btn" (click)="open()"><app-icon name="folder" [size]="16" /> {{ a.t('Open the app’s data folder') }}</button>
      </section>

      <section class="about-card">
        <h3><app-icon name="globe" [size]="18" /> {{ a.t('What leaves this computer') }}</h3>
        @if (a.status().event) { <p><b>{{ a.t('An event is open: each guest can receive the photos they are in.') }}</b></p> }
        <p><b>{{ a.t('No photo, no face and no name.') }}</b> {{ a.t('Everything is done on this computer, and there is no account.') }}</p>
        <ul>
          <li>{{ a.t('If you agree, the app asks GitHub for the latest version number. Like any website, GitHub sees your internet address.') }}</li>
          <li>{{ a.t('Only if you open an event: guests receive the photos they are in, until you close it.') }}</li>
          <li>{{ a.t('A problem report is only text that you read first. Nothing is sent unless you send it yourself.') }}</li>
        </ul>
      </section>

      <section class="about-card">
        <h3><app-icon name="trash" [size]="18" /> {{ a.t('Erase all face data') }}</h3>
        <p>{{ a.t('Deletes the saved people, the recent faces, your answers, and what was read in your photos. Your photos are not touched.') }}</p>
        <button class="btn danger about-btn" (click)="a.eraseAsk.set(true)" [disabled]="!!a.status().busy"><app-icon name="trash" [size]="16" /> {{ a.t('Erase all face data') }}</button>
        @if (a.status().busy) { <p class="about-small">{{ a.t('Wait for the current search to finish, or stop it.') }}</p> }
        @if (a.eraseLeft().length) {
          <div role="alert">
            <p><b>{{ a.t('Some face data may be left in these folders. Connect the disk or check the folder, then erase again.') }}</b></p>
            <ul>@for (f of a.eraseLeft(); track f) { <li><bdi>{{ f }}</bdi></li> }</ul>
          </div>
        }
        <p class="about-small">{{ a.t('Before you uninstall the app, erase here: uninstalling does not remove the hidden files in your photo folders.') }}</p>
      </section>
    </div>
  </div>`,
})
export class PrivacyPage {
  readonly app = input.required<App>();
  protected readonly info = signal<Privacy | null>(null);
  /** a job ended, or everything was erased */
  private readonly changed = computed(() => `${this.app().status().busy} ${this.app().erased()}`);

  constructor() {
    effect(() => {
      this.changed();
      untracked(() => this.load());
    });
  }

  private async load() {
    try {
      this.info.set(await this.app().api.privacy());
    } catch (e) {
      this.app().fail(e);
    }
  }

  protected open() {
    this.app().api.openData().catch((e) => this.app().fail(e));
  }
}
