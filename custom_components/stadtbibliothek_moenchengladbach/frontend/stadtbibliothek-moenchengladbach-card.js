/* Stadtbibliothek Mönchengladbach Lovelace Card (v0.4.2) */
(() => {
  const CARD_TAG = "stadtbibliothek-moenchengladbach-card";
  const EDITOR_TAG = "stadtbibliothek-moenchengladbach-card-editor";
  const DOMAIN = "stadtbibliothek_moenchengladbach";

  const escapeHtml = (value) =>
    String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");

  const formatDateDE = (iso) => {
    if (!iso) return "–";
    const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(iso));
    if (!m) return String(iso);
    return `${m[3]}.${m[2]}.${m[1]}`;
  };

  const formatDateTimeDE = (iso) => {
    if (!iso) return "";
    try {
      return new Intl.DateTimeFormat("de-DE", {
        day: "2-digit",
        month: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
      }).format(new Date(iso));
    } catch {
      return "";
    }
  };

  const formatEuro = (val) => {
    const num = Number.parseFloat(String(val ?? "0").replace(",", "."));
    if (Number.isNaN(num)) return "0,00 €";
    return `${num.toFixed(2).replace(".", ",")} €`;
  };

  const formatDaysBadge = (daysLeft) => {
    if (daysLeft === null || daysLeft === undefined) return { text: "", cls: "" };
    if (daysLeft < 0) {
      const n = Math.abs(daysLeft);
      return { text: `${n} ${n === 1 ? "Tag" : "Tage"} überfällig`, cls: "badge-danger" };
    }
    if (daysLeft === 0) return { text: "Heute fällig", cls: "badge-danger" };
    if (daysLeft === 1) return { text: "Morgen fällig", cls: "badge-warn" };
    if (daysLeft <= 3) return { text: `In ${daysLeft} Tagen`, cls: "badge-warn" };
    return { text: `Noch ${daysLeft} Tage`, cls: "badge-ok" };
  };

  class StadtbibliothekCard extends HTMLElement {
    constructor() {
      super();
      this.attachShadow({ mode: "open" });
      this._config = {
        title: "Stadtbibliothek Mönchengladbach",
        show_search: true,
        show_wishlist: true,
        show_reservations: true,
        show_fees: true,
        search_limit: 8,
      };
      this._hass = null;
      this._data = null;
      this._loading = false;
      this._refreshing = false;
      this._error = null;
      this._activeTab = "overview";
      this._searchQuery = "";
      this._searching = false;
      this._searchResult = null;
      this._searchError = null;
      this._loadingHoldings = new Set();
      this._busyActions = new Set();
      this._toast = null;
      this._toastTimer = null;
      this._confirmReserveItem = null;
      this._selectedPickupBranch = "";
      this._reserving = false;
      this._lastUpdateStamp = null;
      this._boundClick = this._onClick.bind(this);
      this._boundSubmit = this._onSubmit.bind(this);
      this._boundChange = this._onChange.bind(this);
      this._boundInput = this._onInput.bind(this);
    }

    static getConfigElement() {
      return document.createElement(EDITOR_TAG);
    }

    static getStubConfig() {
      return {
        title: "Stadtbibliothek Mönchengladbach",
        show_search: true,
        show_wishlist: true,
        show_reservations: true,
        show_fees: true,
        search_limit: 8,
      };
    }

    setConfig(config) {
      this._config = {
        title: "Stadtbibliothek Mönchengladbach",
        show_search: true,
        show_wishlist: true,
        show_reservations: true,
        show_fees: true,
        search_limit: 8,
        ...(config || {}),
      };
      this._render();
    }

    getCardSize() {
      return 6;
    }

    set hass(hass) {
      const firstConnect = !this._hass;
      this._hass = hass;
      const updateEntity = hass?.states
        ? Object.values(hass.states).find(
            (st) =>
              st.entity_id.startsWith("sensor.") &&
              st.entity_id.includes("stadtbibliothek") &&
              st.entity_id.endsWith("letzter_erfolgreicher_abruf")
          )
        : null;
      const demoEntity = hass?.states
        ? Object.values(hass.states).find(
            (st) =>
              st.entity_id.startsWith("switch.") &&
              st.entity_id.includes("stadtbibliothek") &&
              st.entity_id.endsWith("demo_modus")
          )
        : null;
      const stamp = `${updateEntity ? updateEntity.last_updated : ""}|${demoEntity ? demoEntity.state : ""}`;

      if (firstConnect) {
        this._lastUpdateStamp = stamp;
        this._fetchDashboard();
      } else if (stamp && stamp !== this._lastUpdateStamp) {
        this._lastUpdateStamp = stamp;
        this._fetchDashboard(true);
      }
    }

    connectedCallback() {
      this.shadowRoot.addEventListener("click", this._boundClick);
      this.shadowRoot.addEventListener("submit", this._boundSubmit);
      this.shadowRoot.addEventListener("change", this._boundChange);
      this.shadowRoot.addEventListener("input", this._boundInput);
      if (this._hass && !this._data && !this._loading) {
        this._fetchDashboard();
      } else {
        this._render();
      }
    }

    disconnectedCallback() {
      this.shadowRoot.removeEventListener("click", this._boundClick);
      this.shadowRoot.removeEventListener("submit", this._boundSubmit);
      this.shadowRoot.removeEventListener("change", this._boundChange);
      this.shadowRoot.removeEventListener("input", this._boundInput);
      if (this._toastTimer) {
        clearTimeout(this._toastTimer);
        this._toastTimer = null;
      }
    }

    _wsParams(base) {
      const msg = { ...base };
      if (this._config.entry_id) {
        msg.entry_id = this._config.entry_id;
      }
      return msg;
    }

    _showToast(message, type = "info") {
      this._toast = { message, type };
      if (this._toastTimer) clearTimeout(this._toastTimer);
      this._toastTimer = setTimeout(() => {
        this._toast = null;
        this._render();
      }, 4500);
      this._render();
    }

    async _fetchDashboard(silent = false) {
      if (!this._hass) return;
      if (!silent) {
        this._loading = true;
        this._error = null;
        this._render();
      }
      try {
        this._data = await this._hass.callWS(
          this._wsParams({ type: `${DOMAIN}/dashboard_data` })
        );
        this._error = null;
      } catch (err) {
        this._error = err?.message || "Bibliotheksdaten konnten nicht geladen werden.";
      } finally {
        this._loading = false;
        this._render();
      }
    }

    async _refreshAccount() {
      if (!this._hass || this._refreshing) return;
      this._refreshing = true;
      this._render();
      try {
        this._data = await this._hass.callWS(
          this._wsParams({ type: `${DOMAIN}/refresh` })
        );
        this._showToast("Bibliotheksdaten aktualisiert.", "success");
      } catch (err) {
        this._showToast(err?.message || "Aktualisierung fehlgeschlagen.", "error");
      } finally {
        this._refreshing = false;
        this._render();
      }
    }

    async _runSearch(query) {
      const cleaned = String(query || "").trim();
      this._searchQuery = cleaned;
      if (!cleaned) {
        this._searchResult = null;
        this._searchError = null;
        this._render();
        return;
      }
      this._searching = true;
      this._searchError = null;
      this._render();
      try {
        this._searchResult = await this._hass.callWS(
          this._wsParams({
            type: `${DOMAIN}/search`,
            query: cleaned,
            limit: Number(this._config.search_limit || 8),
            include_holdings: true,
          })
        );
      } catch (err) {
        this._searchError = err?.message || "Katalogsuche fehlgeschlagen.";
      } finally {
        this._searching = false;
        this._render();
      }
    }

    async _loadItemHoldings(index) {
      if (!this._searchResult || !this._searchResult.items[index]) return;
      const item = this._searchResult.items[index];
      if (!item.detail_url && !item.record_id) return;
      const key = item.key || String(index);
      if (this._loadingHoldings.has(key)) return;
      this._loadingHoldings.add(key);
      this._render();
      try {
        const res = await this._hass.callWS(
          this._wsParams({
            type: `${DOMAIN}/holdings`,
            detail_url: item.detail_url,
            record_id: item.record_id,
          })
        );
        const updatedItems = [...this._searchResult.items];
        updatedItems[index] = {
          ...item,
          available: res.available,
          availability_text: res.availability_text,
          holdings: res.holdings || [],
          cover_url: item.cover_url || res.cover_url,
        };
        this._searchResult = { ...this._searchResult, items: updatedItems };
      } catch (err) {
        this._showToast(err?.message || "Standorte konnten nicht geladen werden.", "error");
      } finally {
        this._loadingHoldings.delete(key);
        this._render();
      }
    }

    async _addWishlist(item) {
      const actionKey = `wish:${item.key}`;
      if (this._busyActions.has(actionKey)) return;
      this._busyActions.add(actionKey);
      this._render();
      try {
        const res = await this._hass.callWS(
          this._wsParams({
            type: `${DOMAIN}/add_wishlist`,
            title: item.title,
            record_id: item.record_id || null,
            author: item.author || null,
            media_type: item.media_type || null,
            detail_url: item.detail_url || null,
            cover_url: item.cover_url || null,
            sync_axiell: true,
          })
        );
        if (res?.dashboard) this._data = res.dashboard;
        const syncNote = res?.added?.axiell_synced
          ? " (Konto & To-Do-Liste)"
          : " (To-Do-Liste & Merkzettel)";
        this._showToast(`„${item.title}“ gespeichert${syncNote}.`, "success");
      } catch (err) {
        this._showToast(err?.message || "Hinzufügen fehlgeschlagen.", "error");
      } finally {
        this._busyActions.delete(actionKey);
        this._render();
      }
    }

    async _removeWishlist(key, title) {
      const actionKey = `rmwish:${key}`;
      if (this._busyActions.has(actionKey)) return;
      this._busyActions.add(actionKey);
      this._render();
      try {
        const res = await this._hass.callWS(
          this._wsParams({ type: `${DOMAIN}/remove_wishlist`, key })
        );
        if (res?.dashboard) this._data = res.dashboard;
        this._showToast(`„${title}“ vom Merkzettel entfernt.`, "info");
      } catch (err) {
        this._showToast(err?.message || "Entfernen fehlgeschlagen.", "error");
      } finally {
        this._busyActions.delete(actionKey);
        this._render();
      }
    }

    _openReserveConfirm(item) {
      this._confirmReserveItem = item;
      this._selectedPickupBranch =
        this._data?.default_pickup_branch ||
        this._data?.branches?.[0] ||
        "Zentralbibliothek Carl Brandts Haus";
      this._render();
    }

    async _toggleDemoMode(enabled) {
      if (!this._hass || this._busyActions.has("demo")) return;
      this._busyActions.add("demo");
      this._render();
      try {
        this._data = await this._hass.callWS(
          this._wsParams({ type: `${DOMAIN}/set_demo_mode`, enabled: Boolean(enabled) })
        );
        this._showToast(
          enabled
            ? "Offline-Demo-Modus aktiviert – alle Aktionen können gefahrlos getestet werden."
            : "Demo-Modus beendet – Live-Daten werden geladen.",
          "info"
        );
      } catch (err) {
        this._showToast(err?.message || "Demo-Modus konnte nicht umgeschaltet werden.", "error");
      } finally {
        this._busyActions.delete("demo");
        this._render();
      }
    }

    async _confirmReserve() {
      if (!this._confirmReserveItem || this._reserving) return;
      const item = this._confirmReserveItem;
      this._reserving = true;
      this._render();
      try {
        const res = await this._hass.callWS(
          this._wsParams({
            type: `${DOMAIN}/reserve`,
            confirm: true,
            title: item.title || null,
            detail_url: item.detail_url || null,
            record_id: item.record_id || null,
            pickup_branch: this._selectedPickupBranch || null,
          })
        );
        if (res?.dashboard) this._data = res.dashboard;
        this._confirmReserveItem = null;
        this._showToast(
          res?.message || `„${item.title}“ wurde vorbestellt.`,
          "success"
        );
      } catch (err) {
        this._showToast(err?.message || "Vorbestellung fehlgeschlagen.", "error");
      } finally {
        this._reserving = false;
        this._render();
      }
    }

    async _renewLoan(loanKey, title) {
      const actionKey = `renew:${loanKey}`;
      if (this._busyActions.has(actionKey)) return;
      this._busyActions.add(actionKey);
      this._render();
      try {
        this._data = await this._hass.callWS(
          this._wsParams({ type: `${DOMAIN}/renew`, loan_key: loanKey })
        );
        this._showToast(`„${title}“ wurde verlängert.`, "success");
      } catch (err) {
        this._showToast(err?.message || "Verlängerung fehlgeschlagen.", "error");
      } finally {
        this._busyActions.delete(actionKey);
        this._render();
      }
    }

    async _renewAll() {
      if (this._busyActions.has("renew_all")) return;
      this._busyActions.add("renew_all");
      this._render();
      try {
        const res = await this._hass.callWS(
          this._wsParams({ type: `${DOMAIN}/renew_all` })
        );
        if (res?.dashboard) this._data = res.dashboard;
        const okCount = res?.result?.renewed?.length || 0;
        const failCount = res?.result?.failed?.length || 0;
        if (okCount && !failCount) {
          this._showToast(`${okCount} Medien verlängert.`, "success");
        } else if (okCount && failCount) {
          this._showToast(`${okCount} verlängert, ${failCount} fehlgeschlagen.`, "warn");
        } else if (failCount) {
          this._showToast("Verlängerung fehlgeschlagen.", "error");
        } else {
          this._showToast("Keine verlängerbaren Medien vorhanden.", "info");
        }
      } catch (err) {
        this._showToast(err?.message || "Verlängerung fehlgeschlagen.", "error");
      } finally {
        this._busyActions.delete("renew_all");
        this._render();
      }
    }

    _onSubmit(event) {
      const form = event.target.closest("form[data-action='search']");
      if (!form) return;
      event.preventDefault();
      const input = form.querySelector("input[name='query']");
      this._runSearch(input ? input.value : "");
    }

    _onInput(event) {
      const input = event.target.closest("input[name='query']");
      if (input) {
        this._searchQuery = input.value;
      }
    }

    _onChange(event) {
      const select = event.target.closest("select[data-action='pickup-branch']");
      if (select) {
        this._selectedPickupBranch = select.value;
      }
    }

    _onClick(event) {
      const btn = event.target.closest("[data-action]");
      if (!btn) return;
      const action = btn.dataset.action;

      if (action === "refresh") {
        this._refreshAccount();
      } else if (action === "toggle-demo") {
        this._toggleDemoMode(!this._data?.demo_mode);
      } else if (action === "clear-search") {
        this._searchQuery = "";
        this._searchResult = null;
        this._searchError = null;
        this._render();
      } else if (action === "tab") {
        this._activeTab = btn.dataset.tab || "overview";
        this._render();
      } else if (action === "load-holdings") {
        this._loadItemHoldings(Number(btn.dataset.index));
      } else if (action === "add-wishlist") {
        const idx = Number(btn.dataset.index);
        const item = this._searchResult?.items?.[idx];
        if (item) this._addWishlist(item);
      } else if (action === "remove-wishlist") {
        this._removeWishlist(btn.dataset.key, btn.dataset.title || "");
      } else if (action === "open-reserve-search") {
        const idx = Number(btn.dataset.index);
        const item = this._searchResult?.items?.[idx];
        if (item) this._openReserveConfirm(item);
      } else if (action === "open-reserve-wishlist") {
        const key = btn.dataset.key;
        const item = this._data?.wishlist?.find((w) => w.key === key);
        if (item) this._openReserveConfirm(item);
      } else if (action === "cancel-reserve") {
        if (!this._reserving) {
          this._confirmReserveItem = null;
          this._render();
        }
      } else if (action === "confirm-reserve") {
        this._confirmReserve();
      } else if (action === "renew-loan") {
        this._renewLoan(btn.dataset.key, btn.dataset.title || "");
      } else if (action === "renew-all") {
        this._renewAll();
      }
    }

    _wishlistKeySet() {
      const set = new Set();
      for (const w of this._data?.wishlist || []) {
        if (w.key) set.add(w.key);
        if (w.record_id) set.add(w.record_id);
      }
      return set;
    }

    _renderHoldings(item, idx, isSearchItem = false) {
      const holdings = item.holdings || [];
      const key = item.key || String(idx);
      const isLoading = this._loadingHoldings.has(key);

      if (holdings.length > 0) {
        const active = holdings.filter((h) => !h.excluded);
        const excluded = holdings.filter((h) => h.excluded);
        const renderRow = (h) => {
          const dotCls =
            h.available === true
              ? "dot-ok"
              : h.available === false
                ? "dot-danger"
                : "dot-muted";
          const statusLabel = h.status
            ? escapeHtml(h.status)
            : h.available === true
              ? "verfügbar"
              : h.available === false
                ? "nicht verfügbar"
                : "Status unbekannt";
          const shelf = h.shelf_mark
            ? `<span class="shelf-chip">📍 ${escapeHtml(h.shelf_mark)}</span>`
            : "";
          const due =
            h.due_date && h.available === false
              ? `<span class="muted">bis ${escapeHtml(formatDateDE(h.due_date))}</span>`
              : "";
          const exclTag = h.excluded
            ? `<span class="excl-tag">ausgeblendet</span>`
            : "";
          return `
            <div class="holding-row ${h.excluded ? "holding-excluded" : ""}">
              <span class="status-dot ${dotCls}"></span>
              <span class="holding-branch">${escapeHtml(h.branch)}</span>
              ${shelf}
              <span class="holding-status">${statusLabel}</span>
              ${due}
              ${exclTag}
            </div>
          `;
        };
        return `
          <div class="holdings-list">
            ${active.map(renderRow).join("")}
            ${excluded.map(renderRow).join("")}
          </div>
        `;
      }

      const shelfFallback = item.shelf_mark
        ? `<div class="holding-row"><span class="shelf-chip">📍 Standort: ${escapeHtml(item.shelf_mark)}</span></div>`
        : "";
      const availFallback = item.availability_text
        ? `<div class="muted small">${escapeHtml(item.availability_text)}</div>`
        : "";
      const loadBtn =
        isSearchItem && (item.detail_url || item.record_id)
          ? `<button type="button" class="btn-link" data-action="load-holdings" data-index="${idx}" ${isLoading ? "disabled" : ""}>
               ${isLoading ? "Standorte werden geladen…" : "📍 Filial-Standorte & Verfügbarkeit laden"}
             </button>`
          : "";
      return `${shelfFallback}${availFallback}${loadBtn}`;
    }

    _renderSearchResults() {
      if (this._searching) {
        return `<div class="info-box">Suche im Katalog nach „${escapeHtml(this._searchQuery)}“…</div>`;
      }
      if (this._searchError) {
        return `<div class="error-box">${escapeHtml(this._searchError)}</div>`;
      }
      if (!this._searchResult) return "";

      const items = this._searchResult.items || [];
      const total = this._searchResult.total_hits;
      const wishKeys = this._wishlistKeySet();

      if (items.length === 0) {
        return `<div class="info-box">Keine Treffer für „${escapeHtml(this._searchResult.query)}“ gefunden.</div>`;
      }

      const header = `
        <div class="search-meta">
          <span><strong>${items.length}</strong>${total ? ` von ${total}` : ""} Treffer für „${escapeHtml(this._searchResult.query)}“</span>
          <button type="button" class="btn-link" data-action="clear-search">Suche schließen</button>
        </div>
      `;

      const rows = items
        .map((item, idx) => {
          const inWishlist =
            wishKeys.has(item.key) || (item.record_id && wishKeys.has(item.record_id));
          const wishBusy = this._busyActions.has(`wish:${item.key}`);
          const availBadge =
            item.available === true
              ? `<span class="badge badge-ok">Verfügbar</span>`
              : item.available === false
                ? `<span class="badge badge-danger">Ausgeliehen</span>`
                : "";
          const metaParts = [item.author, item.media_type, item.year, item.edition].filter(
            Boolean
          );
          const cover = item.cover_url
            ? `<img class="cover" src="${escapeHtml(item.cover_url)}" alt="" loading="lazy" onerror="this.style.display='none'"/>`
            : `<div class="cover-placeholder">📚</div>`;
          return `
            <div class="media-item search-item">
              <div class="media-left">${cover}</div>
              <div class="media-body">
                <div class="media-header">
                  <div class="media-title">${escapeHtml(item.title)}</div>
                  ${availBadge}
                </div>
                ${metaParts.length ? `<div class="media-sub">${escapeHtml(metaParts.join(" · "))}</div>` : ""}
                <div class="holdings-wrap">
                  ${this._renderHoldings(item, idx, true)}
                </div>
                <div class="item-actions">
                  ${
                    inWishlist
                      ? `<span class="btn-chip btn-chip-saved">✓ Auf Merkzettel</span>`
                      : `<button type="button" class="btn-chip" data-action="add-wishlist" data-index="${idx}" ${wishBusy ? "disabled" : ""}>
                           ${wishBusy ? "Speichert…" : "+ Merkzettel"}
                         </button>`
                  }
                  ${
                    item.detail_url || item.record_id
                      ? `<button type="button" class="btn-chip btn-chip-accent" data-action="open-reserve-search" data-index="${idx}">
                           Vorbestellen
                         </button>`
                      : ""
                  }
                  ${
                    item.detail_url
                      ? `<a class="btn-chip btn-chip-ghost" href="${escapeHtml(item.detail_url)}" target="_blank" rel="noopener noreferrer">Katalog ↗</a>`
                      : ""
                  }
                </div>
              </div>
            </div>
          `;
        })
        .join("");

      return `<div class="search-results">${header}${rows}</div>`;
    }

    _renderLoansSection() {
      const loans = this._data?.loans || [];
      const renewableCount = loans.filter((l) => l.renewable).length;
      const renewAllBusy = this._busyActions.has("renew_all");

      return `
        <div class="section">
          <div class="section-header">
            <h3>Ausgeliehen (${loans.length})</h3>
            ${
              renewableCount > 0
                ? `<button type="button" class="btn-chip btn-chip-accent" data-action="renew-all" ${renewAllBusy ? "disabled" : ""}>
                     ${renewAllBusy ? "Verlängert…" : `Alle verlängern (${renewableCount})`}
                   </button>`
                : ""
            }
          </div>
          ${
            loans.length === 0
              ? `<div class="empty-row">Aktuell keine Medien ausgeliehen.</div>`
              : loans
                  .map((loan) => {
                    const badge = formatDaysBadge(loan.days_left);
                    const busy = this._busyActions.has(`renew:${loan.key}`);
                    const meta = [loan.author, loan.media_type].filter(Boolean).join(" · ");
                    return `
                      <div class="list-row">
                        <div class="list-main">
                          <div class="row-title">${escapeHtml(loan.title)}</div>
                          <div class="row-sub">
                            ${meta ? `${escapeHtml(meta)} · ` : ""}Fällig: <strong>${escapeHtml(formatDateDE(loan.due_date))}</strong>
                          </div>
                        </div>
                        <div class="row-right">
                          ${badge.text ? `<span class="badge ${badge.cls}">${escapeHtml(badge.text)}</span>` : ""}
                          ${
                            loan.renewable
                              ? `<button type="button" class="btn-chip" data-action="renew-loan" data-key="${escapeHtml(loan.key)}" data-title="${escapeHtml(loan.title)}" ${busy ? "disabled" : ""}>
                                   ${busy ? "…" : "Verlängern"}
                                 </button>`
                              : `<span class="muted small">nicht verlängerbar</span>`
                          }
                        </div>
                      </div>
                    `;
                  })
                  .join("")
          }
        </div>
      `;
    }

    _renderFeesSection() {
      if (!this._config.show_fees) return "";
      const feesVal = Number.parseFloat(this._data?.fees || "0");
      const items = this._data?.fee_items || [];
      return `
        <div class="section">
          <div class="section-header">
            <h3>Offene Gebühren</h3>
            <span class="badge ${feesVal > 0 ? "badge-danger" : "badge-ok"}">${escapeHtml(formatEuro(this._data?.fees))}</span>
          </div>
          ${
            feesVal <= 0 && items.length === 0
              ? `<div class="empty-row">Keine offenen Gebühren.</div>`
              : items.length === 0
                ? `<div class="list-row"><div class="list-main">Offener Gesamtbetrag</div><div class="row-right"><strong>${escapeHtml(formatEuro(this._data?.fees))}</strong></div></div>`
                : items
                    .map(
                      (fee) => `
                        <div class="list-row">
                          <div class="list-main">
                            <div class="row-title">${escapeHtml(fee.description)}</div>
                            ${fee.date ? `<div class="row-sub">${escapeHtml(formatDateDE(fee.date))}</div>` : ""}
                          </div>
                          <div class="row-right"><strong>${escapeHtml(formatEuro(fee.amount))}</strong></div>
                        </div>
                      `
                    )
                    .join("")
          }
        </div>
      `;
    }

    _renderReservationsSection() {
      if (!this._config.show_reservations) return "";
      const reservations = this._data?.reservations || [];
      if (this._activeTab === "overview" && reservations.length === 0) return "";
      return `
        <div class="section">
          <div class="section-header">
            <h3>Reservierungen (${reservations.length})</h3>
          </div>
          ${
            reservations.length === 0
              ? `<div class="empty-row">Keine aktiven Vorbestellungen.</div>`
              : reservations
                  .map((res) => {
                    const details = [
                      res.pickup_library,
                      res.pickup_date ? `Abholung bis ${formatDateDE(res.pickup_date)}` : null,
                      res.queue_number ? `Warteliste #${res.queue_number}` : null,
                    ]
                      .filter(Boolean)
                      .join(" · ");
                    return `
                      <div class="list-row">
                        <div class="list-main">
                          <div class="row-title">${escapeHtml(res.title)}</div>
                          <div class="row-sub">${escapeHtml(details || res.author || "In Bearbeitung")}</div>
                        </div>
                        <div class="row-right">
                          <span class="badge ${res.ready ? "badge-ok" : "badge-warn"}">
                            ${res.ready ? "Abholbereit" : "Wartend"}
                          </span>
                        </div>
                      </div>
                    `;
                  })
                  .join("")
          }
        </div>
      `;
    }

    _renderWishlistSection() {
      if (!this._config.show_wishlist) return "";
      const wishlist = this._data?.wishlist || [];
      return `
        <div class="section">
          <div class="section-header">
            <h3>Merkzettel &amp; To-Do-Liste (${wishlist.length})</h3>
          </div>
          ${
            wishlist.length === 0
              ? `<div class="empty-row">Noch keine Medien auf dem Merkzettel. Nutze die Suche oben, um Medien hinzuzufügen.</div>`
              : wishlist
                  .map((item, idx) => {
                    const availBadge =
                      item.available === true
                        ? `<span class="badge badge-ok">Verfügbar</span>`
                        : item.available === false
                          ? `<span class="badge badge-danger">Ausgeliehen</span>`
                          : `<span class="badge badge-muted">Unbekannt</span>`;
                    const rmBusy = this._busyActions.has(`rmwish:${item.key}`);
                    const meta = [item.author, item.media_type].filter(Boolean).join(" · ");
                    return `
                      <div class="media-item wishlist-item ${item.completed ? "item-completed" : ""}">
                        <div class="media-body">
                          <div class="media-header">
                            <div class="media-title">${escapeHtml(item.title)}</div>
                            ${availBadge}
                          </div>
                          ${meta ? `<div class="media-sub">${escapeHtml(meta)}</div>` : ""}
                          <div class="holdings-wrap">
                            ${this._renderHoldings(item, idx, false)}
                          </div>
                          <div class="item-actions">
                            ${
                              item.detail_url || item.record_id
                                ? `<button type="button" class="btn-chip btn-chip-accent" data-action="open-reserve-wishlist" data-key="${escapeHtml(item.key)}">
                                     Vorbestellen
                                   </button>`
                                : ""
                            }
                            ${
                              item.detail_url
                                ? `<a class="btn-chip btn-chip-ghost" href="${escapeHtml(item.detail_url)}" target="_blank" rel="noopener noreferrer">Katalog ↗</a>`
                                : ""
                            }
                            <button type="button" class="btn-chip btn-chip-ghost" data-action="remove-wishlist" data-key="${escapeHtml(item.key)}" data-title="${escapeHtml(item.title)}" ${rmBusy ? "disabled" : ""}>
                              ${rmBusy ? "…" : "Entfernen"}
                            </button>
                          </div>
                        </div>
                      </div>
                    `;
                  })
                  .join("")
          }
        </div>
      `;
    }

    _renderConfirmModal() {
      const item = this._confirmReserveItem;
      if (!item) return "";
      const branches = this._data?.branches || [
        "Zentralbibliothek Carl Brandts Haus",
        "Stadtteilbibliothek Rheydt",
        "Schul- und Stadtteilbibliothek Rheindahlen",
        "Schul- und Stadtteilbibliothek Giesenkirchen",
      ];
      return `
        <div class="modal-backdrop">
          <div class="modal-card" role="dialog" aria-modal="true" aria-label="Vorbestellung bestätigen">
            <h3>Vorbestellung bestätigen</h3>
            <div class="modal-item-title">${escapeHtml(item.title)}</div>
            ${item.author ? `<div class="muted small">${escapeHtml(item.author)}</div>` : ""}
            <label class="modal-label">
              <span>Abholfiliale</span>
              <select data-action="pickup-branch" ${this._reserving ? "disabled" : ""}>
                ${branches
                  .map(
                    (branch) =>
                      `<option value="${escapeHtml(branch)}" ${branch === this._selectedPickupBranch ? "selected" : ""}>${escapeHtml(branch)}</option>`
                  )
                  .join("")}
              </select>
            </label>
            <div class="modal-warning">
              ${
                this._data?.demo_mode
                  ? "🧪 Demo-Modus aktiv: Diese Vorbestellung wird nur lokal simuliert – es wird keine echte Buchung bei der Stadtbibliothek ausgelöst."
                  : "⚠️ Mit der Bestätigung wird eine verbindliche Vorbestellung über dein Bibliothekskonto ausgelöst. Bitte beachte ggf. anfallende Vormerkgebühren der Stadtbibliothek Mönchengladbach."
              }
            </div>
            <div class="modal-actions">
              <button type="button" class="btn-chip btn-chip-ghost" data-action="cancel-reserve" ${this._reserving ? "disabled" : ""}>
                Abbrechen
              </button>
              <button type="button" class="btn-primary" data-action="confirm-reserve" ${this._reserving ? "disabled" : ""}>
                ${this._reserving ? "Wird vorbestellt…" : "Verbindlich vorbestellen"}
              </button>
            </div>
          </div>
        </div>
      `;
    }

    _render() {
      const activeEl = this.shadowRoot?.activeElement;
      const hadSearchFocus = activeEl && activeEl.name === "query";
      const selStart = hadSearchFocus ? activeEl.selectionStart : null;
      const selEnd = hadSearchFocus ? activeEl.selectionEnd : null;
      const loansCount = this._data?.loans?.length ?? 0;
      const resCount = this._data?.reservations?.length ?? 0;
      const readyCount = (this._data?.reservations || []).filter((r) => r.ready).length;
      const wishCount = this._data?.wishlist?.length ?? 0;
      const wishAvail = (this._data?.wishlist || []).filter((w) => w.available === true).length;
      const feesVal = Number.parseFloat(this._data?.fees || "0");
      const dueBadge = formatDaysBadge(this._data?.days_until_due);
      const updated = formatDateTimeDE(this._data?.last_successful_update);
      const isDemo = Boolean(this._data?.demo_mode);
      const isOffline = Boolean(this._data?.offline_mode) && !isDemo;
      const demoBusy = this._busyActions.has("demo");

      const content = this._loading && !this._data
        ? `<div class="info-box">Bibliotheksdaten werden geladen…</div>`
        : this._error && !this._data
          ? `<div class="error-box">${escapeHtml(this._error)}</div>`
          : `
            <div class="kpi-grid">
              <button type="button" class="kpi ${this._activeTab === "overview" ? "kpi-active" : ""}" data-action="tab" data-tab="overview">
                <span class="kpi-label">Ausleihen</span>
                <span class="kpi-value">${loansCount}</span>
                <span class="kpi-sub ${dueBadge.cls}">${dueBadge.text ? escapeHtml(dueBadge.text) : "Alles entspannt"}</span>
              </button>
              <button type="button" class="kpi ${feesVal > 0 ? "kpi-alert" : ""} ${this._activeTab === "fees" ? "kpi-active" : ""}" data-action="tab" data-tab="fees">
                <span class="kpi-label">Gebühren</span>
                <span class="kpi-value">${escapeHtml(formatEuro(this._data?.fees))}</span>
                <span class="kpi-sub">${feesVal > 0 ? "Offen" : "Keine"}</span>
              </button>
              <button type="button" class="kpi ${readyCount > 0 ? "kpi-ok" : ""} ${this._activeTab === "reservations" ? "kpi-active" : ""}" data-action="tab" data-tab="reservations">
                <span class="kpi-label">Reservierungen</span>
                <span class="kpi-value">${resCount}</span>
                <span class="kpi-sub">${readyCount > 0 ? `${readyCount} abholbereit` : "Aktiv"}</span>
              </button>
              <button type="button" class="kpi ${wishAvail > 0 ? "kpi-ok" : ""} ${this._activeTab === "wishlist" ? "kpi-active" : ""}" data-action="tab" data-tab="wishlist">
                <span class="kpi-label">Merkzettel</span>
                <span class="kpi-value">${wishCount}</span>
                <span class="kpi-sub">${wishAvail > 0 ? `${wishAvail} verfügbar` : "To-Do sync"}</span>
              </button>
            </div>
            ${
              this._activeTab === "overview"
                ? `${this._renderLoansSection()}${this._renderFeesSection()}${this._renderReservationsSection()}${this._renderWishlistSection()}`
                : this._activeTab === "fees"
                  ? this._renderFeesSection()
                  : this._activeTab === "reservations"
                    ? this._renderReservationsSection()
                    : this._renderWishlistSection()
            }
          `;

      this.shadowRoot.innerHTML = `
        <style>
          :host { display: block; }
          ha-card {
            position: relative;
            overflow: hidden;
            padding: 16px;
            color: var(--primary-text-color);
          }
          .header {
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 12px;
            margin-bottom: 12px;
          }
          .title-wrap { min-width: 0; }
          .title {
            font-size: 1.15rem;
            font-weight: 600;
            line-height: 1.25;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
          }
          .subtitle {
            font-size: 0.78rem;
            color: var(--secondary-text-color);
            margin-top: 2px;
          }
          .header-actions {
            display: flex;
            align-items: center;
            gap: 6px;
            flex-shrink: 0;
          }
          .demo-banner, .offline-banner {
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 10px;
            padding: 9px 12px;
            border-radius: 10px;
            font-size: 0.8rem;
            line-height: 1.35;
            margin-bottom: 10px;
          }
          .demo-banner {
            background: rgba(126, 87, 194, 0.16);
            border: 1px solid rgba(126, 87, 194, 0.35);
            color: var(--primary-text-color);
          }
          .offline-banner {
            background: rgba(255, 152, 0, 0.15);
            border: 1px solid rgba(255, 152, 0, 0.35);
            color: var(--primary-text-color);
          }
          .icon-btn {
            border: 1px solid var(--divider-color, rgba(127,127,127,0.25));
            background: transparent;
            color: var(--primary-text-color);
            border-radius: 10px;
            padding: 6px 10px;
            cursor: pointer;
            font-size: 0.85rem;
          }
          .icon-btn:hover { background: var(--secondary-background-color); }
          .icon-btn:disabled { opacity: 0.5; cursor: wait; }

          .search-form {
            display: flex;
            gap: 8px;
            margin-bottom: 12px;
          }
          .search-input {
            flex: 1;
            min-width: 0;
            padding: 10px 12px;
            border-radius: 12px;
            border: 1px solid var(--divider-color, rgba(127,127,127,0.3));
            background: var(--secondary-background-color, rgba(127,127,127,0.08));
            color: var(--primary-text-color);
            font-size: 0.95rem;
            outline: none;
          }
          .search-input:focus { border-color: var(--primary-color); }
          .btn-primary {
            border: none;
            border-radius: 12px;
            padding: 9px 14px;
            background: var(--primary-color);
            color: var(--text-primary-color, #fff);
            font-weight: 600;
            font-size: 0.9rem;
            cursor: pointer;
            white-space: nowrap;
          }
          .btn-primary:disabled { opacity: 0.55; cursor: wait; }

          .search-results {
            margin-bottom: 14px;
            padding: 10px;
            border-radius: 14px;
            background: var(--secondary-background-color, rgba(127,127,127,0.08));
            border: 1px solid var(--divider-color, rgba(127,127,127,0.2));
          }
          .search-meta {
            display: flex;
            justify-content: space-between;
            align-items: center;
            font-size: 0.82rem;
            margin-bottom: 8px;
            color: var(--secondary-text-color);
          }

          .kpi-grid {
            display: grid;
            grid-template-columns: repeat(4, minmax(0, 1fr));
            gap: 8px;
            margin-bottom: 14px;
          }
          @media (max-width: 520px) {
            .kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
          }
          .kpi {
            display: flex;
            flex-direction: column;
            align-items: flex-start;
            gap: 2px;
            padding: 10px;
            border-radius: 12px;
            border: 1px solid var(--divider-color, rgba(127,127,127,0.2));
            background: var(--secondary-background-color, rgba(127,127,127,0.06));
            color: var(--primary-text-color);
            cursor: pointer;
            text-align: left;
          }
          .kpi-active { border-color: var(--primary-color); box-shadow: inset 0 0 0 1px var(--primary-color); }
          .kpi-alert { border-color: var(--error-color, #db4437); }
          .kpi-ok { border-color: var(--success-color, #43a047); }
          .kpi-label { font-size: 0.74rem; color: var(--secondary-text-color); }
          .kpi-value { font-size: 1.15rem; font-weight: 700; line-height: 1.2; }
          .kpi-sub { font-size: 0.72rem; color: var(--secondary-text-color); }

          .section {
            margin-top: 12px;
            padding-top: 10px;
            border-top: 1px solid var(--divider-color, rgba(127,127,127,0.18));
          }
          .section-header {
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 8px;
            margin-bottom: 8px;
          }
          .section-header h3 {
            margin: 0;
            font-size: 0.92rem;
            font-weight: 600;
          }
          .empty-row {
            font-size: 0.85rem;
            color: var(--secondary-text-color);
            padding: 4px 0;
          }
          .list-row {
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 10px;
            padding: 8px 0;
            border-bottom: 1px solid var(--divider-color, rgba(127,127,127,0.12));
          }
          .list-row:last-child { border-bottom: none; }
          .list-main { min-width: 0; flex: 1; }
          .row-title { font-size: 0.9rem; font-weight: 500; }
          .row-sub { font-size: 0.78rem; color: var(--secondary-text-color); margin-top: 2px; }
          .row-right { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; justify-content: flex-end; }

          .media-item {
            display: flex;
            gap: 10px;
            padding: 10px;
            border-radius: 12px;
            background: var(--card-background-color, var(--ha-card-background));
            border: 1px solid var(--divider-color, rgba(127,127,127,0.16));
            margin-bottom: 8px;
          }
          .media-item:last-child { margin-bottom: 0; }
          .item-completed { opacity: 0.65; }
          .media-left { flex-shrink: 0; }
          .cover {
            width: 48px;
            height: 68px;
            object-fit: cover;
            border-radius: 6px;
            background: var(--secondary-background-color);
          }
          .cover-placeholder {
            width: 48px;
            height: 68px;
            border-radius: 6px;
            background: var(--secondary-background-color);
            display: flex;
            align-items: center;
            justify-content: center;
            font-size: 1.4rem;
          }
          .media-body { flex: 1; min-width: 0; }
          .media-header {
            display: flex;
            align-items: flex-start;
            justify-content: space-between;
            gap: 8px;
          }
          .media-title { font-weight: 600; font-size: 0.92rem; line-height: 1.25; }
          .media-sub { font-size: 0.78rem; color: var(--secondary-text-color); margin-top: 2px; }

          .holdings-wrap { margin-top: 6px; }
          .holdings-list { display: flex; flex-direction: column; gap: 4px; }
          .holding-row {
            display: flex;
            flex-wrap: wrap;
            align-items: center;
            gap: 6px;
            font-size: 0.78rem;
          }
          .holding-excluded { opacity: 0.55; }
          .holding-branch { font-weight: 600; }
          .holding-status { color: var(--secondary-text-color); }
          .shelf-chip {
            padding: 1px 7px;
            border-radius: 999px;
            background: rgba(var(--rgb-primary-color, 3, 169, 244), 0.14);
            color: var(--primary-text-color);
            font-weight: 500;
          }
          .excl-tag {
            font-size: 0.7rem;
            padding: 1px 6px;
            border-radius: 999px;
            background: var(--secondary-background-color);
            color: var(--secondary-text-color);
          }
          .status-dot {
            width: 8px;
            height: 8px;
            border-radius: 50%;
            display: inline-block;
            flex-shrink: 0;
          }
          .dot-ok { background: var(--success-color, #43a047); }
          .dot-danger { background: var(--error-color, #db4437); }
          .dot-muted { background: var(--secondary-text-color); }

          .item-actions {
            display: flex;
            flex-wrap: wrap;
            gap: 6px;
            margin-top: 8px;
          }
          .btn-chip {
            display: inline-flex;
            align-items: center;
            gap: 4px;
            border: 1px solid var(--divider-color, rgba(127,127,127,0.28));
            background: var(--secondary-background-color, rgba(127,127,127,0.08));
            color: var(--primary-text-color);
            border-radius: 999px;
            padding: 5px 11px;
            font-size: 0.78rem;
            font-weight: 500;
            cursor: pointer;
            text-decoration: none;
          }
          .btn-chip:hover { filter: brightness(1.06); }
          .btn-chip:disabled { opacity: 0.5; cursor: wait; }
          .btn-chip-accent {
            border-color: var(--primary-color);
            background: rgba(var(--rgb-primary-color, 3, 169, 244), 0.15);
          }
          .btn-chip-saved {
            border-color: var(--success-color, #43a047);
            color: var(--success-color, #43a047);
            cursor: default;
          }
          .btn-chip-ghost { background: transparent; }
          .btn-link {
            border: none;
            background: transparent;
            color: var(--primary-color);
            padding: 2px 0;
            font-size: 0.78rem;
            cursor: pointer;
            text-align: left;
          }

          .badge {
            padding: 2px 8px;
            border-radius: 999px;
            font-size: 0.72rem;
            font-weight: 600;
            white-space: nowrap;
          }
          .badge-ok { background: rgba(67, 160, 71, 0.18); color: var(--success-color, #43a047); }
          .badge-warn { background: rgba(255, 152, 0, 0.2); color: var(--warning-color, #fb8c00); }
          .badge-danger { background: rgba(219, 68, 55, 0.18); color: var(--error-color, #db4437); }
          .badge-muted { background: var(--secondary-background-color); color: var(--secondary-text-color); }

          .info-box, .error-box, .toast {
            padding: 10px 12px;
            border-radius: 10px;
            font-size: 0.84rem;
            margin-bottom: 10px;
          }
          .info-box { background: var(--secondary-background-color); color: var(--secondary-text-color); }
          .error-box, .toast-error { background: rgba(219, 68, 55, 0.16); color: var(--error-color, #db4437); }
          .toast-success { background: rgba(67, 160, 71, 0.16); color: var(--success-color, #43a047); }
          .toast-warn { background: rgba(255, 152, 0, 0.18); color: var(--warning-color, #fb8c00); }
          .toast-info { background: var(--secondary-background-color); color: var(--primary-text-color); }
          .muted { color: var(--secondary-text-color); }
          .small { font-size: 0.76rem; }

          .modal-backdrop {
            position: fixed;
            inset: 0;
            background: rgba(0, 0, 0, 0.55);
            display: flex;
            align-items: center;
            justify-content: center;
            z-index: 999;
            padding: 16px;
          }
          .modal-card {
            width: 100%;
            max-width: 420px;
            border-radius: 16px;
            padding: 18px;
            background: var(--ha-card-background, var(--card-background-color, #1e1e1e));
            color: var(--primary-text-color);
            box-shadow: 0 12px 36px rgba(0, 0, 0, 0.4);
          }
          .modal-card h3 { margin: 0 0 8px; font-size: 1.05rem; }
          .modal-item-title { font-weight: 600; margin-bottom: 4px; }
          .modal-label {
            display: flex;
            flex-direction: column;
            gap: 6px;
            margin: 12px 0;
            font-size: 0.85rem;
          }
          .modal-label select {
            padding: 8px 10px;
            border-radius: 10px;
            border: 1px solid var(--divider-color, rgba(127,127,127,0.35));
            background: var(--secondary-background-color);
            color: var(--primary-text-color);
            font-size: 0.9rem;
          }
          .modal-warning {
            font-size: 0.8rem;
            line-height: 1.35;
            padding: 10px;
            border-radius: 10px;
            background: rgba(255, 152, 0, 0.14);
            color: var(--primary-text-color);
            margin-bottom: 14px;
          }
          .modal-actions {
            display: flex;
            justify-content: flex-end;
            gap: 8px;
          }
        </style>
        <ha-card>
          <div class="header">
            <div class="title-wrap">
              <div class="title">📚 ${escapeHtml(this._config.title)}</div>
              ${
                isDemo
                  ? `<div class="subtitle">🧪 Offline-Demo-Modus aktiv</div>`
                  : updated
                    ? `<div class="subtitle">Stand: ${escapeHtml(updated)}${isOffline ? " · Offline-Cache" : ""}</div>`
                    : isOffline
                      ? `<div class="subtitle">Offline-Modus (Server nicht erreichbar)</div>`
                      : ""
              }
            </div>
            <div class="header-actions">
              <button type="button" class="icon-btn" data-action="toggle-demo" ${demoBusy ? "disabled" : ""}>
                ${isDemo ? "Live" : "🧪 Demo"}
              </button>
              <button type="button" class="icon-btn" data-action="refresh" ${this._refreshing ? "disabled" : ""}>
                ${this._refreshing ? "…" : "↻"}
              </button>
            </div>
          </div>
          ${
            isDemo
              ? `<div class="demo-banner">
                   <span>🧪 <strong>Demo-Modus aktiv:</strong> Ausleihen, Gebühren, Reservierungen &amp; Merkzettel sind Beispieldaten (interaktiv testbar). Die Katalogsuche nutzt echte Live-Daten!</span>
                   <button type="button" class="btn-chip" data-action="toggle-demo" ${demoBusy ? "disabled" : ""}>Beenden</button>
                 </div>`
              : isOffline
                ? `<div class="offline-banner">
                     <span>⚠️ <strong>Login-Server gerade offline</strong> (z. B. nächtliche Wartung). Zwischengespeicherte Daten &amp; öffentliche Katalogsuche bleiben nutzbar.</span>
                     <button type="button" class="btn-chip" data-action="toggle-demo" ${demoBusy ? "disabled" : ""}>🧪 Demo testen</button>
                   </div>`
                : ""
          }
          ${this._toast ? `<div class="toast toast-${escapeHtml(this._toast.type)}">${escapeHtml(this._toast.message)}</div>` : ""}
          ${
            this._config.show_search !== false
              ? `
                <form class="search-form" data-action="search">
                  <input
                    class="search-input"
                    type="search"
                    name="query"
                    value="${escapeHtml(this._searchQuery)}"
                    placeholder="Katalog durchsuchen (Titel, Autor, Spiel, Manga…)"
                    autocomplete="off"
                  />
                  <button type="submit" class="btn-primary" ${this._searching ? "disabled" : ""}>
                    ${this._searching ? "…" : "Suchen"}
                  </button>
                </form>
                ${this._renderSearchResults()}
              `
              : ""
          }
          ${content}
          ${this._renderConfirmModal()}
        </ha-card>
      `;
      if (hadSearchFocus) {
        const input = this.shadowRoot.querySelector("input[name='query']");
        if (input) {
          input.focus();
          if (selStart !== null && selEnd !== null) {
            input.setSelectionRange(selStart, selEnd);
          }
        }
      }
    }
  }

  class StadtbibliothekCardEditor extends HTMLElement {
    constructor() {
      super();
      this.attachShadow({ mode: "open" });
      this._config = {};
    }

    setConfig(config) {
      this._config = { ...StadtbibliothekCard.getStubConfig(), ...(config || {}) };
      this._render();
    }

    _update(key, value) {
      this._config = { ...this._config, [key]: value };
      this.dispatchEvent(
        new CustomEvent("config-changed", {
          detail: { config: this._config },
          bubbles: true,
          composed: true,
        })
      );
    }

    _render() {
      this.shadowRoot.innerHTML = `
        <style>
          .editor { display: flex; flex-direction: column; gap: 10px; padding: 8px 0; }
          label { display: flex; flex-direction: column; gap: 4px; font-size: 0.9rem; }
          label.check { flex-direction: row; align-items: center; gap: 8px; }
          input[type="text"], input[type="number"] {
            padding: 8px;
            border-radius: 8px;
            border: 1px solid var(--divider-color, #ccc);
            background: var(--secondary-background-color, transparent);
            color: var(--primary-text-color);
          }
        </style>
        <div class="editor">
          <label>
            <span>Kartentitel</span>
            <input type="text" data-key="title" value="${escapeHtml(this._config.title || "")}" />
          </label>
          <label>
            <span>Maximale Suchtreffer (1–25)</span>
            <input type="number" min="1" max="25" data-key="search_limit" value="${escapeHtml(this._config.search_limit ?? 8)}" />
          </label>
          <label class="check">
            <input type="checkbox" data-key="show_search" ${this._config.show_search !== false ? "checked" : ""} />
            <span>Katalogsuche anzeigen</span>
          </label>
          <label class="check">
            <input type="checkbox" data-key="show_fees" ${this._config.show_fees !== false ? "checked" : ""} />
            <span>Gebühren anzeigen</span>
          </label>
          <label class="check">
            <input type="checkbox" data-key="show_reservations" ${this._config.show_reservations !== false ? "checked" : ""} />
            <span>Reservierungen anzeigen</span>
          </label>
          <label class="check">
            <input type="checkbox" data-key="show_wishlist" ${this._config.show_wishlist !== false ? "checked" : ""} />
            <span>Merkzettel anzeigen</span>
          </label>
        </div>
      `;
      this.shadowRoot.querySelectorAll("input").forEach((input) => {
        input.addEventListener("change", (ev) => {
          const el = ev.target;
          const key = el.dataset.key;
          if (el.type === "checkbox") {
            this._update(key, el.checked);
          } else if (el.type === "number") {
            this._update(key, Math.min(25, Math.max(1, Number(el.value) || 8)));
          } else {
            this._update(key, el.value);
          }
        });
      });
    }
  }

  if (!customElements.get(CARD_TAG)) {
    customElements.define(CARD_TAG, StadtbibliothekCard);
  }
  if (!customElements.get(EDITOR_TAG)) {
    customElements.define(EDITOR_TAG, StadtbibliothekCardEditor);
  }

  window.customCards = window.customCards || [];
  if (!window.customCards.some((card) => card.type === CARD_TAG)) {
    window.customCards.push({
      type: CARD_TAG,
      name: "Stadtbibliothek Mönchengladbach",
      description:
        "Katalogsuche mit Filial-Standorten, Merkzettel (To-Do-Sync), Vorbestellen mit Bestätigung sowie Ausleihen & Gebühren auf einen Blick.",
      preview: true,
    });
  }
})();
