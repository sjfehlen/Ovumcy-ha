// HearthCycle panel for Home Assistant.
// Data comes from the integration's websocket feed (hearthcycle/subscribe); period
// days are logged with hearthcycle/set_period and hearthcycle/cycle_start, which need a
// "period"-scope API key. Only period fields ever reach this panel.
import {
  LitElement,
  html,
  css,
  svg,
  nothing,
} from "https://unpkg.com/lit@2.0.0/index.js?module";

const DOMAIN = "hearthcycle";

const FLOWS = [
  ["spotting", "Spotting"],
  ["light", "Light"],
  ["medium", "Medium"],
  ["heavy", "Heavy"],
];
const FLOW_LABEL = Object.fromEntries(FLOWS);

const PHASES = {
  menstrual: ["Period", "mdi:water"],
  follicular: ["Follicular phase", "mdi:sprout-outline"],
  ovulation: ["Ovulation", "mdi:egg-outline"],
  luteal: ["Luteal phase", "mdi:moon-waning-crescent"],
  unknown: ["Phase unknown", "mdi:help-circle-outline"],
};

const ACCOUNT_KEY = "hearthcycle.account";
const DAY_MS = 86400000;

// ------------------------------------------------------------------ dates
// HearthCycle days are calendar days: keep them as local midnight, never UTC.
const parseDay = (iso) => {
  if (!iso) return null;
  const [y, m, d] = String(iso).slice(0, 10).split("-").map(Number);
  return new Date(y, m - 1, d);
};
const isoDay = (date) =>
  `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
const addDays = (date, n) => new Date(date.getFullYear(), date.getMonth(), date.getDate() + n);
const daysBetween = (a, b) => Math.round((parseDay(b) - parseDay(a)) / DAY_MS);

class HearthCyclePanel extends LitElement {
  static get properties() {
    return {
      hass: { attribute: false },
      narrow: { type: Boolean },
      panel: { attribute: false },
      _data: { state: true },
      _error: { state: true },
      _tab: { state: true },
      _month: { state: true },
      _dialog: { state: true },
      _toast: { state: true },
      _busy: { state: true },
      _flow: { state: true },
    };
  }

  constructor() {
    super();
    this._data = null;
    this._error = "";
    this._tab = "today";
    this._month = null;
    this._dialog = null;
    this._toast = null;
    this._busy = false;
    this._flow = "medium";
    this._unsub = null;
    this._connection = null;
    try {
      this._account = localStorage.getItem(ACCOUNT_KEY) || undefined;
    } catch (_err) {
      this._account = undefined;
    }
  }

  // ---------------------------------------------------------------- lifecycle

  connectedCallback() {
    super.connectedCallback();
    this._subscribe();
    // Re-render hourly so "today" moves past midnight
    this._clock = setInterval(() => this.requestUpdate(), 3600000);
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    this._unsubscribe();
    clearInterval(this._clock);
    clearTimeout(this._toastTimer);
  }

  updated(changed) {
    if (changed.has("hass") && this.hass && this.hass.connection !== this._connection) {
      this._subscribe();
    }
  }

  async _subscribe(force = false) {
    if (!this.hass || !this.isConnected) return;
    if (!force && this._connection === this.hass.connection && this._unsub) return;
    this._unsubscribe();
    this._connection = this.hass.connection;
    const msg = { type: `${DOMAIN}/subscribe` };
    if (this._account) msg.entry_id = this._account;
    try {
      this._unsub = await this.hass.connection.subscribeMessage((snapshot) => {
        this._data = snapshot;
        this._error = "";
      }, msg);
    } catch (err) {
      this._error =
        err?.code === "unauthorized"
          ? "This HearthCycle account isn't shared with you."
          : "Couldn't load HearthCycle. Make sure the integration is set up and Home Assistant has been restarted after updating.";
      console.error("hearthcycle subscribe failed", err);
    }
  }

  _unsubscribe() {
    if (this._unsub) {
      const unsub = this._unsub;
      this._unsub = null;
      Promise.resolve(unsub()).catch(() => {});
    }
  }

  _switchAccount(entryId) {
    this._account = entryId;
    try {
      localStorage.setItem(ACCOUNT_KEY, entryId);
    } catch (_err) {
      // storage disabled: lasts until reload
    }
    this._data = null;
    this._subscribe(true);
  }

  // ----------------------------------------------------------------- helpers

  get _ov() {
    return this._data?.overview || {};
  }
  get _days() {
    return this._data?.days || {};
  }
  get _today() {
    return this._data?.today || isoDay(new Date());
  }
  get _lang() {
    return this.hass?.locale?.language || this.hass?.language || navigator.language;
  }

  _fmt(iso, opts = { month: "short", day: "numeric" }) {
    const d = parseDay(iso);
    if (!d) return "";
    try {
      return new Intl.DateTimeFormat(this._lang, opts).format(d);
    } catch (_err) {
      return d.toDateString();
    }
  }

  _relative(iso) {
    const n = daysBetween(this._today, iso);
    if (n === 0) return "today";
    if (n === 1) return "tomorrow";
    if (n === -1) return "yesterday";
    return n > 0 ? `in ${n} days` : `${-n} days ago`;
  }

  // 0 = Sunday … 6 = Saturday
  get _firstWeekday() {
    const names = ["sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday"];
    const setting = this.hass?.locale?.first_weekday;
    if (setting && names.includes(setting)) return names.indexOf(setting);
    try {
      const info = new Intl.Locale(this._lang).weekInfo || new Intl.Locale(this._lang).getWeekInfo?.();
      if (info?.firstDay) return info.firstDay % 7;
    } catch (_err) {
      // older browsers
    }
    return 0;
  }

  _inFertileWindow(iso) {
    const { fertility_window_start: s, fertility_window_end: e } = this._ov;
    if (!s || !e) return false;
    return iso >= s.slice(0, 10) && iso <= e.slice(0, 10);
  }

  _isOvulation(iso) {
    return this._ov.ovulation_date && this._ov.ovulation_date.slice(0, 10) === iso;
  }

  _isPredicted(iso) {
    return (this._data?.predicted || []).includes(iso);
  }

  get _canWrite() {
    return this._data?.can_write !== false;
  }

  // ----------------------------------------------------------------- actions

  async _send(type, data) {
    const msg = { type: `${DOMAIN}/${type}`, ...data };
    if (this._data?.entry_id) msg.entry_id = this._data.entry_id;
    return this.hass.connection.sendMessagePromise(msg);
  }

  _showToast(message, undo) {
    clearTimeout(this._toastTimer);
    this._toast = { message, undo };
    this._toastTimer = setTimeout(() => (this._toast = null), undo ? 7000 : 4500);
  }

  _errorText(err) {
    if (err?.code === "read_only")
      return "This API key is read-only. Use a 'period' key to log from here.";
    return `HearthCycle didn't accept that: ${err?.message || err}`;
  }

  // Restore a day to how it was before an edit
  async _restore(iso, prev) {
    this._toast = null;
    try {
      if (prev.start) {
        await this._send("cycle_start", {
          date: iso,
          replace_existing: true,
          ...(prev.flow ? { flow: prev.flow } : {}),
        });
      } else {
        // Clearing the period also clears a cycle start the edit added
        if (prev.period && this._days[iso]?.start) {
          await this._send("set_period", { date: iso, is_period: false });
        }
        await this._send("set_period", {
          date: iso,
          is_period: !!prev.period,
          ...(prev.period && prev.flow ? { flow: prev.flow } : {}),
        });
      }
      this._showToast("Change undone");
    } catch (err) {
      this._showToast(this._errorText(err));
    }
  }

  async _setPeriod(iso, isPeriod, flow) {
    const prev = this._days[iso] || { period: false, flow: null, start: false };
    this._busy = true;
    try {
      await this._send("set_period", {
        date: iso,
        is_period: isPeriod,
        ...(isPeriod && flow ? { flow } : {}),
      });
      const when = iso === this._today ? "Today" : this._fmt(iso);
      this._showToast(
        isPeriod ? `${when}: period, ${FLOW_LABEL[flow]?.toLowerCase() || "logged"}` : `${when}: not a period day`,
        () => this._restore(iso, prev)
      );
      return true;
    } catch (err) {
      this._showToast(this._errorText(err));
      return false;
    } finally {
      this._busy = false;
    }
  }

  async _startCycle(iso, flow, extra = {}) {
    const prev = this._days[iso] || { period: false, flow: null, start: false };
    this._busy = true;
    try {
      await this._send("cycle_start", { date: iso, ...(flow ? { flow } : {}), ...extra });
      const when = iso === this._today ? "today" : `on ${this._fmt(iso)}`;
      this._showToast(`New cycle started ${when}`, () => this._restore(iso, prev));
      this._dialog = null;
      return true;
    } catch (err) {
      if (err?.code === "conflict" && !extra.replace_existing) {
        this._dialog = {
          type: "confirm",
          title: "Replace this day's cycle data?",
          text: `${this._fmt(iso, { weekday: "long", month: "long", day: "numeric" })} already holds data that starting a cycle would replace.`,
          action: "Replace",
          run: () => this._startCycle(iso, flow, { ...extra, replace_existing: true }),
        };
      } else if (err?.code === "refused" && !extra.mark_uncertain) {
        this._dialog = {
          type: "confirm",
          title: "Very close to the last cycle",
          text: "HearthCycle thinks this is too soon after the previous cycle start. You can still start a cycle here and mark it as uncertain, so predictions weigh it less.",
          action: "Start as uncertain",
          run: () => this._startCycle(iso, flow, { ...extra, mark_uncertain: true }),
        };
      } else {
        this._showToast(this._errorText(err));
      }
      return false;
    } finally {
      this._busy = false;
    }
  }

  async _runConfirm() {
    const dialog = this._dialog;
    this._dialog = null;
    await dialog.run();
  }

  _closeDialog() {
    if (!this._busy) this._dialog = null;
  }

  _toggleMenu() {
    this.dispatchEvent(new Event("hass-toggle-menu", { bubbles: true, composed: true }));
  }

  // ------------------------------------------------------------------ render

  render() {
    return html`
      <div class="app ${this.narrow ? "narrow" : ""}">
        ${this._renderHeader()}
        <main>
          ${this._error
            ? html`<div class="card notice error"><ha-icon icon="mdi:alert-circle-outline"></ha-icon>${this._error}</div>`
            : !this._data
            ? html`<div class="loading">Loading…</div>`
            : !this._data.loaded
            ? this._renderNotLoaded()
            : html`${this._renderReadOnly()}${this._tab === "today"
                ? this._renderToday()
                : this._tab === "calendar"
                ? this._renderCalendar()
                : this._renderInsights()}
                <p class="disclaimer">
                  Estimates calculated by HearthCycle from the data entered. Not medical advice, and not a method of contraception.
                </p>`}
        </main>
        ${this._renderDialog()} ${this._renderToast()}
      </div>
    `;
  }

  _renderHeader() {
    const tabs = [
      ["today", "Today", "mdi:calendar-today"],
      ["calendar", "Calendar", "mdi:calendar-month-outline"],
      ["insights", "Insights", "mdi:chart-box-outline"],
    ];
    const accounts = this._data?.accounts || [];
    return html`
      <header>
        <div class="toolbar">
          ${this.narrow
            ? html`<button class="icon-btn" title="Menu" @click=${this._toggleMenu}>
                <ha-icon icon="mdi:menu"></ha-icon>
              </button>`
            : nothing}
          <div class="title">Cycle</div>
          ${accounts.length > 1
            ? html`<select
                class="account"
                aria-label="Account"
                @change=${(e) => this._switchAccount(e.target.value)}
              >
                ${accounts.map(
                  (a) => html`<option value=${a.entry_id} ?selected=${a.entry_id === this._data.entry_id}>${a.title}</option>`
                )}
              </select>`
            : nothing}
        </div>
        <nav class="tabs" role="tablist">
          ${tabs.map(
            ([id, label, icon]) => html`<button
              role="tab"
              aria-selected=${this._tab === id}
              class=${this._tab === id ? "active" : ""}
              @click=${() => (this._tab = id)}
            >
              <ha-icon icon=${icon}></ha-icon><span>${label}</span>
            </button>`
          )}
        </nav>
      </header>
    `;
  }

  _renderNotLoaded() {
    if (this._data?.hidden) {
      return html`<div class="empty card">
        <ha-icon icon="mdi:lock-outline"></ha-icon>
        <h2>No HearthCycle account is shared with you</h2>
        <p>An admin can add you under Settings → Devices & services → HearthCycle → Configure, on each account you should see.</p>
      </div>`;
    }
    return html`<div class="empty card">
      <ha-icon icon="mdi:puzzle-outline"></ha-icon>
      <h2>HearthCycle isn't connected</h2>
      <p>Add or repair the HearthCycle integration under Settings → Devices & services, then come back here.</p>
    </div>`;
  }

  _renderReadOnly() {
    if (this._canWrite) return nothing;
    return html`<div class="card notice info">
      <ha-icon icon="mdi:lock-outline"></ha-icon>
      <div>
        <strong>Viewing only.</strong> This API key is read-only, so period days can't be logged from here.
        In HearthCycle, generate a key with the <em>period</em> scope (Settings → API key), then open
        <a href="/config/integrations/integration/hearthcycle">the HearthCycle integration</a> → ⋮ → Reconfigure and paste it.
      </div>
    </div>`;
  }

  // ------------------------------------------------------------------- today

  _renderToday() {
    const ov = this._ov;
    const phase = PHASES[ov.current_phase] || PHASES.unknown;
    const next = ov.next_period_start;
    const fertility = ov.current_fertility;
    const notices = [];
    if (ov.cycle_data_stale)
      notices.push("Your cycle is running longer than usual, so HearthCycle is holding back predictions until a new period is logged.");
    if (ov.pregnancy_paused) notices.push("Predictions are paused for pregnancy.");

    return html`
      <div class="today-grid">
        <div class="card hero">
          ${this._renderRing()}
          <div class="hero-text">
            <div class="phase"><ha-icon icon=${phase[1]}></ha-icon>${phase[0]}</div>
            <dl class="facts">
              <div>
                <dt>Next period</dt>
                <dd>
                  ${next
                    ? html`${this._fmt(next, { weekday: "short", month: "short", day: "numeric" })}
                        <span class="muted">· ${this._relative(next)}</span>`
                    : html`<span class="muted">Not enough history yet</span>`}
                </dd>
              </div>
              <div>
                <dt>Fertile window</dt>
                <dd>
                  ${ov.fertility_window_start && ov.fertility_window_end
                    ? html`${this._fmt(ov.fertility_window_start)} – ${this._fmt(ov.fertility_window_end)}
                        ${fertility === "fertile"
                          ? html`<span class="chip fertile">Today is in this window</span>`
                          : nothing}`
                    : html`<span class="muted">Not estimated</span>`}
                </dd>
              </div>
              <div>
                <dt>Ovulation</dt>
                <dd>
                  ${ov.ovulation_date
                    ? html`${this._fmt(ov.ovulation_date)}
                        <span class="muted">· ${ov.ovulation_confirmed ? "confirmed by temperature" : "estimated"}</span>`
                    : html`<span class="muted">Not estimated</span>`}
                </dd>
              </div>
            </dl>
          </div>
        </div>
        ${notices.map(
          (n) => html`<div class="card notice"><ha-icon icon="mdi:information-outline"></ha-icon>${n}</div>`
        )}
        ${this._canWrite ? this._renderLogToday() : nothing}
      </div>
    `;
  }

  // Cycle progress ring: period days, fertile window and today's position
  _renderRing() {
    const ov = this._ov;
    const day = ov.current_cycle_day || 0;
    const avg = Math.round(ov.average_cycle_length || ov.median_cycle_length || 28);
    const total = Math.max(avg, day, 1);
    const R = 52;
    const C = 2 * Math.PI * R;
    const arc = (from, to, cls) => {
      // days are 1-based; an arc covers [from-1, to] of total
      const start = Math.max(0, from - 1) / total;
      const len = Math.max(0, Math.min(to, total) - Math.max(0, from - 1)) / total;
      if (len <= 0) return nothing;
      return svg`<circle class=${cls} r=${R} cx="60" cy="60"
        stroke-dasharray="${len * C} ${C}" stroke-dashoffset=${-start * C}></circle>`;
    };

    const start = ov.last_period_start;
    let periodLen = 0;
    if (start) {
      let d = parseDay(start);
      while (this._days[isoDay(d)]?.period) {
        periodLen += 1;
        d = addDays(d, 1);
      }
    }
    if (!periodLen) periodLen = Math.round(ov.average_period_length || 0);

    let fertile = null;
    if (start && ov.fertility_window_start && ov.fertility_window_end) {
      const a = daysBetween(start, ov.fertility_window_start) + 1;
      const b = daysBetween(start, ov.fertility_window_end) + 1;
      if (a >= 1 && a <= total) fertile = [a, b];
    }

    const angle = ((Math.min(day, total) - 0.5) / total) * 2 * Math.PI - Math.PI / 2;
    const mx = 60 + R * Math.cos(angle);
    const my = 60 + R * Math.sin(angle);

    return html`<div class="ring" role="img" aria-label=${day ? `Cycle day ${day} of about ${avg}` : "No cycle logged"}>
      <svg viewBox="0 0 120 120">
        <g transform="rotate(-90 60 60)">
          <circle class="track" r=${R} cx="60" cy="60"></circle>
          ${periodLen ? arc(1, periodLen, "seg period") : nothing}
          ${fertile ? arc(fertile[0], fertile[1], "seg fertile") : nothing}
        </g>
        ${day ? svg`<circle class="marker" r="7" cx=${mx} cy=${my}></circle>` : nothing}
      </svg>
      <div class="ring-label">
        ${day
          ? html`<span class="small">Day</span><span class="big">${day}</span><span class="small">of ~${avg}</span>`
          : html`<span class="small">No cycle</span>`}
      </div>
    </div>`;
  }

  _renderLogToday() {
    const today = this._today;
    const entry = this._days[today];
    const yesterday = this._days[isoDay(addDays(parseDay(today), -1))];
    const disabled = this._busy || !this._canWrite;

    if (entry?.period) {
      return html`<div class="card log">
        <div class="log-head">
          <ha-icon icon="mdi:water"></ha-icon>
          <div>
            <h3>${entry.start ? "Period started today" : "Period day"}</h3>
            <p class="muted">How heavy is the flow today?</p>
          </div>
        </div>
        ${this._renderFlowPicker(entry.flow, (f) => this._setPeriod(today, true, f), disabled)}
        <div class="log-foot">
          <button class="btn text" ?disabled=${disabled} @click=${() => this._setPeriod(today, false)}>
            Not a period day
          </button>
        </div>
      </div>`;
    }

    // Continuing a period from yesterday is a period day, not a new cycle.
    const continuing = !!yesterday?.period;
    return html`<div class="card log">
      <div class="log-head">
        <ha-icon icon="mdi:calendar-plus"></ha-icon>
        <div>
          <h3>${continuing ? "Still on your period?" : "Did your period start?"}</h3>
          <p class="muted">Pick the flow, then log it.</p>
        </div>
      </div>
      ${this._renderFlowPicker(this._flow, (f) => (this._flow = f), disabled)}
      <div class="log-foot">
        ${continuing
          ? html`<button class="btn text" ?disabled=${disabled} @click=${() => this._startCycle(today, this._flow)}>
                New cycle instead
              </button>
              <button class="btn primary" ?disabled=${disabled} @click=${() => this._setPeriod(today, true, this._flow)}>
                <ha-icon icon="mdi:water"></ha-icon><span>Log period day</span>
              </button>`
          : html`<button class="btn primary" ?disabled=${disabled} @click=${() => this._startCycle(today, this._flow)}>
              <ha-icon icon="mdi:water"></ha-icon><span>Period started today</span>
            </button>`}
      </div>
    </div>`;
  }

  _renderFlowPicker(selected, onPick, disabled) {
    return html`<div class="segmented flow" role="radiogroup" aria-label="Flow">
      ${FLOWS.map(
        ([id, label]) => html`<button
          role="radio"
          aria-checked=${selected === id ? "true" : "false"}
          class="${selected === id ? "selected" : ""} f-${id}"
          ?disabled=${disabled}
          @click=${() => onPick(id)}
        >
          <i class="drop"></i>${label}
        </button>`
      )}
    </div>`;
  }

  // ---------------------------------------------------------------- calendar

  get _shownMonth() {
    if (this._month) return this._month;
    const t = parseDay(this._today);
    return new Date(t.getFullYear(), t.getMonth(), 1);
  }

  _moveMonth(delta) {
    const m = this._shownMonth;
    this._month = new Date(m.getFullYear(), m.getMonth() + delta, 1);
  }

  _renderCalendar() {
    const month = this._shownMonth;
    const first = this._firstWeekday;
    const lead = (month.getDay() - first + 7) % 7;
    const gridStart = addDays(month, -lead);
    const daysInMonth = new Date(month.getFullYear(), month.getMonth() + 1, 0).getDate();
    const weeks = Math.ceil((lead + daysInMonth) / 7);
    const today = this._today;
    const weekdayFmt = new Intl.DateTimeFormat(this._lang, { weekday: "narrow" });
    const headers = Array.from({ length: 7 }, (_, i) => weekdayFmt.format(addDays(gridStart, i)));
    const thisMonth = this._month === null || isoDay(month).slice(0, 7) === today.slice(0, 7);

    const cells = [];
    for (let i = 0; i < weeks * 7; i++) {
      const d = addDays(gridStart, i);
      const iso = isoDay(d);
      const entry = this._days[iso];
      const outside = d.getMonth() !== month.getMonth();
      const future = iso > today;
      const classes = ["cal-day"];
      if (outside) classes.push("outside");
      if (iso === today) classes.push("today");
      if (entry?.period) classes.push("period", `f-${entry.flow || "medium"}`);
      else if (this._isPredicted(iso)) classes.push("predicted");
      if (this._inFertileWindow(iso)) classes.push("fertile");
      const label = [
        this._fmt(iso, { weekday: "long", month: "long", day: "numeric" }),
        entry?.period ? `period${entry.flow ? `, ${entry.flow} flow` : ""}` : "",
        entry?.start ? "cycle start" : "",
        !entry?.period && this._isPredicted(iso) ? "predicted period" : "",
        this._inFertileWindow(iso) ? "estimated fertile window" : "",
        this._isOvulation(iso) ? "estimated ovulation" : "",
      ]
        .filter(Boolean)
        .join(", ");
      cells.push(html`<button
        class=${classes.join(" ")}
        aria-label=${label}
        ?disabled=${future}
        @click=${() => (this._dialog = { type: "day", date: iso })}
      >
        <span class="num">${d.getDate()}</span>
        ${entry?.start ? html`<i class="start" title="Cycle start"></i>` : nothing}
        ${this._isOvulation(iso) ? html`<ha-icon class="ovu" icon="mdi:egg-outline"></ha-icon>` : nothing}
      </button>`);
    }

    return html`<div class="card calendar">
        <div class="cal-head">
          <button class="icon-btn" title="Previous month" @click=${() => this._moveMonth(-1)}>
            <ha-icon icon="mdi:chevron-left"></ha-icon>
          </button>
          <h2>${new Intl.DateTimeFormat(this._lang, { month: "long", year: "numeric" }).format(month)}</h2>
          <button class="icon-btn" title="Next month" @click=${() => this._moveMonth(1)}>
            <ha-icon icon="mdi:chevron-right"></ha-icon>
          </button>
          ${thisMonth ? nothing : html`<button class="btn small" @click=${() => (this._month = null)}>Today</button>`}
        </div>
        <div class="grid weekdays">${headers.map((h) => html`<span>${h}</span>`)}</div>
        <div class="grid">${cells}</div>
      </div>
      <div class="legend">
        <span><i class="sw period"></i>Period</span>
        <span><i class="sw predicted"></i>Predicted period</span>
        <span><i class="sw fertile"></i>Estimated fertile window</span>
        <span><ha-icon icon="mdi:egg-outline"></ha-icon>Ovulation (est.)</span>
        <span><i class="sw start"></i>Cycle start</span>
      </div>
      <p class="hint muted">${this._canWrite ? "Tap a day to log or change it." : "Tap a day to see it."}</p>`;
  }

  _renderDayDialog() {
    const iso = this._dialog.date;
    const entry = this._days[iso] || { period: false, flow: null, start: false };
    const disabled = this._busy || !this._canWrite;
    const facts = [];
    if (entry.start) facts.push(["mdi:flag-outline", entry.uncertain ? "Cycle start (uncertain)" : "Cycle start"]);
    if (!entry.period && this._isPredicted(iso)) facts.push(["mdi:water-outline", "Predicted period"]);
    if (this._inFertileWindow(iso)) facts.push(["mdi:leaf", "Estimated fertile window"]);
    if (this._isOvulation(iso))
      facts.push(["mdi:egg-outline", this._ov.ovulation_confirmed ? "Ovulation (confirmed)" : "Ovulation (estimated)"]);

    return html`${this._dialogHeader(this._fmt(iso, { weekday: "long", month: "long", day: "numeric" }))}
      <div class="dialog-body">
        ${facts.length
          ? html`<ul class="facts-list">
              ${facts.map(([icon, text]) => html`<li><ha-icon icon=${icon}></ha-icon>${text}</li>`)}
            </ul>`
          : nothing}
        <div class="field-label">Period</div>
        <div class="segmented flow" role="radiogroup" aria-label="Period and flow">
          <button
            role="radio"
            aria-checked=${!entry.period ? "true" : "false"}
            class=${!entry.period ? "selected" : ""}
            ?disabled=${disabled}
            @click=${() => entry.period && this._setPeriod(iso, false)}
          >
            None
          </button>
          ${FLOWS.map(
            ([id, label]) => html`<button
              role="radio"
              aria-checked=${entry.period && entry.flow === id ? "true" : "false"}
              class="${entry.period && entry.flow === id ? "selected" : ""} f-${id}"
              ?disabled=${disabled}
              @click=${() => this._setPeriod(iso, true, id)}
            >
              <i class="drop"></i>${label}
            </button>`
          )}
        </div>
        ${entry.period && !entry.flow
          ? html`<p class="muted small-text">Logged as a period day with no flow recorded.</p>`
          : nothing}
      </div>
      <div class="dialog-foot">
        ${entry.start
          ? html`<span class="muted small-text">This day starts a cycle.</span>`
          : html`<button
              class="btn"
              ?disabled=${disabled}
              @click=${() => this._startCycle(iso, entry.flow || (entry.period ? undefined : "medium"))}
            >
              <ha-icon icon="mdi:flag-outline"></ha-icon><span>Start a cycle on this day</span>
            </button>`}
        <button class="btn text" @click=${() => this._closeDialog()}>Done</button>
      </div>`;
  }

  // ---------------------------------------------------------------- insights

  _renderInsights() {
    const ov = this._ov;
    const s = this._data.summary || {};
    const cycles = this._data.cycles || [];
    const avg = ov.average_cycle_length ?? s.average_length;
    const shortest = ov.min_cycle_length ?? s.shortest;
    const longest = ov.max_cycle_length ?? s.longest;
    const period = ov.average_period_length ?? s.average_period;
    const count = ov.completed_cycle_count ?? s.completed;
    const round = (v) => (v == null ? "–" : Math.round(v * 10) / 10);

    const tiles = [
      ["Average cycle", avg != null ? `${round(avg)} days` : "–", ov.median_cycle_length ? `median ${round(ov.median_cycle_length)}` : ""],
      ["Range", shortest != null && longest != null ? `${shortest}–${longest} days` : "–", shortest != null && longest != null ? `varies by ${longest - shortest}` : ""],
      ["Average period", period != null ? `${round(period)} days` : "–", ov.last_period_length ? `last: ${ov.last_period_length}` : ""],
      ["Cycles tracked", count ?? "–", ov.luteal_phase ? `luteal phase ${ov.luteal_phase} d${ov.luteal_phase_personalised ? "" : " (default)"}` : ""],
    ];

    const maxLen = Math.max(35, ...cycles.map((c) => c.length || daysBetween(c.start, this._today) + 1));
    return html`
      <div class="tiles">
        ${tiles.map(
          ([label, value, sub]) => html`<div class="card tile">
            <div class="tile-label">${label}</div>
            <div class="tile-value">${value}</div>
            ${sub ? html`<div class="tile-sub muted">${sub}</div>` : nothing}
          </div>`
        )}
      </div>
      <div class="card section">
        <h3>Recent cycles</h3>
        ${cycles.length
          ? html`<div class="cycles">
              ${cycles.map((c) => {
                const len = c.length || daysBetween(c.start, this._today) + 1;
                const pct = (len / maxLen) * 100;
                const per = c.period_length ? (c.period_length / len) * 100 : 0;
                return html`<div class="cycle-row">
                  <div class="cycle-date">${this._fmt(c.start, { month: "short", day: "numeric", year: "2-digit" })}</div>
                  <div class="cycle-bar ${c.current ? "current" : ""}" style="width:${pct}%">
                    <i class="per" style="width:${per}%"></i>
                  </div>
                  <div class="cycle-len">${c.current ? html`<span class="muted">day ${len}</span>` : html`${len} d`}</div>
                </div>`;
              })}
            </div>
            ${avg ? html`<p class="muted small-text">Bars run from each period's first day; the coloured part is the period.</p>` : nothing}`
          : html`<p class="muted">No cycles logged in the last two years.</p>`}
      </div>
    `;
  }

  // ----------------------------------------------------------------- dialogs

  _renderDialog() {
    const d = this._dialog;
    if (!d) return nothing;
    const body = d.type === "day" ? this._renderDayDialog() : this._renderConfirm();
    return html`<div class="scrim" @click=${(e) => e.target === e.currentTarget && this._closeDialog()}>
      <div class="dialog dialog-${d.type}" role="dialog" aria-modal="true">${body}</div>
    </div>`;
  }

  _dialogHeader(title) {
    return html`<div class="dialog-head">
      <h2>${title}</h2>
      <button class="icon-btn" title="Close" @click=${() => this._closeDialog()}><ha-icon icon="mdi:close"></ha-icon></button>
    </div>`;
  }

  _renderConfirm() {
    const d = this._dialog;
    return html`${this._dialogHeader(d.title)}
      <div class="dialog-body"><p>${d.text}</p></div>
      <div class="dialog-foot">
        <button class="btn text" @click=${() => this._closeDialog()}>Cancel</button>
        <button class="btn primary" @click=${() => this._runConfirm()}>${d.action}</button>
      </div>`;
  }

  _renderToast() {
    if (!this._toast) return nothing;
    return html`<div class="toast" role="status">
      <span>${this._toast.message}</span>
      ${this._toast.undo ? html`<button class="btn text inverse" @click=${() => this._toast.undo()}>Undo</button>` : nothing}
    </div>`;
  }

  // ------------------------------------------------------------------ styles

  static get styles() {
    return css`
      :host {
        display: block;
        min-height: 100vh;
        background: var(--primary-background-color);
        color: var(--primary-text-color);
        font-family: var(--ha-font-family-body, var(--paper-font-body1_-_font-family, Roboto, sans-serif));
        --ov-radius: var(--ha-card-border-radius, 12px);
        --ov-period: #d81b60;
        --ov-fertile: #26a69a;
        --ov-muted: var(--secondary-text-color, #727272);
        --ov-surface: var(--card-background-color, var(--ha-card-background, #fff));
        --ov-border: var(--divider-color, rgba(0, 0, 0, 0.12));
        --ov-text: var(--primary-text-color, #212121);
      }
      * {
        box-sizing: border-box;
      }
      ha-icon {
        --mdc-icon-size: 20px;
        flex: none;
      }
      a {
        color: var(--primary-color);
      }

      header {
        position: sticky;
        top: 0;
        z-index: 2;
        background: var(--app-header-background-color, var(--primary-color));
        color: var(--app-header-text-color, var(--text-primary-color, #fff));
        box-shadow: var(--ha-card-box-shadow, 0 1px 3px rgba(0, 0, 0, 0.2));
      }
      .toolbar {
        display: flex;
        align-items: center;
        gap: 8px;
        height: 56px;
        padding: 0 16px;
        max-width: 1100px;
        margin: 0 auto;
      }
      .title {
        flex: 1;
        font-size: 20px;
        font-weight: 400;
      }
      header .icon-btn {
        color: inherit;
      }
      select.account {
        background: rgba(255, 255, 255, 0.18);
        color: inherit;
        border: none;
        border-radius: 16px;
        padding: 6px 10px;
        font: inherit;
        font-size: 14px;
      }
      select.account option {
        color: initial;
      }
      .tabs {
        display: flex;
        gap: 4px;
        padding: 0 8px;
        max-width: 1100px;
        margin: 0 auto;
        overflow-x: auto;
      }
      .tabs button {
        all: unset;
        cursor: pointer;
        display: flex;
        align-items: center;
        gap: 6px;
        padding: 10px 14px 12px;
        opacity: 0.72;
        border-bottom: 3px solid transparent;
        font-size: 14px;
        font-weight: 500;
        letter-spacing: 0.02em;
        white-space: nowrap;
      }
      .tabs button.active {
        opacity: 1;
        border-bottom-color: currentColor;
      }
      .tabs button:focus-visible {
        outline: 2px solid currentColor;
        outline-offset: -4px;
      }

      main {
        max-width: 1100px;
        margin: 0 auto;
        padding: 16px 16px 96px;
        display: grid;
        gap: 16px;
        align-content: start;
      }
      .narrow main {
        padding: 12px 8px 96px;
      }

      .card {
        background: var(--ov-surface);
        border-radius: var(--ov-radius);
        border: 1px solid var(--ha-card-border-color, var(--ov-border));
        box-shadow: var(--ha-card-box-shadow, none);
      }
      .muted {
        color: var(--ov-muted);
      }
      .small-text {
        font-size: 13px;
      }
      .loading {
        padding: 48px;
        text-align: center;
        color: var(--ov-muted);
      }
      .notice {
        display: flex;
        gap: 12px;
        align-items: flex-start;
        padding: 14px 16px;
        line-height: 1.45;
      }
      .notice.error {
        color: var(--error-color, #db4437);
      }
      .notice.info ha-icon {
        color: var(--primary-color);
      }
      .empty {
        text-align: center;
        padding: 40px 24px;
      }
      .empty ha-icon {
        --mdc-icon-size: 48px;
        color: var(--ov-muted);
      }
      .empty h2 {
        margin: 12px 0 4px;
        font-weight: 500;
      }
      .empty p {
        color: var(--ov-muted);
        margin: 4px 0 0;
      }
      .disclaimer {
        margin: 4px;
        font-size: 12px;
        color: var(--ov-muted);
        text-align: center;
      }

      /* Buttons */
      .btn {
        all: unset;
        box-sizing: border-box;
        cursor: pointer;
        display: inline-flex;
        align-items: center;
        justify-content: center;
        gap: 6px;
        min-height: 36px;
        padding: 0 14px;
        border-radius: 18px;
        font-size: 14px;
        font-weight: 500;
        color: var(--primary-color);
        border: 1px solid var(--ov-border);
        white-space: nowrap;
        transition: background 0.15s;
      }
      .btn.small {
        min-height: 30px;
        padding: 0 12px;
        font-size: 13px;
      }
      .btn:hover {
        background: rgba(var(--rgb-primary-color, 3, 169, 244), 0.08);
      }
      .btn[disabled] {
        opacity: 0.45;
        pointer-events: none;
      }
      .btn:focus-visible,
      .icon-btn:focus-visible {
        outline: 2px solid var(--primary-color);
        outline-offset: 2px;
      }
      .btn.primary {
        background: var(--ov-period);
        color: #fff;
        border-color: transparent;
      }
      .btn.primary:hover {
        filter: brightness(1.08);
      }
      .btn.text {
        border-color: transparent;
      }
      .btn.inverse {
        color: var(--accent-color, #ff9800);
      }
      .icon-btn {
        all: unset;
        cursor: pointer;
        display: inline-flex;
        align-items: center;
        justify-content: center;
        width: 40px;
        height: 40px;
        border-radius: 50%;
        color: var(--ov-muted);
      }
      .icon-btn:hover {
        background: rgba(127, 127, 127, 0.12);
      }

      /* Today */
      .today-grid {
        display: grid;
        gap: 16px;
      }
      .hero {
        display: flex;
        align-items: center;
        gap: 28px;
        padding: 24px;
      }
      .narrow .hero {
        flex-direction: column;
        gap: 16px;
        padding: 20px 16px;
      }
      .ring {
        position: relative;
        width: 200px;
        height: 200px;
        flex: none;
      }
      .ring svg {
        width: 100%;
        height: 100%;
        overflow: visible;
      }
      .ring circle {
        fill: none;
        stroke-width: 11;
      }
      .ring .track {
        stroke: rgba(127, 127, 127, 0.14);
      }
      .ring .seg {
        stroke-linecap: butt;
      }
      .ring .seg.period {
        stroke: var(--ov-period);
      }
      .ring .seg.fertile {
        stroke: var(--ov-fertile);
      }
      .ring .marker {
        fill: var(--ov-surface);
        stroke: var(--ov-text);
        stroke-width: 3;
      }
      .ring-label {
        position: absolute;
        inset: 0;
        display: flex;
        flex-direction: column;
        align-items: center;
        justify-content: center;
      }
      .ring-label .big {
        font-size: 48px;
        font-weight: 500;
        line-height: 1.05;
      }
      .ring-label .small {
        font-size: 14px;
        color: var(--ov-muted);
      }
      .hero-text {
        flex: 1;
        min-width: 0;
        width: 100%;
      }
      .phase {
        display: flex;
        align-items: center;
        gap: 8px;
        font-size: 22px;
        font-weight: 500;
        margin-bottom: 14px;
      }
      .phase ha-icon {
        --mdc-icon-size: 26px;
        color: var(--ov-period);
      }
      .facts {
        display: grid;
        gap: 12px;
        margin: 0;
      }
      .facts dt {
        font-size: 12px;
        text-transform: uppercase;
        letter-spacing: 0.06em;
        color: var(--ov-muted);
        margin-bottom: 2px;
      }
      .facts dd {
        margin: 0;
        font-size: 16px;
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        gap: 4px 8px;
      }
      .chip {
        font-size: 12px;
        font-weight: 500;
        padding: 3px 9px;
        border-radius: 12px;
      }
      .chip.fertile {
        background: color-mix(in srgb, var(--ov-fertile) 16%, transparent);
        color: var(--ov-fertile);
      }

      .log {
        padding: 18px 20px;
        display: grid;
        gap: 14px;
      }
      .log-head {
        display: flex;
        gap: 14px;
        align-items: center;
      }
      .log-head ha-icon {
        --mdc-icon-size: 28px;
        color: var(--ov-period);
      }
      .log-head h3 {
        margin: 0;
        font-size: 17px;
        font-weight: 500;
      }
      .log-head p {
        margin: 2px 0 0;
        font-size: 14px;
      }
      .log-foot {
        display: flex;
        justify-content: flex-end;
        gap: 8px;
        flex-wrap: wrap;
      }

      .segmented {
        display: flex;
        flex-wrap: wrap;
        gap: 8px;
      }
      .segmented button {
        all: unset;
        cursor: pointer;
        display: inline-flex;
        align-items: center;
        gap: 7px;
        padding: 8px 14px;
        border-radius: 18px;
        border: 1px solid var(--ov-border);
        font-size: 14px;
        font-weight: 500;
      }
      .segmented button[disabled] {
        opacity: 0.45;
        cursor: default;
      }
      .segmented button.selected {
        background: color-mix(in srgb, var(--ov-period) 14%, transparent);
        border-color: var(--ov-period);
        color: var(--ov-period);
      }
      .segmented button:focus-visible {
        outline: 2px solid var(--primary-color);
        outline-offset: 1px;
      }
      .drop {
        width: 10px;
        height: 10px;
        border-radius: 50% 50% 50% 0;
        transform: rotate(-45deg);
        background: var(--ov-period);
      }
      .f-spotting .drop {
        background: transparent;
        border: 1.5px solid var(--ov-period);
        width: 7px;
        height: 7px;
      }
      .f-light .drop {
        opacity: 0.45;
      }
      .f-medium .drop {
        opacity: 0.75;
      }

      /* Calendar */
      .calendar {
        padding: 12px 12px 16px;
      }
      .cal-head {
        display: flex;
        align-items: center;
        gap: 4px;
        margin-bottom: 8px;
      }
      .cal-head h2 {
        flex: 1;
        text-align: center;
        margin: 0;
        font-size: 18px;
        font-weight: 500;
      }
      .grid {
        display: grid;
        grid-template-columns: repeat(7, 1fr);
        gap: 4px;
      }
      .weekdays span {
        text-align: center;
        font-size: 12px;
        color: var(--ov-muted);
        padding: 4px 0;
      }
      .cal-day {
        all: unset;
        position: relative;
        cursor: pointer;
        aspect-ratio: 1;
        max-height: 72px;
        display: flex;
        align-items: center;
        justify-content: center;
        border-radius: 50%;
        font-size: 15px;
        margin: auto;
        width: 100%;
        max-width: 56px;
      }
      .cal-day:hover {
        background: rgba(127, 127, 127, 0.1);
      }
      .cal-day:focus-visible {
        outline: 2px solid var(--primary-color);
      }
      .cal-day[disabled] {
        cursor: default;
        opacity: 0.55;
      }
      .cal-day.outside .num {
        opacity: 0.4;
      }
      .cal-day.fertile {
        background: color-mix(in srgb, var(--ov-fertile) 18%, transparent);
      }
      .cal-day.predicted {
        outline: 2px dashed color-mix(in srgb, var(--ov-period) 70%, transparent);
        outline-offset: -3px;
      }
      .cal-day.period {
        background: var(--ov-period);
        color: #fff;
      }
      .cal-day.period.f-spotting {
        background: transparent;
        color: inherit;
        outline: 2px solid var(--ov-period);
        outline-offset: -3px;
      }
      .cal-day.period.f-light {
        background: color-mix(in srgb, var(--ov-period) 45%, transparent);
        color: inherit;
      }
      .cal-day.period.f-medium {
        background: color-mix(in srgb, var(--ov-period) 75%, transparent);
      }
      .cal-day.today .num {
        font-weight: 700;
        text-decoration: underline;
        text-underline-offset: 4px;
      }
      .cal-day.today:not(.period) {
        box-shadow: inset 0 0 0 2px var(--ov-text);
      }
      .cal-day .start {
        position: absolute;
        top: 4px;
        right: 4px;
        width: 8px;
        height: 8px;
        border-radius: 50%;
        background: var(--ov-text);
        border: 2px solid var(--ov-surface);
      }
      .cal-day .ovu {
        position: absolute;
        bottom: 0;
        --mdc-icon-size: 14px;
        color: var(--ov-fertile);
      }
      .legend {
        display: flex;
        flex-wrap: wrap;
        gap: 6px 16px;
        margin: 0 4px;
        font-size: 12px;
        color: var(--ov-muted);
      }
      .legend span {
        display: inline-flex;
        align-items: center;
        gap: 6px;
      }
      .legend ha-icon {
        --mdc-icon-size: 14px;
        color: var(--ov-fertile);
      }
      .sw {
        display: inline-block;
        width: 12px;
        height: 12px;
        border-radius: 50%;
      }
      .sw.period {
        background: var(--ov-period);
      }
      .sw.predicted {
        outline: 2px dashed var(--ov-period);
        outline-offset: -2px;
      }
      .sw.fertile {
        background: color-mix(in srgb, var(--ov-fertile) 35%, transparent);
      }
      .sw.start {
        width: 8px;
        height: 8px;
        background: var(--ov-text);
      }
      .hint {
        margin: -8px 4px 0;
        font-size: 13px;
      }

      /* Insights */
      .tiles {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(160px, 1fr));
        gap: 12px;
      }
      .tile {
        padding: 14px 16px;
      }
      .tile-label {
        font-size: 12px;
        text-transform: uppercase;
        letter-spacing: 0.06em;
        color: var(--ov-muted);
      }
      .tile-value {
        font-size: 24px;
        font-weight: 500;
        margin-top: 4px;
      }
      .tile-sub {
        font-size: 13px;
        margin-top: 2px;
      }
      .section {
        padding: 16px 18px;
      }
      .section h3 {
        margin: 0 0 14px;
        font-size: 17px;
        font-weight: 500;
      }
      .cycles {
        display: grid;
        gap: 8px;
      }
      .cycle-row {
        display: grid;
        grid-template-columns: 84px 1fr 56px;
        align-items: center;
        gap: 10px;
        font-size: 14px;
      }
      .cycle-date {
        color: var(--ov-muted);
        font-variant-numeric: tabular-nums;
      }
      .cycle-row > .cycle-bar {
        height: 14px;
        border-radius: 7px;
        background: rgba(127, 127, 127, 0.18);
        overflow: hidden;
        justify-self: start;
        min-width: 14px;
      }
      .cycle-bar.current {
        background: repeating-linear-gradient(
          -45deg,
          rgba(127, 127, 127, 0.18) 0 6px,
          rgba(127, 127, 127, 0.08) 6px 12px
        );
      }
      .cycle-bar .per {
        display: block;
        height: 100%;
        background: var(--ov-period);
      }
      .cycle-len {
        text-align: right;
        font-variant-numeric: tabular-nums;
      }

      /* Dialogs */
      .scrim {
        position: fixed;
        inset: 0;
        z-index: 10;
        background: rgba(0, 0, 0, 0.45);
        display: flex;
        align-items: center;
        justify-content: center;
        padding: 16px;
      }
      .dialog {
        background: var(--ov-surface);
        color: var(--primary-text-color);
        border-radius: 16px;
        width: min(520px, 100%);
        max-height: calc(100vh - 32px);
        display: flex;
        flex-direction: column;
        box-shadow: 0 12px 40px rgba(0, 0, 0, 0.35);
      }
      .dialog.dialog-confirm {
        width: min(420px, 100%);
      }
      .narrow .scrim {
        padding: 0;
        align-items: flex-end;
      }
      .narrow .dialog {
        max-height: 92vh;
        border-radius: 16px 16px 0 0;
      }
      .dialog-head {
        display: flex;
        align-items: center;
        gap: 8px;
        padding: 16px 12px 8px 24px;
      }
      .dialog-head h2 {
        flex: 1;
        margin: 0;
        font-size: 20px;
        font-weight: 500;
      }
      .dialog-body {
        padding: 8px 24px 16px;
        overflow-y: auto;
      }
      .dialog-body p {
        margin: 0 0 8px;
        line-height: 1.5;
      }
      .dialog-foot {
        display: flex;
        align-items: center;
        flex-wrap: wrap;
        gap: 8px;
        padding: 12px 16px 16px;
        border-top: 1px solid var(--ov-border);
      }
      .dialog-foot .btn:last-child {
        margin-left: auto;
      }
      .facts-list {
        list-style: none;
        margin: 0 0 16px;
        padding: 0;
        display: grid;
        gap: 8px;
      }
      .facts-list li {
        display: flex;
        gap: 10px;
        align-items: center;
      }
      .facts-list ha-icon {
        color: var(--ov-muted);
      }
      .field-label {
        font-size: 12px;
        text-transform: uppercase;
        letter-spacing: 0.06em;
        color: var(--ov-muted);
        margin-bottom: 8px;
      }

      .toast {
        position: fixed;
        left: 50%;
        bottom: 24px;
        transform: translateX(-50%);
        z-index: 20;
        display: flex;
        align-items: center;
        gap: 12px;
        max-width: calc(100vw - 32px);
        padding: 8px 8px 8px 16px;
        min-height: 48px;
        border-radius: 8px;
        background: #323232;
        color: #fff;
        box-shadow: 0 6px 20px rgba(0, 0, 0, 0.3);
        animation: rise 0.2s ease-out;
      }
      @keyframes rise {
        from {
          opacity: 0;
          transform: translate(-50%, 12px);
        }
      }
      @media (prefers-reduced-motion: reduce) {
        .toast {
          animation: none;
        }
      }
    `;
  }
}

if (!customElements.get("hearthcycle-panel")) {
  customElements.define("hearthcycle-panel", HearthCyclePanel);
}
