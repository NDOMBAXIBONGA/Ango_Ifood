/**
 * Carteira do Estafeta: Saldo, Gráfico Semanal RN-151, Antecipação RN-146 e Extrato RN-090
 */
(() => {
  let walletData = null;

  async function loadWallet() {
    if (!window.Auth.isAuthenticated()) return;
    try {
      const data = await window.API.get('/api/v1/logistics/couriers/wallet/');
      walletData = data;
      renderWallet();
    } catch (err) {
      window.UI.toast(err.message, 'error');
    }
  }

  function renderWallet() {
    if (!walletData) return;
    document.getElementById('wal-available').textContent = window.UI.formatKwanza(walletData.saldo_disponivel_centimos || 0);
    document.getElementById('wal-today').textContent = window.UI.formatKwanza(walletData.ganhos_hoje_centimos || 0);
    document.getElementById('wal-pending').textContent = window.UI.formatKwanza(walletData.saldo_pendente_centimos || 0);
    document.getElementById('wal-month').textContent = window.UI.formatKwanza(walletData.repasses_acumulados_mes_centimos || 0);
    document.getElementById('wal-next-payout').textContent = `Próx. repasse: ${walletData.proximo_repasse_data || 'Semanal'}`;
    document.getElementById('wal-bank-info').textContent = `${walletData.banco_nome || 'Banco'} • ${walletData.iban || 'IBAN não configurado'}`;

    renderChart();
    renderHistory();
    updateFeePreview();
  }

  function renderChart() {
    const chartEl = document.getElementById('wal-weekly-chart');
    if (!chartEl) return;
    const days = Array.isArray(walletData.produtividade_semanal) ? walletData.produtividade_semanal : [];
    if (!days.length) {
      chartEl.innerHTML = '<div class="text-xs text-muted">Sem dados semanais ainda.</div>';
      return;
    }
    const maxVal = Math.max(100, ...days.map((d) => Number(d.ganhos_centimos || 0)));
    chartEl.innerHTML = days.map((d) => {
      const val = Number(d.ganhos_centimos || 0);
      const pct = Math.max(6, Math.round((val / maxVal) * 100));
      return `
        <div class="weekly-bar-col" title="${window.UI.escapeHtml(d.dia_semana)}: ${window.UI.formatKwanza(val)} (${d.entregas_concluidas || 0} entregas)">
          <span class="text-xs text-muted">${d.entregas_concluidas || 0}</span>
          <div class="weekly-bar ${d.is_melhor_dia ? 'best' : ''}" style="height:${pct}%;"></div>
          <span class="text-xs font-bold ${d.is_hoje ? 'text-primary' : 'text-muted'}">${window.UI.escapeHtml(String(d.dia_semana || '').slice(0, 3))}</span>
        </div>
      `;
    }).join('');
  }

  function renderHistory() {
    const host = document.getElementById('wal-history-list');
    if (!host) return;
    const hist = Array.isArray(walletData.historico) ? walletData.historico : [];
    if (!hist.length) {
      host.innerHTML = '<div class="text-sm text-muted">Sem movimentações registadas.</div>';
      return;
    }
    host.innerHTML = hist.map((item) => {
      const titulo = item.numero_pedido
        ? `#${item.numero_pedido} • ${item.loja_nome || 'Restaurante Parceiro'}`
        : (item.descricao || item.tipo || 'Corrida');
      const bonus = Number(item.bonus_espera_centimos || 0);
      const gorjeta = Number(item.gorjeta_centimos || 0);
      const detalhes = [
        item.cliente_nome ? `👤 ${item.cliente_nome}` : '',
        item.distancia_km != null ? `📏 ${item.distancia_km} km` : '',
        item.valor_fixo_base_centimos != null ? `Base ${window.UI.formatKwanza(item.valor_fixo_base_centimos)}` : '',
        Number(item.adicional_distancia_centimos || 0) > 0 ? `+Dist ${window.UI.formatKwanza(item.adicional_distancia_centimos)}` : '',
        bonus > 0 ? `+Espera ${window.UI.formatKwanza(bonus)}` : '',
        gorjeta > 0 ? `+Gorjeta ${window.UI.formatKwanza(gorjeta)}` : '',
      ].filter(Boolean).join(' • ');
      const estado = item.estado || '';
      const badgeCls = estado === 'FALHOU' ? 'badge-warning' : 'badge-success';

      return `
        <div class="card flex justify-between items-center gap-2" style="padding:12px 14px;flex-wrap:wrap;">
          <div>
            <div class="flex items-center gap-2">
              <div class="font-bold text-sm">${window.UI.escapeHtml(titulo)}</div>
              ${estado ? `<span class="badge ${badgeCls}">${window.UI.escapeHtml(estado)}</span>` : ''}
            </div>
            ${detalhes ? `<div class="text-xs text-muted mt-1">${window.UI.escapeHtml(detalhes)}</div>` : ''}
            <div class="text-xs text-muted">${window.UI.formatDateTime(item.data || item.criado_em)}</div>
          </div>
          <strong class="${Number(item.valor_centimos || 0) >= 0 ? 'text-primary' : 'text-danger'}">
            ${window.UI.formatKwanza(item.valor_centimos || 0)}
          </strong>
        </div>
      `;
    }).join('');
  }

  function updateFeePreview() {
    const el = document.getElementById('wal-fee-preview');
    if (!el || !walletData) return;
    const kz = Number(document.getElementById('wal-amount-kz')?.value || 0);
    const pct = Number(walletData.taxa_antecipacao_percentagem || 0);
    const fixedCent = Number(walletData.taxa_fixa_antecipacao_centimos || 0);
    if (kz <= 0) {
      el.textContent = `Taxa de antecipação: ${pct}% + ${window.UI.formatKwanza(fixedCent)}`;
      return;
    }
    const grossCent = Math.round(kz * 100);
    const rawFeeCent = Math.round(grossCent * (pct / 100)) + fixedCent;
    const feeCent = Math.min(Math.floor(grossCent / 2), rawFeeCent);
    const netCent = Math.max(0, grossCent - feeCent);
    el.textContent = `Taxa estimada: ${window.UI.formatKwanza(feeCent)} • Líquido a receber: ${window.UI.formatKwanza(netCent)}`;
  }

  document.addEventListener('DOMContentLoaded', () => {
    loadWallet();
    document.getElementById('wal-amount-kz').oninput = updateFeePreview;

    document.getElementById('courier-payout-form').onsubmit = async (e) => {
      e.preventDefault();
      const kz = Number(document.getElementById('wal-amount-kz').value || 0);
      if (kz <= 0) return;
      const amountCent = Math.round(kz * 100);
      const disponivelCent = Number(walletData?.saldo_disponivel_centimos || 0);
      if (amountCent > disponivelCent) {
        window.UI.toast(`O valor solicitado excede o saldo disponível (${window.UI.formatKwanza(disponivelCent)}).`, 'warning');
        return;
      }
      const btn = document.getElementById('btn-wal-payout');
      btn.disabled = true;
      try {
        await window.API.post('/api/v1/logistics/couriers/wallet/', {
          valor_centimos: amountCent,
        });
        window.UI.toast('Pedido de transferência enviado com sucesso!', 'success');
        document.getElementById('wal-amount-kz').value = '';
        loadWallet();
      } catch (err) {
        window.UI.toast(err.message, 'error');
      } finally {
        btn.disabled = false;
      }
    };
  });
})();
