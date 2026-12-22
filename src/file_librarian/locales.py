"""Supported languages and the defaults each one brings.

``language`` in the configuration picks the language of generated names and
descriptions and the default names of the folders flib creates, and the
language of the web interface and the menu bar item (``file_librarian.i18n``,
#126). Anything set explicitly in the configuration wins over these defaults.
The command line's messages stay in English.

To add a language, add an entry to ``LOCALES`` and a test in
``tests/unit/test_config.py``.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal, get_args

Language = Literal["en", "pt-BR"]
DEFAULT_LANGUAGE: Language = "en"

FileKind = Literal[
    "documents",
    "spreadsheets",
    "presentations",
    "images",
    "video",
    "audio",
    "archives",
    "installers",
    "code",
]
"""What the ``by-type`` provider tells apart, from a file's extension alone."""
KINDS: tuple[FileKind, ...] = get_args(FileKind)


@dataclass(frozen=True, slots=True)
class DefaultCategory:
    name: str
    hint: str | None = None
    rename: bool = True

    def as_dict(self) -> dict[str, object]:
        return {"name": self.name, "hint": self.hint, "rename": self.rename}


@dataclass(frozen=True, slots=True)
class Locale:
    language: Language
    display_name: str
    output_folder: str
    review_folder: str
    categories: tuple[DefaultCategory, ...]
    kind_categories: Mapping[FileKind, DefaultCategory]
    """The category of each kind of file (``provider.name: by-type``), written by ``flib
    init`` for that provider. The hints are for the AI, if one is turned on later: they
    leave a file to a finer category when there is one."""
    duplicates_folder: str = "_Duplicates"
    ocr_languages: tuple[str, ...] = ("en-US",)
    """Text recognition languages (``ocr.languages``), most likely first."""
    screenshots_category: str = "Screenshots"
    """The fixed category ``flib init`` adds for a screenshots folder (#89)."""
    starter_categories: tuple[DefaultCategory, ...] | None = None
    """The categories ``flib init`` writes into a new configuration, when they are not
    ``categories``. ``categories`` stay what a configuration without a ``categories:``
    key gets, so an existing library never sees its categories change under it."""

    @property
    def starters(self) -> tuple[DefaultCategory, ...]:
        """What ``flib init`` writes: ``starter_categories``, else ``categories``."""
        return self.starter_categories or self.categories


