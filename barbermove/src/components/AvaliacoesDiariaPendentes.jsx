import { useCallback, useEffect, useState } from 'react';
import { Star } from 'lucide-react';
import AvaliacaoModal from './AvaliacaoModal';

// Avaliações liberadas na CONFIRMAÇÃO FINAL da diária (backend: /api/v1/avaliacoes/pendentes-diaria).
// Freelancer -> AVALIAR BARBEARIA; proprietário -> AVALIAR FREELANCER. Usa os mesmos endpoints e
// o mesmo modal das demais avaliações; vaga_id liga a avaliação à diária (1 de cada lado).
const INTERVALO_MS = 15000;

function dataBR(iso) {
  if (!iso) return '';
  const [a, m, d] = String(iso).slice(0, 10).split('-');
  return `${d}/${m}/${a}`;
}

export default function AvaliacoesDiariaPendentes({ API_URL, token, notify, onAvaliada, onPendentes }) {
  const [pendentes, setPendentes] = useState([]);
  const [alvo, setAlvo] = useState(null);

  const carregar = useCallback(async () => {
    if (!token) return;
    try {
      const res = await fetch(`${API_URL}/api/v1/avaliacoes/pendentes-diaria`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) return;
      const data = await res.json().catch(() => []);
      const lista = Array.isArray(data) ? data : [];
      setPendentes(lista);
      onPendentes?.(lista);
    } catch (_e) {
      // tenta de novo no próximo ciclo
    }
  }, [API_URL, token, onPendentes]);

  useEffect(() => {
    carregar();
    const id = setInterval(carregar, INTERVALO_MS);
    return () => clearInterval(id);
  }, [carregar]);

  const enviar = useCallback(async ({ nota, comentario }) => {
    if (!alvo) return false;
    const url = alvo.alvo === 'barbearia'
      ? `${API_URL}/api/v1/avaliacoes/barbearia/${alvo.barbearia_id}`
      : `${API_URL}/api/v1/avaliacoes/freelancer/${alvo.freelancer_id}`;
    try {
      const res = await fetch(url, {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
        body: JSON.stringify({ vaga_id: alvo.vaga_id, nota, comentario: comentario || null }),
      });
      if (!res.ok) {
        const erro = await res.json().catch(() => ({}));
        notify?.(erro.detail || 'Não foi possível enviar a avaliação', 'error');
        carregar();
        return false;
      }
      notify?.('Avaliação enviada. Obrigado!', 'success');
      setPendentes((lista) => lista.filter((p) => p.vaga_id !== alvo.vaga_id));
      onAvaliada?.(alvo);
      setAlvo(null);
      return true;
    } catch (_e) {
      notify?.('Erro de conexão ao enviar a avaliação', 'error');
      return false;
    }
  }, [alvo, API_URL, token, notify, carregar, onAvaliada]);

  if (!pendentes.length && !alvo) return null;

  return (
    <>
      <div data-testid="avaliacoes-diaria-pendentes" className="space-y-2">
        {pendentes.map((p) => {
          const deBarbearia = p.alvo === 'barbearia';
          const nome = deBarbearia ? (p.barbearia_nome || 'Barbearia') : (p.freelancer_nome || 'Freelancer');
          return (
            <div key={p.vaga_id} className="rounded-2xl border border-amber-500/40 bg-amber-500/10 p-3 flex items-center justify-between gap-3">
              <div className="min-w-0">
                <p className="text-[11px] font-bold uppercase tracking-wide text-amber-300">Diária confirmada{p.dia_diaria ? ` · ${dataBR(p.dia_diaria)}` : ''}</p>
                <p className="text-sm font-bold text-white truncate">{nome}</p>
              </div>
              <button
                type="button"
                onClick={() => setAlvo(p)}
                className="shrink-0 inline-flex items-center gap-1 rounded-xl bg-amber-400 px-3 py-2 text-xs font-black text-black"
              >
                <Star size={12} /> {deBarbearia ? 'AVALIAR BARBEARIA' : 'AVALIAR FREELANCER'}
              </button>
            </div>
          );
        })}
      </div>

      {alvo && (
        <AvaliacaoModal
          isOpen
          titulo={alvo.alvo === 'barbearia' ? 'Avaliar Barbearia' : 'Avaliar freelancer'}
          subtitulo={alvo.alvo === 'barbearia' ? 'Como foi trabalhar nesta barbearia?' : 'Como foi a diária com este profissional?'}
          nomeAlvo={alvo.alvo === 'barbearia' ? (alvo.barbearia_nome || 'Barbearia') : (alvo.freelancer_nome || 'Freelancer')}
          textoBotao="Enviar avaliação"
          onClose={() => setAlvo(null)}
          onSubmit={enviar}
        />
      )}
    </>
  );
}
