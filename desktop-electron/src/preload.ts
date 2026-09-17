import { contextBridge, ipcRenderer, type IpcRendererEvent } from "electron";

type EventMessage = {
  channel: string;
  payload: unknown;
};

const subs = new Map<string, Map<number, (payload: unknown) => void>>();

ipcRenderer.on("__voxera_event__", (_evt: IpcRendererEvent, msg: EventMessage) => {
  const channelSubs = subs.get(msg.channel);
  if (!channelSubs) return;
  for (const cb of channelSubs.values()) cb(msg.payload);
});

contextBridge.exposeInMainWorld("voxera", {
  invoke: (cmd: string, args?: Record<string, unknown>) =>
    ipcRenderer.invoke("__voxera_bridge__:invoke", cmd, args),
  listen: async (channel: string, cb: (event: { payload: unknown }) => void) => {
    const id = (await ipcRenderer.invoke("__voxera_bridge__:listen", channel)) as number;
    const channelSubs = subs.get(channel) ?? new Map<number, (payload: unknown) => void>();
    channelSubs.set(id, (payload) => cb({ payload }));
    subs.set(channel, channelSubs);
    return () => {
      void ipcRenderer.invoke("__voxera_bridge__:unlisten", channel, id);
      const current = subs.get(channel);
      if (!current) return;
      current.delete(id);
      if (current.size === 0) subs.delete(channel);
    };
  },
  getCurrentWindow: () => ({
    label: location.pathname.endsWith("float.html") ? "float" : "main",
    show: () => ipcRenderer.invoke("__voxera_bridge__:window", "show"),
    hide: () => ipcRenderer.invoke("__voxera_bridge__:window", "hide"),
    setFocus: () => ipcRenderer.invoke("__voxera_bridge__:window", "focus"),
  }),
});
