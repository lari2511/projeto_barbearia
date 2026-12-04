import React from 'react'
import './index.css'
import ClientDashboard from './components/ClientDashboard'
import BarberDashboard from './components/BarberDashboard'
import ShopDashboard from './components/ShopDashboard'
import { avisarMensagemSuporte, chatSuporteEstaAberto } from './utils/suporte'
import { avisarMensagemVaga, chatDaVagaEstaAberto } from './utils/vagas'
import Login from './components/Login'
import GateCadastroPendente from './components/GateCadastroPendente'
import GateTermos from './components/GateTermos'
import AppUpdateModal from './components/AppUpdateModal'
import AvisoAtualizacao from './components/AvisoAtualizacao'
import { Toast } from './components/Common'
import { useApp } from './contexts/AppContext.jsx'
import { getWsBaseUrl } from './utils/api'
import { handleBackButton } from './utils/backButtonStack'

let localNotificationsModulePromise = null
let appPluginModulePromise = null

const getLocalNotifications = async () => {
  if (!localNotificationsModulePromise) {
    localNotificationsModulePromise = import('@capacitor/local-notifications')
  }

  return localNotificationsModulePromise
}

const getAppPlugin = async () => {
  if (!appPluginModulePromise) {
    appPluginModulePromise = import('@capacitor/app').catch(() => null)
  }

  return appPluginModulePromise
}

const isNativeApp = typeof window !== 'undefined' && (
  window.location.protocol === 'capacitor:' ||
  window.location.protocol === 'ionic:' ||
  window.Capacitor?.isNativePlatform?.() === true
)

const ANDROID_NOTIFICATION_ICON = 'ic_stat_barbermove'
const ANDROID_NOTIFICATION_COLOR = '#0B7AA5'

const normalizeUserType = (value) => String(value || '')
  .trim()
  .toLowerCase()
  .normalize('NFD')
  .replace(/[\u0300-\u036f]/g, '')

const isAdminType = (value) => {
  const normalized = normalizeUserType(value)
  return normalized === 'admin' || normalized === 'adm' || normalized === 'administrador' || normalized.includes('admin')
}

