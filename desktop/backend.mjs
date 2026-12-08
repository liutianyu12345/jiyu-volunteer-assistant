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

// 河北相关官方来源 + 阳光高考 + 圆梦志愿（官网域名经核实为 ymzy.cn）+ github。
const officialHosts = new Set([
  "www.hebeea.edu.cn", "hebeea.edu.cn", "gk.hebeea.edu.cn", "file.hebeea.edu.cn",
  "gaokao.chsi.com.cn", "www.ymzy.cn", "ymzy.cn", "github.com",
]);

export function isExternalLinkAllowed(link, origin) {
  let url;
  try { url = new URL(link); } catch { return false; }
  if (url.username || url.password) return false;
  if (url.origin === origin) return /^\/(mock|hebei-mock)\/[A-Za-z0-9_-]{16,32}$/.test(url.pathname);
  return url.protocol === "https:" && !url.port && officialHosts.has(url.hostname);
}

// 保存对话框参数校验：defaultName 只允许文件名，禁止路径分隔符与非法字符。
export function validateSaveOptions(options) {
  if (!options || typeof options !== "object" || Array.isArray(options)) {
    throw new Error("保存参数无效。");
  }
  const { defaultName, filters } = options;
  if (typeof defaultName !== "string" || defaultName.length < 1 || defaultName.length > 200
    || /[\\/:*?"<>|\u0000-\u001f]/.test(defaultName)
    || defaultName === "." || defaultName === ".." || defaultName.trim() !== defaultName) {
    throw new Error("默认文件名无效：只能是文件名，不能包含路径。");
  }
  if (!Array.isArray(filters) || filters.length === 0 || filters.length > 10) {
    throw new Error("保存参数缺少文件类型过滤器。");
  }
  const cleanFilters = filters.map(filter => {
    if (!filter || typeof filter !== "object" || typeof filter.name !== "string" || !filter.name
      || !Array.isArray(filter.extensions) || filter.extensions.length === 0
      || filter.extensions.some(ext => typeof ext !== "string" || !/^[A-Za-z0-9]{1,12}$/.test(ext))) {
      throw new Error("文件类型过滤器无效。");
    }
    return { name: filter.name, extensions: [...filter.extensions] };
  });
  return { defaultName, filters: cleanFilters };
}

export const childRunning = child => child?.pid != null && child.exitCode === null && child.signalCode === null;

export function openBackend(root, origin, env = process.env, opts = {}) {
  const packaged = Boolean(opts.packaged);
  const python = env.ADMISSIONS_PYTHON || (packaged
    ? join(root, "python", "python.exe")
    : join(root, ".venv", "Scripts", "python.exe"));
  if (!existsSync(python)) throw new Error(packaged
    ? "安装包缺少内置 Python 运行时，请重新安装。"
    : "找不到 Python 虚拟环境。请按 README 准备 .venv 和后端依赖。");
  const child = spawn(python, ["-m", "backend.desktop"], {
    cwd: opts.cwd || root,
    env: {
      ...env,
      APP_PORT: new URL(origin).port || "80",
      PYTHONIOENCODING: "utf-8",
      ...(packaged ? {
        PYTHONPATH: root,
        PLAYWRIGHT_BROWSERS_PATH: join(root, "ms-playwright"),
      } : {}),
    },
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
