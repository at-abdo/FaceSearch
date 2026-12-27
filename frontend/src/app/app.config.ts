import { ApplicationConfig, ErrorHandler, inject, Injectable, provideBrowserGlobalErrorListeners } from '@angular/core';
import { Api } from './api';

/** Errors of the interface are kept on this computer, for "Report a problem". */
@Injectable()
class KeepErrors implements ErrorHandler {
  private readonly api = inject(Api);
  private left = 20; // an error that repeats must not flood the app

  handleError(e: unknown) {
    console.error(e);
    if (this.left-- <= 0) return;
    const err = e instanceof Error ? e : new Error(String(e));
    this.api.windowError(`${err.name}: ${err.message}`, err.stack ?? '').catch(() => {});
  }
}

export const appConfig: ApplicationConfig = {
  providers: [provideBrowserGlobalErrorListeners(), { provide: ErrorHandler, useClass: KeepErrors }],
};
