/**
 * Fluxo UX-First de Autenticação, Transição SPA em Tempo Real (Entrar <-> Criar Conta),
 * Seleção de Perfis (Cliente / Parceiro / Estafeta), Registo em 2 Passos e Recuperação de Senha.
 */
(() => {
  const PREFILL_IDENT_KEY = 'ango_auth_prefill_ident';
  const ROLE_LABELS = {
    CLIENTE: '🍔 Cliente',
    PARCEIRO: '🏪 Parceiro / Loja',
    ESTAFETA: '🛵 Estafeta',
    ADMIN: '🛡️ Administrador',
    OPERACOES: '📊 Operações',
    SUPORTE: '🎧 Suporte',
    FINANCEIRO: '💳 Financeiro',
  };
  const ROLE_DESCRIPTIONS = {
    CLIENTE: '🍔 <strong>Cliente:</strong> Explore lojas em Luanda, faça pedidos e acompanhe a entrega em tempo real.',
    PARCEIRO: '🏪 <strong>Parceiro:</strong> Cria a sua loja automaticamente com acesso ao Terminal KDS, Cardápio e Vitrine.',
    ESTAFETA: '🛵 <strong>Estafeta:</strong> Ativa o Radar GPS em tempo real, múltiplas corridas e Carteira Digital.',
  };
  const ROLE_ACTION_NAME = {
    CLIENTE: 'Cliente',
    PARCEIRO: 'Parceiro',
    ESTAFETA: 'Estafeta',
  };

  const escape = (v) => (window.UI ? window.UI.escapeHtml(v) : String(v || ''));

  let activeAuthMode = 'login';
  let loginSubViewSwitch = null;

  function getNextParam() {
    if (window.UI && typeof window.UI.getQueryParam === 'function') {
      return window.UI.getQueryParam('next') || '';
    }
    try {
      return new URLSearchParams(window.location.search).get('next') || '';
    } catch {
      return '';
    }
  }

  function appendNextQuery(url) {
    const next = getNextParam();
    if (!next || !next.startsWith('/')) return url;
    const sep = url.includes('?') ? '&' : '?';
    return `${url}${sep}next=${encodeURIComponent(next)}`;
  }

  function propagateNextLinks() {
    const loginHref = appendNextQuery('/entrar/');
    const registerHref = '/registar/';
    const loginLink = document.getElementById('switch-to-login-link');
    const regLink = document.getElementById('switch-to-register-link');
    const hdrToggle = document.getElementById('header-mode-toggle');
    if (loginLink) loginLink.setAttribute('href', loginHref);
    if (regLink) regLink.setAttribute('href', registerHref);
    if (hdrToggle) {
      hdrToggle.setAttribute('href', activeAuthMode === 'register' ? loginHref : registerHref);
    }
  }

  function savePrefillIdentifier(val) {
    if (!val) return;
    try {
      sessionStorage.setItem(PREFILL_IDENT_KEY, String(val).trim());
    } catch {}
  }

  function consumePrefillIdentifier() {
    try {
      const val = sessionStorage.getItem(PREFILL_IDENT_KEY) || '';
      sessionStorage.removeItem(PREFILL_IDENT_KEY);
      return val;
    } catch {
      return '';
    }
  }

  function formatAngolaPhoneDisplay(raw) {
    const cleaned = String(raw || '').replace(/[^\d+]/g, '');
    if (cleaned.startsWith('+') && !cleaned.startsWith('+244')) {
      return cleaned;
    }
    let digits = cleaned.replace(/\D/g, '');
    if (digits.startsWith('00244')) digits = digits.slice(5);
    else if (digits.startsWith('244') && digits.length > 9) digits = digits.slice(3);
    else if (digits.startsWith('09') && digits.length === 10) digits = digits.slice(1);
    digits = digits.slice(0, 9);
    if (digits.length <= 3) return digits;
    if (digits.length <= 6) return `${digits.slice(0, 3)} ${digits.slice(3)}`;
    return `${digits.slice(0, 3)} ${digits.slice(3, 6)} ${digits.slice(6)}`;
  }

  function normalizeAngolaPhoneForApi(raw) {
    const str = String(raw || '').trim();
    if (!str) return '';
    const compact = str.replace(/[\s\-\.\(\)]+/g, '');
    if (!compact) return '';
    if (compact.startsWith('00244') && /^\d{14,}$/.test(compact)) {
      return `+${compact.slice(2)}`;
    }
    if (compact.startsWith('2449') && /^\d{12}$/.test(compact)) {
      return `+${compact}`;
    }
    if (compact.startsWith('09') && /^\d{10}$/.test(compact)) {
      return `+244${compact.slice(1)}`;
    }
    if (/^9\d{8}$/.test(compact)) {
      return `+244${compact}`;
    }
    if (/^\+[1-9]\d{7,14}$/.test(compact)) {
      return compact;
    }
    if (/^\d{8,15}$/.test(compact)) {
      return `+${compact}`;
    }
    return compact;
  }

  const OFFICIAL_EMAIL_DOMAINS = new Set([
    'gmail.com', 'googlemail.com',
    'outlook.com', 'outlook.pt', 'outlook.com.br',
    'hotmail.com', 'hotmail.pt', 'hotmail.com.br',
    'live.com', 'live.pt', 'msn.com',
    'icloud.com', 'me.com', 'mac.com',
    'yahoo.com', 'yahoo.pt', 'yahoo.com.br', 'ymail.com',
    'proton.me', 'protonmail.com', 'zoho.com', 'aol.com',
    'gmx.com', 'gmx.net', 'fastmail.com',
    'sapo.pt', 'sapo.ao', 'netangola.com', 'ebonet.net', 'snet.co.ao', 'tvcabo.co.ao',
    'angoifood.ao', 'delivery.ao', 'angola.ao',
  ]);
  const OFFICIAL_INSTITUTIONAL_SUFFIXES = ['.gov.ao', '.edu.ao', '.org.ao', '.gov.pt', '.edu.pt'];
  const DISPOSABLE_EMAIL_KEYWORDS = [
    'tempmail', 'temp-mail', 'guerrilla', 'mailinator', 'yopmail', 'trashmail',
    '10minute', 'throwaway', 'disposable', 'fakeinbox', 'fakemail', 'burnermail',
    'spambox', 'minuteinbox', 'temporario', 'temporary', 'getnada', 'maildrop',
    'sharklasers', 'mohmal', 'example.com', 'test.com', 'fake.com',
  ];

  function isValidEmail(val) {
    return /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(String(val || '').trim());
  }

  function validateOfficialEmailClient(val) {
    const clean = String(val || '').trim().toLowerCase();
    if (!isValidEmail(clean)) {
      return { ok: false, message: 'Introduza um endereço de e-mail válido.' };
    }
    const domain = clean.split('@')[1] || '';
    if (DISPOSABLE_EMAIL_KEYWORDS.some((kw) => domain.includes(kw))) {
      return {
        ok: false,
        message: 'E-mails falsos ou temporários não são permitidos. Utilize um e-mail oficial (ex.: Gmail, Outlook, Hotmail, iCloud, Yahoo ou Proton).',
      };
    }
    const isOfficial = OFFICIAL_EMAIL_DOMAINS.has(domain)
      || OFFICIAL_INSTITUTIONAL_SUFFIXES.some((suf) => domain.endsWith(suf));
    if (!isOfficial) {
      return {
        ok: false,
        message: 'Apenas e-mails oficiais são aceites (ex.: Gmail, Outlook, Hotmail, iCloud, Yahoo, Proton, SAPO ou .gov.ao / .edu.ao).',
      };
    }
    return { ok: true, message: 'E-mail oficial validado.' };
  }

  function getMaxDobDate() {
    const now = new Date();
    const y = now.getFullYear() - 18;
    const m = String(now.getMonth() + 1).padStart(2, '0');
    const d = String(now.getDate()).padStart(2, '0');
    return `${y}-${m}-${d}`;
  }

  function calculateAge(dobStr) {
    if (!dobStr) return null;
    const parts = dobStr.split('-').map(Number);
    if (parts.length !== 3 || parts.some(Number.isNaN)) return null;
    const [y, m, d] = parts;
    const today = new Date();
    let age = today.getFullYear() - y;
    const monthDiff = (today.getMonth() + 1) - m;
    if (monthDiff < 0 || (monthDiff === 0 && today.getDate() < d)) {
      age -= 1;
    }
    return age;
  }

  function triggerEnterAnimation(el) {
    if (!el) return;
    el.classList.remove('is-entering');
    void el.offsetWidth;
    el.classList.add('is-entering');
  }

  function setFieldState(inputEl, feedbackEl, state, message = '', wrapperEl = null) {
    const targetBox = wrapperEl || inputEl;
    if (targetBox) {
      targetBox.classList.remove('is-valid', 'is-invalid');
      if (state === 'valid') targetBox.classList.add('is-valid');
      if (state === 'invalid') targetBox.classList.add('is-invalid');
    }
    if (inputEl) {
      inputEl.setAttribute('aria-invalid', state === 'invalid' ? 'true' : 'false');
    }
    if (feedbackEl) {
      feedbackEl.classList.remove('is-error', 'is-success');
      if (state === 'invalid') feedbackEl.classList.add('is-error');
      if (state === 'valid') feedbackEl.classList.add('is-success');
      feedbackEl.textContent = message || '';
    }
  }

  function showInlineAlert(container, { type = 'error', title = '', message = '', actions = [] } = {}) {
    if (!container) return;
    container.className = `auth-alert is-${type}`;
    const actionsHtml = (actions || [])
      .map((act, idx) => `<button type="button" class="btn btn-sm ${idx === 0 ? 'btn-primary' : 'btn-secondary'}" data-alert-action="${idx}">${escape(act.label)}</button>`)
      .join('');
    container.innerHTML = `
      ${title ? `<div class="auth-alert-title">${escape(title)}</div>` : ''}
      ${message ? `<div>${escape(message)}</div>` : ''}
      ${actionsHtml ? `<div class="auth-alert-actions">${actionsHtml}</div>` : ''}
    `;
    container.classList.remove('hidden');
    container.querySelectorAll('[data-alert-action]').forEach((btn) => {
      const idx = Number(btn.getAttribute('data-alert-action'));
      const act = actions[idx];
      if (act && typeof act.onClick === 'function') {
        btn.addEventListener('click', act.onClick);
      }
    });
  }

  function hideInlineAlert(container) {
    if (!container) return;
    container.classList.add('hidden');
    container.innerHTML = '';
  }

  function initPasswordToggle(btnId, inputId) {
    const btn = document.getElementById(btnId);
    const input = document.getElementById(inputId);
    if (!btn || !input) return;
    btn.addEventListener('click', () => {
      const hidden = input.type === 'password';
      input.type = hidden ? 'text' : 'password';
      btn.textContent = hidden ? '🙈' : '👁';
      btn.setAttribute('aria-pressed', hidden ? 'true' : 'false');
    });
  }

  function evaluatePasswordStrength(pwd) {
    const s = String(pwd || '');
    const hasLen6 = s.length >= 6;
    const hasLen8 = s.length >= 8;
    const hasMix = /[a-zA-Z]/.test(s) && /\d/.test(s);
    const hasUpperOrSym = /[A-Z]/.test(s) || /[^a-zA-Z0-9]/.test(s);

    let score = 0;
    if (s.length > 0) score = 1;
    if (hasLen6 && (hasMix || hasLen8)) score = 2;
    if (hasLen8 && hasMix) score = 3;
    if (hasLen8 && hasMix && hasUpperOrSym) score = 4;

    const labels = ['Força da palavra-passe', 'Fraca — adicione mais caracteres', 'Razoável', 'Boa segurança', 'Excelente — palavra-passe forte'];
    return { score, label: labels[score], hasLen6, hasMix, hasUpperOrSym };
  }

  function bindPasswordMeter(inputId, meterId, labelId, rulesMap = null) {
    const input = document.getElementById(inputId);
    const meter = document.getElementById(meterId);
    const label = document.getElementById(labelId);
    if (!input || !meter) return;

    const update = () => {
      const res = evaluatePasswordStrength(input.value);
      meter.setAttribute('data-score', String(res.score));
      if (label) label.textContent = res.label;
      if (rulesMap) {
        if (rulesMap.len) rulesMap.len.classList.toggle('is-met', res.hasLen6);
        if (rulesMap.mix) rulesMap.mix.classList.toggle('is-met', res.hasMix);
        if (rulesMap.upper) rulesMap.upper.classList.toggle('is-met', res.hasUpperOrSym);
      }
    };
    input.addEventListener('input', update);
    update();
  }

  function initOtpGroup(containerId, onComplete = null) {
    const wrap = document.getElementById(containerId);
    if (!wrap) return { getValue: () => '', clear: () => {}, resetAutoSubmit: () => {}, focusFirst: () => {} };
    const boxes = Array.from(wrap.querySelectorAll('.otp-box'));
    let lastAutoSubmittedCode = '';

    const syncStylesAndTrigger = () => {
      boxes.forEach((b) => b.classList.toggle('is-filled', b.value.length === 1));
      const code = boxes.map((b) => b.value).join('');
      if (code.length < 6) {
        lastAutoSubmittedCode = '';
        return;
      }
      if (code.length === 6 && typeof onComplete === 'function' && code !== lastAutoSubmittedCode) {
        lastAutoSubmittedCode = code;
        onComplete(code);
      }
    };

    boxes.forEach((box, idx) => {
      box.addEventListener('input', (e) => {
        const digits = String(e.target.value || '').replace(/\D/g, '');
        if (!digits) {
          box.value = '';
          syncStylesAndTrigger();
          return;
        }
        if (digits.length > 1) {
          for (let i = 0; i < digits.length && idx + i < boxes.length; i += 1) {
            boxes[idx + i].value = digits[i];
          }
          const nextIdx = Math.min(idx + digits.length, boxes.length - 1);
          boxes[nextIdx].focus();
        } else {
          box.value = digits;
          if (idx < boxes.length - 1) boxes[idx + 1].focus();
        }
        syncStylesAndTrigger();
      });

      box.addEventListener('keydown', (e) => {
        if (e.key === 'Backspace' && !box.value && idx > 0) {
          boxes[idx - 1].value = '';
          boxes[idx - 1].focus();
          syncStylesAndTrigger();
        } else if (e.key === 'ArrowLeft' && idx > 0) {
          boxes[idx - 1].focus();
        } else if (e.key === 'ArrowRight' && idx < boxes.length - 1) {
          boxes[idx + 1].focus();
        }
      });

      box.addEventListener('paste', (e) => {
        const pasted = (e.clipboardData || window.clipboardData).getData('text') || '';
        const digits = pasted.replace(/\D/g, '').slice(0, 6);
        if (!digits) return;
        e.preventDefault();
        boxes.forEach((b, i) => {
          b.value = digits[i] || '';
        });
        const focusIdx = Math.min(digits.length, boxes.length - 1);
        boxes[focusIdx].focus();
        syncStylesAndTrigger();
      });
    });

    return {
      getValue: () => boxes.map((b) => b.value).join(''),
      clear: () => {
        lastAutoSubmittedCode = '';
        boxes.forEach((b) => {
          b.value = '';
          b.classList.remove('is-filled');
        });
      },
      resetAutoSubmit: () => {
        lastAutoSubmittedCode = '';
      },
      focusFirst: () => {
        if (boxes[0]) boxes[0].focus();
      },
    };
  }

  function createCooldownController(btnEl, seconds = 60) {
    let timerId = null;
    return {
      start() {
        if (!btnEl) return;
        if (timerId) clearInterval(timerId);
        let remaining = seconds;
        btnEl.disabled = true;
        btnEl.textContent = `Reenviar em ${remaining}s`;
        timerId = setInterval(() => {
          remaining -= 1;
          if (remaining <= 0) {
            clearInterval(timerId);
            timerId = null;
            btnEl.disabled = false;
            btnEl.textContent = 'Reenviar código';
          } else {
            btnEl.textContent = `Reenviar em ${remaining}s`;
          }
        }, 1000);
      },
      stop() {
        if (timerId) {
          clearInterval(timerId);
          timerId = null;
        }
        if (btnEl) {
          btnEl.disabled = false;
          btnEl.textContent = 'Reenviar código';
        }
      },
    };
  }

  async function completeSessionAndRedirect(res, welcomeText, options = {}) {
    if (res && res.tokens) {
      const effectivePerfil = res.perfil || (options.fallbackRole ? { tipo_utilizador: options.fallbackRole } : null);
      window.Auth.saveSession(res.tokens, effectivePerfil);
      await window.Auth.syncDjangoSession();
      if (window.UI && welcomeText) {
        window.UI.toast(welcomeText, 'success');
      }
      window.Auth.redirectAfterLogin(effectivePerfil, {
        ignoreNext: Boolean(options.ignoreNext),
        redirectUrl: res.redirect_url || '',
      });
    }
  }

  function initSessionBanner(bannerId = 'already-auth-banner') {
    const banner = document.getElementById(bannerId);
    if (!banner || !window.Auth || !window.Auth.isAuthenticated()) return;
    const user = window.Auth.getUser() || {};
    const nome = user.nome || user.email || user.telemovel || 'Utilizador';
    const initial = String(nome).trim().charAt(0).toUpperCase() || 'A';
    const roleLabel = ROLE_LABELS[(user.tipo_utilizador || 'CLIENTE').toUpperCase()] || 'Cliente';

    banner.innerHTML = `
      <div class="auth-session-row">
        <span class="auth-avatar-chip">${escape(initial)}</span>
        <div>
          <div class="font-bold text-sm">Já tem sessão iniciada como ${escape(nome)}</div>
          <div class="text-xs text-muted">Perfil ativo: ${escape(roleLabel)}</div>
        </div>
      </div>
      <div class="auth-session-actions">
        <button type="button" id="banner-continue-btn" class="btn btn-primary btn-sm">Continuar para o Painel →</button>
        <button type="button" id="banner-logout-btn" class="btn btn-secondary btn-sm">Usar outra conta</button>
      </div>
    `;
    banner.classList.remove('hidden');

    document.getElementById('banner-continue-btn')?.addEventListener('click', () => {
      window.Auth.redirectAfterLogin(user);
    });
    document.getElementById('banner-logout-btn')?.addEventListener('click', () => {
      window.Auth.logout(window.location.pathname + window.location.search);
    });
  }

  function setButtonLoading(btn, loading, loadingLabel, defaultLabel) {
    if (!btn) return;
    btn.disabled = Boolean(loading);
    btn.textContent = loading ? loadingLabel : defaultLabel;
  }

  /* ==========================================================================
     TRANSITÃO SPA EM TEMPO REAL ENTRE ENTRAR <-> CRIAR CONTA (SEM RELOAD)
     ========================================================================== */
  function setAuthMode(mode, { pushHistory = true, prefillValue = '', resetSubView = false } = {}) {
    const portalRoot = document.getElementById('auth-portal-root');
    const loginPane = document.getElementById('auth-pane-login');
    const regPane = document.getElementById('auth-pane-register');
    if (!portalRoot || !loginPane || !regPane) return;

    const targetMode = mode === 'register' ? 'register' : 'login';
    const previousMode = activeAuthMode;
    activeAuthMode = targetMode;

    const alertBox = document.getElementById('auth-inline-alert');
    hideInlineAlert(alertBox);

    // Transfere identificador já digitado entre Login e Registo sem perder dados
    const loginIdentEl = document.getElementById('login-identifier');
    const regEmailEl = document.getElementById('reg-email');
    const regPhoneEl = document.getElementById('reg-telemovel');
    const carried = prefillValue || (
      previousMode === 'login' && targetMode === 'register'
        ? (loginIdentEl?.value || '').trim()
        : previousMode === 'register' && targetMode === 'login'
          ? (regEmailEl?.value || regPhoneEl?.value || '').trim()
          : ''
    );

    if (carried) {
      if (targetMode === 'register') {
        if (carried.includes('@') && regEmailEl && !regEmailEl.value) {
          regEmailEl.value = carried.toLowerCase();
        } else if (!carried.includes('@') && regPhoneEl && !regPhoneEl.value) {
          regPhoneEl.value = formatAngolaPhoneDisplay(carried);
        }
      } else if (loginIdentEl && !loginIdentEl.value) {
        loginIdentEl.value = carried;
      }
    }

    // Atualiza Switcher deslizante
    const modeSwitch = document.getElementById('auth-mode-switch');
    const switchLogin = document.getElementById('switch-to-login-link');
    const switchReg = document.getElementById('switch-to-register-link');
    if (modeSwitch) modeSwitch.setAttribute('data-active-mode', targetMode);
    if (switchLogin) {
      switchLogin.classList.toggle('is-active', targetMode === 'login');
      switchLogin.setAttribute('aria-current', targetMode === 'login' ? 'page' : 'false');
    }
    if (switchReg) {
      switchReg.classList.toggle('is-active', targetMode === 'register');
      switchReg.setAttribute('aria-current', targetMode === 'register' ? 'page' : 'false');
    }

    // Atualiza botão no Header
    const hdrToggle = document.getElementById('header-mode-toggle');
    if (hdrToggle) {
      if (targetMode === 'register') {
        hdrToggle.textContent = 'Já tenho conta';
        hdrToggle.setAttribute('data-auth-switch', 'login');
        hdrToggle.setAttribute('href', appendNextQuery('/entrar/'));
      } else {
        hdrToggle.textContent = 'Criar Conta';
        hdrToggle.setAttribute('data-auth-switch', 'register');
        hdrToggle.setAttribute('href', '/registar/');
      }
    }

    // Alterna painéis com transição em tempo real
    if (targetMode === 'register') {
      loginPane.classList.add('hidden');
      regPane.classList.remove('hidden');
      triggerEnterAnimation(regPane);
    } else {
      regPane.classList.add('hidden');
      loginPane.classList.remove('hidden');
      if (resetSubView && typeof loginSubViewSwitch === 'function') {
        loginSubViewSwitch('password');
      }
      triggerEnterAnimation(loginPane);
    }

    // Alterna Painel Esquerdo (Brand Showcase) em tempo real
    document.querySelectorAll('.brand-state[data-brand-mode]').forEach((el) => {
      const isMatch = el.getAttribute('data-brand-mode') === targetMode;
      el.classList.toggle('hidden', !isMatch);
      el.classList.toggle('is-active', isMatch);
      if (isMatch) triggerEnterAnimation(el);
    });

    // Atualiza título e URL sem recarregar a página
    const brandName = document.querySelector('[data-brand-name]')?.textContent?.trim() || 'Ango_Ifood';
    document.title = `${targetMode === 'register' ? 'Criar Conta' : 'Entrar'} — ${brandName}`;

    if (pushHistory && window.history && typeof window.history.pushState === 'function') {
      const targetUrl = appendNextQuery(targetMode === 'register' ? '/registar/' : '/entrar/');
      if (window.location.pathname !== (targetMode === 'register' ? '/registar/' : '/entrar/')) {
        window.history.pushState({ authMode: targetMode }, '', targetUrl);
      }
    }
  }

  function initSpaModeSwitcher() {
    const portalRoot = document.getElementById('auth-portal-root');
    if (!portalRoot) return;

    const initial = portalRoot.getAttribute('data-initial-mode') === 'register' ? 'register' : 'login';
    activeAuthMode = initial;
    propagateNextLinks();

    document.addEventListener('click', (e) => {
      const switcher = e.target.closest('[data-auth-switch]');
      if (!switcher) return;
      e.preventDefault();
      const target = switcher.getAttribute('data-auth-switch');
      setAuthMode(target, { pushHistory: true, resetSubView: target === 'login' });
    });

    window.addEventListener('popstate', (e) => {
      const fromState = e.state?.authMode;
      const mode = fromState || (window.location.pathname.includes('registar') ? 'register' : 'login');
      setAuthMode(mode, { pushHistory: false });
    });
  }

  /* ==========================================================================
     PAINEL DE LOGIN (/entrar/)
     ========================================================================== */
  function initLoginPage() {
    const formPwd = document.getElementById('form-login-password');
    if (!formPwd) return;

    const alertBox = document.getElementById('auth-inline-alert');
    const viewPwd = document.getElementById('view-login-password');
    const viewOtp = document.getElementById('view-login-otp');
    const viewForgot = document.getElementById('view-forgot-password');

    const identInput = document.getElementById('login-identifier');
    const identFb = document.getElementById('login-identifier-feedback');
    const pwdInput = document.getElementById('login-password');
    const pwdFb = document.getElementById('login-password-feedback');
    const btnPwdLogin = document.getElementById('btn-password-login');

    const prefill = consumePrefillIdentifier();
    if (prefill && !identInput.value) {
      identInput.value = prefill;
    }

    try {
      const params = new URLSearchParams(window.location.search);
      if (params.get('reason') === 'staff_timeout') {
        showInlineAlert(alertBox, {
          type: 'warning',
          title: '🔒 Sessão encerrada por inatividade (5 min)',
          message: 'Para proteger a sua conta Staff/Superuser, a sessão foi terminada automaticamente após 5 minutos sem atividade. Inicie sessão novamente.',
        });
      }
    } catch {}

    initPasswordToggle('toggle-login-pwd', 'login-password');
    initPasswordToggle('toggle-forgot-pwd', 'forgot-new-password');
    initPasswordToggle('toggle-forgot-confirm', 'forgot-confirm-password');
    bindPasswordMeter('forgot-new-password', 'forgot-pwd-strength', 'forgot-pwd-label');

    function switchView(mode) {
      hideInlineAlert(alertBox);
      [viewPwd, viewOtp, viewForgot].forEach((v) => v && v.classList.add('hidden'));
      if (mode === 'otp') {
        viewOtp.classList.remove('hidden');
        triggerEnterAnimation(viewOtp);
        const currentIdent = identInput.value.trim();
        const otpEmail = document.getElementById('otp-login-email');
        if (currentIdent.includes('@') && otpEmail && !otpEmail.value) {
          otpEmail.value = currentIdent;
        }
        otpEmail?.focus();
      } else if (mode === 'forgot') {
        viewForgot.classList.remove('hidden');
        triggerEnterAnimation(viewForgot);
        const currentIdent = identInput.value.trim();
        const forgotEmail = document.getElementById('forgot-email');
        if (currentIdent.includes('@') && forgotEmail && !forgotEmail.value) {
          forgotEmail.value = currentIdent;
        }
        forgotEmail?.focus();
      } else {
        viewPwd.classList.remove('hidden');
        triggerEnterAnimation(viewPwd);
        identInput.focus();
      }
    }
    loginSubViewSwitch = switchView;

    document.getElementById('btn-open-otp-login')?.addEventListener('click', () => switchView('otp'));
    document.getElementById('btn-open-forgot')?.addEventListener('click', () => switchView('forgot'));
    document.querySelectorAll('[data-back-to-password]').forEach((btn) => {
      btn.addEventListener('click', () => switchView('password'));
    });

    // Submissão Login com E-mail/Telemóvel + Palavra-passe
    formPwd.addEventListener('submit', async (e) => {
      e.preventDefault();
      hideInlineAlert(alertBox);

      const ident = identInput.value.trim();
      const pwd = pwdInput.value;
      let valid = true;

      if (!ident) {
        setFieldState(identInput, identFb, 'invalid', 'Informe o seu e-mail ou número de telemóvel.');
        valid = false;
      } else {
        setFieldState(identInput, identFb, '', '');
      }

      if (!pwd) {
        setFieldState(pwdInput, pwdFb, 'invalid', 'Introduza a sua palavra-passe.');
        valid = false;
      } else {
        setFieldState(pwdInput, pwdFb, '', '');
      }
      if (!valid) return;

      setButtonLoading(btnPwdLogin, true, 'A entrar...', 'Entrar na Conta');
      try {
        const res = await window.API.post('/api/v1/auth/login/', {
          identificador: ident,
          email: ident,
          password: pwd,
        }, { skipAuth: true });
        await completeSessionAndRedirect(res, 'Sessão iniciada com sucesso!');
      } catch (err) {
        const code = err?.data?.erro || '';
        const detail = err?.data?.detalhe || err.message || 'Não foi possível iniciar sessão.';

        if (code === 'utilizador_nao_encontrado') {
          setFieldState(identInput, identFb, 'invalid', 'Conta não encontrada para este identificador.');
          showInlineAlert(alertBox, {
            type: 'warning',
            title: 'Conta não encontrada',
            message: detail,
            actions: [
              {
                label: 'Criar conta com estes dados',
                onClick: () => setAuthMode('register', { pushHistory: true, prefillValue: ident }),
              },
            ],
          });
        } else if (code === 'senha_nao_configurada') {
          showInlineAlert(alertBox, {
            type: 'info',
            title: 'Defina uma palavra-passe para esta conta',
            message: detail,
            actions: [
              { label: 'Definir palavra-passe por E-mail', onClick: () => switchView('forgot') },
              { label: 'Entrar com Código OTP', onClick: () => switchView('otp') },
            ],
          });
        } else if (code === 'credenciais_invalidas') {
          setFieldState(pwdInput, pwdFb, 'invalid', 'Palavra-passe incorreta.');
          showInlineAlert(alertBox, {
            type: 'error',
            title: 'Palavra-passe incorreta',
            message: detail,
            actions: [{ label: 'Recuperar palavra-passe', onClick: () => switchView('forgot') }],
          });
        } else {
          showInlineAlert(alertBox, { type: 'error', title: 'Falha ao iniciar sessão', message: detail });
        }
      } finally {
        setButtonLoading(btnPwdLogin, false, 'A entrar...', 'Entrar na Conta');
      }
    });

    // Submissão Login por E-mail OTP
    const formOtpReq = document.getElementById('form-otp-request');
    const otpVerifyStep = document.getElementById('otp-login-verify-step');
    const otpEmailInput = document.getElementById('otp-login-email');
    const otpEmailFb = document.getElementById('otp-login-email-feedback');
    const otpCodeFb = document.getElementById('otp-login-code-feedback');
    const btnOtpSend = document.getElementById('btn-otp-send');
    const btnOtpVerify = document.getElementById('btn-otp-verify');
    const btnOtpResend = document.getElementById('btn-otp-resend');
    const otpCooldown = createCooldownController(btnOtpResend, 60);
    let activeOtpEmail = '';
    let otpVerifyBusy = false;

    const verifyOtpLogin = async (codeOverride = null) => {
      if (otpVerifyBusy) return;
      const code = codeOverride || otpGroup.getValue();
      if (!/^\d{6}$/.test(code)) {
        if (otpCodeFb) {
          otpCodeFb.className = 'field-feedback is-error';
          otpCodeFb.textContent = 'Introduza os 6 dígitos enviados para o seu e-mail.';
        }
        return;
      }
      otpVerifyBusy = true;
      hideInlineAlert(alertBox);
      if (otpCodeFb) {
        otpCodeFb.className = 'field-feedback';
        otpCodeFb.textContent = '';
      }
      setButtonLoading(btnOtpVerify, true, 'A validar código...', 'Confirmar Código & Entrar');

      try {
        const res = await window.API.post('/api/v1/auth/email/verify/', {
          email: activeOtpEmail,
          codigo_otp: code,
        }, { skipAuth: true });

        if (res.tokens) {
          await completeSessionAndRedirect(res, 'E-mail confirmado com sucesso!');
        } else {
          if (window.UI) window.UI.toast('E-mail verificado! Conclua o seu registo.', 'info');
          setAuthMode('register', { pushHistory: true, prefillValue: activeOtpEmail });
        }
      } catch (err) {
        const msg = err?.data?.detalhe || err.message || 'Código inválido ou expirado.';
        if (otpCodeFb) {
          otpCodeFb.className = 'field-feedback is-error';
          otpCodeFb.textContent = msg;
        }
        showInlineAlert(alertBox, { type: 'error', title: 'Código não aceite', message: msg });
      } finally {
        otpVerifyBusy = false;
        setButtonLoading(btnOtpVerify, false, 'A validar código...', 'Confirmar Código & Entrar');
      }
    };

    const otpGroup = initOtpGroup('otp-login-digits', (code) => verifyOtpLogin(code));

    async function sendLoginOtp(email) {
      hideInlineAlert(alertBox);
      setButtonLoading(btnOtpSend, true, 'A enviar código...', 'Enviar Código de 6 Dígitos');
      try {
        const res = await window.API.post('/api/v1/auth/email/request/', { email }, { skipAuth: true });
        activeOtpEmail = email;
        document.getElementById('otp-target-email').textContent = email;
        formOtpReq.classList.add('hidden');
        otpVerifyStep.classList.remove('hidden');
        otpGroup.clear();
        otpGroup.resetAutoSubmit?.();
        otpGroup.focusFirst();
        otpCooldown.start();
        if (res.otp_hint && window.UI) {
          window.UI.toast(`Código de teste: ${res.otp_hint}`, 'info', 9000);
        }
      } catch (err) {
        const msg = err?.data?.detalhe || err.message || 'Não foi possível enviar o código.';
        showInlineAlert(alertBox, { type: 'error', title: 'Erro ao enviar código', message: msg });
      } finally {
        setButtonLoading(btnOtpSend, false, 'A enviar código...', 'Enviar Código de 6 Dígitos');
      }
    }

    formOtpReq?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const email = otpEmailInput.value.trim().toLowerCase();
      if (!isValidEmail(email)) {
        setFieldState(otpEmailInput, otpEmailFb, 'invalid', 'Introduza um endereço de e-mail válido.');
        return;
      }
      setFieldState(otpEmailInput, otpEmailFb, 'valid', '');
      await sendLoginOtp(email);
    });

    btnOtpVerify?.addEventListener('click', () => verifyOtpLogin());
    btnOtpResend?.addEventListener('click', async () => {
      if (activeOtpEmail) await sendLoginOtp(activeOtpEmail);
    });
    document.getElementById('btn-otp-change-email')?.addEventListener('click', () => {
      otpVerifyStep.classList.add('hidden');
      formOtpReq.classList.remove('hidden');
      otpCooldown.stop();
      otpEmailInput.focus();
    });

    // Recuperação / Definição de Palavra-passe via E-mail OTP
    const formForgotReq = document.getElementById('form-forgot-request');
    const formForgotConfirm = document.getElementById('form-forgot-confirm');
    const forgotEmailInput = document.getElementById('forgot-email');
    const forgotEmailFb = document.getElementById('forgot-email-feedback');
    const forgotOtpFb = document.getElementById('forgot-otp-feedback');
    const forgotNewPwd = document.getElementById('forgot-new-password');
    const forgotNewPwdFb = document.getElementById('forgot-new-password-feedback');
    const forgotConfPwd = document.getElementById('forgot-confirm-password');
    const forgotConfPwdFb = document.getElementById('forgot-confirm-password-feedback');
    const btnForgotSend = document.getElementById('btn-forgot-send');
    const btnForgotSubmit = document.getElementById('btn-forgot-submit');
    const btnForgotResend = document.getElementById('btn-forgot-resend');
    const forgotCooldown = createCooldownController(btnForgotResend, 60);
    const forgotOtpGroup = initOtpGroup('forgot-otp-digits', () => forgotNewPwd?.focus());
    let activeForgotEmail = '';

    async function sendForgotOtp(email) {
      hideInlineAlert(alertBox);
      setButtonLoading(btnForgotSend, true, 'A enviar código...', 'Enviar Código de Recuperação');
      try {
        const res = await window.API.post('/api/v1/auth/email/request/', { email }, { skipAuth: true });
        activeForgotEmail = email;
        document.getElementById('forgot-target-email').textContent = email;
        formForgotReq.classList.add('hidden');
        formForgotConfirm.classList.remove('hidden');
        forgotOtpGroup.clear();
        forgotOtpGroup.focusFirst();
        forgotCooldown.start();
        if (res.otp_hint && window.UI) {
          window.UI.toast(`Código de recuperação: ${res.otp_hint}`, 'info', 9000);
        }
      } catch (err) {
        const msg = err?.data?.detalhe || err.message || 'Erro ao enviar código de recuperação.';
        showInlineAlert(alertBox, { type: 'error', title: 'Não foi possível enviar o código', message: msg });
      } finally {
        setButtonLoading(btnForgotSend, false, 'A enviar código...', 'Enviar Código de Recuperação');
      }
    }

    formForgotReq?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const email = forgotEmailInput.value.trim().toLowerCase();
      if (!isValidEmail(email)) {
        setFieldState(forgotEmailInput, forgotEmailFb, 'invalid', 'Introduza um endereço de e-mail válido.');
        return;
      }
      setFieldState(forgotEmailInput, forgotEmailFb, 'valid', '');
      await sendForgotOtp(email);
    });

    btnForgotResend?.addEventListener('click', async () => {
      if (activeForgotEmail) await sendForgotOtp(activeForgotEmail);
    });
    document.getElementById('btn-forgot-change-email')?.addEventListener('click', () => {
      formForgotConfirm.classList.add('hidden');
      formForgotReq.classList.remove('hidden');
      forgotCooldown.stop();
      forgotEmailInput.focus();
    });

    formForgotConfirm?.addEventListener('submit', async (e) => {
      e.preventDefault();
      hideInlineAlert(alertBox);
      const code = forgotOtpGroup.getValue();
      const novaSenha = forgotNewPwd.value;
      const confSenha = forgotConfPwd.value;
      let ok = true;

      if (!/^\d{6}$/.test(code)) {
        if (forgotOtpFb) {
          forgotOtpFb.className = 'field-feedback is-error';
          forgotOtpFb.textContent = 'Introduza o código completo de 6 dígitos.';
        }
        ok = false;
      } else if (forgotOtpFb) {
        forgotOtpFb.className = 'field-feedback';
        forgotOtpFb.textContent = '';
      }

      if (novaSenha.length < 6) {
        setFieldState(forgotNewPwd, forgotNewPwdFb, 'invalid', 'A palavra-passe deve ter pelo menos 6 caracteres.');
        ok = false;
      } else {
        setFieldState(forgotNewPwd, forgotNewPwdFb, 'valid', '');
      }

      if (confSenha !== novaSenha || !confSenha) {
        setFieldState(forgotConfPwd, forgotConfPwdFb, 'invalid', 'As palavras-passe não coincidem.');
        ok = false;
      } else {
        setFieldState(forgotConfPwd, forgotConfPwdFb, 'valid', 'Palavras-passe iguais.');
      }

      if (!ok) return;

      setButtonLoading(btnForgotSubmit, true, 'A guardar nova senha...', 'Atualizar Palavra-passe & Entrar');
      try {
        const res = await window.API.post('/api/v1/auth/password-reset/confirm/', {
          email: activeForgotEmail,
          codigo_otp: code,
          nova_senha: novaSenha,
        }, { skipAuth: true });
        await completeSessionAndRedirect(res, 'Palavra-passe atualizada e sessão iniciada!');
      } catch (err) {
        const msg = err?.data?.detalhe || err.message || 'Não foi possível atualizar a palavra-passe.';
        showInlineAlert(alertBox, { type: 'error', title: 'Falha na redefinição', message: msg });
      } finally {
        setButtonLoading(btnForgotSubmit, false, 'A guardar nova senha...', 'Atualizar Palavra-passe & Entrar');
      }
    });
  }

  /* ==========================================================================
     PAINEL DE REGISTO EM 3 PASSOS (/registar/) COM VERIFICAÇÃO OTP DE E-MAIL
     ========================================================================== */
  function initRegisterPage() {
    const form = document.getElementById('form-register');
    if (!form) return;

    const alertBox = document.getElementById('auth-inline-alert');
    const step1El = document.getElementById('reg-step-1');
    const step2El = document.getElementById('reg-step-2');
    const step3El = document.getElementById('reg-step-3');
    const pill1 = document.getElementById('step-pill-1');
    const pill2 = document.getElementById('step-pill-2');
    const pill3 = document.getElementById('step-pill-3');

    const nomeInput = document.getElementById('reg-nome');
    const nomeFb = document.getElementById('reg-nome-feedback');
    const emailInput = document.getElementById('reg-email');
    const emailFb = document.getElementById('reg-email-feedback');
    const phoneInput = document.getElementById('reg-telemovel');
    const phoneGroup = document.getElementById('reg-telemovel-group');
    const phoneFb = document.getElementById('reg-telemovel-feedback');

    const dobInput = document.getElementById('reg-dob');
    const dobBadge = document.getElementById('reg-dob-badge');
    const dobFb = document.getElementById('reg-dob-feedback');
    const pwdInput = document.getElementById('reg-password');
    const pwdFb = document.getElementById('reg-password-feedback');
    const pwdConfirmInput = document.getElementById('reg-password-confirm');
    const pwdConfirmFb = document.getElementById('reg-password-confirm-feedback');
    const termsChk = document.getElementById('reg-terms');
    const privacyChk = document.getElementById('reg-privacy');
    const marketingChk = document.getElementById('reg-marketing');
    const consentsFb = document.getElementById('reg-consents-feedback');
    const btnNext = document.getElementById('btn-reg-next');
    const btnBack = document.getElementById('btn-reg-back');
    const btnEditStep1 = document.getElementById('btn-reg-edit-step1');
    const btnToStep3 = document.getElementById('btn-reg-to-step3');
    const btnBackStep2 = document.getElementById('btn-reg-back-step2');
    const btnOtpChangeEmail = document.getElementById('btn-reg-otp-change-email');
    const btnOtpResend = document.getElementById('btn-reg-otp-resend');
    const regOtpTargetEmailEl = document.getElementById('reg-otp-target-email');
    const regOtpFb = document.getElementById('reg-otp-feedback');
    const btnSubmit = document.getElementById('btn-reg-submit');
    const rolePreviewEl = document.getElementById('reg-role-preview');

    const regCooldown = createCooldownController(btnOtpResend, 60);
    const regOtpGroup = initOtpGroup('reg-otp-digits', () => {
      if (btnSubmit && !btnSubmit.disabled) {
        form.requestSubmit();
      }
    });
    let currentStep = 1;
    let otpSentForEmail = '';

    const prefill = consumePrefillIdentifier();
    if (prefill) {
      if (prefill.includes('@') && !emailInput.value) {
        emailInput.value = prefill;
      } else if (!phoneInput.value) {
        phoneInput.value = formatAngolaPhoneDisplay(prefill);
      }
    }

    if (dobInput) {
      dobInput.max = getMaxDobDate();
    }

    initPasswordToggle('toggle-reg-pwd', 'reg-password');
    initPasswordToggle('toggle-reg-pwd-confirm', 'reg-password-confirm');
    bindPasswordMeter('reg-password', 'reg-pwd-strength', 'reg-pwd-label', {
      len: document.getElementById('rule-len'),
      mix: document.getElementById('rule-mix'),
      upper: document.getElementById('rule-upper'),
    });

    let currentSelectedRole = 'CLIENTE';

    function getSelectedRole() {
      const checked = form.querySelector('input[name="tipo_utilizador"]:checked');
      return (checked && checked.value) || currentSelectedRole || 'CLIENTE';
    }

    // Cartões de papel à prova de falhas (clique + change + delegação + preview ao vivo)
    const roleContainer = document.getElementById('role-selector-cards');
    const roleCards = Array.from(document.querySelectorAll('#role-selector-cards .role-card'));

    function syncRoleCards() {
      const selectedRole = getSelectedRole();
      currentSelectedRole = selectedRole;
      roleCards.forEach((card) => {
        const radio = card.querySelector('input[type="radio"]');
        const isChecked = Boolean(radio && radio.checked);
        card.classList.toggle('is-selected', isChecked);
        card.setAttribute('aria-checked', isChecked ? 'true' : 'false');
      });

      if (rolePreviewEl) {
        rolePreviewEl.setAttribute('data-role-theme', selectedRole);
        rolePreviewEl.innerHTML = ROLE_DESCRIPTIONS[selectedRole] || ROLE_DESCRIPTIONS.CLIENTE;
      }
      if (btnNext) {
        btnNext.textContent = `Continuar como ${ROLE_ACTION_NAME[selectedRole] || 'Cliente'} →`;
      }
      if (btnSubmit && !btnSubmit.disabled) {
        btnSubmit.textContent = `Confirmar & Criar Conta (${ROLE_ACTION_NAME[selectedRole] || 'Cliente'})`;
      }
    }

    roleContainer?.addEventListener('click', (e) => {
      const card = e.target.closest('.role-card');
      if (!card) return;
      const roleVal = card.getAttribute('data-role-card');
      if (roleVal) currentSelectedRole = roleVal;
      const radio = card.querySelector('input[type="radio"]');
      if (radio && !radio.checked) {
        radio.checked = true;
        radio.dispatchEvent(new Event('change', { bubbles: true }));
      }
      syncRoleCards();
    });

    roleCards.forEach((card) => {
      const radio = card.querySelector('input[type="radio"]');
      radio?.addEventListener('change', () => {
        if (radio.checked && radio.value) currentSelectedRole = radio.value;
        syncRoleCards();
      });
    });
    syncRoleCards();

    phoneInput?.addEventListener('input', () => {
      const formatted = formatAngolaPhoneDisplay(phoneInput.value);
      if (phoneInput.value !== formatted) {
        phoneInput.value = formatted;
      }
      if (!phoneInput.value.trim()) {
        setFieldState(phoneInput, phoneFb, '', 'Pode digitar apenas os 9 dígitos (ex.: 923 400 204).', phoneGroup);
        return;
      }
      const norm = normalizeAngolaPhoneForApi(phoneInput.value);
      if (/^\+[1-9]\d{7,14}$/.test(norm)) {
        setFieldState(phoneInput, phoneFb, 'valid', `Formato pronto: ${norm}`, phoneGroup);
      } else {
        setFieldState(phoneInput, phoneFb, '', 'Continue a digitar os 9 dígitos...', phoneGroup);
      }
    });

    function validateNome() {
      const v = nomeInput.value.trim();
      if (v.length < 2) {
        setFieldState(nomeInput, nomeFb, 'invalid', 'Informe o seu nome completo (mín. 2 caracteres).');
        return false;
      }
      setFieldState(nomeInput, nomeFb, 'valid', '');
      return true;
    }

    function validateEmail() {
      const v = emailInput.value.trim().toLowerCase();
      const check = validateOfficialEmailClient(v);
      if (!check.ok) {
        setFieldState(emailInput, emailFb, 'invalid', check.message);
        return false;
      }
      setFieldState(emailInput, emailFb, 'valid', check.message);
      return true;
    }

    function validatePhoneOptional() {
      const raw = phoneInput.value.trim();
      if (!raw) {
        setFieldState(phoneInput, phoneFb, '', 'Pode digitar apenas os 9 dígitos (ex.: 923 400 204).', phoneGroup);
        return true;
      }
      const norm = normalizeAngolaPhoneForApi(raw);
      if (!/^\+[1-9]\d{7,14}$/.test(norm)) {
        setFieldState(phoneInput, phoneFb, 'invalid', 'Telemóvel inválido. Ex.: 923 400 204 ou +244923400204.', phoneGroup);
        return false;
      }
      setFieldState(phoneInput, phoneFb, 'valid', `Formato pronto: ${norm}`, phoneGroup);
      return true;
    }

    function validateDob() {
      const val = dobInput.value;
      const age = calculateAge(val);
      if (!val || age === null) {
        if (dobBadge) dobBadge.textContent = '';
        setFieldState(dobInput, dobFb, 'invalid', 'Selecione a sua data de nascimento.');
        return false;
      }
      if (age < 18) {
        if (dobBadge) dobBadge.textContent = `${age} anos`;
        setFieldState(dobInput, dobFb, 'invalid', `É necessário ter pelo menos 18 anos civis (idade: ${age} anos).`);
        return false;
      }
      if (dobBadge) dobBadge.textContent = `✓ ${age} anos`;
      setFieldState(dobInput, dobFb, 'valid', 'Maioridade civil confirmada.');
      return true;
    }

    function validatePasswords() {
      const p1 = pwdInput.value;
      const p2 = pwdConfirmInput.value;
      let ok = true;
      if (p1.length < 6) {
        setFieldState(pwdInput, pwdFb, 'invalid', 'A palavra-passe precisa de pelo menos 6 caracteres.');
        ok = false;
      } else {
        setFieldState(pwdInput, pwdFb, 'valid', '');
      }
      if (p2 !== p1 || !p2) {
        setFieldState(pwdConfirmInput, pwdConfirmFb, 'invalid', p2 ? 'As palavras-passe não coincidem.' : 'Confirme a sua palavra-passe.');
        ok = false;
      } else {
        setFieldState(pwdConfirmInput, pwdConfirmFb, 'valid', 'Palavras-passe coincidem.');
      }
      return ok;
    }

    nomeInput?.addEventListener('blur', validateNome);
    emailInput?.addEventListener('blur', validateEmail);
    phoneInput?.addEventListener('blur', validatePhoneOptional);
    dobInput?.addEventListener('change', validateDob);
    pwdInput?.addEventListener('input', () => {
      if (pwdConfirmInput.value) validatePasswords();
    });
    pwdConfirmInput?.addEventListener('input', validatePasswords);

    function goToStep(stepNumber) {
      hideInlineAlert(alertBox);
      currentStep = stepNumber;
      step1El?.classList.toggle('hidden', stepNumber !== 1);
      step2El?.classList.toggle('hidden', stepNumber !== 2);
      step3El?.classList.toggle('hidden', stepNumber !== 3);

      [pill1, pill2, pill3].forEach((p, idx) => {
        if (!p) return;
        const n = idx + 1;
        p.classList.toggle('is-active', n === stepNumber);
        p.classList.toggle('is-done', n < stepNumber);
      });

      if (stepNumber === 2) {
        const summary = document.getElementById('reg-step1-summary');
        if (summary) {
          const role = ROLE_LABELS[getSelectedRole()] || 'Cliente';
          summary.innerHTML = `<strong>${escape(nomeInput.value.trim())}</strong> · ${escape(emailInput.value.trim().toLowerCase())} <span class="badge badge-info ml-1">${escape(role)}</span>`;
        }
        triggerEnterAnimation(step2El);
        syncRoleCards();
        dobInput?.focus();
      } else if (stepNumber === 3) {
        if (regOtpTargetEmailEl) {
          regOtpTargetEmailEl.textContent = emailInput.value.trim().toLowerCase();
        }
        triggerEnterAnimation(step3El);
        syncRoleCards();
        regOtpGroup.focusFirst();
      } else {
        triggerEnterAnimation(step1El);
      }
    }

    async function requestRegistrationOtp() {
      hideInlineAlert(alertBox);
      const email = emailInput.value.trim().toLowerCase();
      const defaultNextLabel = 'Enviar Código por E-mail →';
      setButtonLoading(btnToStep3, true, 'A enviar código OTP...', defaultNextLabel);
      try {
        const res = await window.API.post('/api/v1/auth/email/request/', {
          email,
          purpose: 'register',
        }, { skipAuth: true });
        otpSentForEmail = email;
        regOtpGroup.clear();
        goToStep(3);
        regCooldown.start();
        if (window.UI) {
          window.UI.toast(`Código de 6 dígitos enviado para ${email}!`, 'success');
        }
        if (res?.otp_hint && window.UI) {
          window.UI.toast(`Código OTP: ${res.otp_hint}`, 'info', 9000);
        }
      } catch (err) {
        const data = err?.data || {};
        const code = data.erro || '';
        const emailErr = Array.isArray(data.email) ? data.email[0] : (data.detalhe || err.message || 'Não foi possível enviar o código de verificação.');
        if (code === 'conta_ja_registada') {
          goToStep(1);
          setFieldState(emailInput, emailFb, 'invalid', emailErr);
          showInlineAlert(alertBox, {
            type: 'warning',
            title: 'E-mail já registado',
            message: emailErr,
            actions: [
              {
                label: 'Entrar com este e-mail',
                onClick: () => setAuthMode('login', { pushHistory: true, prefillValue: email, resetSubView: true }),
              },
            ],
          });
        } else if (data.email) {
          goToStep(1);
          setFieldState(emailInput, emailFb, 'invalid', emailErr);
          showInlineAlert(alertBox, {
            type: 'error',
            title: 'E-mail não permitido',
            message: emailErr,
          });
        } else {
          showInlineAlert(alertBox, {
            type: 'error',
            title: 'Erro ao enviar código por e-mail',
            message: emailErr,
          });
        }
      } finally {
        setButtonLoading(btnToStep3, false, 'A enviar código OTP...', defaultNextLabel);
      }
    }

    btnNext?.addEventListener('click', () => {
      const okNome = validateNome();
      const okEmail = validateEmail();
      const okPhone = validatePhoneOptional();
      if (!okNome || !okEmail || !okPhone) {
        showInlineAlert(alertBox, {
          type: 'warning',
          title: 'Verifique os dados do Passo 1',
          message: 'Corrija os campos assinalados a vermelho antes de avançar.',
        });
        return;
      }
      goToStep(2);
    });

    btnBack?.addEventListener('click', () => goToStep(1));
    btnEditStep1?.addEventListener('click', () => goToStep(1));
    btnBackStep2?.addEventListener('click', () => goToStep(2));
    btnOtpChangeEmail?.addEventListener('click', () => {
      regCooldown.stop();
      goToStep(1);
      emailInput?.focus();
    });
    btnOtpResend?.addEventListener('click', async () => {
      await requestRegistrationOtp();
    });

    btnToStep3?.addEventListener('click', async () => {
      hideInlineAlert(alertBox);
      const okStep1 = validateNome() && validateEmail() && validatePhoneOptional();
      if (!okStep1) {
        goToStep(1);
        return;
      }
      const okDob = validateDob();
      const okPwds = validatePasswords();
      const okConsents = Boolean(termsChk?.checked && privacyChk?.checked);
      if (consentsFb) {
        consentsFb.className = okConsents ? 'field-feedback' : 'field-feedback is-error';
        consentsFb.textContent = okConsents ? '' : 'É obrigatório aceitar os Termos de Utilização e a Política de Privacidade.';
      }
      if (!okDob || !okPwds || !okConsents) {
        showInlineAlert(alertBox, {
          type: 'warning',
          title: 'Faltam dados no Passo 2',
          message: 'Verifique os campos assinalados antes de receber o código de verificação.',
        });
        return;
      }
      await requestRegistrationOtp();
    });

    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      hideInlineAlert(alertBox);

      if (currentStep === 1) {
        btnNext?.click();
        return;
      }
      if (currentStep === 2) {
        btnToStep3?.click();
        return;
      }

      const okStep1 = validateNome() && validateEmail() && validatePhoneOptional();
      if (!okStep1) {
        goToStep(1);
        return;
      }

      const okDob = validateDob();
      const okPwds = validatePasswords();
      const okConsents = Boolean(termsChk?.checked && privacyChk?.checked);
      if (!okDob || !okPwds || !okConsents) {
        goToStep(2);
        return;
      }

      const code = regOtpGroup.getValue();
      if (!/^\d{6}$/.test(code)) {
        if (regOtpFb) {
          regOtpFb.className = 'field-feedback is-error';
          regOtpFb.textContent = 'Introduza o código completo de 6 dígitos enviado para o seu e-mail.';
        }
        regOtpGroup.focusFirst();
        return;
      }
      if (regOtpFb) {
        regOtpFb.className = 'field-feedback';
        regOtpFb.textContent = '';
      }

      const selectedRole = getSelectedRole();
      const defaultSubmitLabel = `Confirmar & Criar Conta (${ROLE_ACTION_NAME[selectedRole] || 'Cliente'})`;
      const email = emailInput.value.trim().toLowerCase();
      const telemovelNorm = phoneInput.value.trim() ? normalizeAngolaPhoneForApi(phoneInput.value) : '';
      const payload = {
        tipo_utilizador: selectedRole,
        nome: nomeInput.value.trim(),
        email,
        data_nascimento: dobInput.value,
        password: pwdInput.value,
        termos_utilizacao: true,
        politica_privacidade: true,
        marketing: Boolean(marketingChk?.checked),
      };
      if (telemovelNorm) {
        payload.telemovel = telemovelNorm;
      }

      setButtonLoading(btnSubmit, true, 'A verificar código e criar conta...', defaultSubmitLabel);
      try {
        // 1. Valida o código OTP de 6 dígitos enviado por e-mail
        await window.API.post('/api/v1/auth/email/verify/', {
          email: otpSentForEmail || email,
          codigo_otp: code,
        }, { skipAuth: true });

        // 2. Cria a conta definitivamente (só aceite pelo backend se is_verificado == True)
        const res = await window.API.post('/api/v1/auth/email/register/', payload, { skipAuth: true });
        try { sessionStorage.setItem('ango_just_registered', '1'); } catch {}
        await completeSessionAndRedirect(res, 'E-mail verificado e conta criada com sucesso! Bem-vindo ao Ango_Ifood.', {
          ignoreNext: true,
          fallbackRole: selectedRole,
        });
      } catch (err) {
        const data = err?.data || {};
        const codeErr = data.erro || '';
        const detail = data.detalhe || err.message || 'Falha ao validar código ou concluir o registo.';

        if (codeErr === 'codigo_invalido' || codeErr === 'codigo_expirado' || codeErr === 'tentativas_esgotadas' || codeErr === 'registo_nao_encontrado') {
          regOtpGroup.resetAutoSubmit();
          if (regOtpFb) {
            regOtpFb.className = 'field-feedback is-error';
            regOtpFb.textContent = detail;
          }
          showInlineAlert(alertBox, { type: 'error', title: 'Código de verificação inválido', message: detail });
        } else if (codeErr === 'conta_ja_registada' || data.campo === 'email' || data.email) {
          const emailMsg = Array.isArray(data.email) ? data.email[0] : detail;
          goToStep(1);
          setFieldState(emailInput, emailFb, 'invalid', emailMsg);
          showInlineAlert(alertBox, {
            type: 'warning',
            title: 'E-mail já registado ou não permitido',
            message: emailMsg,
            actions: [
              {
                label: 'Entrar com este e-mail',
                onClick: () => setAuthMode('login', { pushHistory: true, prefillValue: email, resetSubView: true }),
              },
            ],
          });
        } else if (codeErr === 'telemovel_ja_registado' || data.campo === 'telemovel' || data.telemovel) {
          const telMsg = Array.isArray(data.telemovel) ? data.telemovel[0] : detail;
          goToStep(1);
          setFieldState(phoneInput, phoneFb, 'invalid', telMsg, phoneGroup);
          showInlineAlert(alertBox, {
            type: 'warning',
            title: 'Telemóvel já associado a outra conta',
            message: telMsg,
            actions: [
              {
                label: 'Entrar com este telemóvel',
                onClick: () => setAuthMode('login', { pushHistory: true, prefillValue: telemovelNorm || phoneInput.value.trim(), resetSubView: true }),
              },
            ],
          });
        } else if (data.data_nascimento) {
          const dobMsg = Array.isArray(data.data_nascimento) ? data.data_nascimento[0] : String(data.data_nascimento);
          goToStep(2);
          setFieldState(dobInput, dobFb, 'invalid', dobMsg);
          showInlineAlert(alertBox, { type: 'error', title: 'Data de nascimento inválida', message: dobMsg });
        } else if (data.password) {
          const pMsg = Array.isArray(data.password) ? data.password[0] : String(data.password);
          goToStep(2);
          setFieldState(pwdInput, pwdFb, 'invalid', pMsg);
          showInlineAlert(alertBox, { type: 'error', title: 'Palavra-passe inválida', message: pMsg });
        } else {
          showInlineAlert(alertBox, { type: 'error', title: 'Não foi possível concluir o registo', message: detail });
        }
      } finally {
        setButtonLoading(btnSubmit, false, 'A verificar código e criar conta...', defaultSubmitLabel);
      }
    });
  }

  /* ==========================================================================
     PÁGINA ESCOLHER PORTAL (/escolher-papel/)
     ========================================================================== */
  function initRoleSelectPage() {
    const banner = document.getElementById('role-select-user-banner');
    if (!banner) return;
    const user = window.Auth && window.Auth.getUser();
    if (window.Auth && window.Auth.isAuthenticated() && typeof window.Auth.isStaffOrSuperuser === 'function' && !window.Auth.isStaffOrSuperuser()) {
      window.location.replace(window.Auth.getHomeUrlForRole(user?.tipo_utilizador));
      return;
    }
    initSessionBanner('role-select-user-banner');

    const role = String(user?.tipo_utilizador || '').toUpperCase();
    if (role) {
      document.querySelectorAll('[data-portal-role]').forEach((card) => {
        if (card.getAttribute('data-portal-role') === role) {
          card.classList.add('is-current');
        }
      });
    }
  }

  window.handleGoogleCredentialResponse = async (response) => {
    if (!response || !response.credential) return;
    const alertBox = document.getElementById('auth-inline-alert');
    const regView = document.getElementById('view-register');
    const isRegisterMode = regView && !regView.classList.contains('hidden');
    const selectedRoleCard = document.querySelector('.role-card.is-selected');
    const tipoUtilizador = isRegisterMode
      ? (selectedRoleCard?.getAttribute('data-role-card') || 'CLIENTE')
      : 'CLIENTE';
    try {
      const res = await window.API.post('/api/v1/auth/google/', {
        id_token: response.credential,
        tipo_utilizador: tipoUtilizador,
      }, { skipAuth: true });
      if (res?.is_new_user) {
        try { sessionStorage.setItem('ango_just_registered', '1'); } catch {}
      }
      await completeSessionAndRedirect(
        res,
        res?.is_new_user ? 'Conta criada com Google!' : 'Autenticado com Google!',
        { ignoreNext: Boolean(res?.is_new_user), fallbackRole: tipoUtilizador }
      );
    } catch (err) {
      const msg = err?.data?.detalhe || err.message || 'Falha na autenticação Google.';
      if (alertBox) {
        showInlineAlert(alertBox, { type: 'error', title: 'Autenticação Google falhou', message: msg });
      } else if (window.UI) {
        window.UI.toast(msg, 'error');
      }
    }
  };

  function initGoogleSignIn() {
    const root = document.getElementById('auth-portal-root');
    const clientId = (root?.getAttribute('data-google-client-id') || '').trim();
    if (!clientId) return;

    const tryInit = (attempt = 0) => {
      if (!window.google?.accounts?.id) {
        if (attempt < 25) setTimeout(() => tryInit(attempt + 1), 200);
        return;
      }
      window.google.accounts.id.initialize({
        client_id: clientId,
        callback: window.handleGoogleCredentialResponse,
        auto_select: false,
      });

      const loginSec = document.getElementById('google-login-section');
      const loginBtn = document.getElementById('google-signin-login-btn');
      if (loginSec && loginBtn) {
        loginSec.classList.remove('hidden');
        window.google.accounts.id.renderButton(loginBtn, {
          theme: 'outline',
          size: 'large',
          text: 'signin_with',
          shape: 'rectangular',
          width: 320,
        });
      }

      const regSec = document.getElementById('google-register-section');
      const regBtn = document.getElementById('google-signin-register-btn');
      if (regSec && regBtn) {
        regSec.classList.remove('hidden');
        window.google.accounts.id.renderButton(regBtn, {
          theme: 'outline',
          size: 'large',
          text: 'signup_with',
          shape: 'rectangular',
          width: 320,
        });
      }
    };
    tryInit(0);
  }

  document.addEventListener('DOMContentLoaded', () => {
    initSpaModeSwitcher();
    initSessionBanner('already-auth-banner');
    initLoginPage();
    initRegisterPage();
    initRoleSelectPage();
    initGoogleSignIn();
  });
})();
