/**
 * Shell do Parceiro: Guardião RBAC + Pausa de Emergência (RN-013) + Status da Loja
 */
window.PartnerShell = (() => {
  let storeStatus = null;

  async function loadStoreStatus() {
    if (!window.Auth.isAuthenticated()) return null;
    try {
      const data = await window.API.get('/api/v1/partner/store/status/');
      storeStatus = data;
      if (data?.id && !window.Auth.isStaffOrSuperuser?.()) {
        localStorage.setItem('ango_partner_store_id', String(data.id));
      }
      renderStatusBadge();
      return data;
    } catch (err) {
      const lbl = document.getElementById('pause-status-label');
      if (lbl) lbl.textContent = 'Loja não vinculada';
      return null;
    }
  }

  function renderStatusBadge() {
    const nameEl = document.getElementById('partner-store-name');
    const dotEl = document.getElementById('pause-status-dot');
    const lblEl = document.getElementById('pause-status-label');
    const btn = document.getElementById('btn-emergency-pause');
    if (!storeStatus) return;

    if (nameEl) nameEl.textContent = storeStatus.nome || 'Minha Loja';
    const paused = Boolean(storeStatus.is_pausa_temporaria || storeStatus.status === 'PAUSADO');
    if (dotEl) {
      dotEl.className = `status-dot ${paused ? 'offline' : 'online'}`;
    }
    if (lblEl) {
      if (paused && storeStatus.reativacao_automatica_em) {
        try {
          const dt = new Date(storeStatus.reativacao_automatica_em);
          const hhmm = dt.toLocaleTimeString('pt-PT', { hour: '2-digit', minute: '2-digit' });
          lblEl.textContent = `Pausada até ${hhmm}`;
        } catch {
          lblEl.textContent = 'Pausada (Emergência)';
        }
      } else {
        lblEl.textContent = paused ? 'Pausada (Emergência)' : 'Aberta / Disponível';
      }
    }
    if (btn) {
      btn.style.borderColor = paused ? 'var(--danger)' : 'var(--success)';
      btn.style.color = paused ? 'var(--danger)' : 'var(--success)';
    }
  }

  async function toggleEmergencyPause() {
    if (!window.Auth.requireAuth({ allowedRoles: ['PARCEIRO', 'ADMIN', 'OPERACOES'] })) return;
    if (!storeStatus) await loadStoreStatus();
    const currentlyPaused = Boolean(storeStatus?.is_pausa_temporaria || storeStatus?.status === 'PAUSADO');

    if (currentlyPaused) {
      const ok = await window.UI.confirmDialog({
        title: 'Retomar Atendimento da Loja',
        message: 'A sua loja voltará imediatamente a ficar visível e a receber novos pedidos.',
        confirmLabel: 'Retomar Agora',
      });
      if (!ok) return;
      try {
        storeStatus = await window.API.patch('/api/v1/partner/store/status/', {
          is_pausa_temporaria: false,
        });
        renderStatusBadge();
        window.UI.toast('Loja reaberta para pedidos!', 'success');
      } catch (err) {
        window.UI.toast(err.message, 'error');
      }
      return;
    }

    window.UI.openModal({
      title: 'Pausa Temporária de Emergência (RN-013)',
      bodyHtml: `
        <p class="text-sm text-muted" style="margin-top:0;">Escolha a duração da pausa imediata para organizar a cozinha ou repor stock:</p>
        <div class="grid-2 mt-3" id="pause-durations">
          <button type="button" class="btn btn-secondary" data-mins="15">15 minutos</button>
          <button type="button" class="btn btn-secondary" data-mins="30">30 minutos</button>
          <button type="button" class="btn btn-secondary" data-mins="60">1 hora</button>
          <button type="button" class="btn btn-danger" data-mins="120">2 horas</button>
        </div>
      `,
      onMount: (root) => {
        root.querySelectorAll('[data-mins]').forEach((btn) => {
          btn.onclick = async () => {
            const mins = Number(btn.getAttribute('data-mins') || 30);
            try {
              storeStatus = await window.API.patch('/api/v1/partner/store/status/', {
                is_pausa_temporaria: true,
                duracao_minutos: mins,
              });
              window.UI.closeModal();
              renderStatusBadge();
              window.UI.toast(`Loja pausada por ${mins} minutos.`, 'warning');
            } catch (err) {
              window.UI.toast(err.message, 'error');
            }
          };
        });
      },
    });
  }

  document.addEventListener('DOMContentLoaded', () => {
    if (!window.Auth.requireAuth({
      allowedRoles: ['PARCEIRO', 'ADMIN', 'OPERACOES'],
      reason: 'Aceda com a sua conta de Parceiro para gerir a loja e pedidos.',
    })) return;
    loadStoreStatus();
    const pauseBtn = document.getElementById('btn-emergency-pause');
    if (pauseBtn) pauseBtn.onclick = toggleEmergencyPause;
  });

  return { loadStoreStatus, toggleEmergencyPause };
})();
