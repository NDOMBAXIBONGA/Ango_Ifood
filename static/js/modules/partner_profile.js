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
      }

      if (set.status === 'fulfilled' && set.value) {
        const s = set.value;
        document.getElementById('set-prep-time').value = s.tempo_preparacao_padrao_minutos || 25;
        document.getElementById('set-radius-km').value = s.raio_entrega_km || 8;
        const db = s.dados_bancarios || {};
        document.getElementById('set-banco').value = db.banco_nome || '';
        document.getElementById('set-titular').value = db.titular_conta || '';
        document.getElementById('set-iban').value = db.iban || '';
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
        await window.API.patch('/api/v1/partner/store/settings/', {
          tempo_preparacao_padrao_minutos: Number(document.getElementById('set-prep-time').value || 25),
          raio_entrega_km: Number(document.getElementById('set-radius-km').value || 8),
          dados_bancarios: {
            banco_nome: document.getElementById('set-banco').value.trim(),
            titular_conta: document.getElementById('set-titular').value.trim(),
            iban: document.getElementById('set-iban').value.trim(),
          },
        });
        window.UI.toast('Configurações guardadas com sucesso!', 'success');
      } catch (err) {
        window.UI.toast(err.message, 'error');
      }
    };

    document.getElementById('btn-partner-logout').onclick = () => window.Auth.logout('/');
  });
})();
