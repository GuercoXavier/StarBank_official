from app.security import issue_token, verify_token

def test_jwt_contains_identity_and_expiration():
    token=issue_token(7,'alice@starbank.eu','EU','user','Alice Martins')
    claims=verify_token(token)
    assert claims['sub']=='7'
    assert claims['email']=='alice@starbank.eu'
    assert claims['name']=='Alice Martins'
    assert claims['role']=='user'
    assert 'exp' in claims
