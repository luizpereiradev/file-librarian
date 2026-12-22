# Configuração

Tudo o que dá para ajustar fica em um único arquivo YAML,
`~/.config/file-librarian/config.yaml` (ou o caminho em `$FLIB_CONFIG`, ou
`--config PATH`). O `flib init` escreve uma versão curta; o
[`config.example.yaml`](#every-option) comentado, no fim desta página, lista
todas as opções com o valor padrão. Só `provider.model` é obrigatório (e nem
ele com `provider.name: by-type`); todo o resto tem padrão. O `flib
check-config` valida o arquivo, e um arquivo inválido interrompe a execução
antes de qualquer arquivo ser tocado. Chaves de API nunca vão neste arquivo. A
[página Configurações](daily-use.md#the-interface) da interface altera o
essencial para você, com as mesmas verificações.

## As opções que você mais deve querer mudar { #the-options-you-are-most-likely-to-change }

| Opção | Padrão | O que faz |
| --- | --- | --- |
| `language` | `en` | `en` ou `pt-BR`: o idioma dos nomes e descrições gerados, das pastas padrão (`Organized`/`_Review` ou `Organizado`/`_Revisar`) e das categorias, da interface web (`flib ui`), do item da barra de menus, das notificações e do que a linha de comando mostra para você ([Idioma](#language)) |
| `inputs` | `[~/Downloads]` | As pastas a manter organizadas; cada uma pode ter regras próprias ([Mais de uma caixa de entrada](#more-than-one-inbox)) |
| `output_root` | `~/Downloads/Organized` | Onde as pastas de categoria são criadas |
| `categories` | 5 em `en`, 15 em `pt-BR`; o `flib init` grava 15 numa configuração nova, nos dois idiomas, ou usa as [pastas que você já tem](#folders-you-already-have) | A lista fechada da qual a IA escolhe; uma lista sua substitui as padrão por completo, então liste também as que quer manter (o `flib check-config` diz qual padrão ficou de fora); cada `hint` orienta a escolha, `rename: false` mantém os nomes originais, `layout` distribui em subpastas ([Subpastas](#sub-folders-by-year-or-issuer)) |
| `never_send` | `*.pem`, `*.key`, `.env*` no exemplo | Padrões classificados só pelos metadados ([Arquivos sensíveis](privacy.md#sensitive-files-and-never_send)) |
| `limits.confidence_threshold` | `0.7` | Abaixo disso, o arquivo vai para revisão |
| `limits.max_cost_usd_per_run`, `max_cost_usd_per_day`, `max_files_per_run`, `max_files_per_day` | veja [Custos e limites](providers.md#costs-and-caps) | Quanto uma execução, e um dia de execuções automáticas, pode gastar e enviar |
| `naming.pattern` | `{date}_{subject}` | Nomes novos; veja [Nomes](#names) |
| `naming.keep_original` | `false` | `true` guarda cada arquivo com o nome com que chegou: organizado, nunca renomeado ([Manter os nomes originais](#keeping-the-original-names)) |
| `duplicates` | `move` | `leave` deixa as cópias onde estão ([Duplicados](#duplicates)) |
| `finder_tags.enabled` | `true` | Marca cada item arquivado com a categoria como tag no Finder ([Tags do Finder](#finder-tags)) |
| `spotlight.comment` | `true` | Grava a descrição de cada arquivo arquivado no comentário do Spotlight, para o Spotlight achá-lo pelo assunto ([Comentários do Spotlight](#spotlight-comments)) |
| `ocr.enabled` | `true` | Lê o texto de imagens e PDFs escaneados no seu Mac ([OCR](#text-in-images-and-scanned-pdfs-ocr)) |
| `vision.enabled` | `false` | Deixa o modelo olhar imagens e PDFs escaneados ([Visão](#images-and-scanned-pdfs-vision)) |
| `schedule.time` | `12:30` | Quando a execução diária começa (aplicado pelo `flib schedule`) |
| `schedule.mode` | `daily` | `watch` roda conforme os arquivos chegam, `both` faz as duas coisas ([Modo watch](daily-use.md#or-as-files-arrive-watch-mode)) |
| `summary.notify` | `true` | A notificação periódica sobre arquivos esperando por você ([O que espera por você](daily-use.md#what-waits-for-you)) |
| `search.semantic.enabled` | `false` | [Busca por significado](daily-use.md#search-by-meaning-optional) |
| `search.text.enabled` | `false` | [Busca dentro dos arquivos](daily-use.md#search-inside-files): procura também as palavras dentro dos arquivos, guardadas como marcas com chave neste Mac ([privacidade](privacy.md#search-inside-files)) |
| `mcp.read_only` | `true` | O assistente só pergunta; `false` adiciona as ferramentas que movem, renomeiam e desfazem, com os riscos em [MCP](mcp.md#letting-the-assistant-change-files) |
| `privacy.descriptions` | `redact` | `verbatim` guarda descrições e tags exatamente como a IA escreveu ([O que o índice guarda](privacy.md#what-the-index-stores)) |

## Idioma { #language }

`language: pt-BR` põe o flib em português do Brasil: a interface web, o item
da barra de menus, as notificações e o que os comandos mostram, com datas como
`25/11/2026 22:48` e valores como `R$ 1.234,56`. O inglês é o padrão, e o
idioma usado para qualquer valor que o flib não conheça.

- Um comando fala o idioma da configuração que lê, a partir do momento em que
  a leu; se não conseguir lê-la, o erro sai em inglês. As notificações seguem a
  configuração, nunca o idioma do shell.
- O `flib init`, antes de haver uma configuração, fala o idioma da que ele
  substituiria, senão o do shell (`LANG`), e depois o que você escolher. Uma
  pergunta de sim ou não em português mostra `[S/n]` e aceita `s`, `sim`, `n`,
  `não` e `y`.
- **Ficam em inglês:** o `--help` (igual à
  [referência da linha de comando](cli.md)), o `--json` e o servidor MCP, os
  códigos de saída, os arquivos de log, o relatório do `flib doctor`, uma
  execução iniciada pelo launchd, o `flib inspect` e o `flib eval`, erros
  inesperados, chaves de configuração, nomes de comandos e opções, e mensagens
  de fora do flib (um erro do provedor ou do macOS). O CSV exportado mantém os
  nomes das colunas em inglês e valores em formato de máquina; só a última
  linha, que avisa que a lista foi cortada, segue a página.
- Nomes de arquivo com caracteres de controle (uma sequência de escape, uma
  inversão da direção do texto) aparecem como escapes, por exemplo `\x1b`,
  para não agir sobre o terminal; o `--json`, os logs e o índice guardam o
  nome real.

Scripts devem ler o `--json`: as chaves, valores e mensagens dele nunca mudam
com o idioma.

## Pastas que você já tem { #folders-you-already-have }

Se você já guarda os seus arquivos em pastas, o `flib init` pode arquivar
nelas em vez de criar as dele. Aponte "Para onde vão os arquivos organizados"
para a pasta que as contém, por exemplo `~/Documents` com `Contratos`,
`Fotos`, `Manuais` e `Notas` dentro, e ele lista essas pastas e pergunta:

- `existing`: elas viram as categorias, mais a categoria para o resto
  (`Outros`, `Other`) para o que não couber em nenhuma; uma pasta parecida com
  ela, em qualquer dos dois idiomas, é usada para isso. As outras categorias
  do flib ficam de fora.
- `default`: as categorias do próprio flib, como quando a pasta está vazia.
- `both`: as categorias do flib e as suas pastas.

Uma pasta parecida com uma das categorias do flib, em qualquer dos dois
idiomas (`contratos` para `Contratos`), mantém a dica e o `rename` dessa
categoria, com a sua grafia. Quando a pasta de revisão ou de duplicados do
flib está lá, ou uma pasta parece uma das categorias dele, isso parece uma
biblioteca que o flib já organizou: a resposta sugerida passa a ser `both`,
para que as categorias do flib que nunca receberam um arquivo (e por isso
ainda não têm pasta) não se percam. Senão, é `existing`. O `flib init
--categories existing|default|both` responde sem perguntar; com `--yes`, ou
sem um teclado para responder, ficam as categorias do próprio flib, e ele diz
isso numa linha.

Com o [`by-type`](providers.md#no-ai-by-type) (sem IA), as categorias dos tipos
de arquivo são sempre escritas, qualquer que seja a resposta: os arquivos não são
separados em mais nada. Uma pasta que já é uma delas, em qualquer dos dois
idiomas (`imagens` ou `Images` para `Imagens`), é usada para isso, com a sua
grafia. Depois de `existing` ou `both`, as suas outras pastas também ficam na
lista como categorias, para os arquivos que você mover para lá e para uma IA
depois.

O que sai deste Mac, o que é lido e o que fica em paz:

- **Os nomes das categorias vão para a IA.** As pastas que você usar viram
  nomes de categoria, e os nomes das categorias vão com cada arquivo que a IA
  classifica, a partir do teste, a menos que a IA rode neste Mac (Ollama,
  demo) ou não haja nenhuma (`by-type`). O `flib init` diz isso antes de você
  responder. Montar a lista em si
  não envia nada.
- Só os nomes das pastas no primeiro nível dessa pasta são lidos: no máximo
  2000 entradas, no máximo 40 oferecidas (ele avisa quando a pasta tem mais,
  e pode faltar alguma). Nada dentro delas é listado ou aberto, e nenhum link
  dentro dela é seguido (um link aparece como não usado).
- Uma pasta que não é do flib ganha uma dica neutra feita só do nome
  ("arquivos que pertencem a Fotos"). A dica diz à IA o que vai numa
  categoria, então uma melhor ajuda: edite-a na página Configurações do
  `flib ui` ou no arquivo.
- Os arquivos que já estão nessas pastas ficam como estão: o flib não os lê,
  não os indexa, não os renomeia e não os move. Os arquivos novos da pasta a
  organizar são arquivados lá e renomeados com o seu [padrão de
  nomes](#names) (`naming.keep_original: true` mantém os nomes deles).
- Pastas ocultas (começando com `.` ou `$`), pacotes (`*.app`,
  `*.photoslibrary`), pastas de software (`node_modules`, `Library`), as
  pastas do próprio disco quando é o disco (`Users`, `Volumes`) e as da
  própria pasta pessoal quando é ela (`Desktop`, `Documents`...) nunca são
  oferecidas. Um nome que não pode ser categoria aparece na lista com o motivo
  e fica de fora: mais de 64 caracteres, um caractere invisível ou de
  controle, qualquer coisa além de letras (com ou sem acento), dígitos,
  espaços e `- & ' + ( ) ,`, um nome parecido com as pastas do próprio flib
  (`_Revisar`, `_Duplicados`) ou com outra pasta já usada (`F0tos` ao lado de
  `Fotos`). Duas grafias da mesma pasta nunca viram duas categorias.

## Tags do Finder { #finder-tags }

Cada item movido para uma pasta de categoria também recebe o nome da
categoria como tag do Finder, então a barra lateral do Finder e o Spotlight
(`tag:Contratos`) também o encontram. Suas próprias tags são mantidas, e o
`flib undo` remove só a tag que o flib adicionou.

## Comentários do Spotlight { #spotlight-comments }

Um arquivo arquivado com uma descrição da IA (a descrição de uma linha que o
`flib search` mostra) também recebe essa descrição como comentário do
Spotlight, então digitar palavras dela no Spotlight acha o arquivo mesmo
quando o nome não diz nada: um escaneamento salvo como `sem titulo.pdf`
aparece para `renovação do aluguel`. O texto é a descrição exatamente como o
índice a guarda, já passada pelo
[`privacy.descriptions`](privacy.md#what-the-index-stores), numa linha só e com
no máximo 600 caracteres. Um arquivo sensível, um arquivo ou pasta cujo nome
(ou o nome de um item dentro da pasta) parece sensível, mesmo com
`sensitive.detect_secrets: false`, um cujo conteúdo é retido pelo
`never_send`, um duplicado e um arquivo arquivado pela categoria fixa da sua
entrada com o nome com que chegou, ou pelo seu tipo (`by-type`; nenhuma IA foi
consultada sobre eles, então não há descrição), não recebem comentário, nem
nada arquivado no modo demonstração (provedor `fake`). Um arquivo dessa entrada
nomeado pelo conteúdo (`name: content`) tem descrição e recebe comentário como qualquer outro.

- Um comentário seu nunca é alterado: o flib só grava um onde não há nenhum, e
  depois só altera ou remove um comentário que ainda seja exatamente o que ele
  gravou.
- Quando a descrição muda (`flib reprocess`, `--scrub-descriptions`), o
  comentário acompanha; o `flib undo` devolve o anterior, e o remove quando o
  arquivo sai da biblioteca, de volta para onde veio. Um arquivo que não pode
  mais levar a descrição (agora casa com `never_send` ou parece sensível)
  perde o comentário do flib.
- O `flib reprocess`, quando classifica os arquivos de novo, também dá o
  comentário a um arquivo descrito que não tem nenhum: um que acabou de ganhar
  a primeira descrição, ou cujo comentário não pôde ser gravado antes. O plano
  diz quantos são. Então um comentário do flib que você apaga volta nessa
  hora; para evitar, escreva o seu no lugar ou desligue a opção.
- `spotlight.comment: false` significa que o flib não grava descrição em
  lugar nenhum: nem comentários novos, nem atualizações. Um comentário que o
  flib já gravou fica enquanto a descrição do arquivo não muda; quando ela
  muda, ou quando o undo devolveria uma anterior, esse comentário é removido
  em vez de ficar dizendo algo que o índice não diz mais. O `flib undo`
  continua removendo os comentários que o flib gravou quando devolve os
  arquivos.
- Como uma tag do Finder, o comentário fica guardado no próprio arquivo, como
  atributo estendido: vai junto quando o arquivo é copiado para outro disco
  de Mac, enviado por AirDrop ou posto num arquivo compactado que mantém
  atributos estendidos, então quem recebe o arquivo pode ler a descrição.

## Mais de uma caixa de entrada { #more-than-one-inbox }

`inputs` aceita caminhos simples, ou um mapeamento com regras só para aquela
pasta:

```yaml
inputs:
  - ~/Downloads                       # tudo o que está no nível de cima
  - path: ~/Desktop
    only: ["*.pdf", "*.png", "Screenshot*"]   # todo o resto fica onde está
    min_age_days: 7                   # só o que não mudou há uma semana
    folders: ignore
  - path: ~/Pictures/Screenshots     # uma pasta só para capturas de tela
    category: Capturas de tela        # uma categoria configurada, nunca escolhida pela IA
    name: content                     # opcional: a IA dá nome a cada uma pelo que mostra
                                      # (uma chamada cada); sem ele, sem IA e sem custo
    layout: "{year}/{month}"
    only: ["Screenshot*.png", "Screen Recording*.mov"]
    folders: ignore
```

| Opção | Padrão | O que faz |
| --- | --- | --- |
| `only` | (tudo) | Padrões de nome; o que não casa com nenhum fica onde está e é contado |
| `ignore` | `[]` | Padrões de nome deixados de lado nesta pasta, somados ao `ignore` global; `ignore` vence `only` |
| `min_age_days` | `0` | Pega um item só depois de ele ter essa idade em dias (a idade conta desde a última mudança ou chegada na pasta, não desde a última vez que você o abriu) |
| `category` | (a IA decide) | Tudo o que vem daqui vai para esta categoria configurada, sem chamar a IA |
| `rename` | `false` | Com `category`: aplica o `naming.pattern` ao nome original (com a data do download) |
| `name` | `original` | Com `category`: `content` faz a IA dar nome a cada arquivo pelo que ele mostra, e a categoria continua esta (abaixo) |
| `layout` | o da categoria | Com `category`: as subpastas para os arquivos daqui |
| `folders` | o `folders` global | `as_unit` ou `ignore` para subpastas e pacotes daqui |
| `duplicates` | o `duplicates` global | `move` ou `leave` para as cópias achadas aqui |

- Uma categoria fixa arquiva tudo o que pega sem olhar o que é, então dê a
  ela um `only` (o `flib check-config` avisa quando não há). Esses arquivos
  nunca vão para a IA (a não ser pelo nome, com `name: content`, abaixo), mas
  o texto deles ainda é lido no seu Mac para a busca por segredos: uma
  captura de tela de uma senha fica onde está.
- **Nome pelo conteúdo.** Com `name: content` numa entrada assim, a IA dá a
  cada arquivo um nome pelo que ele mostra: `Captura de Tela 2026-12-20 às
  14.32.11.png` vira `2026-12-20_erro-de-login-no-painel-admin.png`, na
  categoria da entrada como antes. Vai o que qualquer arquivo envia
  ([O que sai do seu Mac](privacy.md#what-leaves-your-mac)): o texto que o
  OCR leu nele no seu Mac, e a própria imagem só com `vision.enabled`. Uma
  chamada por arquivo, dentro dos limites de custo, do cache, do
  `never_send`, da busca por segredos e do `privacy.descriptions`, como
  qualquer outro. A IA recebe só a categoria da entrada, e a resposta não a
  muda: o arquivo nunca vai para a revisão pela confiança, que decide só se
  ele é renomeado (`naming.rename_confidence_threshold`). O novo nome segue o
  `naming.pattern`, com a data do próprio arquivo (a da captura), mesmo numa
  categoria com `rename: false`; o layout é o da entrada. Um arquivo sem nada
  para enviar (uma gravação de tela, uma captura sem texto com a visão
  desligada ou cuja imagem não pôde ser preparada, um arquivo do
  `never_send`) mantém o nome, sem chamada. A descrição vai para o índice,
  então a busca acha uma captura pelo que ela mostra. O índice marca esses
  arquivos como `filed_by_rule` também, com a resposta da IA: enquanto a
  entrada dá nome pelo conteúdo, o `flib reprocess` pede de novo um nome,
  nunca uma categoria; o `--apply-layout` deixa esses arquivos no layout da
  entrada. O `naming.keep_original`, ou a entrada de volta a
  `name: original`, desliga a opção (o `flib check-config` avisa sobre o
  primeiro): os arquivos da entrada voltam a ser organizados sem chamada, e
  o `flib reprocess` deixa de fora, sem chamada, os que já ganharam nome,
  como faz com os organizados pela regra. O mesmo vale quando a entrada sai
  da configuração. Uma correção (`flib fix`, ou a Revisão) tira a marca: o
  arquivo vira um arquivo comum, a categoria que você escolheu fica, e o
  `flib reprocess` o trata como qualquer arquivo corrigido.
- As entradas não podem se sobrepor, ser a sua pasta pessoal nem ficar dentro
  de `output_root`; `rename`, `layout` e `name` precisam de `category`, e um
  padrão não pode ter `/`. O `flib check-config` mostra cada entrada com as regras com que
  ela fica.
- Uma pasta de entrada que não pode ser lida (negada pelo macOS, apagada, num
  disco não conectado) é pulada com um aviso; as outras continuam sendo
  organizadas. A execução só falha quando nenhuma entrada pode ser lida.
- O `flib init` oferece a Mesa (documentos e imagens, `min_age_days: 7`,
  pastas deixadas de lado) e a sua pasta de capturas de tela quando ela não
  guarda mais nada; as duas vêm com "não" como padrão. Com a pasta de
  capturas incluída, depois da escolha da IA, ele pergunta se as capturas
  devem ganhar nome pelo que mostram (`name: content`), dizendo para onde vai
  o texto e que custa uma chamada por captura: "sim" como padrão quando o
  modelo roda neste Mac, "não" nos outros casos; o modo de demonstração não
  pergunta. `--screenshots original` ou `--screenshots content` inclui a
  pasta e responde as duas perguntas sem perguntar (com `--yes`, o único
  jeito).
- Cada entrada é uma permissão separada do macOS para a execução diária, que o
  `flib schedule` confere uma a uma. Mais detalhes
  [no guia](https://luizpereiradev.github.io/file-librarian/guide/#more-than-one-inbox) (em inglês).

**Pastas que outras contas podem mudar.** O flib só lê uma entrada quando o
caminho até ela é seu. A cada execução:

- uma entrada alcançada por uma pasta de outra conta, ou dentro de uma pasta
  em que outros podem gravar (a menos que seja *sticky*, como
  `/Users/Shared`), não é lida, já que aquela conta poderia trocá-la por um
  link para uma pasta privada sua; o `flib check-config`, o `flib doctor` e a
  página Configurações dizem qual é a pasta;
- uma entrada que é um link simbólico só é seguida quando é um link seu numa
  pasta que só você pode mudar (uma Downloads ligada a um disco externo), um
  link só, até uma pasta que não é link e que, com todas as pastas do caminho,
  é sua ou do sistema. A primeira execução registra qual é essa pasta; se um
  dia for outra, o flib recusa a entrada até você refazer o link
  (`ln -sfn <pasta> <link>`). Qualquer outro link nunca é lido: ponha em
  `inputs` a pasta para onde ele leva;
- só donos e bits de permissão são lidos, não ACLs. Num disco que não guarda
  donos (FAT, exFAT, NTFS, ou um volume configurado para ignorar a
  propriedade) toda pasta parece sua, então nada nele é verificado assim:
  qualquer conta deste Mac pode mudar o que está nesse disco. Uma entrada cujo
  caminho não pode ser verificado (uma pasta que falta, um disco não montado)
  não é lida, e a execução avisa.

**Outros limites.** Um arquivo maior que `limits.max_hash_bytes` (32 GiB) fica
onde está como "too large", e uma pasta maior que isso não é copiada para
outro volume. Um nome de pasta que termina como um pacote do macOS (`.app`,
`.pkg`, `.bundle`, `.rtfd`...) faria o Finder mostrá-la como um item só e
esconder o que está dentro: o flib nunca cria uma pasta assim para um emissor
(`Acme.app` vira `Acme app`), a página Configurações recusa um nome assim para
uma categoria nova, e o `flib check-config` avisa sobre um que já esteja
configurado.

## Nomes { #names }

Um arquivo só é renomeado quando o modelo leu o conteúdo dele (texto, texto
[reconhecido por OCR](#text-in-images-and-scanned-pdfs-ocr), ou a imagem com a
visão ligada), a categoria permite renomear, e o modelo tem pelo menos
`naming.rename_confidence_threshold` de certeza (0.8 por padrão). Vídeos,
instaladores, arquivos compactados, pastas e fotos com a visão desligada
mantêm o nome. Um nome genérico (`scan001.pdf`, `IMG_2041.jpg`) é
substituído; um descritivo mantém suas palavras:

```text
Study guide - 11 tweaks for coding agents.pdf  ->  2026-11-16_study-guide-11-tweaks-for-coding-agents.pdf
scan001.pdf                                    ->  2026-11-26_lease-addendum.pdf
```

É o flib, e não o modelo, que monta o nome final a partir de `naming.pattern`
(`{date}_{subject}`); [o guia](https://luizpereiradev.github.io/file-librarian/guide/#names) (em inglês) traz as regras.

### Manter os nomes originais { #keeping-the-original-names }

Para que os arquivos sejam organizados nas categorias mas nunca renomeados,
ligue `naming.keep_original` (ou **Manter os nomes originais dos arquivos**
em Categorias, na página Configurações):

```yaml
naming:
  keep_original: true
```

Cada arquivo mantém então o nome com que chegou: nenhum nome da IA, nenhuma
data na frente, diga o que disser o `rename` de uma categoria ou o
`rename: true` ou o `name: content` de uma entrada com categoria fixa (o
`flib check-config` avisa sobre esses; nenhum arquivo dessa entrada é
enviado). O nome só muda onde as regras de segurança do flib exigem
(um `:` ou um caractere de controle vira `-`, um ponto no início sai) e
quando o nome já existe na pasta (`report.pdf` vira `report-2.pdf`); a
extensão nunca muda. A IA continua lendo cada arquivo: a descrição e as tags
vão para o índice, então o `flib search` encontra um arquivo pelo que há
nele, e não só pelo nome. O `flib simulate` diz "nome original mantido"
para cada arquivo que vai para uma categoria (um arquivo que vai para a
revisão mantém o nome de qualquer forma).

Um nome que você mesmo dá a um arquivo (`flib fix --name`, ou um nome novo
digitado na Revisão) continua sendo o nome que ele recebe, mesmo depois que
uma mudança de lugar acrescenta `-2` a ele. Arquivos que o flib já renomeou
mantêm o nome atual; `flib reprocess --rename` devolve a eles o nome com que
chegaram ("nome original de volta"), inclusive os que o `rename: true` de
uma entrada renomeou (esses sem consultar a IA). Ele mantém os nomes que
você corrigiu e a extensão atual, e o `flib undo` desfaz isso como qualquer
reprocessamento.

## Subpastas por ano ou emissor { #sub-folders-by-year-or-issuer }

Uma categoria é uma pasta única, sem subpastas, a menos que você dê a ela um
`layout`:

```yaml
categories:
  - name: Imagens
    layout: "{year}"            # Imagens/2026/…
  - name: Contratos
    layout: "{issuer}"          # Contratos/Acme/…
```

`{year}` e `{month}` vêm da data do documento (senão da data do download,
senão do dia em que foi arquivado); `{issuer}` é a organização de onde o
documento vem, e a mesma empresa cai na mesma pasta (`Acme Inc.`, `ACME` e
`Acme Ltda` vão para `Acme`). Para levar o que já está organizado para um novo
layout, sem a IA:

```sh
flib reprocess --apply-layout --simulate   # mostra o que seria movido
flib reprocess --apply-layout              # pergunta, depois move; flib undo desfaz
```

Como os nomes são comparados, o que acontece sem emissor e os arquivos que
você mesmo moveu: [o guia](https://luizpereiradev.github.io/file-librarian/guide/#sub-folders-inside-a-category) (em inglês).

## Duplicados { #duplicates }

Um arquivo com o mesmo conteúdo de um que o flib já arquivou (o segundo
`report (1).pdf`, ou um novo download de algo que está em `Trabalho`) é movido
para `_Duplicates` (`_Duplicados` em pt-BR) dentro da pasta organizada, com o
próprio nome. Ele nunca é apagado e não é enviado à IA, então não custa nada:

```text
  dup     report (1).pdf  ->  _Duplicates/report (1).pdf  (same content as Work/report.pdf)
```

O flib nunca esvazia a pasta. `duplicates: leave` desliga esse
comportamento, e `duplicates_folder` renomeia a pasta. Como a cópia arquivada
é conferida antes, o desfazer, a busca e os órfãos:
[o guia](https://luizpereiradev.github.io/file-librarian/guide/#duplicates) (em inglês).

## Texto em imagens e PDFs escaneados (OCR) { #text-in-images-and-scanned-pdfs-ocr }

Capturas de tela, recibos fotografados e PDFs escaneados não têm camada de
texto. O flib lê o texto deles no seu Mac com o reconhecimento de texto do
próprio macOS (o framework Vision, executado pelo `osascript`, que todo Mac
tem): nada é instalado, nada é enviado a lugar nenhum para isso, e funciona na
execução agendada. O texto reconhecido passa então a ser o texto do arquivo,
como o de qualquer documento: ele é verificado em busca de segredos (uma
captura de tela de uma senha ou de uma chave de API torna o arquivo sensível,
e nada é enviado), `never_send` e `provider.max_chars_per_file` se aplicam, e
o arquivo pode ser renomeado. Todo provedor se beneficia, inclusive os que só
leem texto.

```yaml
ocr:
  enabled: true              # ligado por padrão
  languages: [pt-BR, en-US]  # padrão vem de `language`: en dá [en-US]
  max_pages: 3               # primeiras páginas lidas de um PDF sem camada de texto (1-20)
  min_chars: 40              # menos letras e dígitos que isso: uma foto, não um documento
```

Uma imagem com menos texto que `min_chars` (uma foto): com a [visão](#images-and-scanned-pdfs-vision) ligada o modelo a vê; caso
contrário, ela é classificada pelo nome e pelos metadados. O que acontece com
uma imagem com texto suficiente depende de ela ser ou não um documento:

- um PDF escaneado, ou uma imagem que é claramente um documento (pelo menos
  10 linhas e 300 letras e dígitos, cobrindo pelo menos um quinto da imagem:
  uma página escaneada ou fotografada), envia só o texto, mesmo com a visão
  ligada: é mais barato e passou pela verificação de segredos;
- qualquer outra imagem com palavras (um folheto, um pôster, um meme, uma
  captura de tela de conversa, uma foto com legenda, um cupom fiscal sobre a
  mesa) envia a imagem *e* o texto quando a visão está ligada: a imagem diz
  ao modelo o que é o arquivo, o texto o ajuda a ler as letras miúdas. Com a
  visão desligada, ou com um provedor que não lê imagens, o texto vai
  sozinho, mas o modelo é avisado de que ele foi encontrado em uma imagem,
  com o tamanho da imagem, quantas linhas e quanto dela é texto, para que um
  folheto seja julgado como folheto e não como um documento quebrado.

O reconhecimento leva cerca de um quarto de segundo por imagem ou página; o
primeiro em um Mac pode levar meio minuto enquanto o macOS prepara o modelo
dele. O `flib check-config` diz se o OCR funciona nesta máquina, e o
`flib inspect FILE` diz se o texto de um arquivo veio do OCR.

## Imagens e PDFs escaneados (visão) { #images-and-scanned-pdfs-vision }

Fotos não têm texto, então por padrão são classificadas só pelo nome e pelos
metadados, e mantêm o nome. Ligue a visão para deixar o modelo olhar para
elas:

```yaml
vision:
  enabled: true      # desligado por padrão
  max_image_px: 1568 # lado maior da imagem enviada, em pixels (256-2576)
  max_pdf_pages: 3   # primeiras páginas enviadas de um PDF sem camada de texto (1-20)
```

Imagens (`.jpg`, `.png`, `.heic`, `.webp`, `.gif`, `.tiff`, `.bmp`) são
convertidas para JPEG e reduzidas pelo `sips` do próprio macOS (nunca
ampliadas), e os metadados delas (EXIF, posição de GPS, dados da câmera) são
removidos antes do envio. Um PDF cujas páginas não têm texto tem as primeiras
`max_pdf_pages` páginas recortadas em um novo PDF, que é enviado como
documento. Como o modelo então vê o conteúdo, esses arquivos podem ser
renomeados como qualquer documento (`IMG_4512.HEIC` vira, por exemplo,
`2026-11-02_beach-at-sunset.HEIC`). Uma imagem com palavras vai junto com o
texto que o [OCR](#text-in-images-and-scanned-pdfs-ocr) encontrou nela, a
menos que seja claramente um documento, que vai só como texto. Se uma imagem
não puder ser convertida, ou o provedor não ler imagens, o arquivo é
classificado pelo texto reconhecido, se houver, ou pelos metadados, como com a
visão desligada.

O que cada provedor lê: `anthropic` lê imagens e PDFs escaneados; `ollama` e
`openai-compat` leem só imagens, e só com `provider.vision: true` (defina isso
quando o modelo for um modelo com visão); `claude-code` não lê nenhum dos
dois. Respostas dadas com visão ficam em cache separadas das respostas sem
ela, então ligar ou desligar a visão nunca reaproveita o outro tipo.

No modelo padrão, uma foto ou captura de tela custa cerca de US$ 0,0005 e um
escaneamento de três páginas cerca de US$ 0,001; veja
[Custos e limites](providers.md#costs-and-caps).

## Busca dentro dos arquivos { #search-inside-files }

`search.text` liga, e limita, a [busca dentro dos
arquivos](daily-use.md#search-inside-files):

| Opção | Padrão | O que faz |
| --- | --- | --- |
| `enabled` | `false` | Indexa as palavras de cada arquivo organizado, neste Mac, como marcas com chave ([o que é guardado](privacy.md#search-inside-files)) |
| `exclude` | `[]` | Padrões de nome cujo texto nunca é indexado (como `never_send`, que nem chega a ser lido) |
| `exclude_categories` | `[]` | Categorias cujos arquivos nunca têm o texto indexado (sem diferenciar maiúsculas; para um arquivo em revisão, a categoria que a IA sugeriu) |
| `max_pages` | `50` | Páginas de um PDF que o `flib reindex` lê (1 a 200); uma execução lê as 20 de sempre |
| `backfill_seconds` | `60` | Depois de cada execução, arquivos antigos são lidos por este tempo (no máximo 10 no modo watch); `0` os deixa para o `flib reindex` |
| `mcp` | `true` | Para uma versão futura: o servidor MCP ainda não procura no texto, diga isto o que disser |

Um padrão ou uma categoria adicionados depois tiram o texto desses arquivos do
índice na próxima execução ou no próximo `flib reindex`.

## Todas as opções { #every-option }

O exemplo comentado, como está no repositório: todas as opções, com o padrão
e o que cada uma faz. Os comentários do arquivo estão em inglês.

```yaml
--8<-- "config.example.yaml"
```
