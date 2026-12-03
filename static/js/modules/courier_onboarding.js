/**
 * Onboarding & Candidatura de Estafeta
 */
(() => {
  async function loadExisting() {
    if (!window.Auth.isAuthenticated()) return;
    try {
      const me = await window.API.get('/api/v1/logistics/couriers/me/');
      const badge = document.getElementById('onb-courier-status-badge');
      if (badge) {
        const st = me.status_onboarding || 'PENDENTE';
        badge.textContent = st;
        badge.className = `badge ${st === 'APROVADO' ? 'badge-success' : (st === 'SUSPENSO' || st === 'REJEITADO' ? 'badge-danger' : 'badge-warning')}`;
      }
      document.getElementById('c-onb-nome').value = me.nome || '';
      document.getElementById('c-onb-tel').value = me.telemovel || '';
      if (me.tipo_veiculo) document.getElementById('c-onb-veiculo').value = me.tipo_veiculo;
      document.getElementById('c-onb-modelo').value = me.marca_modelo_veiculo || '';
      document.getElementById('c-onb-matricula').value = me.matricula_veiculo || '';
      document.getElementById('c-onb-carta').value = me.carta_conducao || '';
      document.getElementById('c-onb-nif').value = me.nif || '';
      document.getElementById('c-onb-banco').value = me.banco_nome || '';
      document.getElementById('c-onb-conta').value = me.numero_conta || '';
      document.getElementById('c-onb-iban').value = me.iban || '';
    } catch {
      const badge = document.getElementById('onb-courier-status-badge');
      if (badge) badge.textContent = 'NOVO CADASTRO';
      const user = window.Auth.getUser();
      if (user) {
        document.getElementById('c-onb-nome').value = user.nome || '';
        document.getElementById('c-onb-tel').value = user.telemovel || '';
      }
    }
  }

  document.addEventListener('DOMContentLoaded', () => {
    if (!window.Auth.requireAuth({
      allowedRoles: ['ESTAFETA', 'ADMIN', 'OPERACOES'],
      reason: 'Autentique-se como Estafeta para aceder ao onboarding.',
    })) return;
    loadExisting();

    document.getElementById('courier-onboarding-form').onsubmit = async (e) => {
      e.preventDefault();
      const btn = document.getElementById('btn-courier-onb-submit');
      btn.disabled = true;
      btn.textContent = 'A submeter...';
      try {
        await window.API.post('/api/v1/logistics/couriers/onboarding/', {
          nome: document.getElementById('c-onb-nome').value.trim(),
          telemovel: document.getElementById('c-onb-tel').value.trim(),
          tipo_veiculo: document.getElementById('c-onb-veiculo').value,
          marca_modelo_veiculo: document.getElementById('c-onb-modelo').value.trim(),
          matricula_veiculo: document.getElementById('c-onb-matricula').value.trim(),
          carta_conducao: document.getElementById('c-onb-carta').value.trim(),
          nif: document.getElementById('c-onb-nif').value.trim(),
          banco_nome: document.getElementById('c-onb-banco').value.trim(),
          numero_conta: document.getElementById('c-onb-conta').value.trim(),
          iban: document.getElementById('c-onb-iban').value.trim(),
        });
        window.UI.toast('Onboarding submetido com sucesso!', 'success');
        setTimeout(() => { window.location.href = '/estafeta/radar/'; }, 700);
      } catch (err) {
        window.UI.toast(err.message, 'error');
        btn.disabled = false;
        btn.textContent = '✓ Submeter Cadastro de Estafeta';
      }
    };
  });
})();
