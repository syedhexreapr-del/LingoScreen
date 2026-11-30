"""Background worker for translation requests."""
from PySide6.QtCore import QThread, Signal
from .api import ChatCompletionsClient, TranslationError


class TranslationWorker(QThread):
    succeeded = Signal(str)
    failed = Signal(str)

    def __init__(self, client: ChatCompletionsClient, text: str, language: str):
        super().__init__()
        self.client, self.text, self.language = client, text, language

    def run(self) -> None:
        try:
            self.succeeded.emit(self.client.translate(self.text, self.language))
        except TranslationError as exc:
            self.failed.emit(str(exc))
        except Exception:
            self.failed.emit("An unexpected error occurred while translating.")


class TransformWorker(QThread):
    """Run a user-selected transformation without blocking Qt's event loop."""
    succeeded = Signal(str)
    failed = Signal(str)

    def __init__(self, client: ChatCompletionsClient, text: str, instruction: str):
        super().__init__()
        self.client, self.text, self.instruction = client, text, instruction

    def run(self) -> None:
        try:
            self.succeeded.emit(self.client.generate(self.instruction, self.text))
        except TranslationError as exc:
            self.failed.emit(str(exc))
        except Exception:
            self.failed.emit("An unexpected error occurred while transforming the text.")


class ConnectionWorker(QThread):
    succeeded = Signal()
    failed = Signal(str)

    def __init__(self, client: ChatCompletionsClient):
        super().__init__()
        self.client = client

    def run(self) -> None:
        try:
            self.client.test_connection()
            self.succeeded.emit()
        except TranslationError as exc:
            self.failed.emit(str(exc))
        except Exception:
            self.failed.emit("An unexpected error occurred while checking the connection.")


class ModelDiscoveryWorker(QThread):
    succeeded = Signal(list)
    failed = Signal(str)

    def __init__(self, client: ChatCompletionsClient):
        super().__init__()
        self.client = client

    def run(self) -> None:
        try:
            self.succeeded.emit(self.client.list_models())
        except TranslationError as exc:
            self.failed.emit(str(exc))
        except Exception:
            self.failed.emit("Model discovery failed unexpectedly. Enter a model ID manually.")
