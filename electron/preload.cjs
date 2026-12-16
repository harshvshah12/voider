const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("voiderDesktop", {
  isDesktop: true,
  minimize: () => ipcRenderer.invoke("voider:minimize"),
  toggleMaximize: () => ipcRenderer.invoke("voider:maximize"),
  closeToTray: () => ipcRenderer.invoke("voider:close-to-tray"),
  openHud: () => ipcRenderer.invoke("voider:open-hud"),
  hideHud: () => ipcRenderer.invoke("voider:hide-hud"),
  openDashboard: () => ipcRenderer.invoke("voider:open-dashboard"),
  quit: () => ipcRenderer.invoke("voider:quit"),
  getSessionToken: () => ipcRenderer.invoke("voider:session-token"),
  getLoginPreference: () => ipcRenderer.invoke("voider:get-login-pref"),
  setLoginPreference: (enabled) => ipcRenderer.invoke("voider:set-login-pref", enabled),
  runElevatedAction: (actionId, params = {}) =>
    ipcRenderer.invoke("voider:elevated-action", { actionId, params }),
  runElevatedStandbyFlush: () =>
    ipcRenderer.invoke("voider:elevated-action", { actionId: "flush_standby_list", params: {} }),
  getHotkeyStatus: () => ipcRenderer.invoke("voider:hotkey-status"),
  onHudOpened: (cb) => {
    const handler = () => cb();
    ipcRenderer.on("voider:hud-opened", handler);
    return () => ipcRenderer.removeListener("voider:hud-opened", handler);
  },
  onHudStartListening: (cb) => {
    const handler = () => cb();
    ipcRenderer.on("voider:hud-start-listening", handler);
    return () => ipcRenderer.removeListener("voider:hud-start-listening", handler);
  },
  onHudStopAndSubmit: (cb) => {
    const handler = () => cb();
    ipcRenderer.on("voider:hud-stop-and-submit", handler);
    return () => ipcRenderer.removeListener("voider:hud-stop-and-submit", handler);
  },
  onHudBlur: (cb) => {
    const handler = () => cb();
    ipcRenderer.on("voider:hud-blur", handler);
    return () => ipcRenderer.removeListener("voider:hud-blur", handler);
  },
});
