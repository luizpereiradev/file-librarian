"""The menu bar item (``menubar``, ``menubar_state``); see ``i18n.messages``.

The menu's fixed entries are put in the applet when it is built (``menubar.script``),
in the configuration's language; a change of language rebuilds it (the Settings
page asks, and ``flib menu --refresh`` / ``flib schedule --refresh`` find it out of
date). The state line and the next-run line are written by flib in ``state.json``
in the language of the moment. Counts only, never a file name.
"""

from __future__ import annotations

from file_librarian.i18n import Entry, Plural

EN: dict[str, Entry] = {
    # the applet's fixed entries
    "menu.open_status": "Open flib",
    "menu.review": "Review",
    "menu.organize": "Organize now",
    "menu.settings": "Settings…",
    "menu.quit": "Quit",
    "menu.default_line": "No word from flib yet",
    "menu.stale_line": "The last run did not finish (`flib status`)",
    # state.json's line and next
    "menu.organizing": "Organizing…",
    "menu.unreadable": "Cannot read flib's index (`flib doctor`)",
    "menu.problem.run_failed": "flib could not run (`flib doctor` says why)",
    "menu.problem.no_access": "macOS denied a folder (`flib doctor`)",
    "menu.problem.provider_unreachable": "the AI provider is not answering; files wait",
    "menu.to_review": Plural(one="{count} file to review", other="{count} files to review"),
    "menu.failed": Plural(one="{count} failed", other="{count} failed"),
    "menu.nothing": "Nothing pending",
    "menu.demo": "Demo mode: automatic runs paused",
    "menu.not_scheduled": "Not scheduled",
    "menu.not_active": "Schedule not active (`flib schedule`)",
    "menu.cannot_run": "The schedule cannot run (`flib schedule --refresh`)",
    "menu.on_arrival": "Runs as files arrive",
    "menu.next_and_watch": "Next run {when}, and as files arrive",
    "menu.next": "Next run {when}",
}

PT_BR: dict[str, Entry] = {
    "menu.open_status": "Abrir o flib",
    "menu.review": "Revisão",
    "menu.organize": "Organizar agora",
    "menu.settings": "Configurações…",
    "menu.quit": "Sair",
    "menu.default_line": "Ainda sem notícias do flib",
    "menu.stale_line": "A última execução não terminou (`flib status`)",
    "menu.organizing": "Organizando…",
    "menu.unreadable": "Não foi possível ler o índice do flib (`flib doctor`)",
    "menu.problem.run_failed": "O flib não conseguiu rodar (`flib doctor` diz por quê)",
    "menu.problem.no_access": "O macOS negou acesso a uma pasta (`flib doctor`)",
    "menu.problem.provider_unreachable": (
        "O provedor de IA não está respondendo; os arquivos esperam"
    ),
    "menu.to_review": Plural(
        zero="nenhum arquivo para revisar",
        one="{count} arquivo para revisar",
        other="{count} arquivos para revisar",
    ),
    "menu.failed": Plural(
        zero="nenhum com falha", one="{count} com falha", other="{count} com falha"
    ),
    "menu.nothing": "Nada pendente",
    "menu.demo": "Modo de demonstração: execuções automáticas pausadas",
    "menu.not_scheduled": "Sem agendamento",
    "menu.not_active": "Agendamento inativo (`flib schedule`)",
    "menu.cannot_run": "O agendamento não consegue rodar (`flib schedule --refresh`)",
    "menu.on_arrival": "Roda quando chegarem arquivos",
    "menu.next_and_watch": "Próxima execução {when}, e quando chegarem arquivos",
    "menu.next": "Próxima execução {when}",
}
