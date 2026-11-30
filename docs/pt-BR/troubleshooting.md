# Solução de problemas

Comece pelo `flib check-config` (a configuração e a chave de API) e pelo
`flib schedule --status` (a execução diária). O `flib status` mostra o que a
última execução pulou, e o log de cada execução em
`~/Library/Application Support/file-librarian/logs` diz por quê. Para relatar
um bug, anexe um [relatório do `flib doctor`](#the-doctor-report).

As linhas de log e as mensagens citadas abaixo estão em inglês, como o flib as
escreve.

## Um arquivo é pulado como "unreadable" { #a-file-is-skipped-as-unreadable }

O flib não conseguiu olhar o arquivo, então o deixou onde está e tenta de novo
na próxima execução. O log diz a etapa (`stat` para os detalhes, `read` para o
conteúdo) e o erro que o macOS devolveu:

```text
  skip    photo.jpeg  (unreadable: EPERM Operation not permitted, on read)
```

- `EPERM` ou `EACCES` na execução diária: o macOS impede a execução agendada
  de acessar esse arquivo. Dê Acesso Total ao Disco ao `flib-python`
  ([Rodar todo dia](getting-started.md#run-it-every-day)) e rode
  `flib schedule` de novo para conferir. Numa execução manual, verifique as
  permissões do arquivo (`ls -l`).
- `EDEADLK`, `EAGAIN`, `EINTR`, `ETIMEDOUT`, `EBUSY` ou `ESTALE`: outro
  programa (um cliente de sincronização, um antivírus, o Spotlight) estava
  usando o arquivo. O flib já tentou de novo uma vez; a próxima execução
  costuma conseguir.
- Qualquer outra coisa, ou o mesmo arquivo falhando todo dia: abra uma issue
  com um relatório do `flib doctor`.

## Um arquivo é pulado como "locked" { #a-file-is-skipped-as-locked }

```text
  skip    photo.jpeg  (protected by macOS while the Mac is locked)
```

Alguns apps (muitas vezes apps de iOS rodando no Mac, como apps de mensagens)
salvam arquivos que o macOS se recusa a abrir com a tela bloqueada, mesmo para
o dono. Não há nada errado com o arquivo nem com as permissões do flib; o
Acesso Total ao Disco não ajuda.

Quando a execução diária começa com o Mac bloqueado, ela pula esses arquivos
(sem contar tentativa falha) e espera você desbloquear: confere uma vez por
minuto, por até `schedule.wait_for_unlock_hours` (8 por padrão, no máximo 23;
`0` desliga a espera), e então roda mais uma vez para o que sobrou. O log da
execução e o `schedule.out.log` dizem como a espera terminou. Enquanto espera,
não segura nenhuma trava, então o `flib run` manual funciona; o
`flib schedule --remove` (ou sair da sessão) a interrompe.

Para arquivá-los na hora, desbloqueie o Mac e rode `flib run`. O flib nunca
muda a classe de proteção de um arquivo, então reconcile, undo, fix e
reprocess tratam um arquivo desses como "não dá para saber agora" enquanto o
Mac está bloqueado e pedem para você tentar de novo.

## O modo watch não arquiva um download { #watch-mode-does-not-file-a-download }

Confira primeiro o `flib schedule --status`: o modo precisa ser `watch` ou
`both` e o agente de watch precisa estar ativo. Depois olhe o `watch.out.log`
na pasta de logs:

- **Nada.** Uma partida que não acha nada novo não escreve nada. O arquivo
  pode ainda estar mudando, ser recente demais para o `min_age_days` da
  entrada, estar ignorado, ser sensível ou já ter sido tentado: o
  `flib simulate` mostra por que ele é pulado. Um arquivo numa *subpasta* de
  uma entrada não dispara o flib (o macOS observa só o nível de cima). Se você
  mudou `inputs`, rode `flib schedule --refresh`.
- **"N items are still downloading or changing".** O download ficou parado por
  mais tempo que `schedule.watch_settle_minutes`. A partida de reserva (a cada
  `schedule.watch_fallback_minutes`), a próxima mudança na pasta ou a execução
  diária o pegam quando ele terminar.
- **"Not running: another flib process ... is running".** Outra execução
  segurou a trava por mais de 10 minutos; ela ou a próxima mudança pega o
  arquivo.
- **"Automatic runs reached today's cost cap".** O `limits.max_cost_usd_per_day`
  (ou o `limits.max_files_per_day`, para um provedor com preços desconhecidos)
  foi atingido; os arquivos esperam até amanhã, ou rode `flib run` agora.
  Aumente o limite ou defina-o como `null` para desligá-lo.
- **Acesso negado.** O agente de watch roda como `flib-python`, igual à
  execução diária; o `flib schedule` confere o acesso às pastas para ele.

Um arquivo pode levar uns dez minutos para ser arquivado: até
`schedule.watch_min_interval_minutes` (5) até uma partida, depois
`schedule.watch_quiet_seconds` (5 minutos) sem mudar.

## O macOS pergunta sobre a Mesa ou Documentos { #macos-asks-about-the-desktop-or-documents }

A Mesa, Documentos e Downloads têm, cada um, uma permissão própria do macOS
(Ajustes do Sistema > Privacidade e Segurança > Arquivos e Pastas).

- **À mão no Terminal**, o primeiro `flib run` ou `flib simulate` que lê uma
  dessas pastas faz o macOS perguntar se o seu app de terminal pode acessá-la.
  Permita; a resposta vale só para o terminal.
- **A execução diária** roda o Python do próprio flib (`flib-python`), que
  nunca mostra um pedido. O `flib schedule` mostra uma linha por entrada, como
  a execução diária a vê: `ok` ou `denied by macOS privacy settings`. Dê
  Acesso Total ao Disco ao `flib-python` (o caminho é mostrado) e rode
  `flib schedule` de novo até cada linha dizer `ok`.
- Uma pasta que a execução não consegue listar é pulada com
  `skip    <folder>  (input folder could not be read...: EPERM ..., on list)`;
  as outras entradas são organizadas. Só quando nenhuma entrada pode ser lida
  a execução para com erro.

Um arquivo da Mesa pulado como `too recent (N days left)` não é problema de
permissão: a entrada dele tem `min_age_days`
([Mais de uma caixa de entrada](https://luizpereiradev.github.io/file-librarian/guide/#more-than-one-inbox), em inglês).

## Imagens e PDFs escaneados são classificados só pelo nome { #images-and-scanned-pdfs-are-classified-from-their-name-only }

O flib lê o texto de capturas de tela, fotos de documentos e PDFs escaneados
com o reconhecimento de texto do próprio macOS (OCR), no seu Mac.

- O `flib inspect FILE` diz o que uma execução leria: `text: N characters,
  recognised by OCR on this Mac`, ou `none sent` e por quê (`OCR failed: ...`,
  `no readable text`, `sensitive`).
- O `flib check-config` mostra `ocr: on, on this Mac (...)`, ou um aviso com o
  motivo de o OCR não poder rodar. Nada precisa ser instalado;
  `ocr.enabled: false` o desliga.
- Uma foto com menos de `ocr.min_chars` letras e dígitos (40) não é tratada
  como documento: com `vision.enabled` o modelo a vê; senão, ela é classificada
  pelo nome. Diminua `ocr.min_chars` para documentos com pouquíssimo texto.
- Um aviso de que o macOS não reconhece um idioma quer dizer que um código em
  `ocr.languages` é desconhecido para ele; o aviso lista os que ele conhece.
- O primeiro reconhecimento num Mac pode levar meio minuto; os seguintes, uma
  fração de segundo. Um arquivo é abandonado depois de dois minutos e tratado
  como se o OCR estivesse desligado.
- Um arquivo cujo texto reconhecido tem uma senha ou uma chave é marcado como
  sensível de propósito: nada dele é enviado, e ele fica onde está.

## Nenhuma notificação aparece { #no-notification-appears }

A notificação do resumo periódico vem do app notificador do flib,
"file-librarian", que o `flib schedule` monta. O macOS pergunta uma vez se deve
permiti-lo (o `flib schedule` envia "Summaries will show here" para isso); até
você escolher Permitir, as notificações vão em silêncio para a Central de
Notificações. Para mudar: Ajustes do Sistema > Notificações > file-librarian,
Permitir Notificações, estilo Faixas ou Alertas. Um modo de Foco o silencia
como qualquer app.

O `flib status` (e o `flib doctor`) dizem qual notificador está em uso:

- `Notifications: from the "file-librarian" app`: montado e atualizado.
- `Notifications: through osascript, shown as Script Editor (...)`: a
  alternativa, com o motivo (ainda não montado, desatualizado depois de uma
  atualização, ou uma ferramenta do macOS para montá-lo falhou). O
  `flib schedule --refresh` o monta de novo. As notificações do Editor de
  Scripts são permitidas à parte, com o nome dele.

Uma notificação que o macOS descarta não pode ser detectada; o log da execução
e o `flib status` sempre têm o mesmo resumo. Ela também é pulada de propósito:
só vem depois de uma execução *agendada*, só quando um arquivo esperou
`summary.min_age_days` (2), e no máximo uma vez a cada `summary.every_days` (7).

## O relatório do doctor { #the-doctor-report }

O `flib doctor` escreve um arquivo, `doctor-<date>-<time>.txt`, na pasta de
logs do flib (só o dono lê, os dez últimos ficam, nunca na Mesa, que pode estar
sincronizada com o iCloud) e mostra o caminho; um `open -R` nele o mostra no
Finder. Ele traz as versões do flib, do Python e do macOS, como o flib foi
instalado, a configuração (validada), de onde vem a chave de API, o
agendamento, a versão do esquema e as contagens do banco, o que o `flib status`
mostra, as últimas execuções e os cinco últimos logs (`--logs N` para mais).
Antes de ser escrito:

- a chave de API fica totalmente de fora, nem os últimos caracteres; só de onde
  ela vem (`environment`, `keychain`, `env_file`, `none`);
- as pastas viram `<home>`, `<input-1>`, `<output>`, `<data>` ou `<dir-N>`;
  nomes que você escolheu para categorias e pastas viram `<category-N>`,
  `<review-folder>`, `<duplicates-folder>` (os padrões do flib ficam);
- os nomes de arquivo viram `<file-N>`, só com a extensão (`<file-3>.pdf`), o
  mesmo número para o mesmo nome; um caminho sem extensão é substituído até o
  fim da linha (ou até um `: ` depois dele);
- o que parecer segredo, e-mails, URLs, texto entre aspas e o nome da sua conta
  são substituídos, e toda chave de API que o flib encontra é substituída onde
  aparecer, mesmo quando a configuração não carrega;
- um YAML inválido é descrito só pela linha e coluna;
- a configuração passa por uma lista do que pode ficar: números, liga/desliga,
  escolhas fixas e valores padrão ficam; todo outro texto é substituído
  (`<model>`, `<env-var>`, `<template>`, `<hint, N characters>`,
  `<prefix, N characters>`, `<pattern-N>`, `<http, remote>`...), e de uma seção
  aposentada só aparecem os nomes conhecidos das opções, nunca um valor.

Leia o arquivo antes de anexá-lo: a remoção é cuidadosa, não infalível.
`--stdout` mostra o relatório em vez de gravá-lo, `--output PATH` (`-o`) grava
em outro lugar, `--format markdown` o deixa pronto para colar numa issue.

## Para desenvolvedores e CI { #for-developers-and-ci }

- **Os testes nunca tocam no seu Mac.** `uv run pytest` roda offline, em
  paralelo, com um `HOME` temporário, um Keychain falso, `launchctl`,
  `osascript`, `sips`, `open` e `claude` falsos, e sem rede nem DNS. Testes que
  precisam de uma ferramenta real do macOS são marcadores opcionais: `volumes`,
  `ocr`, `notifier`, `menu`, `browser`, `quicklook`, cada um rodado sozinho,
  por exemplo `FLIB_TEST_BROWSER=1 uv run pytest -m browser -n 0` (precisa do
  Chrome ou do Chromium; `FLIB_TEST_BROWSER_PATH` aponta outro).
- **Um teste só falha em paralelo.** Rode-o sozinho com `-n 0`; um teste que
  escreve fora de `tmp_path` ou do `HOME` falso, ou que conta com uma porta
  livre, é a causa de costume.
- **O `coverage report` diz "No data to report".** Rode
  `uv run coverage combine` antes: cada worker grava o próprio arquivo.
- **O `uv sync` recusa uma versão nova.** Versões com menos de 7 dias são
  ignoradas (`exclude-newer` no `pyproject.toml`); veja
  [Urgent security fixes](https://github.com/luizpereiradev/file-librarian/blob/main/SECURITY.md#urgent-security-fixes) (em inglês).
- **CI.** A verificação obrigatória é `CI passed`: lint, formatação, tipos e a
  suíte com cobertura (Python 3.11 e 3.15 em pull requests, 3.11 a 3.15 na
  `main`), as etapas opcionais de macOS, e o job `docs`, que monta este site
  nos dois idiomas em modo estrito (`uv run --group docs python -m scripts.docs
  build` localmente). Um texto de `--help` alterado faz a suíte falhar até a
  [referência da linha de comando](cli.md) ser gerada de novo
  (`uv run python -m scripts.docs_cli`, português em `scripts/cli_pt_BR.json`).
