/**
 * Radar do Estafeta + Oferta Relâmpago de 30s (RN-086) + Múltiplas Corridas
 */
(() => {
  let profile = null;
  let availableTrips = [];
  let dismissedOffers = new Set();
  let offerModalOpen = false;
  let offerCountdownTimer = null;
  let pollTimer = null;
  let notApprovedNotified = false;

  function renderProfileState() {
    const online = Boolean(profile?.is_online);
    const ring = document.getElementById('radar-ring-el');
    const title = document.getElementById('radar-state-title');
    const info = document.getElementById('radar-gps-info');
    const btn = document.getElementById('btn-toggle-online');

    if (ring) ring.className = `radar-ring ${online ? 'online' : ''}`;
    if (title) title.textContent = online ? 'Online — Radar Ativo' : 'Está Offline';
    if (info) {
      const c = window.CourierGPS.getPosition();
      info.textContent = online
        ? `GPS em tempo real (${c.lat.toFixed(4)}, ${c.lng.toFixed(4)}) • A escutar corridas...`
        : 'Fique online para ativar GPS contínuo e receber corridas perto de si.';
    }
    if (btn) {
      btn.textContent = online ? '🔴 Ficar Offline' : '🟢 Ficar Online';
      btn.className = `btn btn-lg ${online ? 'btn-danger' : 'btn-primary'}`;
    }

    if (profile) {
      document.getElementById('radar-kpi-earnings').textContent = window.UI.formatKwanza(profile.ganhos_hoje_centimos || 0);
      document.getElementById('radar-kpi-trips').textContent = profile.entregas_concluidas_hoje ?? 0;
      document.getElementById('radar-kpi-score').textContent = `${profile.score_reputacao || '5.0'} ★`;
    }
  }

  async function pollRadar() {
    if (!window.Auth.isAuthenticated()) return;
    try {
      const [availRes, actRes] = await Promise.allSettled([
        window.API.get('/api/v1/logistics/trips/available/'),
        window.API.get('/api/v1/logistics/trips/active/'),
      ]);

      if (actRes.status === 'fulfilled' && actRes.value) {
        const activeCount = actRes.value.total_active_trips || (actRes.value.has_active_trip ? 1 : 0);
        const goBtn = document.getElementById('btn-goto-active');
        if (goBtn) {
          goBtn.classList.toggle('hidden', activeCount === 0);
          goBtn.textContent = `📦 Entregas Ativas (${activeCount})`;
        }
      }

      if (availRes.status === 'fulfilled') {
        notApprovedNotified = false;
        const rawList = Array.isArray(availRes.value) ? availRes.value : (availRes.value?.results || []);
        const list = rawList.filter((t) => String(t.estado_pedido || 'PRONTO').toUpperCase() === 'PRONTO');
        availableTrips = list;
        renderTrips();

        if (profile?.is_online && !offerModalOpen && list.length > 0) {
          const fresh = list.find((t) => !dismissedOffers.has(String(t.entrega_id)));
          if (fresh) openFlashOfferModal(fresh);
        }
      } else if (availRes.status === 'rejected') {
        const err = availRes.reason || {};
        if (err.status === 403) {
          availableTrips = [];
          const host = document.getElementById('radar-trips-list');
          if (host) {
            host.innerHTML = `<div class="card empty-state" style="grid-column:1/-1;">
              <div class="empty-state-icon">🪪</div>
              <div class="font-bold">Perfil de Estafeta Pendente ou Suspenso</div>
              <div class="text-sm text-muted">${window.UI.escapeHtml(err.message || 'Complete ou regularize o seu onboarding para receber corridas.')}</div>
              <a href="/estafeta/onboarding/" class="btn btn-primary mt-2">Verificar Onboarding</a>
            </div>`;
          }
          if (!notApprovedNotified) {
            notApprovedNotified = true;
            window.UI.toast(err.message || 'Perfil não aprovado para receber corridas.', 'warning');
          }
        }
      }
    } catch {}
  }

  function renderTrips() {
    const host = document.getElementById('radar-trips-list');
    if (!host) return;
    if (!availableTrips.length) {
      host.innerHTML = `<div class="card empty-state" style="grid-column:1/-1;">
        <div class="empty-state-icon">📡</div>
        <div class="font-bold">Sem corridas disponíveis neste momento</div>
        <div class="text-sm text-muted">O radar atualiza automaticamente a cada 4 segundos.</div>
      </div>`;
      return;
    }

    host.innerHTML = availableTrips.map((t) => {
      const earnTotal = Number(t.remuneracao_centimos || 0);
      const gorjeta = Number(t.gorjeta_centimos || 0);
      const itensTexto = Array.isArray(t.itens_resumo) ? t.itens_resumo.join(', ') : String(t.itens_resumo || '');
      return `
        <article class="card">
          <div class="flex justify-between items-center mb-2">
            <span class="badge badge-primary">#${window.UI.escapeHtml(t.numero_exibicao || String(t.pedido_id).slice(0, 8))}</span>
            <div class="text-right">
              <strong class="text-lg text-primary">${window.UI.formatKwanza(earnTotal)}</strong>
              ${gorjeta > 0 ? `<div class="text-xs text-success">Inclui ${window.UI.formatKwanza(gorjeta)} de gorjeta</div>` : ''}
            </div>
          </div>
          <div class="text-xs text-muted mb-2">
            📏 ${t.distancia_estimada_km ?? '—'} km • ⏱ ~${t.tempo_estimado_minutos ?? '—'} min • ${window.UI.escapeHtml(t.metodo_pagamento || 'Pagamento')} (${t.quantidade_artigos || 1} itens)
          </div>

          <div style="background:var(--surface-alt);border-radius:10px;padding:10px;" class="mb-3 text-xs flex-col gap-1">
            <div><strong class="text-warning">🏪 RECOLHA:</strong> ${window.UI.escapeHtml(t.loja_nome)} (${window.UI.escapeHtml(t.loja_morada || 'Luanda')})</div>
            <div><strong class="text-success">🏠 CLIENTE:</strong> ${window.UI.escapeHtml(t.cliente_nome)} — ${window.UI.escapeHtml(t.cliente_morada || 'Luanda')}</div>
            ${itensTexto ? `<div class="text-muted">📦 ${window.UI.escapeHtml(itensTexto)}</div>` : ''}
          </div>

          <div class="flex gap-2">
            <button type="button" class="btn btn-secondary flex-1" data-reject-trip="${window.UI.escapeHtml(t.entrega_id)}">Recusar</button>
            <button type="button" class="btn btn-primary flex-1" data-accept-trip="${window.UI.escapeHtml(t.entrega_id)}">✓ Aceitar Corrida</button>
          </div>
        </article>
      `;
    }).join('');

    host.querySelectorAll('[data-accept-trip]').forEach((b) => {
      b.onclick = () => acceptTrip(b.getAttribute('data-accept-trip'));
    });
    host.querySelectorAll('[data-reject-trip]').forEach((b) => {
      b.onclick = () => rejectTrip(b.getAttribute('data-reject-trip'));
    });
  }

  function openFlashOfferModal(trip) {
    offerModalOpen = true;
    window.AudioAlert.ensureContext();
    window.AudioAlert.playOfferAlert();

    const total = Number(trip.remuneracao_centimos || 0);
    const gorjeta = Number(trip.gorjeta_centimos || 0);
    let secsLeft = 30;
    const radius = 32;
    const circ = 2 * Math.PI * radius;

    window.UI.openModal({
      title: '⚡ Nova Corrida no Radar (RN-086)',
      bodyHtml: `
        <div class="flex justify-between items-center mb-3">
          <div>
            <div class="text-xs text-muted font-bold">GANHO ESTIMADO</div>
            <div class="text-2xl font-extrabold text-primary">${window.UI.formatKwanza(total)}</div>
            ${gorjeta > 0 ? `<div class="text-xs text-success">Inclui gorjeta: ${window.UI.formatKwanza(gorjeta)}</div>` : ''}
          </div>
          <svg width="80" height="80" viewBox="0 0 80 80">
            <circle cx="40" cy="40" r="${radius}" fill="none" stroke="var(--border)" stroke-width="6"></circle>
            <circle id="offer-ring-progress" cx="40" cy="40" r="${radius}" fill="none" stroke="#EF4444" stroke-width="6"
              stroke-dasharray="${circ}" stroke-dashoffset="0" transform="rotate(-90 40 40)"></circle>
            <text id="offer-ring-text" x="40" y="46" text-anchor="middle" fill="var(--text-primary)" font-size="18" font-weight="900">30</text>
          </svg>
        </div>

        <div class="card mb-3" style="background:var(--surface-alt);padding:12px;">
          <div class="text-xs text-warning font-bold">RECOLHA NA LOJA</div>
          <div class="font-bold">${window.UI.escapeHtml(trip.loja_nome)}</div>
          <div class="text-xs text-muted mb-2">${window.UI.escapeHtml(trip.loja_morada || 'Luanda')}</div>
          <div class="text-xs text-success font-bold">ENTREGA AO CLIENTE</div>
          <div class="font-bold">${window.UI.escapeHtml(trip.cliente_nome)}</div>
          <div class="text-xs text-muted">${window.UI.escapeHtml(trip.cliente_morada || 'Luanda')}</div>
          <div class="text-xs text-muted mt-2">📏 ${trip.distancia_estimada_km ?? '—'} km • ⏱ ~${trip.tempo_estimado_minutos ?? '—'} min</div>
        </div>

        <div class="flex gap-2">
          <button type="button" id="flash-reject-btn" class="btn btn-secondary flex-1 btn-lg">Rejeitar</button>
          <button type="button" id="flash-accept-btn" class="btn btn-primary flex-1 btn-lg">✓ Aceitar Corrida</button>
        </div>
      `,
      onMount: () => {
        const ringEl = document.getElementById('offer-ring-progress');
        const txtEl = document.getElementById('offer-ring-text');

        clearInterval(offerCountdownTimer);
        offerCountdownTimer = setInterval(() => {
          secsLeft -= 1;
          if (txtEl) txtEl.textContent = String(Math.max(0, secsLeft));
          if (ringEl) ringEl.style.strokeDashoffset = String(circ * (1 - Math.max(0, secsLeft) / 30));
          if (secsLeft <= 0) {
            clearInterval(offerCountdownTimer);
            dismissedOffers.add(String(trip.entrega_id));
            offerModalOpen = false;
            window.UI.closeModal();
          }
        }, 1000);

        document.getElementById('flash-accept-btn').onclick = async () => {
          clearInterval(offerCountdownTimer);
          offerModalOpen = false;
          await acceptTrip(trip.entrega_id);
        };
        document.getElementById('flash-reject-btn').onclick = async () => {
          clearInterval(offerCountdownTimer);
          offerModalOpen = false;
          await rejectTrip(trip.entrega_id);
        };
      },
    });
  }

  async function acceptTrip(entregaId) {
    try {
      await window.API.post(`/api/v1/logistics/trips/${entregaId}/accept/`, {});
      window.UI.closeModal();
      window.UI.toast('Corrida aceite! A abrir entrega...', 'success');
      setTimeout(() => { window.location.href = `/estafeta/entregas/?entrega_id=${encodeURIComponent(entregaId)}`; }, 450);
    } catch (err) {
      window.UI.toast(err.message, 'error');
      pollRadar();
    }
  }

  async function rejectTrip(entregaId) {
    dismissedOffers.add(String(entregaId));
    try {
      await window.API.post(`/api/v1/logistics/trips/${entregaId}/reject/`, {});
      window.UI.closeModal();
      window.UI.toast('Oferta rejeitada. A corrida será oferecida ao próximo estafeta (RN-086).', 'info');
      pollRadar();
    } catch (err) {
      window.UI.closeModal();
      window.UI.toast(err.message, 'warning');
    }
  }

  document.addEventListener('DOMContentLoaded', () => {
    window.addEventListener('courier:profile', (e) => {
      profile = e.detail;
      renderProfileState();
    });
    window.addEventListener('courier:coords', () => renderProfileState());

    document.getElementById('btn-toggle-online').onclick = async () => {
      window.AudioAlert.ensureContext();
      const target = !(profile && profile.is_online);
      const ok = await window.CourierGPS.setAvailability(target);
      if (ok) {
        profile = window.CourierGPS.getProfile();
        renderProfileState();
        pollRadar();
      }
    };

    document.getElementById('btn-radar-refresh').onclick = pollRadar;
    document.body.addEventListener('click', () => window.AudioAlert.ensureContext(), { once: true });

    pollRadar();
    pollTimer = setInterval(() => {
      if (!document.hidden) pollRadar();
    }, 4000);
    document.addEventListener('visibilitychange', () => {
      if (!document.hidden) pollRadar();
    });
  });

  window.addEventListener('beforeunload', () => {
    clearInterval(pollTimer);
    clearInterval(offerCountdownTimer);
  });
})();
