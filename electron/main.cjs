const {
  app,
  BrowserWindow,
  globalShortcut,
  ipcMain,
  Menu,
  Tray,
  nativeImage,
  screen,
  session,
} = require("electron");
const path = require("path");
const fs = require("fs");
const http = require("http");
const zlib = require("zlib");
const crypto = require("crypto");
const { spawn } = require("child_process");

const SESSION_TOKEN = crypto.randomBytes(32).toString("hex");

// Disable Chromium GPU hardware acceleration to prevent 0xC0000005 GPU process crashes on hybrid Windows drivers.
app.disableHardwareAcceleration();

// Prevent Windows Chromium occlusion tracker from throttling the always-on-top Voice Pill animations.
if (process.platform === "win32") {
  app.commandLine.appendSwitch("disable-features", "CalculateNativeWinOcclusion");
  app.setAppUserModelId("com.voider.desktop");
}

const API_URL = "http://127.0.0.1:18420";
const VITE_URL = "http://127.0.0.1:5173";
const IS_DEV = process.argv.includes("--dev") || process.env.NODE_ENV === "development";
const START_IN_TRAY = process.argv.includes("--tray");

const gotSingleInstanceLock = app.requestSingleInstanceLock();
let wakeServer = null;

function notifyExistingInstanceWake() {
  return new Promise((resolve) => {
    const req = http.get("http://127.0.0.1:18421/wake", (res) => {
      res.resume();
      resolve(res.statusCode === 200);
    });
    req.on("error", () => resolve(false));
    req.setTimeout(500, () => {
      req.destroy();
      resolve(false);
    });
  });
}

function startWakeServer() {
  if (wakeServer) return;
  try {
    wakeServer = http.createServer((req, res) => {
      if (req.url === "/wake") {
        logMain("HTTP /wake received — bringing mainWindow to front");
        if (mainWindow) {
          bringMainWindowToFront();
        } else {
          createMainWindow();
        }
        res.writeHead(200, { "Content-Type": "text/plain" });
        res.end("ok");
        return;
      }
      res.writeHead(404);
      res.end();
    });
    wakeServer.on("error", () => {});
    wakeServer.listen(18421, "127.0.0.1");
  } catch {
    // ignore wake server bind errors
  }
}

if (!gotSingleInstanceLock) {
  notifyExistingInstanceWake().finally(() => {
    app.quit();
  });
}

let mainWindow = null;
let hudWindow = null;
let tray = null;
let backendProcess = null;
let isQuitting = false;
let registeredHotkeys = [];
let hotkeyWatcherProc = null;

function logMain(msg) {
  try {
    const logDir = app.getPath("userData");
    fs.mkdirSync(logDir, { recursive: true });
    fs.appendFileSync(
      path.join(logDir, "main-debug.log"),
      `[${new Date().toISOString()}] ${msg}\n`,
      "utf8"
    );
  } catch {
    // ignore logging failure
  }
}

process.on("uncaughtException", (err) => {
  logMain(`UNCAUGHT_EXCEPTION: ${err?.stack || err}`);
});
process.on("unhandledRejection", (reason) => {
  logMain(`UNHANDLED_REJECTION: ${reason?.stack || reason}`);
});

function checkUrlReady(url) {
  return new Promise((resolve) => {
    const req = http.get(url, (res) => {
      res.resume();
      resolve(res.statusCode >= 200 && res.statusCode < 500);
    });
    req.on("error", () => resolve(false));
    req.setTimeout(500, () => {
      req.destroy();
      resolve(false);
    });
  });
}

