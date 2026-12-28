# Montador de vídeos de ativação

Aplicativo local para Windows que monta vídeos longos para o YouTube (16:9, MP4 H.264/AAC). Ele junta o **áudio da ativação** com **clipes de paisagem, floresta ou natureza** escolhidos ao acaso até cobrir toda a duração do áudio.

O vídeo final fica em `saida/`. Não há marca d'água.

## Como abrir

Dê um duplo clique em `Montador.exe`.

Não precisa instalar Python nem FFmpeg antes. Na primeira vez, o próprio executável baixa o que faltar e abre o aplicativo no navegador. Nas próximas vezes, ele abre direto.

Para encerrar, clique em **Encerrar** na janela do Montador.

## Onde colocar os vídeos de fundo

Coloque os clipes de paisagem na pasta:

```text
fundos\
```

Essa pasta fica ao lado do aplicativo. Formatos aceitos: `.mp4`, `.mov`, `.mkv` e `.webm`.

Você também pode informar outro caminho na tela do aplicativo, por exemplo `D:\Videos\Natureza`.

Se a pasta estiver vazia ou não existir, o aplicativo mostra um aviso e continua aberto.

## Como gerar um vídeo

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
| `Montador.exe` | Abre o aplicativo com duplo clique |

## Teste rápido

Com o FFmpeg instalado, no Prompt de Comando, dentro desta pasta:

```bat
python test_generate.py
```

O teste cria 3 clipes sintéticos, gera um vídeo de 30 segundos e confere transições, corte final e sincronia com o áudio.

## Problemas comuns

**O `Montador.exe` não abre.**  
Confira se o Windows não bloqueou o arquivo. Clique com o botão direito, abra Propriedades e, se aparecer, marque Desbloquear.

**A primeira abertura demora.**  
É normal: o executável baixa o Python, o FFmpeg e os componentes do aplicativo. Depois disso, a abertura fica rápida.

**A geração está lenta na primeira vez.**  
É normal: cada clipe de fundo é convertido uma vez e salvo em `cache\`. Nas próximas vezes, o mesmo clipe é reaproveitado. Se o computador tiver placa NVIDIA compatível, o aplicativo usa essa aceleração automaticamente.

**Quero limpar espaço em disco.**  
Pode apagar o conteúdo de `cache\` e `temp\`. Os vídeos prontos ficam em `saida\`.
