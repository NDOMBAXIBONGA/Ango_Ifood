/**
 * Perfil da Loja, Métricas Financeiras e Parâmetros Bancários
 */
(() => {
  async function loadPartnerProfile() {
    if (!window.Auth.isAuthenticated()) return;
    try {
      const [fin, set] = await Promise.allSettled([
        window.API.get('/api/v1/partner/store/finances/'),
        window.API.get('/api/v1/partner/store/settings/'),
      ]);

      if (fin.status === 'fulfilled' && fin.value) {
        const f = fin.value;
        document.getElementById('fin-gross').textContent = window.UI.formatKwanza(f.faturacao_bruta_hoje_centimos || 0);
        document.getElementById('fin-completed').textContent = f.pedidos_concluidos_hoje ?? 0;
        document.getElementById('fin-avg').textContent = window.UI.formatKwanza(f.ticket_medio_centimos || 0);
        document.getElementById('fin-comm').textContent = `${f.comissao_percentagem ?? 0}%`;
        const netEl = document.getElementById('fin-net');
        if (netEl) netEl.textContent = window.UI.formatKwanza(f.valor_liquido_repassar_centimos || 0);
        const histEl = document.getElementById('fin-history');
        if (histEl) {
          histEl.textContent = `${window.UI.formatKwanza(f.total_historico_faturado_centimos || 0)} (${f.total_pedidos_historico ?? 0} pedidos)`;
        }
      } else if (fin.status === 'rejected') {
        window.UI.toast(fin.reason?.message || 'Erro ao carregar métricas financeiras.', 'warning');
      }

      if (set.status === 'fulfilled' && set.value) {
        const s = set.value;
        const nomeEl = document.getElementById('set-nome');
        if (nomeEl) nomeEl.value = s.nome || s.loja_nome || '';
        const nifEl = document.getElementById('set-nif');
        if (nifEl) nifEl.value = s.nif || '';
        const alvEl = document.getElementById('set-alvara');
        if (alvEl) alvEl.value = s.alvara || '';
        const licEl = document.getElementById('set-licenca');
        if (licEl) licEl.value = s.licenca_sanitaria || '';
        const freeEl = document.getElementById('set-free-delivery');
        if (freeEl) freeEl.checked = Boolean(s.is_entrega_gratis);

        document.getElementById('set-prep-time').value = s.tempo_preparacao_padrao_minutos || 25;
        document.getElementById('set-radius-km').value = s.raio_entrega_km || 8;
        const db = s.dados_bancarios || {};
        document.getElementById('set-banco').value = db.banco_nome || '';
        document.getElementById('set-titular').value = db.titular_conta || '';
        document.getElementById('set-iban').value = db.iban || '';
      } else if (set.status === 'rejected') {
        window.UI.toast(set.reason?.message || 'Erro ao carregar definições da loja.', 'error');
      }
    } catch (err) {
      window.UI.toast(err.message, 'error');
    }
  }

  document.addEventListener('DOMContentLoaded', () => {
    loadPartnerProfile();

    document.getElementById('partner-settings-form').onsubmit = async (e) => {
      e.preventDefault();
      try {
        const payload = {
          tempo_preparacao_padrao_minutos: Number(document.getElementById('set-prep-time').value || 25),
          raio_entrega_km: Number(document.getElementById('set-radius-km').value || 8),
          is_entrega_gratis: Boolean(document.getElementById('set-free-delivery')?.checked),
          dados_bancarios: {
            banco_nome: document.getElementById('set-banco').value.trim(),
            titular_conta: document.getElementById('set-titular').value.trim(),
            iban: document.getElementById('set-iban').value.trim(),
          },
        };
        const nomeVal = document.getElementById('set-nome')?.value.trim();
        if (nomeVal) payload.nome = nomeVal;
        const nifVal = document.getElementById('set-nif')?.value.trim();
        if (nifVal) payload.nif = nifVal;
        const alvVal = document.getElementById('set-alvara')?.value.trim();
        if (alvVal) payload.alvara = alvVal;
        const licVal = document.getElementById('set-licenca')?.value.trim();
        if (licVal) payload.licenca_sanitaria = licVal;

        const saved = await window.API.patch('/api/v1/partner/store/settings/', payload);
        const nameEl = document.getElementById('partner-store-name');
        if (nameEl && saved?.nome) nameEl.textContent = saved.nome;
        window.UI.toast('Configurações guardadas com sucesso!', 'success');
      } catch (err) {
        window.UI.toast(err.message, 'error');
      }
    };

    document.getElementById('btn-partner-logout').onclick = () => window.Auth.logout('/');
  });
})();
