/**
 * ブラウザの KeyboardEvent → engine / keyboard ライブラリが期待する
 * hotkey_modifier + hotkey_key（settings.json）へ変換。
 */

const MOD_LABELS: Record<string, string> = {
  "left windows": "Win",
  "left ctrl": "Ctrl",
  "left alt": "Alt",
  "right alt": "Alt",
  "right ctrl": "Ctrl",
  "left shift": "Shift",
  "right shift": "Shift",
};

const KEY_LABELS: Record<string, string> = {
  "left windows": "Win",
  "left ctrl": "Ctrl",
  "left alt": "Alt",
  "right alt": "AltGr",
  "right ctrl": "Ctrl",
  "left shift": "Shift",
  "right shift": "Shift",
  f1: "F1",
  f2: "F2",
  f3: "F3",
  f4: "F4",
  f5: "F5",
  f6: "F6",
  f7: "F7",
  f8: "F8",
  f9: "F9",
  f10: "F10",
  f11: "F11",
  f12: "F12",
  space: "Space",
  tab: "Tab",
  escape: "Esc",
  caps_lock: "Caps",
  enter: "Enter",
  backspace: "Bksp",
  delete: "Del",
  up: "↑",
  down: "↓",
  left: "←",
  right: "→",
  home: "Home",
  end: "End",
  page_up: "PgUp",
  page_down: "PgDn",
};

/** Physical code → settings の hotkey_key 名（keyboard 側と揃える） */
function codeToKeyName(code: string): string | null {
  const m: Record<string, string> = {
    Space: "space",
    Tab: "tab",
    Enter: "enter",
    NumpadEnter: "enter",
    Escape: "escape",
    Backspace: "backspace",
    Delete: "delete",
    CapsLock: "caps_lock",
    ShiftLeft: "left shift",
    ShiftRight: "right shift",
    ControlLeft: "left ctrl",
    ControlRight: "right ctrl",
    AltLeft: "left alt",
    AltRight: "right alt",
    MetaLeft: "left windows",
    MetaRight: "left windows",
    ArrowUp: "up",
    ArrowDown: "down",
    ArrowLeft: "left",
    ArrowRight: "right",
    Home: "home",
    End: "end",
    PageUp: "page_up",
    PageDown: "page_down",
    F1: "f1",
    F2: "f2",
    F3: "f3",
    F4: "f4",
    F5: "f5",
    F6: "f6",
    F7: "f7",
    F8: "f8",
    F9: "f9",
    F10: "f10",
    F11: "f11",
    F12: "f12",
  };
  if (m[code]) return m[code];
  if (/^Key[A-Z]$/.test(code)) return code.slice(3).toLowerCase();
  if (/^Digit[0-9]$/.test(code)) return code.slice(5);
  if (code === "Minus") return "-";
  if (code === "Equal") return "=";
  if (code === "BracketLeft") return "[";
  if (code === "BracketRight") return "]";
  if (code === "Backslash") return "\\";
  if (code === "Semicolon") return ";";
  if (code === "Quote") return "'";
  if (code === "Comma") return ",";
  if (code === "Period") return ".";
  if (code === "Slash") return "/";
  if (code === "Backquote") return "`";
  return null;
}

function isMetaCode(code: string): boolean {
  return code === "MetaLeft" || code === "MetaRight";
}
function isCtrlCode(code: string): boolean {
  return code === "ControlLeft" || code === "ControlRight";
}
function isAltCode(code: string): boolean {
  return code === "AltLeft" || code === "AltRight";
}
function isShiftCode(code: string): boolean {
  return code === "ShiftLeft" || code === "ShiftRight";
}

export interface HotkeyParsed {
  modifier: string;
  key: string;
}

/** 修飾キー単体を「キー」として割り当てる場合（modifier なし・key が Win/Ctrl/Alt/Shift） */
const MODIFIER_KEY_NAMES_AS_PRIMARY = new Set([
  "left windows",
  "left ctrl",
  "right ctrl",
  "left alt",
  "right alt",
  "left shift",
  "right shift",
]);

