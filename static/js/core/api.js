/**
 * Cliente HTTP API Unificado (fetch + JWT Auto-Refresh + Upload Multipart + Compressão Canvas)
 */
window.API = (() => {
  let refreshPromise = null;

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

    refreshPromise = fetch('/api/v1/auth/token/refresh/', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ refresh }),
    })
      .then(async (res) => {
        if (!res.ok) throw new Error('Refresh failed');
        const data = await res.json();
        if (data.access) {
          localStorage.setItem('ango_access_token', data.access);
          if (data.refresh) localStorage.setItem('ango_refresh_token', data.refresh);
          return data.access;
        }
        return null;
      })
      .catch(() => {
        localStorage.removeItem('ango_access_token');
        localStorage.removeItem('ango_refresh_token');
        return null;
      })
      .finally(() => {
        refreshPromise = null;
      });

    return refreshPromise;
  }

  function extractErrorMessage(data, statusCode) {
    if (!data) return `Erro HTTP ${statusCode}`;
    if (typeof data === 'string') return data;
    if (data.detalhe) return data.detalhe;
    if (data.detail) return data.detail;
    if (data.erro && typeof data.erro === 'string') return data.erro;
    if (data.mensagem) return data.mensagem;
    // Primeira mensagem de erro de validação DRF
    for (const key of Object.keys(data)) {
      const val = data[key];
      if (Array.isArray(val) && val.length > 0) return `${key}: ${val[0]}`;
      if (typeof val === 'string') return val;
    }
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
    } = options;

    const finalHeaders = { ...headers };
    if (!isMultipart && body !== null && !finalHeaders['Content-Type']) {
      finalHeaders['Content-Type'] = 'application/json';
    }
    if (!skipAuth) {
      const token = getAccessToken();
      if (token) finalHeaders['Authorization'] = `Bearer ${token}`;
    }
    const storeId = localStorage.getItem('ango_partner_store_id');
    if (storeId && url.includes('/api/v1/partner/') && !finalHeaders['X-Store-ID']) {
      finalHeaders['X-Store-ID'] = storeId;
    }

    const fetchOpts = { method, headers: finalHeaders };
    if (body !== null && method !== 'GET' && method !== 'HEAD') {
      fetchOpts.body = isMultipart ? body : (typeof body === 'string' ? body : JSON.stringify(body));
    }

    const res = await fetch(url, fetchOpts);

    if (res.status === 401 && !skipAuth && !_retried && getRefreshToken()) {
      const newToken = await refreshAccessToken();
      if (newToken) {
        return request(url, { ...options, _retried: true });
      }
      window.dispatchEvent(new CustomEvent('auth:expired'));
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
      const err = new Error(extractErrorMessage(data, res.status));
      err.status = res.status;
      err.data = data;
      throw err;
    }

    return data;
  }

  async function compressImageFile(file, maxDim = 1600, quality = 0.78) {
    if (!file || !file.type.startsWith('image/')) return file;
    return new Promise((resolve) => {
      const img = new Image();
      const url = URL.createObjectURL(file);
      img.onload = () => {
        URL.revokeObjectURL(url);
        let { width, height } = img;
        if (width <= maxDim && height <= maxDim) {
          resolve(file);
          return;
        }
        const ratio = Math.min(maxDim / width, maxDim / height);
        width = Math.round(width * ratio);
        height = Math.round(height * ratio);
        const canvas = document.createElement('canvas');
        canvas.width = width;
        canvas.height = height;
        const ctx = canvas.getContext('2d');
        ctx.drawImage(img, 0, 0, width, height);
        canvas.toBlob(
          (blob) => {
            if (!blob) {
              resolve(file);
              return;
            }
            resolve(new File([blob], file.name.replace(/\.[^.]+$/, '.jpg'), { type: 'image/jpeg' }));
          },
          'image/jpeg',
          quality
        );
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
    getAccessToken,
    getRefreshToken,
  };
})();
