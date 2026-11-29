"""What ``ui/static/status.js`` writes on the Status page; see ``i18n.messages``.

The page carries these (``SCRIPT_IDS``, in the language of the request) in a
``<meta>`` element, with how to show numbers, dates and plurals
(``formats.for_scripts``): the script fills in placeholders and picks plural
forms as the server does, and puts text in with ``textContent`` only.
"""

from __future__ import annotations

from file_librarian.i18n import Entry, Lang, Plural, entry

EN: dict[str, Entry] = {
    "js.nothing_waits": "Nothing needs you right now.",
    "js.nothing_to_review": "Nothing to review.",
    "js.oldest_today": "The oldest arrived today.",
    "js.oldest_days": Plural(
        one="The oldest has waited {count}\u00a0day.",
        other="The oldest has waited {count}\u00a0days.",
    ),
    "js.failed_retried": Plural(
        one="{count} file: {error}. flib will try again on the next run.",
        other="{count} files: {error}. flib will try again on the next run.",
    ),
    "js.failed_given_up": Plural(
        one="{count} file: {error}. Not tried again.",
        other="{count} files: {error}. Not tried again.",
    ),
    "js.due_note": Plural(
        zero="Nothing is due in the next {days}.",
        one="{upcoming} is due in the next {days}.",
        other="{upcoming} are due in the next {days}.",
        by="upcoming",
    ),
    "js.days": Plural(one="{count} day", other="{count} days"),
    "js.due_after_run": "After the first run.",
    "js.sensitive_note": Plural(
        one="Sensitive file, never moved or sent anywhere.",
        other="Sensitive files, never moved or sent anywhere.",
    ),
    "js.last_run": "{when}, {trigger}: {organized}, {review}, {failed}; {cost}",
    "js.none_yet": "None yet",
    "js.trigger.schedule": "daily run",
    "js.trigger.manual": "by hand",
    "js.trigger.mcp": "from an assistant",
    "js.trigger.watch": "on arrival",
    "js.trigger.reprocess": "reprocess",
    "js.not_scheduled": "Not scheduled",
    "js.watching": "As files arrive",
    "js.watch_not_loaded": "As files arrive: set up, but not running",
    "js.next_and_watch": "{when}, and as files arrive",
    "js.not_loaded": "Set up, but not running",
    "js.today": "Automatic runs: {cost}",
    "js.today_cap": "Automatic runs: {cost} (daily cap {cap})",
    "js.today_cap_reached": "Automatic runs: {cost} (daily cap {cap}), cap reached",
    "js.month_unpriced": "{cost} (plus {runs} without a cost)",
    "js.runs": Plural(one="{count} run", other="{count} runs"),
    "js.unreadable": "Could not read the status: {error}",
    "js.reason.low_confidence": Plural(one="{count} unsure file", other="{count} unsure files"),
    "js.reason.unknown_category": Plural(
        one="{count} file with a category that is not set up",
        other="{count} files with a category that is not set up",
    ),
    "js.reason.category_removed": Plural(
        one="{count} file whose category was removed",
        other="{count} files whose category was removed",
    ),
    "js.reason.moved_by_hand": Plural(
        one="{count} file moved there by hand", other="{count} files moved there by hand"
    ),
    "js.reason.none": Plural(
        one="{count} file filed before flib kept a reason",
        other="{count} files filed before flib kept a reason",
    ),
    "js.suggested": "{line}, suggested {suggested}",
    "js.nothing_failed": "Nothing failed.",
    "js.waiting_parts": "Waiting for you: {parts}.",
    "js.part_review": Plural(one="{count} to review", other="{count} to review"),
    "js.part_failed": Plural(one="{count} failed", other="{count} failed"),
    "js.part_overdue": Plural(one="{count} overdue", other="{count} overdue"),
    "js.last_run_did": "{when}, {trigger}: {done}; {cost}",
    "js.fresh": "flib has not run yet.",
    "js.due_note_overdue": Plural(
        zero="{overdue}, nothing else due in the next {days}.",
        one="{overdue}, {upcoming} due in the next {days}.",
        other="{overdue}, {upcoming} due in the next {days}.",
        by="upcoming",
    ),
}

