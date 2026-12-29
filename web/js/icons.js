/**
 * Inline SVG Icon Helpers — JMP 17/18 Pro Visual System (zero emoji chrome).
 * Includes Modeling-Type icons, Toolbar icons, 12-Icon JMP Tool Strip, and 21 Graph Builder Element icons.
 */
(function () {
  "use strict";

  window.Aco = window.Aco || {};

  function modelingTypeIcon(modelingType, size) {
    const s = size || 13;
    const t = String(modelingType || "").toLowerCase();
    if (t === "continuous" || t === "numeric") {
      return (
        `<svg width="${s}" height="${s}" viewBox="0 0 14 14" aria-hidden="true">` +
        `<polygon points="7,1.8 12.2,12 1.8,12" fill="#2b7cf6" stroke="#1e62cc" stroke-width="1"/>` +
        `</svg>`
      );
    }
    if (t === "ordinal") {
      return (
        `<svg width="${s}" height="${s}" viewBox="0 0 14 14" aria-hidden="true">` +
        `<rect x="1.5" y="8.5" width="3.2" height="3.8" fill="#16a34a"/>` +
        `<rect x="5.4" y="5.5" width="3.2" height="6.8" fill="#16a34a"/>` +
        `<rect x="9.3" y="2.2" width="3.2" height="10.1" fill="#16a34a"/>` +
        `</svg>`
      );
    }
    return (
      `<svg width="${s}" height="${s}" viewBox="0 0 14 14" aria-hidden="true">` +
      `<rect x="2" y="2.2" width="4.8" height="2.2" fill="#c8372d"/>` +
      `<rect x="2" y="5.9" width="9.8" height="2.2" fill="#c8372d"/>` +
      `<rect x="2" y="9.6" width="7.2" height="2.2" fill="#c8372d"/>` +
      `</svg>`
    );
  }

  function redTriangleSvg(size) {
    const s = size || 9;
    return (
      `<svg width="${s}" height="${s}" viewBox="0 0 10 10" aria-hidden="true">` +
      `<polygon points="1.5,2.5 8.5,2.5 5,8.2"/>` +
      `</svg>`
    );
  }

  function chevronSvg(size) {
    const s = size || 12;
    return (
      `<svg width="${s}" height="${s}" viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">` +
      `<polyline points="2.5,4.2 6,7.8 9.5,4.2"/>` +
      `</svg>`
    );
  }

  const ICONS = {
    app: '<polygon points="2,13 2,3 14,3" fill="none" stroke="currentColor" stroke-width="1.5"/><rect x="4" y="8" width="2.4" height="5" fill="currentColor"/><rect x="7.5" y="5" width="2.4" height="8" fill="currentColor"/><rect x="11" y="7" width="2.4" height="6" fill="currentColor"/>',
    open: '<path d="M2 4.5a1 1 0 0 1 1-1h3.2l1.4 1.5H13a1 1 0 0 1 1 1V12a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1z" fill="none" stroke="currentColor" stroke-width="1.4"/>',
    demo: '<path d="M3 12V7m4 5V3m4 9V5m3 7H1" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/>',
    guide: '<circle cx="8" cy="8" r="6" fill="none" stroke="currentColor" stroke-width="1.4"/><path d="M6.4 6.2a1.7 1.7 0 1 1 2.4 1.5c-.5.3-.8.6-.8 1.3M8 11.4v.2" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/>',
    sun: '<circle cx="8" cy="8" r="3" fill="none" stroke="currentColor" stroke-width="1.4"/><path d="M8 1.5v1.6M8 12.9v1.6M1.5 8h1.6M12.9 8h1.6M3.4 3.4l1.1 1.1M11.5 11.5l1.1 1.1M3.4 12.6l1.1-1.1M11.5 4.5l1.1-1.1" stroke="currentColor" stroke-width="1.3" stroke-linecap="round"/>',
    moon: '<path d="M12.8 9.8A5.5 5.5 0 0 1 6.2 3.2a5.5 5.5 0 1 0 6.6 6.6z" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/>',
    home: '<path d="M2.2 7.8 8 2.8l5.8 5M4 6.5V13h8V6.5" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/>',
    table: '<rect x="2" y="2.5" width="12" height="11" rx="1" fill="none" stroke="currentColor" stroke-width="1.4"/><path d="M2 6h12M6 6v7.5M10 6v7.5M2 9.8h12" stroke="currentColor" stroke-width="1.1"/>',
    chart: '<path d="M2.5 13V2.5M2.5 13H14" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/><circle cx="6" cy="9.5" r="1.3" fill="currentColor"/><circle cx="9.2" cy="6.2" r="1.3" fill="currentColor"/><circle cx="12.5" cy="4.2" r="1.3" fill="currentColor"/>',
    tabulate: '<rect x="2" y="2.5" width="12" height="11" rx="1" fill="none" stroke="currentColor" stroke-width="1.4"/><path d="M2 6h12M6 2.5v11M2 9.8h12" stroke="currentColor" stroke-width="1.2"/>',
    export: '<path d="M8 2.5v7.5m0 0-3-3m3 3 3-3M2.5 11v1.8a1 1 0 0 0 1 1h9a1 1 0 0 0 1-1V11" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/>',
    stack: '<rect x="2" y="2.5" width="12" height="3" rx="0.6" fill="none" stroke="currentColor" stroke-width="1.3"/><rect x="2" y="6.7" width="12" height="3" rx="0.6" fill="none" stroke="currentColor" stroke-width="1.3"/><rect x="2" y="10.9" width="12" height="3" rx="0.6" fill="none" stroke="currentColor" stroke-width="1.3"/>',
    spec: '<path d="M2 4.5h12M2 11.5h12" stroke="#c8372d" stroke-width="1.4" stroke-dasharray="2.5 1.8"/><path d="M2 8h12" stroke="#16a34a" stroke-width="1.3"/>',
    formula: '<path d="M5 13c1.5 0 2-1.5 2.5-5S8.5 3 10.5 3m-5 4.5h4.5m1 5.5 2.8-3.5m0 3.5L11 9.5" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/>',
    clean: '<path d="M3 13h10M4.5 10.5l5.8-7 1.7 1.4-5.8 7-2.6.9z" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linejoin="round"/>',
    dedup: '<circle cx="6.2" cy="5.5" r="2.3" fill="none" stroke="currentColor" stroke-width="1.3"/><path d="M2 12.5c0-2 1.9-3.5 4.2-3.5s4.2 1.5 4.2 3.5M10.5 5.5h3.5M12.2 3.8v3.4" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round"/>',
    split: '<rect x="1.8" y="2.5" width="12.4" height="11" rx="1" fill="none" stroke="currentColor" stroke-width="1.4"/><line x1="8" y1="2.5" x2="8" y2="13.5" stroke="currentColor" stroke-width="1.4"/>',
    exclude: '<circle cx="8" cy="8" r="5.5" fill="none" stroke="currentColor" stroke-width="1.4"/><line x1="4.2" y1="11.8" x2="11.8" y2="4.2" stroke="currentColor" stroke-width="1.4"/>',
    hide: '<path d="M1.8 8s2.4-4 6.2-4 6.2 4 6.2 4-2.4 4-6.2 4-6.2-4-6.2-4z" fill="none" stroke="currentColor" stroke-width="1.3"/><line x1="2.5" y1="13" x2="13.5" y2="3" stroke="currentColor" stroke-width="1.3"/>',
    label: '<path d="M3.5 2.5v11M3.5 3h8l-2 2.8 2 2.7h-8" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/>',
    reset: '<path d="M3 8a5 5 0 1 1 1.5 3.6M3 8V4.5M3 8h3.5" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/>',
    undo: '<path d="M5 4 2 7l3 3M2 7h7a4 4 0 0 1 0 8H7" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/>',
    redo: '<path d="M11 4l3 3-3 3M14 7H7a4 4 0 0 0 0 8h2" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/>',
    close: '<path d="M4 4l8 8M12 4l-8 8" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/>',
    caret: '<polygon points="4,6 12,6 8,10.5" fill="currentColor"/>',
    info: '<circle cx="8" cy="8" r="5.8" fill="none" stroke="currentColor" stroke-width="1.3"/><path d="M8 7.2v4M8 5v.2" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/>',
    check: '<path d="M3 8.2 6.5 11.6 13 4.5" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/>',
    error: '<circle cx="8" cy="8" r="5.8" fill="none" stroke="currentColor" stroke-width="1.3"/><path d="M5.6 5.6l4.8 4.8M10.4 5.6l-4.8 4.8" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/>',
    warn: '<path d="M8 2.2 14 13H2z" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linejoin="round"/><path d="M8 6.4v3.2M8 11.2v.2" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/>',
    search: '<circle cx="7" cy="7" r="4.2" fill="none" stroke="currentColor" stroke-width="1.4"/><line x1="10.2" y1="10.2" x2="13.5" y2="13.5" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/>',
    filter: '<path d="M2 3h12L9.5 8.2v4.3l-3 1.5V8.2z" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linejoin="round"/>',
    // 12-Icon JMP Tool Strip
    tool_arrow: '<polygon points="4,2 4,13 7,10.2 9.4,14 11,13 8.6,9.2 12.2,9.2" fill="currentColor"/>',
    tool_help: '<circle cx="8" cy="8" r="5.8" fill="none" stroke="currentColor" stroke-width="1.3"/><path d="M6.4 6.2a1.7 1.7 0 1 1 2.4 1.5c-.5.3-.8.6-.8 1.3M8 11.4v.2" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/>',
    tool_select: '<path d="M3 3h10v10H3z" fill="none" stroke="currentColor" stroke-width="1.3" stroke-dasharray="2.5 1.8"/>',
    tool_scroller: '<path d="M8 2l-2.5 3h5zM8 14l-2.5-3h5zM2 8l3-2.5v5zM14 8l-3-2.5v5z" fill="currentColor"/>',
    tool_grabber: '<path d="M5.5 8.5V4.5a.9.9 0 0 1 1.8 0V7m0-2.5a.9.9 0 0 1 1.8 0V7m0-2a.9.9 0 0 1 1.8 0v4c0 2.5-1.5 4.2-3.8 4.2-1.8 0-3-1.1-3.8-2.8l-.8-1.8a.9.9 0 0 1 1.6-.8l.9 1.3" fill="none" stroke="currentColor" stroke-width="1.2" stroke-linecap="round" stroke-linejoin="round"/>',
    tool_brush: '<path d="M12.5 2.5 7 8l1.2 1.2 5.5-5.5zM6.5 8.5c-1.5.5-2.8 1.6-3.2 3.8 1.8-.3 3.4-1.3 4.2-2.8z" fill="currentColor"/>',
    tool_lasso: '<path d="M4.5 9.5C2.2 8 2.5 4.5 6.2 3.4c3.8-1 7.3.8 7 3.6-.3 2.7-4 4-6.8 3.1m-1.4 0c-.8 1-.8 2.2.2 2.8" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round"/>',
    tool_magnifier: '<circle cx="6.8" cy="6.8" r="4" fill="none" stroke="currentColor" stroke-width="1.4"/><line x1="9.8" y1="9.8" x2="13.5" y2="13.5" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/><path d="M6.8 5v3.6M5 6.8h3.6" stroke="currentColor" stroke-width="1.2"/>',
    tool_crosshair: '<line x1="8" y1="2" x2="8" y2="14" stroke="currentColor" stroke-width="1.2"/><line x1="2" y1="8" x2="14" y2="8" stroke="currentColor" stroke-width="1.2"/><circle cx="8" cy="8" r="2.2" fill="none" stroke="currentColor" stroke-width="1.2"/>',
    tool_ruler: '<rect x="1.5" y="5.5" width="13" height="5" rx="0.6" fill="none" stroke="currentColor" stroke-width="1.3"/><path d="M4.5 5.5v2.2M7 5.5v1.6M9.5 5.5v2.2M12 5.5v1.6" stroke="currentColor" stroke-width="1.1"/>',
    // 15+ Graph Builder Element Icons
    el_points: '<circle cx="4" cy="11" r="1.4" fill="currentColor"/><circle cx="7" cy="6.5" r="1.4" fill="currentColor"/><circle cx="10.2" cy="9" r="1.4" fill="currentColor"/><circle cx="12.5" cy="4.2" r="1.4" fill="currentColor"/>',
    el_smoother: '<path d="M2 11.5C4.5 11.5 5.5 4.8 8 4.8s3.5 5.5 6 2" fill="none" stroke="#1F5AA6" stroke-width="1.8" stroke-linecap="round"/>',
    el_fit: '<circle cx="4" cy="11" r="1" fill="currentColor"/><circle cx="7.5" cy="8" r="1" fill="currentColor"/><circle cx="11.5" cy="4.5" r="1" fill="currentColor"/><line x1="2" y1="12.8" x2="14" y2="2.8" stroke="#c8372d" stroke-width="1.5"/>',
    el_ellipse: '<ellipse cx="8" cy="8" rx="5.8" ry="3.2" transform="rotate(-28 8 8)" fill="rgba(43,124,246,0.18)" stroke="#1F5AA6" stroke-width="1.4"/>',
    el_contour: '<ellipse cx="8" cy="8" rx="5.8" ry="4.2" fill="none" stroke="currentColor" stroke-width="1.1"/><ellipse cx="8" cy="8" rx="3.5" ry="2.4" fill="none" stroke="#1F5AA6" stroke-width="1.2"/><circle cx="8" cy="8" r="1" fill="#c8372d"/>',
    el_line: '<polyline points="2,11.5 5.5,7 9,9.5 13.5,3.5" fill="none" stroke="#1F5AA6" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>',
    el_bar: '<rect x="2.5" y="7.5" width="2.8" height="6" fill="#4169C1"/><rect x="6.6" y="3.5" width="2.8" height="10" fill="#4169C1"/><rect x="10.7" y="6" width="2.8" height="7.5" fill="#4169C1"/>',
    el_area: '<polygon points="2,13 2,9.5 5.8,5.8 9.8,8 14,3.5 14,13" fill="rgba(65,105,193,0.35)" stroke="#1F5AA6" stroke-width="1.3"/>',
    el_box: '<line x1="8" y1="2" x2="8" y2="5" stroke="#1F5AA6" stroke-width="1.3"/><line x1="8" y1="11" x2="8" y2="14" stroke="#1F5AA6" stroke-width="1.3"/><rect x="4.5" y="5" width="7" height="6" fill="none" stroke="#1F5AA6" stroke-width="1.3"/><line x1="4.5" y1="8.2" x2="11.5" y2="8.2" stroke="#1F5AA6" stroke-width="1.5"/>',
    el_hist: '<rect x="2" y="9" width="2.8" height="4.5" fill="currentColor" opacity="0.65"/><rect x="5" y="4.5" width="2.8" height="9" fill="#4169C1"/><rect x="8" y="3" width="2.8" height="10.5" fill="#4169C1"/><rect x="11" y="7.5" width="2.8" height="6" fill="currentColor" opacity="0.65"/>',
    el_heatmap: '<rect x="2" y="2" width="3.8" height="3.8" fill="#dbeafe"/><rect x="6.1" y="2" width="3.8" height="3.8" fill="#60a5fa"/><rect x="10.2" y="2" width="3.8" height="3.8" fill="#1e40af"/><rect x="2" y="6.1" width="3.8" height="3.8" fill="#93c5fd"/><rect x="6.1" y="6.1" width="3.8" height="3.8" fill="#1d4ed8"/><rect x="10.2" y="6.1" width="3.8" height="3.8" fill="#60a5fa"/><rect x="2" y="10.2" width="3.8" height="3.8" fill="#eff6ff"/><rect x="6.1" y="10.2" width="3.8" height="3.8" fill="#93c5fd"/><rect x="10.2" y="10.2" width="3.8" height="3.8" fill="#3b82f6"/>',
    el_pie: '<circle cx="8" cy="8" r="5.6" fill="#9EB5DC" stroke="#1F5AA6" stroke-width="1"/><path d="M8 8V2.4A5.6 5.6 0 0 1 13.6 8z" fill="#1F5AA6"/><path d="M8 8h5.6A5.6 5.6 0 0 1 8 13.6z" fill="#C24149"/>',
    el_treemap: '<rect x="2" y="2" width="6.8" height="7" fill="#4169C1"/><rect x="9.3" y="2" width="4.7" height="4.2" fill="#9EB5DC"/><rect x="9.3" y="6.7" width="4.7" height="2.3" fill="#C24149"/><rect x="2" y="9.5" width="4.6" height="4.5" fill="#16a34a"/><rect x="7.1" y="9.5" width="6.9" height="4.5" fill="#64748b"/>',
    el_mosaic: '<rect x="2" y="2" width="5.5" height="8" fill="#4169C1"/><rect x="2" y="10.4" width="5.5" height="3.6" fill="#C24149"/><rect x="8.1" y="2" width="5.9" height="4.6" fill="#4169C1"/><rect x="8.1" y="7" width="5.9" height="7" fill="#C24149"/>',
    el_caption: '<rect x="2" y="4" width="12" height="8" rx="1" fill="none" stroke="currentColor" stroke-width="1.3"/><line x1="4.5" y1="6.8" x2="11.5" y2="6.8" stroke="currentColor" stroke-width="1.2"/><line x1="4.5" y1="9.4" x2="9.2" y2="9.4" stroke="#1F5AA6" stroke-width="1.3"/>',
    // Tabulate extra
    star: '<polygon points="8,1.8 9.9,6 14.4,6.4 11,9.3 12,13.8 8,11.4 4,13.8 5,9.3 1.6,6.4 6.1,6" fill="none" stroke="currentColor" stroke-width="1.2"/>',
    copy: '<rect x="5" y="5" width="8.5" height="8.5" rx="1" fill="none" stroke="currentColor" stroke-width="1.3"/><path d="M3 10.5H2.5a1 1 0 0 1-1-1v-7a1 1 0 0 1 1-1h7a1 1 0 0 1 1 1V3" fill="none" stroke="currentColor" stroke-width="1.3"/>',
    plus: '<line x1="8" y1="3" x2="8" y2="13" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/><line x1="3" y1="8" x2="13" y2="8" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/>',
    trash: '<path d="M2.5 4.5h11M5.5 4.5V3h5v1.5M4 4.5l.8 9h6.4l.8-9" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linejoin="round"/>'
  };

  function icon(name, size) {
    const s = size || 13;
    const body = ICONS[name] || ICONS.info;
    return `<svg width="${s}" height="${s}" viewBox="0 0 16 16" aria-hidden="true">${body}</svg>`;
  }

  const api = {
    modelingTypeIcon,
    redTriangleSvg,
    chevronSvg,
    icon
  };
  for (const name of Object.keys(ICONS)) {
    api[name] = (size) => icon(name, size);
  }
  window.Aco.icons = api;
})();
