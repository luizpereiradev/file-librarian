"""Review, Accept all and Undo (``ui/review.py``), what the actions say (``ui/actions.py``)
and flib's core texts about fixes and undo (``i18n.core``); see
``file_librarian.i18n.messages``.

An outcome about one file is shown as the file's name followed by what happened
to it ("holiday photo.jpg is now in Images."): those messages are written as what
follows the name, in both languages.
"""

from __future__ import annotations

from file_librarian.i18n import Entry, Plural

EN: dict[str, Entry] = {
    # what the actions say (ui.actions)
    "review.undo_this": "Undo this…",
    "review.stale": (
        "This file changed since the page was shown. It was moved, renamed or undone in "
        "another tab, from Terminal or by a run. Nothing was done. The page now shows "
        "it as it is."
    ),
    "review.stale_undo": (
        "This is no longer as the Undo page showed it: something was moved or undone since, "
        "in another tab, from Terminal or by a run. Nothing was done. Open Undo again from "
        "Review or Activity to see how it is now."
    ),
    "review.stale_group": (
        "This group changed since the list was shown. Nothing was moved. Check the list again."
    ),
    "review.not_written": (
        "The index could not be written. Anything already moved is recorded by the next flib "
        "command; see Activity."
    ),
    "review.old_index": (
        "The index is from another version of flib; the next `flib run` updates it."
    ),
    "review.sensitive": (
        "The interface does not act on sensitive files. `flib undo` in Terminal does, if you "
        "need it."
    ),
    "review.gone": "That file is not in the index any more.",
    "review.unreadable": ("flib cannot read its index now. Nothing was done."),
    "review.fix_failed": "It could not be moved. Nothing was changed.",
    "review.bad_name": "The new name is not a plain file name (no '/', ':' or leading '.').",
    "review.keeps_extension": (
        "The new name must keep the file's extension ({extension}): another extension "
        "changes what opens it. Nothing was changed."
    ),
    "review.no_extension": (
        "The new name must not end in an extension: the file has none, and one would "
        "change what opens it. Nothing was changed."
    ),
    "review.warning": "{text}.",
    "review.numbered": "is its new name: {source} was taken in {folder}/.",
    "review.now_in": "is now in {folder}.",
    "review.undo_back_in": "Undo: put it back in {folder}…",
    "review.renamed": "is its new name. It stays in review.",
    "review.undo_rename": "Undo the rename…",
    "review.undo_these": Plural(
        one="Undo: put it back in review…", other="Undo: put these {count} files back…"
    ),
    "review.accept_broken": Plural(
        one=(
            "{count} file moved to {target} and recorded; then the index could not be written, "
            "so the rest stopped there. See Activity: the next flib command records a move left "
            "half-done."
        ),
        other=(
            "{count} files moved to {target} and recorded; then the index could not be "
            "written, so the rest stopped there. See Activity: the next flib command records a "
            "move left half-done."
        ),
    ),
    "review.nothing_moved": "Nothing was moved.",
    "review.accept_moved": Plural(
        one="Moved {count} file to {target}.", other="Moved {count} files to {target}."
    ),
    "review.accept_moved_left": Plural(
        one="Moved {count} file to {target}. {left}",
        other="Moved {count} files to {target}. {left}",
    ),
    "review.accept_left": Plural(
        one="{count} file could not be moved and stays in review.",
        other="{count} files could not be moved and stay in review.",
    ),
    "review.not_moved": "It could not be moved.",
    "review.not_moved_index": "Not moved: the index could not be written.",
    "undo.reason.folder_gone": "its original folder is gone",
    "undo.reason.folder_unreadable": (
        "its original folder cannot be read; if that folder is yours, move the file back by hand"
    ),
    "undo.reason.folder_link": (
        "its original folder is now a symbolic link, which flib does not follow; if that "
        "folder is yours, move the file back by hand"
    ),
    "undo.reason.folder_replaced": (
        "its original folder is not the one it came from; if that folder is yours, move the "
        "file back by hand"
    ),
    "undo.reason.folder_unconfirmed": (
        "its original folder cannot be confirmed to be the one it came from (its volume "
        "changed); if that folder is yours, move the file back by hand"
    ),
    "undo.reason.folder_untrusted": (
        "its original folder can be changed by another account; if that folder is yours, "
        "move the file back by hand"
    ),
    "undo.reason.taken": "something else has its original name now",
    "undo.reason.not_moved_back": "it could not be moved back",
    "undo.reason.changed": "it changed since it was moved (edited by hand?)",
    "undo.back_in": "is back in {folder}.",
    "undo.skipped": "skipped: {why}.",
    "undo.warning": "warning: {why}.",
    "undo.skipped_count": Plural(one="{count} skipped", other="{count} skipped"),
    "undo.reverted": Plural(
        one="{count} index change reverted", other="{count} index changes reverted"
    ),
    # the Review page
    "review.outcome_gone": (
        "What happened there is no longer kept (only the latest are, until the session ends). "
        "Reload the page from the menu to see how things are now."
    ),
    "review.reason.low_confidence": "Not sure",
    "review.reason.unknown_category": "Category not set up",
    "review.reason.category_removed": "Category removed",
    "review.reason.moved_by_hand": "Moved there by hand",
    "review.reason.unread": "Could not be read",
    "review.reason.none": "Filed before flib kept a reason",
    "review.group_suggested": "{reason}: suggested {suggested}",
    "review.explain.low_confidence": "flib was not sure where it goes.",
    "review.explain.low_confidence_suggested": (
        "flib was not sure. Its best guess is {suggested}."
    ),
    "review.explain.unknown_category": (
        "flib suggested {suggested}, which is not one of your categories."
    ),
    "review.explain.category_removed": "Its category was removed from the configuration.",
    "review.explain.moved_by_hand": "It was moved to the Review folder outside flib.",
    "review.explain.unread": (
        "flib could not read this file, so it could not check it for secrets. "
        "Look at it before you file it."
    ),
    "review.explain.unknown": "Unknown (filed before flib recorded review reasons).",
    "review.nothing": "Nothing waits for review.",
    "review.group_chip": "{title} ({count})",
    "review.groups_label": "Groups",
    "review.more": Plural(
        one="And {count} more file; they show here once these are done.",
        other="And {count} more files; they show here once these are done.",
    ),
    "review.title": Plural(one="Review: {count} file", other="Review: {count} files"),
    "review.page": "Files {first}\u2013{last} of {total}",
    "review.page_previous": "← Previous page",
    "review.page_next": "Next page →",
    "review.pages_label": "Pages of files in review",
    "review.accept_all_link": Plural(
        one="Accept {target} for {count} file…", other="Accept {target} for all {count} files…"
    ),
    "review.accept_some_link": "Accept {target} for {count} of the {present} files…",
    "review.from": "from {folder}",
    "review.in_review": "in review ",  # its age unknown: as the page always said it
    "review.in_review_today": "in review since today",
    "review.in_review_days": Plural(
        one="in review for {count} day", other="in review for {count} days"
    ),
    "review.reconcile": "`flib reconcile` in Terminal finds it.",
    "review.accept": "Accept: {target}",
    "review.accept_named": "Accept {target}: {name}",
    "review.keep": "Keep in review (only rename it)",
    "review.move_to": "Move to {category}",
    "review.other": "Another category or a new name",
    "review.category": "Category",
    "review.category_named": "Category for {name}",
    "review.new_name_optional": "New name (optional)",
    "review.new_name_named": "New name for {name}",
    "review.put_back": "Put back where it was…",
    # Accept all
    "review.accept_all": "Accept all",
    "review.group_gone": "That group is not in review any more.",
    "review.accept_lead": Plural(
        one=(
            "This file goes to {target}. One Undo puts it back in review. A taken name gets "
            "the next free number, and nothing is overwritten."
        ),
        other=(
            "These {count} files go to {target}. One Undo puts them all back in review. A "
            "taken name gets the next free number, and nothing is overwritten."
        ),
    ),
    "review.accept_missing": Plural(
        one="{count} file of this group is missing on disk and left out.",
        other="{count} files of this group are missing on disk and left out.",
    ),
    "review.accept_capped": (
        "Only {count} move at a time. The rest stay in review for the next round."
    ),
    "review.accept_button": Plural(
        one="Move {count} file to {target}", other="Move {count} files to {target}"
    ),
    # Undo
    "undo.title": "Undo",
    "undo.old_name_back": " (gets its old name back: {name})",
    "undo.moves_label": "Moves",
    "undo.run_none": Plural(
        one=(
            "Nothing of this run can be put back now: each of its {count} file is listed below "
            "with why."
        ),
        other=(
            "Nothing of this run can be put back now: each of its {count} files is listed "
            "below with why."
        ),
    ),
    "undo.run_lead": Plural(
        one=("This puts {count} file back where it was. Nothing is ever forced or overwritten."),
        other=(
            "This puts {count} files back where they were. Nothing is ever forced or overwritten."
        ),
    ),
    "undo.run_lead_changes": Plural(
        one=(
            "This puts {count} file back where it was, and flib's records back "
            "as they were. Nothing is ever forced or overwritten."
        ),
        other=(
            "This puts {count} files back where they were, and flib's records "
            "back as they were. Nothing is ever forced or overwritten."
        ),
    ),
    "undo.run_lead_skipped": Plural(
        one=(
            "This puts {count} file back where it was; {skipped} skipped (see "
            "below). Nothing is ever forced or overwritten."
        ),
        other=(
            "This puts {count} files back where they were; {skipped} skipped (see "
            "below). Nothing is ever forced or overwritten."
        ),
    ),
    "undo.run_lead_skipped_changes": Plural(
        one=(
            "This puts {count} file back where it was ({skipped} skipped, see "
            "below), and flib's records back as they were. Nothing is ever forced or "
            "overwritten."
        ),
        other=(
            "This puts {count} files back where they were ({skipped} skipped, "
            "see below), and flib's records back as they were. Nothing is ever forced or "
            "overwritten."
        ),
    ),
    "undo.run_skipped": Plural(one="{count} is", other="{count} are"),
    "undo.run_index_only": (
        "This puts flib's records back as they were (no file moves). Nothing is ever "
        "forced or overwritten."
    ),
    "undo.inputs_note": (
        "A file put back in an input folder stays there: the next runs leave it where you put it."
    ),
    "undo.with_retry": Plural(
        one="{text} Later runs leave it where it is; to have flib file it again, run "
        "`flib retry` in Terminal.",
        other="{text} Later runs leave them where they are; to have flib file them again, "
        "run `flib retry` in Terminal.",
    ),
    "undo.file_blocked": "This file's last move cannot be undone now:",
    "undo.file_lead": "Undoing this file's last move puts it back:",
    # flib's core (i18n.core): fix and undo, with "This file" in place of the path
    "core.fix.not_organized": "This file is not a file flib organized (see `flib search`).",
    "core.fix.status": "This file is {status}; only organized or review files can be fixed.",
    "core.fix.locked": (
        "This file is protected by macOS while the Mac is locked; unlock it and try again."
    ),
    "core.fix.cloud_only": "This file is only in iCloud; download it in Finder and try again.",
    "core.fix.changed": (
        "This file changed or moved since it was indexed; run `flib reconcile` first."
    ),
    "core.fix.same_name": "This file is already there with that name.",
    "core.fix.too_long": "The new name is longer than macOS allows (255 bytes).",
    "core.undo.not_moved": "This file is not a file flib moved.",
    "core.undo.no_move": "This file has no move to undo.",
    "core.undo.no_run": "No run has moved anything yet.",
    "core.undo.nothing_left": "Run {run} has nothing left to undo.",
    "core.undo.gone": "no longer there (moved or deleted by hand)",
    "core.undo.moved_again": "moved again since, by run {run} (undo that first)",
    "core.undo.locked": "protected by macOS while the Mac is locked; unlock it and try again",
    "core.undo.cloud_only": "only in iCloud; download it in Finder and try again",
    "core.tag.not_set": "Finder tag {value} not set: {why}",
    "core.tag.not_removed": "Finder tag {value} not removed: {why}",
    "core.comment.not_set": "Spotlight comment not set: {why}",
    "core.comment.not_removed": "Spotlight comment not removed: {why}",
    "core.comment.not_updated": "Spotlight comment not updated: {why}",
    "review.jump": "Go to:",
    "review.confidence.low": "low confidence ({percent}%)",
    "review.confidence.medium": "medium confidence ({percent}%)",
    "review.confidence.high": "high confidence ({percent}%)",
    "review.rename_button": "Rename, keep in review",
    "review.move_button": "Move to this category",
    "review.button_for": " ({name})",
    "review.move_help": (
        "“Keep in review” only renames the file. Choose a category to move it. The new "
        "name is optional."
    ),
    "undo.to_activity": "See Activity",
    "undo.done": "{back}; {skipped}.",
    "undo.done_records": "flib's records are back as they were.",
    "undo.title_run": "Undo this run?",
    "undo.title_file": "Undo this move?",
    "undo.now_and_back": "now in {now}, goes back to {back}",
    "undo.done_all": "{back}.",
    "review.accept_title": Plural(
        one="Move {count} file to {target}?", other="Move {count} files to {target}?"
    ),
    "undo.title_moving": Plural(
        one="Undo moving {count} file to {folder}?", other="Undo moving {count} files to {folder}?"
    ),
    "review.choose": "Choose a category…",
    "review.move_help_choose": ("Choose a category to move it there. The new name is optional."),
    "undo.by.schedule": "The daily run did this on {when}.",
    "undo.by.manual": "You did this on {when}.",
    "undo.by.mcp": "An assistant did this on {when}.",
    "undo.by.watch": "flib did this as files arrived, on {when}.",
    "undo.by.reprocess": "A reprocess did this on {when}.",
    "undo.records_button": "Put flib's records back",
    "undo.back_review": Plural(
        one="{count} file is back in review", other="{count} files are back in review"
    ),
    "undo.back_folder": Plural(
        one="{count} file is back in {folder}", other="{count} files are back in {folder}"
    ),
    "undo.back_where": Plural(
        one="{count} file is back where it was", other="{count} files are back where they were"
    ),
    "undo.put_back_review": Plural(
        one="Put this file back in review", other="Put these {count} files back in review"
    ),
    "undo.put_back_in": Plural(
        one="Put this file back in {folder}", other="Put these {count} files back in {folder}"
    ),
    "undo.put_back_where": Plural(
        one="Put this file back where it was", other="Put these {count} files back where they were"
    ),
    "undo.restored": Plural(one="{count} restored", other="{count} restored"),
    # Add the suggested category (#155, ui.suggested)
    "review.reason.set_up_since": "Category set up since",
    "review.explain.set_up_since": (
        "flib suggested {suggested}. It was not a category then. It is now."
    ),
    "review.new.link": "Add {name} and move…",
    "review.new.link_named": "Add {name} as a category and move {file} there",
    "review.new.all_link": Plural(
        one="Add {name} and move the file…", other="Add {name} and move all {count} files…"
    ),
    "review.new.some_link": "Add {name} and move {count} of the {present} files…",
    "review.new.not_offered": (
        "This suggestion cannot be added as a category from here. {why} Choose another "
        "category under “Another category or a new name”, or add one in Settings."
    ),
    "review.new.why.too_long": "A category name has at most {limit} characters.",
    "review.new.why.invisible": (
        "It has invisible or control characters, which a category name cannot have."
    ),
    "review.new.why.trimmed": (
        "It has line breaks, or spaces at its ends, which a category name cannot have."
    ),
    "review.new.why.like_category": (
        "It looks too much like your category {category}, which may be what flib meant."
    ),
    "review.new.why.review_folder": "It is the name of the Review folder.",
    "review.new.why.duplicates_folder": "It is the name of the duplicates folder.",
    "review.new.why.not_a_folder": (
        "Something that is not a plain folder already has that name in the library."
    ),
    "review.new.why.unreadable_folder": "The library's folder of that name cannot be read.",
    "review.new.why.rules": "The configuration's rules refuse it: {problem}.",
    "review.new.why.layout": (
        "The configuration file is laid out in a way this page cannot change safely."
    ),
    "review.new.why.no_path": "This flib ui does not know its configuration file.",
    "review.new.why.file": "The configuration file cannot be changed from here: {problem}",
    "review.new.title": Plural(
        one="Add {name} as a category and move {count} file there?",
        other="Add {name} as a category and move {count} files there?",
    ),
    "review.new.lead": Plural(
        one=(
            "{name} becomes one of your categories, a folder in your library, and the file "
            "moves there. Undo puts the file back in review. The category stays: change or "
            "remove it in Settings."
        ),
        other=(
            "{name} becomes one of your categories, a folder in your library, and these "
            "{count} files move there. Undo puts them back in review. The category stays: "
            "change or remove it in Settings."
        ),
    ),
    "review.new.fact.file": "Configuration file",
    "review.new.fact.file_value": "{path} (the old version is kept as a backup)",
    "review.new.fact.folder": "Folder",
    "review.new.fact.folder_new": "{folder}, created when the first file goes there",
    "review.new.fact.folder_empty": "{folder}, already there and empty",
    "review.new.fact.folder_holds": Plural(
        one="{folder}, already there with {count} item; the files go in beside it",
        other="{folder}, already there with {count} items; the files go in beside them",
    ),
    "review.new.fact.layout": "Sub-folders",
    "review.new.fact.names": "Names",
    "review.new.fact.names_value": (
        "Files filed here later get the naming pattern. This move keeps each name."
    ),
    "review.new.fact.name": "Category name",
    "review.new.why.characters": (
        "A category name the AI wrote is added from here only when it holds letters from a "
        "to z (with accents or not), digits, single spaces and - & ' + ( ) , and starts with "
        "a letter or digit."
    ),
    "review.new.fact.hint": "Hint for flib",
    "review.new.fact.hint_value": ("None yet. A hint helps flib choose this category."),
    "review.new.later": ("A taken name gets the next free number. Nothing is overwritten."),
    "review.new.button": Plural(
        one="Add {name} and move {count} file", other="Add {name} and move {count} files"
    ),
    "review.new.file_gone": (
        "This file no longer waits in review for a category that is not set up."
    ),
    "review.new.now_set_up": "{name} is a category now: accept it on the Review page.",
    "review.new.no_longer": (
        "This file no longer waits for that category. It was handled, or the category "
        "was added. Nothing was done."
    ),
    "review.new.stale_settings": (
        "The configuration file changed since this page was shown. Nothing was done. "
        "Check the Review page again."
    ),
    "review.new.refused": "Nothing was done. {why}",
    "review.new.stays": (
        "{name} is now one of your categories, and stays one if you undo the move."
    ),
    "review.new.stays_not_moved": "{name} is now one of your categories, and stays one.",
    "review.new.to_settings": "Change or remove it in Settings",
    "review.new.not_moved": "was not moved: {why} It is still in review.",
    "review.new.none_moved": "No file was moved; they are all still in review.",
    "review.new.then": "Then this went wrong: {why}",
    "review.show_files": Plural(one="Show the file", other="Show the {count} files"),
    "review.new.details": "Details: the file, the folder, names",
    "review.more_menu": "More",
    "review.lead_count": Plural(
        one=(
            "flib wasn't sure where this file goes. Accept its suggestion, choose another "
            "category, or put it back."
        ),
        other=(
            "flib wasn't sure where these {count} files go. Accept its suggestion, choose "
            "another category, or put them back."
        ),
    ),
    "review.tag.unsure": "unsure · {percent}%",
    "review.tag.confident": "confident · {percent}%",
    "review.tag.unsure_range": "unsure · {low}\u2013{high}%",
    "review.tag.confident_range": "confident · {low}\u2013{high}%",
    "undo.named_review": Plural(
        zero="is back in review.",
        one="and {more} more are back in review.",
        other="and {more} more are back in review.",
        by="more",
    ),
    "undo.named_folder": Plural(
        zero="is back in {folder}.",
        one="and {more} more are back in {folder}.",
        other="and {more} more are back in {folder}.",
        by="more",
    ),
}