/** Set shortcut 時、まだ2つ目を待つべき「修飾キーだけ押した」状態か */
export function isModifierOnlyBinding(parsed: HotkeyParsed): boolean {
  return !(parsed.modifier || "").trim() && MODIFIER_KEY_NAMES_AS_PRIMARY.has(parsed.key);
}

/** KeyboardEvent.code → 修飾キー単体割り当て（modifier なし） */
export function soloBindingFromModifierCode(code: string): HotkeyParsed | null {
  const m: Record<string, HotkeyParsed> = {
    ShiftLeft: { modifier: "", key: "left shift" },
    ShiftRight: { modifier: "", key: "right shift" },
    ControlLeft: { modifier: "", key: "left ctrl" },
    ControlRight: { modifier: "", key: "right ctrl" },
    AltLeft: { modifier: "", key: "left alt" },
    AltRight: { modifier: "", key: "right alt" },
    MetaLeft: { modifier: "", key: "left windows" },
    MetaRight: { modifier: "", key: "left windows" },
  };
  return m[code] ?? null;
}

/**
 * 1キー: 修飾なしでそのキーだけ。
 * 2キー: 修飾キー＋別キー（同時押し）。修飾は Meta > Ctrl > Alt > Shift の優先で1つだけ採用。
 */
export function parseHotkeyFromKeyboardEvent(e: KeyboardEvent): HotkeyParsed | null {
  const code = e.code;
  const keyName = codeToKeyName(code);
  if (keyName === null) return null;

  const metaDown = isMetaCode(code);
  const ctrlDown = isCtrlCode(code);
  const altDown = isAltCode(code);
  const shiftDown = isShiftCode(code);

  // 修飾キー単体（他に修飾が押されていない）
  if (metaDown && !e.shiftKey && !e.ctrlKey && !e.altKey) {
    return { modifier: "", key: "left windows" };
  }
  if (ctrlDown && !e.metaKey && !e.shiftKey && !e.altKey) {
    return { modifier: "", key: code === "ControlLeft" ? "left ctrl" : "right ctrl" };
  }
  if (altDown && !e.metaKey && !e.ctrlKey && !e.shiftKey) {
    return { modifier: "", key: code === "AltLeft" ? "left alt" : "right alt" };
  }
  if (shiftDown && !e.metaKey && !e.ctrlKey && !e.altKey) {
    return { modifier: "", key: code === "ShiftLeft" ? "left shift" : "right shift" };
  }

  let modifier = "";
  if (e.metaKey && !metaDown) modifier = "left windows";
  else if (e.ctrlKey && !ctrlDown) modifier = "left ctrl";
  else if (e.altKey && !altDown) modifier = "left alt";
  else if (e.shiftKey && !shiftDown) modifier = "left shift";

  return { modifier, key: keyName };
}

export function formatHotkeyDisplay(modifier: string, key: string): string {
  const m = (modifier || "").trim();
  const k = (key || "").trim();
  const kd = KEY_LABELS[k] ?? k;
  if (!m) return kd;
  return `${MOD_LABELS[m] ?? m}+${kd}`;
}

function hotkeyKeyset(modifier: string, key: string): Set<string> {
  const keys = new Set<string>();
  const mod = (modifier || "").trim().toLowerCase();
  const act = (key || "").trim().toLowerCase();
  if (mod) keys.add(mod);
  if (act) keys.add(act);
  return keys;
}

function isSubset(left: Set<string>, right: Set<string>): boolean {
  for (const item of left) {
    if (!right.has(item)) return false;
  }
  return left.size > 0;
}

export function hotkeysConflict(
  leftModifier: string,
  leftKey: string,
  rightModifier: string,
  rightKey: string,
): boolean {
  if (!(leftKey || "").trim() || !(rightKey || "").trim()) return false;
  const left = hotkeyKeyset(leftModifier, leftKey);
  const right = hotkeyKeyset(rightModifier, rightKey);
  if (left.size === right.size && isSubset(left, right)) return true;
  return isSubset(left, right) || isSubset(right, left);
}
