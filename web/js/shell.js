/**
 * JMP 17/18 Pro Unified Workspace Shell:
 * - Compact <= 960px header bar (EN/VI/ZH)
 * - Multi-workspace tab strip + disabled P3/P4 badges + table lineage switcher + Split View
 * - Bottom Status Bar synchronized cleanly on Light <-> Dark switch
 * - Global file drop, Demo loader, and WASM boot
 */
(function () {
  "use strict";

  window.Aco = window.Aco || {};
  const {
    state, $, t, applyI18n, icons,
    ThemeBus, LanguageBus, TableBus, StatusBus,
    setTheme, toggleTheme, setLang, setStatus, toast,
    registerTable, switchTable, installGlobalWheelGuard,
    openGuidedTour, initModalListeners,
    initLauncher, handleMeasurementFiles,
    initDataTable, refreshDataTable,
    initGraphBuilder, initTabulate, initQuickGraph, initQuickReport,
    initCpkWindow, initFaWindow, initFlatnessWindow, initTopSubWindow,
    initExportBench, refreshChart
  } = window.Aco;

  function updateThemeButton() {
    const btn = $("btn-theme");
    if (!btn) return;
    const isDark = state.theme === "dark";
    btn.innerHTML = `${isDark ? icons.sun(12) : icons.moon(12)} <span>${isDark ? t("btn_light", "Light") : t("btn_dark", "Dark")}</span>`;
    btn.title = isDark ? "Switch to Light Mode" : "Switch to Dark Mode";
  }

  function updateStatusBar() {
    const msgEl = $("status-msg");
    if (msgEl) {
      const ico = state.statusLevel === "ok"
        ? icons.check(11)
        : (state.statusLevel === "error"
          ? icons.error(11)
          : (state.statusLevel === "warning" ? icons.warn(11) : icons.info(11)));
      msgEl.className = "status-msg " + (state.statusLevel || "info");
      msgEl.innerHTML = `${ico}<span></span>`;
      msgEl.querySelector("span").textContent = state.statusMsg;
    }

    const met = $("status-metrics");
    if (met) {
      const s = state.schema;
      if (s) {
        met.textContent =
          `${s.row_count.toLocaleString()} rows  |  ${s.col_count} cols  |  ` +
          `Sel: ${s.selected_count || 0}  |  Excl: ${s.excluded_count || 0}  |  ` +
          `Hid: ${s.hidden_count || 0}  |  Lbl: ${s.labeled_count || 0}`;
      } else {
        met.textContent = `0 rows  |  0 cols`;
      }
    }
  }

  function syncTableSwitcher() {
    const sel = $("table-select");
    const badge = $("table-stats-badge");
    if (sel) {
      sel.innerHTML = "";
      if (!state.tables.length) {
        const opt = document.createElement("option");
        opt.value = "";
        opt.textContent = t("opt_no_table", "(No table)");
        sel.appendChild(opt);
      } else {
        for (const tb of state.tables) {
          const opt = document.createElement("option");
          opt.value = String(tb.id);
          const tag = tb.stack_depth > 0 ? ` [Stack ${tb.stack_depth}]` : "";
          opt.textContent = `${tb.name}${tag} (${tb.row_count.toLocaleString()})`;
          if (tb.id === state.activeTableId) opt.selected = true;
          sel.appendChild(opt);
        }
      }
    }
    if (badge) {
      if (state.schema) {
        const s = state.schema;
        badge.textContent =
          `${s.row_count.toLocaleString()}r × ${s.col_count}c` +
          (s.stack_depth ? ` · S${s.stack_depth}` : "") +
          (s.selected_count ? ` · ${s.selected_count} sel` : "");
      } else {
        badge.textContent = "0 rows";
      }
    }
  }

  function activateTab(tab) {
    state.activeTab = tab;
    if (state.splitView && ["home", "tabulate", "export", "quickgraph", "report", "cpk", "fa", "flatness", "topsub"].includes(tab)) {
      state.splitView = false;
    }
    $("workspace-main").classList.toggle("split-active", state.splitView);
    const splitBtn = $("btn-split-view");
    if (splitBtn) splitBtn.classList.toggle("active", state.splitView);

    document.querySelectorAll(".navtab[data-tab]").forEach((btn) => {
      btn.classList.toggle("active", btn.getAttribute("data-tab") === tab);
    });
    document.querySelectorAll(".view").forEach((v) => {
      v.classList.toggle("active", v.id === `view-${tab}`);
    });

    if (tab === "graph" || state.splitView) {
      setTimeout(() => {
        if (state.renderer) state.renderer.render();
        if (state.activeTableId && !state.chartMeta) refreshChart();
      }, 20);
    }
    if (tab === "data" || state.splitView) {
      setTimeout(() => refreshDataTable(false), 20);
    }
    if (tab === "cpk" && window.Aco.cpkApi) setTimeout(() => window.Aco.cpkApi.drawCanvas(), 20);
    if (tab === "flatness" && window.Aco.flatnessApi) setTimeout(() => window.Aco.flatnessApi.drawCanvas(), 20);
  }

  function toggleSplitView() {
    state.splitView = !state.splitView;
    $("workspace-main").classList.toggle("split-active", state.splitView);
    const splitBtn = $("btn-split-view");
    if (splitBtn) splitBtn.classList.toggle("active", state.splitView);
    if (state.splitView) {
      state.activeTab = "data";
      document.querySelectorAll(".navtab[data-tab]").forEach((btn) => {
        const k = btn.getAttribute("data-tab");
        btn.classList.toggle("active", k === "data" || k === "graph");
      });
      setTimeout(() => {
        refreshDataTable(false);
        if (state.renderer) state.renderer.render();
        if (state.activeTableId) refreshChart();
      }, 30);
    } else {
      activateTab(state.activeTab || "data");
    }
  }

  async function loadDemo(rows) {
    try {
      const t0 = performance.now();
      const { meta } = await window.AcoEngine.exec({ op: "load_demo", rows });
      registerTable(meta.table_id, meta.schema, { activate: true, resetFilters: true, resetScroll: true });
      const msg = `Demo ${rows.toLocaleString()} rows ready in ${(performance.now() - t0).toFixed(0)} ms`;
      setStatus(msg, "ok");
      toast(msg);
    } catch (err) {
      setStatus(err.message, "error");
      toast(err.message, true);
    }
  }

  function initSplitResizer() {
    const res = $("split-resizer");
    const main = $("workspace-main");
    if (!res || !main) return;
    res.addEventListener("mousedown", (e) => {
      e.preventDefault();
      const rect = main.getBoundingClientRect();
      const onMove = (me) => {
        const pct = Math.max(25, Math.min(75, ((me.clientX - rect.left) / rect.width) * 100));
        main.style.setProperty("--split-left-w", `${pct}%`);
        if (state.renderer) state.renderer.render();
      };
      const onUp = () => {
        window.removeEventListener("mousemove", onMove);
        window.removeEventListener("mouseup", onUp);
      };
      window.addEventListener("mousemove", onMove);
      window.addEventListener("mouseup", onUp);
    });
  }

  async function init() {
    // Render inline SVG marks into header & navtabs
    const mark = $("brand-mark");
    if (mark) mark.innerHTML = icons.app(13);
    const btnOpen = $("btn-open-file");
    if (btnOpen) btnOpen.innerHTML = `${icons.open(12)} <span data-i18n="web_open_file">Open File…</span>`;
    const btnDemo = $("btn-demo-50k");
    if (btnDemo) btnDemo.innerHTML = `${icons.demo(12)} <span data-i18n="web_demo_50k">Demo 50k</span>`;
    const btnGuide = $("btn-guide");
    if (btnGuide) btnGuide.innerHTML = `${icons.guide(12)} <span data-i18n="web_guide">Guide</span>`;
    const btnSplit = $("btn-split-view");
    if (btnSplit) btnSplit.innerHTML = `${icons.split(12)} <span data-i18n="dt_split">Split</span>`;

    installGlobalWheelGuard();
    initModalListeners();
    initLauncher();
    initDataTable();
    initGraphBuilder();
    initTabulate();
    initQuickGraph();
    initQuickReport();
    initCpkWindow();
    initFaWindow();
    initFlatnessWindow();
    initTopSubWindow();
    initExportBench();
    initSplitResizer();

    // Header actions
    $("btn-open-file").onclick = () => $("file-input").click();
    $("file-input").onchange = (e) => {
      if (e.target.files && e.target.files.length) {
        handleMeasurementFiles(e.target.files);
      }
      e.target.value = "";
    };
    $("btn-demo-50k").onclick = () => loadDemo(50000);
    $("btn-guide").onclick = openGuidedTour;
    $("lang-select").onchange = (e) => setLang(e.target.value);
    $("btn-theme").onclick = toggleTheme;
    $("btn-split-view").onclick = toggleSplitView;

    // Navigation Tabs
    document.querySelectorAll(".navtab[data-tab]").forEach((btn) => {
      btn.onclick = () => activateTab(btn.getAttribute("data-tab"));
    });

    // Table switcher
    $("table-select").onchange = async (e) => {
      const id = Number(e.target.value);
      if (!id) return;
      try {
        await switchTable(id);
      } catch (err) {
        toast(err.message, true);
      }
    };

    // Undo/Redo shortcuts when focus not inside text inputs
    document.addEventListener("keydown", (e) => {
      const tag = document.activeElement && document.activeElement.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "z") {
        if (e.shiftKey) {
          const rBtn = $("gb-redo");
          if (state.activeTab === "graph" && rBtn) rBtn.click();
          else if (state.renderer) state.renderer.redoView();
        } else {
          const uBtn = state.activeTab === "tabulate" ? $("tab-btn-undo") : $("gb-undo");
          if (uBtn) uBtn.click();
          else if (state.renderer) state.renderer.undoView();
        }
      } else if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "y") {
        const rBtn = $("gb-redo");
        if (state.activeTab === "graph" && rBtn) rBtn.click();
        else if (state.renderer) state.renderer.redoView();
      }
    });

    // Global Drag & Drop
    let dragCounter = 0;
    window.addEventListener("dragenter", (e) => {
      e.preventDefault();
      dragCounter += 1;
      $("drop-overlay").classList.add("visible");
    });
    window.addEventListener("dragleave", () => {
      dragCounter = Math.max(0, dragCounter - 1);
      if (dragCounter === 0) $("drop-overlay").classList.remove("visible");
    });
    window.addEventListener("dragover", (e) => e.preventDefault());
    window.addEventListener("drop", (e) => {
      e.preventDefault();
      dragCounter = 0;
      $("drop-overlay").classList.remove("visible");
      if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files.length) {
        handleMeasurementFiles(e.dataTransfer.files);
      }
    });

    let lastWasmErrMsg = "";
    function showWasmWarningBanner(detailMsg) {
      lastWasmErrMsg = String(detailMsg || lastWasmErrMsg || "");
      let banner = $("wasm-warn-banner");
      if (!banner) {
        banner = document.createElement("div");
        banner.id = "wasm-warn-banner";
        banner.className = "wasm-warn-banner";
        banner.setAttribute("role", "alert");
        const nav = $("navtabs");
        if (nav && nav.parentNode) nav.parentNode.insertBefore(banner, nav.nextSibling);
      }
      const titleTxt = t("wasm_blocked_title", "WebAssembly engine blocked or unavailable");
      const descTxt = t(
        "wasm_blocked_desc",
        "This preview sandbox may block WebAssembly (CSP). Please download and open this .html file directly in Chrome, Safari, or Edge."
      );
      banner.innerHTML =
        `${icons.warn(15)}` +
        `<div class="wasm-warn-banner-body">` +
        `<strong></strong> <span class="wasm-warn-desc"></span>` +
        `<div class="wasm-warn-detail"></div>` +
        `</div>` +
        `<button type="button" class="btn btn-sm btn-icon" id="wasm-warn-close" aria-label="Dismiss">${icons.close(11)}</button>`;
      banner.querySelector("strong").textContent = titleTxt + " —";
      banner.querySelector(".wasm-warn-desc").textContent = descTxt;
      banner.querySelector(".wasm-warn-detail").textContent = lastWasmErrMsg;
      banner.querySelector("#wasm-warn-close").onclick = () => banner.remove();
    }
    window.Aco.showWasmWarningBanner = showWasmWarningBanner;

    // Connect buses
    ThemeBus.on(() => {
      updateThemeButton();
      updateStatusBar();
    });
    LanguageBus.on(() => {
      updateThemeButton();
      syncTableSwitcher();
      updateStatusBar();
      if ($("wasm-warn-banner") && lastWasmErrMsg) showWasmWarningBanner(lastWasmErrMsg);
    });
    TableBus.on(() => {
      syncTableSwitcher();
      updateStatusBar();
    });
    StatusBus.on(() => updateStatusBar());

    // Initial state sync
    setTheme("light");
    applyI18n(document);
    syncTableSwitcher();
    updateThemeButton();
    updateStatusBar();

    // Boot Rust/WASM engine
    try {
      const t0 = performance.now();
      const mode = await window.AcoEngine.init();
      const dt = (performance.now() - t0).toFixed(0);
      const b = $("engine-badge");
      if (b) {
        b.textContent = `WASM · ${mode === "worker" ? "Worker" : "Main"}`;
        b.title = `Rust/WASM ready (${mode}) in ${dt} ms`;
        b.className = "engine-badge ok";
      }
      setStatus(`Ready — Rust/WASM (${mode}) initialized in ${dt} ms`, "ok");
    } catch (err) {
      const msg = err && err.message ? err.message : String(err);
      const b = $("engine-badge");
      if (b) {
        b.textContent = "WASM Err";
        b.title = msg;
        b.className = "engine-badge warn";
      }
      showWasmWarningBanner(msg);
      setStatus(`WASM init failed: ${msg}`, "error");
      toast(msg, true);
    }
  }

  window.Aco.activateTab = activateTab;
  window.Aco.toggleSplitView = toggleSplitView;
  window.Aco.loadDemo = loadDemo;
  window.addEventListener("DOMContentLoaded", init);
})();
