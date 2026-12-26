/**
 * Offline WASM Bridge for Auto Charting Tool Web Edition.
 * Base64-decodes inline WASM bytes (zero fetch/CORS errors on file://),
 * tries a Blob Web Worker first, and falls back transparently to main-thread WASM.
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
            const transfer = out.bin && out.bin.byteLength > 0 ? [out.bin.buffer] : [];
            self.postMessage({ id: msg.id, ok: true, meta: out.meta, bin: out.bin.buffer }, transfer);
          }
        } catch (err) {
          self.postMessage({ id: msg.id, ok: false, error: String(err && err.message ? err.message : err) });
        }
      };
    `;
  }

  const AcoEngine = {
    mode: "uninitialized",
    _worker: null,
    _instance: null,
    _nextId: 1,
    _pending: new Map(),

    async init() {
      const b64 = window.__ACO_WASM_B64__;
      if (!b64) {
        throw new Error("Inline WASM payload missing.");
      }
      const wasmBytes = decodeBase64(b64);

      // Try Blob Web Worker first (works on HTTPS / localhost and permissive file://)
      try {
        if (typeof Worker !== "undefined" && typeof Blob !== "undefined" && typeof URL !== "undefined") {
          const blob = new Blob([createWorkerSource()], { type: "application/javascript" });
          const url = URL.createObjectURL(blob);
          const worker = new Worker(url);
          URL.revokeObjectURL(url);

          await new Promise((resolve, reject) => {
            const timer = setTimeout(() => reject(new Error("Worker init timeout")), 4000);
            worker.onmessage = (ev) => {
              const d = ev.data;
              if (d.id === 0) {
                clearTimeout(timer);
                if (d.ok) resolve();
                else reject(new Error(d.error || "Worker init failed"));
                return;
              }
              const p = this._pending.get(d.id);
              if (p) {
                this._pending.delete(d.id);
                if (d.ok) p.resolve({ meta: d.meta, bin: new Uint8Array(d.bin || 0) });
                else p.reject(new Error(d.error));
              }
            };
            worker.onerror = (e) => {
              clearTimeout(timer);
              reject(new Error(e.message || "Worker error"));
            };
            const copy = wasmBytes.slice().buffer;
            worker.postMessage({ id: 0, type: "init", wasmBytes: copy }, [copy]);
          });

          this._worker = worker;
          this.mode = "worker";
          return this.mode;
        }
      } catch (_err) {
        // Fallback to main-thread WASM (e.g. strict file:// opaque origin blocks Blob Workers)
      }

      const res = await WebAssembly.instantiate(wasmBytes, {});
      this._instance = res.instance;
      this.mode = "main";
      return this.mode;
    },

    async exec(cmd, binBytes) {
      const bin = binBytes instanceof Uint8Array ? binBytes : new Uint8Array(0);
      if (this._worker) {
        const id = this._nextId++;
        const buf = bin.byteLength > 0 ? bin.slice().buffer : new ArrayBuffer(0);
        return new Promise((resolve, reject) => {
          this._pending.set(id, { resolve, reject });
          this._worker.postMessage(
            { id, type: "exec", cmd, bin: buf },
            buf.byteLength > 0 ? [buf] : []
          );
        });
      }
      if (!this._instance) {
        throw new Error("AcoEngine not initialized.");
      }
      return execOnInstance(this._instance, cmd, bin);
    }
  };

  window.AcoEngine = AcoEngine;
})();
