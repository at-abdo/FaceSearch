import { bootstrapApplication } from '@angular/platform-browser';
import { Api } from './app/api';
import { appConfig } from './app/app.config';
import { App } from './app/app';
import { WebApi } from './web/web-api';

// The web version (GitHub Pages): the same interface, without the Python app behind it.
bootstrapApplication(App, { providers: [...appConfig.providers, { provide: Api, useClass: WebApi }] })
  .catch((err) => console.error(err));
