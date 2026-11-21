"""File API endpoints.

Handlers only translate HTTP <-> service calls. Business logic lives in the
service layer, so future CRM/Accounting/Contract endpoints can follow the
same thin-handler pattern.
"""

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from app.core.auth import Principal, get_authorized_principal
from app.core.config import get_settings
from app.core.container import Container, get_container
from app.schemas.file import FileListResponse, FileOut
from app.services.file_service import UploadValidationError

router = APIRouter(prefix="/files", tags=["files"])


def _check_files_enabled():
    settings = get_settings()
    if getattr(settings, "pilot_mode", False) and not getattr(settings, "pilot_allow_files", False):
        raise HTTPException(
            status_code=403,
            detail="[403] بارگذاری و مدیریت فایل در نسخه پایلوت غیرفعال است.",
        )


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
    principal: Principal = Depends(get_authorized_principal),
    container: Container = Depends(get_container),
):
    _check_files_enabled()
    content = await file.read()
    try:
        record = container.file_service.upload(file.filename, content)
    except UploadValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return _file_out(record)


@router.get("", response_model=FileListResponse)
def list_files(
    principal: Principal = Depends(get_authorized_principal),
    container: Container = Depends(get_container),
):
    _check_files_enabled()
    records = container.file_service.list_files()
    return FileListResponse(files=[_file_out(r) for r in records])


@router.delete("/{file_id}", response_model=dict)
def delete_file(
    file_id: str,
    principal: Principal = Depends(get_authorized_principal),
    container: Container = Depends(get_container),
):
    _check_files_enabled()
    deleted = container.file_service.delete_file(file_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="فایل یافت نشد.")
    return {"deleted": True, "id": file_id}