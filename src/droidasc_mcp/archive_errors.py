"""Shared archive diagnostics across supervised entry points."""


class ArchiveError(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class DuplicateActivityDeclarationError(ArchiveError):
    def __init__(self):
        super().__init__("invalid_manifest", "Activity name is duplicated")
