/**
 * Gestão de Autenticação Web (JWT + Sessão Django + Modal Visitante + RBAC)
 * - Utilizadores comuns: sessão persistente contínua até logout manual.
 * - Contas Staff / Superuser: encerramento automático após 5 minutos de inatividade.
 */
window.Auth = (() => {
  const USER_KEY = 'ango_user_profile';
  const ACCESS_KEY = 'ango_access_token';
  const REFRESH_KEY = 'ango_refresh_token';
  const REFRESH_TS_KEY = 'ango_jwt_refreshed_ms';
  const STAFF_LAST_ACT_KEY = 'ango_staff_last_activity_ms';
  const STAFF_IDLE_LIMIT_MS = 5 * 60 * 1000;
  const STAFF_WARN_MS = 4 * 60 * 1000;

  let staffIntervalId = null;
  let staffListenersBound = false;
  let staffWarnedAtMs = 0;
  let lastActivityWriteMs = 0;
  let keepAliveIntervalId = null;
  let lastSilentRefreshMs = 0;
  let isLoggingOut = false;

  function getUser() {
    try {
      const raw = localStorage.getItem(USER_KEY);
      return raw ? JSON.parse(raw) : null;
    } catch {
      return null;
    }
  }

  function getAccessToken() {
    return localStorage.getItem(ACCESS_KEY) || '';
  }

  function getRefreshToken() {
    return localStorage.getItem(REFRESH_KEY) || '';
  }

  function isAuthenticated() {
    return Boolean(getAccessToken() || getRefreshToken());
  }

  function isStaffOrSuperuser() {
    if (!isAuthenticated()) return false;
    const user = getUser();
    return Boolean(user && (user.is_staff === true || user.is_superuser === true));
  }

  function getTokenExpiryMs(jwtToken) {
    if (!jwtToken || typeof jwtToken !== 'string') return 0;
    try {
      const parts = jwtToken.split('.');
      if (parts.length !== 3) return 0;
      const b64 = parts[1].replace(/-/g, '+').replace(/_/g, '/');
      const payload = JSON.parse(atob(b64));
      return payload && payload.exp ? Number(payload.exp) * 1000 : 0;
    } catch {
      return 0;
    }
  }

  function recordStaffActivity(force = false) {
    if (!isStaffOrSuperuser() || isLoggingOut) return;
    const now = Date.now();
    if (!force && now - lastActivityWriteMs < 5000) return;
    lastActivityWriteMs = now;
    staffWarnedAtMs = 0;
    localStorage.setItem(STAFF_LAST_ACT_KEY, String(now));
  }

  function stopStaffInactivityGuard() {
    if (staffIntervalId) {
      clearInterval(staffIntervalId);
      staffIntervalId = null;
    }
  }

  function stopPersistentKeepAlive() {
    if (keepAliveIntervalId) {
      clearInterval(keepAliveIntervalId);
      keepAliveIntervalId = null;
    }
  }

  async function checkStaffIdleState() {
    if (!isStaffOrSuperuser() || isLoggingOut) {
      stopStaffInactivityGuard();
      return;
    }
    const now = Date.now();
    let lastAct = Number(localStorage.getItem(STAFF_LAST_ACT_KEY) || 0);
    if (!lastAct) {
      lastAct = now;
      localStorage.setItem(STAFF_LAST_ACT_KEY, String(now));
    }

    const idleMs = now - lastAct;
    if (idleMs >= STAFF_IDLE_LIMIT_MS) {
      await logout('/entrar/?reason=staff_timeout', {
        reason: 'Sessão encerrada automaticamente após 5 minutos de inatividade.',
        toastType: 'warning',
      });
      return;
    }

    if (idleMs >= STAFF_WARN_MS && staffWarnedAtMs < lastAct) {
      staffWarnedAtMs = lastAct;
      window.UI?.toast(
        'Atenção: a sua sessão Staff/Superuser será encerrada em 1 minuto por inatividade.',
        'warning',
        7000
      );
    }

    // Se o administrador estiver ativo, renova silenciosamente JWT e sessão Django a cada ~3 min
    const accessExpMs = getTokenExpiryMs(localStorage.getItem(ACCESS_KEY));
    const refreshedMs = Number(localStorage.getItem(REFRESH_TS_KEY) || 0);
    const needsRefresh = (accessExpMs && accessExpMs - now < 120000) || (now - Math.max(refreshedMs, lastSilentRefreshMs) > 180000);
    if (idleMs < STAFF_IDLE_LIMIT_MS && needsRefresh && window.API?.refreshAccessToken) {
      lastSilentRefreshMs = now;
      const newTok = await window.API.refreshAccessToken();
      if (newTok) {
        await syncDjangoSession();
      }
    }
  }

  function startStaffInactivityGuard() {
    if (!isStaffOrSuperuser()) return;
    stopPersistentKeepAlive();

    if (!localStorage.getItem(STAFF_LAST_ACT_KEY)) {
      localStorage.setItem(STAFF_LAST_ACT_KEY, String(Date.now()));
    }

    if (!staffListenersBound) {
      staffListenersBound = true;
      ['mousemove', 'mousedown', 'keydown', 'touchstart', 'scroll', 'click'].forEach((evt) => {
        window.addEventListener(evt, () => recordStaffActivity(false), { passive: true });
      });
      document.addEventListener('visibilitychange', () => {
        if (document.visibilityState === 'visible' && isStaffOrSuperuser()) {
          checkStaffIdleState();
        }
      });
      window.addEventListener('storage', (e) => {
        if (e.key === ACCESS_KEY && !e.newValue && !isLoggingOut) {
          stopStaffInactivityGuard();
          updateHeaderUserUI();
        }
      });
    }

    if (!staffIntervalId) {
      staffIntervalId = setInterval(checkStaffIdleState, 10000);
    }
    checkStaffIdleState();
  }

  async function ensurePersistentSessionFresh() {
    if (!isAuthenticated() || isStaffOrSuperuser() || isLoggingOut) return;
    const now = Date.now();
    const accessExpMs = getTokenExpiryMs(localStorage.getItem(ACCESS_KEY));
    if (!accessExpMs || accessExpMs - now < 10 * 60 * 1000) {
      if (window.API?.refreshAccessToken && window.API.getRefreshToken()) {
        await window.API.refreshAccessToken();
      }
    }
  }

  function startPersistentKeepAlive() {
    if (!isAuthenticated() || isStaffOrSuperuser()) return;
    stopStaffInactivityGuard();
    localStorage.removeItem(STAFF_LAST_ACT_KEY);

    if (!keepAliveIntervalId) {
      keepAliveIntervalId = setInterval(ensurePersistentSessionFresh, 20 * 60 * 1000);
      document.addEventListener('visibilitychange', () => {
        if (document.visibilityState === 'visible' && isAuthenticated() && !isStaffOrSuperuser()) {
          ensurePersistentSessionFresh();
        }
      });
    }
    ensurePersistentSessionFresh();
  }

  function applySessionLifecyclePolicy() {
    if (!isAuthenticated()) {
      stopStaffInactivityGuard();
      stopPersistentKeepAlive();
      return;
    }
    if (isStaffOrSuperuser()) {
      startStaffInactivityGuard();
    } else {
      startPersistentKeepAlive();
    }
  }

  function saveSession(tokens, perfil) {
    if (tokens && tokens.access) {
      isLoggingOut = false;
      staffWarnedAtMs = 0;
      localStorage.setItem(ACCESS_KEY, tokens.access);
      localStorage.setItem(REFRESH_TS_KEY, String(Date.now()));
      if ((perfil && (perfil.is_staff === true || perfil.is_superuser === true)) || localStorage.getItem(STAFF_LAST_ACT_KEY)) {
        localStorage.setItem(STAFF_LAST_ACT_KEY, String(Date.now()));
      }
    }
    if (tokens && tokens.refresh) {
      localStorage.setItem(REFRESH_KEY, tokens.refresh);
    }
    if (perfil) {
      localStorage.setItem(USER_KEY, JSON.stringify(perfil));
      if (perfil.loja_id) localStorage.setItem('ango_partner_store_id', perfil.loja_id);
      else localStorage.removeItem('ango_partner_store_id');
      if (perfil.is_staff === true || perfil.is_superuser === true) {
        localStorage.setItem(STAFF_LAST_ACT_KEY, String(Date.now()));
      } else {
        localStorage.removeItem(STAFF_LAST_ACT_KEY);
      }
    }
    updateHeaderUserUI();
    applySessionLifecyclePolicy();
  }

  async function syncDjangoSession() {
    if (!isAuthenticated()) return null;
    try {
      const res = await window.API.post('/api/v1/web-session/sync/', {});
      if (res && res.perfil) {
        saveSession(null, res.perfil);
      }
      return res;
    } catch {
      return null;
    }
  }

  async function refreshProfile() {
    if (!isAuthenticated()) {
      updateHeaderUserUI();
      return null;
    }
    try {
      const data = await window.API.get('/api/v1/auth/profile/');
      if (data && data.perfil) {
        saveSession(null, data.perfil);
        return data;
      }
    } catch (err) {
      if (err && err.status === 401 && !localStorage.getItem(REFRESH_KEY)) {
        clearLocalSession();
      }
    }
    return null;
  }

  function clearLocalSession() {
    stopStaffInactivityGuard();
    stopPersistentKeepAlive();
    localStorage.removeItem(ACCESS_KEY);
    localStorage.removeItem(REFRESH_KEY);
    localStorage.removeItem(REFRESH_TS_KEY);
    localStorage.removeItem(STAFF_LAST_ACT_KEY);
    localStorage.removeItem(USER_KEY);
    localStorage.removeItem('ango_partner_store_id');
    updateHeaderUserUI();
  }

  async function logout(redirectTo = '/', options = {}) {
    if (isLoggingOut) return;
    isLoggingOut = true;
    const refresh = localStorage.getItem(REFRESH_KEY) || '';
    try {
      await fetch('/api/v1/web-session/logout/', {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ refresh }),
      });
    } catch {}
    clearLocalSession();
    if (window.UI) {
      window.UI.toast(options.reason || 'Sessão terminada com segurança.', options.toastType || 'success');
    }
    window.location.href = redirectTo;
  }

  function _resolveRoleAndStaff(roleOrPerfil) {
    if (roleOrPerfil && typeof roleOrPerfil === 'object') {
      return {
        role: String(roleOrPerfil.tipo_utilizador || 'CLIENTE').toUpperCase(),
        isStaff: Boolean(roleOrPerfil.is_staff === true || roleOrPerfil.is_superuser === true),
      };
    }
    const stored = getUser();
    return {
      role: String(roleOrPerfil || (stored && stored.tipo_utilizador) || 'CLIENTE').toUpperCase(),
      isStaff: Boolean(stored && (stored.is_staff === true || stored.is_superuser === true)),
    };
  }

  function getHomeUrlForRole(roleOrPerfil) {
    const { role, isStaff } = _resolveRoleAndStaff(roleOrPerfil);
    switch (role) {
      case 'PARCEIRO': return '/parceiro/terminal/';
      case 'ESTAFETA': return '/estafeta/radar/';
      case 'ADMIN': return isStaff ? '/painel-admin/' : '/operacoes/kpis/';
      case 'OPERACOES':
      case 'SUPORTE':
      case 'FINANCEIRO': return '/operacoes/kpis/';
      default: return isStaff ? '/painel-admin/' : '/';
    }
  }

  function getProfileUrlForRole(roleOrPerfil) {
    const { role, isStaff } = _resolveRoleAndStaff(roleOrPerfil);
    switch (role) {
      case 'PARCEIRO': return '/parceiro/perfil/';
      case 'ESTAFETA': return '/estafeta/perfil/';
      case 'ADMIN':
      case 'OPERACOES':
      case 'SUPORTE':
      case 'FINANCEIRO': return isStaff ? '/painel-admin/' : '/operacoes/kpis/';
      default: return isStaff ? '/painel-admin/' : '/perfil/';
    }
  }

  function isUrlCompatibleWithRole(url, roleOrPerfil) {
    if (!url || typeof url !== 'string' || !url.startsWith('/') || url.startsWith('//')) {
      return false;
    }
    const path = url.split('?')[0].split('#')[0];
    if (path.startsWith('/entrar') || path.startsWith('/registar') || path.startsWith('/manutencao')) {
      return false;
    }
    const { role, isStaff } = _resolveRoleAndStaff(roleOrPerfil);
    if (isStaff) {
      return path !== '/';
    }
    if (role === 'PARCEIRO') return path.startsWith('/parceiro/');
    if (role === 'ESTAFETA') return path.startsWith('/estafeta/');
    if (['ADMIN', 'OPERACOES', 'SUPORTE', 'FINANCEIRO'].includes(role)) {
      return path.startsWith('/operacoes/') || path.startsWith('/painel-admin/');
    }
    return (
      !path.startsWith('/parceiro/')
      && !path.startsWith('/estafeta/')
      && !path.startsWith('/operacoes/')
      && !path.startsWith('/painel-admin/')
      && !path.startsWith('/escolher-papel/')
    );
  }

  function redirectAfterLogin(perfil, options = {}) {
    const effectivePerfil = perfil || getUser();
    const explicitRedirect = options && typeof options.redirectUrl === 'string' ? options.redirectUrl : '';
    const ignoreNext = Boolean(options && options.ignoreNext);

    if (explicitRedirect && isUrlCompatibleWithRole(explicitRedirect, effectivePerfil)) {
      window.location.href = explicitRedirect;
      return;
    }
    if (!ignoreNext) {
      const next = window.UI ? window.UI.getQueryParam('next') : '';
      if (isUrlCompatibleWithRole(next, effectivePerfil)) {
        window.location.href = next;
        return;
      }
    }
    window.location.href = getHomeUrlForRole(effectivePerfil);
  }

  function openGuestAuthModal(reason = 'Inicie sessão ou crie uma conta para aceder a esta funcionalidade.') {
    const nextUrl = encodeURIComponent(window.location.pathname + window.location.search);
    window.UI.openModal({
      title: 'Aceda à sua Conta Ango_Ifood',
      bodyHtml: `
        <p class="text-sm text-muted" style="margin-top:0;">${window.UI.escapeHtml(reason)}</p>
        <div class="flex-col gap-2 mt-3">
          <a href="/entrar/?next=${nextUrl}" class="btn btn-primary btn-lg w-full">Entrar com E-mail, Telemóvel ou Senha</a>
          <a href="/registar/?next=${nextUrl}" class="btn btn-secondary btn-lg w-full">Criar Nova Conta</a>
        </div>
      `,
    });
  }

  function requireAuth({ allowedRoles = null, reason = '' } = {}) {
    if (!isAuthenticated()) {
      openGuestAuthModal(reason || 'Autentique-se para continuar.');
      return false;
    }
    if (Array.isArray(allowedRoles) && allowedRoles.length > 0) {
      const user = getUser();
      const role = ((user && user.tipo_utilizador) || 'CLIENTE').toUpperCase();
      if (!allowedRoles.includes(role) && role !== 'ADMIN' && role !== 'OPERACOES') {
        window.UI.toast(`Acesso destinado a perfis: ${allowedRoles.join(', ')}.`, 'warning');
      }
    }
    return true;
  }

  function updateHeaderUserUI() {
    const canSeeStaffPortals = isStaffOrSuperuser();
    document.querySelectorAll('[data-staff-only]').forEach((el) => {
      el.classList.toggle('hidden', !canSeeStaffPortals);
    });

    const authSlot = document.getElementById('header-auth-slot');
    if (!authSlot) return;
    const user = getUser();
    if (isAuthenticated() && user) {
      const firstName = (user.nome || user.email || 'Conta').split(' ')[0];
      const profileHref = getProfileUrlForRole(user);
      authSlot.innerHTML = `
        <a href="${profileHref}" class="btn btn-secondary btn-sm" title="Meu Perfil">${window.UI.escapeHtml(firstName)}</a>
        <button type="button" class="btn btn-secondary btn-sm" id="header-logout-btn" title="Terminar Sessão">Sair</button>
      `;
      const btn = document.getElementById('header-logout-btn');
      if (btn) btn.onclick = () => logout('/');
    } else {
      const curPath = window.location.pathname || '/';
      const loginHref = curPath === '/'
        ? '/entrar/'
        : `/entrar/?next=${encodeURIComponent(curPath + window.location.search)}`;
      authSlot.innerHTML = `
        <a href="${loginHref}" class="btn btn-primary btn-sm">Entrar</a>
      `;
    }
  }

  document.addEventListener('DOMContentLoaded', () => {
    updateHeaderUserUI();
    applySessionLifecyclePolicy();
    if (isAuthenticated()) {
      refreshProfile();
    }
  });

  window.addEventListener('auth:expired', () => {
    const wasStaff = isStaffOrSuperuser();
    clearLocalSession();
    if (wasStaff) {
      window.UI?.toast('Sessão administrativa encerrada por inatividade. Inicie sessão novamente.', 'warning');
      if (!window.location.pathname.startsWith('/entrar')) {
        window.location.href = '/entrar/?reason=staff_timeout';
      }
      return;
    }
    window.UI?.toast('A sua sessão expirou. Inicie sessão novamente.', 'warning');
  });

  return {
    getUser,
    getAccessToken,
    getRefreshToken,
    isAuthenticated,
    isStaffOrSuperuser,
    saveSession,
    syncDjangoSession,
    refreshProfile,
    clearLocalSession,
    logout,
    getHomeUrlForRole,
    getProfileUrlForRole,
    isUrlCompatibleWithRole,
    redirectAfterLogin,
    openGuestAuthModal,
    requireAuth,
    updateHeaderUserUI,
    recordStaffActivity,
  };
})();
