/**
 * Gestão resiliente de WebSockets com reconexão exponencial,
 * polling HTTP adaptativo (rápido quando offline/fallback, leve quando WS está ativo)
 * e pausa automática quando o separador está em segundo plano.
 */
window.RealtimeSocket = (function () {
  class RealtimeSocket {
    constructor(path, { onMessage, onStatusChange, pollFn, pollIntervalMs = 5000 } = {}) {
      this.path = path;
      this.onMessage = onMessage || (() => {});
      this.onStatusChange = onStatusChange || (() => {});
      this.pollFn = pollFn || null;
      this.pollIntervalMs = pollIntervalMs;
      this.ws = null;
      this.wsConnected = false;
      this.closedByUser = false;
      this.reconnectAttempts = 0;
      this.reconnectTimer = null;
      this.pollTimer = null;
      this.pingTimer = null;
      this._onVisibilityChange = this._handleVisibilityChange.bind(this);
    }

    start() {
      this.closedByUser = false;
      document.addEventListener('visibilitychange', this._onVisibilityChange);
      this._connect();
      this._schedulePolling();
    }

    stop() {
      this.closedByUser = true;
      this.wsConnected = false;
      document.removeEventListener('visibilitychange', this._onVisibilityChange);
      if (this.reconnectTimer) {
        clearTimeout(this.reconnectTimer);
        this.reconnectTimer = null;
      }
      if (this.pollTimer) {
        clearInterval(this.pollTimer);
        this.pollTimer = null;
      }
      if (this.pingTimer) {
        clearInterval(this.pingTimer);
        this.pingTimer = null;
      }
      if (this.ws) {
        try { this.ws.close(1000, 'user_closed'); } catch (_) {}
        this.ws = null;
      }
    }

    send(payload) {
      if (this.ws && this.ws.readyState === WebSocket.OPEN) {
        this.ws.send(typeof payload === 'string' ? payload : JSON.stringify(payload));
        return true;
      }
      return false;
    }

    _handleVisibilityChange() {
      if (this.closedByUser) return;
      if (!document.hidden && this.pollFn) {
        try { this.pollFn(); } catch (_) {}
      }
    }

    _connect() {
      if (this.closedByUser) return;
      if (this.reconnectTimer) {
        clearTimeout(this.reconnectTimer);
        this.reconnectTimer = null;
      }
      const token = (
        (window.API && typeof window.API.getAccessToken === 'function' && window.API.getAccessToken())
        || (window.Auth && typeof window.Auth.getAccessToken === 'function' && window.Auth.getAccessToken())
        || localStorage.getItem('ango_access_token')
        || ''
      );
      const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
      const sep = this.path.includes('?') ? '&' : '?';
      const url = `${proto}//${window.location.host}${this.path}${token ? `${sep}token=${encodeURIComponent(token)}` : ''}`;

      try {
        this.ws = new WebSocket(url);
      } catch (_) {
        this.wsConnected = false;
        this.onStatusChange(false);
        this._schedulePolling();
        return;
      }

      this.ws.onopen = () => {
        this.reconnectAttempts = 0;
        this.wsConnected = true;
        this.onStatusChange(true);
        // Com WebSocket ativo, reduz a frequência do polling de segurança (4x menos carga HTTP)
        this._schedulePolling();
        if (this.pingTimer) clearInterval(this.pingTimer);
        this.pingTimer = setInterval(() => {
          this.send({ action: 'ping' });
        }, 25000);
      };

      this.ws.onmessage = (event) => {
        try {
          const data = JSON.parse(event.data);
          if (data?.event === 'pong') return;
          this.onMessage(data);
        } catch (_) {}
      };

      this.ws.onerror = () => {
        this.wsConnected = false;
        this.onStatusChange(false);
      };

      this.ws.onclose = () => {
        this.wsConnected = false;
        this.onStatusChange(false);
        if (this.pingTimer) {
          clearInterval(this.pingTimer);
          this.pingTimer = null;
        }
        if (this.closedByUser) return;
        // Restaura polling rápido de contingência enquanto reconecta
        this._schedulePolling();
        const delay = Math.min(20000, 1200 * Math.pow(1.6, this.reconnectAttempts++));
        this.reconnectTimer = setTimeout(() => this._connect(), delay);
      };
    }

    _schedulePolling() {
      if (!this.pollFn) return;
      if (this.pollTimer) {
        clearInterval(this.pollTimer);
        this.pollTimer = null;
      }
      // Quando o WebSocket está ligado, faz apenas polling de reconciliação leve; quando offline, usa pollIntervalMs
      const effectiveMs = this.wsConnected
        ? Math.max(this.pollIntervalMs * 3, 15000)
        : this.pollIntervalMs;
      this.pollTimer = setInterval(() => {
        if (this.closedByUser || document.hidden) return;
        try { this.pollFn(); } catch (_) {}
      }, effectiveMs);
    }
  }

  return RealtimeSocket;
})();
