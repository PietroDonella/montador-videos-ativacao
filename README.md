# Montador de vídeos de ativação

Aplicativo local para Windows que monta vídeos longos para o YouTube (16:9, MP4 H.264/AAC). Ele junta o **áudio da ativação** com **clipes de paisagem, floresta ou natureza** escolhidos ao acaso até cobrir toda a duração do áudio.

O vídeo final fica em `saida/`. Não há marca d'água.

## O que você precisa

- Windows 10 ou 11
- Python 3.10 ou superior
- FFmpeg (os programas `ffmpeg` e `ffprobe`)

## 1. Instalar o Python

1. Abra [https://www.python.org/downloads/](https://www.python.org/downloads/).
2. Baixe o instalador do Python 3.10 ou mais novo.
3. Na primeira tela da instalação, marque **Add python.exe to PATH**.
4. Conclua a instalação.

Para conferir, abra o Prompt de Comando e digite:

```bat
python --version
```

Deve aparecer algo como `Python 3.12.x`.

## 2. Instalar o FFmpeg

O jeito mais simples no Windows é pelo `winget`:

1. Abra o Prompt de Comando.
2. Execute:

```bat
winget install --id Gyan.FFmpeg -e
```

3. Feche e abra de novo o Prompt de Comando.
4. Confira:

```bat
ffmpeg -version
ffprobe -version
```

Se os dois comandos mostrarem a versão, está pronto.

### Se o `winget` não funcionar

1. Baixe o FFmpeg em [https://www.gyan.dev/ffmpeg/builds/](https://www.gyan.dev/ffmpeg/builds/) (pacote **release full**).
2. Extraia o ZIP, por exemplo para `C:\ffmpeg`.
3. Adicione a pasta `C:\ffmpeg\bin` ao PATH do Windows:
   - Pesquise **Variáveis de ambiente** no menu Iniciar.
   - Em **Path**, clique em Editar e adicione `C:\ffmpeg\bin`.
4. Feche e abra o Prompt de Comando e teste `ffmpeg -version`.

## 3. Abrir o aplicativo

Dê um duplo clique em `iniciar.bat`.

Na primeira vez, o script instala o Streamlit (a interface web). Depois o navegador abre sozinho.

Para encerrar, feche a janela preta do `iniciar.bat` ou pressione `Ctrl+C`.

## 4. Onde colocar os vídeos de fundo

Coloque os clipes de paisagem na pasta:

```text
fundos\
```

Essa pasta fica ao lado do aplicativo. Formatos aceitos: `.mp4`, `.mov`, `.mkv` e `.webm`.

Você também pode informar outro caminho na tela do aplicativo, por exemplo `D:\Videos\Natureza`.

Se a pasta estiver vazia ou não existir, o aplicativo mostra um aviso e continua aberto.

## 5. Como gerar um vídeo

1. Envie o áudio da ativação (`.ogg`, `.mp3`, `.wav` ou `.m4a`). A duração aparece na tela. O envio aceita arquivos de até 1 GB.
2. Confira a pasta dos fundos e clique em **Ver fundos disponíveis**.
3. Se quiser, ajuste transição, intro, tela final, título ou música de fundo. Os padrões já servem para a maioria dos vídeos.
4. Clique em **Gerar vídeo** e acompanhe a barra de progresso.
5. Ao terminar, o site toca um sino suave. Depois você pode assistir à prévia, baixar o arquivo ou abrir a pasta `saida\`.

## O que o aplicativo faz sozinho

- Escolhe os clipes de fundo em ordem aleatória.
- Reutiliza os clipes se eles forem mais curtos que o áudio, sem repetir o mesmo clipe duas vezes seguidas quando houver mais de um.
- Corta o último clipe para o vídeo terminar junto com o áudio.
- Aplica transição suave entre os clipes e um fade de saída no final.
- Redimensiona qualquer clipe para 16:9, preenchendo a tela e cortando o excesso no centro (sem barras pretas).
- Remove o áudio original dos clipes de fundo.
- Normaliza o volume da voz para cerca de -14 LUFS, nível adequado ao YouTube.
- Pula arquivos corrompidos e avisa na tela.
- Guarda os clipes já preparados na pasta `cache\`, para a próxima geração com a mesma pasta ser mais rápida.

A duração final é a duração do áudio. Se a intro ou a tela final estiverem ativadas, esses trechos são somados ao tempo total.

## Pastas do projeto

| Pasta ou arquivo | Função |
| --- | --- |
| `app.py` | Interface |
| `clips.py` | Leitura, validação e cache dos clipes |
| `timeline.py` | Sorteio, sequência e transições |
| `renderer.py` | Exportação final com áudio |
| `fundos\` | Coloque aqui os vídeos de paisagem |
| `saida\` | Vídeos gerados |
| `cache\` | Clipes já normalizados |
| `iniciar.bat` | Abre o aplicativo com duplo clique |

## Teste rápido

Com o FFmpeg instalado, no Prompt de Comando, dentro desta pasta:

```bat
python test_generate.py
```

O teste cria 3 clipes sintéticos, gera um vídeo de 30 segundos e confere transições, corte final e sincronia com o áudio.

## Problemas comuns

**O `iniciar.bat` diz que o FFmpeg não foi encontrado.**  
Instale o FFmpeg, feche a janela e abra o `iniciar.bat` de novo. O PATH só vale para janelas abertas depois da instalação.

**O `iniciar.bat` diz que o Python não foi encontrado.**  
Reinstale o Python marcando **Add python.exe to PATH**.

**A geração está lenta na primeira vez.**  
É normal: cada clipe de fundo é convertido uma vez e salvo em `cache\`. Nas próximas vezes, o mesmo clipe é reaproveitado. Se o computador tiver placa NVIDIA compatível, o aplicativo usa essa aceleração automaticamente.

**Quero limpar espaço em disco.**  
Pode apagar o conteúdo de `cache\` e `temp\`. Os vídeos prontos ficam em `saida\`.