PT_BR: dict[str, Entry] = {
    "review.undo_this": "Desfazer isto…",
    "review.stale": (
        "Este arquivo mudou desde que a página foi aberta. Ele foi movido, renomeado ou "
        "desfeito em outra aba, pelo Terminal ou por uma execução. Nada foi feito. A "
        "página agora mostra como ele está."
    ),
    "review.stale_undo": (
        "Isto não está mais como a página Desfazer mostrava: algo foi movido ou desfeito "
        "depois disso, em outra aba, pelo Terminal ou por uma execução. Nada foi feito. Abra "
        "Desfazer de novo pela Revisão ou pela Atividade para ver como está agora."
    ),
    "review.stale_group": (
        "Este grupo mudou desde que a lista foi aberta. Nada foi movido. Confira a lista de novo."
    ),
    "review.not_written": (
        "Não foi possível gravar no índice. O que já foi movido fica registrado no próximo "
        "comando do flib; veja a Atividade."
    ),
    "review.old_index": (
        "O índice é de outra versão do flib; a próxima execução de `flib run` o atualiza."
    ),
    "review.sensitive": (
        "A interface não mexe em arquivos sensíveis. Se você precisar, `flib undo` no "
        "Terminal faz isso."
    ),
    "review.gone": "Esse arquivo não está mais no índice.",
    "review.unreadable": ("O flib não consegue ler o índice agora. Nada foi feito."),
    "review.fix_failed": "Não foi possível movê-lo. Nada mudou.",
    "review.bad_name": (
        "O novo nome não é um nome de arquivo simples (sem '/', ':' nem '.' no começo)."
    ),
    "review.keeps_extension": (
        "O novo nome precisa manter a extensão do arquivo ({extension}): outra extensão "
        "muda o que o abre. Nada mudou."
    ),
    "review.no_extension": (
        "O novo nome não pode terminar numa extensão: o arquivo não tem nenhuma, e uma "
        "mudaria o que o abre. Nada mudou."
    ),
    "review.warning": "{text}.",
    "review.numbered": "é o novo nome: {source} já existia em {folder}/.",
    "review.now_in": "agora está em {folder}.",
    "review.undo_back_in": "Desfazer: devolver para {folder}…",
    "review.renamed": "é o novo nome. Ele continua na revisão.",
    "review.undo_rename": "Desfazer a renomeação…",
    "review.undo_these": Plural(
        zero="Desfazer…",
        one="Desfazer: devolver para a revisão…",
        other="Desfazer: devolver estes {count} arquivos…",
    ),
    "review.accept_broken": Plural(
        zero=(
            "Nenhum arquivo foi movido para {target}: não foi possível gravar no índice, então "
            "tudo parou aí. Veja a Atividade."
        ),
        one=(
            "{count} arquivo foi movido para {target} e registrado; depois não foi possível "
            "gravar no índice, então o resto parou aí. Veja a Atividade: o próximo comando do "
            "flib registra uma movimentação que ficou pela metade."
        ),
        other=(
            "{count} arquivos foram movidos para {target} e registrados; depois não foi "
            "possível gravar no índice, então o resto parou aí. Veja a Atividade: o próximo "
            "comando do flib registra uma movimentação que ficou pela metade."
        ),
    ),
    "review.nothing_moved": "Nada foi movido.",
    "review.accept_moved": Plural(
        zero="Nenhum arquivo foi movido para {target}.",
        one="{count} arquivo movido para {target}.",
        other="{count} arquivos movidos para {target}.",
    ),
    "review.accept_moved_left": Plural(
        zero="Nenhum arquivo foi movido para {target}. {left}",
        one="{count} arquivo movido para {target}. {left}",
        other="{count} arquivos movidos para {target}. {left}",
    ),
    "review.accept_left": Plural(
        zero="Nenhum arquivo ficou para trás.",
        one="{count} arquivo não pôde ser movido e continua em revisão.",
        other="{count} arquivos não puderam ser movidos e continuam em revisão.",
    ),
    "review.not_moved": "Não foi possível mover o arquivo.",
    "review.not_moved_index": "Não movido: não foi possível gravar no índice.",
    "undo.reason.folder_gone": "a pasta de origem não existe mais",
    "undo.reason.folder_unreadable": (
        "a pasta de origem não pode ser lida; se a pasta é sua, devolva o arquivo à mão"
    ),
    "undo.reason.folder_link": (
        "a pasta de origem agora é um link simbólico, que o flib não segue; se a pasta é sua, "
        "devolva o arquivo à mão"
    ),
    "undo.reason.folder_replaced": (
        "a pasta de origem não é aquela de onde ele saiu; se a pasta é sua, devolva o arquivo à mão"
    ),
    "undo.reason.folder_unconfirmed": (
        "não dá para confirmar que a pasta de origem é aquela de onde ele saiu (o volume "
        "mudou); se a pasta é sua, devolva o arquivo à mão"
    ),
    "undo.reason.folder_untrusted": (
        "a pasta de origem pode ser alterada por outra conta; se a pasta é sua, devolva o "
        "arquivo à mão"
    ),
    "undo.reason.taken": "outro arquivo tem o nome original agora",
    "undo.reason.not_moved_back": "não foi possível devolvê-lo",
    "undo.reason.changed": "ele mudou depois de ser movido (editado à mão?)",
    "undo.back_in": "está de volta em {folder}.",
    "undo.skipped": "ignorado: {why}.",
    "undo.warning": "aviso: {why}.",
    "undo.skipped_count": Plural(
        zero="nenhum ignorado", one="{count} ignorado", other="{count} ignorados"
    ),
    "undo.reverted": Plural(
        zero="nenhuma alteração no índice desfeita",
        one="{count} alteração no índice desfeita",
        other="{count} alterações no índice desfeitas",
    ),
    "review.outcome_gone": (
        "O que aconteceu ali não está mais guardado (só os mais recentes ficam, até a sessão "
        "terminar). Abra a página de novo pelo menu para ver como as coisas estão agora."
    ),
    "review.reason.low_confidence": "Sem certeza",
    "review.reason.unknown_category": "Categoria não configurada",
    "review.reason.category_removed": "Categoria removida",
    "review.reason.moved_by_hand": "Movido para lá à mão",
    "review.reason.unread": "Não pôde ser lido",
    "review.reason.none": "Arquivado antes de o flib guardar um motivo",
    "review.group_suggested": "{reason}: sugestão {suggested}",
    "review.explain.low_confidence": "O flib não teve certeza de onde ele vai.",
    "review.explain.low_confidence_suggested": (
        "O flib não teve certeza. O melhor palpite é {suggested}."
    ),
    "review.explain.unknown_category": (
        "O flib sugeriu {suggested}, que não é uma das suas categorias."
    ),
    "review.explain.category_removed": "A categoria dele foi removida da configuração.",
    "review.explain.moved_by_hand": "Ele foi movido para a pasta de revisão fora do flib.",
    "review.explain.unread": (
        "O flib não conseguiu ler este arquivo, então não pôde verificar se ele tem segredos. "
        "Dê uma olhada nele antes de organizá-lo."
    ),
    "review.explain.unknown": "Desconhecido (arquivado antes de o flib guardar motivos).",
    "review.nothing": "Nada esperando revisão.",
    "review.group_chip": "{title} ({count})",
    "review.groups_label": "Grupos",
    "review.more": Plural(
        zero="Nenhum arquivo a mais.",
        one=("E mais {count} arquivo; ele aparece aqui quando estes forem resolvidos."),
        other=("E mais {count} arquivos; eles aparecem aqui quando estes forem resolvidos."),
    ),
    "review.page": "Arquivos {first}\u2013{last} de {total}",
    "review.page_previous": "← Página anterior",
    "review.page_next": "Próxima página →",
    "review.pages_label": "Páginas de arquivos em revisão",
    "review.title": Plural(
        zero="Revisão: nenhum arquivo",
        one="Revisão: {count} arquivo",
        other="Revisão: {count} arquivos",
    ),
    "review.accept_all_link": Plural(
        zero="Aceitar {target} para nenhum arquivo…",
        one="Aceitar {target} para {count} arquivo…",
        other="Aceitar {target} para os {count} arquivos…",
    ),
    "review.accept_some_link": "Aceitar {target} para {count} dos {present} arquivos…",
    "review.from": "veio de {folder}",
    "review.in_review": "em revisão",
    "review.in_review_today": "em revisão desde hoje",
    "review.in_review_days": Plural(
        zero="em revisão desde hoje",
        one="em revisão há {count} dia",
        other="em revisão há {count} dias",
    ),
    "review.reconcile": "`flib reconcile` no Terminal encontra o arquivo.",
    "review.accept": "Aceitar: {target}",
    "review.accept_named": "Aceitar {target}: {name}",
    "review.keep": "Manter em revisão (só renomear)",
    "review.move_to": "Mover para {category}",
    "review.other": "Outra categoria ou um novo nome",
    "review.category": "Categoria",
    "review.category_named": "Categoria de {name}",
    "review.new_name_optional": "Novo nome (opcional)",
    "review.new_name_named": "Novo nome para {name}",
    "review.put_back": "Devolver para onde estava…",
    "review.accept_all": "Aceitar todos",
    "review.group_gone": "Esse grupo não está mais em revisão.",
    "review.accept_lead": Plural(
        zero="Nenhum arquivo vai para {target}.",
        one=(
            "Este arquivo vai para {target}. Um Desfazer o devolve para a revisão. Um nome "
            "já usado ganha o próximo número livre, e nada é sobrescrito."
        ),
        other=(
            "Estes {count} arquivos vão para {target}. Um Desfazer devolve todos para a "
            "revisão. Um nome já usado ganha o próximo número livre, e nada é sobrescrito."
        ),
    ),
    "review.accept_missing": Plural(
        zero="Nenhum arquivo deste grupo sumiu do disco.",
        one="{count} arquivo deste grupo sumiu do disco e ficou de fora.",
        other="{count} arquivos deste grupo sumiram do disco e ficaram de fora.",
    ),
    "review.accept_capped": (
        "Só {count} por vez. Os outros ficam na revisão para a próxima rodada."
    ),
    "review.accept_button": Plural(
        zero="Nada para mover para {target}",
        one="Mover {count} arquivo para {target}",
        other="Mover {count} arquivos para {target}",
    ),
    "undo.title": "Desfazer",
    "undo.old_name_back": " (recupera o nome antigo: {name})",
    "undo.moves_label": "Movimentações",
    "undo.run_none": Plural(
        zero="Nada desta execução pode ser devolvido agora.",
        one=(
            "Nada desta execução pode ser devolvido agora: {count} arquivo dela aparece "
            "abaixo, com o motivo."
        ),
        other=(
            "Nada desta execução pode ser devolvido agora: cada um dos {count} arquivos dela "
            "aparece abaixo, com o motivo."
        ),
    ),
    "undo.run_lead": Plural(
        zero=("Isto não devolve nenhum arquivo. Nada é forçado nem sobrescrito."),
        one=("Isto devolve {count} arquivo para onde ele estava. Nada é forçado nem sobrescrito."),
        other=(
            "Isto devolve {count} arquivos para onde eles estavam. Nada é forçado nem sobrescrito."
        ),
    ),
    "undo.run_lead_changes": Plural(
        zero=(
            "Isto não devolve nenhum arquivo, mas devolve os registros do "
            "flib ao que eram. Nada é forçado nem sobrescrito."
        ),
        one=(
            "Isto devolve {count} arquivo para onde ele estava e os "
            "registros do flib ao que eram. Nada é forçado nem sobrescrito."
        ),
        other=(
            "Isto devolve {count} arquivos para onde eles estavam e os "
            "registros do flib ao que eram. Nada é forçado nem sobrescrito."
        ),
    ),
    "undo.run_lead_skipped": Plural(
        zero=(
            "Isto não devolve nenhum arquivo; {skipped} (veja abaixo). Nada é "
            "forçado nem sobrescrito."
        ),
        one=(
            "Isto devolve {count} arquivo para onde ele estava; {skipped} "
            "(veja abaixo). Nada é forçado nem sobrescrito."
        ),
        other=(
            "Isto devolve {count} arquivos para onde eles estavam; "
            "{skipped} (veja abaixo). Nada é forçado nem sobrescrito."
        ),
    ),
    "undo.run_lead_skipped_changes": Plural(
        zero=(
            "Isto não devolve nenhum arquivo ({skipped}, veja abaixo), "
            "mas devolve os registros do flib ao que eram. Nada é forçado nem sobrescrito."
        ),
        one=(
            "Isto devolve {count} arquivo para onde ele estava "
            "({skipped}, veja abaixo) e os registros do flib ao que eram. Nada é forçado "
            "nem sobrescrito."
        ),
        other=(
            "Isto devolve {count} arquivos para onde eles estavam "
            "({skipped}, veja abaixo) e os registros do flib ao que eram. Nada é forçado "
            "nem sobrescrito."
        ),
    ),
    "undo.run_skipped": Plural(
        zero="nenhum fica de fora", one="{count} fica de fora", other="{count} ficam de fora"
    ),
    "undo.run_index_only": (
        "Isto devolve os registros do flib ao que eram (nenhum arquivo se move). Nada é "
        "forçado nem sobrescrito."
    ),
    "undo.inputs_note": (
        "Um arquivo devolvido para uma pasta de entrada fica lá: as próximas execuções o "
        "deixam onde você colocou."
    ),
    "undo.with_retry": Plural(
        zero="{text}",
        one="{text} As próximas execuções o deixam onde está; para o flib organizá-lo de "
        "novo, rode `flib retry` no Terminal.",
        other="{text} As próximas execuções os deixam onde estão; para o flib organizá-los de "
        "novo, rode `flib retry` no Terminal.",
    ),
    "undo.file_blocked": "A última movimentação deste arquivo não pode ser desfeita agora:",
    "undo.file_lead": "Desfazer a última movimentação deste arquivo o devolve:",
    "core.fix.not_organized": ("Este arquivo não foi organizado pelo flib (veja `flib search`)."),
    "core.fix.status": (
        "Este arquivo está como {status}; só arquivos organizados ou em revisão podem ser "
        "corrigidos."
    ),
    "core.fix.locked": (
        "Este arquivo está protegido pelo macOS enquanto o Mac está bloqueado; desbloqueie e "
        "tente de novo."
    ),
    "core.fix.cloud_only": "Este arquivo está só no iCloud; baixe-o no Finder e tente de novo.",
    "core.fix.changed": (
        "Este arquivo mudou ou foi movido depois de indexado; rode `flib reconcile` antes."
    ),
    "core.fix.same_name": "Este arquivo já está lá com esse nome.",
    "core.fix.too_long": "O novo nome é mais longo do que o macOS permite (255 bytes).",
    "core.undo.not_moved": "Este arquivo não foi movido pelo flib.",
    "core.undo.no_move": "Este arquivo não tem movimentação para desfazer.",
    "core.undo.no_run": "Nenhuma execução moveu nada ainda.",
    "core.undo.nothing_left": "A execução {run} não tem mais nada para desfazer.",
    "core.undo.gone": "não está mais lá (movido ou apagado à mão)",
    "core.undo.moved_again": "foi movido de novo depois, pela execução {run} (desfaça essa antes)",
    "core.undo.locked": (
        "protegido pelo macOS enquanto o Mac está bloqueado; desbloqueie e tente de novo"
    ),
    "core.undo.cloud_only": "só no iCloud; baixe-o no Finder e tente de novo",
    "core.tag.not_set": "Tag do Finder {value} não aplicada: {why}",
    "core.tag.not_removed": "Tag do Finder {value} não removida: {why}",
    "core.comment.not_set": "Comentário do Spotlight não gravado: {why}",
    "core.comment.not_removed": "Comentário do Spotlight não removido: {why}",
    "core.comment.not_updated": "Comentário do Spotlight não atualizado: {why}",
    "review.jump": "Ir para:",
    "review.confidence.low": "confiança baixa ({percent}%)",
    "review.confidence.medium": "confiança média ({percent}%)",
    "review.confidence.high": "confiança alta ({percent}%)",
    "review.rename_button": "Renomear e manter na revisão",
    "review.move_button": "Mover para esta categoria",
    "review.button_for": " ({name})",
    "review.move_help": (
        "“Manter em revisão” só renomeia o arquivo. Escolha uma categoria para movê-lo. "
        "O novo nome é opcional."
    ),
    "undo.to_activity": "Ver a Atividade",
    "undo.done": "{back}; {skipped}.",
    "undo.done_records": "Os registros do flib voltaram a ser como eram.",
    "undo.title_run": "Desfazer esta execução?",
    "undo.title_file": "Desfazer esta movimentação?",
    "undo.now_and_back": "agora em {now}, volta para {back}",
    "undo.done_all": "{back}.",
    "review.accept_title": Plural(
        zero="Nenhum arquivo para mover para {target}",
        one="Mover {count} arquivo para {target}?",
        other="Mover {count} arquivos para {target}?",
    ),
    "undo.title_moving": Plural(
        zero="Nenhum arquivo movido para {folder}",
        one="Desfazer a movimentação de {count} arquivo para {folder}?",
        other="Desfazer a movimentação de {count} arquivos para {folder}?",
    ),
    "review.choose": "Escolha uma categoria…",
    "review.move_help_choose": (
        "Escolha uma categoria para movê-lo para lá. O novo nome é opcional."
    ),
    "undo.by.schedule": "A execução diária fez isto em {when}.",
    "undo.by.manual": "Você fez isto em {when}.",
    "undo.by.mcp": "Um assistente fez isto em {when}.",
    "undo.by.watch": "O flib fez isto na chegada dos arquivos, em {when}.",
    "undo.by.reprocess": "Uma reclassificação fez isto em {when}.",
    "undo.records_button": "Devolver os registros do flib",
    "undo.back_review": Plural(
        zero="Nenhum arquivo voltou para a revisão",
        one="{count} arquivo está de volta na revisão",
        other="{count} arquivos estão de volta na revisão",
    ),
    "undo.back_folder": Plural(
        zero="Nenhum arquivo voltou para {folder}",
        one="{count} arquivo está de volta em {folder}",
        other="{count} arquivos estão de volta em {folder}",
    ),
    "undo.back_where": Plural(
        zero="Nenhum arquivo voltou",
        one="{count} arquivo voltou para onde estava",
        other="{count} arquivos voltaram para onde estavam",
    ),
    "undo.put_back_review": Plural(
        zero="Nada para devolver",
        one="Devolver este arquivo para a revisão",
        other="Devolver estes {count} arquivos para a revisão",
    ),
    "undo.put_back_in": Plural(
        zero="Nada para devolver",
        one="Devolver este arquivo para {folder}",
        other="Devolver estes {count} arquivos para {folder}",
    ),
    "undo.put_back_where": Plural(
        zero="Nada para devolver",
        one="Devolver este arquivo para onde estava",
        other="Devolver estes {count} arquivos para onde estavam",
    ),
    "undo.restored": Plural(
        zero="nenhum devolvido", one="{count} devolvido", other="{count} devolvidos"
    ),
    "review.reason.set_up_since": "Categoria configurada depois",
    "review.explain.set_up_since": (
        "O flib sugeriu {suggested}. Na hora não era uma categoria. Agora é."
    ),
    "review.new.link": "Adicionar {name} e mover…",
    "review.new.link_named": "Adicionar {name} como categoria e mover {file} para lá",
    "review.new.all_link": Plural(
        zero="Adicionar {name}…",
        one="Adicionar {name} e mover o arquivo…",
        other="Adicionar {name} e mover os {count} arquivos…",
    ),
    "review.new.some_link": "Adicionar {name} e mover {count} dos {present} arquivos…",
    "review.new.not_offered": (
        "Esta sugestão não pode ser adicionada como categoria por aqui. {why} Escolha outra "
        "categoria em “Outra categoria ou um novo nome”, ou adicione uma nas Configurações."
    ),
    "review.new.why.too_long": "O nome de uma categoria tem no máximo {limit} caracteres.",
    "review.new.why.invisible": (
        "Ela tem caracteres invisíveis ou de controle, que um nome de categoria não pode ter."
    ),
    "review.new.why.trimmed": (
        "Ela tem quebras de linha, ou espaços nas pontas, que um nome de categoria não pode ter."
    ),
    "review.new.why.like_category": (
        "Parece demais com a sua categoria {category}, que pode ser o que o flib quis dizer."
    ),
    "review.new.why.review_folder": "É o nome da pasta de revisão.",
    "review.new.why.duplicates_folder": "É o nome da pasta de duplicados.",
    "review.new.why.not_a_folder": (
        "Algo que não é uma pasta comum já tem esse nome na biblioteca."
    ),
    "review.new.why.unreadable_folder": (
        "Não foi possível ler a pasta da biblioteca com esse nome."
    ),
    "review.new.why.rules": "As regras da configuração a recusam: {problem}.",
    "review.new.why.layout": (
        "O arquivo de configuração está organizado de um jeito que esta página não consegue "
        "alterar com segurança."
    ),
    "review.new.why.no_path": "Este flib ui não sabe qual é o seu arquivo de configuração.",
    "review.new.why.file": ("O arquivo de configuração não pode ser alterado por aqui: {problem}"),
    "review.new.title": Plural(
        zero="Adicionar {name} como categoria?",
        one="Adicionar {name} como categoria e mover {count} arquivo para lá?",
        other="Adicionar {name} como categoria e mover {count} arquivos para lá?",
    ),
    "review.new.lead": Plural(
        zero=("{name} vira uma das suas categorias, uma pasta na sua biblioteca."),
        one=(
            "{name} vira uma das suas categorias, uma pasta na sua biblioteca, e o arquivo "
            "vai para lá. Desfazer devolve o arquivo para a revisão. A categoria fica: "
            "altere ou remova em Configurações."
        ),
        other=(
            "{name} vira uma das suas categorias, uma pasta na sua biblioteca, e estes "
            "{count} arquivos vão para lá. Desfazer os devolve para a revisão. A categoria "
            "fica: altere ou remova em Configurações."
        ),
    ),
    "review.new.fact.file": "Arquivo de configuração",
    "review.new.fact.file_value": "{path} (a versão anterior fica guardada como backup)",
    "review.new.fact.folder": "Pasta",
    "review.new.fact.folder_new": "{folder}, criada quando o primeiro arquivo for para lá",
    "review.new.fact.folder_empty": "{folder}, já existe e está vazia",
    "review.new.fact.folder_holds": Plural(
        zero="{folder}, já existe e está vazia",
        one="{folder}, já existe com {count} item; os arquivos vão para o lado dele",
        other="{folder}, já existe com {count} itens; os arquivos vão para o lado deles",
    ),
    "review.new.fact.layout": "Subpastas",
    "review.new.fact.names": "Nomes",
    "review.new.fact.names_value": (
        "Arquivos guardados aqui depois seguem o padrão de nomes. Esta movimentação "
        "mantém cada nome."
    ),
    "review.new.fact.name": "Nome da categoria",
    "review.new.why.characters": (
        "Um nome de categoria escrito pela IA só é adicionado por aqui quando tem letras de "
        "a a z (com ou sem acento), algarismos, espaços simples e - & ' + ( ) , e começa com "
        "uma letra ou um algarismo."
    ),
    "review.new.fact.hint": "Dica para o flib",
    "review.new.fact.hint_value": (
        "Nenhuma ainda. Uma dica ajuda o flib a escolher esta categoria."
    ),
    "review.new.later": ("Um nome já usado ganha o próximo número livre. Nada é sobrescrito."),
    "review.new.button": Plural(
        zero="Adicionar {name}",
        one="Adicionar {name} e mover {count} arquivo",
        other="Adicionar {name} e mover {count} arquivos",
    ),
    "review.new.file_gone": (
        "Este arquivo não espera mais na revisão por uma categoria não configurada."
    ),
    "review.new.now_set_up": "{name} já é uma categoria: aceite-a na página Revisão.",
    "review.new.no_longer": (
        "Este arquivo não espera mais por essa categoria. Ele foi resolvido, ou a "
        "categoria foi adicionada. Nada foi feito."
    ),
    "review.new.stale_settings": (
        "O arquivo de configuração mudou desde que esta página foi aberta. Nada foi "
        "feito. Confira a página de Revisão de novo."
    ),
    "review.new.refused": "Nada foi feito. {why}",
    "review.new.stays": (
        "{name} agora é uma das suas categorias, e continua sendo se você desfizer a movimentação."
    ),
    "review.new.stays_not_moved": "{name} agora é uma das suas categorias, e continua sendo.",
    "review.new.to_settings": "Alterar ou remover nas Configurações",
    "review.new.not_moved": "não foi movido: {why} Ele continua em revisão.",
    "review.new.none_moved": "Nenhum arquivo foi movido; todos continuam em revisão.",
    "review.new.then": "Depois disso, algo deu errado: {why}",
    "review.show_files": Plural(
        zero="Nenhum arquivo", one="Mostrar o arquivo", other="Mostrar os {count} arquivos"
    ),
    "review.new.details": "Detalhes: o arquivo, a pasta, os nomes",
    "review.more_menu": "Mais",
    "review.lead_count": Plural(
        zero="Nada espera por você na revisão.",
        one=(
            "O flib não teve certeza de onde guardar este arquivo. Aceite a sugestão, "
            "escolha outra categoria ou devolva-o."
        ),
        other=(
            "O flib não teve certeza de onde guardar estes {count} arquivos. Aceite a "
            "sugestão, escolha outra categoria ou devolva-os."
        ),
    ),
    "review.tag.unsure": "incerto · {percent}%",
    "review.tag.confident": "confiante · {percent}%",
    "review.tag.unsure_range": "incerto · {low}\u2013{high}%",
    "review.tag.confident_range": "confiante · {low}\u2013{high}%",
    "undo.named_review": Plural(
        zero="voltou para a revisão.",
        one="e mais {more} voltaram para a revisão.",
        other="e mais {more} voltaram para a revisão.",
        by="more",
    ),
    "undo.named_folder": Plural(
        zero="voltou para {folder}.",
        one="e mais {more} voltaram para {folder}.",
        other="e mais {more} voltaram para {folder}.",
        by="more",
    ),
}
