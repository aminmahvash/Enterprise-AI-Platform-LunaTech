"""File API endpoints.

Handlers only translate HTTP <-> service calls. Business logic lives in the
service layer, so future CRM/Accounting/Contract endpoints can follow the
same thin-handler pattern.
"""

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from app.core.container import Container, get_container
from app.schemas.file import FileListResponse, FileOut
from app.services.file_service import UploadValidationError

router = APIRouter(prefix="/files", tags=["files"])


def _file_out(record) -> FileOut:
    return FileOut(
        id=record.id,
        filename=record.filename,
        extension=record.extension,
        kind=record.kind,
        size=record.size,
        status=record.status,
        error=record.error,
        created_at=record.created_at,
    )


@router.post("/upload", response_model=FileOut)
async def upload_file(
    file: UploadFile = File(...),
    container: Container = Depends(get_container),
):
    content = await file.read()
    try:
        record = container.file_service.upload(file.filename, content)
    except UploadValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return _file_out(record)


@router.get("", response_model=FileListResponse)
def list_files(container: Container = Depends(get_container)):
    records = container.file_service.list_files()
    return FileListResponse(files=[_file_out(r) for r in records])


@router.delete("/{file_id}", response_model=dict)
def delete_file(file_id: str, container: Container = Depends(get_container)):
    deleted = container.file_service.delete_file(file_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="فایل یافت نشد.")
    return {"deleted": True, "id": file_id}