// Only one Python execution can be active. A pending edit replaces every older
// edit, even while Pyodide is still starting. Never display superseded results.
export class Execution {
  constructor(snapshot, update) {
    this.snapshot = snapshot;
    this.update = update;
  }
  revision = 0;
  active = null;
  pending = false;

  invalidate() {
    clearTimeout(this.timer);
    this.pending = false;
    this.revision++;
  }

  schedule(delay = 0) {
    this.invalidate();
    this.timer = setTimeout(() => {
      this.pending = true;
      this.pump();
    }, delay);
  }

  reflow(layout) {
    if (this.active === null) this.worker?.postMessage({reflow: true, ...layout});
  }

  pump() {
    if (!this.pending || this.active !== null) return;
    this.pending = false;
    this.active = this.revision;
    this.update({status: "Running…"});
    try {
      if (!this.worker) {
        const worker = new Worker(new URL("./worker.mjs", import.meta.url), {type: "module"});
        this.worker = worker;
        worker.onmessage = ({data}) => {
          if (worker !== this.worker) return;
          if (data.report || data.reflow) {
            if (this.active === null) this.update(data);
          } else if (data.status) {
            if (this.active === this.revision) this.update(data);
          } else {
            this.finish(data);
          }
        };
        worker.onerror = event => {
          if (worker === this.worker) this.fail(event.message || "Could not start Python.");
        };
      }
      this.worker.postMessage(this.snapshot());
    } catch (error) {
      this.fail(error.message);
    }
  }

  finish(message) {
    const current = this.active === this.revision;
    this.active = null;
    if (current) this.update(message);
    else this.update({superseded: true});
    this.pump();
  }

  fail(error) {
    this.worker?.terminate();
    this.worker = null;
    this.finish({error});
  }

  stop() {
    this.invalidate();
    this.worker?.terminate();
    this.worker = this.active = null;
  }
}
