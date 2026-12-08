// 沙箱 preload：仅使用 electron 受限 require 中的 contextBridge / ipcRenderer。
// 渲染进程通过 window.hebeiDesktop.saveFile({defaultName, filters}) 请求保存对话框。
const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("hebeiDesktop", {
  saveFile: options => ipcRenderer.invoke("hebei:save-dialog", options),
});