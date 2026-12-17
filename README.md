# Legendas Local

**Legendagem de filmes que roda inteira no seu computador.** O vídeo, o áudio e o texto nunca saem da máquina.

> *Offline subtitling tool for long films on Apple Silicon: speech detection, Whisper (MLX) transcription, professional subtitle segmentation and a browser-based review screen.*

## O problema

Transcrever, quebrar em legendas e marcar o tempo de um longa consome horas. Material inédito também não pode ser enviado para serviços na nuvem.

## O que faz

- **Etapas independentes:** extrair áudio, transcrever, montar o texto e marcar o timecode
- **Só a fala vai para o modelo:** um detector de voz (Silero VAD) evita texto inventado em música e silêncio
- **Música identificada:** trechos cantados e instrumentais recebem `♪`
- **Alertas de revisão:** repetições, fala rápida demais e palavras esticadas são sinalizadas
- **Quebra profissional:** segmentação por programação dinâmica, até 2 linhas, perfis para pt-BR, pt-PT e inglês
- **Tela de revisão:** vídeo, lista de falas clicável e forma de onda sincronizados
- **Trabalho protegido:** processamento em partes retomáveis e backup antes de sobrescrever uma correção manual

## Arquitetura

```
vídeo -> áudio (ffmpeg) -> VAD -> Whisper (MLX) -> segmentação -> .txt / .srt
                              \-> classificador de música -> ♪
```

| Camada | Tecnologia |
|---|---|
| Linguagem | Python 3.12 |
| Web | FastAPI, Jinja2, JavaScript sem framework |
| Transcrição | Whisper large-v3-turbo via MLX |
| Áudio | ffmpeg, Silero VAD, Audio Spectrogram Transformer |
| Qualidade | pytest e testes em JavaScript |

## Como rodar

Requer Mac com Apple Silicon, `ffmpeg` e [`uv`](https://docs.astral.sh/uv/).

```bash
uv sync --extra asr --extra vad --extra music
uv run python -m legendas download-model         # baixa o Whisper
uv run python -m legendas download-music-model   # baixa o classificador de música
uv run python -m legendas serve --open
```

Para conhecer a tela sem um vídeo: `LEGENDAS_DEMO=1 ./Iniciar.command`

Testes: `uv sync --extra dev && uv run pytest -q`

## Como usar

1. Coloque o vídeo (`.mp4`, `.mov`, `.mkv` ou `.m4v`) na pasta do projeto.
2. Abra o app, crie um trabalho e escolha o vídeo e o idioma.
3. Rode as etapas na ordem: **Extrair áudio**, **Transcrever**, **Montar legendas** (`.txt`).
4. Revise o texto no editor de sua preferência.
5. Rode **Marcar timecode** para gerar o `.srt`.
6. Clique em **Assistir** para conferir as legendas sobre o vídeo.

Os arquivos de cada trabalho ficam em `trabalhos/`, que não vai para o git.

## Próximos passos

- Alinhamento de uma lista de diálogos já existente
- Tradução entre os idiomas suportados
- Legendas para surdos e ensurdecidos (LSE)
