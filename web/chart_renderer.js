/**
 * High-performance JMP Graph Builder renderer:
 * - WebGL2 scatter layer for large point clouds (>10k points, smooth 60 FPS)
 * - HiDPI Canvas2D layer for axes, ticks, stepped spec lines, Box Plots, LOESS,
 *   OLS + 95% CI bands, Histograms, KDE, Heatmaps, hover crosshair, box/lasso overlay
 * - JMP drag-to-stretch X/Y axes, scroll zoom, pan, double-click reset
 * - Export high-DPI PNG (for direct download or PPTX slides) and vector SVG
 */
(function () {
  "use strict";

  const PALETTE = [
    "#2563eb", "#059669", "#d97706", "#7c3aed", "#0891b2",
    "#db2777", "#65a30d", "#ea580c", "#4f46e5", "#0d9488"
  ];

  function createGlProgram(gl) {
    const vsSrc = `#version 300 es
      in vec2 a_pos;
      in float a_flag;
      in float a_ov;
      uniform vec2 u_min;
      uniform vec2 u_max;
      uniform vec4 u_vp; // x, y, w, h in clip [-1, 1]
      uniform float u_ptSize;
      out vec4 v_color;
      uniform vec3 u_palette[10];
      void main() {
        vec2 t = (a_pos - u_min) / max(u_max - u_min, vec2(1e-9));
        vec2 ndc = u_vp.xy + t * u_vp.zw;
        gl_Position = vec4(ndc, 0.0, 1.0);
        int fl = int(a_flag + 0.5);
        bool isOos = (fl & 1) != 0;
        bool isSel = (fl & 2) != 0;
        gl_PointSize = isSel ? u_ptSize + 3.0 : (isOos ? u_ptSize + 1.5 : u_ptSize);
        int oi = int(a_ov + 0.5) % 10;
        vec3 base = u_palette[oi];
        if (isOos) base = vec3(0.86, 0.15, 0.15);
        if (isSel) base = vec3(0.96, 0.62, 0.04);
        v_color = vec4(base, isSel ? 0.95 : (isOos ? 0.9 : 0.62));
      }`;
    const fsSrc = `#version 300 es
      precision mediump float;
      in vec4 v_color;
      out vec4 outColor;
      void main() {
        vec2 d = gl_PointCoord - vec2(0.5);
        if (dot(d, d) > 0.25) discard;
        outColor = v_color;
      }`;
    const vs = gl.createShader(gl.VERTEX_SHADER);
    gl.shaderSource(vs, vsSrc);
    gl.compileShader(vs);
    if (!gl.getShaderParameter(vs, gl.COMPILE_STATUS)) return null;

    const fs = gl.createShader(gl.FRAGMENT_SHADER);
    gl.shaderSource(fs, fsSrc);
    gl.compileShader(fs);
    if (!gl.getShaderParameter(fs, gl.COMPILE_STATUS)) return null;

    const prog = gl.createProgram();
    gl.attachShader(prog, vs);
    gl.attachShader(prog, fs);
    gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) return null;
    return prog;
  }

  function hexToVec3(hex) {
    const n = parseInt(hex.slice(1), 16);
    return [((n >> 16) & 255) / 255, ((n >> 8) & 255) / 255, (n & 255) / 255];
  }

  function fmtTick(v) {
    if (!Number.isFinite(v)) return "";
    const av = Math.abs(v);
    if (av === 0) return "0";
    if (av >= 1e5 || av < 1e-3) return v.toExponential(2);
    if (av >= 100) return v.toFixed(1).replace(/\.0$/, "");
    if (av >= 1) return v.toFixed(2).replace(/\.?0+$/, "");
    return v.toFixed(3).replace(/\.?0+$/, "");
  }

  function niceTicks(lo, hi, maxTicks) {
    const span = hi - lo;
    if (!(span > 0) || !Number.isFinite(span)) return [lo];
    const rough = span / Math.max(2, maxTicks);
    const pow10 = Math.pow(10, Math.floor(Math.log10(rough)));
    const err = rough / pow10;
    const step = err >= 7 ? 10 * pow10 : err >= 3 ? 5 * pow10 : err >= 1.5 ? 2 * pow10 : pow10;
    const start = Math.ceil(lo / step) * step;
    const ticks = [];
    for (let v = start; v <= hi + step * 1e-6 && ticks.length < 30; v += step) {
      ticks.push(Math.abs(v) < step * 1e-9 ? 0 : v);
    }
    return ticks;
  }

  class ChartRenderer {
    constructor(canvasGl, canvas2d, tooltipEl, callbacks) {
      this.glCanvas = canvasGl;
      this.c2d = canvas2d;
      this.ctx = canvas2d.getContext("2d");
      this.tooltip = tooltipEl;
      this.cb = callbacks || {};

      this.gl = null;
      this.glProg = null;
      try {
        this.gl = canvasGl.getContext("webgl2", { antialias: true, alpha: true, preserveDrawingBuffer: true });
        if (this.gl) {
          this.glProg = createGlProgram(this.gl);
        }
      } catch (_e) {
        this.gl = null;
      }

      this.meta = null;
      this.buf = null;
      this.xArr = null;
      this.yArr = null;
      this.rArr = null;
      this.fArr = null;
      this.oArr = null;

      this.viewRange = null; // { xmin, xmax, ymin, ymax }
      this.undoStack = [];
      this.redoStack = [];
      this.tool = "hover";
      this.dark = false;
      this.panelRects = [];
      this.drag = null;
      this.lastHoverPt = null;

      this._bindEvents();
    }

    setTheme(isDark) {
      this.dark = !!isDark;
      this.render();
    }

    setTool(tool) {
      this.tool = tool || "hover";
      this.c2d.style.cursor = this.tool === "pan" ? "grab" : this.tool === "hover" ? "crosshair" : "cell";
    }

    setData(meta, binUint8) {
      this.meta = meta;
      const ab = binUint8.buffer.slice(binUint8.byteOffset, binUint8.byteOffset + binUint8.byteLength);
      this.buf = ab;
      const n = meta.total_points_rendered || 0;
      this.xArr = new Float32Array(ab, meta.x_byte_offset, n);
      this.yArr = new Float32Array(ab, meta.y_byte_offset, n);
      this.rArr = new Uint32Array(ab, meta.row_byte_offset, n);
      this.fArr = new Uint8Array(ab, meta.flags_byte_offset, n);
      this.oArr = new Uint8Array(ab, meta.overlay_byte_offset, n);

      this.viewRange = {
        xmin: meta.x_min,
        xmax: meta.x_max,
        ymin: meta.y_min,
        ymax: meta.y_max
      };
      this.render();
    }

    _pushUndo() {
      if (!this.viewRange) return;
      this.undoStack.push({ ...this.viewRange });
      if (this.undoStack.length > 40) this.undoStack.shift();
      this.redoStack = [];
    }

    undo() {
      if (!this.undoStack.length) return;
      this.redoStack.push({ ...this.viewRange });
      this.viewRange = this.undoStack.pop();
      this.render();
    }

    redo() {
      if (!this.redoStack.length) return;
      this.undoStack.push({ ...this.viewRange });
      this.viewRange = this.redoStack.pop();
      this.render();
    }

    resetAxes() {
      if (!this.meta) return;
      this._pushUndo();
      this.viewRange = {
        xmin: this.meta.x_min,
        xmax: this.meta.x_max,
        ymin: this.meta.y_min,
        ymax: this.meta.y_max
      };
      this.render();
    }

    _resize() {
      const rect = this.c2d.parentElement.getBoundingClientRect();
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const w = Math.max(200, Math.floor(rect.width));
      const h = Math.max(200, Math.floor(rect.height));
      if (this.c2d.width !== Math.floor(w * dpr) || this.c2d.height !== Math.floor(h * dpr)) {
        this.c2d.width = Math.floor(w * dpr);
        this.c2d.height = Math.floor(h * dpr);
        this.glCanvas.width = Math.floor(w * dpr);
        this.glCanvas.height = Math.floor(h * dpr);
      }
      return { w, h, dpr };
    }

    _computePanelRects(w, h) {
      if (!this.meta) return [];
      const nCols = Math.max(1, this.meta.group_x_labels.length);
      const nRows = Math.max(1, this.meta.group_y_labels.length);
      const margin = {
        left: 62,
        right: this.meta.overlay_labels.length > 1 ? 116 : 24,
        top: this.meta.group_x_labels[0] ? 38 : 26,
        bottom: this.meta.x_is_categorical ? 64 : 46
      };
      const gapX = 12;
      const gapY = 20;
      const availW = Math.max(60, w - margin.left - margin.right - gapX * (nCols - 1));
      const availH = Math.max(60, h - margin.top - margin.bottom - gapY * (nRows - 1));
      const pw = availW / nCols;
      const ph = availH / nRows;
      const rects = [];
      for (const p of this.meta.panels) {
        rects.push({
          panel: p,
          x: margin.left + p.col_idx * (pw + gapX),
          y: margin.top + p.row_idx * (ph + gapY),
          w: pw,
          h: ph
        });
      }
      return rects;
    }

    _dataToPx(r, x, y) {
      const vr = this.viewRange;
      const px = r.x + ((x - vr.xmin) / (vr.xmax - vr.xmin)) * r.w;
      const py = r.y + r.h - ((y - vr.ymin) / (vr.ymax - vr.ymin)) * r.h;
      return [px, py];
    }

    _pxToData(r, px, py) {
      const vr = this.viewRange;
      const x = vr.xmin + ((px - r.x) / r.w) * (vr.xmax - vr.xmin);
      const y = vr.ymin + ((r.y + r.h - py) / r.h) * (vr.ymax - vr.ymin);
      return [x, y];
    }

    _renderGlPoints(w, h, dpr) {
      const gl = this.gl;
      if (!gl || !this.glProg) return false;
      const useGl = this.meta && this.meta.total_points_rendered > 10000;
      gl.viewport(0, 0, this.glCanvas.width, this.glCanvas.height);
      gl.clearColor(0, 0, 0, 0);
      gl.clear(gl.COLOR_BUFFER_BIT);
      if (!useGl) return false;

      const prog = this.glProg;
      gl.useProgram(prog);
      gl.enable(gl.BLEND);
      gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);

      const flatPal = new Float32Array(PALETTE.flatMap(hexToVec3));
      gl.uniform3fv(gl.getUniformLocation(prog, "u_palette"), flatPal);
      gl.uniform2f(gl.getUniformLocation(prog, "u_min"), this.viewRange.xmin, this.viewRange.ymin);
      gl.uniform2f(gl.getUniformLocation(prog, "u_max"), this.viewRange.xmax, this.viewRange.ymax);
      gl.uniform1f(gl.getUniformLocation(prog, "u_ptSize"), 3.6 * dpr);

      const n = this.meta.total_points_rendered;
      const posData = new Float32Array(n * 2);
      const flData = new Float32Array(n);
      const ovData = new Float32Array(n);
      for (let i = 0; i < n; i++) {
        posData[i * 2] = this.xArr[i];
        posData[i * 2 + 1] = this.yArr[i];
        flData[i] = this.fArr[i];
        ovData[i] = this.oArr[i];
      }

      const bPos = gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER, bPos);
      gl.bufferData(gl.ARRAY_BUFFER, posData, gl.STREAM_DRAW);
      const locPos = gl.getAttribLocation(prog, "a_pos");
      gl.enableVertexAttribArray(locPos);
      gl.vertexAttribPointer(locPos, 2, gl.FLOAT, false, 0, 0);

      const bFl = gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER, bFl);
      gl.bufferData(gl.ARRAY_BUFFER, flData, gl.STREAM_DRAW);
      const locFl = gl.getAttribLocation(prog, "a_flag");
      gl.enableVertexAttribArray(locFl);
      gl.vertexAttribPointer(locFl, 1, gl.FLOAT, false, 0, 0);

      const bOv = gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER, bOv);
      gl.bufferData(gl.ARRAY_BUFFER, ovData, gl.STREAM_DRAW);
      const locOv = gl.getAttribLocation(prog, "a_ov");
      gl.enableVertexAttribArray(locOv);
      gl.vertexAttribPointer(locOv, 1, gl.FLOAT, false, 0, 0);

      const vpLoc = gl.getUniformLocation(prog, "u_vp");
      for (const pr of this.panelRects) {
        const p = pr.panel;
        if (!p.pt_count) continue;
        const vx0 = (pr.x / w) * 2 - 1;
        const vw = (pr.w / w) * 2;
        const vy0 = 1 - ((pr.y + pr.h) / h) * 2;
        const vh = (pr.h / h) * 2;
        gl.uniform4f(vpLoc, vx0, vy0, vw, vh);
        gl.scissor(
          Math.floor(pr.x * dpr),
          Math.floor((h - pr.y - pr.h) * dpr),
          Math.floor(pr.w * dpr),
          Math.floor(pr.h * dpr)
        );
        gl.enable(gl.SCISSOR_TEST);
        gl.drawArrays(gl.POINTS, p.pt_offset, p.pt_count);
      }
      gl.disable(gl.SCISSOR_TEST);
      gl.deleteBuffer(bPos);
      gl.deleteBuffer(bFl);
      gl.deleteBuffer(bOv);
      return true;
    }

    render() {
      const { w, h, dpr } = this._resize();
      const ctx = this.ctx;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, w, h);

      const fg = this.dark ? "#e5edf8" : "#142033";
      const muted = this.dark ? "#93a4bc" : "#5b6b82";
      const gridCol = this.dark ? "rgba(148,163,184,0.16)" : "rgba(15,23,42,0.08)";
      const borderCol = this.dark ? "#334155" : "#cbd5e1";

      if (!this.meta || !this.viewRange) {
        ctx.fillStyle = muted;
        ctx.font = "14px sans-serif";
        ctx.textAlign = "center";
        ctx.fillText("Load data or click Demo 50k, then choose X and Y zones.", w / 2, h / 2);
        return;
      }

      this.panelRects = this._computePanelRects(w, h);
      const glUsed = this._renderGlPoints(w, h, dpr);
      const vr = this.viewRange;

      const xTicks = this.meta.x_is_categorical
        ? this.meta.x_categories.map((_, i) => i)
        : niceTicks(vr.xmin, vr.xmax, Math.max(4, Math.floor(w / 140)));
      const yTicks = niceTicks(vr.ymin, vr.ymax, Math.max(4, Math.floor(h / 90)));

      for (const pr of this.panelRects) {
        const p = pr.panel;
        // Panel background frame
        ctx.fillStyle = this.dark ? "rgba(17,26,46,0.55)" : "rgba(255,255,255,0.65)";
        ctx.fillRect(pr.x, pr.y, pr.w, pr.h);

        // Clip panel contents
        ctx.save();
        ctx.beginPath();
        ctx.rect(pr.x, pr.y, pr.w, pr.h);
        ctx.clip();

        // Gridlines
        ctx.strokeStyle = gridCol;
        ctx.lineWidth = 1;
        for (const tv of yTicks) {
          const [, py] = this._dataToPx(pr, vr.xmin, tv);
          ctx.beginPath();
          ctx.moveTo(pr.x, py);
          ctx.lineTo(pr.x + pr.w, py);
          ctx.stroke();
        }
        if (!this.meta.x_is_categorical) {
          for (const tv of xTicks) {
            const [px] = this._dataToPx(pr, tv, vr.ymin);
            ctx.beginPath();
            ctx.moveTo(px, pr.y);
            ctx.lineTo(px, pr.y + pr.h);
            ctx.stroke();
          }
        }

        // Heatmap layer
        if (p.heatmap && p.heatmap.max_val > 0) {
          const hm = p.heatmap;
          for (let ry = 0; ry < hm.ny; ry++) {
            for (let cx = 0; cx < hm.nx; cx++) {
              const val = hm.grid[ry * hm.nx + cx];
              if (!(val > 0)) continue;
              const t = Math.min(1, Math.sqrt(val / hm.max_val));
              const [px0, py1] = this._dataToPx(pr, hm.x_edges[cx], hm.y_edges[ry]);
              const [px1, py0] = this._dataToPx(pr, hm.x_edges[cx + 1], hm.y_edges[ry + 1]);
              ctx.fillStyle = `rgba(37, 99, 235, ${(0.08 + 0.72 * t).toFixed(2)})`;
              ctx.fillRect(px0, py0, Math.max(1, px1 - px0), Math.max(1, py1 - py0));
            }
          }
        }

        // Histogram layer (horizontal on Y or vertical distribution along Y)
        for (const hist of p.histograms) {
          const maxC = Math.max(1, ...hist.counts);
          ctx.fillStyle = "rgba(37, 99, 235, 0.28)";
          ctx.strokeStyle = "rgba(37, 99, 235, 0.7)";
          ctx.lineWidth = 1;
          for (let i = 0; i < hist.counts.length; i++) {
            const [, py1] = this._dataToPx(pr, vr.xmin, hist.edges[i]);
            const [, py0] = this._dataToPx(pr, vr.xmin, hist.edges[i + 1]);
            const bw = (hist.counts[i] / maxC) * (pr.w * 0.42);
            ctx.fillRect(pr.x, py0, bw, Math.max(1, py1 - py0));
            ctx.strokeRect(pr.x, py0, bw, Math.max(1, py1 - py0));
          }
        }

        // Canvas2D Scatter fallback (<=10k points or when WebGL2 unavailable)
        if (!glUsed && p.pt_count > 0) {
          const start = p.pt_offset;
          const end = start + p.pt_count;
          for (let i = start; i < end; i++) {
            const [px, py] = this._dataToPx(pr, this.xArr[i], this.yArr[i]);
            const fl = this.fArr[i];
            const isOos = (fl & 1) !== 0;
            const isSel = (fl & 2) !== 0;
            const col = isSel ? "#f59e0b" : isOos ? "#dc2626" : PALETTE[this.oArr[i] % PALETTE.length];
            ctx.fillStyle = col;
            ctx.globalAlpha = isSel ? 0.96 : isOos ? 0.92 : 0.65;
            ctx.beginPath();
            ctx.arc(px, py, isSel ? 4.2 : isOos ? 3.2 : 2.5, 0, Math.PI * 2);
            ctx.fill();
          }
          ctx.globalAlpha = 1;
        }

        // Box plots
        for (const b of p.boxes) {
          const [cx] = this._dataToPx(pr, b.x_pos, vr.ymin);
          const halfW = this.meta.x_is_categorical
            ? Math.max(6, Math.min(28, (pr.w / Math.max(1, this.meta.x_categories.length)) * (this.meta.overlay_labels.length > 1 ? 0.28 / this.meta.overlay_labels.length : 0.24)))
            : 18;
          const [, yQ1] = this._dataToPx(pr, 0, b.q1);
          const [, yMed] = this._dataToPx(pr, 0, b.median);
          const [, yQ3] = this._dataToPx(pr, 0, b.q3);
          const [, yWlo] = this._dataToPx(pr, 0, b.whisker_low);
          const [, yWhi] = this._dataToPx(pr, 0, b.whisker_high);
          const [, yMean] = this._dataToPx(pr, 0, b.mean);
          const col = PALETTE[b.overlay_idx % PALETTE.length];

          ctx.strokeStyle = col;
          ctx.lineWidth = 1.4;
          // Whiskers
          ctx.beginPath();
          ctx.moveTo(cx, yWhi);
          ctx.lineTo(cx, yQ3);
          ctx.moveTo(cx, yQ1);
          ctx.lineTo(cx, yWlo);
          ctx.moveTo(cx - halfW * 0.5, yWhi);
          ctx.lineTo(cx + halfW * 0.5, yWhi);
          ctx.moveTo(cx - halfW * 0.5, yWlo);
          ctx.lineTo(cx + halfW * 0.5, yWlo);
          ctx.stroke();

          // Box fill
          ctx.fillStyle = this.dark ? "rgba(15,23,42,0.65)" : "rgba(255,255,255,0.72)";
          ctx.fillRect(cx - halfW, yQ3, halfW * 2, Math.max(1, yQ1 - yQ3));
          ctx.strokeRect(cx - halfW, yQ3, halfW * 2, Math.max(1, yQ1 - yQ3));

          // Median
          ctx.lineWidth = 2.2;
          ctx.beginPath();
          ctx.moveTo(cx - halfW, yMed);
          ctx.lineTo(cx + halfW, yMed);
          ctx.stroke();

          // Mean diamond
          ctx.fillStyle = col;
          ctx.beginPath();
          ctx.moveTo(cx, yMean - 4);
          ctx.lineTo(cx + 4, yMean);
          ctx.lineTo(cx, yMean + 4);
          ctx.lineTo(cx - 4, yMean);
          ctx.closePath();
          ctx.fill();
        }

        // Curves: line, loess, ols (+95% CI), kde
        for (const cv of p.curves) {
          const col = PALETTE[cv.overlay_idx % PALETTE.length];
          if (cv.kind === "ols" && cv.ci_low && cv.ci_low.length === cv.x.length) {
            ctx.fillStyle = col;
            ctx.globalAlpha = 0.14;
            ctx.beginPath();
            for (let i = 0; i < cv.x.length; i++) {
              const [px, py] = this._dataToPx(pr, cv.x[i], cv.ci_high[i]);
              if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
            }
            for (let i = cv.x.length - 1; i >= 0; i--) {
              const [px, py] = this._dataToPx(pr, cv.x[i], cv.ci_low[i]);
              ctx.lineTo(px, py);
            }
            ctx.closePath();
            ctx.fill();
            ctx.globalAlpha = 1;
          }

          if (cv.kind === "kde") {
            // Draw vertical density curve on left edge scaled to 35% of panel width
            const maxD = Math.max(1e-9, ...cv.y);
            ctx.strokeStyle = col;
            ctx.lineWidth = 2;
            ctx.beginPath();
            for (let i = 0; i < cv.x.length; i++) {
              const [, py] = this._dataToPx(pr, vr.xmin, cv.x[i]);
              const px = pr.x + (cv.y[i] / maxD) * (pr.w * 0.35);
              if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
            }
            ctx.stroke();
            continue;
          }

          ctx.strokeStyle = cv.kind === "loess" ? (this.dark ? "#fbbf24" : "#d97706") : col;
          ctx.lineWidth = cv.kind === "loess" ? 2.4 : 2.0;
          ctx.setLineDash(cv.kind === "ols" ? [6, 3] : []);
          ctx.beginPath();
          for (let i = 0; i < cv.x.length; i++) {
            const [px, py] = this._dataToPx(pr, cv.x[i], cv.y[i]);
            if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
          }
          ctx.stroke();
          ctx.setLineDash([]);
        }

        // Stepped / horizontal Spec Lines
        const drawSpec = (segs, color, dash, tag) => {
          if (!segs || !segs.length) return;
          ctx.strokeStyle = color;
          ctx.lineWidth = 1.6;
          ctx.setLineDash(dash);
          ctx.beginPath();
          for (const seg of segs) {
            const [x0, y0] = this._dataToPx(pr, seg.x0, seg.y);
            const [x1] = this._dataToPx(pr, seg.x1, seg.y);
            ctx.moveTo(x0, y0);
            ctx.lineTo(x1, y0);
          }
          ctx.stroke();
          ctx.setLineDash([]);
          const last = segs[segs.length - 1];
          const [, ty] = this._dataToPx(pr, last.x1, last.y);
          ctx.fillStyle = color;
          ctx.font = "bold 10px sans-serif";
          ctx.textAlign = "right";
          ctx.fillText(`${tag} ${fmtTick(last.y)}`, pr.x + pr.w - 4, Math.max(pr.y + 10, ty - 3));
        };
        drawSpec(p.spec_lines.usl, "#dc2626", [6, 4], "USL");
        drawSpec(p.spec_lines.nominal, "#16a34a", [2, 3], "NOM");
        drawSpec(p.spec_lines.lsl, "#2563eb", [6, 4], "LSL");

        ctx.restore(); // end panel clip

        // Panel border
        ctx.strokeStyle = borderCol;
        ctx.lineWidth = 1;
        ctx.strokeRect(pr.x, pr.y, pr.w, pr.h);

        // Panel header title (Group X / Group Y)
        const titles = [];
        if (p.group_x_label) titles.push(p.group_x_label);
        if (p.group_y_label) titles.push(p.group_y_label);
        if (titles.length) {
          ctx.fillStyle = this.dark ? "#1e293b" : "#e2e8f0";
          ctx.fillRect(pr.x, pr.y - 18, pr.w, 18);
          ctx.strokeRect(pr.x, pr.y - 18, pr.w, 18);
          ctx.fillStyle = fg;
          ctx.font = "bold 11px sans-serif";
          ctx.textAlign = "center";
          ctx.fillText(titles.join(" · "), pr.x + pr.w / 2, pr.y - 5);
        }

        // Summary badge inside panel top-left
        const s = p.summary;
        if (s && s.n > 0) {
          const cpkTxt = s.cpk !== null && s.cpk !== undefined ? `  Cpk=${s.cpk.toFixed(2)}` : "";
          const badge = `N=${s.n}  μ=${fmtTick(s.mean)}  σ=${fmtTick(s.std)}${cpkTxt}  OOS=${s.oos_pct.toFixed(1)}%`;
          ctx.font = "10.5px sans-serif";
          const bw = ctx.measureText(badge).width + 10;
          ctx.fillStyle = this.dark ? "rgba(15,23,42,0.82)" : "rgba(248,250,252,0.88)";
          ctx.fillRect(pr.x + 6, pr.y + 6, bw, 17);
          ctx.strokeStyle = borderCol;
          ctx.strokeRect(pr.x + 6, pr.y + 6, bw, 17);
          ctx.fillStyle = s.oos_count > 0 ? "#dc2626" : fg;
          ctx.textAlign = "left";
          ctx.fillText(badge, pr.x + 11, pr.y + 18);
        }

        // Y-axis ticks on left column
        if (p.col_idx === 0) {
          ctx.fillStyle = muted;
          ctx.font = "10.5px sans-serif";
          ctx.textAlign = "right";
          for (const tv of yTicks) {
            const [, py] = this._dataToPx(pr, vr.xmin, tv);
            if (py < pr.y - 2 || py > pr.y + pr.h + 2) continue;
            ctx.fillText(fmtTick(tv), pr.x - 6, py + 3.5);
          }
        }

        // X-axis ticks on bottom row
        if (p.row_idx === this.meta.group_y_labels.length - 1) {
          ctx.fillStyle = muted;
          ctx.font = "10.5px sans-serif";
          if (this.meta.x_is_categorical) {
            const cats = this.meta.x_categories;
            const skip = Math.max(1, Math.ceil((cats.length * 46) / pr.w));
            for (let i = 0; i < cats.length; i += skip) {
              const [px] = this._dataToPx(pr, i, vr.ymin);
              if (px < pr.x || px > pr.x + pr.w) continue;
              ctx.save();
              ctx.translate(px, pr.y + pr.h + 8);
              if (cats.length > 6) {
                ctx.rotate(-0.45);
                ctx.textAlign = "right";
              } else {
                ctx.textAlign = "center";
              }
              const lbl = cats[i].length > 16 ? cats[i].slice(0, 15) + "…" : cats[i];
              ctx.fillText(lbl, 0, 8);
              ctx.restore();
            }
          } else {
            ctx.textAlign = "center";
            for (const tv of xTicks) {
              const [px] = this._dataToPx(pr, tv, vr.ymin);
              if (px < pr.x - 2 || px > pr.x + pr.w + 2) continue;
              ctx.fillText(fmtTick(tv), px, pr.y + pr.h + 15);
            }
          }
        }
      }

      // Axis Titles
      ctx.fillStyle = fg;
      ctx.font = "bold 12px sans-serif";
      ctx.textAlign = "center";
      ctx.fillText(this.meta.x_title || "", w / 2 - 20, h - 8);
      ctx.save();
      ctx.translate(15, h / 2);
      ctx.rotate(-Math.PI / 2);
      ctx.fillText(this.meta.y_title || "", 0, 0);
      ctx.restore();

      // Overlay Legend
      if (this.meta.overlay_labels.length > 1) {
        const lx = w - 104;
        let ly = 36;
        ctx.fillStyle = fg;
        ctx.font = "bold 11px sans-serif";
        ctx.textAlign = "left";
        ctx.fillText("Overlay", lx, ly - 10);
        ctx.font = "11px sans-serif";
        for (let i = 0; i < Math.min(18, this.meta.overlay_labels.length); i++) {
          ctx.fillStyle = PALETTE[i % PALETTE.length];
          ctx.fillRect(lx, ly - 7, 10, 10);
          ctx.fillStyle = fg;
          const lbl = this.meta.overlay_labels[i];
          ctx.fillText(lbl.length > 13 ? lbl.slice(0, 12) + "…" : lbl, lx + 14, ly + 2);
          ly += 16;
        }
      }

      // Active Box / Lasso selection overlay
      if (this.drag && (this.drag.kind === "box" || this.drag.kind === "lasso")) {
        ctx.save();
        ctx.strokeStyle = "#2563eb";
        ctx.fillStyle = "rgba(37,99,235,0.14)";
        ctx.lineWidth = 1.5;
        ctx.setLineDash([4, 3]);
        if (this.drag.kind === "box") {
          const x = Math.min(this.drag.x0, this.drag.curX);
          const y = Math.min(this.drag.y0, this.drag.curY);
          const bw = Math.abs(this.drag.curX - this.drag.x0);
          const bh = Math.abs(this.drag.curY - this.drag.y0);
          ctx.fillRect(x, y, bw, bh);
          ctx.strokeRect(x, y, bw, bh);
        } else if (this.drag.poly.length > 1) {
          ctx.beginPath();
          this.drag.poly.forEach(([px, py], i) => {
            if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
          });
          ctx.closePath();
          ctx.fill();
          ctx.stroke();
        }
        ctx.restore();
      }
    }

    _hitZone(px, py) {
      for (const pr of this.panelRects) {
        if (px >= pr.x && px <= pr.x + pr.w && py >= pr.y && py <= pr.y + pr.h) {
          return { kind: "plot", rect: pr };
        }
        if (px < pr.x && px >= 0 && py >= pr.y && py <= pr.y + pr.h) {
          return { kind: "y_axis", rect: pr };
        }
        if (py > pr.y + pr.h && px >= pr.x && px <= pr.x + pr.w) {
          return { kind: "x_axis", rect: pr };
        }
      }
      return null;
    }

    _bindEvents() {
      const getPos = (e) => {
        const b = this.c2d.getBoundingClientRect();
        return [e.clientX - b.left, e.clientY - b.top];
      };

      this.c2d.addEventListener("mousedown", (e) => {
        if (!this.meta || !this.viewRange) return;
        const [px, py] = getPos(e);
        const hz = this._hitZone(px, py);
        if (!hz) return;
        this._pushUndo();

        if (hz.kind === "x_axis" || hz.kind === "y_axis") {
          this.drag = { kind: hz.kind, rect: hz.rect, x0: px, y0: py, startRange: { ...this.viewRange } };
        } else if (e.shiftKey || this.tool === "pan") {
          this.drag = { kind: "pan", rect: hz.rect, x0: px, y0: py, startRange: { ...this.viewRange } };
        } else if (this.tool === "box") {
          this.drag = { kind: "box", rect: hz.rect, x0: px, y0: py, curX: px, curY: py };
        } else if (this.tool === "lasso") {
          this.drag = { kind: "lasso", rect: hz.rect, poly: [[px, py]] };
        }
      });

      window.addEventListener("mousemove", (e) => {
        if (!this.meta || !this.viewRange) return;
        const [px, py] = getPos(e);
        if (this.drag) {
          const d = this.drag;
          if (d.kind === "x_axis") {
            const dx = px - d.x0;
            const factor = Math.exp(-dx * 0.008);
            const sr = d.startRange;
            const mid = (sr.xmin + sr.xmax) * 0.5;
            const half = ((sr.xmax - sr.xmin) * 0.5) * factor;
            this.viewRange.xmin = mid - half;
            this.viewRange.xmax = mid + half;
            this.render();
          } else if (d.kind === "y_axis") {
            const dy = py - d.y0;
            const factor = Math.exp(dy * 0.008);
            const sr = d.startRange;
            const mid = (sr.ymin + sr.ymax) * 0.5;
            const half = ((sr.ymax - sr.ymin) * 0.5) * factor;
            this.viewRange.ymin = mid - half;
            this.viewRange.ymax = mid + half;
            this.render();
          } else if (d.kind === "pan") {
            const sr = d.startRange;
            const dx = ((px - d.x0) / d.rect.w) * (sr.xmax - sr.xmin);
            const dy = ((py - d.y0) / d.rect.h) * (sr.ymax - sr.ymin);
            this.viewRange.xmin = sr.xmin - dx;
            this.viewRange.xmax = sr.xmax - dx;
            this.viewRange.ymin = sr.ymin + dy;
            this.viewRange.ymax = sr.ymax + dy;
            this.render();
          } else if (d.kind === "box") {
            d.curX = px;
            d.curY = py;
            this.render();
          } else if (d.kind === "lasso") {
            d.poly.push([px, py]);
            this.render();
          }
          return;
        }

        // Hover tooltip
        const hz = this._hitZone(px, py);
        if (hz && hz.kind === "plot" && this.tool === "hover" && this.cb.onHover) {
          const [dx, dy] = this._pxToData(hz.rect, px, py);
          const xScale = hz.rect.w / (this.viewRange.xmax - this.viewRange.xmin);
          const yScale = hz.rect.h / (this.viewRange.ymax - this.viewRange.ymin);
          this.cb.onHover(dx, dy, xScale, yScale, e.clientX, e.clientY, hz.rect.panel);
        } else if (hz && (hz.kind === "x_axis" || hz.kind === "y_axis")) {
          this.c2d.style.cursor = hz.kind === "x_axis" ? "ew-resize" : "ns-resize";
          this.tooltip.style.display = "none";
        } else {
          this.c2d.style.cursor = this.tool === "pan" ? "grab" : this.tool === "hover" ? "crosshair" : "cell";
          this.tooltip.style.display = "none";
        }
      });

      window.addEventListener("mouseup", () => {
        if (!this.drag) return;
        const d = this.drag;
        this.drag = null;
        if (d.kind === "box" && this.cb.onSelectRegion) {
          const p0 = this._pxToData(d.rect, d.x0, d.y0);
          const p1 = this._pxToData(d.rect, d.curX, d.curY);
          this.cb.onSelectRegion("box", [p0, p1]);
        } else if (d.kind === "lasso" && d.poly.length >= 3 && this.cb.onSelectRegion) {
          const pts = d.poly.map(([px, py]) => this._pxToData(d.rect, px, py));
          this.cb.onSelectRegion("lasso", pts);
        }
        this.render();
      });

      this.c2d.addEventListener("wheel", (e) => {
        if (!this.meta || !this.viewRange) return;
        const [px, py] = getPos(e);
        const hz = this._hitZone(px, py);
        if (!hz || hz.kind !== "plot") return;
        e.preventDefault();
        this._pushUndo();
        const factor = e.deltaY > 0 ? 1.15 : 0.87;
        const [cx, cy] = this._pxToData(hz.rect, px, py);
        this.viewRange.xmin = cx + (this.viewRange.xmin - cx) * factor;
        this.viewRange.xmax = cx + (this.viewRange.xmax - cx) * factor;
        this.viewRange.ymin = cy + (this.viewRange.ymin - cy) * factor;
        this.viewRange.ymax = cy + (this.viewRange.ymax - cy) * factor;
        this.render();
      }, { passive: false });

      this.c2d.addEventListener("dblclick", () => this.resetAxes());
      window.addEventListener("resize", () => this.render());
    }

    showTooltip(clientX, clientY, hit) {
      if (!hit) {
        this.tooltip.style.display = "none";
        return;
      }
      const rect = this.c2d.parentElement.getBoundingClientRect();
      const rows = Object.entries(hit.fields || {})
        .map(([k, v]) => `<div><strong>${escapeHtml(k)}:</strong> ${escapeHtml(v)}</div>`)
        .join("");
      this.tooltip.innerHTML = `<div style="margin-bottom:3px;color:${hit.oos ? "#f87171" : "#60a5fa"};font-weight:700;">Row #${hit.row_idx + 1}${hit.oos ? " · OOS" : ""}</div>${rows}`;
      this.tooltip.style.left = `${Math.min(rect.width - 230, Math.max(8, clientX - rect.left + 14))}px`;
      this.tooltip.style.top = `${Math.min(rect.height - 160, Math.max(8, clientY - rect.top + 14))}px`;
      this.tooltip.style.display = "block";
    }

    async toPngBytes() {
      this.render();
      const out = document.createElement("canvas");
      out.width = this.c2d.width;
      out.height = this.c2d.height;
      const octx = out.getContext("2d");
      octx.fillStyle = this.dark ? "#111a2e" : "#ffffff";
      octx.fillRect(0, 0, out.width, out.height);
      if (this.meta && this.meta.total_points_rendered > 10000 && this.gl) {
        octx.drawImage(this.glCanvas, 0, 0);
      }
      octx.drawImage(this.c2d, 0, 0);
      const blob = await new Promise((resolve) => out.toBlob(resolve, "image/png"));
      const ab = await blob.arrayBuffer();
      return new Uint8Array(ab);
    }

    toSvgString() {
      if (!this.meta || !this.viewRange) return "";
      const w = 1000, h = 560;
      const rects = this._computePanelRects(w, h);
      const vr = this.viewRange;
      const parts = [
        `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" font-family="Arial,sans-serif">`,
        `<rect width="100%" height="100%" fill="#ffffff"/>`
      ];
      for (const pr of rects) {
        const p = pr.panel;
        parts.push(`<rect x="${pr.x}" y="${pr.y}" width="${pr.w}" height="${pr.h}" fill="#fff" stroke="#cbd5e1"/>`);
        const mapP = (x, y) => [
          (pr.x + ((x - vr.xmin) / (vr.xmax - vr.xmin)) * pr.w).toFixed(1),
          (pr.y + pr.h - ((y - vr.ymin) / (vr.ymax - vr.ymin)) * pr.h).toFixed(1)
        ];
        // Limit inline SVG circles to 4000 for crisp responsive files
        const step = Math.max(1, Math.ceil(p.pt_count / 4000));
        for (let i = p.pt_offset; i < p.pt_offset + p.pt_count; i += step) {
          const [cx, cy] = mapP(this.xArr[i], this.yArr[i]);
          const isOos = (this.fArr[i] & 1) !== 0;
          const col = isOos ? "#dc2626" : PALETTE[this.oArr[i] % PALETTE.length];
          parts.push(`<circle cx="${cx}" cy="${cy}" r="2.2" fill="${col}" fill-opacity="0.65"/>`);
        }
        for (const cv of p.curves) {
          if (cv.kind === "kde") continue;
          const d = cv.x.map((xv, i) => `${i === 0 ? "M" : "L"}${mapP(xv, cv.y[i]).join(",")}`).join(" ");
          parts.push(`<path d="${d}" fill="none" stroke="${cv.kind === "loess" ? "#d97706" : PALETTE[cv.overlay_idx % PALETTE.length]}" stroke-width="2"/>`);
        }
        for (const seg of p.spec_lines.usl) {
          const [x0, y0] = mapP(seg.x0, seg.y);
          const [x1] = mapP(seg.x1, seg.y);
          parts.push(`<line x1="${x0}" y1="${y0}" x2="${x1}" y2="${y0}" stroke="#dc2626" stroke-dasharray="6,4" stroke-width="1.6"/>`);
        }
        for (const seg of p.spec_lines.lsl) {
          const [x0, y0] = mapP(seg.x0, seg.y);
          const [x1] = mapP(seg.x1, seg.y);
          parts.push(`<line x1="${x0}" y1="${y0}" x2="${x1}" y2="${y0}" stroke="#2563eb" stroke-dasharray="6,4" stroke-width="1.6"/>`);
        }
      }
      parts.push(`<text x="${w / 2}" y="${h - 8}" text-anchor="middle" font-size="12" font-weight="bold">${escapeHtml(this.meta.x_title)}</text>`);
      parts.push(`</svg>`);
      return parts.join("\n");
    }
  }

  function escapeHtml(s) {
    return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }

  window.ChartRenderer = ChartRenderer;
})();
