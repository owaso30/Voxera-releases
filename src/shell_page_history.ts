import { invoke } from "./platform_api";
import { S } from "./strings";
import { shell } from "./shell_state";
import { el, saveHistoryData } from "./shell_helpers";

export function renderHistory(container: HTMLElement) {
  container.innerHTML = "";
  if (!shell.accountSignedIn) {
    const wrap = el("div", "panel spc-panel panel--settings-subpage");
    wrap.append(
      el("h1", "panel-title", S.historyTitle),
      el("p", "hint", S.settingsLockedHint),
    );
    container.append(wrap);
    return;
  }
  const wrap = el("div", "panel spc-panel panel--settings-subpage");
  wrap.append(
    el("h1", "panel-title", S.historyTitle),
    el("p", "settings-panel-lead", S.settingsHistoryPanelLead),
  );
  const reportLead = el(
    "p",
    "settings-card-subtitle hist-report-lead",
    S.historySafetyLead,
  );
  const headHist = el("div", "spc-card__head");
  const iconHist = el("div", "spc-card__icon");
  iconHist.innerHTML =
    '<svg class="spc-card__icon-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9" /><path d="M12 7v5l3 2" /><path d="M3 12a9 9 0 0 0 1.1 4" /></svg>';
  const headTextHist = el("div", "spc-card__head-text");
  headTextHist.append(
    el("div", "settings-card-title", S.settingsHistoryCardTitle),
  );
  const clr = el("button", "btn danger hist-head-clear", S.historyClear);
  clr.addEventListener("click", async () => {
    if (!confirm(S.historyConfirmClear)) return;
    await saveHistoryData([]);
    renderHistory(container);
  });
  headHist.append(iconHist, headTextHist, clr);
  const bodyHist = el("div", "spc-card-body spc-card-body--history");
  const list = el("div", "hist-list");
  const listScrollH = el("div", "hist-list-scroll");
  listScrollH.append(list);
  const entries = [...shell.historyEntries].reverse();
  const reportAddress = "contact@voxera-voiceapp.com";
  function reportHistoryEntry(item: Record<string, string>) {
    const subject = "Voxera report: AI output review";
    const output = (item.output_text || "").trim();
    // Some mail clients become unstable with very long mailto URLs.
    // Keep body compact and ASCII-friendly.
    const excerpt = output.length > 700 ? `${output.slice(0, 700)}...` : output;
    const body = [
      "Please review this AI-generated output.",
      "",
      "=== Please fill in ===",
      "Issue category (choose one):",
      "- Harmful / unsafe content",
      "- Sensitive or personal information",
      "- Dangerous or incorrect suggestion",
      "- Other:",
      "",
      "What happened? (required):",
      "[Write details here]",
      "",
      "=== Auto-attached reference (no input needed) ===",
      "App context:",
      `Type: ${item.type || ""}`,
      `Timestamp: ${item.timestamp || ""}`,
      "",
      "Output text (trimmed):",
      excerpt || "(empty)",
    ].join("\n");
    const mailto = `mailto:${reportAddress}?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`;
    void invoke("open_external_url", { url: mailto });
  }
  if (entries.length === 0) {
    list.append(el("div", "hint", S.historyNoEntries));
  }
  for (const e of entries) {
    const item = e as Record<string, string>;
    const card = el("div", "hist-card");
    card.append(
      el("div", "hist-meta", `${item.type || ""} — ${item.timestamp || ""}`),
    );
    const out = el("pre", "hist-pre", item.output_text || "");
    const row = el("div", "hist-actions");
    const reportBtn = el("button", "btn secondary small", S.historyReportOutput);
    reportBtn.addEventListener("click", () => {
      reportHistoryEntry(item);
    });
    row.append(reportBtn);
    card.append(out, row);
    list.append(card);
  }
  bodyHist.append(reportLead, listScrollH);
  const cardHist = el("div", "settings-card spc-hero settings-card-elevated");
  cardHist.append(headHist, bodyHist);
  const stackHist = el("div", "settings-stack");
  stackHist.append(cardHist);
  wrap.append(stackHist);
  container.append(wrap);
}
