import React, { useEffect, useState } from 'react'
import { CheckCircle2, KeyRound } from 'lucide-react'

// Confirmação do e-mail por código de 6 dígitos (cadastro de proprietário e freelancer).
// O servidor gera, envia, confere e devolve o comprovante; o cadastro só passa com ele.
// onVerificado(comprovante | null): avisa o cadastro (null quando o e-mail mudou).

const lerResposta = async (res) => {
  const dados = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(typeof dados?.detail === 'string' ? dados.detail : 'Não foi possível concluir agora.')
  return dados
}

const EMAIL_REGEX = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

export default function VerificacaoEmailCodigo({ API_URL, email, onVerificado }) {
  const emailLimpo = String(email || '').trim().toLowerCase()
  const [enviadoPara, setEnviadoPara] = useState('')
  const [verificadoPara, setVerificadoPara] = useState('')
  const [codigo, setCodigo] = useState('')
  const [ocupado, setOcupado] = useState(false)
  const [erro, setErro] = useState('')
  const [podeReenviarEm, setPodeReenviarEm] = useState(0)
  const [agora, setAgora] = useState(() => Date.now())

  // Trocou o e-mail: precisa confirmar de novo.
  useEffect(() => {
    if (verificadoPara && verificadoPara !== emailLimpo) {
      setVerificadoPara('')
      onVerificado?.(null)
    }
    if (enviadoPara && enviadoPara !== emailLimpo) {
      setEnviadoPara('')
      setCodigo('')
      setErro('')
    }
  }, [emailLimpo, verificadoPara, enviadoPara, onVerificado])

  useEffect(() => {
    if (podeReenviarEm <= Date.now()) return undefined
    const t = window.setInterval(() => setAgora(Date.now()), 1000)
    return () => window.clearInterval(t)
  }, [podeReenviarEm])

  const segundosParaReenviar = Math.max(0, Math.ceil((podeReenviarEm - agora) / 1000))
  const verificado = Boolean(verificadoPara) && verificadoPara === emailLimpo
  const enviado = Boolean(enviadoPara) && enviadoPara === emailLimpo

  const enviarCodigo = async () => {
    if (!EMAIL_REGEX.test(emailLimpo)) {
      setErro('Informe um e-mail válido.')
      return
    }
    setOcupado(true)
    setErro('')
    try {
      const dados = await lerResposta(await fetch(`${API_URL}/api/v1/cadastro/email/enviar-codigo`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: emailLimpo }),
      }))
      setEnviadoPara(emailLimpo)
      setCodigo('')
      const agoraMs = Date.now()
      setAgora(agoraMs)
      setPodeReenviarEm(agoraMs + (dados.reenvio_segundos || 60) * 1000)
    } catch (err) {
      setErro(err.message)
    } finally {
      setOcupado(false)
    }
  }

  const confirmarCodigo = async (valor) => {
    if (valor.length !== 6 || ocupado) return
    setOcupado(true)
    setErro('')
    try {
      const dados = await lerResposta(await fetch(`${API_URL}/api/v1/cadastro/email/verificar-codigo`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: emailLimpo, codigo: valor }),
      }))
      setVerificadoPara(emailLimpo)
      onVerificado?.(dados.verificacao_email)
    } catch (err) {
      setErro(err.message)
    } finally {
      setOcupado(false)
    }
  }

  const aoDigitar = (event) => {
    const valor = event.target.value.replace(/\D/g, '').slice(0, 6)
    setCodigo(valor)
    if (valor.length === 6) confirmarCodigo(valor) // confere sozinho ao completar os 6 dígitos
  }

  if (verificado) {
    return (
      <p data-testid="email-verificado" className="-mt-1 mb-3 flex items-center gap-1.5 text-xs font-bold text-emerald-400">
        <CheckCircle2 size={14} /> E-mail confirmado
      </p>
    )
  }

  return (
    <div data-testid="verificacao-email" className="-mt-1 mb-3 rounded-xl border border-zinc-800 bg-black/30 p-3 space-y-2">
      {!enviado ? (
        <>
          <p className="text-xs text-zinc-400">Confirme seu e-mail: vamos enviar um código de 6 dígitos.</p>
          <button
            type="button"
            onClick={enviarCodigo}
            disabled={ocupado || !EMAIL_REGEX.test(emailLimpo)}
            className="w-full rounded-lg bg-orange-500 px-3 py-2.5 text-xs font-black text-white hover:bg-orange-600 disabled:opacity-50"
          >
            {ocupado ? 'Enviando...' : 'Enviar código'}
          </button>
        </>
      ) : (
        <>
          <p className="text-xs text-zinc-300">
            Enviamos um código para <b className="text-white">{emailLimpo}</b>. Ele vale por 10 minutos.
          </p>
          <div className="flex items-center gap-2 rounded-lg border border-zinc-700 bg-black/40 px-3">
            <KeyRound size={16} className="shrink-0 text-orange-400" />
            <input
              data-testid="campo-codigo-email"
              inputMode="numeric"
              autoComplete="one-time-code"
              maxLength={6}
              value={codigo}
              onChange={aoDigitar}
              placeholder="000000"
              disabled={ocupado}
              className="w-full bg-transparent py-2.5 text-lg font-black tracking-[0.4em] text-white outline-none placeholder:text-zinc-600"
            />
          </div>
          <div className="flex items-center justify-between gap-2">
            <button
              type="button"
              onClick={() => confirmarCodigo(codigo)}
              disabled={ocupado || codigo.length !== 6}
              className="rounded-lg bg-emerald-600 px-3 py-2 text-xs font-black text-white hover:bg-emerald-500 disabled:opacity-50"
            >
              {ocupado ? 'Conferindo...' : 'Confirmar'}
            </button>
            <button
              type="button"
              onClick={enviarCodigo}
              disabled={ocupado || segundosParaReenviar > 0}
              className="text-xs font-bold text-orange-300 disabled:text-zinc-500"
            >
              {segundosParaReenviar > 0 ? `Reenviar código (${segundosParaReenviar}s)` : 'Reenviar código'}
            </button>
          </div>
        </>
      )}
      {erro && <p className="text-xs font-semibold text-red-400">{erro}</p>}
    </div>
  )
}
