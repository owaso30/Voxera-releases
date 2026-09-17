type EventCallback<T> = (event: { payload: T }) => void;
type Unlisten = () => void;

type CurrentWindowApi = {
  label: string;
  show(): Promise<void>;
  hide(): Promise<void>;
  setFocus(): Promise<void>;
};

type VoxeraBridge = {
  invoke<T = unknown>(cmd: string, args?: Record<string, unknown>): Promise<T>;
  listen<T = unknown>(
    channel: string,
    cb: EventCallback<T>,
  ): Promise<Unlisten>;
  getCurrentWindow(): CurrentWindowApi;
};

declare global {
  interface Window {
    voxera?: VoxeraBridge;
  }
}

function getBridge(): VoxeraBridge {
  if (!window.voxera) {
    throw new Error("Desktop bridge unavailable");
  }
  return window.voxera;
}

export async function invoke<T = unknown>(
  cmd: string,
  args?: Record<string, unknown>,
): Promise<T> {
  return getBridge().invoke<T>(cmd, args);
}

export async function listen<T = unknown>(
  channel: string,
  cb: EventCallback<T>,
): Promise<Unlisten> {
  return getBridge().listen<T>(channel, cb);
}

export function getCurrentWindow(): CurrentWindowApi {
  return getBridge().getCurrentWindow();
}
