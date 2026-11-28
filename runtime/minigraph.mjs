import { ToolRunner } from './index.mjs';

export const MINIGRAPH_VERSION = '0.21';

/** Run the original minigraph CLI in a fresh worker and virtual filesystem. */
export class MinigraphRunner extends ToolRunner {
  constructor({ baseUrl = new URL('../dist/minigraph/', import.meta.url), moduleUrl, workerUrl } = {}) {
    const base = new URL(baseUrl);
    if (!['file:', 'http:', 'https:'].includes(base.protocol) || !base.pathname.endsWith('/')) {
      throw new TypeError('baseUrl must be a file, http or https directory URL ending in /');
    }
    super({ moduleUrl: moduleUrl ?? new URL('minigraph.mjs', base), workerUrl });
    this.version = MINIGRAPH_VERSION;
  }
}
