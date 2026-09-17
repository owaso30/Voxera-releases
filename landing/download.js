/**
 * Windows: optional pinned WIN URL, else GitHub asset, else fallback release asset.
 */
(function () {
  function disablePlatformDownloads() {
    document.documentElement.classList.add("voxera-downloads-off");
    document.querySelectorAll("[data-download-win]").forEach(function (el) {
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

  if (window.VOXERA_DOWNLOADS_ENABLED === false) {
    disablePlatformDownloads();
    return;
  }

  var API = "https://api.github.com/repos/owaso30/Voxera-releases/releases/latest";
  var FALLBACK = "https://github.com/owaso30/Voxera-releases/releases/download/v1.0.0/Voxera-Setup-1.0.0.exe";

  var ow = (window.VOXERA_DOWNLOAD_WIN_URL || "").trim();

  function pickWin(assets) {
    var list = assets || [];
    var i;
    var a;
    var n;
    for (i = 0; i < list.length; i++) {
      a = list[i];
      n = (a.name || "").toLowerCase();
      if (n.endsWith(".exe") && /setup|install|installer/.test(n) && a.browser_download_url) {
        return a.browser_download_url;
      }
    }
    for (i = 0; i < list.length; i++) {
      a = list[i];
      n = (a.name || "").toLowerCase();
      if (n.endsWith(".exe") && a.browser_download_url) return a.browser_download_url;
    }
    return "";
  }

  function apply(winUrl) {
    var w = winUrl || FALLBACK;
    document.querySelectorAll("[data-download-win]").forEach(function (el) {
      el.setAttribute("href", w);
      el.setAttribute("rel", "noopener noreferrer");
    });
  }

  function finish(assets, releaseHtml) {
    var win = ow || pickWin(assets) || releaseHtml || FALLBACK;
    apply(win);
  }

  if (ow) {
    apply(ow);
    return;
  }

  fetch(API, {
    headers: {
      Accept: "application/vnd.github+json",
      "X-GitHub-Api-Version": "2022-11-28",
    },
  })
    .then(function (r) {
      if (!r.ok) throw new Error("releases api");
      return r.json();
    })
    .then(function (data) {
      finish(data.assets || [], data.html_url || FALLBACK);
    })
    .catch(function () {
      finish([], FALLBACK);
    });
})();
