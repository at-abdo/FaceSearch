import { Component, input } from '@angular/core';
import type { App } from './app';
import { Icon } from './icon';

/** "Is this the same person?": one question at a time about faces the app isn't sure of. */
@Component({
  selector: 'ask-card',
  imports: [Icon],
  template: `
  @let a = app();
  @let qs = a.questions();
  @if (qs.items[0]; as q) {
    <section class="ask" aria-live="polite">
      <div class="ask-faces">
        @if (q.person; as p) {
          <div class="ask-side">
            <span>@for (s of p.samples; track s) { <img [src]="a.api.personFaceUrl(s)" alt="" /> }</span>
            <small>{{ p.name }}</small>
          </div>
        } @else if (q.left; as l) {
          <div class="ask-side">
            <span>@for (f of l.faces; track $index) { <img [src]="a.api.cropUrl(f.id, f.box)" alt="" /> }</span>
            <small>{{ a.photosLabel(l.count) }}</small>
          </div>
        }
        <b class="ask-mark">?</b>
        <div class="ask-side">
          <span>@for (f of q.right.faces; track $index) { <img [src]="a.api.cropUrl(f.id, f.box)" alt="" /> }</span>
          <small>{{ a.photosLabel(q.right.count) }}</small>
        </div>
      </div>
      <div class="ask-text">
        <h3>{{ q.person ? a.t('Is this {name}?', { name: q.person.name }) : a.t('Is this the same person?') }}</h3>
        <p>{{ a.t('I’m not sure. Your answer makes the next searches better.') }}</p>
        <div class="ask-actions">
          <button class="btn primary" (click)="a.answer(q, 'yes')" [disabled]="a.answering()"><app-icon name="check" [size]="16" /> {{ a.t('Yes') }}</button>
          <button class="btn" (click)="a.answer(q, 'no')" [disabled]="a.answering()"><app-icon name="x" [size]="16" /> {{ a.t('No') }}</button>
          <button class="link" (click)="a.answer(q, 'skip')" [disabled]="a.answering()">{{ a.t('Not sure') }}</button>
          @if (qs.undo) { <button class="link" (click)="a.undoAnswer()" [disabled]="a.answering()">{{ a.t('Undo the last answer') }}</button> }
        </div>
      </div>
    </section>
  } @else if (qs.undo) {
    <div class="notice"><app-icon name="check" [size]="16" /> {{ a.t('No more questions. Thank you!') }}
      <button class="link" (click)="a.undoAnswer()">{{ a.t('Undo the last answer') }}</button></div>
  }`,
})
export class AskCard {
  readonly app = input.required<App>();
}
