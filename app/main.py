"""StarBank distributed banking API — academic prototype."""
import os, uuid, hashlib, hmac, json
from contextlib import contextmanager
from decimal import Decimal, InvalidOperation
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
import psycopg2
from psycopg2.extras import RealDictCursor
from fastapi import FastAPI, Depends, HTTPException, status
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, EmailStr, Field
from passlib.hash import bcrypt
from .security import issue_token, require_auth, require_admin
from .audit_log import append_entry, verify_chain

APP_DIR = Path(__file__).resolve().parent
DATABASES = {
    "EU": dict(host=os.getenv("DB_EU_HOST", "db-eu"), port=int(os.getenv("DB_PORT", "5432")), dbname=os.getenv("DB_NAME", "starbank"), user=os.getenv("DB_USER", "starbank"), password=os.getenv("DB_PASSWORD", "starbank_dev"), sslmode=os.getenv("DB_SSLMODE", "require")),
    "US": dict(host=os.getenv("DB_US_HOST", "db-us"), port=int(os.getenv("DB_PORT", "5432")), dbname=os.getenv("DB_NAME", "starbank"), user=os.getenv("DB_USER", "starbank"), password=os.getenv("DB_PASSWORD", "starbank_dev"), sslmode=os.getenv("DB_SSLMODE", "require")),
    "AF": dict(host=os.getenv("DB_AF_HOST", "db-af"), port=int(os.getenv("DB_PORT", "5432")), dbname=os.getenv("DB_NAME", "starbank"), user=os.getenv("DB_USER", "starbank"), password=os.getenv("DB_PASSWORD", "starbank_dev"), sslmode=os.getenv("DB_SSLMODE", "require")),
}
COORDINATOR_DB = dict(host=os.getenv("DB_COORD_HOST", "db-coordinator"), port=int(os.getenv("DB_PORT", "5432")), dbname=os.getenv("DB_NAME", "starbank"), user=os.getenv("DB_USER", "starbank"), password=os.getenv("DB_PASSWORD", "starbank_dev"), sslmode=os.getenv("DB_SSLMODE", "require"))
CURRENCIES = {"EU": "EUR", "US": "USD", "AF": "MZN"}
EUR_TO_USD = Decimal(os.getenv("EUR_TO_USD", "1.08"))
EUR_TO_MZN = Decimal(os.getenv("EUR_TO_MZN", "68.00"))
app = FastAPI(title="StarBank API", version="2.0.0", description="Distributed banking prototype — REST, JWT, 2PC and SHA-256 audit")
app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")


def connect(region):
    try: return psycopg2.connect(**DATABASES[region])
    except Exception as exc: raise HTTPException(503, f"Nó {region} indisponível") from exc

def connect_coordinator():
    try: return psycopg2.connect(**COORDINATOR_DB)
    except Exception as exc: raise HTTPException(503, "Coordenador indisponível") from exc

@contextmanager
def db(region):
    cn=connect(region)
    try:
        with cn: yield cn
    finally: cn.close()


def locate_account(account_id):
    unavailable=[]
    for region in DATABASES:
        try:
            with db(region) as cn, cn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("SELECT a.id, a.user_id, a.balance, a.currency, a.region, u.email AS owner_email FROM accounts a JOIN users u ON u.id=a.user_id WHERE a.id=%s", (account_id,))
                row = cur.fetchone()
                if row: return region, row
        except HTTPException: unavailable.append(region)
    if unavailable:
        raise HTTPException(503, f"Não foi possível localizar a conta: nó(s) indisponível(is) {', '.join(unavailable)}")
    return None, None


def find_user(email):
    unavailable=[]
    for region in DATABASES:
        try:
            with db(region) as cn, cn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("SELECT id,name,email,password_hash,region,role FROM users WHERE email=%s", (email,))
                row = cur.fetchone()
                if row: return row
        except HTTPException: unavailable.append(region)
    # Login nas regiões disponíveis continua funcional quando outro shard está offline.
    return None

class LoginBody(BaseModel):
    email: EmailStr
    password: str = Field(min_length=6, max_length=128)

