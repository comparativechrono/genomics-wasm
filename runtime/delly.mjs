import { ToolRunner } from './index.mjs';

export const DELLY_VERSION = '2.8.2';

/** Run the original Delly CLI in a fresh worker and virtual filesystem. */
export class DellyRunner extends ToolRunner {
  constructor({ baseUrl = new URL('../dist/delly/', import.meta.url), moduleUrl, workerUrl } = {}) {
    const base = new URL(baseUrl);
    if (!['file:', 'http:', 'https:'].includes(base.protocol) || !base.pathname.endsWith('/')) {
      throw new TypeError('baseUrl must be a file, http or https directory URL ending in /');
    }
    super({ moduleUrl: moduleUrl ?? new URL('delly.mjs', base), workerUrl });
    this.version = DELLY_VERSION;
  }
}
