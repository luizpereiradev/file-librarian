"""The packaged pages (``ui/pages/``: Status's frame, session ended, ended after a
theft, not started yet, open elsewhere, opening) and the handoff file
(``ui.server.HANDOFF``); see ``i18n.messages``."""

from __future__ import annotations

from file_librarian.i18n import Entry, Plural

EN: dict[str, Entry] = {
    # ended.html
    "ended.title": "Session ended",
    "ended.heading": "This session has ended",
    "ended.lead": (
        "Each link from `flib ui` works once, and the interface closes when it is not in use. "
        "You can close this tab."
    ),
    "ended.again": "For a new session, run `flib ui` in Terminal.",
    # stolen.html: the launch link came back from a client without the session (#127)
    "stolen.title": "Session ended for safety",
    "stolen.heading": "This session was ended because its link was opened twice",
    "stolen.lead": (
        "The link `flib ui` opened works once. It was used again, by a browser or program "
        "that did not have the session, so someone else on this Mac may have seen it: "
        "flib ui dropped the session and is closing. Nothing was moved or changed."
    ),
    "stolen.again": (
        "Run `flib ui` in Terminal for a new session. If you opened the link again yourself "
        "(in another browser, or a copy of it), that was all; if not, check what else runs "
        "on this Mac."
    ),
    # waiting.html: reached before the launch link was opened (#127)
    "waiting.title": "Not opened yet",
    "waiting.heading": "This session has not started yet",
    "waiting.lead": (
        "flib ui is waiting for its link to be opened: the page it opened in your browser "
        "when it started, or the link it printed in Terminal (`flib ui --no-browser`)."
    ),
    "waiting.again": (
        "Use that page or link; it works once. If it is gone, press Ctrl-C where `flib ui` "
        "runs and run it again."
    ),
    # elsewhere.html
    "elsewhere.title": "Open in another window",
    "elsewhere.heading": "flib ui is open in another window",
    "elsewhere.lead": (
        "The session that `flib ui` started belongs to the browser or window that opened its "
        "link first; this one does not have it."
    ),
    "elsewhere.move": (
        "Use that window. To move here, choose End session there (or press Ctrl-C where "
        "`flib ui` runs), then run `flib ui` again."
    ),
    # opening.html
    "opening.title": "Opening",
    "opening.heading": "Session started",
    "opening.continue": "Continue to file-librarian",
    "open.heading": "Opening file-librarian",
    # the handoff file
    "handoff.title": "Opening file-librarian",
    "handoff.opening": "Opening file-librarian…",
    "handoff.no_script": (
        "This page needs JavaScript. Run `flib ui --no-browser` for a link instead."
    ),
    "handoff.done": "file-librarian opened in this browser. You can close this tab.",
    # status.html
    "status.title": "Status",
    "status.loading": "Loading…",
    "status.no_script": (
        "This page shows its counts with JavaScript. `flib status` in Terminal shows the same."
    ),
    "status.review": "Review",
    "status.go_review": "Go through them",
    "status.failed": "Failed",
    "status.left": "Left in place",
    "status.sensitive_note": "Sensitive files, never moved or sent anywhere.",
    "status.duplicates": "Duplicates set aside",
    "status.nothing_deleted": "Nothing is deleted.",
    "status.runs": "Runs",
    "status.last_run": "Last run",
    "status.next_run": "Next run",
    "status.today": "Today",
    "status.month": "This month",
    "status.none_yet": "none yet",
    "status.none_scheduled": "none scheduled",
    "status.refresh": "Refresh",
    "status.go_activity": "See what happened",
    "status.set_schedule": "Set a schedule",
    # Organize now (ui/organize.py): the Status page's button, its confirmation, the run
    "organize.button": "Organize now…",
    "organize.title": "Organize now",
    "organize.lead": Plural(
        one="flib looks at the {count} new item in your input folders and files it, as "
        "`flib run` does: classified, renamed and moved into its category, or into review "
        "when it is not sure.",
        other="flib looks at the {count} new items in your input folders and files them, as "
        "`flib run` does: classified, renamed and moved into their categories, or into review "
        "when it is not sure.",
    ),
    "organize.duplicates": Plural(
        one="{count} item has the same content as a file already filed: it is set aside in "
        "the duplicates folder, never deleted.",
        other="{count} items have the same content as files already filed: they are set aside "
        "in the duplicates folder, never deleted.",
    ),
    "organize.later": Plural(
        one="{count} more is ready and waits for the next run (`limits.max_files_per_run`).",
        other="{count} more are ready and wait for the next run (`limits.max_files_per_run`).",
    ),
    "organize.skipped": Plural(
        one="{count} item stays where it is for now: {why}.",
        other="{count} items stay where they are for now: {why}.",
    ),
    "organize.skipped_locked": "A run while the Mac is unlocked takes them.",
    "organize.who": "Classified by {provider}.",
    "organize.local": "Classified by {provider}: nothing leaves this Mac.",
    "organize.by_type": (
        "Sorted by type, with no AI: names are kept, nothing leaves this Mac and it costs nothing."
    ),
    "organize.what": (
        "Each item sent goes with its name, size and download date, the address it came "
        "from (without what follows `?` or `#`, anything that looks like a token replaced), "
        "and up to {chars} characters of its text (for a folder, the names inside it){extra}. "
        "Your earlier category corrections go along as examples. A file matching "
        "`never_send` goes without its text and with only the site it came from; sensitive "
        "files are never sent."
    ),
    "organize.sent": Plural(
        one="At most {count} new item is sent to {where} to be classified or named; items "
        "that need no AI (an input with a fixed category that keeps names, a sensitive name, "
        "duplicates) are not sent.",
        other="At most {count} new items are sent to {where} to be classified or named; items "
        "that need no AI (an input with a fixed category that keeps names, a sensitive name, "
        "duplicates) are not sent.",
    ),
    "organize.unchecked": (
        "Ollama on another computer is asked whether it is ready only when you press the button."
    ),
    "organize.arrivals": (
        "Items that arrive in the input folders before the run starts are organized too, as "
        "by any run."
    ),
    "organize.changed_at_start": (
        "The settings changed between your confirmation and the start of the run: nothing "
        "was looked at or moved. Open Organize now again to see what it would do now."
    ),
    "organize.long": (
        "It has been going on for more than 30 minutes. `flib status` in Terminal says "
        "whether a run is still going on; Activity lists it once it ends."
    ),
    "organize.leaves_label": "What leaves this Mac",
    "organize.leaves_only": (
        "No new item is sent to be classified, but filing them sends this off the Mac:"
    ),
    "organize.leaves": "Leaves this Mac: {what}, to {where}.",
    "organize.cap": "This run stops sending at {cap} (`limits.max_cost_usd_per_run`).",
    "organize.no_cap": "No cost cap per run is set (`limits.max_cost_usd_per_run`).",
    "organize.undo_note": "Activity lists what it moved, and Undo puts it back.",
    "organize.send": Plural(
        one="Send and organize {count} item", other="Send and organize {count} items"
    ),
    "organize.go": Plural(one="Organize {count} item", other="Organize {count} items"),
    "organize.back": "Back to Status",
    "organize.to_settings": "Open Settings",
    "organize.nothing_new": "Nothing new to organize in your input folders.",
    "organize.busy": (
        "A run is going on (the daily run, watch mode, the menu bar or `flib run`); it "
        "organizes what is there. Nothing was started."
    ),
    "organize.simulating": (
        "A `flib simulate` is sending these files right now. Nothing was started; try again "
        "when it is done."
    ),
    "organize.changed": (
        "The input folders or the settings changed since this page showed what a run would "
        "do. Nothing was started: look again."
    ),
    "organize.config_problem": (
        "The configuration file cannot be used as it is. Nothing was started: the Settings "
        "page says what to fix."
    ),
    "organize.unreadable_inputs": (
        "flib cannot read the input folders (macOS privacy settings, or a disk that is not "
        "connected). Nothing was started; `flib doctor` says more."
    ),
    "organize.not_started": (
        "flib could not start the run. Nothing was started; run `flib run` in Terminal."
    ),
    "organize.newer_index": (
        "The index is from a newer flib. Nothing was started; upgrade file-librarian."
    ),
    "organize.older_index": (
        "The index is from an older flib. Nothing was started; run `flib run` once in "
        "Terminal to update it."
    ),
    "organize.provider.unknown": (
        "The configuration names a provider this flib does not have. Nothing was started."
    ),
    "organize.provider.no_key": (
        "No Anthropic API key is set, so nothing can be classified. Nothing was started: "
        "set one with `flib key set`, or choose another provider in Settings."
    ),
    "organize.provider.no_claude": (
        "Claude Code (`claude`) is not installed, so nothing can be classified. Nothing was "
        "started: install it, or choose another provider in Settings."
    ),
    "organize.provider.no_ollama": (
        "Ollama does not answer, or does not have the model, so nothing can be classified. "
        "Nothing was started: start Ollama (`ollama serve` or the Ollama app), or choose "
        "another provider in Settings."
    ),
    "organize.running": Plural(
        one="Organizing {count} item, since {when}…",
        other="Organizing {count} items, since {when}…",
    ),
    "organize.busy_now": "A run is going on; it organizes what is there.",
    "organize.reload": "Reload",
    "organize.gave_way": (
        "Another run started first and organizes these files; nothing else was started."
    ),
    "organize.failed": (
        "The run stopped before it finished. Activity lists what it did, `flib status` says "
        "what failed, and `flib doctor` checks the setup."
    ),
    "organize.done": "Organized: {done}.",
    "organize.done_nothing": "The run finished; it moved nothing.",
    "organize.to_activity": "See in Activity",
    "organize.undo": "Undo this run",
}

