# /auth - CCRA security: authentication for every actor
import hmac
import stat

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from fastapi.security import OAuth2PasswordRequestForm
from sqlmodel import Session, select

from .. import config
from ..auth import Caller, current_caller, make_tenant_service_token, make_token, verify_password
from ..db import AuditEvent, Tenant, User, get_session
from ..schemas import Token, UserOut

TAG = "Security: authentication"
router = APIRouter(prefix="/auth", tags=[TAG])


@router.post("/token", response_model=Token, summary="Log in: username + password -> bearer token")
def login(form: OAuth2PasswordRequestForm = Depends(), s: Session = Depends(get_session)):
    user = s.exec(select(User).where(User.username == form.username)).first()
    if user is None or not verify_password(form.password, user.password_hash):
        s.add(AuditEvent(username=form.username[:32], role="-", action="auth.login", result="denied"))
        s.commit()
        raise HTTPException(401, "wrong username or password", headers={"WWW-Authenticate": "Bearer"})
    tenant = s.get(Tenant, user.tenant_id).name if user.tenant_id else None
    s.add(AuditEvent(username=user.username, role=user.role, tenant=tenant or "", action="auth.login", result="ok"))
    s.commit()
    return Token(access_token=make_token(user, tenant), role=user.role, tenant=tenant)


@router.get("/me", response_model=UserOut, summary="Who am I")
def me(c: Caller = Depends(current_caller)):
    return UserOut(username=c.username, role=c.role, tenant=c.tenant_name or None,
                   tenant_admin=c.user.tenant_admin, created=c.user.created)


@router.post("/paas-autoscale/{name}/token", response_model=Token,
             summary="Issue a temporary tenant token to the PaaS autoscaler")
def paas_autoscale_token(name: str, response: Response,
                         worker_key: str = Header("", alias="X-VDC-PaaS-Worker-Key"),
                         s: Session = Depends(get_session)):
    if not worker_key:
        raise HTTPException(401, "invalid PaaS autoscaler credentials")
    try:
        path = config.PAAS_AUTOSCALE_KEY_FILE
        mode = path.stat().st_mode
        if not stat.S_ISREG(mode) or mode & 0o077:
            raise OSError("worker key must be private")
        expected = path.read_bytes().strip()
    except OSError:
        raise HTTPException(503, "PaaS autoscaler credentials are unavailable") from None
    if len(expected) < 32 or not hmac.compare_digest(worker_key.encode("utf-8"), expected):
        raise HTTPException(401, "invalid PaaS autoscaler credentials")
    tenant = s.exec(select(Tenant).where(Tenant.name == name)).first()
    if tenant is None:
        raise HTTPException(404, f"no tenant {name}")
    s.add(AuditEvent(username="paas-autoscale", role="consumer", tenant=tenant.name,
                     action="paas.autoscale.token", result="ok"))
    s.commit()
    response.headers["Cache-Control"] = "no-store"
    return Token(access_token=make_tenant_service_token(tenant, "paas-autoscale"),
                 role="consumer", tenant=tenant.name)
