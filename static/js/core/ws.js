/**
 * Gestor WebSocket com Reconexão Exponencial + Heartbeat + Fallback HTTP Polling
 */
window.RealtimeSocket = class RealtimeSocket {
  constructor(wsPath, { onMessage, onStatusChange, pollFn = null, pollIntervalMs = 5000 } = {}) {
    this.wsPath = wsPath;
    this.onMessage = onMessage || (() => {});
    this.onStatusChange = onStatusChange || (() => {});
    this.pollFn = pollFn;
    this.pollIntervalMs = pollIntervalMs;

    this.ws = null;
    this.stopped = false;
    this.backoffMs = 2000;
    this.heartbeatTimer = null;
    this.pollTimer = null;
  }

  start() {
    this.stopped = false;
    this._startPolling();
    this._connect();
  }

  stop() {
    this.stopped = true;
    clearInterval(this.heartbeatTimer);
    clearInterval(this.pollTimer);
    if (this.ws) {
      try { this.ws.close(); } catch {}
      this.ws = null;
    }
  }

  send(payload) {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify(payload));
      return true;
    }
    return false;
  }

  _startPolling() {
    if (!this.pollFn) return;
    clearInterval(this.pollTimer);
    this.pollTimer = setInterval(() => {
      if (!this.stopped) this.pollFn();
    }, this.pollIntervalMs);
  }

  _connect() {
    if (this.stopped) return;
    const token = window.API.getAccessToken();
    const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const sep = this.wsPath.includes('?') ? '&' : '?';
    const url = `${proto}//${window.location.host}${this.wsPath}${token ? `${sep}token=${encodeURIComponent(token)}` : ''}`;

    try {
      this.ws = new WebSocket(url);
    } catch {
      this._scheduleReconnect();
      return;
    }

    this.ws.onopen = () => {
      this.backoffMs = 2000;
      this.onStatusChange(true);
      clearInterval(this.heartbeatTimer);
      this.heartbeatTimer = setInterval(() => {
        this.send({ action: 'ping' });
      }, 25000);
    };

    this.ws.onmessage = (evt) => {
      try {
        const data = JSON.parse(evt.data);
        this.onMessage(data);
      } catch {}
    };

    this.ws.onclose = () => {
      clearInterval(this.heartbeatTimer);
      this.onStatusChange(false);
      this._scheduleReconnect();
    };

    this.ws.onerror = () => {
      this.onStatusChange(false);
    };
  }

  _scheduleReconnect() {
    if (this.stopped) return;
    const wait = this.backoffMs;
    this.backoffMs = Math.min(30000, this.backoffMs * 1.5);
    setTimeout(() => this._connect(), wait);
  }
};
