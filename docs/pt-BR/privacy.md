# Privacidade e segurança

O flib lê seus arquivos pessoais todo dia, sem ninguém olhando. Esta página
diz exatamente o que ele lê, o que sai do seu Mac e para quem, o que nunca sai
e como ele mantém seus arquivos seguros. A
[arquitetura](https://luizpereiradev.github.io/file-librarian/architecture/) (em inglês)
traz o projeto completo.

## Como seus arquivos são mantidos seguros { #how-your-files-are-kept-safe }

**A IA só decide; quem move os arquivos é código determinístico.** O modelo
devolve dados (uma categoria, um nome, uma descrição), nunca um caminho sobre o
qual possa agir. Uma categoria fora da sua lista, uma resposta malformada ou
uma confiança baixa nunca viram ação: o arquivo vai para a revisão.

- **Nada é apagado e nada é sobrescrito.** Um nome ocupado ganha o próximo
  número livre, e a própria renomeação se recusa a substituir um arquivo. As
  pastas que o flib cria recusam links simbólicos no caminho, então um arquivo
  nunca é levado para fora da sua pasta organizada. A única remoção: em outro
  volume, o item é copiado, o SHA-256 da cópia é conferido com o do original,
  e só então o original é removido (atributos estendidos como a origem do
  download e as tags do Finder, permissões e datas vão junto); se algo não
  bater, o original fica. Discos exFAT e FAT não conseguem renomear sem
  substituir, então o flib não move nada para eles.
- **Ele anota o que vai fazer antes.** Cada movimentação é registrada como
  *planejada* antes de acontecer e *feita* depois; depois de um travamento ou
  queda de energia, a próxima execução a completa ou deixa o arquivo onde
  estava.
- **Toda execução pode ser desfeita.** O `flib undo` percorre as
  movimentações de uma execução de trás para frente, confere o hash de cada
  arquivo e pula (e lista) os que você editou ou moveu desde então, ou cujo
  lugar antigo está ocupado.
- **Nenhuma outra conta consegue levar o flib às suas pastas.** Uma entrada
  alcançada por uma pasta que outra conta possui ou pode alterar não é lida, e
  um desfazer devolve um item só para a mesma pasta de onde ele veio, por um
  descritor dela, também entre volumes. Num disco que não guarda donos (FAT,
  exFAT, NTFS, ou um volume configurado para ignorar a propriedade) toda pasta
  parece sua, então essa verificação não vale ali e uma pasta trocada num
  disco assim não é detectada: qualquer conta neste Mac pode mudar o que está
  nele ([detalhes](configuration.md#more-than-one-inbox)).
- **O que ele não consegue ler, ele deixa.** Nada é baixado do iCloud:
  arquivos só na nuvem, e pastas com algum assim dentro, são pulados e
  listados até você baixá-los; o `flib reconcile` e o `flib inspect` não os
  leem, e o `flib undo` e o `flib fix` deixam um já organizado onde está,
  pedindo que você o baixe no Finder. Arquivos que o Mac protege enquanto está
  bloqueado e pastas ilegíveis também são pulados e listados.
- **Segredos ficam onde estão.** Arquivos com nomes de credenciais ou com
  segredos no conteúdo nunca são enviados à IA e nunca são movidos; padrões
  de `never_send` enviam só metadados. A busca por segredos lê [o que o flib
  lê de um arquivo](#what-the-secret-scan-covers); um arquivo que ele não
  conseguiu ler vai para a revisão em vez de ser organizado.

## O que sai do seu Mac { #what-leaves-your-mac }

O índice, os logs e o relatório do `flib doctor` ficam no seu Mac. O que sai
dele depende do provedor e de dois recursos opcionais. Com o
[`by-type`](providers.md#no-ai-by-type) não há IA: os arquivos são separados pela
extensão, neste Mac, e nada é enviado para isso. Só a busca por significado envia
algo nesse caso, se você a ligar com um servidor em outro lugar.

**Para cada arquivo classificado**, um provedor de IA recebe:

- o nome, a extensão, o tamanho, a data do download e o endereço de onde
  ele foi baixado, sem a parte depois de `?` ou `#`, sem nome de usuário, e
  com o que no caminho parecer um token ou um identificador substituído
  (`[token]`, `[email]`, `[id number]`...), também um que ocupa uma parte
  inteira do caminho entre barras ou vem codificado duas vezes com `%`: um
  link de download pré-assinado é uma chave para o próprio arquivo. Para um link de um site de compartilhamento
  (Dropbox, Box, Google Drive, OneDrive, WeTransfer, iCloud…), e para um
  arquivo que casa com `never_send`, só o site (`https://banco.example`);
- no máximo `provider.max_chars_per_file` caracteres do texto (4.000 por
  padrão) ou, no caso de uma pasta, os nomes de até 100 arquivos dentro dela.
  Num e-mail, esse texto começa com o assunto, a data, os nomes de
  remetentes e destinatários e os domínios dos endereços deles (nunca a parte
  antes do `@`), e os nomes dos anexos; o corpo vem em seguida, como está,
  como o texto de qualquer documento;
- para uma imagem ou um PDF sem camada de texto, o texto que o
  [OCR](configuration.md#text-in-images-and-scanned-pdfs-ocr) reconheceu
  nele, como o texto de qualquer documento. O reconhecimento roda no seu Mac;
  o texto passa pela busca de segredos antes de qualquer envio;
- para uma imagem cujo texto foi reconhecido, o tamanho em pixels, quantas
  linhas de texto ela tem e quanto dela essas linhas ocupam;
- só com `vision.enabled` (desligado por padrão): para uma imagem, a própria
  imagem, reduzida a `vision.max_image_px` e sem os metadados, a menos que o
  OCR tenha concluído que é uma página de texto (aí vai só o texto); para um
  PDF sem camada de texto, as primeiras `vision.max_pdf_pages` páginas,
  quando o OCR encontrou pouco ou nenhum texto. A detecção de segredos lê
  texto, não pixels, então o que o OCR não conseguiu ler vai como está.
  Mantenha esses arquivos de fora com `never_send`;
- suas correções de categoria mais recentes (no máximo
  `provider.max_examples`): para cada uma, se era um arquivo ou uma pasta, a
  extensão e a categoria antes e depois. Nunca uma descrição, um nome ou
  qualquer outra coisa que veio do arquivo ou da IA que o leu (um arquivo não
  pode escrever as instruções com que todos os arquivos seguintes são
  classificados), e nunca de arquivos que casam com `never_send` ou marcados
  como sensíveis.

Arquivos de uma entrada com `category` fixa não são enviados, a não ser que
essa entrada dê nome a eles pelo que mostram
([`name: content`](configuration.md#more-than-one-inbox)): aí cada um com
texto reconhecido, ou com uma imagem que o provedor lê com a visão ligada, é
enviado como acima para ganhar um nome, e a categoria continua a da entrada.

**Para onde vai, por provedor:**

| Provedor | Recebe o que está acima | Imagens (com vision) | Páginas de PDF escaneado (com vision) |
| --- | --- | --- | --- |
| `anthropic` | a API da Anthropic | sim | sim |
| `claude-code` | a Anthropic, pela CLI `claude` (o texto pela entrada dela e por um arquivo que só você pode ler, nunca pela linha de comando, que outras contas do Mac conseguem ver) | nunca | nunca |
| `openai-compat` | o servidor em `provider.base_url` | só com `provider.vision: true` | nunca |
| `ollama` | o modelo neste Mac (nada sai dele), a menos que `base_url` aponte para outro lugar ou o modelo seja um modelo de nuvem do Ollama (`gpt-oss:120b-cloud`, `…:cloud`): o Ollama envia esses para ollama.com | só com `provider.vision: true` | nunca |
| `by-type` | ninguém: sem IA, sem conexão para separar os arquivos | nunca | nunca |

**Em toda requisição**, o software que a faz se identifica nos cabeçalhos:
`User-Agent: file-librarian/<versão>` para `openai-compat`, `ollama` e o
servidor de embeddings; para `anthropic`, o `User-Agent` e os cabeçalhos
`X-Stainless-*` do SDK da Anthropic (linguagem, versão do SDK, sistema
operacional, arquitetura do processador, implementação e versão do Python,
número de repetições); para `claude-code`, o que a CLI `claude` mandar. Nenhum
deles tem o seu nome, um caminho ou o conteúdo de um arquivo.

O reconhecimento de texto (OCR) nunca sai do seu Mac: o macOS lê o texto
localmente, e só esse texto segue, como acima.

**Recursos opcionais:**

- A [busca por significado](daily-use.md#search-by-meaning-optional)
  (desligada por padrão) envia os nomes, as categorias, as tags e as
  descrições do índice (nunca conteúdo, nunca um arquivo sensível ou de
  `never_send`) e suas buscas por significado para
  `search.semantic.base_url`: por padrão, o Ollama neste Mac, então nada sai
  dele a menos que você aponte para outro lugar (ou escolha um modelo de
  embeddings de nuvem).
- O [servidor MCP](mcp.md) só responde às perguntas de um assistente, a menos
  que você o deixe mudar arquivos (`mcp.read_only: false`). Ele entrega
  nomes, categorias, descrições, tags e os campos que a IA leu, nunca
  conteúdo de arquivo, nunca um arquivo sensível e, do endereço de download,
  só o site. O que o assistente faz com isso é com ele: um assistente na
  nuvem, como o Claude, envia isso ao provedor dele como qualquer outra coisa
  da conversa.

`flib check-config` e `flib doctor` dizem `fully local: yes`, ou listam o que
sai do Mac e para onde (o pedido de classificação com `anthropic`,
`claude-code`, um servidor remoto ou um modelo de nuvem do Ollama; o texto do
índice com embeddings remotos ou de nuvem).

## Arquivos sensíveis e `never_send` { #sensitive-files-and-never_send }

Dois tipos de arquivo são tratados de forma diferente, com qualquer provedor:

- **Que casam com `never_send`:** só os metadados acima são enviados, nunca o
  conteúdo, e do endereço de download só o site. Uma pasta movida como um item
  só que casa envia o nome e o tamanho dela, não os nomes de dentro. Uma
  pasta, um arquivo compactado ou um e-mail com um nome dentro que casa (um
  arquivo, uma pasta no caminho dele, um anexo: `laudos/exame-….pdf` num
  `.zip` com `never_send: ["*exame*"]`) é tratado do mesmo jeito, por inteiro.
  Adicione `"*.eml"` para que mensagens de e-mail enviem só os metadados.
- **Nomes de credenciais ou segredos no conteúdo:** nada é enviado, o arquivo
  fica onde está e o índice registra só que ele é sensível, e por quê.
    - **Nomes.** Arquivos de credenciais (`id_rsa`, `*.pem`, `.env`,
      `client_secret_<id>.json`, `token.json`, `secrets.json`/`.yaml`,
      `kubeconfig`, `*.tfstate`, `*.tfvars`...), e nomes que dizem guardar
      senhas ou material de recuperação, como palavras inteiras, em
      maiúsculas ou minúsculas: `password(s)`, `passwd`, `2fa`, `senha(s)`,
      `contraseña(s)`, `mot(s) de passe`, `Passwort`/`Passwörter`,
      `recovery code(s)`, `backup code(s)`, `seed phrase`, `private key`,
      `recovery key`, `bitwarden export`, `logins.csv`, `client secret(s)`,
      `api key(s)`, `access token`, `refresh token`, `secret key`. Não são
      pegos: `1Password-8.10.dmg`, um nome hexadecimal com `2fa` dentro, e
      instaladores (`.dmg`, `.pkg`, `.app`…) só pelo nome.
    - **Dentro de pastas, arquivos compactados e e-mails.** Uma pasta conta
      pelo próprio nome e por até 100.000 nomes dentro dela (não só os 100 que
      seriam enviados); um arquivo compactado, por até 100.000 nomes da lista
      dele, e um tarball comprimido, pelos que os primeiros 64 MB
      descomprimidos alcançam; um e-mail, pelos nomes dos anexos. Um `.zip` com
      `id_rsa` fica onde está, como a pasta ficaria. Um arquivo compactado
      dentro de outro não é aberto.
    - **Senhas no texto.** `password: …`, `Gmail password: …`,
      `senha do banco: …`, `contraseña: …`, `Passwort = …`,
      `mot de passe : …`, `pwd = …`, `pass: …` ou `PIN: 1234` contam quando o
      que vem depois parece uma senha (uma palavra com um dígito ou um
      símbolo, não um caminho, um link, código ou uma fileira de `*`) ou tem
      de quatro a oito dígitos. As palavras contam em qualquer ponto da linha
      (`User: maria  Password: …`), com até três palavras antes do `:`;
      `pass` e `PIN` só no começo da linha (um cartão de embarque não é uma
      senha), e nunca `PWD=`. Uma linha sobre uma senha, com uma data ou um
      número depois do `:` (`Password expires: 2026-12-01`,
      `Password length: 12345678`), não conta, nem uma data inteira ou um
      horário ISO (`Senha: 2026-12-01`, `Senha alterada em:
      2026-12-01T14:02:00Z`); qualquer outro valor conta (`Senha: 19850312`).
      Um valor só de letras (`senha: abcdefgh`) não é pego, para não pegar
      frases; só `password`/`passwd` como chave no começo da linha aceitam
      qualquer valor de oito caracteres ou mais.
      Um segredo sob uma chave entre aspas (`"client_secret": "…"`) é achado
      em qualquer lugar, mesmo numa única linha longa de JSON.
    - **Um falso alarme** ("password reset guide.pdf") também fica no lugar:
      renomeie-o, ou ponha-o em `sensitive.allow_names`, e a próxima execução
      o olha como qualquer arquivo (um segredo no conteúdo o mantém sensível,
      seja qual for o nome).
    - O `flib status --sensitive` lista todo arquivo deixado no lugar e por
      quê, só no seu terminal (nunca no `flib doctor`, numa notificação ou no
      servidor MCP), e qualquer cópia de um deles esperando numa entrada: o
      flib deixa essa cópia onde está, e nunca separa como duplicado um
      arquivo com nome de credencial.
- **Arquivos organizados antes de uma regra existir.** Essas regras crescem
  entre versões, e nada relê a biblioteca sozinho depois de uma atualização. O
  `flib reprocess` lê de novo todo arquivo da biblioteca que examina: um que as
  regras de hoje consideram sensível não é enviado, fica onde está e passa a
  ser marcado como sensível, então a busca e o servidor MCP param de listá-lo
  (`--simulate` não muda nada). O `flib status` avisa quando há arquivos
  organizados sob regras antigas, até um reprocessamento da biblioteca inteira
  ler cada arquivo (um só no iCloud, bloqueado, alterado ou sumido mantém o
  aviso). Para o servidor MCP, um arquivo sensível nem está no índice.

### O que a busca por segredos cobre { #what-the-secret-scan-covers }

A busca vê o que o flib lê de um arquivo, e nada mais: os primeiros 256.000
caracteres do texto, as primeiras 20 páginas de um PDF (as lidas em 5
segundos), um arquivo sem leitor para o seu formato quando tem até 1 MB, os
nomes da lista de um arquivo compactado (um tarball compactado quando tem
até 512 MB, e os nomes que os primeiros 64 MB descompactados alcançam). Um
segredo mais adiante, ou num arquivo maior que esses limites, não é visto:
esse arquivo é organizado como qualquer outro (o conteúdo continua sem ser
enviado além do trecho do provedor). Um PDF ou um documento do Office
protegido por senha é organizado pelo nome e pelos metadados,
com a nota "protegido por senha: organizado pelo nome; o flib não conseguiu
olhar dentro": nada dentro dele pode ser lido, então nada dentro dele é
enviado. Uma leitura que passa de 15 segundos (muitas vezes um Mac ocupado)
falha e é tentada de novo nas próximas execuções; se ainda for lenta demais
na última tentativa, o arquivo vai para a pasta de revisão. O mesmo vale para
um arquivo em que o leitor falhou (um documento danificado) e que também não
é texto simples: ele nunca foi verificado, então espera na revisão com o
motivo "o flib não conseguiu ler este arquivo, então não pôde verificar se ele
tem segredos", e nada do conteúdo é enviado. Um arquivo cujo leitor falhou mas
que é texto simples é verificado como texto bruto.

Uma captura de tela de uma senha ou de uma chave de API também conta: o texto
que o [OCR](configuration.md#text-in-images-and-scanned-pdfs-ocr) reconhece
numa imagem passa pela mesma busca de segredos antes de qualquer envio. A
interface nunca lista nem age sobre um arquivo sensível, e a busca os conta
sem dizer o nome.

## O que o flib lê { #what-flib-reads }

| Formato | O que é lido |
| --- | --- |
| PDF | a camada de texto (primeiras 20 páginas); num PDF escaneado, o texto que o [OCR](configuration.md#text-in-images-and-scanned-pdfs-ocr) reconhece nas 3 primeiras páginas, no seu Mac |
| Word, Excel, PowerPoint (`.docx`, `.xlsx`, `.pptx` e as versões com macro) | o texto; numa planilha, os nomes das abas e o texto das células |
| Texto simples, Markdown, CSV, JSON, YAML, HTML, legendas e código-fonte | o texto |
| E-mail (`.eml`) | assunto, data, remetente e destinatários (só nomes e domínios), nomes dos anexos e o corpo (texto simples ou, se não houver, o texto do HTML) |
| Arquivos compactados (`.zip`, `.tar.gz` e outros tarballs) | a lista de nomes dentro; nada é descompactado |
| Pastas e pacotes `.app` | os nomes de até 100 arquivos dentro; o nome e a versão de um app |
| Imagens | o texto que o [OCR](configuration.md#text-in-images-and-scanned-pdfs-ocr) reconhece nelas, no seu Mac; numa foto com pouco ou nenhum texto, nada, a menos que [vision](configuration.md#images-and-scanned-pdfs-vision) esteja ligado |
| Qualquer outra coisa (`.doc`, vídeos, instaladores...) | nada: classificado pelo nome e pelos metadados |

No máximo `provider.max_chars_per_file` caracteres (4.000 por padrão) do texto
são enviados. Um arquivo danificado ou protegido por senha também é
classificado pelo nome e pelos metadados (um danificado espera na revisão: veja
[o que a busca por segredos cobre](#what-the-secret-scan-covers); um `.doc`
antigo renomeado para `.docx` conta como danificado). Para adicionar um formato, veja
[como adicionar um extrator](https://luizpereiradev.github.io/file-librarian/adding-an-extractor/) (em inglês).

## O que o índice guarda { #what-the-index-stores }

Para cada arquivo: o nome e o caminho originais e atuais, o tamanho, o hash do
conteúdo, a categoria, o status e o que a IA escreveu sobre ele (uma descrição
de 1 a 3 frases, algumas tags, a confiança e por que manteve ou trocou o
nome), além do diário de movimentações e correções por trás do `flib undo`.
Nunca o conteúdo do arquivo (com a [busca dentro dos
arquivos](#search-inside-files) ligada, marcas das palavras dele, descritas
abaixo). Essa descrição é o que o `flib search`, o
`flib inspect` e as ferramentas MCP mostram, e o que a busca por significado
transforma em embeddings, por isso ela é mantida livre de identificadores
pessoais de duas formas:

- A IA é instruída a dizer o que um arquivo *é* sem copiar identificadores
  dele: nada de números de telefone, endereços de e-mail, números de
  documento, de identidade ou fiscais, números de conta bancária ou de
  cartão, chaves de pagamento, endereços, placas de carro ou nomes completos
  de pessoas físicas (nomes de organizações, produtos e figuras públicas são
  permitidos). O nome de arquivo proposto segue a mesma regra.
- Antes de guardar qualquer coisa, o flib troca o que ainda parece um
  identificador por um marcador: `(00) 90000-0000` vira `[phone]`,
  `user@example.com` vira `[email]`, e CPF, CNPJ, cartão, IBAN e outros
  números longos viram `[id number]`, `[card number]` ou `[account number]`
  (segredos viram `[secret]`). Datas, valores, números de versão e anos não
  são tocados. Num nome proposto, o identificador é removido. Nomes de
  pessoas e endereços não podem ser distinguidos de outras palavras por um
  padrão: para eles, vale só a instrução à IA.

`privacy.descriptions: verbatim` desliga a segunda etapa (a instrução
continua). O `flib reprocess --scrub-descriptions` limpa descrições guardadas
sem a IA ([como](https://luizpereiradev.github.io/file-librarian/guide/#cleaning-stored-descriptions), em inglês),
cache de classificação e embeddings incluídos; até você desfazê-lo (só no
terminal), o diário de desfazer guarda o texto antigo, que não aparece em
lugar nenhum. O `flib doctor` nunca inclui
descrições nem tags.

A descrição também é gravada no próprio arquivo arquivado, como
[comentário do Spotlight](configuration.md#spotlight-comments), então vai
junto quando você copia, envia por AirDrop ou compacta o arquivo;
`spotlight.comment: false` desliga isso. O `flib reprocess
--scrub-descriptions` limpa esses comentários também, e a cópia de cada um
registrada com a movimentação que o gravou.

O `flib status`, o item da barra de menus e a notificação periódica não dizem
o nome de nenhum arquivo, porque a barra de menus fica visível para qualquer
um que olhe sua tela e as notificações aparecem na tela de bloqueio.

### Busca dentro dos arquivos { #search-inside-files }

Desligada, a não ser que você ligue `search.text.enabled`
([como](daily-use.md#search-inside-files)). Com ela ligada, o índice não
guarda texto legível: guarda *marcas* das palavras, que só o seu Mac consegue
produzir.

**O que é lido.** O texto que uma execução já lê para procurar segredos (as
primeiras 20 páginas de um PDF, veja [o que o flib lê](#what-flib-reads)); o
`flib reindex` lê os arquivos organizados antes, até `search.text.max_pages`
páginas. Tudo neste Mac, pela mesma verificação de segredos. Nada novo é
enviado a lugar nenhum: o pedido ao provedor de IA é idêntico, byte a byte,
com a opção ligada ou desligada (um teste garante isso).

**O que é guardado.** Para cada página, slide ou parte de um arquivo, uma
lista de marcas, sem ordem. Uma marca é a palavra, em minúsculas e sem
acentos, passada por HMAC-SHA256 com uma chave secreta e cortada em 8 bytes.
A chave são 32 bytes aleatórios nas suas Chaves de login (serviço
`file-librarian`, conta `text-index-key`): nunca no `library.db`, na
configuração, num log, num relatório do `flib doctor` nem em nada mais que o
flib escreva. Um plural ganha também a marca do singular, achado só pela
terminação (`contratos` -> `contrato`, `ações` -> `ação`). Nenhuma marca para
pedaço de palavra, nenhuma posição, nenhuma contagem, nenhum texto. Palavras
com menos de 3 letras e cerca de 230 das mais comuns do português e do inglês
não são guardadas; texto sem espaços entre as palavras (chinês, japonês,
tailandês) fica como longas sequências de caracteres
([como a busca casa](daily-use.md#search-inside-files)). Nunca são indexados:
arquivos deixados no lugar como sensíveis, nomes que parecem credenciais,
`never_send`, os padrões de `search.text.exclude`, as categorias de
`search.text.exclude_categories`, um arquivo em que a verificação encontra um
segredo, pastas, e texto lido só para a verificação de segredos.

Além das marcas, o banco guarda, para cada arquivo organizado cujo texto foi
examinado: se ele foi indexado por inteiro, em parte ou não (sem motivo para
um arquivo deixado de fora, para não dizer qual arquivo tinha algo parecido
com um segredo), quantos caracteres foram lidos, se vieram do reconhecimento
de texto (OCR), quantas páginas ou slides o arquivo tem, quais deles têm
palavras (os números) e quando ele foi lido.

**O que uma cópia só do `library.db` mostra** (um backup, uma cópia do Time
Machine, uma cópia enviada a alguém):

- quais arquivos e páginas tiveram texto indexado, quando, quantos caracteres,
  e quantas marcas cada página tem (mais ou menos quantas palavras diferentes
  ela contém);
- quais páginas e arquivos têm uma marca em comum: a mesma palavra, sem dizer
  qual. Dois arquivos que citam o mesmo nome ou número podem ser ligados;
- as palavras mais comuns, para quem tiver uma amostra de documentos
  parecidos e ordenar as marcas por quantos arquivos as têm. Medido em
  documentos sintéticos (10.000 arquivos, com a amostra de quem ataca tirada
  da mesma mistura): 9 das 10 marcas mais frequentes, e metade das 100
  primeiras, ficaram a até 5 posições da sua palavra (3 das 10 e 12 das 100
  exatamente);
- que duas marcas são um plural e o seu singular: onde o plural está, a marca
  do singular também está;
- **qualquer palavra que alguém tenha conseguido plantar.** As marcas são as
  mesmas para a mesma palavra em todo arquivo. Quem conseguir pôr um arquivo
  escolhido por ele nos seus Downloads (um download que uma página inicia
  sozinha, um anexo que você salva) e depois obtiver uma cópia do
  `library.db` sabe quais palavras aquele arquivo tinha: cada página dele dá
  as marcas dessas palavras, e daí todos os outros arquivos e páginas que têm
  alguma delas. Uma página plantada com nomes, números de conta ou endereços
  que ele imagina que você tenha é um jeito de descobrir quais dos seus
  arquivos os contêm, sem a chave. Para deixar um tipo de arquivo
  inteiramente fora do índice, cite-o em `search.text.exclude` (ou a
  categoria dele em `search.text.exclude_categories`).

Ela não mostra o texto, a ordem das palavras nem o tamanho de uma palavra;
uma palavra que não está entre as mais comuns nem foi plantada continua sendo
só uma marca.

**O que o `library.db` e a chave juntos mostram.** Quem tiver os dois pode
testar se uma palavra inteira está numa página, então um dicionário de
palavras, nomes e números encontra quais deles cada página tem, sem a ordem.
Uma palavra fora da lista (um nome incomum, um número longo) precisa ser
adivinhada inteira: não há marcas parciais para montá-la, embora formatos
curtos ou conhecidos de número possam ser testados um a um. Ter os dois em
geral significa usar a sua conta desbloqueada no Mac, que já abre os próprios
arquivos; um backup do Time Machine guarda os dois, com as Chaves trancadas
pela sua senha de login.

**Como apagar.** As marcas de um arquivo são apagadas quando ele deixa a
biblioteca (desfeito, sumido, sensível, duplicado) ou quando o conteúdo muda,
com a opção ligada ou não: quando essa mudança é gravada, o flib zera o espaço
que elas ocupavam, reescreve a tabela de marcas sem elas e esvazia o log de
escrita antecipada. Um padrão de `never_send` ou de `search.text.exclude`
adicionado depois tira as marcas de um arquivo na próxima execução ou no
próximo `flib reindex` com a opção ligada; com ela desligada, elas ficam até
lá, ou até o `--forget-text`. Se outro flib estiver lendo o banco nesse
momento (a interface, um cliente MCP), as marcas removidas ficam no arquivo
do banco e no log até que um checkpoint seguinte limpe os dois. Só o `flib reindex --forget-text` garante: ele apaga tudo e a
chave, sobrescreve o que foi liberado, refaz o arquivo do banco e esvazia o
log de escrita antecipada, e avisa quando outro programa impediu que o log
fosse esvaziado ou quando as Chaves não puderam ser alteradas (nesse caso,
feche o `flib ui` e os clientes MCP, desbloqueie as Chaves e rode de novo).
Desligue também `search.text.enabled`, ou a próxima execução indexa de novo.
Um `flib ui` aberto nesse meio-tempo descarta a cópia da chave que guarda na
memória na próxima busca, ou quando termina.
Cópias do `library.db` no Time Machine guardam as marcas até esses backups
expirarem. Desinstalar o flib deixa o `library.db` em
`~/Library/Application Support/file-librarian`; apagar essa pasta o remove.

O `flib inspect` diz quanto de um arquivo está indexado (páginas, caracteres,
quando), nunca quais palavras; o `flib status` e o `flib doctor` dão só
contagens. A página Busca da interface procura com ele como o `flib search` e
mostra só onde um arquivo casou (o número da página, nunca o texto); ela lê a
chave enquanto o Keychain está desbloqueado, nunca cria uma, e a guarda na
memória até a sessão terminar (ou até uma busca encontrar a opção desligada ou
o índice apagado). O servidor MCP não usa o índice de texto.

## Nada sai deste Mac { #nothing-leaves-this-mac }

```sh
flib init --local
```

configura o flib para que nenhum arquivo, nome ou busca saia do seu Mac:

| O quê | Onde roda |
| --- | --- |
| Classificar arquivos | `gemma4:e4b` no [Ollama](https://ollama.com), neste Mac |
| Texto em imagens e PDFs escaneados | o reconhecimento de texto do próprio macOS (ligado por padrão) |
| Busca por significado | `embeddinggemma` no Ollama, neste Mac |
| O índice, os logs, o histórico de desfazer | a pasta do flib, como sempre |

Ele nunca usa um modelo de nuvem do Ollama (se você escolher um depois, o
`flib check-config` avisa que sai). Se o Ollama não estiver instalado ou
rodando e o Homebrew estiver neste Mac, ele oferece, cada um com uma pergunta
própria cujo padrão é não e dizendo antes o que rodaria:

- `brew install --formula ollama`: o Ollama, um programa separado que não é
  deste projeto (remova com `brew uninstall ollama`);
- `brew services start ollama`: um serviço do Homebrew, para o Ollama ficar
  rodando em segundo plano e abrir em todo login até
  `brew services stop ollama` (a execução diária precisa dele depois que o
  terminal fecha).

Com uma configuração já existente, ele pergunta primeiro se deve
substituí-la, para nada ser instalado para uma configuração que você mantém.
Ele roda só o `brew` do próprio Homebrew (`/opt/homebrew/bin/brew` ou
`/usr/local/bin/brew`, nunca um achado no `PATH`) e espera até um minuto o
Ollama responder. Se você disser não, uma etapa falhar ou você interromper o `init`,
ele diz o que ficou instalado ou rodando e como desfazer, e não grava nenhuma
configuração nova para o modo local. Com `--yes`, ou sem terminal, ele nunca
instala nem inicia o Ollama: diz o que rodar e para. Depois oferece baixar os
dois modelos (cerca de 10 GB; padrão não), grava a configuração e roda o teste
de sempre. O Ollama e os modelos são verificados pelo Homebrew e pelo Ollama,
não pelo flib: a [quarentena e os hashes travados](https://github.com/luizpereiradev/file-librarian/blob/main/SECURITY.md#supply-chain)
(em inglês) cobrem só os pacotes Python do próprio flib.

**O que esperar.** No corpus sintético de testes do flib
([qualidade](https://luizpereiradev.github.io/file-librarian/quality/#local-models-92), em inglês),
o `gemma4:e4b` põe 92% dos itens numa categoria certa em inglês e 97% em
português, contra 99% e 100% do padrão hospedado, e manda para a revisão 7 dos
9 itens que precisam de uma pessoa, contra 9 de 9; erra emissores e datas de
documento com mais frequência. Cerca de 20 arquivos por minuto num M3 Pro, sem
custo. Espere corrigir mais no começo: `flib simulate` antes da primeira
execução, e uma olhada na pasta de revisão.

**Hardware.** Apple silicon com 16 GB de memória ou mais, e cerca de 10 GB de
disco. O modelo precisa de uns 9,5 GB carregado, chegando a uns 17 GB numa
execução longa; com 16 GB o macOS vai usar swap numa primeira execução grande.
A visão fica desligada neste modo; o reconhecimento de texto lê as imagens.

Ser local não relaxa mais nada: arquivos que casam com `never_send` continuam
enviando só os metadados, e arquivos com nome de credencial ou segredos
continuam nunca sendo enviados
([Ollama](providers.md#a-local-model-with-ollama-ollama)).

## A interface (`flib ui`) { #the-interface-flib-ui }

O `flib ui` é um servidor web no seu Mac que só você deveria conseguir usar,
enquanto você o usa. Ele é feito para resistir a uma página web aberta em
qualquer navegador do Mac, a outra máquina na rede, a outras contas do Mac, a
outros programas escutando no loopback e a qualquer coisa que leia logs,
histórico do shell ou a barra de endereços; não a um programa rodando como
você, que já pode fazer tudo o que você pode.

- **Só este Mac o alcança**, no endereço de loopback. Ele termina depois de 10
  minutos sem uso, com **Encerrar sessão**, ou com Ctrl-C.
- **Cada sessão tem um endereço próprio**,
  `http://flib-<aleatório>.localhost:<porta>/`, para que outros programas
  escutando no Mac nunca recebam o cookie dela, mesmo que uma página faça o
  navegador visitá-los. Num Mac que não resolve nomes `.localhost` para ele
  mesmo, o `flib ui` avisa e serve em `127.0.0.1`, onde eles poderiam.
  Trate esse endereço como a própria sessão enquanto ela durar: ele fica na
  barra de endereços e no histórico, nunca numa linha de comando, e no
  terminal só no link do `--no-browser`.
- **A chave da sessão passa por um arquivo que só você pode ler**, nunca pela
  linha de comando, que outras contas veem. O terminal diz "session started"
  quando ela é usada; um segundo uso, por algo sem a sua sessão, encerra o
  `flib ui` com um aviso.
- **Suas buscas ficam fora do histórico**: vão no formulário, nunca no
  endereço; Abrir e Mostrar no Finder enviam o número do arquivo no índice,
  nunca um caminho.
- **Abrir é só para documentos.** Um app, um script, um instalador, um local
  da web, um `.doc`/`.xls`/`.ppt` antigo ou um arquivo configurado para abrir
  com um app próprio recebe só Mostrar no Finder.
- **Nada é carregado da internet**: só a biblioteca padrão do Python e
  arquivos que vêm com o flib.
- **Organizar agora pergunta antes.** Com um provedor que não está neste Mac,
  ele diz para onde cada arquivo novo vai e o que vai junto, e não envia nada
  até você apertar **Enviar e organizar**. A página não escolhe outras pastas,
  outro provedor nem outros limites: a execução usa as suas configurações
  salvas.

O `--no-browser` mostra a própria chave, num link: ela fica no histórico do
terminal e do navegador, e qualquer um que veja sua tela ou esse histórico
poderia usá-la antes. Ela funciona uma vez, e um segundo uso encerra o
servidor, mas prefira o padrão. O modelo de ameaças, defesa por defesa, está
na [arquitetura](https://luizpereiradev.github.io/file-librarian/architecture/#the-interface-flib-ui) (em inglês).

## Relatórios de bug sem os seus dados { #bug-reports-without-your-data }

O `flib doctor` deixa a chave de API totalmente de fora e substitui nomes de
arquivos, pastas, e-mails, URLs e tudo o que parecer um segredo. Leia antes de
anexar: a remoção é cuidadosa, não infalível.
[Solução de problemas](troubleshooting.md#the-doctor-report) lista o que é
removido.
