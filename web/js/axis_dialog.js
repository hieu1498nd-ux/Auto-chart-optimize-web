/**
 * JMPAxisSettingsDialog — Linear/Log scale, Min/Max, Reverse, Major/Minor ticks & grids,
 * Label Orientation, Reference Lines & Shaded Allow Ranges, and Live Vertical Axis Preview.
 * Enforces Cancel strictly LEFT of OK.
 */
(function () {
  "use strict";

  window.Aco = window.Aco || {};
  const { state, t, escapeHtml, formatNum, openModal, toast } = window.Aco;

  function defaultAxisSettings() {
    return {
      scale: "Linear",
      min: null,
      max: null,
      reverse: false,
      increment: null,
      minorTicks: 4,
      majorTicks: true,
      majorGrid: false,
      minorGrid: false,
      showLabels: true,
      orientation: "Automatic",
      decimals: 3,
      refLines: [] // [{ value, maxValue, isRange, label, color, style }]
    };
  }

  function cloneSettings(s) {
    const base = defaultAxisSettings();
    const src = s || {};
    return {
      ...base,
      ...src,
      refLines: Array.isArray(src.refLines) ? src.refLines.map((r) => ({ ...r })) : []
    };
  }

  function openAxisSettingsDialog(axis, currentSettings, dataRange, onApply) {
    const working = cloneSettings(currentSettings);
    const isDark = state.theme === "dark";
    const defMin = dataRange && Number.isFinite(dataRange.min) ? dataRange.min : 0;
    const defMax = dataRange && Number.isFinite(dataRange.max) ? dataRange.max : 1;

    const root = document.createElement("div");
    root.style.cssText = "display:grid;grid-template-columns:1fr 122px;gap:12px;align-items:start;";

    const left = document.createElement("div");
    left.className = "col-flex";
    left.innerHTML =
      `<div class="card" style="padding:8px;">` +
      `<div style="font-weight:700;font-size:11.5px;margin-bottom:6px;">${escapeHtml(t("ax_scale_hdr", "Scale & Range"))}</div>` +
      `<div class="form-grid" style="grid-template-columns:115px 1fr;">` +
      `<label class="form-label" for="ax-scale">${escapeHtml(t("ax_scale", "Scale"))}</label>` +
      `<select id="ax-scale" class="ctrl"><option value="Linear"${working.scale === "Linear" ? " selected" : ""}>Linear</option><option value="Log"${working.scale === "Log" ? " selected" : ""}>Log (base 10)</option></select>` +
      `<label class="form-label" for="ax-min">${escapeHtml(t("ax_min", "Minimum"))}</label>` +
      `<input id="ax-min" type="number" step="any" class="ctrl tabular-nums" placeholder="${escapeHtml(formatNum(defMin))}" value="${working.min != null ? escapeHtml(working.min) : ""}">` +
      `<label class="form-label" for="ax-max">${escapeHtml(t("ax_max", "Maximum"))}</label>` +
      `<input id="ax-max" type="number" step="any" class="ctrl tabular-nums" placeholder="${escapeHtml(formatNum(defMax))}" value="${working.max != null ? escapeHtml(working.max) : ""}">` +
      `<label class="form-label" for="ax-inc">${escapeHtml(t("ax_inc", "Increment"))}</label>` +
      `<input id="ax-inc" type="number" step="any" min="0" class="ctrl tabular-nums" placeholder="Auto" value="${working.increment != null ? escapeHtml(working.increment) : ""}">` +
      `<label class="form-label" for="ax-minor">${escapeHtml(t("ax_minor", "Minor Ticks"))}</label>` +
      `<input id="ax-minor" type="number" min="0" max="10" step="1" class="ctrl tabular-nums" value="${working.minorTicks}">` +
      `<label class="form-label" for="ax-orient">${escapeHtml(t("ax_orient", "Label Orientation"))}</label>` +
      `<select id="ax-orient" class="ctrl">` +
      ["Automatic", "Horizontal", "Slanted", "Vertical"].map((o) => `<option value="${o}"${working.orientation === o ? " selected" : ""}>${o}</option>`).join("") +
      `</select>` +
      `</div>` +
      `<div class="row-flex" style="flex-wrap:wrap;gap:12px;margin-top:8px;">` +
      `<label class="jmp-check"><input type="checkbox" id="ax-rev"${working.reverse ? " checked" : ""}> <span>Reverse</span></label>` +
      `<label class="jmp-check"><input type="checkbox" id="ax-maj-grid"${working.majorGrid ? " checked" : ""}> <span>Major Grid</span></label>` +
      `<label class="jmp-check"><input type="checkbox" id="ax-min-grid"${working.minorGrid ? " checked" : ""}> <span>Minor Grid</span></label>` +
      `<label class="jmp-check"><input type="checkbox" id="ax-show-lbl"${working.showLabels ? " checked" : ""}> <span>Show Labels</span></label>` +
      `</div></div>` +
      `<div class="card" style="padding:8px;">` +
      `<div style="font-weight:700;font-size:11.5px;margin-bottom:6px;">${escapeHtml(t("ax_ref_hdr", "Reference Lines & Shaded Allow Ranges"))}</div>` +
      `<div class="row-flex" style="flex-wrap:wrap;gap:5px;margin-bottom:6px;">` +
      `<input id="ax-rl-val" type="number" step="any" class="ctrl tabular-nums" style="width:76px;" placeholder="Value">` +
      `<input id="ax-rl-max" type="number" step="any" class="ctrl tabular-nums" style="width:76px;" placeholder="Max (opt)">` +
      `<input id="ax-rl-lbl" type="text" class="ctrl flex-1" placeholder="Label">` +
      `<input id="ax-rl-col" type="color" value="#c84b59" style="width:28px;height:24px;padding:1px;border:1px solid var(--border-ctrl);border-radius:3px;">` +
      `<select id="ax-rl-style" class="ctrl" style="width:78px;"><option value="dashed">Dashed</option><option value="solid">Solid</option><option value="dotted">Dotted</option></select>` +
      `<button type="button" class="btn btn-sm" id="ax-rl-add">Add</button>` +
      `</div>` +
      `<div id="ax-rl-list" style="max-height:105px;overflow:auto;border:1px solid var(--border);background:var(--surface);"></div>` +
      `</div>`;

    const right = document.createElement("div");
    right.className = "card col-flex";
    right.style.cssText = "padding:6px;align-items:center;";
    right.innerHTML =
      `<div style="font-size:10.5px;font-weight:700;color:var(--muted);">Preview</div>` +
      `<canvas id="ax-preview-canvas" width="106" height="295" style="width:106px;height:295px;border:1px solid var(--border);background:${isDark ? "#0f172a" : "#ffffff"};"></canvas>`;

    root.appendChild(left);
    root.appendChild(right);

    const previewCanvas = right.querySelector("#ax-preview-canvas");
    const rlList = left.querySelector("#ax-rl-list");

    function readInputs() {
      const optNum = (sel) => {
        const raw = left.querySelector(sel).value.trim();
        if (raw === "") return null;
        const v = Number(raw);
        return Number.isFinite(v) ? v : null;
      };
      working.scale = left.querySelector("#ax-scale").value;
      working.min = optNum("#ax-min");
      working.max = optNum("#ax-max");
      working.increment = optNum("#ax-inc");
      working.minorTicks = Math.max(0, Math.min(10, parseInt(left.querySelector("#ax-minor").value, 10) || 0));
      working.orientation = left.querySelector("#ax-orient").value;
      working.reverse = left.querySelector("#ax-rev").checked;
      working.majorGrid = left.querySelector("#ax-maj-grid").checked;
      working.minorGrid = left.querySelector("#ax-min-grid").checked;
      working.showLabels = left.querySelector("#ax-show-lbl").checked;
    }

    function drawPreview() {
      readInputs();
      const ctx = previewCanvas.getContext("2d");
      const w = previewCanvas.width;
      const h = previewCanvas.height;
      ctx.clearRect(0, 0, w, h);
      ctx.fillStyle = isDark ? "#162032" : "#eff0eb";
      ctx.fillRect(0, 0, w, h);

      const top = 18;
      const bot = h - 18;
      const bx = 56;
      const bw = 24;
      const bh = bot - top;
      ctx.fillStyle = isDark ? "#0f172a" : "#ffffff";
      ctx.fillRect(bx, top, bw, bh);
      ctx.strokeStyle = isDark ? "#475569" : "#a8a9a4";
      ctx.lineWidth = 1;
      ctx.strokeRect(bx, top, bw, bh);

      let vmin = working.min != null ? working.min : defMin;
      let vmax = working.max != null ? working.max : defMax;
      if (vmax <= vmin) vmax = vmin + 1;
      const toY = (v) => {
        let f;
        if (working.scale === "Log" && v > 0 && vmin > 0 && vmax > 0) {
          f = (Math.log10(v) - Math.log10(vmin)) / Math.max(1e-9, Math.log10(vmax) - Math.log10(vmin));
        } else {
          f = (v - vmin) / Math.max(1e-9, vmax - vmin);
        }
        if (working.reverse) f = 1 - f;
        f = Math.max(0, Math.min(1, f));
        return bot - f * bh;
      };

      for (const rl of working.refLines) {
        if (rl.isRange && rl.maxValue != null) {
          const y1 = toY(rl.value);
          const y2 = toY(rl.maxValue);
          ctx.fillStyle = rl.color || "#c84b59";
          ctx.globalAlpha = 0.25;
          ctx.fillRect(bx + 1, Math.min(y1, y2), bw - 2, Math.max(2, Math.abs(y2 - y1)));
          ctx.globalAlpha = 1;
        } else {
          const y = toY(rl.value);
          ctx.strokeStyle = rl.color || "#c84b59";
          ctx.lineWidth = 1.5;
          ctx.setLineDash(rl.style === "solid" ? [] : (rl.style === "dotted" ? [2, 2] : [4, 2]));
          ctx.beginPath();
          ctx.moveTo(bx + 1, y);
          ctx.lineTo(bx + bw - 1, y);
          ctx.stroke();
          ctx.setLineDash([]);
        }
      }

      const nTicks = 5;
      ctx.fillStyle = isDark ? "#cbd5e1" : "#222222";
      ctx.strokeStyle = isDark ? "#94a3b8" : "#555555";
      ctx.font = "10px -apple-system, sans-serif";
      ctx.textAlign = "right";
      ctx.textBaseline = "middle";
      for (let i = 0; i <= nTicks; i++) {
        const val = vmin + ((vmax - vmin) * i) / nTicks;
        const y = toY(val);
        ctx.beginPath();
        ctx.moveTo(bx - 4, y);
        ctx.lineTo(bx, y);
        ctx.stroke();
        if (working.showLabels) {
          ctx.fillText(formatNum(val), bx - 6, y);
        }
      }
    }

    function renderRefList() {
      if (!working.refLines.length) {
        rlList.innerHTML = `<div class="muted" style="font-size:11px;padding:5px;">No reference lines added.</div>`;
        return;
      }
      rlList.innerHTML = working.refLines.map((r, i) => {
        const txt = r.isRange && r.maxValue != null
          ? `[${formatNum(r.value)} .. ${formatNum(r.maxValue)}] ${r.label || ""}`
          : `${formatNum(r.value)} ${r.label || ""}`;
        return (
          `<div class="row-flex" style="padding:3px 6px;border-bottom:1px solid var(--border);font-size:11px;">` +
          `<span style="width:10px;height:10px;border-radius:2px;background:${escapeHtml(r.color || "#c84b59")};display:inline-block;"></span>` +
          `<span class="flex-1 tabular-nums">${escapeHtml(txt)}</span>` +
          `<button type="button" class="btn btn-sm" data-del="${i}" style="height:18px;padding:0 5px;">×</button>` +
          `</div>`
        );
      }).join("");
      rlList.querySelectorAll("[data-del]").forEach((btn) => {
        btn.onclick = () => {
          working.refLines.splice(Number(btn.getAttribute("data-del")), 1);
          renderRefList();
          drawPreview();
        };
      });
    }

    left.querySelector("#ax-rl-add").onclick = () => {
      const vRaw = left.querySelector("#ax-rl-val").value.trim();
      const v = Number(vRaw);
      if (vRaw === "" || !Number.isFinite(v)) {
        toast("Enter a valid reference value.", true);
        return;
      }
      const mRaw = left.querySelector("#ax-rl-max").value.trim();
      const maxV = mRaw === "" ? null : Number(mRaw);
      const isRange = maxV !== null && Number.isFinite(maxV) && maxV !== v;
      working.refLines.push({
        value: isRange ? Math.min(v, maxV) : v,
        maxValue: isRange ? Math.max(v, maxV) : null,
        isRange,
        label: left.querySelector("#ax-rl-lbl").value.trim(),
        color: left.querySelector("#ax-rl-col").value || "#c84b59",
        style: left.querySelector("#ax-rl-style").value || "dashed"
      });
      left.querySelector("#ax-rl-val").value = "";
      left.querySelector("#ax-rl-max").value = "";
      left.querySelector("#ax-rl-lbl").value = "";
      renderRefList();
      drawPreview();
    };

    left.addEventListener("input", drawPreview);
    left.addEventListener("change", drawPreview);
    renderRefList();
    drawPreview();

    const resetBtn = document.createElement("button");
    resetBtn.type = "button";
    resetBtn.className = "btn btn-sm";
    resetBtn.textContent = t("btn_reset", "Reset");
    resetBtn.onclick = () => {
      const def = defaultAxisSettings();
      if (onApply) onApply(def);
      window.Aco.closeModal();
    };

    openModal({
      title: axis === "x" ? t("ax_title_x", "X Axis Settings") : t("ax_title_y", "Y Axis Settings"),
      bodyEl: root,
      width: 680,
      leftEl: resetBtn,
      footerButtons: [
        { label: t("btn_cancel", "Cancel"), role: "cancel", onClick: (close) => close() },
        {
          id: "ax-btn-ok",
          label: t("btn_ok", "OK"),
          primary: true,
          onClick: (close) => {
            readInputs();
            if (working.min != null && working.max != null && working.min >= working.max) {
              toast("Minimum must be strictly less than Maximum.", true);
              return;
            }
            if (onApply) onApply(cloneSettings(working));
            close();
          }
        }
      ]
    });
  }

  window.Aco.axisDialog = {
    defaultAxisSettings,
    cloneSettings,
    openAxisSettingsDialog
  };
})();