class RegisterBody(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    region: str = Field(pattern="^(EU|US|AF)$")

class MoneyBody(BaseModel):
    account_id: str = Field(min_length=4, max_length=32)
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    description: str = Field(default="Operação bancária", max_length=120)

class AdminAccountBody(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    region: str = Field(pattern="^(EU|US|AF)$")
    currency: str = Field(pattern="^(EUR|USD|MZN)$")
    initial_deposit: Decimal = Field(default=Decimal("0.00"), ge=0, max_digits=14, decimal_places=2)

class RegisterBody(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    region: str = Field(pattern="^(EU|US|AF)$")

class MoneyBody(BaseModel):
    account_id: str = Field(min_length=4, max_length=32)
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    description: str = Field(default="Operação bancária", max_length=120)

class AdminAccountBody(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    region: str = Field(pattern="^(EU|US|AF)$")
    currency: str = Field(pattern="^(EUR|USD|MZN)$")
    initial_deposit: Decimal = Field(default=Decimal("0.00"), ge=0, max_digits=14, decimal_places=2)

class TransferBody(BaseModel):
    from_account: str = Field(min_length=4, max_length=32)
    to_account: str = Field(min_length=4, max_length=32)
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    description: str = Field(default="Transferência StarBank", max_length=120)


@app.on_event("startup")
def startup():
    # Schema creation is idempotent and each shard owns its regional users/accounts.
    for region in DATABASES:
        try:
            with db(region) as cn, cn.cursor() as cur:
                cur.execute("""
                CREATE TABLE IF NOT EXISTS users (
                  id BIGSERIAL PRIMARY KEY, name VARCHAR(120) NOT NULL,
                  email VARCHAR(255) UNIQUE NOT NULL, password_hash TEXT NOT NULL,
                  region VARCHAR(2) NOT NULL, role VARCHAR(16) NOT NULL DEFAULT 'user'
                );
                CREATE TABLE IF NOT EXISTS accounts (
                  id VARCHAR(32) PRIMARY KEY, user_id BIGINT NOT NULL REFERENCES users(id),
                  balance NUMERIC(16,2) NOT NULL DEFAULT 0 CHECK(balance >= 0),
                  currency VARCHAR(3) NOT NULL, region VARCHAR(2) NOT NULL
                );
                CREATE TABLE IF NOT EXISTS transactions (
                  id UUID PRIMARY KEY, from_account VARCHAR(32) NOT NULL,
                  to_account VARCHAR(32) NOT NULL, amount NUMERIC(16,2) NOT NULL,
                  currency VARCHAR(3) NOT NULL, status VARCHAR(16) NOT NULL,
                  description TEXT, signature CHAR(64), created_at TIMESTAMPTZ DEFAULT now()
                );
                """)
        except Exception as exc: print(f"Schema {region}: {exc}")
    try:
        cn=connect_coordinator()
        with cn, cn.cursor() as cur:
            cur.execute("CREATE TABLE IF NOT EXISTS coordinator_decisions (tx_id UUID PRIMARY KEY, decision VARCHAR(12) NOT NULL, from_account VARCHAR(32), to_account VARCHAR(32), amount_eur NUMERIC(16,2), amount_usd NUMERIC(16,2), amount_mzn NUMERIC(16,2), signature CHAR(64), audit_logged BOOLEAN NOT NULL DEFAULT FALSE, created_at TIMESTAMPTZ DEFAULT now())")
            cur.execute("ALTER TABLE coordinator_decisions ADD COLUMN IF NOT EXISTS from_account VARCHAR(32)")
            cur.execute("ALTER TABLE coordinator_decisions ADD COLUMN IF NOT EXISTS to_account VARCHAR(32)")
            cur.execute("ALTER TABLE coordinator_decisions ADD COLUMN IF NOT EXISTS amount_eur NUMERIC(16,2)")
            cur.execute("ALTER TABLE coordinator_decisions ADD COLUMN IF NOT EXISTS amount_usd NUMERIC(16,2)")
            cur.execute("ALTER TABLE coordinator_decisions ADD COLUMN IF NOT EXISTS amount_mzn NUMERIC(16,2)")
            cur.execute("ALTER TABLE coordinator_decisions ADD COLUMN IF NOT EXISTS signature CHAR(64)")
            cur.execute("ALTER TABLE coordinator_decisions ADD COLUMN IF NOT EXISTS audit_logged BOOLEAN NOT NULL DEFAULT FALSE")
        cn.close()
    except Exception as exc: print(f"Coordinator schema: {exc}")


def seed():
    demos = [
      ("EU", "Alice Martins", "alice@starbank.eu", "alice123", "ACC-EU-001", "EUR", "24500.80"),
      ("EU", "Bruno Costa", "bruno@starbank.eu", "bruno123", "ACC-EU-002", "EUR", "8750.00"),
      ("US", "Carlos Silva", "carlos@starbank.us", "carlos123", "ACC-US-001", "USD", "12300.50"),
      ("US", "Diana Mucavele", "diana@starbank.us", "diana123", "ACC-US-002", "USD", "4200.00"),
      ("AF", "Amélia Mucavele", "amelia@starbank.af", "amelia123", "ACC-AF-001", "MZN", "185000.00"),
      ("AF", "Mateus Nhantumbo", "mateus@starbank.af", "mateus123", "ACC-AF-002", "MZN", "72500.00"),
      ("AF", "Amélia Mucavele", "amelia@starbank.af", "amelia123", "ACC-AF-001", "MZN", "185000.00"),
      ("AF", "Mateus Nhantumbo", "mateus@starbank.af", "mateus123", "ACC-AF-002", "MZN", "72500.00"),
    ]
    for region, name, email, password, account, currency, balance in demos:
      with db(region) as cn, cn.cursor() as cur:
        cur.execute("INSERT INTO users(name,email,password_hash,region,role) VALUES(%s,%s,%s,%s,'user') ON CONFLICT(email) DO UPDATE SET name=EXCLUDED.name RETURNING id", (name,email,bcrypt.hash(password),region))
        uid=cur.fetchone()[0]
        cur.execute("INSERT INTO accounts(id,user_id,balance,currency,region) VALUES(%s,%s,%s,%s,%s) ON CONFLICT(id) DO NOTHING", (account,uid,balance,currency,region))
    with db("EU") as cn, cn.cursor() as cur:
      cur.execute("INSERT INTO users(name,email,password_hash,region,role) VALUES(%s,%s,%s,'EU','admin') ON CONFLICT(email) DO UPDATE SET role='admin'", ("Administrador StarBank","admin@starbank.com",bcrypt.hash("admin123")))


@app.get("/")
def home(): return FileResponse(APP_DIR / "static" / "index.html")

@app.get("/health")
def health():
    nodes={}
    for region in DATABASES:
        try:
            with db(region) as cn, cn.cursor() as cur: cur.execute("SELECT 1")
            nodes[region]="online"
        except Exception: nodes[region]="offline"
    try:
        cn=connect_coordinator(); cn.close(); nodes["COORDINATOR"]="online"
    except Exception: nodes["COORDINATOR"]="offline"
    return {"status":"degraded" if "offline" in nodes.values() else "ok","service":"starbank-api","nodes":nodes,"timestamp":datetime.now(timezone.utc).isoformat()}

@app.post("/auth/login")
def login(body: LoginBody):
    user=find_user(body.email)
    if not user or not bcrypt.verify(body.password,user["password_hash"]): raise HTTPException(401,"E-mail ou palavra-passe incorrectos")
    token=issue_token(user_id=user["id"],email=user["email"],region=user["region"],role=user["role"],name=user["name"])
    return {"access_token":token,"token_type":"bearer","expires_in":3600,"user":{"name":user["name"],"email":user["email"],"region":user["region"],"role":user["role"]}}

@app.post("/auth/register")
def register(body: RegisterBody):
    # Check available shards for duplicate email; do not silently create duplicates.
    for region in DATABASES:
        try:
            with db(region) as cn, cn.cursor() as cur:
                cur.execute("SELECT 1 FROM users WHERE lower(email)=lower(%s)", (body.email,))
                if cur.fetchone(): raise HTTPException(409, "Este e-mail já está registado")
        except HTTPException as exc:
            if exc.status_code == 409: raise
            # An offline shard could contain this email: registration is paused to protect uniqueness.
            raise HTTPException(503, "Não é possível garantir a unicidade do e-mail enquanto um nó está indisponível") from exc
    currency=CURRENCIES[body.region]
    account_id=f"ACC-{body.region}-{uuid.uuid4().hex[:8].upper()}"
    try:
        with db(body.region) as cn, cn.cursor() as cur:
            cur.execute("INSERT INTO users(name,email,password_hash,region,role) VALUES(%s,%s,%s,%s,'user') RETURNING id",(body.name.strip(),body.email,bcrypt.hash(body.password),body.region))
            uid=cur.fetchone()[0]
            cur.execute("INSERT INTO accounts(id,user_id,balance,currency,region) VALUES(%s,%s,0,%s,%s)",(account_id,uid,currency,body.region))
    except HTTPException: raise
    except Exception as exc: raise HTTPException(409, f"Não foi possível criar a conta: {exc}") from exc
    return {"success":True,"account_id":account_id,"region":body.region,"currency":currency,"message":"Cliente e conta criados com sucesso"}

@app.post("/accounts")
def admin_create_account(body: AdminAccountBody, claims=Depends(require_admin)):
    if body.currency != CURRENCIES[body.region]: raise HTTPException(400,"A moeda não corresponde à região")
    with db(body.region) as cn, cn.cursor() as cur:
        cur.execute("SELECT id FROM users WHERE lower(email)=lower(%s)",(body.email,)); row=cur.fetchone()
        if row: uid=row[0]
        else:
            temporary_password=uuid.uuid4().hex[:12]
            cur.execute("INSERT INTO users(name,email,password_hash,region,role) VALUES(%s,%s,%s,%s,'user') RETURNING id",(body.name,body.email,bcrypt.hash(temporary_password),body.region)); uid=cur.fetchone()[0]
        account_id=f"ACC-{body.region}-{uuid.uuid4().hex[:8].upper()}"
        cur.execute("INSERT INTO accounts(id,user_id,balance,currency,region) VALUES(%s,%s,%s,%s,%s)",(account_id,uid,body.initial_deposit,body.currency,body.region))
    return {"success":True,"account_id":account_id,"temporary_password":locals().get("temporary_password"),"message":"Conta criada. Entregue a palavra-passe temporária ao titular e solicite a sua alteração."}

@app.post("/banking/deposit")
def deposit(body: MoneyBody, claims=Depends(require_auth)):
    region,row=locate_account(body.account_id)
    if not row: raise HTTPException(404,"Conta não encontrada")
    if claims.get("role")!="admin" and row["owner_email"]!=claims["email"]: raise HTTPException(403,"Sem acesso a esta conta")
    txid=str(uuid.uuid4()); amount=body.amount.quantize(Decimal("0.01"))
    with db(region) as cn, cn.cursor() as cur:
        cur.execute("UPDATE accounts SET balance=balance+%s WHERE id=%s",(amount,body.account_id))
        cur.execute("INSERT INTO transactions(id,from_account,to_account,amount,currency,status,description) VALUES(%s,%s,%s,%s,%s,'COMMITTED',%s)",(txid,"CASH",body.account_id,amount,row["currency"],body.description))
    sig=hmac.new(os.getenv("TRANSACTION_HMAC_SECRET",os.getenv("JWT_SECRET","starbank-dev-secret")).encode(),f"{txid}|DEPOSIT|{body.account_id}|{amount}".encode(),hashlib.sha256).hexdigest()
    append_entry(txid,"CASH",body.account_id,amount if row["currency"]=="EUR" else 0,amount if row["currency"]=="USD" else 0,"COMMITTED",sig,amount if row["currency"]=="MZN" else 0)
    return {"success":True,"tx_id":txid,"status":"COMMITTED","balance_operation":"deposit"}

@app.post("/banking/withdraw")
def withdraw(body: MoneyBody, claims=Depends(require_auth)):
    region,row=locate_account(body.account_id)
    if not row: raise HTTPException(404,"Conta não encontrada")
    if claims.get("role")!="admin" and row["owner_email"]!=claims["email"]: raise HTTPException(403,"Sem acesso a esta conta")
    txid=str(uuid.uuid4()); amount=body.amount.quantize(Decimal("0.01"))
    with db(region) as cn, cn.cursor() as cur:
        cur.execute("UPDATE accounts SET balance=balance-%s WHERE id=%s AND balance >= %s",(amount,body.account_id,amount))
        if cur.rowcount!=1: raise HTTPException(400,"Saldo insuficiente")
        cur.execute("INSERT INTO transactions(id,from_account,to_account,amount,currency,status,description) VALUES(%s,%s,%s,%s,%s,'COMMITTED',%s)",(txid,body.account_id,"CASH",amount,row["currency"],body.description))
    sig=hmac.new(os.getenv("TRANSACTION_HMAC_SECRET",os.getenv("JWT_SECRET","starbank-dev-secret")).encode(),f"{txid}|WITHDRAW|{body.account_id}|{amount}".encode(),hashlib.sha256).hexdigest()
    append_entry(txid,body.account_id,"CASH",amount if row["currency"]=="EUR" else 0,amount if row["currency"]=="USD" else 0,"COMMITTED",sig,amount if row["currency"]=="MZN" else 0)
    return {"success":True,"tx_id":txid,"status":"COMMITTED","balance_operation":"withdrawal"}

@app.get("/me")
def me(claims=Depends(require_auth)):
    accounts=[]
    for region in DATABASES:
      try:
        with db(region) as cn, cn.cursor(cursor_factory=RealDictCursor) as cur:
          cur.execute("SELECT a.id AS account_id,a.balance,a.currency,a.region FROM accounts a JOIN users u ON u.id=a.user_id WHERE u.email=%s ORDER BY a.id",(claims["email"],))
          accounts.extend([dict(x, balance=str(x["balance"])) for x in cur.fetchall()])
      except HTTPException: pass
    return {"name":claims.get("name",claims["email"].split('@')[0]),"email":claims["email"],"region":claims["region"],"role":claims.get("role","user"),"accounts":accounts}

@app.get("/balance/{account_id}")
def balance(account_id:str, claims=Depends(require_auth)):
    region,row=locate_account(account_id)
    if not row: raise HTTPException(404,"Conta não encontrada")
    if claims.get("role")!="admin" and row["owner_email"]!=claims["email"]: raise HTTPException(403,"Não tem acesso a esta conta")
    return {"account_id":account_id,"balance":str(row["balance"]),"currency":row["currency"],"region":region}

@app.get("/transactions")
def transactions(limit:int=20, claims=Depends(require_auth)):
    if claims.get("role")=="admin":
      account_ids=None
    else:
      account_ids=[]
      for r in DATABASES:
       try:
        with db(r) as cn, cn.cursor() as cur:
          cur.execute("SELECT a.id FROM accounts a JOIN users u ON u.id=a.user_id WHERE u.email=%s",(claims["email"],)); account_ids += [x[0] for x in cur.fetchall()]
       except HTTPException: pass
    found=[]; seen=set()
    for r in DATABASES:
      try:
       with db(r) as cn, cn.cursor(cursor_factory=RealDictCursor) as cur:
        if account_ids is None: cur.execute("SELECT * FROM transactions ORDER BY created_at DESC LIMIT %s",(min(limit,100),))
        elif account_ids: cur.execute("SELECT * FROM transactions WHERE from_account=ANY(%s) OR to_account=ANY(%s) ORDER BY created_at DESC LIMIT %s",(account_ids,account_ids,min(limit,100)))
        else: continue
        for t in cur.fetchall():
          if str(t['id']) not in seen:
            seen.add(str(t['id'])); found.append({"tx_id":str(t['id']),"from":t['from_account'],"to":t['to_account'],"amount":str(t['amount']),"currency":t['currency'],"status":t['status'],"description":t['description'],"created_at":t['created_at'].isoformat()})
      except HTTPException: pass
    found.sort(key=lambda x:x['created_at'],reverse=True)
    return {"transactions":found[:min(limit,100)]}

@app.post("/transfer")
def transfer(body:TransferBody, claims=Depends(require_auth)):
    if body.from_account==body.to_account: raise HTTPException(400,"As contas devem ser diferentes")
    src_region,src=locate_account(body.from_account); dst_region,dst=locate_account(body.to_account)
    if not src or not dst: raise HTTPException(404,"Conta de origem ou destino não encontrada")
    if claims.get("role")!="admin" and src['owner_email']!=claims['email']: raise HTTPException(403,"Só pode transferir a partir das suas próprias contas")
    amount=body.amount.quantize(Decimal('0.01'))
    debit_amount=amount
    # Local transfers stay entirely inside one regional shard and use a single
    # PostgreSQL transaction (row locks + atomic commit), not distributed 2PC.
    if src_region==dst_region:
      if src['currency'] != dst['currency']:
        raise HTTPException(400,"Transferências locais exigem contas na mesma moeda")
      txid=str(uuid.uuid4())
      signed_payload=json.dumps({"tx_id":txid,"from":body.from_account,"to":body.to_account,"amount":str(amount),"currency":src["currency"],"description":body.description},sort_keys=True,separators=(",",":"))
      transaction_secret=os.getenv("TRANSACTION_HMAC_SECRET",os.getenv("JWT_SECRET","starbank-local-demo-secret-change-before-deployment-2026")).encode()
      signature=hmac.new(transaction_secret,signed_payload.encode(),hashlib.sha256).hexdigest()
      try:
        with db(src_region) as cn, cn.cursor(cursor_factory=RealDictCursor) as cur:
          # Lock in a stable order to avoid deadlocks between simultaneous transfers.
          cur.execute("SELECT id,balance,currency FROM accounts WHERE id=ANY(%s) ORDER BY id FOR UPDATE",([body.from_account,body.to_account],))
          locked={row['id']:row for row in cur.fetchall()}
          locked_src=locked.get(body.from_account); locked_dst=locked.get(body.to_account)
          if not locked_src or not locked_dst:
            raise HTTPException(404,"Conta de origem ou destino não encontrada")
          if locked_src['balance'] < amount:
            raise HTTPException(400,"Saldo insuficiente")
          if locked_src['currency'] != locked_dst['currency']:
            raise HTTPException(400,"Transferências locais exigem contas na mesma moeda")
          cur.execute("UPDATE accounts SET balance=balance-%s WHERE id=%s",(amount,body.from_account))
          cur.execute("UPDATE accounts SET balance=balance+%s WHERE id=%s",(amount,body.to_account))
          cur.execute("INSERT INTO transactions(id,from_account,to_account,amount,currency,status,description,signature) VALUES(%s,%s,%s,%s,%s,'COMMITTED',%s,%s)",(txid,body.from_account,body.to_account,amount,src['currency'],body.description,signature))
      except HTTPException:
        raise
      except Exception as exc:
        raise HTTPException(409,f"Transferência local não concluída: {str(exc)}") from exc
      audit_eur=amount if src['currency']=='EUR' else Decimal('0.00')
      audit_usd=amount if src['currency']=='USD' else Decimal('0.00')
      try: append_entry(txid,body.from_account,body.to_account,audit_eur,audit_usd,"COMMITTED",signature,audit_mzn)
      except Exception as exc: print(f"Audit local {txid}: {exc}")
      return {"success":True,"tx_id":txid,"status":"COMMITTED","transfer_type":"LOCAL","detail":"Transferência local concluída com sucesso na região "+src_region+"."}
    if src['currency']==dst['currency']: credit_amount=amount
    elif src['currency']=="EUR" and dst['currency']=="USD": credit_amount=(amount*EUR_TO_USD).quantize(Decimal('0.01'))
    elif src['currency']=="USD" and dst['currency']=="EUR": credit_amount=(amount/EUR_TO_USD).quantize(Decimal('0.01'))
    elif src['currency']=="EUR" and dst['currency']=="MZN": credit_amount=(amount*EUR_TO_MZN).quantize(Decimal('0.01'))
    elif src['currency']=="MZN" and dst['currency']=="EUR": credit_amount=(amount/EUR_TO_MZN).quantize(Decimal('0.01'))
    elif src['currency']=="USD" and dst['currency']=="MZN": credit_amount=(amount/EUR_TO_USD*EUR_TO_MZN).quantize(Decimal('0.01'))
    elif src['currency']=="MZN" and dst['currency']=="USD": credit_amount=(amount/EUR_TO_MZN*EUR_TO_USD).quantize(Decimal('0.01'))
    else: raise HTTPException(400,"Par de moedas não suportado")
    txid=str(uuid.uuid4())
    signed_payload=json.dumps({"tx_id":txid,"from":body.from_account,"to":body.to_account,"amount":str(amount),"currency":src["currency"],"description":body.description},sort_keys=True,separators=(",",":"))
    transaction_secret=os.getenv("TRANSACTION_HMAC_SECRET",os.getenv("JWT_SECRET","starbank-local-demo-secret-change-before-deployment-2026")).encode()
    signature=hmac.new(transaction_secret,signed_payload.encode(),hashlib.sha256).hexdigest()
    gid=f"sb_{txid.replace('-','')}"
    prepared=[]
    active_connection=None
    decision_attempted=False
    try:
      # Phase 1 — prepare both participant transactions.
      for region,sql,args in [
        (src_region,"UPDATE accounts SET balance=balance-%s WHERE id=%s AND balance >= %s",(debit_amount,body.from_account,debit_amount)),
        (dst_region,"UPDATE accounts SET balance=balance+%s WHERE id=%s",(credit_amount,body.to_account))]:
        # Each participant validates the signed canonical transaction payload before prepare.
        expected=hmac.new(transaction_secret,signed_payload.encode(),hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature,expected): raise ValueError("Assinatura HMAC da mensagem inválida")
        active_connection=connect(region); active_connection.autocommit=False
        cur=active_connection.cursor(); cur.execute(sql,args)
        if cur.rowcount!=1: raise ValueError("Saldo insuficiente ou conta indisponível")
        cur.execute("INSERT INTO transactions(id,from_account,to_account,amount,currency,status,description,signature) VALUES(%s,%s,%s,%s,%s,'PREPARED',%s,%s)",(txid,body.from_account,body.to_account,amount,src['currency'],body.description,signature))
        cur.execute(f"PREPARE TRANSACTION '{gid}_{region.lower()}'"); active_connection.close(); active_connection=None
        prepared.append((region,f"{gid}_{region.lower()}"))
      # Durable coordinator decision: once both participants voted PREPARED, commit is final.
      decision_attempted=True
      audit_eur=amount if src["currency"]=="EUR" else (credit_amount if dst["currency"]=="EUR" else Decimal("0.00"))
      audit_usd=amount if src["currency"]=="USD" else (credit_amount if dst["currency"]=="USD" else Decimal("0.00"))
      decision_db=connect_coordinator()
      with decision_db, decision_db.cursor() as decision_cur:
        audit_mzn=amount if src["currency"]=="MZN" else (credit_amount if dst["currency"]=="MZN" else Decimal("0.00"))
        decision_cur.execute("INSERT INTO coordinator_decisions(tx_id,decision,from_account,to_account,amount_eur,amount_usd,amount_mzn,signature) VALUES(%s,'COMMIT',%s,%s,%s,%s,%s,%s) ON CONFLICT(tx_id) DO NOTHING",(txid,body.from_account,body.to_account,audit_eur,audit_usd,audit_mzn,signature))
      decision_db.close()
      # Phase 2 — coordinator commits both prepared participants.
      for region,gid_part in prepared:
        cn=connect(region); cn.autocommit=True
        with cn.cursor() as cur: cur.execute(f"COMMIT PREPARED '{gid_part}'")
        cn.close()
      for participant_region in (src_region,dst_region):
        with db(participant_region) as status_db, status_db.cursor() as status_cur:
          status_cur.execute("UPDATE transactions SET status='COMMITTED' WHERE id=%s",(txid,))
      append_entry(txid,body.from_account,body.to_account,audit_eur,audit_usd,"COMMITTED",signature,audit_mzn)
      decision_db=connect_coordinator()
      with decision_db, decision_db.cursor() as decision_cur:
        decision_cur.execute("UPDATE coordinator_decisions SET audit_logged=TRUE WHERE tx_id=%s",(txid,))
      decision_db.close()
      return {"success":True,"tx_id":txid,"status":"COMMITTED","detail":"Transferência concluída com sucesso através de 2PC."}
    except Exception as exc:
      if active_connection is not None:
        try: active_connection.rollback(); active_connection.close()
        except Exception: pass
      # Before a durable COMMIT decision, abort prepared participants. After that point,
      # never roll back: leave unresolved participants for the recovery endpoint.
      decision_committed=decision_attempted
      try:
        decision_db=connect_coordinator()
        with decision_db, decision_db.cursor() as decision_cur:
          decision_cur.execute("SELECT decision FROM coordinator_decisions WHERE tx_id=%s",(txid,))
          row=decision_cur.fetchone(); decision_committed=bool(row and row[0]=="COMMIT")
        decision_db.close()
      except Exception: pass
      if not decision_committed:
        for region,gid_part in prepared:
          try:
            cn=connect(region); cn.autocommit=True
            with cn.cursor() as cur: cur.execute(f"ROLLBACK PREPARED '{gid_part}'")
            cn.close()
          except Exception: pass
        try: append_entry(txid,body.from_account,body.to_account,amount if src["currency"]=="EUR" else (credit_amount if dst["currency"]=="EUR" else Decimal("0.00")),credit_amount if dst["currency"]=="USD" else (amount if src["currency"]=="USD" else Decimal("0.00")),"ABORTED",signature,amount if src["currency"]=="MZN" else (credit_amount if dst["currency"]=="MZN" else Decimal("0.00")))
        except Exception: pass
      raise HTTPException(202 if decision_committed else 409, f"Transferência {'em recuperação — decisão COMMIT persistida' if decision_committed else 'abortada'}: {str(exc)}")

@app.get("/integration/legacy/quote")
def legacy_quote(amount: Decimal = Decimal("100"), claims=Depends(require_auth)):
    """Calls the partner-bank adapter implemented independently in Node.js."""
    import httpx
    url=os.getenv("LEGACY_SERVICE_URL","http://legacy-adapter:3001")
    try:
        response=httpx.get(f"{url}/quote",params={"amount":str(amount),"from":"EUR","to":"USD"},timeout=4.0)
        response.raise_for_status()
        return {"provider":"PartnerBank Legacy Adapter","payload":response.json()}
    except Exception as exc:
        raise HTTPException(503,f"Serviço legado indisponível: {exc}")

@app.get("/audit/verify")
def audit_verify(claims=Depends(require_auth)):
    ok,msg=verify_chain(); return {"chain_valid":ok,"message":msg}

@app.get("/admin/overview")
def admin_overview(claims=Depends(require_admin)):
    nodes={}; accounts=[]; all_txs=[]
    for region in DATABASES:
      try:
       with db(region) as cn, cn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SELECT count(*) AS accounts,coalesce(sum(balance),0) AS total FROM accounts"); n=cur.fetchone()
        cur.execute("SELECT count(*) AS prepared FROM pg_prepared_xacts"); prep=cur.fetchone()['prepared']
        nodes[region]={"status":"online","accounts":n['accounts'],"total_balance":str(n['total']),"prepared_transactions":prep}
        cur.execute("SELECT a.id AS account_id,a.balance,a.currency,a.region,u.name AS user_name,u.email AS user_email FROM accounts a JOIN users u ON u.id=a.user_id ORDER BY a.id")
        accounts += [dict(x,balance=str(x['balance'])) for x in cur.fetchall()]
        cur.execute("SELECT id,from_account,to_account,amount,currency,status,created_at FROM transactions ORDER BY created_at DESC LIMIT 50")
        all_txs += [{"tx_id":str(x['id']),"from":x['from_account'],"to":x['to_account'],"amount":str(x['amount']),"currency":x['currency'],"status":x['status'],"created_at":x['created_at'].isoformat()} for x in cur.fetchall()]
      except HTTPException: nodes[region]={"status":"offline","accounts":0,"total_balance":"0","prepared_transactions":0}
    try:
      coord=connect_coordinator()
      with coord, coord.cursor() as cur:
        cur.execute("SELECT count(*) FROM coordinator_decisions")
        decisions_count=cur.fetchone()[0]
      coord.close()
      nodes["COORDINATOR"]={"status":"online","accounts":0,"total_balance":"0","prepared_transactions":0,"decisions":decisions_count}
    except HTTPException:
      nodes["COORDINATOR"]={"status":"offline","accounts":0,"total_balance":"0","prepared_transactions":0}
    all_txs.sort(key=lambda x:x['created_at'],reverse=True); ok,msg=verify_chain()
    return {"nodes":nodes,"accounts":accounts,"transactions":all_txs[:50],"audit_chain":{"valid":ok,"message":msg}}

@app.get("/system/status")
def system_status(claims=Depends(require_admin)):
    data=admin_overview(claims); return {"nodes":data['nodes'],"audit_chain":data['audit_chain']}

@app.post("/admin/recover-2pc")
def recover_2pc(claims=Depends(require_admin)):
    """Replays durable COMMIT decisions and aborts prepared work without a COMMIT record."""
    recovered=[]
    coord=connect_coordinator()
    with coord, coord.cursor(cursor_factory=RealDictCursor) as cur:
      cur.execute("SELECT tx_id,decision,from_account,to_account,amount_eur,amount_usd,amount_mzn,signature,audit_logged FROM coordinator_decisions")
      decision_rows=cur.fetchall()
    coord.close()
    decisions={str(row['tx_id']):row for row in decision_rows if row['decision']=='COMMIT'}
    for region in DATABASES:
      try:
       cn=connect(region); cn.autocommit=True
       with cn.cursor() as cur:
        cur.execute("SELECT gid FROM pg_prepared_xacts WHERE gid LIKE 'sb_%'")
        gids=[row[0] for row in cur.fetchall()]
       for gid_part in gids:
        suffix=next(('_'+r.lower() for r in DATABASES if gid_part.endswith('_'+r.lower())), None)
        compact=gid_part[3:-len(suffix)] if suffix else ''
        txid=compact[:8]+'-'+compact[8:12]+'-'+compact[12:16]+'-'+compact[16:20]+'-'+compact[20:] if len(compact)==32 else None
        if txid in decisions:
         with cn.cursor() as cur: cur.execute(f"COMMIT PREPARED '{gid_part}'")
         recovered.append({"region":region,"gid":gid_part,"action":"COMMIT"})
        else:
         with cn.cursor() as cur: cur.execute(f"ROLLBACK PREPARED '{gid_part}'")
         recovered.append({"region":region,"gid":gid_part,"action":"ROLLBACK"})
       cn.close()
      except Exception: pass
    # Mark complete only after neither participant retains a prepared transaction.
    for txid,row in decisions.items():
      compact=txid.replace('-',''); gids=[f"sb_{compact}_{r.lower()}" for r in DATABASES]; pending=False
      for region in DATABASES:
       try:
        with db(region) as check_db, check_db.cursor() as check_cur:
         check_cur.execute("SELECT 1 FROM pg_prepared_xacts WHERE gid=ANY(%s)",(gids,))
         if check_cur.fetchone(): pending=True
       except Exception: pending=True
      if not pending:
       for region in DATABASES:
        try:
         with db(region) as status_db, status_db.cursor() as status_cur:
          status_cur.execute("UPDATE transactions SET status='COMMITTED' WHERE id=%s",(txid,))
        except Exception: pass
       if not row['audit_logged'] and row['from_account'] and row['to_account']:
        append_entry(txid,row['from_account'],row['to_account'],row['amount_eur'],row['amount_usd'],"COMMITTED",row['signature'] or "",row['amount_mzn'] or 0)
        coord=connect_coordinator()
        with coord, coord.cursor() as cur: cur.execute("UPDATE coordinator_decisions SET audit_logged=TRUE WHERE tx_id=%s",(txid,))
        coord.close()
    return {"recovered":recovered,"count":len(recovered)}

@app.post("/admin/seed")
def seed_endpoint(claims=Depends(require_admin)):
    seed(); return {"success":True,"message":"Dados de demonstração actualizados"}

@app.on_event("startup")
def seed_on_start():
    import threading, time
    def delayed_seed():
      for _ in range(30):
       try: seed(); return
       except Exception: time.sleep(2)
    threading.Thread(target=delayed_seed,daemon=True).start()
