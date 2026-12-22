"""The Settings page (``ui/settings.py``); see ``file_librarian.i18n.messages``.

Text from flib's core that the page passes on as a parameter stays as the core
wrote it: the configuration parser's reason for refusing a value (``{why}``) and
a YAML error (``{error}``), which the command line prints the same way.
"""

from __future__ import annotations

from file_librarian.i18n import Entry, Plural

EN: dict[str, Entry] = {
    # the page
    "settings.title": "Settings",
    "settings.lead": (
        "“Save changes” saves every change together, or none. A backup of the previous "
        "settings is kept, and Restore brings it back."
    ),
    "settings.toc": "Sections",
    "settings.unusable": "The configuration file cannot be used: {problem}",
    "settings.section.schedule": "When to organize",
    "settings.section.provider": "Who classifies",
    "settings.section.reading": "What flib reads and sends",
    "settings.section.inputs": "Folders",
    "settings.section.categories": "Categories",
    "settings.section.costs": "Cost caps",
    "settings.section.notifications": "Notifications",
    "settings.section.language": "Language",
    "settings.section.file": "Everything else",
    "settings.back": "Back to Settings",
    "settings.command": "`{text}`",
    "settings.list.semicolon": "{first}; {rest}",
    "settings.list.comma": "{first}, {rest}",
    # outcomes
    "settings.stale": (
        "The configuration file changed since this page was shown. It was edited by "
        "hand, in another tab or by flib. Nothing was saved. The page now shows it as "
        "it is."
    ),
    "settings.no_path": (
        "This flib ui does not know its configuration file, so its settings can only be read "
        "here. Run `flib ui` from Terminal to change them."
    ),
    "settings.gone": (
        "What happened there is no longer kept (only the latest are, until the session ends). "
        "The page shows the settings as they are now."
    ),
    "settings.nothing": "Nothing changed: the settings were already like that.",
    "settings.other_database": (
        "The file now names another database than this flib ui uses. Nothing was saved. "
        "End the session and run `flib ui` again."
    ),
    "settings.other_schedule": (
        "The schedule uses another configuration file, {other}. Nothing was changed in "
        "launchd: tick “Use this file for the schedule” to move it here."
    ),
    "settings.saved": "Saved.",
    "settings.restore_link": "Restore the previous settings…",
    "settings.what_changed": "What changed",
    # what the parser names
    "settings.label.language": "Language",
    "settings.label.inputs": "Input folders",
    "settings.label.output_root": "Library folder",
    "settings.label.review_folder": "Review folder",
    "settings.label.duplicates_folder": "Duplicates folder",
    "settings.label.duplicates": "Duplicates",
    "settings.label.provider.name": "Who classifies",
    "settings.label.provider.model": "Model",
    "settings.label.vision.enabled": "Images to the model (vision)",
    "settings.label.ocr.enabled": "Text in images (OCR)",
    "settings.label.ocr.languages": "Text recognition languages",
    "settings.label.search.semantic.enabled": "Search by meaning",
    "settings.label.naming.keep_original": "Keep original file names",
    "settings.label.limits.max_cost_usd_per_run": "Cost cap per run",
    "settings.label.limits.max_cost_usd_per_day": "Daily cost cap",
    "settings.label.summary.notify": "Summary notification",
    "settings.label.schedule.mode": "When to organize",
    "settings.label.schedule.time": "Daily run at",
    "settings.label.categories": "Categories",
    "settings.field.categories.name": "Category name",
    "settings.field.categories.hint": "Category hint",
    "settings.field.categories.layout": "Sub-folders",
    "settings.field.inputs.path": "Input folder",
    "settings.invalid.labelled": "{label} ({where}): {why}",
    "settings.invalid.labelled_only": "{label} ({where})",
    "settings.invalid.where": "{where}: {why}",
    # what changed
    "settings.entry.category": "Category {name}",
    "settings.entry.input": "Input folder {name}",
    "settings.entry.category_field": "Category {name} {field}",
    "settings.entry.input_field": "Input folder {name} {field}",
    "settings.change.added": "added",
    "settings.change.removed": "removed",
    "settings.change.renamed": "renamed to {name}",
    "settings.change.value": "{old} → {new}",
    "settings.change.language_default": "back to what the language brings",
    "settings.change.written": "written in the file, as they were",
    "settings.value.default": "the default",
    "settings.value.none": "none",
    "settings.value.on": "on",
    "settings.value.off": "off",
    "settings.address_in_file": "an address in the file",
    # who classifies
    "settings.provider.anthropic": "via the Anthropic API",
    "settings.provider.claude_code": "via your Claude subscription",
    "settings.provider.ollama": "on this Mac",
    "settings.provider.openai_compat": "via the API at {host}",
    "settings.provider.fake": "Demo mode (no AI, sample results)",
    "settings.provider.by_type": "By type (no AI)",
    "settings.provider.choice": "{model}, {provider}",
    "settings.provider.field": "Provider and model",
    "settings.provider.help": (
        "For another server or model, a key, or the provider's other options, edit the "
        "configuration file."
    ),
    "settings.leaves.anthropic": (
        "Each file's name, details and up to {chars} characters of its text go to Anthropic's API."
    ),
    "settings.leaves.claude_code": (
        "Each file's name, details and up to {chars} characters of its text go to Anthropic "
        "through your Claude subscription."
    ),
    "settings.leaves.remote": (
        "Each file's name, details and up to {chars} characters of its text go to {host}."
    ),
    "settings.leaves.ollama_cloud": (
        "{model} is an Ollama cloud model: Ollama on this Mac sends each file's name, details "
        "and up to {chars} characters of its text to ollama.com."
    ),
    "settings.leaves.local": "Nothing leaves this Mac: the model runs here.",
    "settings.leaves.by_type": (
        "Files are sorted by extension and keep their names. No AI, no key, no cost: nothing "
        "leaves this Mac."
    ),
    "settings.leaves.by_type_index": (
        "Files are sorted by extension and keep their names. No AI and no key. Semantic "
        "search sends the index's names, categories and tags to {host}."
    ),
    "settings.leaves.by_type_missing": (
        "These types have no category here and go to {other}: {missing}."
    ),
    "settings.leaves.by_type_missing_review": (
        "These types have no category here and wait in review: {missing}."
    ),
    "settings.leaves.by_type_no_rest": (
        "There is no category for the rest ({other}): files of no known type wait in review."
    ),
    "settings.leaves.none": "Nothing leaves this Mac.",
    "settings.key.anthropic": "Anthropic API key",
    "settings.key.openai_compat": "openai-compat API key",
    "settings.key.embeddings": "embeddings API key",
    "settings.key.not_set": (
        "{label}: not set. `flib key set` in Terminal saves it in the Keychain."
    ),
    "settings.key.set": "{label}: set ({where}).",
    "settings.key.where.environment": "in the environment",
    "settings.key.where.keychain": "in the Keychain",
    "settings.key.where.env_file": "in the file named by provider.env_file",
    # folders
    "settings.folder.downloads": "Downloads",
    "settings.folder.desktop": "Desktop",
    "settings.folder.downloads_note": "Everything at its top level.",
    "settings.folder.desktop_note": Plural(
        one=(
            "Only documents and images unchanged for {days} day; folders are left alone, as "
            "`flib init` sets it up."
        ),
        other=(
            "Only documents and images unchanged for {days} days; folders are left alone, as "
            "`flib init` sets it up."
        ),
        by="days",
    ),
    "settings.why.plain": "it is not a plain folder path",
    "settings.why.missing": "there is no such folder on this Mac",
    "settings.why.link": "it is a link to somewhere else",
    "settings.why.not_folder": "it is not a folder",
    "settings.why.broad": "it is too broad",
    "settings.why.outside": "it is outside your home folder",
    "settings.why.hidden": "it is hidden",
    "settings.why.system": "it is a system folder",
    "settings.why.not_yours": "it is not your folder",
    "settings.why.library": "it is the library, or inside it",
    "settings.why.already": "it is an input folder already",
    "settings.inputs.cannot_add": "{folder} can't be organized: {why}.",
    "settings.inputs.risk.above": (
        "This folder is reached through {above}, which another account owns or can change: "
        "they could swap it for a link to a folder of yours, so nothing here is organized. "
        "Add a folder whose way is only yours."
    ),
    "settings.inputs.risk.link": (
        "This is a symbolic link flib doesn't follow (another account's, or in a folder others "
        "can change): nothing here is organized. If the folder it leads to is yours, add that "
        "instead."
    ),
    "settings.inputs.risk.other_owner": (
        "This folder belongs to another account, who can swap it or what's in it at any time. "
        "Organize only folders that are yours."
    ),
    "settings.inputs.risk.others_write": (
        "Other accounts can change this folder: they can put files here for flib to read and "
        "organize."
    ),
    "settings.inputs.not_added": "{folder} was not added: {why}.",
    "settings.inputs.stop": "Stop organizing it…",
    "settings.inputs.stop_named": "Stop organizing {name}…",
    "settings.inputs.add": "Organize {folder} too",
    "settings.inputs.dup_move": "Set them aside in {folder}",
    "settings.inputs.dup_leave": "Leave them where they are",
    "settings.inputs.help": "flib reads the top level of each input folder only.",
    "settings.inputs.library": "Library",
    "settings.inputs.help_file": (
        "To add another folder, change a folder's rules or move the library, edit the "
        "configuration file. Files already filed stay where they are."
    ),
    "settings.inputs.dup_legend": "Files with the same content as one already filed",
    "settings.inputs.last": "Not saved: flib needs at least one input folder.",
    "settings.rules.summary": "Its rules",
    "settings.rules.only": "Takes only {patterns}.",
    "settings.rules.ignore": "Ignores {patterns}.",
    "settings.rules.ignore_own": "Ignores {patterns} ({own} of them its own).",
    "settings.rules.min_age": Plural(
        one="Only what has not changed for {days} day.",
        other="Only what has not changed for {days} days.",
        by="days",
    ),
    "settings.rules.folders.as_unit": "Sub-folders are kept whole.",
    "settings.rules.folders.ignore": "Sub-folders are left alone.",
    "settings.rules.duplicates.move": "Duplicates are set aside.",
    "settings.rules.duplicates.leave": "Duplicates are left in place.",
    "settings.rules.by_type": "Files are sorted by type, without AI, and keep their names.",
    "settings.rules.fixed_renamed": ("Every file goes to {category}, without AI, and is renamed."),
    "settings.rules.fixed_kept": ("Every file goes to {category}, without AI, and keeps its name."),
    "settings.rules.fixed_layout_renamed": (
        "Every file goes to {category} ({layout}), without AI, and is renamed."
    ),
    "settings.rules.fixed_layout_kept": (
        "Every file goes to {category} ({layout}), without AI, and keeps its name."
    ),
    "settings.rules.fixed_content": (
        "Every file goes to {category}, named by the AI from what it shows; one with "
        "nothing to send keeps its name."
    ),
    "settings.rules.fixed_layout_content": (
        "Every file goes to {category} ({layout}), named by the AI from what it shows; "
        "one with nothing to send keeps its name."
    ),
    "settings.rules.ai": "flib classifies each file.",
    # the schedule
    "settings.schedule.unreadable": (
        "The state of launchd cannot be read now. The schedule cannot change from here "
        "until it can. The other settings can."
    ),
    "settings.schedule.not_loaded": "The schedule is written but not loaded: save it again.",
    "settings.schedule.other": (
        "The installed schedule uses another configuration file, {other}. Saving here "
        "changes nothing in launchd unless you tick the box below: then it uses this file "
        "instead."
    ),
    "settings.schedule.takeover": "Use this file for the schedule",
    "settings.schedule.stale_watch": (
        "Watch mode watches other folders than the inputs: save it again."
    ),
    "settings.schedule.mode.off": "Off: only when you run it",
    "settings.schedule.mode.daily": "Every day at the time below",
    "settings.schedule.mode.watch": "As files arrive",
    "settings.schedule.mode.both": "As files arrive, and every day at the time below",
    "settings.schedule.legend": "Run flib",
    "settings.schedule.time": "Daily run at (24-hour)",
    "settings.schedule.help": (
        "flib runs in the background at the time you choose. If your Mac is asleep "
        "then, it runs when it wakes. With “As files arrive”, the periodic summary "
        "still comes only after a daily run."
    ),
    "settings.schedule.remove_failed": (
        "The schedule could not be removed. `flib schedule --remove` in Terminal says why."
    ),
    "settings.schedule.off": "The schedule is off: flib runs only when you run it.",
    "settings.schedule.bad_time": "Not saved: Daily run at needs a 24-hour time like 12:30.",
    "settings.schedule.refused": (
        "macOS's launchd did not take the schedule. {now} `flib schedule` in Terminal says why."
    ),
    "settings.schedule.refused_saved": (
        "macOS's launchd did not take the schedule (the settings were saved). {now} "
        "`flib schedule` in Terminal says why."
    ),
    "settings.menu.shown": "`flib menu --remove` takes the cat out of the menu bar.",
    "settings.menu.hidden": "`flib menu` puts the cat in the menu bar, with what needs you.",
    "settings.now.unreadable": "launchd's state cannot be read now.",
    "settings.now.none": "Nothing is scheduled now.",
    "settings.now.loaded": "Loaded and running now: {what}.",
    "settings.now.written": "Written but not loaded, so not running: {what}.",
    "settings.now.what_at": "{mode} at {time}",
    "settings.mode.daily": "daily",
    "settings.mode.watch": "watch",
    "settings.mode.both": "both",
    "settings.scheduled.daily": (
        "Daily run scheduled at {time}. If the Mac is asleep then, it runs on wake."
    ),
    "settings.scheduled.watch": Plural(
        one=(
            "Watch mode on: flib runs when something arrives in the {count} input folder, "
            "once downloads finish."
        ),
        other=(
            "Watch mode on: flib runs when something arrives in the {count} input folders, "
            "once downloads finish."
        ),
    ),
    "settings.scheduled.both": Plural(
        one=(
            "Watch mode on: flib runs when something arrives in the {count} input folder, "
            "once downloads finish. And every day at {time}."
        ),
        other=(
            "Watch mode on: flib runs when something arrives in the {count} input folders, "
            "once downloads finish. And every day at {time}."
        ),
    ),
    "settings.note": "Note",
    "settings.notes.dev": (
        "flib runs from a development folder: the schedule depends on it. Install it with "
        "`./scripts/install.sh` and save the schedule again."
    ),
    "settings.notes.no_key": "No API key is set: the scheduled run fails until `flib key set`.",
    "settings.notes.env_key": (
        "The API key is only in this Terminal's environment, which the scheduled run cannot "
        "see: `flib key set` saves it in the Keychain."
    ),
    "settings.notes.claude": (
        "The scheduled run will not find Claude Code: `flib schedule` in Terminal says what "
        "to add to the file."
    ),
    "settings.notes.notifier": (
        "Notifications will show as Script Editor. `flib schedule --refresh` tries again."
    ),
    "settings.notes.doctor": "`flib doctor` checks that the scheduled run can read the folders.",
    "settings.watch.name": "Watch mode",
    "settings.watch.other": "not changed: the schedule uses another configuration file.",
    "settings.watch.failed": (
        "still watches the old folders: launchd did not take the change. "
        "`flib schedule --refresh` in Terminal tries again and says why."
    ),
    "settings.watch.done": "now watches these folders.",
    "settings.menu.name": "Menu bar",
    "settings.menu.done": "rebuilt in the new language.",
    "settings.menu.failed": (
        "still in the old language: `flib menu --refresh` in Terminal tries again and says why."
    ),
    # what flib reads and sends
    "settings.reading.vision": "Send images to the model (vision)",
    "settings.reading.vision_help": (
        "Images (made smaller, without their location) and the first pages of scanned PDFs "
        "go to the model with the file. Off, they are classified from their name and text."
    ),
    "settings.reading.vision_help_claude": (
        "Images (made smaller, without their location) and the first pages of scanned PDFs "
        "go to the model with the file. Off, they are classified from their name and text. "
        "It has no effect with your Claude subscription."
    ),
    "settings.reading.ocr": "Read text in images and scanned PDFs (OCR)",
    "settings.reading.ocr_help": (
        "It uses macOS's own text recognition, on this Mac. Nothing is sent for it."
    ),
    "settings.reading.semantic": "Search by meaning",
    "settings.reading.semantic_help": (
        "Names, tags, descriptions and categories (never what is inside your files) go "
        "to {where}, so you can search by meaning."
    ),
    # categories
    "settings.layout.none": "All in the category's folder",
    "settings.layout.year": "By year",
    "settings.layout.year_month": "By year, then month",
    "settings.layout.issuer": "By issuer",
    "settings.layout.issuer_year": "By issuer, then year",
    "settings.layout.as_file": "As in the file: {layout}",
    "settings.hint.label": "Hint for flib",
    "settings.hint.kept": (
        "It has line breaks or is long, so it stays as it is here. Change it in the "
        "configuration file."
    ),
    "settings.hint.field": "Hint for flib (what belongs here)",
    "settings.category.subfolders": "sub-folders {layout}",
    "settings.category.names_kept": "names kept",
    "settings.category.package_name": (
        "its name ends in {suffix}, so Finder shows its folder as an app or package and "
        "hides what is filed inside; rename it, for example to {example}, and its folder"
    ),
    "settings.why.package_name": (
        "{name} ends in {suffix}, so Finder would show its folder as an app or package and "
        "hide what is filed inside; try {example}"
    ),
    "settings.category.change": "Change",
    "settings.category.name": "Name",
    "settings.category.layout": "Sub-folders",
    "settings.category.rename": "Rename files with the naming pattern",
    "settings.category.keep_names": "Keep original file names",
    "settings.category.keep_names_help": (
        "Every file is filed into its category under the name it arrived with: no new "
        "name from the AI, no date in front, whatever a category says below. Search "
        "still finds it by what the AI read in it."
    ),
    "settings.category.remove": "Remove this category",
    "settings.category.remove_named": "Remove the category {name}",
    "settings.category.no_hint": "no hint",
    "settings.category.add": "Add a category",
    "settings.category.new_name": "Name (a folder name)",
    "settings.category.new_hint": "Hint for flib (optional)",
    "settings.category.help": (
        "Each one is a folder in the library. A hint tells flib what belongs there. A "
        "category that already holds files is renamed or removed in Terminal, because "
        "its files have to move. The page says how."
    ),
    "settings.category.needs_name": "Not saved: a category needs a name.",
    "settings.category.last": "Not saved: flib needs at least one category.",
    "settings.category.not_renamed": (
        "{name} was not renamed: {why}. Renaming it means moving them: change the name in the "
        "configuration file, then run {command} in Terminal."
    ),
    "settings.category.not_removed": (
        "{name} was not removed: {why}. Remove it in the configuration file, then run "
        "{command} in Terminal: it classifies those files again (`--to-review` sends them to "
        "review instead)."
    ),
    "settings.holds.input": "the input folder {path} files everything in it",
    "settings.holds.index": Plural(
        one="the index has {count} file in it", other="the index has {count} files in it"
    ),
    "settings.holds.not_empty": "its folder is not empty",
    "settings.holds.unreadable": "its folder cannot be read",
    "settings.holds.index_error": "Not saved: {problem}. Nothing changed.",
    "settings.field.too_long": "Not saved: {label} is longer than {limit} characters.",
    "settings.field.invisible": (
        "Not saved: {label} has invisible characters, which are not taken."
    ),
    "settings.what.name": "the name",
    "settings.what.hint": "the hint",
    # cost caps
    "settings.costs.default": "Three times the cap per run",
    "settings.costs.none": "No daily cap",
    "settings.costs.amount": "This amount:",
    "settings.costs.help": (
        "What the provider's calls may cost, estimated by flib. Files left over wait for the "
        "next run. The daily cap applies to the scheduled runs."
    ),
    "settings.costs.per_run": "Per run, in USD (empty: no cap)",
    "settings.costs.per_day": "Per day",
    "settings.costs.day_amount": "Daily cap, in USD",
    "settings.costs.no_prices": (
        "{provider} at a remote server has no prices (provider.price_input_per_mtok, "
        "price_output_per_mtok), so no cost cap can stop it; {limit}."
    ),
    "settings.costs.unlimited": "nothing limits them",
    "settings.costs.files_cap": Plural(
        one="automatic runs see at most {files} file a day (limits.max_files_per_day)",
        other="automatic runs see at most {files} files a day (limits.max_files_per_day)",
        by="files",
    ),
    "settings.costs.bad_amount": (
        "Not saved: {what} must be an amount in USD above 0 and at most {max}, like 1.50."
    ),
    "settings.costs.ambiguous": (
        "Not saved: {what} “{typed}” could be read two ways. Type it without the comma for a "
        "whole number, or with a dot for decimals, like 1.50."
    ),
    "settings.costs.what_run": "the cap per run",
    "settings.costs.what_day": "the daily cap",
    # notifications
    "settings.notifications.notify": "Notify me with the periodic summary",
    "settings.notifications.notify_help": (
        "A macOS notification with counts only, never file names, when files have waited."
    ),
    # language
    "settings.language.field": "Language of the interface, names and descriptions",
    "settings.language.help": (
        "It is the language of this interface and the menu bar, and of the names and "
        "descriptions flib writes. Folder and category names stay as they are: the page "
        "writes them in the file first if they came from the language."
    ),
    # everything else
    "settings.file.where": (
        "The configuration file: {path}. Every setting, with its default: {example}."
    ),
    "settings.file.check": "`flib check-config` checks the file.",
    "settings.file.open": "Open it in a text editor",
    "settings.file.missing": "There is no configuration file there.",
    "settings.file.unreadable": "The configuration file cannot be read.",
    "settings.file.not_utf8": "The configuration file is not UTF-8 text.",
    "settings.file.cannot_change": "The configuration file cannot be changed here: {problem}",
    "settings.file.not_saved": "Not saved: {error}.",
    "settings.file.write_failed": ("The configuration file could not be written. Nothing changed."),
    "settings.file.edit_failed": (
        "Not saved: {error}. Nothing was written. Change it in the configuration file instead."
    ),
    "settings.file.invalid": "Not saved, nothing was written: {problem}.",
    "settings.file.not_plain": "The configuration file is not a plain file.",
    "settings.file.open_failed": "macOS could not open it.",
    "settings.file.opened": (
        "Opened in your text editor. After you save it there, reload this page. `flib "
        "check-config` checks the file."
    ),
    # stop organizing a folder
    "settings.remove.title": "Stop organizing a folder",
    "settings.remove.short": "Stop organizing",
    "settings.remove.cannot": "That folder cannot be removed from here now.",
    "settings.remove.lead": (
        "flib stops taking files from {folder}. Nothing in it moves; what flib already filed "
        "stays in the library. Its entry, its rules and the comment above it leave the "
        "configuration file (a backup is kept)."
    ),
    "settings.remove.button": "Stop organizing it",
    # restore
    "settings.restore.title": "Restore the previous settings",
    "settings.restore.short": "Restore",
    "settings.restore.none": "There is no backup to restore: nothing was changed from here yet.",
    "settings.restore.unusable": "The latest backup cannot be used: {problem}",
    "settings.restore.lead": (
        "This puts back the configuration file as it was before the last change made here (a "
        "backup from {stamp}). The current file is backed up first, so this can be undone the "
        "same way. The schedule in launchd is not changed: save it again on the Settings page "
        "if needed."
    ),
    "settings.restore.warning": (
        "The whole file is put back: comments and changes made by hand since that backup are "
        "lost (the current file stays in a backup)."
    ),
    "settings.restore.what": "What changes",
    "settings.restore.same": ("The backup has the same settings. Only comments or layout differ."),
    "settings.restore.button": "Restore these settings",
    "settings.restore.earlier": "earlier",
    "settings.restore.changed": (
        "The backup changed since the page was shown. Nothing was restored."
    ),
    "settings.restore.backup_unusable": "The backup cannot be used: {problem}",
    "settings.restore.done": "The previous settings are back.",
    "settings.schedule.terminal": "`flib schedule` sets up the same schedule.",
    "settings.provider.terminal": "`flib reprocess` classifies filed files again.",
    "settings.reading.semantic_terminal": (
        "`flib search --reindex` does it for what is already filed."
    ),
    "settings.category.terminal": (
        "`flib reprocess` moves the files of a category renamed or removed in the "
        "configuration file."
    ),
    "settings.reading.semantic_help_local": (
        "Names, tags, descriptions and categories become search data here, on this Mac. "
        "What is inside your files is never used, and nothing is sent."
    ),
    "settings.save_all": "Save changes",
    "settings.schedule.name": "Schedule",
    "settings.category.add_help": "It is added when you save, if it has a name.",
    "settings.not_saved_any": Plural(
        one="Nothing was saved: {count} setting needs a look.",
        other="Nothing was saved: {count} settings need a look.",
    ),
    "settings.discard": "Discard",
    "settings.changed_mark": "(changed)",
    "settings.schedule.stale": (
        "The schedule changed since this page was shown, by `flib schedule` or another "
        "page. Nothing was saved. The page now shows it as it is."
    ),
    "settings.schedule.remove_failed_saved": (
        "The settings were saved. The schedule could not be removed: `flib schedule "
        "--remove` in Terminal says why."
    ),
    "settings.not_saved_typed": (
        "Not saved. Where this page and the file now differ: a change of yours, or a "
        "change made elsewhere since. Set again below only what you still want."
    ),
    "settings.file.doctor": (
        "`flib doctor` checks flib as a whole: folder access, the schedule, the key."
    ),
    "settings.schedule.changed_meanwhile": (
        "The settings were saved, but the schedule changed while they were (by `flib "
        "schedule` or another page), so it was left as it is now. Reload the page to "
        "see it."
    ),
    "settings.category.gone": "{name} (no longer in the file)",
    "settings.page_and_file": "this page had {page}, the file now has {file}",
    "settings.category.needs_name_of": "Not saved: the category {name} needs a name.",
    "settings.provider.key_terminal": "`flib key set` saves a key in the Keychain.",
    "settings.schedule.time_help": "Used only when flib runs every day.",
    "settings.list.sentences": "{first} {rest}",
    "settings.unsaved": Plural(one="{count} unsaved change", other="{count} unsaved changes"),
    "settings.unsaved_many": "{count} unsaved changes",
    "settings.unsaved_in": Plural(
        one="{count} unsaved change in {section}", other="{count} unsaved changes in {section}"
    ),
    "settings.unsaved_many_in": "{count} unsaved changes in {section}",
}

