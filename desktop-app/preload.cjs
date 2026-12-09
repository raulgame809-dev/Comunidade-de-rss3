const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('rssBridge', {
  request: (request) => ipcRenderer.invoke('rss:api-request', request),
  getToken: () => ipcRenderer.invoke('rss:token-get'),
  setToken: (token) => ipcRenderer.invoke('rss:token-set', token),
  clearToken: () => ipcRenderer.invoke('rss:token-clear'),
  getMedia: (path) => ipcRenderer.invoke('rss:media-get', path),
});
