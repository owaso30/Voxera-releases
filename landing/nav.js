/**
 * Mobile header: in-flow disclosure menu (no overlay).
 * Button uses aria-expanded / aria-controls; Escape closes and restores focus.
 */
(function () {
  document.documentElement.classList.add("js-nav");
  var toggle = document.querySelector(".nav-toggle");
  var panel = document.getElementById("site-menu");
  if (!toggle || !panel) return;

  function isOpen() {
    return toggle.getAttribute("aria-expanded") === "true";
  }

  function setOpen(open) {
    toggle.setAttribute("aria-expanded", open ? "true" : "false");
    panel.classList.toggle("is-open", open);
  }

  toggle.addEventListener("click", function () {
    setOpen(!isOpen());
  });

  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && isOpen()) {
      setOpen(false);
      toggle.focus();
    }
  });

  panel.querySelectorAll("a").forEach(function (link) {
    link.addEventListener("click", function () {
      setOpen(false);
    });
  });

  var mq = window.matchMedia("(min-width: 900px)");
  function onWide(e) {
    if (e.matches) setOpen(false);
  }
  if (mq.addEventListener) mq.addEventListener("change", onWide);
  else if (mq.addListener) mq.addListener(onWide);
})();