function createTrayIcon() {
  const iconIco = app.isPackaged
    ? path.join(process.resourcesPath, "icon.ico")
    : path.join(__dirname, "../assets/icon.ico");
  if (fs.existsSync(iconIco)) {
    return iconIco;
  }

  const iconPng = app.isPackaged
    ? path.join(process.resourcesPath, "icon.png")
    : path.join(__dirname, "../assets/icon.png");
  if (fs.existsSync(iconPng)) {
    const img = nativeImage.createFromPath(iconPng);
    if (!img.isEmpty()) return img.resize({ width: 16, height: 16 });
  }

  const size = 16;
  const raw = Buffer.alloc(size * (1 + size * 4));
  const cx = 7.5;
  const cy = 7.5;
  for (let y = 0; y < size; y++) {
    const rowStart = y * (1 + size * 4);
    raw[rowStart] = 0;
    for (let x = 0; x < size; x++) {
      const idx = rowStart + 1 + x * 4;
      const dx = x - cx;
      const dy = y - cy;
      const dist = Math.sqrt(dx * dx + dy * dy);
      if (dist <= 6.8 && dist >= 4.2) {
        raw[idx] = 86;
        raw[idx + 1] = 168;
        raw[idx + 2] = 201;
        raw[idx + 3] = 255;
      } else if (dist < 4.2) {
        raw[idx] = 24;
        raw[idx + 1] = 24;
        raw[idx + 2] = 24;
        raw[idx + 3] = 255;
      } else {
        raw[idx + 3] = 0;
      }
    }
  }
  function crc32(buf) {
    let c = 0xffffffff;
    for (let i = 0; i < buf.length; i++) {
      c ^= buf[i];
      for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    }
    return (c ^ 0xffffffff) >>> 0;
  }
  function chunk(type, data) {
    const len = Buffer.alloc(4);
    len.writeUInt32BE(data.length, 0);
    const typeBuf = Buffer.from(type, "ascii");
    const crcBuf = Buffer.alloc(4);
    crcBuf.writeUInt32BE(crc32(Buffer.concat([typeBuf, data])), 0);
    return Buffer.concat([len, typeBuf, data, crcBuf]);
  }
  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(size, 0);
  ihdr.writeUInt32BE(size, 4);
  ihdr[8] = 8;
  ihdr[9] = 6;
  const png = Buffer.concat([
    Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]),
    chunk("IHDR", ihdr),
    chunk("IDAT", zlib.deflateSync(raw)),
    chunk("IEND", Buffer.alloc(0)),
  ]);
  return nativeImage.createFromBuffer(png);
}

function getCoreExePath() {
  const candidates = [
    path.join(process.resourcesPath || "", "voider-core", "voider-core.exe"),
    path.join(__dirname, "../build-backend/voider-core/voider-core.exe"),
  ];
  return candidates.find((p) => p && fs.existsSync(p)) || null;
}

function getEnvPath() {
  const candidates = [
    path.join(app.getPath("userData"), ".env"),
    ...(!app.isPackaged ? [path.join(__dirname, "../.env")] : []),
  ];
  return candidates.find((p) => p && fs.existsSync(p)) || "";
}

function getPrefsPath() {
  return path.join(app.getPath("userData"), "preferences.json");
}

function readPreferences() {
  try {
    const raw = fs.readFileSync(getPrefsPath(), "utf8");
    return JSON.parse(raw);
  } catch {
    return { openAtLogin: false };
  }
}

function writePreferences(prefs) {
  try {
    fs.mkdirSync(app.getPath("userData"), { recursive: true });
    fs.writeFileSync(getPrefsPath(), JSON.stringify(prefs, null, 2), "utf8");
  } catch {
    // ignore preference write failure
  }
}

function applyLoginPreference(enabled) {
  const prefs = readPreferences();
  prefs.openAtLogin = Boolean(enabled);
  writePreferences(prefs);
  if (app.isPackaged) {
    app.setLoginItemSettings({
      openAtLogin: prefs.openAtLogin,
      args: ["--tray"],
    });
  }
  return prefs.openAtLogin;
}

async function ensureBackendStarted() {
  if (await checkUrlReady(`${API_URL}/api/health`)) return;

  const coreExe = getCoreExePath();
  const envPath = getEnvPath();
  const childEnv = {
    ...process.env,
    VOIDER_DATA_DIR: app.getPath("userData"),
    VOIDER_SESSION_TOKEN: SESSION_TOKEN,
    ...(envPath ? { VOIDER_ENV_PATH: envPath } : {}),
  };

  if (coreExe) {
    backendProcess = spawn(coreExe, [], {
      cwd: path.dirname(coreExe),
      env: childEnv,
      stdio: "ignore",
      windowsHide: true,
    });
  } else {
    const projectRoot = path.resolve(__dirname, "..");
    backendProcess = spawn(
      "python",
      ["-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1", "--port", "18420"],
      {
        cwd: projectRoot,
        env: childEnv,
        stdio: "ignore",
        windowsHide: true,
      }
    );
  }

  for (let i = 0; i < 40; i++) {
    if (await checkUrlReady(`${API_URL}/api/health`)) break;
    await new Promise((r) => setTimeout(r, 250));
  }
}

