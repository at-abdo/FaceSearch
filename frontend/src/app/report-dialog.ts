import { Component, computed, ElementRef, input, OnInit, output, signal, viewChild } from '@angular/core';
import type { App } from './app';
import { Icon } from './icon';

const ISSUES = 'https://github.com/at-abdo/FaceSearch/issues/new';

/** Shows the text of a report. The app never sends it: the user copies it. */
@Component({
  selector: 'report-dialog',
  imports: [Icon],
  host: { '(keydown.escape)': '$event.stopPropagation(); closed.emit()' },
  template: `
  @let a = app();
  <div class="modal-back">
    <div class="modal sheet report" role="dialog" aria-modal="true" [attr.aria-label]="a.t('Report a problem')">
      <div class="sheet-head">
        <h3>{{ a.t('Report a problem') }}</h3>
        <button class="icon-btn" (click)="closed.emit()" [attr.aria-label]="a.t('Close')"><app-icon name="x" [size]="18" /></button>
      </div>
      <label for="report-what">{{ a.t('What happened? What did you expect?') }}</label>
      <textarea #what id="report-what" rows="4" maxlength="4000" dir="auto" [value]="note()" (input)="note.set($any($event.target).value)"
                [placeholder]="a.t('For example: I clicked Search and nothing happened.')"></textarea>
      <p>{{ a.t('This will be added. It has no photo, name or folder:') }}</p>
      <pre dir="ltr" tabindex="0" [attr.aria-label]="a.t('Technical details')">{{ details() || '…' }}</pre>
      <p class="about-small">{{ a.t('Nothing is sent by the app. Copy the report and send it to the person who gave you Face Search, or post it on GitHub (you need an account, and everyone can read it).') }}</p>
      <div class="modal-actions">
        <button class="btn" (click)="copy(true)" [disabled]="!details()"><app-icon name="external" [size]="16" /> {{ a.t('Copy and open GitHub') }}</button>
        <button class="btn primary" (click)="copy()" [disabled]="!details()"><app-icon name="copy" [size]="16" /> {{ a.t('Copy the report') }}</button>
      </div>
    </div>
  </div>`,
})
export class ReportDialog implements OnInit {
  readonly app = input.required<App>();
  readonly closed = output<void>();
  protected readonly note = signal('');
  protected readonly details = signal('');
  private readonly what = viewChild.required<ElementRef<HTMLTextAreaElement>>('what');
  private readonly full = computed(() => `${this.note().trim() || '(no description)'}\n\n---\n${this.details()}\n`);

  async ngOnInit() {
    setTimeout(() => this.what().nativeElement.focus());
    try {
      this.details.set((await this.app().api.report()).text);
    } catch (e) {
      this.app().fail(e);
    }
  }

  protected async copy(github = false) {
    const a = this.app();
    try {
      await navigator.clipboard.writeText(this.full());
    } catch {
      return a.toast('err', a.t('The report could not be copied. Select the text and copy it yourself.'), undefined, 8000);
    }
    a.toast('ok', a.t(github ? 'Report copied. Paste it in the page that opens.' : 'Report copied. Paste it in a message.'), undefined, 8000);
    if (github) window.open(ISSUES, '_blank', 'noopener,noreferrer');
    this.closed.emit();
  }
}
