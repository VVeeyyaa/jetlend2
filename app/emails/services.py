import logging
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Generator

import openpyxl
from pydantic import ValidationError as PydanticValidationError

from .models import EmailMessage, ImportTask
from .schemas import EmailMessageData
from .tasks import send_email_task

logger = logging.getLogger(__name__)

REQUIRED_COLUMNS = {"external_id", "user_id", "email", "subject", "message"}
BATCH_SIZE = 5000
CHUNK_SIZE = 10000


@dataclass
class ImportResult:
    processed: int = 0
    created: int = 0
    skipped: int = 0
    errors: int = 0


def _read_file_chunks(
    file_path: Path, chunk_size: int = CHUNK_SIZE
) -> Generator[list[dict], None, None]:
    if file_path.suffix.lower() not in (".xlsx", ".xls"):
        raise ValueError(f"Unsupported file format: {file_path.suffix}")

    wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
    try:
        ws = wb.active
        rows = ws.iter_rows(values_only=True)
        
        headers = next(rows, None)
        if not headers:
            return

        headers = [str(h).strip() if h is not None else "" for h in headers]
        col_mapping = {col: idx for idx, col in enumerate(headers) if col in REQUIRED_COLUMNS}
        
        chunk = []
        for row in rows:
            row_dict = {}
            for col, idx in col_mapping.items():
                val = row[idx] if idx < len(row) else None
                row_dict[col] = str(val) if val is not None else ""
                
            chunk.append(row_dict)
            
            if len(chunk) >= chunk_size:
                yield chunk
                chunk = []
                
        if chunk:
            yield chunk
    finally:
        wb.close()


def _process_chunk(chunk: list[dict], import_task: ImportTask) -> tuple[int, int]:
    """
    Валидирует чанк и сохраняет валидные записи в БД.
    Возвращает: (количество обработанных строк, количество ошибок валидации).
    """
    if not chunk:
        return 0, 0

    if missing_cols := REQUIRED_COLUMNS - set(chunk[0].keys()):
        logger.warning("Missing columns: %s", missing_cols)
        return len(chunk), len(chunk)

    valid_records = {}
    errors = 0
    
    for row in chunk:
        try:
            record = EmailMessageData(**row)
            valid_records[record.external_id] = record
        except PydanticValidationError:
            errors += 1

    if not valid_records:
        return len(chunk), errors

    messages_to_create = [
        EmailMessage(
            import_task=import_task,
            external_id=r.external_id,
            user_id=r.user_id,
            email=r.email,
            subject=r.subject,
            message=r.message,
        )
        for r in valid_records.values()
    ]

    EmailMessage.objects.bulk_create(
        messages_to_create, 
        batch_size=BATCH_SIZE, 
        ignore_conflicts=True
    )

    return len(chunk), errors


def import_from_file(file_path: str | Path, chunk_size: int = CHUNK_SIZE) -> ImportResult:
    file_path = Path(file_path)
    if not file_path.exists():
        raise FileNotFoundError(f"File not found: {file_path}")

    import_task = ImportTask.objects.create(file_name=file_path.name)
    
    processed = 0
    errors = 0

    for chunk in _read_file_chunks(file_path, chunk_size):
        chunk_processed, chunk_errors = _process_chunk(chunk, import_task)
        processed += chunk_processed
        errors += chunk_errors

    created = EmailMessage.objects.filter(import_task=import_task).count()
    skipped = processed - created - errors

    result = ImportResult(
        processed=processed,
        created=created,
        skipped=skipped,
        errors=errors
    )

    pending_messages = EmailMessage.objects.filter(
        import_task=import_task, status=EmailMessage.Status.PENDING
    )
    
    for msg in pending_messages.iterator(chunk_size=BATCH_SIZE):
        try:
            send_email_task.delay(msg.email, msg.subject, msg.message, msg.id)
        except Exception as exc:
            logger.error("Failed to queue task for external_id=%s: %s", msg.external_id, exc)

    logger.info("Import completed: %s", asdict(result))
    return result