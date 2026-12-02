/**
 * Perfil, Veículo e Preferência de Navegação GPS do Estafeta
 */
(() => {
  async function loadCourierProfile() {
    if (!window.Auth.isAuthenticated()) return;
    try {
      const me = await window.API.get('/api/v1/logistics/couriers/me/');
      document.getElementById('cp-status').textContent = me.status_onboarding || 'PENDENTE';
      document.getElementById('cp-score').textContent = `${me.score_reputacao || '5.0'} ★`;
      document.getElementById('cp-total-trips').textContent = me.total_entregas_concluidas ?? 0;

      document.getElementById('cp-nome').value = me.nome || '';
      document.getElementById('cp-tel').value = me.telemovel || '';
      if (me.tipo_veiculo) document.getElementById('cp-veiculo').value = me.tipo_veiculo;
      document.getElementById('cp-modelo').value = me.marca_modelo_veiculo || '';
      document.getElementById('cp-matricula').value = me.matricula_veiculo || '';
      if (me.navegador_padrao) document.getElementById('cp-nav').value = me.navegador_padrao;
      document.getElementById('cp-banco').value = me.banco_nome || '';
      document.getElementById('cp-iban').value = me.iban || '';
    } catch (err) {
      window.UI.toast(err.message, 'warning');
    }
  }

  document.addEventListener('DOMContentLoaded', () => {
    loadCourierProfile();

    document.getElementById('courier-profile-form').onsubmit = async (e) => {
      e.preventDefault();
      try {
        await window.API.patch('/api/v1/logistics/couriers/me/', {
          tipo_veiculo: document.getElementById('cp-veiculo').value,
          marca_modelo_veiculo: document.getElementById('cp-modelo').value.trim(),
          matricula_veiculo: document.getElementById('cp-matricula').value.trim(),
          navegador_padrao: document.getElementById('cp-nav').value,
          banco_nome: document.getElementById('cp-banco').value.trim(),
          iban: document.getElementById('cp-iban').value.trim(),
        });
        window.UI.toast('Perfil de estafeta atualizado!', 'success');
        window.CourierGPS.loadProfile();
      } catch (err) {
        window.UI.toast(err.message, 'error');
      }
    };

    document.getElementById('btn-courier-logout').onclick = () => window.Auth.logout('/');
  });
})();
