"""Errors raised while reading an uploaded document."""

from ai_commerce_marketplace.core.exceptions import AppError


class DocumentError(AppError):
    """The file cannot be turned into text. ``code`` says why."""

    status_code = 422
    code = "invalid_document"
    message = "The document could not be read"


class UnsupportedFileError(DocumentError):
    status_code = 415
    code = "unsupported_file_type"
    message = "Only PDF, DOCX and TXT files are supported"


class FileTooLargeError(DocumentError):
    status_code = 413
    code = "file_too_large"
    message = "The file is too large"
