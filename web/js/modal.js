/**
 * Unified Modal Manager (strict Cancel/Close left of primary),
 * JMPDisclosureBox widget, '?' HelpBadge popover, and 6-step Guided Tour.
 */
(function () {
  "use strict";

  window.Aco = window.Aco || {};
  const { $, t, escapeHtml, icons } = window.Aco;

  let activeOnClose = null;
  let activePopover = null;
  let activeDropdown = null;

  function closePopover() {
    if (activePopover) {
      activePopover.remove();
      activePopover = null;
    }
  }

  function closeDropdown() {
    if (activeDropdown) {
      activeDropdown.remove();
      activeDropdown = null;
    }
  }

  function closeModal() {
    closePopover();
    closeDropdown();
    const bd = $("modal-backdrop");
    if (!bd) return;
    bd.classList.remove("open");
    const cb = activeOnClose;
    activeOnClose = null;
    if (typeof cb === "function") cb();
  }

  /**
   * Open a modal enforcing Cancel/Close strictly LEFT of primary button.
   * Accepts either (title, bodyEl, footerButtons, opts) or ({ title, bodyEl, footerButtons, width, leftEl, onClose }).
   */
  function openModal(arg1, arg2, arg3, arg4) {
    closePopover();
    closeDropdown();
    const opts = typeof arg1 === "object" && arg1 !== null && !(arg1 instanceof Node)
      ? arg1
      : { title: arg1, bodyEl: arg2, footerButtons: arg3 || [], ...(arg4 || {}) };

    const bd = $("modal-backdrop");
    const modal = bd.querySelector(".modal");
    modal.style.maxWidth = opts.width ? `${opts.width}px` : "580px";
    $("modal-title").textContent = String(opts.title || "");

    const body = $("modal-body");
    body.innerHTML = "";
    if (opts.bodyEl) body.appendChild(opts.bodyEl);

    const foot = $("modal-footer");
    foot.innerHTML = "";

    if (opts.leftEl) {
      const leftWrap = document.createElement("div");
      leftWrap.className = "modal-footer-left";
      leftWrap.appendChild(opts.leftEl);
      foot.appendChild(leftWrap);
    }

    // Partition buttons so cancel/close/secondary ALWAYS render strictly LEFT of primary
    const buttons = Array.isArray(opts.footerButtons) ? opts.footerButtons : [];
    const nonPrimary = [];
    const primary = [];
    for (const spec of buttons) {
      if (spec.primary) primary.push(spec);
      else nonPrimary.push(spec);
    }
    const ordered = [...nonPrimary, ...primary];

    for (const spec of ordered) {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "btn" + (spec.primary ? " btn-primary" : "") + (spec.danger ? " btn-danger" : "");
      if (spec.id) b.id = spec.id;
      if (spec.disabled) b.disabled = true;
      b.dataset.role = spec.primary ? "primary" : (spec.role || "cancel");
      b.textContent = spec.label;
      b.onclick = () => {
        if (spec.onClick) spec.onClick(closeModal);
        else closeModal();
      };
      foot.appendChild(b);
    }

    activeOnClose = opts.onClose || null;
    bd.classList.add("open");
    return { body, footer: foot, modal, close: closeModal };
  }

  /**
   * Authentic JMP 17/18 Pro Collapsible Disclosure Box with red-triangle SVG badge.
   */
  function createDisclosureBox(opts) {
    const o = opts || {};
    const box = document.createElement("section");
    box.className = "jmp-disc" + (o.collapsed ? " collapsed" : "") + (o.className ? " " + o.className : "");
    if (o.id) box.id = o.id;

    const header = document.createElement("div");
    header.className = "jmp-disc-header";
    header.setAttribute("role", "button");
    header.setAttribute("tabindex", "0");
    header.setAttribute("aria-expanded", o.collapsed ? "false" : "true");

    const chev = document.createElement("span");
    chev.className = "jmp-disc-chevron";
    chev.innerHTML = icons.chevronSvg(12);
    header.appendChild(chev);

    if (o.showBadge !== false) {
      const tri = document.createElement("span");
      tri.className = "jmp-disc-tri";
      tri.innerHTML = icons.redTriangleSvg(8);
      header.appendChild(tri);
    }

    const titleEl = document.createElement("span");
    titleEl.className = "jmp-disc-title";
    titleEl.textContent = o.title || "";
    if (o.titleKey) titleEl.setAttribute("data-i18n", o.titleKey);
    header.appendChild(titleEl);

    if (o.headerExtra) {
      const extra = document.createElement("span");
      extra.className = "jmp-disc-extra";
      extra.appendChild(o.headerExtra);
      extra.addEventListener("click", (e) => e.stopPropagation());
      header.appendChild(extra);
    }

    const body = document.createElement("div");
    body.className = "jmp-disc-body";
    if (o.contentEl) body.appendChild(o.contentEl);

    const toggle = () => {
      const next = !box.classList.contains("collapsed");
      box.classList.toggle("collapsed", next);
      header.setAttribute("aria-expanded", next ? "false" : "true");
      if (typeof o.onToggle === "function") o.onToggle(next);
    };
    header.addEventListener("click", toggle);
    header.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        toggle();
      }
    });

    box.appendChild(header);
    box.appendChild(body);
    box._titleEl = titleEl;
    box._bodyEl = body;
    box.setTitle = (txt) => { titleEl.textContent = txt; };
    return box;
  }

  /**
   * Compact '?' HelpBadge button displaying an accessible popover on click.
   */
  function createHelpBadge(title, description) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "help-badge";
    btn.textContent = "?";
    btn.setAttribute("aria-label", title || "Help");
    btn.title = title || "Help";

    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      const wasSame = activePopover && activePopover._owner === btn;
      closePopover();
      if (wasSame) return;

      const pop = document.createElement("div");
      pop.className = "help-popover";
      pop._owner = btn;
      pop.innerHTML =
        `<div class="help-popover-title">${escapeHtml(title)}</div>` +
        `<div>${escapeHtml(description)}</div>`;
      document.body.appendChild(pop);

      const r = btn.getBoundingClientRect();
      const pw = Math.min(300, pop.offsetWidth || 260);
      const left = Math.max(8, Math.min(window.innerWidth - pw - 8, r.left));
      const top = r.bottom + 6 + pop.offsetHeight > window.innerHeight
        ? Math.max(8, r.top - pop.offsetHeight - 6)
        : r.bottom + 6;
      pop.style.left = `${left}px`;
      pop.style.top = `${top}px`;
      activePopover = pop;
    });
    return btn;
  }

  /**
   * Position a crisp floating dropdown menu below an anchor button.
   */
  function openDropdown(anchorEl, items) {
    const wasSame = activeDropdown && activeDropdown._anchor === anchorEl;
    closeDropdown();
    if (wasSame) return;

    const menu = document.createElement("div");
    menu.className = "dropdown-menu";
    menu._anchor = anchorEl;
    for (const it of items) {
      if (it.sep) {
        const sep = document.createElement("div");
        sep.className = "dropdown-sep";
        menu.appendChild(sep);
        continue;
      }
      const b = document.createElement("button");
      b.type = "button";
      b.className = "dropdown-item";
      b.textContent = it.label;
      if (it.disabled) b.disabled = true;
      b.onclick = () => {
        closeDropdown();
        if (it.onClick) it.onClick();
      };
      menu.appendChild(b);
    }
    document.body.appendChild(menu);

    const r = anchorEl.getBoundingClientRect();
    const mw = menu.offsetWidth || 190;
    const left = Math.max(6, Math.min(window.innerWidth - mw - 6, r.left));
    const top = Math.min(window.innerHeight - menu.offsetHeight - 6, r.bottom + 3);
    menu.style.left = `${left}px`;
    menu.style.top = `${top}px`;
    activeDropdown = menu;
  }

  /**
   * 6-Step Scrollable Guided Tour (Close/Back strictly left of Next/Done).
   */
  function openGuidedTour() {
    const steps = [
      { title: t("tour_s1_t", "1. Import Multi-Sheet Excel or CSV"), body: t("tour_s1_b", "Drop one or more .xlsx/.xlsm/.xlsb/.xls/.csv/.tsv files onto the Launcher. Excel measurement files open the 50×30 Header Row Preview modal with auto-detected serial header row and extracted USL/Nominal/LSL limits.") },
      { title: t("tour_s2_t", "2. Error Cleaning & Unit Mapping"), body: t("tour_s2_b", "Pre-mapping cleaning scrubs unambiguous sentinel codes (e.g. 99999, 123456789) and scale-guarded values (999/9999 when bounds/median < 100) while preserving real high-magnitude values and leading-zero IDs. Load a Mapping List to match units by exact + fuzzy SN ratio and filter *vendor* columns.") },
      { title: t("tour_s3_t", "3. 2-Part Build Matrix Join"), body: t("tour_s3_b", "Load a 2-Part Build Matrix workbook with merged regions. Table 1 transposes config summaries; Table 2 expands vertical Component merges and joins active vendors with ' | '. Output headers automatically strip Raw:/ML:/BM: display prefixes.") },
      { title: t("tour_s4_t", "4. JMP Data Table & Transforms"), body: t("tour_s4_b", "Use the left resizable Columns sidebar to search columns and click modeling-type icons to toggle Continuous ↔ Nominal. Apply Formulas, Binning, Standardize, Select Where, Subset, Sort, Join, Concatenate, Split, Transpose, and Summary directly in Rust/WASM.") },
      { title: t("tour_s5_t", "5. Multi-Stack & Spec Limits"), body: t("tour_s5_b", "Multi-Stack defaults strictly to Keep All on every stack depth, auto-disambiguating Label 2 / Data 2 so earlier stacks are never overwritten and spec limits propagate. The Spec Limits modal supports filtering, Apply to Filtered, Excel TSV copy/paste, and COS# range text parsing with 4× Lanczos image preview.") },
      { title: t("tour_s6_t", "6. Graph Builder, Split View & Exports"), body: t("tour_s6_b", "Toggle Split View to inspect Data Table and Graph Builder side-by-side with live two-way selection sync. Compute all 22 JMP Tabulate statistics and export clean .xlsx, .csv, PNG, SVG, and 1920×1080 .pptx decks 100% offline.") }
    ];
    let idx = 0;

    const body = document.createElement("div");
    body.className = "col-flex";
    const stepTitle = document.createElement("div");
    stepTitle.className = "tour-step-title";
    const scroll = document.createElement("div");
    scroll.className = "tour-body-scroll";
    const dots = document.createElement("div");
    dots.className = "tour-dots";
    body.appendChild(stepTitle);
    body.appendChild(scroll);
    body.appendChild(dots);

    const renderStep = () => {
      const s = steps[idx];
      stepTitle.textContent = `${idx + 1} / ${steps.length} — ${s.title}`;
      scroll.textContent = s.body;
      dots.innerHTML = steps
        .map((_, i) => `<span class="tour-dot${i === idx ? " active" : ""}">${i === idx ? "●" : "○"}</span>`)
        .join("");
      const prevBtn = $("tour-btn-back");
      const nextBtn = $("tour-btn-next");
      if (prevBtn) prevBtn.disabled = idx === 0;
      if (nextBtn) {
        nextBtn.textContent = idx === steps.length - 1 ? t("tour_done", "Done") : t("tour_next", "Next");
      }
    };

    const modalRef = openModal({
      title: t("tour_title", "Guided Tour — Auto Charting Tool"),
      bodyEl: body,
      width: 600,
      footerButtons: [
        { label: t("btn_close", "Close"), role: "cancel", onClick: (close) => close() },
        {
          id: "tour-btn-back",
          label: t("tour_back", "Back"),
          role: "secondary",
          onClick: () => {
            if (idx > 0) {
              idx -= 1;
              renderStep();
            }
          }
        },
        {
          id: "tour-btn-next",
          label: t("tour_next", "Next"),
          primary: true,
          onClick: (close) => {
            if (idx < steps.length - 1) {
              idx += 1;
              renderStep();
            } else {
              close();
            }
          }
        }
      ]
    });
    renderStep();
    return modalRef;
  }

  function initModalListeners() {
    const closeBtn = $("modal-close");
    if (closeBtn) closeBtn.onclick = closeModal;
    const bd = $("modal-backdrop");
    if (bd) {
      bd.addEventListener("click", (e) => {
        if (e.target === bd) closeModal();
      });
    }
    document.addEventListener("click", (e) => {
      if (activePopover && !activePopover.contains(e.target) && e.target !== activePopover._owner) {
        closePopover();
      }
      if (activeDropdown && !activeDropdown.contains(e.target) && !activeDropdown._anchor.contains(e.target)) {
        closeDropdown();
      }
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        if (activePopover || activeDropdown) {
          closePopover();
          closeDropdown();
        } else if (bd && bd.classList.contains("open")) {
          closeModal();
        }
      }
    });
  }

  window.Aco.openModal = openModal;
  window.Aco.closeModal = closeModal;
  window.Aco.createDisclosureBox = createDisclosureBox;
  window.Aco.createHelpBadge = createHelpBadge;
  window.Aco.openDropdown = openDropdown;
  window.Aco.closeDropdown = closeDropdown;
  window.Aco.openGuidedTour = openGuidedTour;
  window.Aco.initModalListeners = initModalListeners;
})();
