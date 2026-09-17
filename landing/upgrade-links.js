/**
 * Sets Upgrade to Pro hrefs from VOXERA_API_ORIGIN, or disables them when
 * VOXERA_UPGRADE_PRO_ENABLED is false (see site-config.js).
 */
(function () {
  var y = document.getElementById("y");
  if (y) {
    y.textContent = new Date().getFullYear();
  }

  function disableUpgradeProviderAnchors(nodes) {
    nodes.forEach(function (el) {
      el.setAttribute("href", "#");
      el.setAttribute("aria-disabled", "true");
      el.setAttribute("tabindex", "-1");
      el.classList.add("btn--disabled");
      el.addEventListener(
        "click",
        function (e) {
          e.preventDefault();
        },
        false
      );
    });
  }

  function disableUpgradeProLinks() {
    document.documentElement.classList.add("voxera-upgrade-off");
    disableUpgradeProviderAnchors(document.querySelectorAll("[data-voxera-upgrade-pro]"));
  }

  function enableUpgradeProLinks() {
    var base = window.VOXERA_API_ORIGIN || "https://voxera-api.owaso.workers.dev";
    var cbGoogle = encodeURIComponent(base + "/auth/google/web-callback");
    var cbMs = encodeURIComponent(base + "/auth/microsoft/web-callback");
    var hrefGoogle = base + "/auth/google/start?redirect_uri=" + cbGoogle;
    var hrefMicrosoft = base + "/auth/microsoft/start?redirect_uri=" + cbMs;
    document.querySelectorAll("[data-voxera-upgrade-pro]").forEach(function (a) {
      var prov = (a.getAttribute("data-voxera-upgrade-provider") || "google").toLowerCase();
      var href = prov === "microsoft" ? hrefMicrosoft : hrefGoogle;
      a.setAttribute("href", href);
    });
  }

  if (window.VOXERA_UPGRADE_PRO_ENABLED === false) {
    disableUpgradeProLinks();
    return;
  }
  enableUpgradeProLinks();
})();
