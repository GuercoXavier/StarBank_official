"""Append-only JSONL audit chain, intended for a shared DFS/NFS volume."""
import os, json, hashlib
from datetime import datetime, timezone
from decimal import Decimal
from filelock import FileLock
DEFAULT_AUDIT_PATH=os.path.join(os.path.dirname(__file__), "..", "shared", "audit", "audit.log")
AUDIT_LOG_PATH=os.getenv("AUDIT_LOG_PATH",os.path.abspath(DEFAULT_AUDIT_PATH))
GENESIS_HASH="0"*64
os.makedirs(os.path.dirname(AUDIT_LOG_PATH),exist_ok=True)
def _canonical(record): return json.dumps(record,sort_keys=True,separators=(",",":"),ensure_ascii=False)
def _read_last_hash():
    if not os.path.exists(AUDIT_LOG_PATH): return GENESIS_HASH
    last=GENESIS_HASH
    with open(AUDIT_LOG_PATH,encoding="utf-8") as f:
      for line in f:
       if line.strip(): last=json.loads(line).get("entry_hash",GENESIS_HASH)
    return last
def append_entry(tx_id,from_account,to_account,amount_eur,amount_usd,status,signature,amount_mzn="0.00"):
    with FileLock(AUDIT_LOG_PATH+".lock"):
      if os.path.exists(AUDIT_LOG_PATH):
       with open(AUDIT_LOG_PATH,encoding="utf-8") as existing:
        for line in existing:
         if line.strip():
          try:
           prior=json.loads(line)
           if prior.get("tx_id")==str(tx_id): return prior
          except json.JSONDecodeError: pass
      record={"timestamp":datetime.now(timezone.utc).isoformat(),"tx_id":str(tx_id),"from":from_account,"to":to_account,"amount_eur":str(amount_eur),"amount_usd":str(amount_usd),"amount_mzn":str(amount_mzn),"status":status,"signature":signature,"prev_hash":_read_last_hash()}
      record["entry_hash"]=hashlib.sha256(_canonical(record).encode()).hexdigest()
      with open(AUDIT_LOG_PATH,"a",encoding="utf-8") as f: f.write(_canonical(record)+"\n"); f.flush(); os.fsync(f.fileno())
      return record
def verify_chain():
    if not os.path.exists(AUDIT_LOG_PATH): return True,"Audit log vazio (nada a verificar)"
    previous=GENESIS_HASH; count=0
    with open(AUDIT_LOG_PATH,encoding="utf-8") as f:
      for line_no,line in enumerate(f,1):
       if not line.strip(): continue
       try: record=json.loads(line)
       except json.JSONDecodeError: return False,f"Linha {line_no}: JSON inválido"
       stored=record.pop("entry_hash",None)
       if record.get("prev_hash")!=previous: return False,f"Linha {line_no}: ligação ao hash anterior inválida"
       computed=hashlib.sha256(_canonical(record).encode()).hexdigest()
       if stored!=computed: return False,f"Linha {line_no}: hash adulterado"
       previous=stored; count+=1
    return True,f"Cadeia válida — {count} entrada(s) verificadas"
