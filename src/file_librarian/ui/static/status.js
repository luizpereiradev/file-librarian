// The status page: reads /api/v1/status and shows its counts.
// Text goes in with textContent only, never as HTML; `backticks` become <code>.
"use strict";

(function () {
  const $ = (id) => document.getElementById(id);

  // The words, in the page's language, and how numbers and dates are shown: from the
  // server's catalogue (file_librarian.i18n), in a <meta> element.
  const BUNDLE = JSON.parse(document.querySelector("meta[name=flib-messages]").content || "{}");
  const FORMATS = BUNDLE.formats || { one: [1], decimal: ".", dateOrder: "ymd", months: [] };
  const MESSAGES = BUNDLE.m || {};
  const FAILURES = BUNDLE.failures || {};

  // A message with its placeholders filled; a plural one picks its form from `by`.
  function tr(id, params) {
    let text = MESSAGES[id];
    if (text === undefined) return id;
    params = params || {};
    if (typeof text !== "string") {
      const n = params[text.by];
      text = n === 0 && text.zero !== undefined ? text.zero : FORMATS.one.includes(n) ? text.one : text.other;
    }
    return text.replace(/\{([a-z][a-z0-9_]*)\}/g, (_, key) => String(params[key]));
  }

  // Money and dates as every page shows them: US$ 0.0123, 25 Nov 2026, 22:48 (pt-BR:
  // US$ 0,0123, 25/11/2026 22:48).
  function usd(value, places) {
    return (FORMATS.usd || "US$") + " " + value.toFixed(places).replace(".", FORMATS.decimal);
  }

  // A sum (this month): exact. A run's or a day's: to the cent, "< USD 0.01" below it.
  function money(value, exact) {
    if (value === null || value === undefined) return tr("common.no_cost_recorded");
    if (value === 0) return tr("common.no_cost");
    if (exact) return usd(value, 4);
    return value < 0.01 ? "< " + usd(0.01, 2) : usd(value, 2);
  }

  function two(n) {
    return String(n).padStart(2, "0");
  }

  function when(iso) {
    if (!iso) return "";
    const d = new Date(iso);
    if (isNaN(d)) return iso;
    const time = two(d.getHours()) + ":" + two(d.getMinutes());
    if (FORMATS.dateOrder === "dmy") {
      return two(d.getDate()) + "/" + two(d.getMonth() + 1) + "/" + d.getFullYear() + " " + time;
    }
    const month = (FORMATS.months || [])[d.getMonth()] || two(d.getMonth() + 1);
    return d.getDate() + " " + month + " " + d.getFullYear() + ", " + time;
  }

  // Puts text in an element; parts between backticks go in <code>.
  function say(element, text) {
    element.replaceChildren();
    String(text).split("`").forEach((part, i) => {
      if (!part) return;
      if (i % 2) {
        const code = document.createElement("code");
        code.textContent = part;
        element.append(code);
      } else {
        element.append(document.createTextNode(part));
      }
    });
  }

  function fillList(list, items) {
    list.replaceChildren();
    for (const text of items) {
      const li = document.createElement("li");
      say(li, text);
      list.append(li);
    }
  }

  // A count as a number: grey when it is zero, in colour only when it asks for action.
  function count(element, n, tone) {
    element.textContent = n;
    element.classList.remove("zero", "act", "alarm");
    if (!n) element.classList.add("zero");
    else if (tone) element.classList.add(tone);
  }

  const TRIGGERS = ["schedule", "manual", "mcp", "watch", "reprocess"];
  const REASONS = ["low_confidence", "unknown_category", "category_removed", "moved_by_hand"];
  const MASKED = "<other>"; // a category the model wrote that is not configured: never shown

  // "4 unsure, suggested Work": the count first, one line per group.
  function reviewLines(groups) {
    return groups.map((g) => {
      const reason = REASONS.includes(g.reason) ? g.reason : "none";
      const line = tr("js.reason." + reason, { count: g.count });
      return g.suggested && g.suggested !== MASKED
        ? tr("js.suggested", { line: line, suggested: g.suggested })
        : line;
    });
  }

  function failedLines(groups) {
    return groups.map((g) =>
      tr(g.retried ? "js.failed_retried" : "js.failed_given_up", {
        count: g.count,
        error: FAILURES[g.error] || g.error,
      })
    );
  }

  function show(data) {
    const fresh = !data.database_exists;
    $("empty").hidden = !fresh;
    $("cards").hidden = fresh;
    if (fresh) {
      $("summary").textContent = tr("js.fresh"); // the lede stays; the card says the rest
      return;
    }
    // The most urgent first: Due before Review when something is overdue.
    const dueCard = $("due-card");
    const reviewCard = $("review-card");
    if (data.due && data.due.overdue) dueCard.after(reviewCard);
    else reviewCard.after(dueCard);

    // What needs you, most urgent first, each part a link to where it is: "1 overdue,
    // 5 to review, 1 failed". Made as plain elements, the words from the page.
    const parts = [];
    const overdue = data.due ? data.due.overdue : 0;
    if (overdue) parts.push([tr("js.part_overdue", { count: overdue }), "/due?overdue=1"]);
    if (data.review.total) parts.push([tr("js.part_review", { count: data.review.total }), "/review"]);
    if (data.failed.total) parts.push([tr("js.part_failed", { count: data.failed.total }), "/activity#failed"]);
    const summary = $("summary");
    summary.replaceChildren();
    if (!parts.length) {
      summary.textContent = tr("js.nothing_waits");
    } else {
      const [before, after] = tr("js.waiting_parts", { parts: "\u0000" }).split("\u0000");
      summary.append(document.createTextNode(before));
      parts.forEach(([words, href], i) => {
        if (i) summary.append(document.createTextNode(", "));
        const link = document.createElement("a");
        link.href = href;
        link.textContent = words;
        summary.append(link);
      });
      summary.append(document.createTextNode(after || ""));
    }

    count($("review-total"), data.review.total); // in ink: red is for overdue and failed
    const oldest = data.review.oldest_days;
    $("review-note").textContent =
      oldest === null ? tr("js.nothing_to_review") : oldest === 0 ? tr("js.oldest_today") :
      tr("js.oldest_days", { count: oldest });
    fillList($("review-groups"), reviewLines(data.review.groups));
    $("review-go").hidden = data.review.total === 0;

    count($("failed-total"), data.failed.total, "alarm");
    $("failed-note").textContent = data.failed.total ? "" : tr("js.nothing_failed");
    $("failed-note").hidden = data.failed.total > 0;
    fillList($("failed-groups"), failedLines(data.failed.groups));
    $("failed-go").hidden = data.failed.total === 0;

    if (data.due) {
      const due = data.due.upcoming + data.due.overdue;
      count($("due-total"), due); // in ink; what is overdue gets a red badge of its own
      $("due-note").textContent = tr("js.due_note", {
        overdue: data.due.overdue,
        upcoming: data.due.upcoming,
        days: tr("js.days", { count: data.due.within_days }),
      });
    } else {
      count($("due-total"), 0);
      $("due-note").textContent = tr("js.due_after_run");
    }

    count($("sensitive"), data.sensitive);
    $("sensitive-note").textContent = tr("js.sensitive_note", { count: data.sensitive });
    count($("duplicates"), data.duplicates);

    const run = data.last_run;
    $("last-run").textContent = run
      ? tr("js.last_run_did", {
          when: when(run.finished_at),
          trigger: TRIGGERS.includes(run.trigger) ? tr("js.trigger." + run.trigger) : run.trigger,
          // only what it did: "3 organized, 1 failed", never "0 to review" beside the
          // five that wait in Review
          done: (
            [
              run.organized ? tr("activity.organized", { count: run.organized }) : "",
              run.review ? tr("activity.to_review", { count: run.review }) : "",
              run.failed ? tr("activity.failed", { count: run.failed }) : "",
            ].filter(Boolean).join(", ") || tr("activity.no_files")
          ),
          cost: money(run.cost_usd, false),
        })
      : tr("js.none_yet");

    // The schedule, and where to set it when it is not running.
    const s = data.schedule;
    let fix = false;
    if (!s.installed) {
      $("next-run").textContent = tr("js.not_scheduled");
      fix = true;
    } else if (s.mode === "watch") {
      $("next-run").textContent = s.loaded ? tr("js.watching") : tr("js.watch_not_loaded");
      fix = !s.loaded;
    } else if (s.next_run) {
      $("next-run").textContent =
        s.mode === "both" ? tr("js.next_and_watch", { when: when(s.next_run) }) : when(s.next_run);
    } else {
      $("next-run").textContent = tr("js.not_loaded");
      fix = true;
    }
    $("set-schedule").hidden = !fix;

    const t = data.today;
    const cost = money(t.automatic_cost_usd, false);
    $("today").textContent =
      t.cap_usd === null
        ? tr("js.today", { cost })
        : tr(t.cap_reached ? "js.today_cap_reached" : "js.today_cap", { cost, cap: usd(t.cap_usd, 2) });
    // This month to the cent; the exact sum in the title.
    $("month").textContent = data.month.runs_without_cost
      ? tr("js.month_unpriced", {
          cost: money(data.month.cost_usd, false),
          runs: tr("js.runs", { count: data.month.runs_without_cost }),
        })
      : money(data.month.cost_usd, false);
    $("month").title = money(data.month.cost_usd, true);
  }

  async function load() {
    const summary = $("summary");
    summary.classList.remove("error");
    try {
      const response = await fetch("/api/v1/status", {
        credentials: "same-origin",
        headers: { Accept: "application/json" },
      });
      if (response.status === 401) {
        window.location.reload();
        return;
      }
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || response.statusText);
      show(data);
    } catch (error) {
      summary.hidden = false;
      say(summary, tr("js.unreadable", { error: error.message }));
      summary.classList.add("error");
    }
  }

  document.addEventListener("DOMContentLoaded", () => {
    $("refresh").addEventListener("click", load);
    load();
  });
})();
