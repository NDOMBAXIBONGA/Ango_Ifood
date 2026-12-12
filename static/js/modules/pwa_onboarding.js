/**
 * Splash & Onboarding PWA (Splash Page_01/02 + Onboarding_01..04)
 * Exibido automaticamente na 1ª visita (guardado em localStorage) ou quando solicitado.
 */
(() => {
  const STORAGE_KEY = 'ango_pwa_onboarded_v1';

  const SLIDES = [
    {
      emoji: '🍽️',
      bg: '#FFF1E6',
      title: 'Todos os seus favoritos',
      desc: 'Encontre os melhores restaurantes e pratos tradicionais ou fast-food da sua província num só lugar.',
    },
    {
      emoji: '👨‍🍳',
      bg: '#FEF3C7',
      title: 'Peça diretamente à cozinha',
      desc: 'Acompanhe a preparação do seu pedido em tempo real, desde a aceitação até ficar pronto para recolha.',
    },
    {
      emoji: '🛵',
      bg: '#E0F2FE',
      title: 'Entrega rápida com GPS',
      desc: 'Defina o ponto exato no mapa e acompanhe o estafeta em tempo real até à sua porta com PIN de segurança.',
    },
    {
      emoji: '💳',
      bg: '#DCFCE7',
      title: 'Pagamento simples em Kz',
      desc: 'Pague com Multicaixa Express, Cartão, Carteira ou Numerário na entrega com transparência total.',
    },
  ];

  function mountOnboarding(force = false) {
    if (!force && localStorage.getItem(STORAGE_KEY) === '1') return;
    if (window.Auth?.isAuthenticated?.() && !force) {
      localStorage.setItem(STORAGE_KEY, '1');
      return;
    }

    let idx = 0;
    const overlay = document.createElement('div');
    overlay.id = 'pwa-onboarding-overlay';
    overlay.style.cssText = 'position:fixed;inset:0;z-index:9999;background:#FFFFFF;display:flex;flex-direction:column;align-items:center;justify-content:center;padding:24px;box-sizing:border-box;font-family:var(--pwa-font,sans-serif);';

    const renderSlide = () => {
      const s = SLIDES[idx];
      const isLast = idx === SLIDES.length - 1;
      overlay.innerHTML = `
        <div style="width:100%;max-width:390px;display:flex;flex-direction:column;align-items:center;text-align:center;">
          <div style="width:220px;height:220px;border-radius:36px;background:${s.bg};display:flex;align-items:center;justify-content:center;font-size:5.2rem;margin-bottom:32px;box-shadow:0 16px 36px rgba(24,28,46,0.08);">
            ${s.emoji}
          </div>
          <h2 style="margin:0 0 12px;font-size:1.5rem;font-weight:800;color:#181C2E;">${s.title}</h2>
          <p style="margin:0 0 28px;font-size:0.94rem;line-height:1.55;color:#646982;">${s.desc}</p>
          <div style="display:flex;gap:8px;margin-bottom:32px;">
            ${SLIDES.map((_, i) => `<span style="width:${i === idx ? '22px' : '8px'};height:8px;border-radius:999px;background:${i === idx ? '#FF7622' : '#FFE1CE'};transition:all 0.2s;"></span>`).join('')}
          </div>
          <button type="button" id="pwa-ob-next" class="pwa-btn pwa-btn-primary pwa-btn-full" style="margin-bottom:12px;">
            ${isLast ? 'COMEÇAR AGORA' : 'SEGUINTE'}
          </button>
          <button type="button" id="pwa-ob-skip" style="border:none;background:transparent;color:#646982;font-weight:700;font-size:0.9rem;padding:8px 16px;cursor:pointer;">
            Saltar
          </button>
        </div>
      `;

      overlay.querySelector('#pwa-ob-next').onclick = () => {
        if (isLast) {
          closeOnboarding();
        } else {
          idx += 1;
          renderSlide();
        }
      };
      overlay.querySelector('#pwa-ob-skip').onclick = closeOnboarding;
    };

    const closeOnboarding = () => {
      localStorage.setItem(STORAGE_KEY, '1');
      overlay.remove();
    };

    renderSlide();
    document.body.appendChild(overlay);
  }

  window.PWAOnboarding = { show: () => mountOnboarding(true) };
  document.addEventListener('DOMContentLoaded', () => {
    if (window.location.pathname === '/') {
      mountOnboarding(false);
    }
  });
})();