async function resolveFrontendTarget(hashRoute = "") {
  const distIndex = path.join(__dirname, "../dist/index.html");
  if (!IS_DEV && fs.existsSync(distIndex)) {
    return { type: "file", value: distIndex, hash: hashRoute.replace(/^#/, "") };
  }
  if (IS_DEV && (await checkUrlReady(VITE_URL))) {
    return { type: "url", value: `${VITE_URL}${hashRoute}` };
  }
  if (fs.existsSync(distIndex)) {
    return { type: "file", value: distIndex, hash: hashRoute.replace(/^#/, "") };
  }
  return { type: "url", value: `${VITE_URL}${hashRoute}` };
}

function getHudBounds() {
  const cursor = screen.getCursorScreenPoint();
  const display = screen.getDisplayNearestPoint(cursor);
  const { workArea } = display;
  const width = 680;
  const height = 560;
  const x = Math.round(workArea.x + (workArea.width - width) / 2);
  const y = Math.round(workArea.y + workArea.height - height - 20);
  return { width, height, x, y };
}

async function createMainWindow() {
  const iconIco = app.isPackaged
    ? path.join(process.resourcesPath, "icon.ico")
    : path.join(__dirname, "../assets/icon.ico");

  logMain(`createMainWindow: START_IN_TRAY=${START_IN_TRAY}, isPackaged=${app.isPackaged}, argv=${JSON.stringify(process.argv)}`);

  mainWindow = new BrowserWindow({
    width: 1320,
    height: 840,
    minWidth: 1080,
    minHeight: 700,
    center: true,
    frame: false,
    backgroundColor: "#000000",
    show: !START_IN_TRAY,
    ...(fs.existsSync(iconIco) ? { icon: iconIco } : {}),
    webPreferences: {
      preload: path.join(__dirname, "preload.cjs"),
      contextIsolation: true,
      nodeIntegration: false,
    },
  });

  mainWindow.webContents.on("did-fail-load", (_e, code, desc, url) => {
    logMain(`mainWindow did-fail-load: ${code} ${desc} url=${url}`);
  });
  mainWindow.webContents.on("render-process-gone", (_e, details) => {
    logMain(`mainWindow render-process-gone: ${JSON.stringify(details)}`);
  });
  mainWindow.webContents.on("console-message", (_e, level, message) => {
    if (level >= 2) logMain(`renderer console[${level}]: ${message}`);
  });

  mainWindow.once("ready-to-show", () => {
    logMain("mainWindow ready-to-show fired");
    if (!START_IN_TRAY) {
      bringMainWindowToFront();
    }
  });

  const target = await resolveFrontendTarget("");
  logMain(`resolveFrontendTarget: ${JSON.stringify(target)}`);
  if (target.type === "url") {
    await mainWindow.loadURL(target.value);
  } else {
    await mainWindow.loadFile(target.value);
  }

  if (!START_IN_TRAY && mainWindow) {
    bringMainWindowToFront();
    logMain(`mainWindow post-load isVisible=${mainWindow.isVisible()} bounds=${JSON.stringify(mainWindow.getBounds())}`);
  }

  mainWindow.on("close", (event) => {
    if (!isQuitting) {
      event.preventDefault();
      mainWindow.hide();
      logMain("mainWindow hidden to tray on close");
    }
  });
}

async function createHudWindow() {
  const bounds = getHudBounds();

  hudWindow = new BrowserWindow({
    ...bounds,
    minWidth: 520,
    minHeight: 380,
    frame: false,
    transparent: true,
    resizable: true,
    alwaysOnTop: true,
    skipTaskbar: true,
    show: false,
    hasShadow: false,
    webPreferences: {
      preload: path.join(__dirname, "preload.cjs"),
      contextIsolation: true,
      nodeIntegration: false,
    },
  });

  hudWindow.setAlwaysOnTop(true, "screen-saver");

  const target = await resolveFrontendTarget("#/hud");
  if (target.type === "url") {
    await hudWindow.loadURL(target.value);
  } else {
    await hudWindow.loadFile(target.value, { hash: "/hud" });
  }
}

function triggerVoiceHud() {
  if (!hudWindow) return;
  if (hudWindow.isVisible()) {
    hudWindow.focus();
    hudWindow.webContents.send("voider:hud-stop-and-submit");
    return;
  }
  const bounds = getHudBounds();
  hudWindow.setBounds(bounds);
  hudWindow.setAlwaysOnTop(true, "screen-saver");
  hudWindow.show();
  hudWindow.focus();
  hudWindow.webContents.send("voider:hud-start-listening");
}

function startNativeWin32HotkeyFallback() {
  if (process.platform !== "win32" || hotkeyWatcherProc) return;
  const parentPid = process.pid;
  // Polls GetAsyncKeyState for Ctrl+Shift+Space only if Electron globalShortcut was blocked, and exits if parent Voider.exe exits.
  const psScript = `
Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
public class KeyPoll {
  [DllImport("user32.dll")] public static extern short GetAsyncKeyState(int vKey);
}
"@
$wasDown = $false
$tick = 0
while ($true) {
  if (($tick % 50) -eq 0) {
    try { [void][System.Diagnostics.Process]::GetProcessById(${parentPid}) } catch { break }
  }
  $tick++
  $ctrl = ([KeyPoll]::GetAsyncKeyState(0x11) -band 0x8000) -ne 0
  $shift = ([KeyPoll]::GetAsyncKeyState(0x10) -band 0x8000) -ne 0
  $space = ([KeyPoll]::GetAsyncKeyState(0x20) -band 0x8000) -ne 0
  $down = $ctrl -and $shift -and $space
  if ($down -and -not $wasDown) {
    [Console]::Out.WriteLine("TRIGGER")
    [Console]::Out.Flush()
  }
  $wasDown = $down
  Start-Sleep -Milliseconds 40
}
`;
  hotkeyWatcherProc = spawn("powershell.exe", ["-NoProfile", "-WindowStyle", "Hidden", "-Command", psScript], {
    stdio: ["ignore", "pipe", "ignore"],
    windowsHide: true,
  });
  hotkeyWatcherProc.stdout.setEncoding("utf8");
  hotkeyWatcherProc.stdout.on("data", (chunk) => {
    if (chunk.includes("TRIGGER")) {
      triggerVoiceHud();
    }
  });
}

function bringMainWindowToFront() {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  if (mainWindow.isMinimized()) mainWindow.restore();
  mainWindow.show();
  mainWindow.setAlwaysOnTop(true);
  mainWindow.focus();
  mainWindow.setAlwaysOnTop(false);
}

function setupTray() {
  try {
    tray = new Tray(createTrayIcon());
    tray.setToolTip("Voider — Ctrl+Shift+Space Voice Copilot");
  } catch (err) {
    logMain(`Tray creation failed: ${err?.message || err}`);
    return;
  }
  const contextMenu = Menu.buildFromTemplate([
    {
      label: "Open Voider Dashboard",
      click: () => bringMainWindowToFront(),
    },
    {
      label: "Voice Command Pill (Ctrl+Shift+Space)",
      click: () => triggerVoiceHud(),
    },
    { type: "separator" },
    {
      label: "Start with Windows (Silent Tray)",
      type: "checkbox",
      checked: readPreferences().openAtLogin,
      click: (item) => {
        applyLoginPreference(item.checked);
      },
    },
    { type: "separator" },
    {
      label: "Quit Voider",
      click: () => {
        isQuitting = true;
        app.quit();
      },
    },
  ]);
  tray.setContextMenu(contextMenu);
  tray.on("click", () => bringMainWindowToFront());
  tray.on("double-click", () => bringMainWindowToFront());
}

function setupIpc() {
  ipcMain.handle("voider:minimize", () => mainWindow?.minimize());
  ipcMain.handle("voider:maximize", () => {
    if (!mainWindow) return false;
    if (mainWindow.isMaximized()) {
      mainWindow.unmaximize();
      return false;
    }
    mainWindow.maximize();
    return true;
  });
  ipcMain.handle("voider:close-to-tray", () => mainWindow?.hide());
  ipcMain.handle("voider:open-hud", () => {
    if (!hudWindow) return;
    const bounds = getHudBounds();
    hudWindow.setBounds(bounds);
    hudWindow.setAlwaysOnTop(true, "screen-saver");
    hudWindow.show();
    hudWindow.focus();
    hudWindow.webContents.send("voider:hud-start-listening");
  });
  ipcMain.handle("voider:hide-hud", () => hudWindow?.hide());
  ipcMain.handle("voider:open-dashboard", () => {
    hudWindow?.hide();
    bringMainWindowToFront();
  });
  ipcMain.handle("voider:quit", () => {
    isQuitting = true;
    app.quit();
  });
  ipcMain.handle("voider:session-token", () => SESSION_TOKEN);
  ipcMain.handle("voider:get-login-pref", () => readPreferences().openAtLogin);
  ipcMain.handle("voider:set-login-pref", (_evt, enabled) => applyLoginPreference(Boolean(enabled)));
  ipcMain.handle("voider:hotkey-status", () => ({
    registeredHotkeys,
    fallbackWatcherActive: Boolean(hotkeyWatcherProc),
  }));
  ipcMain.handle("voider:elevated-action", async (_evt, payload = {}) => {
    const actionId = String(payload.actionId || "").trim();
    const allowed = new Set(["flush_standby_list", "flush_dns", "toggle_startup_item", "set_power_plan"]);
    if (!allowed.has(actionId)) {
      return { ok: false, error: `Unsupported elevated action '${actionId}'` };
    }
    const paramsB64 = Buffer.from(JSON.stringify(payload.params || {}), "utf8").toString("base64");
    const coreExe = getCoreExePath();
    const projectRoot = path.resolve(__dirname, "..");
    return new Promise((resolve) => {
      const cmd = coreExe
        ? `Start-Process -FilePath '${coreExe}' -ArgumentList '--elevated-action','${actionId}','${paramsB64}' -Verb RunAs -Wait -WindowStyle Hidden`
        : `Start-Process -FilePath python -WorkingDirectory '${projectRoot}' -ArgumentList '-m','backend.elevated_runner','--elevated-action','${actionId}','${paramsB64}' -Verb RunAs -Wait -WindowStyle Hidden`;
      const child = spawn("powershell.exe", ["-NoProfile", "-Command", cmd], {
        windowsHide: true,
      });
      child.on("close", (code) => resolve({ ok: code === 0, exitCode: code }));
      child.on("error", (err) => resolve({ ok: false, error: err.message }));
    });
  });
}

if (gotSingleInstanceLock) {
  app.on("second-instance", (_event, argv) => {
    logMain(`second-instance fired: argv=${JSON.stringify(argv)}, hasMainWindow=${Boolean(mainWindow)}`);
    if (mainWindow) {
      bringMainWindowToFront();
    } else {
      createMainWindow();
    }
  });

  app.whenReady().then(async () => {
    logMain("app.whenReady started");
    session.defaultSession.setPermissionRequestHandler((_webContents, permission, callback) => {
      if (permission === "media" || permission === "microphone") {
        callback(true);
        return;
      }
      callback(false);
    });

    // Respect saved user login preference instead of forcing openAtLogin=true on every launch
    const prefs = readPreferences();
    if (app.isPackaged) {
      app.setLoginItemSettings({
        openAtLogin: Boolean(prefs.openAtLogin),
        args: ["--tray"],
      });
    }

    const backendBoot = ensureBackendStarted();
    setupIpc();
    setupTray();
    startWakeServer();
    await createMainWindow();
    await backendBoot;
    await createHudWindow();

    const primaryOk = globalShortcut.register("CommandOrControl+Shift+Space", triggerVoiceHud);
    if (primaryOk) registeredHotkeys.push("Ctrl+Shift+Space");
    else startNativeWin32HotkeyFallback();

    const aliasOk = globalShortcut.register("CommandOrControl+Alt+Space", triggerVoiceHud);
    if (aliasOk) registeredHotkeys.push("Ctrl+Alt+Space");
  });

  app.on("before-quit", () => {
    isQuitting = true;
    globalShortcut.unregisterAll();
    if (wakeServer) {
      try { wakeServer.close(); } catch {}
    }
    if (hotkeyWatcherProc && !hotkeyWatcherProc.killed) {
      hotkeyWatcherProc.kill();
    }
    if (backendProcess && !backendProcess.killed) {
      backendProcess.kill();
    }
  });
}