PT_BR: dict[str, Entry] = {
    "settings.title": "Configurações",
    "settings.lead": (
        "“Salvar alterações” grava todas as alterações juntas, ou nenhuma. Um backup "
        "das configurações anteriores fica guardado, e Restaurar o traz de volta."
    ),
    "settings.toc": "Seções",
    "settings.unusable": "O arquivo de configuração não pode ser usado: {problem}",
    "settings.section.schedule": "Quando organizar",
    "settings.section.provider": "Quem classifica",
    "settings.section.reading": "O que o flib lê e envia",
    "settings.section.inputs": "Pastas",
    "settings.section.categories": "Categorias",
    "settings.section.costs": "Limites de custo",
    "settings.section.notifications": "Notificações",
    "settings.section.language": "Idioma",
    "settings.section.file": "Todo o resto",
    "settings.back": "Voltar para Configurações",
    "settings.command": "`{text}`",
    "settings.list.semicolon": "{first}; {rest}",
    "settings.list.comma": "{first}, {rest}",
    "settings.stale": (
        "O arquivo de configuração mudou desde que esta página foi aberta. Ele foi "
        "editado à mão, em outra aba ou pelo flib. Nada foi salvo. A página agora "
        "mostra como ele está."
    ),
    "settings.no_path": (
        "Este flib ui não sabe qual é o seu arquivo de configuração, então aqui as "
        "configurações só podem ser lidas. Rode `flib ui` no Terminal para alterá-las."
    ),
    "settings.gone": (
        "O que aconteceu ali não está mais guardado (só as últimas ações ficam, até a sessão "
        "terminar). A página mostra as configurações como estão agora."
    ),
    "settings.nothing": "Nada mudou: as configurações já estavam assim.",
    "settings.other_database": (
        "O arquivo agora aponta para outro banco de dados que não o deste flib ui. Nada "
        "foi salvo. Encerre a sessão e rode `flib ui` de novo."
    ),
    "settings.other_schedule": (
        "O agendamento usa outro arquivo de configuração, {other}. Nada foi alterado no "
        "launchd: marque “Usar este arquivo para o agendamento” para trazê-lo para cá."
    ),
    "settings.saved": "Salvo.",
    "settings.restore_link": "Restaurar as configurações anteriores…",
    "settings.what_changed": "O que mudou",
    "settings.label.language": "Idioma",
    "settings.label.inputs": "Pastas de entrada",
    "settings.label.output_root": "Pasta da biblioteca",
    "settings.label.review_folder": "Pasta de revisão",
    "settings.label.duplicates_folder": "Pasta de duplicados",
    "settings.label.duplicates": "Duplicados",
    "settings.label.provider.name": "Quem classifica",
    "settings.label.provider.model": "Modelo",
    "settings.label.vision.enabled": "Imagens para o modelo (visão)",
    "settings.label.ocr.enabled": "Texto em imagens (OCR)",
    "settings.label.ocr.languages": "Idiomas do reconhecimento de texto",
    "settings.label.search.semantic.enabled": "Busca por significado",
    "settings.label.naming.keep_original": "Manter os nomes originais dos arquivos",
    "settings.label.limits.max_cost_usd_per_run": "Limite de custo por execução",
    "settings.label.limits.max_cost_usd_per_day": "Limite de custo diário",
    "settings.label.summary.notify": "Notificação de resumo",
    "settings.label.schedule.mode": "Quando organizar",
    "settings.label.schedule.time": "Execução diária às",
    "settings.label.categories": "Categorias",
    "settings.field.categories.name": "Nome da categoria",
    "settings.field.categories.hint": "Dica da categoria",
    "settings.field.categories.layout": "Subpastas",
    "settings.field.inputs.path": "Pasta de entrada",
    "settings.invalid.labelled": "{label} ({where}): {why}",
    "settings.invalid.labelled_only": "{label} ({where})",
    "settings.invalid.where": "{where}: {why}",
    "settings.entry.category": "Categoria {name}",
    "settings.entry.input": "Pasta de entrada {name}",
    "settings.entry.category_field": "Categoria {name}, {field}",
    "settings.entry.input_field": "Pasta de entrada {name}, {field}",
    "settings.change.added": "adicionada",
    "settings.change.removed": "removida",
    "settings.change.renamed": "renomeada para {name}",
    "settings.change.value": "{old} → {new}",
    "settings.change.language_default": "de volta ao padrão do idioma",
    "settings.change.written": "escritas no arquivo, como estavam",
    "settings.value.default": "o padrão",
    "settings.value.none": "nenhum",
    "settings.value.on": "ligado",
    "settings.value.off": "desligado",
    "settings.address_in_file": "um endereço no arquivo",
    "settings.provider.anthropic": "pela API da Anthropic",
    "settings.provider.claude_code": "pela sua assinatura do Claude",
    "settings.provider.ollama": "neste Mac",
    "settings.provider.openai_compat": "pela API em {host}",
    "settings.provider.fake": "Modo de demonstração (sem IA, resultados de exemplo)",
    "settings.provider.by_type": "Por tipo (sem IA)",
    "settings.provider.choice": "{model}, {provider}",
    "settings.provider.field": "Provedor e modelo",
    "settings.provider.help": (
        "Para outro servidor ou modelo, uma chave ou as outras opções do provedor, "
        "edite o arquivo de configuração."
    ),
    "settings.leaves.anthropic": (
        "O nome, os detalhes e até {chars} caracteres do texto de cada arquivo vão para a API "
        "da Anthropic."
    ),
    "settings.leaves.claude_code": (
        "O nome, os detalhes e até {chars} caracteres do texto de cada arquivo vão para a "
        "Anthropic pela sua assinatura do Claude."
    ),
    "settings.leaves.remote": (
        "O nome, os detalhes e até {chars} caracteres do texto de cada arquivo vão para {host}."
    ),
    "settings.leaves.ollama_cloud": (
        "{model} é um modelo de nuvem do Ollama: o Ollama deste Mac envia o nome, os detalhes "
        "e até {chars} caracteres do texto de cada arquivo para ollama.com."
    ),
    "settings.leaves.local": "Nada sai deste Mac: o modelo roda aqui.",
    "settings.leaves.by_type": (
        "Os arquivos são separados pela extensão e mantêm os nomes. Sem IA, sem chave, sem "
        "custo: nada sai deste Mac."
    ),
    "settings.leaves.by_type_index": (
        "Os arquivos são separados pela extensão e mantêm os nomes. Sem IA e sem chave. A "
        "busca por significado envia os nomes, as categorias e as tags do índice para {host}."
    ),
    "settings.leaves.by_type_missing": (
        "Estes tipos não têm categoria aqui e vão para {other}: {missing}."
    ),
    "settings.leaves.by_type_missing_review": (
        "Estes tipos não têm categoria aqui e esperam na revisão: {missing}."
    ),
    "settings.leaves.by_type_no_rest": (
        "Não há categoria para o resto ({other}): arquivos de tipo desconhecido esperam na revisão."
    ),
    "settings.leaves.none": "Nada sai deste Mac.",
    "settings.key.anthropic": "Chave de API da Anthropic",
    "settings.key.openai_compat": "Chave de API do openai-compat",
    "settings.key.embeddings": "Chave de API dos embeddings",
    "settings.key.not_set": (
        "{label}: não definida. `flib key set` no Terminal salva a chave no Keychain."
    ),
    "settings.key.set": "{label}: definida ({where}).",
    "settings.key.where.environment": "no ambiente",
    "settings.key.where.keychain": "no Keychain",
    "settings.key.where.env_file": "no arquivo indicado em provider.env_file",
    "settings.folder.downloads": "Downloads",
    "settings.folder.desktop": "Mesa",
    "settings.folder.downloads_note": "Tudo o que estiver no primeiro nível.",
    "settings.folder.desktop_note": Plural(
        zero="Só documentos e imagens; as pastas ficam como estão, como o `flib init` configura.",
        one=(
            "Só documentos e imagens sem alteração há {days} dia; as pastas ficam como estão, "
            "como o `flib init` configura."
        ),
        other=(
            "Só documentos e imagens sem alteração há {days} dias; as pastas ficam como estão, "
            "como o `flib init` configura."
        ),
        by="days",
    ),
    "settings.why.plain": "não é um caminho de pasta simples",
    "settings.why.missing": "essa pasta não existe neste Mac",
    "settings.why.link": "é um link para outro lugar",
    "settings.why.not_folder": "não é uma pasta",
    "settings.why.broad": "é abrangente demais",
    "settings.why.outside": "fica fora da sua pasta pessoal",
    "settings.why.hidden": "está oculta",
    "settings.why.system": "é uma pasta do sistema",
    "settings.why.not_yours": "não é uma pasta sua",
    "settings.why.library": "é a biblioteca, ou fica dentro dela",
    "settings.why.already": "já é uma pasta de entrada",
    "settings.inputs.cannot_add": "Não dá para organizar {folder}: {why}.",
    "settings.inputs.risk.above": (
        "Esta pasta é alcançada por {above}, que outra conta possui ou pode alterar: ela "
        "poderia trocá-la por um link para uma pasta sua, então nada aqui é organizado. "
        "Adicione uma pasta cujo caminho seja só seu."
    ),
    "settings.inputs.risk.link": (
        "Isto é um link simbólico que o flib não segue (de outra conta, ou numa pasta que outras "
        "contas podem alterar): nada aqui é organizado. Se a pasta para onde ele leva é sua, "
        "adicione-a."
    ),
    "settings.inputs.risk.other_owner": (
        "Esta pasta pertence a outra conta, que pode trocá-la, ou trocar o que há nela, a "
        "qualquer momento. Organize só pastas que são suas."
    ),
    "settings.inputs.risk.others_write": (
        "Outras contas podem alterar esta pasta: elas podem pôr arquivos aqui para o flib ler "
        "e organizar."
    ),
    "settings.inputs.not_added": "{folder} não foi adicionada: {why}.",
    "settings.inputs.stop": "Parar de organizar…",
    "settings.inputs.stop_named": "Parar de organizar {name}…",
    "settings.inputs.add": "Organizar {folder} também",
    "settings.inputs.dup_move": "Separar em {folder}",
    "settings.inputs.dup_leave": "Deixar onde estão",
    "settings.inputs.help": "O flib lê só o primeiro nível de cada pasta de entrada.",
    "settings.inputs.library": "Biblioteca",
    "settings.inputs.help_file": (
        "Para acrescentar outra pasta, mudar as regras de uma pasta ou mover a "
        "biblioteca, edite o arquivo de configuração. Os arquivos já organizados ficam "
        "onde estão."
    ),
    "settings.inputs.dup_legend": "Arquivos com o mesmo conteúdo de um já organizado",
    "settings.inputs.last": "Não salvo: o flib precisa de pelo menos uma pasta de entrada.",
    "settings.rules.summary": "Regras",
    "settings.rules.only": "Só pega {patterns}.",
    "settings.rules.ignore": "Ignora {patterns}.",
    "settings.rules.ignore_own": "Ignora {patterns} ({own} só desta pasta).",
    "settings.rules.min_age": Plural(
        zero="Arquivos de qualquer idade.",
        one="Só o que não muda há {days} dia.",
        other="Só o que não muda há {days} dias.",
        by="days",
    ),
    "settings.rules.folders.as_unit": "Subpastas ficam inteiras.",
    "settings.rules.folders.ignore": "Subpastas são ignoradas.",
    "settings.rules.duplicates.move": "Duplicados são separados.",
    "settings.rules.duplicates.leave": "Duplicados ficam no lugar.",
    "settings.rules.by_type": "Os arquivos são separados por tipo, sem IA, e mantêm os nomes.",
    "settings.rules.fixed_renamed": ("Todo arquivo vai para {category}, sem IA, e é renomeado."),
    "settings.rules.fixed_kept": ("Todo arquivo vai para {category}, sem IA, e mantém o nome."),
    "settings.rules.fixed_layout_renamed": (
        "Todo arquivo vai para {category} ({layout}), sem IA, e é renomeado."
    ),
    "settings.rules.fixed_layout_kept": (
        "Todo arquivo vai para {category} ({layout}), sem IA, e mantém o nome."
    ),
    "settings.rules.fixed_content": (
        "Todo arquivo vai para {category}, com o nome que a IA dá pelo que ele mostra; "
        "um sem nada para enviar mantém o nome."
    ),
    "settings.rules.fixed_layout_content": (
        "Todo arquivo vai para {category} ({layout}), com o nome que a IA dá pelo que "
        "ele mostra; um sem nada para enviar mantém o nome."
    ),
    "settings.rules.ai": "O flib classifica cada arquivo.",
    "settings.schedule.unreadable": (
        "Não foi possível ler o estado do launchd agora. O agendamento não muda por "
        "aqui até ser possível. As outras configurações mudam."
    ),
    "settings.schedule.not_loaded": (
        "O agendamento está gravado, mas não carregado: salve de novo."
    ),
    "settings.schedule.other": (
        "O agendamento instalado usa outro arquivo de configuração, {other}. Salvar aqui não "
        "muda nada no launchd, a menos que você marque a opção abaixo: aí ele passa a usar "
        "este arquivo."
    ),
    "settings.schedule.takeover": "Usar este arquivo para o agendamento",
    "settings.schedule.stale_watch": (
        "O modo de observação está de olho em pastas diferentes das pastas de entrada: salve "
        "de novo."
    ),
    "settings.schedule.mode.off": "Desligado: só quando você rodar",
    "settings.schedule.mode.daily": "Todo dia, no horário abaixo",
    "settings.schedule.mode.watch": "Quando chegarem arquivos",
    "settings.schedule.mode.both": "Quando chegarem arquivos, e todo dia no horário abaixo",
    "settings.schedule.legend": "Rodar o flib",
    "settings.schedule.time": "Execução diária às (24 horas)",
    "settings.schedule.help": (
        "O flib roda em segundo plano no horário que você escolher. Se o Mac estiver "
        "dormindo nessa hora, ele roda quando o Mac acordar. No modo “quando chegarem "
        "arquivos”, o resumo periódico só vem depois de uma execução diária."
    ),
    "settings.schedule.remove_failed": (
        "Não foi possível remover o agendamento. `flib schedule --remove` no Terminal diz por quê."
    ),
    "settings.schedule.off": "O agendamento está desligado: o flib só roda quando você rodar.",
    "settings.schedule.bad_time": (
        "Não salvo: o horário da execução diária precisa estar no formato de 24 horas, como 12:30."
    ),
    "settings.schedule.refused": (
        "O launchd do macOS não aceitou o agendamento. {now} `flib schedule` no Terminal diz "
        "por quê."
    ),
    "settings.schedule.refused_saved": (
        "O launchd do macOS não aceitou o agendamento (as configurações foram salvas). {now} "
        "`flib schedule` no Terminal diz por quê."
    ),
    "settings.menu.shown": "`flib menu --remove` tira o gato da barra de menus.",
    "settings.menu.hidden": "`flib menu` põe o gato na barra de menus, com o que precisa de você.",
    "settings.now.unreadable": "Não foi possível ler o estado do launchd agora.",
    "settings.now.none": "Nada está agendado agora.",
    "settings.now.loaded": "Carregado e rodando agora: {what}.",
    "settings.now.written": "Gravado, mas não carregado, então não está rodando: {what}.",
    "settings.now.what_at": "{mode} às {time}",
    "settings.mode.daily": "diário",
    "settings.mode.watch": "observação",
    "settings.mode.both": "diário e observação",
    "settings.scheduled.daily": (
        "Execução diária agendada para as {time}. Se o Mac estiver dormindo nessa hora, ela "
        "roda quando ele acordar."
    ),
    "settings.scheduled.watch": Plural(
        zero="Modo de observação ligado, mas não há nenhuma pasta de entrada para observar.",
        one=(
            "Modo de observação ligado: o flib roda quando algo chega em {count} pasta de "
            "entrada, depois que os downloads terminam."
        ),
        other=(
            "Modo de observação ligado: o flib roda quando algo chega nas {count} pastas de "
            "entrada, depois que os downloads terminam."
        ),
    ),
    "settings.scheduled.both": Plural(
        zero=(
            "Modo de observação ligado, mas não há nenhuma pasta de entrada para observar. E todo "
            "dia às {time}."
        ),
        one=(
            "Modo de observação ligado: o flib roda quando algo chega em {count} pasta de "
            "entrada, depois que os downloads terminam. E todo dia às {time}."
        ),
        other=(
            "Modo de observação ligado: o flib roda quando algo chega nas {count} pastas de "
            "entrada, depois que os downloads terminam. E todo dia às {time}."
        ),
    ),
    "settings.note": "Observação",
    "settings.notes.dev": (
        "O flib está rodando de uma pasta de desenvolvimento: o agendamento depende dela. "
        "Instale com `./scripts/install.sh` e salve o agendamento de novo."
    ),
    "settings.notes.no_key": (
        "Nenhuma chave de API definida: a execução agendada vai falhar até você rodar "
        "`flib key set`."
    ),
    "settings.notes.env_key": (
        "A chave de API está só no ambiente deste Terminal, que a execução agendada não "
        "enxerga: `flib key set` salva a chave no Keychain."
    ),
    "settings.notes.claude": (
        "A execução agendada não vai encontrar o Claude Code: `flib schedule` no Terminal diz "
        "o que acrescentar ao arquivo."
    ),
    "settings.notes.notifier": (
        "As notificações vão aparecer como Editor de Scripts. `flib schedule --refresh` "
        "tenta de novo."
    ),
    "settings.notes.doctor": (
        "`flib doctor` confere se a execução agendada consegue ler as pastas."
    ),
    "settings.watch.name": "Modo de observação",
    "settings.watch.other": "não mudou: o agendamento usa outro arquivo de configuração.",
    "settings.watch.failed": (
        "continua de olho nas pastas antigas: o launchd não aceitou a mudança. "
        "`flib schedule --refresh` no Terminal tenta de novo e diz por quê."
    ),
    "settings.watch.done": "agora observa estas pastas.",
    "settings.menu.name": "Barra de menus",
    "settings.menu.done": "refeita no novo idioma.",
    "settings.menu.failed": (
        "ainda no idioma anterior: `flib menu --refresh` no Terminal tenta de novo e diz por quê."
    ),
    "settings.reading.vision": "Enviar imagens para o modelo (visão)",
    "settings.reading.vision_help": (
        "Imagens (reduzidas, sem a localização) e as primeiras páginas de PDFs digitalizados "
        "vão para o modelo junto com o arquivo. Desligado, eles são classificados pelo nome e "
        "pelo texto."
    ),
    "settings.reading.vision_help_claude": (
        "Imagens (reduzidas, sem a localização) e as primeiras páginas de PDFs digitalizados "
        "vão para o modelo junto com o arquivo. Desligado, eles são classificados pelo nome e "
        "pelo texto. Não tem efeito com a sua assinatura do Claude."
    ),
    "settings.reading.ocr": "Ler texto em imagens e PDFs digitalizados (OCR)",
    "settings.reading.ocr_help": (
        "Usa o reconhecimento de texto do próprio macOS, neste Mac. Nada é enviado para isso."
    ),
    "settings.reading.semantic": "Busca por significado",
    "settings.reading.semantic_help": (
        "Nomes, tags, descrições e categorias (nunca o que há dentro dos arquivos) vão "
        "para {where}, para a busca por significado funcionar."
    ),
    "settings.layout.none": "Tudo na pasta da categoria",
    "settings.layout.year": "Por ano",
    "settings.layout.year_month": "Por ano, depois mês",
    "settings.layout.issuer": "Por emissor",
    "settings.layout.issuer_year": "Por emissor, depois ano",
    "settings.layout.as_file": "Como está no arquivo: {layout}",
    "settings.hint.label": "Dica para o flib",
    "settings.hint.kept": (
        "Ela tem quebras de linha ou é longa, então fica como está aqui. Altere no "
        "arquivo de configuração."
    ),
    "settings.hint.field": "Dica para o flib (o que entra aqui)",
    "settings.category.subfolders": "subpastas {layout}",
    "settings.category.names_kept": "nomes mantidos",
    "settings.category.package_name": (
        "o nome termina em {suffix}, então o Finder mostra a pasta como um app ou pacote e "
        "esconde o que for guardado nela; renomeie, por exemplo para {example}, e a pasta também"
    ),
    "settings.why.package_name": (
        "{name} termina em {suffix}, então o Finder mostraria a pasta como um app ou pacote "
        "e esconderia o que for guardado nela; tente {example}"
    ),
    "settings.category.change": "Alterar",
    "settings.category.name": "Nome",
    "settings.category.layout": "Subpastas",
    "settings.category.rename": "Renomear arquivos com o padrão de nomes",
    "settings.category.keep_names": "Manter os nomes originais dos arquivos",
    "settings.category.keep_names_help": (
        "Cada arquivo vai para a categoria com o nome com que chegou: nenhum nome novo "
        "da IA, nenhuma data na frente, diga o que disser uma categoria abaixo. A busca "
        "continua encontrando o arquivo pelo que a IA leu nele."
    ),
    "settings.category.remove": "Remover esta categoria",
    "settings.category.remove_named": "Remover a categoria {name}",
    "settings.category.no_hint": "sem dica",
    "settings.category.add": "Adicionar uma categoria",
    "settings.category.new_name": "Nome (um nome de pasta)",
    "settings.category.new_hint": "Dica para o flib (opcional)",
    "settings.category.help": (
        "Cada uma é uma pasta na biblioteca. A dica diz ao flib o que vai ali. Uma "
        "categoria que já tem arquivos é renomeada ou removida pelo Terminal, porque os "
        "arquivos precisam mudar de lugar. A página explica como."
    ),
    "settings.category.needs_name": "Não salvo: uma categoria precisa de um nome.",
    "settings.category.last": "Não salvo: o flib precisa de pelo menos uma categoria.",
    "settings.category.not_renamed": (
        "{name} não foi renomeada: {why}. Renomear significa mover esses arquivos: troque o "
        "nome no arquivo de configuração e depois rode {command} no Terminal."
    ),
    "settings.category.not_removed": (
        "{name} não foi removida: {why}. Remova a categoria no arquivo de configuração e "
        "depois rode {command} no Terminal: ele classifica esses arquivos de novo "
        "(`--to-review` manda os arquivos para a revisão)."
    ),
    "settings.holds.input": "a pasta de entrada {path} manda tudo para ela",
    "settings.holds.index": Plural(
        zero="o índice não tem nenhum arquivo nela",
        one="o índice tem {count} arquivo nela",
        other="o índice tem {count} arquivos nela",
    ),
    "settings.holds.not_empty": "a pasta dela não está vazia",
    "settings.holds.unreadable": "não foi possível ler a pasta dela",
    "settings.holds.index_error": "Não salvo: {problem}. Nada mudou.",
    "settings.field.too_long": "Não salvo: {label} tem mais de {limit} caracteres.",
    "settings.field.invisible": (
        "Não salvo: {label} tem caracteres invisíveis, que não são aceitos."
    ),
    "settings.what.name": "o nome",
    "settings.what.hint": "a dica",
    "settings.costs.default": "Três vezes o limite por execução",
    "settings.costs.none": "Sem limite diário",
    "settings.costs.amount": "Este valor:",
    "settings.costs.help": (
        "Quanto as chamadas ao provedor podem custar, pela estimativa do flib. Os arquivos que "
        "sobrarem esperam a próxima execução. O limite diário vale para as execuções "
        "agendadas."
    ),
    "settings.costs.per_run": "Por execução, US$ (vazio: sem limite)",
    "settings.costs.per_day": "Por dia",
    "settings.costs.day_amount": "Limite diário, US$",
    "settings.costs.no_prices": (
        "{provider} num servidor remoto não tem preços (provider.price_input_per_mtok, "
        "price_output_per_mtok), então nenhum limite de custo consegue pará-lo; {limit}."
    ),
    "settings.costs.unlimited": "nada limita as execuções automáticas",
    "settings.costs.files_cap": Plural(
        zero="as execuções automáticas não veem nenhum arquivo por dia (limits.max_files_per_day)",
        one=(
            "as execuções automáticas veem no máximo {files} arquivo por dia "
            "(limits.max_files_per_day)"
        ),
        other=(
            "as execuções automáticas veem no máximo {files} arquivos por dia "
            "(limits.max_files_per_day)"
        ),
        by="files",
    ),
    "settings.costs.bad_amount": (
        "Não salvo: {what} precisa ser um valor em US$ acima de 0 e de no máximo {max}, como 1,50."
    ),
    "settings.costs.ambiguous": (
        "Não salvo: {what} “{typed}” pode ser lido de dois jeitos. Digite sem o ponto para "
        "um número inteiro, ou com vírgula para os centavos, como 1,50."
    ),
    "settings.costs.what_run": "o limite por execução",
    "settings.costs.what_day": "o limite diário",
    "settings.notifications.notify": "Me avisar com o resumo periódico",
    "settings.notifications.notify_help": (
        "Uma notificação do macOS só com contagens, nunca nomes de arquivos, quando houver "
        "arquivos esperando."
    ),
    "settings.language.field": "Idioma da interface, dos nomes e das descrições",
    "settings.language.help": (
        "É o idioma desta interface e da barra de menus, e dos nomes e descrições que o flib "
        "escreve. Os nomes de pastas e categorias continuam como estão: se vieram do idioma, a "
        "página os escreve no arquivo antes."
    ),
    "settings.file.where": (
        "O arquivo de configuração: {path}. Todas as opções, com o padrão: {example}."
    ),
    "settings.file.check": "`flib check-config` confere o arquivo.",
    "settings.file.open": "Abrir num editor de texto",
    "settings.file.missing": "Não há arquivo de configuração nesse lugar.",
    "settings.file.unreadable": "Não foi possível ler o arquivo de configuração.",
    "settings.file.not_utf8": "O arquivo de configuração não é texto UTF-8.",
    "settings.file.cannot_change": (
        "O arquivo de configuração não pode ser alterado aqui: {problem}"
    ),
    "settings.file.not_saved": "Não salvo: {error}.",
    "settings.file.write_failed": (
        "Não foi possível gravar o arquivo de configuração. Nada mudou."
    ),
    "settings.file.edit_failed": (
        "Não salvo: {error}. Nada foi gravado. Altere no arquivo de configuração."
    ),
    "settings.file.invalid": "Não salvo, nada foi gravado: {problem}.",
    "settings.file.not_plain": "O arquivo de configuração não é um arquivo comum.",
    "settings.file.open_failed": "O macOS não conseguiu abri-lo.",
    "settings.file.opened": (
        "Aberto no seu editor de texto. Depois de salvar lá, recarregue esta página. "
        "`flib check-config` confere o arquivo."
    ),
    "settings.remove.title": "Parar de organizar uma pasta",
    "settings.remove.short": "Parar de organizar",
    "settings.remove.cannot": "Essa pasta não pode ser removida daqui agora.",
    "settings.remove.lead": (
        "O flib deixa de pegar arquivos de {folder}. Nada lá dentro é movido; o que o flib já "
        "organizou fica na biblioteca. A entrada da pasta, as regras dela e o comentário acima "
        "saem do arquivo de configuração (um backup é guardado)."
    ),
    "settings.remove.button": "Parar de organizar",
    "settings.restore.title": "Restaurar as configurações anteriores",
    "settings.restore.short": "Restaurar",
    "settings.restore.none": ("Não há backup para restaurar: nada foi alterado por aqui ainda."),
    "settings.restore.unusable": "O backup mais recente não pode ser usado: {problem}",
    "settings.restore.lead": (
        "Isto volta o arquivo de configuração para como estava antes da última alteração "
        "feita aqui (um backup de {stamp}). Antes, o arquivo atual vira um backup, então dá "
        "para desfazer do mesmo jeito. O agendamento no launchd não muda: salve de novo na "
        "página Configurações, se precisar."
    ),
    "settings.restore.warning": (
        "O arquivo inteiro volta: comentários e alterações feitas à mão desde esse backup se "
        "perdem (o arquivo atual fica guardado num backup)."
    ),
    "settings.restore.what": "O que muda",
    "settings.restore.same": (
        "O backup tem as mesmas configurações. Só os comentários ou o layout mudam."
    ),
    "settings.restore.button": "Restaurar estas configurações",
    "settings.restore.earlier": "antes",
    "settings.restore.changed": (
        "O backup mudou desde que a página foi aberta. Nada foi restaurado."
    ),
    "settings.restore.backup_unusable": "O backup não pode ser usado: {problem}",
    "settings.restore.done": "As configurações anteriores estão de volta.",
    "settings.schedule.terminal": "`flib schedule` faz o mesmo agendamento.",
    "settings.provider.terminal": "`flib reprocess` classifica de novo os arquivos já organizados.",
    "settings.reading.semantic_terminal": (
        "`flib search --reindex` faz isso com o que já está organizado."
    ),
    "settings.category.terminal": (
        "`flib reprocess` leva os arquivos de uma categoria renomeada ou removida no "
        "arquivo de configuração."
    ),
    "settings.reading.semantic_help_local": (
        "Nomes, tags, descrições e categorias viram dados de busca aqui, neste Mac. O "
        "conteúdo dos seus arquivos nunca é usado, e nada é enviado."
    ),
    "settings.save_all": "Salvar alterações",
    "settings.schedule.name": "Agendamento",
    "settings.category.add_help": "Ela é adicionada quando você salva, se tiver um nome.",
    "settings.not_saved_any": Plural(
        zero="Nada foi salvo.",
        one="Nada foi salvo: {count} configuração precisa de atenção.",
        other="Nada foi salvo: {count} configurações precisam de atenção.",
    ),
    "settings.discard": "Descartar",
    "settings.changed_mark": "(alterada)",
    "settings.schedule.stale": (
        "O agendamento mudou desde que esta página foi aberta, pelo `flib schedule` ou "
        "por outra página. Nada foi salvo. A página agora mostra como ele está."
    ),
    "settings.schedule.remove_failed_saved": (
        "As configurações foram salvas. Não foi possível remover o agendamento: `flib "
        "schedule --remove` no Terminal diz por quê."
    ),
    "settings.not_saved_typed": (
        "Não salvo. Onde esta página e o arquivo agora diferem: uma mudança sua, ou uma "
        "feita em outro lugar desde então. Ajuste de novo abaixo só o que ainda quiser."
    ),
    "settings.file.doctor": (
        "`flib doctor` confere o flib inteiro: acesso às pastas, o agendamento, a chave."
    ),
    "settings.schedule.changed_meanwhile": (
        "As configurações foram salvas, mas o agendamento mudou enquanto isso (pelo "
        "`flib schedule` ou por outra página), então ficou como está agora. Recarregue "
        "a página para vê-lo."
    ),
    "settings.category.gone": "{name} (não está mais no arquivo)",
    "settings.page_and_file": ("esta página tinha {page}, o arquivo agora tem {file}"),
    "settings.category.needs_name_of": "Não salvo: a categoria {name} precisa de um nome.",
    "settings.provider.key_terminal": "`flib key set` guarda uma chave no Keychain.",
    "settings.schedule.time_help": "Usado só quando o flib roda todo dia.",
    "settings.list.sentences": "{first} {rest}",
    "settings.unsaved": Plural(
        zero="Nenhuma alteração não salva",
        one="{count} alteração não salva",
        other="{count} alterações não salvas",
    ),
    "settings.unsaved_many": "{count} alterações não salvas",
    "settings.unsaved_in": Plural(
        zero="Nenhuma alteração não salva em {section}",
        one="{count} alteração não salva em {section}",
        other="{count} alterações não salvas em {section}",
    ),
    "settings.unsaved_many_in": "{count} alterações não salvas em {section}",
}
