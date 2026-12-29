/**
 * Adaptive JMP Axis, Dense X-Tick Stride, Non-Overlapping Spec Labels & Outside-Y Nominal Layout.
 * Exact JS port of `jmp_graph_builder.py` lines 105-448.
 * Exposes `window.Aco.gbDebugLayout()` for Playwright 0-overlap assertions.
 */
(function () {
  "use strict";

  window.Aco = window.Aco || {};

  let lastLayoutDebug = {
    specLabels: [],
    nominalLabels: [],
    xTicks: [],
    yTicks: [],
    captionLabels: [],
    titles: [],
    panels: [],
    unionYRange: null
  };

  function resetLayoutDebug() {
    lastLayoutDebug = {
      specLabels: [],
      nominalLabels: [],
      xTicks: [],
      yTicks: [],
      captionLabels: [],
      titles: [],
      panels: [],
      unionYRange: null
    };
    return lastLayoutDebug;
  }

  function getLayoutDebug() {
    return lastLayoutDebug;
  }

  function fmtCompact(v) {
    if (v === null || v === undefined || !Number.isFinite(Number(v))) return "";
    const n = Number(v);
    if (Math.abs(n) < 1e-12) return "0";
    return Number(n.toPrecision(6)).toString();
  }

  /**
   * Compute (angleDeg, fontPx, strideStep) for a single clean JMP X-axis row.
   */
  function computeAdaptiveAxisLayout(nItems, panelWidthPx, maxChars, opts) {
    const o = opts || {};
    const n = Math.max(1, Number(nItems) || 1);
    const panelWIn = Math.max(0.85, (Number(panelWidthPx) || 300) / 96.0);
    const pwPt = Math.max(60.0, panelWIn * 72.0);
    const slotPt = pwPt / n;
    const mc = Math.max(1, Number(maxChars) || 1);
    const effMin = Math.max(5.5, Number(o.minFs) || 6.5);
    const effMax = Math.max(effMin, Number(o.maxFs) || 9.0);
    const basePt = o.preferredFs != null
      ? Number(o.preferredFs)
      : (5.6 + panelWIn * 0.44);
    const clampedBase = Math.max(effMin, Math.min(effMax, basePt));

    const projW = (deg, fs) => {
      const rad = (deg * Math.PI) / 180.0;
      const charW = fs * 0.62;
      const lineH = fs * 1.24;
      return mc * charW * Math.cos(rad) + lineH * Math.sin(rad);
    };

    const orient = String(o.orientation || "Automatic").trim();
    let angles;
    if (orient === "Vertical") angles = [90];
    else if (orient === "Slanted") angles = [38];
    else if (orient === "Horizontal") angles = [0];
    else angles = [0, 30, 45, 60, 90];

    for (const deg of angles) {
      if (projW(deg, clampedBase) <= slotPt * 0.94) {
        return { angleDeg: deg, fontPt: Number(clampedBase.toFixed(2)), fontPx: Math.round(clampedBase * 1.333 * 10) / 10, stride: 1 };
      }
      if (projW(deg, effMin) <= slotPt * 0.94) {
        const unitW = projW(deg, 1.0);
        const fitPt = Math.min(clampedBase, Math.max(effMin, (slotPt * 0.94) / Math.max(1e-6, unitW)));
        return { angleDeg: deg, fontPt: Number(fitPt.toFixed(2)), fontPx: Math.round(fitPt * 1.333 * 10) / 10, stride: 1 };
      }
    }

    const degUse = angles[angles.length - 1];
    const fitPt = Math.min(clampedBase, Math.max(effMin, 7.0));
    const needW = projW(degUse, fitPt) * (Math.abs(degUse - 90) < 1e-3 ? 0.85 : 1.08);
    const step = Math.max(2, Math.ceil(needW / Math.max(1e-6, slotPt)));
    return {
      angleDeg: degUse,
      fontPt: Number(fitPt.toFixed(2)),
      fontPx: Math.round(fitPt * 1.333 * 10) / 10,
      stride: step
    };
  }

  function thinAxisLabels(labels, step) {
    const s = Math.max(1, Math.floor(Number(step) || 1));
    if (s <= 1) return labels.slice();
    return labels.map((lbl, i) => (i % s === 0 ? lbl : ""));
  }

  /**
   * Convert Rust StepSegments into contiguous runs { start, end, value }.
   */
  function segmentsToRuns(segs) {
    if (!Array.isArray(segs) || !segs.length) return [];
    const sorted = segs
      .filter((s) => Number.isFinite(s.x0) && Number.isFinite(s.x1) && Number.isFinite(s.y))
      .map((s) => ({ x0: Math.min(s.x0, s.x1), x1: Math.max(s.x0, s.x1), y: s.y }))
      .sort((a, b) => a.x0 - b.x0);
    const runs = [];
    for (const seg of sorted) {
      const prev = runs[runs.length - 1];
      if (prev && Math.abs(prev.value - seg.y) <= 1e-9 && seg.x0 <= prev.end + 0.25) {
        prev.end = Math.max(prev.end, seg.x1);
      } else {
        runs.push({ start: seg.x0, end: seg.x1, value: seg.y });
      }
    }
    return runs;
  }

  /**
   * Compute union Y range covering finite data bounds and all active USL/LSL/Nominal specs + ~13% padding.
   */
  function computeUnionYRange(dataMin, dataMax, panels, padFrac) {
    let lo = Number.isFinite(dataMin) ? dataMin : 0;
    let hi = Number.isFinite(dataMax) ? dataMax : 1;
    if (hi < lo) { const tmp = lo; lo = hi; hi = tmp; }

    if (Array.isArray(panels)) {
      for (const p of panels) {
        const sl = p && p.spec_lines;
        if (!sl) continue;
        for (const arr of [sl.usl, sl.lsl, sl.nominal]) {
          if (!Array.isArray(arr)) continue;
          for (const seg of arr) {
            if (seg && Number.isFinite(seg.y)) {
              if (seg.y < lo) lo = seg.y;
              if (seg.y > hi) hi = seg.y;
            }
          }
        }
      }
    }
    let span = hi - lo;
    if (!(span > 0) || !Number.isFinite(span)) {
      span = Math.max(1, Math.abs(lo) * 0.2 || 1);
      lo -= span * 0.5;
      hi += span * 0.5;
    } else {
      const pad = span * (padFrac != null ? padFrac : 0.13);
      lo -= pad;
      hi += pad;
    }
    return { ymin: lo, ymax: hi };
  }

  /**
   * Place USL/LSL spec annotations with 2D non-overlap, seam-safe clamping, multi-tier stagger,
   * hairline leaders, and optional Y-range headroom expansion.
   * Returns { placements: [...], yExpandLo, yExpandHi }.
   */
  function placeNonOverlappingSpecLabels(ctx, panelRect, specLines, viewRange, opts) {
    const o = opts || {};
    if (panelRect.h < 68) {
      return { placements: [], extraMin: 0, extraMax: 0 };
    }
    const uslRuns = segmentsToRuns(specLines && specLines.usl);
    const lslRuns = segmentsToRuns(specLines && specLines.lsl);
    if (!uslRuns.length && !lslRuns.length) {
      return { placements: [], extraMin: 0, extraMax: 0 };
    }

    const isMultiCol = (Number(o.nColsGrid) || 1) > 1;
    const nRuns = Math.max(uslRuns.length, lslRuns.length);
    let fontPx;
    if (isMultiCol) {
      fontPx = nRuns <= 1 ? 8.5 : Math.max(7.5, Math.min(8.5, panelRect.w / Math.max(28, nRuns * 8.5)));
    } else if (nRuns <= 2) {
      fontPx = 10.5;
    } else {
      fontPx = Math.max(8.0, Math.min(10.0, panelRect.w / Math.max(30, nRuns * 8.0)));
    }

    const items = [];
    for (const r of uslRuns) items.push({ kind: "USL", start: r.start, end: r.end, val: r.value });
    for (const r of lslRuns) items.push({ kind: "LSL", start: r.start, end: r.end, val: r.value });

    // Wide contiguous runs claim Tier 0 first
    items.sort((a, b) => {
      const lenDiff = (b.end - b.start) - (a.end - a.start);
      if (Math.abs(lenDiff) > 1e-6) return lenDiff;
      if (a.start !== b.start) return a.start - b.start;
      return a.kind === "USL" ? -1 : 1;
    });

    const xSpan = Math.max(1e-9, viewRange.xmax - viewRange.xmin);
    const ySpan = Math.max(1e-9, viewRange.ymax - viewRange.ymin);
    const toPxX = (x) => panelRect.x + ((x - viewRange.xmin) / xSpan) * panelRect.w;
    const toPxY = (y) => panelRect.y + panelRect.h - ((y - viewRange.ymin) / ySpan) * panelRect.h;

    ctx.save();
    ctx.font = `700 ${fontPx}px -apple-system, BlinkMacSystemFont, "SF Pro Text", "Helvetica Neue", Arial, sans-serif`;

    const placedBoxes = [];
    const placements = [];
    const padX = isMultiCol ? 4 : 3.5;
    const padY = 2.5;
    const edgePad = isMultiCol ? 8 : 4;
    let minTop = panelRect.y;
    let maxBot = panelRect.y + panelRect.h;

    for (const it of items) {
      const text = `${it.kind} (${fmtCompact(it.val)})`;
      const m = ctx.measureText(text);
      const lblW = m.width + 6;
      const lblH = fontPx * 1.28 + 3;

      const xMid = 0.5 * (it.start + it.end);
      const xMidPx = toPxX(xMid);
      const yValPx = toPxY(it.val);

      let bx0;
      let align = "center";
      if (lblW >= panelRect.w - 2 * edgePad) {
        bx0 = panelRect.x + (panelRect.w - lblW) * 0.5;
        align = "center";
      } else if (xMidPx - lblW * 0.5 < panelRect.x + edgePad) {
        bx0 = panelRect.x + edgePad;
        align = "left";
      } else if (xMidPx + lblW * 0.5 > panelRect.x + panelRect.w - edgePad) {
        bx0 = panelRect.x + panelRect.w - edgePad - lblW;
        align = "right";
      } else {
        bx0 = xMidPx - lblW * 0.5;
      }
      const bx1 = bx0 + lblW;
      const dx = (bx0 + lblW * 0.5) - xMidPx;

      // Remember canvas Y grows downward (USL wants above -> negative dy)
      const step = lblH + 3;
      const candidates = [];
      for (let t = 0; t <= 10; t++) {
        if (it.kind === "USL") {
          candidates.push(-4 - t * step);
          if (t < 6) candidates.push(4 + t * step);
        } else {
          candidates.push(4 + t * step);
          if (t < 6) candidates.push(-4 - t * step);
        }
      }

      let best = null;
      let bestArea = Infinity;
      for (const dy of candidates) {
        const by0 = dy < 0 ? yValPx + dy - lblH : yValPx + dy;
        const by1 = by0 + lblH;
        let overlapArea = 0;
        for (const ob of placedBoxes) {
          const ow = Math.max(0, Math.min(bx1 + padX, ob.x1) - Math.max(bx0 - padX, ob.x0));
          const oh = Math.max(0, Math.min(by1 + padY, ob.y1) - Math.max(by0 - padY, ob.y0));
          overlapArea += ow * oh;
        }
        // Slight penalty for going outside panel bounds vertically
        const outPen = (by0 < panelRect.y + 1 ? (panelRect.y + 1 - by0) * 6 : 0) +
          (by1 > panelRect.y + panelRect.h - 1 ? (by1 - (panelRect.y + panelRect.h - 1)) * 6 : 0);
        const score = overlapArea * 100 + outPen;
        if (overlapArea === 0 && outPen === 0) {
          best = { dy, x0: bx0, y0: by0, x1: bx1, y1: by1, text, val: it.val, kind: it.kind, xMidPx, yValPx, align };
          bestArea = 0;
          break;
        }
        if (score < bestArea) {
          bestArea = score;
          best = { dy, x0: bx0, y0: by0, x1: bx1, y1: by1, text, val: it.val, kind: it.kind, xMidPx, yValPx, align };
        }
      }

      if (!best) continue;
      placedBoxes.push(best);
      minTop = Math.min(minTop, best.y0);
      maxBot = Math.max(maxBot, best.y1);

      const needsLeader = Math.abs(best.dy) > 7 || Math.abs(dx) > lblW * 0.65;
      placements.push({
        ...best,
        fontPx,
        needsLeader,
        panelKey: o.panelKey || "0,0"
      });
    }
    ctx.restore();

    const extraMax = Math.max(0, (panelRect.y + 4 - minTop) * (ySpan / Math.max(1, panelRect.h)));
    const extraMin = Math.max(0, (maxBot - (panelRect.y + panelRect.h - 4)) * (ySpan / Math.max(1, panelRect.h)));
    return { placements, extraMin, extraMax };
  }

  /**
   * Compute outside-left-Y Nominal labels, suppress colliding Y ticks (within 4.5% Y span),
   * deduplicate Nominals within 6.5% Y span, and return { labels, keptTicks, maxLabelW }.
   */
  function placeNominalOutsideYAxis(ctx, nominalSegs, yTicks, viewRange, panelRect, fontPx) {
    const yLo = viewRange.ymin;
    const yHi = viewRange.ymax;
    const ySpan = Math.max(1e-9, yHi - yLo);
    const dedup = [];

    if (Array.isArray(nominalSegs)) {
      for (const seg of nominalSegs) {
        const val = seg && seg.y;
        if (!Number.isFinite(val)) continue;
        if (val < yLo - 1e-9 || val > yHi + 1e-9) continue;
        if (!dedup.some((v) => Math.abs(v - val) <= 1e-9)) {
          dedup.push(val);
        }
      }
    }

    const minNomGap = 0.065 * ySpan;
    const keptNoms = [];
    dedup.sort((a, b) => a - b);
    for (const v of dedup) {
      if (!keptNoms.some((pv) => Math.abs(v - pv) < minNomGap)) {
        keptNoms.push(v);
      }
    }

    const tickTol = 0.045 * ySpan;
    const keptTicks = (yTicks || []).filter(
      (tv) => !keptNoms.some((nv) => Math.abs(tv - nv) <= tickTol)
    );

    ctx.save();
    const fPx = fontPx || 10;
    ctx.font = `600 ${fPx}px -apple-system, BlinkMacSystemFont, "SF Pro Text", "Helvetica Neue", Arial, sans-serif`;
    let maxLabelW = 0;
    const labels = keptNoms.map((val) => {
      const text = `Nominal (${fmtCompact(val)})`;
      const w = ctx.measureText(text).width;
      const h = fPx * 1.25;
      maxLabelW = Math.max(maxLabelW, w);
      const py = panelRect.y + panelRect.h - ((val - yLo) / ySpan) * panelRect.h;
      const x1 = panelRect.x - 6;
      const x0 = x1 - w;
      const y0 = py - h * 0.5;
      return { val, text, x0, y0, x1, y1: y0 + h, py, w, h, fontPx: fPx };
    });
    ctx.restore();

    return { labels, keptTicks, maxLabelW: maxLabelW ? maxLabelW + 10 : 0 };
  }

  window.Aco.specLayout = {
    computeAdaptiveAxisLayout,
    thinAxisLabels,
    segmentsToRuns,
    computeUnionYRange,
    placeNonOverlappingSpecLabels,
    placeNominalOutsideYAxis,
    resetLayoutDebug,
    getLayoutDebug,
    fmtCompact
  };
  window.Aco.gbDebugLayout = getLayoutDebug;
})();
