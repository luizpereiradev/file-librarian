"""The page frame, refusals and words several pages share; see ``i18n.messages``."""

from __future__ import annotations

from file_librarian.i18n import Entry

EN: dict[str, Entry] = {
    # the frame (ui.markup)
    "nav.label": "Pages",
    "nav.status": "Status",
    "nav.review": "Review",
    "nav.search": "Search",
    "nav.activity": "Activity",
    "nav.settings": "Settings",
    "frame.skip": "Skip to content",
    "frame.end_session": "End session",
    # refusals as pages (ui.server, ui.views.problem_page)
    "problem.title.400": "That link didn't work",
    "problem.title.403": "This page is out of date",
    "problem.title.404": "Page not found",
    "problem.title.413": "Too much to send at once",
    "problem.title.502": "macOS couldn't open it",
    "problem.title.503": "Not available right now",
    "problem.title.other": "Error {code}",
    "problem.bad_request": "It may be old or mistyped: start again from Status.",
    "problem.not_found": "There is no page at this address: start again from Status.",
    "problem.too_large": (
        "That was more than one form can send, and nothing was changed. Go back, shorten "
        "what you typed (long hints, say) or save fewer changes at a time, and try again."
    ),
    "problem.stale_form": (
        "This form is from an earlier page or an earlier flib ui session. Reload the page and "
        "try again."
    ),
    "problem.stale_session": (
        "This page is from an earlier flib ui session, or that session has ended. Run "
        "`flib ui` in Terminal for a new one."
    ),
    # shared by several pages
    "common.open": "Open",
    "common.reveal": "Show in Finder",
    "common.open_named": "Open: {name}",
    "common.reveal_named": "Show in Finder: {name}",
    "common.cancel": "Cancel",
    "common.back_to_review": "Back to Review",
    "common.missing": "missing: moved by hand?",
    "common.in_review": "in review",
    "common.no_index": "Nothing filed yet: the first `flib run` starts the library.",
    "common.unreadable": "Cannot read the index",
    "common.no_cost": "no cost",
    "common.no_cost_recorded": "no cost recorded",
    "common.busy": (
        "A flib run, or another change, is going on now. Nothing was done. Try again "
        "when it finishes."
    ),
    # kinds of document (models.Kind): the code is the value, this its label
    "kind.bill": "bill",
    "kind.receipt": "receipt",
    "kind.invoice": "invoice",
    "kind.statement": "statement",
    "kind.contract": "contract",
    "kind.payslip": "payslip",
    "kind.tax": "tax",
    "kind.ticket": "ticket",
    "kind.policy": "policy",
    "kind.report": "report",
    "kind.form": "form",
    "kind.letter": "letter",
    "kind.manual": "manual",
    "kind.other": "other kind",
    "nav.menu": "Menu",
    "frame.local": "Local only",
    "frame.local_title": "Served by this Mac only, while flib ui runs",
    "frame.demo": "Demo mode",
    "frame.demo_title": (
        "Demo mode: automatic runs are paused; `flib run` works by hand. No AI classifies "
        "anything: every file goes to one category. Settings sets up a real AI."
    ),
    "frame.in_terminal": "In Terminal",
    "frame.privacy": (
        "This interface is served by this Mac only, while `flib ui` runs: no other "
        "device can reach it. Names and descriptions come from your files and the AI, "
        "and are shown as text only."
    ),
    "empty.schedule": "Or choose when flib runs on its own",
    "problem.to_status": "Go to Status",
    "empty.command": "flib run",
    "empty.line.status": "This page will show what needs you.",
    "empty.line.review": "Files flib is unsure about will wait here for you.",
    "empty.line.search": "After the first run, every filed file can be found here.",
    "empty.line.activity": "Each run will be listed here, with what it moved.",
    "empty.run": "To start, run flib once in Terminal:",
    "frame.from_terminal": "From Terminal",
    "empty.title.status": "Nothing to show yet",
    "empty.title.review": "No files to review",
    "empty.title.search": "Nothing to search yet",
    "empty.title.activity": "No runs yet",
}

