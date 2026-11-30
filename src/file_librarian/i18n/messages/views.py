"""Activity and Search (``ui/views.py``), and flib's core texts these pages show
(``i18n.core``); see ``file_librarian.i18n.messages``."""

from __future__ import annotations

from file_librarian.i18n import Entry, Plural

EN: dict[str, Entry] = {
    # shared by these pages
    "views.window": "Window",
    "views.total": "Total",
    "views.files": "Files",
    "views.was": "was {name}",
    "views.more": "and {count} more",
    # Activity
    "activity.days": Plural(one="{count} day", other="{count} days"),
    "activity.lead": "What each run did, newest first.",
    "activity.none": Plural(
        one="No run in the last {count} day.", other="No run in the last {count} days."
    ),
    "activity.capped": ("Only the newest {count} runs are shown. Choose fewer days."),
    "activity.trigger.schedule": "daily run",
    "activity.trigger.manual": "by hand",
    "activity.trigger.mcp": "from an assistant",
    "activity.trigger.reprocess": "reprocess",
    "activity.trigger.watch": "on arrival (watch)",
    "activity.organized": Plural(one="{count} organized", other="{count} organized"),
    "activity.to_review": Plural(one="{count} to review", other="{count} to review"),
    "activity.duplicates": Plural(
        one="{count} duplicate set aside", other="{count} duplicates set aside"
    ),
    "activity.failed": Plural(one="{count} failed", other="{count} failed"),
    "activity.unfinished": "It did not finish (still running, or stopped).",
    "activity.sensitive": Plural(
        one="{count} sensitive file left in place, unread (not listed here).",
        other="{count} sensitive files left in place, unread (not listed here).",
    ),
    "activity.index_changes": Plural(
        one="{count} change to flib's records.", other="{count} changes to flib's records."
    ),
    "activity.undo_run": "Undo this run…",
    "activity.undo_run_named": "Undo run {run}",
    "activity.run_number": "#{run}",
    "activity.catch_up": "Run after the Mac was unlocked.",
    "activity.locked": Plural(
        one="{count} file protected while the Mac is locked skipped.",
        other="{count} files protected while the Mac is locked skipped.",
    ),
    "activity.locked_waited": Plural(
        one="{count} file protected while the Mac is locked skipped; {waited}.",
        other="{count} files protected while the Mac is locked skipped; {waited}.",
    ),
    "activity.waited.waiting": "it waited for the Mac to be unlocked",
    "activity.waited.unlocked": "it waited for the unlock, then ran once more",
    "activity.waited.timed_out": "it waited for the unlock in vain; the next run gets them",
    "activity.waited.stopped": "its wait for the unlock was stopped; the next run gets them",
    "activity.waited.elsewhere": "an earlier run was already waiting for the unlock",
    "activity.fixed_by_hand": "fixed by hand",
    "activity.undone": "undone",
    "activity.op.planned": "planned",
    "activity.op.failed": "failed",
    "activity.op.skipped": "skipped",
    "activity.undo_move": "Undo…",
    "activity.undo_move_named": "Undo: {name}",
    "activity.to": "to ",
    # Search
    "search.lead": (
        "Find a file by the words in its name, description or tags, and narrow it down "
        "with filters. Accents and capitals do not matter."
    ),
    "search.nothing": "Give words to search for, a filter, or both.",
    "search.gone": (
        "That search is no longer kept (only the latest ones are, until the session ends). "
        "Search again."
    ),
    "search.title_matches": Plural(one="Search: {count} match", other="Search: {count} matches"),
    "search.title_of": Plural(
        one="Search: {shown} of {count} match", other="Search: {shown} of {count} matches"
    ),
    "search.title_capped": Plural(
        one="Search: the closest match", other="Search: the {count} closest matches"
    ),
    "search.matches_of": Plural(
        one="{shown} of {count} match (the most asked for)",
        other="{shown} of {count} matches (the most asked for)",
    ),
    "search.matches": Plural(one="{count} match", other="{count} matches"),
    "search.matches_capped": Plural(
        one="{count} match (the most asked for)", other="{count} matches (the most asked for)"
    ),
    "search.more_filters": "More filters",
    "search.label.ext": "Extension",
    "search.label.since": "Processed from",
    "search.label.until": "Processed until",
    "search.label.period": "Period",
    "search.label.period_field": "Period (year or month)",
    "search.label.issuer": "Issuer",
    "search.label.min_amount": "At least",
    "search.label.max_amount": "At most",
    "search.amount_ambiguous": (
        "{field}: “{typed}” could be read two ways. Type it without the comma for a whole "
        "number, or with a dot for decimals, like 1.50."
    ),
    "search.label.currency": "Currency",
    "search.label.due_after": "Due after",
    "search.label.due_before": "Due before",
    "search.label.by": "Totals by",
    "search.label.limit": "Most results",
    "search.label.duplicates": "Also duplicates set aside",
    "search.label.semantic": "Also by meaning (semantic search)",
    "search.label.category": "Category",
    "search.label.kind": "Kind of document",
    "search.by_currency_only": "currency only",
    "search.group.issuer": "issuer",
    "search.group.month": "month",
    "search.group.year": "year",
    "search.group.kind": "kind",
    "search.group.category": "category",
    "search.heading.issuer": "Issuer",
    "search.heading.month": "Month",
    "search.heading.year": "Year",
    "search.heading.kind": "Kind",
    "search.heading.category": "Category",
    "search.words": "Words",
    "search.placeholder": "Name, description or tag",
    "search.button": "Search",
    "search.export": "Export CSV",
    "search.filters": "Filters",
    "search.sensitive": Plural(
        one=(
            "{count} sensitive file also matched; it is never shown here (`flib search` in "
            "Terminal lists it)."
        ),
        other=(
            "{count} sensitive files also matched; they are never shown here (`flib search` in "
            "Terminal lists them)."
        ),
    ),
    "search.no_close": ("No close matches. Try other words, or search by words only."),
    "search.no_matches": "No matches.",
    "search.matches_label": "Matches",
    "search.results_label": "Results",
    "search.not_filed": "not filed: back in {folder}",
    "search.state.skipped": "skipped",
    "search.state.missing": "missing",
    "search.state.failed": "failed",
    "search.state.sensitive": "sensitive",
    "search.duplicate_of": "duplicate of {path}",
    "search.field.due": "due {date}",
    "search.field.period": "for {period}",
    "search.field.dated": "dated {date}",
    "search.tags_label": "Tags",
    "search.totals": "Totals",
    "search.totals_note": "Totals include every match. Duplicates are not counted.",
    "search.totals_note_semantic": (
        "Totals include every match by words (not by meaning), even ones not shown "
        "here. Duplicates are not counted."
    ),
    "search.no_amounts": "No amounts among the matches.",
    "search.no_group": "(none)",
    "search.by_caption": "By {group}",
    "search.without_amount": Plural(
        one=("{count} matching file states no amount. It is not counted."),
        other=("{count} matching files state no amount. They are not counted."),
    ),
    "search.csv_cut": (
        "# cut: more than {count} matches; only the first {count} are here. Narrow the search."
    ),
    "search.csv_text_cut": (
        "# cut: {words}: in too many pages to match them all; files with it may be missing."
    ),
    # Open and Show in Finder
    "open.no_file": "No file was named.",
    "open.not_indexed": "That file is not in the index.",
    "open.not_openable": "That file is not one the interface opens.",
    "open.outside": "That file is not in the library or an input folder.",
    "open.gone": "That file is no longer where the index says.",
    "open.not_a_document": (
        "Only documents open from here. This one could run a program or go somewhere. "
        "Use Show in Finder instead."
    ),
    "open.failed": "macOS could not open it.",
    # flib's core (i18n.core): search's filter errors, named as the form names its fields
    "core.search.unknown_category": "Unknown category {value} (known: {known}).",
    "core.search.bad_extension": "Bad extension {value}: give it like pdf or .pdf.",
    "core.search.since_after_until": "Processed from {since} is after Processed until {until}.",
    "core.search.issuer": "Issuer {value} names no organisation.",
    "core.search.unknown_kind": "Unknown kind {value} (kinds: {kinds}).",
    "core.search.min_over_max": "At least {low} is more than At most {high}.",
    "core.search.currency": "Currency {value} is not a currency code like USD or BRL.",
    "core.search.period": "Period {value} is not a year or month like 2026 or 2026-09.",
    "core.search.amount": "{field} {value} is not an amount like 100 or 99.90.",
    "core.search.date_form": "{field} {value} is not a date like 2026-01-31.",
    "core.search.date_invalid": "{field} {value} is not a valid date.",
    "core.search.outdated": Plural(
        one=(
            "{count} file has no up-to-date embedding yet and may be found by words only; the "
            "next run or `flib search --reindex` embeds it."
        ),
        other=(
            "{count} files have no up-to-date embedding yet and may be found by words only; "
            "the next run or `flib search --reindex` embeds them."
        ),
    ),
    "core.search.semantic_off": (
        "Semantic search is off (search.semantic.enabled: false); searched by words only."
    ),
    "core.search.no_embeddings": (
        "No file has an embedding from {model} yet; run `flib search --reindex`. Searched by "
        "words only."
    ),
    "core.search.semantic_unavailable": (
        "Semantic search unavailable ({why}); searched by words only."
    ),
    "core.index.older": "The index is from an older flib; the next `flib run` updates it.",
    "core.index.newer": (
        "The index (schema {schema}) is newer than this flib; upgrade file-librarian."
    ),
    "search.total_line": "Total: {amounts}",
    "search.note_and": "{note} {rest}",
    "activity.show_all": Plural(one="Show {count} file", other="Show all {count} files"),
    "search.total_files": Plural(one="({count} file)", other="({count} files)"),
    "activity.no_files": "no files",
    "activity.quiet_runs": Plural(
        one="{count} run that filed nothing is not listed.",
        other="{count} runs that filed nothing are not listed.",
    ),
    "activity.failed_label": "Files it failed on",
    "activity.name_kept": "(name kept)",
    "activity.why.cannot_plan": "flib could not work out where it goes",
    "activity.why.classification": "flib could not classify it",
    "activity.why.invalid_answer": "the model's answer could not be used",
    "activity.why.move": "it could not be moved",
    "activity.why.space": "not enough space where it goes",
    "activity.why.unknown": "something unexpected went wrong",
    "search.totals_note_more": (
        "Totals include every match, even ones not shown here. Duplicates are not counted."
    ),
    "search.clear_filters": "Clear filters",
    "search.filters_more": "{named} and {count} more",
    "search.filters_others": "{count} in use",
    # Search inside files (search.text)
    "search.lead_text": (
        "Find a file by the words in its name, description or tags, or inside it, and "
        "narrow it down with filters. Accents and capitals do not matter."
    ),
    "search.placeholder_text": "Name, description, tag or words inside",
    "search.title_best": Plural(
        one="Search: the best match", other="Search: the {count} best matches"
    ),
    "search.found_fields": "Found {fields}",
    "search.found_text": "Found inside the file",
    "search.found_text_at": "Found inside the file ({at})",
    "search.found_both": "Found {fields} and inside the file",
    "search.found_both_at": "Found {fields} and inside the file ({at})",
    "search.where.name": "in the name",
    "search.where.description": "in the description",
    "search.where.tags": "in the tags",
    "search.part.page": "page {number}",
    "search.part.slide": "slide {number}",
    "search.part.part": "part {number}",
    "search.part.line": "line {number}",
    "search.part.message": "the message",
    "search.part.list": "the list of names",
    "search.part_more": "{first} and {count} more",
    "search.text_cut": (
        "{words}: in too many pages to match them all; files with it may be missing below."
    ),
    "search.text_unavailable": "Searched names, descriptions and tags only: {why}.",
    "search.text_why.sqlite": "this Python's SQLite is too old to search inside files",
    "search.text_why.empty": (
        "no file's text is indexed yet (`flib reindex` reads the files already filed)"
    ),
    "search.text_why.key_missing": (
        "the key of search inside files is not in the Keychain yet (`flib reindex` makes one)"
    ),
    "search.text_why.key_locked": "the Keychain is locked",
    "search.text_why.key_unchecked": (
        "the Keychain could not say whether it is unlocked without asking for its password"
    ),
    "search.text_why.key_unreadable": "the Keychain could not be read",
    "search.text_why.key_malformed": (
        "the key of search inside files in the Keychain is damaged "
        "(`flib reindex --forget-text`, then `flib reindex`)"
    ),
    "search.text_why.other_key": (
        "the index was made with another key (`flib reindex` rebuilds it)"
    ),
    "search.totals_note_text": (
        "Totals include every match by name, description or tags (not inside files), even "
        "ones not shown here. Duplicates are not counted."
    ),
}

