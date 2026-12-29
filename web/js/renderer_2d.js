/**
 * Unified Dual-Layer HiDPI Canvas 2D Engine for JMP Graph Builder (ADR-008).
 * - Static layer (#gb-canvas-static): cached offscreen plot bitmap (all 21 elements, seamless gap=0 facets)
 * - Overlay layer (#gb-canvas-overlay): 60 FPS hover hit-test (pure client-side over typed arrays, zero WASM call),
 *   crosshair, ruler, box/lasso/brush/magnifier, drag-to-stretch axes, and 4-edge drop highlight overlays
 * - Shared vector-grade renderer for 300-DPI PNG, Vector SVG, pure-JS PDF 1.4, and Clipboard Copy Image
 */
(function () {
  "use strict";

  window.Aco = window.Aco || {};
  const { specLayout, axisDialog } = window.Aco;

  const _VENDOR_OVERLAY_PALETTE = ["#406EC8", "#C84B59", "#2E8B57", "#D97706", "#7C3AED", "#0891B2", "#BE185D", "#4B5563"];
  const OVERLAY_DARK = ["#60A5FA", "#F87171", "#4ADE80", "#C084FC", "#FBBF24", "#22D3EE", "#F472B6", "#A3E635", "#818CF8", "#2DD4BF"];

  function resolveOverlayColor(label, idx, pal) {
    const p = pal || {};
    const passCol = p.pass || "#1F5AA6";
    const failCol = p.fail || "#9E0B22";
    const list = (Array.isArray(p.overlay) && p.overlay.length) ? p.overlay : _VENDOR_OVERLAY_PALETTE;
    const low = String(label ?? "").trim().toLowerCase();
    if (low === "pass" || low === "ok" || low === "good" || low.startsWith("pass ") || low.endsWith(" pass")) {
      return passCol;
    }
    if (low === "fail" || low === "ng" || low === "oos" || low.startsWith("fail ") || low.endsWith(" fail")) {
      return failCol;
    }
    return list[(idx || 0) % list.length];
  }

  function themePalette(isDark, customColors) {
    const base = isDark
      ? {
          bg: "#0f172a",
          panelBg: "#0f172a",
          fg: "#f1f5f9",
          muted: "#94a3b8",
          grid: "rgba(148,163,184,0.16)",
          border: "#334155",
          hdrTier1: "#1e293b",
          hdrTier2: "#26354f",
          pass: "#60A5FA",
          passSoft: "#6489C4",
          fail: "#F43F5E",
          sel: "#FBBF24",
          spec: "#F87171",
          nom: "#4ADE80",
          boxFill: "#0f172a",
          captionBg: "rgba(15,23,42,0.88)",
          overlay: OVERLAY_DARK,
          tooltipBg: "#0f172a",
          tooltipFg: "#f8fafc",
          tooltipBorder: "#2b7cf6"
        }
      : {
          bg: "#ffffff",
          panelBg: "#ffffff",
          fg: "#111111",
          muted: "#555652",
          grid: "rgba(17,17,17,0.08)",
          border: "#D0D2D6",
          hdrTier1: "#D8D6C8",
          hdrTier2: "#EAE8DF",
          pass: "#1F5AA6",
          passSoft: "#9EB5DC",
          fail: "#9E0B22",
          sel: "#D97706",
          spec: "#C8372D",
          nom: "#166534",
          boxFill: "#ffffff",
          captionBg: "rgba(255,255,255,0.92)",
          overlay: _VENDOR_OVERLAY_PALETTE,
          tooltipBg: "#1f201e",
          tooltipFg: "#f7f8f3",
          tooltipBorder: "#3a3b37"
        };
    if (customColors) {
      if (customColors.pass) base.pass = customColors.pass;
      if (customColors.fail) base.fail = customColors.fail;
      if (customColors.sel) base.sel = customColors.sel;
    }
    return base;
  }

  function niceTicks(lo, hi, maxTicks) {
    const span = hi - lo;
    if (!(span > 0) || !Number.isFinite(span)) return [lo];
    const rough = span / Math.max(2, maxTicks);
    const pow10 = Math.pow(10, Math.floor(Math.log10(rough)));
    const err = rough / pow10;
    const step = err >= 7 ? 10 * pow10 : err >= 3 ? 5 * pow10 : err >= 1.5 ? 2 * pow10 : pow10;
    const start = Math.ceil((lo - 1e-12) / step) * step;
    const out = [];
    for (let v = start; v <= hi + step * 1e-6 && out.length < 30; v += step) {
      out.push(Math.abs(v) < step * 1e-9 ? 0 : v);
    }
    return out;
  }

  function hexToRgba(hex, alpha) {
    if (!hex || hex[0] !== "#") return hex;
    const n = parseInt(hex.slice(1), 16);
    return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${alpha})`;
  }

  function fmtTick(v) {
    return specLayout.fmtCompact(v);
  }

  /**
   * Pure-JS single-page PDF 1.4 generator embedding a JPEG stream (zero external libs).
   */
  function buildSinglePagePdfFromJpeg(jpegBytes, pxW, pxH) {
    const enc = new TextEncoder();
    const parts = [];
    const offsets = [];
    let cursor = 0;

    const pushBytes = (b) => {
      parts.push(b);
      cursor += b.length;
    };
    const pushStr = (s) => pushBytes(enc.encode(s));

    // Fit landscape letter (792 x 612 pt) preserving aspect ratio
    const maxW = 756;
    const maxH = 576;
    const ratio = Math.min(maxW / Math.max(1, pxW), maxH / Math.max(1, pxH));
    const drawW = (pxW * ratio).toFixed(2);
    const drawH = (pxH * ratio).toFixed(2);
    const pageW = Math.round(pxW * ratio + 36);
    const pageH = Math.round(pxH * ratio + 36);

    pushStr("%PDF-1.4\n%\xff\xff\xff\xff\n");

    const addObj = (id, bodyFn) => {
      offsets[id] = cursor;
      pushStr(`${id} 0 obj\n`);
      bodyFn();
      pushStr("\nendobj\n");
    };

    addObj(1, () => pushStr("<< /Type /Catalog /Pages 2 0 R >>"));
    addObj(2, () => pushStr("<< /Type /Pages /Kids [3 0 R] /Count 1 >>"));
    addObj(3, () => pushStr(
      `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ${pageW} ${pageH}] ` +
      `/Resources << /XObject << /Im0 4 0 R >> >> /Contents 5 0 R >>`
    ));
    addObj(4, () => {
      pushStr(
        `<< /Type /XObject /Subtype /Image /Width ${pxW} /Height ${pxH} ` +
        `/ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length ${jpegBytes.length} >>\nstream\n`
      );
      pushBytes(jpegBytes);
      pushStr("\nendstream");
    });
    const content = `q ${drawW} 0 0 ${drawH} 18 18 cm /Im0 Do Q`;
    addObj(5, () => {
      pushStr(`<< /Length ${content.length} >>\nstream\n${content}\nendstream`);
    });

    const xrefPos = cursor;
    pushStr("xref\n0 6\n0000000000 65535 f \n");
    for (let i = 1; i <= 5; i++) {
      pushStr(String(offsets[i]).padStart(10, "0") + " 00000 n \n");
    }
    pushStr(`trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n${xrefPos}\n%%EOF\n`);

    const out = new Uint8Array(cursor);
    let pos = 0;
    for (const p of parts) {
      out.set(p, pos);
      pos += p.length;
    }
    return out;
  }

  class DualLayerCanvasRenderer {
    constructor(staticCanvas, overlayCanvas, tooltipEl, callbacks) {
      this.staticC = staticCanvas;
      this.sCtx = staticCanvas.getContext("2d");
      this.overlayC = overlayCanvas;
      this.oCtx = overlayCanvas.getContext("2d");
      this.tooltip = tooltipEl;
      this.cb = callbacks || {};

      this.meta = null;
      this.buf = null;
      this.xArr = null;
      this.yArr = null;
      this.rArr = null;
      this.fArr = null;
      this.oArr = null;
      this.sizeArr = null;

      this.dark = false;
      this.tool = "arrow";
      this.viewRange = null;
      this.undoStack = [];
      this.redoStack = [];
      this.axisX = axisDialog.defaultAxisSettings();
      this.axisY = axisDialog.defaultAxisSettings();
      this.boxOptions = { show_outliers: true, box_style: "Outlier", width_prop: 0.55 };
      this.captionOptions = { stat: "Mean", decimals: 3, label: "Mean" };
      this.elements = new Set(["Points", "Box Plot"]);
      this.showSpecs = true;
      this.highlightedOverlay = null;
      this.customTitles = { main: null, x: null, y: null };
      this.customColors = null;
      this.dropZoneHover = null;

      this.panelRects = [];
      this.titleRects = {};
      this.drag = null;
      this.hoverPx = null;
      this.lastW = 600;
      this.lastH = 400;
      this.lastDpr = 1;
      this.staticDirty = true;
      this.hoverTimingMs = 0;

      if (!this.cb.headless) this._bindEvents();
    }

    setTheme(isDark) {
      this.dark = !!isDark;
      this.staticDirty = true;
      this.render();
    }

    setTool(tool) {
      this.tool = tool || "arrow";
      const cursors = {
        arrow: "default",
        hover: "default",
        help: "help",
        select: "crosshair",
        box: "crosshair",
        lasso: "crosshair",
        brush: "cell",
        scroller: "all-scroll",
        grabber: "grab",
        pan: "grab",
        magnifier: "zoom-in",
        crosshair: "crosshair",
        ruler: "crosshair"
      };
      this.overlayC.style.cursor = cursors[this.tool] || "default";
      this.renderOverlay();
    }

    setDropHighlight(edge) {
      if (this.dropZoneHover !== edge) {
        this.dropZoneHover = edge;
        this.renderOverlay();
      }
    }

    setOptions(opts) {
      if (!opts) return;
      if (opts.elements) this.elements = new Set(opts.elements);
      if (opts.showSpecs != null) this.showSpecs = !!opts.showSpecs;
      if (opts.boxOptions) this.boxOptions = { ...this.boxOptions, ...opts.boxOptions };
      if (opts.captionOptions) this.captionOptions = { ...this.captionOptions, ...opts.captionOptions };
      if (opts.axisX) this.axisX = axisDialog.cloneSettings(opts.axisX);
      if (opts.axisY) this.axisY = axisDialog.cloneSettings(opts.axisY);
      if (opts.customTitles) this.customTitles = { ...this.customTitles, ...opts.customTitles };
      if (opts.customColors !== undefined) this.customColors = opts.customColors;
      if (opts.highlightedOverlay !== undefined) this.highlightedOverlay = opts.highlightedOverlay;
      this.staticDirty = true;
      if (!this.cb.headless) this.render();
    }

    setData(meta, binUint8) {
      this.meta = meta;
      if (binUint8 && binUint8.byteLength > 0) {
        const ab = binUint8.buffer.slice(binUint8.byteOffset, binUint8.byteOffset + binUint8.byteLength);
        this.buf = ab;
        const n = meta.total_points_rendered || 0;
        this.xArr = new Float32Array(ab, meta.x_byte_offset || 0, n);
        this.yArr = new Float32Array(ab, meta.y_byte_offset || 0, n);
        this.rArr = new Uint32Array(ab, meta.row_byte_offset || 0, n);
        this.fArr = new Uint8Array(ab, meta.flags_byte_offset || 0, n);
        this.oArr = new Uint8Array(ab, meta.overlay_byte_offset || 0, n);
        this.sizeArr = meta.size_byte_offset != null
          ? new Float32Array(ab, meta.size_byte_offset, n)
          : null;
      } else {
        this.xArr = new Float32Array(0);
        this.yArr = new Float32Array(0);
        this.rArr = new Uint32Array(0);
        this.fArr = new Uint8Array(0);
        this.oArr = new Uint8Array(0);
        this.sizeArr = null;
      }

      const unionY = specLayout.computeUnionYRange(meta.y_min, meta.y_max, meta.panels, 0.13);
      this.viewRange = {
        xmin: this.axisX.min != null ? this.axisX.min : meta.x_min,
        xmax: this.axisX.max != null ? this.axisX.max : meta.x_max,
        ymin: this.axisY.min != null ? this.axisY.min : unionY.ymin,
        ymax: this.axisY.max != null ? this.axisY.max : unionY.ymax
      };
      this.staticDirty = true;
      this.render();
    }

    _pushUndo() {
      if (!this.viewRange) return;
      this.undoStack.push({ ...this.viewRange });
      if (this.undoStack.length > 40) this.undoStack.shift();
      this.redoStack = [];
    }

    undoView() {
      if (!this.undoStack.length) return false;
      this.redoStack.push({ ...this.viewRange });
      this.viewRange = this.undoStack.pop();
      this.staticDirty = true;
      this.render();
      return true;
    }

    redoView() {
      if (!this.redoStack.length) return false;
      this.undoStack.push({ ...this.viewRange });
      this.viewRange = this.redoStack.pop();
      this.staticDirty = true;
      this.render();
      return true;
    }

    resetAxes() {
      if (!this.meta) return;
      this._pushUndo();
      this.axisX.min = null;
      this.axisX.max = null;
      this.axisY.min = null;
      this.axisY.max = null;
      const unionY = specLayout.computeUnionYRange(this.meta.y_min, this.meta.y_max, this.meta.panels, 0.13);
      this.viewRange = {
        xmin: this.meta.x_min,
        xmax: this.meta.x_max,
        ymin: unionY.ymin,
        ymax: unionY.ymax
      };
      this.staticDirty = true;
      this.render();
    }

    getMainTitle() {
      if (this.customTitles.main) return this.customTitles.main;
      if (!this.meta) return "";
      const y = this.meta.y_title || "Y";
      const x = this.meta.x_title || "X";
      return `${y} & ${this.captionOptions.label || this.captionOptions.stat || "Mean"}(${y}) vs. ${x}`;
    }

    _resize() {
      const parent = this.staticC.parentElement;
      if (!parent) return { w: this.lastW, h: this.lastH, dpr: this.lastDpr };
      const rect = parent.getBoundingClientRect();
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const w = Math.max(220, Math.floor(rect.width));
      const h = Math.max(180, Math.floor(rect.height));
      const pw = Math.floor(w * dpr);
      const ph = Math.floor(h * dpr);
      if (this.staticC.width !== pw || this.staticC.height !== ph || w !== this.lastW || h !== this.lastH) {
        this.staticC.width = pw;
        this.staticC.height = ph;
        this.overlayC.width = pw;
        this.overlayC.height = ph;
        this.lastW = w;
        this.lastH = h;
        this.lastDpr = dpr;
        this.staticDirty = true;
      }
      return { w, h, dpr };
    }

    _valX(v) {
      if (this.axisX.scale === "Log" && v > 0) return Math.log10(v);
      return v;
    }

    _valY(v) {
      if (this.axisY.scale === "Log" && v > 0) return Math.log10(v);
      return v;
    }

    _effectiveRange() {
      const vr = this.viewRange || { xmin: 0, xmax: 1, ymin: 0, ymax: 1 };
      let xlo = this.axisX.min != null ? this.axisX.min : vr.xmin;
      let xhi = this.axisX.max != null ? this.axisX.max : vr.xmax;
      let ylo = this.axisY.min != null ? this.axisY.min : vr.ymin;
      let yhi = this.axisY.max != null ? this.axisY.max : vr.ymax;
      if (xhi <= xlo) xhi = xlo + 1;
      if (yhi <= ylo) yhi = ylo + 1;
      return { xmin: xlo, xmax: xhi, ymin: ylo, ymax: yhi };
    }

    _dataToPx(r, x, y) {
      const vr = r._vr || this._effectiveRange();
      const xMin = this.axisX.scale === "Log" ? Math.log10(Math.max(1e-9, vr.xmin)) : vr.xmin;
      const xMax = this.axisX.scale === "Log" ? Math.log10(Math.max(1e-9, vr.xmax)) : vr.xmax;
      const yMin = this.axisY.scale === "Log" ? Math.log10(Math.max(1e-9, vr.ymin)) : vr.ymin;
      const yMax = this.axisY.scale === "Log" ? Math.log10(Math.max(1e-9, vr.ymax)) : vr.ymax;
      let fx = (this._valX(x) - xMin) / Math.max(1e-9, xMax - xMin);
      let fy = (this._valY(y) - yMin) / Math.max(1e-9, yMax - yMin);
      if (this.axisX.reverse) fx = 1 - fx;
      if (this.axisY.reverse) fy = 1 - fy;
      return [r.x + fx * r.w, r.y + r.h - fy * r.h];
    }

    _pxToData(r, px, py) {
      const vr = r._vr || this._effectiveRange();
      let fx = (px - r.x) / Math.max(1, r.w);
      let fy = (r.y + r.h - py) / Math.max(1, r.h);
      if (this.axisX.reverse) fx = 1 - fx;
      if (this.axisY.reverse) fy = 1 - fy;
      let x = vr.xmin + fx * (vr.xmax - vr.xmin);
      let y = vr.ymin + fy * (vr.ymax - vr.ymin);
      if (this.axisX.scale === "Log") {
        const l0 = Math.log10(Math.max(1e-9, vr.xmin));
        const l1 = Math.log10(Math.max(1e-9, vr.xmax));
        x = Math.pow(10, l0 + fx * (l1 - l0));
      }
      if (this.axisY.scale === "Log") {
        const l0 = Math.log10(Math.max(1e-9, vr.ymin));
        const l1 = Math.log10(Math.max(1e-9, vr.ymax));
        y = Math.pow(10, l0 + fy * (l1 - l0));
      }
      return [x, y];
    }

    _computeGridDims() {
      const m = this.meta;
      if (!m) return { nCols: 1, nRows: 1, isWrap: false };
      if (m.wrap_cols && m.wrap_rows) {
        return { nCols: Math.max(1, m.wrap_cols), nRows: Math.max(1, m.wrap_rows), isWrap: true };
      }
      return {
        nCols: Math.max(1, (m.group_x_labels && m.group_x_labels.length) || 1),
        nRows: Math.max(1, (m.group_y_labels && m.group_y_labels.length) || 1),
        isWrap: false
      };
    }

    _drawScene(ctx, w, h, opts) {
      const o = opts || {};
      const pal = themePalette(o.forceLight ? false : this.dark, this.customColors);
      const debug = o.recordDebug ? specLayout.resetLayoutDebug() : null;

      ctx.fillStyle = pal.bg;
      ctx.fillRect(0, 0, w, h);

      if (!this.meta || !this.viewRange) {
        ctx.fillStyle = pal.muted;
        ctx.font = '13px -apple-system, BlinkMacSystemFont, "SF Pro Text", "Helvetica Neue", Arial, sans-serif';
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText("Load data or click Demo 50k, then drag columns into X / Y zones.", w / 2, h / 2);
        return { panelRects: [], titleRects: {} };
      }

      const m = this.meta;
      const vr = this._effectiveRange();
      const { nCols, nRows, isWrap } = this._computeGridDims();
      const hasGx = !isWrap && m.group_x_labels && m.group_x_labels.some(Boolean);
      const hasGy = !isWrap && m.group_y_labels && m.group_y_labels.some(Boolean);
      const includeLegend = !!o.includeLegend && m.overlay_labels && m.overlay_labels.length > 0;
      const legendW = includeLegend ? 114 : 0;

      // Pass 1: estimate outside-Y nominal label width so left margin never overlaps Y title
      const estYHeight = Math.max(80, h - 130);
      const estTop = 34 + (hasGx ? 22 : 0) + (isWrap ? 18 : 0);
      const rawYTicks = niceTicks(vr.ymin, vr.ymax, Math.max(4, Math.floor(estYHeight / (48 * nRows))));
      let nomExtraLeft = 0;
      if (this.showSpecs) {
        const allNoms = [];
        for (const p of m.panels) {
          if (p.spec_lines && p.spec_lines.nominal) allNoms.push(...p.spec_lines.nominal);
        }
        const probeNom = specLayout.placeNominalOutsideYAxis(ctx, allNoms, rawYTicks, vr, { x: 100, y: estTop, w: 100, h: estYHeight / nRows }, 9.5);
        nomExtraLeft = probeNom.maxLabelW;
      }

      // Compute bottom margin adaptively from X-axis label orientation/length
      const hasCats = m.x_is_categorical && Array.isArray(m.x_categories) && m.x_categories.length > 0;
      const maxCatChars = hasCats
        ? m.x_categories.reduce((mx, s) => Math.max(mx, String(s || "").length), 1)
        : 6;
      const availWEst = Math.max(120, w - 76 - nomExtraLeft - legendW);
      const xLayout = hasCats
        ? specLayout.computeAdaptiveAxisLayout(m.x_categories.length, availWEst / nCols, maxCatChars, { orientation: this.axisX.orientation })
        : { angleDeg: 0, fontPx: 10, stride: 1 };
      const rad = (xLayout.angleDeg * Math.PI) / 180;
      const bottomTickH = hasCats
        ? Math.min(96, Math.max(20, maxCatChars * xLayout.fontPx * 0.56 * Math.sin(rad) + xLayout.fontPx * 1.4 * Math.cos(rad) + 10))
        : 22;

      const margin = {
        left: Math.max(58, Math.round(52 + nomExtraLeft)),
        right: (hasGy ? 22 : 14) + legendW,
        top: 28 + (hasGx ? 20 : 0),
        bottom: Math.round(bottomTickH + 26)
      };

      const availW = Math.max(80, w - margin.left - margin.right);
      const availH = Math.max(80, h - margin.top - margin.bottom);
      const pw = availW / nCols;
      const ph = availH / nRows;

      // Seamless facets: gap = 0!
      const panelRects = m.panels.map((p) => ({
        panel: p,
        x: margin.left + p.col_idx * pw,
        y: margin.top + p.row_idx * ph,
        w: pw,
        h: ph,
        _vr: { ...vr }
      }));

      // Optional headroom expansion from spec label collision resolution (across all panels)
      let extraMin = 0;
      let extraMax = 0;
      const preSpecPlacements = new Map();
      if (this.showSpecs) {
        for (const pr of panelRects) {
          const res = specLayout.placeNonOverlappingSpecLabels(
            ctx, pr, pr.panel.spec_lines, vr,
            { nColsGrid: nCols, nRowsGrid: nRows, panelKey: `${pr.panel.row_idx},${pr.panel.col_idx}` }
          );
          preSpecPlacements.set(pr, res.placements);
          extraMin = Math.max(extraMin, res.extraMin);
          extraMax = Math.max(extraMax, res.extraMax);
        }
        if (this.axisY.min == null && this.axisY.max == null && (extraMin > 0 || extraMax > 0)) {
          vr.ymin -= extraMin;
          vr.ymax += extraMax;
          for (const pr of panelRects) {
            pr._vr = { ...vr };
            const res2 = specLayout.placeNonOverlappingSpecLabels(
              ctx, pr, pr.panel.spec_lines, vr,
              { nColsGrid: nCols, nRowsGrid: nRows, panelKey: `${pr.panel.row_idx},${pr.panel.col_idx}` }
            );
            preSpecPlacements.set(pr, res2.placements);
          }
        }
      }

      if (debug) {
        debug.unionYRange = { ymin: vr.ymin, ymax: vr.ymax };
        debug.panels = panelRects.map((pr) => ({ x: pr.x, y: pr.y, w: pr.w, h: pr.h, r: pr.panel.row_idx, c: pr.panel.col_idx }));
      }

      const titleRects = {};
      // Top Main Title
      const mainTitle = this.getMainTitle();
      ctx.fillStyle = pal.fg;
      ctx.font = '700 12.5px -apple-system, BlinkMacSystemFont, "SF Pro Text", "Helvetica Neue", Arial, sans-serif';
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      const mainTx = margin.left + availW * 0.5;
      const mainTy = 13;
      ctx.fillText(mainTitle, mainTx, mainTy);
      const mtW = ctx.measureText(mainTitle).width;
      titleRects.main = { x0: mainTx - mtW * 0.5 - 4, y0: 4, x1: mainTx + mtW * 0.5 + 4, y1: 22 };
      if (debug) debug.titles.push({ role: "main", text: mainTitle, ...titleRects.main });

      // Group X warm beige facet header strip
      if (hasGx) {
        for (let c = 0; c < nCols; c++) {
          const lx = margin.left + c * pw;
          const ly = margin.top - 18;
          ctx.fillStyle = pal.hdrTier1;
          ctx.fillRect(lx, ly, pw, 18);
          ctx.strokeStyle = pal.border;
          ctx.lineWidth = 1;
          ctx.strokeRect(lx, ly, pw, 18);
          ctx.fillStyle = pal.fg;
          ctx.font = '700 10.5px -apple-system, BlinkMacSystemFont, "SF Pro Text", "Helvetica Neue", Arial, sans-serif';
          ctx.textAlign = "center";
          ctx.textBaseline = "middle";
          ctx.fillText(String(m.group_x_labels[c] || ""), lx + pw * 0.5, ly + 9);
        }
      }

      // Group Y right-side facet header strip
      if (hasGy) {
        for (let r = 0; r < nRows; r++) {
          const rx = margin.left + availW;
          const ry = margin.top + r * ph;
          ctx.fillStyle = pal.hdrTier2;
          ctx.fillRect(rx, ry, 18, ph);
          ctx.strokeStyle = pal.border;
          ctx.lineWidth = 1;
          ctx.strokeRect(rx, ry, 18, ph);
          ctx.save();
          ctx.translate(rx + 9, ry + ph * 0.5);
          ctx.rotate(Math.PI / 2);
          ctx.fillStyle = pal.fg;
          ctx.font = '700 10.5px -apple-system, BlinkMacSystemFont, "SF Pro Text", "Helvetica Neue", Arial, sans-serif';
          ctx.textAlign = "center";
          ctx.textBaseline = "middle";
          ctx.fillText(String(m.group_y_labels[r] || ""), 0, 0);
          ctx.restore();
        }
      }

      const yTicks = niceTicks(vr.ymin, vr.ymax, ph < 68 ? 3 : Math.max(4, Math.floor(ph / 44)));
      const xTicksNum = !hasCats ? niceTicks(vr.xmin, vr.xmax, Math.max(4, Math.floor(pw / 76))) : [];

      for (const pr of panelRects) {
        const p = pr.panel;
        // Panel bg
        ctx.fillStyle = pal.panelBg;
        ctx.fillRect(pr.x, pr.y, pr.w, pr.h);

        // Wrap panel top strip
        const headerInset = isWrap && p.wrap_label ? 16 : 0;
        const inner = headerInset ? { ...pr, y: pr.y + headerInset, h: Math.max(20, pr.h - headerInset) } : pr;

        ctx.save();
        ctx.beginPath();
        ctx.rect(inner.x, inner.y, inner.w, inner.h);
        ctx.clip();

        // Gridlines
        if (this.axisY.majorGrid) {
          ctx.strokeStyle = pal.grid;
          ctx.lineWidth = 1;
          for (const tv of yTicks) {
            const [, py] = this._dataToPx(inner, vr.xmin, tv);
            ctx.beginPath();
            ctx.moveTo(inner.x, py);
            ctx.lineTo(inner.x + inner.w, py);
            ctx.stroke();
          }
        }
        if (this.axisX.majorGrid && !hasCats) {
          ctx.strokeStyle = pal.grid;
          ctx.lineWidth = 1;
          for (const tv of xTicksNum) {
            const [px] = this._dataToPx(inner, tv, vr.ymin);
            ctx.beginPath();
            ctx.moveTo(px, inner.y);
            ctx.lineTo(px, inner.y + inner.h);
            ctx.stroke();
          }
        }

        // Reference shaded allow ranges
        for (const rl of (this.axisY.refLines || [])) {
          if (rl.isRange && rl.maxValue != null) {
            const [, y1] = this._dataToPx(inner, vr.xmin, rl.value);
            const [, y2] = this._dataToPx(inner, vr.xmin, rl.maxValue);
            ctx.fillStyle = hexToRgba(rl.color || "#c84b59", 0.14);
            ctx.fillRect(inner.x, Math.min(y1, y2), inner.w, Math.max(1, Math.abs(y2 - y1)));
          }
        }

        // Special full-panel chart modes (Pie, Treemap, Mosaic, Control Chart, Variability)
        if (Array.isArray(p.pies) && p.pies.length > 0 && this.elements.has("Pie")) {
          this._drawPie(ctx, inner, p.pies, pal);
        } else if (Array.isArray(p.treemap) && p.treemap.length > 0 && this.elements.has("Treemap")) {
          this._drawTreemap(ctx, inner, p.treemap, pal);
        } else if (Array.isArray(p.mosaic) && p.mosaic.length > 0 && this.elements.has("Mosaic")) {
          this._drawMosaic(ctx, inner, p.mosaic, pal);
        } else if (p.control_chart) {
          this._drawControlChart(ctx, inner, p.control_chart, pal);
        } else if (p.variability) {
          this._drawVariability(ctx, inner, p.variability, pal);
        } else {
          // 1. Contour (KDE 2D)
          if (p.contours && p.contours.grid && p.contours.nx > 0) {
            this._drawContour(ctx, inner, p.contours, pal);
          }

          // 2. Heatmap (numeric grid or cat x cat contingency)
          if (p.heatmap && p.heatmap.max_val > 0) {
            this._drawHeatmap(ctx, inner, p.heatmap, pal);
          }

          // 3. Hexbin
          if (Array.isArray(p.hexbins) && p.hexbins.length > 0) {
            this._drawHexbins(ctx, inner, p.hexbins, pal);
          }

          // 4. Histogram
          if (Array.isArray(p.histograms)) {
            for (const hist of p.histograms) {
              this._drawHistogram(ctx, inner, hist, pal);
            }
          }

          // 5. Bar
          if (Array.isArray(p.bars) && p.bars.length > 0) {
            this._drawBars(ctx, inner, p.bars, m, pal);
          }

          // 6. Violin
          if (Array.isArray(p.violins) && p.violins.length > 0) {
            this._drawViolins(ctx, inner, p.violins, m, pal);
          }

          // 7. Ellipses (95% bivariate confidence)
          if (Array.isArray(p.ellipses) && p.ellipses.length > 0) {
            this._drawEllipses(ctx, inner, p.ellipses, pal);
          }

          // 8. Points (pure Canvas 2D scatter)
          if (this.elements.has("Points") && p.pt_count > 0 && this.xArr && this.yArr) {
            this._drawPoints(ctx, inner, p, pal);
          }

          // 9. Unit Trajectories (Connect Through Pass/Fail multi-line)
          if (Array.isArray(p.trajectories) && p.trajectories.length > 0) {
            this._drawTrajectories(ctx, inner, p.trajectories, pal);
          }

          // 10. Curves (Line, Area, Smoother, OLS + 95% CI, KDE, CDF)
          if (Array.isArray(p.curves)) {
            this._drawCurves(ctx, inner, p.curves, pal);
          }

          // 11. Box Plot (capless hollow white-filled side-by-side dodged boxes)
          if (Array.isArray(p.boxes) && p.boxes.length > 0) {
            this._drawBoxes(ctx, inner, p.boxes, m, pal);
          }

          // 12. Caption Box (Per Factor — Data-Y anchored, aligned to X stride)
          if (Array.isArray(p.captions) && p.captions.length > 0) {
            this._drawCaptions(ctx, inner, p.captions, xLayout.stride, pal, debug);
          }
        }

        // Reference Lines (horizontal on Y)
        for (const rl of (this.axisY.refLines || [])) {
          if (rl.isRange) continue;
          const [, py] = this._dataToPx(inner, vr.xmin, rl.value);
          ctx.strokeStyle = rl.color || "#c84b59";
          ctx.lineWidth = 1.3;
          ctx.setLineDash(rl.style === "solid" ? [] : (rl.style === "dotted" ? [2, 2] : [5, 3]));
          ctx.beginPath();
          ctx.moveTo(inner.x, py);
          ctx.lineTo(inner.x + inner.w, py);
          ctx.stroke();
          ctx.setLineDash([]);
          if (rl.label) {
            ctx.fillStyle = rl.color || "#c84b59";
            ctx.font = '600 9.5px -apple-system, sans-serif';
            ctx.textAlign = "right";
            ctx.fillText(rl.label, inner.x + inner.w - 4, py - 5);
          }
        }

        // Spec Lines (USL / Nominal / LSL)
        if (this.showSpecs && p.spec_lines) {
          this._drawSpecLineSegs(ctx, inner, p.spec_lines.usl, pal.spec, [5, 3]);
          this._drawSpecLineSegs(ctx, inner, p.spec_lines.nominal, pal.nom, [2, 3]);
          this._drawSpecLineSegs(ctx, inner, p.spec_lines.lsl, pal.spec, [5, 3]);
        }

        // Non-overlapping Spec Labels + hairline leaders + halo
        if (this.showSpecs) {
          const placements = preSpecPlacements.get(pr) || [];
          for (const pl of placements) {
            if (pl.needsLeader) {
              ctx.strokeStyle = hexToRgba(pal.spec, 0.72);
              ctx.lineWidth = 0.75;
              ctx.beginPath();
              ctx.moveTo(pl.xMidPx, pl.yValPx);
              ctx.lineTo(pl.x0 + (pl.x1 - pl.x0) * 0.5, pl.dy < 0 ? pl.y1 : pl.y0);
              ctx.stroke();
            }
            ctx.fillStyle = hexToRgba(pal.panelBg, 0.9);
            ctx.fillRect(pl.x0, pl.y0, pl.x1 - pl.x0, pl.y1 - pl.y0);
            ctx.fillStyle = pal.spec;
            ctx.font = `700 ${pl.fontPx}px -apple-system, BlinkMacSystemFont, "SF Pro Text", "Helvetica Neue", Arial, sans-serif`;
            ctx.textAlign = "center";
            ctx.textBaseline = "middle";
            ctx.fillText(pl.text, (pl.x0 + pl.x1) * 0.5, (pl.y0 + pl.y1) * 0.5);
            if (debug) {
              debug.specLabels.push({ x0: pl.x0, y0: pl.y0, x1: pl.x1, y1: pl.y1, text: pl.text, panel: pl.panelKey });
            }
          }
        }

        ctx.restore(); // end clip

        // Seamless facet border (gap=0)
        ctx.strokeStyle = pal.border;
        ctx.lineWidth = 1;
        ctx.strokeRect(pr.x, pr.y, pr.w, pr.h);

        if (headerInset > 0) {
          ctx.fillStyle = pal.hdrTier2;
          ctx.fillRect(pr.x, pr.y, pr.w, headerInset);
          ctx.strokeStyle = pal.border;
          ctx.strokeRect(pr.x, pr.y, pr.w, headerInset);
          ctx.fillStyle = pal.fg;
          ctx.font = '700 10px -apple-system, sans-serif';
          ctx.textAlign = "center";
          ctx.textBaseline = "middle";
          ctx.fillText(p.wrap_label, pr.x + pr.w * 0.5, pr.y + headerInset * 0.5);
        }

        // Leftmost Y-axis ticks + outside-Y Nominal labels
        if (p.col_idx === 0) {
          let keptYTicks = yTicks;
          if (this.showSpecs && p.spec_lines && p.spec_lines.nominal) {
            const nomRes = specLayout.placeNominalOutsideYAxis(ctx, p.spec_lines.nominal, yTicks, vr, inner, 9.5);
            keptYTicks = nomRes.keptTicks;
            for (const nl of nomRes.labels) {
              ctx.fillStyle = pal.nom;
              ctx.font = `600 ${nl.fontPx}px -apple-system, sans-serif`;
              ctx.textAlign = "right";
              ctx.textBaseline = "middle";
              ctx.fillText(nl.text, nl.x1, nl.py);
              if (debug) debug.nominalLabels.push({ x0: nl.x0, y0: nl.y0, x1: nl.x1, y1: nl.y1, text: nl.text, r: p.row_idx });
            }
          }
          if (this.axisY.showLabels !== false) {
            ctx.fillStyle = pal.muted;
            ctx.strokeStyle = pal.border;
            ctx.font = '10px -apple-system, sans-serif';
            ctx.textAlign = "right";
            ctx.textBaseline = "middle";
            for (const tv of keptYTicks) {
              const [, py] = this._dataToPx(inner, vr.xmin, tv);
              if (py < inner.y + 4 || py > inner.y + inner.h - 4) continue;
              ctx.beginPath();
              ctx.moveTo(inner.x - 3, py);
              ctx.lineTo(inner.x, py);
              ctx.stroke();
              const lbl = fmtTick(tv);
              ctx.fillText(lbl, inner.x - 6, py);
              if (debug) {
                const tw = ctx.measureText(lbl).width;
                debug.yTicks.push({ x0: inner.x - 6 - tw, y0: py - 5, x1: inner.x - 6, y1: py + 5, text: lbl, r: p.row_idx });
              }
            }
          }
        }

        // Bottom row X-axis ticks (single clean row with adaptive 90° striding)
        if (p.row_idx === nRows - 1 && this.axisX.showLabels !== false) {
          ctx.fillStyle = pal.muted;
          ctx.strokeStyle = pal.border;
          if (hasCats) {
            const disp = specLayout.thinAxisLabels(m.x_categories, xLayout.stride);
            ctx.font = `${xLayout.fontPx}px -apple-system, sans-serif`;
            for (let i = 0; i < m.x_categories.length; i++) {
              const [px] = this._dataToPx(inner, i, vr.ymin);
              if (px < inner.x - 1 || px > inner.x + inner.w + 1) continue;
              ctx.beginPath();
              ctx.moveTo(px, inner.y + inner.h);
              ctx.lineTo(px, inner.y + inner.h + 3);
              ctx.stroke();
              const lbl = disp[i];
              if (!lbl) continue;
              const shortLbl = lbl.length > 22 ? lbl.slice(0, 21) + "…" : lbl;
              ctx.save();
              ctx.translate(px, inner.y + inner.h + 6);
              if (xLayout.angleDeg > 0) {
                ctx.rotate(-(xLayout.angleDeg * Math.PI) / 180);
                ctx.textAlign = "right";
                ctx.textBaseline = "middle";
              } else {
                ctx.textAlign = "center";
                ctx.textBaseline = "top";
              }
              ctx.fillText(shortLbl, 0, 0);
              ctx.restore();
              if (debug) {
                const tw = ctx.measureText(shortLbl).width;
                const boxW = xLayout.angleDeg === 90 ? xLayout.fontPx * 1.15 : tw;
                const boxH = xLayout.angleDeg === 90 ? tw : xLayout.fontPx * 1.2;
                debug.xTicks.push({
                  x0: px - boxW * 0.5,
                  y0: inner.y + inner.h + 6,
                  x1: px + boxW * 0.5,
                  y1: inner.y + inner.h + 6 + boxH,
                  text: shortLbl,
                  c: p.col_idx
                });
              }
            }
          } else {
            ctx.font = '10px -apple-system, sans-serif';
            ctx.textAlign = "center";
            ctx.textBaseline = "top";
            for (const tv of xTicksNum) {
              const [px] = this._dataToPx(inner, tv, vr.ymin);
              if (px < inner.x + 2 || px > inner.x + inner.w - 2) continue;
              ctx.beginPath();
              ctx.moveTo(px, inner.y + inner.h);
              ctx.lineTo(px, inner.y + inner.h + 3);
              ctx.stroke();
              const lbl = fmtTick(tv);
              ctx.fillText(lbl, px, inner.y + inner.h + 6);
            }
          }
        }
      }

      // Shared X & Y axis titles (centered, double-click rename targets)
      const xTitle = this.customTitles.x || m.x_title || "";
      const yTitle = this.customTitles.y || m.y_title || "";
      ctx.fillStyle = pal.fg;
      ctx.font = '700 11.5px -apple-system, BlinkMacSystemFont, "SF Pro Text", "Helvetica Neue", Arial, sans-serif';
      ctx.textAlign = "center";
      ctx.textBaseline = "bottom";
      const xtx = margin.left + availW * 0.5;
      const xty = h - 5;
      ctx.fillText(xTitle, xtx, xty);
      const xtw = ctx.measureText(xTitle).width;
      titleRects.x = { x0: xtx - xtw * 0.5 - 6, y0: h - 22, x1: xtx + xtw * 0.5 + 6, y1: h };

      ctx.save();
      ctx.translate(13, margin.top + availH * 0.5);
      ctx.rotate(-Math.PI / 2);
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(yTitle, 0, 0);
      ctx.restore();
      const ytw = ctx.measureText(yTitle).width;
      titleRects.y = { x0: 0, y0: margin.top + availH * 0.5 - ytw * 0.5 - 6, x1: 24, y1: margin.top + availH * 0.5 + ytw * 0.5 + 6 };

      if (debug) {
        debug.titles.push({ role: "x", text: xTitle, ...titleRects.x });
        debug.titles.push({ role: "y", text: yTitle, ...titleRects.y });
      }

      // Embedded Right Legend (used for 300-DPI PNG / SVG / PDF exports) with true miniature JMP glyphs
      if (includeLegend) {
        this._drawExportLegend(ctx, w - legendW + 10, margin.top + 8, m, pal);
      }

      return { panelRects, titleRects };
    }

    _drawExportLegend(ctx, lx, ly, meta, pal) {
      const labels = meta.overlay_labels || [];
      if (!labels.length) return;
      ctx.fillStyle = pal.fg;
      ctx.font = '700 10.5px -apple-system, sans-serif';
      ctx.textAlign = "left";
      ctx.textBaseline = "middle";
      ctx.fillText(meta.overlay_title || "Legend", lx, ly);
      let cy = ly + 18;
      const showBox = this.elements.has("Box Plot");
      const showLine = this.elements.has("Line") || this.elements.has("Smoother") || this.elements.has("Smoother (LOESS)");

      for (let i = 0; i < Math.min(18, labels.length); i++) {
        const col = resolveOverlayColor(labels[i], i, pal);
        if (showBox) {
          // True JMP miniature hollow boxplot glyph
          ctx.strokeStyle = col;
          ctx.lineWidth = 1.2;
          ctx.beginPath();
          ctx.moveTo(lx + 7, cy - 6);
          ctx.lineTo(lx + 7, cy - 3);
          ctx.moveTo(lx + 7, cy + 3);
          ctx.lineTo(lx + 7, cy + 6);
          ctx.stroke();
          ctx.fillStyle = pal.boxFill;
          ctx.fillRect(lx + 3, cy - 3, 8, 6);
          ctx.strokeRect(lx + 3, cy - 3, 8, 6);
          ctx.beginPath();
          ctx.moveTo(lx + 3, cy);
          ctx.lineTo(lx + 11, cy);
          ctx.stroke();
        } else if (showLine) {
          ctx.strokeStyle = col;
          ctx.lineWidth = 2;
          ctx.beginPath();
          ctx.moveTo(lx, cy);
          ctx.lineTo(lx + 14, cy);
          ctx.stroke();
        } else {
          ctx.fillStyle = col;
          ctx.beginPath();
          ctx.arc(lx + 7, cy, 3.5, 0, Math.PI * 2);
          ctx.fill();
        }
        ctx.fillStyle = pal.fg;
        ctx.font = '10px -apple-system, sans-serif';
        const txt = String(labels[i] || "");
        ctx.fillText(txt.length > 13 ? txt.slice(0, 12) + "…" : txt, lx + 18, cy);
        cy += 17;
      }
    }

    _drawSpecLineSegs(ctx, rect, segs, color, dash) {
      const runs = specLayout.segmentsToRuns(segs);
      if (!runs.length) return;
      ctx.strokeStyle = color;
      ctx.lineWidth = 1.3;
      ctx.setLineDash(dash);
      ctx.beginPath();
      for (const run of runs) {
        const [x0, y0] = this._dataToPx(rect, run.start, run.value);
        const [x1] = this._dataToPx(rect, run.end, run.value);
        ctx.moveTo(x0, y0);
        ctx.lineTo(x1, y0);
      }
      ctx.stroke();
      ctx.setLineDash([]);
    }

    _drawPoints(ctx, rect, p, pal) {
      const start = p.pt_offset || 0;
      const end = start + (p.pt_count || 0);
      const hasMultiOv = this.meta.overlay_labels && this.meta.overlay_labels.length > 1;
      for (let i = start; i < end; i++) {
        const [px, py] = this._dataToPx(rect, this.xArr[i], this.yArr[i]);
        const fl = this.fArr[i] || 0;
        const ovIdx = this.oArr[i] || 0;
        const isOos = (fl & 1) !== 0;
        const isSel = (fl & 2) !== 0;
        const dimmed = this.highlightedOverlay != null && this.highlightedOverlay !== ovIdx && !isSel;
        let col = hasMultiOv ? resolveOverlayColor(this.meta.overlay_labels[ovIdx], ovIdx, pal) : pal.pass;
        if (isOos) col = pal.fail;
        if (isSel) col = pal.sel;
        const baseR = this.sizeArr ? (2.0 + Math.max(0, Math.min(1, this.sizeArr[i] || 0)) * 5.0) : 2.3;
        const rad = isSel ? baseR + 1.6 : (isOos ? baseR + 0.7 : baseR);
        ctx.globalAlpha = dimmed ? 0.14 : (isSel ? 0.96 : (isOos ? 0.92 : 0.65));
        ctx.fillStyle = col;
        ctx.beginPath();
        ctx.arc(px, py, rad, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.globalAlpha = 1;
    }

    _drawBoxes(ctx, rect, boxes, meta, pal) {
      const nCats = meta.x_is_categorical ? Math.max(1, meta.x_categories.length) : 8;
      const nOv = Math.max(1, (meta.overlay_labels && meta.overlay_labels.length) || 1);
      const prop = Math.max(0.15, Math.min(0.95, Number(this.boxOptions.width_prop) || 0.55));
      const catW = rect.w / nCats;
      const halfW = Math.max(2.5, Math.min(20, (catW * prop * 0.5) / nOv));
      const style = this.boxOptions.box_style || "Outlier";

      for (const b of boxes) {
        const [cx] = this._dataToPx(rect, b.x_pos, 0);
        const [, yQ1] = this._dataToPx(rect, 0, b.q1);
        const [, yMed] = this._dataToPx(rect, 0, b.median);
        const [, yQ3] = this._dataToPx(rect, 0, b.q3);
        const [, yWlo] = this._dataToPx(rect, 0, b.whisker_low);
        const [, yWhi] = this._dataToPx(rect, 0, b.whisker_high);
        const ovIdx = b.overlay_idx || 0;
        const col = nOv > 1 ? resolveOverlayColor(meta.overlay_labels[ovIdx], ovIdx, pal) : pal.pass;
        const dimmed = this.highlightedOverlay != null && this.highlightedOverlay !== ovIdx;
        ctx.globalAlpha = dimmed ? 0.2 : 1;

        // Capless whiskers (authentic JMP style!)
        ctx.strokeStyle = col;
        ctx.lineWidth = 1.1;
        ctx.beginPath();
        ctx.moveTo(cx, yWhi);
        ctx.lineTo(cx, yQ3);
        ctx.moveTo(cx, yQ1);
        ctx.lineTo(cx, yWlo);
        ctx.stroke();

        // Hollow white-filled box (or subtle solid)
        const bx = cx - halfW;
        const by = Math.min(yQ3, yQ1);
        const bh = Math.max(1.5, Math.abs(yQ1 - yQ3));
        ctx.fillStyle = style === "Solid" ? hexToRgba(col, 0.25) : pal.boxFill;
        ctx.fillRect(bx, by, halfW * 2, bh);
        ctx.strokeRect(bx, by, halfW * 2, bh);

        // Median bar
        ctx.lineWidth = 1.8;
        ctx.beginPath();
        ctx.moveTo(bx, yMed);
        ctx.lineTo(bx + halfW * 2, yMed);
        ctx.stroke();

        // Outliers
        if (this.boxOptions.show_outliers !== false && Array.isArray(b.outliers)) {
          ctx.fillStyle = col;
          for (const ov of b.outliers) {
            const [, oy] = this._dataToPx(rect, 0, ov);
            ctx.beginPath();
            ctx.arc(cx, oy, 2.0, 0, Math.PI * 2);
            ctx.fill();
          }
        }
      }
      ctx.globalAlpha = 1;
    }

    _drawTrajectories(ctx, rect, trajectories, pal) {
      for (const tr of trajectories) {
        if (!Array.isArray(tr.x) || tr.x.length < 2) continue;
        ctx.strokeStyle = tr.is_selected ? pal.sel : (tr.is_fail ? pal.fail : hexToRgba(pal.passSoft, 0.72));
        ctx.lineWidth = tr.is_selected ? 2.2 : (tr.is_fail ? 1.5 : 0.85);
        ctx.beginPath();
        let penDown = false;
        for (let i = 0; i < tr.x.length; i++) {
          const yv = tr.y[i];
          if (yv === null || yv === undefined || !Number.isFinite(yv)) {
            penDown = false;
            continue;
          }
          const [px, py] = this._dataToPx(rect, tr.x[i], yv);
          if (!penDown) {
            ctx.moveTo(px, py);
            penDown = true;
          } else {
            ctx.lineTo(px, py);
          }
        }
        ctx.stroke();
      }
    }

    _drawCurves(ctx, rect, curves, pal) {
      for (const cv of curves) {
        if (!Array.isArray(cv.x) || !cv.x.length) continue;
        const ovIdx = cv.overlay_idx || 0;
        const col = resolveOverlayColor(this.meta.overlay_labels && this.meta.overlay_labels[ovIdx], ovIdx, pal);
        const dimmed = this.highlightedOverlay != null && this.highlightedOverlay !== ovIdx;
        ctx.globalAlpha = dimmed ? 0.18 : 1;

        if (cv.kind === "ols" && Array.isArray(cv.ci_low) && cv.ci_low.length === cv.x.length) {
          ctx.fillStyle = hexToRgba(col, 0.16);
          ctx.beginPath();
          for (let i = 0; i < cv.x.length; i++) {
            const [px, py] = this._dataToPx(rect, cv.x[i], cv.ci_high[i]);
            if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
          }
          for (let i = cv.x.length - 1; i >= 0; i--) {
            const [px, py] = this._dataToPx(rect, cv.x[i], cv.ci_low[i]);
            ctx.lineTo(px, py);
          }
          ctx.closePath();
          ctx.fill();
        }

        if (cv.kind === "area") {
          const [, baseY] = this._dataToPx(rect, 0, Math.max(rect._vr.ymin, 0));
          ctx.fillStyle = hexToRgba(col, 0.25);
          ctx.beginPath();
          for (let i = 0; i < cv.x.length; i++) {
            const [px, py] = this._dataToPx(rect, cv.x[i], cv.y[i]);
            if (i === 0) {
              ctx.moveTo(px, baseY);
              ctx.lineTo(px, py);
            } else ctx.lineTo(px, py);
          }
          const [lastX] = this._dataToPx(rect, cv.x[cv.x.length - 1], 0);
          ctx.lineTo(lastX, baseY);
          ctx.closePath();
          ctx.fill();
        }

        if (cv.kind === "kde") {
          const maxD = Math.max(1e-9, ...cv.y);
          ctx.strokeStyle = col;
          ctx.lineWidth = 1.8;
          ctx.beginPath();
          for (let i = 0; i < cv.x.length; i++) {
            const [, py] = this._dataToPx(rect, rect._vr.xmin, cv.x[i]);
            const px = rect.x + (cv.y[i] / maxD) * (rect.w * 0.35);
            if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
          }
          ctx.stroke();
          continue;
        }

        if (cv.kind === "cdf") {
          const vr = rect._vr;
          ctx.strokeStyle = col;
          ctx.lineWidth = 2;
          ctx.beginPath();
          for (let i = 0; i < cv.x.length; i++) {
            const px = rect.x + ((cv.x[i] - vr.xmin) / Math.max(1e-9, vr.xmax - vr.xmin)) * rect.w;
            const py = rect.y + rect.h - Math.max(0, Math.min(1, cv.y[i])) * rect.h;
            if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
          }
          ctx.stroke();
          continue;
        }

        ctx.strokeStyle = cv.kind === "loess" || cv.kind === "spline"
          ? (this.meta.overlay_labels.length > 1 ? col : pal.pass)
          : col;
        ctx.lineWidth = cv.kind === "loess" || cv.kind === "spline" ? 2.1 : 1.75;
        ctx.setLineDash(cv.kind === "ols" ? [5, 3] : []);
        ctx.beginPath();
        for (let i = 0; i < cv.x.length; i++) {
          const [px, py] = this._dataToPx(rect, cv.x[i], cv.y[i]);
          if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
        }
        ctx.stroke();
        ctx.setLineDash([]);
      }
      ctx.globalAlpha = 1;
    }

    _drawBars(ctx, rect, bars, meta, pal) {
      const nCats = meta.x_is_categorical ? Math.max(1, meta.x_categories.length) : Math.max(1, bars.length);
      const nOv = Math.max(1, (meta.overlay_labels && meta.overlay_labels.length) || 1);
      const bw = Math.max(3, Math.min(34, (rect.w / nCats * 0.68) / nOv));
      const [, yZero] = this._dataToPx(rect, 0, Math.max(rect._vr.ymin, Math.min(rect._vr.ymax, 0)));
      for (const b of bars) {
        const [cx] = this._dataToPx(rect, b.x_pos, 0);
        const [, py] = this._dataToPx(rect, 0, b.value);
        const col = nOv > 1 ? resolveOverlayColor((this.meta && this.meta.overlay_labels) && this.meta.overlay_labels[b.overlay_idx || 0], b.overlay_idx || 0, pal) : pal.pass;
        ctx.fillStyle = hexToRgba(col, 0.78);
        ctx.strokeStyle = col;
        ctx.lineWidth = 1;
        const y0 = Math.min(yZero, py);
        const bh = Math.max(1, Math.abs(yZero - py));
        ctx.fillRect(cx - bw * 0.5, y0, bw, bh);
        ctx.strokeRect(cx - bw * 0.5, y0, bw, bh);
        if (Number.isFinite(b.err_low) && Number.isFinite(b.err_high)) {
          const [, eLo] = this._dataToPx(rect, 0, b.err_low);
          const [, eHi] = this._dataToPx(rect, 0, b.err_high);
          ctx.beginPath();
          ctx.moveTo(cx, eHi);
          ctx.lineTo(cx, eLo);
          ctx.stroke();
        }
      }
    }

    _drawHistogram(ctx, rect, hist, pal) {
      const maxC = Math.max(1, ...(hist.counts || [1]));
      ctx.fillStyle = hexToRgba(pal.pass, 0.32);
      ctx.strokeStyle = pal.pass;
      ctx.lineWidth = 1;
      for (let i = 0; i < hist.counts.length; i++) {
        const [, py1] = this._dataToPx(rect, rect._vr.xmin, hist.edges[i]);
        const [, py0] = this._dataToPx(rect, rect._vr.xmin, hist.edges[i + 1]);
        const bw = (hist.counts[i] / maxC) * (rect.w * 0.44);
        ctx.fillRect(rect.x, py0, bw, Math.max(1, py1 - py0));
        ctx.strokeRect(rect.x, py0, bw, Math.max(1, py1 - py0));
      }
    }

    _drawHeatmap(ctx, rect, hm, pal) {
      const hasCats = Array.isArray(hm.x_labels) && hm.x_labels.length > 0 && Array.isArray(hm.y_labels) && hm.y_labels.length > 0;
      if (hasCats) {
        const cw = rect.w / hm.nx;
        const ch = rect.h / hm.ny;
        for (let ry = 0; ry < hm.ny; ry++) {
          for (let cx = 0; cx < hm.nx; cx++) {
            const val = hm.grid[ry * hm.nx + cx] || 0;
            const t = Math.min(1, Math.sqrt(val / Math.max(1e-9, hm.max_val)));
            ctx.fillStyle = hexToRgba(pal.pass, 0.08 + 0.78 * t);
            ctx.fillRect(rect.x + cx * cw, rect.y + ry * ch, cw, ch);
            ctx.strokeStyle = pal.border;
            ctx.strokeRect(rect.x + cx * cw, rect.y + ry * ch, cw, ch);
          }
        }
        return;
      }
      for (let ry = 0; ry < hm.ny; ry++) {
        for (let cx = 0; cx < hm.nx; cx++) {
          const val = hm.grid[ry * hm.nx + cx] || 0;
          if (!(val > 0)) continue;
          const t = Math.min(1, Math.sqrt(val / Math.max(1e-9, hm.max_val)));
          const [px0, py1] = this._dataToPx(rect, hm.x_edges[cx], hm.y_edges[ry]);
          const [px1, py0] = this._dataToPx(rect, hm.x_edges[cx + 1], hm.y_edges[ry + 1]);
          ctx.fillStyle = hexToRgba(pal.pass, 0.1 + 0.76 * t);
          ctx.fillRect(px0, py0, Math.max(1, px1 - px0), Math.max(1, py1 - py0));
        }
      }
    }

    _drawContour(ctx, rect, ct, pal) {
      const maxV = Math.max(1e-9, ...(ct.grid || [1]));
      for (let ry = 0; ry < ct.ny; ry++) {
        for (let cx = 0; cx < ct.nx; cx++) {
          const val = ct.grid[ry * ct.nx + cx] || 0;
          if (val <= 0) continue;
          const t = val / maxV;
          if (t < 0.08) continue;
          const band = Math.floor(t * 5) / 5;
          const [px0, py1] = this._dataToPx(rect, ct.x_edges[cx], ct.y_edges[ry]);
          const [px1, py0] = this._dataToPx(rect, ct.x_edges[cx + 1], ct.y_edges[ry + 1]);
          ctx.fillStyle = hexToRgba(pal.pass, 0.08 + band * 0.48);
          ctx.fillRect(px0, py0, Math.max(1, px1 - px0), Math.max(1, py1 - py0));
        }
      }
    }

    _drawEllipses(ctx, rect, ellipses, pal) {
      for (const el of ellipses) {
        const col = resolveOverlayColor(this.meta.overlay_labels && this.meta.overlay_labels[el.overlay_idx || 0], el.overlay_idx || 0, pal);
        const steps = 64;
        ctx.strokeStyle = col;
        ctx.fillStyle = hexToRgba(col, 0.1);
        ctx.lineWidth = 1.6;
        ctx.beginPath();
        const ca = Math.cos(el.angle_rad || 0);
        const sa = Math.sin(el.angle_rad || 0);
        for (let i = 0; i <= steps; i++) {
          const t = (i / steps) * Math.PI * 2;
          const dx = el.rx * Math.cos(t);
          const dy = el.ry * Math.sin(t);
          const x = el.cx + dx * ca - dy * sa;
          const y = el.cy + dx * sa + dy * ca;
          const [px, py] = this._dataToPx(rect, x, y);
          if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
        }
        ctx.closePath();
        ctx.fill();
        ctx.stroke();
      }
    }

    _drawViolins(ctx, rect, violins, meta, pal) {
      const nCats = meta.x_is_categorical ? Math.max(1, meta.x_categories.length) : 8;
      const maxW = Math.max(8, Math.min(28, (rect.w / nCats) * 0.36));
      for (const v of violins) {
        if (!Array.isArray(v.y_grid) || !v.y_grid.length) continue;
        const [cx] = this._dataToPx(rect, v.x_pos, 0);
        const maxD = Math.max(1e-9, ...(v.density || [1]));
        const col = resolveOverlayColor(meta.overlay_labels && meta.overlay_labels[v.overlay_idx || 0], v.overlay_idx || 0, pal);
        ctx.fillStyle = hexToRgba(col, 0.25);
        ctx.strokeStyle = col;
        ctx.lineWidth = 1.2;
        ctx.beginPath();
        for (let i = 0; i < v.y_grid.length; i++) {
          const [, py] = this._dataToPx(rect, 0, v.y_grid[i]);
          const hw = (v.density[i] / maxD) * maxW;
          if (i === 0) ctx.moveTo(cx + hw, py); else ctx.lineTo(cx + hw, py);
        }
        for (let i = v.y_grid.length - 1; i >= 0; i--) {
          const [, py] = this._dataToPx(rect, 0, v.y_grid[i]);
          const hw = (v.density[i] / maxD) * maxW;
          ctx.lineTo(cx - hw, py);
        }
        ctx.closePath();
        ctx.fill();
        ctx.stroke();
        // IQR bar + median dot
        const [, yQ1] = this._dataToPx(rect, 0, v.q1);
        const [, yQ3] = this._dataToPx(rect, 0, v.q3);
        const [, yMed] = this._dataToPx(rect, 0, v.median);
        ctx.lineWidth = 3;
        ctx.beginPath();
        ctx.moveTo(cx, yQ1);
        ctx.lineTo(cx, yQ3);
        ctx.stroke();
        ctx.fillStyle = pal.boxFill;
        ctx.beginPath();
        ctx.arc(cx, yMed, 2.5, 0, Math.PI * 2);
        ctx.fill();
      }
    }

    _drawHexbins(ctx, rect, cells, pal) {
      const maxC = Math.max(1, ...cells.map((c) => c.count || 0));
      const rPx = Math.max(5, Math.min(18, Math.min(rect.w, rect.h) / 22));
      for (const cell of cells) {
        const [cx, cy] = this._dataToPx(rect, cell.cx, cell.cy);
        const t = Math.min(1, Math.sqrt((cell.count || 0) / maxC));
        ctx.fillStyle = hexToRgba(pal.pass, 0.14 + 0.78 * t);
        ctx.strokeStyle = pal.border;
        ctx.lineWidth = 0.6;
        ctx.beginPath();
        for (let i = 0; i < 6; i++) {
          const a = (Math.PI / 3) * i + Math.PI / 6;
          const px = cx + rPx * Math.cos(a);
          const py = cy + rPx * Math.sin(a);
          if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
        }
        ctx.closePath();
        ctx.fill();
        ctx.stroke();
      }
    }

    _drawPie(ctx, rect, slices, pal) {
      const cx = rect.x + rect.w * 0.5;
      const cy = rect.y + rect.h * 0.5;
      const rad = Math.max(20, Math.min(rect.w, rect.h) * 0.36);
      const total = slices.reduce((s, x) => s + Math.max(0, x.value || 0), 0) || 1;
      let a = -Math.PI / 2;
      slices.forEach((sl, i) => {
        const da = (Math.max(0, sl.value || 0) / total) * Math.PI * 2;
        ctx.fillStyle = resolveOverlayColor(sl.label, i, pal);
        ctx.strokeStyle = pal.panelBg;
        ctx.lineWidth = 1.5;
        ctx.beginPath();
        ctx.moveTo(cx, cy);
        ctx.arc(cx, cy, rad, a, a + da);
        ctx.closePath();
        ctx.fill();
        ctx.stroke();
        if (da > 0.28) {
          const mid = a + da * 0.5;
          ctx.fillStyle = "#ffffff";
          ctx.font = '700 10px -apple-system, sans-serif';
          ctx.textAlign = "center";
          ctx.textBaseline = "middle";
          ctx.fillText(`${sl.label} (${((sl.pct != null ? sl.pct : (sl.value / total) * 100)).toFixed(0)}%)`, cx + Math.cos(mid) * rad * 0.6, cy + Math.sin(mid) * rad * 0.6);
        }
        a += da;
      });
    }

    _drawTreemap(ctx, rect, items, pal) {
      const total = items.reduce((s, x) => s + Math.max(0, x.value || 0), 0) || 1;
      let x = rect.x + 4;
      let y = rect.y + 4;
      let rw = rect.w - 8;
      let rh = rect.h - 8;
      let rem = total;
      items.forEach((it, i) => {
        const val = Math.max(0, it.value || 0);
        const frac = val / Math.max(1e-9, rem);
        let bx = x, by = y, bw = rw, bh = rh;
        if (rw >= rh) {
          bw = rw * frac;
          x += bw;
          rw -= bw;
        } else {
          bh = rh * frac;
          y += bh;
          rh -= bh;
        }
        rem -= val;
        ctx.fillStyle = resolveOverlayColor(it.label, i, pal);
        ctx.fillRect(bx, by, Math.max(1, bw), Math.max(1, bh));
        ctx.strokeStyle = pal.panelBg;
        ctx.lineWidth = 1.5;
        ctx.strokeRect(bx, by, Math.max(1, bw), Math.max(1, bh));
        if (bw > 44 && bh > 20) {
          ctx.fillStyle = "#ffffff";
          ctx.font = '700 10px -apple-system, sans-serif';
          ctx.textAlign = "left";
          ctx.textBaseline = "top";
          ctx.fillText(String(it.label || ""), bx + 5, by + 4);
        }
      });
    }

    _drawMosaic(ctx, rect, cols, pal) {
      let cx = rect.x;
      const yCats = new Map();
      let colorSeq = 0;
      for (const col of cols) {
        const cw = Math.max(2, (col.width_frac || 1 / cols.length) * rect.w);
        let cy = rect.y + rect.h;
        for (const seg of (col.segments || [])) {
          const sh = Math.max(1, (seg.frac || 0) * rect.h);
          cy -= sh;
          if (!yCats.has(seg.y_label)) yCats.set(seg.y_label, colorSeq++);
          ctx.fillStyle = resolveOverlayColor(seg.y_label, yCats.get(seg.y_label), pal);
          ctx.fillRect(cx, cy, cw, sh);
          ctx.strokeStyle = pal.panelBg;
          ctx.lineWidth = 1;
          ctx.strokeRect(cx, cy, cw, sh);
          if (cw > 34 && sh > 16) {
            ctx.fillStyle = "#ffffff";
            ctx.font = '600 9.5px -apple-system, sans-serif';
            ctx.textAlign = "center";
            ctx.textBaseline = "middle";
            ctx.fillText(`${Math.round((seg.frac || 0) * 100)}%`, cx + cw * 0.5, cy + sh * 0.5);
          }
        }
        cx += cw;
      }
    }

    _drawVariability(ctx, rect, v, pal) {
      const n = (v.cell_labels || []).length;
      if (!n) return;
      const step = rect.w / n;
      const [, yGM] = this._dataToPx(rect, 0, v.grand_mean);
      ctx.strokeStyle = pal.nom;
      ctx.setLineDash([4, 3]);
      ctx.beginPath();
      ctx.moveTo(rect.x, yGM);
      ctx.lineTo(rect.x + rect.w, yGM);
      ctx.stroke();
      ctx.setLineDash([]);
      for (let i = 0; i < n; i++) {
        const cx = rect.x + (i + 0.5) * step;
        const [, yM] = this._dataToPx(rect, 0, v.means[i]);
        const sd = v.stds[i] || 0;
        const [, yHi] = this._dataToPx(rect, 0, v.means[i] + sd);
        const [, yLo] = this._dataToPx(rect, 0, v.means[i] - sd);
        ctx.strokeStyle = pal.pass;
        ctx.lineWidth = 1.4;
        ctx.beginPath();
        ctx.moveTo(cx, yHi);
        ctx.lineTo(cx, yLo);
        ctx.stroke();
        ctx.fillStyle = pal.pass;
        ctx.beginPath();
        ctx.arc(cx, yM, 3.2, 0, Math.PI * 2);
        ctx.fill();
      }
    }

    _drawControlChart(ctx, rect, cc, pal) {
      const halfH = rect.h * 0.5 - 4;
      const drawSub = (arr, cl, ucl, lcl, yTop, subH, label) => {
        if (!Array.isArray(arr) || !arr.length) return;
        let lo = Math.min(...arr.filter(Number.isFinite), lcl, cl);
        let hi = Math.max(...arr.filter(Number.isFinite), ucl, cl);
        const pad = Math.max(1e-6, (hi - lo) * 0.14);
        lo -= pad; hi += pad;
        const toY = (v) => yTop + subH - ((v - lo) / Math.max(1e-9, hi - lo)) * subH;
        const toX = (i) => rect.x + 12 + ((arr.length > 1 ? i / (arr.length - 1) : 0.5) * Math.max(10, rect.w - 24));
        const ooc = new Set(cc.ooc_indices || []);

        [[ucl, pal.spec, [4, 2]], [cl, pal.nom, []], [lcl, pal.spec, [4, 2]]].forEach(([val, col, dash]) => {
          if (!Number.isFinite(val)) return;
          ctx.strokeStyle = col;
          ctx.setLineDash(dash);
          ctx.beginPath();
          ctx.moveTo(rect.x, toY(val));
          ctx.lineTo(rect.x + rect.w, toY(val));
          ctx.stroke();
          ctx.setLineDash([]);
        });

        ctx.strokeStyle = pal.pass;
        ctx.lineWidth = 1.4;
        ctx.beginPath();
        arr.forEach((v, i) => {
          if (!Number.isFinite(v)) return;
          if (i === 0) ctx.moveTo(toX(i), toY(v)); else ctx.lineTo(toX(i), toY(v));
        });
        ctx.stroke();

        arr.forEach((v, i) => {
          if (!Number.isFinite(v)) return;
          ctx.fillStyle = ooc.has(i) ? pal.fail : pal.pass;
          ctx.beginPath();
          ctx.arc(toX(i), toY(v), ooc.has(i) ? 3.4 : 2.3, 0, Math.PI * 2);
          ctx.fill();
        });
        ctx.fillStyle = pal.muted;
        ctx.font = '700 9.5px -apple-system, sans-serif';
        ctx.textAlign = "left";
        ctx.fillText(label, rect.x + 6, yTop + 10);
      };

      const isImr = cc.kind === "imr";
      drawSub(cc.primary, cc.cl1, cc.ucl1, cc.lcl1, rect.y + 2, halfH, isImr ? "Individual" : "X-bar");
      ctx.strokeStyle = pal.border;
      ctx.beginPath();
      ctx.moveTo(rect.x, rect.y + rect.h * 0.5);
      ctx.lineTo(rect.x + rect.w, rect.y + rect.h * 0.5);
      ctx.stroke();
      drawSub(cc.secondary, cc.cl2, cc.ucl2, cc.lcl2, rect.y + rect.h * 0.5 + 4, halfH, isImr ? "Moving Range" : "Range (R)");
    }

    _drawCaptions(ctx, rect, captions, xStride, pal, debug) {
      if (!Array.isArray(captions) || !captions.length) return;
      const dec = Number.isFinite(this.captionOptions.decimals) ? this.captionOptions.decimals : 3;
      const lblName = this.captionOptions.label || this.captionOptions.stat || "Mean";
      const baseStep = Math.max(1, Number(xStride) || 1);
      ctx.font = '600 9px -apple-system, sans-serif';

      let maxTw = 0;
      for (const c of captions) {
        if (!c || !Number.isFinite(c.value)) continue;
        const tw = ctx.measureText(`${lblName}:${Number(c.value).toFixed(dec)}`).width + 6;
        if (tw > maxTw) maxTw = tw;
      }
      const nSlots = Math.max(1, (this.meta && this.meta.x_is_categorical && this.meta.x_categories && this.meta.x_categories.length) || captions.length);
      const slotW = Math.max(1, rect.w / nSlots);
      const capStride = Math.max(baseStep, Math.ceil((maxTw + 6) / slotW));

      const placedBoxes = [];
      for (let i = 0; i < captions.length; i++) {
        if (i % capStride !== 0) continue;
        const c = captions[i];
        if (!c || !Number.isFinite(c.value)) continue;
        const [cx, cy] = this._dataToPx(rect, c.x_pos, c.value);
        const txt = `${lblName}:${Number(c.value).toFixed(dec)}`;
        const tw = ctx.measureText(txt).width + 6;
        const th = 13;
        const bx = Math.max(rect.x + 2, Math.min(rect.x + rect.w - tw - 2, cx - tw * 0.5));
        const by = Math.max(rect.y + 2, Math.min(rect.y + rect.h - th - 2, cy - th - 4));
        const x0 = bx - 3;
        const y0 = by - 2;
        const x1 = bx + tw + 3;
        const y1 = by + th + 2;
        if (placedBoxes.some((ob) => x0 < ob.x1 && x1 > ob.x0 && y0 < ob.y1 && y1 > ob.y0)) {
          continue;
        }
        placedBoxes.push({ x0, y0, x1, y1 });
        ctx.fillStyle = pal.captionBg;
        ctx.fillRect(bx, by, tw, th);
        ctx.strokeStyle = pal.border;
        ctx.lineWidth = 0.7;
        ctx.strokeRect(bx, by, tw, th);
        ctx.fillStyle = pal.fg;
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText(txt, bx + tw * 0.5, by + th * 0.5);
        if (debug) debug.captionLabels.push({ x0: bx, y0: by, x1: bx + tw, y1: by + th, text: txt });
      }
    }

    render() {
      const { w, h, dpr } = this._resize();
      if (this.staticDirty) {
        this.sCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
        const out = this._drawScene(this.sCtx, w, h, { recordDebug: true, includeLegend: false });
        this.panelRects = out.panelRects;
        this.titleRects = out.titleRects;
        this.staticDirty = false;
      }
      this.renderOverlay();
    }

    renderOverlay() {
      const ctx = this.oCtx;
      const w = this.lastW;
      const h = this.lastH;
      const dpr = this.lastDpr;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, w, h);

      // Crosshair / Ruler overlay
      if (this.hoverPx && (this.tool === "crosshair" || this.tool === "ruler")) {
        const [mx, my] = this.hoverPx;
        const hz = this._hitZone(mx, my);
        if (hz && hz.kind === "plot") {
          ctx.save();
          ctx.strokeStyle = this.dark ? "rgba(148,163,184,0.65)" : "rgba(31,90,166,0.55)";
          ctx.lineWidth = 1;
          ctx.setLineDash([4, 3]);
          ctx.beginPath();
          ctx.moveTo(mx, hz.rect.y);
          ctx.lineTo(mx, hz.rect.y + hz.rect.h);
          ctx.moveTo(hz.rect.x, my);
          ctx.lineTo(hz.rect.x + hz.rect.w, my);
          ctx.stroke();
          ctx.setLineDash([]);
          const [dx, dy] = this._pxToData(hz.rect, mx, my);
          const readout = this.tool === "ruler" && this.drag && this.drag.kind === "ruler"
            ? `Δx=${fmtTick(dx - this.drag.xData)}  Δy=${fmtTick(dy - this.drag.yData)}`
            : `X=${fmtTick(dx)}  Y=${fmtTick(dy)}`;
          ctx.font = '600 10px -apple-system, sans-serif';
          const rw = ctx.measureText(readout).width + 10;
          ctx.fillStyle = this.dark ? "#1e293b" : "#1f201e";
          ctx.fillRect(Math.min(w - rw - 4, mx + 8), Math.max(4, my - 20), rw, 16);
          ctx.fillStyle = "#ffffff";
          ctx.textAlign = "left";
          ctx.textBaseline = "middle";
          ctx.fillText(readout, Math.min(w - rw - 4, mx + 8) + 5, Math.max(4, my - 20) + 8);
          ctx.restore();
        }
      }

      // Active Box / Lasso / Brush / Magnifier overlay
      if (this.drag && ["box", "select", "lasso", "brush", "magnifier"].includes(this.drag.kind)) {
        ctx.save();
        ctx.strokeStyle = this.drag.kind === "magnifier" ? "#16a34a" : "#2b7cf6";
        ctx.fillStyle = this.drag.kind === "magnifier" ? "rgba(22,163,74,0.12)" : "rgba(43,124,246,0.14)";
        ctx.lineWidth = 1.4;
        ctx.setLineDash([4, 3]);
        if (this.drag.kind === "lasso" && this.drag.poly && this.drag.poly.length > 1) {
          ctx.beginPath();
          this.drag.poly.forEach(([px, py], i) => {
            if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
          });
          ctx.closePath();
          ctx.fill();
          ctx.stroke();
        } else {
          const x = Math.min(this.drag.x0, this.drag.curX);
          const y = Math.min(this.drag.y0, this.drag.curY);
          const bw = Math.abs(this.drag.curX - this.drag.x0);
          const bh = Math.abs(this.drag.curY - this.drag.y0);
          ctx.fillRect(x, y, bw, bh);
          ctx.strokeRect(x, y, bw, bh);
        }
        ctx.restore();
      }

      // 4-edge drag-drop zone highlight overlays
      if (this.dropZoneHover) {
        ctx.save();
        ctx.fillStyle = "rgba(43,124,246,0.16)";
        ctx.strokeStyle = "#2b7cf6";
        ctx.lineWidth = 2;
        const e = this.dropZoneHover;
        let rx = 0, ry = 0, rw = w, rh = h;
        if (e === "x") { ry = h - 42; rh = 40; }
        else if (e === "y") { rw = 46; }
        else if (e === "group_x") { rh = 34; }
        else if (e === "group_y") { rx = w - 42; rw = 40; }
        ctx.fillRect(rx, ry, rw, rh);
        ctx.strokeRect(rx + 1, ry + 1, rw - 2, rh - 2);
        ctx.fillStyle = "#1e62cc";
        ctx.font = '700 11px -apple-system, sans-serif';
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText(`Drop -> ${e.toUpperCase()}`, rx + rw * 0.5, ry + rh * 0.5);
        ctx.restore();
      }
    }

    /**
     * Pure client-side nearest-point hit-test (< 16 ms on 50k points, zero WASM call!).
     */
    _hitTestLocal(rect, px, py) {
      const p = rect.panel;
      if (!p || !p.pt_count || !this.xArr || !this.yArr) return null;
      const start = p.pt_offset || 0;
      const end = start + p.pt_count;
      const vr = rect._vr || this._effectiveRange();
      const xSpan = Math.max(1e-9, vr.xmax - vr.xmin);
      const ySpan = Math.max(1e-9, vr.ymax - vr.ymin);
      const sx = rect.w / xSpan;
      const sy = rect.h / ySpan;
      const maxD2 = 14 * 14;
      let bestIdx = -1;
      let bestD2 = maxD2;
      for (let i = start; i < end; i++) {
        const fx = (this.xArr[i] - vr.xmin) * sx;
        const fy = (vr.ymax - this.yArr[i]) * sy;
        const dx = (rect.x + fx) - px;
        const dy = (rect.y + fy) - py;
        const d2 = dx * dx + dy * dy;
        if (d2 < bestD2) {
          bestD2 = d2;
          bestIdx = i;
        }
      }
      if (bestIdx < 0) return null;
      const row = this.rArr[bestIdx];
      const xv = this.xArr[bestIdx];
      const yv = this.yArr[bestIdx];
      const cat = this.meta.x_is_categorical ? this.meta.x_categories[Math.round(xv)] : fmtTick(xv);
      return {
        row,
        xLabel: cat || fmtTick(xv),
        yVal: yv,
        isOos: ((this.fArr[bestIdx] || 0) & 1) !== 0
      };
    }

    _showTooltip(clientX, clientY, hit) {
      if (!this.tooltip) return;
      if (!hit) {
        this.tooltip.style.display = "none";
        return;
      }
      const stageRect = this.overlayC.parentElement.getBoundingClientRect();
      this.tooltip.style.display = "block";
      this.tooltip.innerHTML =
        `<div><strong>Row #${hit.row + 1}</strong>${hit.isOos ? ' <span style="color:#f87171;">[OOS]</span>' : ""}</div>` +
        `<div>X: ${hit.xLabel}</div>` +
        `<div>Y: ${fmtTick(hit.yVal)}</div>`;
      const lx = Math.min(stageRect.width - 150, Math.max(6, clientX - stageRect.left + 12));
      const ly = Math.min(stageRect.height - 64, Math.max(6, clientY - stageRect.top + 12));
      this.tooltip.style.left = `${lx}px`;
      this.tooltip.style.top = `${ly}px`;
    }

    _hitZone(px, py) {
      for (const pr of this.panelRects) {
        if (px >= pr.x && px <= pr.x + pr.w && py >= pr.y && py <= pr.y + pr.h) {
          return { kind: "plot", rect: pr };
        }
        // Only leftmost Y (col==0) & bottom X (row==nRows-1) drag-to-stretch
        if (pr.panel.col_idx === 0 && px < pr.x && px >= 0 && py >= pr.y && py <= pr.y + pr.h) {
          return { kind: "y_axis", rect: pr };
        }
        const { nRows } = this._computeGridDims();
        if (pr.panel.row_idx === nRows - 1 && py > pr.y + pr.h && px >= pr.x && px <= pr.x + pr.w) {
          return { kind: "x_axis", rect: pr };
        }
      }
      return null;
    }

    _bindEvents() {
      const getPos = (e) => {
        const b = this.overlayC.getBoundingClientRect();
        return [e.clientX - b.left, e.clientY - b.top];
      };

      this.overlayC.addEventListener("dblclick", (e) => {
        const [px, py] = getPos(e);
        // Check title double-click inline rename
        for (const [role, r] of Object.entries(this.titleRects || {})) {
          if (px >= r.x0 && px <= r.x1 && py >= r.y0 && py <= r.y1) {
            if (this.cb.onEditTitle) this.cb.onEditTitle(role);
            return;
          }
        }
        const hz = this._hitZone(px, py);
        if (hz && hz.kind === "x_axis" && this.cb.onAxisDblClick) {
          this.cb.onAxisDblClick("x", { min: this.meta.x_min, max: this.meta.x_max });
        } else if (hz && hz.kind === "y_axis" && this.cb.onAxisDblClick) {
          this.cb.onAxisDblClick("y", { min: this.meta.y_min, max: this.meta.y_max });
        } else if (hz && hz.kind === "plot") {
          this.resetAxes();
        }
      });

      this.overlayC.addEventListener("mousedown", (e) => {
        if (!this.meta || !this.viewRange) return;
        const [px, py] = getPos(e);
        const hz = this._hitZone(px, py);
        if (!hz) return;

        if (hz.kind === "x_axis" || hz.kind === "y_axis") {
          this._pushUndo();
          this.drag = { kind: hz.kind, rect: hz.rect, x0: px, y0: py, startRange: { ...this._effectiveRange() } };
        } else if (e.shiftKey || this.tool === "grabber" || this.tool === "pan" || this.tool === "scroller") {
          this._pushUndo();
          this.drag = { kind: "pan", rect: hz.rect, x0: px, y0: py, startRange: { ...this._effectiveRange() } };
        } else if (this.tool === "select" || this.tool === "box" || this.tool === "brush" || this.tool === "magnifier") {
          this.drag = { kind: this.tool, rect: hz.rect, x0: px, y0: py, curX: px, curY: py };
        } else if (this.tool === "lasso") {
          this.drag = { kind: "lasso", rect: hz.rect, poly: [[px, py]] };
        } else if (this.tool === "ruler") {
          const [xd, yd] = this._pxToData(hz.rect, px, py);
          this.drag = { kind: "ruler", rect: hz.rect, xData: xd, yData: yd };
        }
      });

      window.addEventListener("mousemove", (e) => {
        if (!this.meta || !this.viewRange) return;
        const b = this.overlayC.getBoundingClientRect();
        if (b.width === 0 || b.height === 0) return;
        const px = e.clientX - b.left;
        const py = e.clientY - b.top;

        if (this.drag) {
          const d = this.drag;
          if (d.kind === "x_axis") {
            const factor = Math.exp(-(px - d.x0) * 0.008);
            const sr = d.startRange;
            const mid = (sr.xmin + sr.xmax) * 0.5;
            const half = (sr.xmax - sr.xmin) * 0.5 * factor;
            this.axisX.min = mid - half;
            this.axisX.max = mid + half;
            this.viewRange.xmin = this.axisX.min;
            this.viewRange.xmax = this.axisX.max;
            this.staticDirty = true;
            this.render();
          } else if (d.kind === "y_axis") {
            const factor = Math.exp((py - d.y0) * 0.008);
            const sr = d.startRange;
            const mid = (sr.ymin + sr.ymax) * 0.5;
            const half = (sr.ymax - sr.ymin) * 0.5 * factor;
            this.axisY.min = mid - half;
            this.axisY.max = mid + half;
            this.viewRange.ymin = this.axisY.min;
            this.viewRange.ymax = this.axisY.max;
            this.staticDirty = true;
            this.render();
          } else if (d.kind === "pan") {
            const sr = d.startRange;
            const dx = ((px - d.x0) / Math.max(1, d.rect.w)) * (sr.xmax - sr.xmin);
            const dy = ((py - d.y0) / Math.max(1, d.rect.h)) * (sr.ymax - sr.ymin);
            this.axisX.min = sr.xmin - dx;
            this.axisX.max = sr.xmax - dx;
            this.axisY.min = sr.ymin + dy;
            this.axisY.max = sr.ymax + dy;
            this.viewRange = { xmin: this.axisX.min, xmax: this.axisX.max, ymin: this.axisY.min, ymax: this.axisY.max };
            this.staticDirty = true;
            this.render();
          } else if (d.kind === "lasso") {
            d.poly.push([px, py]);
            this.renderOverlay();
          } else if (d.kind === "ruler") {
            this.hoverPx = [px, py];
            this.renderOverlay();
          } else {
            d.curX = px;
            d.curY = py;
            this.renderOverlay();
          }
          return;
        }

        if (px < 0 || py < 0 || px > b.width || py > b.height) {
          this.hoverPx = null;
          this._showTooltip(0, 0, null);
          return;
        }

        const t0 = performance.now();
        this.hoverPx = [px, py];
        const hz = this._hitZone(px, py);
        if (hz && hz.kind === "plot") {
          if (this.tool === "crosshair" || this.tool === "ruler") {
            this.renderOverlay();
            this._showTooltip(0, 0, null);
          } else {
            const hit = this._hitTestLocal(hz.rect, px, py);
            this._showTooltip(e.clientX, e.clientY, hit);
          }
        } else if (hz && (hz.kind === "x_axis" || hz.kind === "y_axis")) {
          this.overlayC.style.cursor = hz.kind === "x_axis" ? "ew-resize" : "ns-resize";
          this._showTooltip(0, 0, null);
        } else {
          this._showTooltip(0, 0, null);
        }
        this.hoverTimingMs = performance.now() - t0;
      });

      window.addEventListener("mouseup", () => {
        if (!this.drag) return;
        const d = this.drag;
        this.drag = null;
        if (d.kind === "magnifier") {
          const [x0, y0] = this._pxToData(d.rect, Math.min(d.x0, d.curX), Math.max(d.y0, d.curY));
          const [x1, y1] = this._pxToData(d.rect, Math.max(d.x0, d.curX), Math.min(d.y0, d.curY));
          if (Math.abs(d.curX - d.x0) > 8 && Math.abs(d.curY - d.y0) > 8) {
            this._pushUndo();
            this.axisX.min = Math.min(x0, x1);
            this.axisX.max = Math.max(x0, x1);
            this.axisY.min = Math.min(y0, y1);
            this.axisY.max = Math.max(y0, y1);
            this.viewRange = { xmin: this.axisX.min, xmax: this.axisX.max, ymin: this.axisY.min, ymax: this.axisY.max };
            this.staticDirty = true;
            this.render();
          }
        } else if ((d.kind === "box" || d.kind === "select" || d.kind === "brush") && this.cb.onSelectRegion) {
          if (Math.abs(d.curX - d.x0) > 4 && Math.abs(d.curY - d.y0) > 4) {
            const p0 = this._pxToData(d.rect, Math.min(d.x0, d.curX), Math.max(d.y0, d.curY));
            const p1 = this._pxToData(d.rect, Math.max(d.x0, d.curX), Math.min(d.y0, d.curY));
            this.cb.onSelectRegion("box", [p0, p1]);
          }
        } else if (d.kind === "lasso" && d.poly.length >= 3 && this.cb.onSelectRegion) {
          const pts = d.poly.map(([lx, ly]) => this._pxToData(d.rect, lx, ly));
          this.cb.onSelectRegion("lasso", pts);
        }
        this.renderOverlay();
      });

      this.overlayC.addEventListener("wheel", (e) => {
        if (!this.meta || !this.viewRange) return;
        e.preventDefault();
        const factor = e.deltaY > 0 ? 1.12 : 0.89;
        const sr = this._effectiveRange();
        const midY = (sr.ymin + sr.ymax) * 0.5;
        const halfY = (sr.ymax - sr.ymin) * 0.5 * factor;
        this.axisY.min = midY - halfY;
        this.axisY.max = midY + halfY;
        this.viewRange.ymin = this.axisY.min;
        this.viewRange.ymax = this.axisY.max;
        this.staticDirty = true;
        this.render();
      }, { passive: false });
    }

    /**
     * 300-DPI PNG Export (3x offscreen canvas with Top Title + Right Legend miniature glyphs).
     */
    async toPngBytes(scale) {
      const sc = scale || 3;
      const w = Math.max(820, this.lastW);
      const h = Math.max(500, this.lastH);
      const off = document.createElement("canvas");
      off.width = Math.round(w * sc);
      off.height = Math.round(h * sc);
      const ctx = off.getContext("2d");
      ctx.setTransform(sc, 0, 0, sc, 0, 0);
      this._drawScene(ctx, w, h, { includeLegend: true, forceLight: false, recordDebug: false });
      const blob = await new Promise((resolve) => off.toBlob(resolve, "image/png"));
      if (!blob) throw new Error("PNG export failed");
      return new Uint8Array(await blob.arrayBuffer());
    }

    async copyImageToClipboard() {
      const bytes = await this.toPngBytes(2);
      const blob = new Blob([bytes], { type: "image/png" });
      if (navigator.clipboard && window.ClipboardItem) {
        await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]);
        return true;
      }
      return false;
    }

    /**
     * Standalone Vector SVG export using the exact same panel layout & data.
     */
    toSvgString() {
      if (!this.meta) return "";
      const w = Math.max(820, this.lastW);
      const h = Math.max(500, this.lastH);
      const pal = themePalette(this.dark, this.customColors);
      const esc = (s) => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
      const els = [
        `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" font-family="-apple-system,Arial,sans-serif">`,
        `<rect width="${w}" height="${h}" fill="${pal.bg}"/>`,
        `<text x="${w / 2}" y="18" text-anchor="middle" font-size="13" font-weight="700" fill="${pal.fg}">${esc(this.getMainTitle())}</text>`
      ];
      for (const pr of this.panelRects) {
        els.push(`<rect x="${pr.x}" y="${pr.y}" width="${pr.w}" height="${pr.h}" fill="${pal.panelBg}" stroke="${pal.border}" stroke-width="1"/>`);
        const p = pr.panel;
        if (this.showSpecs && p.spec_lines) {
          for (const seg of (p.spec_lines.usl || [])) {
            const [x0, y0] = this._dataToPx(pr, seg.x0, seg.y);
            const [x1] = this._dataToPx(pr, seg.x1, seg.y);
            els.push(`<line x1="${x0.toFixed(1)}" y1="${y0.toFixed(1)}" x2="${x1.toFixed(1)}" y2="${y0.toFixed(1)}" stroke="${pal.spec}" stroke-dasharray="5,3" stroke-width="1.3"/>`);
          }
          for (const seg of (p.spec_lines.lsl || [])) {
            const [x0, y0] = this._dataToPx(pr, seg.x0, seg.y);
            const [x1] = this._dataToPx(pr, seg.x1, seg.y);
            els.push(`<line x1="${x0.toFixed(1)}" y1="${y0.toFixed(1)}" x2="${x1.toFixed(1)}" y2="${y0.toFixed(1)}" stroke="${pal.spec}" stroke-dasharray="5,3" stroke-width="1.3"/>`);
          }
        }
        const nOv = Math.max(1, (this.meta.overlay_labels && this.meta.overlay_labels.length) || 1);
        for (const b of (p.boxes || [])) {
          const [cx] = this._dataToPx(pr, b.x_pos, 0);
          const [, yQ1] = this._dataToPx(pr, 0, b.q1);
          const [, yMed] = this._dataToPx(pr, 0, b.median);
          const [, yQ3] = this._dataToPx(pr, 0, b.q3);
          const col = nOv > 1 ? resolveOverlayColor((this.meta && this.meta.overlay_labels) && this.meta.overlay_labels[b.overlay_idx || 0], b.overlay_idx || 0, pal) : pal.pass;
          els.push(`<rect x="${(cx - 6).toFixed(1)}" y="${Math.min(yQ3, yQ1).toFixed(1)}" width="12" height="${Math.max(1, Math.abs(yQ1 - yQ3)).toFixed(1)}" fill="${pal.boxFill}" stroke="${col}" stroke-width="1.1"/>`);
          els.push(`<line x1="${(cx - 6).toFixed(1)}" y1="${yMed.toFixed(1)}" x2="${(cx + 6).toFixed(1)}" y2="${yMed.toFixed(1)}" stroke="${col}" stroke-width="1.8"/>`);
        }
        const step = Math.max(1, Math.floor((p.pt_count || 0) / 1500));
        for (let i = p.pt_offset || 0; i < (p.pt_offset || 0) + (p.pt_count || 0); i += step) {
          const [px, py] = this._dataToPx(pr, this.xArr[i], this.yArr[i]);
          const isOos = ((this.fArr[i] || 0) & 1) !== 0;
          const col = isOos ? pal.fail : resolveOverlayColor(this.meta.overlay_labels && this.meta.overlay_labels[this.oArr[i] || 0], this.oArr[i] || 0, pal);
          els.push(`<circle cx="${px.toFixed(1)}" cy="${py.toFixed(1)}" r="2" fill="${col}" fill-opacity="0.72"/>`);
        }
      }
      els.push(`</svg>`);
      return els.join("\n");
    }

    /**
     * Pure-JS single-page PDF 1.4 export embedding a crisp JPEG snapshot of the 300-DPI Canvas.
     */
    async toPdfBytes() {
      const w = Math.max(820, this.lastW);
      const h = Math.max(500, this.lastH);
      const sc = 2.5;
      const off = document.createElement("canvas");
      off.width = Math.round(w * sc);
      off.height = Math.round(h * sc);
      const ctx = off.getContext("2d");
      ctx.setTransform(sc, 0, 0, sc, 0, 0);
      this._drawScene(ctx, w, h, { includeLegend: true, forceLight: true, recordDebug: false });
      const blob = await new Promise((resolve) => off.toBlob(resolve, "image/jpeg", 0.92));
      if (!blob) throw new Error("PDF JPEG encoding failed");
      const jpegBytes = new Uint8Array(await blob.arrayBuffer());
      return buildSinglePagePdfFromJpeg(jpegBytes, off.width, off.height);
    }
  }

  async function renderOffscreenPngBytes(meta, binUint8, opts) {
    const o = opts || {};
    const w = Math.max(400, Number(o.width) || 953);
    const h = Math.max(260, Number(o.height) || 595);
    const sc = Math.max(1, Number(o.scale) || 2.5);
    const dummyStatic = document.createElement("canvas");
    const dummyOverlay = document.createElement("canvas");
    dummyStatic.width = Math.round(w * sc);
    dummyStatic.height = Math.round(h * sc);
    dummyOverlay.width = dummyStatic.width;
    dummyOverlay.height = dummyStatic.height;

    const r = new DualLayerCanvasRenderer(dummyStatic, dummyOverlay, null, { headless: true });
    r.lastW = w;
    r.lastH = h;
    r.lastDpr = sc;
    r.dark = !!o.dark;
    if (o.elements) r.elements = new Set(o.elements);
    if (o.showSpecs != null) r.showSpecs = !!o.showSpecs;
    if (o.boxOptions) r.boxOptions = { ...r.boxOptions, ...o.boxOptions };
    if (o.captionOptions) r.captionOptions = { ...r.captionOptions, ...o.captionOptions };
    if (o.customTitles) r.customTitles = { ...r.customTitles, ...o.customTitles };
    if (o.customColors) r.customColors = o.customColors;
    r.setData(meta, binUint8 instanceof Uint8Array ? binUint8 : new Uint8Array(binUint8 || 0));

    const ctx = dummyStatic.getContext("2d");
    ctx.setTransform(sc, 0, 0, sc, 0, 0);
    r._drawScene(ctx, w, h, {
      includeLegend: o.includeLegend !== false,
      forceLight: o.forceLight !== false,
      recordDebug: false
    });
    const blob = await new Promise((resolve) => dummyStatic.toBlob(resolve, "image/png"));
    if (!blob) throw new Error("Offscreen PNG export failed");
    return new Uint8Array(await blob.arrayBuffer());
  }

  window.Aco.DualLayerCanvasRenderer = DualLayerCanvasRenderer;
  window.Aco.resolveOverlayColor = resolveOverlayColor;
  window.Aco.themePalette = themePalette;
  window.Aco.renderOffscreenPngBytes = renderOffscreenPngBytes;
  window.Aco.buildSinglePagePdfFromJpeg = buildSinglePagePdfFromJpeg;
})();
