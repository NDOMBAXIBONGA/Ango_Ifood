/**
 * Gestão de Autenticação Web (JWT + Sessão Django + Modal Visitante + RBAC)
 */
window.Auth = (() => {
  const USER_KEY = 'ango_user_profile';
  const ACCESS_KEY = 'ango_access_token';
  const REFRESH_KEY = 'ango_refresh_token';

  function getUser() {
    try {
      const raw = localStorage.getItem(USER_KEY);
      return raw ? JSON.parse(raw) : null;
    } catch {
      return null;
    }
  }

  function isAuthenticated() {
    return Boolean(localStorage.getItem(ACCESS_KEY));
  }

  function isStaffOrSuperuser() {
    if (!isAuthenticated()) return false;
    const user = getUser();
    return Boolean(user && (user.is_staff === true || user.is_superuser === true));
  }

  function saveSession(tokens, perfil) {
    if (tokens && tokens.access) {
      localStorage.setItem(ACCESS_KEY, tokens.access);
    }
    if (tokens && tokens.refresh) {
      localStorage.setItem(REFRESH_KEY, tokens.refresh);
    }
    if (perfil) {
      localStorage.setItem(USER_KEY, JSON.stringify(perfil));
      if (perfil.loja_id) localStorage.setItem('ango_partner_store_id', perfil.loja_id);
    }
    updateHeaderUserUI();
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
        localStorage.setItem(USER_KEY, JSON.stringify(data.perfil));
        if (data.perfil.loja_id) {
          localStorage.setItem('ango_partner_store_id', data.perfil.loja_id);
        }
        updateHeaderUserUI();
        return data;
      }
    } catch (err) {
      if (err && err.status === 401) {
        clearLocalSession();
      }
    }
    return null;
  }

  function clearLocalSession() {
    localStorage.removeItem(ACCESS_KEY);
    localStorage.removeItem(REFRESH_KEY);
    localStorage.removeItem(USER_KEY);
    localStorage.removeItem('ango_partner_store_id');
    updateHeaderUserUI();
  }

  async function logout(redirectTo = '/') {
    try {
      await fetch('/api/v1/web-session/logout/', { method: 'POST' });
    } catch {}
    clearLocalSession();
    window.UI.toast('Sessão terminada com segurança.', 'success');
    window.location.href = redirectTo;
  }

  function getHomeUrlForRole(role) {
    switch ((role || '').toUpperCase()) {
      case 'PARCEIRO': return '/parceiro/terminal/';
      case 'ESTAFETA': return '/estafeta/radar/';
      case 'ADMIN':
      case 'OPERACOES':
      case 'SUPORTE':
      case 'FINANCEIRO': return '/operacoes/kpis/';
      default: return '/';
    }
  }

  function redirectAfterLogin(perfil) {
    const next = window.UI.getQueryParam('next');
    if (next && next.startsWith('/')) {
      window.location.href = next;
      return;
    }
    window.location.href = getHomeUrlForRole(perfil && perfil.tipo_utilizador);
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
      authSlot.innerHTML = `
        <a href="/perfil/" class="btn btn-secondary btn-sm" title="Meu Perfil">${window.UI.escapeHtml(firstName)}</a>
        <button type="button" class="btn btn-secondary btn-sm" id="header-logout-btn" title="Terminar Sessão">Sair</button>
      `;
      const btn = document.getElementById('header-logout-btn');
      if (btn) btn.onclick = () => logout('/');
    } else {
      const nextUrl = encodeURIComponent(window.location.pathname + window.location.search);
      authSlot.innerHTML = `
        <a href="/entrar/?next=${nextUrl}" class="btn btn-primary btn-sm">Entrar</a>
      `;
    }
  }

  document.addEventListener('DOMContentLoaded', () => {
    updateHeaderUserUI();
    if (isAuthenticated()) {
      refreshProfile();
    }
  });

  window.addEventListener('auth:expired', () => {
    clearLocalSession();
    window.UI.toast('A sua sessão expirou. Inicie sessão novamente.', 'warning');
  });

  return {
    getUser,
    isAuthenticated,
    isStaffOrSuperuser,
    saveSession,
    syncDjangoSession,
    refreshProfile,
    clearLocalSession,
    logout,
    getHomeUrlForRole,
    redirectAfterLogin,
    openGuestAuthModal,
    requireAuth,
    updateHeaderUserUI,
  };
})();
