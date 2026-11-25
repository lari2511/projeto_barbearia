/* global __VERSAO_APP__, __VERSAO_IMPORTANTE__ */
import { useCallback, useEffect, useRef, useState } from 'react';
import { RefreshCw } from 'lucide-react';

// Atualização do app sem precisar fechar e abrir de novo. O APK carrega o site do servidor,
// então publicar o front já é a atualização; aqui só se descobre que ela existe.
// - versao-app.json (gerado no build, servido sem cache) diz a versão publicada.
// - versao_importante maior que a deste bundle -> aviso "ATUALIZAR AGORA".
// - só a versão mudou (mudança pequena) -> aplica sozinho quando o app volta do segundo plano.
// Sessão e dados ficam como estão: o login está no armazenamento do aparelho.

const VERSAO_APP = typeof __VERSAO_APP__ !== 'undefined' ? __VERSAO_APP__ : null;
const VERSAO_IMPORTANTE = typeof __VERSAO_IMPORTANTE__ !== 'undefined' ? Number(__VERSAO_IMPORTANTE__) : 0;
const INTERVALO_MS = 30 * 1000;
const SEGUNDO_PLANO_MIN_MS = 60 * 1000; // atualização pequena só depois de 1 min fora do app
const CHAVE_TENTATIVA = 'bm_atualizacao_silenciosa';

// Navegação normal para a raiz (o main.jsx bloqueia location.reload() no app nativo).
const abrirVersaoNova = (versao) => {
  window.location.replace(`${window.location.origin}/?v=${encodeURIComponent(versao || Date.now())}`);
};

export default function AvisoAtualizacao() {
  const [importante, setImportante] = useState(null); // versão publicada que pede o aviso
  const [atualizando, setAtualizando] = useState(false);
  const pequena = useRef(null); // versão pequena pendente
  const saiuEm = useRef(null);

  const verificar = useCallback(async () => {
    if (import.meta.env.DEV || !VERSAO_APP) return;
    try {
      const res = await fetch(`${window.location.origin}/versao-app.json?t=${Date.now()}`, { cache: 'no-store' });
      if (!res.ok) return;
      const dados = await res.json();
      if (!dados?.versao || dados.versao === VERSAO_APP) return;
      if (Number(dados.versao_importante) > VERSAO_IMPORTANTE) setImportante(dados.versao);
      else pequena.current = dados.versao;
    } catch (_) {
      // Sem rede: tenta de novo no próximo ciclo.
    }
  }, []);

  useEffect(() => {
    // Abriu pela atualização: tira o ?v= da barra de endereço (só estético).
    try {
      const url = new URL(window.location.href);
      if (url.searchParams.has('v')) {
        url.searchParams.delete('v');
        window.history.replaceState(window.history.state, '', url.pathname + url.search + url.hash);
      }
    } catch (_) { /* ignore */ }
    verificar();
    const intervalo = window.setInterval(() => {
      if (document.visibilityState === 'visible') verificar();
    }, INTERVALO_MS);

    const aoMudarVisibilidade = () => {
      if (document.visibilityState === 'hidden') {
        saiuEm.current = Date.now();
        return;
      }
      const ficouFora = saiuEm.current && Date.now() - saiuEm.current >= SEGUNDO_PLANO_MIN_MS;
      saiuEm.current = null;
      // Mudança pequena: aplica sem aviso ao voltar (uma tentativa por versão, sem laço).
      const versao = pequena.current;
      if (ficouFora && versao && sessionStorage.getItem(CHAVE_TENTATIVA) !== versao) {
        sessionStorage.setItem(CHAVE_TENTATIVA, versao);
        abrirVersaoNova(versao);
        return;
      }
      verificar();
    };
    document.addEventListener('visibilitychange', aoMudarVisibilidade);
    window.addEventListener('online', verificar);
    return () => {
      window.clearInterval(intervalo);
      document.removeEventListener('visibilitychange', aoMudarVisibilidade);
      window.removeEventListener('online', verificar);
    };
  }, [verificar]);

  if (!importante) return null;

  return (
    <div
      data-testid="aviso-atualizacao"
      role="status"
      className="fixed inset-x-0 z-[70] flex justify-center px-3"
      style={{ top: 'calc(env(safe-area-inset-top, 0px) + 10px)' }}
    >
      <div className="flex w-full max-w-[400px] items-center justify-between gap-3 rounded-2xl border border-orange-500/50 bg-zinc-950/95 px-3 py-2.5 shadow-2xl">
        <p className="text-xs font-bold text-white">Nova atualização disponível!</p>
        <button
          type="button"
          onClick={() => { setAtualizando(true); abrirVersaoNova(importante); }}
          disabled={atualizando}
          className="shrink-0 inline-flex items-center gap-1.5 rounded-xl bg-orange-500 px-3 py-2 text-[11px] font-black text-white hover:bg-orange-600 disabled:opacity-70"
        >
          <RefreshCw size={13} className={atualizando ? 'animate-spin' : ''} />
          ATUALIZAR AGORA
        </button>
      </div>
    </div>
  );
}
