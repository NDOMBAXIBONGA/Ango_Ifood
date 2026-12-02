/**
 * Consola CRM de Suporte & Mediação de Disputas (RN-106 / RN-139 / RN-141 / RN-142)
 */
(() => {
  let state = { limite_alcada_agente_centimos: 300000, eh_supervisor_atual: false, tickets: [] };
  let selectedId = null;

  async function loadTickets() {
    if (!window.Auth.isAuthenticated()) return;
    try {
      const data = await window.API.get('/api/v1/ops/support/tickets/');
      state = data || state;
      document.getElementById('sup-agent-limit').textContent = window.UI.formatKwanza(state.limite_alcada_agente_centimos || 300000);
      document.getElementById('sup-role-badge').textContent = state.eh_supervisor_atual ? 'Supervisor (Sem teto)' : 'Agente de Suporte';
      renderQueue();
      if (selectedId) selectTicket(selectedId);
    } catch (err) {
      window.UI.toast(err.message, 'error');
    }
  }

  function renderQueue() {
    const host = document.getElementById('sup-ticket-queue');
    if (!host) return;
    const filter = document.getElementById('sup-filter-state')?.value || 'OPEN';
    const filtered = (state.tickets || []).filter((t) => {
      if (filter === 'OPEN') return t.estado !== 'RESOLVIDO';
      if (filter === 'RESOLVIDO') return t.estado === 'RESOLVIDO';
      return true;
    });
    document.getElementById('sup-queue-count').textContent = filtered.length;

    if (!filtered.length) {
      host.innerHTML = '<div class="text-xs text-muted">Nenhum ticket neste filtro.</div>';
      return;
    }

    host.innerHTML = filtered.map((t) => {
      const mins = Math.floor((t.tempo_restante_sla_segundos || 0) / 60);
      const isCrit = t.prioridade === 'CRITICA' || t.prioridade === 'ALTA';
      return `
        <div class="ticket-row ${String(t.id) === String(selectedId) ? 'selected' : ''}" data-ticket-id="${window.UI.escapeHtml(t.id)}">
          <div class="flex justify-between items-center mb-1">
            <strong class="text-sm">${window.UI.escapeHtml(t.codigo_display)}</strong>
            <span class="badge ${isCrit ? 'badge-danger' : 'badge-neutral'}">${window.UI.escapeHtml(t.prioridade)}</span>
          </div>
          <div class="text-xs font-bold">${window.UI.escapeHtml(t.tipo_incidente_display || t.tipo_incidente)}</div>
          <div class="text-xs text-muted">${window.UI.escapeHtml(t.cliente_nome)} • ${window.UI.escapeHtml(t.loja_nome)}</div>
          <div class="text-xs mt-1 ${t.estado === 'RESOLVIDO' ? 'text-success' : 'text-danger'}">
            ${t.estado === 'RESOLVIDO' ? '✓ Resolvido' : `⏱ SLA restante: ~${mins} min`}
          </div>
        </div>
      `;
    }).join('');

    host.querySelectorAll('[data-ticket-id]').forEach((el) => {
      el.onclick = () => selectTicket(el.getAttribute('data-ticket-id'));
    });
  }

  function selectTicket(id) {
    selectedId = id;
    renderQueue();
    const t = (state.tickets || []).find((x) => String(x.id) === String(id));
    if (!t) return;

    const insp = document.getElementById('sup-inspector');
    const timeline = Array.isArray(t.timeline_pedido) ? t.timeline_pedido : [];

    insp.innerHTML = `
      <div class="flex justify-between items-center mb-2">
        <span class="badge badge-primary">${window.UI.escapeHtml(t.codigo_display)}</span>
        <span class="badge ${t.estado === 'RESOLVIDO' ? 'badge-success' : 'badge-warning'}">${window.UI.escapeHtml(t.estado)}</span>
      </div>
      <h2 class="text-lg font-extrabold" style="margin:0 0 6px;">${window.UI.escapeHtml(t.tipo_incidente_display || t.tipo_incidente)}</h2>
      <p class="text-sm" style="background:var(--surface-alt);padding:10px;border-radius:10px;">${window.UI.escapeHtml(t.motivo)}</p>

      <div class="grid-2 text-xs mb-3">
        <div><strong>Cliente:</strong> ${window.UI.escapeHtml(t.cliente_nome)} (${window.UI.escapeHtml(t.cliente_telemovel_mascarado)})</div>
        <div><strong>Loja:</strong> ${window.UI.escapeHtml(t.loja_nome)} • ${window.UI.formatKwanza(t.total_centimos || 0)}</div>
      </div>
      <div class="text-xs text-muted mb-3"><strong>Itens:</strong> ${window.UI.escapeHtml(t.itens_resumo)}</div>

      <h3 class="text-sm font-bold mb-2">Linha do Tempo OMS</h3>
      <div class="flex-col gap-1 text-xs mb-3">
        ${timeline.map((ev) => `<div>• <strong>${window.UI.escapeHtml(ev.timestamp)}</strong> — ${window.UI.escapeHtml(ev.estado)} (${window.UI.escapeHtml(ev.autor)})</div>`).join('') || '<span class="text-muted">Sem eventos OMS.</span>'}
      </div>

      ${t.estado === 'RESOLVIDO' ? `
        <div style="background:var(--success-bg);padding:12px;border-radius:10px;" class="text-xs">
          <strong>Decisão:</strong> ${window.UI.escapeHtml(t.decisao)} • <strong>Compensação:</strong> ${window.UI.formatKwanza(t.compensacao_valor || 0)}<br/>
          <strong>Justificação:</strong> ${window.UI.escapeHtml(t.motivo_justificacao || '')}
        </div>
      ` : ''}
    `;

    const form = document.getElementById('sup-resolve-form');
    if (form) {
      form.classList.toggle('hidden', t.estado === 'RESOLVIDO');
    }
  }

  function checkCompensationLimit() {
    const kz = Number(document.getElementById('sup-comp-kz')?.value || 0);
    const cent = Math.round(kz * 100);
    const limit = Number(state.limite_alcada_agente_centimos || 300000);
    const warn = document.getElementById('sup-alcada-warning');
    if (warn) {
      warn.classList.toggle('hidden', state.eh_supervisor_atual || cent <= limit);
    }
  }

  document.addEventListener('DOMContentLoaded', () => {
    loadTickets();
    document.getElementById('btn-sup-refresh').onclick = loadTickets;
    document.getElementById('sup-filter-state').onchange = renderQueue;
    document.getElementById('sup-comp-kz').oninput = checkCompensationLimit;

    document.getElementById('sup-resolve-form').onsubmit = async (e) => {
      e.preventDefault();
      if (!selectedId) return;
      const kz = Number(document.getElementById('sup-comp-kz').value || 0);
      try {
        await window.API.post(`/api/v1/ops/support/tickets/${selectedId}/resolve/`, {
          decisao: document.getElementById('sup-decisao').value,
          compensacao_valor: Math.max(0, Math.round(kz * 100)),
          motivo_justificacao: document.getElementById('sup-motivo').value.trim(),
        });
        window.UI.toast('Disputa arbitrada e auditada com sucesso!', 'success');
        document.getElementById('sup-motivo').value = '';
        document.getElementById('sup-comp-kz').value = '0';
        loadTickets();
      } catch (err) {
        window.UI.toast(err.message, 'error');
      }
    };
  });
})();
