const { app, BrowserWindow, Menu, dialog, shell, ipcMain, safeStorage } = require('electron');
const path = require('node:path');
const fs = require('node:fs');

const APP_ID = 'com.rsscompanion.desktop';
const API_BASE = 'https://dowloadrsscomunidade.pythonanywhere.com/api/v1';
app.setAppUserModelId(APP_ID);

let sessionToken = '';
function tokenFile() { return path.join(app.getPath('userData'), 'rss-access-token.enc'); }
function storeToken(token) {
  sessionToken = typeof token === 'string' ? token : '';
  if (!sessionToken || !safeStorage.isEncryptionAvailable()) {
    try { fs.rmSync(tokenFile(), { force: true }); } catch (_) {}
    return;
  }
  fs.mkdirSync(path.dirname(tokenFile()), { recursive: true });
  fs.writeFileSync(tokenFile(), safeStorage.encryptString(sessionToken), { mode: 0o600 });
}
function readToken() {
  if (sessionToken) return sessionToken;
  try {
    if (safeStorage.isEncryptionAvailable()) {
      sessionToken = safeStorage.decryptString(fs.readFileSync(tokenFile()));
    }
  } catch (_) { sessionToken = ''; }
  return sessionToken;
}
function allowedApiUrl(apiPath) {
  if (typeof apiPath !== 'string' || !apiPath.startsWith('/') || apiPath.startsWith('//') || apiPath.includes('..')) {
    throw new Error('Caminho de API inválido.');
  }
  const url = new URL(API_BASE + apiPath);
  if (url.origin !== new URL(API_BASE).origin || !url.pathname.startsWith('/api/v1/')) {
    throw new Error('Destino de API não autorizado.');
  }
  return url;
}
async function apiFetch(apiPath, method = 'GET', body = null, files = [], token = '') {
  const url = allowedApiUrl(apiPath);
  const headers = { Accept: 'application/json' };
  const bearer = token || readToken();
  if (bearer) headers.Authorization = `Bearer ${bearer}`;
  let requestBody;
  if (Array.isArray(files) && files.length) {
    const form = new FormData();
    for (const [key, value] of Object.entries(body || {})) form.append(key, typeof value === 'string' ? value : JSON.stringify(value));
    for (const file of files) {
      if (!file || typeof file.field !== 'string' || typeof file.base64 !== 'string') continue;
      const bytes = Buffer.from(file.base64, 'base64');
      form.append(file.field, new Blob([bytes], { type: file.mimeType || 'application/octet-stream' }), file.name || 'upload.bin');
    }
    requestBody = form;
  } else if (body !== null && body !== undefined) {
    headers['Content-Type'] = 'application/json';
    requestBody = JSON.stringify(body);
  }
  const response = await fetch(url, { method, headers, body: requestBody, signal: AbortSignal.timeout(30000) });
  const text = await response.text();
  return { status: response.status, contentType: response.headers.get('content-type') || '', text };
}

ipcMain.handle('rss:api-request', async (event, request = {}) => {
  if (!event.senderFrame?.url?.startsWith('file://')) throw new Error('Origem do aplicativo não autorizada.');
  const method = String(request.method || 'GET').toUpperCase();
  if (!['GET', 'POST', 'PUT', 'DELETE'].includes(method)) throw new Error('Método de API não permitido.');
  try {
    return await apiFetch(request.path, method, request.body ?? null, request.files || [], request.token || '');
  } catch (error) {
    return { status: 0, contentType: 'application/json', text: JSON.stringify({ error: 'Não foi possível conectar ao servidor RSS. Confira sua conexão e tente novamente.' }), detail: String(error?.message || error) };
  }
});
ipcMain.handle('rss:media-get', async (event, apiPath) => {
  if (!event.senderFrame?.url?.startsWith('file://')) throw new Error('Origem do aplicativo não autorizada.');
  const url = allowedApiUrl(apiPath);
  if (!(/^\/api\/v1\/profiles\/[a-f0-9]{32}\/media\/(avatar|banner|proof)$/.test(url.pathname) || /^\/api\/v1\/admin\/match-reports\/[a-f0-9]{32}\/proof$/.test(url.pathname))) throw new Error('Caminho de mídia não permitido.');
  try {
    const headers = {};
    const token = readToken();
    if (token) headers.Authorization = `Bearer ${token}`;
    const response = await fetch(url, { headers, signal: AbortSignal.timeout(20000) });
    if (!response.ok) return '';
    const bytes = Buffer.from(await response.arrayBuffer());
    const mime = response.headers.get('content-type') || 'image/png';
    return `data:${mime};base64,${bytes.toString('base64')}`;
  } catch (_) { return ''; }
});
ipcMain.handle('rss:token-get', () => readToken());
ipcMain.handle('rss:token-set', (_event, token) => { storeToken(token); return true; });
ipcMain.handle('rss:token-clear', () => { storeToken(''); return true; });

function offerDesktopShortcut(win) {
  if (process.platform !== 'win32' || !app.isPackaged) return;
  const shortcutPath = path.join(app.getPath('desktop'), 'RSS Companion.lnk');
  const dismissedPath = path.join(app.getPath('userData'), 'desktop-shortcut-prompt-dismissed');
  if (fs.existsSync(shortcutPath) || fs.existsSync(dismissedPath)) return;
  win.webContents.once('did-finish-load', () => {
    setTimeout(async () => {
      if (win.isDestroyed()) return;
      try {
        const answer = await dialog.showMessageBox(win, {
          type: 'question',
          title: 'RSS Companion',
          message: 'Quer criar um atalho do RSS Companion na Área de Trabalho?',
          detail: 'O atalho só aponta para este aplicativo; ele não move nem remove os arquivos da pasta.',
          buttons: ['Criar atalho', 'Agora não', 'Não perguntar novamente'],
          defaultId: 0,
          cancelId: 1,
          noLink: true,
        });
        if (answer.response === 0) {
          const created = shell.writeShortcutLink(shortcutPath, 'create', {
            target: process.execPath,
            cwd: path.dirname(process.execPath),
            description: 'RSS Companion',
            icon: process.execPath,
            iconIndex: 0,
          });
          if (!created && !win.isDestroyed()) {
            await dialog.showMessageBox(win, { type: 'warning', title: 'RSS Companion', message: 'Não consegui criar o atalho. Você ainda pode abrir o app pela pasta extraída.' });
          }
        } else if (answer.response === 2) {
          fs.mkdirSync(path.dirname(dismissedPath), { recursive: true });
          fs.writeFileSync(dismissedPath, 'dismissed');
        }
      } catch (error) {
        app.log.error('Falha ao criar o atalho da Área de Trabalho:', error);
      }
    }, 500);
  });
}

function createWindow() {
  const win = new BrowserWindow({
    width: 1320,
    height: 900,
    minWidth: 820,
    minHeight: 620,
    title: 'RSS Comunidade',
    backgroundColor: '#08120e',
    autoHideMenuBar: true,
    icon: path.join(__dirname, 'rss-icon.ico'),
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      webviewTag: false,
    },
  });
  win.webContents.on('will-navigate', (event, target) => {
    if (!target.startsWith('file://')) event.preventDefault();
  });
  win.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  win.loadFile(path.join(__dirname, 'index.html'));
  offerDesktopShortcut(win);
  return win;
}

Menu.setApplicationMenu(null);
app.whenReady().then(() => {
  createWindow();
  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
});
app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') app.quit();
});
