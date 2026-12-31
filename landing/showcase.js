/**
 * Product stage: scene tabs and in-window states.
 * Applies hiding only after tabs, panels, and state buttons are found and wired.
 * If init fails, the base HTML remains readable in document order.
 */
(function () {
  var root = document.querySelector("[data-showcase]");
  if (!root) return;

  try {
    var tablist = root.querySelector("[data-stage-tablist]");
    var tabs = Array.prototype.slice.call(root.querySelectorAll("[data-stage-tab]"));
    var panels = Array.prototype.slice.call(root.querySelectorAll("[data-stage-panel]"));
    var live = root.querySelector("[data-stage-live]");

    if (!tablist || tabs.length !== 3 || panels.length !== 3) return;

    var i;
    for (i = 0; i < tabs.length; i++) {
      if (!tabs[i] || !panels[i]) return;
      if (!panels[i].querySelector("[data-state-group]")) return;
    }

    function announce(text) {
      if (live) live.textContent = text;
    }

    function panelByTab(tab) {
      var id = tab.getAttribute("aria-controls");
      return id ? document.getElementById(id) : null;
    }

    function setTab(tab, opts) {
      var activate = !opts || opts.activate !== false;
      var focus = !opts || opts.focus !== false;
      var n;
      if (activate) {
        for (n = 0; n < tabs.length; n++) {
          var selected = tabs[n] === tab;
          tabs[n].setAttribute("aria-selected", selected ? "true" : "false");
          tabs[n].tabIndex = selected ? 0 : -1;
          var panel = panelByTab(tabs[n]);
          if (panel) {
            if (selected) panel.removeAttribute("hidden");
            else panel.setAttribute("hidden", "");
          }
        }
        announce(tab.textContent.replace(/\s+/g, " ").trim());
      }
      if (focus) tab.focus();
    }

    function tabIndex(tab) {
      return tabs.indexOf(tab);
    }

    tablist.addEventListener("keydown", function (e) {
      var current = document.activeElement;
      if (tabs.indexOf(current) === -1) return;
      var idx = tabIndex(current);
      var next = null;
      if (e.key === "ArrowRight" || e.key === "ArrowDown") {
        next = tabs[(idx + 1) % tabs.length];
      } else if (e.key === "ArrowLeft" || e.key === "ArrowUp") {
        next = tabs[(idx - 1 + tabs.length) % tabs.length];
      } else if (e.key === "Home") {
        next = tabs[0];
      } else if (e.key === "End") {
        next = tabs[tabs.length - 1];
      } else if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        setTab(current, { activate: true, focus: true });
        return;
      }
      if (next) {
        e.preventDefault();
        next.focus();
      }
    });

    tabs.forEach(function (tab) {
      tab.addEventListener("click", function () {
        setTab(tab, { activate: true, focus: true });
      });
    });

    panels.forEach(function (panel) {
      var group = panel.querySelector("[data-state-group]");
      var buttons = Array.prototype.slice.call(group.querySelectorAll("[data-state]"));
      if (!buttons.length) throw new Error("state buttons");

      function setState(btn) {
        var n;
        for (n = 0; n < buttons.length; n++) {
          var on = buttons[n] === btn;
          buttons[n].setAttribute("aria-pressed", on ? "true" : "false");
        }
        panel.setAttribute("data-state", btn.getAttribute("data-state"));
        announce(btn.textContent.replace(/\s+/g, " ").trim());
      }

      buttons.forEach(function (btn) {
        btn.addEventListener("click", function () {
          setState(btn);
        });
      });
    });

    tablist.removeAttribute("hidden");
    root.querySelectorAll("[data-state-group]").forEach(function (group) {
      group.removeAttribute("hidden");
    });
    root.querySelectorAll(".stage-states-static").forEach(function (el) {
      el.hidden = true;
    });

    document.documentElement.classList.add("js-showcase");
    setTab(tabs[0], { activate: true, focus: false });
  } catch (err) {
    document.documentElement.classList.remove("js-showcase");
  }
})();
