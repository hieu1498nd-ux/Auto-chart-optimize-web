/**
 * Standalone Batch FA Units / Swap Test Workspace (`#view-fa`).
 * Multi-file append, chronological T0/T1/T2... dedup, live editable run labels,
 * 1/2/3+ synchronized side-by-side unit Canvas 2D panes, per-factor Mean rows, CSV/PNG export.
 */
(function () {
  "use strict";

  window.Aco = window.Aco || {};
  const {
    state, $, escapeHtml, formatNum, icons, createDisclosureBox,
    ThemeBus, toast, setStatus, downloadBytes
  } = window.Aco;

  const RUN_COLORS = ["#1F5AA6", "#C84B59", "#2E8B57", "#D97706", "#7C3AED", "#0891B2"];
  const RUN_COLORS_DARK = ["#60A5FA", "#F87171", "#4ADE80", "#FBBF24", "#C084FC", "#22D3EE"];

  let faState = null;
  let selectedSns = new Set();
  let activeGroupId = "";
  let lastPanes = null;
  let refs = {};

  async function addFiles(fileList) {
    for (const f of Array.from(fileList || [])) {
      try {
        const bytes = new Uint8Array(await f.arrayBuffer());
        const { meta } = await window.AcoEngine.exec({
          op: "fa_add_file", file_name: f.name, file_mtime_ms: Number(f.lastModified || Date.now())
        }, bytes);
        faState = meta.state;
        const order = faState.sn_order || [];
        if (selectedSns.size === 0) order.slice(0, 2).forEach((sn) => selectedSns.add(sn));
        if (!activeGroupId && faState.metric_groups && faState.metric_groups.length) {
          activeGroupId = faState.metric_groups[0].group_id;
        }
        renderSidebar();
        await queryPanes();
        setStatus(`FA added ${f.name}: ${order.length} SN(s)`, "ok");
      } catch (err) {
        toast(`FA load error: ${err.message}`, true);
      }
    }
  }

  async function clearAll() {
    await window.AcoEngine.exec({ op: "fa_clear" });
    faState = null;
    selectedSns.clear();
    activeGroupId = "";
    lastPanes = null;
    renderSidebar();
    renderPanes();
  }

  async function renameRun(sn, runId, customLabel) {
    try {
      const { meta } = await window.AcoEngine.exec({ op: "fa_rename_run", sn, run_id: runId, custom_label: customLabel });
      faState = meta.state;
      await queryPanes();
    } catch (err) {
      toast(err.message, true);
    }
  }

  async function queryPanes() {
    if (!faState || !selectedSns.size || !activeGroupId) {
      lastPanes = null;
      renderPanes();
      return;
    }
    try {
      const { meta } = await window.AcoEngine.exec({
        op: "fa_query_panes", sns: [...selectedSns], group_id: activeGroupId
      });
      lastPanes = meta;
      renderPanes();
    } catch (err) {
      toast(`FA query error: ${err.message}`, true);
    }
  }

  function renderSidebar() {
    if (!refs.snList || !refs.grpSel || !refs.runEditor) return;
    if (!faState) {
      refs.snList.innerHTML = `<div class="muted" style="font-size:11px;padding:4px;">Click + Add Files to append FA CSV/XLSX runs.</div>`;
      refs.grpSel.innerHTML = "";
      refs.runEditor.innerHTML = "";
      if (refs.filesBadge) refs.filesBadge.textContent = "0 files";
      return;
    }
    if (refs.filesBadge) refs.filesBadge.textContent = `${(faState.file_names || []).length} files`;
    refs.grpSel.innerHTML = (faState.metric_groups || []).map((g) =>
      `<option value="${escapeHtml(g.group_id)}"${g.group_id === activeGroupId ? " selected" : ""}>${escapeHtml(g.label)} (${g.columns.length})</option>`
    ).join("");

    refs.snList.innerHTML = (faState.sn_order || []).map((sn) => {
      const cnt = (faState.sn_counts && faState.sn_counts[sn]) || 0;
      return `<label class="jmp-check"><input type="checkbox" value="${escapeHtml(sn)}"${selectedSns.has(sn) ? " checked" : ""}> <span class="mono" style="font-size:10.5px;">${escapeHtml(sn)}</span> <span class="chip">${cnt}r</span></label>`;
    }).join("");
    refs.snList.querySelectorAll("input").forEach((chk) => {
      chk.onchange = () => {
        if (chk.checked) selectedSns.add(chk.value); else selectedSns.delete(chk.value);
        renderRunEditor();
        queryPanes();
      };
    });
    renderRunEditor();
  }

  function renderRunEditor() {
    if (!refs.runEditor) return;
    if (!faState || !selectedSns.size) { refs.runEditor.innerHTML = ""; return; }
    const html = [];
    for (const sn of [...selectedSns]) {
      const runs = (faState.runs_by_sn && faState.runs_by_sn[sn]) || [];
      html.push(`<div style="font-weight:700;font-size:10.5px;margin-top:4px;">${escapeHtml(sn)}</div>`);
      for (const r of runs) {
        html.push(
          `<input class="ctrl fa-run-inp" data-sn="${escapeHtml(sn)}" data-rid="${escapeHtml(r.run_id)}" value="${escapeHtml(r.custom_label || r.label || r.run_id)}" style="width:100%;font-size:11px;height:22px;">`
        );
      }
    }
    refs.runEditor.innerHTML = html.join("");
    refs.runEditor.querySelectorAll(".fa-run-inp").forEach((inp) => {
      inp.onchange = () => renameRun(inp.dataset.sn, inp.dataset.rid, inp.value.trim());
    });
  }

  function drawUnitPane(canvas, pane, columns, limitsByCol, lo, hi, forceLight) {
    const isDark = forceLight ? false : state.theme === "dark";
    const bg = isDark ? "#0f172a" : "#ffffff";
    const fg = isDark ? "#f1f5f9" : "#111111";
    const muted = isDark ? "#94a3b8" : "#555652";
    const border = isDark ? "#334155" : "#d0d2d6";
    const pal = isDark ? RUN_COLORS_DARK : RUN_COLORS;
    const specCol = isDark ? "#f87171" : "#c8372d";

    const w = canvas._w || 420;
    const h = canvas._h || 260;
    const ctx = canvas.getContext("2d");
    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, w, h);

    const m = { l: 48, r: 12, t: 28, b: 40 };
    const pw = Math.max(40, w - m.l - m.r);
    const ph = Math.max(40, h - m.t - m.b);
    const toX = (i) => m.l + (columns.length > 1 ? (i / (columns.length - 1)) * pw : pw / 2);
    const toY = (v) => m.t + ph - ((v - lo) / Math.max(1e-9, hi - lo)) * ph;

    ctx.fillStyle = fg;
    ctx.font = "700 11.5px -apple-system, sans-serif";
    ctx.textAlign = "left";
    ctx.fillText(`Unit: ${pane.sn}`, m.l, 16);
    ctx.strokeStyle = border;
    ctx.strokeRect(m.l, m.t, pw, ph);

    // Y ticks
    ctx.fillStyle = muted; ctx.font = "9.5px -apple-system, sans-serif"; ctx.textAlign = "right"; ctx.textBaseline = "middle";
    for (let i = 0; i <= 4; i++) {
      const val = lo + ((hi - lo) * i) / 4;
      ctx.fillText(formatNum(val), m.l - 5, toY(val));
    }

    // Spec bands
    if (limitsByCol) {
      ["usl", "lsl"].forEach((k) => {
        ctx.strokeStyle = specCol; ctx.setLineDash([4, 2]); ctx.lineWidth = 1.1;
        ctx.beginPath();
        let down = false;
        columns.forEach((col, i) => {
          const lim = limitsByCol[col];
          const v = lim ? lim[k] : null;
          if (!Number.isFinite(v)) { down = false; return; }
          if (!down) { ctx.moveTo(toX(i), toY(v)); down = true; } else ctx.lineTo(toX(i), toY(v));
        });
        ctx.stroke(); ctx.setLineDash([]);
      });
    }

    // Runs trajectories
    (pane.runs || []).forEach((run, ri) => {
      const col = pal[ri % pal.length];
      ctx.strokeStyle = col; ctx.lineWidth = 1.7;
      ctx.beginPath();
      let down = false;
      (run.values || []).forEach((v, i) => {
        if (!Number.isFinite(v)) { down = false; return; }
        if (!down) { ctx.moveTo(toX(i), toY(v)); down = true; } else ctx.lineTo(toX(i), toY(v));
      });
      ctx.stroke();
      ctx.fillStyle = col;
      (run.values || []).forEach((v, i) => {
        if (!Number.isFinite(v)) return;
        ctx.beginPath(); ctx.arc(toX(i), toY(v), 2.5, 0, Math.PI * 2); ctx.fill();
      });
    });

    // Legend inline top-right
    let lx = m.l + pw;
    ctx.font = "600 9.5px -apple-system, sans-serif"; ctx.textAlign = "right";
    [...(pane.runs || [])].reverse().forEach((run, rIdx) => {
      const orig = (pane.runs.length - 1) - rIdx;
      const lbl = String(run.label || run.run_id).slice(0, 18);
      ctx.fillStyle = pal[orig % pal.length];
      ctx.fillText(lbl, lx, 15);
      lx -= ctx.measureText(lbl).width + 10;
    });

    // X ticks
    const step = Math.max(1, Math.ceil(columns.length / 8));
    ctx.fillStyle = muted; ctx.font = "9.5px -apple-system, sans-serif"; ctx.textAlign = "center"; ctx.textBaseline = "top";
    columns.forEach((col, i) => {
      if (i % step === 0) ctx.fillText(String(col).slice(0, 10), toX(i), m.t + ph + 6);
    });
  }

  function renderPanes() {
    if (!refs.panesWrap) return;
    if (!lastPanes || !lastPanes.panes || !lastPanes.panes.length) {
      refs.panesWrap.innerHTML = `<div class="muted" style="padding:20px;text-align:center;">Add Batch FA files and select 1 or more SNs to view synchronized swap-test panes.</div>`;
      return;
    }

    const cols = lastPanes.columns || [];
    const lims = lastPanes.limits_by_col || {};
    let lo = Infinity, hi = -Infinity;
    for (const p of lastPanes.panes) {
      for (const r of (p.runs || [])) {
        for (const v of (r.values || [])) if (Number.isFinite(v)) { lo = Math.min(lo, v); hi = Math.max(hi, v); }
      }
    }
    for (const c of cols) {
      if (lims[c]) {
        if (Number.isFinite(lims[c].lsl)) lo = Math.min(lo, lims[c].lsl);
        if (Number.isFinite(lims[c].usl)) hi = Math.max(hi, lims[c].usl);
      }
    }
    if (!(hi > lo)) { lo = 0; hi = 1; }
    const pad = (hi - lo) * 0.14;
    lo -= pad; hi += pad;

    refs.panesWrap.innerHTML = "";
    const pendingDraws = [];
    lastPanes.panes.forEach((pane) => {
      const card = document.createElement("div");
      card.className = "fa-pane-card";
      const c = document.createElement("canvas");
      c.style.cssText = "width:100%;height:245px;display:block;";
      card.appendChild(c);

      // Per-factor Mean row
      const means = Array.isArray(pane.factor_means) ? pane.factor_means : [];
      const tbl = document.createElement("table");
      tbl.className = "flat-table";
      tbl.innerHTML = `<thead><tr><th>Factor</th>` + cols.slice(0, 12).map((cl) => `<th class="num">${escapeHtml(cl)}</th>`).join("") + `</tr></thead>` +
        `<tbody><tr><td><strong>Mean</strong></td>` + means.slice(0, 12).map((m) => `<td class="num">${Number.isFinite(m) ? formatNum(m) : "—"}</td>`).join("") + `</tr></tbody>`;
      card.appendChild(tbl);
      refs.panesWrap.appendChild(card);
      pendingDraws.push({ c, card, pane });
    });

    const paintAll = () => {
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      for (const { c, card, pane } of pendingDraws) {
        if (!c.isConnected) continue;
        const cw = Math.max(300, Math.floor(card.getBoundingClientRect().width || 440));
        c._w = cw; c._h = 245;
        c.width = Math.round(cw * dpr); c.height = Math.round(245 * dpr);
        const ctx = c.getContext("2d");
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        drawUnitPane(c, pane, cols, lims, lo, hi, false);
      }
    };
    paintAll();
    requestAnimationFrame(paintAll);
  }

  async function exportCsv() {
    if (!faState) return toast("Load FA files first.", true);
    try {
      const { bin } = await window.AcoEngine.exec({ op: "fa_export_csv", sns: [...selectedSns], group_id: activeGroupId || null });
      downloadBytes(bin, "fa_swap_test.csv", "text/csv;charset=utf-8");
      setStatus(`Exported fa_swap_test.csv (${(bin.length / 1024).toFixed(1)} KB)`, "ok");
    } catch (err) {
      toast(err.message, true);
    }
  }

  function buildFaUI() {
    const view = $("view-fa");
    if (!view) return;
    view.innerHTML = "";

    const layout = document.createElement("div");
    layout.className = "p4-layout";

    const sidebar = document.createElement("aside");
    sidebar.className = "p4-sidebar";

    const fileEl = document.createElement("div");
    fileEl.className = "col-flex";
    fileEl.innerHTML =
      `<div class="row-flex"><button type="button" class="btn btn-primary btn-sm" id="fa-add-btn">+ Add Files</button><button type="button" class="btn btn-sm" id="fa-clear-btn">Start Over</button><span id="fa-files-badge" class="chip">0 files</span></div>` +
      `<input type="file" id="fa-file-inp" accept=".csv,.tsv,.xlsx,.xlsm,.xls" multiple style="display:none">` +
      `<select id="fa-group-sel" class="ctrl"></select>`;
    sidebar.appendChild(createDisclosureBox({ title: "Batch FA Files & Metric", contentEl: fileEl }));

    const snEl = document.createElement("div");
    snEl.className = "col-flex";
    snEl.innerHTML = `<div id="fa-sn-list" class="checklist" style="max-height:140px;"></div>`;
    sidebar.appendChild(createDisclosureBox({ title: "Select Units (SN)", contentEl: snEl }));

    const runEl = document.createElement("div");
    runEl.className = "col-flex";
    runEl.innerHTML = `<div id="fa-run-editor" class="col-flex" style="max-height:190px;overflow-y:auto;"></div>`;
    sidebar.appendChild(createDisclosureBox({ title: "Editable Run Labels", contentEl: runEl }));

    const main = document.createElement("div");
    main.className = "p4-main";
    main.innerHTML =
      `<div class="toolbar">` +
      `<button type="button" class="btn btn-sm" id="fa-exp-csv">${icons.export(12)} Export CSV</button>` +
      `<button type="button" class="btn btn-sm" id="fa-exp-png">Composite PNG</button>` +
      `</div>` +
      `<div id="fa-panes-wrap" class="fa-panes-grid"></div>`;

    layout.appendChild(sidebar);
    layout.appendChild(main);
    view.appendChild(layout);

    refs = {
      filesBadge: fileEl.querySelector("#fa-files-badge"),
      grpSel: fileEl.querySelector("#fa-group-sel"),
      snList: snEl.querySelector("#fa-sn-list"),
      runEditor: runEl.querySelector("#fa-run-editor"),
      panesWrap: main.querySelector("#fa-panes-wrap")
    };

    const inp = fileEl.querySelector("#fa-file-inp");
    fileEl.querySelector("#fa-add-btn").onclick = () => inp.click();
    inp.onchange = async (e) => { await addFiles(e.target.files); e.target.value = ""; };
    fileEl.querySelector("#fa-clear-btn").onclick = clearAll;
    refs.grpSel.onchange = () => { activeGroupId = refs.grpSel.value; queryPanes(); };
    main.querySelector("#fa-exp-csv").onclick = exportCsv;
    main.querySelector("#fa-exp-png").onclick = () => {
      const c = refs.panesWrap.querySelector("canvas");
      if (!c) return toast("No FA pane to export.", true);
      c.toBlob(async (b) => downloadBytes(new Uint8Array(await b.arrayBuffer()), "fa_swap_test.png", "image/png"), "image/png");
    };

    ThemeBus.on(renderPanes);
    renderSidebar();
    renderPanes();
  }

  window.Aco.initFaWindow = buildFaUI;
  window.Aco.faApi = { addFiles, renameRun, clearAll, getState: () => faState };
})();
