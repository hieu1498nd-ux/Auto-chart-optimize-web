/**
 * Offline WASM Bridge for Auto Charting Tool Web Edition.
 * Base64-decodes inline WASM bytes (zero fetch/CORS errors on file://),
 * tries a Blob Web Worker first (1s timeout, terminates cleanly on failure,
 * revokes Blob URL only after settle), falls back seamlessly to main-thread WASM,
 * and auto-awaits initialization inside exec().
 */
(function () {
  "use strict";

  function decodeBase64(b64) {
    const binStr = atob(b64);
    const len = binStr.length;
    const bytes = new Uint8Array(len);
    for (let i = 0; i < len; i++) {
      bytes[i] = binStr.charCodeAt(i);
    }
    return bytes;
  }

  function formatUnavailableError(err) {
    const detail = err && err.message ? err.message : String(err || "Unknown error");
    if (detail.includes("WebAssembly engine unavailable")) return new Error(detail);
    return new Error(
      "WebAssembly engine unavailable (download and open this .html file directly in Chrome/Safari/Edge if preview sandbox blocks WASM). Details: " +
        detail
    );
  }

  function execOnInstance(instance, cmdObj, binBytes) {
    const enc = new TextEncoder();
    const dec = new TextDecoder();
    const cmdBytes = enc.encode(JSON.stringify(cmdObj));
    const bin = binBytes instanceof Uint8Array ? binBytes : new Uint8Array(0);

    const ex = instance.exports;
    const cmdPtr = ex.aco_alloc(cmdBytes.length);
    new Uint8Array(ex.memory.buffer, cmdPtr, cmdBytes.length).set(cmdBytes);

    let binPtr = 0;
    if (bin.length > 0) {
      binPtr = ex.aco_alloc(bin.length);
      new Uint8Array(ex.memory.buffer, binPtr, bin.length).set(bin);
    }

    const packed = ex.aco_exec(cmdPtr, cmdBytes.length, binPtr, bin.length);
    ex.aco_dealloc(cmdPtr, cmdBytes.length);
    if (bin.length > 0) {
      ex.aco_dealloc(binPtr, bin.length);
    }

    // packed is u64 BigInt: (outPtr << 32) | outLen
    const packedBig = typeof packed === "bigint" ? packed : BigInt(packed);
    const outPtr = Number(packedBig >> 32n);
    const outLen = Number(packedBig & 0xffffffffn);
    if (!outLen || outLen < 4) {
      if (outPtr) ex.aco_dealloc(outPtr, outLen);
      throw new Error("Empty WASM response frame.");
    }

    const memView = new Uint8Array(ex.memory.buffer, outPtr, outLen);
    const copy = new Uint8Array(outLen);
    copy.set(memView);
    ex.aco_dealloc(outPtr, outLen);

    const dv = new DataView(copy.buffer, copy.byteOffset, copy.byteLength);
    const metaLen = dv.getUint32(0, true);
    const metaStr = dec.decode(copy.subarray(4, 4 + metaLen));
    const meta = JSON.parse(metaStr);
    const payload = copy.slice(4 + metaLen);
    if (!meta.ok) {
      throw new Error(meta.error || "WASM error");
    }
    return { meta, bin: payload };
  }

  function createWorkerSource() {
    return `
      "use strict";
      let wasmInstance = null;
      const execOnInstance = ${execOnInstance.toString()};
      self.onmessage = async (ev) => {
        const msg = ev.data;
        try {
          if (msg.type === "init") {
            const res = await WebAssembly.instantiate(msg.wasmBytes, {});
            wasmInstance = res.instance;
            self.postMessage({ id: msg.id, ok: true });
          } else if (msg.type === "exec") {
            const out = execOnInstance(wasmInstance, msg.cmd, msg.bin ? new Uint8Array(msg.bin) : new Uint8Array(0));
            const outBuf = out.bin && out.bin.byteLength > 0 ? out.bin.buffer.slice(out.bin.byteOffset, out.bin.byteOffset + out.bin.byteLength) : new ArrayBuffer(0);
            if (outBuf.byteLength > 0) {
              try {
                self.postMessage({ id: msg.id, ok: true, meta: out.meta, bin: outBuf }, [outBuf]);
              } catch (_txErr) {
                self.postMessage({ id: msg.id, ok: true, meta: out.meta, bin: outBuf });
              }
            } else {
              self.postMessage({ id: msg.id, ok: true, meta: out.meta, bin: outBuf });
            }
          }
        } catch (err) {
          self.postMessage({ id: msg.id, ok: false, error: String(err && err.message ? err.message : err) });
        }
      };
    `;
  }

  const AcoEngine = {
    mode: "uninitialized", // "uninitialized" | "initializing" | "worker" | "main" | "failed"
    _worker: null,
    _instance: null,
    _initPromise: null,
    _initError: null,
    _nextId: 1,
    _pending: new Map(),

    async _tryWorkerInit(wasmBytes) {
      if (typeof Worker === "undefined" || typeof Blob === "undefined" || typeof URL === "undefined") {
        throw new Error("Web Worker API unavailable");
      }
      const blob = new Blob([createWorkerSource()], { type: "application/javascript" });
      const url = URL.createObjectURL(blob);
      let worker = null;
      try {
        worker = new Worker(url);
        await new Promise((resolve, reject) => {
          let settled = false;
          const finish = (fn, val) => {
            if (settled) return;
            settled = true;
            clearTimeout(timer);
            fn(val);
          };
          const timer = setTimeout(() => {
            finish(reject, new Error("Worker init timeout (1000ms)"));
          }, 1000);

          worker.onmessage = (ev) => {
            const d = ev.data;
            if (d && d.id === 0) {
              if (d.ok) finish(resolve);
              else finish(reject, new Error(d.error || "Worker init failed"));
              return;
            }
            const p = this._pending.get(d && d.id);
            if (p) {
              this._pending.delete(d.id);
              if (d.ok) p.resolve({ meta: d.meta, bin: new Uint8Array(d.bin || 0) });
              else p.reject(new Error(d.error));
            }
          };
          worker.onerror = (e) => {
            finish(reject, new Error((e && e.message) || "Worker error"));
          };
          const copy = wasmBytes.slice().buffer;
          try {
            worker.postMessage({ id: 0, type: "init", wasmBytes: copy }, [copy]);
          } catch (_postErr) {
            worker.postMessage({ id: 0, type: "init", wasmBytes: wasmBytes.slice().buffer });
          }
        });
        this._worker = worker;
        this.mode = "worker";
        return this.mode;
      } catch (err) {
        if (worker) {
          try { worker.terminate(); } catch (_tErr) {}
        }
        throw err;
      } finally {
        try { URL.revokeObjectURL(url); } catch (_rErr) {}
      }
    },

    init(forceRetry) {
      if (this._worker || this._instance) {
        return Promise.resolve(this.mode);
      }
      if (this._initPromise && !forceRetry) {
        return this._initPromise;
      }
      this.mode = "initializing";
      this._initError = null;

      const p = (async () => {
        try {
          if (typeof WebAssembly !== "object" || typeof WebAssembly.instantiate !== "function") {
            throw new Error("WebAssembly is not supported or disabled in this browser context.");
          }
          const b64 = window.__ACO_WASM_B64__;
          if (!b64) {
            throw new Error("Inline WASM payload missing.");
          }
          const wasmBytes = decodeBase64(b64);

          // Try Blob Web Worker first (1s timeout, terminates cleanly, revokes URL in finally)
          try {
            return await this._tryWorkerInit(wasmBytes);
          } catch (_workerErr) {
            // Fall through cleanly to main-thread WASM (Safari file://, sandboxed iframe, blocked Worker)
          }

          const res = await WebAssembly.instantiate(wasmBytes, {});
          this._instance = res.instance;
          this.mode = "main";
          return this.mode;
        } catch (err) {
          const wrapped = formatUnavailableError(err);
          this._initError = wrapped;
          this.mode = "failed";
          throw wrapped;
        }
      })();

      this._initPromise = p;
      // Clear in-flight handle only on failure so retry can re-attempt if caller passes forceRetry
      p.catch(() => {
        if (this._initPromise === p) {
          this._initPromise = null;
        }
      });
      return p;
    },

    async exec(cmd, binBytes) {
      if (!this._worker && !this._instance) {
        if (this._initError && !this._initPromise) {
          throw this._initError;
        }
        await (this._initPromise || this.init());
      }
      if (!this._worker && !this._instance) {
        throw this._initError || formatUnavailableError(new Error("Engine failed to start."));
      }

      const bin = binBytes instanceof Uint8Array ? binBytes : new Uint8Array(0);
      if (this._worker) {
        const id = this._nextId++;
        const buf = bin.byteLength > 0 ? bin.slice().buffer : new ArrayBuffer(0);
        return new Promise((resolve, reject) => {
          this._pending.set(id, { resolve, reject });
          if (buf.byteLength > 0) {
            try {
              this._worker.postMessage({ id, type: "exec", cmd, bin: buf }, [buf]);
            } catch (_txErr) {
              this._worker.postMessage({ id, type: "exec", cmd, bin: bin.slice().buffer });
            }
          } else {
            this._worker.postMessage({ id, type: "exec", cmd, bin: buf });
          }
        });
      }
      return execOnInstance(this._instance, cmd, bin);
    }
  };

  window.AcoEngine = AcoEngine;
})();
