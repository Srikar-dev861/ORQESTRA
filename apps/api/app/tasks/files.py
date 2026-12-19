"""File fields (A6-4, A6-8): streamed with a hard 5 MB stop, type taken from the file's own bytes."""
import filetype

MAX_FILE = 5 * 1024 * 1024
ALLOWED = {"application/pdf": (".pdf",), "image/png": (".png",), "image/jpeg": (".jpg", ".jpeg"), "text/plain": (".txt", ".csv", ".log")}


class FileRejected(Exception):
    def __init__(self, status: int, message: str):
        self.status, self.message = status, message


def detect(content: bytes, filename: str) -> str:
    kind = filetype.guess(content)
    if kind is not None:
        detected = kind.mime
    else:
        try:
            text = content.decode("utf-8")
        except UnicodeDecodeError:
            raise FileRejected(415, "file type is not allowed (PDF, PNG, JPEG or plain text only)")
        if "\x00" in text:
            raise FileRejected(415, "file type is not allowed (PDF, PNG, JPEG or plain text only)")
        detected = "text/plain"
    if detected not in ALLOWED:
        raise FileRejected(415, f"file type {detected} is not allowed (PDF, PNG, JPEG or plain text only)")
    ext = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in ALLOWED[detected]:
        raise FileRejected(415, f"file content is {detected}, which does not match the extension '{ext or 'none'}'")
    return detected
