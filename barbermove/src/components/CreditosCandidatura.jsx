import { useCallback, useEffect, useState } from 'react';
import { obterCreditosCandidatura } from '../utils/cobrancasPix';
import { formatarDataHoraSP } from '../utils/dataHora';

// Créditos de candidatura a vaga de diária (R$ 3,00 cada). Só leitura: o saldo é calculado e
// alterado apenas no backend (Pix confirmado, escolha do proprietário, cancelamento).

const brl = (v) => `R$ ${Math.abs(Number(v || 0)).toFixed(2).replace('.', ',')}`;

const ROTULOS = {
  PIX_CONFIRMADO: 'Pix confirmado',
  CREDITO_GERADO: 'Crédito gerado',
  CREDITO_VINCULADO: 'Vinculado à candidatura',
  CREDITO_LIBERADO: 'Crédito liberado',
  CREDITO_CONSUMIDO: 'Crédito usado',
  CREDITO_DEVOLVIDO: 'Crédito devolvido',
};

export default function CreditosCandidatura({ API_URL, token, versao = 0 }) {
  const [dados, setDados] = useState(null);
  const [aberto, setAberto] = useState(false);

  const carregar = useCallback(async () => {
    if (!token) return;
    try {
      setDados(await obterCreditosCandidatura(API_URL, token));
    } catch (_) {
      // Sem créditos ou API antiga: o card simplesmente não aparece.
    }
  }, [API_URL, token]);

  useEffect(() => {
    carregar();
  }, [carregar, versao]);

  if (!dados || (!dados.saldo && !(dados.movimentos || []).length)) return null;

  return (
    <div data-testid="creditos-candidatura" className="rounded-xl border border-sky-500/30 bg-sky-500/10 p-3 space-y-2">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="text-[11px] font-bold text-sky-300 uppercase tracking-wide">Meus créditos de candidatura</p>
          <p className="text-lg font-black text-white">{brl(dados.saldo)}</p>
          <p className="text-[11px] text-zinc-300">
            {brl(dados.livre)} livre para nova candidatura · {brl(dados.vinculado)} em candidaturas aguardando o proprietário
          </p>
        </div>
        <button
          type="button"
          onClick={() => setAberto((v) => !v)}
          className="shrink-0 rounded-lg border border-sky-400/40 px-2 py-1 text-[11px] font-semibold text-sky-200"
        >
          {aberto ? 'Fechar' : 'Histórico'}
        </button>
      </div>
      <p className="text-[11px] leading-relaxed text-zinc-400">
        Com crédito no saldo você se candidata a quantas vagas quiser, sem pagar de novo. O crédito é usado
        quando você confirma uma diária; se o proprietário cancelar depois disso, o valor volta para o seu saldo.
      </p>
      {aberto && (
        <ul className="space-y-1.5 border-t border-sky-500/20 pt-2">
          {(dados.movimentos || []).map((m) => (
            <li key={m.id} className="flex items-start justify-between gap-3 text-[11px]">
              <div className="min-w-0">
                <p className="font-semibold text-zinc-100">{ROTULOS[m.tipo] || m.tipo}{m.vaga_id ? ` · vaga #${m.vaga_id}` : ''}</p>
                <p className="text-zinc-400 break-words">{m.descricao}</p>
                <p className="text-zinc-500">{formatarDataHoraSP(m.criado_em)}</p>
              </div>
              {m.valor !== 0 && (
                <span className={`shrink-0 font-bold ${m.valor > 0 ? 'text-emerald-300' : 'text-red-300'}`}>
                  {m.valor > 0 ? '+' : '−'}{brl(m.valor)}
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
