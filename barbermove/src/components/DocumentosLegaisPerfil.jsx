import React, { useEffect, useState } from 'react'
import { ChevronRight, FileText } from 'lucide-react'
import DocumentoLegal from './DocumentoLegal'
import { listarDocumentos } from '../utils/termos'

// Consulta posterior dos Termos de Uso e da Política de Privacidade (perfil de cliente,
// freelancer e proprietário). Lista só o que o servidor diz estar PUBLICADO para o perfil:
// enquanto os textos forem rascunho (aguardando a advogada), o bloco não aparece.
export default function DocumentosLegaisPerfil({ API_URL, tipoUsuario }) {
  const [documentos, setDocumentos] = useState([])
  const [aberto, setAberto] = useState(null) // { codigo, versao }

  useEffect(() => {
    let ativo = true
    listarDocumentos(API_URL, tipoUsuario)
      .then((lista) => ativo && setDocumentos(Array.isArray(lista) ? lista : []))
      .catch(() => {})
    return () => { ativo = false }
  }, [API_URL, tipoUsuario])

  if (!documentos.length) return null

  return (
    <>
      <div data-testid="documentos-legais" className="rounded-2xl border border-zinc-800 bg-zinc-900/70 px-4 py-3 space-y-1">
        <p className="flex items-center gap-2 text-sm font-black text-white">
          <FileText size={18} className="text-orange-400" /> Termos e privacidade
        </p>
        {documentos.map((d) => (
          <button
            key={d.codigo}
            type="button"
            onClick={() => setAberto({ codigo: d.codigo, versao: d.versao })}
            className="flex w-full items-center justify-between gap-2 rounded-lg py-2 text-left text-xs text-zinc-300 hover:text-white"
          >
            <span>{d.titulo} <span className="text-zinc-500">(versão {d.versao})</span></span>
            <ChevronRight size={16} className="shrink-0 text-zinc-500" />
          </button>
        ))}
      </div>
      {aberto && (
        <DocumentoLegal API_URL={API_URL} codigo={aberto.codigo} versao={aberto.versao} onFechar={() => setAberto(null)} />
      )}
    </>
  )
}
