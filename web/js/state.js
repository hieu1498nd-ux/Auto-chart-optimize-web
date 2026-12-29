/**
 * Reactive State Store & Signal Buses (`ThemeBus`, `LanguageBus`, `TableBus`, `StatusBus`).
 */
(function () {
  "use strict";

  window.Aco = window.Aco || {};

  function createBus() {
    const listeners = new Set();
    return {
      on(fn) {
        listeners.add(fn);
        return () => listeners.delete(fn);
      },
      off(fn) {
        listeners.delete(fn);
      },
      emit(payload) {
        for (const fn of listeners) {
          try {
            fn(payload);
          } catch (err) {
            console.error("[AcoBus listener error]", err);
          }
        }
      }
    };
  }

  const ThemeBus = createBus();
  const LanguageBus = createBus();
  const TableBus = createBus();
  const StatusBus = createBus();

  const state = {
    tables: [], // [{ id, name, stack_depth, row_count, parent_id, root_id }]
    activeTableId: null,
    schema: null,
    batchDatasets: [], // [{ id, name, sheet, table_id, schema, cleaned_count, detected_limits_count }]
    theme: "light",
    lang: "en",
    activeTab: "home",
    splitView: false,
    statusMsg: "Ready",
    statusLevel: "info",
    // Launcher mapping state
    rawTableId: null,
    rawSchema: null,
    rawFileName: "",
    rawCleanedCount: 0,
    mlTableId: null,
    mlSchema: null,
    mlFileName: "",
    mlAddedCols: new Set(),
    bmBytes: null,
    bmFileName: "",
    bmSheets: [],
    bmSelectedSheet: "",
    bmMode: "table2",
    bmInfo: null,
    bmTableId: null,
    bmAddedCols: new Set(),
    autoClean: true,
    extraSentinels: "",
    // Data Table filter state
    dtSearchCol: "",
    dtSearchText: "",
    dtFailOnly: false,
    // Shared Graph Builder / Tabulate / Export state
    filters: [],
    filterCombinator: "AND",
    elements: new Set(["Points", "Box Plot"]),
    zones: {
      x: "", y: "", group_x: "", group_y: "", overlay: "",
      color: "", size: "", map_shape: "", freq: "", wrap: "", page: ""
    },
    slides: [],
    lastTabulateReq: null,
    renderer: null,
    chartMeta: null,
    hoverTimer: null
  };

  function $(id) {
    return document.getElementById(id);
  }

  function t(key, fallback) {
    const i18n = window.__ACO_I18N__;
    const dict = (i18n && i18n[state.lang]) || {};
    if (Object.prototype.hasOwnProperty.call(dict, key)) return dict[key];
    const en = (i18n && i18n.en) || {};
    if (Object.prototype.hasOwnProperty.call(en, key)) return en[key];
    return fallback !== undefined ? fallback : key;
  }

  function escapeHtml(s) {
    return String(s ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function stripDisplayPrefix(name) {
    return String(name ?? "").replace(/^(Raw|ML|BM):\s*/i, "");
  }

  function getModelingType(col) {
    if (!col) return "Nominal";
    if (col.modeling_type) return col.modeling_type;
    return col.dtype === "numeric" ? "Continuous" : "Nominal";
  }

  function formatNum(v) {
    if (v === null || v === undefined || v === "") return "";
    const n = Number(v);
    if (!Number.isFinite(n)) return "";
    return Number(n.toPrecision(6)).toString();
  }

  function applyI18n(root) {
    const scope = root || document;
    scope.querySelectorAll("[data-i18n]").forEach((el) => {
      const k = el.getAttribute("data-i18n");
      const val = t(k, el.textContent);
      if (val) el.textContent = val;
    });
    scope.querySelectorAll("[data-i18n-placeholder]").forEach((el) => {
      const k = el.getAttribute("data-i18n-placeholder");
      const val = t(k, el.getAttribute("placeholder") || "");
      if (val) el.setAttribute("placeholder", val);
    });
    scope.querySelectorAll("[data-i18n-title]").forEach((el) => {
      const k = el.getAttribute("data-i18n-title");
      const val = t(k, el.getAttribute("title") || "");
      if (val) el.setAttribute("title", val);
    });
  }

  function toast(msg, isErr) {
    const text = String(msg ?? "");
    if (isErr && text.includes("WebAssembly engine unavailable") && typeof window.Aco.showWasmWarningBanner === "function") {
      window.Aco.showWasmWarningBanner(text);
    }
    const el = $("toast");
    if (!el) return;
    el.textContent = text;
    el.className = "toast show" + (isErr ? " err" : "");
    clearTimeout(el._timer);
    el._timer = setTimeout(() => {
      el.classList.remove("show");
    }, isErr ? 4500 : 3000);
  }

  function setStatus(msg, level) {
    state.statusMsg = String(msg ?? "");
    state.statusLevel = level || "info";
    StatusBus.emit({ msg: state.statusMsg, level: state.statusLevel });
  }

  function setTheme(theme) {
    const norm = String(theme).toLowerCase() === "dark" ? "dark" : "light";
    state.theme = norm;
    document.documentElement.setAttribute("data-theme", norm);
    if (state.renderer && typeof state.renderer.setTheme === "function") {
      state.renderer.setTheme(norm === "dark");
    }
    ThemeBus.emit(norm);
  }

  function toggleTheme() {
    setTheme(state.theme === "dark" ? "light" : "dark");
  }

  function setLang(lang) {
    const norm = ["en", "vi", "zh"].includes(lang) ? lang : "en";
    state.lang = norm;
    const sel = $("lang-select");
    if (sel && sel.value !== norm) sel.value = norm;
    applyI18n(document);
    LanguageBus.emit(norm);
  }

  function downloadBytes(bytes, filename, mime) {
    const blob = new Blob([bytes], { type: mime });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1500);
  }

  function autoSelectDefaultZones(schema) {
    if (!schema || !schema.columns) return;
    const cols = schema.columns.map((c) => c.name);
    const numCols = schema.columns.filter((c) => c.dtype === "numeric").map((c) => c.name);
    const catCols = schema.columns.filter((c) => c.dtype === "categorical").map((c) => c.name);
    if (!cols.includes(state.zones.x)) {
      state.zones.x = cols.includes("Label")
        ? "Label"
        : (cols.includes("Vendor") ? "Vendor" : (catCols[0] || cols[0] || ""));
    }
    if (!cols.includes(state.zones.y)) {
      state.zones.y = cols.includes("Data")
        ? "Data"
        : (numCols[0] || cols[1] || cols[0] || "");
    }
    ["group_x", "group_y", "overlay", "color", "size", "map_shape", "freq", "wrap", "page"].forEach((k) => {
      if (!cols.includes(state.zones[k])) state.zones[k] = "";
    });
  }

  function registerTable(id, schema, opts) {
    const options = opts || {};
    const entry = {
      id,
      name: schema.name,
      stack_depth: schema.stack_depth || 0,
      row_count: schema.row_count || 0,
      parent_id: schema.parent_id != null ? schema.parent_id : (options.parent_id ?? null),
      root_id: schema.root_id != null ? schema.root_id : (options.root_id ?? id)
    };
    const idx = state.tables.findIndex((tb) => tb.id === id);
    if (idx >= 0) state.tables[idx] = entry;
    else state.tables.push(entry);

    if (options.activate !== false) {
      state.activeTableId = id;
      state.schema = schema;
      if (options.resetFilters !== false) {
        state.filters = [];
        state.dtSearchText = "";
        state.dtSearchCol = "";
        state.dtFailOnly = false;
      }
      autoSelectDefaultZones(schema);
      TableBus.emit({ type: "active-changed", tableId: id, schema, resetScroll: options.resetScroll !== false });
    } else {
      TableBus.emit({ type: "list-changed", tableId: id, schema });
    }
  }

  async function refreshActiveSchema(reason) {
    if (!state.activeTableId) return null;
    const { meta } = await window.AcoEngine.exec({ op: "get_schema", table_id: state.activeTableId });
    state.schema = meta.schema;
    const entry = state.tables.find((tb) => tb.id === state.activeTableId);
    if (entry) {
      entry.row_count = meta.schema.row_count;
      entry.name = meta.schema.name;
      entry.stack_depth = meta.schema.stack_depth || 0;
    }
    TableBus.emit({ type: reason || "schema-updated", tableId: state.activeTableId, schema: meta.schema });
    return meta.schema;
  }

  async function switchTable(id) {
    const { meta } = await window.AcoEngine.exec({ op: "get_schema", table_id: Number(id) });
    registerTable(Number(id), meta.schema, { activate: true, resetFilters: true, resetScroll: true });
    return meta.schema;
  }

  function installGlobalWheelGuard() {
    document.addEventListener("wheel", (e) => {
      const target = e.target;
      if (!target) return;
      const tag = target.tagName;
      // Guard <input type="number"> and <select> inside scrollable containers against accidental wheel mutations
      if (tag === "INPUT" && target.type === "number") {
        if (document.activeElement === target) {
          e.preventDefault();
          target.blur();
        }
      } else if (tag === "SELECT") {
        if (document.activeElement === target && target.closest(".launcher-left, .launcher-right, .dt-sidebar, .gb-sidebar, .tab-controls, .modal-body, .vtable-wrap")) {
          e.preventDefault();
        }
      }
    }, { passive: false, capture: true });
  }

  window.Aco.state = state;
  window.Aco.ThemeBus = ThemeBus;
  window.Aco.LanguageBus = LanguageBus;
  window.Aco.TableBus = TableBus;
  window.Aco.StatusBus = StatusBus;
  window.Aco.$ = $;
  window.Aco.t = t;
  window.Aco.escapeHtml = escapeHtml;
  window.Aco.stripDisplayPrefix = stripDisplayPrefix;
  window.Aco.getModelingType = getModelingType;
  window.Aco.formatNum = formatNum;
  window.Aco.applyI18n = applyI18n;
  window.Aco.toast = toast;
  window.Aco.setStatus = setStatus;
  window.Aco.setTheme = setTheme;
  window.Aco.toggleTheme = toggleTheme;
  window.Aco.setLang = setLang;
  window.Aco.downloadBytes = downloadBytes;
  window.Aco.autoSelectDefaultZones = autoSelectDefaultZones;
  window.Aco.registerTable = registerTable;
  window.Aco.refreshActiveSchema = refreshActiveSchema;
  window.Aco.switchTable = switchTable;
  window.Aco.installGlobalWheelGuard = installGlobalWheelGuard;
})();
