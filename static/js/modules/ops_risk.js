/**
 * Centro de Risco, Antifraude, Blacklist Imutável (RN-135) e Despacho Manual (RN-088)
 */
(() => {
  let overview = { alertas: [], blacklist: [], pedidos_criticos: [], estafetas_disponiveis: [] };
  let fleetMap = null;
  let fleetLayer = null;

  async function loadRisk() {
    if (!window.Auth.isAuthenticated()) return;
    try {
      const data = await window.API.get('/api/v1/ops/risk/overview/');
      overview = data || overview;
      document.getElementById('risk-cnt-alerts').textContent = (overview.alertas || []).length;
      document.getElementById('risk-cnt-blacklist').textContent = (overview.blacklist || []).length;
      document.getElementById('risk-cnt-orders').textContent = (overview.pedidos_criticos || []).length;
      renderAlerts();
      renderBlacklist();
      renderCriticalOrders();
      if (!document.getElementById('risk-pane-despacho')?.classList.contains('hidden')) {
        renderFleetMap();
      }
    } catch (err) {
      window.UI.toast(err.message, 'error');
    }
  }

  function renderAlerts() {
    const host = document.getElementById('risk-alerts-list');
    if (!host) return;
    const list = overview.alertas || [];
    if (!list.length) {
      host.innerHTML = `<div class="card empty-state" style="grid-column:1/-1;">
        <div class="empty-state-icon">🛡️</div>
        <div class="font-bold">Sem alertas de fraude pendentes</div>
      </div>`;
      return;
    }
    host.innerHTML = list.map((a) => `
      <article class="card">
        <div class="flex justify-between items-center mb-2">
          <span class="badge ${a.severidade === 'CRITICA' || a.severidade === 'ALTA' ? 'badge-danger' : 'badge-warning'}">${window.UI.escapeHtml(a.severidade)} • Score ${a.score_risco}</span>
          <span class="text-xs text-muted">${window.UI.formatDateTime(a.data_alerta)}</span>
        </div>
        <h3 class="text-base font-extrabold" style="margin:0 0 4px;">${window.UI.escapeHtml(a.tipo_fraude_display || a.tipo_fraude)}</h3>
        <div class="text-sm font-bold">${window.UI.escapeHtml(a.utilizador_nome)} (${window.UI.escapeHtml(a.utilizador_telemovel)})</div>
        <p class="text-xs text-muted mt-1 mb-3">${window.UI.escapeHtml(a.descricao)}</p>
        ${a.resolvido
          ? `<span class="badge badge-success">✓ Conta Suspensa / Tratado</span>`
          : `<button type="button" class="btn btn-danger btn-sm" data-suspend-uid="${window.UI.escapeHtml(a.utilizador_id || '')}" data-alert-id="${window.UI.escapeHtml(a.id)}">⛔ Suspender Conta + Blacklist (RN-008)</button>`}
      </article>
    `).join('');

    host.querySelectorAll('[data-suspend-uid]').forEach((b) => {
      b.onclick = () => openSuspendModal(b.getAttribute('data-suspend-uid'), b.getAttribute('data-alert-id'));
    });
  }

  function openSuspendModal(userId, alertId) {
    window.UI.openModal({
      title: 'Suspender Conta & Bloquear (RN-008 / RN-135)',
      bodyHtml: `
        <div class="form-group">
          <label class="form-label">Motivo de Auditoria (mínimo 10 caracteres)</label>
          <textarea id="susp-motivo" rows="3" class="form-control" placeholder="Fraude comprovada após verificação..."></textarea>
        </div>
        <label class="flex items-center gap-2 text-sm mb-3">
          <input id="susp-add-bl" type="checkbox" checked style="width:18px;height:18px;" />
          Adicionar automaticamente à Blacklist Imutável (RN-135)
        </label>
        <button type="button" id="btn-confirm-suspend" class="btn btn-danger w-full">Confirmar Suspensão</button>
      `,
      onMount: () => {
        document.getElementById('btn-confirm-suspend').onclick = async () => {
          const motivo = document.getElementById('susp-motivo').value.trim();
          if (motivo.length < 10) {
            window.UI.toast('Escreva um motivo com pelo menos 10 caracteres.', 'warning');
            return;
          }
          try {
            await window.API.post('/api/v1/ops/risk/suspend-account/', {
              utilizador_id: userId || null,
              alerta_id: alertId,
              motivo,
              adicionar_blacklist: document.getElementById('susp-add-bl').checked,
            });
            window.UI.closeModal();
            window.UI.toast('Conta suspensa e auditada!', 'success');
            loadRisk();
          } catch (err) { window.UI.toast(err.message, 'error'); }
        };
      },
    });
  }

  function renderBlacklist() {
    const host = document.getElementById('risk-blacklist-list');
    if (!host) return;
    const list = overview.blacklist || [];
    if (!list.length) {
      host.innerHTML = '<div class="card text-sm text-muted" style="grid-column:1/-1;">Sem registos na Lista Negra.</div>';
      return;
    }
    host.innerHTML = list.map((b) => `
      <div class="card">
        <div class="flex justify-between items-center mb-1">
          <span class="badge badge-danger">${window.UI.escapeHtml(b.tipo_identificador)}</span>
          <span class="text-xs text-muted">${window.UI.formatDateTime(b.data_bloqueio)}</span>
        </div>
        <div class="font-extrabold">${window.UI.escapeHtml(b.valor_identificador)}</div>
        <div class="text-xs text-muted mt-1">${window.UI.escapeHtml(b.motivo)}</div>
        <div class="text-xs text-muted mt-2">Bloqueado por: ${window.UI.escapeHtml(b.bloqueado_por)}</div>
      </div>
    `).join('');
  }

  function renderCriticalOrders() {
    const host = document.getElementById('risk-critical-orders-list');
    if (!host) return;
    const list = overview.pedidos_criticos || [];
    if (!list.length) {
      host.innerHTML = '<div class="card text-sm text-muted" style="grid-column:1/-1;">Nenhum pedido ativo neste momento.</div>';
      return;
    }
    host.innerHTML = list.map((p) => `
      <article class="card" style="${p.alarme_critico ? 'border-color:var(--danger);' : ''}">
        <div class="flex justify-between items-center mb-2">
          <div>
            <span class="badge ${p.alarme_critico ? 'badge-danger' : 'badge-primary'}">${window.UI.escapeHtml(p.codigo_display)}</span>
            <strong class="ml-1">${window.UI.escapeHtml(p.loja_nome)}</strong>
          </div>
          <span class="text-xs font-bold">${p.tempo_decorrido_minutos} min ativo</span>
        </div>
        <div class="text-xs text-muted mb-1">Cliente: ${window.UI.escapeHtml(p.cliente_nome)} • ${window.UI.escapeHtml(p.cliente_morada)}</div>
        <div class="text-xs mb-2">Estado: <strong>${window.UI.escapeHtml(p.estado_display || p.estado)}</strong> • Estafeta: <strong>${window.UI.escapeHtml(p.estafeta_atual?.nome || 'Não atribuído')}</strong></div>
        ${p.motivo_alarme ? `<div class="text-xs text-danger font-bold mb-2">🚨 ${window.UI.escapeHtml(p.motivo_alarme)}</div>` : ''}
        <button type="button" class="btn btn-primary btn-sm w-full" data-reassign-pid="${window.UI.escapeHtml(p.id)}" data-reassign-code="${window.UI.escapeHtml(p.codigo_display)}">
          🛵 Reatribuir Estafeta Manualmente (RN-088)
        </button>
      </article>
    `).join('');

    host.querySelectorAll('[data-reassign-pid]').forEach((b) => {
      b.onclick = () => openReassignModal(b.getAttribute('data-reassign-pid'), b.getAttribute('data-reassign-code'));
    });
  }

  function openReassignModal(pedidoId, code) {
    const couriers = overview.estafetas_disponiveis || [];
    if (!couriers.length) {
      window.UI.toast('Não existem estafetas aprovados na base de dados.', 'warning');
      return;
    }
    window.UI.openModal({
      title: `Reatribuição Manual ${code} (RN-088)`,
      bodyHtml: `
        <div class="form-group">
          <label class="form-label">Selecionar Estafeta</label>
          <select id="reas-courier-id" class="form-control">
            ${couriers.map((c) => `<option value="${window.UI.escapeHtml(c.id)}">${c.is_online ? '🟢' : '⚪'} ${window.UI.escapeHtml(c.nome)} (${window.UI.escapeHtml(c.tipo_veiculo)}) — ${c.score_reputacao}★</option>`).join('')}
          </select>
        </div>
        <div class="form-group">
          <label class="form-label">Motivo de Auditoria (mínimo 10 caracteres) *</label>
          <textarea id="reas-motivo" rows="3" class="form-control" placeholder="Estafeta anterior atrasado / cliente solicitou prioridade."></textarea>
        </div>
        <button type="button" id="btn-confirm-reassign" class="btn btn-primary w-full">✓ Confirmar Despacho Manual</button>
      `,
      onMount: () => {
        document.getElementById('btn-confirm-reassign').onclick = async () => {
          const motivo = document.getElementById('reas-motivo').value.trim();
          if (motivo.length < 10) {
            window.UI.toast('Motivo deve ter pelo menos 10 caracteres.', 'warning');
            return;
          }
          try {
            await window.API.post('/api/v1/ops/risk/force-reassign/', {
              pedido_id: pedidoId,
              novo_estafeta_id: document.getElementById('reas-courier-id').value,
              motivo_auditoria: motivo,
            });
            window.UI.closeModal();
            window.UI.toast('Estafeta reatribuído com auditoria registada!', 'success');
            loadRisk();
          } catch (err) { window.UI.toast(err.message, 'error'); }
        };
      },
    });
  }

  function renderFleetMap() {
    if (!fleetMap) {
      fleetMap = window.MapHelper.createMap('risk-fleet-map', -8.8368, 13.2343, 13);
      if (!fleetMap) return;
      fleetLayer = L.layerGroup().addTo(fleetMap);
    }
    setTimeout(() => fleetMap.invalidateSize(), 120);
    fleetLayer.clearLayers();

    (overview.pedidos_criticos || []).forEach((p) => {
      L.marker([p.loja_lat, p.loja_lng], { icon: window.MapHelper.divIcon('🏪', '#EA1D2C', 28) })
        .bindPopup(`${p.codigo_display}: ${p.loja_nome}`)
        .addTo(fleetLayer);
    });
    (overview.estafetas_disponiveis || []).forEach((c) => {
      L.marker([c.latitude, c.longitude], { icon: window.MapHelper.divIcon('🛵', c.is_online ? '#16A34A' : '#6B7280', 30) })
        .bindPopup(`${c.nome} (${c.is_online ? 'Online' : 'Offline'})`)
        .addTo(fleetLayer);
    });
  }

  document.addEventListener('DOMContentLoaded', () => {
    loadRisk();
    document.getElementById('btn-risk-refresh').onclick = loadRisk;

    document.querySelectorAll('[data-risk-tab]').forEach((b) => {
      b.onclick = () => {
        const tab = b.getAttribute('data-risk-tab');
        document.querySelectorAll('[data-risk-tab]').forEach((x) => x.classList.toggle('active', x === b));
        ['alertas', 'blacklist', 'despacho'].forEach((name) => {
          document.getElementById(`risk-pane-${name}`)?.classList.toggle('hidden', name !== tab);
        });
        if (tab === 'despacho') renderFleetMap();
      };
    });

    document.getElementById('risk-blacklist-form').onsubmit = async (e) => {
      e.preventDefault();
      try {
        await window.API.post('/api/v1/ops/risk/blacklist/', {
          tipo_identificador: document.getElementById('bl-type').value,
          valor_identificador: document.getElementById('bl-value').value.trim(),
          motivo: document.getElementById('bl-reason').value.trim(),
        });
        window.UI.toast('Identificador adicionado à Blacklist Imutável!', 'success');
        document.getElementById('bl-value').value = '';
        document.getElementById('bl-reason').value = '';
        loadRisk();
      } catch (err) { window.UI.toast(err.message, 'error'); }
    };
  });
})();
