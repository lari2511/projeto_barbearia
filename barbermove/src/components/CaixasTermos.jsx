import React, { useState } from 'react'
import { FileText, ShieldCheck } from 'lucide-react'
import DocumentoLegal from './DocumentoLegal'

// Área de aceite: um link por documento (texto completo em tela própria) + UMA caixa de seleção
// que confirma todos os documentos listados. Começa desmarcada; abrir um documento não marca nada.
// confirmados: { [codigo]: true } (a caixa única marca/desmarca todos os códigos juntos;
// o servidor registra um aceite por documento, com a versão de cada um).

export const todosConfirmados = (documentos, confirmados) =>
  documentos.length > 0 && documentos.every((doc) => confirmados[doc.codigo] === true)

const rotuloLink = (doc) => (doc.tipo === 'politica_privacidade' ? 'Ler Política de Privacidade' : 'Ler Termos de Uso')

export default function CaixasTermos({ API_URL, documentos, confirmados, onChange, desabilitado = false }) {
  const [aberto, setAberto] = useState(null)
  const marcado = todosConfirmados(documentos, confirmados)
  const confirmacao = documentos[0]?.confirmacao || 'Li e aceito os Termos de Uso e estou ciente da Política de Privacidade.'

  return (
    <div className="space-y-2 rounded-xl border border-zinc-800 bg-black/30 p-3">
      <p className="text-xs text-zinc-300">
        Li e aceito os Termos de Uso e declaro estar ciente da Política de Privacidade do BarberMove.
      </p>
      <div className="flex flex-col gap-1.5">
        {documentos.map((doc) => {
          const Icone = doc.tipo === 'politica_privacidade' ? ShieldCheck : FileText
          return (
            <button
              key={doc.codigo}
              type="button"
              onClick={() => setAberto(doc)}
              className="flex items-center gap-2 text-left text-xs font-semibold text-orange-300 underline underline-offset-2 hover:text-orange-200"
            >
              <Icone size={14} className="shrink-0 text-orange-400" />
              <span>{rotuloLink(doc)}</span>
              <span className="text-[10px] font-normal text-zinc-500 no-underline">v{doc.versao}</span>
            </button>
          )
        })}
      </div>
      <label className="flex cursor-pointer items-start gap-2 pt-1 text-xs text-zinc-200">
        <input
          type="checkbox"
          data-testid="aceite-termos"
          checked={marcado}
          disabled={desabilitado}
          onChange={(event) => documentos.forEach((doc) => onChange(doc.codigo, event.target.checked))}
          className="mt-0.5 h-4 w-4 shrink-0 accent-orange-500"
        />
        <span>{confirmacao}</span>
      </label>

      {aberto && (
        <DocumentoLegal API_URL={API_URL} codigo={aberto.codigo} versao={aberto.versao} onFechar={() => setAberto(null)} />
      )}
    </div>
  )
}
