from fastapi import APIRouter, Depends

from app.db.database import get_session
from app.models import HealthResponse

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
def health(
    db_session=Depends(get_session, scope="function"),
) -> HealthResponse:
    return HealthResponse(status="ok")