LOCALES: dict[Language, Locale] = {
    "en": Locale(
        language="en",
        display_name="English",
        output_folder="Organized",
        review_folder="_Review",
        categories=(
            DefaultCategory("Finance", "invoices, bills, bank statements, receipts, tax documents"),
            DefaultCategory("Contracts", "contracts, terms, signed proposals"),
            DefaultCategory(
                "Installers", "applications, disk images and installer packages", rename=False
            ),
            DefaultCategory("Images"),
            DefaultCategory("Other"),
        ),
        kind_categories={
            "documents": DefaultCategory(
                "Documents", "PDFs, text documents and e-books that fit no more specific category"
            ),
            "spreadsheets": DefaultCategory(
                "Spreadsheets", "spreadsheets and tables that fit no more specific category"
            ),
            "presentations": DefaultCategory(
                "Presentations", "slide decks that fit no more specific category"
            ),
            "images": DefaultCategory(
                "Images", "photos, screenshots, illustrations, logos, wallpapers"
            ),
            "video": DefaultCategory("Video", "videos, recordings, subtitles"),
            "audio": DefaultCategory("Audio", "music, podcasts, voice recordings"),
            "archives": DefaultCategory(
                "Archives", "compressed files whose contents fit no more specific category"
            ),
            "installers": DefaultCategory(
                "Installers", "applications, disk images and installer packages", rename=False
            ),
            "code": DefaultCategory(
                "Code and data",
                "source code, scripts, web pages, data exports (JSON, XML), databases",
            ),
        },
        # The same 15 as pt-BR, for a new configuration (``flib init``): study notes,
        # travel and health papers get their own folders instead of Other. They keep
        # the 5 above, so ``flib check-config`` finds none of the defaults left out.
        starter_categories=(
            DefaultCategory(
                "Finance",
                "invoices, bills, utility bills (power, water, internet, phone), bank and "
                "card statements, payment receipts and confirmations",
            ),
            DefaultCategory(
                "Taxes",
                "tax returns and their receipts, tax forms and notices, statements of income, "
                "receipts kept for deductions",
            ),
            DefaultCategory(
                "Contracts",
                "contracts, amendments, signed terms, business proposals, powers of attorney",
            ),
            DefaultCategory(
                "Personal documents",
                "ID cards, passports, driver's licenses, certificates (birth, marriage), "
                "proof of address, diplomas and transcripts",
            ),
            DefaultCategory(
                "Health",
                "test results, medical reports, prescriptions, sick notes, vaccination "
                "records, health insurance bills and claims",
            ),
            DefaultCategory(
                "Work",
                "pay slips, HR documents, résumés, work reports, presentations and spreadsheets",
            ),
            DefaultCategory(
                "Study",
                "papers, books, course notes and handouts, lecture slides, coursework, "
                "course certificates",
            ),
            DefaultCategory(
                "Travel",
                "tickets, boarding passes, hotel and car bookings, itineraries, travel "
                "insurance, visas",
            ),
            DefaultCategory("Shopping", "online orders and receipts, warranties, product manuals"),
            DefaultCategory(
                "Home and vehicles",
                "rent and home bills, property documents, vehicle registration, insurance "
                "and fines",
            ),
            DefaultCategory("Images", "photos, screenshots, illustrations, logos, wallpapers"),
            DefaultCategory("Video and audio", "videos, music, podcasts, meeting recordings"),
            DefaultCategory(
                "Installers", "applications, disk images and installer packages", rename=False
            ),
            DefaultCategory(
                "Code and data",
                "software projects, scripts, data exports (CSV, JSON), databases, backups",
            ),
            DefaultCategory("Other", "anything that does not clearly fit the categories above"),
        ),
    ),
    "pt-BR": Locale(
        language="pt-BR",
        display_name="Português (Brasil)",
        output_folder="Organizado",
        review_folder="_Revisar",
        duplicates_folder="_Duplicados",
        ocr_languages=("pt-BR", "en-US"),
        screenshots_category="Capturas de tela",
        kind_categories={
            "documents": DefaultCategory(
                "Documentos",
                "PDFs, documentos de texto e livros digitais que não cabem numa categoria mais "
                "específica",
            ),
            "spreadsheets": DefaultCategory(
                "Planilhas", "planilhas e tabelas que não cabem numa categoria mais específica"
            ),
            "presentations": DefaultCategory(
                "Apresentações",
                "apresentações de slides que não cabem numa categoria mais específica",
            ),
            "images": DefaultCategory(
                "Imagens", "fotos, capturas de tela, ilustrações, logotipos, wallpapers"
            ),
            "video": DefaultCategory("Vídeos", "vídeos, gravações, legendas"),
            "audio": DefaultCategory("Áudio", "músicas, podcasts, gravações de voz"),
            "archives": DefaultCategory(
                "Arquivos compactados",
                "arquivos compactados cujo conteúdo não cabe numa categoria mais específica",
            ),
            "installers": DefaultCategory(
                "Instaladores",
                "aplicativos, imagens de disco (.dmg), pacotes de instalação (.pkg), atualizações "
                "de software",
                rename=False,
            ),
            "code": DefaultCategory(
                "Código e dados",
                "código-fonte, scripts, páginas web, exportações de dados (JSON, XML), bancos de "
                "dados",
            ),
        },
        categories=(
            DefaultCategory(
                "Financeiro",
                "boletos, faturas e contas de consumo (luz, água, internet, telefone), "
                "extratos bancários e de cartão, comprovantes de pagamento, Pix e "
                "transferência, notas fiscais",
            ),
            DefaultCategory(
                "Impostos",
                "declaração e recibo do Imposto de Renda, DARF, informes de rendimentos, recibos "
                "médicos e de educação para dedução, documentos da Receita Federal",
            ),
            DefaultCategory(
                "Contratos",
                "contratos, aditivos, termos assinados, propostas comerciais, procurações, "
                "distratos",
            ),
            DefaultCategory(
                "Documentos pessoais",
                "RG, CPF, CNH, passaporte, certidões, título de eleitor, comprovante de "
                "residência, diplomas e históricos escolares",
            ),
            DefaultCategory(
                "Saúde",
                "exames, laudos, receitas, atestados, carteira de vacinação, guias, boletos e "
                "reembolsos de plano de saúde",
            ),
            DefaultCategory(
                "Trabalho",
                "holerites, informes e documentos de RH, currículos, relatórios, apresentações e "
                "planilhas profissionais",
            ),
            DefaultCategory(
                "Estudos",
                "artigos, livros, apostilas, slides de aula, trabalhos acadêmicos, certificados de "
                "cursos",
            ),
            DefaultCategory(
                "Viagens",
                "passagens, cartões de embarque, reservas de hotel e carro, roteiros, seguro "
                "viagem, vistos",
            ),
            DefaultCategory(
                "Compras",
                "pedidos e recibos de lojas online, termos de garantia, manuais de produtos",
            ),
            DefaultCategory(
                "Casa e veículos",
                "aluguel e condomínio, IPTU, escrituras e documentos de imóveis, IPVA, multas e "
                "documentos do carro",
            ),
            DefaultCategory(
                "Imagens", "fotos, capturas de tela, ilustrações, logotipos, wallpapers"
            ),
            DefaultCategory("Vídeos e áudio", "vídeos, músicas, podcasts, gravações de reunião"),
            DefaultCategory(
                "Instaladores",
                "aplicativos, imagens de disco (.dmg), pacotes de instalação (.pkg), atualizações "
                "de software",
                rename=False,
            ),
            DefaultCategory(
                "Código e dados",
                "projetos de software, scripts, planilhas e exportações de dados (CSV, JSON), "
                "bancos de dados, backups",
            ),
            DefaultCategory(
                "Outros", "qualquer coisa que não se encaixe claramente nas categorias acima"
            ),
        ),
    ),
}
