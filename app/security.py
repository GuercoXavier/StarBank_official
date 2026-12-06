"""JWT issue/validation. Every API replica validates tokens independently."""
import os
from datetime import datetime, timezone, timedelta
from typing import Optional
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

JWT_SECRET = os.getenv("JWT_SECRET", "")
if not JWT_SECRET and os.getenv("APP_ENV", "development") == "production":
    raise RuntimeError("JWT_SECRET must be configured in production")
JWT_SECRET = JWT_SECRET or "starbank-local-demo-secret-change-before-deployment-2026"
JWT_ALG = "HS256"
JWT_EXP_MIN = int(os.getenv("JWT_EXP_MIN", "60"))
bearer_scheme = HTTPBearer(auto_error=False)

def issue_token(user_id: int, email: str, region: str, role: str, name: str = "") -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode({"sub":str(user_id),"email":email,"name":name,"region":region,"role":role,"iat":now,"exp":now+timedelta(minutes=JWT_EXP_MIN)}, JWT_SECRET, algorithm=JWT_ALG)

def verify_token(token: str) -> dict:
    try: return jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALG])
    except jwt.ExpiredSignatureError: raise HTTPException(401,"Token expirado")
    except jwt.InvalidTokenError: raise HTTPException(401,"Token inválido")

def require_auth(creds: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme)) -> dict:
    if creds is None or not creds.credentials: raise HTTPException(401,"Autenticação necessária",headers={"WWW-Authenticate":"Bearer"})
    return verify_token(creds.credentials)

def require_admin(claims: dict = Depends(require_auth)) -> dict:
    if claims.get("role") != "admin": raise HTTPException(403,"Acesso reservado a administradores")
    return claims
