/**
 * Fluxo Completo de Autenticação Web (E-mail OTP, Telemóvel OTP, Senha, Google GIS, Registo RN-003/004)
 */
document.addEventListener('DOMContentLoaded', () => {
  const tabsBar = document.getElementById('auth-method-tabs');
  const otpVerifyPanel = document.getElementById('otp-verify-panel');
  let otpMode = 'email'; // 'email' | 'phone'
  let otpTarget = '';
  let resendTimer = null;

  // Alternância de separadores no Login
  if (tabsBar) {
    tabsBar.querySelectorAll('.tab-btn').forEach((btn) => {
      btn.addEventListener('click', () => {
        tabsBar.querySelectorAll('.tab-btn').forEach((b) => b.classList.remove('active'));
        btn.classList.add('active');
        const tabName = btn.dataset.tab;
        document.querySelectorAll('.auth-tab-pane').forEach((p) => p.classList.add('hidden'));
        document.getElementById(`tab-${tabName}`)?.classList.remove('hidden');
        otpVerifyPanel?.classList.add('hidden');
      });
    });
  }

  // Toggle visibilidade palavra-passe
  const togglePw = document.getElementById('toggle-pw-vis');
  if (togglePw) {
    togglePw.onclick = () => {
      const inp = document.getElementById('login-password');
      if (inp) inp.type = inp.type === 'password' ? 'text' : 'password';
    };
  }

  // Caixas OTP 6 dígitos com auto-avanço e suporte a colar (paste)
  const boxes = Array.from(document.querySelectorAll('#otp-boxes .code-box'));
  boxes.forEach((box, idx) => {
    box.addEventListener('input', (e) => {
      const val = e.target.value.replace(/\D/g, '');
      e.target.value = val.slice(0, 1);
      if (val && idx < boxes.length - 1) boxes[idx + 1].focus();
    });
    box.addEventListener('keydown', (e) => {
      if (e.key === 'Backspace' && !box.value && idx > 0) {
        boxes[idx - 1].focus();
      }
    });
    box.addEventListener('paste', (e) => {
      const pasted = (e.clipboardData || window.clipboardData).getData('text').replace(/\D/g, '');
      if (pasted.length >= 6) {
        e.preventDefault();
        boxes.forEach((b, i) => { b.value = pasted[i] || ''; });
        boxes[5].focus();
      }
    });
  });

  function startResendCountdown() {
    const btn = document.getElementById('otp-resend-btn');
    if (!btn) return;
    let sec = 60;
    btn.disabled = true;
    btn.textContent = `Reenviar em ${sec}s`;
    clearInterval(resendTimer);
    resendTimer = setInterval(() => {
      sec -= 1;
      if (sec <= 0) {
        clearInterval(resendTimer);
        btn.disabled = false;
        btn.textContent = 'Reenviar Código';
      } else {
        btn.textContent = `Reenviar em ${sec}s`;
      }
    }, 1000);
  }

  function showOtpStep(mode, target, hint = '') {
    otpMode = mode;
    otpTarget = target;
    document.querySelectorAll('.auth-tab-pane').forEach((p) => p.classList.add('hidden'));
    otpVerifyPanel.classList.remove('hidden');
    document.getElementById('otp-target-text').textContent = target;
    document.getElementById('otp-target-badge').textContent =
      mode === 'email' ? 'E-mail OTP (6 dígitos)' : 'SMS / Telemóvel OTP';
    boxes.forEach((b) => { b.value = ''; });
    if (hint && /^\d{6}$/.test(hint)) {
      window.UI.toast(`Código de homologação: ${hint}`, 'info', 6000);
    }
    boxes[0]?.focus();
    startResendCountdown();
  }

  async function withButtonLock(btn, busyLabel, fn) {
    if (!btn) return fn();
    if (btn.disabled) return;
    const origText = btn.textContent;
    btn.disabled = true;
    btn.textContent = busyLabel;
    try {
      return await fn();
    } finally {
      btn.disabled = false;
      btn.textContent = origText;
    }
  }

  // 1. Solicitar E-mail OTP
  const emailOtpForm = document.getElementById('email-otp-request-form');
  if (emailOtpForm) {
    emailOtpForm.addEventListener('submit', async (e) => {
      e.preventDefault();
      const email = document.getElementById('login-email-otp').value.trim().toLowerCase();
      const btn = emailOtpForm.querySelector('button[type="submit"]');
      await withButtonLock(btn, 'A enviar código...', async () => {
        try {
          const res = await window.API.post('/api/v1/auth/email/request/', { email }, { skipAuth: true });
          window.UI.toast(res.mensagem || 'Código OTP enviado para o seu e-mail!', 'success');
          showOtpStep('email', email, res.otp_hint || '');
        } catch (err) {
          window.UI.toast(err.message, 'error');
        }
      });
    });
  }

  // 2. Solicitar Telemóvel OTP
  const phoneOtpForm = document.getElementById('phone-otp-request-form');
  if (phoneOtpForm) {
    phoneOtpForm.addEventListener('submit', async (e) => {
      e.preventDefault();
      const telemovel = document.getElementById('login-phone-otp').value.trim().replace(/\s+/g, '');
      const btn = phoneOtpForm.querySelector('button[type="submit"]');
      await withButtonLock(btn, 'A enviar código...', async () => {
        try {
          const res = await window.API.post('/api/v1/auth/request-otp/', { telemovel }, { skipAuth: true });
          window.UI.toast(res.mensagem || 'Código OTP gerado!', 'success');
          showOtpStep('phone', telemovel, res.otp_hint || '');
        } catch (err) {
          window.UI.toast(err.message, 'error');
        }
      });
    });
  }

  // Reenviar OTP e Voltar
  document.getElementById('otp-back-btn')?.addEventListener('click', () => {
    otpVerifyPanel.classList.add('hidden');
    document.getElementById(otpMode === 'email' ? 'tab-email-otp' : 'tab-phone-otp')?.classList.remove('hidden');
  });

  document.getElementById('otp-resend-btn')?.addEventListener('click', async () => {
    try {
      if (otpMode === 'email') {
        const res = await window.API.post('/api/v1/auth/email/request/', { email: otpTarget }, { skipAuth: true });
        showOtpStep('email', otpTarget, res.otp_hint || '');
      } else {
        const res = await window.API.post('/api/v1/auth/request-otp/', { telemovel: otpTarget }, { skipAuth: true });
        showOtpStep('phone', otpTarget, res.otp_hint || '');
      }
      window.UI.toast('Novo código enviado!', 'success');
    } catch (err) {
      window.UI.toast(err.message, 'error');
    }
  });

  // Verificar OTP
  const verifyOtpBtn = document.getElementById('verify-otp-btn');
  verifyOtpBtn?.addEventListener('click', async () => {
    const code = boxes.map((b) => b.value.trim()).join('');
    if (!/^\d{6}$/.test(code)) {
      document.getElementById('otp-boxes').classList.add('shake');
      setTimeout(() => document.getElementById('otp-boxes').classList.remove('shake'), 450);
      window.UI.toast('Introduza todos os 6 dígitos do código.', 'warning');
      return;
    }

    await withButtonLock(verifyOtpBtn, 'A verificar...', async () => {
      try {
        const endpoint = otpMode === 'email' ? '/api/v1/auth/email/verify/' : '/api/v1/auth/verify-otp/';
        const payload = otpMode === 'email'
          ? { email: otpTarget, codigo_otp: code }
          : { telemovel: otpTarget, codigo_otp: code };

        const res = await window.API.post(endpoint, payload, { skipAuth: true });
        if (res.registo_pendente) {
          const qParam = otpMode === 'email'
            ? `email=${encodeURIComponent(otpTarget)}`
            : `telemovel=${encodeURIComponent(otpTarget)}`;
          window.UI.toast('Código verificado! Complete o seu registo.', 'success');
          window.location.href = `/registar/?${qParam}`;
          return;
        }

        window.Auth.saveSession(res.tokens, res.perfil);
        await window.Auth.syncDjangoSession();
        window.UI.toast('Autenticação realizada com sucesso!', 'success');
        window.Auth.redirectAfterLogin(res.perfil);
      } catch (err) {
        document.getElementById('otp-boxes').classList.add('shake');
        setTimeout(() => document.getElementById('otp-boxes').classList.remove('shake'), 450);
        window.UI.toast(err.message, 'error');
      }
    });
  });

  // 3. Login com Senha
  const pwForm = document.getElementById('password-login-form');
  if (pwForm) {
    pwForm.addEventListener('submit', async (e) => {
      e.preventDefault();
      const email = document.getElementById('login-identifier').value.trim();
      const password = document.getElementById('login-password').value;
      const btn = pwForm.querySelector('button[type="submit"]');
      await withButtonLock(btn, 'A entrar...', async () => {
        try {
          const res = await window.API.post('/api/v1/auth/login/', { email, password }, { skipAuth: true });
          window.Auth.saveSession(res.tokens, res.perfil);
          await window.Auth.syncDjangoSession();
          window.UI.toast('Sessão iniciada com sucesso!', 'success');
          window.Auth.redirectAfterLogin(res.perfil);
        } catch (err) {
          window.UI.toast(err.message, 'error');
        }
      });
    });
  }

  // Google Web GIS callback global
  window.handleGoogleCredentialResponse = async (response) => {
    try {
      const res = await window.API.post('/api/v1/auth/google/', { token: response.credential }, { skipAuth: true });
      window.Auth.saveSession(res.tokens, res.perfil);
      await window.Auth.syncDjangoSession();
      window.UI.toast('Autenticado com sucesso via Google!', 'success');
      window.Auth.redirectAfterLogin(res.perfil);
    } catch (err) {
      window.UI.toast(err.message, 'error');
    }
  };

  // =========================================================================
  // PÁGINA DE REGISTO COMPLETO (/registar/)
  // =========================================================================
  const regForm = document.getElementById('registration-form');
  if (regForm) {
    // Pré-preencher e-mail ou telemóvel vindos da verificação OTP
    const preEmail = window.UI.getQueryParam('email');
    const prePhone = window.UI.getQueryParam('telemovel');
    if (preEmail) document.getElementById('reg-email').value = preEmail;
    if (prePhone) document.getElementById('reg-phone').value = prePhone;

    // Estilização visual dos cards de escolha de papel
    const roleCards = document.querySelectorAll('#role-selector-cards label');
    const refreshRoleCards = () => {
      roleCards.forEach((lbl) => {
        const checked = lbl.querySelector('input')?.checked;
        lbl.style.borderColor = checked ? 'var(--brand-primary)' : 'var(--border)';
        lbl.style.background = checked ? 'var(--brand-primary-soft)' : 'var(--surface)';
      });
    };
    roleCards.forEach((lbl) => lbl.addEventListener('click', refreshRoleCards));
    refreshRoleCards();

    regForm.addEventListener('submit', async (e) => {
      e.preventDefault();
      const dob = document.getElementById('reg-dob').value;
      if (dob) {
        const b = new Date(dob);
        const now = new Date();
        let age = now.getFullYear() - b.getFullYear();
        const m = now.getMonth() - b.getMonth();
        if (m < 0 || (m === 0 && now.getDate() < b.getDate())) age -= 1;
        if (age < 18) {
          window.UI.toast('RN-003: É necessário ter pelo menos 18 anos para criar conta.', 'error');
          return;
        }
      }

      const tipo = document.querySelector('input[name="tipo_utilizador"]:checked')?.value || 'CLIENTE';
      const payload = {
        nome: document.getElementById('reg-nome').value.trim(),
        email: document.getElementById('reg-email').value.trim().toLowerCase(),
        telemovel: document.getElementById('reg-phone').value.trim().replace(/\s+/g, '') || null,
        data_nascimento: dob,
        password: document.getElementById('reg-password').value,
        tipo_utilizador: tipo,
        termos_utilizacao: document.getElementById('reg-terms').checked,
        politica_privacidade: document.getElementById('reg-privacy').checked,
        marketing: document.getElementById('reg-marketing').checked,
      };

      const btn = regForm.querySelector('button[type="submit"]');
      await withButtonLock(btn, 'A criar conta...', async () => {
        try {
          const res = await window.API.post('/api/v1/auth/complete-registration/', payload, { skipAuth: true });
          window.Auth.saveSession(res.tokens, res.perfil);
          await window.Auth.syncDjangoSession();
          window.UI.toast('Conta criada e ativada com sucesso!', 'success');
          window.Auth.redirectAfterLogin(res.perfil);
        } catch (err) {
          window.UI.toast(err.message, 'error');
          if (err?.data?.erro === 'conta_ja_registada') {
            setTimeout(() => {
              window.location.href = '/entrar/';
            }, 1800);
          }
        }
      });
    });
  }
});