export default function App() {
  const { token, userType, logout, notify, toast, API_URL } = useApp()
  const apiRootForApk = React.useMemo(() => {
    const rawBase = String(API_URL || '').replace(/\/$/, '')
    if (rawBase.endsWith('/api/v1')) {
      return rawBase.slice(0, -7)
    }
    return rawBase
  }, [API_URL])
  const [updateInfo, setUpdateInfo] = React.useState(null)
  const [updateDismissed, setUpdateDismissed] = React.useState(false)
  const updateInfoRef = React.useRef(null)
  const installedAppInfoRef = React.useRef({ buildNumber: null, version: null })
  const wsRef = React.useRef(null)
  const reconnectRef = React.useRef(null)
  const notifiedEventsRef = React.useRef(new Set())
  const startUpdateDownload = React.useCallback((payload) => {
    if (!payload?.downloadUrl || !payload?.signature) return

    localStorage.setItem('apk_update_baseline_signature', payload.signature)
    localStorage.removeItem('apk_update_skip_signature')
    localStorage.setItem('apk_update_last_notified_signature', payload.signature)
    window.location.href = payload.downloadUrl
    setUpdateInfo(null)
  }, [])

  React.useEffect(() => {
    if (!token || !isAdminType(userType)) return
    notify('Perfil admin foi removido deste app. Use o painel web administrativo.', 'info')
    logout()
  }, [token, userType, notify, logout])

  const notifyNativeUpdate = React.useCallback(async (updatePayload) => {
    if (!isNativeApp || !updatePayload?.signature) return

    const notificationKey = 'apk_update_last_notified_signature'
    if (localStorage.getItem(notificationKey) === updatePayload.signature) return

    try {
      const { LocalNotifications } = await getLocalNotifications()
      const permission = await LocalNotifications.checkPermissions()
      if (permission.display !== 'granted') {
        const request = await LocalNotifications.requestPermissions()
        if (request.display !== 'granted') return
      }

      await LocalNotifications.schedule({
        notifications: [
          {
            id: Math.abs(updatePayload.signature.split('').reduce((acc, char) => acc + char.charCodeAt(0), 0)) % 2147483647,
            title: 'BarberMove atualizado',
            body: 'Existe uma nova versão pronta. Toque para abrir e atualizar.',
            schedule: { at: new Date(Date.now() + 2000) },
            smallIcon: ANDROID_NOTIFICATION_ICON,
            iconColor: ANDROID_NOTIFICATION_COLOR,
            extra: {
              type: 'apk_update_available',
              downloadUrl: updatePayload.downloadUrl,
              signature: updatePayload.signature,
            },
          },
        ],
      })

      localStorage.setItem(notificationKey, updatePayload.signature)
    } catch (_error) {
      // Se a permissão ou o plugin falhar, o modal continua funcionando.
    }
  }, [])

  const loadInstalledAppInfo = React.useCallback(async () => {
    if (!isNativeApp) return null

    try {
      const module = await getAppPlugin()
      const AppPlugin = module?.App || module?.default || module
      if (!AppPlugin?.getInfo) return null

      const info = await AppPlugin.getInfo()
      const buildValue = Number(info?.build ?? info?.buildNumber ?? info?.versionCode ?? 0) || null

      const nextInfo = {
        buildNumber: buildValue,
        version: info?.version || null,
      }

      installedAppInfoRef.current = nextInfo
      return nextInfo
    } catch (_error) {
      return null
    }
  }, [])

  const buildRealtimeAlert = React.useCallback((message) => {
    const type = message?.type || message?.tipo

    switch (type) {
      case 'novo_chamado':
        return {
          title: 'Novo serviço disponível',
          body: `${message?.nome_cliente || 'Um cliente'} pediu ${message?.nome_servico || 'um serviço'}${message?.nome_barbearia ? ` em ${message.nome_barbearia}` : ''}.`,
        }
      case 'chamado_aceito':
        return {
          title: 'Serviço aceito',
          body: 'Seu serviço foi aceito e o atendimento já pode seguir.',
        }
      case 'chamado_recusado':
        return {
          title: 'Serviço recusado',
          body: 'O pedido recebeu uma recusa. Verifique outros profissionais.',
        }
      case 'chamado_em_atendimento':
        return {
          title: 'Atendimento iniciado',
          body: 'O atendimento entrou em andamento.',
        }
      case 'chamado':
      case 'agendamento':
      case 'agendamento_confirmado':
        return {
          title: 'Agendamento atualizado',
          body: message?.mensagem || 'Seu agendamento teve uma atualizacao.',
        }
      case 'agendamento_cancelado':
        return {
          title: 'Agendamento cancelado',
          body: message?.mensagem || 'Um agendamento foi cancelado.',
        }
      case 'pagamento_confirmado':
        return {
          title: 'Pagamento confirmado',
          body: message?.mensagem || 'Pagamento confirmado com sucesso.',
        }
      case 'saque_processado':
        return {
          title: 'Saque processado',
          body: message?.mensagem || 'Seu saque foi processado.',
        }
      case 'perfil_aprovado':
        return {
          title: 'Perfil aprovado',
          body: message?.mensagem || 'Seu perfil foi aprovado.',
        }
      case 'chamado_chegada_atualizada':
        return {
          title: 'Chegada atualizada',
          body: 'A confirmação de chegada foi atualizada no servidor.',
        }
      case 'tracking_update':
        return {
          title: 'Rastreamento atualizado',
          body: 'A posição do atendimento foi atualizada.',
        }
      case 'cadeira_acionada_aberta':
        return {
          title: 'Vaga relâmpago aberta',
          body: 'Uma nova vaga apareceu perto de você.',
        }
      case 'cadeira_acionada_fechada': {
        // Diária (seleção, confirmação, cancelamento, desistência): quem participa já recebe a
        // notificação certa no sino/push; aqui não vira alerta genérico para todo mundo.
        if (message?.vaga?.tipo_servico === 'vaga_diaria') return null
        const motivos = {
          cliente: 'A vaga foi reservada por um cliente.',
          barbearia_escolheu: 'A vaga foi preenchida por um freelancer.',
          barbearia: 'A barbearia cancelou a vaga.',
        }
        const body = motivos[message?.accepted_by]
        return body ? { title: 'Vaga relâmpago encerrada', body } : null
      }
      case 'suporte_mensagem':
        // Com a conversa aberta a mensagem ja aparece na tela.
        if (chatSuporteEstaAberto()) return null
        return {
          title: 'Resposta do ADM',
          body: 'Você recebeu uma resposta do ADM. Veja em Perfil > Falar com o ADM.',
        }
      case 'aviso_adm':
        // Central de Notificações do ADM: o mesmo aviso também fica no sino.
        return message?.titulo && message?.mensagem
          ? { title: String(message.titulo), body: String(message.mensagem) }
          : null
      case 'vaga_chat_mensagem':
        // Com a conversa aberta a mensagem ja aparece na tela.
        if (chatDaVagaEstaAberto(message?.vaga_id)) return null
        return {
          title: 'Nova mensagem sobre a vaga',
          body: 'Você recebeu uma mensagem no chat da vaga. Abra pela tela inicial.',
        }
      default:
        return null
    }
  }, [])

  const emitRealtimeAlert = React.useCallback(async (message) => {
    const alert = buildRealtimeAlert(message)
    if (!alert) return

    const eventKey = JSON.stringify({
      type: message?.type || message?.tipo || 'evento',
      chamado_id: message?.chamado_id,
      vaga_id: message?.vaga?.id || message?.vaga_id,
      status: message?.status,
      accepted_by: message?.accepted_by,
      mensagem_id: message?.mensagem_id,
    })

    if (notifiedEventsRef.current.has(eventKey)) return
    notifiedEventsRef.current.add(eventKey)
    if (notifiedEventsRef.current.size > 40) {
      notifiedEventsRef.current = new Set(Array.from(notifiedEventsRef.current).slice(-20))
    }

    notify(alert.body, 'info')

    if (!isNativeApp) return

    try {
      const { LocalNotifications } = await getLocalNotifications()
      const permission = await LocalNotifications.checkPermissions()
      if (permission.display !== 'granted') {
        const request = await LocalNotifications.requestPermissions()
        if (request.display !== 'granted') return
      }

      const notificationId = Math.abs(eventKey.split('').reduce((acc, char) => acc + char.charCodeAt(0), 0)) % 2147483647

      await LocalNotifications.schedule({
        notifications: [
          {
            id: notificationId,
            title: alert.title,
            body: alert.body,
            schedule: { at: new Date(Date.now() + 800) },
            smallIcon: ANDROID_NOTIFICATION_ICON,
            iconColor: ANDROID_NOTIFICATION_COLOR,
            extra: {
              eventKey,
              type: message?.type || message?.tipo,
            },
          },
        ],
      })
    } catch (_error) {
      // Se a notificação nativa falhar, o toast no app continua funcionando.
    }
  }, [buildRealtimeAlert, notify])

  const fetchUpdateInfo = React.useCallback(async () => {
    try {
      if (!apiRootForApk) return

      const installedInfo = installedAppInfoRef.current?.buildNumber ? installedAppInfoRef.current : await loadInstalledAppInfo()
      const res = await fetch(`${apiRootForApk}/apk/info`, { cache: 'no-store' })
      if (!res.ok) return

      const data = await res.json()
      if (data?.status !== 'ok') return

      const signature = data.latest_signature || `${data.latest_filename}:${data.latest_mtime_epoch}:${data.latest_size_bytes}`
      const latestVersionCode = Number(data.latest_version_code || 0) || null
      const baselineKey = 'apk_update_baseline_signature'
      const skipKey = 'apk_update_skip_signature'
      const installedBuild = Number(installedInfo?.buildNumber || 0) || null
      const buildUpdatePayload = () => ({
        signature,
        filename: data.latest_filename,
        downloadUrl: data.download_url || data.latest_url || `${apiRootForApk}/downloads/${data.latest_filename}`,
        isNative: isNativeApp,
        versionCode: latestVersionCode,
        versionName: data.latest_version_name || null,
        installedVersionCode: installedBuild,
        installedVersionName: installedInfo?.version || null,
      })

      if (installedBuild && latestVersionCode && installedBuild < latestVersionCode) {
        const nextUpdateInfo = buildUpdatePayload()

        setUpdateInfo(nextUpdateInfo)
        setUpdateDismissed(false)

        if (isNativeApp) {
          await notifyNativeUpdate(nextUpdateInfo)
        }

        return
      }

      // Ja esta na versao publicada: a assinatura muda com a data do arquivo e daria aviso falso.
      if (installedBuild && latestVersionCode) return

      // Em alguns aparelhos o plugin App.getInfo() não retorna build/versionCode.
      // Nesses casos, no app nativo, ainda exibimos o aviso usando a assinatura
      // remota (respeitando apenas o "Depois" da mesma assinatura).
      if (isNativeApp && latestVersionCode && !installedBuild) {
        if (signature !== localStorage.getItem(skipKey)) {
          const nextUpdateInfo = buildUpdatePayload()
          setUpdateInfo(nextUpdateInfo)
          setUpdateDismissed(false)
          await notifyNativeUpdate(nextUpdateInfo)
        }
        return
      }

      const baseline = localStorage.getItem(baselineKey)
      if (!baseline) {
        localStorage.setItem(baselineKey, signature)
        return
      }

      if (signature === baseline || signature === localStorage.getItem(skipKey)) {
        return
      }

      const nextUpdateInfo = buildUpdatePayload()

      setUpdateInfo(nextUpdateInfo)
      setUpdateDismissed(false)

      if (isNativeApp) {
        await notifyNativeUpdate(nextUpdateInfo)
      }
    } catch (_err) {
      // Silencioso para nao quebrar a UX caso a API esteja indisponivel.
    }
  }, [apiRootForApk, loadInstalledAppInfo, notifyNativeUpdate])

  React.useEffect(() => {
    updateInfoRef.current = updateInfo
  }, [updateInfo])

  React.useEffect(() => {
    if (!isNativeApp) return undefined

    let cleanup = null

    const attachNotificationClickHandler = async () => {
      try {
        const { LocalNotifications } = await getLocalNotifications()
        const listener = await LocalNotifications.addListener('localNotificationActionPerformed', (event) => {
          const extra = event?.notification?.extra || {}
          const activeUpdate = updateInfoRef.current

          if ((extra?.type || extra?.kind) === 'apk_update_available') {
            startUpdateDownload({
              signature: extra?.signature || activeUpdate?.signature,
              downloadUrl: extra?.downloadUrl || activeUpdate?.downloadUrl,
            })
          }
        })

        cleanup = () => {
          try {
            listener?.remove?.()
          } catch (_error) {
            // Ignora falhas de cleanup de listener.
          }
        }
      } catch (_error) {
        // Sem plugin/permissao: seguimos sem interacao via toque na notificacao.
      }
    }

    attachNotificationClickHandler()

    return () => {
      if (cleanup) cleanup()
    }
  }, [startUpdateDownload])

  React.useEffect(() => {
    if (!isNativeApp) return undefined

    let cleanup = null

    const attachBackButtonHandler = async () => {
      try {
        const module = await getAppPlugin()
        const AppPlugin = module?.App || module?.default || module
        if (!AppPlugin?.addListener) return

        const listener = await AppPlugin.addListener('backButton', () => {
          const handled = handleBackButton()
          if (!handled) {
            if (AppPlugin.minimizeApp) {
              AppPlugin.minimizeApp()
            } else if (AppPlugin.exitApp) {
              AppPlugin.exitApp()
            }
          }
        })

        cleanup = () => {
          try {
            listener?.remove?.()
          } catch (_error) {
            // Ignora falhas de cleanup de listener.
          }
        }
      } catch (_error) {
        // Sem plugin/permissao: botao fisico segue com o comportamento padrao do sistema.
      }
    }

    attachBackButtonHandler()

    return () => {
      if (cleanup) cleanup()
    }
  }, [])

  React.useEffect(() => {
    if (isNativeApp) {
      loadInstalledAppInfo()
    }

    fetchUpdateInfo()
    const intervalId = window.setInterval(fetchUpdateInfo, isNativeApp ? 6 * 60 * 1000 : 10 * 60 * 1000)

    return () => window.clearInterval(intervalId)
  }, [fetchUpdateInfo, loadInstalledAppInfo])

  React.useEffect(() => {
    if (!isNativeApp) return

    const handleFocus = () => fetchUpdateInfo()
    window.addEventListener('focus', handleFocus)

    return () => window.removeEventListener('focus', handleFocus)
  }, [fetchUpdateInfo])

  React.useEffect(() => {
    if (!token) return undefined

    const connect = () => {
      try {
        const ws = new WebSocket(getWsBaseUrl())

        ws.onopen = () => {
          ws.send(JSON.stringify({ tipo: 'auth', token }))
        }

        ws.onmessage = async (event) => {
          try {
            const payload = JSON.parse(event.data)
            if (payload?.type === 'suporte_mensagem') avisarMensagemSuporte()
            if (payload?.type === 'vaga_chat_mensagem') avisarMensagemVaga()
            await emitRealtimeAlert(payload)
          } catch (_error) {
            // Mensagem não JSON ou inválida.
          }
        }

        ws.onerror = () => {
          // Reconnect acontece no onclose.
        }

        ws.onclose = () => {
          if (reconnectRef.current) window.clearTimeout(reconnectRef.current)
          reconnectRef.current = window.setTimeout(connect, 5000)
        }

        wsRef.current = ws
      } catch (_error) {
        if (reconnectRef.current) window.clearTimeout(reconnectRef.current)
        reconnectRef.current = window.setTimeout(connect, 5000)
      }
    }

    connect()

    return () => {
      if (reconnectRef.current) {
        window.clearTimeout(reconnectRef.current)
        reconnectRef.current = null
      }
      if (wsRef.current) {
        wsRef.current.close()
        wsRef.current = null
      }
    }
  }, [token, emitRealtimeAlert])

  const handleDownloadUpdate = () => {
    startUpdateDownload(updateInfo)
  }

  const handleSkipUpdate = () => {
    if (!updateInfo?.signature) return
    localStorage.setItem('apk_update_skip_signature', updateInfo.signature)
    localStorage.setItem('apk_update_last_notified_signature', updateInfo.signature)
    setUpdateInfo(null)
  }

  const handleDismissUpdate = () => {
    setUpdateDismissed(true)
  }

  const renderDashboard = () => {
    if (userType === 'cliente') {
      return <ClientDashboard token={token} logout={logout} API_URL={API_URL} notify={notify} />
    }

    if (userType === 'barbeiro') {
      return <BarberDashboard token={token} logout={logout} API_URL={API_URL} notify={notify} />
    }

    if (userType === 'barbearia') {
      return <ShopDashboard token={token} logout={logout} notify={notify} API_URL={API_URL} />
    }

    return <Login />
  }

  return (
    <div className="min-h-screen w-full bg-[#050507] flex justify-center items-start overflow-x-hidden">
      <div className="relative w-full max-w-[430px] min-h-screen bg-[#0a0a0c] shadow-[0_8px_20px_rgba(0,0,0,0.5)] overflow-hidden">
        {toast && <Toast message={toast.message} type={toast.type} />}
        <AvisoAtualizacao />
        {updateInfo && !isNativeApp && (
          <div className="absolute inset-x-3 top-3 z-50 rounded-2xl border border-orange-400/50 bg-zinc-950/95 p-3 shadow-2xl">
            <p className="text-sm font-black text-orange-300">Atualizacao disponivel</p>
            <p className="mt-1 text-xs text-zinc-300">Existe uma nova versao do app pronta para baixar.</p>
            <div className="mt-3 flex gap-2">
              <button
                onClick={handleDownloadUpdate}
                className="flex-1 rounded-xl bg-orange-500 px-3 py-2 text-xs font-black text-white hover:bg-orange-600"
              >
                Baixar atualizacao
              </button>
              <button
                onClick={handleSkipUpdate}
                className="rounded-xl border border-zinc-700 px-3 py-2 text-xs font-semibold text-zinc-300 hover:bg-zinc-800"
              >
                Depois
              </button>
            </div>
          </div>
        )}

        <div className="relative flex flex-col w-full">
          {updateInfo && !updateDismissed && isNativeApp && (
            <AppUpdateModal
              updateInfo={updateInfo}
              onUpdateNow={handleDownloadUpdate}
              onLater={handleSkipUpdate}
              onClose={handleDismissUpdate}
            />
          )}

          <div className="w-full">
            {token ? (
              <GateTermos key={token} token={token} API_URL={API_URL} logout={logout}>
                <GateCadastroPendente token={token} userType={userType} API_URL={API_URL} notify={notify} logout={logout}>
                  {renderDashboard()}
                </GateCadastroPendente>
              </GateTermos>
            ) : <Login />}
          </div>
        </div>

      </div>
    </div>
  )
}
