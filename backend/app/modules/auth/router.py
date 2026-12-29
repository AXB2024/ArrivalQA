from typing import Annotated

from fastapi import APIRouter, Depends, status
from fastapi.security import OAuth2PasswordRequestForm

from app.api.deps import CurrentUser, DbSession
from app.modules.auth import service
from app.modules.auth.schemas import RegisterRequest, TokenResponse
from app.modules.users.models import User
from app.modules.users.schemas import UserOut

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post(
    "/register",
    response_model=UserOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a vehicle-owner account",
    responses={409: {"description": "Email already registered"}},
)
def register(request: RegisterRequest, db: DbSession) -> User:
    return service.register_vehicle_owner(db, request)


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Exchange email and password for an access token",
    description=(
        "Standard OAuth2 password form: send the email as `username`. "
        "The returned token goes in the `Authorization: Bearer <token>` header."
    ),
    responses={401: {"description": "Incorrect email or password"}},
)
def login(
    form: Annotated[OAuth2PasswordRequestForm, Depends()], db: DbSession
) -> TokenResponse:
    user = service.authenticate(db, form.username, form.password)
    return service.issue_access_token(user)


@router.get(
    "/me",
    response_model=UserOut,
    summary="The currently authenticated user",
    responses={401: {"description": "Not authenticated"}},
)
def me(current_user: CurrentUser) -> User:
    return current_user
