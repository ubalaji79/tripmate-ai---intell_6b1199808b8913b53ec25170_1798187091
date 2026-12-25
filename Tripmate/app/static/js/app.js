(() => {
  "use strict";

  const CURRENCY_SYMBOLS = {
    USD: "$",
    INR: "₹",
    EUR: "€",
    GBP: "£",
    JPY: "¥",
    AED: "AED ",
    SGD: "S$",
    THB: "฿",
    CAD: "C$",
    AUD: "A$",
  };

  const BUDGET_COLORS = {
    Flights: "#0f766e",
    Accommodation: "#0284c7",
    "Food & Dining": "#d97706",
    Activities: "#7c3aed",
    "Local Transit": "#db2777",
    Contingency: "#64748b",
  };

  let currentPlan = null;
  let activeThreadId = null;
  let pipelineTimer = null;

  const $ = (id) => document.getElementById(id);

  function el(tag, attrs = {}, children = []) {
    const node = document.createElement(tag);
    Object.entries(attrs).forEach(([key, val]) => {
      if (val === null || val === undefined || val === false) return;
      if (key === "class") node.className = val;
      else if (key === "text") node.textContent = String(val);
      else if (key.startsWith("on") && typeof val === "function") {
        node.addEventListener(key.slice(2).toLowerCase(), val);
      } else {
        node.setAttribute(key, String(val));
      }
    });
    (Array.isArray(children) ? children : [children]).forEach((child) => {
      if (child === null || child === undefined || child === false) return;
      node.appendChild(typeof child === "string" ? document.createTextNode(child) : child);
    });
    return node;
  }

  function safeUrl(raw) {
    if (!raw) return null;
    try {
      const parsed = new URL(raw);
      return parsed.protocol === "https:" || parsed.protocol === "http:" ? parsed.href : null;
    } catch {
      return null;
    }
  }

  function fmtMoney(amount, currency = "INR") {
    const code = (currency || "INR").toUpperCase();
    const sym = CURRENCY_SYMBOLS[code] || `${code} `;
    const num = Number(amount || 0);
    const zeroDecimals = ["INR", "JPY", "THB"].includes(code);
    return `${sym}${num.toLocaleString(undefined, {
      minimumFractionDigits: zeroDecimals ? 0 : 2,
      maximumFractionDigits: zeroDecimals ? 0 : 2,
    })}`;
  }

  function clearNode(node) {
    while (node.firstChild) node.removeChild(node.firstChild);
  }

  // Theme management
  function initTheme() {
    const saved = localStorage.getItem("tripmate-theme");
    const prefersDark = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
    const theme = saved || (prefersDark ? "dark" : "light");
    applyTheme(theme);

    $("theme-toggle").addEventListener("click", () => {
      const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
      applyTheme(next);
      localStorage.setItem("tripmate-theme", next);
    });
  }

  function applyTheme(theme) {
    document.documentElement.dataset.theme = theme;
    $("theme-icon").textContent = theme === "dark" ? "☀️" : "🌙";
  }

  // Tabs with keyboard arrow support
  function initTabs() {
    const tabs = Array.from(document.querySelectorAll(".tab-btn"));
    tabs.forEach((btn, idx) => {
      btn.addEventListener("click", () => activateTab(btn.dataset.tab));
      btn.addEventListener("keydown", (e) => {
        if (e.key === "ArrowRight") {
          const next = tabs[(idx + 1) % tabs.length];
          next.focus();
          activateTab(next.dataset.tab);
        } else if (e.key === "ArrowLeft") {
          const prev = tabs[(idx - 1 + tabs.length) % tabs.length];
          prev.focus();
          activateTab(prev.dataset.tab);
        }
      });
    });
  }

  function activateTab(tabName) {
    document.querySelectorAll(".tab-btn").forEach((btn) => {
      const active = btn.dataset.tab === tabName;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", String(active));
    });
    document.querySelectorAll(".tab-panel").forEach((panel) => {
      const active = panel.id === `panel-${tabName}`;
      panel.classList.toggle("active", active);
      panel.hidden = !active;
    });
  }

  // Pipeline animation
  function startPipeline() {
    const card = $("pipeline-status");
    const steps = Array.from(document.querySelectorAll("#pipeline-steps li"));
    card.hidden = false;
    steps.forEach((s) => s.classList.remove("active", "done"));
    let idx = 0;
    steps[0].classList.add("active");
    clearInterval(pipelineTimer);
    pipelineTimer = setInterval(() => {
      if (idx < steps.length - 1) {
        steps[idx].classList.remove("active");
        steps[idx].classList.add("done");
        idx += 1;
        steps[idx].classList.add("active");
      }
    }, 600);
  }

  function finishPipeline() {
    clearInterval(pipelineTimer);
    const steps = Array.from(document.querySelectorAll("#pipeline-steps li"));
    steps.forEach((s) => {
      s.classList.remove("active");
      s.classList.add("done");
    });
    setTimeout(() => {
      $("pipeline-status").hidden = true;
    }, 400);
  }

  function setLoading(isLoading) {
    const btn = $("submit-btn");
    const fBtn = $("followup-btn");
    btn.disabled = isLoading;
    fBtn.disabled = isLoading;
    btn.querySelector(".spinner").hidden = !isLoading;
    btn.querySelector(".btn-text").textContent = isLoading ? "Planning…" : "Generate Travel Plan";
    if (isLoading) startPipeline();
    else finishPipeline();
  }

  function showError(message) {
    $("error-banner-text").textContent = message;
    $("error-banner").hidden = false;
  }

  function hideError() {
    $("error-banner").hidden = true;
  }

  function updateThreadUI() {
    const indicator = $("thread-indicator");
    const resetBtn = $("reset-thread-btn");
    if (activeThreadId) {
      indicator.textContent = `Continuing session thread: ${activeThreadId}`;
      resetBtn.hidden = false;
      $("followup-thread-badge").textContent = `Thread ${activeThreadId}`;
    } else {
      indicator.textContent = "New planning thread will be created automatically.";
      resetBtn.hidden = true;
    }
  }

  // Build request payload
  function buildPayload(queryOverride = null) {
    const query = (queryOverride !== null ? queryOverride : $("query-input").value).trim();
    const payload = { query };
    if (activeThreadId) payload.thread_id = activeThreadId;

    if (queryOverride === null) {
      const origin = $("origin-input").value.trim();
      const destination = $("destination-input").value.trim();
      const startDate = $("start-date-input").value;
      const endDate = $("end-date-input").value;
      const days = $("days-input").value;
      const travelers = $("travelers-input").value;
      const budget = $("budget-input").value;
      const currency = $("currency-select").value;
      const cabin = $("cabin-select").value;
      const style = $("style-select").value;
      const prefs = $("preferences-input").value.trim();

      if (origin) payload.origin = origin;
      if (destination) payload.destination = destination;
      if (startDate) payload.start_date = startDate;
      if (endDate) payload.end_date = endDate;
      if (days) payload.duration_days = Number(days);
      if (travelers) payload.travelers = Number(travelers);
      if (budget) payload.budget = Number(budget);
      if (currency) payload.currency = currency;
      if (cabin) payload.cabin_class = cabin;
      if (style) payload.accommodation_style = style;
      if (prefs) payload.preferences = prefs.split(",").map((p) => p.trim()).filter(Boolean);
    }

    return payload;
  }

  async function submitPlanRequest(queryOverride = null) {
    hideError();
    const qErr = $("query-error");
    qErr.hidden = true;

    const payload = buildPayload(queryOverride);
    if (!payload.query || payload.query.length < 5) {
      if (queryOverride === null) {
        qErr.textContent = "Please describe your trip using at least 5 characters.";
        qErr.hidden = false;
        $("query-input").focus();
      } else {
        showError("Follow-up instruction must be at least 5 characters.");
      }
      return;
    }

    setLoading(true);
    try {
      const res = await fetch("/api/plan", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.detail || `Server returned HTTP ${res.status}`);
      }
      renderPlan(data);
      refreshSessionsCount();
      if (queryOverride !== null) $("followup-input").value = "";
      $("results-section").scrollIntoView({ behavior: "smooth", block: "start" });
    } catch (err) {
      showError(err.message || "Could not reach the TripMate AI backend.");
    } finally {
      setLoading(false);
    }
  }

  // Rendering functions
  function renderPlan(plan) {
    currentPlan = plan;
    activeThreadId = plan.thread_id;
    updateThreadUI();

    $("results-section").hidden = false;
    $("agents-overview").hidden = true;

    // Header
    const badges = $("plan-badges");
    clearNode(badges);
    badges.appendChild(el("span", { class: "pill pill-primary", text: `Thread: ${plan.thread_id}` }));
    badges.appendChild(el("span", { class: "pill pill-info", text: `Revision ${plan.revision}` }));
    badges.appendChild(el("span", { class: "pill pill-neutral", text: `Checkpointer: ${plan.checkpoint_backend}` }));
    badges.appendChild(
      el("span", {
        class: `pill ${plan.llm_mode === "groq" ? "pill-success" : "pill-warning"}`,
        text: plan.llm_mode === "groq" ? "LLM: Groq Live" : "LLM: Fallback Mode",
      })
    );

    $("plan-title").textContent = `${plan.intent.origin} → ${plan.intent.destination} · ${plan.intent.duration_days} Days`;
    $("plan-subtitle").textContent =
      `${plan.intent.travelers} traveler(s) · ${plan.intent.accommodation_style} stay · ${plan.intent.cabin_class.replace("_", " ")} · Preferences: ${plan.intent.preferences.join(", ")}`;

    // KPIs
    const cur = plan.budget.currency;
    const budgetTone =
      plan.budget.within_budget === true
        ? "pill-success"
        : plan.budget.within_budget === false
          ? "pill-danger"
          : "pill-neutral";

    const kpiGrid = $("kpi-grid");
    clearNode(kpiGrid);
    [
      ["Route", `${plan.intent.origin_iata} → ${plan.intent.destination_iata}`, `${plan.intent.origin} to ${plan.intent.destination}`],
      ["Duration", `${plan.intent.duration_days} days`, `${plan.intent.start_date || "Flexible"}`],
      ["Total Estimate", fmtMoney(plan.budget.total_estimated_cost, cur), `${fmtMoney(plan.budget.per_person_cost, cur)} / person`],
      ["Budget Status", plan.budget.status_label, plan.budget.target_budget ? `Target: ${fmtMoney(plan.budget.target_budget, cur)}` : "No budget cap set", budgetTone],
    ].forEach(([label, val, sub, pillClass]) => {
      kpiGrid.appendChild(
        el("div", { class: "kpi-card" }, [
          el("div", { class: "kpi-label", text: label }),
          pillClass
            ? el("div", { class: "kpi-value" }, [el("span", { class: `pill ${pillClass}`, text: val })])
            : el("div", { class: "kpi-value", text: val }),
          el("div", { class: "kpi-sub", text: sub }),
        ])
      );
    });

    renderOverview(plan);
    renderFlights(plan);
    renderHotels(plan);
    renderItinerary(plan);
    renderBudget(plan);
    renderAgents(plan);

    if (plan.revision === 1) {
      activateTab("overview");
    }
  }

  function renderOverview(plan) {
    const panel = $("panel-overview");
    clearNode(panel);
    const cur = plan.budget.currency;

    panel.appendChild(
      el("div", { class: "card card-highlight" }, [
        el("h3", { text: "Executive Summary" }),
        el("p", { text: plan.executive_summary }),
        el("div", { class: "tag-row" }, plan.intent.preferences.map((p) => el("span", { class: "tag", text: p }))),
      ])
    );

    const picks = el("div", { class: "two-col" });
    if (plan.selected_flight) {
      const f = plan.selected_flight;
      picks.appendChild(
        el("div", { class: "card" }, [
          el("div", { class: "card-top" }, [
            el("div", {}, [
              el("span", { class: "pill pill-primary", text: "Recommended Flight" }),
              el("h3", { text: `${f.airline} · ${f.flight_number}`, style: "margin-top:0.4rem" }),
            ]),
            el("span", { class: "price-tag", text: fmtMoney(f.total_price_all_travelers, cur) }),
          ]),
          el("div", { class: "route-bar" }, [
            el("span", { class: "route-code", text: f.origin_iata }),
            el("div", { class: "route-line", text: `${f.duration} · ${f.stops === 0 ? "Direct" : `${f.stops} stop`}` }),
            el("span", { class: "route-code", text: f.destination_iata }),
          ]),
          el("p", { class: "muted", text: `${f.departure_time} → ${f.arrival_time} · Source: ${f.source}` }),
        ])
      );
    }

    if (plan.selected_hotel) {
      const h = plan.selected_hotel;
      picks.appendChild(
        el("div", { class: "card" }, [
          el("div", { class: "card-top" }, [
            el("div", {}, [
              el("span", { class: "pill pill-primary", text: "Recommended Stay" }),
              el("h3", { text: h.name, style: "margin-top:0.4rem" }),
            ]),
            el("span", { class: "price-tag", text: `${fmtMoney(h.price_per_night, cur)}/nt` }),
          ]),
          el("p", { class: "muted", text: `${h.neighborhood} · ★ ${h.rating.toFixed(1)} · ${h.style}` }),
          el("p", { text: h.summary }),
          el("div", { class: "tag-row" }, h.amenities.map((a) => el("span", { class: "tag", text: a }))),
        ])
      );
    }
    panel.appendChild(picks);

    const tipsGrid = el("div", { class: "two-col" });
    const makeListCard = (title, items) =>
      el("div", { class: "card" }, [
        el("h3", { text: title }),
        el("ul", { class: "clean-list" }, (items || []).map((item) => el("li", { text: item }))),
      ]);

    tipsGrid.appendChild(makeListCard("Personalized Recommendations", plan.recommendations));
    tipsGrid.appendChild(makeListCard("Money-Saving Tips", plan.money_saving_tips));
    tipsGrid.appendChild(makeListCard("Packing Checklist", plan.packing_tips));
    tipsGrid.appendChild(makeListCard("Local & Transit Tips", plan.local_tips));
    panel.appendChild(tipsGrid);
  }

  function renderFlights(plan) {
    const panel = $("panel-flights");
    clearNode(panel);
    const cur = plan.budget.currency;
    const grid = el("div", { class: "three-col" });

    (plan.flights || []).forEach((f) => {
      const isBest = plan.selected_flight && plan.selected_flight.flight_number === f.flight_number;
      grid.appendChild(
        el("article", { class: `card ${isBest ? "card-highlight" : ""}` }, [
          el("div", { class: "card-top" }, [
            el("div", {}, [
              el("h3", { text: f.airline }),
              el("span", { class: "muted", text: `${f.flight_number} · ${f.cabin_class.replace("_", " ")}` }),
            ]),
            el("span", {
              class: `pill ${f.source === "aviationstack" ? "pill-success" : "pill-warning"}`,
              text: f.source === "aviationstack" ? "Live API" : "Sample",
            }),
          ]),
          el("div", { class: "route-bar" }, [
            el("span", { class: "route-code", text: f.origin_iata }),
            el("div", { class: "route-line", text: `${f.duration} · ${f.stops === 0 ? "Non-stop" : `${f.stops} stop`}` }),
            el("span", { class: "route-code", text: f.destination_iata }),
          ]),
          el("p", { class: "muted", text: `Dep: ${f.departure_time}` }),
          el("p", { class: "muted", text: `Arr: ${f.arrival_time}` }),
          el("div", { class: "card-top", style: "margin-top:0.8rem;margin-bottom:0" }, [
            el("div", {}, [
              el("div", { class: "price-tag", text: fmtMoney(f.total_price_all_travelers, cur) }),
              el("div", { class: "muted", text: `${fmtMoney(f.estimated_price, cur)} per traveler` }),
            ]),
            isBest ? el("span", { class: "pill pill-primary", text: "Best Pick" }) : null,
          ]),
          f.booking_tip ? el("p", { class: "muted", style: "margin-top:0.65rem", text: f.booking_tip }) : null,
        ])
      );
    });

    panel.appendChild(grid);
  }

  function renderHotels(plan) {
    const panel = $("panel-hotels");
    clearNode(panel);
    const cur = plan.budget.currency;
    const grid = el("div", { class: "three-col" });

    (plan.hotels || []).forEach((h) => {
      const isBest = plan.selected_hotel && plan.selected_hotel.name === h.name;
      const linkHref = safeUrl(h.url);
      grid.appendChild(
        el("article", { class: `card ${isBest ? "card-highlight" : ""}` }, [
          el("div", { class: "card-top" }, [
            el("div", {}, [
              el("h3", { text: h.name }),
              el("span", { class: "muted", text: `${h.neighborhood} · ★ ${h.rating.toFixed(1)}` }),
            ]),
            el("span", {
              class: `pill ${h.source === "tavily" ? "pill-success" : "pill-warning"}`,
              text: h.source === "tavily" ? "Tavily" : "Sample",
            }),
          ]),
          el("p", { text: h.summary }),
          el("div", { class: "tag-row" }, h.amenities.map((a) => el("span", { class: "tag", text: a }))),
          el("div", { class: "card-top", style: "margin-top:0.9rem;margin-bottom:0" }, [
            el("div", {}, [
              el("div", { class: "price-tag", text: `${fmtMoney(h.price_per_night, cur)}/nt` }),
              el("div", { class: "muted", text: `Est. stay total: ${fmtMoney(h.total_estimated_cost, cur)}` }),
            ]),
            isBest ? el("span", { class: "pill pill-primary", text: "Top Match" }) : null,
          ]),
          linkHref
            ? el("a", {
                href: linkHref,
                target: "_blank",
                rel: "noopener noreferrer",
                class: "btn btn-secondary btn-sm",
                style: "margin-top:0.8rem",
                text: "View Source ↗",
              })
            : null,
        ])
      );
    });

    panel.appendChild(grid);
  }

  function renderItinerary(plan) {
    const panel = $("panel-itinerary");
    clearNode(panel);
    const cur = plan.budget.currency;

    (plan.itinerary || []).forEach((day) => {
      const body = el("div", { class: "day-body" });
      (day.activities || []).forEach((act) => {
        body.appendChild(
          el("div", { class: "activity-row" }, [
            el("span", { class: "activity-time", text: act.time_of_day }),
            el("div", {}, [
              el("strong", { text: act.title }),
              el("div", { text: act.description }),
              el("div", { class: "activity-meta", text: `📍 ${act.location} · ⏱ ${act.duration}${act.tip ? ` · Tip: ${act.tip}` : ""}` }),
            ]),
            el("span", { class: "activity-cost", text: act.estimated_cost > 0 ? fmtMoney(act.estimated_cost, cur) : "Free" }),
          ])
        );
      });

      panel.appendChild(
        el("article", { class: "day-card" }, [
          el("div", { class: "day-head" }, [
            el("div", {}, [
              el("h3", { text: `${day.date_label}: ${day.theme}` }),
              el("div", { class: "muted", text: day.summary }),
            ]),
            el("span", { class: "pill pill-primary", text: `Est. ${fmtMoney(day.estimated_day_cost, cur)}` }),
          ]),
          body,
          el("div", { class: "day-foot", text: `Transit tip: ${day.transport_tip}` }),
        ])
      );
    });
  }

  function renderBudget(plan) {
    const panel = $("panel-budget");
    clearNode(panel);
    const b = plan.budget;
    const cur = b.currency;

    const slices = [
      ["Flights", b.flights_cost],
      ["Accommodation", b.accommodation_cost],
      ["Food & Dining", b.food_cost],
      ["Activities", b.activities_cost],
      ["Local Transit", b.local_transport_cost],
      ["Contingency", b.contingency_cost],
    ];
    const total = Math.max(1, b.total_estimated_cost);

    // SVG donut chart built cleanly via DOM namespace
    const svgNS = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(svgNS, "svg");
    svg.setAttribute("viewBox", "0 0 180 180");
    svg.setAttribute("width", "190");
    svg.setAttribute("height", "190");
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", "Trip expense breakdown chart");

    const radius = 64;
    const circumference = 2 * Math.PI * radius;
    let offset = 0;
    slices.forEach(([label, amount]) => {
      const frac = Math.max(0, amount / total);
      const circle = document.createElementNS(svgNS, "circle");
      circle.setAttribute("cx", "90");
      circle.setAttribute("cy", "90");
      circle.setAttribute("r", String(radius));
      circle.setAttribute("fill", "transparent");
      circle.setAttribute("stroke", BUDGET_COLORS[label]);
      circle.setAttribute("stroke-width", "24");
      circle.setAttribute("stroke-dasharray", `${frac * circumference} ${circumference}`);
      circle.setAttribute("stroke-dashoffset", String(-offset));
      circle.setAttribute("transform", "rotate(-90 90 90)");
      svg.appendChild(circle);
      offset += frac * circumference;
    });

    const centerText = document.createElementNS(svgNS, "text");
    centerText.setAttribute("x", "90");
    centerText.setAttribute("y", "86");
    centerText.setAttribute("text-anchor", "middle");
    centerText.setAttribute("fill", "currentColor");
    centerText.setAttribute("font-size", "11");
    centerText.setAttribute("opacity", "0.7");
    centerText.textContent = "EST. TOTAL";
    svg.appendChild(centerText);

    const amountText = document.createElementNS(svgNS, "text");
    amountText.setAttribute("x", "90");
    amountText.setAttribute("y", "106");
    amountText.setAttribute("text-anchor", "middle");
    amountText.setAttribute("fill", "currentColor");
    amountText.setAttribute("font-size", "15");
    amountText.setAttribute("font-weight", "700");
    amountText.textContent = fmtMoney(b.total_estimated_cost, cur);
    svg.appendChild(amountText);

    const legend = el("div", { class: "legend-list" });
    slices.forEach(([label, amount]) => {
      const pct = Math.round((amount / total) * 100);
      legend.appendChild(
        el("div", { class: "legend-item" }, [
          el("span", {}, [
            el("span", { class: "legend-swatch", style: `background:${BUDGET_COLORS[label]}` }),
            document.createTextNode(label),
          ]),
          el("strong", { text: `${pct}%` }),
        ])
      );
    });

    const tbody = el("tbody");
    slices.forEach(([label, amount]) => {
      const pct = ((amount / total) * 100).toFixed(1);
      tbody.appendChild(
        el("tr", {}, [
          el("td", { text: label }),
          el("td", { class: "num", text: `${pct}%` }),
          el("td", { class: "num", text: fmtMoney(amount, cur) }),
        ])
      );
    });
    tbody.appendChild(
      el("tr", { class: "total-row" }, [
        el("td", { text: "Estimated Total" }),
        el("td", { class: "num", text: "100%" }),
        el("td", { class: "num", text: fmtMoney(b.total_estimated_cost, cur) }),
      ])
    );
    tbody.appendChild(
      el("tr", {}, [
        el("td", { text: `Per Person (${plan.intent.travelers} traveler(s))` }),
        el("td", { class: "num", text: "—" }),
        el("td", { class: "num", text: fmtMoney(b.per_person_cost, cur) }),
      ])
    );
    if (b.target_budget) {
      tbody.appendChild(
        el("tr", {}, [
          el("td", { text: `Target Budget (${b.status_label})` }),
          el("td", { class: "num", text: "—" }),
          el("td", { class: "num", text: fmtMoney(b.target_budget, cur) }),
        ])
      );
    }

    panel.appendChild(
      el("div", { class: "budget-layout" }, [
        el("div", { class: "card chart-wrap" }, [svg, legend]),
        el("div", { class: "card" }, [
          el("h3", { text: "Expense Breakdown" }),
          el("div", { class: "table-scroll" }, [
            el("table", {}, [
              el("thead", {}, [
                el("tr", {}, [
                  el("th", { text: "Category" }),
                  el("th", { class: "num", text: "Share" }),
                  el("th", { class: "num", text: `Amount (${cur})` }),
                ]),
              ]),
              tbody,
            ]),
          ]),
          el("ul", { class: "clean-list", style: "margin-top:0.85rem" }, (b.notes || []).map((n) => el("li", { text: n }))),
        ]),
      ])
    );
  }

  function renderAgents(plan) {
    const panel = $("panel-agents");
    clearNode(panel);
    const traces = plan.agent_traces || [];
    const maxMs = Math.max(1, ...traces.map((t) => t.duration_ms || 0));

    const wrapper = el("div", { class: "card" }, [
      el("div", { class: "card-top" }, [
        el("div", {}, [
          el("h3", { text: "LangGraph Execution Trace" }),
          el("p", { class: "muted", text: `Thread: ${plan.thread_id} · Checkpointer: ${plan.checkpoint_backend} · Revision ${plan.revision}` }),
        ]),
      ]),
    ]);

    const list = el("div", { style: "display:flex;flex-direction:column;gap:0.75rem" });
    traces.forEach((t) => {
      const pct = Math.max(8, Math.round(((t.duration_ms || 0) / maxMs) * 100));
      const badgeClass = t.status === "completed" ? "pill-success" : t.status === "fallback" ? "pill-warning" : "pill-danger";
      list.appendChild(
        el("div", { class: "trace-card" }, [
          el("div", { class: "trace-head" }, [
            el("div", {}, [
              el("strong", { text: t.role }),
              el("span", { class: "muted", text: ` (${t.agent} · ${t.data_source})` }),
            ]),
            el("div", { style: "display:flex;gap:0.45rem;align-items:center" }, [
              el("span", { class: `pill ${badgeClass}`, text: t.status }),
              el("span", { class: "muted", text: `${t.duration_ms.toFixed(1)} ms` }),
            ]),
          ]),
          el("div", { class: "bar-track" }, [el("div", { class: "bar-fill", style: `width:${pct}%` })]),
          el("p", { class: "muted", style: "margin:0", text: t.summary }),
        ])
      );
    });
    wrapper.appendChild(list);
    panel.appendChild(wrapper);
  }

  // Sessions dialog
  async function refreshSessionsCount() {
    try {
      const res = await fetch("/api/sessions?limit=25");
      if (!res.ok) return;
      const sessions = await res.json();
      $("sessions-count").textContent = String(sessions.length);
    } catch {
      // Ignore transient badge refresh failures
    }
  }

  async function openSessionsDialog() {
    const dialog = $("sessions-dialog");
    const container = $("sessions-list");
    clearNode(container);
    container.appendChild(el("p", { class: "muted", text: "Loading saved travel planning sessions…" }));
    dialog.showModal();

    try {
      const res = await fetch("/api/sessions?limit=25");
      const sessions = await res.json();
      clearNode(container);
      $("sessions-count").textContent = String(sessions.length);

      if (!sessions.length) {
        container.appendChild(el("p", { class: "muted", text: "No saved trips yet. Generate your first travel plan to create a checkpointed thread." }));
        return;
      }

      sessions.forEach((s) => {
        container.appendChild(
          el("div", { class: "session-item" }, [
            el("div", {}, [
              el("strong", { text: s.title }),
              el("div", {
                class: "muted",
                text: `${s.thread_id} · Rev ${s.revisions} · ${fmtMoney(s.total_estimated_cost, s.currency)}`,
              }),
            ]),
            el("div", { style: "display:flex;gap:0.4rem" }, [
              el("button", {
                type: "button",
                class: "btn btn-primary btn-sm",
                text: "Resume",
                onClick: async () => {
                  await loadSession(s.thread_id);
                  dialog.close();
                },
              }),
              el("button", {
                type: "button",
                class: "btn btn-danger btn-sm",
                text: "Delete",
                onClick: async () => {
                  await fetch(`/api/sessions/${encodeURIComponent(s.thread_id)}`, { method: "DELETE" });
                  if (activeThreadId === s.thread_id) {
                    activeThreadId = null;
                    updateThreadUI();
                  }
                  openSessionsDialog();
                },
              }),
            ]),
          ])
        );
      });
    } catch {
      clearNode(container);
      container.appendChild(el("p", { class: "field-error", text: "Failed to load saved sessions." }));
    }
  }

  async function loadSession(threadId) {
    try {
      const res = await fetch(`/api/sessions/${encodeURIComponent(threadId)}`);
      if (!res.ok) throw new Error("Could not load session.");
      const detail = await res.json();
      if (detail.latest_plan) {
        renderPlan(detail.latest_plan);
        $("results-section").scrollIntoView({ behavior: "smooth" });
      }
    } catch (err) {
      showError(err.message);
    }
  }

  async function openHealthDialog() {
    const dialog = $("health-dialog");
    const body = $("health-body");
    clearNode(body);
    body.appendChild(el("p", { class: "muted", text: "Checking backend and external API status…" }));
    dialog.showModal();

    try {
      const res = await fetch("/api/health");
      const data = await res.json();
      clearNode(body);
      $("backend-label").textContent = `Checkpointer: ${data.checkpoint_backend}`;

      body.appendChild(
        el("div", { class: "service-item" }, [
          el("div", {}, [
            el("strong", { text: `${data.app_name} v${data.version}` }),
            el("div", { class: "muted", text: `Environment: ${data.environment} · Checkpointer: ${data.checkpoint_backend}` }),
          ]),
          el("span", { class: `pill ${data.status === "ok" ? "pill-success" : "pill-warning"}`, text: data.status.toUpperCase() }),
        ])
      );

      (data.services || []).forEach((svc) => {
        body.appendChild(
          el("div", { class: "service-item" }, [
            el("div", {}, [
              el("strong", { text: svc.name }),
              el("div", { class: "muted", text: svc.detail }),
            ]),
            el("span", {
              class: `pill ${svc.configured ? "pill-success" : "pill-warning"}`,
              text: svc.mode,
            }),
          ])
        );
      });
    } catch {
      clearNode(body);
      body.appendChild(el("p", { class: "field-error", text: "Health check request failed." }));
    }
  }

  function exportJson() {
    if (!currentPlan) return;
    const blob = new Blob([JSON.stringify(currentPlan, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `tripmate-${currentPlan.thread_id}.json`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  }

  function initEvents() {
    $("travel-form").addEventListener("submit", (e) => {
      e.preventDefault();
      submitPlanRequest(null);
    });

    $("followup-form").addEventListener("submit", (e) => {
      e.preventDefault();
      submitPlanRequest($("followup-input").value.trim());
    });

    document.querySelectorAll(".chip").forEach((chip) => {
      chip.addEventListener("click", () => {
        $("query-input").value = chip.dataset.prompt;
        $("query-input").focus();
      });
    });

    $("clear-btn").addEventListener("click", () => {
      $("travel-form").reset();
      $("query-error").hidden = true;
      hideError();
    });

    $("reset-thread-btn").addEventListener("click", () => {
      activeThreadId = null;
      currentPlan = null;
      updateThreadUI();
      $("results-section").hidden = true;
      $("agents-overview").hidden = false;
      hideError();
      window.scrollTo({ top: 0, behavior: "smooth" });
    });

    $("dismiss-error-btn").addEventListener("click", hideError);
    $("export-json-btn").addEventListener("click", exportJson);
    $("print-plan-btn").addEventListener("click", () => window.print());
    $("open-sessions-btn").addEventListener("click", openSessionsDialog);
    $("open-health-btn").addEventListener("click", openHealthDialog);

    document.querySelectorAll("[data-close-dialog]").forEach((btn) => {
      btn.addEventListener("click", () => $(btn.dataset.closeDialog).close());
    });
    document.querySelectorAll("dialog").forEach((dialog) => {
      dialog.addEventListener("click", (e) => {
        if (e.target === dialog) dialog.close();
      });
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    initTheme();
    initTabs();
    initEvents();
    refreshSessionsCount();
  });
})();
