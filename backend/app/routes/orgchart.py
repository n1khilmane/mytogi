"""Per-user org chart upload / read / delete.

Feeds detection's Gate 2 directory block. See plan: i-want-to-you-async-hartmanis.md.
"""
from typing import Optional

import structlog
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.models import User, UserOrgChart
from app.schemas import OrgChartResponse, OrgChartUploadResponse
from app.services.orgchart import OrgChartParseError, parse_any

logger = structlog.get_logger()
router = APIRouter()


# Accept either a file MIME or a `.<ext>` hint from the client.
_FORMATS = {"json", "html", "csv"}
_EXT_HINT = {
    "json": "json", "application/json": "json",
    "html": "html", "text/html": "html", "htm": "html",
    "csv": "csv", "text/csv": "csv",
}


def _infer_format(file: UploadFile, format_field: Optional[str]) -> str:
    """Best-effort format detection. Trusts the client hint when set, falls
    back to the filename extension, then the content type."""
    if format_field:
        fmt = format_field.strip().lower()
        if fmt in _FORMATS:
            return fmt
    filename = (file.filename or "").lower()
    if "." in filename:
        ext = filename.rsplit(".", 1)[1]
        if ext in _EXT_HINT:
            return _EXT_HINT[ext]
    content_type = (file.content_type or "").lower()
    if content_type in _EXT_HINT:
        return _EXT_HINT[content_type]
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Could not determine format. Pass `format=json|html|csv` or use a recognised file extension.",
    )


def _to_response(row: UserOrgChart) -> OrgChartResponse:
    return OrgChartResponse(
        sourceFormat=row.sourceFormat,
        sourceFilename=row.sourceFilename,
        memberCount=row.memberCount,
        parsedAt=row.parsedAt,
        updatedAt=row.updatedAt,
        members=row.members or [],
    )


@router.get("", response_model=OrgChartResponse)
async def get_org_chart(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = db.query(UserOrgChart).filter(UserOrgChart.userId == current_user.id).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No org chart uploaded")
    return _to_response(row)


@router.post("/upload", response_model=OrgChartUploadResponse)
async def upload_org_chart(
    file: UploadFile = File(..., description="JSON / HTML / CSV org chart."),
    format: Optional[str] = Form(None, description="Override format detection: json|html|csv."),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    fmt = _infer_format(file, format)
    raw_bytes = await file.read()
    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"File must be UTF-8 encoded: {e}",
        )

    try:
        members = parse_any(text, fmt)
    except OrgChartParseError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

    row = db.query(UserOrgChart).filter(UserOrgChart.userId == current_user.id).first()
    if row is None:
        row = UserOrgChart(userId=current_user.id)
        db.add(row)

    row.sourceFormat = fmt
    row.sourceFilename = file.filename
    row.members = members
    row.memberCount = len(members)

    db.flush()
    db.commit()
    db.refresh(row)

    logger.info(
        "Org chart uploaded",
        user_id=str(current_user.id),
        format=fmt,
        member_count=len(members),
        filename=file.filename,
    )
    return _to_response(row)


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def delete_org_chart(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = db.query(UserOrgChart).filter(UserOrgChart.userId == current_user.id).first()
    if row is None:
        return
    db.delete(row)
    db.commit()
    logger.info("Org chart deleted", user_id=str(current_user.id))
