# Provedores

`provider.name` escolhe quem classifica: uma IA, ou nenhuma
([`by-type`](#no-ai-by-type) separa os arquivos pela extensão). Toda IA recebe
o mesmo prompt e a mesma validação: uma categoria fora da sua lista faz o
arquivo falhar.
[Privacidade e segurança](privacy.md#what-leaves-your-mac) diz o que cada um
recebe.

| Provedor | Roda em | Chave | Custo | Lê imagens | Lê PDFs escaneados |
| --- | --- | --- | --- | --- | --- |
| `anthropic` (padrão) | a API da Anthropic | chave de API | por token, com limite | com vision | com vision |
| `claude-code` | sua assinatura do Claude, pelo `claude` | nenhuma | o uso do seu plano | não | não |
| `ollama` | um modelo neste Mac | nenhuma | nada | com `provider.vision` | não |
| `openai-compat` | qualquer servidor compatível com OpenAI | opcional | por token, aos preços que você informar | com `provider.vision` | não |
| `by-type` | sem IA: uma tabela de extensões | nenhuma | nada | não | não |

## Anthropic (`anthropic`, o padrão) { #anthropic-anthropic-the-default }

```yaml
provider:
  name: anthropic
  model: claude-haiku-5-5    # rápido e barato; claude-sonnet-5-5 ou claude-opus-5-5 para arquivos mais difíceis
```

`provider.api_key_source: auto` (o padrão) pega a chave do primeiro lugar
onde encontrar uma:

1. `ANTHROPIC_API_KEY` no ambiente;
2. o Keychain do macOS (`flib key set`; `flib key status` mostra qual está em
   uso);
3. o arquivo `.env` indicado em `provider.env_file`, se você definir um.

Execuções agendadas não veem o ambiente do seu shell, então o Keychain é a
opção mais fácil para elas. `api_key_source: environment`, `keychain` ou
`env_file` usa só um lugar. A chave nunca vai no arquivo de configuração. Cada
provedor guarda a própria chave: `flib key set --provider openai-compat` grava
uma entrada separada no Keychain, que nunca substitui a da Anthropic.

## Sua assinatura do Claude (`claude-code`) { #your-claude-subscription-claude-code }

Se você já usa o Claude Code, o flib pode classificar por ele em vez da API,
sem chave de API:

```yaml
provider:
  name: claude-code
  model: haiku               # qualquer nome que `claude --model` aceite: haiku, sonnet, claude-sonnet-5-5...
```

`flib check-config` mostra qual `claude` ele encontrou e se há login feito
(se não houver, rode `claude` uma vez e entre com `/login`). Cada arquivo é
uma chamada `claude -p` com todas as ferramentas, servidores MCP, hooks,
skills e CLAUDE.md desligados, numa pasta temporária vazia, com um schema de
saída estruturada; só o mesmo prompt que o provedor `anthropic` envia sai do
seu Mac. `ANTHROPIC_API_KEY` e outros segredos do seu ambiente não são
repassados a ele.

- Ele usa os limites de uso da sua assinatura; atingir um deles para a
  execução, e o resto espera a próxima.
- Cada arquivo inicia um processo `claude`: alguns segundos por arquivo.
- `limits.max_cost_usd_per_run` vale sobre o custo que o Claude Code informa,
  uma estimativa pelos preços de tabela da API: nada é cobrado por chamada,
  mas ele limita quanto do seu plano uma execução usa.
- Só texto: `vision.enabled` não tem efeito. Escaneamentos e capturas de tela
  são classificados pelo texto que o
  [OCR](configuration.md#text-in-images-and-scanned-pdfs-ocr) reconhece no
  seu Mac, e fotos, pelos metadados.
- Execuções agendadas têm um `PATH` mínimo; o flib também procura nas pastas
  de instalação usuais, e o `flib schedule` diz para definir
  `provider.command` quando o `claude` estiver em outro lugar.

## Um modelo local com Ollama (`ollama`) { #a-local-model-with-ollama-ollama }

Com o [Ollama](https://ollama.com) rodando no seu Mac, os arquivos são
classificados por um modelo na sua própria máquina: nada sai dela, sem chave,
sem conta a pagar. A exceção são os modelos de nuvem do Ollama (`:cloud` ou
`-cloud`, ou uma cópia de um deles com outro nome): o Ollama envia os pedidos
deles para ollama.com, então o flib os trata como remotos: o
`flib check-config`, o `flib doctor`, o `flib simulate` e a página
Configurações dizem `fully local: no`, e o `flib simulate` pergunta antes de
enviar, como para qualquer provedor remoto. O mesmo vale para um `base_url` em
outra máquina.

```yaml
provider:
  name: ollama
  model: gemma4:e4b          # qualquer modelo que você tenha baixado: `ollama pull gemma4:e4b`
  # base_url: http://127.0.0.1:11434/v1   # o padrão
  # timeout_seconds: 300     # o padrão para ollama: o primeiro arquivo também carrega o modelo
```

`flib init --local` configura isso para você, com o modelo que mediu melhor
num Mac de 16 GB ([Nada sai deste Mac](privacy.md#nothing-leaves-this-mac)).
`flib check-config` pede ao Ollama a lista de modelos (nenhum conteúdo de
arquivo é enviado) e avisa se ele não está rodando (`ollama serve`) ou se o
modelo não foi baixado. Modelos locais erram mais que o Claude e mandam pouco
para revisão: experimente `flib simulate` antes.

O flib usa a API própria do Ollama (`/api/chat`), que aceita o que modelos
pequenos precisam: um contexto do tamanho do pedido, temperatura 0, raciocínio
desligado e o JSON schema quando o modelo dá suporte (senão, nas instruções).
Um JSON quase válido é consertado, e uma categoria fora da lista é pedida mais
uma vez.

Ser local só quer dizer que os pedidos não são espaçados por
`provider.requests_per_minute` e ignoram qualquer proxy HTTP; nada mais é
relaxado ([Nada sai deste Mac](privacy.md#nothing-leaves-this-mac)). Um
`base_url` em outra máquina é tratado como remoto, e o `flib check-config`
avisa que conteúdo de arquivo sai do seu Mac.

## Qualquer API compatível com OpenAI (`openai-compat`) { #any-openai-compatible-api-openai-compat }

Qualquer servidor que fale a API Chat Completions da OpenAI funciona: OpenAI,
OpenRouter, Groq, vLLM, LM Studio, o servidor do llama.cpp e outros.

```yaml
provider:
  name: openai-compat
  base_url: https://api.openai.com/v1   # obrigatório: a parte antes de /chat/completions
  model: gpt-5-mini
  price_input_per_mtok: 0.25            # US$ por milhão de tokens, da tabela de preços do seu provedor
  price_output_per_mtok: 2.00
  # api_key_env: OPENAI_API_KEY         # padrão: FLIB_OPENAI_COMPAT_API_KEY
  # vision: true                        # o modelo lê imagens (também exige vision.enabled)
```

- **Chave:** opcional (um servidor local normalmente não precisa). Ela vem da
  variável de ambiente `FLIB_OPENAI_COMPAT_API_KEY`, ou da que
  `provider.api_key_env` indicar, depois do Keychain
  (`flib key set --provider openai-compat`), depois de `provider.env_file`.
  `OPENAI_API_KEY` não é lida a menos que você a indique em `api_key_env`,
  então uma chave que você definiu para outras ferramentas nunca vai para um
  servidor com o qual você não a associou.
- **Custo:** o flib não tem como saber os preços do seu servidor. Com
  `price_input_per_mtok` e `price_output_per_mtok` deixados em 0, todo
  arquivo conta como grátis e **`limits.max_cost_usd_per_run` não consegue
  parar uma execução**; o `flib check-config` avisa sobre isso para um
  servidor remoto, e o custo da execução é mostrado e registrado como
  desconhecido (um servidor neste Mac conta como grátis).
  `limits.max_files_per_run` ainda limita quantos arquivos uma execução
  envia.
- **Respostas:** saída estruturada com um JSON schema; um servidor que a
  recusa recebe o modo JSON simples pelo resto da execução.
- **Imagens:** enviadas só com `provider.vision: true` e `vision.enabled`.
  PDFs escaneados nunca são enviados a este provedor; eles são classificados
  pelo texto que o
  [OCR](configuration.md#text-in-images-and-scanned-pdfs-ocr) reconhece no
  seu Mac.
- **Para onde os dados vão:** só para `base_url`. Redirecionamentos são
  recusados, nomes de usuário ou senhas na URL são rejeitados (use o
  Keychain), e o `flib check-config` avisa sobre `http://` para outra
  máquina. A chave de API nunca é enviada por `http://` simples para outra
  máquina: uma requisição assim é recusada antes que qualquer coisa saia, a não
  ser que você defina `provider.allow_key_over_http: true`
  (`search.semantic.allow_key_over_http` para a chave dos embeddings). Só o
  próprio `localhost` e os endereços de loopback contam como este Mac; outro
  nome `.localhost` é tratado como um servidor remoto.

## Sem IA (`by-type`) { #no-ai-by-type }

Uma pasta arrumada sem IA, sem chave e sem conta: cada arquivo vai para a pasta
do seu tipo, decidido só pela extensão, e mantém o nome. Nada sai do seu Mac e
nada é cobrado.

```sh
flib init --by-type        # ou responda `by-type` quando o `flib init` perguntar
```

```yaml
provider:
  name: by-type              # sem modelo
```

| Categoria (português, inglês) | Extensões, entre outras |
| --- | --- |
| Documentos, Documents | `pdf` `docx` `odt` `pages` `rtf` `txt` `md` `epub` `eml` |
| Planilhas, Spreadsheets | `xlsx` `xls` `ods` `numbers` `csv` `tsv` |
| Apresentações, Presentations | `pptx` `ppt` `odp` `key` |
| Imagens, Images | `jpg` `png` `heic` `gif` `webp` `svg` `psd` `dng` |
| Vídeos, Video | `mp4` `mov` `mkv` `webm` `avi` `srt` |
| Áudio, Audio | `mp3` `m4a` `wav` `flac` `aac` `ogg` |
| Arquivos compactados, Archives | `zip` `rar` `7z` `tar` `gz` `tgz` |
| Instaladores, Installers | `dmg` `pkg` `app` `iso` `exe` |
| Código e dados, Code and data | `py` `js` `sh` `html` `json` `xml` `yaml` `sqlite` |
| Outros, Other | todo o resto |

- Só a última extensão conta, em maiúsculas ou minúsculas: `backup.tar.gz` é um
  arquivo compactado. Um arquivo sem extensão, um cujo nome começa com ponto e
  uma pasta comum vão para `Outros`; um aplicativo ou documento que o macOS
  mostra como um item só vai pela extensão. Um arquivo `.key` que não é um
  documento do Keynote (uma chave privada, por exemplo), ou que combina com
  `never_send` e por isso não é aberto, vai para `Outros`.
- As categorias são achadas pelo nome, em qualquer dos dois idiomas, sem
  diferenciar acentos nem maiúsculas. Um tipo sem categoria própria vai para
  `Outros` (vídeo e áudio para `Vídeos e áudio`, se houver). Sem `Outros` nem
  `Other`, o arquivo espera na revisão, nunca em outra categoria qualquer, e a
  Revisão oferece adicionar a que falta. O `flib check-config` e a página
  Configurações dizem o que falta.
- Os nomes são sempre mantidos: `rename: true` e `name: content` numa entrada não
  fazem nada aqui, e o `flib check-config` avisa.
- O resto funciona como com uma IA: execuções automáticas, layouts, entradas com
  categoria fixa, duplicados, `flib fix`, `flib undo` e busca por nome. Não há
  descrição, então a busca acha um arquivo pelo nome e pela categoria, e pelo
  texto com a [busca dentro dos arquivos](privacy.md#search-inside-files) ligada.
  Um arquivo sem descrição também não recebe
  [comentário do Spotlight](configuration.md#spotlight-comments); um que uma IA
  já descreveu tem os dois.
- Arquivos que parecem segredos ficam onde estão, inclusive a captura de tela de
  uma senha: o texto em imagens e PDFs escaneados é reconhecido no seu Mac para
  essa verificação (e para a busca dentro dos arquivos, quando ligada). Um arquivo
  que o flib não conseguiu ler, e por isso não verificou, vai para a revisão.

### Passar para uma IA { #moving-up-to-an-ai }

Para nomes que dizem o que o arquivo é e categorias mais finas que o tipo:

1. Escolha uma IA na página Configurações do `flib ui`, ou mude `provider.name`
   e `provider.model` no arquivo de configuração.
2. Acrescente as categorias que quiser (`Contratos`, `Manuais`...) ao lado das
   dos tipos. Mantenha estas: uma removida precisa antes ser
   [migrada](https://luizpereiradev.github.io/file-librarian/guide/#renaming-or-removing-a-category)
   (em inglês).
3. `flib reprocess --simulate --rename` mostra o custo, pergunta antes de enviar
   qualquer coisa e então mostra os novos nomes e pastas.
   `flib reprocess --rename` os aplica; sem `--rename`, os arquivos só ganham
   categoria e descrição.

Os arquivos novos vão para a IA a partir da próxima execução. O
`flib reprocess` é uma execução manual: `limits.max_cost_usd_per_run` a limita, e
o que sobrar é feito rodando de novo; o limite diário é das execuções
automáticas. O que você corrigiu à mão fica como deixou, e `flib undo` desfaz a
etapa inteira.

Arquivos de uma entrada com `category` fixa ficam de fora, como sempre. Então os
que uma entrada com [`name: content`](configuration.md#more-than-one-inbox)
recebeu durante o `by-type` mantêm os nomes, também com `--rename`: a IA só dá nome
aos que ela receber dali em diante.

## Custos e limites { #costs-and-caps }

Os custos são estimativas, registradas por execução (`flib run`,
`flib reprocess`; um `flib fix` não custa nada). O log de cada execução
termina com o custo estimado do provedor, e o `flib status` mostra o da última
execução e o do mês.

| Limite | Padrão | O que faz |
| --- | --- | --- |
| `limits.max_cost_usd_per_run` | `1.00` | Limite de custo estimado por execução; o resto espera a próxima execução (`null` = sem limite) |
| `limits.max_cost_usd_per_day` | 3 × o limite por execução | Limite de custo para as execuções automáticas do dia (daily e watch); execuções manuais não são limitadas por ele (`null` = sem limite) |
| `limits.max_files_per_run` | `200` | Arquivos enviados por execução |
| `limits.max_files_per_day` | 5 × `max_files_per_run` | Só para um provedor remoto sem preços: itens que as execuções automáticas do dia podem ver (`null` = sem limite) |

Uma execução cujos preços de provedor o flib não conhece (um servidor
`openai-compat` sem `price_input_per_mtok`/`price_output_per_mtok`) fica sem
custo registrado, em vez de custo zero; o `flib status` e a ferramenta MCP
`get_stats` contam essas execuções à parte. Duplicados e arquivos de uma
entrada com categoria fixa nunca são enviados, então não custam nada, a não
ser que essa entrada dê nome aos arquivos pelo que eles mostram
(`name: content`: uma chamada por arquivo com texto, ou com imagem e a visão
ligada).

No modelo padrão, uma foto ou captura de tela custa cerca de US$ 0,0005 com
vision ligado, e um escaneamento de três páginas, cerca de US$ 0,001; então
cabem aproximadamente 2.000 fotos no limite padrão de US$ 1;
[o guia](https://luizpereiradev.github.io/file-librarian/guide/#what-vision-costs) (em inglês)
mostra a estimativa.

## Medindo a qualidade { #measuring-quality }

`flib eval` passa um corpus sintético de 160 downloads pelo pipeline real com
qualquer provedor, sem tocar na sua configuração nem na biblioteca, e informa
a precisão das categorias, a taxa de revisão, com que frequência nomes
descritivos são mantidos, a velocidade e o custo.
[Medindo a qualidade](https://luizpereiradev.github.io/file-librarian/quality/)
(em inglês) tem as medições.

Para adicionar um provedor, veja
[como adicionar um provedor](https://luizpereiradev.github.io/file-librarian/adding-a-provider/) (em inglês).
