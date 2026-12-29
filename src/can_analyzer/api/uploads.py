"""Reading uploaded text files."""

from fastapi import HTTPException, UploadFile, status

from can_analyzer.config import get_settings


def read_text_upload(upload: UploadFile, what: str) -> str:
    """Return the file as text, or raise 413 or 400. The size is known before it is read."""
    limit_mb = get_settings().max_upload_mb
    if upload.size is None or upload.size > limit_mb * 1024 * 1024:
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE, f"{what} is larger than {limit_mb} MB"
        )
    try:
        text = upload.file.read().decode("utf-8")
    except UnicodeDecodeError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"{what} must be UTF-8 text") from None
    if "\0" in text:  # valid UTF-8, but PostgreSQL cannot store it
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"{what} must be a text file")
    return text
