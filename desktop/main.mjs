import { app, BrowserWindow, shell } from "electron";
import { existsSync, realpathSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { setTimeout as delay } from "node:timers/promises";
import { checkBackend, childRunning, configuredOrigin, isExternalLinkAllowed, openBackend, projectId, stopBackend } from "./backend.mjs";

const root = realpathSync(fileURLToPath(new URL("..", import.meta.url)));
let openedWindow;
let ownedBackend;
let quitting = false;

app.setName("高考志愿助手");
if (process.env.ADMISSIONS_ELECTRON_USER_DATA) {
  app.setPath("userData", process.env.ADMISSIONS_ELECTRON_USER_DATA);
}

function statusPage(title, subtitle, detail = "") {
  const escape = text => String(text).replace(/[&<>"']/g, char => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[char]
  ));
  return "data:text/html;charset=utf-8," + encodeURIComponent(
    '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>高考志愿助手</title>' +
    '<style>body{font:16px/1.6 "Microsoft YaHei UI",sans-serif;background:#f4f2ff;color:#271e47;margin:0;padding:8vh 9vw}h1{font-size:28px}pre{white-space:pre-wrap;overflow-wrap:anywhere;color:#583180}</style>' +
    '<h1>' + escape(title) + '</h1><p>' + escape(subtitle) + '</p><pre>' + escape(detail) + '</pre></html>'
  );
}

function assertUsable(result) {
  if (result === "conflict") throw new Error("当前端口已被其他服务占用。请停止该服务，或修改本项目的 APP_PORT。");
  if (result === "unbuilt") throw new Error("桌面页面尚未就绪。请在项目根目录运行 pnpm build:desktop。");
}

async function setup(window) {
  try {
    const origin = configuredOrigin(root);
    const identity = projectId(root);
    const page = origin + "/desktop";
    window.webContents.setWindowOpenHandler(({ url }) => {
      if (isExternalLinkAllowed(url, origin)) void shell.openExternal(url).catch(() => {});
      return { action: "deny" };
    });
    window.webContents.on("will-navigate", (event, url) => {
      if (url !== page) event.preventDefault();
    });
    window.webContents.session.setPermissionRequestHandler((_contents, permission, reply) => {
      reply(permission === "clipboard-sanitized-write");
    });

    let result = await checkBackend(origin, identity);
    if (quitting) return;
    assertUsable(result);
    if (result === "absent") {
      if (!existsSync(join(root, "frontend", "pilotdeck", "dist", "index.html"))) {
        throw new Error("桌面页面尚未构建。请在项目根目录运行 pnpm build:desktop。");
      }
      ownedBackend = openBackend(root, origin);
      const deadline = Date.now() + 30_000;
      while (Date.now() < deadline && !quitting) {
        // Wait through the child process's import and database setup.
        await delay(250);
        if (quitting || !childRunning(ownedBackend)) break;
        result = await checkBackend(origin, identity);
        assertUsable(result);
        if (result === "ready") break;
      }
    }
    if (quitting || window.isDestroyed()) return;
    if (result !== "ready") throw new Error("本地后端未能完成启动。", { cause: ownedBackend?.startupDetails() });
    await window.loadURL(page);
  } catch (error) {
    if (!quitting && !window.isDestroyed()) {
      const details = typeof error.cause === "string" ? error.cause : "";
      await window.loadURL(statusPage("启动未完成", error.message, details));
    }
  }
}

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on("second-instance", () => {
    if (!openedWindow || openedWindow.isDestroyed()) return;
    if (openedWindow.isMinimized()) openedWindow.restore();
    openedWindow.focus();
  });
  app.whenReady().then(() => {
    openedWindow = new BrowserWindow({
      title: "高考志愿助手", width: 1220, height: 860, minWidth: 440, minHeight: 590,
      autoHideMenuBar: true, backgroundColor: "#f8f7fc",
      webPreferences: { contextIsolation: true, nodeIntegration: false, sandbox: true },
    });
    openedWindow.setMenu(null);
    openedWindow.loadURL(statusPage("高考志愿助手", "正在检查本地后端和桌面页面…")).then(() => setup(openedWindow));
  });
  app.on("window-all-closed", () => app.quit());
  app.on("before-quit", event => {
    if (quitting) return;
    quitting = true;
    if (!childRunning(ownedBackend)) return;
    event.preventDefault();
    if (openedWindow && !openedWindow.isDestroyed()) openedWindow.destroy();
    void stopBackend(ownedBackend).finally(() => app.exit());
  });
}