PT_BR: dict[str, Entry] = {
    "js.nothing_waits": "Nada espera por você agora.",
    "js.nothing_to_review": "Nada para revisar.",
    "js.oldest_today": "O mais antigo chegou hoje.",
    "js.oldest_days": Plural(
        zero="O mais antigo chegou hoje.",
        one="O mais antigo espera há {count}\u00a0dia.",
        other="O mais antigo espera há {count}\u00a0dias.",
    ),
    "js.failed_retried": Plural(
        zero="Nenhum arquivo com falha.",
        one=("{count} arquivo: {error}. O flib vai tentar de novo na próxima execução."),
        other=("{count} arquivos: {error}. O flib vai tentar de novo na próxima execução."),
    ),
    "js.failed_given_up": Plural(
        zero="Nenhum arquivo com falha.",
        one="{count} arquivo: {error}. Sem nova tentativa.",
        other="{count} arquivos: {error}. Sem nova tentativa.",
    ),
    "js.due_note": Plural(
        zero="Nada vence nos próximos {days}.",
        one="{upcoming} vence nos próximos {days}.",
        other="{upcoming} vencem nos próximos {days}.",
        by="upcoming",
    ),
    "js.days": Plural(zero="nenhum dia", one="{count} dia", other="{count} dias"),
    "js.due_after_run": "Depois da primeira execução.",
    "js.sensitive_note": Plural(
        one="Arquivo sensível, nunca movido nem enviado a lugar nenhum.",
        other="Arquivos sensíveis, nunca movidos nem enviados a lugar nenhum.",
    ),
    "js.last_run": "{when}, {trigger}: {organized}, {review}, {failed}; {cost}",
    "js.none_yet": "Nenhuma ainda",
    "js.trigger.schedule": "execução diária",
    "js.trigger.manual": "manual",
    "js.trigger.mcp": "por um assistente",
    "js.trigger.watch": "na chegada (observação)",
    "js.trigger.reprocess": "reclassificação",
    "js.not_scheduled": "Nada agendado",
    "js.watching": "Quando chegarem arquivos",
    "js.watch_not_loaded": "Quando chegarem arquivos: configurado, mas não está rodando",
    "js.next_and_watch": "{when}, e quando chegarem arquivos",
    "js.not_loaded": "Configurado, mas não está rodando",
    "js.today": "Execuções automáticas: {cost}",
    "js.today_cap": "Execuções automáticas: {cost} (limite diário de {cap})",
    "js.today_cap_reached": (
        "Execuções automáticas: {cost} (limite diário de {cap}), limite atingido"
    ),
    "js.month_unpriced": "{cost} (mais {runs} sem custo registrado)",
    "js.runs": Plural(zero="nenhuma execução", one="{count} execução", other="{count} execuções"),
    "js.unreadable": "Não foi possível ler o status: {error}",
    "js.reason.low_confidence": Plural(
        zero="nenhum arquivo com dúvida",
        one="{count} arquivo com dúvida",
        other="{count} arquivos com dúvida",
    ),
    "js.reason.unknown_category": Plural(
        zero="nenhum arquivo com uma categoria não configurada",
        one="{count} arquivo com uma categoria não configurada",
        other="{count} arquivos com uma categoria não configurada",
    ),
    "js.reason.category_removed": Plural(
        zero="nenhum arquivo cuja categoria foi removida",
        one="{count} arquivo cuja categoria foi removida",
        other="{count} arquivos cuja categoria foi removida",
    ),
    "js.reason.moved_by_hand": Plural(
        zero="nenhum arquivo movido para lá à mão",
        one="{count} arquivo movido para lá à mão",
        other="{count} arquivos movidos para lá à mão",
    ),
    "js.reason.none": Plural(
        zero="nenhum arquivo organizado antes de o flib guardar o motivo",
        one="{count} arquivo organizado antes de o flib guardar o motivo",
        other="{count} arquivos organizados antes de o flib guardar o motivo",
    ),
    "js.suggested": "{line}, sugestão: {suggested}",
    "js.nothing_failed": "Nenhuma falha.",
    "js.waiting_parts": "Esperando por você: {parts}.",
    "js.part_review": Plural(
        zero="nenhum para revisar", one="{count} para revisar", other="{count} para revisar"
    ),
    "js.part_failed": Plural(
        zero="nenhum com falha", one="{count} com falha", other="{count} com falha"
    ),
    "js.part_overdue": Plural(
        zero="nenhum vencido", one="{count} vencido", other="{count} vencidos"
    ),
    "js.last_run_did": "{when}, {trigger}: {done}; {cost}",
    "js.fresh": "O flib ainda não rodou.",
    "js.due_note_overdue": Plural(
        zero="{overdue}, nada mais vence nos próximos {days}.",
        one=("{overdue}, {upcoming} vence nos próximos {days}."),
        other=("{overdue}, {upcoming} vencem nos próximos {days}."),
        by="upcoming",
    ),
}

SCRIPT_IDS: tuple[str, ...] = (
    *EN,
    "common.no_cost",
    "common.no_cost_recorded",
    "activity.organized",
    "activity.to_review",
    "activity.failed",
    "activity.no_files",
)
"""Every message ``status.js`` uses, its own and a few shared with other pages."""


def bundle(lang: Lang) -> dict[str, object]:
    """What the Status page hands its script: the messages in ``lang`` and the formats."""
    from file_librarian.i18n import formats

    messages: dict[str, object] = {}
    for msg_id in SCRIPT_IDS:
        found = entry(lang, msg_id)
        if isinstance(found, str):
            messages[msg_id] = found
        else:
            forms = {"one": found.one, "other": found.other, "by": found.by}
            messages[msg_id] = forms if found.zero is None else {**forms, "zero": found.zero}
    return {"formats": formats.for_scripts(lang), "m": messages, "failures": failures(lang)}


FAILURE_KINDS = (
    "cannot plan",
    "classification failed",
    "invalid answer",
    "move failed",
    "not enough space at the destination; retried next run",
    "unknown error",
)
"""What a failed file's error starts with (``status.error_kind``), as the index keeps it."""


def failures(lang: Lang) -> dict[str, str]:
    """Each kind of failure in ``lang``'s words (``i18n.core.detail``): the script shows a
    failure the catalogue knows in the page's language, never in the index's English."""
    from file_librarian import i18n
    from file_librarian.i18n.core import detail

    with i18n.using(lang):
        return {kind: str(detail(kind)) for kind in FAILURE_KINDS}
