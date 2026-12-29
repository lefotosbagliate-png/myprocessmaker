from django.apps import AppConfig

from .lingue import tl


class ProcessiConfig(AppConfig):
    name = "processi"
    verbose_name = tl("Processi")

    def ready(self):
        """I nomi di modelli e campi si leggono nella lingua di chi guarda. Nei modelli e nelle migrazioni restano in italiano."""
        for modello in self.get_models():
            opzioni = modello._meta
            uno, tanti = str(opzioni.verbose_name), str(opzioni.verbose_name_plural)
            opzioni.verbose_name, opzioni.verbose_name_plural = tl(uno), tl(tanti if tanti != uno else f"{uno}¦plurale")
            for campo in opzioni.local_fields + opzioni.local_many_to_many:
                campo.verbose_name = tl(str(campo.verbose_name))
                if campo.help_text:
                    campo.help_text = tl(str(campo.help_text))
                if campo.choices:
                    campo.choices = [(codice, tl(str(nome))) for codice, nome in campo.choices]
