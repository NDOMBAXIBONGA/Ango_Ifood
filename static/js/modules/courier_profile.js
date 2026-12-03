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
      document.getElementById('cp-carta').value = me.carta_conducao || '';
      document.getElementById('cp-nif').value = me.nif || '';
      document.getElementById('cp-nav').value = me.navegador_padrao || 'OSRM_INTEGRADO';
      document.getElementById('cp-banco').value = me.banco_nome || '';
      document.getElementById('cp-conta').value = me.numero_conta || '';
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
          nome: document.getElementById('cp-nome').value.trim(),
          tipo_veiculo: document.getElementById('cp-veiculo').value,
          marca_modelo_veiculo: document.getElementById('cp-modelo').value.trim(),
          matricula_veiculo: document.getElementById('cp-matricula').value.trim(),
          carta_conducao: document.getElementById('cp-carta').value.trim(),
          nif: document.getElementById('cp-nif').value.trim(),
          navegador_padrao: document.getElementById('cp-nav').value,
          banco_nome: document.getElementById('cp-banco').value.trim(),
          numero_conta: document.getElementById('cp-conta').value.trim(),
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
