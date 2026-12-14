// HearthCycle panel for Home Assistant.
// Data comes from the integration's websocket feed (hearthcycle/subscribe): the
// overview, period days, HearthCycle's forecast and cycle list, settings and
// pregnancy status. A day's other fields (mood, symptoms, notes…) are read only
// when that day is opened (hearthcycle/day). Period days need a "period"-scope
// key; the rest of the day editor and pregnancy mode need a "log" key.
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

const MOODS = [
  [1, "😞", "Very low"],
  [2, "😕", "Low"],
  [3, "😐", "Okay"],
  [4, "🙂", "Good"],
  [5, "😊", "Great"],
];
const MUCUS = [
  ["dry", "Dry"],
  ["moist", "Moist"],
  ["creamy", "Creamy"],
  ["eggwhite", "Egg white"],
];
const SEX = [
  ["protected", "Protected"],
  ["unprotected", "Unprotected"],
];
const TESTS = [
  ["negative", "Negative"],
  ["positive", "Positive"],
];
const FACTORS = [
  ["stress", "Stress"],
  ["illness", "Illness"],
  ["travel", "Travel"],
  ["sleep_disruption", "Poor sleep"],
  ["medication_change", "Medication change"],
];
// The day fields the editor can change besides the period (log scope)
const EDIT_FIELDS = [
  "mood",
  "symptom_ids",
  "bbt",
  "cervical_mucus",
  "sex_activity",
  "pregnancy_test",
  "cycle_factor_keys",
  "notes",
];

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
      _day: { state: true },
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
    this._day = null;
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
    const own = this._data?.settings?.week_starts_on;
    if (own && names.includes(own)) return names.indexOf(own);
    try {
      const info = new Intl.Locale(this._lang).weekInfo || new Intl.Locale(this._lang).getWeekInfo?.();
      if (info?.firstDay) return info.firstDay % 7;
    } catch (_err) {
      // older browsers
    }
    return 0;
  }

  // HearthCycle's own forecast for a day (GET /predictions), or null outside it
  _marks(iso) {
    const f = this._data?.forecast;
    if (!f?.from || !f?.to || iso < f.from || iso > f.to) return null;
    return f.marks?.[iso] || [];
  }

  _inFertileWindow(iso) {
    const marks = this._marks(iso);
    if (marks) return marks.includes("fertile") || marks.includes("peak");
    const { fertility_window_start: s, fertility_window_end: e } = this._ov;
    if (!s || !e) return false;
    return iso >= s.slice(0, 10) && iso <= e.slice(0, 10);
  }

  _isOvulation(iso) {
    const marks = this._marks(iso);
    if (marks) return marks.includes("ovulation") || marks.includes("ovulation_tentative");
    return this._ov.ovulation_date && this._ov.ovulation_date.slice(0, 10) === iso;
  }

  _isPredicted(iso) {
    const marks = this._marks(iso);
    if (marks) return marks.includes("period");
    return (this._data?.predicted || []).includes(iso);
  }

  // A cycle HearthCycle starts from Settings → last period start, not a logged day
  _storedStart(iso) {
    return (this._data?.cycles || []).some((c) => c.start === iso && c.stored_start);
  }

  _confirmRemoveStoredStart(iso) {
    this._dialog = {
      type: "confirm",
      title: "Remove this cycle start?",
      text: `HearthCycle counts ${this._fmt(iso, { month: "long", day: "numeric" })} as a cycle start because it is the "last period start" in its settings, although no period is logged that day. Removing it joins this cycle with the one before. The day's other entries stay.`,
      action: "Remove start",
      run: () => this._removeStoredStart(iso),
    };
  }

  async _removeStoredStart(iso) {
    this._busy = true;
    try {
      await this._send("unmark_cycle_start", { date: iso });
      this._showToast(`${this._fmt(iso)} is no longer a cycle start`);
    } catch (err) {
      this._showToast(this._errorText(err));
    } finally {
      this._busy = false;
    }
  }

  get _canWrite() {
    return this._data?.can_write !== false;
  }

  // A key that can write every day field and pregnancy mode
  get _canLog() {
    return (this._data?.scopes || []).includes("log");
  }

  get _unit() {
    return this._data?.settings?.temperature_unit === "f" ? "f" : "c";
  }

  // Whether the owner shows a day-form field in HearthCycle (default: shown)
  _shows(field) {
    return this._data?.settings?.tracking?.[field] !== false;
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
      return err?.message || "This API key can't make that change from here.";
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
        if (this._days[iso]?.start) {
          if (this._data?.has_feed) {
            // A current HearthCycle removes the start and keeps the period.
            await this._send("unmark_cycle_start", { date: iso });
          } else if (prev.period) {
            // Older servers: clearing the period also clears the start.
            await this._send("set_period", { date: iso, is_period: false });
          }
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

  // ------------------------------------------------------------ day editor

  async _openDay(iso) {
    this._dialog = { type: "day", date: iso };
    this._day = { iso, loading: true };
    try {
      const data = await this._send("day", { date: iso });
      if (this._day?.iso !== iso) return;
      this._day = { iso, data, draft: this._draftFrom(data) };
    } catch (err) {
      // An older HearthCycle, or the read failed: the dialog keeps period only.
      if (this._day?.iso === iso) this._day = { iso, error: true };
      console.warn("hearthcycle day read failed", err);
    }
  }

  _toUnit(celsius) {
    const value = this._unit === "f" ? (celsius * 9) / 5 + 32 : celsius;
    return Math.round(value * 100) / 100;
  }

  _draftFrom(d) {
    return {
      mood: d.mood || 0,
      symptom_ids: [...(d.symptom_ids || [])],
      bbt: d.bbt == null || d.bbt <= 0 ? "" : String(this._toUnit(d.bbt)),
      cervical_mucus: d.cervical_mucus || "none",
      sex_activity: d.sex_activity || "none",
      pregnancy_test: d.pregnancy_test || "none",
      cycle_factor_keys: [...(d.cycle_factor_keys || [])],
      notes: d.notes || "",
    };
  }

  // {field: value} for every field the draft changed, as the API takes it
  _draftChanges() {
    if (!this._day?.draft) return {};
    const base = this._draftFrom(this._day.data);
    const draft = this._day.draft;
    const out = {};
    for (const key of EDIT_FIELDS) {
      const a = base[key];
      const b = draft[key];
      const same = Array.isArray(a) ? a.length === b.length && a.every((x) => b.includes(x)) : a === b;
      if (same) continue;
      out[key] = key === "bbt" ? (String(b).trim() === "" ? null : Number(String(b).replace(",", "."))) : b;
    }
    return out;
  }

  _setDraft(key, value) {
    this._day = { ...this._day, draft: { ...this._day.draft, [key]: value } };
  }

  _toggleIn(key, value) {
    const list = this._day.draft[key];
    this._setDraft(key, list.includes(value) ? list.filter((x) => x !== value) : [...list, value]);
  }

  async _saveDay() {
    const iso = this._day.iso;
    const changes = this._draftChanges();
    if (!Object.keys(changes).length) {
      this._closeDialog();
      return;
    }
    if ("bbt" in changes && changes.bbt !== null && !(Number.isFinite(changes.bbt) && changes.bbt > 0)) {
      this._showToast("Enter the temperature as a number, or leave it empty.");
      return;
    }
    const base = this._draftFrom(this._day.data);
    const undo = Object.fromEntries(
      Object.keys(changes).map((k) => [k, k === "bbt" ? (base.bbt === "" ? null : Number(base.bbt)) : base[k]])
    );
    this._busy = true;
    try {
      await this._send("update_day", { date: iso, fields: changes });
      this._busy = false;
      this._dialog = null;
      this._day = null;
      const when = iso === this._today ? "Today" : this._fmt(iso);
      this._showToast(`${when}: saved`, async () => {
        this._toast = null;
        try {
          await this._send("update_day", { date: iso, fields: undo });
          this._showToast("Change undone");
        } catch (err) {
          this._showToast(this._errorText(err));
        }
      });
    } catch (err) {
      this._showToast(this._errorText(err));
    } finally {
      this._busy = false;
    }
  }

  // ------------------------------------------------------------- pregnancy

  async _setPregnancy(active, extra = {}) {
    this._busy = true;
    try {
      await this._send("pregnancy", { active, ...extra });
      this._busy = false;
      this._dialog = null;
      this._showToast(active ? "Pregnancy mode is on: cycle predictions are paused" : "Pregnancy mode is off");
    } catch (err) {
      this._showToast(this._errorText(err));
    } finally {
      this._busy = false;
    }
  }

  _confirmEndPregnancy() {
    this._dialog = {
      type: "confirm",
      title: "End pregnancy mode?",
      text: "Cycle predictions resume from today. Nothing else is recorded, and you can turn it back on later.",
      action: "End pregnancy mode",
      run: () => this._setPregnancy(false),
    };
  }

  async _runConfirm() {
    const dialog = this._dialog;
    this._dialog = null;
    await dialog.run();
  }

  _closeDialog() {
    if (this._busy) return;
    this._dialog = null;
    this._day = null;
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
                  ${this._data.forecast?.disclaimer ||
                  "Estimates calculated by HearthCycle from the data entered. Not medical advice, and not a method of contraception."}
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
        <strong>Viewing only.</strong> This API key is read-only, so nothing can be logged from here.
        In HearthCycle, create a key with the <em>period</em> scope (period days) or <em>log</em> scope (every
        field and pregnancy mode) under Settings → API keys, then open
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
        ${this._renderPregnancy()}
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
        ${this._canLog && this._data.pregnancy && !this._data.pregnancy.active
          ? html`<div class="card log quiet">
              <div class="log-head">
                <ha-icon icon="mdi:human-pregnant"></ha-icon>
                <div>
                  <h3>Pregnancy mode</h3>
                  <p class="muted">Pauses cycle predictions everywhere HearthCycle shows them.</p>
                </div>
              </div>
              <div class="log-foot">
                <button
                  class="btn"
                  ?disabled=${this._busy}
                  @click=${() => (this._dialog = { type: "pregnancy", by: "due_date", date: "" })}
                >
                  Turn on…
                </button>
              </div>
            </div>`
          : nothing}
      </div>
    `;
  }

  _renderPregnancy() {
    const p = this._data?.pregnancy;
    if (!p?.active) return nothing;
    const week = p.this_week;
    const due = p.days_until_due;
    return html`<div class="card log preg">
      <div class="log-head">
        <ha-icon icon="mdi:human-pregnant"></ha-icon>
        <div>
          <h3>
            Week ${p.weeks}${p.days_into_week ? html`<span class="muted"> + ${p.days_into_week} d</span>` : nothing}
            <span class="chip">Trimester ${p.trimester}</span>
          </h3>
          <p class="muted">
            Due ${this._fmt(p.due_date, { weekday: "short", month: "short", day: "numeric", year: "numeric" })} ·
            ${p.overdue ? `${-due} days past` : due === 0 ? "today" : `${due} days to go`}
          </p>
        </div>
      </div>
      <div class="progress" role="img" aria-label="${p.progress_percent || 0}% of the way to the due date">
        <i style="width:${p.progress_percent || 0}%"></i>
      </div>
      ${week
        ? html`${week.size_label
              ? html`<p><strong>Size:</strong> ${week.size_label}${week.length_cm ? ` · about ${week.length_cm} cm` : ""}</p>`
              : nothing}
            ${week.development ? html`<p>${week.development}</p>` : nothing}
            ${week.milestones?.length
              ? html`<ul class="milestones">
                  ${week.milestones.map((m) => html`<li>${m}</li>`)}
                </ul>`
              : nothing}`
        : nothing}
      ${p.disclaimer ? html`<p class="muted small-text">${p.disclaimer}</p>` : nothing}
      ${this._canLog
        ? html`<div class="log-foot">
            <button class="btn text" ?disabled=${this._busy} @click=${() => this._confirmEndPregnancy()}>
              End pregnancy mode
            </button>
          </div>`
        : nothing}
    </div>`;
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
      if (this._marks(iso)?.includes("peak")) classes.push("peak");
      if (this._marks(iso)?.includes("window") && !entry?.period) classes.push("window");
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
        @click=${() => this._openDay(iso)}
      >
        <span class="num">${d.getDate()}</span>
        ${entry?.start || this._storedStart(iso) ? html`<i class="start" title="Cycle start"></i>` : nothing}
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
      <p class="hint muted">${this._canWrite ? "Tap a day to log or change it." : "Tap a day to see it."}</p>
      ${this._data.forecast
        ? html`<p class="hint muted small-text">
            Predictions shown through ${this._fmt(this._data.forecast.to, { month: "long", day: "numeric", year: "numeric" })}.
          </p>`
        : nothing}`;
  }

  _renderDayDialog() {
    const iso = this._dialog.date;
    const entry = this._days[iso] || { period: false, flow: null, start: false };
    const disabled = this._busy || !this._canWrite;
    const facts = [];
    const stored = !entry.start && this._storedStart(iso);
    if (entry.start) facts.push(["mdi:flag-outline", entry.uncertain ? "Cycle start (uncertain)" : "Cycle start"]);
    if (stored) facts.push(["mdi:cog-outline", "Cycle start from HearthCycle's settings (no period logged)"]);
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
        ${this._renderDayDetails()}
      </div>
      <div class="dialog-foot">
        ${stored && this._canWrite
          ? html`<button class="btn" ?disabled=${disabled} @click=${() => this._confirmRemoveStoredStart(iso)}>
              <ha-icon icon="mdi:flag-remove-outline"></ha-icon><span>Remove cycle start</span>
            </button>`
          : entry.start
          ? html`<span class="muted small-text">This day starts a cycle.</span>`
          : html`<button
              class="btn"
              ?disabled=${disabled}
              @click=${() => this._startCycle(iso, entry.flow || (entry.period ? undefined : "medium"))}
            >
              <ha-icon icon="mdi:flag-outline"></ha-icon><span>Start a cycle on this day</span>
            </button>`}
        ${Object.keys(this._draftChanges()).length
          ? html`<button class="btn primary" ?disabled=${this._busy} @click=${() => this._saveDay()}>
              <ha-icon icon="mdi:content-save-outline"></ha-icon><span>Save</span>
            </button>`
          : html`<button class="btn text" @click=${() => this._closeDialog()}>Done</button>`}
      </div>`;
  }

  // Everything but the period: read when the day is opened, editable with a log key
  _renderDayDetails() {
    const info = this._day;
    if (!info || info.iso !== this._dialog.date || info.error) return nothing;
    if (info.loading) return html`<p class="muted small-text detail-gap">Loading the rest of this day…</p>`;
    const d = info.draft;
    const off = this._busy || !this._canLog;
    const symptoms = (this._data.symptoms || []).filter((s) => !s.archived || d.symptom_ids.includes(s.id));
    const choice = (field, options, label) => html`<div class="field">
      <div class="field-label">${label}</div>
      <div class="segmented" role="radiogroup" aria-label=${label}>
        ${options.map(
          ([id, text]) => html`<button
            role="radio"
            aria-checked=${d[field] === id ? "true" : "false"}
            class=${d[field] === id ? "selected" : ""}
            ?disabled=${off}
            @click=${() => this._setDraft(field, d[field] === id ? "none" : id)}
          >
            ${text}
          </button>`
        )}
      </div>
    </div>`;
    const chips = (field, options, label) => html`<div class="field">
      <div class="field-label">${label}</div>
      <div class="segmented chips" role="group" aria-label=${label}>
        ${options.map(
          ([id, text]) => html`<button
            role="checkbox"
            aria-checked=${d[field].includes(id) ? "true" : "false"}
            class=${d[field].includes(id) ? "selected" : ""}
            ?disabled=${off}
            @click=${() => this._toggleIn(field, id)}
          >
            ${text}
          </button>`
        )}
      </div>
    </div>`;
    const by = info.data?.changed_by;

    return html`<div class="details detail-gap">
      ${!this._canLog && this._canWrite
        ? html`<p class="muted small-text">
            Mood, symptoms and the rest need a key with the <em>log</em> scope to change from here.
          </p>`
        : nothing}
      <div class="field">
        <div class="field-label">Mood</div>
        <div class="segmented mood" role="radiogroup" aria-label="Mood">
          ${MOODS.map(
            ([value, emoji, text]) => html`<button
              role="radio"
              title=${text}
              aria-label=${text}
              aria-checked=${d.mood === value ? "true" : "false"}
              class=${d.mood === value ? "selected" : ""}
              ?disabled=${off}
              @click=${() => this._setDraft("mood", d.mood === value ? 0 : value)}
            >
              ${emoji}
            </button>`
          )}
        </div>
      </div>
      ${symptoms.length
        ? chips(
            "symptom_ids",
            symptoms.map((s) => [s.id, `${s.icon ? `${s.icon} ` : ""}${s.name}`]),
            "Symptoms"
          )
        : nothing}
      ${this._shows("show_bbt")
        ? html`<div class="field">
            <label class="field-label" for="bbt">Basal temperature (°${this._unit.toUpperCase()})</label>
            <input
              id="bbt"
              class="input"
              inputmode="decimal"
              placeholder=${this._unit === "f" ? "97.7" : "36.5"}
              .value=${d.bbt}
              ?disabled=${off}
              @input=${(e) => this._setDraft("bbt", e.target.value)}
            />
          </div>`
        : nothing}
      ${this._shows("show_cervical_mucus") ? choice("cervical_mucus", MUCUS, "Cervical mucus") : nothing}
      ${this._shows("show_sex_chip") ? choice("sex_activity", SEX, "Sex") : nothing}
      ${choice("pregnancy_test", TESTS, "Pregnancy test")}
      ${this._shows("show_cycle_factors") ? chips("cycle_factor_keys", FACTORS, "Cycle factors") : nothing}
      ${this._shows("show_notes_field")
        ? html`<div class="field">
            <label class="field-label" for="notes">Notes</label>
            <textarea
              id="notes"
              class="input"
              rows="3"
              .value=${d.notes}
              ?disabled=${off}
              @input=${(e) => this._setDraft("notes", e.target.value)}
            ></textarea>
          </div>`
        : nothing}
      ${by
        ? html`<p class="muted small-text">
            Last changed by ${by}${info.data.updated_at
              ? ` · ${this._fmt(info.data.updated_at, { month: "short", day: "numeric" })}`
              : ""}
          </p>`
        : nothing}
    </div>`;
  }

  _renderPregnancyForm() {
    const f = this._dialog;
    const set = (patch) => (this._dialog = { ...f, ...patch });
    return html`${this._dialogHeader("Turn on pregnancy mode")}
      <div class="dialog-body">
        <p>HearthCycle pauses cycle predictions while pregnancy mode is on and shows the weeks instead.</p>
        <div class="field">
          <div class="field-label">Count from</div>
          <div class="segmented" role="radiogroup" aria-label="Count from">
            ${[
              ["due_date", "Due date"],
              ["last_period_start", "First day of last period"],
            ].map(
              ([id, text]) => html`<button
                role="radio"
                aria-checked=${f.by === id ? "true" : "false"}
                class=${f.by === id ? "selected" : ""}
                @click=${() => set({ by: id })}
              >
                ${text}
              </button>`
            )}
          </div>
        </div>
        <div class="field">
          <label class="field-label" for="pdate">${f.by === "due_date" ? "Estimated due date" : "First day of last period"}</label>
          <input
            id="pdate"
            class="input"
            type="date"
            .value=${f.date}
            @input=${(e) => set({ date: e.target.value })}
          />
        </div>
      </div>
      <div class="dialog-foot">
        <button class="btn text" @click=${() => this._closeDialog()}>Cancel</button>
        <button
          class="btn primary"
          ?disabled=${this._busy || !f.date}
          @click=${() => this._setPregnancy(true, { [f.by]: f.date })}
        >
          Turn on
        </button>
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

    const lenOf = (c) => c.length || c.days_so_far || daysBetween(c.start, this._today) + 1;
    const maxLen = Math.max(35, ...cycles.map(lenOf));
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
                const len = lenOf(c);
                const pct = (len / maxLen) * 100;
                const per = c.period_length ? (c.period_length / len) * 100 : 0;
                return html`<div class="cycle-row">
                  <div class="cycle-date" title=${c.uncertain ? "Start marked as uncertain" : ""}>
                    ${this._fmt(c.start, { month: "short", day: "numeric", year: "2-digit" })}${c.uncertain ? " ?" : ""}
                    ${c.stored_start
                      ? html`<button
                          class="link-btn"
                          title="Started by HearthCycle's last-period-start setting, not a logged day"
                          ?disabled=${!this._canWrite || this._busy}
                          @click=${() => this._confirmRemoveStoredStart(c.start)}
                        >
                          <ha-icon icon="mdi:cog-outline"></ha-icon>
                        </button>`
                      : nothing}
                  </div>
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
    const body =
      d.type === "day"
        ? this._renderDayDialog()
        : d.type === "pregnancy"
        ? this._renderPregnancyForm()
        : this._renderConfirm();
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
        grid-template-columns: 104px 1fr 56px;
        align-items: center;
        gap: 10px;
        font-size: 14px;
      }
      .cycle-date {
        color: var(--ov-muted);
        white-space: nowrap;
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
      .link-btn {
        all: unset;
        cursor: pointer;
        color: var(--ov-muted);
        vertical-align: middle;
        margin-left: 2px;
      }
      .link-btn ha-icon {
        --mdc-icon-size: 16px;
      }
      .link-btn[disabled] {
        cursor: default;
      }
      .detail-gap {
        margin-top: 20px;
      }
      .details {
        display: grid;
        gap: 16px;
        padding-top: 16px;
        border-top: 1px solid var(--ov-border);
      }
      .field .field-label {
        display: block;
      }
      .dialog-body > .field {
        margin-top: 16px;
      }
      .segmented.mood button {
        font-size: 22px;
        padding: 4px 10px;
      }
      .segmented.chips button {
        padding: 6px 12px;
        font-size: 13px;
      }
      .input {
        width: 100%;
        font: inherit;
        color: var(--ov-text);
        background: var(--secondary-background-color, transparent);
        border: 1px solid var(--ov-border);
        border-radius: 8px;
        padding: 10px 12px;
      }
      .input:focus-visible {
        outline: 2px solid var(--primary-color);
        outline-offset: 0;
      }
      textarea.input {
        resize: vertical;
      }
      .progress {
        height: 8px;
        border-radius: 4px;
        background: color-mix(in srgb, var(--ov-fertile) 18%, transparent);
        overflow: hidden;
        margin: 4px 0 12px;
      }
      .progress i {
        display: block;
        height: 100%;
        background: var(--ov-fertile);
      }
      .preg h3 .chip {
        margin-left: 6px;
        vertical-align: middle;
        background: color-mix(in srgb, var(--ov-fertile) 16%, transparent);
        color: var(--ov-fertile);
      }
      .preg p {
        margin: 0 0 8px;
        line-height: 1.5;
      }
      .milestones {
        margin: 0 0 8px;
        padding-left: 20px;
        line-height: 1.6;
      }
      .cal-day.peak {
        background: color-mix(in srgb, var(--ov-fertile) 34%, transparent);
      }
      .cal-day.window:not(.predicted) {
        box-shadow: inset 0 -3px 0 color-mix(in srgb, var(--ov-period) 45%, transparent);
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
