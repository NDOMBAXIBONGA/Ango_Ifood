/**
 * Cliente HTTP API Unificado (fetch + JWT Auto-Refresh + Upload Multipart + Compressão Canvas)
 */
window.API = (() => {
  let refreshPromise = null;
  let lastRefreshRejectedByServer = false;

  function getAccessToken() {
    return localStorage.getItem('ango_access_token') || '';
  }

  function getRefreshToken() {
    return localStorage.getItem('ango_refresh_token') || '';
  }

  async function refreshAccessToken() {
    const refresh = getRefreshToken();
    if (!refresh) return null;
    if (refreshPromise) return refreshPromise;

    lastRefreshRejectedByServer = false;
    refreshPromise = fetch('/api/v1/auth/token/refresh/', {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ refresh }),
    })
      .then(async (res) => {
        if (res.status === 400 || res.status === 401) {
          lastRefreshRejectedByServer = true;
          localStorage.removeItem('ango_access_token');
          localStorage.removeItem('ango_refresh_token');
          return null;
        }
        if (!res.ok) {
          return null;
        }
        const data = await res.json().catch(() => null);
        if (data && data.access) {
          lastRefreshRejectedByServer = false;
          localStorage.setItem('ango_access_token', data.access);
          if (data.refresh) localStorage.setItem('ango_refresh_token', data.refresh);
          localStorage.setItem('ango_jwt_refreshed_ms', String(Date.now()));
          return data.access;
        }
        return null;
      })
      .catch(() => null)
      .finally(() => {
        refreshPromise = null;
      });

    return refreshPromise;
  }

  function getCsrfToken() {
    try {
      const m = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
      return m ? decodeURIComponent(m[1]) : '';
    } catch {
      return '';
    }
  }

  function extractErrorMessage(data, statusCode) {
    if (typeof data === 'string') {
      const lower = data.toLowerCase();
      if (lower.includes('<!doctype') || lower.includes('<html') || lower.includes('<body') || lower.includes('server error')) {
        if (statusCode === 503) return 'Serviço temporariamente indisponível. Tente novamente em instantes.';
        if (statusCode === 502 || statusCode === 504) return 'O servidor demorou a responder. Tente novamente em segundos.';
        if (statusCode === 404) return 'Recurso não encontrado no servidor.';
        return 'Ocorreu uma falha temporária no servidor. Tente novamente em instantes.';
      }
      if (data.trim()) return data.trim();
    }
    if (data && typeof data === 'object') {
      if (data.detalhe) return data.detalhe;
      if (data.detail) return data.detail;
      if (data.erro && typeof data.erro === 'string' && !/^[a-z0-9_]+$/i.test(data.erro)) return data.erro;
      if (data.mensagem) return data.mensagem;
      for (const key of Object.keys(data)) {
        if (key === 'erro' || key === 'debug_erro') continue;
        const val = data[key];
        if (Array.isArray(val) && val.length > 0) return `${key}: ${val[0]}`;
        if (typeof val === 'string') return val;
      }
    }
    if (statusCode === 503) return 'Serviço temporariamente indisponível. Tente novamente em instantes.';
    if (statusCode === 502 || statusCode === 504) return 'Ligação ao servidor instável. Tente novamente.';
    if (statusCode === 500) return 'Erro interno temporário do servidor. Tente novamente em instantes.';
    if (statusCode === 429) return 'Muitas tentativas seguidas. Aguarde alguns instantes.';
    if (statusCode === 401) return 'Sessão expirada ou não autenticada.';
    if (statusCode === 403) return 'Sem permissão para executar esta operação.';
    return `Erro HTTP ${statusCode}`;
  }

  async function request(url, options = {}) {
    const {
      method = 'GET',
      body = null,
      headers = {},
      isMultipart = false,
      skipAuth = false,
      _retried = false,
      _transientRetried = false,
      timeoutMs = 25000,
    } = options;

    const finalHeaders = { ...headers };
    if (!isMultipart && body !== null && !finalHeaders['Content-Type']) {
      finalHeaders['Content-Type'] = 'application/json';
    }
    if (!skipAuth) {
      const token = getAccessToken();
      if (token) finalHeaders['Authorization'] = `Bearer ${token}`;
    }
    if (!['GET', 'HEAD', 'OPTIONS'].includes(method.toUpperCase()) && !finalHeaders['X-CSRFToken']) {
      const csrf = getCsrfToken();
      if (csrf) finalHeaders['X-CSRFToken'] = csrf;
    }
    const storeId = localStorage.getItem('ango_partner_store_id');
    if (storeId && url.includes('/api/v1/partner/') && !finalHeaders['X-Store-ID']) {
      finalHeaders['X-Store-ID'] = storeId;
    }

    const controller = typeof AbortController !== 'undefined' ? new AbortController() : null;
    const timer = controller ? setTimeout(() => controller.abort(), timeoutMs) : null;
    const fetchOpts = { method, headers: finalHeaders, credentials: 'same-origin' };
    if (controller) fetchOpts.signal = controller.signal;
    if (body !== null && method !== 'GET' && method !== 'HEAD') {
      fetchOpts.body = isMultipart ? body : (typeof body === 'string' ? body : JSON.stringify(body));
    }

    let res;
    try {
      res = await fetch(url, fetchOpts);
    } catch (netErr) {
      clearTimeout(timer);
      if (netErr && netErr.name === 'AbortError') {
        throw new Error('O pedido demorou demasiado tempo a responder. Verifique a ligação e tente novamente.');
      }
      throw new Error('Não foi possível ligar ao servidor. Verifique a sua ligação à Internet e tente novamente.');
    } finally {
      clearTimeout(timer);
    }

    if (method.toUpperCase() === 'GET' && [502, 503, 504].includes(res.status) && !_transientRetried) {
      await new Promise((r) => setTimeout(r, 1200));
      return request(url, { ...options, _transientRetried: true });
    }

    if (res.status === 401 && !skipAuth && !_retried && getRefreshToken()) {
      const sentToken = (finalHeaders['Authorization'] || '').replace(/^Bearer\s+/i, '');
      const latestToken = getAccessToken();
      if (latestToken && sentToken && latestToken !== sentToken) {
        return request(url, { ...options, _retried: true });
      }
      const newToken = await refreshAccessToken();
      if (newToken) {
        return request(url, { ...options, _retried: true });
      }
      if (lastRefreshRejectedByServer) {
        window.dispatchEvent(new CustomEvent('auth:expired'));
      }
    }

    if (res.status === 204 || res.status === 304) {
      return { ok: res.ok, status: res.status, data: null, headers: res.headers };
    }

    let data = null;
    const ct = res.headers.get('content-type') || '';
    if (ct.includes('application/json')) {
      data = await res.json().catch(() => null);
    } else {
      const txt = await res.text().catch(() => '');
      try { data = JSON.parse(txt); } catch { data = txt; }
    }

    if (!res.ok) {
      if (res.status === 403 && data && window.Compliance?.isBlockCode?.(data.codigo)) {
        window.Compliance.showRestrictionModal(data);
      }
      const err = new Error(extractErrorMessage(data, res.status));
      err.status = res.status;
      err.data = data;
      throw err;
    }

    return data;
  }

  async function compressImageFile(file, maxDim = 1600, quality = 0.80) {
    if (!file || !file.type.startsWith('image/') || file.type === 'image/gif' || file.type === 'image/svg+xml') {
      return file;
    }
    return new Promise((resolve) => {
      const img = new Image();
      const url = URL.createObjectURL(file);
      img.onload = () => {
        URL.revokeObjectURL(url);
        let { width, height } = img;
        const precisaRedimensionar = width > maxDim || height > maxDim;
        const ehPesada = file.size > 220 * 1024;
        if (!precisaRedimensionar && !ehPesada && file.type === 'image/webp') {
          resolve(file);
          return;
        }
        if (precisaRedimensionar) {
          const ratio = Math.min(maxDim / width, maxDim / height);
          width = Math.round(width * ratio);
          height = Math.round(height * ratio);
        }
        const canvas = document.createElement('canvas');
        canvas.width = width;
        canvas.height = height;
        const ctx = canvas.getContext('2d');
        ctx.drawImage(img, 0, 0, width, height);

        const tryEncode = (mime, ext) => new Promise((resEncode) => {
          canvas.toBlob((blob) => resEncode(blob), mime, quality);
        });

        tryEncode('image/webp', '.webp').then(async (blob) => {
          let finalBlob = blob;
          let finalMime = 'image/webp';
          let finalExt = '.webp';
          if (!finalBlob || finalBlob.type !== 'image/webp') {
            finalBlob = await tryEncode('image/jpeg', '.jpg');
            finalMime = 'image/jpeg';
            finalExt = '.jpg';
          }
          if (!finalBlob || (!precisaRedimensionar && finalBlob.size >= file.size)) {
            resolve(file);
            return;
          }
          resolve(new File([finalBlob], file.name.replace(/\.[^.]+$/, '') + finalExt, { type: finalMime }));
        });
      };
      img.onerror = () => {
        URL.revokeObjectURL(url);
        resolve(file);
      };
      img.src = url;
    });
  }

  return {
    get: (url, opts = {}) => request(url, { ...opts, method: 'GET' }),
    post: (url, body, opts = {}) => request(url, { ...opts, method: 'POST', body }),
    put: (url, body, opts = {}) => request(url, { ...opts, method: 'PUT', body }),
    patch: (url, body, opts = {}) => request(url, { ...opts, method: 'PATCH', body }),
    delete: (url, opts = {}) => request(url, { ...opts, method: 'DELETE' }),
    request,
    compressImageFile,
    refreshAccessToken,
    getAccessToken,
    getRefreshToken,
  };
})();
