/**
 * JMP Local Data Filter Panel:
 * - Multi-column filter cards with AND / OR combinator toggle
 * - Live "Search values..." input per card
 * - Select All / Clear / Invert actions
 * - Full > 60 cardinality support (requests `max_uniques: 2000`)
 * - Numeric Min / Max range controls
 * - Favorites save / load / delete round-trip (localStorage + in-memory fallback for file://)
 */
(function () {
  "use strict";

  window.Aco = window.Aco || {};
  const { state, t, escapeHtml, stripDisplayPrefix, icons, toast } = window.Aco;

  const FAV_KEY = "aco_local_filter_favorites_v2";
  let memFavs = [];

  function loadFavorites() {
    try {
      const raw = window.localStorage.getItem(FAV_KEY);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (Array.isArray(parsed)) return parsed;
      }
    } catch (_err) {
      // file:// opaque origin fallback
    }
    return memFavs.slice();
  }

  function saveFavorites(list) {
    memFavs = list.slice();
    try {
      window.localStorage.setItem(FAV_KEY, JSON.stringify(list));
    } catch (_err) {
      // Ignore storage errors under strict file://
    }
  }

  function createLocalFilterPanel(onChange) {
    const root = document.createElement("div");
    root.className = "gb-filter-panel hidden";
    root.id = "gb-local-filter-panel";

    root.innerHTML =
      `<div class="lf-header">` +
      `<span class="lf-tri">${icons.redTriangleSvg(8)}</span>` +
      `<strong>${escapeHtml(t("web_local_filter", "Local Data Filter"))}</strong>` +
      `<span class="spacer"></span>` +
      `<button type="button" class="btn btn-sm" id="lf-combinator-btn" title="Toggle AND / OR filter combinator">AND</button>` +
      `<button type="button" class="btn btn-sm btn-icon" id="lf-close-btn" title="Hide Filter">${icons.close(10)}</button>` +
      `</div>` +
      `<div class="lf-add-row">` +
      `<select id="lf-add-col" class="ctrl flex-1"></select>` +
      `<button type="button" class="btn btn-sm btn-primary" id="lf-add-btn">+ Add</button>` +
      `</div>` +
      `<div class="lf-fav-row">` +
      `<button type="button" class="btn btn-sm" id="lf-fav-save">${icons.star(11)} Save</button>` +
      `<select id="lf-fav-sel" class="ctrl flex-1"><option value="">Favorites…</option></select>` +
      `<button type="button" class="btn btn-sm" id="lf-fav-load">Load</button>` +
      `<button type="button" class="btn btn-sm btn-icon" id="lf-fav-del" title="Delete favorite">${icons.trash(11)}</button>` +
      `</div>` +
      `<div id="lf-cards" class="lf-cards"></div>`;

    const combBtn = root.querySelector("#lf-combinator-btn");
    const colSel = root.querySelector("#lf-add-col");
    const cardsWrap = root.querySelector("#lf-cards");
    const favSel = root.querySelector("#lf-fav-sel");

    function syncCombBtn() {
      const mode = state.filterCombinator === "OR" ? "OR" : "AND";
      combBtn.textContent = mode;
      combBtn.classList.toggle("btn-primary", mode === "OR");
    }

    function syncColumnChoices() {
      if (!state.schema) {
        colSel.innerHTML = `<option value="">(No table)</option>`;
        return;
      }
      colSel.innerHTML = state.schema.columns
        .map((c) => `<option value="${escapeHtml(c.name)}">${escapeHtml(stripDisplayPrefix(c.name))}</option>`)
        .join("");
    }

    function syncFavList() {
      const favs = loadFavorites();
      favSel.innerHTML = `<option value="">Favorites (${favs.length})</option>` +
        favs.map((f, i) => `<option value="${i}">${escapeHtml(f.name)}</option>`).join("");
    }

    function emitChange() {
      if (typeof onChange === "function") onChange();
    }

    function renderCards() {
      syncCombBtn();
      cardsWrap.innerHTML = "";
      if (!state.filters.length) {
        cardsWrap.innerHTML = `<div class="muted" style="font-size:11px;padding:6px;">No active filters. Add a column above.</div>`;
        return;
      }

      state.filters.forEach((f, idx) => {
        const card = document.createElement("div");
        card.className = "lf-card";
        card.dataset.col = f.col;

        const hdr = document.createElement("div");
        hdr.className = "lf-card-hdr";
        const countLabel = f.kind === "categorical"
          ? `${(f.include || []).length}/${(f._all || []).length}`
          : "range";
        hdr.innerHTML =
          `<strong>${escapeHtml(stripDisplayPrefix(f.col))}</strong>` +
          `<span class="chip">${countLabel}</span>` +
          `<span class="spacer"></span>` +
          `<button type="button" class="btn btn-sm btn-icon lf-rm" aria-label="Remove">${icons.close(10)}</button>`;
        hdr.querySelector(".lf-rm").onclick = () => {
          state.filters.splice(idx, 1);
          renderCards();
          emitChange();
        };
        card.appendChild(hdr);

        if (f.kind === "range") {
          const row = document.createElement("div");
          row.className = "row-flex";
          row.style.marginTop = "4px";
          row.innerHTML =
            `<input class="ctrl flex-1 tabular-nums" type="number" step="any" data-k="min" value="${f.min ?? ""}" placeholder="Min">` +
            `<span class="muted">..</span>` +
            `<input class="ctrl flex-1 tabular-nums" type="number" step="any" data-k="max" value="${f.max ?? ""}" placeholder="Max">`;
          const loIn = row.querySelector('[data-k="min"]');
          const hiIn = row.querySelector('[data-k="max"]');
          const applyRange = () => {
            f.min = loIn.value === "" ? null : Number(loIn.value);
            f.max = hiIn.value === "" ? null : Number(hiIn.value);
            emitChange();
          };
          loIn.onchange = applyRange;
          hiIn.onchange = applyRange;
          card.appendChild(row);
        } else {
          const searchIn = document.createElement("input");
          searchIn.type = "text";
          searchIn.className = "ctrl lf-val-search";
          searchIn.placeholder = "Search values...";
          searchIn.value = f._search || "";
          card.appendChild(searchIn);

          const btns = document.createElement("div");
          btns.className = "row-flex";
          btns.style.cssText = "gap:4px;margin:3px 0;";
          btns.innerHTML =
            `<button type="button" class="btn btn-sm lf-sel-all" style="height:20px;font-size:10px;">All</button>` +
            `<button type="button" class="btn btn-sm lf-sel-clr" style="height:20px;font-size:10px;">Clear</button>` +
            `<button type="button" class="btn btn-sm lf-sel-inv" style="height:20px;font-size:10px;">Invert</button>` +
            (f._totalUniques > (f._all || []).length
              ? `<span class="muted" style="font-size:10px;margin-left:auto;">${(f._all || []).length}/${f._totalUniques}</span>`
              : "");
          card.appendChild(btns);

          const listWrap = document.createElement("div");
          listWrap.className = "lf-val-list";
          card.appendChild(listWrap);

          const drawVals = () => {
            const q = (f._search || "").trim().toLowerCase();
            const all = f._all || [];
            const incSet = new Set(f.include || []);
            const vis = q ? all.filter((v) => String(v).toLowerCase().includes(q)) : all;
            listWrap.innerHTML = "";
            for (const v of vis) {
              const lbl = document.createElement("label");
              lbl.className = "jmp-check lf-val-item";
              const chk = document.createElement("input");
              chk.type = "checkbox";
              chk.checked = incSet.has(v);
              chk.onchange = () => {
                const cur = new Set(f.include || []);
                if (chk.checked) cur.add(v);
                else cur.delete(v);
                f.include = [...cur];
                const cnt = hdr.querySelector(".chip");
                if (cnt) cnt.textContent = `${f.include.length}/${all.length}`;
                emitChange();
              };
              const span = document.createElement("span");
              span.textContent = v === "" ? "(Missing)" : v;
              lbl.appendChild(chk);
              lbl.appendChild(span);
              listWrap.appendChild(lbl);
            }
          };

          searchIn.oninput = () => {
            f._search = searchIn.value;
            drawVals();
          };
          btns.querySelector(".lf-sel-all").onclick = () => {
            f.include = [...(f._all || [])];
            drawVals();
            hdr.querySelector(".chip").textContent = `${f.include.length}/${(f._all || []).length}`;
            emitChange();
          };
          btns.querySelector(".lf-sel-clr").onclick = () => {
            f.include = [];
            drawVals();
            hdr.querySelector(".chip").textContent = `0/${(f._all || []).length}`;
            emitChange();
          };
          btns.querySelector(".lf-sel-inv").onclick = () => {
            const cur = new Set(f.include || []);
            f.include = (f._all || []).filter((v) => !cur.has(v));
            drawVals();
            hdr.querySelector(".chip").textContent = `${f.include.length}/${(f._all || []).length}`;
            emitChange();
          };
          drawVals();
        }
        cardsWrap.appendChild(card);
      });
    }

    async function addColumnFilter(col) {
      if (!state.activeTableId || !col) return;
      if (state.filters.some((f) => f.col === col)) {
        toast(`Filter for '${stripDisplayPrefix(col)}' already active.`);
        return;
      }
      try {
        const { meta } = await window.AcoEngine.exec({
          op: "get_column_values",
          table_id: state.activeTableId,
          col,
          max_uniques: 2000
        });
        const info = meta.info || meta;
        if (info.kind === "range") {
          state.filters.push({ col, kind: "range", min: info.min, max: info.max });
        } else {
          const vals = Array.isArray(info.values) ? info.values.slice() : [];
          state.filters.push({
            col,
            kind: "categorical",
            include: vals.slice(),
            _all: vals,
            _totalUniques: info.total_uniques != null ? info.total_uniques : vals.length,
            _search: ""
          });
        }
        renderCards();
        emitChange();
      } catch (err) {
        toast(`Filter error: ${err.message}`, true);
      }
    }

    combBtn.onclick = () => {
      state.filterCombinator = state.filterCombinator === "OR" ? "AND" : "OR";
      syncCombBtn();
      emitChange();
    };
    root.querySelector("#lf-close-btn").onclick = () => root.classList.add("hidden");
    root.querySelector("#lf-add-btn").onclick = () => addColumnFilter(colSel.value);

    root.querySelector("#lf-fav-save").onclick = () => {
      if (!state.filters.length) {
        toast("Add at least one filter before saving a favorite.", true);
        return;
      }
      const name = `Preset ${loadFavorites().length + 1} (${state.filterCombinator || "AND"})`;
      const favs = loadFavorites();
      const snap = state.filters.map((f) => ({
        col: f.col,
        kind: f.kind,
        min: f.min,
        max: f.max,
        include: f.include ? f.include.slice() : undefined,
        _all: f._all ? f._all.slice() : undefined,
        _totalUniques: f._totalUniques
      }));
      favs.push({ name, combinator: state.filterCombinator || "AND", filters: snap });
      saveFavorites(favs);
      syncFavList();
      favSel.value = String(favs.length - 1);
      toast(`Saved filter favorite: ${name}`);
    };

    root.querySelector("#lf-fav-load").onclick = () => {
      const idx = favSel.value;
      if (idx === "") return;
      const favs = loadFavorites();
      const f = favs[Number(idx)];
      if (!f) return;
      state.filterCombinator = f.combinator === "OR" ? "OR" : "AND";
      state.filters = (f.filters || []).map((item) => ({
        col: item.col,
        kind: item.kind,
        min: item.min,
        max: item.max,
        include: item.include ? item.include.slice() : undefined,
        _all: item._all ? item._all.slice() : undefined,
        _totalUniques: item._totalUniques,
        _search: ""
      }));
      renderCards();
      emitChange();
      toast(`Loaded favorite: ${f.name}`);
    };

    root.querySelector("#lf-fav-del").onclick = () => {
      const idx = favSel.value;
      if (idx === "") return;
      const favs = loadFavorites();
      const [removed] = favs.splice(Number(idx), 1);
      saveFavorites(favs);
      syncFavList();
      if (removed) toast(`Deleted favorite: ${removed.name}`);
    };

    syncColumnChoices();
    syncFavList();
    renderCards();

    return {
      el: root,
      sync: () => {
        syncColumnChoices();
        syncFavList();
        renderCards();
      },
      toggle: (force) => {
        if (typeof force === "boolean") root.classList.toggle("hidden", !force);
        else root.classList.toggle("hidden");
        return !root.classList.contains("hidden");
      },
      isOpen: () => !root.classList.contains("hidden"),
      addColumnFilter
    };
  }

  window.Aco.localFilter = {
    createLocalFilterPanel,
    loadFavorites,
    saveFavorites
  };
})();