PT_BR: dict[str, Entry] = {
    "nav.label": "Páginas",
    "nav.status": "Status",
    "nav.review": "Revisão",
    "nav.search": "Busca",
    "nav.activity": "Atividade",
    "nav.settings": "Configurações",
    "frame.skip": "Pular para o conteúdo",
    "frame.end_session": "Encerrar sessão",
    "problem.title.400": "Esse link não funcionou",
    "problem.title.403": "Esta página está desatualizada",
    "problem.title.404": "Página não encontrada",
    "problem.title.413": "Grande demais para enviar de uma vez",
    "problem.title.502": "O macOS não conseguiu abrir",
    "problem.title.503": "Indisponível no momento",
    "problem.title.other": "Erro {code}",
    "problem.bad_request": (
        "Ele pode ser antigo ou ter um erro de digitação: comece de novo pelo Status."
    ),
    "problem.not_found": "Não há nenhuma página neste endereço: comece de novo pelo Status.",
    "problem.too_large": (
        "Isso é mais do que um formulário pode enviar, e nada foi alterado. Volte, encurte "
        "o que você digitou (dicas longas, por exemplo) ou salve menos mudanças de cada vez "
        "e tente de novo."
    ),
    "problem.stale_form": (
        "Este formulário é de uma página anterior ou de uma sessão anterior do flib ui. "
        "Recarregue a página e tente de novo."
    ),
    "problem.stale_session": (
        "Esta página é de uma sessão anterior do flib ui, ou essa sessão terminou. Rode "
        "`flib ui` no Terminal para começar outra."
    ),
    "common.open": "Abrir",
    "common.reveal": "Mostrar no Finder",
    "common.open_named": "Abrir: {name}",
    "common.reveal_named": "Mostrar no Finder: {name}",
    "common.cancel": "Cancelar",
    "common.back_to_review": "Voltar para a Revisão",
    "common.missing": "sumiu: movido à mão?",
    "common.in_review": "em revisão",
    "common.no_index": (
        "Nada organizado ainda: a primeira execução de `flib run` começa a biblioteca."
    ),
    "common.unreadable": "Não foi possível ler o índice",
    "common.no_cost": "sem custo",
    "common.no_cost_recorded": "custo não registrado",
    "common.busy": (
        "Uma execução do flib, ou outra alteração, está em andamento. Nada foi feito. "
        "Tente de novo quando terminar."
    ),
    # kinds of document (models.Kind): the code is the value, this its label
    "kind.bill": "conta",
    "kind.receipt": "recibo",
    "kind.invoice": "fatura",
    "kind.statement": "extrato",
    "kind.contract": "contrato",
    "kind.payslip": "holerite",
    "kind.tax": "imposto",
    "kind.ticket": "bilhete",
    "kind.policy": "apólice",
    "kind.report": "relatório",
    "kind.form": "formulário",
    "kind.letter": "carta",
    "kind.manual": "manual",
    "kind.other": "outro tipo",
    "nav.menu": "Menu",
    "frame.local": "Só neste Mac",
    "frame.local_title": "Servido só por este Mac, enquanto o flib ui estiver rodando",
    "frame.demo": "Modo de demonstração",
    "frame.demo_title": (
        "Modo de demonstração: as execuções automáticas estão pausadas; organizar à mão "
        "funciona. Nenhuma IA classifica nada: todo arquivo vai para uma categoria só. "
        "As Configurações escolhem uma IA de verdade."
    ),
    "frame.in_terminal": "No Terminal",
    "frame.privacy": (
        "Esta interface é servida só por este Mac, enquanto o `flib ui` estiver "
        "rodando: nenhum outro aparelho chega até ela. Nomes e descrições vêm dos seus "
        "arquivos e da IA, e aparecem aqui só como texto."
    ),
    "empty.schedule": "Ou escolha quando o flib roda sozinho",
    "problem.to_status": "Ir para o Status",
    "empty.command": "flib run",
    "empty.line.status": "Esta página vai mostrar o que precisa de você.",
    "empty.line.review": (
        "Os arquivos sobre os quais o flib ficar em dúvida vão esperar aqui por você."
    ),
    "empty.line.search": (
        "Depois da primeira execução, todo arquivo organizado pode ser encontrado aqui."
    ),
    "empty.line.activity": "Cada execução vai aparecer aqui, com o que ela moveu.",
    "empty.run": "Para começar, rode o flib uma vez no Terminal:",
    "frame.from_terminal": "Pelo Terminal",
    "empty.title.status": "Nada para mostrar ainda",
    "empty.title.review": "Nenhum arquivo para revisar",
    "empty.title.search": "Nada para buscar ainda",
    "empty.title.activity": "Nenhuma execução ainda",
}