PT_BR: dict[str, Entry] = {
    "views.window": "Período",
    "views.total": "Total",
    "views.files": "Arquivos",
    "views.was": "antes: {name}",
    "views.more": "e mais {count}",
    # Atividade
    "activity.days": Plural(zero="nenhum dia", one="{count} dia", other="{count} dias"),
    "activity.lead": "O que cada execução fez, da mais recente para a mais antiga.",
    "activity.none": Plural(
        zero="Nenhuma execução hoje.",
        one="Nenhuma execução no último dia.",
        other="Nenhuma execução nos últimos {count} dias.",
    ),
    "activity.capped": ("Só as {count} execuções mais recentes aparecem. Escolha menos dias."),
    "activity.trigger.schedule": "execução diária",
    "activity.trigger.manual": "manual",
    "activity.trigger.mcp": "por um assistente",
    "activity.trigger.reprocess": "reclassificação",
    "activity.trigger.watch": "na chegada (observação)",
    "activity.organized": Plural(
        zero="nenhum organizado", one="{count} organizado", other="{count} organizados"
    ),
    "activity.to_review": Plural(
        zero="nenhum para revisar", one="{count} para revisar", other="{count} para revisar"
    ),
    "activity.duplicates": Plural(
        zero="nenhum duplicado separado",
        one="{count} duplicado separado",
        other="{count} duplicados separados",
    ),
    "activity.failed": Plural(
        zero="nenhum com falha", one="{count} com falha", other="{count} com falha"
    ),
    "activity.unfinished": "Ela não terminou (ainda em andamento, ou interrompida).",
    "activity.sensitive": Plural(
        zero="Nenhum arquivo sensível.",
        one="{count} arquivo sensível ficou onde estava, sem ser lido (não aparece aqui).",
        other="{count} arquivos sensíveis ficaram onde estavam, sem ser lidos (não aparecem aqui).",
    ),
    "activity.index_changes": Plural(
        zero="Nenhuma alteração nos registros do flib.",
        one="{count} alteração nos registros do flib.",
        other="{count} alterações nos registros do flib.",
    ),
    "activity.undo_run": "Desfazer esta execução…",
    "activity.undo_run_named": "Desfazer a execução {run}",
    "activity.run_number": "nº {run}",
    "activity.catch_up": "Execução feita depois que o Mac foi desbloqueado.",
    "activity.locked": Plural(
        zero="Nenhum arquivo protegido foi pulado.",
        one="{count} arquivo protegido enquanto o Mac está bloqueado foi pulado.",
        other="{count} arquivos protegidos enquanto o Mac está bloqueado foram pulados.",
    ),
    "activity.locked_waited": Plural(
        zero="Nenhum arquivo protegido foi pulado; {waited}.",
        one="{count} arquivo protegido enquanto o Mac está bloqueado foi pulado; {waited}.",
        other="{count} arquivos protegidos enquanto o Mac está bloqueado foram pulados; {waited}.",
    ),
    "activity.waited.waiting": "ela esperou o Mac ser desbloqueado",
    "activity.waited.unlocked": "ela esperou o desbloqueio e rodou mais uma vez",
    "activity.waited.timed_out": (
        "ela esperou o desbloqueio, sem sucesso; a próxima execução cuida deles"
    ),
    "activity.waited.stopped": (
        "a espera pelo desbloqueio foi interrompida; a próxima execução cuida deles"
    ),
    "activity.waited.elsewhere": "uma execução anterior já esperava o desbloqueio",
    "activity.fixed_by_hand": "corrigido à mão",
    "activity.undone": "desfeito",
    "activity.op.planned": "planejado",
    "activity.op.failed": "com falha",
    "activity.op.skipped": "pulado",
    "activity.undo_move": "Desfazer…",
    "activity.undo_move_named": "Desfazer: {name}",
    "activity.to": "para ",
    # Busca
    "search.lead": (
        "Encontre um arquivo pelas palavras do nome, da descrição ou das tags, e refine "
        "com filtros. Acentos e maiúsculas não fazem diferença."
    ),
    "search.nothing": "Digite palavras para buscar, escolha um filtro, ou os dois.",
    "search.gone": (
        "Essa busca não está mais guardada (só as mais recentes ficam, até a sessão terminar). "
        "Busque de novo."
    ),
    "search.title_matches": Plural(
        zero="Busca: nenhum resultado",
        one="Busca: {count} resultado",
        other="Busca: {count} resultados",
    ),
    "search.title_of": Plural(
        zero="Busca: nenhum resultado",
        one="Busca: {shown} de {count} resultado",
        other="Busca: {shown} de {count} resultados",
    ),
    "search.title_capped": Plural(
        zero="Busca: nenhum resultado",
        one="Busca: o resultado mais próximo",
        other="Busca: os {count} resultados mais próximos",
    ),
    "search.matches_of": Plural(
        zero="Nenhum resultado",
        one="{shown} de {count} resultado (o máximo pedido)",
        other="{shown} de {count} resultados (o máximo pedido)",
    ),
    "search.matches": Plural(
        zero="Nenhum resultado", one="{count} resultado", other="{count} resultados"
    ),
    "search.matches_capped": Plural(
        zero="Nenhum resultado",
        one="{count} resultado (o máximo pedido)",
        other="{count} resultados (o máximo pedido)",
    ),
    "search.more_filters": "Mais filtros",
    "search.label.ext": "Extensão",
    "search.label.since": "Processado a partir de",
    "search.label.until": "Processado até",
    "search.label.period": "Período",
    "search.label.period_field": "Período (ano ou mês)",
    "search.label.issuer": "Emissor",
    "search.label.min_amount": "Valor mínimo",
    "search.label.max_amount": "Valor máximo",
    "search.amount_ambiguous": (
        "{field}: “{typed}” pode ser lido de dois jeitos. Digite sem o ponto para um número "
        "inteiro, ou com vírgula para os centavos, como 1,50."
    ),
    "search.label.currency": "Moeda",
    "search.label.due_after": "Vence depois de",
    "search.label.due_before": "Vence antes de",
    "search.label.by": "Totais por",
    "search.label.limit": "Máximo de resultados",
    "search.label.duplicates": "Incluir duplicados separados",
    "search.label.semantic": "Buscar também por significado",
    "search.label.category": "Categoria",
    "search.label.kind": "Tipo de documento",
    "search.by_currency_only": "só moeda",
    "search.group.issuer": "emissor",
    "search.group.month": "mês",
    "search.group.year": "ano",
    "search.group.kind": "tipo",
    "search.group.category": "categoria",
    "search.heading.issuer": "Emissor",
    "search.heading.month": "Mês",
    "search.heading.year": "Ano",
    "search.heading.kind": "Tipo",
    "search.heading.category": "Categoria",
    "search.words": "Palavras",
    "search.placeholder": "Nome, descrição ou tag",
    "search.button": "Buscar",
    "search.export": "Exportar CSV",
    "search.filters": "Filtros",
    "search.sensitive": Plural(
        zero="Nenhum arquivo sensível foi encontrado.",
        one=(
            "{count} arquivo sensível também foi encontrado; ele nunca aparece aqui (`flib "
            "search` no Terminal mostra)."
        ),
        other=(
            "{count} arquivos sensíveis também foram encontrados; eles nunca aparecem aqui "
            "(`flib search` no Terminal mostra)."
        ),
    ),
    "search.no_close": (
        "Nenhum resultado próximo. Tente outras palavras, ou busque só por palavras."
    ),
    "search.no_matches": "Nenhum resultado.",
    "search.matches_label": "Resultados",
    "search.results_label": "Resultados da busca",
    "search.not_filed": "não arquivado: de volta em {folder}",
    "search.state.skipped": "pulado",
    "search.state.missing": "sumiu",
    "search.state.failed": "com falha",
    "search.state.sensitive": "sensível",
    "search.duplicate_of": "duplicado de {path}",
    "search.field.due": "vence em {date}",
    "search.field.period": "referente a {period}",
    "search.field.dated": "de {date}",
    "search.tags_label": "Tags",
    "search.totals": "Totais",
    "search.totals_note": (
        "Os totais incluem todos os resultados. Duplicados não entram na conta."
    ),
    "search.totals_note_semantic": (
        "Os totais incluem os resultados por palavras (não por significado), mesmo os "
        "que não aparecem aqui. Duplicados não entram na conta."
    ),
    "search.no_amounts": "Nenhum valor entre os resultados.",
    "search.no_group": "(nenhum)",
    "search.by_caption": "Por {group}",
    "search.without_amount": Plural(
        zero="Todos os resultados informam valor.",
        one=("{count} resultado não informa valor. Ele fica fora da conta."),
        other=("{count} resultados não informam valor. Eles ficam fora da conta."),
    ),
    "search.csv_cut": (
        "# cortado: mais de {count} resultados; só os primeiros {count} estão aqui. Refine a busca."
    ),
    "search.csv_text_cut": (
        "# cortado: {words}: aparece em páginas demais para ver todas; arquivos com ela podem "
        "faltar."
    ),
    # Abrir e Mostrar no Finder
    "open.no_file": "Nenhum arquivo foi indicado.",
    "open.not_indexed": "Esse arquivo não está no índice.",
    "open.not_openable": "Esse arquivo não é um dos que a interface abre.",
    "open.outside": "Esse arquivo não está na biblioteca nem numa pasta de entrada.",
    "open.gone": "Esse arquivo não está mais onde o índice diz.",
    "open.not_a_document": (
        "Só documentos abrem por aqui. Este poderia rodar um programa ou ir para algum "
        "lugar. Use Mostrar no Finder."
    ),
    "open.failed": "O macOS não conseguiu abrir.",
    # o núcleo do flib (i18n.core)
    "core.search.unknown_category": "Categoria desconhecida: {value} (existentes: {known}).",
    "core.search.bad_extension": "Extensão inválida: {value}; escreva como pdf ou .pdf.",
    "core.search.since_after_until": (
        "“Processado a partir de” ({since}) é depois de “Processado até” ({until})."
    ),
    "core.search.issuer": "Emissor {value} não identifica nenhuma organização.",
    "core.search.unknown_kind": "Tipo desconhecido: {value} (tipos: {kinds}).",
    "core.search.min_over_max": "O valor mínimo ({low}) é maior que o valor máximo ({high}).",
    "core.search.currency": "Moeda {value} não é um código de moeda como USD ou BRL.",
    "core.search.period": "Período {value} não é um ano ou mês como 2026 ou 2026-09.",
    "core.search.amount": "{field}: {value} não é um valor como 100 ou 99,90.",
    "core.search.date_form": "{field}: {value} não é uma data como 2026-01-31.",
    "core.search.date_invalid": "{field}: {value} não é uma data válida.",
    "core.search.outdated": Plural(
        zero="Todos os arquivos têm um embedding atualizado.",
        one=(
            "{count} arquivo ainda não tem um embedding atualizado e pode ser encontrado só "
            "pelas palavras; a próxima execução ou `flib search --reindex` resolve isso."
        ),
        other=(
            "{count} arquivos ainda não têm um embedding atualizado e podem ser encontrados só "
            "pelas palavras; a próxima execução ou `flib search --reindex` resolve isso."
        ),
    ),
    "core.search.semantic_off": (
        "A busca por significado está desligada (search.semantic.enabled: false); a busca usou só "
        "as palavras."
    ),
    "core.search.no_embeddings": (
        "Nenhum arquivo tem embedding de {model} ainda; rode `flib search --reindex`. A busca usou "
        "só as palavras."
    ),
    "core.search.semantic_unavailable": (
        "A busca por significado não está disponível ({why}); a busca usou só as palavras."
    ),
    "core.index.older": (
        "O índice é de uma versão anterior do flib; a próxima execução de `flib run` o atualiza."
    ),
    "core.index.newer": (
        "O índice (esquema {schema}) é de uma versão mais nova do flib; atualize o file-librarian."
    ),
    "search.total_line": "Total: {amounts}",
    "search.note_and": "{note} {rest}",
    "activity.show_all": Plural(
        zero="Nenhum arquivo",
        one="Mostrar {count} arquivo",
        other="Mostrar todos os {count} arquivos",
    ),
    "search.total_files": Plural(
        zero="(nenhum arquivo)", one="({count} arquivo)", other="({count} arquivos)"
    ),
    "activity.no_files": "nenhum arquivo",
    "activity.quiet_runs": Plural(
        zero="Nenhuma execução deixada de fora.",
        one="{count} execução que não arquivou nada não aparece aqui.",
        other="{count} execuções que não arquivaram nada não aparecem aqui.",
    ),
    "activity.failed_label": "Arquivos com falha",
    "activity.name_kept": "(nome mantido)",
    "activity.why.cannot_plan": "o flib não conseguiu definir para onde ele vai",
    "activity.why.classification": "o flib não conseguiu classificá-lo",
    "activity.why.invalid_answer": "a resposta do modelo não pôde ser usada",
    "activity.why.move": "não foi possível movê-lo",
    "activity.why.space": "falta espaço onde ele vai",
    "activity.why.unknown": "algo inesperado deu errado",
    "search.totals_note_more": (
        "Os totais incluem todos os resultados, mesmo os que não aparecem aqui. "
        "Duplicados não entram na conta."
    ),
    "search.clear_filters": "Limpar filtros",
    "search.filters_more": "{named} e mais {count}",
    "search.filters_others": "{count} em uso",
    # Busca dentro dos arquivos (search.text)
    "search.lead_text": (
        "Encontre um arquivo pelas palavras do nome, da descrição ou das tags, ou de dentro "
        "dele, e refine com filtros. Acentos e maiúsculas não fazem diferença."
    ),
    "search.placeholder_text": "Nome, descrição, tag ou texto do arquivo",
    "search.title_best": Plural(
        zero="Busca: nenhum resultado",
        one="Busca: o melhor resultado",
        other="Busca: os {count} melhores resultados",
    ),
    "search.found_fields": "Encontrado {fields}",
    "search.found_text": "Encontrado dentro do arquivo",
    "search.found_text_at": "Encontrado dentro do arquivo ({at})",
    "search.found_both": "Encontrado {fields} e dentro do arquivo",
    "search.found_both_at": "Encontrado {fields} e dentro do arquivo ({at})",
    "search.where.name": "no nome",
    "search.where.description": "na descrição",
    "search.where.tags": "nas tags",
    "search.part.page": "página {number}",
    "search.part.slide": "slide {number}",
    "search.part.part": "parte {number}",
    "search.part.line": "linha {number}",
    "search.part.message": "a mensagem",
    "search.part.list": "a lista de nomes",
    "search.part_more": "{first} e mais {count}",
    "search.text_cut": (
        "{words}: aparece em páginas demais para ver todas; arquivos com ela podem faltar abaixo."
    ),
    "search.text_unavailable": "Busca só nos nomes, descrições e tags: {why}.",
    "search.text_why.sqlite": (
        "o SQLite deste Python é antigo demais para buscar dentro dos arquivos"
    ),
    "search.text_why.empty": (
        "o texto de nenhum arquivo foi indexado ainda (`flib reindex` lê os arquivos já arquivados)"
    ),
    "search.text_why.key_missing": (
        "a chave da busca dentro dos arquivos ainda não está nas Chaves (`flib reindex` cria uma)"
    ),
    "search.text_why.key_locked": "as Chaves estão bloqueadas",
    "search.text_why.key_unchecked": (
        "não foi possível saber se as Chaves estão desbloqueadas sem pedir a senha"
    ),
    "search.text_why.key_unreadable": "não foi possível ler as Chaves",
    "search.text_why.key_malformed": (
        "a chave da busca dentro dos arquivos está danificada nas Chaves "
        "(`flib reindex --forget-text`, depois `flib reindex`)"
    ),
    "search.text_why.other_key": "o índice foi feito com outra chave (`flib reindex` o refaz)",
    "search.totals_note_text": (
        "Os totais incluem todos os resultados pelo nome, descrição ou tags (não os de dentro "
        "dos arquivos), mesmo os que não aparecem aqui. Duplicados não entram na conta."
    ),
}
