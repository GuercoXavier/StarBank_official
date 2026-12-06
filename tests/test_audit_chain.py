import hashlib, json, os, tempfile
from pathlib import Path
from app import audit_log

def test_audit_chain_append_and_verify(monkeypatch, tmp_path):
    path=tmp_path/'audit.log'
    monkeypatch.setattr(audit_log,'AUDIT_LOG_PATH',str(path))
    monkeypatch.setattr(audit_log,'GENESIS_HASH','0'*64)
    audit_log.append_entry('tx-1','ACC-EU-001','ACC-US-002','10.00','10.80','COMMITTED','sig')
    audit_log.append_entry('tx-2','ACC-EU-002','ACC-US-001','2.00','2.16','COMMITTED','sig2')
    ok,message=audit_log.verify_chain()
    assert ok and '2 entrada' in message
    lines=path.read_text().splitlines()
    row=json.loads(lines[0]); row['amount_eur']='999.00'
    lines[0]=json.dumps(row,sort_keys=True)
    path.write_text('\n'.join(lines)+'\n')
    ok,message=audit_log.verify_chain()
    assert not ok and 'hash adulterado' in message
