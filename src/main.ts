/**
 * Vite エントリ: ウィンドウ label でシェル（設定）とフローティングバーを切り替える。
 * `index.html` / `float.html` から共通で読み込まれる。
 */
import { getCurrentWindow } from "./platform_api";

void (async () => {
  try {
    const label = getCurrentWindow().label;
    if (label === "float") {
      await import("./float_main");
    } else {
      await import("./shell_main");
    }
  } catch (e) {
    const msg = e instanceof Error ? e.message : String(e);
    document.body.innerHTML = "";
    const pre = document.createElement("pre");
    pre.setAttribute(
      "style",
      "padding:24px;white-space:pre-wrap;font:13px system-ui,sans-serif;background:#f8f0f0;color:#111;",
    );
    pre.textContent = `Voxera: failed to load UI bundle.\n\n${msg}\n\n(MSIX: missing assets or blocked script.)`;
    document.body.append(pre);
  }
})();
