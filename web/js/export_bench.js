/**
 * Export & Benchmarks Tab Module (CSV, XLSX, 1920x1080 PPTX deck, in-browser Rust/WASM benchmarks).
 */
(function () {
  "use strict";

  window.Aco = window.Aco || {};
  const { state, $, escapeHtml, stripDisplayPrefix, icons, toast, setStatus, downloadBytes } = window.Aco;

  async function exportCsv() {
    if (!state.activeTableId) return toast("Load a dataset first.", true);
    const { bin } = await window.AcoEngine.exec({ op: "export_csv", table_id: state.activeTableId, only_visible: false });
    const base = stripDisplayPrefix(state.schema ? state.schema.name : "table").replace(/[^\w.\- ]+/g, "_");
    downloadBytes(bin, `${base}.csv`, "text/csv;charset=utf-8");
    setStatus(`Exported CSV (${(bin.length / 1024).toFixed(1)} KB)`, "ok");
  }

  async function exportXlsx(includeTabulate) {
    if (!state.activeTableId) return toast("Load a dataset first.", true);
    const { bin } = await window.AcoEngine.exec({
      op: "export_xlsx",
      table_id: state.activeTableId,
      tabulate_req: includeTabulate ? state.lastTabulateReq : null
    });
    const base = stripDisplayPrefix(state.schema ? state.schema.name : "table").replace(/[^\w.\- ]+/g, "_");
    downloadBytes(bin, `${base}.xlsx`, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet");
    const msg = `Exported XLSX (${(bin.length / 1024).toFixed(1)} KB)`;
    setStatus(msg, "ok");
    toast(msg);
  }

  function syncSlidesUI() {
    const btn = $("gb-dl-pptx");
    if (btn) btn.textContent = `PPTX (${state.slides.length})`;
    const wrap = $("slide-list");
    if (!wrap) return;
    wrap.innerHTML = "";
    state.slides.forEach((s, i) => {
      const card = document.createElement("div");
      card.className = "slide-card";
      card.innerHTML =
        `<img src="${s.previewUrl}" alt="Slide ${i + 1}">` +
        `<div class="meta"><span>#${i + 1} ${escapeHtml(s.title).slice(0, 26)}</span>` +
        `<button type="button" class="btn btn-sm btn-icon" aria-label="Remove">${icons.close(10)}</button></div>`;
      card.querySelector("button").onclick = () => {
        URL.revokeObjectURL(s.previewUrl);
        state.slides.splice(i, 1);
        syncSlidesUI();
      };
      wrap.appendChild(card);
    });
  }

  async function addCurrentSlide() {
    if (!state.chartMeta || !state.renderer) return toast("Render a chart first.", true);
    const pngBytes = await state.renderer.toPngBytes(2);
    const previewUrl = URL.createObjectURL(new Blob([pngBytes], { type: "image/png" }));
    const title = `${state.schema.name}: ${stripDisplayPrefix(state.zones.y || "")} vs ${stripDisplayPrefix(state.zones.x || "")}`.trim();
    const p0 = state.chartMeta.panels[0];
    const subtitle = p0 && p0.summary
      ? `N=${p0.summary.n} · Mean=${p0.summary.mean.toFixed(4)} · SD=${p0.summary.std.toFixed(4)} · OOS=${p0.summary.oos_pct.toFixed(2)}%`
      : "";
    state.slides.push({ title, subtitle, pngBytes, previewUrl });
    syncSlidesUI();
    toast(`Added slide ${state.slides.length} to PPTX deck`);
  }

  async function downloadPptx() {
    if (!state.slides.length) {
      if (state.chartMeta) await addCurrentSlide();
      else return toast("Add at least one chart slide first.", true);
    }
    const totalLen = state.slides.reduce((acc, s) => acc + s.pngBytes.length, 0);
    const merged = new Uint8Array(totalLen);
    const slidesMeta = [];
    let off = 0;
    for (const s of state.slides) {
      merged.set(s.pngBytes, off);
      slidesMeta.push({ title: s.title, subtitle: s.subtitle, png_offset: off, png_len: s.pngBytes.length });
      off += s.pngBytes.length;
    }
    const { bin } = await window.AcoEngine.exec({ op: "export_pptx", slides: slidesMeta }, merged);
    downloadBytes(bin, "auto_chart_report.pptx", "application/vnd.openxmlformats-officedocument.presentationml.presentation");
    const msg = `Downloaded PPTX (${state.slides.length} slides, ${(bin.length / 1024).toFixed(1)} KB)`;
    setStatus(msg, "ok");
    toast(msg);
  }

  async function runBench(rows) {
    const tbody = $("bench-table").querySelector("tbody");
    tbody.innerHTML = `<tr><td colspan="2">Running Rust/WASM benchmark (${rows.toLocaleString()} rows)…</td></tr>`;
    const steps = [
      ["generate", `Generate Demo (${rows / 1000}k)`],
      ["clean", "Clean Sentinels"],
      ["dedup", "Deduplicate SN (Keep last + NG)"],
      ["stack1", "1st Multi-Stack (Keep All)"],
      ["stack2", "2nd Multi-Stack (Label 2/Data 2)"],
      ["stats", "LOESS + LTTB + OOS + Xbar-R + Variability"],
      ["tabulate", "Tabulate (All 22 Stats)"]
    ];
    const html = [];
    for (const [step, label] of steps) {
      const t0 = performance.now();
      await window.AcoEngine.exec({ op: "bench_step", rows, step });
      const ms = performance.now() - t0;
      html.push(`<tr><td>${escapeHtml(label)}</td><td class="num">${ms.toFixed(1)} ms</td></tr>`);
      tbody.innerHTML = html.join("");
    }
    setStatus(`Browser WASM ${rows / 1000}k benchmark finished`, "ok");
  }

  function initExportBench() {
    if ($("btn-exp-pptx")) $("btn-exp-pptx").onclick = downloadPptx;
    if ($("btn-exp-xlsx")) $("btn-exp-xlsx").onclick = () => exportXlsx(Boolean(state.lastTabulateReq));
    if ($("btn-exp-csv")) $("btn-exp-csv").onclick = exportCsv;
    if ($("btn-clear-slides")) {
      $("btn-clear-slides").onclick = () => {
        state.slides.forEach((s) => URL.revokeObjectURL(s.previewUrl));
        state.slides = [];
        syncSlidesUI();
      };
    }
    if ($("btn-bench-50k")) $("btn-bench-50k").onclick = () => runBench(50000);
    if ($("btn-bench-200k")) $("btn-bench-200k").onclick = () => runBench(200000);
  }

  window.Aco.exportCsv = exportCsv;
  window.Aco.exportXlsx = exportXlsx;
  window.Aco.initExportBench = initExportBench;
  window.Aco.exportBench = { addCurrentSlide, downloadPptx, syncSlidesUI };
})();
