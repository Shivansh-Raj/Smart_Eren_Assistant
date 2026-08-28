class Context:
    """Carries session state across commands — last folder, last app, history."""

    def __init__(self):
        self.last_directory: str | None = None
        self.last_app: str | None = None
        self._history: list[dict] = []

    def update_directory(self, path: str) -> None:
        self.last_directory = path

    def update_app(self, app: str) -> None:
        self.last_app = app

    def record(self, intent_name: str, result: str) -> None:
        self._history.append({"intent": intent_name, "result": result[:120]})
        if len(self._history) > 20:
            self._history.pop(0)
