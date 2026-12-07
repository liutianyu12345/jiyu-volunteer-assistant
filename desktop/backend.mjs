import { createHash } from "node:crypto";
import { spawn } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import { parseEnv } from "node:util";

export const marker = "admissions-assistant";
export const protocol = 1;

export function projectId(root, platform = process.platform) {
  const normalized = platform === "win32" ? root.toLowerCase().replaceAll("/", "\\") : root;
  return createHash("sha256").update(normalized).digest("hex");
}

export function configuredOrigin(root, env = process.env) {
  const envPath = join(root, ".env");
  const settings = existsSync(envPath) ? parseEnv(readFileSync(envPath, "utf8")) : {};
  const port = env.APP_PORT ?? settings.APP_PORT ?? "8000";
  if (!/^\d{1,5}$/.test(port) || Number(port) < 1 || Number(port) > 65535) {
    throw new Error("APP_PORT 必须是 1 到 65535 之间的端口号。");
  }
  return "http://127.0.0.1:" + Number(port);
}

export async function checkBackend(origin, project, fetcher = fetch) {
  let response;
  try {
    response = await fetcher(origin + "/api/desktop/health", {
      redirect: "error",
      signal: AbortSignal.timeout(1700),
    });
  } catch (error) {
    if (error.cause?.code === "ECONNREFUSED") return "absent";
    throw new Error("无法确认端口上的服务身份，请检查本机服务后重试。", { cause: error });
  }

  const identity = response.ok ? await response.json().catch(() => null) : null;
  if (identity?.app !== marker || identity.protocol !== protocol || identity.project !== project) {
    return "conflict";
  }
  return identity.ui_ready === true ? "ready" : "unbuilt";
}

const officialHosts = new Set(["zs.nuist.edu.cn", "zs.cwxu.edu.cn", "zsb.suda.edu.cn", "www.jseea.cn", "github.com"]);

export function isExternalLinkAllowed(link, origin) {
  let url;
  try { url = new URL(link); } catch { return false; }
  if (url.username || url.password) return false;
  if (url.origin === origin) return /^\/mock\/[A-Za-z0-9_-]{32}$/.test(url.pathname);
  return url.protocol === "https:" && !url.port && officialHosts.has(url.hostname);
}

export const childRunning = child => child?.pid != null && child.exitCode === null && child.signalCode === null;

export function openBackend(root, origin, env = process.env) {
  const python = env.ADMISSIONS_PYTHON || join(root, ".venv", "Scripts", "python.exe");
  if (!existsSync(python)) throw new Error("找不到 Python 虚拟环境。请按 README 准备 .venv 和后端依赖。");
  const child = spawn(python, ["-m", "backend.desktop"], {
    cwd: root,
    env: { ...env, APP_PORT: new URL(origin).port || "80", PYTHONIOENCODING: "utf-8" },
    windowsHide: true,
    stdio: ["pipe", "ignore", "pipe"],
  });
  let errorText = "";
  child.startupDetails = () => errorText.trim();
  child.stderr.setEncoding("utf8");
  child.stderr.on("data", text => { errorText = (errorText + text).slice(-2000); });
  child.on("error", error => { errorText = error.message; });
  child.stdin.on("error", () => {});
  return child;
}

export async function stopBackend(child) {
  if (!childRunning(child)) return;
  const closed = new Promise(resolve => child.once("exit", resolve));
  child.stdin.end();
  const gracefullyClosed = await Promise.race([closed.then(() => true), delay(11_000, false, { ref: false })]);
  if (!gracefullyClosed && childRunning(child)) {
    child.kill();
    await Promise.race([closed, delay(1500, undefined, { ref: false })]);
  }
}