PT_BR: dict[str, Entry] = {
    "ended.title": "Sessão encerrada",
    "ended.heading": "Esta sessão terminou",
    "ended.lead": (
        "Cada link do `flib ui` funciona uma vez só, e a interface fecha quando não está em "
        "uso. Você já pode fechar esta aba."
    ),
    "ended.again": "Para uma nova sessão, rode `flib ui` no Terminal.",
    "stolen.title": "Sessão encerrada por segurança",
    "stolen.heading": "Esta sessão foi encerrada porque o link dela foi aberto duas vezes",
    "stolen.lead": (
        "O link que o `flib ui` abriu funciona uma vez só. Ele foi usado de novo, por um "
        "navegador ou programa que não tinha a sessão; então outra pessoa ou programa neste Mac "
        "pode ter visto o link, e o flib ui encerrou a sessão e está fechando. Nada foi movido "
        "nem alterado."
    ),
    "stolen.again": (
        "Rode `flib ui` no Terminal para uma nova sessão. Se foi você quem abriu o link de "
        "novo (em outro navegador, ou uma cópia dele), foi só isso; se não, verifique o que "
        "mais está rodando neste Mac."
    ),
    "waiting.title": "Ainda não aberto",
    "waiting.heading": "Esta sessão ainda não começou",
    "waiting.lead": (
        "O flib ui está esperando que o link dele seja aberto: a página que ele abriu no seu "
        "navegador ao iniciar, ou o link que mostrou no Terminal (`flib ui --no-browser`)."
    ),
    "waiting.again": (
        "Use essa página ou esse link; ele funciona uma vez só. Se não estiver mais lá, "
        "pressione Ctrl-C onde o `flib ui` está rodando e rode de novo."
    ),
    "elsewhere.title": "Aberto em outra janela",
    "elsewhere.heading": "O flib ui está aberto em outra janela",
    "elsewhere.lead": (
        "A sessão que o `flib ui` iniciou pertence ao navegador ou à janela que abriu o link "
        "primeiro; esta aqui não tem a sessão."
    ),
    "elsewhere.move": (
        "Use aquela janela. Para trazer a sessão para cá, escolha Encerrar sessão lá (ou "
        "pressione Ctrl-C onde o `flib ui` está rodando) e rode `flib ui` de novo."
    ),
    "opening.title": "Abrindo",
    "opening.heading": "Sessão iniciada",
    "opening.continue": "Continuar para o file-librarian",
    "open.heading": "Abrindo o file-librarian",
    "handoff.title": "Abrindo o file-librarian",
    "handoff.opening": "Abrindo o file-librarian…",
    "handoff.no_script": (
        "Esta página precisa de JavaScript. Rode `flib ui --no-browser` para receber um link."
    ),
    "handoff.done": "O file-librarian abriu neste navegador. Você já pode fechar esta aba.",
    "status.title": "Status",
    "status.loading": "Carregando…",
    "status.no_script": (
        "Esta página mostra as contagens com JavaScript. `flib status` no Terminal mostra o mesmo."
    ),
    "status.review": "Revisão",
    "status.go_review": "Revisar agora",
    "status.failed": "Com falha",
    "status.left": "Deixados no lugar",
    "status.sensitive_note": "Arquivos sensíveis, nunca movidos nem enviados a lugar nenhum.",
    "status.duplicates": "Duplicados separados",
    "status.nothing_deleted": "Nada é apagado.",
    "status.runs": "Execuções",
    "status.last_run": "Última execução",
    "status.next_run": "Próxima execução",
    "status.today": "Hoje",
    "status.month": "Este mês",
    "status.none_yet": "nenhuma ainda",
    "status.none_scheduled": "nenhuma agendada",
    "status.refresh": "Atualizar",
    "status.go_activity": "Ver na Atividade",
    "status.set_schedule": "Agendar",
    "organize.button": "Organizar agora…",
    "organize.title": "Organizar agora",
    "organize.lead": Plural(
        zero="Nenhum item novo nas suas pastas de entrada.",
        one="O flib examina o {count} item novo nas suas pastas de entrada e o arquiva, como "
        "o `flib run` faz: classificado, renomeado e movido para a categoria dele, ou para a "
        "revisão quando não tem certeza.",
        other="O flib examina os {count} itens novos nas suas pastas de entrada e os arquiva, "
        "como o `flib run` faz: classificados, renomeados e movidos para as categorias deles, "
        "ou para a revisão quando não tem certeza.",
    ),
    "organize.duplicates": Plural(
        zero="Nenhum item igual a um arquivo já arquivado.",
        one="{count} item tem o mesmo conteúdo de um arquivo já arquivado: ele fica separado "
        "na pasta de duplicados, nunca apagado.",
        other="{count} itens têm o mesmo conteúdo de arquivos já arquivados: eles ficam "
        "separados na pasta de duplicados, nunca apagados.",
    ),
    "organize.later": Plural(
        zero="Nenhum outro item espera a próxima execução.",
        one="Mais {count} está pronto e espera a próxima execução (`limits.max_files_per_run`).",
        other="Mais {count} estão prontos e esperam a próxima execução "
        "(`limits.max_files_per_run`).",
    ),
    "organize.skipped": Plural(
        zero="Nenhum item fica onde está: {why}.",
        one="{count} item fica onde está por enquanto: {why}.",
        other="{count} itens ficam onde estão por enquanto: {why}.",
    ),
    "organize.skipped_locked": "Uma execução com o Mac desbloqueado os pega.",
    "organize.who": "Classificado por {provider}.",
    "organize.local": "Classificado por {provider}: nada sai deste Mac.",
    "organize.by_type": (
        "Separados por tipo, sem IA: os nomes são mantidos, nada sai deste Mac e não custa nada."
    ),
    "organize.what": (
        "Cada item enviado vai com o nome, o tamanho e a data de download, o endereço de onde "
        "veio (sem o que vem depois de `?` ou `#`, e com o que parece um token substituído) e "
        "até {chars} caracteres do texto dele (para uma pasta, os nomes dentro dela){extra}. "
        "Suas correções de categoria anteriores vão junto como exemplos. Um arquivo que "
        "combina com `never_send` vai sem o texto e só com o site de onde veio; arquivos "
        "sensíveis nunca são enviados."
    ),
    "organize.sent": Plural(
        zero="Nenhum item novo é enviado para {where}.",
        one="No máximo {count} item novo é enviado para {where} para ser classificado ou "
        "nomeado; itens que não precisam de IA (uma entrada com categoria fixa que mantém os "
        "nomes, um nome sensível, duplicados) não são enviados.",
        other="No máximo {count} itens novos são enviados para {where} para serem "
        "classificados ou nomeados; itens que não precisam de IA (uma entrada com categoria "
        "fixa que mantém os nomes, um nome sensível, duplicados) não são enviados.",
    ),
    "organize.unchecked": (
        "O Ollama em outro computador só é consultado sobre estar pronto quando você aperta o "
        "botão."
    ),
    "organize.arrivals": (
        "Itens que chegarem às pastas de entrada antes de a execução começar também são "
        "organizados, como em qualquer execução."
    ),
    "organize.changed_at_start": (
        "As configurações mudaram entre a sua confirmação e o início da execução: nada foi "
        "examinado nem movido. Abra Organizar agora de novo para ver o que ela faria agora."
    ),
    "organize.long": (
        "Ela está em andamento há mais de 30 minutos. O `flib status` no Terminal diz se uma "
        "execução ainda está em andamento; a Atividade a lista quando ela terminar."
    ),
    "organize.leaves_label": "O que sai deste Mac",
    "organize.leaves_only": (
        "Nenhum item novo é enviado para ser classificado, mas arquivá-los envia isto para "
        "fora deste Mac:"
    ),
    "organize.leaves": "Sai deste Mac: {what}, para {where}.",
    "organize.cap": (
        "Esta execução para de enviar ao chegar a {cap} (`limits.max_cost_usd_per_run`)."
    ),
    "organize.no_cap": "Não há limite de custo por execução (`limits.max_cost_usd_per_run`).",
    "organize.undo_note": "A Atividade lista o que foi movido, e Desfazer põe de volta.",
    "organize.send": Plural(
        zero="Enviar e organizar",
        one="Enviar e organizar {count} item",
        other="Enviar e organizar {count} itens",
    ),
    "organize.go": Plural(
        zero="Organizar", one="Organizar {count} item", other="Organizar {count} itens"
    ),
    "organize.back": "Voltar ao Status",
    "organize.to_settings": "Abrir Configurações",
    "organize.nothing_new": "Nada novo para organizar nas suas pastas de entrada.",
    "organize.busy": (
        "Uma execução está em andamento (a diária, o modo watch, a barra de menus ou o "
        "`flib run`); ela organiza o que estiver lá. Nada foi iniciado."
    ),
    "organize.simulating": (
        "Um `flib simulate` está enviando estes arquivos agora. Nada foi iniciado; tente de "
        "novo quando ele terminar."
    ),
    "organize.changed": (
        "As pastas de entrada ou as configurações mudaram desde que esta página mostrou o que "
        "uma execução faria. Nada foi iniciado: veja de novo."
    ),
    "organize.config_problem": (
        "O arquivo de configuração não pode ser usado como está. Nada foi iniciado: a página "
        "Configurações diz o que corrigir."
    ),
    "organize.unreadable_inputs": (
        "O flib não consegue ler as pastas de entrada (ajustes de privacidade do macOS, ou "
        "um disco que não está conectado). Nada foi iniciado; o `flib doctor` diz mais."
    ),
    "organize.not_started": (
        "O flib não conseguiu iniciar a execução. Nada foi iniciado; rode `flib run` no Terminal."
    ),
    "organize.newer_index": (
        "O índice é de um flib mais novo. Nada foi iniciado; atualize o file-librarian."
    ),
    "organize.older_index": (
        "O índice é de um flib mais antigo. Nada foi iniciado; rode `flib run` uma vez no "
        "Terminal para atualizá-lo."
    ),
    "organize.provider.unknown": (
        "A configuração indica um provedor que este flib não tem. Nada foi iniciado."
    ),
    "organize.provider.no_key": (
        "Nenhuma chave da API da Anthropic está definida, então nada pode ser classificado. "
        "Nada foi iniciado: defina uma com `flib key set`, ou escolha outro provedor nas "
        "Configurações."
    ),
    "organize.provider.no_claude": (
        "O Claude Code (`claude`) não está instalado, então nada pode ser classificado. Nada "
        "foi iniciado: instale-o, ou escolha outro provedor nas Configurações."
    ),
    "organize.provider.no_ollama": (
        "O Ollama não responde, ou não tem o modelo, então nada pode ser classificado. Nada "
        "foi iniciado: inicie o Ollama (`ollama serve` ou o app do Ollama), ou escolha outro "
        "provedor nas Configurações."
    ),
    "organize.running": Plural(
        zero="Organizando, desde {when}…",
        one="Organizando {count} item, desde {when}…",
        other="Organizando {count} itens, desde {when}…",
    ),
    "organize.busy_now": "Uma execução está em andamento; ela organiza o que estiver lá.",
    "organize.reload": "Recarregar",
    "organize.gave_way": (
        "Outra execução começou antes e organiza estes arquivos; nada mais foi iniciado."
    ),
    "organize.failed": (
        "A execução parou antes de terminar. A Atividade lista o que ela fez, o `flib status` "
        "diz o que falhou e o `flib doctor` verifica a instalação."
    ),
    "organize.done": "Organizado: {done}.",
    "organize.done_nothing": "A execução terminou; ela não moveu nada.",
    "organize.to_activity": "Ver na Atividade",
    "organize.undo": "Desfazer esta execução",
}
