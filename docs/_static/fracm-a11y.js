/* Accessibility fixes for pydata-sphinx-theme widgets (WCAG 2.1 AA, checked by tests/docs).
 *
 * 1. The version switcher's accessible name must contain its visible text (2.5.3 Label in
 *    Name): the theme labels it "Version switcher list" while it shows the version.
 * 2. The sidebar's expand/collapse toggles are <summary> elements without a name (4.1.2).
 * 3. The search button shows "Search" and a keyboard shortcut but is labelled "Search" only
 *    (2.5.3): it is labelled with the text it shows, which the theme adapts per platform.
 */
(function () {
  "use strict";

  function nameSwitchers() {
    document.querySelectorAll(".version-switcher__button").forEach(function (button) {
      var shown = button.textContent.replace(/\s+/g, " ").trim();
      button.setAttribute("aria-label", "Version " + shown + ", choose another version");
    });
  }

  function nameToggles() {
    document.querySelectorAll("summary").forEach(function (summary) {
      if (!summary.textContent.trim() && !summary.hasAttribute("aria-label")) {
        var link = summary.parentElement && summary.parentElement.parentElement
          ? summary.parentElement.parentElement.querySelector(":scope > a")
          : null;
        var topic = link ? link.textContent.trim() : "section";
        summary.setAttribute("aria-label", "Show or hide pages under " + topic);
      }
    });
  }

  function nameSearchButtons() {
    document.querySelectorAll(".search-button__button").forEach(function (button) {
      var text = button.textContent.replace(/\s+/g, " ").trim();
      if (text) {
        button.setAttribute("aria-label", text);
      }
    });
  }

  function start() {
    nameSearchButtons();
    nameSwitchers();
    nameToggles();
    var watch = { childList: true, characterData: true, subtree: true };
    document.querySelectorAll(".version-switcher__button").forEach(function (button) {
      new MutationObserver(nameSwitchers).observe(button, watch);
    });
    document.querySelectorAll(".search-button__button").forEach(function (button) {
      new MutationObserver(nameSearchButtons).observe(button, watch);
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start);
  } else {
    start();
  }
})();
