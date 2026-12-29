"""Traduce i modelli HTML mentre si caricano: nei file restano scritti in italiano, senza segni per la traduzione."""

import logging
from pathlib import Path

from django.template import Template, TemplateSyntaxError
from django.template.loaders import cached

from . import lingue

NOSTRI = Path(__file__).resolve().parent / "templates"
log = logging.getLogger(__name__)


class Tradotti(cached.Loader):
    """Conserva ogni modello compilato, uno per lingua. Se una lingua cambia si ricomincia."""

    def __init__(self, engine, loaders):
        super().__init__(engine, loaders)
        self.viste = {}  # codice -> la lingua con cui sono stati tradotti i modelli conservati

    def cache_key(self, template_name, skip=None):
        adesso = lingue.adesso()
        if self.viste.get(adesso.codice) is not adesso:
            if adesso.codice in self.viste:
                self.reset()
            self.viste[adesso.codice] = adesso
        return f"{adesso.codice}:{super().cache_key(template_name, skip)}"

    def get_contents(self, origin):
        contenuto = super().get_contents(origin)
        if not lingue.adesso().testi or NOSTRI not in Path(origin.name).parents:
            return contenuto
        tradotto = lingue.traduci_modello(contenuto)
        try:
            Template(tradotto, engine=self.engine)
        except TemplateSyntaxError:  # meglio una pagina in italiano che nessuna pagina
            log.exception("Pagina %s non traducibile in %s", origin.template_name, lingue.adesso().codice)
            return contenuto
        return tradotto
