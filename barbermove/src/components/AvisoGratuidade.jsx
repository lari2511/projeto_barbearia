import { useCallback, useEffect, useState } from 'react';
import { obterGratuidadeCandidatura } from '../utils/cobrancasPix';

// Aviso dos 30 dias grátis de candidatura no Home do FREELANCER. Nenhuma conta de data aqui:
// prazo, dias restantes e data de encerramento vêm do backend (cálculo oficial, horário de SP).

const INTERVALO_ATUALIZACAO_MS = 10 * 60 * 1000;

const brl = (v) => `R$ ${Number(v || 0).toFixed(2).replace('.', ',')}`;

export default function AvisoGratuidade({ API_URL, token }) {
  const [dados, setDados] = useState(null);

  const carregar = useCallback(async () => {
    if (!token) return;
    try {
      setDados(await obterGratuidadeCandidatura(API_URL, token));
    } catch (_) {
      // Sem resposta: o aviso não aparece (nunca inventa um prazo no aparelho).
    }
  }, [API_URL, token]);

  useEffect(() => {
    carregar();
    const intervalo = window.setInterval(carregar, INTERVALO_ATUALIZACAO_MS);
    return () => window.clearInterval(intervalo);
  }, [carregar]);

  if (!dados) return null;

  if (!dados.em_gratuidade) {
    return (
      <div data-testid="aviso-gratuidade-encerrada" className="rounded-xl border border-zinc-700 bg-zinc-900/80 p-3">
        <p className="text-xs font-bold text-zinc-200">Seu período gratuito foi encerrado</p>
        <p className="mt-0.5 text-[11px] leading-relaxed text-zinc-400">
          {dados.fim_gratuidade_texto ? `Os seus ${dados.dias_gratuitos} dias grátis terminaram em ${dados.fim_gratuidade_texto}. ` : ''}
          A taxa de candidatura de {brl(dados.valor_taxa)} passou a valer, conforme as regras do BarberMove.
        </p>
      </div>
    );
  }

  const restam = dados.dias_restantes;
  let contagem = null;
  if (dados.ultimos_dias) {
    contagem = restam <= 1
      ? `Último dia! Seu benefício termina em ${dados.fim_gratuidade_texto}.`
      : `Faltam ${restam} dias: seu benefício termina em ${dados.fim_gratuidade_texto}.`;
  }

  return (
    <div data-testid="aviso-gratuidade" className="rounded-2xl border border-orange-500/40 bg-gradient-to-br from-orange-500/15 to-emerald-500/10 p-4 space-y-1.5">
      <p className="text-sm font-black text-white">Seu primeiro mês é por nossa conta! 🎁</p>
      <p className="text-xs leading-relaxed text-zinc-200">
        Você tem {dados.dias_gratuitos} dias para aproveitar o BarberMove, visualizar oportunidades e se candidatar às vagas sem pagar a taxa de candidatura.
      </p>
      {contagem && (
        <p data-testid="aviso-gratuidade-prazo" className="rounded-lg bg-amber-400/15 px-2 py-1 text-xs font-bold text-amber-200">
          {contagem}
        </p>
      )}
      <p className="text-xs font-bold text-emerald-300">Aproveite suas oportunidades!</p>
    </div>
  );
}
