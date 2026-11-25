import { createPortal } from 'react-dom';

// Janela de confirmação para celular (Recusar vaga, Desistir da diária, Cancelar seleção).
// Portal no <body> e acima da barra de navegação inferior (z-50 nos painéis): abre no alto da
// tela, respeita a área segura e limita a altura à tela visível. O conteúdo rola por dentro;
// título e botões (rodape) ficam sempre à vista.
export default function JanelaConfirmacao({ titulo, children, rodape, testId, idConteudo }) {
  const idTitulo = `${testId || 'janela'}-titulo`;
  return createPortal(
    <div
      className="fixed inset-0 z-[2400] flex items-start justify-center bg-black/70 px-4"
      style={{
        paddingTop: 'calc(env(safe-area-inset-top, 0px) + 24px)',
        paddingBottom: 'calc(env(safe-area-inset-bottom, 0px) + 16px)',
      }}
      role="dialog"
      aria-modal="true"
      aria-labelledby={idTitulo}
      data-testid={testId}
    >
      <div className="flex w-full max-w-sm max-h-full flex-col overflow-hidden rounded-2xl border border-zinc-700 bg-zinc-900 shadow-2xl">
        <p id={idTitulo} className="shrink-0 px-4 pt-4 pb-2 text-sm font-black text-white">{titulo}</p>
        <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-4 pb-3 space-y-3" data-testid={idConteudo}>
          {children}
        </div>
        <div className="shrink-0 flex gap-2 border-t border-zinc-800 px-4 py-3">
          {rodape}
        </div>
      </div>
    </div>,
    document.body,
  );
}

