// Estatísticas de download (painel ADM): "instalação confirmada" = o app instalado abriu pela
// 1ª vez neste aparelho. Download sozinho nunca conta como instalação.
//
// - APK (Capacitor): 1ª abertura do app nativo.
// - PWA: evento `appinstalled` (Chrome/Edge) ou 1ª abertura na tela de início (iPhone não tem o evento).
//
// O app já instalado antes desta versão não pode contar como instalação nova: se o armazenamento
// já tinha dados quando o app abriu, só marca como registrado. A marca fica também num cookie,
// porque o logout apaga o localStorage inteiro (AppContext.clear) e isso viraria instalação falsa.
// Nada aqui bloqueia o app: qualquer erro é ignorado.

const CHAVE = 'bm_instalacao'
const ENDPOINT = '/api/v1/estatisticas-download/evento'

// Lido no carregamento do módulo (antes do resto do app gravar qualquer coisa).
const armazenamentoJaTinhaDados = (() => {
  try {
    return window.localStorage.length > 0
  } catch (_error) {
    return true
  }
})()

const lerMarca = () => {
  try {
    const cookie = document.cookie.split('; ').find((c) => c.startsWith(`${CHAVE}=`))
    if (cookie) return cookie.split('=')[1]
    return window.localStorage.getItem(CHAVE)
  } catch (_error) {
    return null
  }
}

const gravarMarca = (valor) => {
  try {
    document.cookie = `${CHAVE}=${valor}; max-age=315360000; path=/; SameSite=Lax`
  } catch (_error) { /* ignore */ }
  try {
    window.localStorage.setItem(CHAVE, valor)
  } catch (_error) { /* ignore */ }
}

const novoId = () => {
  try {
    if (window.crypto?.randomUUID) return window.crypto.randomUUID()
  } catch (_error) { /* ignore */ }
  return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`
}

const enviar = async (apiBase, meio) => {
  gravarMarca('pendente') // se cair a rede, tenta de novo na próxima abertura
  try {
    const res = await fetch(`${apiBase}${ENDPOINT}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ tipo: 'instalacao_confirmada', visitante: novoIdDoAparelho(), meio }),
      keepalive: true,
    })
    if (res.ok) gravarMarca('ok')
  } catch (_error) { /* fica pendente */ }
}

// O mesmo id em todas as tentativas do aparelho: o servidor conta só 1 vez.
let idAparelho = null
const novoIdDoAparelho = () => {
  if (idAparelho) return idAparelho
  try {
    idAparelho = window.localStorage.getItem('bm_id_instalacao')
    if (!idAparelho) {
      idAparelho = novoId()
      window.localStorage.setItem('bm_id_instalacao', idAparelho)
    }
  } catch (_error) {
    idAparelho = idAparelho || novoId()
  }
  return idAparelho
}

export function iniciarRegistroInstalacao({ isNativeApp, apiBase = '' }) {
  try {
    const marca = lerMarca()
    if (marca === 'ok') return

    const ehAppInstalado = isNativeApp
      || window.navigator.standalone === true
      || window.matchMedia?.('(display-mode: standalone)').matches

    if (ehAppInstalado) {
      if (marca === 'pendente' || !armazenamentoJaTinhaDados) {
        enviar(apiBase, isNativeApp ? 'apk' : 'pwa')
      } else {
        gravarMarca('ok') // já estava instalado antes deste registro existir
      }
      return
    }

    // Navegador comum: só conta se a pessoa instalar o PWA agora.
    window.addEventListener('appinstalled', () => {
      if (lerMarca() !== 'ok') enviar(apiBase, 'pwa')
    })
  } catch (_error) { /* estatística é opcional */ }
}
