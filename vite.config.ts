import { defineConfig } from "vite";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = dirname(fileURLToPath(import.meta.url));

/** Vite dev サーバを LAN 上のデバイスから使う場合に設定（未設定なら localhost のみ） */
const devHost = process.env.VITE_DEV_HOST;

const isDebug = process.env.VOXERA_VITE_DEBUG === "1";

export default defineConfig(async () => ({
  base: "./", // loadFile (file://); default "/" breaks asset resolution
  clearScreen: false,
  server: {
    port: 1420,
    strictPort: true,
    host: devHost || false,
    // Electron の BrowserWindow が http://localhost:1420 を開くとき、既定 HMR で OK（LAN 越しは VITE_DEV_HOST）
    hmr: devHost
      ? { protocol: "ws", host: devHost, port: 1421, clientPort: 1421 }
      : { overlay: true },
  },
  build: {
    // ルート dist は作らず desktop-electron/dist のみ。直後の tsc で main.js 等を足す（ビルド順は package.json）
    outDir: resolve(__dirname, "desktop-electron/dist"),
    minify: isDebug ? false : "esbuild",
    sourcemap: isDebug,
    rollupOptions: {
      input: {
        main: resolve(__dirname, "index.html"),
        float: resolve(__dirname, "float.html"),
      },
    },
  },
}));
