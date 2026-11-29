// The Settings page: says when its one form has unsaved changes (#117).
//
// Progressive enhancement only. Without this script the page is complete: one form,
// the Save bar always there, Save works, Discard is a plain form reset. The script
// only adds state: it compares each field with the value the page was served with,
// and while one differs the bar says so (in words from the page, never its own), the
// changed sections are marked in the section list, Save becomes the filled button,
// and leaving the page asks first (not when leaving by Save). It also marks, in the
// section list, the section in view (an IntersectionObserver: a class and
// aria-current on the list's links, nothing else).
//
// What a page script may do (docs/architecture.md, "page scripts"): read form values,
// toggle classes and attributes, set text with textContent, create plain elements.
// Never an HTML sink (the CSP requires Trusted Types), never a network request,
// never storage, never a submit of its own, never a field's value (Discard is the
// user's reset), never the token or the pin.
"use strict";

(function () {
  const form = document.getElementById("settings");
  const state = document.getElementById("save-state");
  const said = document.getElementById("save-said"); // the live region, never hidden
  if (!form || !state) return;
  const bar = form.querySelector(".save-bar");
  // After a refused Save the fields hold what was typed, not the file's values: the
  // server gives the file's values (data, as JSON in an attribute), and each field is
  // compared with those instead, so typing one back to the file's value clears it.
  let file = null;
  try {
    file = form.dataset.file ? JSON.parse(form.dataset.file) : null;
  } catch (error) {
    file = null;
  }
  // A bar served dirty (a refused Save) is hidden only once the file's values could be
  // read: without them the comparison is with what was typed, and would call it clean.
  const trusted = !bar.classList.contains("is-dirty") || file !== null;

  // What was served: each field's value or whether it is on.
  function fields() {
    return Array.from(form.elements).filter(
      (e) => e.name && e.type !== "hidden" && e.type !== "submit" && e.type !== "reset" && e.type !== "button"
    );
  }

  function changed(e) {
    if (file) {
      const had = file[e.name] || [];
      if (e.type === "checkbox" || e.type === "radio") return e.checked !== had.includes(e.value);
      return e.value !== (had[0] || "");
    }
    if (e.type === "checkbox" || e.type === "radio") return e.checked !== e.defaultChecked;
    if (e.tagName === "SELECT") {
      return Array.from(e.options).some((o) => o.selected !== o.defaultSelected);
    }
    return e.value !== e.defaultValue;
  }

  // The words come from the page (the catalogue, in its language), as data attributes.
  // ``section``: the one section every change is in, by its heading ("1 unsaved
  // change in What flib reads and sends"); null when they are in several.
  function say(count, section) {
    const one = section ? state.dataset.dirtyOneIn : state.dataset.dirtyOne;
    const other = section ? state.dataset.dirtyOtherIn : state.dataset.dirtyOther;
    const words =
      count === 0
        ? state.dataset.clean
        : (count === 1 ? one : other).replace("{count}", String(count)).replace("{section}", section || "");
    state.textContent = words;
    if (said && said.textContent !== words) said.textContent = words;
  }

  // A mark beside each changed section in the section list, with words for a screen
  // reader ("changed"), made as plain elements.
  function mark(keys) {
    for (const link of document.querySelectorAll("nav.toc a[href^='#s-']")) {
      const key = link.getAttribute("href").slice(3);
      let note = link.querySelector(".changed-mark");
      if (keys.has(key)) {
        if (!note) {
          note = document.createElement("span");
          note.className = "changed-mark";
          const words = document.createElement("span");
          words.className = "sr-only";
          words.textContent = " " + state.dataset.changed;
          note.append(words);
          link.append(note);
        }
      } else if (note) {
        note.remove();
      }
    }
  }

  let dirty = false;
  let leaving = false; // by Save, or by Discard when it is a link back to the file

  function update() {
    const keys = new Set();
    const names = new Set(); // how many changes: a field, or a group of radios, once
    for (const e of fields()) {
      if (!changed(e)) continue;
      names.add(e.name);
      const section = e.closest("section.settings");
      if (section && section.id.startsWith("s-")) keys.add(section.id.slice(2));
    }
    dirty = names.size > 0;
    mark(keys);
    if (!dirty && !trusted) {
      dirty = true; // as served: unsaved, the bar and its words stay
      return;
    }
    let section = null;
    if (keys.size === 1) {
      const heading = document.getElementById("h-" + keys.values().next().value);
      section = heading ? heading.textContent : null;
    }
    say(names.size, section);
    bar.classList.toggle("is-dirty", dirty);
    bar.classList.toggle("is-clean", !dirty);
  }

  form.addEventListener("input", update);
  form.addEventListener("change", update);
  // Discard is the form's own reset; the fields change after this event.
  form.addEventListener("reset", () => window.setTimeout(update, 0));
  // Leaving by Save asks nothing; if the page is still here a moment later (the submit
  // was stopped, or failed), or comes back from the history, leaving asks again.
  function leave() {
    leaving = true;
    window.setTimeout(() => {
      leaving = false;
    }, 4000);
  }
  form.addEventListener("submit", leave);
  for (const link of bar.querySelectorAll("a[href]")) link.addEventListener("click", leave);
  window.addEventListener("pageshow", () => {
    leaving = false;
    update(); // a page shown again from the history: its fields may differ from before
  });
  window.addEventListener("beforeunload", (event) => {
    if (dirty && !leaving) {
      event.preventDefault();
      event.returnValue = "";
    }
  });
  update();

  // The section in view, marked in the section list (aria-current="location"); on a
  // phone the chip strip scrolls to show it. Only attributes and the strip's own scroll
  // position change: nothing is written in a field, nothing is sent or stored.
  const links = new Map();
  for (const link of document.querySelectorAll("nav.toc a[href^='#s-']")) {
    links.set(link.getAttribute("href").slice(1), link);
  }
  const visible = new Set();
  function here() {
    let current = null;
    for (const section of document.querySelectorAll("section.settings[id^='s-']")) {
      if (visible.has(section.id)) {
        current = section.id;
        break; // the first one in the page's order that is in view
      }
    }
    if (current === null) return;
    for (const [id, link] of links) {
      if (id === current) {
        link.setAttribute("aria-current", "location");
        const strip = link.closest("ol");
        const item = link.parentElement;
        if (strip && item && strip.scrollWidth > strip.clientWidth) {
          const left = item.offsetLeft - strip.offsetLeft;
          if (left < strip.scrollLeft || left + item.offsetWidth > strip.scrollLeft + strip.clientWidth) {
            strip.scrollLeft = Math.max(0, left - 16);
          }
        }
      } else {
        link.removeAttribute("aria-current");
      }
    }
  }
  if ("IntersectionObserver" in window && links.size) {
    const watch = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) visible.add(entry.target.id);
          else visible.delete(entry.target.id);
        }
        here();
      },
      { rootMargin: "-20% 0px -55% 0px" } // the band a reader looks at
    );
    for (const section of document.querySelectorAll("section.settings[id^='s-']")) {
      watch.observe(section);
    }
  }
})();
