import { app } from "electron";
import { ChildProcessWithoutNullStreams, spawn } from "node:child_process";
import { createInterface } from "node:readline";
import { existsSync } from "node:fs";
import path from "node:path";

type JsonValue = null | boolean | number | string | JsonValue[] | { [k: string]: JsonValue };

type Pending = {
  resolve: (v: Record<string, JsonValue>) => void;
  reject: (e: Error) => void;
  timer: NodeJS.Timeout;
};

export type EngineEventHandler = (payload: Record<string, JsonValue>) => void;

export type EngineIpcOptions = {
  /** true = 配布物（PyInstaller onedir）。false = 開発時の `electron` 直起動 */
  isPackaged: boolean;
};

export class EngineIpc {
  private child: ChildProcessWithoutNullStreams | null = null;
  private pending = new Map<number, Pending>();
  private nextId = 1;

  constructor(
    private readonly appRoot: string,
    private readonly resourceDir: string,
    private readonly onEvent: EngineEventHandler,
    private readonly options: EngineIpcOptions,
  ) {}

  async start(): Promise<void> {
    if (this.child) return;
    const cmd = this.resolveEngineCommand();
    const useVenv = cmd.args.length > 0;
    const cwd = useVenv ? this.appRoot : path.dirname(cmd.bin);
    const dataRoot = this.options.isPackaged
      ? app.getPath("userData")
      : this.appRoot;
    const env = {
      ...process.env,
      VOXERA_APP_ROOT: dataRoot,
      PYTHONIOENCODING: "utf-8",
      PYTHONUTF8: "1",
    };
    this.child = spawn(cmd.bin, cmd.args, {
      cwd,
      env,
      stdio: ["pipe", "pipe", "pipe"],
      windowsHide: true,
    });

    const rl = createInterface({ input: this.child.stdout });
    rl.on("line", (line) => {
      let msg: Record<string, JsonValue>;
      try {
        msg = JSON.parse(line) as Record<string, JsonValue>;
      } catch {
        return;
      }
      if (msg.event === "cmd_reply" && typeof msg.id === "number") {
        const p = this.pending.get(msg.id);
        if (p) {
          clearTimeout(p.timer);
          this.pending.delete(msg.id);
          p.resolve(msg);
        }
        return;
      }
      this.onEvent(msg);
    });

    this.child.on("exit", () => {
      this.child = null;
      for (const [id, p] of this.pending) {
        clearTimeout(p.timer);
        p.reject(new Error(`engine stopped before reply (${id})`));
      }
      this.pending.clear();
      this.onEvent({ event: "engine_stopped" });
    });
  }

  /** アプリ終了時に子プロセス（Python 等）を落とし、ゾンビ化やポート掴みを防ぐ。 */
  stop(): void {
    if (!this.child) return;
    const ch = this.child;
    this.child = null;
    for (const p of this.pending.values()) {
      clearTimeout(p.timer);
      p.reject(new Error("engine stopped"));
    }
    this.pending.clear();
    try {
      ch.kill("SIGTERM");
    } catch {
      /* ignore */
    }
  }

  async request(
    cmd: string,
    timeoutMs = 30_000,
    payload?: Record<string, JsonValue>,
  ): Promise<Record<string, JsonValue>> {
    if (!this.child) {
      await this.start();
    }
    if (!this.child) {
      throw new Error("engine not started");
    }
    const id = this.nextId++;
    const req: Record<string, JsonValue> = { cmd, id };
    if (payload) {
      for (const [k, v] of Object.entries(payload)) req[k] = v;
    }
    const line = `${JSON.stringify(req)}\n`;
    return new Promise<Record<string, JsonValue>>((resolve, reject) => {
      const timer = setTimeout(() => {
        this.pending.delete(id);
        reject(new Error("engine request timeout"));
      }, Math.max(100, timeoutMs));
      this.pending.set(id, { resolve, reject, timer });
      this.child!.stdin.write(line, (err) => {
        if (!err) return;
        clearTimeout(timer);
        this.pending.delete(id);
        reject(err);
      });
    });
  }

  private resolveEngineCommand(): { bin: string; args: string[] } {
    const engineMain = path.join(this.appRoot, "engine_main.py");
    const venvDir = process.platform === "win32" ? ["venv", "Scripts"] : ["venv", "bin"];
    const py = process.platform === "win32" ? "python.exe" : "python";
    const venvPython = path.join(this.appRoot, ...venvDir, py);

    // 開発: Electron は NODE_ENV=development にならないことが多い。`app.isPackaged === false` のとき
    // リポジトリ venv + engine_main.py を最優先する。
    if (!this.options.isPackaged) {
      if (existsSync(venvPython) && existsSync(engineMain)) {
        return { bin: venvPython, args: [engineMain] };
      }
    }

    const exe = process.platform === "win32" ? "Voxera.exe" : "voxera-engine";
    const candidates = [
      path.join(this.resourceDir, "voxera-engine", exe),
      path.join(path.dirname(process.execPath), "voxera-engine", exe),
      // 独自ビルドの出力に合わせたフォールバック（ローカル検証用）
      path.join(this.appRoot, "target", "release", "voxera-engine", exe),
    ];
    const hit = candidates.find((p) => existsSync(p));
    if (hit) {
      return { bin: hit, args: [] };
    }
    if (!this.options.isPackaged && !existsSync(venvPython)) {
      throw new Error(
        `Dev engine: Python not found at ${venvPython}. Create venv at repo root and pip install, or build voxera-engine to target/release/voxera-engine/`,
      );
    }
    throw new Error(`Engine binary not found. checked: ${candidates.join(", ")}`);
  }
}
