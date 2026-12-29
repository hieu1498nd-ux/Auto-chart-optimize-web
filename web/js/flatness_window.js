/**
 * Flatness Heatmap 2D/3D Workspace (`#view-flatness`).
 * Supports CMM :BEGIN/:END, .jrp, 2D Grid, XYZ, Multi-Unit.
 * 2D: JMP Blue-Gray-Red + marching-squares contours + Top Case hollow cutouts.
 * 3D: Lean 14-Band Scan Rainbow painter's-algorithm Canvas 2D rotatable surface (zero Three.js!).
 */
(function () {
  "use strict";

  window.Aco = window.Aco || {};
  const { state, $, escapeHtml, formatNum, icons, createDisclosureBox, ThemeBus, toast, setStatus, downloadBytes, buildSinglePagePdfFromJpeg } = window.Aco;

  const BGR = ["#2b4bff", "#798bff", "#c8c8cd", "#e86464", "#ff1a1a"];
  const RAINBOW_14 = [
    "#0b24fb", "#0856ff", "#008cff", "#00c2ff", "#00e6d0", "#00dc73", "#52e600",
    "#b8f000", "#ffea00", "#ffc400", "#ff9400", "#ff6600", "#ff3b14", "#ff2a2a"
  ];

  let metaInfo = null;
  let lastGrid = null;
  let mode3d = false;
  let yaw = -0.6;
  let pitch = 0.55;
  let zMinOverride = null;
  let zMaxOverride = null;
  let refs = {};

  function hexToRgb(h) {
    const n = parseInt(h.slice(1), 16);
    return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
  }

  function sampleBgr(t) {
    const cl = Math.max(0, Math.min(1, t));
    const idx = cl * (BGR.length - 1);
    const i0 = Math.floor(idx), i1 = Math.min(BGR.length - 1, i0 + 1);
    const f = idx - i0;
    const c0 = hexToRgb(BGR[i0]), c1 = hexToRgb(BGR[i1]);
    return `rgb(${Math.round(c0[0] + (c1[0] - c0[0]) * f)},${Math.round(c0[1] + (c1[1] - c0[1]) * f)},${Math.round(c0[2] + (c1[2] - c0[2]) * f)})`;
  }

  function sampleRainbow14(t) {
    const cl = Math.max(0, Math.min(1, t));
    return RAINBOW_14[Math.min(RAINBOW_14.length - 1, Math.floor(cl * RAINBOW_14.length))];
  }

  async function loadFile(file) {
    if (!file) return;
    try {
      const bytes = new Uint8Array(await file.arrayBuffer());
      const { meta } = await window.AcoEngine.exec({ op: "flatness_load", file_name: file.name }, bytes);
      metaInfo = meta;
      refs.caseSel.value = meta.case_type || "Top Case";
      refs.nxIn.value = String(meta.default_nx || 6);
      refs.nyIn.value = String(meta.default_ny || 8);
      refs.unitSel.innerHTML = (meta.units || []).map((u) => `<option value="${escapeHtml(u)}">${escapeHtml(u)}</option>`).join("");
      zMinOverride = null; zMaxOverride = null;
      await refreshQuery();
      setStatus(`Flatness loaded ${file.name} (${meta.mode}, ${meta.case_type})`, "ok");
    } catch (err) {
      toast(`Flatness load failed: ${err.message}`, true);
    }
  }

  async function refreshQuery() {
    if (!metaInfo) return;
    try {
      const { meta } = await window.AcoEngine.exec({
        op: "flatness_query",
        unit: refs.unitSel.value || (metaInfo.units && metaInfo.units[0]) || "Unit 1",
        case_type: refs.caseSel.value || metaInfo.case_type,
        nx: Math.max(2, parseInt(refs.nxIn.value, 10) || 6),
        ny: Math.max(2, parseInt(refs.nyIn.value, 10) || 8),
        include_3d: mode3d,
        contour_levels: 6
      });
      lastGrid = meta;
      if (refs.kpiBox) {
        refs.kpiBox.innerHTML =
          `<span class="chip">PV: ${formatNum(meta.flatness_pv)}</span>` +
          `<span class="chip">μ: ${formatNum(meta.mean)}</span>` +
          `<span class="chip">σ: ${formatNum(meta.std)}</span>` +
          `<span class="chip">N: ${meta.valid_count}</span>`;
      }
      if (zMinOverride === null && Number.isFinite(meta.z_min)) refs.zMinIn.value = String(meta.z_min.toFixed(3));
      if (zMaxOverride === null && Number.isFinite(meta.z_max)) refs.zMaxIn.value = String(meta.z_max.toFixed(3));
      drawCanvas();
    } catch (err) {
      toast(`Flatness query error: ${err.message}`, true);
    }
  }

  function draw2D(ctx, w, h, g, forceLight) {
    const isDark = forceLight ? false : state.theme === "dark";
    const bg = isDark ? "#0f172a" : "#ffffff";
    const fg = isDark ? "#f1f5f9" : "#111111";
    const border = isDark ? "#475569" : "#94a3b8";

    ctx.fillStyle = bg; ctx.fillRect(0, 0, w, h);
    const m = { l: 54, r: 78, t: 34, b: 36 };
    const pw = Math.max(80, w - m.l - m.r);
    const ph = Math.max(80, h - m.t - m.b);
    const xE = g.x_edges || [0, 1], yE = g.y_edges || [0, 1];
    const nx = xE.length - 1, ny = yE.length - 1;
    const x0 = xE[0], x1 = xE[nx], y0 = yE[0], y1 = yE[ny];
    const toPx = (x, y) => [m.l + ((x - x0) / Math.max(1e-9, x1 - x0)) * pw, m.t + ph - ((y - y0) / Math.max(1e-9, y1 - y0)) * ph];

    const zLo = zMinOverride != null ? zMinOverride : g.z_min;
    const zHi = zMaxOverride != null ? zMaxOverride : g.z_max;
    const zSpan = Math.max(1e-9, zHi - zLo);
    const isTop = (refs.caseSel.value || "").toLowerCase().includes("top");

    ctx.fillStyle = fg; ctx.font = "700 12px -apple-system, sans-serif"; ctx.textAlign = "center";
    ctx.fillText(`2D Flatness — ${refs.caseSel.value} (${refs.unitSel.value})`, m.l + pw / 2, 18);

    const grid = g.grid || [];
    for (let ry = 0; ry < ny; ry++) {
      for (let cx = 0; cx < nx; cx++) {
        const val = grid[ry * nx + cx];
        const [px0, py1] = toPx(xE[cx], yE[ry]);
        const [px1, py0] = toPx(xE[cx + 1], yE[ry + 1]);
        if (val === null || val === undefined || !Number.isFinite(val)) {
          ctx.fillStyle = isDark ? "#1e293b" : "#f1f5f9";
        } else {
          ctx.fillStyle = sampleBgr((val - zLo) / zSpan);
        }
        ctx.fillRect(px0, py0, Math.max(1, px1 - px0), Math.max(1, py1 - py0));
        ctx.strokeStyle = isDark ? "rgba(15,23,42,0.5)" : "rgba(255,255,255,0.65)";
        ctx.lineWidth = 0.8;
        ctx.strokeRect(px0, py0, Math.max(1, px1 - px0), Math.max(1, py1 - py0));
        if (refs.valChk.checked && Number.isFinite(val) && (px1 - px0) > 28 && (py1 - py0) > 14) {
          ctx.fillStyle = "#111111"; ctx.font = "600 9.5px -apple-system, sans-serif";
          ctx.textAlign = "center"; ctx.textBaseline = "middle";
          ctx.fillText(val.toFixed(3), (px0 + px1) / 2, (py0 + py1) / 2);
        }
      }
    }

    // Marching-squares contours (drawn beneath hollow cutouts)
    if (refs.cntChk.checked && Array.isArray(g.contours)) {
      ctx.strokeStyle = isDark ? "rgba(255,255,255,0.65)" : "rgba(17,17,17,0.55)";
      ctx.lineWidth = 1;
      for (const ct of g.contours) {
        ctx.beginPath();
        for (const seg of (ct.segments || [])) {
          const [ax, ay] = toPx(seg[0], seg[1]);
          const [bx, by] = toPx(seg[2], seg[3]);
          ctx.moveTo(ax, ay); ctx.lineTo(bx, by);
        }
        ctx.stroke();
      }
    }

    // Hollow Top Case Keyboard & Trackpad cutouts (kept cleanly hollow above contours)
    if (isTop) {
      [[-130, -174, 130, -98, "Keyboard"], [-52, -76, 52, -24, "Trackpad"]].forEach(([kx0, ky0, kx1, ky1, lbl]) => {
        const [ax, ay] = toPx(kx0, ky1);
        const [bx, by] = toPx(kx1, ky0);
        if (bx < m.l || ax > m.l + pw || by < m.t || ay > m.t + ph) return;
        ctx.fillStyle = bg; ctx.fillRect(ax, ay, bx - ax, by - ay);
        ctx.strokeStyle = border; ctx.lineWidth = 1.4; ctx.strokeRect(ax, ay, bx - ax, by - ay);
        ctx.fillStyle = fg; ctx.font = "600 9.5px -apple-system, sans-serif"; ctx.textAlign = "center"; ctx.textBaseline = "middle";
        ctx.fillText(lbl, (ax + bx) / 2, (ay + by) / 2);
      });
    }

    ctx.strokeStyle = border; ctx.lineWidth = 1.2; ctx.strokeRect(m.l, m.t, pw, ph);

    // Colorbar legend
    const cbx = m.l + pw + 18, cbw = 14;
    for (let i = 0; i < ph; i++) {
      ctx.fillStyle = sampleBgr(1 - i / ph);
      ctx.fillRect(cbx, m.t + i, cbw, 1.5);
    }
    ctx.strokeRect(cbx, m.t, cbw, ph);
    ctx.fillStyle = fg; ctx.font = "9.5px -apple-system, sans-serif"; ctx.textAlign = "left";
    ctx.fillText(formatNum(zHi), cbx + cbw + 4, m.t + 4);
    ctx.fillText(formatNum(zLo), cbx + cbw + 4, m.t + ph - 2);
  }

  function draw3D(ctx, w, h, g, forceLight) {
    const isDark = forceLight ? false : state.theme === "dark";
    const bg = isDark ? "#0f172a" : "#ffffff";
    const fg = isDark ? "#f1f5f9" : "#111111";
    ctx.fillStyle = bg; ctx.fillRect(0, 0, w, h);

    const mesh = g.mesh_3d;
    if (!mesh || !mesh.has_finite || !Array.isArray(mesh.z)) {
      ctx.fillStyle = fg; ctx.font = "13px -apple-system, sans-serif"; ctx.textAlign = "center";
      ctx.fillText("No finite 3D flatness surface points (all-NaN safe guard).", w / 2, h / 2);
      return;
    }

    ctx.fillStyle = fg; ctx.font = "700 12px -apple-system, sans-serif"; ctx.textAlign = "center";
    ctx.fillText(`3D Scan Rainbow — ${refs.caseSel.value} (drag to rotate)`, w / 2, 18);

    const nx = mesh.nx, ny = mesh.ny;
    const zLo = zMinOverride != null ? zMinOverride : g.z_min;
    const zHi = zMaxOverride != null ? zMaxOverride : g.z_max;
    const zSpan = Math.max(1e-9, zHi - zLo);
    const cy = Math.cos(yaw), sy = Math.sin(yaw);
    const cp = Math.cos(pitch), sp = Math.sin(pitch);
    const scale = Math.min(w, h) * 0.56;
    const proj = (u, v, z) => {
      const xr = u * cy - v * sy;
      const yr = u * sy + v * cy;
      return [w * 0.48 + xr * scale, h * 0.54 - (yr * sp + z * cp) * scale, yr * cp - z * sp];
    };

    const quads = [];
    for (let j = 0; j < ny - 1; j++) {
      for (let i = 0; i < nx - 1; i++) {
        const z00 = mesh.z[j * nx + i];
        const z10 = mesh.z[j * nx + i + 1];
        const z11 = mesh.z[(j + 1) * nx + i + 1];
        const z01 = mesh.z[(j + 1) * nx + i];
        if (!Number.isFinite(z00) || !Number.isFinite(z10) || !Number.isFinite(z11) || !Number.isFinite(z01)) continue;
        const u0 = i / (nx - 1) - 0.5, u1 = (i + 1) / (nx - 1) - 0.5;
        const v0 = j / (ny - 1) - 0.5, v1 = (j + 1) / (ny - 1) - 0.5;
        const mz = (z00 + z10 + z11 + z01) * 0.25;
        const normZ = (mz - zLo) / zSpan;
        const p0 = proj(u0, v0, (z00 - zLo) / zSpan * 0.32 - 0.16);
        const p1 = proj(u1, v0, (z10 - zLo) / zSpan * 0.32 - 0.16);
        const p2 = proj(u1, v1, (z11 - zLo) / zSpan * 0.32 - 0.16);
        const p3 = proj(u0, v1, (z01 - zLo) / zSpan * 0.32 - 0.16);
        quads.push({ pts: [p0, p1, p2, p3], depth: (p0[2] + p1[2] + p2[2] + p3[2]) * 0.25, col: sampleRainbow14(normZ) });
      }
    }
    quads.sort((a, b) => a.depth - b.depth);
    for (const q of quads) {
      ctx.fillStyle = q.col;
      ctx.beginPath();
      ctx.moveTo(q.pts[0][0], q.pts[0][1]);
      ctx.lineTo(q.pts[1][0], q.pts[1][1]);
      ctx.lineTo(q.pts[2][0], q.pts[2][1]);
      ctx.lineTo(q.pts[3][0], q.pts[3][1]);
      ctx.closePath();
      ctx.fill();
    }

    // Bottom Case rubber feet markers
    if (Array.isArray(mesh.rubber_feet)) {
      const xSpan = Math.max(1e-9, mesh.x1 - mesh.x0), ySpan = Math.max(1e-9, mesh.y1 - mesh.y0);
      ctx.fillStyle = "#111111"; ctx.strokeStyle = "#ffffff"; ctx.lineWidth = 1;
      for (const rf of mesh.rubber_feet) {
        const u = (rf[0] - mesh.x0) / xSpan - 0.5, v = (rf[1] - mesh.y0) / ySpan - 0.5;
        const p = proj(u, v, -0.18);
        ctx.beginPath(); ctx.arc(p[0], p[1], 4, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
      }
    }

    // 14-Band colorbar
    const cbx = w - 62, cbh = Math.min(260, h - 80), cby = (h - cbh) / 2;
    RAINBOW_14.forEach((col, i) => {
      const bh = cbh / RAINBOW_14.length;
      ctx.fillStyle = col;
      ctx.fillRect(cbx, cby + cbh - (i + 1) * bh, 14, bh + 0.5);
    });
    ctx.strokeStyle = fg; ctx.lineWidth = 0.8; ctx.strokeRect(cbx, cby, 14, cbh);
    ctx.fillStyle = fg; ctx.font = "9px -apple-system, sans-serif"; ctx.textAlign = "left";
    ctx.fillText(formatNum(zHi), cbx + 18, cby + 5);
    ctx.fillText(formatNum(zLo), cbx + 18, cby + cbh - 2);
  }

  function drawCanvas() {
    const c = refs.canvas;
    if (!c || !c.parentElement) return;
    const r = c.parentElement.getBoundingClientRect();
    const w = Math.max(300, Math.floor(r.width));
    const h = Math.max(220, Math.floor(r.height));
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    c.width = w * dpr; c.height = h * dpr;
    const ctx = c.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    if (!lastGrid) {
      ctx.fillStyle = state.theme === "dark" ? "#0f172a" : "#ffffff";
      ctx.fillRect(0, 0, w, h);
      ctx.fillStyle = state.theme === "dark" ? "#94a3b8" : "#555652";
      ctx.font = "13px -apple-system, sans-serif"; ctx.textAlign = "center";
      ctx.fillText("Load CMM (:BEGIN/:END), .jrp, 2D Grid, XYZ, or Multi-Unit file.", w / 2, h / 2);
      return;
    }
    if (mode3d) draw3D(ctx, w, h, lastGrid, false);
    else draw2D(ctx, w, h, lastGrid, false);
  }

  function buildFlatnessUI() {
    const view = $("view-flatness");
    if (!view) return;
    view.innerHTML = "";

    const layout = document.createElement("div");
    layout.className = "p4-layout";

    const sidebar = document.createElement("aside");
    sidebar.className = "p4-sidebar";

    const ctrlEl = document.createElement("div");
    ctrlEl.className = "col-flex";
    ctrlEl.innerHTML =
      `<button type="button" class="btn btn-primary btn-sm" id="flt-load-btn">${icons.open(12)} Open Flatness File…</button>` +
      `<input type="file" id="flt-file-inp" accept=".txt,.dat,.cmm,.jrp,.csv,.xlsx,.xls" style="display:none">` +
      `<div class="form-grid" style="grid-template-columns:76px 1fr;">` +
      `<label class="form-label">Case Type</label><select id="flt-case" class="ctrl"><option value="Top Case">Top Case (6×8)</option><option value="Bottom Case">Bottom Case (12×8)</option></select>` +
      `<label class="form-label">Unit</label><select id="flt-unit" class="ctrl"></select>` +
      `<label class="form-label">X Bins</label><input id="flt-nx" type="number" min="2" max="40" value="6" class="ctrl tabular-nums">` +
      `<label class="form-label">Y Bins</label><input id="flt-ny" type="number" min="2" max="40" value="8" class="ctrl tabular-nums">` +
      `<label class="form-label">Z Min</label><input id="flt-zmin" type="number" step="any" class="ctrl tabular-nums" placeholder="Auto">` +
      `<label class="form-label">Z Max</label><input id="flt-zmax" type="number" step="any" class="ctrl tabular-nums" placeholder="Auto">` +
      `</div>` +
      `<label class="jmp-check"><input type="checkbox" id="flt-cnt" checked> <span>Contours</span></label>` +
      `<label class="jmp-check"><input type="checkbox" id="flt-vals" checked> <span>Cell Values</span></label>`;
    sidebar.appendChild(createDisclosureBox({ title: "Flatness Controls", contentEl: ctrlEl }));

    const main = document.createElement("div");
    main.className = "p4-main";
    main.innerHTML =
      `<div class="toolbar">` +
      `<button type="button" class="btn btn-sm active" id="flt-mode-2d">2D Blue-Gray-Red</button>` +
      `<button type="button" class="btn btn-sm" id="flt-mode-3d">3D 14-Band Rainbow</button>` +
      `<span class="toolbar-sep"></span>` +
      `<div id="flt-kpis" class="row-flex"></div>` +
      `<span class="spacer"></span>` +
      `<button type="button" class="btn btn-sm" id="flt-exp-png">PNG</button>` +
      `<button type="button" class="btn btn-sm" id="flt-exp-pdf">PDF</button>` +
      `</div>` +
      `<div class="p4-chart-stage" style="flex:1;"><canvas id="flt-canvas"></canvas></div>`;

    layout.appendChild(sidebar);
    layout.appendChild(main);
    view.appendChild(layout);

    refs = {
      caseSel: ctrlEl.querySelector("#flt-case"),
      unitSel: ctrlEl.querySelector("#flt-unit"),
      nxIn: ctrlEl.querySelector("#flt-nx"),
      nyIn: ctrlEl.querySelector("#flt-ny"),
      zMinIn: ctrlEl.querySelector("#flt-zmin"),
      zMaxIn: ctrlEl.querySelector("#flt-zmax"),
      cntChk: ctrlEl.querySelector("#flt-cnt"),
      valChk: ctrlEl.querySelector("#flt-vals"),
      kpiBox: main.querySelector("#flt-kpis"),
      canvas: main.querySelector("#flt-canvas"),
      btn2d: main.querySelector("#flt-mode-2d"),
      btn3d: main.querySelector("#flt-mode-3d")
    };

    const inp = ctrlEl.querySelector("#flt-file-inp");
    ctrlEl.querySelector("#flt-load-btn").onclick = () => inp.click();
    inp.onchange = (e) => { if (e.target.files[0]) loadFile(e.target.files[0]); e.target.value = ""; };
    [refs.caseSel, refs.unitSel, refs.nxIn, refs.nyIn].forEach((el) => { el.onchange = refreshQuery; });
    refs.zMinIn.onchange = () => { zMinOverride = refs.zMinIn.value === "" ? null : Number(refs.zMinIn.value); drawCanvas(); };
    refs.zMaxIn.onchange = () => { zMaxOverride = refs.zMaxIn.value === "" ? null : Number(refs.zMaxIn.value); drawCanvas(); };
    refs.cntChk.onchange = drawCanvas;
    refs.valChk.onchange = drawCanvas;

    refs.btn2d.onclick = () => { mode3d = false; refs.btn2d.classList.add("active"); refs.btn3d.classList.remove("active"); refreshQuery(); };
    refs.btn3d.onclick = () => { mode3d = true; refs.btn3d.classList.add("active"); refs.btn2d.classList.remove("active"); refreshQuery(); };

    // Mouse-drag 3D rotation
    let dragging = null;
    refs.canvas.addEventListener("mousedown", (e) => { if (mode3d) dragging = { x: e.clientX, y: e.clientY, yaw, pitch }; });
    window.addEventListener("mousemove", (e) => {
      if (!dragging || !mode3d) return;
      yaw = dragging.yaw + (e.clientX - dragging.x) * 0.01;
      pitch = Math.max(0.15, Math.min(1.45, dragging.pitch + (e.clientY - dragging.y) * 0.01));
      drawCanvas();
    });
    window.addEventListener("mouseup", () => { dragging = null; });

    main.querySelector("#flt-exp-png").onclick = () => {
      if (!lastGrid) return;
      refs.canvas.toBlob(async (b) => downloadBytes(new Uint8Array(await b.arrayBuffer()), `flatness_${mode3d ? "3d" : "2d"}.png`, "image/png"), "image/png");
    };
    main.querySelector("#flt-exp-pdf").onclick = () => {
      if (!lastGrid) return;
      refs.canvas.toBlob(async (b) => downloadBytes(buildSinglePagePdfFromJpeg(new Uint8Array(await b.arrayBuffer()), refs.canvas.width, refs.canvas.height), "flatness.pdf", "application/pdf"), "image/jpeg", 0.92);
    };

    ThemeBus.on(drawCanvas);
    drawCanvas();
  }

  window.Aco.initFlatnessWindow = buildFlatnessUI;
  window.Aco.flatnessApi = { loadFile, refreshQuery, drawCanvas, setMode3D: (on) => { mode3d = !!on; refs.btn3d.classList.toggle("active", mode3d); refs.btn2d.classList.toggle("active", !mode3d); return refreshQuery(); } };
})();
