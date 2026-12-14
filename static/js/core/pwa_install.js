/**
 * Gestor de Instalação PWA Ango_Ifood (Android Chrome/Edge + iOS Safari + Desktop)
 * Captura `beforeinstallprompt`, exibe banner não intrusivo a perguntar se o utilizador
 * deseja instalar a aplicação e fornece guia passo-a-passo no iPhone/iPad e navegadores móveis.
 */
window.PWAInstall = (() => {
  const SESSION_DISMISS_KEY = 'ango_pwa_session_dismissed';

  let deferredPrompt = null;
  let bannerShown = false;

  async function isAppInstalledOnDevice() {
    if (isStandalone()) return true;
    try {
      if (typeof navigator.getInstalledRelatedApps === 'function') {
        const apps = await navigator.getInstalledRelatedApps();
        if (Array.isArray(apps) && apps.length > 0) return true;
      }
    } catch {}
    return false;
  }

  function isStandalone() {
    try {
      return (
        window.matchMedia('(display-mode: standalone)').matches
        || window.navigator.standalone === true
      );
    } catch {
      return false;
    }
  }

  function isIOS() {
    const ua = navigator.userAgent || '';
    return /iPad|iPhone|iPod/.test(ua) && !window.MSStream;
  }

  function isMobileDevice() {
    const ua = navigator.userAgent || '';
    return /Android|webOS|iPhone|iPad|iPod|BlackBerry|IEMobile|Opera Mini/i.test(ua);
  }

  function isDismissedRecently() {
    try {
      return sessionStorage.getItem(SESSION_DISMISS_KEY) === '1';
    } catch {
      return false;
    }
  }

  function markDismissed() {
    try {
      sessionStorage.setItem(SESSION_DISMISS_KEY, '1');
    } catch {}
  }

  function removeBanner() {
    const existing = document.getElementById('pwa-install-banner');
    if (existing) existing.remove();
    bannerShown = false;
  }

  function openManualGuide() {
    const ios = isIOS();
    const title = ios ? 'Instalar Ango_Ifood no iPhone / iPad' : 'Instalar App Ango_Ifood no Telemóvel';
    const stepsHtml = ios
      ? `
        <p class="text-sm text-muted" style="margin-top:0;">Adicione o Ango_Ifood ao ecrã principal em segundos:</p>
        <ol style="padding-left:18px;margin:10px 0 0;display:flex;flex-direction:column;gap:10px;" class="text-sm">
          <li>Toque no ícone de <strong>Partilhar</strong> (<code>⎋</code> na barra inferior do Safari).</li>
          <li>Desça a lista e toque em <strong>Adicionar ao ecrã principal</strong> (<code>＋</code>).</li>
          <li>Toque em <strong>Adicionar</strong> no canto superior direito.</li>
        </ol>
      `
      : `
        <p class="text-sm text-muted" style="margin-top:0;">Instale a app Web diretamente no seu telemóvel sem loja de aplicações:</p>
        <ol style="padding-left:18px;margin:10px 0 0;display:flex;flex-direction:column;gap:10px;" class="text-sm">
          <li>Abra o menu do navegador (ícone <strong>⋮</strong> ou <strong>⋯</strong> no canto).</li>
          <li>Selecione <strong>Instalar aplicação</strong> ou <strong>Adicionar ao ecrã inicial</strong>.</li>
          <li>Confirme em <strong>Instalar</strong> para abrir em ecrã inteiro.</li>
        </ol>
      `;

    if (window.UI && typeof window.UI.openModal === 'function') {
      window.UI.openModal({
        title,
        bodyHtml: `
          ${stepsHtml}
          <div class="mt-3">
            <button type="button" class="btn btn-primary w-full" onclick="window.UI.closeModal()">Entendido</button>
          </div>
        `,
      });
    }
  }

  async function promptInstall() {
    if (deferredPrompt) {
      try {
        deferredPrompt.prompt();
        const choice = await deferredPrompt.userChoice;
        deferredPrompt = null;
        removeBanner();
        if (choice && choice.outcome === 'accepted') {
          window.UI?.toast('A instalar o App Ango_Ifood no seu dispositivo...', 'success');
          return true;
        }
        markDismissed();
        return false;
      } catch {
        openManualGuide();
        return false;
      }
    }
    openManualGuide();
    return false;
  }

  function showBanner({ force = false } = {}) {
    if (isStandalone()) return;
    if (!force && isDismissedRecently()) return;
    if (document.getElementById('pwa-install-banner')) {
      // Atualiza texto caso `beforeinstallprompt` tenha chegado após mostrar o banner
      const actionBtn = document.getElementById('pwa-install-accept-btn');
      if (actionBtn && deferredPrompt) {
        actionBtn.textContent = 'Instalar App';
      }
      return;
    }

    bannerShown = true;
    const brandEl = document.querySelector('[data-brand-name]');
    const rawName = (brandEl && brandEl.textContent.trim()) || 'Ango_Ifood';
    const safeName = window.UI ? window.UI.escapeHtml(rawName) : rawName;
    const ios = isIOS();

    const banner = document.createElement('div');
    banner.id = 'pwa-install-banner';
    banner.className = 'pwa-install-banner';
    banner.setAttribute('role', 'region');
    banner.setAttribute('aria-label', 'Instalar aplicação Ango_Ifood');
    banner.innerHTML = `
      <div class="pwa-install-left">
        <img src="/static/icons/icon-192.png" alt="${safeName}" class="pwa-install-icon" width="44" height="44" decoding="async" />
        <div>
          <div class="pwa-install-title">Instalar ${safeName}</div>
          <div class="pwa-install-sub">${
            deferredPrompt
              ? 'Deseja instalar no telemóvel para acesso rápido?'
              : ios
                ? 'Adicione ao ecrã principal do seu iPhone.'
                : 'Instale como App no seu telemóvel.'
          }</div>
        </div>
      </div>
      <div class="pwa-install-actions">
        <button type="button" id="pwa-install-accept-btn" class="btn btn-primary btn-sm">
          ${ios && !deferredPrompt ? 'Como Instalar' : 'Instalar App'}
        </button>
        <button type="button" id="pwa-install-dismiss-btn" class="pwa-install-close" aria-label="Fechar aviso" title="Agora não">✕</button>
      </div>
    `;

    document.body.appendChild(banner);
    document.getElementById('pwa-install-accept-btn')?.addEventListener('click', promptInstall);
    document.getElementById('pwa-install-dismiss-btn')?.addEventListener('click', () => {
      markDismissed();
      removeBanner();
    });
  }

  // Captura o evento nativo de instalação (Android Chrome, Edge, Samsung Internet, Desktop)
  // Se este evento disparou, o PWA NÃO está instalado (ou foi desinstalado)
  window.addEventListener('beforeinstallprompt', (e) => {
    e.preventDefault();
    deferredPrompt = e;
    try { sessionStorage.removeItem(SESSION_DISMISS_KEY); } catch {}
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', () => showBanner({ force: true }), { once: true });
    } else {
      showBanner({ force: true });
    }
  });

  window.addEventListener('appinstalled', () => {
    deferredPrompt = null;
    removeBanner();
    window.UI?.toast('App Ango_Ifood instalado com sucesso!', 'success');
  });

  document.addEventListener('DOMContentLoaded', async () => {
    if (isStandalone() || isDismissedRecently()) return;
    const alreadyInstalled = await isAppInstalledOnDevice();
    if (alreadyInstalled) return;

    // Em telemóveis (Android/iOS) onde o app não está instalado, solicita a instalação após 1.2s
    if (isIOS() || isMobileDevice()) {
      setTimeout(async () => {
        if (!bannerShown && !isDismissedRecently() && !(await isAppInstalledOnDevice())) {
          showBanner({ force: false });
        }
      }, 1200);
    }
  });

  return {
    isStandalone,
    canPromptNative: () => Boolean(deferredPrompt),
    promptInstall,
    showBanner,
    openManualGuide,
  };
})();
