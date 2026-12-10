import { useEffect, useState } from 'react'
import playPauseIcon from './assets/playpause.png'
import stopIcon from './assets/stop.png'
import './App.css'

const indicadores = [
  { titulo: 'Máquinas direcionadas para uso', campo: 'uso' },
  { titulo: 'Máquinas direcionadas para conserto', campo: 'conserto' },
  { titulo: 'Máquinas direcionadas para descarte', campo: 'descarte' },
  { titulo: 'Total de máquinas direcionadas', campo: 'total' },
  { titulo: 'Máquinas avaliadas na última hora', campo: 'avaliadasUltimaHora' },
]
const enderecoFeed = 'http://localhost:8000/video'

function App() {
  const [destinoAtual, setDestinoAtual] = useState('Aguardando classificação')
  const [ultimaLeituraQr, setUltimaLeituraQr] = useState(null)
  const [status, setStatus] = useState('stopped') // 'stopped' | 'playing' | 'paused'
  const [cicloEmAndamento, setCicloEmAndamento] = useState(false)
  const [contagens, setContagens] = useState({
    uso: 0,
    conserto: 0,
    descarte: 0,
    total: 0,
    avaliadasUltimaHora: 0,
  })
  const [mensagemErro, setMensagemErro] = useState('') // Texto de erro
  const [mensagemErroIndicadores, setMensagemErroIndicadores] = useState('')
  const [indicadoresVisiveis, setIndicadoresVisiveis] = useState(false)
  const [carregando, setCarregando] = useState(false) // Indica se está aguardando resposta do backend
  const [feedDisponivel, setFeedDisponivel] = useState(false)
  const [erroFeed, setErroFeed] = useState(false)
  const [tentativaFeed, setTentativaFeed] = useState(0)

  useEffect(() => {
    let ativo = true
    let timeoutId

    async function atualizarIndicadores() {
      try {
        const response = await fetch('http://localhost:8000/indicadores')
        if (!response.ok) {
          throw new Error(`Backend respondeu com status ${response.status}`)
        }
        const data = await response.json()
        if (ativo) {
          const {
            destinoAtual: novoDestinoAtual,
            ultimaLeituraQr: novaUltimaLeituraQr,
            statusProcesso,
            cicloEmAndamento: novoCicloEmAndamento,
            ...novasContagens
          } = data
          setContagens(novasContagens)
          setDestinoAtual(novoDestinoAtual)
          setUltimaLeituraQr(novaUltimaLeituraQr)
          if (statusProcesso) {
            setStatus(statusProcesso)
          }
          if (typeof novoCicloEmAndamento === 'boolean') {
            setCicloEmAndamento(novoCicloEmAndamento)
          }
          setMensagemErroIndicadores('')
        }
      } catch (error) {
        console.error('Erro ao carregar indicadores:', error)
        if (ativo) {
          setMensagemErroIndicadores('Falha ao carregar os indicadores')
        }
      } finally {
        if (ativo) {
          timeoutId = window.setTimeout(atualizarIndicadores, 2000)
        }
      }
    }

    atualizarIndicadores()
    return () => {
      ativo = false
      window.clearTimeout(timeoutId)
    }
  }, [])

  useEffect(() => {
    if (ultimaLeituraQr === null) {
      return
    }
    // Calcula o tempo restante até que a mensagem "Aguardando classificação" seja exibida (10 segundos após a ultima leitura do QR code)
    const tempoRestante = Math.max(0, ultimaLeituraQr + 10000 - Date.now())
    const timeoutId = window.setTimeout(
      () => setDestinoAtual('Aguardando classificação'),
      tempoRestante,
    )
    return () => window.clearTimeout(timeoutId)
  }, [ultimaLeituraQr])

  useEffect(() => {
    // Mantém a reconexao do video ativa tanto em 'playing' quanto em 'paused'
    if (status === 'stopped') {
      return
    }

    if (!erroFeed) {
      return
    }

    const timeoutId = window.setTimeout(() => {
      setTentativaFeed((tentativaAtual) => tentativaAtual + 1)
    }, 3000)
    return () => window.clearTimeout(timeoutId)
  }, [erroFeed, tentativaFeed, status])

  async function handlePlayPause() {
    setMensagemErro('')
    setCarregando(true)

    try {
      const response = await fetch('http://localhost:8000/playpause')
      if (!response.ok) {
        throw new Error(`Backend respondeu com status ${response.status}`)
      }
      const data = await response.json()
      setStatus(data.status)
      if (typeof data.cicloEmAndamento === 'boolean') {
        setCicloEmAndamento(data.cicloEmAndamento)
      }
      // Apenas abre nova sessao de video ao sair de 'stopped'
      // Durante 'paused' o video continua visivel
      if (status === 'stopped' && data.status === 'playing') {
        setFeedDisponivel(false)
        setErroFeed(false)
        setTentativaFeed((tentativaAtual) => tentativaAtual + 1)
      }
    } catch (error) {
      console.error('Erro ao chamar Play/Pause:', error)
      setMensagemErro('Falha ao executar Play/Pause')
    } finally {
      setCarregando(false)
    }
  }

  async function handleStop() {
    setMensagemErro('')
    setCarregando(true)

    try {
      const response = await fetch('http://localhost:8000/stop')
      const data = await response.json()
      if (!response.ok) {
        throw new Error(data.erro || `Backend respondeu com status ${response.status}`)
      }
      setStatus(data.status)
      setCicloEmAndamento(false)
      setFeedDisponivel(false)
      setErroFeed(false)
    } catch (error) {
      console.error('Erro ao chamar Stop:', error)
      setMensagemErro(`Falha ao interromper o processo: ${error.message}`)
    } finally {
      setCarregando(false)
    }
  }

  // Função para teste de classificação, será removida no futuro
  async function handleClassificar(destino) {
    setMensagemErro('')
    setCarregando(true)

    try {
      const response = await fetch('http://localhost:8000/classificar', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ destino }),
      })
      if (!response.ok) {
        throw new Error(`Backend respondeu com status ${response.status}`)
      }
      const data = await response.json()
      setContagens((contagensAtuais) => ({
        ...contagensAtuais,
        ...data,
      }))
      setMensagemErroIndicadores('')
    } catch (error) {
      console.error(`Erro ao classificar como ${destino}:`, error)
      setMensagemErro(`Falha ao classificar a máquina como ${destino}`)
    } finally {
      setCarregando(false)
    }
  }

  // Status do processo
  const rotulosStatus = {
    playing: 'Em execução',
    paused: cicloEmAndamento ? 'Pausando após ciclo atual' : 'Pausado',
    stopped: 'Parado',
  }

  return (
    <main className="dashboard">
      <header className="dashboard-header">
        <div>
          <p className="eyebrow">PAINEL DE MONITORAMENTO</p>
          <h1>Direcionamento das máquinas</h1>
        </div>
        {/* Mostra o status atual */}
        <span className={`status-badge status-badge--${status}`}>
          {rotulosStatus[status] || 'Status desconhecido'}
        </span>
      </header>

      <section className="destination-card" aria-live="polite">
        <h2>Máquina direcionada para</h2>
        <p>{destinoAtual}</p>
      </section>

      {/* Seção de indicadores */}
      <section className="metrics-section" aria-labelledby="metrics-title">
        <div className="metrics-header">
          <h2 id="metrics-title">Indicadores</h2>
          <button
            className="metrics-toggle"
            type="button"
            aria-expanded={indicadoresVisiveis}
            aria-controls="metrics-grid"
            onClick={() => setIndicadoresVisiveis((visiveis) => !visiveis)}
          >
            {indicadoresVisiveis ? 'Ocultar' : 'Mostrar'}
          </button>
        </div>
        {indicadoresVisiveis && (
          <div className="metrics-grid" id="metrics-grid">
            {indicadores.map((indicador) => (
              <article className="metric-card" key={indicador.titulo}>
                <h2>{indicador.titulo}</h2>
                <p>{indicador.campo ? contagens[indicador.campo] : indicador.valor}</p>
              </article>
            ))}
          </div>
        )}
      </section>
      
       {/* Seção da webcam */}
      <section className="webcam-card" aria-labelledby="webcam-title">
        <div className="webcam-header">
          <div>
            <h2 id="webcam-title">Câmera</h2>
          </div>
          <span className={`webcam-status${feedDisponivel ? ' webcam-status--active' : ''}`}>
            {feedDisponivel
              ? 'Ao vivo'
              : status === 'stopped'
                ? 'Interrompido'
                : erroFeed
                  ? 'Aguardando feed'
                  : 'Conectando'}
          </span>
        </div>
        {/* Seção do feed da webcam */}
        <div className="webcam-frame">
          {status !== 'stopped' && (
            <img
              key={tentativaFeed}
              src={`${enderecoFeed}?session=${tentativaFeed}`}
              alt="Feed ao vivo da webcam"
              onLoad={() => {
                setFeedDisponivel(true)
                setErroFeed(false)
              }}
              onError={() => {
                setFeedDisponivel(false)
                setErroFeed(true)
              }}
              hidden={!feedDisponivel}
            />
          )}
          {!feedDisponivel && (
            <p>
              {status === 'stopped'
                ? 'Processo desativado'
                : erroFeed
                  ? 'Feed indisponível. Tentando novamente...'
                  : 'Conectando à câmera...'}
            </p>
          )}
        </div>
      </section>

      <section className="controls" aria-label="Controles do processo">
        <button
          className="control-button control-button--play"
          type="button"
          onClick={handlePlayPause}
          disabled={carregando}
        >
          <img className="control-icon" src={playPauseIcon} alt="" />
          {status === 'playing' ? 'Pausar' : status === 'paused' ? 'Continuar' : 'Play'}
        </button>
        <button
          className="control-button control-button--stop"
          type="button"
          onClick={handleStop}
          disabled={carregando}
        >
          <img className="control-icon" src={stopIcon} alt="" />
          Stop
        </button>
      </section>
      
      {/* Seção de teste de classificação, será removida no futuro */}
      <section className="classification-controls" aria-label="Testes temporários de classificação">
        <p>Testar classificação</p>
        <div className="classification-buttons">
          <button
            className="classification-button classification-button--uso"
            type="button"
            onClick={() => handleClassificar('uso')}
            disabled={carregando}
          >
            Uso
          </button>
          <button
            className="classification-button classification-button--conserto"
            type="button"
            onClick={() => handleClassificar('conserto')}
            disabled={carregando}
          >
            Conserto
          </button>
          <button
            className="classification-button classification-button--descarte"
            type="button"
            onClick={() => handleClassificar('descarte')}
            disabled={carregando}
          >
            Descarte
          </button>
        </div>
      </section>

      {mensagemErro && (
        <p className="error-message" role="alert">
          {mensagemErro}
        </p>
      )}
      {mensagemErroIndicadores && (
        <p className="error-message" role="alert">
          {mensagemErroIndicadores}
        </p>
      )}
    </main>
  )
}

export default App
