from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Path, Response, UploadFile
from sqlalchemy.orm import Session

from ai_commerce_marketplace.api.dependencies import require_role
from ai_commerce_marketplace.core.enums import PolicyType, Role
from ai_commerce_marketplace.database.models.user import User
from ai_commerce_marketplace.database.session import get_session
from ai_commerce_marketplace.schemas.knowledge import DocumentDetailOut, DocumentOut
from ai_commerce_marketplace.services import knowledge as svc
from ai_commerce_marketplace.services.seller_analytics import seller_id_for_user

# Every route: seller login required; the store comes from the token, never from the request.
router = APIRouter(prefix="/seller/documents", tags=["knowledge"])
seller_only = require_role(Role.SELLER)
DocumentId = Annotated[int, Path(ge=1, le=2_147_483_647)]


@router.post("", response_model=DocumentDetailOut, status_code=201)
def upload(
    file: Annotated[UploadFile, File(description="PDF, DOCX or TXT")],
    policy_type: Annotated[PolicyType | None, Form()] = None,
    user: User = Depends(seller_only),
    session: Session = Depends(get_session),
):
    store_id = seller_id_for_user(session, user.id)
    # One byte more than the limit is enough to know the file is too large.
    data = file.file.read(svc.max_file_bytes() + 1)
    result = svc.ingest_document(session, store_id, file.filename or "", data, policy_type)
    session.commit()
    return result


@router.get("", response_model=list[DocumentOut])
def list_documents(user: User = Depends(seller_only), session: Session = Depends(get_session)):
    return svc.list_documents(session, seller_id_for_user(session, user.id))


@router.get("/{document_id}", response_model=DocumentDetailOut)
def get_document(
    document_id: DocumentId,
    user: User = Depends(seller_only),
    session: Session = Depends(get_session),
):
    return svc.get_document(session, seller_id_for_user(session, user.id), document_id)


@router.delete("/{document_id}", status_code=204)
def delete_document(
    document_id: DocumentId,
    user: User = Depends(seller_only),
    session: Session = Depends(get_session),
):
    svc.delete_document(session, seller_id_for_user(session, user.id), document_id)
    session.commit()
    return Response(status_code=204)
